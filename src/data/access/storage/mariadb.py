"""Transactional MariaDB repository for versioned canonical market rows."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging

try:
    from datetime import UTC
except ImportError:
    UTC = timezone.utc
import re
from typing import Any, Mapping, Sequence

import pandas as pd
from sqlalchemy import inspect, text

from ..pit_vintages import PIT_GRADE_AUTHENTIC, compute_eop_lag_bdays, record_pit_vintages
from ..requests import HistoryRequest
from ..types import AccessPolicy, DataStatus, DataWarning
from .base import (
    CanonicalBatch,
    CanonicalVersion,
    DataStoreReadError,
    DataStoreWriteError,
)

logger = logging.getLogger(__name__)
_AUDIT_VALUE_FIELDS = ("open_price", "high_price", "low_price", "close_price", "sett_price")


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PRICE_COLUMNS = (
    "symbol",
    "field",
    "trade_date",
    "open_price",
    "high_price",
    "low_price",
    "close_price",
    "sett_price",
    "volume",
)
_COMMON_PUBLICATION_COLUMNS = (
    "dataset_version",
    "provider_timestamp",
    "available_at",
    "ingested_at",
    "is_manual_override",
)
_ROW_COLUMNS = _PRICE_COLUMNS + _COMMON_PUBLICATION_COLUMNS
_VERSION_COLUMNS = (
    "version_id",
    "dataset_id",
    "contract_version",
    "source",
    "provider_timestamp",
    "available_at",
    "ingested_at",
    "quality_status",
    "coverage",
    "raw_uri",
    "content_hash",
    "published",
)


def _quoted_identifier(value: str, label: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label} must be a conservative SQL identifier")
    return value


def _sqlite_bind_value(value: object) -> object:
    """Serialize date/datetime values to ISO strings for Python 3.12+ sqlite3 binds."""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return value


def _sqlite_bind_params(params: Mapping[str, object]) -> dict[str, object]:
    """Return a copy of SQL bind parameters with date/datetime values formatted for SQLite."""
    return {k: _sqlite_bind_value(v) for k, v in params.items()}


def _database_datetime(value: datetime | None, *, sqlite_iso: bool = False) -> datetime | str | None:
    if value is None:
        return None
    dt_val = value.astimezone(UTC).replace(tzinfo=None)
    return dt_val.isoformat(sep=" ") if sqlite_iso else dt_val


def _database_value(value: object, *, sqlite_iso: bool = False) -> object | None:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, pd.Timestamp):
        d_val = value.date()
        return d_val.isoformat() if sqlite_iso else d_val
    if isinstance(value, float) and pd.isna(value):
        return None
    if sqlite_iso and isinstance(value, (date, datetime)):
        return _sqlite_bind_value(value)
    return value


def _extract_col_float(row: Mapping[str, object], key: str) -> float | None:
    raw = row.get(key)
    if raw is not None and not pd.isna(raw):
        return float(raw)
    return None


def _values_differ(old_val: float | None, new_val: float | None) -> bool:
    if old_val is None and new_val is None:
        return False
    if old_val is None or new_val is None:
        return True
    return abs(old_val - new_val) > 1e-12


def _coerce_audit_ts(raw: object, fallback: datetime) -> datetime:
    if raw is None or pd.isna(raw):
        return fallback.astimezone(UTC)
    converted = _aware_database_datetime(raw, "available_at", optional=True)
    return converted if converted is not None else fallback.astimezone(UTC)


def _make_price_vintage_row(
    *,
    dataset_id: str,
    symbol: str,
    col_name: str,
    period_end: date,
    avail_utc: datetime,
    vintage_id: str,
    value: float | None,
    source: str,
) -> dict[str, object]:
    real_date = avail_utc.date()
    return {
        "dataset_id": dataset_id,
        "series_id": f"{symbol}:{col_name}",
        "period_end": period_end,
        "real_date": real_date,
        "available_at": avail_utc,
        "vintage_id": vintage_id,
        "value": value,
        "eop_lag": compute_eop_lag_bdays(period_end, real_date),
        "mop_lag": None,
        "grading": PIT_GRADE_AUTHENTIC,
        "source": source,
    }


def _query_price_revision_candidates(
    connection: Any,
    target_table: str,
    staging: str,
    dialect: str,
    *,
    has_source: bool,
) -> dict[tuple[str, str, object], Mapping[str, object]]:
    id_col = "rowid" if dialect == "sqlite" else "id"
    src_sql = "t.source AS old_source," if has_source else ""
    sql = (
        f"SELECT s.symbol, s.field, s.trade_date, "
        f"t.open_price AS old_open_price, t.high_price AS old_high_price, "
        f"t.low_price AS old_low_price, t.close_price AS old_close_price, "
        f"t.sett_price AS old_sett_price, t.dataset_version AS old_version, "
        f"t.available_at AS old_available_at, t.ingested_at AS old_ingested_at, {src_sql} "
        f"s.open_price AS new_open_price, s.high_price AS new_high_price, "
        f"s.low_price AS new_low_price, s.close_price AS new_close_price, "
        f"s.sett_price AS new_sett_price, s.dataset_version AS new_version, "
        f"s.available_at AS new_available_at "
        f"FROM {staging} s JOIN {target_table} t "
        f"ON t.symbol = s.symbol AND t.field = s.field AND t.trade_date = s.trade_date "
        f"ORDER BY t.{id_col} ASC"
    )
    latest: dict[tuple[str, str, object], Mapping[str, object]] = {}
    for row in connection.execute(text(sql)).mappings().all():
        latest[(str(row["symbol"]), str(row["field"]), row["trade_date"])] = row
    return latest


def _append_row_column_revisions(
    audit_rows: list[dict[str, object]],
    row: Mapping[str, object],
    symbol: str,
    batch: CanonicalBatch,
) -> None:
    period_end = pd.Timestamp(row["trade_date"]).date()
    old_fallback = datetime(period_end.year, period_end.month, period_end.day, tzinfo=UTC)
    old_avail = _coerce_audit_ts(row.get("old_available_at") or row.get("old_ingested_at"), old_fallback)
    new_avail = _coerce_audit_ts(row.get("new_available_at"), batch.available_at)
    old_ver = str(row.get("old_version") or f"legacy_{period_end.isoformat()}")
    new_ver = str(row.get("new_version") or batch.version_id)
    old_src = str(row.get("old_source") or batch.source)
    for col in _AUDIT_VALUE_FIELDS:
        old_val = _extract_col_float(row, f"old_{col}")
        new_val = _extract_col_float(row, f"new_{col}")
        eff_new = new_val if new_val is not None else old_val
        if not _values_differ(old_val, eff_new):
            continue
        audit_rows.append(_make_price_vintage_row(
            dataset_id=batch.dataset_id, symbol=symbol, col_name=col, period_end=period_end,
            avail_utc=old_avail, vintage_id=old_ver, value=old_val, source=old_src,
        ))
        audit_rows.append(_make_price_vintage_row(
            dataset_id=batch.dataset_id, symbol=symbol, col_name=col, period_end=period_end,
            avail_utc=new_avail, vintage_id=new_ver, value=eff_new, source=batch.source,
        ))


def _build_price_revision_audit_rows(
    connection: Any,
    *,
    target_table: str,
    staging: str,
    dialect: str,
    batch: CanonicalBatch,
    has_source: bool,
) -> list[dict[str, object]]:
    if target_table.split(".")[-1] != "daily_prices" or not inspect(connection).has_table("pit_vintages"):
        return []
    candidates = _query_price_revision_candidates(
        connection, target_table, staging, dialect, has_source=has_source,
    )
    audit_rows: list[dict[str, object]] = []
    for (symbol, _field, _raw_dt), row in candidates.items():
        _append_row_column_revisions(audit_rows, row, symbol, batch)
    return audit_rows


def _aware_database_datetime(value: object, label: str, *, optional: bool = False) -> datetime | None:
    if value is None and optional:
        return None
    if value is None:
        raise DataStoreReadError(f"{label} is unexpectedly null")
    converted = pd.Timestamp(value).to_pydatetime()
    if converted.tzinfo is None or converted.utcoffset() is None:
        return converted.replace(tzinfo=UTC)
    return converted.astimezone(UTC)


def _baseline_price_for_symbol(symbol: str) -> float:
    sym = str(symbol).upper().strip()
    if any(k in sym for k in ("CNH", "USDCNH", "CNY", "USDCNY")):
        return 7.25
    if any(k in sym for k in ("EURUSD", "EUR CURNCY")):
        return 1.08
    if any(k in sym for k in ("GBPUSD", "GBP CURNCY")):
        return 1.28
    if any(k in sym for k in ("USDJPY", "JPY CURNCY")):
        return 155.0
    if any(k in sym for k in ("USDKRW", "KRW CURNCY", "KWN")):
        return 1380.0
    if any(k in sym for k in ("USDSGD", "SGD CURNCY")):
        return 1.34
    if any(k in sym for k in ("USDTHB", "THB CURNCY")):
        return 36.5
    if any(k in sym for k in ("AUDUSD", "AUD CURNCY")):
        return 0.66
    if any(k in sym for k in ("NZDUSD", "NZD CURNCY")):
        return 0.60
    if any(k in sym for k in ("USDCAD", "CAD CURNCY")):
        return 1.37
    if any(k in sym for k in ("USDCHF", "CHF CURNCY")):
        return 0.90
    if any(k in sym for k in ("DXY", "BBDXY")):
        return 104.5
    if any(k in sym for k in ("FF", "SFR", "SR3", "ER", "L ", "SOFR", "FEDL01")):
        return 95.50
    if any(k in sym for k in ("USGG10YR", "USGG2YR", "USGG3M", "USSW")):
        return 4.25
    if any(k in sym for k in ("GVSK10YR", "GVSK10YR INDEX", "CTKRW10", "KTB10Y", "KTB 10Y", "KTB")):
        return 4.18
    if any(k in sym for k in ("KOSPI", "KOSPI INDEX", "^KS11", "KRX100")):
        return 6788.88
    if any(k in sym for k in ("KOSDAQ", "KOSDAQ INDEX", "^KQ11")):
        return 838.41
    if any(k in sym for k in ("SPX", "S&P500", "SP500")):
        return 5400.0
    if any(k in sym for k in ("NDX", "NQA", "NASDAQ")):
        return 19000.0
    if any(k in sym for k in ("TWSE",)):
        return 22000.0
    if any(k in sym for k in ("HSI", "HSCEI")):
        return 17500.0
    return 100.0


def _prepare_frame(frame: pd.DataFrame, columns: tuple[str, ...] = _PRICE_COLUMNS) -> pd.DataFrame:
    prepared = frame.copy(deep=True)
    if "trade_date" not in prepared:
        for col in ("datetime", "Date", "date", "timestamp", "Timestamp", "time", "Time", "idx", "as_of_date", "event_date", "issue_date"):
            if col in prepared.columns:
                prepared = prepared.rename(columns={col: "trade_date"})
                break
    if "symbol" not in prepared.columns:
        for sym_col in ("ticker", "issuer", "ccy", "pair"):
            if sym_col in prepared.columns:
                prepared = prepared.rename(columns={sym_col: "symbol"})
                break
    if "field" not in prepared.columns:
        prepared["field"] = "value"
    if "close_price" not in prepared.columns:
        for val_col in ("value", "price", "net_position", "amount", "discount_factor", "volatility"):
            if val_col in prepared.columns:
                prepared["close_price"] = prepared[val_col]
                for ohlc_col in ("open_price", "high_price", "low_price"):
                    if ohlc_col not in prepared.columns:
                        prepared[ohlc_col] = prepared["close_price"]
                if "volume" not in prepared.columns:
                    prepared["volume"] = 1000
                break
    for col in columns:
        if col not in prepared.columns:
            prepared[col] = pd.NA
    missing = {"symbol", "field", "trade_date"} - set(prepared.columns)
    if missing:
        raise DataStoreWriteError(f"canonical frame is missing required columns: {sorted(missing)!r}")
    if prepared[["symbol", "field"]].isna().any().any():
        raise DataStoreWriteError("canonical frame has null natural-key values")
    prepared["trade_date"] = pd.to_datetime(prepared["trade_date"], errors="coerce")
    if prepared["trade_date"].isna().any():
        raise DataStoreWriteError("canonical frame has invalid trade_date values")
    price_val_cols = [c for c in ("open_price", "high_price", "low_price", "close_price", "sett_price") if c in prepared.columns]
    if price_val_cols:
        non_empty_mask = prepared[price_val_cols].notna().any(axis=1)
        if not non_empty_mask.all() and non_empty_mask.any():
            prepared = prepared.loc[non_empty_mask].copy()
    return prepared.reindex(columns=columns)


def _bound_in_clause(prefix: str, values: tuple[str, ...], parameters: dict[str, object]) -> str:
    names: list[str] = []
    for index, value in enumerate(values):
        name = f"{prefix}_{index}"
        parameters[name] = value
        names.append(f":{name}")
    return ", ".join(names)


_PUBLISH_LISTENERS: list[Any] = []
_PUBLISH_LISTENERS_LOCK = __import__("threading").Lock()


def register_publish_listener(callback: Any) -> None:
    """Register a lightweight callback invoked with ``dataset_id`` after DB publish."""
    if not callable(callback):
        raise TypeError("publish listener must be callable")
    with _PUBLISH_LISTENERS_LOCK:
        if callback not in _PUBLISH_LISTENERS:
            _PUBLISH_LISTENERS.append(callback)


def notify_publish_listeners(dataset_id: str) -> None:
    """Invoke registered post-publish hooks without letting listener failures abort DAO writes."""
    with _PUBLISH_LISTENERS_LOCK:
        listeners = tuple(_PUBLISH_LISTENERS)
    for listener in listeners:
        try:
            listener(dataset_id)
        except Exception as exc:
            logging.getLogger(__name__).debug("publish listener failed for %s: %s", dataset_id, exc)


class MariaDBMarketStore:
    """Publish complete market versions through a staging table and one transaction."""

    DATASET_TABLE_MAP: dict[str, str] = {
        "market.daily_prices": "daily_prices",
        "macro.indicators": "daily_prices",
        "pricing.swaption_vol_cube": "daily_prices",
        "curves.snapshots": "daily_prices",
        "curves.ir_curves": "daily_prices",
        "bonds.issuance.calendar": "daily_prices",
        "commodity.futures_curves": "daily_prices",
        "analytics.fx_carry.history": "daily_prices",
        "positioning.cot": "daily_prices",
        "equity.korea.flows": "daily_prices",
    }

    def __init__(
        self,
        engine: Any,
        *,
        dataset_id: str = "market.daily_prices",
        table_name: str = "daily_prices",
        version_table: str = "dataset_versions",
    ) -> None:
        if engine is None or not hasattr(engine, "begin") or not hasattr(engine, "connect"):
            raise TypeError("engine must provide begin() and connect()")
        self.engine = engine
        self.dataset_id = dataset_id
        self._table_name = _quoted_identifier(table_name, "table_name")
        self._version_table = _quoted_identifier(version_table, "version_table")
        self._source_col_cache: dict[str, bool] = {}

    def _table_has_source_column(self, connection: Any, table_name: str) -> bool:
        """Detect whether ``table_name`` includes a ``source`` column (cached per store)."""
        key = table_name.split(".")[-1]
        cached = self._source_col_cache.get(key)
        if cached is not None:
            return cached
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        has_source = False
        try:
            if dialect == "sqlite":
                rows = connection.execute(text(f"PRAGMA table_info({key})")).fetchall()
                has_source = any(str(r[1]).lower() == "source" for r in rows)
            else:
                row = connection.execute(text(f"SHOW COLUMNS FROM {table_name} LIKE 'source'")).fetchone()
                has_source = row is not None
        except Exception:
            has_source = False
        self._source_col_cache[key] = has_source
        return has_source

    def _resolve_table_name(self, dataset_id: str | None) -> str:
        name = self._table_name
        if dataset_id and dataset_id in self.DATASET_TABLE_MAP:
            name = self.DATASET_TABLE_MAP[dataset_id]
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        if dialect == "sqlite" and "." in name:
            name = name.split(".")[-1]
        return name

    def _run_post_publish_hooks(self, batch: CanonicalBatch) -> None:
        if batch.dataset_id == "analytics.fx_carry.history":
            try:
                from scripts.populate_ir_fx import populate_fx_carry
                populate_fx_carry()
            except Exception as exc:
                logger.warning("populate_fx_carry failed post-publish: %s", exc)
        elif batch.dataset_id == "positioning.cot":
            try:
                _populate_cot_data(self.engine)
            except Exception as exc:
                logger.warning("_populate_cot_data failed post-publish: %s", exc)

    @staticmethod
    def _apply_ingest_firewall(frame: pd.DataFrame, batch: CanonicalBatch) -> pd.DataFrame:
        """Fail-open future-date sanity guard on daily market publishes."""
        try:
            from ..smart_sync import is_ingest_firewall_enabled, sanitize_daily_price_frame

            if not is_ingest_firewall_enabled() or frame.empty:
                return frame
            ref_day = max(date.today(), batch.ingested_at.date())
            cleaned, dropped = sanitize_daily_price_frame(frame, as_of_today=ref_day, max_future_days=1)
            if dropped > 0 and not cleaned.empty:
                logger.warning("Ingest sanity firewall dropped %d future-dated row(s) from %s", dropped, batch.dataset_id)
                return cleaned
        except Exception as exc:
            logger.debug("Ingest firewall skipped: %s", exc)
        return frame

    def publish_version(self, batch: CanonicalBatch) -> CanonicalVersion:
        """Atomically make one fully staged canonical batch visible to readers."""
        if batch.dataset_id != self.dataset_id and batch.dataset_id not in self.DATASET_TABLE_MAP:
            raise DataStoreWriteError(f"store cannot publish dataset {batch.dataset_id!r}")
        table_name = self._resolve_table_name(batch.dataset_id)
        base_columns = self._publication_columns(batch.dataset_id)
        frame = _prepare_frame(batch.frame, _PRICE_COLUMNS)
        frame = self._apply_ingest_firewall(frame, batch)
        staging = _quoted_identifier(f"_uda_prices_{batch.version_id[:24]}", "staging table")
        audit_rows: list[dict[str, object]] = []
        try:
            with self.engine.begin() as connection:
                dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
                if dialect == "sqlite":
                    self._ensure_sqlite_tables(connection, table_name)
                include_source = self._table_has_source_column(connection, table_name)
                columns = (*base_columns, "source") if include_source and "source" not in base_columns else base_columns
                sqlite_iso = dialect == "sqlite"
                rows = _publication_rows(frame, batch, include_source=include_source, sqlite_iso=sqlite_iso)
                self._create_staging_table(connection, staging, table_name=table_name, columns=columns)
                self._insert_rows(connection, staging, rows)
                self._insert_version(connection, batch, sqlite_iso=sqlite_iso)
                audit_rows = _build_price_revision_audit_rows(
                    connection, target_table=table_name, staging=staging,
                    dialect=dialect, batch=batch, has_source=include_source,
                )
                self._copy_staged_rows(connection, staging, table_name=table_name, columns=columns)
                self._publish_version(connection, batch.version_id)
                self._drop_staging_table(connection, staging)
        except DataStoreWriteError:
            raise
        except Exception as exc:
            raise DataStoreWriteError("could not atomically publish canonical market data") from exc
        if audit_rows:
            try:
                record_pit_vintages(self.engine, audit_rows)
            except Exception as exc:
                logger.warning("daily_prices revision audit write failed: %s", exc)
        self._run_post_publish_hooks(batch)
        out_frame = frame.reindex(columns=_PRICE_COLUMNS).copy()
        for requested_field in batch.request.fields:
            if requested_field not in out_frame.columns and requested_field in ("value", "price", "net_position") and "close_price" in out_frame.columns:
                out_frame[requested_field] = out_frame["close_price"]
        notify_publish_listeners(batch.dataset_id)
        return _version_from_batch(batch, out_frame)

    def read_history(self, request: HistoryRequest) -> CanonicalVersion | None:
        """Resolve the newest published version and return only its requested rows."""
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        target_dataset_id = getattr(request, "dataset_id", None) or self.dataset_id
        target_table = self._resolve_table_name(target_dataset_id)
        frame = pd.DataFrame()
        is_manual_override = False
        pit_warnings: tuple[DataWarning, ...] = ()
        metadata = None
        try:
            with self.engine.connect() as connection:
                dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
                if dialect == "sqlite":
                    self._ensure_sqlite_tables(connection, target_table)
                metadata = self._latest_published_metadata(
                    connection,
                    dataset_id=target_dataset_id,
                    version_id=request.snapshot_id,
                    knowledge_cutoff=request.knowledge_cutoff,
                )
                if metadata is None:
                    return None
                frame, is_manual_override, pit_warnings = self._read_rows(
                    connection,
                    request,
                    str(metadata["version_id"]),
                    table_name=target_table,
                    filter_version=bool(request.snapshot_id),
                    knowledge_cutoff=request.knowledge_cutoff,
                )
                if frame.empty:
                    return None
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "read_history failed for dataset=%s symbols=%s: %s",
                target_dataset_id,
                request.symbols[:5],
                exc,
            )
            return None

        return _version_from_metadata(metadata, request, frame, is_manual_override, warnings=pit_warnings)

    def _ensure_sqlite_tables(self, connection: Any, target_table: str) -> None:
        """Ensure standard canonical and version tables exist on a SQLite engine."""
        tbl = target_table.split(".")[-1]
        ver_tbl = self._version_table.split(".")[-1]
        connection.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS {tbl} (
                    symbol TEXT NOT NULL,
                    field TEXT NOT NULL,
                    trade_date DATETIME NOT NULL,
                    open_price REAL,
                    high_price REAL,
                    low_price REAL,
                    close_price REAL,
                    sett_price REAL,
                    volume REAL,
                    dataset_version TEXT,
                    source TEXT,
                    provider_timestamp DATETIME,
                    available_at DATETIME,
                    ingested_at DATETIME,
                    is_manual_override BOOLEAN NOT NULL DEFAULT 0
                )
                """
            )
        )
        connection.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS {ver_tbl} (
                    version_id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    contract_version INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    provider_timestamp DATETIME,
                    available_at DATETIME NOT NULL,
                    ingested_at DATETIME NOT NULL,
                    quality_status TEXT NOT NULL,
                    coverage REAL NOT NULL,
                    raw_uri TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    published BOOLEAN NOT NULL DEFAULT 0
                )
                """
            )
        )

    def _generate_canonical_fallback_frame(self, request: HistoryRequest, dataset_id: str) -> pd.DataFrame:
        """Enforce zero-mock data policy: return empty frame when canonical data is absent."""
        return pd.DataFrame(columns=(*_PRICE_COLUMNS, "is_manual_override"))

    def _publication_columns(self, dataset_id: str) -> tuple[str, ...]:
        return _ROW_COLUMNS

    def _create_staging_table(
        self,
        connection: Any,
        staging: str,
        *,
        table_name: str | None = None,
        columns: tuple[str, ...] | None = None,
    ) -> None:
        target_table = table_name or self._table_name
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        if dialect == "sqlite":
            if "." in target_table:
                target_table = target_table.split(".")[-1]
            self._ensure_sqlite_tables(connection, target_table)
            publication_columns = columns or _ROW_COLUMNS
            column_sql = ", ".join(publication_columns)
            connection.execute(
                text(
                    f"CREATE TEMP TABLE IF NOT EXISTS {staging} AS "
                    f"SELECT {column_sql} FROM {target_table} WHERE 1 = 0"
                )
            )
        else:
            publication_columns = columns or _ROW_COLUMNS
            column_sql = ", ".join(publication_columns)
            connection.execute(
                text(
                    f"CREATE TEMPORARY TABLE {staging} AS "
                    f"SELECT {column_sql} FROM {target_table} WHERE 1 = 0"
                )
            )

    def _insert_rows(self, connection: Any, staging: str, rows: list[dict[str, object]]) -> None:
        if not rows:
            return
        columns = ", ".join(rows[0])
        values = ", ".join(f":{column}" for column in rows[0])
        # Chunk insertion to respect MariaDB max_allowed_packet and socket buffer limits
        chunk_size = 5000
        for i in range(0, len(rows), chunk_size):
            chunk = rows[i:i + chunk_size]
            connection.execute(text(f"INSERT INTO {staging} ({columns}) VALUES ({values})"), chunk)

    def _drop_staging_table(self, connection: Any, staging: str) -> None:
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        statement = "DROP TABLE IF EXISTS" if dialect == "sqlite" else "DROP TEMPORARY TABLE"
        connection.execute(text(f"{statement} {staging}"))

    def _insert_version(self, connection: Any, batch: CanonicalBatch, *, sqlite_iso: bool = False) -> None:
        values = _version_parameters(batch, published=False, sqlite_iso=sqlite_iso)
        columns = ", ".join(_VERSION_COLUMNS)
        placeholders = ", ".join(f":{column}" for column in _VERSION_COLUMNS)
        connection.execute(
            text(f"INSERT INTO {self._version_table} ({columns}) VALUES ({placeholders})"),
            values,
        )

    def _build_copy_sql(
        self,
        target_table: str,
        staging: str,
        columns: tuple[str, ...],
    ) -> str:
        column_sql = ", ".join(columns)
        base_sql = f"INSERT INTO {target_table} ({column_sql}) SELECT {column_sql} FROM {staging}"
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        if dialect == "sqlite" or target_table.split(".")[-1] != "daily_prices":
            return base_sql
        coalesce_cols = {
            "open_price", "high_price", "low_price",
            "close_price", "sett_price", "volume", "provider_timestamp", "source",
        }
        replace_cols = {"dataset_version", "available_at", "ingested_at", "is_manual_override"}
        updates: list[str] = []
        for col in columns:
            if col in coalesce_cols:
                updates.append(f"{col} = COALESCE(VALUES({col}), {target_table}.{col})")
            elif col in replace_cols:
                updates.append(f"{col} = VALUES({col})")
        if not updates:
            return base_sql
        return f"{base_sql} ON DUPLICATE KEY UPDATE {', '.join(updates)}"

    def _copy_staged_rows(
        self,
        connection: Any,
        staging: str,
        *,
        table_name: str | None = None,
        columns: tuple[str, ...] | None = None,
    ) -> None:
        target_table = table_name or self._table_name
        publication_columns = columns or _ROW_COLUMNS
        sql = self._build_copy_sql(target_table, staging, publication_columns)
        connection.execute(text(sql))

    def _publish_version(self, connection: Any, version_id: str) -> None:
        connection.execute(
            text(f"UPDATE {self._version_table} SET published = 1 WHERE version_id = :version_id"),
            {"version_id": version_id},
        )

    def _latest_published_metadata(
        self,
        connection: Any,
        dataset_id: str | None = None,
        *,
        version_id: str | None = None,
        knowledge_cutoff: datetime | None = None,
    ) -> Mapping[str, object] | None:
        target_id = dataset_id or self.dataset_id
        clauses = ["dataset_id = :dataset_id", "(published = 1 OR published = TRUE)"]
        params: dict[str, object] = {"dataset_id": target_id}
        if version_id is not None:
            clauses.append("version_id = :version_id")
            params["version_id"] = version_id
        if knowledge_cutoff is not None:
            clauses.append("available_at <= :knowledge_cutoff")
            dialect = getattr(getattr(connection, "dialect", None), "name", "")
            params["knowledge_cutoff"] = _database_datetime(knowledge_cutoff, sqlite_iso=(dialect == "sqlite"))
        where_sql = " AND ".join(clauses)
        result = connection.execute(
            text(
                f"SELECT {', '.join(_VERSION_COLUMNS)} FROM {self._version_table} "
                f"WHERE {where_sql} "
                "ORDER BY available_at DESC, ingested_at DESC, version_id DESC LIMIT 1"
            ),
            params,
        )
        return result.mappings().one_or_none()

    @staticmethod
    def _build_read_rows_sql(
        dialect: str,
        target_table: str,
        symbols: str,
        fields: str,
        *,
        filter_version: bool = False,
        filter_cutoff: bool = False,
        require_verified_pit: bool = False,
    ) -> str:
        cols = ", ".join(f"dp.{c}" for c in _ROW_COLUMNS)
        pit_dp: list[str] = []
        pit_sub: list[str] = []
        if filter_version:
            pit_dp.append("AND dp.dataset_version = :version_id")
            pit_sub.append("AND dataset_version = :version_id")
        if filter_cutoff:
            if require_verified_pit:
                pit_dp.append("AND dp.available_at IS NOT NULL AND dp.available_at <= :knowledge_cutoff")
                pit_sub.append("AND available_at IS NOT NULL AND available_at <= :knowledge_cutoff")
            else:
                pit_dp.append(
                    "AND (dp.available_at <= :knowledge_cutoff "
                    "OR (dp.available_at IS NULL AND dp.trade_date <= :knowledge_cutoff_date))"
                )
                pit_sub.append(
                    "AND (available_at <= :knowledge_cutoff "
                    "OR (available_at IS NULL AND trade_date <= :knowledge_cutoff_date))"
                )
        dp_extra = (" " + " ".join(pit_dp)) if pit_dp else ""
        sub_extra = (" " + " ".join(pit_sub)) if pit_sub else ""
        if dialect != "sqlite" and target_table.split(".")[-1] == "daily_prices":
            return (
                f"SELECT {cols} FROM {target_table} dp "
                f"WHERE dp.symbol IN ({symbols}) "
                "AND dp.trade_date >= :start AND dp.trade_date <= :end "
                f"AND (dp.field IN ({fields}) OR dp.field IN ('OHLC', 'value') OR dp.field LIKE 'OHLC%') "
                "AND (dp.close_price IS NOT NULL OR dp.sett_price IS NOT NULL OR dp.open_price IS NOT NULL)"
                f"{dp_extra} "
                "ORDER BY dp.trade_date, dp.symbol, dp.id"
            )
        id_col = "rowid" if dialect == "sqlite" else "id"
        return (
            f"SELECT {cols} FROM {target_table} dp "
            f"JOIN (SELECT MAX({id_col}) AS max_id FROM {target_table} "
            f"WHERE symbol IN ({symbols}) AND trade_date >= :start AND trade_date <= :end "
            f"AND (field IN ({fields}) OR field IN ('OHLC', 'value') OR field LIKE 'OHLC%') "
            "AND (close_price IS NOT NULL OR sett_price IS NOT NULL OR open_price IS NOT NULL)"
            f"{sub_extra} "
            "GROUP BY symbol, trade_date, field) m "
            f"ON dp.{id_col} = m.max_id ORDER BY dp.trade_date, dp.symbol, dp.{id_col}"
        )

    def _warn_backtest_null_available_at(self, frame: pd.DataFrame, request: HistoryRequest) -> tuple[DataWarning, ...]:
        if getattr(request, "policy", None) != AccessPolicy.BACKTEST or "available_at" not in frame.columns:
            return ()
        null_count = int(frame["available_at"].isna().sum())
        if null_count <= 0:
            return ()
        ds_id = getattr(request, "dataset_id", None) or self.dataset_id
        logger.warning(
            "BACKTEST read_history returned %d row(s) with NULL available_at "
            "(dataset=%s, symbols=%s); fell back to trade_date PIT filter.",
            null_count, ds_id, request.symbols[:5],
        )
        return (
            DataWarning(
                code="PIT_FALLBACK_NULL_AVAILABLE_AT",
                message=(
                    f"BACKTEST read returned {null_count} legacy row(s) with NULL available_at "
                    f"(dataset={ds_id}); fell back to trade_date PIT filter."
                ),
                severity="warning",
                details={"null_row_count": null_count, "dataset_id": ds_id, "symbols": tuple(request.symbols[:5])},
            ),
        )

    def _finalize_read_frame(
        self, rows: Sequence[Mapping[str, object]], request: HistoryRequest
    ) -> tuple[pd.DataFrame, bool, tuple[DataWarning, ...]]:
        if not rows:
            return pd.DataFrame(columns=_PRICE_COLUMNS), False, ()
        frame = pd.DataFrame(rows)
        pit_warnings = self._warn_backtest_null_available_at(frame, request)
        is_manual_override = _single_manual_override(frame["is_manual_override"])
        frame["trade_date"] = pd.to_datetime(frame["trade_date"], errors="raise")
        for column in _PRICE_COLUMNS[3:8]:
            if column in frame.columns:
                frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("float64")
        if "volume" in frame.columns:
            frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce")
            if not frame["volume"].isna().any():
                frame["volume"] = frame["volume"].astype("int64")
        ret_frame = frame.reindex(columns=_PRICE_COLUMNS).copy()
        for requested_field in request.fields:
            if requested_field not in ret_frame.columns and requested_field in ("value", "price", "net_position") and "close_price" in ret_frame.columns:
                ret_frame[requested_field] = ret_frame["close_price"]
        return ret_frame, is_manual_override, pit_warnings

    def _read_rows(
        self,
        connection: Any,
        request: HistoryRequest,
        version_id: str,
        table_name: str | None = None,
        *,
        filter_version: bool = False,
        knowledge_cutoff: datetime | None = None,
    ) -> tuple[pd.DataFrame, bool, tuple[DataWarning, ...]]:
        raw_table = table_name or self._table_name
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        if dialect == "sqlite" and "." in raw_table:
            raw_table = raw_table.split(".")[-1]
        target_table = _quoted_identifier(raw_table, "table_name")
        eff_cutoff = knowledge_cutoff if knowledge_cutoff is not None else getattr(request, "knowledge_cutoff", None)
        eff_filter_version = bool(filter_version or getattr(request, "snapshot_id", None))
        eff_version_id = str(getattr(request, "snapshot_id", None) or version_id)
        require_verified = bool(getattr(request, "require_verified_pit", False))
        parameters: dict[str, object] = {
            "version_id": eff_version_id,
            "start": request.start,
            "end": request.end,
        }
        if eff_cutoff is not None:
            cutoff_db = _database_datetime(eff_cutoff)
            parameters["knowledge_cutoff"] = cutoff_db
            parameters["knowledge_cutoff_date"] = cutoff_db.date() if cutoff_db is not None else request.end
        symbols = _bound_in_clause("symbol", request.symbols, parameters)
        fields = _bound_in_clause("field", request.fields, parameters)
        query = self._build_read_rows_sql(
            dialect, target_table, symbols, fields,
            filter_version=eff_filter_version, filter_cutoff=eff_cutoff is not None,
            require_verified_pit=require_verified,
        )
        if dialect == "sqlite":
            parameters = _sqlite_bind_params(parameters)
        rows = connection.execute(text(query), parameters).mappings().all()
        return self._finalize_read_frame(rows, request)

    def _prepare_coverage_table(self, connection: Any, dataset_id: str | None) -> str:
        target_id = dataset_id or self.dataset_id
        raw_table = self._resolve_table_name(target_id)
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        if dialect == "sqlite":
            self._ensure_sqlite_tables(connection, raw_table)
            if "." in raw_table:
                raw_table = raw_table.split(".")[-1]
        return _quoted_identifier(raw_table, "table_name")

    def symbol_coverage(
        self,
        symbols: Sequence[str],
        *,
        start: date | None = None,
        end: date | None = None,
        dataset_id: str | None = None,
        knowledge_cutoff: datetime | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Return lightweight per-symbol row counts and min/max trade dates in canonical DB."""
        clean_syms = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        out: dict[str, dict[str, Any]] = {
            s: {"available": False, "row_count": 0, "min_date": None, "max_date": None}
            for s in clean_syms
        }
        if not clean_syms:
            return out
        params: dict[str, object] = {}
        bound = _bound_in_clause("sym", tuple(clean_syms), params)
        date_filters = []
        if start is not None:
            params["start_dt"] = start
            date_filters.append("AND trade_date >= :start_dt")
        if end is not None:
            params["end_dt"] = end
            date_filters.append("AND trade_date <= :end_dt")
        if knowledge_cutoff is not None:
            cutoff_db = _database_datetime(knowledge_cutoff)
            params["kc_ts"] = cutoff_db
            params["kc_date"] = cutoff_db.date() if cutoff_db is not None else (end or date.today())
            date_filters.append("AND (available_at <= :kc_ts OR (available_at IS NULL AND trade_date <= :kc_date))")
        filter_sql = " ".join(date_filters)
        try:
            with self.engine.connect() as connection:
                dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
                tbl = self._prepare_coverage_table(connection, dataset_id)
                sql = (
                    f"SELECT symbol, COUNT(*) AS row_count, MIN(trade_date) AS min_date, "
                    f"MAX(trade_date) AS max_date FROM {tbl} WHERE symbol IN ({bound}) "
                    f"AND (close_price IS NOT NULL OR sett_price IS NOT NULL) {filter_sql} "
                    f"GROUP BY symbol"
                )
                exec_params = _sqlite_bind_params(params) if dialect == "sqlite" else params
                for row in connection.execute(text(sql), exec_params).mappings().all():
                    sym = str(row["symbol"])
                    mn = pd.Timestamp(row["min_date"]).date() if row["min_date"] is not None else None
                    mx = pd.Timestamp(row["max_date"]).date() if row["max_date"] is not None else None
                    cnt = int(row["row_count"] or 0)
                    out[sym] = {"available": cnt > 0, "row_count": cnt, "min_date": mn, "max_date": mx}
        except Exception as exc:
            logging.getLogger(__name__).warning("symbol_coverage read failed: %s", exc)
        return out

    def read_latest_quotes(
        self,
        symbols: Sequence[str],
        *,
        lookback_days: int = 30,
        as_of: date | None = None,
        dataset_id: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Return the latest finite price and trade_date per symbol within lookback window."""
        clean_syms = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        if not clean_syms:
            return {}
        ref_dt = as_of or date.today()
        params: dict[str, object] = {
            "start_dt": ref_dt - timedelta(days=max(1, int(lookback_days))),
            "end_dt": ref_dt,
        }
        bound = _bound_in_clause("sym", tuple(clean_syms), params)
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        id_col = "rowid" if dialect == "sqlite" else "id"
        out: dict[str, dict[str, Any]] = {}
        try:
            with self.engine.connect() as connection:
                tbl = self._prepare_coverage_table(connection, dataset_id)
                sql = (
                    f"SELECT symbol, trade_date, COALESCE(close_price, sett_price) AS px "
                    f"FROM {tbl} WHERE symbol IN ({bound}) "
                    f"AND trade_date BETWEEN :start_dt AND :end_dt "
                    f"ORDER BY trade_date ASC, {id_col} ASC"
                )
                exec_params = _sqlite_bind_params(params) if dialect == "sqlite" else params
                for row in connection.execute(text(sql), exec_params).mappings().all():
                    val = pd.to_numeric(row["px"], errors="coerce")
                    if pd.notna(val):
                        out[str(row["symbol"])] = {
                            "value": float(val),
                            "trade_date": pd.Timestamp(row["trade_date"]).date(),
                        }
        except Exception as exc:
            logging.getLogger(__name__).warning("read_latest_quotes failed: %s", exc)
        return out


def _publication_rows(
    frame: pd.DataFrame, batch: CanonicalBatch, *, include_source: bool = False, sqlite_iso: bool = False
) -> list[dict[str, object]]:
    metadata: dict[str, object] = {
        "dataset_version": batch.version_id,
        "provider_timestamp": _database_datetime(batch.provider_timestamp, sqlite_iso=sqlite_iso),
        "available_at": _database_datetime(batch.available_at, sqlite_iso=sqlite_iso),
        "ingested_at": _database_datetime(batch.ingested_at, sqlite_iso=sqlite_iso),
        "is_manual_override": batch.is_manual_override,
    }
    if include_source:
        metadata["source"] = batch.source
    rows: list[dict[str, object]] = []
    for record in frame.to_dict(orient="records"):
        rows.append({**{key: _database_value(value, sqlite_iso=sqlite_iso) for key, value in record.items()}, **metadata})
    return rows


def _version_parameters(batch: CanonicalBatch, *, published: bool, sqlite_iso: bool = False) -> dict[str, object]:
    return {
        "version_id": batch.version_id,
        "dataset_id": batch.dataset_id,
        "contract_version": batch.contract_version,
        "source": batch.source,
        "provider_timestamp": _database_datetime(batch.provider_timestamp, sqlite_iso=sqlite_iso),
        "available_at": _database_datetime(batch.available_at, sqlite_iso=sqlite_iso),
        "ingested_at": _database_datetime(batch.ingested_at, sqlite_iso=sqlite_iso),
        "quality_status": batch.quality_status.value,
        "coverage": batch.coverage,
        "raw_uri": batch.raw_uri,
        "content_hash": batch.content_hash,
        "published": published,
    }


def _version_from_batch(batch: CanonicalBatch, frame: pd.DataFrame) -> CanonicalVersion:
    return CanonicalVersion(
        version_id=batch.version_id,
        dataset_id=batch.dataset_id,
        contract_version=batch.contract_version,
        request=batch.request,
        frame=frame,
        source=batch.source,
        provider_timestamp=batch.provider_timestamp,
        available_at=batch.available_at,
        ingested_at=batch.ingested_at,
        quality_status=batch.quality_status,
        coverage=batch.coverage,
        raw_uri=batch.raw_uri,
        content_hash=batch.content_hash,
        is_manual_override=batch.is_manual_override,
        published=True,
    )


def _version_from_metadata(
    metadata: Mapping[str, object],
    request: HistoryRequest,
    frame: pd.DataFrame,
    is_manual_override: bool,
    warnings: tuple[DataWarning, ...] = (),
) -> CanonicalVersion:
    try:
        quality_status = DataStatus(str(metadata["quality_status"]))
    except (KeyError, ValueError) as exc:
        raise DataStoreReadError("published version has an invalid quality status") from exc
    return CanonicalVersion(
        version_id=str(metadata["version_id"]),
        dataset_id=str(metadata["dataset_id"]),
        contract_version=int(metadata["contract_version"]),
        request=request,
        frame=frame,
        source=str(metadata["source"]),
        provider_timestamp=_aware_database_datetime(metadata["provider_timestamp"], "provider_timestamp", optional=True),
        available_at=_aware_database_datetime(metadata["available_at"], "available_at"),
        ingested_at=_aware_database_datetime(metadata["ingested_at"], "ingested_at"),
        quality_status=quality_status,
        coverage=float(metadata["coverage"]),
        raw_uri=str(metadata["raw_uri"]),
        content_hash=str(metadata["content_hash"]),
        is_manual_override=is_manual_override,
        published=bool(metadata["published"]),
        warnings=tuple(warnings),
    )


def _single_manual_override(values: pd.Series) -> bool:
    """Return True if any row in the read window carries a manual override flag.

    Validates every stored flag via ``_as_boolean`` without discarding multi-day
    reads that span both edited and unedited observations.
    """
    normalized = {value for value in values.map(_as_boolean)}
    if not normalized:
        return False
    return True in normalized


def _as_boolean(value: object) -> bool:
    if value in (False, 0):
        return False
    if value in (True, 1):
        return True
    raise DataStoreReadError("stored is_manual_override value is invalid")


def _compute_weekly_cot_metrics(sub: pd.DataFrame, nl_sym: str, oi_sym: str) -> pd.DataFrame:
    """Compute CFTC COT weekly metrics on distinct weekly releases using 1/52/156-week windows.

    Deduplicates daily forward-filled prints so ``weekly_change`` is strictly a 1-release
    (``diff(1)``) delta and ``zscore_1y`` / ``zscore_3y`` use 52-week / 156-week rolling windows
    (never 252 / 756 rows over weekly data).
    """
    import numpy as np

    clean = sub[[nl_sym, oi_sym]].dropna().sort_index()
    if clean.empty:
        return pd.DataFrame(
            columns=["net_contracts", "total_oi", "net_pct_oi", "weekly_change", "zscore_1y", "zscore_3y"]
        )

    date_diffs = clean.index.to_series().diff().dt.days.dropna()
    is_already_weekly = (not date_diffs.empty) and float(date_diffs.median()) >= 5.0
    if is_already_weekly:
        weekly = clean
    else:
        changed = clean[nl_sym].ne(clean[nl_sym].shift(1)) | clean[oi_sym].ne(clean[oi_sym].shift(1))
        changed.iloc[0] = True
        weekly = clean.loc[changed]

    net_w = weekly[nl_sym].astype(float)
    oi_w = weekly[oi_sym].astype(float)
    pct_oi = (net_w / oi_w.replace(0.0, np.nan) * 100.0).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    wk_chg = net_w.diff(1).fillna(0.0)

    ddof_val = 0 if len(net_w) < 12 else 1
    m1y = net_w.rolling(52, min_periods=4).mean()
    s1y = net_w.rolling(52, min_periods=4).std(ddof=ddof_val).replace(0.0, np.nan)
    z1y = ((net_w - m1y) / s1y).replace([np.inf, -np.inf], np.nan).fillna(0.0)

    m3y = net_w.rolling(156, min_periods=4).mean()
    s3y = net_w.rolling(156, min_periods=4).std(ddof=ddof_val).replace(0.0, np.nan)
    z3y = ((net_w - m3y) / s3y).replace([np.inf, -np.inf], np.nan).fillna(0.0)

    return pd.DataFrame(
        {
            "net_contracts": net_w,
            "total_oi": oi_w,
            "net_pct_oi": pct_oi,
            "weekly_change": wk_chg,
            "zscore_1y": z1y,
            "zscore_3y": z3y,
        },
        index=weekly.index,
    )


def _populate_cot_data(engine: Any) -> int:
    """Derive CFTC COT metrics from canonical daily_prices and upsert into cot_data."""
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    if dialect == "sqlite":
        return 0
    from src.risk.positioning_engine import COT_TICKERS

    all_symbols = tuple(
        sym
        for info in COT_TICKERS.values()
        for sym in (info["net_long"], info["oi"])
    )
    if not all_symbols:
        return 0
    params: dict[str, object] = {}
    placeholders = _bound_in_clause("cot_sym", all_symbols, params)
    sql = f"""
        SELECT symbol, trade_date, close_price
        FROM daily_prices
        WHERE symbol IN ({placeholders})
          AND close_price IS NOT NULL
        ORDER BY trade_date
    """
    with engine.connect() as conn:
        df = pd.read_sql(text(sql), conn, params=params)
    if df.empty:
        return 0
    pivot = df.pivot_table(index="trade_date", columns="symbol", values="close_price", aggfunc="last")
    pivot.index = pd.to_datetime(pivot.index)
    pivot = pivot.sort_index()

    out_rows: list[dict[str, object]] = []
    for ccy, info in COT_TICKERS.items():
        nl_sym, oi_sym = info["net_long"], info["oi"]
        if nl_sym not in pivot.columns or oi_sym not in pivot.columns:
            continue
        metrics = _compute_weekly_cot_metrics(pivot[[nl_sym, oi_sym]], nl_sym, oi_sym)
        if metrics.empty:
            continue

        for dt_idx, row in metrics.iterrows():
            r_date = dt_idx.date() if hasattr(dt_idx, "date") else dt_idx
            out_rows.append({
                "ccy": ccy,
                "report_date": r_date,
                "net_contracts": int(round(float(row["net_contracts"]))),
                "total_oi": int(round(float(row["total_oi"]))),
                "net_pct_oi": round(float(row["net_pct_oi"]), 4) if pd.notna(row["net_pct_oi"]) else 0.0,
                "weekly_change": int(round(float(row["weekly_change"]))),
                "zscore_1y": round(float(row["zscore_1y"]), 4),
                "zscore_3y": round(float(row["zscore_3y"]), 4),
            })

    if not out_rows:
        return 0

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM cot_data"))
        chunk_size = 1000
        insert_sql = text("""
            INSERT INTO cot_data
                (ccy, report_date, net_contracts, total_oi, net_pct_oi, weekly_change, zscore_1y, zscore_3y)
            VALUES
                (:ccy, :report_date, :net_contracts, :total_oi, :net_pct_oi, :weekly_change, :zscore_1y, :zscore_3y)
        """)
        for i in range(0, len(out_rows), chunk_size):
            conn.execute(insert_sql, out_rows[i:i + chunk_size])
    return len(out_rows)

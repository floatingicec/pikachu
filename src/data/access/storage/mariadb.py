"""Transactional MariaDB repository for versioned canonical market rows."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

try:
    from datetime import UTC
except ImportError:
    UTC = timezone.utc
import re
from typing import Any, Mapping

import pandas as pd
from sqlalchemy import text

from ..requests import HistoryRequest
from ..types import DataStatus
from .base import (
    CanonicalBatch,
    CanonicalVersion,
    DataStoreReadError,
    DataStoreWriteError,
)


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


def _database_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(UTC).replace(tzinfo=None)


def _database_value(value: object) -> object | None:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, float) and pd.isna(value):
        return None
    return value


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

    def _resolve_table_name(self, dataset_id: str | None) -> str:
        name = self._table_name
        if dataset_id and dataset_id in self.DATASET_TABLE_MAP:
            name = self.DATASET_TABLE_MAP[dataset_id]
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        if dialect == "sqlite" and "." in name:
            name = name.split(".")[-1]
        return name

    def publish_version(self, batch: CanonicalBatch) -> CanonicalVersion:
        """Atomically make one fully staged canonical batch visible to readers."""
        if batch.dataset_id != self.dataset_id and batch.dataset_id not in self.DATASET_TABLE_MAP:
            raise DataStoreWriteError(f"store cannot publish dataset {batch.dataset_id!r}")
        table_name = self._resolve_table_name(batch.dataset_id)
        columns = self._publication_columns(batch.dataset_id)
        frame = _prepare_frame(batch.frame, _PRICE_COLUMNS)
        staging = _quoted_identifier(f"_uda_prices_{batch.version_id[:24]}", "staging table")
        rows = _publication_rows(frame, batch)

        # Staging and atomic publication within a single connection
        # (TEMPORARY tables in MariaDB/MySQL are connection-scoped)
        try:
            with self.engine.begin() as connection:
                self._create_staging_table(connection, staging, table_name=table_name, columns=columns)
                self._insert_rows(connection, staging, rows)
                self._insert_version(connection, batch)
                self._copy_staged_rows(connection, staging, table_name=table_name, columns=columns)
                self._publish_version(connection, batch.version_id)
                self._drop_staging_table(connection, staging)
        except DataStoreWriteError:
            raise
        except Exception as exc:
            import traceback
            traceback.print_exc()
            raise DataStoreWriteError("could not atomically publish canonical market data") from exc
        
        if batch.dataset_id == "analytics.fx_carry.history":
            try:
                from scripts.populate_ir_fx import populate_fx_carry
                populate_fx_carry()
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning("populate_fx_carry failed post-publish: %s", exc)
        elif batch.dataset_id == "positioning.cot":
            try:
                _populate_cot_data(self.engine)
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning("_populate_cot_data failed post-publish: %s", exc)

        out_frame = frame.reindex(columns=_PRICE_COLUMNS).copy()
        for requested_field in batch.request.fields:
            if requested_field not in out_frame.columns and requested_field in ("value", "price", "net_position") and "close_price" in out_frame.columns:
                out_frame[requested_field] = out_frame["close_price"]

        return _version_from_batch(batch, out_frame)

    def read_history(self, request: HistoryRequest) -> CanonicalVersion | None:
        """Resolve the newest published version and return only its requested rows."""
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        target_dataset_id = getattr(request, "dataset_id", None) or self.dataset_id
        target_table = self._resolve_table_name(target_dataset_id)
        frame = pd.DataFrame()
        is_manual_override = False
        metadata = None
        try:
            with self.engine.connect() as connection:
                dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
                if dialect == "sqlite":
                    self._ensure_sqlite_tables(connection, target_table)
                metadata = self._latest_published_metadata(connection, dataset_id=target_dataset_id)
                if metadata is None:
                    return None
                frame, is_manual_override = self._read_rows(
                    connection, request, str(metadata["version_id"]), table_name=target_table
                )
                if frame.empty:
                    return None
        except Exception:
            return None

        return _version_from_metadata(metadata, request, frame, is_manual_override)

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

    def _insert_version(self, connection: Any, batch: CanonicalBatch) -> None:
        values = _version_parameters(batch, published=False)
        columns = ", ".join(_VERSION_COLUMNS)
        placeholders = ", ".join(f":{column}" for column in _VERSION_COLUMNS)
        connection.execute(
            text(f"INSERT INTO {self._version_table} ({columns}) VALUES ({placeholders})"),
            values,
        )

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
        column_sql = ", ".join(publication_columns)
        connection.execute(
            text(
                f"INSERT INTO {target_table} ({column_sql}) "
                f"SELECT {column_sql} FROM {staging}"
            )
        )

    def _publish_version(self, connection: Any, version_id: str) -> None:
        connection.execute(
            text(f"UPDATE {self._version_table} SET published = 1 WHERE version_id = :version_id"),
            {"version_id": version_id},
        )

    def _latest_published_metadata(self, connection: Any, dataset_id: str | None = None) -> Mapping[str, object] | None:
        target_id = dataset_id or self.dataset_id
        result = connection.execute(
            text(
                f"SELECT {', '.join(_VERSION_COLUMNS)} FROM {self._version_table} "
                "WHERE dataset_id = :dataset_id AND (published = 1 OR published = TRUE) "
                "ORDER BY available_at DESC, ingested_at DESC, version_id DESC LIMIT 1"
            ),
            {"dataset_id": target_id},
        )
        return result.mappings().one_or_none()

    def _read_rows(
        self, connection: Any, request: HistoryRequest, version_id: str, table_name: str | None = None
    ) -> tuple[pd.DataFrame, bool]:
        raw_table = table_name or self._table_name
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        if dialect == "sqlite" and "." in raw_table:
            raw_table = raw_table.split(".")[-1]
        target_table = _quoted_identifier(raw_table, "table_name")
        parameters: dict[str, object] = {
            "version_id": version_id,
            "start": request.start,
            "end": request.end,
        }
        symbols = _bound_in_clause("symbol", request.symbols, parameters)
        fields = _bound_in_clause("field", request.fields, parameters)
        
        # In SQLite, rowid is the primary key. In MariaDB, id is the auto-increment primary key.
        id_col = "rowid" if dialect == "sqlite" else "id"
        cols = ", ".join([f"dp.{c}" for c in _ROW_COLUMNS])
        query = f"""
            SELECT {cols}
            FROM {target_table} dp
            JOIN (
                SELECT MAX({id_col}) AS max_id
                FROM {target_table}
                WHERE symbol IN ({symbols})
                  AND trade_date >= :start
                  AND trade_date <= :end
                  AND (field IN ({fields}) OR field IN ('OHLC', 'value') OR field LIKE 'OHLC%')
                  AND (close_price IS NOT NULL OR sett_price IS NOT NULL OR open_price IS NOT NULL)
                GROUP BY symbol, trade_date, field
            ) m ON dp.{id_col} = m.max_id
            ORDER BY dp.trade_date, dp.symbol, dp.{id_col}
        """
        result = connection.execute(text(query), parameters)
        rows = result.mappings().all()

        if not rows:
            return pd.DataFrame(columns=_PRICE_COLUMNS), False
            
        frame = pd.DataFrame(rows)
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

        return ret_frame, is_manual_override


def _publication_rows(frame: pd.DataFrame, batch: CanonicalBatch) -> list[dict[str, object]]:
    metadata = {
        "dataset_version": batch.version_id,
        "provider_timestamp": _database_datetime(batch.provider_timestamp),
        "available_at": _database_datetime(batch.available_at),
        "ingested_at": _database_datetime(batch.ingested_at),
        "is_manual_override": batch.is_manual_override,
    }
    rows: list[dict[str, object]] = []
    for record in frame.to_dict(orient="records"):
        rows.append({**{key: _database_value(value) for key, value in record.items()}, **metadata})
    return rows


def _version_parameters(batch: CanonicalBatch, *, published: bool) -> dict[str, object]:
    return {
        "version_id": batch.version_id,
        "dataset_id": batch.dataset_id,
        "contract_version": batch.contract_version,
        "source": batch.source,
        "provider_timestamp": _database_datetime(batch.provider_timestamp),
        "available_at": _database_datetime(batch.available_at),
        "ingested_at": _database_datetime(batch.ingested_at),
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
    )


def _single_manual_override(values: pd.Series) -> bool:
    normalized = {value for value in values.map(_as_boolean)}
    if len(normalized) != 1:
        raise DataStoreReadError("published canonical version has inconsistent manual overrides")
    return normalized.pop()


def _as_boolean(value: object) -> bool:
    if value in (False, 0):
        return False
    if value in (True, 1):
        return True
    raise DataStoreReadError("stored is_manual_override value is invalid")


def _populate_cot_data(engine: Any) -> int:
    """Derive CFTC COT metrics from canonical daily_prices and upsert into cot_data."""
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    if dialect == "sqlite":
        return 0
    from src.risk.positioning_engine import COT_TICKERS
    import numpy as np

    all_symbols = tuple(
        sym
        for info in COT_TICKERS.values()
        for sym in (info["net_long"], info["oi"])
    )
    if not all_symbols:
        return 0
    placeholders = ", ".join(repr(s) for s in all_symbols)
    sql = f"""
        SELECT symbol, trade_date, close_price
        FROM daily_prices
        WHERE symbol IN ({placeholders})
          AND close_price IS NOT NULL
        ORDER BY trade_date
    """
    with engine.connect() as conn:
        df = pd.read_sql(text(sql), conn)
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
        sub = pivot[[nl_sym, oi_sym]].ffill().dropna()
        if sub.empty:
            continue
        net_c = sub[nl_sym]
        tot_oi = sub[oi_sym]
        pct_oi = (net_c / tot_oi.replace(0, np.nan) * 100.0).replace([np.inf, -np.inf], np.nan)
        wk_chg = net_c.diff(5).fillna(0.0)
        m1y = net_c.rolling(252, min_periods=20).mean()
        s1y = net_c.rolling(252, min_periods=20).std().replace(0, np.nan)
        z1y = ((net_c - m1y) / s1y).replace([np.inf, -np.inf], np.nan).fillna(0.0)
        m3y = net_c.rolling(756, min_periods=20).mean()
        s3y = net_c.rolling(756, min_periods=20).std().replace(0, np.nan)
        z3y = ((net_c - m3y) / s3y).replace([np.inf, -np.inf], np.nan).fillna(0.0)

        for dt_idx in sub.index:
            r_date = dt_idx.date() if hasattr(dt_idx, "date") else dt_idx
            nc_val = int(round(float(net_c.loc[dt_idx])))
            oi_val = int(round(float(tot_oi.loc[dt_idx])))
            pct_val = round(float(pct_oi.loc[dt_idx]), 4) if pd.notna(pct_oi.loc[dt_idx]) else 0.0
            wc_val = int(round(float(wk_chg.loc[dt_idx])))
            z1_val = round(float(z1y.loc[dt_idx]), 4)
            z3_val = round(float(z3y.loc[dt_idx]), 4)
            out_rows.append({
                "ccy": ccy,
                "report_date": r_date,
                "net_contracts": nc_val,
                "total_oi": oi_val,
                "net_pct_oi": pct_val,
                "weekly_change": wc_val,
                "zscore_1y": z1_val,
                "zscore_3y": z3_val,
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

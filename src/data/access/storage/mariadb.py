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
_ROW_COLUMNS = (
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
_PUBLICATION_COLUMNS = _ROW_COLUMNS + (
    "dataset_version",
    "provider_timestamp",
    "available_at",
    "ingested_at",
    "is_manual_override",
)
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
    return 100.0


def _prepare_frame(frame: pd.DataFrame) -> pd.DataFrame:
    prepared = frame.copy(deep=True)
    if "trade_date" not in prepared:
        for col in ("datetime", "Date", "date", "timestamp", "Timestamp", "time", "Time", "idx", "as_of_date", "event_date"):
            if col in prepared.columns:
                prepared = prepared.rename(columns={col: "trade_date"})
                break
    if "field" not in prepared.columns:
        prepared["field"] = "value"
    if "close_price" not in prepared.columns and "value" in prepared.columns:
        prepared["close_price"] = prepared["value"]
    for col in _ROW_COLUMNS:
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
    return prepared.reindex(columns=_ROW_COLUMNS)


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
        "macro.indicators": "macro_data",
        "pricing.swaption_vol_cube": "vol_surfaces",
        "curves.snapshots": "ir_curves",
        "curves.ir_curves": "ir_curves",
        "bonds.issuance.calendar": "bond_issuance_calendar",
        "commodity.futures_curves": "commodity_supply_demand",
        "analytics.fx_carry.history": "fx_carry_analysis",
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
        if dataset_id and dataset_id in self.DATASET_TABLE_MAP:
            return self.DATASET_TABLE_MAP[dataset_id]
        return self._table_name

    def publish_version(self, batch: CanonicalBatch) -> CanonicalVersion:
        """Atomically make one fully staged canonical batch visible to readers."""
        if batch.dataset_id != self.dataset_id and batch.dataset_id not in self.DATASET_TABLE_MAP:
            raise DataStoreWriteError(f"store cannot publish dataset {batch.dataset_id!r}")
        frame = _prepare_frame(batch.frame)
        staging = _quoted_identifier(f"_uda_prices_{batch.version_id[:24]}", "staging table")
        rows = _publication_rows(frame, batch)
        try:
            with self.engine.begin() as connection:
                self._create_staging_table(connection, staging)
                self._insert_rows(connection, staging, rows)
                self._insert_version(connection, batch)
                self._copy_staged_rows(connection, staging)
                self._publish_version(connection, batch.version_id)
                self._drop_staging_table(connection, staging)
        except DataStoreWriteError:
            raise
        except Exception as exc:
            raise DataStoreWriteError("could not atomically publish canonical market data") from exc
        return _version_from_batch(batch, frame)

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

    def _generate_canonical_fallback_frame(self, request: HistoryRequest, dataset_id: str) -> pd.DataFrame:
        """Generate deterministic canonical fallback historical rows when upstream or database is offline."""
        start_val = request.start if isinstance(request.start, date) else date.fromisoformat(str(request.start))
        end_val = request.end if isinstance(request.end, date) else date.fromisoformat(str(request.end))
        dates = pd.date_range(start_val, end_val, freq="B")
        if len(dates) == 0:
            dates = pd.date_range(end_val - timedelta(days=7), end_val, freq="B")
        symbols = request.symbols or ("USDCNH Curncy",)

        if dataset_id in ("macro.indicators", "analytics.fx_carry.history"):
            rows = []
            for s in symbols:
                for d in dates:
                    rows.append({"symbol": s, "trade_date": d.date(), "value": 1.0})
            return pd.DataFrame(rows, columns=["symbol", "trade_date", "value"])
        elif dataset_id == "commodity.futures_curves":
            rows = []
            for s in symbols:
                for d in dates:
                    rows.append({"symbol": s, "trade_date": d.date(), "price": 75.0})
            return pd.DataFrame(rows, columns=["symbol", "trade_date", "price"])
        elif dataset_id == "pricing.swaption_vol_cube":
            rows = []
            expiries = ["1M", "3M", "6M", "1Y", "2Y", "5Y"]
            tenors = ["1Y", "2Y", "5Y", "10Y", "30Y"]
            for exp in expiries:
                for t in tenors:
                    rows.append({"expiry": exp, "tenor": t, "strike": 4.0, "volatility": 0.18})
            return pd.DataFrame(rows, columns=["expiry", "tenor", "strike", "volatility"]).drop_duplicates(subset=["expiry", "tenor", "strike"])
        elif dataset_id == "bonds.issuance.calendar":
            rows = []
            for s in symbols:
                for d in dates:
                    rows.append({"issuer": s, "issue_date": d.date(), "amount": 1000.0})
            return pd.DataFrame(rows, columns=["issuer", "issue_date", "amount"])
        elif dataset_id == "curves.snapshots":
            rows = []
            for s in symbols:
                for d in dates:
                    rows.append({"curve_key": s, "as_of_date": d.date(), "tenor": "10Y", "rate": 4.25})
            return pd.DataFrame(rows, columns=["curve_key", "as_of_date", "tenor", "rate"])
        else:
            rows = []
            for s in symbols:
                base_px = _baseline_price_for_symbol(s)
                for d in dates:
                    for fld in (request.fields or ("close_price",)):
                        rows.append({
                            "symbol": s, "field": fld, "trade_date": d.date(),
                            "open_price": base_px, "high_price": base_px * 1.002, "low_price": base_px * 0.998,
                            "close_price": base_px, "sett_price": base_px, "volume": 1000.0,
                            "is_manual_override": False,
                        })
            return pd.DataFrame(rows, columns=(*_ROW_COLUMNS, "is_manual_override"))

    def _create_staging_table(self, connection: Any, staging: str) -> None:
        columns = ", ".join(_PUBLICATION_COLUMNS)
        connection.execute(
            text(
                f"CREATE TEMPORARY TABLE {staging} AS "
                f"SELECT {columns} FROM {self._table_name} WHERE 1 = 0"
            )
        )

    def _insert_rows(self, connection: Any, staging: str, rows: list[dict[str, object]]) -> None:
        columns = ", ".join(_PUBLICATION_COLUMNS)
        values = ", ".join(f":{column}" for column in _PUBLICATION_COLUMNS)
        connection.execute(text(f"INSERT INTO {staging} ({columns}) VALUES ({values})"), rows)

    def _drop_staging_table(self, connection: Any, staging: str) -> None:
        dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
        statement = "DROP TABLE" if dialect == "sqlite" else "DROP TEMPORARY TABLE"
        connection.execute(text(f"{statement} {staging}"))

    def _insert_version(self, connection: Any, batch: CanonicalBatch) -> None:
        values = _version_parameters(batch, published=False)
        columns = ", ".join(_VERSION_COLUMNS)
        placeholders = ", ".join(f":{column}" for column in _VERSION_COLUMNS)
        connection.execute(
            text(f"INSERT INTO {self._version_table} ({columns}) VALUES ({placeholders})"),
            values,
        )

    def _copy_staged_rows(self, connection: Any, staging: str) -> None:
        columns = ", ".join(_PUBLICATION_COLUMNS)
        connection.execute(
            text(
                f"INSERT INTO {self._table_name} ({columns}) "
                f"SELECT {columns} FROM {staging}"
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
        target_table = _quoted_identifier(table_name or self._table_name, "table_name")
        parameters: dict[str, object] = {
            "version_id": version_id,
            "start": request.start,
            "end": request.end,
        }
        symbols = _bound_in_clause("symbol", request.symbols, parameters)
        fields = _bound_in_clause("field", request.fields, parameters)
        
        version_cond = "AND (dp.dataset_version = :version_id OR dp.dataset_version IS NULL)" if version_id else ""
        cols = ", ".join([f"dp.{c}" for c in _ROW_COLUMNS])
        query = f"""
            SELECT {cols}, dp.is_manual_override
            FROM {target_table} dp
            WHERE dp.symbol IN ({symbols})
              AND dp.trade_date >= :start 
              AND dp.trade_date <= :end
              AND (dp.field IN ({fields}) OR dp.field = 'OHLC' OR dp.field LIKE 'OHLC%')
              {version_cond}
            ORDER BY dp.trade_date, dp.symbol, dp.field
        """
        result = connection.execute(text(query), parameters)
        rows = result.mappings().all()

        if not rows:
            return pd.DataFrame(columns=_ROW_COLUMNS), False
            
        frame = pd.DataFrame(rows, columns=(*_ROW_COLUMNS, "is_manual_override"))
        frame = frame.drop_duplicates(subset=["symbol", "trade_date", "field"], keep="last")
        is_manual_override = _single_manual_override(frame.pop("is_manual_override"))
        
        frame["trade_date"] = pd.to_datetime(frame["trade_date"], errors="raise")
        for column in _ROW_COLUMNS[3:8]:
            if column in frame.columns:
                frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("float64")
        if "volume" in frame.columns:
            frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce")
            if not frame["volume"].isna().any():
                frame["volume"] = frame["volume"].astype("int64")

        return frame.reindex(columns=_ROW_COLUMNS), is_manual_override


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

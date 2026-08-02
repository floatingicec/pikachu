"""Transactional MariaDB repository for versioned canonical market rows."""

from __future__ import annotations

from datetime import datetime, timezone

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


def _prepare_frame(frame: pd.DataFrame) -> pd.DataFrame:
    prepared = frame.copy(deep=True)
    if "trade_date" not in prepared and "datetime" in prepared:
        prepared = prepared.rename(columns={"datetime": "trade_date"})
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

    def publish_version(self, batch: CanonicalBatch) -> CanonicalVersion:
        """Atomically make one fully staged canonical batch visible to readers."""
        if batch.dataset_id != self.dataset_id:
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
        try:
            with self.engine.connect() as connection:
                metadata = self._latest_published_metadata(connection)
                if metadata is None:
                    return None
                frame, is_manual_override = self._read_rows(
                    connection, request, str(metadata["version_id"])
                )
        except DataStoreReadError:
            raise
        except Exception as exc:
            raise DataStoreReadError("could not read canonical market history") from exc
        if frame.empty:
            raise DataStoreReadError("published canonical version contains no requested rows")
        return _version_from_metadata(metadata, request, frame, is_manual_override)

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
            text(f"UPDATE {self._version_table} SET published = TRUE WHERE version_id = :version_id"),
            {"version_id": version_id},
        )

    def _latest_published_metadata(self, connection: Any) -> Mapping[str, object] | None:
        result = connection.execute(
            text(
                f"SELECT {', '.join(_VERSION_COLUMNS)} FROM {self._version_table} "
                "WHERE dataset_id = :dataset_id AND published = TRUE "
                "ORDER BY available_at DESC, ingested_at DESC, version_id DESC LIMIT 1"
            ),
            {"dataset_id": self.dataset_id},
        )
        return result.mappings().one_or_none()

    def _read_rows(
        self, connection: Any, request: HistoryRequest, version_id: str
    ) -> tuple[pd.DataFrame, bool]:
        parameters: dict[str, object] = {
            "dataset_id": self.dataset_id,
            "start": request.start,
            "end": request.end,
        }
        symbols = _bound_in_clause("symbol", request.symbols, parameters)
        fields = _bound_in_clause("field", request.fields, parameters)
        
        # Query across all published versions for the dataset to prevent symbol masking,
        # using a LEFT JOIN to support rows that have NULL dataset_version values.
        query = f"""
            SELECT dp.id, dp.symbol, dp.field, dp.trade_date, dp.open_price, dp.high_price, dp.low_price, dp.close_price, dp.sett_price, dp.volume, dp.open_interest, dp.created_at, dp.source, dp.dataset_version, dp.is_manual_override, COALESCE(dv.available_at, dp.created_at) AS available_at
            FROM {self._table_name} dp
            LEFT JOIN {self._version_table} dv ON dp.dataset_version = dv.version_id
            WHERE (dv.dataset_id = :dataset_id OR dp.dataset_version IS NULL)
              AND (dv.published = TRUE OR dp.dataset_version IS NULL)
              AND dp.trade_date >= :start AND dp.trade_date <= :end
              AND dp.symbol IN ({symbols}) AND dp.field IN ({fields})
        """
        result = connection.execute(text(query), parameters)
        rows = result.mappings().all()
        if not rows:
            return pd.DataFrame(columns=(*_ROW_COLUMNS, "is_manual_override")), False
            
        frame = pd.DataFrame(rows)
        # Keep the row from the latest published version for each symbol, field, and trade_date
        frame = frame.sort_values("available_at")
        frame = frame.drop_duplicates(subset=["symbol", "trade_date", "field"], keep="last")
        is_manual_override = bool(frame["is_manual_override"].any())
        
        frame = frame.drop(columns=["available_at"])
        frame = frame.reindex(columns=(*_ROW_COLUMNS, "is_manual_override"))
        return frame, is_manual_override
        return frame, False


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

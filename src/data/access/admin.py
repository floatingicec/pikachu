"""Admin service for quality reports, dataset browsing, refresh jobs, and audited edits."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re
from typing import TYPE_CHECKING, Callable, Mapping, Protocol, Sequence, TypeVar

from sqlalchemy import text

if TYPE_CHECKING:
    import pandas as pd
    from sqlalchemy.engine import Engine
    from .quality.models import DataIssue, ValidationReport
    from .requests import (
        CurveSnapshotPublishRequest,
        EditRequest,
        RefreshRequest,
        TableBrowseRequest,
    )
    from .types import DatasetPublishResult, EditResult, RefreshJobResult

from .types import DataResult, DataStatus, DataWarning


T = TypeVar("T")


class _StoreAdapter(Protocol):
    def apply_edit(self, request: EditRequest, previous_version: str) -> EditResult: ...
    def browse(self, request: TableBrowseRequest) -> pd.DataFrame: ...
    def databases(self) -> tuple[str, ...]: ...
    def tables(self, database: str) -> tuple[str, ...]: ...
    def table_info(self, database: str, table: str) -> pd.DataFrame: ...
    def row_count(self, database: str, table: str) -> int: ...
    def publish_curve_snapshot(
        self,
        request: CurveSnapshotPublishRequest,
    ) -> DatasetPublishResult: ...
    def get_latest_published_version(self, dataset_id: str) -> str | None: ...


class _AlertAdapter(Protocol):
    def get_quality_report(self, dataset_id: str | None = None) -> ValidationReport: ...
    def acknowledge_issue(self, issue_id: str, actor: str) -> DataIssue: ...
    def resolve_stale_issues(
        self,
        max_age_hours: float = 24.0,
        *,
        dataset_id: str | None = None,
        resolved_at: datetime | None = None,
    ) -> int: ...


class _QueryAdapter(Protocol):
    def refresh(self, request: RefreshRequest) -> RefreshJobResult: ...


class AdminService:
    """Provides administrative operations for Data Hub maintenance and auditing."""

    def __init__(
        self,
        store: _StoreAdapter,
        alerts: _AlertAdapter,
        query: _QueryAdapter,
        watchdog: object | None = None,
        quota_governor: object | None = None,
    ) -> None:
        self._store = store
        self._alerts = alerts
        self._query = query
        self._watchdog = watchdog
        self._quota_governor = quota_governor

    def bloomberg_quota_status(self):
        """Return live Bloomberg daily hit and monthly unique-security quota utilization."""
        if self._quota_governor is not None and callable(getattr(self._quota_governor, "status", None)):
            return self._quota_governor.status()  # type: ignore[attr-defined]
        from .providers.bbg_quota import get_bloomberg_quota_governor
        return get_bloomberg_quota_governor().status()

    def watchdog_status(self):
        """Return live status and recent sweep history from ProactiveDataWatchdog."""
        if self._watchdog is None:
            return None
        return self._watchdog.status()  # type: ignore[attr-defined]

    def run_watchdog_sweep(self, tier: str = "tier1"):
        """Trigger an immediate non-overlapping Tier 1 or Tier 2 watchdog sweep."""
        if self._watchdog is None:
            raise RuntimeError("ProactiveDataWatchdog is not configured on AdminService")
        return self._watchdog.run_sweep(tier=tier)  # type: ignore[attr-defined]

    def start_watchdog(self) -> bool:
        """Start the background proactive watchdog daemon if configured."""
        if self._watchdog is None:
            return False
        return bool(self._watchdog.start_daemon())  # type: ignore[attr-defined]

    def stop_watchdog(self) -> None:
        """Stop the background proactive watchdog daemon if running."""
        if self._watchdog is not None:
            self._watchdog.stop_daemon()  # type: ignore[attr-defined]

    def quality_report(self, dataset_id: str | None = None) -> ValidationReport:
        """Return the current quality report and active issues."""
        return self._alerts.get_quality_report(dataset_id)

    def acknowledge_issue(self, issue_id: str, actor: str) -> DataIssue:
        """Record an explicit acknowledgement of an active quality issue."""
        return self._alerts.acknowledge_issue(issue_id, actor)

    def resolve_stale_alerts(
        self,
        max_age_hours: float = 24.0,
        *,
        dataset_id: str | None = None,
    ) -> int:
        """Resolve open alerts older than ``max_age_hours`` without deleting history."""
        return int(
            self._alerts.resolve_stale_issues(
                max_age_hours=max_age_hours,
                dataset_id=dataset_id,
            )
        )

    def refresh(
        self,
        request: RefreshRequest | None = None,
        *,
        dataset_id: str | None = None,
        symbols: Sequence[str] = (),
        force: bool = False,
    ) -> RefreshJobResult:
        """Trigger an on-demand provider refresh job."""
        from .requests import RefreshRequest

        if request is None:
            if dataset_id is None:
                raise TypeError("dataset_id is required when request is omitted")
            request = RefreshRequest(
                dataset_id=dataset_id,
                symbols=tuple(symbols),
                force=force,
            )
        return self._query.refresh(request)

    def browse(
        self,
        request: TableBrowseRequest | None = None,
        *,
        database: str = "main",
        table: str = "",
        columns: Sequence[str] = (),
        filters: Mapping[str, object] | None = None,
        limit: int = 100,
        offset: int = 0,
        order_by: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        """Query canonical or raw operational data for administrative browsing."""
        from .requests import TableBrowseRequest

        if request is None:
            request = TableBrowseRequest(
                database=database,
                table=table,
                columns=tuple(columns),
                filters=filters or {},
                limit=limit,
                offset=offset,
                order_by=order_by,
            )
        return _admin_read(
            dataset_id=f"admin.table.{request.database}.{request.table}",
            read=lambda: self._store.browse(request),
        )

    def databases(self) -> DataResult[tuple[str, ...]]:
        """Return databases visible to the configured read-only admin account."""
        return _admin_read(dataset_id="admin.databases", read=self._store.databases)

    def tables(self, database: str) -> DataResult[tuple[str, ...]]:
        """Return tables for a validated database identifier."""
        return _admin_read(
            dataset_id=f"admin.tables.{database}",
            read=lambda: self._store.tables(database),
        )

    def table_info(self, database: str, table: str) -> DataResult[pd.DataFrame]:
        """Return column metadata for a validated table."""
        return _admin_read(
            dataset_id=f"admin.table_info.{database}.{table}",
            read=lambda: self._store.table_info(database, table),
        )

    def row_count(self, database: str, table: str) -> DataResult[int]:
        """Return an exact row count for a validated table."""
        return _admin_read(
            dataset_id=f"admin.row_count.{database}.{table}",
            read=lambda: self._store.row_count(database, table),
            empty_is_unavailable=False,
        )

    def publish_curve_snapshot(
        self,
        request: CurveSnapshotPublishRequest,
    ) -> DatasetPublishResult:
        """Publish one validated derived curve snapshot."""
        return self._store.publish_curve_snapshot(request)

    def edit(self, request: EditRequest) -> EditResult:
        """Apply an audited manual correction, producing a new published version."""
        previous_version = self._store.get_latest_published_version(request.dataset_id) or "v0"
        return self._store.apply_edit(request, previous_version)


class SQLAdminRepository:
    """Bounded Data Hub browsing without publishing an engine to callers."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def browse(self, request: TableBrowseRequest) -> pd.DataFrame:
        import pandas as pd

        database = _identifier(request.database, "database")
        table = _identifier(request.table, "table")
        columns = ", ".join(
            _identifier(column, "column") for column in request.columns
        ) or "*"
        params: dict[str, object] = {
            "limit": request.limit,
            "offset": request.offset,
        }
        conditions: list[str] = []
        for index, (filter_key, value) in enumerate(request.filters.items()):
            column, operator = _filter_expression(filter_key)
            parameter = f"filter_{index}"
            conditions.append(f"{column} {operator} :{parameter}")
            params[parameter] = value
        where_clause = " WHERE " + " AND ".join(conditions) if conditions else ""
        order_clause = _order_by_clause(request.order_by)
        statement = text(
            f"SELECT {columns} FROM {database}.{table}"
            f"{where_clause}{order_clause} LIMIT :limit OFFSET :offset"
        )
        return pd.read_sql(statement, self._engine, params=params)

    def databases(self) -> tuple[str, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(text("SHOW DATABASES")).fetchall()
        return tuple(str(row[0]) for row in rows)

    def tables(self, database: str) -> tuple[str, ...]:
        database = _identifier(database, "database")
        with self._engine.connect() as connection:
            rows = connection.execute(text(f"SHOW TABLES FROM {database}")).fetchall()
        return tuple(str(row[0]) for row in rows)

    def table_info(self, database: str, table: str) -> pd.DataFrame:
        import pandas as pd

        database = _identifier(database, "database")
        table = _identifier(table, "table")
        return pd.read_sql(text(f"DESCRIBE {database}.{table}"), self._engine)

    def row_count(self, database: str, table: str) -> int:
        database = _identifier(database, "database")
        table = _identifier(table, "table")
        with self._engine.connect() as connection:
            value = connection.execute(
                text(f"SELECT COUNT(*) FROM {database}.{table}")
            ).scalar_one()
        return int(value)

    def get_latest_published_version(self, dataset_id: str) -> str | None:
        with self._engine.connect() as connection:
            value = connection.execute(
                text(
                    """
                    SELECT version_id
                    FROM dataset_versions
                    WHERE dataset_id = :dataset_id AND published = TRUE
                    ORDER BY ingested_at DESC
                    LIMIT 1
                    """
                ),
                {"dataset_id": dataset_id},
            ).scalar_one_or_none()
        return None if value is None else str(value)

    def publish_curve_snapshot(
        self,
        request: CurveSnapshotPublishRequest,
    ) -> DatasetPublishResult:
        from .types import DatasetPublishResult

        published_at = datetime.now(timezone.utc)
        with self._engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    INSERT INTO curve_objects
                        (curve_key, currency, curve_type, as_of_date, source,
                         bbg_ticker, curve_id, tenor_rates, created_at, updated_at)
                    VALUES
                        (:curve_key, :currency, :curve_type, :as_of_date, :source,
                         :bbg_ticker, :curve_id, :tenor_rates, :published_at,
                         :published_at)
                    ON DUPLICATE KEY UPDATE
                        tenor_rates = VALUES(tenor_rates),
                        source = VALUES(source),
                        bbg_ticker = VALUES(bbg_ticker),
                        updated_at = VALUES(updated_at)
                    """
                ),
                {
                    "curve_key": request.curve_key,
                    "currency": request.currency,
                    "curve_type": request.curve_type,
                    "as_of_date": request.as_of_date,
                    "source": request.source,
                    "bbg_ticker": request.bbg_ticker,
                    "curve_id": request.curve_id,
                    "tenor_rates": json.dumps(
                        dict(request.tenor_rates),
                        sort_keys=True,
                    ),
                    "published_at": published_at,
                },
            )
        from .storage.mariadb import notify_publish_listeners
        notify_publish_listeners("curves.snapshots")
        return DatasetPublishResult(
            dataset_id="curves.snapshots",
            natural_key={
                "curve_key": request.curve_key,
                "as_of_date": request.as_of_date.isoformat(),
            },
            published_at=published_at,
            records_updated=max(result.rowcount, 0),
        )

    def apply_edit(self, request: EditRequest, previous_version: str) -> EditResult:
        raise NotImplementedError(
            "No dataset-specific correction publisher is registered for "
            f"{request.dataset_id!r}"
        )


_SQL_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _identifier(value: str, label: str) -> str:
    if not isinstance(value, str) or not _SQL_IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid {label} identifier: {value!r}")
    return value


def _filter_expression(value: str) -> tuple[str, str]:
    column, separator, suffix = value.partition("__")
    column = _identifier(column, "filter column")
    if not separator:
        return column, "="
    operators = {
        "lt": "<",
        "lte": "<=",
        "gt": ">",
        "gte": ">=",
    }
    try:
        return column, operators[suffix]
    except KeyError as exc:
        raise ValueError(f"unsupported filter operator: {suffix!r}") from exc


_ORDER_BY_SEGMENT = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)(?:\s+(ASC|DESC))?$", re.IGNORECASE
)


def _order_by_clause(value: str | None) -> str:
    if not value or not value.strip():
        return ""
    validated_parts = []
    for part in value.split(","):
        part = part.strip()
        m = _ORDER_BY_SEGMENT.match(part)
        if not m:
            raise ValueError(f"invalid order_by segment: {part!r}")
        col = _identifier(m.group(1), "order_by column")
        dir_str = f" {m.group(2).upper()}" if m.group(2) else ""
        validated_parts.append(f"{col}{dir_str}")
    if not validated_parts:
        return ""
    return " ORDER BY " + ", ".join(validated_parts)


def _admin_read(
    *,
    dataset_id: str,
    read: Callable[[], T],
    empty_is_unavailable: bool = True,
) -> DataResult[T]:
    retrieved_at = datetime.now(timezone.utc)
    try:
        data = read()
    except Exception as exc:
        return _admin_unavailable(dataset_id, retrieved_at, type(exc).__name__)
    if empty_is_unavailable and (
        data is None
        or (hasattr(data, "empty") and bool(data.empty))
        or isinstance(data, tuple) and not data
    ):
        return _admin_unavailable(dataset_id, retrieved_at, "empty_result")
    return DataResult(
        data=data,
        status=DataStatus.VALID,
        source="admin",
        as_of=retrieved_at,
        retrieved_at=retrieved_at,
        coverage=1.0,
    )


def _admin_unavailable(
    dataset_id: str,
    retrieved_at: datetime,
    reason: str,
) -> DataResult[T]:
    return DataResult(
        data=None,
        status=DataStatus.UNAVAILABLE,
        source="admin",
        retrieved_at=retrieved_at,
        missing=(dataset_id,),
        warnings=(
            DataWarning(
                code="ADMIN_DATA_UNAVAILABLE",
                message=f"Required administrative data {dataset_id!r} is unavailable.",
                severity="critical",
                details={"dataset_id": dataset_id, "reason": reason},
            ),
        ),
    )


__all__ = ["AdminService", "SQLAdminRepository"]

"""Admin service for quality reports, dataset browsing, refresh jobs, and audited edits."""

from __future__ import annotations

from typing import TYPE_CHECKING, Mapping, Protocol, Sequence

if TYPE_CHECKING:
    import pandas as pd
    from .quality.models import DataIssue, ValidationReport
    from .requests import EditRequest, RefreshRequest, TableBrowseRequest
    from .types import EditResult, RefreshJobResult


class _StoreAdapter(Protocol):
    def apply_edit(self, request: EditRequest, previous_version: str) -> EditResult: ...
    def browse(self, request: TableBrowseRequest) -> pd.DataFrame: ...
    def get_latest_published_version(self, dataset_id: str) -> str | None: ...


class _AlertAdapter(Protocol):
    def get_quality_report(self, dataset_id: str | None = None) -> ValidationReport: ...
    def acknowledge_issue(self, issue_id: str, actor: str) -> DataIssue: ...


class _QueryAdapter(Protocol):
    def refresh(self, request: RefreshRequest) -> RefreshJobResult: ...


class AdminService:
    """Provides administrative operations for Data Hub maintenance and auditing."""

    def __init__(
        self,
        store: _StoreAdapter,
        alerts: _AlertAdapter,
        query: _QueryAdapter,
    ) -> None:
        self._store = store
        self._alerts = alerts
        self._query = query

    def quality_report(self, dataset_id: str | None = None) -> ValidationReport:
        """Return the current quality report and active issues."""
        return self._alerts.get_quality_report(dataset_id)

    def acknowledge_issue(self, issue_id: str, actor: str) -> DataIssue:
        """Record an explicit acknowledgement of an active quality issue."""
        return self._alerts.acknowledge_issue(issue_id, actor)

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
    ) -> pd.DataFrame:
        """Query canonical or raw operational data for administrative browsing."""
        from .requests import TableBrowseRequest

        if request is None:
            request = TableBrowseRequest(
                database=database,
                table=table,
                columns=tuple(columns),
                filters=filters or {},
                limit=limit,
            )
        return self._store.browse(request)

    def edit(self, request: EditRequest) -> EditResult:
        """Apply an audited manual correction, producing a new published version."""
        previous_version = self._store.get_latest_published_version(request.dataset_id) or "v0"
        return self._store.apply_edit(request, previous_version)


__all__ = ["AdminService"]
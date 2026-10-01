"""Tests for Data Hub admin service and namespace."""

from __future__ import annotations

from datetime import datetime, timezone
import pandas as pd
import pytest

from src.data.access import (
    DataStatus,
    EditRequest,
    EditResult,
    RefreshRequest,
    RefreshJobResult,
    TableBrowseRequest,
)
from src.data.access.admin import AdminService
from src.data.access.quality.models import DataIssue, ValidationReport


KEY = {"symbol": "SPX Index", "trade_date": "2026-07-21", "field": "close_price"}


class _MockCanonicalStore:
    def __init__(self) -> None:
        self.edits: list[EditRequest] = []

    def apply_edit(self, request: EditRequest, previous_version: str) -> EditResult:
        self.edits.append(request)
        return EditResult(
            dataset_id=request.dataset_id,
            natural_key=request.natural_key,
            previous_version=previous_version,
            new_version="v2_corrected",
            audit_id="audit_123",
            edited_at=datetime.now(timezone.utc),
            actor=request.actor,
            reason=request.reason,
        )

    def browse(self, request: TableBrowseRequest) -> pd.DataFrame:
        return pd.DataFrame([{"symbol": "SPX Index", "close_price": 6335.0}])

    def get_latest_published_version(self, dataset_id: str) -> str | None:
        return "v1_published"


class _MockAlertManager:
    def __init__(self) -> None:
        self.acknowledged: list[tuple[str, str]] = []
        now = datetime.now(timezone.utc)
        self.issue = DataIssue(
            issue_id="issue_1",
            dataset_id="market.daily_prices",
            code="MISSING_DATE",
            severity="warning",
            message="Date missing",
            symbols=("SPX Index",),
            affected_dates=("2026-07-21",),
            first_seen=now,
            last_seen=now,
            correlation_id="corr_1",
        )

    def get_quality_report(self, dataset_id: str | None = None) -> ValidationReport:
        return ValidationReport(
            status=DataStatus.DEGRADED,
            coverage=0.95,
            missing=("2026-07-21",),
            issues=(self.issue,),
        )

    def acknowledge_issue(self, issue_id: str, actor: str) -> DataIssue:
        self.acknowledged.append((issue_id, actor))
        now = datetime.now(timezone.utc)
        return DataIssue(
            issue_id=issue_id,
            dataset_id=self.issue.dataset_id,
            code=self.issue.code,
            severity=self.issue.severity,
            message=self.issue.message,
            symbols=self.issue.symbols,
            affected_dates=self.issue.affected_dates,
            first_seen=self.issue.first_seen,
            last_seen=now,
            correlation_id=self.issue.correlation_id,
            acknowledged_by=actor,
            acknowledged_at=now,
        )


class _MockQueryCoordinator:
    def __init__(self) -> None:
        self.refreshes: list[RefreshRequest] = []

    def refresh(self, request: RefreshRequest) -> RefreshJobResult:
        self.refreshes.append(request)
        now = datetime.now(timezone.utc)
        return RefreshJobResult(
            job_id="job_1",
            dataset_id=request.dataset_id,
            status="SUCCESS",
            started_at=now,
            completed_at=now,
            records_updated=10,
            message="Refreshed successfully",
        )


def test_manual_edit_creates_new_version_and_audit_record():
    store = _MockCanonicalStore()
    alerts = _MockAlertManager()
    query = _MockQueryCoordinator()
    admin = AdminService(store=store, alerts=alerts, query=query)

    request = EditRequest(
        dataset_id="market.daily_prices",
        natural_key=KEY,
        changes={"close_price": 6337.5},
        actor="pm@example.com",
        reason="Verified vendor correction",
    )

    result = admin.edit(request)

    assert result.previous_version == "v1_published"
    assert result.new_version == "v2_corrected"
    assert result.audit_id == "audit_123"
    assert len(store.edits) == 1


def test_admin_quality_report_returns_active_report():
    store = _MockCanonicalStore()
    alerts = _MockAlertManager()
    query = _MockQueryCoordinator()
    admin = AdminService(store=store, alerts=alerts, query=query)

    report = admin.quality_report("market.daily_prices")

    assert report.status is DataStatus.DEGRADED
    assert len(report.issues) == 1
    assert report.issues[0].code == "MISSING_DATE"


def test_admin_acknowledge_issue_records_actor():
    store = _MockCanonicalStore()
    alerts = _MockAlertManager()
    query = _MockQueryCoordinator()
    admin = AdminService(store=store, alerts=alerts, query=query)

    updated = admin.acknowledge_issue("issue_1", "trader@example.com")

    assert updated.acknowledged_by == "trader@example.com"
    assert alerts.acknowledged == [("issue_1", "trader@example.com")]


def test_admin_refresh_delegates_to_query_coordinator():
    store = _MockCanonicalStore()
    alerts = _MockAlertManager()
    query = _MockQueryCoordinator()
    admin = AdminService(store=store, alerts=alerts, query=query)

    job = admin.refresh(RefreshRequest(dataset_id="market.daily_prices", force=True))

    assert job.status == "SUCCESS"
    assert len(query.refreshes) == 1
    assert query.refreshes[0].dataset_id == "market.daily_prices"


def test_admin_browse_queries_canonical_store():
    store = _MockCanonicalStore()
    alerts = _MockAlertManager()
    query = _MockQueryCoordinator()
    admin = AdminService(store=store, alerts=alerts, query=query)

    result = admin.browse(
        TableBrowseRequest(database="main", table="market_daily_prices")
    )
    df = result.require_usable()

    assert isinstance(df, pd.DataFrame)
    assert not df.empty

def test_table_browse_request_order_by_validation():
    # Valid order_by clauses
    req1 = TableBrowseRequest(database="main", table="prices", order_by="id DESC")
    assert req1.order_by == "id DESC"

    req2 = TableBrowseRequest(database="main", table="prices", order_by="trade_date DESC, id DESC")
    assert req2.order_by == "trade_date DESC, id DESC"

    req3 = TableBrowseRequest(database="main", table="prices", order_by="symbol")
    assert req3.order_by == "symbol"

    req4 = TableBrowseRequest(database="main", table="prices", order_by=None)
    assert req4.order_by is None

    # Invalid order_by clauses
    with pytest.raises(ValueError):
        TableBrowseRequest(database="main", table="prices", order_by="id; DROP TABLE prices")

    with pytest.raises(ValueError):
        TableBrowseRequest(database="main", table="prices", order_by="id INVALID_DIR")


def test_sql_admin_repository_browse_with_order_by():
    from sqlalchemy import create_engine, text
    from src.data.access.admin import SQLAdminRepository

    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE market_data (id INTEGER, symbol TEXT)"))
        conn.execute(text("INSERT INTO market_data (id, symbol) VALUES (1, 'SPX')"))
        conn.execute(text("INSERT INTO market_data (id, symbol) VALUES (2, 'NDX')"))

    repo = SQLAdminRepository(engine)
    df = repo.browse(TableBrowseRequest(database="main", table="market_data", order_by="id DESC"))

    assert list(df["id"]) == [2, 1]
    assert list(df["symbol"]) == ["NDX", "SPX"]


def test_admin_browse_passes_order_by():
    captured = []

    class _CaptureStore(_MockCanonicalStore):
        def browse(self, request: TableBrowseRequest) -> pd.DataFrame:
            captured.append(request)
            return super().browse(request)

    store = _CaptureStore()
    alerts = _MockAlertManager()
    query = _MockQueryCoordinator()
    admin = AdminService(store=store, alerts=alerts, query=query)

    admin.browse(database="main", table="prices", order_by="id DESC")
    assert len(captured) == 1
    assert captured[0].order_by == "id DESC"


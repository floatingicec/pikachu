"""TDD tests for SQL-persisted quality issues and automatic gap resolution."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine

from src.data.access.quality import AlertManager, DataIssue
from src.data.access.quality.sql_alerts import SQLIssueStore


def _make_gap_issue(
    issue_id: str,
    symbols: tuple[str, ...],
    dates: tuple[str, ...],
    seen: datetime,
) -> DataIssue:
    return DataIssue(
        issue_id=issue_id,
        dataset_id="market.daily_prices",
        code="MISSING_EXPECTED_OBSERVATION",
        severity="warning",
        message="canonical data is missing expected calendar observations",
        symbols=symbols,
        affected_dates=dates,
        first_seen=seen,
        last_seen=seen,
        correlation_id="corr-1",
    )


def test_sql_issue_store_persists_coalesces_and_survives_restart(tmp_path):
    db_file = tmp_path / "alerts.sqlite"
    engine = create_engine(f"sqlite:///{db_file}")
    t0 = datetime(2026, 11, 28, 3, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(minutes=15)

    store1 = SQLIssueStore(engine)
    mgr1 = AlertManager(store1, clock=lambda: t0)

    first = _make_gap_issue("iss-1", ("EURUSD Curncy",), ("2026-11-24",), t0)
    saved1 = mgr1.record(first)
    assert saved1.issue_id == "iss-1"

    # Coalesce duplicate observation with newer timestamp
    repeat = _make_gap_issue("iss-2", ("EURUSD Curncy",), ("2026-11-24",), t1)
    saved2 = mgr1.record(repeat)
    assert saved2.issue_id == "iss-1"
    assert saved2.first_seen == t0
    assert saved2.last_seen == t1

    # Acknowledge and verify across a brand-new store/manager instance (simulated restart)
    ack = mgr1.acknowledge_issue("iss-1", actor="ops-watchdog")
    assert ack.acknowledged_by == "ops-watchdog"

    store2 = SQLIssueStore(engine)
    mgr2 = AlertManager(store2, clock=lambda: t1)
    active = mgr2.report(dataset_id="market.daily_prices")
    assert len(active) == 1
    assert active[0].issue_id == "iss-1"
    assert active[0].acknowledged_by == "ops-watchdog"


def test_resolve_symbol_gaps_marks_open_gap_issues_resolved(tmp_path):
    db_file = tmp_path / "resolve.sqlite"
    engine = create_engine(f"sqlite:///{db_file}")
    t0 = datetime(2026, 11, 28, 3, 0, tzinfo=timezone.utc)
    t_resolve = t0 + timedelta(minutes=30)

    mgr = AlertManager(SQLIssueStore(engine), clock=lambda: t_resolve)
    mgr.record(_make_gap_issue("iss-eur", ("EURUSD Curncy",), ("2026-11-24",), t0))
    mgr.record(_make_gap_issue("iss-kosp", ("KOSPI Index",), ("2026-11-24",), t0))

    resolved_count = mgr.resolve_symbol_gaps(
        "market.daily_prices",
        ("EURUSD Curncy",),
        resolved_at=t_resolve,
    )
    assert resolved_count == 1

    open_issues = mgr.report(dataset_id="market.daily_prices", include_resolved=False)
    assert len(open_issues) == 1
    assert open_issues[0].symbols == ("KOSPI Index",)

    all_issues = mgr.report(dataset_id="market.daily_prices", include_resolved=True)
    assert len(all_issues) == 2
    eur_issue = next(i for i in all_issues if i.symbols == ("EURUSD Curncy",))
    assert eur_issue.resolved_at == t_resolve

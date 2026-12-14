"""Unit tests for alert auto-resolution, stale TTL expiry, and non-daily calendar guards."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
from sqlalchemy import create_engine, text

from src.data.access.admin import AdminService, SQLAdminRepository
from src.data.access.bootstrap import _business_calendar
from src.data.access.contracts import DatasetContract, DatasetRegistry
from src.data.access.providers.base import ProviderBatch, ProviderHealth
from src.data.access.quality import AlertManager, DataIssue, QualityEngine, SQLIssueStore
from src.data.access.quality.alerts import TRANSIENT_OPERATIONAL_CODES
from src.data.access.query import QueryCoordinator
from src.data.access.requests import HistoryRequest
from src.data.access.storage.mariadb import MariaDBMarketStore
from src.data.access.storage.raw_parquet import RawParquetStore
from src.data.access.types import DataStatus
from src.data.access.watchdog import ProactiveDataWatchdog, is_non_daily_symbol

UTC = timezone.utc


def _contract() -> DatasetContract:
    return DatasetContract(
        dataset_id="market.daily_prices",
        version=1,
        canonical_fields=("close_price",),
        required_fields=("close_price",),
        natural_key=("symbol", "trade_date", "field"),
        frequency="business_daily",
        freshness_target_seconds=86400,
        maximum_usable_age_seconds=604800,
        minimum_coverage=0.95,
        duplicate_policy="reject",
        null_limits={"close_price": 0.0},
        provider_priority=("bloomberg",),
        reconciliation_tolerance_bps=5.0,
        timezone="UTC",
        manual_override_allowed=True,
    )


def _issue(
    issue_id: str,
    code: str,
    symbols: tuple[str, ...],
    last_seen: datetime,
    *,
    dataset_id: str = "market.daily_prices",
    severity: str = "warning",
) -> DataIssue:
    return DataIssue(
        issue_id=issue_id,
        dataset_id=dataset_id,
        code=code,  # type: ignore[arg-type]
        severity=severity,  # type: ignore[arg-type]
        message=f"test issue {code}",
        symbols=symbols,
        affected_dates=("2026-12-10",),
        first_seen=last_seen - timedelta(hours=1),
        last_seen=last_seen,
        correlation_id="corr-test",
    )


def test_bulk_resolve_symbols_covers_transient_codes_and_preserves_history(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'alerts.sqlite'}")
    t0 = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    t_resolve = t0 + timedelta(minutes=15)

    store = SQLIssueStore(engine)
    mgr = AlertManager(store, clock=lambda: t_resolve)

    # Record transient alerts across multiple codes + a multi-symbol alert + an unrelated non-transient code
    mgr.record(_issue("i-gap", "MISSING_EXPECTED_OBSERVATION", ("EURUSD Curncy",), t0))
    mgr.record(_issue("i-miss", "MISSING_REQUIRED_SYMBOL", ("EURUSD Curncy",), t0, severity="critical"))
    mgr.record(_issue("i-prov", "PROVIDER_REFRESH_FAILED", ("EURUSD Curncy",), t0))
    mgr.record(_issue("i-empty", "EMPTY_CANONICAL_FRAME", (), t0, severity="critical"))
    mgr.record(_issue("i-multi", "NULL_LIMIT_EXCEEDED", ("EURUSD Curncy", "USDJPY Curncy"), t0))
    mgr.record(_issue("i-other", "PROVIDER_BREAKER_OPEN", ("GBPUSD Curncy",), t0))
    mgr.record(_issue("i-unit", "UNIT_SHIFT_SUSPECTED", ("EURUSD Curncy",), t0, severity="critical"))

    assert "MISSING_EXPECTED_OBSERVATION" in TRANSIENT_OPERATIONAL_CODES
    assert "PROVIDER_REFRESH_FAILED" in TRANSIENT_OPERATIONAL_CODES

    resolved = mgr.resolve_symbols(
        "market.daily_prices",
        ("EURUSD Curncy",),
        resolved_at=t_resolve,
    )
    # Expects i-gap, i-miss, i-prov, i-empty resolved (4).
    # i-multi remains open because USDJPY Curncy is not yet in healed set;
    # i-other belongs to GBPUSD Curncy; i-unit is non-transient UNIT_SHIFT_SUSPECTED.
    assert resolved == 4

    with engine.connect() as conn:
        total_rows = conn.execute(text("SELECT COUNT(*) FROM data_quality_issues")).scalar_one()
    assert total_rows == 7  # 0 deletions

    open_ids = {iss.issue_id for iss in mgr.report(dataset_id="market.daily_prices", include_resolved=False)}
    assert open_ids == {"i-multi", "i-other", "i-unit"}

    # Healing USDJPY resolves the multi-symbol alert too
    resolved_multi = mgr.resolve_symbol_gaps(
        "market.daily_prices",
        ("EURUSD Curncy", "USDJPY Curncy"),
        resolved_at=t_resolve + timedelta(minutes=5),
    )
    assert resolved_multi == 1


def test_resolve_stale_issues_and_admin_service_non_destructive(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'stale.sqlite'}")
    now = datetime(2026, 12, 12, 14, 0, tzinfo=UTC)
    stale_ts = now - timedelta(hours=30)
    fresh_ts = now - timedelta(hours=2)

    store = SQLIssueStore(engine)
    mgr = AlertManager(store, clock=lambda: now)
    mgr.record(_issue("i-stale-1", "MISSING_EXPECTED_OBSERVATION", ("AUDUSD Curncy",), stale_ts))
    mgr.record(_issue("i-stale-2", "DATA_UNAVAILABLE", ("NZDUSD Curncy",), stale_ts, dataset_id="macro.indicators"))
    mgr.record(_issue("i-fresh", "PROVIDER_REFRESH_FAILED", ("USDJPY Curncy",), fresh_ts))

    admin = AdminService(
        store=SQLAdminRepository(engine),
        alerts=mgr,
        query=SimpleNamespace(refresh=lambda req: None),
    )
    count = admin.resolve_stale_alerts(max_age_hours=24.0)
    assert count == 2

    with engine.connect() as conn:
        total_rows = conn.execute(text("SELECT COUNT(*) FROM data_quality_issues")).scalar_one()
    assert total_rows == 3  # 0 deletions

    open_issues = mgr.report(include_resolved=False)
    assert [i.issue_id for i in open_issues] == ["i-fresh"]


def test_ensure_history_valid_auto_resolves_open_alerts_and_watchdog_sweeps_stale(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'query.sqlite'}")
    canonical_store = MariaDBMarketStore(engine)
    raw_store = RawParquetStore(tmp_path / "raw")
    alerts = AlertManager(SQLIssueStore(engine), clock=lambda: datetime(2026, 12, 12, 14, 0, tzinfo=UTC))
    contract = _contract()
    registry = DatasetRegistry((contract,))

    now = datetime(2026, 12, 12, 14, 0, tzinfo=UTC)
    alerts.record(_issue("i-old", "MISSING_EXPECTED_OBSERVATION", ("EURUSD Curncy",), now - timedelta(hours=36)))
    alerts.record(_issue("i-recent", "PROVIDER_REFRESH_FAILED", ("EURUSD Curncy",), now - timedelta(minutes=30)))

    class _Provider:
        def health(self) -> ProviderHealth:
            return ProviderHealth(provider="bloomberg", available=True, checked_at=now)

        def fetch_history(self, req: HistoryRequest) -> ProviderBatch:
            dates = pd.bdate_range(req.start, req.end)
            frame = pd.DataFrame(
                {
                    "symbol": ["EURUSD Curncy"] * len(dates),
                    "trade_date": dates,
                    "close_price": [1.08] * len(dates),
                }
            )
            return ProviderBatch(
                request_id="req-1",
                provider="bloomberg",
                request=req,
                frame=frame,
                received_at=now,
                provider_timestamp=now,
            )

    query = QueryCoordinator(
        registry=registry,
        canonical_store=canonical_store,
        raw_store=raw_store,
        providers={"bloomberg": _Provider()},
        quality_engine=QualityEngine(),
        alerts=alerts,
        calendar=lambda req, _c: {s: pd.bdate_range(req.start, req.end) for s in req.symbols},
        clock=lambda: now,
    )

    res = query.ensure_history(
        HistoryRequest(
            symbols=("EURUSD Curncy",),
            start=date(2026, 12, 7),
            end=date(2026, 12, 11),
            fields=("close_price",),
        ),
        allow_ingest=True,
    )
    assert res.status is DataStatus.VALID
    assert alerts.report(dataset_id="market.daily_prices", include_resolved=False) == ()

    # Watchdog run_sweep also resolves >24h stale issues on any dataset
    alerts.record(_issue("i-wd-stale", "DATA_UNAVAILABLE", ("XAG Curncy",), now - timedelta(hours=48), dataset_id="macro.indicators"))
    wd = ProactiveDataWatchdog(
        engine=engine,
        query=query,
        registry=registry,
        alerts=alerts,
        clock=lambda: now,
        tier1_symbols=("EURUSD Curncy",),
        lookback_days=4,
    )
    sweep = wd.run_sweep("tier1")
    assert sweep.status == "HEALTHY"
    assert alerts.report(include_resolved=False) == ()


def test_non_daily_monthly_macro_calendar_skips_daily_expectations() -> None:
    assert is_non_daily_symbol("PCE CMOM Index") is True
    assert is_non_daily_symbol("IMM0EN NCNG Index") is True
    assert is_non_daily_symbol("EURUSD Curncy") is False

    req = HistoryRequest(
        symbols=("PCE CMOM Index", "EURUSD Curncy"),
        start=date(2026, 12, 1),
        end=date(2026, 12, 11),
        fields=("close_price",),
    )
    cal = _business_calendar(req, _contract())
    assert len(cal["PCE CMOM Index"]) == 0
    assert len(cal["EURUSD Curncy"]) > 0

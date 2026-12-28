"""Fast offline SQLite unit tests for Smart DAO v2 (demand store, SWR, quarantine,
market-close scheduler, sanity firewall, and zero-breakage watchdog/query hooks)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.contracts import DatasetRegistry
from src.data.access.curve_snapshots import CurveSnapshotRefreshService
from src.data.access.quality import AlertManager, InMemoryIssueStore, QualityEngine
from src.data.access.query import QueryCoordinator
from src.data.access.requests import HistoryRequest, RefreshRequest
from src.data.access.smart_sync import (
    MARKET_CLOSE_WINDOWS,
    MarketCloseScheduler,
    SmartDAOSyncEngine,
    SmartDemandStore,
    sanitize_daily_price_frame,
    validate_curve_tenor_rates,
)
from src.data.access.storage.base import RawWriteReceipt
from src.data.access.types import DataResult, DataStatus, DatasetPublishResult, RefreshJobResult
from src.data.access.watchdog import ProactiveDataWatchdog

UTC = timezone.utc


def _make_engine(tmp_path: Path, name: str = "smart_dao.sqlite"):
    return create_engine(f"sqlite:///{tmp_path / name}")


def test_ingest_sanity_firewall_strips_futures_prices_and_future_dates():
    clean, dropped = validate_curve_tenor_rates(
        {"3M": 2.412, "6M": 97.395, "1Y": -0.25, "2Y": float("nan"), "5Y": 3.15, "10Y": None},
        curve_type="3m",
    )
    assert clean == {"3M": 2.412, "1Y": -0.25, "5Y": 3.15}
    assert any("6M:out_of_range" in d for d in dropped)
    assert any("2Y:out_of_range" in d for d in dropped)
    assert any("10Y:null" in d for d in dropped)

    # Basis / CCS curves are quoted in bps (-2500..+2500) and must NOT be stripped!
    basis_clean, basis_dropped = validate_curve_tenor_rates(
        {"1M": -27.09, "6M": -166.1, "12M": -329.0, "5Y": -13.5},
        curve_type="Basis",
    )
    assert basis_dropped == [] and basis_clean["12M"] == pytest.approx(-329.0)

    # Daily market tickers reject future dates (> today+1d), while month-end macro stamps are preserved
    df = pd.DataFrame(
        {
            "symbol": ["EURUSD Curncy", "EURUSD Curncy", "KOEXDTOT Index"],
            "trade_date": ["2026-12-25", "2026-12-31", "2026-12-31"],
            "close_price": [1.05, 1.09, 37667937.0],
        }
    )
    cleaned_df, n_drop = sanitize_daily_price_frame(df, as_of_today=date(2026, 12, 25))
    assert n_drop == 1
    assert len(cleaned_df) == 2
    assert cleaned_df["symbol"].tolist() == ["EURUSD Curncy", "KOEXDTOT Index"]

    from src.data.access.watchdog import is_non_daily_symbol
    assert is_non_daily_symbol("ACPMTRNY Index") is True
    assert is_non_daily_symbol("KOEXDTOT Index") is True
    assert is_non_daily_symbol("EURUSD Curncy") is False


def test_demand_store_hot_set_swr_queue_and_exponential_quarantine(tmp_path: Path):
    eng = _make_engine(tmp_path)
    now_box = [datetime(2026, 12, 22, 10, 0, tzinfo=UTC)]
    store = SmartDemandStore(eng, clock=lambda: now_box[0], flush_interval_seconds=0.0)

    # Record reads: 2 symbols read, 1 stale flagged for SWR
    store.record_demand(
        "market.daily_prices",
        ("CUSTOM_A Index", "CUSTOM_B Index"),
        stale_or_missing=("CUSTOM_B Index",),
        start=date(2026, 12, 1),
        end=date(2026, 12, 22),
    )
    hot = store.get_hot_symbols(days=14, include_seeds=False)
    assert set(hot) == {"CUSTOM_A Index", "CUSTOM_B Index"}

    swr = store.get_swr_candidates(limit=10)
    assert [c["symbol"] for c in swr] == ["CUSTOM_B Index"]

    # 1st failure -> 6h quarantine backoff
    store.record_heal_outcome(failed=("CUSTOM_B Index",))
    assert "CUSTOM_B Index" in store.get_quarantined_symbols()
    assert "CUSTOM_B Index" not in store.get_hot_symbols(days=14, include_seeds=False)
    assert store.get_swr_candidates(limit=10) == []

    # After 7h -> quarantine expires
    now_box[0] += timedelta(hours=7)
    assert "CUSTOM_B Index" not in store.get_quarantined_symbols()

    # 2nd failure -> 24h quarantine, 3rd failure -> 168h (7d) quarantine
    store.record_heal_outcome(failed=("CUSTOM_B Index",))
    now_box[0] += timedelta(hours=12)
    assert "CUSTOM_B Index" in store.get_quarantined_symbols()
    now_box[0] += timedelta(hours=13)
    assert "CUSTOM_B Index" not in store.get_quarantined_symbols()

    store.record_heal_outcome(failed=("CUSTOM_B Index",))
    now_box[0] += timedelta(days=5)
    assert "CUSTOM_B Index" in store.get_quarantined_symbols()

    # Successful heal immediately clears quarantine and failure counter
    store.record_heal_outcome(healed=("CUSTOM_B Index",))
    assert "CUSTOM_B Index" not in store.get_quarantined_symbols()
    summ = store.summary()
    assert summ["quarantined_count"] == 0 and summ["tracked_total"] == 2


def test_market_close_scheduler_timezones_weekends_and_idempotency(tmp_path: Path):
    eng = _make_engine(tmp_path)
    sched = MarketCloseScheduler(eng)
    asia_w = next(w for w in MARKET_CLOSE_WINDOWS if w.name == "ASIA_CLOSE")
    us_w = next(w for w in MARKET_CLOSE_WINDOWS if w.name == "US_CLOSE")

    # Tuesday 2026-12-22 08:00 UTC = 16:00 HKT (before 16:45 HKT close) -> NOT due
    t_before = datetime(2026, 12, 22, 8, 0, tzinfo=UTC)
    assert sched.is_window_due(asia_w, t_before) is False

    # Tuesday 2026-12-22 09:00 UTC = 17:00 HKT (after 16:45 HKT close) -> DUE
    t_after = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
    assert sched.is_window_due(asia_w, t_after) is True
    assert sched.is_window_due(us_w, t_after) is False  # 04:00 EST

    # Record completion -> idempotent (no longer due on same day!)
    sched.record_job(asia_w.job_dataset_id, "COMPLETED", t_after, t_after + timedelta(seconds=5), 14, "ok")
    assert sched.is_window_due(asia_w, t_after + timedelta(hours=2)) is False

    # Next trading day after close -> DUE again
    t_next = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
    assert sched.is_window_due(asia_w, t_next) is True

    # Saturday -> NOT due
    t_sat = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    assert sched.is_window_due(asia_w, t_sat) is False
    assert sched.is_window_due(us_w, t_sat) is False


def test_smart_sync_engine_tick_drains_swr_and_runs_due_close_once(tmp_path: Path):
    eng = _make_engine(tmp_path)
    now = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)  # 17:00 HKT -> ASIA_CLOSE due
    store = SmartDemandStore(eng, clock=lambda: now, flush_interval_seconds=0.0)
    sched = MarketCloseScheduler(eng, clock=lambda: now)
    store.record_demand("market.daily_prices", ("USOSFR1 Curncy",), stale_or_missing=("USOSFR1 Curncy",))

    calls = {"ensure": 0, "curves": [], "cb": 0, "wd": 0}

    class _StubQuery:
        def ensure_history(self, req, *, allow_ingest=True, force_refresh=False, fresh_as_of=None):
            calls["ensure"] += 1
            df = pd.DataFrame([{"symbol": s, "trade_date": "2026-12-22", "close_price": 4.74} for s in req.symbols])
            return DataResult(data=df, status=DataStatus.VALID)

        def refresh(self, req: RefreshRequest):
            calls["curves"].append(req.symbols)
            return RefreshJobResult(
                job_id="j1", dataset_id=req.dataset_id, status="COMPLETED",
                started_at=now, completed_at=now, records_updated=len(req.symbols),
            )

    class _StubWatchdog:
        def run_sweep(self, tier="tier1"):
            calls["wd"] += 1
            return type("_S", (), {"status": "HEALTHY", "symbols_healed": 2, "symbols_gapped": 2})()

    engine = SmartDAOSyncEngine(
        demand_store=store,
        scheduler=sched,
        query=_StubQuery(),
        watchdog=_StubWatchdog(),
        cb_snapshot_refresher=lambda: (calls.__setitem__("cb", calls["cb"] + 1) or {"status": "SUCCESS", "records_updated": 9}),
        bbg_probe=lambda: True,
        clock=lambda: now,
    )

    first = engine.tick()
    assert first["status"] == "ACTIVE"
    assert first["swr"]["healed"] == 1
    win_names = [c["window"] for c in first["closes"]]
    assert "ASIA_CLOSE" in win_names
    assert calls["ensure"] == 1 and calls["wd"] == 1 and calls["cb"] == 1
    assert "AUD-OIS" in calls["curves"][0] and "NZD-OIS" in calls["curves"][0]

    # Second tick on the same day -> pure IDLE (zero provider/DB work!)
    second = engine.tick()
    assert second["status"] == "IDLE"
    assert second["swr"]["attempted"] == 0 and second["closes"] == []
    assert calls["ensure"] == 1 and calls["wd"] == 1


def test_curve_snapshot_service_firewall_blocks_corrupt_futures_rate(tmp_path: Path):
    reg_path = tmp_path / "curve_reg.json"
    reg_path.write_text(
        '{"curves": {"EUR-3m": {"curve_id": 201, "currency": "EUR", "type": "3m", "bbg_ticker": "YCSW0201 Index", "preload": true}}}',
        encoding="utf-8",
    )
    published: list[dict[str, float]] = []

    class _Prov:
        def fetch_curve_snapshot(self, ticker: str):
            return {"3M": 2.412, "6M": 97.395, "1Y": 2.68, "2Y": 2.75}

        def fetch_tenors_snapshot(self, tenor_map):
            return {}

    svc = CurveSnapshotRefreshService(
        provider=_Prov(),
        publisher=lambda req: (
            published.append(dict(req.tenor_rates))
            or DatasetPublishResult(
                dataset_id="curves.snapshots",
                natural_key={"curve_key": req.curve_key},
                published_at=datetime(2026, 12, 22, tzinfo=UTC),
                records_updated=1,
            )
        ),
        registry_path=reg_path,
    )
    res = svc.refresh(RefreshRequest(dataset_id="curves.snapshots", symbols=("EUR-3m",)))
    assert res.status == "COMPLETED"
    assert published == [{"3M": 2.412, "1Y": 2.68, "2Y": 2.75}]


def test_query_ensure_history_allow_ingest_false_enqueues_swr_without_provider(tmp_path: Path):
    from src.data.access.storage.base import CanonicalVersion

    eng = _make_engine(tmp_path, "swr_query.sqlite")
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    demand = SmartDemandStore(eng, clock=lambda: now, flush_interval_seconds=0.0)
    provider_hits = {"n": 0}

    class _Store:
        def symbol_coverage(self, symbols, **_kw):
            return {
                "AUDUSD Curncy": {"available": True, "row_count": 1, "min_date": date(2026, 12, 1), "max_date": date(2026, 12, 1)},
                "MISSING_SYM Index": {"available": False, "row_count": 0, "min_date": None, "max_date": None},
            }

        def read_history(self, req):
            df = pd.DataFrame([{"symbol": "AUDUSD Curncy", "trade_date": date(2026, 12, 1), "close_price": 0.65}])
            return CanonicalVersion(
                version_id="v1",
                dataset_id="market.daily_prices",
                contract_version=1,
                request=req,
                frame=df,
                source="canonical_db",
                provider_timestamp=datetime(2026, 12, 1, tzinfo=UTC),
                available_at=datetime(2026, 12, 1, tzinfo=UTC),
                ingested_at=datetime(2026, 12, 1, tzinfo=UTC),
                quality_status=DataStatus.VALID,
                coverage=0.5,
                raw_uri="mem://db",
                content_hash="b" * 64,
                is_manual_override=False,
                published=True,
            )

        def publish_version(self, batch):
            return batch

    class _Prov:
        def health(self):
            raise AssertionError("Provider must not be called when allow_ingest=False")

        def fetch_history(self, req):
            provider_hits["n"] += 1
            raise AssertionError("Provider must not be called when allow_ingest=False")

    class _Raw:
        def write_batch(self, batch):
            return RawWriteReceipt("mem://x", "a" * 64, batch.provider, "market.daily_prices", batch.request_id, batch.received_at, len(batch.frame))

    coord = QueryCoordinator(
        registry=DatasetRegistry.from_directory(Path("config/data_contracts")),
        providers={"bloomberg": _Prov()},
        canonical_store=_Store(),
        raw_store=_Raw(),
        quality_engine=QualityEngine(),
        alerts=AlertManager(InMemoryIssueStore()),
        calendar=lambda req, _c: {s: pd.bdate_range(req.start, req.end) for s in req.symbols},
        clock=lambda: now,
        demand_store=demand,
    )
    res = coord.ensure_history(
        HistoryRequest(symbols=("AUDUSD Curncy", "MISSING_SYM Index"), start=date(2026, 12, 1), end=date(2026, 12, 10), fields=("close_price",), dataset_id="market.daily_prices"),
        allow_ingest=False,
    )
    assert provider_hits["n"] == 0
    assert res.data is not None and not res.data.empty
    swr_syms = {c["symbol"] for c in demand.get_swr_candidates(limit=10)}
    assert {"AUDUSD Curncy", "MISSING_SYM Index"} <= swr_syms


def test_watchdog_skips_quarantined_and_respects_kill_switch(tmp_path: Path, monkeypatch):
    eng = _make_engine(tmp_path, "wd_smart.sqlite")
    now = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    demand = SmartDemandStore(eng, clock=lambda: now, flush_interval_seconds=0.0)
    demand.record_demand("market.daily_prices", ("HOT_DYNAMIC Index",))
    demand.record_heal_outcome(failed=("DEAD_TICKER Index",))

    wd = ProactiveDataWatchdog(
        engine=eng,
        query=object(),
        registry=DatasetRegistry.from_directory(Path("config/data_contracts")),
        alerts=AlertManager(InMemoryIssueStore()),
        clock=lambda: now,
        demand_store=demand,
    )
    uni = wd._resolve_universe("tier1")
    assert "HOT_DYNAMIC Index" in uni
    assert "USOSFR1 Curncy" in uni
    assert "DEAD_TICKER Index" not in uni

    # Explicit tier1_symbols override is honored strictly (minus quarantined)
    wd_override = ProactiveDataWatchdog(
        engine=eng,
        query=object(),
        registry=DatasetRegistry.from_directory(Path("config/data_contracts")),
        alerts=AlertManager(InMemoryIssueStore()),
        clock=lambda: now,
        tier1_symbols=("SPX Index", "DEAD_TICKER Index"),
        demand_store=demand,
    )
    assert wd_override._resolve_universe("tier1") == ("SPX Index",)

    # Kill switch restores exact legacy behavior
    monkeypatch.setenv("PIKACHU_DAO_SMART_SYNC_ENABLED", "0")
    assert wd_override._resolve_universe("tier1") == ("SPX Index", "DEAD_TICKER Index")
    from src.data.access.smart_sync import watchdog_run_mode
    assert watchdog_run_mode() == "interval"


def test_curve_registry_restored_four_major_ois_tickers_bounded():
    import json
    reg = json.loads(Path("config/curve_registry.json").read_text(encoding="utf-8"))["curves"]
    assert reg["NZD-OIS"]["bbg_ticker"] == "YCSW0198 Index"
    assert reg["CAD-OIS"]["bbg_ticker"] == "YCSW0147 Index"
    assert reg["CHF-OIS"]["bbg_ticker"] == "YCSW0234 Index"
    assert reg["CNY-OIS"]["bbg_ticker"] == "YCSW0228 Index"


"""Tests for Bloomberg quota governance, delta-first history, Tier-1-only auto watchdog, and persistent api_bloomberg cache."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.contracts import DatasetContract, DatasetRegistry
from src.data.access.providers.base import ProviderBatch, ProviderHealth, ProviderUnavailableError
from src.data.access.providers.bbg_quota import BloombergQuotaGovernor, make_bbg_cache_key
from src.data.access.providers.bloomberg import BloombergProvider
from src.data.access.quality import AlertManager, QualityEngine
from src.data.access.quality.sql_alerts import SQLIssueStore
from src.data.access.query import QueryCoordinator
from src.data.access.requests import HistoryRequest
from src.data.access.storage.base import CanonicalBatch
from src.data.access.storage.mariadb import MariaDBMarketStore
from src.data.access.storage.raw_parquet import RawParquetStore, frame_content_hash
from src.data.access.types import DataStatus
from src.data.access.watchdog import ProactiveDataWatchdog


UTC = timezone.utc


def _contract() -> DatasetContract:
    return DatasetContract(
        dataset_id="market.daily_prices",
        version=1,
        canonical_fields=("close_price",),
        required_fields=("close_price",),
        natural_key=("symbol", "trade_date", "field"),
        frequency="business_daily",
        freshness_target_seconds=86_400,
        maximum_usable_age_seconds=604_800,
        minimum_coverage=0.95,
        duplicate_policy="reject",
        null_limits={"close_price": 0.0},
        provider_priority=("bloomberg",),
        reconciliation_tolerance_bps=5.0,
        timezone="UTC",
        manual_override_allowed=True,
    )


@pytest.mark.real_bloomberg_wrapper
def test_bloomberg_quota_governor_enforces_daily_and_monthly_caps_across_restarts(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'quota.sqlite'}")
    now = datetime(2026, 12, 18, 4, 0, tzinfo=UTC)

    gov = BloombergQuotaGovernor(
        engine=engine,
        daily_hit_limit=100,
        monthly_security_limit=2,
        clock=lambda: now,
    )
    ok, _ = gov.check_budget(["SPX Index", "EURUSD Curncy"], estimated_points=40, call_type="BDH")
    assert ok is True
    gov.record_usage(["SPX Index", "EURUSD Curncy"], data_points=40, call_type="BDH")

    # Re-querying an already-counted monthly symbol does NOT consume a new monthly security slot
    ok_repeat, _ = gov.check_budget(["SPX Index"], estimated_points=30, call_type="BDP")
    assert ok_repeat is True
    gov.record_usage(["SPX Index"], data_points=30, call_type="BDP")

    # A 3rd unique symbol in the same month MUST be blocked (monthly limit = 2)
    ok_3rd, reason_3rd = gov.check_budget(["USDJPY Curncy"], estimated_points=5, call_type="BDP")
    assert ok_3rd is False
    assert "monthly unique-security budget" in reason_3rd

    # Daily hit overflow on an existing symbol MUST also be blocked (70 + 40 > 100)
    ok_day, reason_day = gov.check_budget(["SPX Index"], estimated_points=40, call_type="BDH")
    assert ok_day is False
    assert "daily data-point budget" in reason_day

    # Simulate Dash process restart: fresh governor bound to same SQL DB restores exact usage
    gov_restarted = BloombergQuotaGovernor(
        engine=engine,
        daily_hit_limit=100,
        monthly_security_limit=2,
        clock=lambda: now,
    )
    st = gov_restarted.status()
    assert st.daily_points_used == 70
    assert st.monthly_unique_securities == 2
    assert st.status == "EXHAUSTED"

    # BloombergProvider rejects over-budget fetch cleanly with ProviderUnavailableError
    stub_client = SimpleNamespace(bdh=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not hit BBG")))
    provider = BloombergProvider(client=stub_client, quota_governor=gov_restarted)
    with pytest.raises(ProviderUnavailableError, match="monthly unique-security budget"):
        provider.fetch_history(
            HistoryRequest(
                symbols=("NDX Index",),
                start=date(2026, 12, 16),
                end=date(2026, 12, 17),
                fields=("close_price",),
            )
        )


def test_query_history_is_delta_first_and_skips_bloomberg_on_weekend(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'delta_hist.sqlite'}")
    store = MariaDBMarketStore(engine)
    raw_store = RawParquetStore(tmp_path / "raw")
    contract = _contract()
    registry = DatasetRegistry((contract,))

    # Seed 2026-12-01..2026-12-10 in MariaDB (as of Thu 2026-12-10)
    seed_dates = pd.bdate_range("2026-12-01", "2026-12-10")
    seed_frame = pd.DataFrame(
        {
            "symbol": ["SPX Index"] * len(seed_dates),
            "field": ["close_price"] * len(seed_dates),
            "trade_date": seed_dates,
            "close_price": [6000.0 + i for i in range(len(seed_dates))],
        }
    )
    seeded_at = datetime(2026, 12, 10, 22, 0, tzinfo=UTC)
    store.publish_version(
        CanonicalBatch(
            version_id="v" * 32,
            dataset_id="market.daily_prices",
            contract_version=1,
            request=HistoryRequest(
                symbols=("SPX Index",),
                start=date(2026, 12, 1),
                end=date(2026, 12, 10),
                fields=("close_price",),
            ),
            frame=seed_frame,
            source="bloomberg",
            provider_timestamp=seeded_at,
            available_at=seeded_at,
            ingested_at=seeded_at,
            quality_status=DataStatus.VALID,
            coverage=1.0,
            raw_uri="raw://seed",
            content_hash=frame_content_hash(seed_frame),
        )
    )

    # 1. On Friday evening 2026-12-11 (>24h later), caller asks for full Dec 1..Dec 11 via history()
    #    Provider MUST ONLY receive delta [2026-12-11..2026-12-11], NOT Dec 1..Dec 11!
    clock_box = {"now": datetime(2026, 12, 12, 1, 0, tzinfo=UTC)}
    fetch_calls: list[tuple[date, date, tuple[str, ...]]] = []

    class _DeltaProvider:
        def health(self) -> ProviderHealth:
            return ProviderHealth(provider="bloomberg", available=True, checked_at=clock_box["now"])

        def fetch_history(self, req: HistoryRequest) -> ProviderBatch:
            fetch_calls.append((req.start, req.end, req.symbols))
            dts = pd.bdate_range(req.start, req.end)
            frame = pd.DataFrame(
                {
                    "symbol": ["SPX Index"] * len(dts),
                    "trade_date": dts,
                    "close_price": [6050.0] * len(dts),
                }
            )
            return ProviderBatch(
                request_id="req-delta",
                provider="bloomberg",
                request=req,
                frame=frame,
                received_at=clock_box["now"],
                provider_timestamp=clock_box["now"],
            )

    alerts = AlertManager(SQLIssueStore(engine), clock=lambda: clock_box["now"])
    query = QueryCoordinator(
        registry=registry,
        providers={"bloomberg": _DeltaProvider()},
        canonical_store=store,
        raw_store=raw_store,
        quality_engine=QualityEngine(),
        alerts=alerts,
        calendar=lambda req, _c: {s: pd.bdate_range(req.start, req.end) for s in req.symbols},
        clock=lambda: clock_box["now"],
    )

    res = query.history(
        HistoryRequest(
            symbols=("SPX Index",),
            start=date(2026, 12, 1),
            end=date(2026, 12, 11),
            fields=("close_price",),
        )
    )
    assert res.status is DataStatus.VALID
    assert len(fetch_calls) == 1
    assert fetch_calls[0] == (date(2026, 12, 11), date(2026, 12, 11), ("SPX Index",))

    # 2. On Sunday 2026-12-13 (age > 24h from Fri 2026-12-11, last business day is STILL Fri 2026-12-11):
    #    history() MUST serve from MariaDB with ZERO additional Bloomberg calls!
    clock_box["now"] = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    res_weekend = query.history(
        HistoryRequest(
            symbols=("SPX Index",),
            start=date(2026, 12, 1),
            end=date(2026, 12, 13),
            fields=("close_price",),
        )
    )
    assert res_weekend.status in {DataStatus.VALID, DataStatus.DEGRADED}
    assert len(fetch_calls) == 1, "Weekend read must not re-hit Bloomberg when Friday close is already in DB"


def test_watchdog_disables_auto_tier2_by_default_and_pauses_manual_tier2_on_quota(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'wd_quota.sqlite'}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE daily_prices (id INTEGER PRIMARY KEY, symbol TEXT, field TEXT, "
                "trade_date DATETIME, open_price REAL, high_price REAL, low_price REAL, close_price REAL, volume REAL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO daily_prices (symbol, field, trade_date, close_price) "
                "VALUES ('ARCHIVE_X', 'value', '2026-11-23', 10.0)"
            )
        )

    now = datetime(2026, 11, 28, 4, 0, tzinfo=UTC)
    gov = BloombergQuotaGovernor(engine=engine, daily_hit_limit=100, monthly_security_limit=100, clock=lambda: now)
    gov.record_usage(["SPX Index"], 90, call_type="BDH")  # 90% daily utilization -> >= 85% Tier-2 guard

    heal_calls = {"n": 0}

    class _CountingCoord:
        def ensure_history(self, *a, **kw):
            heal_calls["n"] += 1
            return SimpleNamespace(status=DataStatus.VALID)

    wd = ProactiveDataWatchdog(
        engine=engine,
        query=_CountingCoord(),
        registry=DatasetRegistry.from_directory(Path(__file__).resolve().parents[3] / "config" / "data_contracts"),
        alerts=AlertManager(SQLIssueStore(engine), clock=lambda: now),
        clock=lambda: now,
        tier1_symbols=("ARCHIVE_X",),
        lookback_days=4,
        quota_governor=gov,
    )
    assert wd._enable_auto_tier2 is False
    sweep = wd.run_sweep("tier2")
    assert sweep.batches_executed == 0
    assert heal_calls["n"] == 0


@pytest.mark.real_bloomberg_wrapper
def test_api_bloomberg_persists_bdp_cache_in_sql_and_falls_back_when_quota_exhausted(tmp_path: Path, monkeypatch) -> None:
    from src.core import api_bloomberg

    engine = create_engine(f"sqlite:///{tmp_path / 'bbg_cache.sqlite'}")
    now = datetime(2026, 12, 18, 4, 0, tzinfo=UTC)
    gov = BloombergQuotaGovernor(engine=engine, daily_hit_limit=50, monthly_security_limit=10, clock=lambda: now)
    monkeypatch.setattr(api_bloomberg, "_get_quota_governor", lambda: gov)

    live_calls = {"n": 0}

    def _fake_bdp(tickers, flds, **kwargs):
        live_calls["n"] += 1
        return pd.DataFrame(
            [{"ticker": t, "field": f, "value": 7.25} for t in tickers for f in flds]
        )

    monkeypatch.setattr(api_bloomberg, "HAS_XBBG", True)
    monkeypatch.setattr(api_bloomberg, "blp", SimpleNamespace(bdp=_fake_bdp))

    # 1. First call hits live Bloomberg and persists to dao_bloomberg_cache
    df1 = api_bloomberg.bdp(["USDCNY Curncy"], "PX_LAST", cache_ttl=900)
    assert live_calls["n"] == 1
    assert float(df1.loc["USDCNY Curncy", "PX_LAST"]) == pytest.approx(7.25)

    # 2. Simulate Dash restart (clear in-memory cache) -> second call hits SQL cache with 0 Bloomberg calls!
    gov.clear_memory_cache()
    df2 = api_bloomberg.bdp(["USDCNY Curncy"], "PX_LAST", cache_ttl=900)
    assert live_calls["n"] == 1
    assert float(df2.loc["USDCNY Curncy", "PX_LAST"]) == pytest.approx(7.25)

    # 3. Exhaust daily quota + advance past TTL -> serves persisted stale SQL cache instead of calling Bloomberg!
    gov.record_usage(["USDCNY Curncy"], 50, call_type="BDP")
    gov._clock = lambda: now + timedelta(hours=2)
    gov.clear_memory_cache()
    df3 = api_bloomberg.bdp(["USDCNY Curncy"], "PX_LAST", cache_ttl=900)
    assert live_calls["n"] == 1
    assert float(df3.loc["USDCNY Curncy", "PX_LAST"]) == pytest.approx(7.25)

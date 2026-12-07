"""Regression tests for end-to-end DAO ingestion audit remediations."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import time

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.data.access.bootstrap import _local_market_holidays, _resolve_symbol_market
from src.data.access.contracts import DatasetContract, DatasetRegistry
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.freshness import evaluate_freshness
from src.data.access.providers.base import ProviderBatch
from src.data.access.quality import AlertManager, InMemoryIssueStore
from src.data.access.query import _normalize_history
from src.data.access.requests import HistoryRequest
from src.data.access.storage.base import CanonicalBatch
from src.data.access.storage.mariadb import (
    MariaDBMarketStore,
    _single_manual_override,
    register_publish_listener,
)
from src.data.access.storage.raw_parquet import RawParquetStore, frame_content_hash
from src.data.access.types import DataStatus
from src.data.access.watchdog import (
    ProactiveDataWatchdog,
    WatchdogSweepResult,
    _is_non_daily_or_malformed_symbol,
)
from src.dash_app.utils.cache import cached_data


UTC = timezone.utc


def _ohlcv_contract() -> DatasetContract:
    return DatasetContract(
        dataset_id="market.daily_prices",
        version=1,
        canonical_fields=("open_price", "high_price", "low_price", "close_price", "volume"),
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


def test_normalize_history_consolidates_multi_field_ohlcv_to_single_row() -> None:
    req = HistoryRequest(
        symbols=("HSI Index",),
        fields=("open_price", "high_price", "low_price", "close_price", "volume"),
        start=date(2026, 12, 3),
        end=date(2026, 12, 3),
    )
    cols = pd.MultiIndex.from_product(
        [("HSI Index",), req.fields], names=("symbol", "field")
    )
    wide = pd.DataFrame(
        [[22692.47, 22711.45, 22432.69, 22536.62, 15088083200]],
        index=pd.to_datetime(["2026-12-03"]),
        columns=cols,
    )
    batch = ProviderBatch(
        request_id="req-ohlcv-1",
        provider="bloomberg",
        request=req,
        frame=wide,
        received_at=datetime(2026, 12, 3, 12, tzinfo=UTC),
        provider_timestamp=datetime(2026, 12, 3, 12, tzinfo=UTC),
    )
    norm = _normalize_history(batch, _ohlcv_contract())
    assert len(norm) == 1
    assert norm.iloc[0]["field"] == "OHLC"
    assert norm.iloc[0]["close_price"] == pytest.approx(22536.62)
    assert norm.iloc[0]["open_price"] == pytest.approx(22692.47)
    assert norm.iloc[0]["volume"] == 15088083200


def test_raw_parquet_store_routes_by_request_dataset_id_and_uses_bounded_locks(tmp_path) -> None:
    req = HistoryRequest(
        symbols=("IMM0EN NCNG Index",),
        fields=("close_price",),
        start=date(2026, 12, 1),
        end=date(2026, 12, 1),
        dataset_id="positioning.cot",
    )
    batch = ProviderBatch(
        request_id="cot-req-1",
        provider="public_market",
        request=req,
        frame=pd.DataFrame({"IMM0EN NCNG Index": [12345.0]}, index=pd.to_datetime(["2026-12-01"])),
        received_at=datetime(2026, 12, 5, 3, tzinfo=UTC),
        provider_timestamp=datetime(2026, 12, 5, 3, tzinfo=UTC),
    )
    store = RawParquetStore(tmp_path)
    receipt = store.write_batch(batch)
    assert receipt.dataset_id == "positioning.cot"
    assert receipt.path == tmp_path / "public_market" / "positioning" / "cot" / "2026-12-05" / "cot-req-1.parquet"
    assert receipt.path.exists()
    assert not hasattr(RawParquetStore, "_locks")
    assert len(RawParquetStore._LOCK_STRIPES) == RawParquetStore._LOCK_STRIPE_COUNT


def test_mariadb_store_writes_source_handles_mixed_overrides_and_notifies() -> None:
    engine = create_engine("sqlite://")
    store = MariaDBMarketStore(engine)
    seen: list[str] = []
    register_publish_listener(lambda ds: seen.append(ds))

    req = HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=date(2026, 12, 1),
        end=date(2026, 12, 2),
    )
    now = datetime(2026, 12, 2, 12, tzinfo=UTC)
    frame = pd.DataFrame(
        {
            "symbol": ["SPX Index", "SPX Index"],
            "field": ["close_price", "close_price"],
            "trade_date": pd.to_datetime(["2026-12-01", "2026-12-02"]),
            "close_price": [6000.0, 6010.0],
        }
    )
    batch = CanonicalBatch(
        version_id="v" * 32,
        dataset_id="market.daily_prices",
        contract_version=1,
        request=req,
        frame=frame,
        source="bloomberg",
        provider_timestamp=now,
        available_at=now,
        ingested_at=now,
        quality_status=DataStatus.VALID,
        coverage=1.0,
        raw_uri="raw://test",
        content_hash=frame_content_hash(frame),
        is_manual_override=False,
    )
    store.publish_version(batch)
    assert "market.daily_prices" in seen
    with engine.connect() as conn:
        sources = {r[0] for r in conn.execute(text("SELECT source FROM daily_prices")).fetchall()}
    assert sources == {"bloomberg"}

    assert _single_manual_override(pd.Series([0, 1])) is True
    assert _single_manual_override(pd.Series([0, 0])) is False
    assert _single_manual_override(pd.Series([1, 1])) is True


def test_facade_history_circuit_breaker_persists_across_calls() -> None:
    class _FailingQuery:
        def history(self, request):
            raise RuntimeError("db down")

    dao = UnifiedDAO(lambda: DAOComponents(query=_FailingQuery()))
    kwargs = dict(symbols=("SPX Index",), start=date(2026, 12, 1), end=date(2026, 12, 2))
    r1 = dao.market.history(**kwargs)
    r2 = dao.market.history(**kwargs)
    r3 = dao.market.history(**kwargs)
    r4 = dao.market.history(**kwargs)
    assert r1.status is DataStatus.UNAVAILABLE and r1.warnings[0].code == "SERVICE_FAILURE"
    assert r2.status is DataStatus.UNAVAILABLE and r2.warnings[0].code == "SERVICE_FAILURE"
    assert r3.status is DataStatus.UNAVAILABLE and r3.warnings[0].code == "SERVICE_FAILURE"
    assert r4.status is DataStatus.UNAVAILABLE and r4.warnings[0].code == "CIRCUIT_OPEN"

    dao.reset_for_testing()
    r5 = dao.market.history(**kwargs)
    assert r5.warnings[0].code == "SERVICE_FAILURE"


def test_india_holidays_and_prefixes_cover_diwali_balipratipada_and_guru_nanak() -> None:
    for sym in ("NIFTY Index", "GIND10YR Index", "IN00O/N Index", "IN001M Index", "CCILREPR Index", "MKTIWB Index", "IMSFSDFA Index"):
        assert _resolve_symbol_market(sym) == "IN", sym
        hols = {ts.strftime("%Y-%m-%d") for ts in _local_market_holidays(sym, date(2026, 11, 1), date(2026, 11, 30))}
        assert "2026-11-10" in hols
        assert "2026-11-24" in hols


def test_watchdog_per_tier_last_run_survives_more_than_10_tier1_runs() -> None:
    engine = create_engine("sqlite://")
    wd = ProactiveDataWatchdog(
        engine=engine,
        query=object(),
        registry=DatasetRegistry([]),
        alerts=AlertManager(InMemoryIssueStore()),
    )
    base = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)
    wd._persist_run(WatchdogSweepResult(
        run_id="t2-old", tier="tier2", started_at=base, completed_at=base,
        symbols_scanned=100, symbols_gapped=1, symbols_healed=0, symbols_unhealed=1,
        batches_executed=1, status="PARTIAL", summary="t2",
    ))
    for i in range(12):
        ts = base + timedelta(minutes=30 * (i + 1))
        wd._persist_run(WatchdogSweepResult(
            run_id=f"t1-{i}", tier="tier1", started_at=ts, completed_at=ts,
            symbols_scanned=10, symbols_gapped=0, symbols_healed=0, symbols_unhealed=0,
            batches_executed=0, status="HEALTHY", summary="t1",
        ))
    st = wd.status()
    assert st.last_tier2 is not None
    assert st.last_tier2.run_id == "t2-old"
    assert _is_non_daily_or_malformed_symbol("CPI YOY Index")
    assert _is_non_daily_or_malformed_symbol("NVDA US")
    assert _is_non_daily_or_malformed_symbol("BUY_SOFR_2Y")
    assert not _is_non_daily_or_malformed_symbol("SPX Index")


def test_positioning_cot_weekly_freshness_sla() -> None:
    ev = evaluate_freshness("positioning.cot", date(2026, 12, 1), now=datetime(2026, 12, 7, 12, tzinfo=UTC))
    assert ev.sla_status == "ON_TIME"
    ev_stale = evaluate_freshness("positioning.cot", date(2026, 11, 1), now=datetime(2026, 12, 7, 12, tzinfo=UTC))
    assert ev_stale.sla_status == "SLA_BREACH"


def test_cached_data_honors_ttl() -> None:
    calls = {"n": 0}

    @cached_data(ttl=0.05)
    def _fn(x: int) -> int:
        calls["n"] += 1
        return x * 2

    assert _fn(3) == 6
    assert _fn(3) == 6
    assert calls["n"] == 1
    time.sleep(0.08)
    assert _fn(3) == 6
    assert calls["n"] == 2


def test_ql_curve_cache_fails_closed_for_unknown_currency() -> None:
    from src.backtest.ql_curve_cache import build_and_cache_curves

    with pytest.raises(LookupError, match="UNAVAILABLE"):
        build_and_cache_curves("ZZZ", date(2026, 6, 1))

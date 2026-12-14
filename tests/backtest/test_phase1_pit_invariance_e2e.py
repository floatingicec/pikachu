"""End-to-end Phase 1 Macrosynergy PIT invariance and legacy quarantine tests."""

from __future__ import annotations

import importlib
import subprocess
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.backtest.matrix.metrics_adapter import _compute_return_kpis
from src.backtest.matrix.rates_fly_runner import _extract_funding_series
from src.backtest.pit_clock import (
    CLOCK_ASIA_CLOSE,
    align_cross_tz_panel,
    assert_pit_invariance,
)
from src.data.access.china_macro_ingest import ensure_china_macro_tables
from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.free_sources.alfred import refresh_alfred_vintages
from src.data.access.free_sources.cftc_cot import ensure_cftc_cot_tables
from src.data.access.pit_vintages import ensure_pit_vintages_table, query_pit_as_of
from src.data.access.requests import DatasetRequest
from src.data.access.types import AccessPolicy, DataStatus
from src.strategies.fx_option_straddle import FXOptionStraddleAdapter
from src.strategies.global_rates_pca import GlobalRatesPCA
from src.strategies.krw_flow_basket import KRWFlowBasketSignal


def test_legacy_backtest_prototypes_import_without_side_effects(monkeypatch):
    repo_root = str(Path(__file__).resolve().parents[2])
    for mod_name in (
        "src.backtest.backtest1",
        "src.backtest.backtrade1",
        "src.backtest.gptbt",
        "src.strategies.momentum_backtest",
    ):
        proc = subprocess.run(
            [sys.executable, "-W", "error", "-c", f"import {mod_name}"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Unexpected import error/warning for {mod_name}: {proc.stderr}"

    gptbt_mod = importlib.import_module("src.backtest.gptbt")
    assert hasattr(gptbt_mod, "compute_causal_intraday_first_signal")

    class _NoopVari:
        df_raw = pd.DataFrame()

        def ref(self, *args, **kwargs):
            return None

    monkeypatch.setattr("src.pricing.c_vari.c_vari", lambda *args, **kwargs: _NoopVari())
    for mod_name in (
        "src.backtest.backtest1",
        "src.backtest.backtrade1",
        "src.backtest.gptbt",
    ):
        mod = importlib.import_module(mod_name)
        assert callable(getattr(mod, "main", None))
        with warnings.catch_warnings(record=True) as dep_caught:
            warnings.simplefilter("always")
            try:
                mod.main()
            except (ImportError, ModuleNotFoundError, AttributeError):
                pass
        assert any(issubclass(w.category, DeprecationWarning) for w in dep_caught)


def test_gptbt_compute_causal_intraday_first_signal_prevents_intraday_lookahead():
    gptbt_mod = importlib.import_module("src.backtest.gptbt")

    idx = pd.to_datetime(
        [
            "2025-02-03 09:30:00",
            "2025-02-03 10:00:00",
            "2025-02-03 14:00:00",
            "2025-02-03 14:30:00",
            "2025-02-04 09:30:00",
            "2025-02-04 10:00:00",
            "2025-02-04 14:00:00",
        ]
    )
    df1 = pd.DataFrame({"Signal": [0, 0, 1, -1, 0, -1, 1]}, index=idx)
    pos1 = gptbt_mod.compute_causal_intraday_first_signal(df1)

    # Morning bars on Day 1 MUST stay 0; afternoon first breakout (1) locks forward;
    # Day 2 morning resets to 0 before Day 2's first breakout (-1).
    assert pos1.tolist() == [0, 0, 1, 1, 0, -1, -1]

    # Shocking afternoon bars on Day 1 must NEVER alter Day 1 morning bars
    df2 = df1.copy()
    df2.iloc[2, df2.columns.get_loc("Signal")] = -1
    df2.iloc[3, df2.columns.get_loc("Signal")] = 1
    pos2 = gptbt_mod.compute_causal_intraday_first_signal(df2)
    assert pos2.iloc[:2].tolist() == [0, 0]
    np.testing.assert_allclose(pos1.iloc[:2].to_numpy(float), pos2.iloc[:2].to_numpy(float), atol=1e-12)

    # Also verify full gptbt.run_backtest is causally invariant on Day 2 morning to Day 2 afternoon shock
    m_idx = pd.date_range("2025-02-03 09:30:00", "2025-02-04 15:00:00", freq="30min")
    base_px = pd.DataFrame({"Close": np.full(len(m_idx), 20000.0)}, index=m_idx)
    shock_px = base_px.copy()
    shock_px.loc["2025-02-04 13:30:00":, "Close"] = 20200.0

    bt_base, _ = gptbt_mod.run_backtest(base_px.copy())
    bt_shock, _ = gptbt_mod.run_backtest(shock_px.copy())
    morning_cutoff = pd.Timestamp("2025-02-04 13:00:00")
    np.testing.assert_allclose(
        bt_base.loc[:morning_cutoff, "Position"].to_numpy(float),
        bt_shock.loc[:morning_cutoff, "Position"].to_numpy(float),
        atol=1e-12,
    )


def test_gptbt_compute_causal_intraday_first_signal_handles_duplicate_unsorted_timestamps():
    gptbt_mod = importlib.import_module("src.backtest.gptbt")
    dup_idx = pd.to_datetime([
        "2025-02-03 14:00:00",
        "2025-02-03 09:30:00",
        "2025-02-03 14:00:00",
    ])
    dup_df = pd.DataFrame({"Signal": [1, 0, -1]}, index=dup_idx)
    dup_pos = gptbt_mod.compute_causal_intraday_first_signal(dup_df)
    assert dup_pos.index.equals(dup_df.index)
    assert dup_pos.tolist() == [1, 0, 1]


def test_end_to_end_macrosynergy_pit_macro_plus_cross_tz_invariance():
    engine = create_engine("sqlite:///:memory:")
    ensure_pit_vintages_table(engine)
    v1_payload = {"observations": [{"date": "2025-01-01", "realtime_start": "2025-02-07", "value": "200.0"}]}
    refresh_alfred_vintages(engine, series_ids=("PAYEMS",), fetcher=lambda s, a, b: v1_payload)
    decision_ts = datetime(2025, 2, 14, 8, 0, tzinfo=timezone.utc)  # 16:00 HKT
    snap_before = query_pit_as_of(engine, "free.fred", "PAYEMS", decision_ts)

    # Inject future March revision
    v2_payload = {"observations": [{"date": "2025-01-01", "realtime_start": "2025-03-07", "value": "999.0"}]}
    refresh_alfred_vintages(engine, series_ids=("PAYEMS",), fetcher=lambda s, a, b: v2_payload)
    snap_after = query_pit_as_of(engine, "free.fred", "PAYEMS", decision_ts)
    np.testing.assert_allclose(snap_before["value"].to_numpy(float), snap_after["value"].to_numpy(float), atol=1e-12)

    # Cross-TZ market panel invariance: shocking NY close on date T leaves Asia-close row T identical
    idx = pd.bdate_range("2025-02-03", periods=10)
    mkt = pd.DataFrame({"HI1 Index": np.arange(10.0), "SPY US Equity": np.arange(100.0, 110.0)}, index=idx)
    p1, _ = align_cross_tz_panel(mkt, CLOCK_ASIA_CLOSE)
    mkt_shock = mkt.copy()
    mkt_shock.iloc[5:, mkt_shock.columns.get_loc("SPY US Equity")] += 500.0
    p2, _ = align_cross_tz_panel(mkt_shock, CLOCK_ASIA_CLOSE)
    np.testing.assert_allclose(p1.iloc[5].to_numpy(float), p2.iloc[5].to_numpy(float), atol=1e-12, equal_nan=True)


def test_legacy_unvintaged_cftc_and_china_macro_degraded_lag_shift_in_backtest():
    engine = create_engine("sqlite:///:memory:")
    ensure_cftc_cot_tables(engine)
    ensure_china_macro_tables(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO cftc_cot_reports
                (report_type, contract_code, contract_name, asset_class, report_date,
                 open_interest, noncomm_long, noncomm_short, source, ingested_at)
                VALUES
                ('TFF', '099741', 'EURO FX', 'fx', '2025-02-04', 500000,
                 100, 50, 'cftc', '2025-02-08 00:00:00')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO china_property_data
                (indicator_code, metric_name, category, tier, frequency, report_date,
                 metric_value, unit, vendor_ticker, source, dataset_version, ingested_at)
                VALUES
                ('CN_PROP_SALES', 'Property Sales', 'sales', 'tier1', 'monthly',
                 '2025-01-31', 123.45, 'index', 'S0000001', 'wind', 'v1', '2025-02-15 00:00:00')
                """
            )
        )

    svc = DatasetService(SQLDatasetRepository(engine))

    # CFTC COT: 3 business days lag (Tue 2025-02-04 -> Fri 2025-02-07 15:30 NY)
    cftc_before = svc.load(
        DatasetRequest(
            dataset_id="free.cftc_cot.history",
            filters={"contract_code": "099741", "start_date": "2025-01-01", "end_date": "2025-03-01"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 2, 6, 22, 0, tzinfo=timezone.utc),
        )
    )
    cftc_after = svc.load(
        DatasetRequest(
            dataset_id="free.cftc_cot.history",
            filters={"contract_code": "099741", "start_date": "2025-01-01", "end_date": "2025-03-01"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 2, 8, 12, 0, tzinfo=timezone.utc),
        )
    )
    assert cftc_before.data is None or cftc_before.data.empty
    assert cftc_after.status == DataStatus.DEGRADED
    assert cftc_after.data is not None and len(cftc_after.data) == 1
    assert cftc_after.data.attrs.get("pit_grading") == 2
    assert int(cftc_after.data.iloc[0]["grading"]) == 2
    assert pd.Timestamp(cftc_after.data.iloc[0]["real_date"]).date().isoformat() == "2025-02-07"
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in cftc_after.warnings)

    # China property macro: 20 business days lag (2025-01-31 + 20 bdays -> 2025-02-28 10:00 Shanghai)
    cn_before = svc.load(
        DatasetRequest(
            dataset_id="macro.china.property.history",
            filters={"indicator_code": "CN_PROP_SALES", "start_date": "2025-01-01", "end_date": "2025-03-31"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 2, 20, 12, 0, tzinfo=timezone.utc),
        )
    )
    cn_after = svc.load(
        DatasetRequest(
            dataset_id="macro.china.property.history",
            filters={"indicator_code": "CN_PROP_SALES", "start_date": "2025-01-01", "end_date": "2025-03-31"},
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime(2025, 3, 1, 12, 0, tzinfo=timezone.utc),
        )
    )
    assert cn_before.data is None or cn_before.data.empty
    assert cn_after.status == DataStatus.DEGRADED
    assert cn_after.data is not None and len(cn_after.data) == 1
    assert cn_after.data.attrs.get("pit_grading") == 2
    assert int(cn_after.data.iloc[0]["grading"]) == 2
    assert pd.Timestamp(cn_after.data.iloc[0]["real_date"]).date().isoformat() == "2025-02-28"
    assert any(w.code == "REVISED_PROXY_LAG_SHIFTED" for w in cn_after.warnings)


def test_end_to_end_strategy_and_matrix_perturbation_invariance():
    rng = np.random.default_rng(42)

    # 1. FXOptionStraddleAdapter
    idx_fx = pd.bdate_range("2026-01-02", periods=60)
    fx_df = pd.DataFrame(
        {"close_price": 1350.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, 60)))},
        index=idx_fx,
    )
    straddle = FXOptionStraddleAdapter({"tenor": "1W", "target_delta": 0.25, "direction": "short"})
    assert_pit_invariance(
        lambda d: straddle.generate_signals(d)["total_strat_pnl"],
        fx_df,
        probe_idx=35,
    )

    # 2. KRWFlowBasketSignal
    idx_krw = pd.bdate_range("2025-01-02", periods=90)
    krw_prices = pd.DataFrame(
        {
            "KWN+1M Curncy": 1350.0 + np.cumsum(rng.normal(0.0, 2.0, 90)),
            "USDCNH Curncy": 7.2 + np.cumsum(rng.normal(0.0, 0.01, 90)),
            "SPY US Equity": 500.0 + np.cumsum(rng.normal(0.0, 2.0, 90)),
            "SOXX US Equity": 220.0 + np.cumsum(rng.normal(0.0, 1.5, 90)),
        },
        index=idx_krw,
    )
    kospfnet = pd.Series(rng.normal(0.0, 150.0, 90), index=idx_krw, name="KOSPFNET Index")
    krw_sig = KRWFlowBasketSignal(window=20)
    krw_sig.basket_tickers = ["USDCNH Curncy", "SPY US Equity", "SOXX US Equity"]
    assert_pit_invariance(
        lambda d: krw_sig.generate_flow_signal(
            d, kospfnet, method="ridge", z_window=15, align_clock=CLOCK_ASIA_CLOSE
        )["target_position"],
        krw_prices,
        probe_idx=60,
    )

    # 3. GlobalRatesPCA
    idx_rates = pd.bdate_range("2025-01-02", periods=100)
    f1 = np.cumsum(rng.normal(0.0, 0.03, 100))
    yields_df = pd.DataFrame(
        {
            "US2Y": 4.0 + f1 + rng.normal(0.0, 0.005, 100),
            "US5Y": 4.1 + f1 + rng.normal(0.0, 0.005, 100),
            "US10Y": 4.3 + f1 + rng.normal(0.0, 0.005, 100),
            "US30Y": 4.5 + f1 + rng.normal(0.0, 0.005, 100),
        },
        index=idx_rates,
    )
    pca = GlobalRatesPCA(window=30)
    assert_pit_invariance(
        lambda d: pca.extract_principal_components(d)["PC1_Level"],
        yields_df,
        probe_idx=60,
    )

    # 4. matrix/rates_fly_runner._extract_funding_series
    idx_fund = pd.bdate_range("2025-01-02", periods=12)
    raw_fund = pd.Series([np.nan, np.nan, 4.25, 4.25, 4.30, 4.30, 4.35, 4.35, 4.40, 4.40, 4.40, 4.40], index=idx_fund)
    fund_1 = _extract_funding_series(raw_fund, idx_fund)
    raw_fund_shock = raw_fund.copy()
    raw_fund_shock.iloc[6:] += 4.0
    fund_2 = _extract_funding_series(raw_fund_shock, idx_fund)
    np.testing.assert_allclose(fund_1.iloc[:6].to_numpy(float), fund_2.iloc[:6].to_numpy(float), atol=1e-12, equal_nan=True)

    # 5. matrix/metrics_adapter._compute_return_kpis
    rets_1 = np.array([0.002, -0.001, 0.003, -0.002, 0.001] * 12, dtype=float)
    rets_2 = rets_1.copy()
    rets_2[40:] *= 15.0
    k1 = _compute_return_kpis(rets_1, target_vol_pct=10.0)
    k2 = _compute_return_kpis(rets_2, target_vol_pct=10.0)
    np.testing.assert_allclose(
        np.asarray(k1["vol_target_equity"], dtype=float)[:40],
        np.asarray(k2["vol_target_equity"], dtype=float)[:40],
        atol=1e-12,
    )

from __future__ import annotations

import importlib
import inspect
import sys
import types
from datetime import date, datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

if "backtrader" not in sys.modules:
    _bt = types.ModuleType("backtrader")
    _bt.Strategy = object
    _bt.indicators = types.SimpleNamespace(Momentum=lambda *args, **kwargs: None)
    sys.modules["backtrader"] = _bt

from src.backtest.event_study_engine import EventStudyEngine
from src.backtest import hsi_morning_momentum
from src.backtest.pit_clock import CLOCK_ASIA_CLOSE, assert_pit_invariance
from src.data.access.context import snapshot_context
from src.data.access.requests import DatasetRequest
from src.data.access.types import AccessPolicy, DataResult, DataStatus
from src.strategies.backtest_adapters import KRWFlowAdapter, VRPAdapter
from src.strategies.fx_option_straddle import FXOptionStraddleAdapter
from src.strategies.global_rates_pca import GlobalRatesPCA
from src.strategies.krw_flow_basket import KRWFlowBasketSignal


def test_krw_flow_basket_pca_and_ridge_exclude_target_bar_from_fit():
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2025-01-02", periods=100)
    df = pd.DataFrame({
        "krw": np.cumsum(rng.normal(0, 0.005, 100)) + 1350.0,
        "spx": np.cumsum(rng.normal(0, 0.01, 100)) + 5000.0,
        "sox": np.cumsum(rng.normal(0, 0.015, 100)) + 4500.0,
        "us10y": np.cumsum(rng.normal(0, 0.02, 100)) + 4.2,
    }, index=idx)
    sig = KRWFlowBasketSignal(window=30)
    probe = 65

    x_ret = df[["spx", "sox", "us10y"]].pct_change().dropna()
    y_ret = df["krw"].pct_change().dropna()
    r1_ridge = sig.calculate_residuals_ridge(x_ret, y_ret)
    r1_pca = sig.calculate_residuals_pca(x_ret, y_ret)

    df_s = df.copy()
    df_s.iloc[probe, df_s.columns.get_loc("krw")] *= 1.10
    x_ret_s = df_s[["spx", "sox", "us10y"]].pct_change().dropna()
    y_ret_s = df_s["krw"].pct_change().dropna()
    r2_ridge = sig.calculate_residuals_ridge(x_ret_s, y_ret_s)
    r2_pca = sig.calculate_residuals_pca(x_ret_s, y_ret_s)

    dy_diff = df_s["krw"].pct_change().iloc[probe] - df["krw"].pct_change().iloc[probe]
    assert abs((r2_ridge.iloc[probe - 1] - r1_ridge.iloc[probe - 1]) - dy_diff) < 1e-10
    assert abs((r2_pca.iloc[probe - 1] - r1_pca.iloc[probe - 1]) - dy_diff) < 1e-10

    assert_pit_invariance(
        lambda d: sig.calculate_residuals_ridge(
            d[["spx", "sox", "us10y"]].pct_change(), d["krw"].pct_change()
        ),
        df,
        probe_idx=probe,
    )
    assert_pit_invariance(
        lambda d: sig.calculate_residuals_pca(
            d[["spx", "sox", "us10y"]].pct_change(), d["krw"].pct_change()
        ),
        df,
        probe_idx=probe,
    )


def test_krw_flow_basket_generate_flow_signal_applies_asia_close_lag():
    rng = np.random.default_rng(19)
    idx = pd.bdate_range("2025-01-02", periods=90)
    prices = pd.DataFrame({
        "KWN+1M Curncy": 1350.0 + np.cumsum(rng.normal(0, 2.0, 90)),
        "SPY US Equity": 500.0 + np.cumsum(rng.normal(0, 2.0, 90)),
        "SOXX US Equity": 220.0 + np.cumsum(rng.normal(0, 1.5, 90)),
    }, index=idx)
    prices["USDCNH Curncy"] = 7.2 + np.cumsum(rng.normal(0, 0.01, 90))
    kospfnet = pd.Series(rng.normal(0, 200.0, 90), index=idx, name="KOSPFNET Index")

    sig = KRWFlowBasketSignal(window=20)
    sig.basket_tickers = ["USDCNH Curncy", "SPY US Equity", "SOXX US Equity"]
    out = sig.generate_flow_signal(prices, kospfnet, method="ridge", z_window=15, align_clock=CLOCK_ASIA_CLOSE)
    assert "target_position" in out.columns

    # Same-day shock to NY ETF regressors at bar `t` must NOT affect day `t` residual under CLOCK_ASIA_CLOSE
    probe = 60
    prices_shock = prices.copy()
    prices_shock.iloc[probe, prices_shock.columns.get_loc("SPY US Equity")] += 100.0
    out_shock = sig.generate_flow_signal(prices_shock, kospfnet, method="ridge", z_window=15, align_clock=CLOCK_ASIA_CLOSE)
    assert np.isclose(out["krw_residual"].iloc[probe], out_shock["krw_residual"].iloc[probe], atol=1e-12)
    assert_pit_invariance(
        lambda d: sig.generate_flow_signal(d, kospfnet, method="ridge", z_window=15, align_clock=CLOCK_ASIA_CLOSE)["target_position"],
        prices,
        probe_idx=probe,
    )


def test_global_rates_pca_is_strictly_out_of_sample_and_sign_continuous():
    rng = np.random.default_rng(11)
    idx = pd.bdate_range("2025-01-02", periods=100)
    f1 = np.cumsum(rng.normal(0, 0.03, 100))
    df = pd.DataFrame({
        "US2Y": 4.0 + f1 + rng.normal(0, 0.005, 100),
        "US5Y": 4.1 + f1 + rng.normal(0, 0.005, 100),
        "US10Y": 4.3 + f1 + rng.normal(0, 0.005, 100),
        "US30Y": 4.5 + f1 + rng.normal(0, 0.005, 100),
    }, index=idx)
    pca = GlobalRatesPCA(window=30)
    pcs1 = pca.extract_principal_components(df)
    assert_pit_invariance(lambda d: pca.extract_principal_components(d)["PC1_Level"], df, probe_idx=60)
    assert pcs1["PC1_Level"].dropna().shape[0] >= 50

    # Sign continuity verified via dot-product check on consecutive eigenvectors
    hist = getattr(pca, "components_history_", None)
    assert hist is not None and len(hist) >= 50
    ordered_dates = sorted(hist.keys())
    for d_prev, d_curr in zip(ordered_dates[:-1], ordered_dates[1:]):
        k_lim = min(len(hist[d_prev]), len(hist[d_curr]))
        for k in range(k_lim):
            assert float(np.dot(hist[d_curr][k], hist[d_prev][k])) >= 0.0


def test_momentum_backtest_imports_cleanly_without_network_side_effects():
    mod = importlib.import_module("src.strategies.momentum_backtest")
    assert hasattr(mod, "compute_causal_momentum_returns")
    idx = pd.bdate_range("2025-01-02", periods=30)
    df = pd.DataFrame({"A": np.linspace(100.0, 130.0, 30)}, index=idx)
    assert_pit_invariance(lambda d: mod.compute_causal_momentum_returns(d, lookback=5)["A"], df, probe_idx=20)

    # Reverse-chronological input must still sort ascending and avoid future leakage
    df_rev = df.iloc[::-1].copy()
    res_sorted = mod.compute_causal_momentum_returns(df, lookback=5)
    res_rev = mod.compute_causal_momentum_returns(df_rev, lookback=5)
    pd.testing.assert_frame_equal(res_sorted, res_rev)


def test_fx_option_straddle_has_no_bfill_and_is_pit_invariant():
    src = inspect.getsource(FXOptionStraddleAdapter)
    assert ".bfill()" not in src
    assert ".fillna(0.08)" not in src

    rng = np.random.default_rng(5)
    idx = pd.bdate_range("2026-01-02", periods=50)
    prices = 1350.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, 50)))
    df = pd.DataFrame({"close_price": prices}, index=idx)
    adapter = FXOptionStraddleAdapter({"tenor": "1W", "target_delta": 0.25, "direction": "short"})
    signals = adapter.generate_signals(df)

    # First 21 bars (0..20) have NaN rolling_rv -> signals and PnL stay strictly 0
    assert (signals.iloc[:21]["signal"] == 0.0).all()
    assert (signals.iloc[:21]["target_position"] == 0.0).all()
    assert (signals.iloc[:21]["total_strat_pnl"] == 0.0).all()

    assert_pit_invariance(lambda d: adapter.generate_signals(d)["total_strat_pnl"], df, probe_idx=30)


def test_backtest_adapters_use_backtest_policy_cutoff_and_bounded_ffill():
    expected_cutoff = datetime(2026, 7, 31, 23, 59, 59, tzinfo=timezone.utc)
    idx = pd.bdate_range("2026-07-01", periods=23)
    prices = pd.DataFrame({"close_price": np.linspace(100.0, 110.0, 23)}, index=idx)

    vix_calls = []
    vix_df = pd.DataFrame({"VIX Index": np.full(23, 18.0)}, index=idx)
    vrp_dao = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kw: vix_calls.append(kw) or SimpleNamespace(require_usable=lambda: vix_df)
        )
    )
    vrp = VRPAdapter({}, data_access=vrp_dao)
    vrp.generate_signals(prices)
    assert vix_calls[0]["policy"] is AccessPolicy.BACKTEST
    assert vix_calls[0]["knowledge_cutoff"] == expected_cutoff

    krw_calls = []
    krw_df = pd.DataFrame({"KWN+1M Curncy": np.linspace(1350.0, 1360.0, 23), "USDCNH Curncy": np.full(23, 7.2)}, index=idx)
    flow_df = pd.DataFrame({"KOSPFNET Index": np.full(23, 100.0)}, index=idx)
    def _krw_hist(**kw):
        krw_calls.append(kw)
        data = flow_df if kw.get("symbols") == ("KOSPFNET Index",) else krw_df
        return SimpleNamespace(require_usable=lambda: data)
    krw_dao = SimpleNamespace(market=SimpleNamespace(history=_krw_hist))
    krw = KRWFlowAdapter({"rolling_window": 10}, data_access=krw_dao)
    krw.generate_signals(prices)
    assert len(krw_calls) == 2
    for c in krw_calls:
        assert c["policy"] is AccessPolicy.BACKTEST
        assert c["knowledge_cutoff"] == expected_cutoff

    from src.strategies import backtest_adapters
    adapter_src = inspect.getsource(backtest_adapters)
    assert ".ffill()" not in adapter_src


def test_hsi_and_event_study_enforce_backtest_cutoff_and_roll_time_cut(monkeypatch):
    # 1. HSI database loader passes BACKTEST + knowledge_cutoff from end_date
    hsi_calls = []
    hsi_frame = pd.DataFrame([{
        "trade_time": "2026-07-27 09:15:00",
        "open_price": 25000.0, "high_price": 25010.0,
        "low_price": 24995.0, "close_price": 25005.0, "volume": 100,
    }])
    class _HsiDatasets:
        def load(self, request, **_kwargs):
            hsi_calls.append(request)
            return DataResult(data=hsi_frame, status=DataStatus.VALID)
    monkeypatch.setattr(hsi_morning_momentum, "unified_dao", SimpleNamespace(datasets=_HsiDatasets()), raising=False)
    hsi_morning_momentum.load_hsi_data_from_database(end_date=date(2026, 7, 27))
    assert len(hsi_calls) == 1
    assert isinstance(hsi_calls[0], DatasetRequest)
    assert hsi_calls[0].policy is AccessPolicy.BACKTEST
    assert hsi_calls[0].knowledge_cutoff == datetime(2026, 7, 27, 23, 59, 59, tzinfo=timezone.utc)

    # 2. EventStudyEngine enforces BACKTEST + knowledge_cutoff and shifts post-cutoff closes via DecisionClock
    mkt_calls = []
    dates = pd.bdate_range("2024-01-02", periods=60)
    spx_df = pd.DataFrame({"SPX Index": np.linspace(4700.0, 4800.0, 60)}, index=dates)
    fake_dao = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kw: mkt_calls.append(kw) or DataResult(data=spx_df, status=DataStatus.VALID)
        ),
        datasets=SimpleNamespace(load=lambda *a, **kw: DataResult(data=None, status=DataStatus.UNAVAILABLE)),
    )
    eng = EventStudyEngine(data_access=fake_dao)
    res_ny = eng.run_event_study(
        asset_class="Equities", ticker="SPX", trigger_dates=["2024-01-05"],
        holding_months=1, roll_time_cut="5pm_ny", roll_mode="none",
        simulation_date=date(2024, 3, 15),
    )
    res_asia = eng.run_event_study(
        asset_class="Equities", ticker="SPX", trigger_dates=["2024-01-05"],
        holding_months=1, roll_time_cut="asia_close", roll_mode="none",
        simulation_date=date(2024, 3, 15),
    )
    assert mkt_calls[0]["policy"] is AccessPolicy.BACKTEST
    assert mkt_calls[0]["knowledge_cutoff"].date() <= date(2024, 3, 15)
    assert res_ny["results_df"].iloc[0]["Entry Date"] == "2024-01-05"
    assert res_asia["results_df"].iloc[0]["Entry Date"] == "2024-01-08"

    # Intraday event release after 5pm NY shifts by +1 business day
    res_late = eng.run_event_study(
        asset_class="Equities", ticker="SPX", trigger_dates=["2024-01-05 18:00:00"],
        holding_months=1, roll_time_cut="5pm_ny", roll_mode="none",
        simulation_date=date(2024, 3, 15),
    )
    assert res_late["results_df"].iloc[0]["Entry Date"] == "2024-01-08"


def test_fx_option_straddle_no_hedge_mode_and_warmup_invariance():
    rng = np.random.default_rng(13)
    idx = pd.bdate_range("2026-01-02", periods=45)
    df = pd.DataFrame({"close_price": 1350.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, 45)))}, index=idx)
    adapter = FXOptionStraddleAdapter({"tenor": "1W", "target_delta": 0.25, "direction": "short", "hedge_freq": "no_hedge"})
    signals = adapter.generate_signals(df)
    assert not signals.empty
    assert (signals.iloc[:21]["signal"] == 0.0).all()
    assert (signals.iloc[:21]["total_strat_pnl"] == 0.0).all()
    assert (signals["hedge_pnl"] == 0.0).all()
    assert_pit_invariance(lambda d: adapter.generate_signals(d)["total_strat_pnl"], df, probe_idx=30)


def _install_fake_event_study_dao(monkeypatch, event_study_engine, tmp_path):
    monkeypatch.setattr(event_study_engine, "_EVENT_STUDY_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(event_study_engine, "_MEMORY_CACHE", {})
    dates = pd.bdate_range("2024-01-02", periods=60)
    usdjpy_df = pd.DataFrame({"USDJPY Curncy": np.linspace(145.0, 150.0, 60)}, index=dates)
    carry_df = pd.DataFrame({
        "pair": ["USDJPY"] * 60,
        "analysis_date": dates,
        "carry_bps": np.full(60, 400.0),
    })
    dataset_calls: list[DatasetRequest] = []
    fake_default_dao = SimpleNamespace(
        market=SimpleNamespace(history=lambda **_kw: DataResult(data=usdjpy_df, status=DataStatus.VALID)),
        datasets=SimpleNamespace(
            load=lambda req, **_kw: dataset_calls.append(req) or DataResult(data=carry_df, status=DataStatus.VALID)
        ),
    )
    monkeypatch.setattr(event_study_engine, "dao", fake_default_dao)
    return dataset_calls


def test_event_study_default_dao_uses_backtest_dataset_without_fxcarry_bypass_or_pickle(monkeypatch, tmp_path):
    from src.backtest import event_study_engine

    es_src = inspect.getsource(event_study_engine)
    assert "pickle" not in es_src
    assert "FXCarryEngine.fetch_fx_carry_data" not in es_src
    assert ".ffill()" not in es_src

    dataset_calls = _install_fake_event_study_dao(monkeypatch, event_study_engine, tmp_path)
    eng = EventStudyEngine()
    res = eng.run_event_study(
        asset_class="FX", ticker="USDJPY", trigger_dates=["2024-01-05"],
        holding_months=1, roll_time_cut="5pm_ny", roll_mode="canonical_annualized_bps",
        simulation_date=date(2024, 3, 15),
    )
    assert res["success"] is True
    assert len(dataset_calls) == 1
    assert isinstance(dataset_calls[0], DatasetRequest)
    assert dataset_calls[0].dataset_id == "analytics.fx_carry.history"
    assert dataset_calls[0].policy is AccessPolicy.BACKTEST
    assert dataset_calls[0].knowledge_cutoff == datetime(2024, 3, 15, 23, 59, 59, tzinfo=timezone.utc)


def test_event_study_cache_key_isolates_roll_time_cut_context_and_intraday_cutoff(monkeypatch, tmp_path):
    from src.backtest import event_study_engine

    dataset_calls = _install_fake_event_study_dao(monkeypatch, event_study_engine, tmp_path)
    eng = EventStudyEngine()
    base_kw = dict(asset_class="FX", ticker="USDJPY", trigger_dates=["2024-01-05"], holding_months=1, roll_mode="canonical_annualized_bps")

    # (a) roll_time_cut=None (NY_CLOSE 17:00 America/New_York) must NOT collide with "16:30" (Asia/Hong_Kong)
    assert eng.run_event_study(**base_kw, roll_time_cut=None, simulation_date=date(2024, 3, 15))["success"] is True
    assert eng.run_event_study(**base_kw, roll_time_cut="16:30", simulation_date=date(2024, 3, 15))["success"] is True
    assert len(dataset_calls) == 2

    # (b) Differing snapshot_context knowledge_cutoff must produce distinct cache keys
    cutoff_a = datetime(2024, 2, 10, 12, 0, tzinfo=timezone.utc)
    cutoff_b = datetime(2024, 3, 10, 12, 0, tzinfo=timezone.utc)
    with snapshot_context(policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff_a):
        eng.run_event_study(**base_kw, roll_time_cut="5pm_ny")
    with snapshot_context(policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff_b):
        eng.run_event_study(**base_kw, roll_time_cut="5pm_ny")
    assert len(dataset_calls) == 4
    assert dataset_calls[2].knowledge_cutoff == cutoff_a
    assert dataset_calls[3].knowledge_cutoff == cutoff_b

    # (c) Intraday simulation_date datetime must preserve exact UTC timestamp, not widen to 23:59:59 UTC
    intraday_sim = datetime(2024, 3, 15, 14, 30, tzinfo=timezone.utc)
    res_intra = eng.run_event_study(**base_kw, roll_time_cut="5pm_ny", simulation_date=intraday_sim)
    assert len(dataset_calls) == 5
    assert dataset_calls[4].knowledge_cutoff == intraday_sim
    assert len(list(tmp_path.glob("*.json"))) == 5

    # (d) Memory cache reads return independent copies (caller mutation cannot poison cache)
    res_intra["summary"]["Total Trades"] = -999
    res_intra["results_df"].iloc[0, 0] = "MUTATED"
    res_cached = eng.run_event_study(**base_kw, roll_time_cut="5pm_ny", simulation_date=intraday_sim)
    assert len(dataset_calls) == 5
    assert res_cached["summary"]["Total Trades"] == 1
    assert res_cached["results_df"].iloc[0, 0] != "MUTATED"


def test_event_study_tz_aware_trigger_converts_to_roll_clock_local_day():
    dates = pd.bdate_range("2024-01-02", periods=60)
    spx_df = pd.DataFrame({"SPX Index": np.linspace(4700.0, 4800.0, 60)}, index=dates)
    fake_dao = SimpleNamespace(
        market=SimpleNamespace(history=lambda **_kw: DataResult(data=spx_df, status=DataStatus.VALID)),
        datasets=SimpleNamespace(load=lambda *_a, **_kw: DataResult(data=None, status=DataStatus.UNAVAILABLE)),
    )
    eng = EventStudyEngine(data_access=fake_dao)
    # 2024-01-06 01:00:00+08:00 == 2024-01-05 12:00:00-05:00 (before 17:00 NY close on 2024-01-05)
    res_before = eng.run_event_study(
        asset_class="Equities", ticker="SPX", trigger_dates=["2024-01-06 01:00:00+08:00"],
        holding_months=1, roll_time_cut="5pm_ny", roll_mode="none",
        simulation_date=date(2024, 3, 15),
    )
    assert res_before["results_df"].iloc[0]["Entry Date"] == "2024-01-05"

    # 2024-01-06 07:00:00+08:00 == 2024-01-05 18:00:00-05:00 (after 17:00 NY close -> shifts to 2024-01-08)
    res_after = eng.run_event_study(
        asset_class="Equities", ticker="SPX", trigger_dates=["2024-01-06 07:00:00+08:00"],
        holding_months=1, roll_time_cut="5pm_ny", roll_mode="none",
        simulation_date=date(2024, 3, 15),
    )
    assert res_after["results_df"].iloc[0]["Entry Date"] == "2024-01-08"

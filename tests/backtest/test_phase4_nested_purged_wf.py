"""Unified Phase 2 (Step 3A) tests: Warmup-preserving Nested Purged WF (expanding/rolling/kfold) & legacy purge."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.backtest.data import BacktestData
from src.backtest.optimization import WalkForwardAnalysis, run_walk_forward_backtest


def _make_bt_data(n: int = 360, seed: int = 17, symbol: str = "WF_FX") -> BacktestData:
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    prices = 100.0 * np.exp(
        0.0004 * t + 0.09 * np.sin(2.0 * np.pi * t / 70.0) + np.cumsum(rng.normal(0.0, 0.004, size=n))
    )
    dates = pd.bdate_range("2022-01-03", periods=n)
    df = pd.DataFrame(
        {"open_price": prices * 0.999, "high_price": prices * 1.004, "low_price": prices * 0.996, "close_price": prices, "volume": 1e6},
        index=dates,
    )
    return BacktestData().load_from_dataframe(df, symbol=symbol)


def test_warmup_preservation_eliminates_cold_start_zeros_in_oos_fold():
    # Smooth upward trend so fast SMA(10) > slow SMA(50) and 50d momentum > 0 throughout OOS folds.
    # Without trailing warmup (warmup_bars=0), a ~55-bar test fold has 0 active bars in its first 45 bars!
    dates = pd.bdate_range("2022-01-03", periods=300)
    rng = np.random.default_rng(19)
    prices = 100.0 * np.exp(0.002 * np.arange(300) + np.cumsum(rng.normal(0.0, 0.002, size=300)))
    df = pd.DataFrame(
        {"open_price": prices * 0.999, "high_price": prices * 1.002, "low_price": prices * 0.998, "close_price": prices, "volume": 1e6},
        index=dates,
    )
    bt_data = BacktestData().load_from_dataframe(df, symbol="TREND_FX")

    res_warm = run_walk_forward_backtest(
        data=bt_data,
        strategy_type="momentum",
        param_grid={"mom_period": [50], "threshold": [0.01]},
        wf_mode="expanding",
        n_splits=4,
        purge_gap=5,
        warmup_bars=60,
    )
    res_cold = run_walk_forward_backtest(
        data=bt_data,
        strategy_type="momentum",
        param_grid={"mom_period": [50], "threshold": [0.01]},
        wf_mode="expanding",
        n_splits=4,
        purge_gap=5,
        warmup_bars=0,
    )
    assert res_warm["data_status"] == "VALID"
    assert res_warm["warmup_bars"] == 60
    first_fold_start = res_warm["windows"][0]["test_start"]
    first_10_warm = res_warm["oos_returns"].loc[first_fold_start:].iloc[:10]
    first_10_cold = res_cold["oos_returns"].loc[first_fold_start:].iloc[:10]
    assert int((first_10_warm.abs() > 1e-12).sum()) >= 8
    assert int((first_10_cold.abs() > 1e-12).sum()) == 0


def test_purged_kfold_evaluates_disjoint_segments_without_cross_gap_jump():
    dates = pd.bdate_range("2022-01-03", periods=240)
    prices = np.full(240, 100.0, dtype=float)
    prices[:80] = 100.0 * np.exp(np.linspace(0.0, 0.05, 80))
    prices[80:160] = np.linspace(prices[79], 200.0, 80)
    prices[160:] = 200.0 * np.exp(np.linspace(0.0, 0.05, 80))
    df = pd.DataFrame(
        {"open_price": prices, "high_price": prices, "low_price": prices, "close_price": prices, "volume": 1e6},
        index=dates,
    )
    bt_data = BacktestData().load_from_dataframe(df, symbol="GAP_TEST")

    res = run_walk_forward_backtest(
        data=bt_data,
        strategy_type="sma_crossover",
        param_grid={"fast_period": [5, 10], "slow_period": [15, 20]},
        wf_mode="kfold",
        n_splits=3,
        purge_gap=5,
        embargo_pct=0.02,
    )
    assert res["data_status"] == "VALID"
    assert res["wf_mode"] == "kfold"
    assert len(res["windows"]) == 3
    assert float(res["is_returns"].abs().max()) < 0.05


def test_nested_purged_walk_forward_and_trials_sr_var_dsr():
    bt_data = _make_bt_data(420, seed=31)
    res = run_walk_forward_backtest(
        data=bt_data,
        strategy_type="sma_crossover",
        param_grid={"fast_period": [5, 10], "slow_period": [20, 35]},
        wf_mode="expanding",
        n_splits=3,
        purge_gap=5,
        nested=True,
        inner_splits=2,
    )
    assert res["data_status"] == "VALID"
    assert res["nested"] is True
    assert len(res["windows"]) == 3
    assert all("inner_oos_score" in w for w in res["windows"])
    assert res["trials_sr_var"] is not None and res["trials_sr_var"] >= 0.0
    assert 0.0 <= res["dsr"]["dsr"] <= 1.0


def test_legacy_walk_forward_analysis_enforces_purge_gap():
    bt_data = _make_bt_data(360, seed=55)
    wfa = WalkForwardAnalysis(
        data=bt_data,
        strategy_type="sma_crossover",
        train_size=120,
        test_size=40,
        step_size=40,
        purge_gap=5,
        embargo_pct=0.01,
    )
    res = wfa.optimize({"fast_period": [5, 10], "slow_period": [20]}, verbose=False)
    dates = list(next(iter(bt_data.data.values())).index)
    pos = {d: i for i, d in enumerate(dates)}
    assert len(res["windows"]) >= 2
    for w in res["windows"]:
        assert pos[w["test_start"]] - pos[w["train_end"]] > 5

"""TDD tests for Walk-Forward Backtesting, Parameter Sensitivity & Block Bootstrapping."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.backtest import (
    BacktestData,
    PurgedWalkForwardAnalysis,
    analyze_parameter_sensitivity,
    bootstrap_performance_ci,
    run_walk_forward_backtest,
)
from src.backtest.metrics import PerformanceMetrics
from src.backtest.pnl_vector import RollSpec
from src.backtest.validation import (
    PurgedWalkForwardCV,
    compute_plateau_score,
    export_html_tearsheet,
)


def _make_ohlcv(prices: np.ndarray, start: str = "2023-01-02") -> pd.DataFrame:
    dates = pd.bdate_range(start=start, periods=len(prices))
    return pd.DataFrame(
        {
            "open_price": prices * 0.999,
            "high_price": prices * 1.005,
            "low_price": prices * 0.995,
            "close_price": prices,
            "volume": np.full(len(prices), 1_000_000.0),
        },
        index=dates,
    )


def test_purged_cv_expanding_and_rolling_zero_overlap():
    n_samples, purge = 240, 6
    exp_splits = PurgedWalkForwardCV(n_splits=4, purge_gap=purge, mode="expanding").split(n_samples)
    rol_splits = PurgedWalkForwardCV(n_splits=4, purge_gap=purge, mode="rolling", train_window=40).split(n_samples)

    assert len(exp_splits) == 4 and len(rol_splits) == 4
    exp_lens = [len(tr) for tr, _ in exp_splits]
    assert exp_lens[-1] > exp_lens[0]
    for (tr_e, te_e), (tr_r, te_r) in zip(exp_splits, rol_splits):
        assert int(te_e[0]) - int(tr_e[-1]) > purge
        assert int(te_r[0]) - int(tr_r[-1]) > purge
        assert len(tr_r) <= 40


def test_walk_forward_rolling_and_expanding_stitched_oos_and_stability():
    rng = np.random.default_rng(11)
    t = np.arange(320)
    prices = 100.0 * np.exp(0.0005 * t + 0.08 * np.sin(2.0 * np.pi * t / 75.0) + np.cumsum(rng.normal(0.0, 0.005, size=320)))
    df = _make_ohlcv(prices)
    bt_data = BacktestData().load_from_dataframe(df, symbol="TESTFX")
    pos_map = {d: i for i, d in enumerate(df.index)}

    for wf_mode in ("expanding", "rolling"):
        res = run_walk_forward_backtest(
            data=bt_data,
            strategy_type="sma_crossover",
            param_grid={"fast_period": [5, 10], "slow_period": [20, 30]},
            wf_mode=wf_mode,
            n_splits=3,
            purge_gap=5,
            train_window=60 if wf_mode == "rolling" else None,
            commission_rate=0.0002,
            slippage=0.0001,
        )
        assert res["data_status"] == "VALID"
        assert len(res["windows"]) == 3
        for w in res["windows"]:
            assert pos_map[w["test_start"]] - pos_map[w["train_end"]] > 5
            assert {"train_sharpe", "test_sharpe", "test_return", "test_max_dd"}.issubset(w)
        assert len(res["oos_returns"]) > 30
        assert len(res["oos_equity_curve"]) == len(res["oos_returns"])
        assert 0.0 <= res["parameter_stability"]["stability_ratio"] <= 1.0
        assert 0.0 <= res["dsr"]["dsr"] <= 1.0


def test_walk_forward_uses_adapter_factory_and_forwards_context():
    rng = np.random.default_rng(21)
    prices = 100.0 * np.cumprod(1.0 + rng.normal(0.0004, 0.008, size=240))
    bt_data = BacktestData().load_from_dataframe(_make_ohlcv(prices), symbol="EURUSD Curncy")
    calls = []

    def fake_factory(strategy_type, params, bt_data=None, symbol=None):
        calls.append((strategy_type, dict(params), symbol, type(bt_data).__name__))
        from src.backtest.strategy import create_strategy
        return create_strategy("momentum", {"mom_period": params.get("mom_period", 10), "threshold": 0.0})

    roll_spec = RollSpec(mode="daily_bps", value_bps=0.2, source="test", strict=False)
    res = PurgedWalkForwardAnalysis(
        data=bt_data, strategy_type="custom_adapter", n_splits=2, purge_gap=4,
        wf_mode="expanding", mode="vectorized", roll_spec=roll_spec,
        symbol="EURUSD Curncy", strategy_factory=fake_factory,
    ).optimize({"mom_period": [5, 10]})

    assert res["data_status"] == "VALID"
    assert len(calls) >= 4
    assert all(c[2] == "EURUSD Curncy" and c[3] == "BacktestData" for c in calls)


def test_walk_forward_returns_unavailable_on_short_or_empty_data():
    empty_res = run_walk_forward_backtest(BacktestData(), "sma_crossover", {"fast_period": [5]})
    assert empty_res["data_status"] == "UNAVAILABLE"
    short_df = _make_ohlcv(np.linspace(100.0, 105.0, 10))
    short_bt = BacktestData().load_from_dataframe(short_df, symbol="SHORT")
    short_res = run_walk_forward_backtest(short_bt, "sma_crossover", {"fast_period": [5]}, n_splits=3)
    assert short_res["data_status"] == "UNAVAILABLE"


def test_plateau_score_distinguishes_robust_plateau_from_isolated_spike():
    plateau_df = pd.DataFrame(
        [[1.40, 1.50, 1.45], [1.48, 1.60, 1.52], [1.38, 1.44, 1.42]],
        index=[20, 30, 40], columns=[5, 10, 15],
    )
    plat_res = compute_plateau_score(plateau_df, plateau_threshold=0.75)
    assert plat_res["plateau_score"] == 1.0
    assert plat_res["plateau_status"] == "ROBUST_PLATEAU"
    assert plat_res["overfit_spike_warning"] is False

    spike_df = pd.DataFrame(
        [[-0.30, -0.20, -0.10], [-0.40, 2.50, -0.25], [-0.15, -0.35, 0.10]],
        index=[20, 30, 40], columns=[5, 10, 15],
    )
    spike_res = compute_plateau_score(spike_df, plateau_threshold=0.75)
    assert spike_res["plateau_score"] == 0.0
    assert spike_res["plateau_status"] == "OVERFIT_SPIKE"
    assert spike_res["overfit_spike_warning"] is True


def test_analyze_parameter_sensitivity_vectorized_and_adapter_paths():
    rng = np.random.default_rng(33)
    t = np.arange(320)
    prices = 100.0 * np.exp(0.0004 * t + 0.10 * np.sin(2.0 * np.pi * t / 80.0) + np.cumsum(rng.normal(0.0, 0.005, size=320)))
    bt_data = BacktestData().load_from_dataframe(_make_ohlcv(prices), symbol="SENSFX")

    vec_res = analyze_parameter_sensitivity(
        bt_data, "sma_crossover", base_params={"fast_period": 10, "slow_period": 30},
        param_x="fast_period", x_values=[5, 10, 15], param_y="slow_period", y_values=[25, 35, 45],
    )
    assert vec_res["data_status"] == "VALID"
    assert vec_res["engine"] == "vectorized"
    assert vec_res["sharpe_matrix"].shape == (3, 3)
    assert 0.0 <= vec_res["dsr"]["dsr"] <= 1.0
    assert 0.0 <= vec_res["pbo"]["pbo"] <= 1.0

    adp_res = analyze_parameter_sensitivity(
        bt_data, "mean_reversion", base_params={"bb_period": 20, "bb_std": 2.0},
        param_x="bb_period", param_y="bb_std",
    )
    assert adp_res["data_status"] == "VALID"
    assert adp_res["engine"] == "adapter"
    assert adp_res["sharpe_matrix"].shape == (5, 5)
    assert "plateau_score" in adp_res["plateau"]


def test_bootstrap_ci_preserves_autocorrelation_determinism_and_guards(tmp_path: Path):
    rng = np.random.default_rng(77)
    n_obs = 400
    ar_ret = np.empty(n_obs, dtype=float)
    eps = rng.normal(0.0, 0.006, size=n_obs)
    ar_ret[0] = 0.0008 + eps[0]
    for i in range(1, n_obs):
        ar_ret[i] = 0.0003 + 0.65 * ar_ret[i - 1] + eps[i]

    dates = pd.bdate_range("2023-01-02", periods=n_obs)
    ret_s = pd.Series(ar_ret, index=dates)

    res_iid = bootstrap_performance_ci(ret_s, method="iid", n_bootstrap=600, seed=123)
    res_stat_a = bootstrap_performance_ci(ret_s, method="stationary", n_bootstrap=600, block_size=12, seed=123)
    res_stat_b = bootstrap_performance_ci(ret_s, method="stationary", n_bootstrap=600, block_size=12, seed=123)
    res_circ = bootstrap_performance_ci(ret_s, method="circular_block", n_bootstrap=600, block_size=12, seed=123)

    assert res_stat_a == res_stat_b
    assert res_stat_a["data_status"] == "VALID" and res_circ["data_status"] == "VALID"
    assert res_stat_a["sharpe"]["std"] > res_iid["sharpe"]["std"]
    assert res_circ["sharpe"]["std"] > res_iid["sharpe"]["std"]
    assert res_stat_a["sharpe"]["ci_low"] <= res_stat_a["sharpe"]["median"] <= res_stat_a["sharpe"]["ci_high"]

    for bad in [pd.Series(dtype=float), pd.Series(ar_ret[:19]), pd.Series(np.full(50, 0.001)), pd.Series(np.full(30, np.nan))]:
        bad_res = bootstrap_performance_ci(bad, n_bootstrap=100, seed=1)
        assert bad_res["data_status"] == "UNAVAILABLE"

    pm = PerformanceMetrics(returns=ret_s)
    pm.compute_bootstrap_ci(method="stationary", n_bootstrap=200, seed=7)
    d = pm.to_dict()
    assert "bootstrap_sharpe_ci_low" in d and "bootstrap_p_value" in d

    html = export_html_tearsheet(ret_s, bootstrap_result=res_stat_a, output_path=tmp_path / "boot_tear.html")
    assert "Statistical Block Bootstrap Confidence Intervals" in html
    assert "95% Sharpe CI" in html

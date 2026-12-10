"""
TDD tests for Task 7: Econometric Inference, Nested Walk-Forward Optimizer & Parameter Plateau Analysis.
"""

from __future__ import annotations

import warnings

import numpy as np
import pytest

from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.backtester import BacktestConfig
from src.pricing.rates.fixing_predictor.optimizer import (
    DEFAULT_SEARCH_GRID,
    NestedWFResult,
    _tune_threshold_on_records,
    build_default_search_grid,
    run_nested_walk_forward_optimization,
    run_parameter_sensitivity_2d,
)
from src.pricing.rates.fixing_predictor.statistics import (
    christoffersen_independence_test,
    clark_west_test,
    cscv_loss_pbo,
    diebold_mariano_hac,
    hansen_spa_bootstrap,
    kupiec_pof_test,
    pinball_loss,
    winkler_interval_score,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId


@pytest.mark.parametrize("horizon", [1, 22])
def test_dm_hac_and_clark_west_detect_superior_forecast(horizon):
    rng = np.random.default_rng(1 + horizon)
    n_obs = 320
    y = rng.normal(0.0, 1.0, n_obs)
    pred_bench = np.zeros_like(y)
    pred_good = 0.50 * y + rng.normal(0.0, 0.25, n_obs)
    dm = diebold_mariano_hac(y - pred_good, y - pred_bench, horizon=horizon)
    cw = clark_west_test(y, pred_good, pred_bench, horizon=horizon)
    assert dm["dm_stat"] < -2.0
    assert dm["p_value_one_sided"] < 0.025
    assert cw["cw_stat"] > 2.0
    assert cw["p_value_one_sided"] < 0.025
    if horizon > 1:
        assert dm["hln_factor"] < 1.0


def test_dm_hac_and_clark_west_degenerate_guards():
    dm_short = diebold_mariano_hac(np.array([0.1, 0.2]), np.array([0.2, 0.3]))
    assert dm_short["dm_stat"] == 0.0
    assert dm_short["p_value_two_sided"] == 1.0
    assert dm_short["p_value_one_sided"] == 0.5

    zeros = np.zeros(20)
    dm_zero = diebold_mariano_hac(zeros, zeros, horizon=5)
    cw_zero = clark_west_test(zeros, zeros, zeros, horizon=5)
    assert dm_zero["dm_stat"] == 0.0
    assert cw_zero["cw_stat"] == 0.0


def test_cscv_loss_pbo_noise_vs_dominant_and_unavailable():
    rng = np.random.default_rng(99)
    noise_mat = rng.chisquare(df=1, size=(160, 12))
    pbo_noise = cscv_loss_pbo(noise_mat, n_subsamples=8)
    assert 0.0 <= pbo_noise["pbo"] <= 1.0
    assert pbo_noise["n_trials"] == 12
    assert pbo_noise["gate_status"] in {"PASS", "CAUTION", "FAIL"}

    dom_mat = rng.uniform(0.8, 1.2, size=(160, 8))
    dom_mat[:, 3] = rng.uniform(0.05, 0.15, size=160)
    pbo_dom = cscv_loss_pbo(dom_mat, n_subsamples=8)
    assert pbo_dom["pbo"] < 0.25
    assert pbo_dom["gate_status"] == "PASS"

    unavail_single = cscv_loss_pbo(np.ones((50, 1)))
    assert unavail_single["gate_status"] == "UNAVAILABLE"
    assert unavail_single["pbo"] == 0.0
    assert len(unavail_single["warnings"]) > 0

    unavail_short = cscv_loss_pbo(np.ones((6, 4)))
    assert unavail_short["gate_status"] == "UNAVAILABLE"


def test_hansen_spa_bootstrap_noise_vs_dominant():
    rng = np.random.default_rng(42)
    noise_mat = rng.chisquare(df=1, size=(160, 12))
    spa_noise = hansen_spa_bootstrap(noise_mat, bench_loss=np.ones(160), n_bootstrap=200, seed=42)
    assert spa_noise["p_value"] > 0.05

    bench = np.ones(160) + rng.normal(0.0, 0.05, 160)
    dom_mat = np.ones((160, 6)) + rng.normal(0.0, 0.1, (160, 6))
    dom_mat[:, 4] = 0.25 + rng.normal(0.0, 0.05, 160)
    spa_dom = hansen_spa_bootstrap(dom_mat, bench_loss=bench, n_bootstrap=200, seed=99)
    assert spa_dom["spa_stat"] > 2.0
    assert spa_dom["p_value"] < 0.05
    assert spa_dom["best_trial_idx"] == 4


def test_kupiec_christoffersen_clustered_and_zero_miss_no_warnings():
    hits = np.array([1] * 90 + [0] * 10, dtype=int)
    kup = kupiec_pof_test(hits, nominal_coverage=0.90)
    chr_res = christoffersen_independence_test(hits, nominal_coverage=0.90)
    assert kup["p_value"] > 0.50
    assert chr_res["p_value_ind"] < 0.01
    assert chr_res["lr_cc"] == pytest.approx(kup["lr_pof"] + chr_res["lr_ind"])

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("error", RuntimeWarning)
        kup_zero = kupiec_pof_test(np.ones(100, dtype=int), nominal_coverage=0.90)
        chr_zero = christoffersen_independence_test(np.ones(100, dtype=int), nominal_coverage=0.90)
        kup_all = kupiec_pof_test(np.zeros(20, dtype=int), nominal_coverage=0.90)
        chr_all = christoffersen_independence_test(np.zeros(20, dtype=int), nominal_coverage=0.90)
    assert len(caught) == 0
    assert kup_zero["empirical_coverage"] == 1.0
    assert chr_zero["p_value_ind"] == 1.0
    assert kup_all["empirical_coverage"] == 0.0
    assert chr_all["p_value_ind"] == 1.0


def test_winkler_and_pinball_loss():
    ws = winkler_interval_score(
        np.array([1.0, 2.0]), np.array([0.5, 0.5]), np.array([1.5, 1.5]), alpha=0.10
    )
    assert ws == pytest.approx(6.0)
    pb = pinball_loss(np.array([1.0, 2.0]), np.array([1.5, 1.0]), q=0.90)
    assert pb == pytest.approx(0.475)


def test_default_search_grid_structure():
    grid = build_default_search_grid(BenchmarkId.HIBOR_ON)
    assert 18 <= len(grid) <= 36
    assert len(DEFAULT_SEARCH_GRID) == len(grid)
    anchors = {c.anchor_mode for c in grid}
    families = {c.model_family for c in grid}
    assert {"fixed_prior", "ewls_ecm", "rls_tvp"}.issubset(anchors)
    assert {"zero", "ridge_ecm", "huber", "elastic_net", "lgbm_monotonic", "stacking_blend"}.issubset(
        families
    )


def test_nested_wf_zero_leakage_and_n_trials_accounting(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=340, seed=7)
    grid = [
        BacktestConfig(anchor_mode="fixed_prior", model_family="zero"),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=60.0, model_family="ridge_ecm"),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="huber"),
        BacktestConfig(
            anchor_mode="ewls_ecm",
            anchor_halflife=120.0,
            model_family="lgbm_monotonic",
            model_params={"n_estimators": 20, "max_depth": 2, "min_child_samples": 15},
        ),
    ]
    res = run_nested_walk_forward_optimization(
        df, BenchmarkId.HIBOR_ON, outer_splits=3, inner_splits=2, candidate_configs=grid
    )
    assert isinstance(res, NestedWFResult)
    assert res.data_status == DataStatus.VALID
    assert res.n_trials == 4
    assert res.total_trading_trials == 4
    assert res.dsr["n_trials"] == 4
    assert 0.0 <= res.loss_pbo["pbo"] <= 1.0
    assert 0.0 <= res.sharpe_pbo["pbo"] <= 1.0
    assert 0.0 <= res.param_stability["stability_ratio"] <= 1.0
    assert len(res.fold_winners) == 3
    assert len(res.candidate_leaderboard) == 4
    assert res.recommended_config is not None

    # Shock final 40 rows (strictly inside last outer test fold) by +500 bps (+5.0%):
    # All inner selections across every outer fold MUST stay identical!
    df_shocked = df.copy()
    df_shocked.iloc[-40:, df_shocked.columns.get_loc("fixing")] += 5.0
    res_shock = run_nested_walk_forward_optimization(
        df_shocked, BenchmarkId.HIBOR_ON, outer_splits=3, inner_splits=2, candidate_configs=grid
    )
    assert [fw["best_idx"] for fw in res.fold_winners] == [
        fw["best_idx"] for fw in res_shock.fold_winners
    ]
    assert [fw["inner_rmse_bps"] for fw in res.fold_winners] == pytest.approx(
        [fw["inner_rmse_bps"] for fw in res_shock.fold_winners], abs=1e-12
    )
    cutoff_dt = df.index[-40]
    pre_base = res.detail_df.loc[res.detail_df.index < cutoff_dt, "predicted_fixing"]
    pre_shock = res_shock.detail_df.loc[res_shock.detail_df.index < cutoff_dt, "predicted_fixing"]
    np.testing.assert_allclose(pre_base.to_numpy(), pre_shock.to_numpy(), atol=1e-12)

    # Threshold grid expands total_trading_trials and DSR n_trials honestly
    res_thr = run_nested_walk_forward_optimization(
        df,
        BenchmarkId.HIBOR_ON,
        outer_splits=3,
        inner_splits=2,
        candidate_configs=grid,
        threshold_grid=(0.75, 1.5),
    )
    assert res_thr.n_trials == 4
    assert res_thr.total_trading_trials == 8
    assert res_thr.dsr["n_trials"] == 8


def test_nested_wf_unavailable_on_short_frame(rates_panel_factory):
    short_df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=15, seed=7)
    res = run_nested_walk_forward_optimization(
        short_df, BenchmarkId.HIBOR_ON, outer_splits=4, inner_splits=2
    )
    assert res.data_status == DataStatus.UNAVAILABLE
    assert len(res.warnings) > 0


def test_parameter_sensitivity_2d_top_level_and_nested_model_params(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=300, seed=7)
    base_top = BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="ridge_ecm")
    sens_top = run_parameter_sensitivity_2d(
        df,
        BenchmarkId.HIBOR_ON,
        base_top,
        param_x="anchor_halflife",
        param_y="anchor_alpha",
        x_vals=[60.0, 120.0, 180.0],
        y_vals=[1.0, 10.0, 50.0],
    )
    assert sens_top["skill_matrix"].shape == (3, 3)
    assert sens_top["sharpe_matrix"].shape == (3, 3)
    assert "plateau_status" in sens_top["skill_plateau"]
    assert "plateau_status" in sens_top["sharpe_plateau"]

    base_lgbm = BacktestConfig(
        anchor_mode="ewls_ecm",
        anchor_halflife=120.0,
        model_family="lgbm_monotonic",
        model_params={"max_depth": 2, "reg_lambda": 5.0, "min_child_samples": 15, "n_estimators": 20},
    )
    sens_nested = run_parameter_sensitivity_2d(
        df,
        BenchmarkId.HIBOR_ON,
        base_lgbm,
        param_x="max_depth",
        param_y="reg_lambda",
    )
    assert sens_nested["skill_matrix"].shape[0] >= 3
    assert sens_nested["skill_matrix"].shape[1] >= 2
    assert "plateau_status" in sens_nested["skill_plateau"]
    assert "plateau_status" in sens_nested["sharpe_plateau"]


def test_hansen_spa_horizon_22_hac_and_block_size():
    rng = np.random.default_rng(12)
    innov = rng.normal(0.0, 0.25, 320)
    # Positively autocorrelated overlapping 22-day loss advantage
    d_pos = np.convolve(innov, np.ones(12) / 12.0, mode="same") + 0.08
    bench_loss = np.ones(320)
    loss_mat = np.column_stack([bench_loss - d_pos, bench_loss + 0.05])
    spa_h1 = hansen_spa_bootstrap(loss_mat, bench_loss, n_bootstrap=150, horizon=1, seed=12)
    spa_h22 = hansen_spa_bootstrap(loss_mat, bench_loss, n_bootstrap=150, horizon=22, seed=12)
    assert spa_h22["block_size"] == 22
    assert spa_h22["spa_stat"] < spa_h1["spa_stat"]


def test_tune_threshold_cip_implied_parity_and_invalid_objective(rates_panel_factory):
    # Signal > 0.5 trades all bars (profitable vs b2_cip=4.00, losing vs prior_fixing=4.30)
    records = [
        {
            "signal_bps": 2.5 if i % 2 == 0 else 1.0,
            "actual_fixing": (4.20 if i % 2 == 0 else 4.25) + 0.01 * (i % 3),
            "prior_fixing": 4.30,
            "b2_cip": 4.00,
        }
        for i in range(20)
    ]
    thr_cip = _tune_threshold_on_records(records, [0.5, 3.0], cost_bps=0.5, trade_benchmark="cip_implied")
    thr_prior = _tune_threshold_on_records(records, [0.5, 3.0], cost_bps=0.5, trade_benchmark="prior_fixing")
    assert thr_cip == 0.5
    assert thr_prior == 3.0

    short_df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=40, seed=7)
    with pytest.raises(ValueError, match="Unsupported objective"):
        run_nested_walk_forward_optimization(short_df, BenchmarkId.HIBOR_ON, objective="invalid_metric")


def test_select_forecast_sensitivity_axes_and_fast_grid():
    from src.pricing.rates.fixing_predictor import select_forecast_sensitivity_axes
    from src.pricing.rates.fixing_predictor.optimizer import build_fast_sensitivity_kwargs

    assert select_forecast_sensitivity_axes(
        BacktestConfig(anchor_mode="ewls_ecm", model_family="ridge_ecm")
    ) == ("anchor_halflife", "anchor_alpha")
    assert select_forecast_sensitivity_axes(
        BacktestConfig(anchor_mode="rls_tvp", model_family="huber")
    ) == ("anchor_halflife", "anchor_alpha")
    for fam in ("lgbm_monotonic", "lgbm_quantile"):
        assert select_forecast_sensitivity_axes(
            BacktestConfig(anchor_mode="fixed_prior", model_family=fam)
        ) == ("reg_lambda", "min_child_samples")
    for fam in ("ridge_ecm", "huber", "elastic_net"):
        assert select_forecast_sensitivity_axes(
            BacktestConfig(anchor_mode="fixed_prior", model_family=fam)
        ) == ("alpha", "anchor_alpha")
    for fam in ("zero", "stacking_blend"):
        assert select_forecast_sensitivity_axes(
            BacktestConfig(anchor_mode="fixed_prior", model_family=fam)
        ) == ("anchor_halflife", "anchor_alpha")

    cfg_edge_lgbm = BacktestConfig(
        anchor_mode="fixed_prior",
        model_family="lgbm_monotonic",
        model_params={"reg_lambda": 0.0, "min_child_samples": 5},
    )
    kw_lgbm = build_fast_sensitivity_kwargs(cfg_edge_lgbm, "reg_lambda", "min_child_samples")
    assert len(kw_lgbm["x_vals"]) == 3 and all(v > 0.0 for v in kw_lgbm["x_vals"])
    assert len(kw_lgbm["y_vals"]) == 3 and all(isinstance(v, int) and v >= 5 for v in kw_lgbm["y_vals"])

    cfg_edge_ridge = BacktestConfig(
        anchor_mode="fixed_prior", model_family="ridge_ecm", model_params={"alpha": 0.0}
    )
    kw_ridge = build_fast_sensitivity_kwargs(cfg_edge_ridge, "alpha", "anchor_alpha")
    assert len(kw_ridge["x_vals"]) == 3 and all(v > 0.0 for v in kw_ridge["x_vals"])
    assert len(kw_ridge["y_vals"]) == 3


def test_nested_wf_propagates_cv_mode_train_window_and_cost_bps(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=340, seed=11)
    grid = [
        BacktestConfig(anchor_mode="fixed_prior", model_family="zero"),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=90.0, model_family="ridge_ecm"),
    ]
    res = run_nested_walk_forward_optimization(
        df,
        BenchmarkId.HIBOR_ON,
        outer_splits=3,
        inner_splits=2,
        cv_mode="rolling",
        train_window=120,
        cost_bps=2.5,
        candidate_configs=grid,
    )
    assert res.data_status == DataStatus.VALID
    assert res.recommended_config is not None
    assert res.recommended_config.cv_mode == "rolling"
    assert res.recommended_config.train_window == 120
    assert res.recommended_config.cost_bps == pytest.approx(2.5)
    assert res.oos_summary is not None
    assert res.oos_summary.cv_mode == "rolling"
    assert res.oos_summary.cost_bps_per_trade == pytest.approx(2.5)

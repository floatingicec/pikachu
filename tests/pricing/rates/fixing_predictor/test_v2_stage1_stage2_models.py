"""
TDD tests for Task 4:
- Stage 1: ``kalman_tvp``, ``term_curve_ecm``, and unified ``get_live_sensitivities()``
- Stage 2: ``lgbm_huber_shallow``, ``turn_regime_hybrid``, new monotone constraints,
  and fold-local ``lead_lag_screen``.
"""

from __future__ import annotations

import datetime

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.fixing_predictor.features import build_pit_feature_matrix
from src.pricing.rates.fixing_predictor.lead_lag_screener import CROSS_MARKET_CANDIDATE_COLS
from src.pricing.rates.fixing_predictor.stage1_anchor import (
    VALID_ANCHOR_MODES,
    EconometricAnchorModel,
)
from src.pricing.rates.fixing_predictor.stage2_residual import (
    CANDIDATE_FAMILIES,
    MicrostructureResidualPredictor,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId, MarketObservation


@pytest.mark.parametrize("mode", ["kalman_tvp", "term_curve_ecm"])
def test_v2_stage1_anchors_fit_predict_and_expose_sensitivities(mode, rates_panel_factory):
    bm = BenchmarkId.HIBOR_1M if mode == "term_curve_ecm" else BenchmarkId.HIBOR_ON
    df = rates_panel_factory(bm, n_days=260, seed=13)
    X, y, _ = build_pit_feature_matrix(df, bm)
    anc = EconometricAnchorModel(bm, mode=mode, halflife_days=90.0, ridge_alpha=10.0)
    anc.fit(X.iloc[:180], y.iloc[:180])
    preds = anc.predict_batch(X.iloc[180:])
    assert preds.shape == (len(X) - 180,) and np.all(np.isfinite(preds))
    sens = anc.get_live_sensitivities()
    assert "cip_beta" in sens and "ois_beta" in sens and all(np.isfinite(v) for v in sens.values())


@pytest.mark.parametrize("mode", ["fixed_prior", "ewls_ecm", "rls_tvp", "kalman_tvp", "term_curve_ecm"])
def test_stage1_all_modes_expose_bounded_sensitivities(mode, rates_panel_factory):
    assert mode in VALID_ANCHOR_MODES
    df = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=220, seed=19)
    X, y, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_1M)
    anc = EconometricAnchorModel(BenchmarkId.HIBOR_1M, mode=mode, halflife_days=60.0, ridge_alpha=5.0)
    # Sensitivities must be safe even before fit()
    pre = anc.get_live_sensitivities()
    assert set(pre.keys()) == {"cip_beta", "ois_beta"}
    assert all(np.isfinite(v) and 0.0 <= v <= 1.0 for v in pre.values())

    anc.fit(X.iloc[:160], y.iloc[:160])
    post = anc.get_live_sensitivities()
    assert set(post.keys()) == {"cip_beta", "ois_beta"}
    assert all(np.isfinite(v) and 0.0 <= v <= 1.0 for v in post.values())


def test_stage1_live_sensitivities_positive_passthrough_sign_convention():
    rng = np.random.default_rng(101)
    n = 220
    idx = pd.bdate_range("2025-01-02", periods=n)
    prior = 4.50 + np.cumsum(rng.normal(0.0, 0.02, n))
    policy = np.full(n, 4.75)
    cip = prior + rng.normal(0.0, 0.20, n)
    sofr = prior + rng.normal(0.0, 0.20, n)
    d_ois1 = rng.normal(0.0, 0.05, n)
    d_ois3 = rng.normal(0.0, 0.03, n)
    d_cip = rng.normal(0.0, 0.06, n)
    turn_roll = rng.normal(0.0, 10.0, n)
    ois1_level = prior + rng.normal(0.0, 0.08, n)

    X = pd.DataFrame(
        {
            "prior_fixing": prior,
            "policy_rate_pit": policy,
            "cip_implied_pit": cip,
            "us_sofr_pit": sofr,
            "delta_fixing_1d": rng.normal(0.0, 0.01, n),
            "delta_ois_1m_pit": d_ois1,
            "delta_ois_3m_pit": d_ois3,
            "delta_cip_pit": d_cip,
            "fwd30_turn_roll_delta_bps": turn_roll,
            "curve_slope_1m_on": ois1_level - prior,
        },
        index=idx,
    )

    # ECM DGP: when CIP or SOFR rises by +10 bps, fixing rises positively
    y_ecm = pd.Series(
        prior - 0.35 * (prior - cip) - 0.25 * (prior - sofr) + rng.normal(0.0, 0.005, n),
        index=idx,
    )
    for mode in ("ewls_ecm", "rls_tvp", "kalman_tvp"):
        anc = EconometricAnchorModel(BenchmarkId.HIBOR_ON, mode=mode, halflife_days=120.0, ridge_alpha=1.0)
        anc.fit(X, y_ecm)
        sens = anc.get_live_sensitivities()
        assert 0.15 < sens["cip_beta"] <= 1.0, f"{mode} cip_beta={sens['cip_beta']}"
        assert 0.10 < sens["ois_beta"] <= 1.0, f"{mode} ois_beta={sens['ois_beta']}"

    # Term-curve DGP: positive pass-through from delta_ois_1m_pit and delta_cip_pit
    y_tc = pd.Series(
        prior + 0.50 * d_ois1 + 0.30 * d_cip + 0.20 * (turn_roll / 100.0) + rng.normal(0.0, 0.003, n),
        index=idx,
    )
    anc_tc = EconometricAnchorModel(BenchmarkId.HIBOR_1M, mode="term_curve_ecm", halflife_days=120.0, ridge_alpha=0.1)
    anc_tc.fit(X, y_tc)
    sens_tc = anc_tc.get_live_sensitivities()
    assert 0.25 < sens_tc["ois_beta"] <= 1.0
    assert 0.15 < sens_tc["cip_beta"] <= 1.0


def test_stage1_kalman_and_term_curve_missing_columns_graceful_shrinkage(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=220, seed=29)
    X, y, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_1M)

    # Term-curve with all curve/forward columns missing -> shrinks smoothly toward zero
    X_missing_tc = X.copy()
    for col in (
        "delta_ois_1m_pit",
        "delta_ois_3m_pit",
        "delta_cip_pit",
        "fwd30_turn_roll_delta_bps",
        "curve_slope_1m_on",
    ):
        X_missing_tc[col] = np.nan

    anc_tc = EconometricAnchorModel(BenchmarkId.HIBOR_1M, mode="term_curve_ecm", halflife_days=90.0, ridge_alpha=10.0)
    anc_tc.fit(X_missing_tc.iloc[:150], y.iloc[:150])
    preds_tc = anc_tc.predict_batch(X_missing_tc.iloc[150:])
    assert np.all(np.isfinite(preds_tc))
    sens_tc = anc_tc.get_live_sensitivities()
    assert sens_tc["cip_beta"] == pytest.approx(0.0, abs=1e-12)
    assert sens_tc["ois_beta"] == pytest.approx(0.0, abs=1e-12)

    # Kalman TVP with degraded/missing CIP, SOFR, policy, delta columns -> stays finite & PSD
    X_missing_kf = X.copy()
    X_missing_kf["cip_implied_pit"] = np.nan
    X_missing_kf["us_sofr_pit"] = np.nan
    X_missing_kf["delta_fixing_1d"] = np.nan
    anc_kf = EconometricAnchorModel(BenchmarkId.HIBOR_1M, mode="kalman_tvp", halflife_days=60.0, ridge_alpha=10.0)
    anc_kf.fit(X_missing_kf.iloc[:150], y.iloc[:150])
    preds_kf = anc_kf.predict_batch(X_missing_kf.iloc[150:])
    assert np.all(np.isfinite(preds_kf))
    sens_kf = anc_kf.get_live_sensitivities()
    assert all(np.isfinite(v) and 0.0 <= v <= 1.0 for v in sens_kf.values())
    assert anc_kf._kalman_P_ is not None
    assert np.all(np.linalg.eigvalsh(anc_kf._kalman_P_) > 0.0)
    assert anc_kf._kalman_R_ is not None and anc_kf._kalman_R_ >= 1e-5


@pytest.mark.parametrize("bm", list(BenchmarkId))
def test_term_curve_ecm_safe_across_all_benchmarks(bm, rates_panel_factory):
    df = rates_panel_factory(bm, n_days=180, seed=41)
    X, y, _ = build_pit_feature_matrix(df, bm)
    anc = EconometricAnchorModel(bm, mode="term_curve_ecm", halflife_days=90.0, ridge_alpha=5.0)
    anc.fit(X.iloc[:120], y.iloc[:120])
    preds = anc.predict_batch(X.iloc[120:])
    assert preds.shape == (len(X) - 120,)
    assert np.all(np.isfinite(preds))


@pytest.mark.parametrize("family", ["lgbm_huber_shallow", "turn_regime_hybrid"])
def test_v2_stage2_families_and_fold_local_lead_lag_screen(family, rates_panel_factory):
    assert family in CANDIDATE_FAMILIES
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=260, seed=15)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    model = MicrostructureResidualPredictor(
        BenchmarkId.HIBOR_ON,
        model_family=family,
        lead_lag_screen=True,
        n_estimators=30,
    )
    model.fit(X.iloc[:180], (y - prior).iloc[:180])
    preds = model.predict_batch(X.iloc[180:])
    assert preds.shape == (len(X) - 180,) and np.all(np.isfinite(preds))
    assert model.last_screen_result_ is not None


def test_lgbm_huber_shallow_defaults_and_v2_monotone_constraints(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=300, seed=23)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.HIBOR_1M)

    # Inject clear directional signal for both new monotone-constrained features
    rng = np.random.default_rng(77)
    X_mod = X.copy()
    shock = rng.normal(0.0, 25.0, len(X_mod))
    turn_roll = rng.normal(0.0, 15.0, len(X_mod))
    X_mod["hkma_opening_bal_shock"] = shock
    X_mod["fwd30_turn_roll_delta_bps"] = turn_roll
    res_y = pd.Series(-0.004 * shock + 0.005 * turn_roll + rng.normal(0.0, 0.02, len(X_mod)), index=X_mod.index)

    model = MicrostructureResidualPredictor(
        BenchmarkId.HIBOR_1M,
        model_family="lgbm_huber_shallow",
    )
    model.fit(X_mod.iloc[:240], res_y.iloc[:240])

    # Verify shallow Huber hyperparams on fitted estimator
    params = model.model.get_params()
    if "objective" in params:
        assert params["objective"] == "huber"
        assert params["max_depth"] == 2
        assert params["min_child_samples"] == 20
        assert params["reg_lambda"] == pytest.approx(8.0)
        assert params["learning_rate"] == pytest.approx(0.03)
        assert params["n_estimators"] == 60

    probe = X_mod.iloc[240:255].copy()
    # hkma_opening_bal_shock: -1 (higher positive injection -> lower/equal HIBOR residual)
    p_shock_lo = probe.copy()
    p_shock_lo["hkma_opening_bal_shock"] = -30.0
    p_shock_hi = probe.copy()
    p_shock_hi["hkma_opening_bal_shock"] = 60.0
    assert np.all(model.predict_batch(p_shock_hi) <= model.predict_batch(p_shock_lo) + 1e-12)

    # fwd30_turn_roll_delta_bps: +1 (turn rolling into 30d window -> higher/equal 1M HIBOR residual)
    p_roll_lo = probe.copy()
    p_roll_lo["fwd30_turn_roll_delta_bps"] = -20.0
    p_roll_hi = probe.copy()
    p_roll_hi["fwd30_turn_roll_delta_bps"] = 40.0
    assert np.all(model.predict_batch(p_roll_hi) >= model.predict_batch(p_roll_lo) - 1e-12)


def test_turn_regime_hybrid_fits_dual_regimes_and_blends_when_sparse_turns(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=260, seed=31)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    res_y = y - prior

    # Case 1: >= 15 turn-regime samples -> full weight on turn_model_
    X_rich = X.iloc[:180].copy()
    X_rich["is_any_turn"] = 0.0
    X_rich.iloc[::8, X_rich.columns.get_loc("is_any_turn")] = 1.0  # 23 turn rows
    y_rich = res_y.iloc[:180].copy()
    y_rich.iloc[::8] += 0.25

    m_rich = MicrostructureResidualPredictor(BenchmarkId.HIBOR_ON, model_family="turn_regime_hybrid")
    m_rich.fit(X_rich, y_rich)
    assert m_rich.normal_model_ is not None
    assert m_rich.turn_model_ is not None
    assert m_rich.n_turn_samples_ >= 15
    assert m_rich.turn_blend_weight_ == pytest.approx(1.0)
    preds_rich = m_rich.predict_batch(X.iloc[180:])
    assert np.all(np.isfinite(preds_rich))

    # Case 2: < 15 turn-regime samples (6 rows) -> smooth blend with normal_model_
    X_sparse = X.iloc[:180].copy()
    X_sparse["is_any_turn"] = 0.0
    X_sparse["cu_weak_hinge"] = 0.0
    X_sparse["liquidity_metric_pit"] = 60.0  # constant -> no tight-liquidity triggers
    X_sparse.iloc[:6, X_sparse.columns.get_loc("is_any_turn")] = 1.0

    m_sparse = MicrostructureResidualPredictor(BenchmarkId.HIBOR_ON, model_family="turn_regime_hybrid")
    m_sparse.fit(X_sparse, res_y.iloc[:180])
    assert m_sparse.n_turn_samples_ == 6
    assert 0.0 < m_sparse.turn_blend_weight_ < 1.0
    assert m_sparse.turn_blend_weight_ == pytest.approx(6.0 / 15.0)
    preds_sparse = m_sparse.predict_batch(X.iloc[180:])
    assert np.all(np.isfinite(preds_sparse))

    # Single-observation inference works too
    obs = MarketObservation(
        benchmark_id=BenchmarkId.HIBOR_ON,
        timestamp=datetime.datetime(2026, 6, 30, 9, 30),
        policy_rate=4.75,
        us_sofr=4.85,
        prior_fixing=4.60,
        spot_fx=7.845,
        forward_points=-12.0,
        liquidity_metric=40.0,
        is_month_end=True,
        is_quarter_end=True,
    )
    obs_pred = m_sparse.predict_observation(obs)
    assert isinstance(obs_pred, float) and np.isfinite(obs_pred)


def test_fold_local_lead_lag_screen_drops_noise_and_keeps_core_plus_causal_leader(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=260, seed=51)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    rng = np.random.default_rng(99)
    n = len(X)

    # Make all cross-market candidates pure white noise EXCEPT cnh_cnrr007_chg_1d which strongly Granger-causes dy
    X_mod = X.copy()
    for col in CROSS_MARKET_CANDIDATE_COLS:
        if col in X_mod.columns:
            X_mod[col] = rng.normal(0.0, 1.0, n)

    leader_series = rng.normal(0.0, 1.0, n)
    X_mod["cnh_cnrr007_chg_1d"] = leader_series
    # Fixing innovation at t responds to leader at t-1 (strong Granger causality x_{t-1} -> y_t)
    dy = np.zeros(n, dtype=float)
    dy[1:] = 0.85 * leader_series[:-1] + rng.normal(0.0, 0.05, n - 1)
    res_y = pd.Series(dy, index=X_mod.index)

    model = MicrostructureResidualPredictor(
        BenchmarkId.HIBOR_ON,
        model_family="ridge_ecm",
        lead_lag_screen=True,
        lead_lag_fdr_alpha=0.10,
    )
    model.fit(X_mod.iloc[:200], res_y.iloc[:200])

    res = model.last_screen_result_
    assert res is not None
    assert "cnh_cnrr007_chg_1d" in res.selected_columns
    assert "cnh_cnrr007_chg_1d" in model.active_features_

    # Rejected noise cross-market columns must be dropped from active_features_
    assert len(res.rejected_columns) > 0
    for col in res.rejected_columns:
        assert col not in model.active_features_

    # Core local/calendar columns (non-cross-market) must ALWAYS be preserved
    for core_col in ("prior_fixing", "policy_rate_pit", "is_any_turn", "fwd30_turn_roll_delta_bps"):
        assert core_col in model.active_features_

    # Default lead_lag_screen=False leaves last_screen_result_ as None
    m_off = MicrostructureResidualPredictor(BenchmarkId.HIBOR_ON, model_family="ridge_ecm")
    m_off.fit(X_mod.iloc[:200], res_y.iloc[:200])
    assert m_off.last_screen_result_ is None

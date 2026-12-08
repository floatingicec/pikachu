"""
TDD tests for Stage 1 Adaptive Econometric Anchors, Baselines, and Stage 2 Multi-Family Residual Models.
"""

from __future__ import annotations

import datetime
import warnings

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.fixing_predictor.features import (
    PIT_FEATURE_COLUMNS,
    build_pit_feature_matrix,
)
from src.pricing.rates.fixing_predictor.stage1_anchor import (
    EconometricAnchorModel,
    compute_benchmark_baselines,
    compute_cip_implied_rate,
)
from src.pricing.rates.fixing_predictor.stage2_residual import (
    CANDIDATE_FAMILIES,
    FEATURE_NAMES,
    MicrostructureResidualPredictor,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId, MarketObservation


@pytest.mark.parametrize("mode", ["fixed_prior", "ewls_ecm", "rls_tvp"])
@pytest.mark.parametrize("bm", [BenchmarkId.HIBOR_ON, BenchmarkId.SORA_ON, BenchmarkId.THOR_ON])
def test_stage1_anchor_modes_produce_finite_oos_forecasts(mode, bm, rates_panel_factory):
    df = rates_panel_factory(bm, n_days=260, seed=3)
    X, y, _ = build_pit_feature_matrix(df, bm)
    anc = EconometricAnchorModel(bm, mode=mode, halflife_days=90.0)
    fitted = anc.fit(X.iloc[:180], y.iloc[:180])
    assert fitted is anc
    preds = anc.predict_batch(X.iloc[180:])
    assert preds.shape == (len(X) - 180,)
    assert np.all(np.isfinite(preds))
    mae = float(np.mean(np.abs(preds - y.iloc[180:].to_numpy())))
    if mode in ("ewls_ecm", "rls_tvp"):
        assert mae < 0.25
    else:
        assert mae < 2.5


def test_stage1_adaptive_modes_outperform_fixed_prior_on_shifted_cip(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.SORA_ON, n_days=260, seed=3)
    X, y, _ = build_pit_feature_matrix(df, BenchmarkId.SORA_ON)
    y_eval = y.iloc[180:].to_numpy()
    maes = {}
    for mode in ("fixed_prior", "ewls_ecm", "rls_tvp"):
        anc = EconometricAnchorModel(BenchmarkId.SORA_ON, mode=mode, halflife_days=90.0)
        anc.fit(X.iloc[:180], y.iloc[:180])
        maes[mode] = float(np.mean(np.abs(anc.predict_batch(X.iloc[180:]) - y_eval)))
    assert maes["ewls_ecm"] < maes["fixed_prior"]
    assert maes["rls_tvp"] < maes["fixed_prior"]


@pytest.mark.parametrize("mode", ["fixed_prior", "ewls_ecm", "rls_tvp"])
def test_stage1_degraded_nan_columns_fallback_to_prior_cleanly(mode, rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=220, seed=11)
    X, y, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    X_deg = X.copy()
    X_deg["cip_implied_pit"] = np.nan
    X_deg.iloc[10:20, X_deg.columns.get_loc("us_sofr_pit")] = np.nan
    X_deg.iloc[160:175, X_deg.columns.get_loc("policy_rate_pit")] = np.nan
    X_deg["delta_fixing_1d"] = np.nan

    anc = EconometricAnchorModel(BenchmarkId.HIBOR_ON, mode=mode, halflife_days=60.0)
    anc.fit(X_deg.iloc[:150], y.iloc[:150])
    preds = anc.predict_batch(X_deg.iloc[150:])
    assert preds.shape == (len(X_deg) - 150,)
    assert np.all(np.isfinite(preds))


def test_cip_nonfinite_tenor_and_day_counts_return_none():
    assert compute_cip_implied_rate(7.80, -10.0, float("nan"), 4.5) is None
    assert compute_cip_implied_rate(7.80, -10.0, 30, 4.5, base_day_count=float("inf")) is None
    assert compute_cip_implied_rate(7.80, -10.0, 30, 4.5, quote_day_count=float("nan")) is None


def test_baselines_include_b0_through_b3_and_handle_nan_cip(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.THOR_ON, n_days=200, seed=9)
    X, y, _ = build_pit_feature_matrix(df, BenchmarkId.THOR_ON)
    b = compute_benchmark_baselines(X.iloc[140:], y.iloc[:140], X.iloc[:140])
    assert set(b.keys()) == {"B0_RW", "B1_POLICY", "B2_CIP", "B3_AR1"}
    for arr in b.values():
        assert arr.shape == (len(X) - 140,)
        assert np.all(np.isfinite(arr))
    np.testing.assert_allclose(b["B0_RW"], X.iloc[140:]["prior_fixing"].to_numpy())

    # Degraded CIP column should still emit finite B2_CIP via prior_fixing fallback
    X_deg = X.copy()
    X_deg["cip_implied_pit"] = np.nan
    b_deg = compute_benchmark_baselines(X_deg.iloc[140:], y.iloc[:140], X_deg.iloc[:140])
    assert np.all(np.isfinite(b_deg["B2_CIP"]))


@pytest.mark.parametrize("family", CANDIDATE_FAMILIES)
def test_stage2_candidate_families_fit_and_predict_without_warnings(family, rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.SORA_ON, n_days=260, seed=5)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.SORA_ON)
    res_y = y - prior
    model = MicrostructureResidualPredictor(
        BenchmarkId.SORA_ON,
        model_family=family,
        n_estimators=25,
        max_depth=3,
        alpha=0.01,
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        model.fit(X.iloc[:180], res_y.iloc[:180])
        preds = model.predict_batch(X.iloc[180:])
        if family == "lgbm_quantile":
            qs = model.predict_quantiles(X.iloc[180:])

    # Ensure zero sklearn/lightgbm convergence or feature-name warnings
    bad = [
        str(w.message)
        for w in caught
        if "ConvergenceWarning" in w.category.__name__ or "feature names" in str(w.message).lower()
    ]
    assert not bad, f"Unexpected warnings for {family}: {bad}"

    assert preds.shape == (len(X) - 180,)
    assert np.all(np.isfinite(preds))
    assert set(model.active_features_) == set(PIT_FEATURE_COLUMNS)

    if family == "zero":
        np.testing.assert_array_equal(preds, np.zeros(len(X) - 180))
    elif family == "lgbm_quantile":
        assert tuple(qs.keys()) == (0.05, 0.10, 0.50, 0.90, 0.95)
        assert np.all(qs[0.05] <= qs[0.10])
        assert np.all(qs[0.10] <= qs[0.50])
        assert np.all(qs[0.50] <= qs[0.90])
        assert np.all(qs[0.90] <= qs[0.95])
        np.testing.assert_allclose(preds, qs[0.50])
    elif family == "stacking_blend":
        assert set(model.stacking_weights_.keys()) == {"ridge_ecm", "huber", "lgbm_monotonic"}
        assert all(w >= 0.0 for w in model.stacking_weights_.values())
        assert sum(model.stacking_weights_.values()) == pytest.approx(1.0, abs=1e-9)


def test_stage2_lgbm_monotonic_constraints_direction(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=300, seed=21)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    res_y = y - prior
    model = MicrostructureResidualPredictor(
        BenchmarkId.HIBOR_ON,
        model_family="lgbm_monotonic",
        n_estimators=40,
        max_depth=3,
        min_child_samples=10,
    )
    model.fit(X.iloc[:240], res_y.iloc[:240])

    probe = X.iloc[240:250].copy()
    probe_qe0 = probe.copy()
    probe_qe0["is_quarter_end_bday"] = 0.0
    probe_qe1 = probe.copy()
    probe_qe1["is_quarter_end_bday"] = 1.0
    assert np.all(model.predict_batch(probe_qe1) >= model.predict_batch(probe_qe0) - 1e-12)

    probe_liq_low = probe.copy()
    probe_liq_low["liquidity_metric_pit"] = 20.0
    probe_liq_high = probe.copy()
    probe_liq_high["liquidity_metric_pit"] = 120.0
    assert np.all(model.predict_batch(probe_liq_high) <= model.predict_batch(probe_liq_low) + 1e-12)


def test_stage2_winsorize_mad_protects_linear_model_from_extreme_outlier(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.SORA_ON, n_days=240, seed=17)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.SORA_ON)
    res_y = y - prior

    y_train_corrupt = res_y.iloc[:180].copy()
    y_train_corrupt.iloc[90] = 50.0  # +5000 bps single-day outlier

    raw_ridge = MicrostructureResidualPredictor(
        BenchmarkId.SORA_ON, model_family="ridge_ecm", alpha=1.0, winsorize_mad=None
    )
    raw_ridge.fit(X.iloc[:180], y_train_corrupt)

    robust_ridge = MicrostructureResidualPredictor(
        BenchmarkId.SORA_ON, model_family="ridge_ecm", alpha=1.0, winsorize_mad=5.0
    )
    robust_ridge.fit(X.iloc[:180], y_train_corrupt)

    y_eval_raw = res_y.iloc[180:].to_numpy()
    mae_raw = np.mean(np.abs(raw_ridge.predict_batch(X.iloc[180:]) - y_eval_raw))
    mae_robust = np.mean(np.abs(robust_ridge.predict_batch(X.iloc[180:]) - y_eval_raw))
    assert mae_robust < mae_raw * 0.5


def test_stage2_drops_all_nan_columns_and_supports_legacy_observation(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=120, seed=13)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    res_y = y - prior

    X_nan = X.copy()
    X_nan["ois_dummy_unused"] = np.nan
    X_nan["cip_implied_pit"] = np.nan  # All-NaN training column

    model = MicrostructureResidualPredictor(
        BenchmarkId.HIBOR_ON, model_family="stacking_blend", n_estimators=15
    )
    model.fit(X_nan.iloc[:30], res_y.iloc[:30])  # < 40 rows tests equal-weight fallback
    assert "cip_implied_pit" not in model.active_features_
    assert all(w == pytest.approx(1.0 / 3.0) for w in model.stacking_weights_.values())

    obs = MarketObservation(
        benchmark_id=BenchmarkId.HIBOR_ON,
        timestamp=datetime.datetime(2026, 10, 10, 9, 30),
        policy_rate=4.75,
        us_sofr=4.85,
        prior_fixing=4.60,
        spot_fx=7.80,
        forward_points=-15.0,
        liquidity_metric=48.0,
    )
    val = model.predict_observation(obs)
    assert isinstance(val, float) and np.isfinite(val)
    assert len(FEATURE_NAMES) == 12


def test_stage2_stacking_blend_uses_benchmark_purge_gap_for_hibor_1m(
    monkeypatch, rates_panel_factory
):
    from src.pricing.rates.fixing_predictor import stage2_residual as s2

    captured_gaps = []
    orig_cv = s2.PurgedWalkForwardCV

    def spy_cv(*args, **kwargs):
        captured_gaps.append(kwargs.get("purge_gap"))
        return orig_cv(*args, **kwargs)

    monkeypatch.setattr(s2, "PurgedWalkForwardCV", spy_cv)

    df = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=260, seed=31)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.HIBOR_1M)
    res_y = y - prior

    # HIBOR_1M default_purge_gap is 2 (1-day-ahead); term_horizon_days=22 is for multi-step eval
    # Large panel (n=220 >= 4 * (2 + 10) = 48) uses purge_gap=2
    m_large = MicrostructureResidualPredictor(
        BenchmarkId.HIBOR_1M, model_family="stacking_blend", n_estimators=15
    )
    m_large.fit(X.iloc[:220], res_y.iloc[:220])
    assert captured_gaps == [2]
    assert sum(m_large.stacking_weights_.values()) == pytest.approx(1.0)

    # Small panel (n=30 < 48) safely falls back to equal weights without calling CV
    m_small = MicrostructureResidualPredictor(
        BenchmarkId.HIBOR_1M, model_family="stacking_blend", n_estimators=15
    )
    m_small.fit(X.iloc[:30], res_y.iloc[:30])
    assert captured_gaps == [2]
    assert all(w == pytest.approx(1.0 / 3.0) for w in m_small.stacking_weights_.values())


def test_stage2_obs_feature_dict_gates_benchmark_specific_fields():
    from src.pricing.rates.fixing_predictor.stage2_residual import _obs_to_feature_dict

    sora_obs = MarketObservation(
        benchmark_id=BenchmarkId.SORA_ON,
        timestamp=datetime.datetime(2026, 10, 10, 9, 30),
        policy_rate=3.40,
        us_sofr=4.85,
        prior_fixing=3.35,
        spot_fx=1.33,
        forward_points=-5.0,
        liquidity_metric=20.0,
    )
    sora_feats = _obs_to_feature_dict(sora_obs)
    assert sora_feats["cu_band_pos"] == 0.0
    assert sora_feats["cu_weak_hinge"] == 0.0
    assert sora_feats["cu_strong_hinge"] == 0.0
    assert sora_feats["inv_log_agg_bal"] == 0.0
    assert sora_feats["corridor_spread_lag"] == 0.0

    hibor_feats = _obs_to_feature_dict(sora_obs.model_copy(update={"benchmark_id": BenchmarkId.HIBOR_ON, "spot_fx": 7.84}))
    assert hibor_feats["cu_weak_hinge"] == pytest.approx(0.005)
    assert hibor_feats["inv_log_agg_bal"] > 0.0
    assert hibor_feats["corridor_spread_lag"] == 0.0

    thor_feats = _obs_to_feature_dict(sora_obs.model_copy(update={"benchmark_id": BenchmarkId.THOR_ON}))
    assert thor_feats["corridor_spread_lag"] == pytest.approx(-0.05)


def test_stage1_fit_drops_all_nan_prior_and_policy_rows(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=140, seed=41)
    X, y, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    X_clean = X.iloc[:100].copy()
    y_clean = y.iloc[:100].copy()

    anc_clean = EconometricAnchorModel(BenchmarkId.HIBOR_ON, mode="ewls_ecm", halflife_days=90.0)
    anc_clean.fit(X_clean, y_clean)

    X_malformed = X_clean.copy()
    X_malformed.iloc[:10, X_malformed.columns.get_loc("prior_fixing")] = np.nan
    X_malformed.iloc[:10, X_malformed.columns.get_loc("policy_rate_pit")] = np.nan
    # If malformed rows were coerced to 0.0, theta would distort sharply
    anc_malformed = EconometricAnchorModel(BenchmarkId.HIBOR_ON, mode="ewls_ecm", halflife_days=90.0)
    anc_malformed.fit(X_malformed, y_clean)

    anc_dropped = EconometricAnchorModel(BenchmarkId.HIBOR_ON, mode="ewls_ecm", halflife_days=90.0)
    anc_dropped.fit(X_clean.iloc[10:], y_clean.iloc[10:])
    np.testing.assert_allclose(anc_malformed._theta_, anc_dropped._theta_, atol=1e-12)

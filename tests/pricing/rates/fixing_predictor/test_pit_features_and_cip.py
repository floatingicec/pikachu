"""
TDD tests for exact discrete CIP mathematics and strictly causal PIT feature pipeline.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.fixing_predictor.features import (
    PIT_FEATURE_COLUMNS,
    build_pit_feature_matrix,
)
from src.pricing.rates.fixing_predictor.stage1_anchor import (
    EconometricAnchorModel,
    compute_cip_implied_rate,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId


def test_cip_thb_uses_pip_scale_100_not_10000():
    # USDTHB spot=34.50, -5.0 pips (-0.05 THB) on 30d with US SOFR 4.50%
    r = compute_cip_implied_rate(
        spot_fx=34.50,
        forward_points=-5.0,
        tenor_days=30,
        us_rate=4.50,
        pair="USDTHB",
        base_day_count=360,
        quote_day_count=365,
    )
    expected = (
        (365.0 / 30.0)
        * (((34.50 - 0.05) / 34.50) * (1.0 + 0.045 * 30.0 / 360.0) - 1.0)
        * 100.0
    )
    assert r is not None and abs(r - expected) < 1e-6
    assert r < 3.0  # Old 10000 divisor gave ~4.54%

    r_20 = compute_cip_implied_rate(
        spot_fx=34.50,
        forward_points=-20.0,
        tenor_days=30,
        us_rate=4.50,
        pair="USDTHB",
        base_day_count=360,
        quote_day_count=365,
    )
    assert r_20 is not None and r_20 < 0.0


def test_cip_preserves_overnight_tenor_one_day():
    r_1d = compute_cip_implied_rate(
        spot_fx=7.80,
        forward_points=-1.0,
        tenor_days=1,
        us_rate=4.50,
        pair="USDHKD",
        base_day_count=360,
        quote_day_count=365,
    )
    r_30d = compute_cip_implied_rate(
        spot_fx=7.80,
        forward_points=-1.0,
        tenor_days=30,
        us_rate=4.50,
        pair="USDHKD",
        base_day_count=360,
        quote_day_count=365,
    )
    assert r_1d is not None and r_30d is not None
    assert abs(r_1d - r_30d) > 0.25

    thor_model = EconometricAnchorModel(BenchmarkId.THOR_ON)
    r_thor = thor_model.compute_cip_implied_rate(
        spot_fx=34.50,
        forward_points=-5.0,
        us_rate=4.50,
        tenor_days=30,
    )
    assert r_thor < 3.0


@pytest.mark.parametrize("bm", list(BenchmarkId))
def test_pit_features_invariant_to_contemporaneous_and_future_shocks(bm, rates_panel_factory):
    df = rates_panel_factory(bm, n_days=160, seed=11)
    X_clean, y_clean, prior_clean = build_pit_feature_matrix(df, bm)
    assert list(X_clean.columns) == list(PIT_FEATURE_COLUMNS)
    assert len(X_clean) == len(df) - 1
    assert len(y_clean) == len(X_clean)
    assert len(prior_clean) == len(X_clean)

    probe_idx = X_clean.index[80]
    df_shocked = df.copy()
    df_shocked.loc[probe_idx:, "fixing"] += 5.0
    df_shocked.loc[probe_idx:, "policy_rate"] += 2.0
    df_shocked.loc[probe_idx:, "us_sofr"] += 3.0
    df_shocked.loc[probe_idx:, "spot_fx"] += 0.05
    df_shocked.loc[probe_idx:, "fwd_points"] -= 50.0
    df_shocked.loc[probe_idx:, "liquidity_metric"] *= 0.2
    df_shocked.loc[probe_idx:, "ois_1m"] += 1.5

    X_shocked, _, prior_shocked = build_pit_feature_matrix(df_shocked, bm)
    np.testing.assert_allclose(
        X_clean.loc[probe_idx].to_numpy(dtype=float),
        X_shocked.loc[probe_idx].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-12,
        equal_nan=True,
    )
    assert abs(float(prior_clean.loc[probe_idx]) - float(prior_shocked.loc[probe_idx])) < 1e-12


def test_sora_pre_9am_enforces_two_day_fixing_lag(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.SORA_ON, n_days=120, seed=19)
    X_clean, _, prior_clean = build_pit_feature_matrix(
        df, BenchmarkId.SORA_ON, sora_pre_9am=True
    )
    assert len(X_clean) == len(df) - 2

    probe_pos = 60
    probe_idx = X_clean.index[probe_pos]
    t_minus_1_idx = df.index[df.index.get_loc(probe_idx) - 1]

    df_shocked = df.copy()
    df_shocked.loc[t_minus_1_idx:, "fixing"] += 4.5
    df_shocked.loc[probe_idx:, "policy_rate"] += 1.5
    df_shocked.loc[probe_idx:, "fwd_points"] -= 25.0

    X_shocked, _, prior_shocked = build_pit_feature_matrix(
        df_shocked, BenchmarkId.SORA_ON, sora_pre_9am=True
    )
    np.testing.assert_allclose(
        X_clean.loc[probe_idx].to_numpy(dtype=float),
        X_shocked.loc[probe_idx].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-12,
        equal_nan=True,
    )
    assert abs(float(prior_clean.loc[probe_idx]) - float(prior_shocked.loc[probe_idx])) < 1e-12


def test_weekend_month_end_and_post_month_end_reset(rates_panel_factory):
    # 2024-01-02 through 2025-07-01 (~390 business days) covers May 2025 where May 31 is Saturday
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=400, seed=5)
    X_pit, _, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)

    # May 30, 2025 (Fri) is last joint business day of May 2025 for USDHKD
    may_29 = pd.Timestamp("2025-05-29")
    may_30 = pd.Timestamp("2025-05-30")
    jun_02 = pd.Timestamp("2025-06-02")

    assert X_pit.loc[may_29, "is_month_end_t_minus_1"] == 1.0
    assert X_pit.loc[may_29, "bdays_to_month_end"] == 1.0
    assert X_pit.loc[may_30, "is_month_end_bday"] == 1.0
    assert X_pit.loc[may_30, "bdays_to_month_end"] == 0.0
    assert X_pit.loc[jun_02, "is_post_month_end_reset"] == 1.0


@pytest.mark.parametrize("bm", list(BenchmarkId))
def test_delta_fwd_points_nonzero_variance(bm, rates_panel_factory):
    df = rates_panel_factory(bm, n_days=120, seed=17)
    X_pit, _, _ = build_pit_feature_matrix(df, bm)
    assert float(X_pit["delta_fwd_points"].dropna().var()) > 0.0


@pytest.mark.parametrize("bm", list(BenchmarkId))
def test_bdays_to_month_end_never_negative(bm, rates_panel_factory):
    df = rates_panel_factory(bm, n_days=300, seed=23)
    X_pit, _, _ = build_pit_feature_matrix(df, bm)
    assert (X_pit["bdays_to_month_end"] >= 0.0).all()


def test_missing_optional_columns_and_benchmark_features(rates_panel_factory):
    df_hkd = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=80, seed=3).drop(
        columns=["ois_1m", "ois_3m", "fwd_tenor_days"]
    )
    X_hkd, _, _ = build_pit_feature_matrix(df_hkd, BenchmarkId.HIBOR_ON)
    assert X_hkd["curve_slope_1m_on"].isna().all()
    assert X_hkd["cu_band_pos"].notna().all()
    assert (X_hkd["inv_log_agg_bal"] > 0.0).all()

    df_sgd = rates_panel_factory(BenchmarkId.SORA_ON, n_days=80, seed=3)
    X_sgd, _, _ = build_pit_feature_matrix(df_sgd, BenchmarkId.SORA_ON)
    assert ((X_sgd["reserve_maintenance_cycle_day"] >= 1.0) & (X_sgd["reserve_maintenance_cycle_day"] <= 10.0)).all()
    thursdays = X_sgd.index.dayofweek == 3
    assert (X_sgd.loc[thursdays, "is_mas_bill_settlement"] == 1.0).all()
    assert (X_sgd.loc[~thursdays, "is_mas_bill_settlement"] == 0.0).all()

    df_thb = rates_panel_factory(BenchmarkId.THOR_ON, n_days=80, seed=3)
    X_thb, _, _ = build_pit_feature_matrix(df_thb, BenchmarkId.THOR_ON)
    assert float(X_thb["repo_vol_z20"].dropna().std()) > 0.0


def test_intraday_mode_uses_live_market_but_still_lags_fixing(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=80, seed=9)
    X_intra, _, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON, intraday_mode=True)
    probe_idx = X_intra.index[40]
    assert abs(float(X_intra.loc[probe_idx, "spot_fx_pit"]) - float(df.loc[probe_idx, "spot_fx"])) < 1e-12

    df_shocked = df.copy()
    df_shocked.loc[probe_idx:, "fixing"] += 3.0
    X_shocked, _, _ = build_pit_feature_matrix(df_shocked, BenchmarkId.HIBOR_ON, intraday_mode=True)
    np.testing.assert_allclose(
        X_intra.loc[probe_idx].to_numpy(dtype=float),
        X_shocked.loc[probe_idx].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-12,
        equal_nan=True,
    )

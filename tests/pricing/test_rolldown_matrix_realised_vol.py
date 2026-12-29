# -*- coding: utf-8 -*-
"""RolldownMatrixEngine must use real per-tenor realised vol, never hard-coded constants."""
import math

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.forward_rv_grid import GRID_HISTORY_TENORS, tenor_forward_rv
from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine

SPOT = {"3M": 4.0, "6M": 4.1, "1Y": 4.2, "2Y": 4.0, "3Y": 3.9, "5Y": 3.95, "7Y": 4.05, "10Y": 4.2}


def _hist(n_rows: int = 90) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2026-01-01", periods=n_rows)
    data = {}
    for i, t in enumerate(GRID_HISTORY_TENORS):
        vol = 0.02 + 0.01 * i  # different vol per tenor
        data[t] = SPOT[t] + np.cumsum(rng.normal(0.0, vol, n_rows))
    return pd.DataFrame(data, index=idx)


def _scaled_hist(step_size: float, n_rows: int = 90, tenors=GRID_HISTORY_TENORS) -> pd.DataFrame:
    idx = pd.bdate_range("2026-01-01", periods=n_rows)
    steps = np.where(np.arange(n_rows) % 2 == 0, step_size, -step_size)
    return pd.DataFrame({t: 4.0 + np.cumsum(steps) for t in tenors}, index=idx)


def test_no_history_gives_nan_vol_and_insufficient_label():
    opps = RolldownMatrixEngine().compute_rolldown_and_efficiency("USD", SPOT, forward_horizon="3M")
    assert opps
    for o in opps:
        assert math.isnan(o.realized_vol_bps)
        assert math.isnan(o.efficiency_ratio)
        assert math.isnan(o.z_score)
        assert "Insufficient history" in o.recommendation
        assert o.realized_vol_bps not in (65.0, 55.0, 45.0, 70.0, 50.0, 40.0)


def test_history_drives_per_tenor_vol_and_z():
    hist = _hist()
    opps = {o.tenor: o for o in RolldownMatrixEngine().compute_rolldown_and_efficiency(
        "USD", SPOT, forward_horizon="3M", hist_curve_df=hist)}
    expected = tenor_forward_rv(hist, "5Y", horizon_months=3)
    assert opps["5Y"].realized_vol_bps == pytest.approx(expected["rv_bp"])
    assert opps["5Y"].z_score == pytest.approx(expected["z_score"])
    assert opps["2Y"].realized_vol_bps != pytest.approx(opps["10Y"].realized_vol_bps)
    ratio = opps["5Y"].total_carry_roll_bps / opps["5Y"].realized_vol_bps
    assert opps["5Y"].efficiency_ratio == pytest.approx(ratio)


def test_rank_handles_nan_and_sorts_valid_first():
    hist = _hist()
    df = RolldownMatrixEngine().rank_cross_market_opportunities(
        {"usd": SPOT, "EUR": SPOT}, forward_horizon="3M", curve_histories={"USD": hist})
    assert "Horizon RV (bps)" in df.columns
    assert "Realized Vol (bps)" not in df.columns
    assert list(df.index) == list(range(len(df)))
    assert "n/a" in set(df["Rolldown / Vol Ratio"])
    first_na = df["Rolldown / Vol Ratio"].tolist().index("n/a")
    assert set(df.iloc[:first_na]["Currency"]) == {"USD"}
    assert set(df.iloc[first_na:]["Currency"]) == {"EUR"}


def test_rolldown_recommendation_gating_with_real_history():
    eng = RolldownMatrixEngine()
    steep = {"3M": 2.0, "6M": 2.2, "1Y": 2.5, "2Y": 3.0, "3Y": 3.4, "5Y": 4.0, "7Y": 4.5, "10Y": 5.0}
    inverted = {"3M": 5.5, "6M": 5.3, "1Y": 5.0, "2Y": 4.5, "3Y": 4.1, "5Y": 3.5, "7Y": 3.1, "10Y": 2.7}
    tiny_vol = _scaled_hist(step_size=0.001, n_rows=90)
    large_vol = _scaled_hist(step_size=0.50, n_rows=90)

    rec_opps = {o.tenor: o for o in eng.compute_rolldown_and_efficiency("USD", steep, "3M", hist_curve_df=tiny_vol)}
    pay_opps = {o.tenor: o for o in eng.compute_rolldown_and_efficiency("USD", inverted, "3M", hist_curve_df=tiny_vol)}
    neu_opps = {o.tenor: o for o in eng.compute_rolldown_and_efficiency("USD", steep, "3M", hist_curve_df=large_vol)}

    assert rec_opps["5Y"].total_carry_roll_bps > 0 and rec_opps["5Y"].efficiency_ratio >= 0.5
    assert rec_opps["5Y"].recommendation.startswith("Strong Receive")
    assert pay_opps["5Y"].total_carry_roll_bps < 0 and pay_opps["5Y"].efficiency_ratio <= -0.5
    assert pay_opps["5Y"].recommendation.startswith("Strong Pay")
    assert abs(neu_opps["5Y"].efficiency_ratio) < 0.5
    assert neu_opps["5Y"].recommendation.startswith("Neutral")


def test_partial_tenors_nan_for_missing_and_finite_for_present():
    hist = _hist(90).drop(columns=["7Y", "10Y"])
    opps = {o.tenor: o for o in RolldownMatrixEngine().compute_rolldown_and_efficiency(
        "USD", SPOT, forward_horizon="3M", hist_curve_df=hist)}
    for missing in ("7Y", "10Y"):
        assert math.isnan(opps[missing].realized_vol_bps)
        assert math.isnan(opps[missing].efficiency_ratio)
        assert "Insufficient history" in opps[missing].recommendation
    for present in ("1Y", "2Y", "3Y", "5Y"):
        assert math.isfinite(opps[present].realized_vol_bps)
        assert math.isfinite(opps[present].efficiency_ratio)


def test_flat_history_returns_zero_rv_and_flat_label():
    flat = _scaled_hist(step_size=0.0, n_rows=70)
    opps = RolldownMatrixEngine().compute_rolldown_and_efficiency(
        "USD", SPOT, forward_horizon="3M", hist_curve_df=flat)
    for o in opps:
        assert o.realized_vol_bps == 0.0
        assert math.isnan(o.z_score)
        assert math.isnan(o.efficiency_ratio)
        assert o.recommendation == "Zero realised vol (flat history)"


def test_hist_yield_series_parameter_removed():
    import inspect
    sig = inspect.signature(RolldownMatrixEngine.compute_rolldown_and_efficiency)
    assert list(sig.parameters) == ["self", "currency", "spot_curve", "forward_horizon", "hist_curve_df"]
    sig_helper = inspect.signature(RolldownMatrixEngine._tenor_vol_and_z)
    assert list(sig_helper.parameters) == ["tenor", "h_months", "hist_curve_df"]

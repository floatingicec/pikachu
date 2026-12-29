# -*- coding: utf-8 -*-
"""RolldownMatrixEngine must use real per-tenor realised vol, never hard-coded constants."""
import math

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.forward_rv_grid import GRID_HISTORY_TENORS, tenor_forward_rv
from src.pricing.rates.live_curve_loader import TENOR_TO_YEARS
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


def test_no_history_gives_nan_vol_and_insufficient_label():
    opps = RolldownMatrixEngine().compute_rolldown_and_efficiency("USD", SPOT, forward_horizon="3M")
    assert opps
    for o in opps:
        assert math.isnan(o.realized_vol_bps)
        assert math.isnan(o.efficiency_ratio)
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
        {"USD": SPOT, "EUR": SPOT}, forward_horizon="3M", curve_histories={"USD": hist})
    assert "n/a" in set(df["Rolldown / Vol Ratio"])
    first_na = df["Rolldown / Vol Ratio"].tolist().index("n/a")
    assert set(df.iloc[:first_na]["Currency"]) == {"USD"}
    assert set(df.iloc[first_na:]["Currency"]) == {"EUR"}

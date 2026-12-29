# -*- coding: utf-8 -*-
"""Unit tests for the Forward RV Grid (Vrate Sheet3 port)."""
import math

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.forward_rv_grid import (
    GRID_COLUMNS,
    GRID_HISTORY_TENORS,
    STATUS_INSUFFICIENT,
    STATUS_VALID,
    build_forward_rv_grid,
    compute_forward_rv_metrics,
    forward_rate_series,
    instrument_series_bp,
    spot_rate_series,
    tenor_forward_rv,
)
from src.pricing.rates.live_curve_loader import TENOR_TO_YEARS


def _linear_hist(n_rows: int, tenors=GRID_HISTORY_TENORS, seed: int = 7) -> pd.DataFrame:
    """Curve r(y) = 2 + 0.1*y (%) plus a common random-walk level shift per day."""
    rng = np.random.default_rng(seed)
    shift = np.cumsum(rng.normal(0.0, 0.03, n_rows))
    idx = pd.bdate_range("2026-01-01", periods=n_rows)
    data = {t: 2.0 + 0.1 * TENOR_TO_YEARS[t] + shift for t in tenors}
    return pd.DataFrame(data, index=idx)


def _static_hist(level_fn, n_rows: int = 3) -> pd.DataFrame:
    """Constant-in-time curve with r(tenor) = level_fn(years) (%)."""
    idx = pd.bdate_range("2026-01-01", periods=n_rows)
    row = [level_fn(TENOR_TO_YEARS[t]) for t in GRID_HISTORY_TENORS]
    return pd.DataFrame([row] * n_rows, index=idx, columns=list(GRID_HISTORY_TENORS))


def test_spot_interpolation_on_numeric_years():
    hist = _linear_hist(5)
    s = spot_rate_series(hist, 4.0)  # between 3Y and 5Y pillars
    expected = 2.0 + 0.1 * 4.0 + (hist["1Y"] - 2.1)
    assert np.allclose(s.to_numpy(), expected.to_numpy())


def test_forward_rate_matches_closed_form():
    hist = _static_hist(lambda y: 2.0 + 0.1 * y)
    f = forward_rate_series(hist, 0.25, 1.0)
    # R(0.25)=2.025, R(1.25)=2.125 -> F = (2.125*1.25 - 2.025*0.25)/1 = 2.15
    assert f.iloc[-1] == pytest.approx(2.15, abs=1e-9)


def test_flat_curve_forward_equals_spot():
    hist = _static_hist(lambda y: 3.0)
    assert forward_rate_series(hist, 0.25, 5.0).iloc[-1] == pytest.approx(3.0)


def test_fly_weights_in_bp():
    hist = _static_hist(lambda y: 2.0 + 0.1 * y)
    fly = instrument_series_bp(hist, {"5Y": 2.0, "2Y": -1.0, "10Y": -1.0}, 0.0)
    # 2*2.5 - 2.2 - 3.0 = -0.2% = -20bp
    assert fly.iloc[-1] == pytest.approx(-20.0, abs=1e-9)


def test_metrics_match_independent_numpy():
    idx = pd.bdate_range("2026-01-01", periods=80)
    spot = pd.Series(100.0, index=idx)
    steps = np.where(np.arange(80) % 2 == 0, 1.0, -0.5)
    fwd = pd.Series(110.0 + np.cumsum(steps), index=idx)
    m = compute_forward_rv_metrics(spot, fwd, window=63, horizon_days=63)
    tail = fwd.iloc[-63:]
    exp_z = (fwd.iloc[-1] - tail.mean()) / tail.std(ddof=1)
    exp_rv = fwd.diff().iloc[-63:].std(ddof=1) * math.sqrt(63)
    assert m["status"] == STATUS_VALID
    assert m["n_obs"] == 80
    assert m["roll_bp"] == pytest.approx(fwd.iloc[-1] - 100.0)
    assert m["z_score"] == pytest.approx(exp_z)
    assert m["rv_bp"] == pytest.approx(exp_rv)
    assert m["roll_to_rv"] == pytest.approx((fwd.iloc[-1] - 100.0) / exp_rv)


def test_insufficient_history_returns_nan_not_constants():
    hist = _linear_hist(30)
    m = tenor_forward_rv(hist, "5Y", horizon_months=3, window=63)
    assert m["status"] == STATUS_INSUFFICIENT
    assert m["n_obs"] == 30
    for key in ("rv_bp", "z_score", "roll_to_rv", "roll_bp"):
        assert math.isnan(m[key])


def test_grid_skips_missing_pillars_and_formats_units():
    full = _linear_hist(90)
    partial = _linear_hist(90, tenors=("3M", "6M", "1Y", "2Y", "3Y", "5Y"), seed=11)
    grid = build_forward_rv_grid({"usd": full, "INR": partial}, horizon_months=6)
    assert list(grid.columns) == GRID_COLUMNS
    inr = grid[grid["Currency"] == "INR"]
    assert set(inr["Instrument"]) == {"1Y", "2Y", "5Y", "1s2s", "2s5s"}
    usd = grid[grid["Currency"] == "USD"].set_index("Instrument")
    assert len(usd) == 8
    assert usd.loc["5Y", "Unit"] == "%" and usd.loc["2s5s", "Unit"] == "bp"
    assert usd.loc["5Y", "Spot Level"] == pytest.approx(full["5Y"].iloc[-1], abs=1e-3)
    assert usd.loc["2s5s", "Roll / Qtr (bp)"] == pytest.approx(usd.loc["2s5s", "Roll Fwd-Spot (bp)"] / 2.0, abs=0.08)
    assert (usd["Status"] == STATUS_VALID).all()


def test_rates_tab_renders_forward_rv_grid_from_histories():
    from src.dash_app.tabs import rates_tab

    div = rates_tab._render_forward_rv_grid({"USD": _linear_hist(90)})
    text = str(div)
    assert "Forward RV Grid" in text
    assert "rates-forward-rv-grid" in text
    empty = str(rates_tab._render_forward_rv_grid({}))
    assert "INSUFFICIENT" in empty or "No canonical curve history" in empty

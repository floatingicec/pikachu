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
    STATUS_STALE,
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


def _walk_components(node):
    yield node
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            yield from _walk_components(ch)
    elif children is not None and not isinstance(children, (str, bytes)):
        yield from _walk_components(children)


def test_metrics_boundary_63_insufficient_64_valid():
    idx = pd.bdate_range("2026-01-01", periods=64)
    spot = pd.Series(100.0, index=idx)
    fwd = pd.Series(105.0 + np.where(np.arange(64) % 2 == 0, 1.0, -1.0), index=idx)
    m63 = compute_forward_rv_metrics(spot.iloc[:63], fwd.iloc[:63], window=63, horizon_days=63)
    m64 = compute_forward_rv_metrics(spot, fwd, window=63, horizon_days=63)
    assert m63["status"] == STATUS_INSUFFICIENT and m63["n_obs"] == 63
    assert m64["status"] == STATUS_VALID and m64["n_obs"] == 64


def test_metrics_sorts_unsorted_index():
    idx = pd.bdate_range("2026-01-01", periods=70)
    spot = pd.Series(100.0 + np.arange(70) * 0.1, index=idx)
    fwd = pd.Series(110.0 + np.cumsum(np.where(np.arange(70) % 2 == 0, 1.0, -0.5)), index=idx)
    perm = idx[::-1]
    assert compute_forward_rv_metrics(spot.loc[perm], fwd.loc[perm]) == compute_forward_rv_metrics(spot, fwd)


def test_metrics_zero_variance_flat_history():
    flat = _static_hist(lambda y: 3.0, n_rows=70)
    m = tenor_forward_rv(flat, "5Y", horizon_months=3, window=63)
    assert m["status"] == STATUS_VALID
    assert m["rv_bp"] == 0.0
    assert math.isnan(m["z_score"])
    assert math.isnan(m["roll_to_rv"])


def test_spot_skips_per_row_nan_pillars_and_requires_two_finite():
    hist = _static_hist(lambda y: 2.0 + 0.1 * y, n_rows=3)
    hist.iloc[0, hist.columns.get_loc("5Y")] = np.nan
    hist.iloc[1, :] = np.nan
    hist.iloc[1, hist.columns.get_loc("1Y")] = 2.1
    s = spot_rate_series(hist, 4.0)
    assert s.iloc[0] == pytest.approx(2.4, abs=1e-9)
    assert math.isnan(s.iloc[1])
    assert s.iloc[2] == pytest.approx(2.4, abs=1e-9)


def test_spot_extrapolates_last_segment_slope_beyond_last_pillar():
    hist = _static_hist(lambda y: 2.0 + 0.1 * y, n_rows=3)
    s = spot_rate_series(hist, 12.0)
    assert s.iloc[-1] == pytest.approx(3.2, abs=1e-9)


def test_spot_interpolates_10_25y_when_30y_pillar_present():
    hist = _static_hist(lambda y: 2.0 + 0.1 * y, n_rows=3)
    hist["30Y"] = 7.0  # 10Y=3.0, 30Y=7.0 -> slope 0.2/yr -> 10.25Y = 3.05
    s = spot_rate_series(hist, 10.25)
    assert s.iloc[-1] == pytest.approx(3.05, abs=1e-9)


def test_attach_long_end_preserves_core_and_ffills_limit_5():
    from src.dash_app.tabs import rates_tab

    core_idx = pd.bdate_range("2026-01-01", periods=15)
    core = pd.DataFrame({"7Y": 3.0, "10Y": 3.2}, index=core_idx)
    # Long-end starts on row 3, has a value at row 3, then NaN/missing through row 14
    long_df = pd.DataFrame(
        {"7Y": [9.9] * 1, "10Y": [9.9] * 1, "30Y": [4.0]},
        index=core_idx[3:4],
    )
    attached = rates_tab._attach_long_end(core, long_df)
    assert list(attached.index) == list(core_idx)
    assert (attached["10Y"] == 3.2).all()
    assert attached["30Y"].iloc[:3].isna().all()
    assert (attached["30Y"].iloc[3:9] == 4.0).all()  # row 3 + 5 forward-filled rows = rows 3..8
    assert attached["30Y"].iloc[9:].isna().all()
    assert list(rates_tab._attach_long_end(core, pd.DataFrame()).columns) == ["7Y", "10Y"]


def test_staleness_flag_and_lag_bdays():
    newer_idx = pd.bdate_range(end="2026-12-28", periods=80)
    older_idx = pd.bdate_range(end="2026-12-14", periods=80)  # 10 business days before 2026-12-28
    assert int(np.busday_count("2026-12-14", "2026-12-28")) == 10
    newer = _linear_hist(80).set_axis(newer_idx)
    older = _linear_hist(80, seed=9).set_axis(older_idx)
    short = _linear_hist(20, seed=12)

    grid = build_forward_rv_grid({"USD": newer, "SGD": older, "THB": short})
    assert grid.columns.tolist().index("Lag (bd)") == grid.columns.tolist().index("As Of") + 1
    usd = grid[grid["Currency"] == "USD"]
    sgd = grid[grid["Currency"] == "SGD"]
    thb = grid[grid["Currency"] == "THB"]
    assert (usd["Status"] == STATUS_VALID).all()
    assert (usd["Lag (bd)"] == 0).all()
    assert (sgd["Status"] == STATUS_STALE).all()
    assert (sgd["Lag (bd)"] == 10).all()
    assert (thb["Status"] == STATUS_INSUFFICIENT).all()
    assert thb["Lag (bd)"].isna().all()


def test_invalid_horizon_months_raises():
    hist = _linear_hist(70)
    for bad in (0, -3):
        with pytest.raises(ValueError, match="horizon_months must be a positive integer"):
            build_forward_rv_grid({"USD": hist}, horizon_months=bad)
        with pytest.raises(ValueError, match="horizon_months must be a positive integer"):
            tenor_forward_rv(hist, "5Y", horizon_months=bad)


def test_render_forward_rv_grid_stale_label_and_skips_empty_heatmap():
    from dash import dcc
    from src.dash_app.tabs import rates_tab

    newer = _linear_hist(80).set_axis(pd.bdate_range(end="2026-12-28", periods=80))
    older = _linear_hist(80, seed=9).set_axis(pd.bdate_range(end="2026-12-14", periods=80))
    div = rates_tab._render_forward_rv_grid({"USD": newer, "SGD": older})
    graphs = [c for c in _walk_components(div) if isinstance(c, dcc.Graph)]
    assert len(graphs) == 1
    y_labels = list(graphs[0].figure.data[0].y)
    assert "USD" in y_labels
    assert "SGD ⚠ 2026-12-14" in y_labels

    # Flat history (all NaN Roll/RV) and short history (no VALID/STALE) skip dcc.Graph entirely
    flat_div = rates_tab._render_forward_rv_grid({"USD": _static_hist(lambda y: 3.0, n_rows=70)})
    assert [c for c in _walk_components(flat_div) if isinstance(c, dcc.Graph)] == []
    assert "rates-forward-rv-grid" in str(flat_div)
    short_div = rates_tab._render_forward_rv_grid({"USD": _linear_hist(20)})
    assert [c for c in _walk_components(short_div) if isinstance(c, dcc.Graph)] == []
    assert "rates-forward-rv-grid" in str(short_div)

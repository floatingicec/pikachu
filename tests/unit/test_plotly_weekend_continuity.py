# -*- coding: utf-8 -*-
"""Unit tests for global Plotly weekend-gap continuity & weekend separators."""

from __future__ import annotations

import json
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.dash_app.utils import apply_plotly_theme, apply_weekend_continuity


def test_intraday_fx_sgt_collapses_closed_weekend_preserves_sat_ny_close_and_adds_separators():
    # Build 2 weeks of 15m FX bars in Asia/Singapore:
    # Mon 05:00 -> Sat 05:45 (open), Sat 06:00 -> Mon 04:45 (closed)
    idx_all = pd.date_range("2026-12-01 05:00", "2026-12-18 03:45", freq="15min")
    open_mask = ~(
        (idx_all.dayofweek == 6)
        | ((idx_all.dayofweek == 5) & (idx_all.hour >= 6))
        | ((idx_all.dayofweek == 0) & (idx_all.hour < 5))
    )
    idx = idx_all[open_mask]
    y = 1.07 + 0.002 * np.sin(np.linspace(0, 12, len(idx)))

    fig = go.Figure(go.Scatter(x=[t.isoformat() for t in idx], y=y.tolist(), mode="lines"))
    apply_plotly_theme(fig)

    rbs = list(fig.layout.xaxis.rangebreaks or ())
    assert len(rbs) == 2, f"Expected 2 exact weekend rangebreaks, got {rbs}"
    # Must NOT use naive ['sat', 'mon'] which would hide Saturday 00:00-05:45 SGT NY close!
    for rb in rbs:
        b0, b1 = rb.bounds
        assert "2026-12-" in str(b0) and "06:00:00" in str(b0)
        assert "04:59:59" in str(b1)

    seps = [s for s in (fig.layout.shapes or ()) if getattr(s, "name", None) == "__weekend_sep__"]
    assert len(seps) == 2
    assert all(s.line.dash == "dot" for s in seps)
    assert fig.layout.meta["weekend_continuity"] is True
    json.dumps(fig.to_plotly_json(), allow_nan=False)


def test_daily_weekday_series_applies_sat_mon_rangebreak_and_respects_separator_cap():
    # Short 2-month daily series -> rangebreak + clean weekly separators
    idx_2m = pd.bdate_range("2026-10-15", "2026-12-18")
    fig_short = go.Figure(go.Scatter(x=idx_2m, y=np.linspace(4.0, 4.5, len(idx_2m)), mode="lines"))
    apply_plotly_theme(fig_short)

    rbs = list(fig_short.layout.xaxis.rangebreaks or ())
    assert len(rbs) == 1 and list(rbs[0].bounds) == ["sat", "mon"]
    seps_short = [s for s in (fig_short.layout.shapes or ()) if getattr(s, "name", None) == "__weekend_sep__"]
    assert 6 <= len(seps_short) <= 12

    # Multi-year 3Y daily series -> still collapses weekends, but skips excessive separator lines (>35)
    idx_3y = pd.bdate_range("2024-01-02", "2026-12-18")
    fig_long = go.Figure(go.Scatter(x=idx_3y, y=np.linspace(3.5, 4.5, len(idx_3y)), mode="lines"))
    apply_plotly_theme(fig_long)
    assert list(fig_long.layout.xaxis.rangebreaks[0].bounds) == ["sat", "mon"]
    seps_long = [s for s in (fig_long.layout.shapes or ()) if getattr(s, "name", None) == "__weekend_sep__"]
    assert len(seps_long) == 0


def test_skips_non_date_monthly_crypto_and_existing_rangebreaks():
    # 1. Categorical bar chart (e.g. tenors)
    fig_cat = go.Figure(go.Bar(x=["1Y", "2Y", "5Y", "10Y", "30Y"], y=[4.5, 4.4, 4.3, 4.5, 4.7]))
    apply_plotly_theme(fig_cat)
    assert not fig_cat.layout.xaxis.rangebreaks

    # 2. Time-of-day HH:MM bar chart
    fig_tod = go.Figure(go.Bar(x=["08:00", "08:15", "08:30", "08:45", "09:00"], y=[90, 110, 120, 105, 95]))
    apply_plotly_theme(fig_tod)
    assert not fig_tod.layout.xaxis.rangebreaks

    # 3. Monthly macro chart (e.g. CPI)
    idx_m = pd.date_range("2022-01-31", periods=48, freq="ME")
    fig_m = go.Figure(go.Scatter(x=idx_m, y=np.linspace(2.0, 3.5, len(idx_m))))
    apply_plotly_theme(fig_m)
    assert not fig_m.layout.xaxis.rangebreaks

    # 4. 24/7 Crypto asset with Sunday bars
    idx_crypto = pd.date_range("2026-12-01", "2026-12-18", freq="D")
    fig_crypto = go.Figure(go.Scatter(x=idx_crypto, y=np.linspace(90000, 100000, len(idx_crypto))))
    apply_plotly_theme(fig_crypto)
    assert not fig_crypto.layout.xaxis.rangebreaks

    # 5. Existing custom rangebreak preserved untouched
    idx_d = pd.bdate_range("2026-11-01", "2026-12-18")
    custom_rb = [dict(values=["2026-11-26"])]
    fig_custom = go.Figure(go.Scatter(x=idx_d, y=np.arange(len(idx_d))))
    fig_custom.update_xaxes(rangebreaks=custom_rb)
    apply_weekend_continuity(fig_custom)
    assert list(fig_custom.layout.xaxis.rangebreaks[0].values) == ["2026-11-26"]

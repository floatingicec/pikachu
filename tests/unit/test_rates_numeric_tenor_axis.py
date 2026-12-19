"""Unit & UI tests verifying proportional numeric tenor axes and chronological sorting across Rates & Liquidity."""

from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from src.analytics.curves.tenor_utils import (
    build_numeric_tenor_axis,
    tenor_sort_key,
    tenor_to_years,
)
from src.analytics.engines.rates_rv_scanner_engine import RatesRVScannerEngine
from src.dash_app.tabs import rates_rv_scanner_tab, singapore_rates_tab


def test_tenor_sort_key_places_2y_before_10y_and_spreads_after_outrights() -> None:
    # Deliberately unsorted / lexicographical input ("10Y" < "2Y")
    raw = ["10Y", "30Y", "2Y10Y", "1M", "5Y", "2Y", "6M", "5Y30Y", "3M", "1Y", "3Y", "7Y", "15Y", "20Y"]
    ordered = sorted(raw, key=tenor_sort_key)
    assert ordered == ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y", "2Y10Y", "5Y30Y"]
    assert ordered.index("2Y") < ordered.index("10Y")


def test_numeric_tenor_axis_is_proportional_to_time() -> None:
    labels = ["1Y", "2Y", "3Y", "5Y", "10Y", "30Y"]
    x_coords, tickvals, ticktext = build_numeric_tenor_axis(labels)
    assert x_coords == [1.0, 2.0, 3.0, 5.0, 10.0, 30.0]
    # 3Y - 5Y gap (2.0Y) must be exactly 2x the 1Y - 2Y gap (1.0Y)
    assert (x_coords[3] - x_coords[2]) == pytest.approx(2.0 * (x_coords[1] - x_coords[0]))
    # 10Y - 30Y gap (20.0Y) must be 4x the 5Y - 10Y gap (5.0Y)
    assert (x_coords[5] - x_coords[4]) == pytest.approx(4.0 * (x_coords[4] - x_coords[3]))
    assert tickvals == x_coords
    assert ticktext == labels

    # Forward slices also map monotonically in proportional midpoint years
    slices = ["1m1m", "3m3m", "6m6m", "1y1y", "2y1y", "3y2y", "5y5y"]
    sx, _, _ = build_numeric_tenor_axis(slices)
    assert all(sx[i] < sx[i + 1] for i in range(len(sx) - 1))
    assert (sx[-1] - sx[-2]) > (sx[2] - sx[1])


def test_riskv_pretrade_snapshot_sorts_2y_before_10y() -> None:
    # Simulate MariaDB alphabetical JSON key order ("10Y" before "2Y")
    dates = pd.bdate_range("2026-09-01", periods=30)
    rows = []
    for i, d in enumerate(dates):
        rows.append({
            "as_of_date": d.date(),
            "tenor_rates": {
                "10Y": 4.20 + 0.005 * i,
                "1M": 4.30,
                "1Y": 4.10,
                "20Y": 4.50,
                "2Y": 4.00 + 0.004 * i,
                "30Y": 4.55,
                "3M": 4.25,
                "3Y": 4.02,
                "5Y": 4.08,
                "6M": 4.18,
                "7Y": 4.15,
            },
        })
    hist_df = pd.DataFrame(rows)
    snap = RatesRVScannerEngine.build_rates_history_snapshot(hist_df, lookback=30)
    tenors = snap["Tenor"].tolist()
    assert tenors.index("2Y") < tenors.index("10Y")
    assert tenors[:11] == ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]
    assert tenors[11:] == ["2Y10Y", "5Y30Y"]


def test_singapore_rates_and_xccy_charts_use_numeric_linear_time_axes() -> None:
    _, _, _, fig_fwd, fig_basis, _, _, _, _ = singapore_rates_tab.update_singapore_rates_tab(None, "swaps", None, None)
    for fig in (fig_fwd, fig_basis):
        assert fig.layout.xaxis.type == "linear"
        xs = np.asarray(fig.data[0].x, dtype=float)
        assert np.all(np.diff(xs) > 0)
        # Non-uniform time spacing (3y2y -> 5y5y much wider than 1m1m -> 3m3m)
        assert (xs[-1] - xs[-2]) > (xs[1] - xs[0]) * 3.0
        json.dumps(fig.to_plotly_json(), allow_nan=False)

    wb_fig, _ = singapore_rates_tab.update_workbench_spread(1, "SGD-OIS", "USD-OIS", "overlay")
    assert wb_fig.layout.xaxis.type == "linear"
    wb_xs = np.asarray(wb_fig.data[0].x, dtype=float)
    assert np.all(np.diff(wb_xs) > 0)
    json.dumps(wb_fig.to_plotly_json(), allow_nan=False)

    _, xccy_curve, xccy_spec, _ = rates_rv_scanner_tab._build_xccy_components("USDKRW")
    for fig in (xccy_curve, xccy_spec):
        assert fig.layout.xaxis.type == "linear"
        json.dumps(fig.to_plotly_json(), allow_nan=False)

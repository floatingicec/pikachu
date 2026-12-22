"""Unit & live tests for Seasonality Scanner asset-class filtering and Active/Upcoming-first ordering."""

from __future__ import annotations

import json
import time
from datetime import datetime

import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder

from src.dash_app.tabs import seasonality_tab
from src.strategies.seasonality_scanner import (
    ASSET_CLASSES,
    SeasonalityScanner,
    classify_asset_class,
    get_ticker_change_spec,
    sort_seasonality_results,
)


def _walk_components(node):
    yield node
    children = getattr(node, "children", None)
    if children is None:
        return
    if isinstance(children, (list, tuple)):
        for ch in children:
            yield from _walk_components(ch)
    else:
        yield from _walk_components(children)


def test_classify_asset_class_covers_all_configured_tickers():
    """Every canonical ticker maps cleanly into FX, Rates, Equities, Commodities, or Credit."""
    expected = {
        "EURUSD Curncy": "FX",
        "USDJPY Curncy": "FX",
        "EURPLN Curncy": "FX",
        "USDCZK Curncy": "FX",
        "KWN+1M Curncy": "FX",
        "USGG10YR Index": "Rates",
        "USSW10 Curncy": "Rates",
        "HDSW5 Curncy": "Rates",
        "MOVE Index": "Rates",
        "US 2s10s": "Rates",
        "HSI Index": "Equities",
        "SPX Index": "Equities",
        "NKY Index": "Equities",
        "XAU Curncy": "Commodities",
        "CO1 Comdty": "Commodities",
        "HG1 Comdty": "Commodities",
        "HYG US Equity": "Credit",
        "LQD US Equity": "Credit",
        "LF98OAS Index": "Credit",
    }
    for tkr, cls in expected.items():
        assert classify_asset_class(tkr) == cls, f"{tkr} classified as {classify_asset_class(tkr)}, expected {cls}"
    assert set(ASSET_CLASSES) == {"FX", "Rates", "Equities", "Commodities", "Credit"}


def test_sort_seasonality_results_always_prioritizes_active_then_upcoming_then_past():
    """Past rows with higher Sharpe must NEVER sort ahead of Active or Upcoming rows."""
    df = pd.DataFrame([
        {"Ticker": "A", "Status": "Past", "Sharpe": 9.9, "Sortino": 12.0, "days_until": 180},
        {"Ticker": "B", "Status": "Upcoming", "Sharpe": 1.2, "Sortino": 1.5, "days_until": 12},
        {"Ticker": "C", "Status": "Active", "Sharpe": 0.9, "Sortino": 1.1, "days_until": 0},
        {"Ticker": "D", "Status": "Active", "Sharpe": 2.4, "Sortino": 3.0, "days_until": 0},
        {"Ticker": "E", "Status": "Upcoming", "Sharpe": 2.1, "Sortino": 2.5, "days_until": 5},
    ])
    ranked = sort_seasonality_results(df, rank_col="Sharpe")
    assert ranked["Status"].tolist() == ["Active", "Active", "Upcoming", "Upcoming", "Past"]
    assert ranked["Ticker"].tolist() == ["D", "C", "E", "B", "A"]


def test_extract_top_windows_guarantees_active_and_upcoming_not_dropped_by_past():
    """Qualifying Active and Upcoming windows must be retained even if two Past windows have higher Sharpe."""
    scanner = SeasonalityScanner(lookback_years=10)
    cur_doy = datetime.now().timetuple().tm_yday
    active_doy = max(1, (cur_doy - 3) % 365 or 1)
    upcoming_doy = (cur_doy + 12) % 365 or 1
    past_doy_1 = (cur_doy + 120) % 365 or 1
    past_doy_2 = (cur_doy + 210) % 365 or 1

    # Construct grouped returns where Past windows have highest Sharpe, Active & Upcoming have lower but qualifying Sharpe
    groups = [
        (past_doy_1, pd.Series([0.050, 0.051, 0.049, 0.050, 0.052])),
        (past_doy_2, pd.Series([0.040, 0.041, 0.039, 0.040, 0.042])),
        (active_doy, pd.Series([0.015, 0.025, 0.010, 0.020, 0.018])),
        (upcoming_doy, pd.Series([0.012, 0.022, 0.008, 0.019, 0.014])),
    ]
    rows = scanner._extract_top_windows(groups, "EURUSD Curncy", 14, min_hit_rate=0.60, min_years=3, direction="Long")
    statuses = [r["Status"] for r in rows]
    assert "Active" in statuses, f"Active window was dropped: {rows}"
    assert "Upcoming" in statuses, f"Upcoming window was dropped: {rows}"
    assert all(r["Asset Class"] == "FX" for r in rows)
    assert all("–" in r["Window"] and "(14d)" in r["Window"] for r in rows)


def test_seasonality_tab_controls_asset_class_filter_and_live_active_first_order():
    """Layout mounts asset-class & status filters; live scan filters by asset class and orders Active->Upcoming->Past."""
    nodes = list(_walk_components(seasonality_tab.layout()))
    ids = {getattr(n, "id", None) for n in nodes}
    for req_id in (
        "seas-briefing-asset-class",
        "seas-briefing-uni",
        "seas-briefing-status",
        "seas-wb-asset-class",
        "seas-wb-uni",
        "seas-wb-status",
    ):
        assert req_id in ids, f"Missing seasonality control id={req_id}"

    # Workbench ticker filtering by Asset Class = Commodities returns only Commodities
    opts, vals = seasonality_tab.update_wb_tickers(seasonality_tab._ALL_UNIVERSES_VAL, "Commodities", None, None, None)
    assert len(opts) >= 4
    assert all(classify_asset_class(o["value"]) == "Commodities" for o in opts)
    assert len(vals) >= 4

    # Live Briefing Panel scan for FX with Active & Upcoming First
    t0 = time.perf_counter()
    res_fx = seasonality_tab.run_briefing_scan(1, "FX", seasonality_tab._ALL_UNIVERSES_VAL, "Sharpe", "active_first")
    elapsed = time.perf_counter() - t0
    assert elapsed < 15.0, f"FX seasonality scan too slow: {elapsed:.2f}s"

    # Extract rendered table data and verify strict Active -> Upcoming -> Past ordering and FX-only Asset Class
    json.dumps(res_fx, cls=PlotlyJSONEncoder, allow_nan=False)
    tables = [
        n for n in _walk_components(res_fx)
        if hasattr(n, "data") and isinstance(getattr(n, "data", None), list) and getattr(n, "data")
    ]
    assert len(tables) >= 1, "Expected at least one populated seasonality table for FX"
    status_order = {"Active": 0, "Upcoming": 1, "Past": 2}
    for tbl in tables:
        rows = tbl.data
        assert all(r.get("Asset Class") == "FX" for r in rows), f"Non-FX row leaked into FX filter: {rows[:3]}"
        ranks = [status_order.get(r.get("Status"), 9) for r in rows]
        assert ranks == sorted(ranks), f"Table rows not ordered Active -> Upcoming -> Past: {[r.get('Status') for r in rows[:10]]}"


def test_rates_use_bps_change_and_heatmaps_never_mix_rates_with_stocks():
    """Rates/yields/MOVE must compute additive bps change (not % of yield) and render on a separate heatmap from stocks."""
    from unittest.mock import patch
    from dash import dcc

    # 1. Exact unit specs
    for rate_tkr in ("USGG2YR Index", "USGG10YR Index", "USSW10 Curncy", "USGGBE10 Index", "HDSW10 Curncy", "LF98OAS Index"):
        assert get_ticker_change_spec(rate_tkr) == (True, 100.0, "bps"), f"Wrong spec for {rate_tkr}"
    assert get_ticker_change_spec("MOVE Index") == (True, 1.0, "bps")
    for px_tkr in ("KOSPI Index", "HSI Index", "NKY Index", "EURUSD Curncy", "XAU Curncy", "HYG US Equity"):
        assert get_ticker_change_spec(px_tkr) == (False, 100.0, "%"), f"Wrong spec for {px_tkr}"

    # 2. Exact bps calculation: yield rising +0.10 percentage points per month from 0.20% -> +10.0 bps (NOT +50%!)
    dates = pd.bdate_range("2024-01-02", "2026-12-15")
    month_idx = (dates.year - 2024) * 12 + (dates.month - 1)
    y_series = pd.DataFrame({"close_price": 0.20 + 0.10 * month_idx}, index=dates)
    move_series = pd.DataFrame({"close_price": 80.0 + 2.5 * month_idx}, index=dates)
    eq_series = pd.DataFrame({"close_price": 100.0 * (1.02 ** month_idx)}, index=dates)

    fake_map = {
        "USGG2YR Index": y_series,
        "MOVE Index": move_series,
        "KOSPI Index": eq_series,
    }
    scanner = SeasonalityScanner(lookback_years=3)
    with patch.object(scanner, "_prefetch_market_histories", return_value=None), patch.object(
        scanner, "get_historical_data", side_effect=lambda t: fake_map.get(t, pd.DataFrame())
    ):
        hm_bps = scanner.get_monthly_heatmap_data(["USGG2YR Index", "MOVE Index", "KOSPI Index"], unit_filter="bps")
        hm_pct = scanner.get_monthly_heatmap_data(["USGG2YR Index", "MOVE Index", "KOSPI Index"], unit_filter="%")

        assert list(hm_bps.index) == ["USGG2YR Index", "MOVE Index"]
        assert list(hm_pct.index) == ["KOSPI Index"]
        # Feb/Mar/Apr yield move is exactly +10.0 bps (NOT +50%!) and MOVE is +2.5 bps
        assert abs(float(hm_bps.loc["USGG2YR Index", "Feb"]) - 10.0) < 0.2
        assert abs(float(hm_bps.loc["MOVE Index", "Feb"]) - 2.5) < 0.2
        # Equity return is exactly +2.00%
        assert abs(float(hm_pct.loc["KOSPI Index", "Feb"]) - 2.0) < 0.05

        # DoY chart for USGG2YR uses bps unit
        cdf_rate = scanner.get_chart_data("USGG2YR Index")
        assert cdf_rate.attrs.get("unit") == "bps"

        # UI builds two separate heatmaps (never mixing rates with stocks!)
        vis = seasonality_tab._build_seasonality_visuals(
            scanner, ["USGG2YR Index", "MOVE Index", "KOSPI Index"], "USGG2YR Index"
        )
        graphs = {getattr(n, "id", None): n for n in _walk_components(vis) if isinstance(n, dcc.Graph)}
        assert "seas-heatmap-bps-graph" in graphs
        assert "seas-heatmap-pct-graph" in graphs
        assert "seas-doy-overlay-graph" in graphs

        bps_trace = graphs["seas-heatmap-bps-graph"].figure.data[0]
        pct_trace = graphs["seas-heatmap-pct-graph"].figure.data[0]
        assert list(bps_trace.y) == ["USGG2YR Index", "MOVE Index"]
        assert "bp" in str(bps_trace.texttemplate)
        assert list(pct_trace.y) == ["KOSPI Index"]
        assert "%" in str(pct_trace.texttemplate)
        assert "bps" in str(graphs["seas-doy-overlay-graph"].figure.layout.yaxis.title.text).lower()
        json.dumps(vis, cls=PlotlyJSONEncoder, allow_nan=False)

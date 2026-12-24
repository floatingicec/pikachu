"""Tests for Backtester Multi-Asset Portfolio Backtest & AUD/NZD DNT Matrix (Workflows 5.1, 5.2, 5.3, 8.7)."""

from __future__ import annotations

import datetime as dt
import pytest
from dash import dcc, dash_table, html
import dash_bootstrap_components as dbc
import pandas as pd

from src.dash_app.tabs.backtest_tab import (
    DEFAULT_PB_TRADES,
    _build_strategy,
    layout,
    render_dnt_backtest_output,
    render_portfolio_backtest_output,
    update_dnt_barrier_backtest,
    update_portfolio_backtest,
    update_strategy_from_template,
)
from src.strategies.backtest_adapters import SeasonalityCalendarAdapter, CrossFXVECMAdapter, GlobalRatesPCAAdapter


def _find_component_by_id(comp, target_id):
    if getattr(comp, "id", None) == target_id:
        return comp
    children = getattr(comp, "children", None)
    if children is not None:
        if isinstance(children, (list, tuple)):
            for child in children:
                res = _find_component_by_id(child, target_id)
                if res is not None:
                    return res
        else:
            return _find_component_by_id(children, target_id)
    return None


def _find_components(comp, comp_type):
    found = []
    if isinstance(comp, comp_type):
        found.append(comp)
    children = getattr(comp, "children", None)
    if children is not None:
        if isinstance(children, (list, tuple)):
            for child in children:
                found.extend(_find_components(child, comp_type))
        else:
            found.extend(_find_components(children, comp_type))
    return found


def test_layout_mounts_portfolio_backtest_components():
    """Verify that backtest_tab layout mounts all required Portfolio Backtester components."""
    # 1. Preset trades store
    store = _find_component_by_id(layout, "pb-trades-store")
    assert store is not None, "pb-trades-store not found in layout"
    assert isinstance(store.data, list)
    assert len(store.data) >= 3

    # 2. Run action button
    btn = _find_component_by_id(layout, "pb-run-btn")
    assert btn is not None, "pb-run-btn not found in layout"

    # 3. Output container
    container = _find_component_by_id(layout, "pb-output-container")
    assert container is not None, "pb-output-container not found in layout"


def test_layout_mounts_dnt_barrier_components():
    """Verify that backtest_tab layout mounts all required DNT Barrier components."""
    # 1. Pair select
    pair_select = _find_component_by_id(layout, "dnt-pair-select")
    assert pair_select is not None, "dnt-pair-select not found in layout"
    assert pair_select.value == "AUDNZD Curncy"

    # 2. Tenor days
    tenor_input = _find_component_by_id(layout, "dnt-tenor-days")
    assert tenor_input is not None, "dnt-tenor-days not found in layout"
    assert tenor_input.value == 30

    # 3. Monitoring mode
    mode_select = _find_component_by_id(layout, "dnt-monitor-mode")
    assert mode_select is not None, "dnt-monitor-mode not found in layout"
    assert mode_select.value == "intraday_hl"

    # 4. Run button
    btn = _find_component_by_id(layout, "dnt-backtest-btn")
    assert btn is not None, "dnt-backtest-btn not found in layout"

    # 5. Output container
    container = _find_component_by_id(layout, "dnt-backtest-output")
    assert container is not None, "dnt-backtest-output not found in layout"


def test_render_portfolio_backtest_output_structure():
    """Verify that Portfolio Backtest renders KPIs, 4-Way Taylor stacked chart, and monthly heatmap."""
    view = render_portfolio_backtest_output(DEFAULT_PB_TRADES)
    assert view is not None

    # Check KPIs
    assert _find_component_by_id(view, "pb-kpi-total-pnl") is not None
    assert _find_component_by_id(view, "pb-kpi-ann-ret") is not None
    assert _find_component_by_id(view, "pb-kpi-sharpe") is not None
    assert _find_component_by_id(view, "pb-kpi-max-dd") is not None

    # Check Attribution Chart (Spot, Carry, Curve Shift, Roll, Residual)
    attr_graph = _find_component_by_id(view, "pb-attribution-graph")
    assert attr_graph is not None
    fig_attr = attr_graph.figure
    trace_names = [getattr(t, "name", "") for t in getattr(fig_attr, "data", [])]
    assert "Spot" in trace_names
    assert "Carry" in trace_names
    assert "Curve Shift" in trace_names
    assert "Roll" in trace_names
    assert "Residual" in trace_names

    # Check Monthly Heatmap
    heat_graph = _find_component_by_id(view, "pb-heatmap-graph")
    assert heat_graph is not None
    fig_heat = heat_graph.figure
    assert len(fig_heat.data) >= 1


def test_update_portfolio_backtest_callback():
    """Verify callback triggers and returns complete portfolio backtest view."""
    out = update_portfolio_backtest(1, DEFAULT_PB_TRADES)
    assert out is not None
    assert _find_component_by_id(out, "pb-attribution-graph") is not None


def test_render_dnt_backtest_output_structure():
    """Verify that DNT Backtest renders Survival Matrix table, KO Histogram, and Tunnel plot."""
    view = render_dnt_backtest_output(pair="AUDNZD Curncy", tenor_days=30, monitor_mode="intraday_hl")
    assert view is not None

    # 1. DataTable
    tables = _find_components(view, dash_table.DataTable)
    assert len(tables) >= 1
    table = tables[0]
    col_ids = [c["id"] for c in table.columns]
    assert "corridor_label" in col_ids
    assert "survival_rate_pct" in col_ids
    assert "upper_ko_rate_pct" in col_ids
    assert "lower_ko_rate_pct" in col_ids
    assert "edge_pct" in col_ids

    # 2. Histogram Graph
    hist_graph = _find_component_by_id(view, "dnt-histogram-graph")
    assert hist_graph is not None

    # 3. Tunnel Plot Graph
    tunnel_graph = _find_component_by_id(view, "dnt-tunnel-graph")
    assert tunnel_graph is not None


def test_update_dnt_barrier_backtest_callback():
    """Verify DNT callback execution returns populated matrix and charts."""
    out = update_dnt_barrier_backtest(1, "AUDNZD Curncy", 30, "intraday_hl")
    assert out is not None
    assert _find_component_by_id(out, "dnt-matrix-datatable") is not None


def test_template_selector_callback():
    """Verify canonical baseline templates update bt-strategy dropdown."""
    assert update_strategy_from_template("short_gamma_tokyo") == "vol_risk"
    assert update_strategy_from_template("momentum") == "momentum"
    assert update_strategy_from_template("tail_hedge") == "vol_risk"
    assert update_strategy_from_template("fx_carry_canon") == "krw_flow"
    assert update_strategy_from_template("seasonality_calendar") == "seasonality_calendar"
    assert update_strategy_from_template("cross_fx_vecm") == "cross_fx_vecm"
    assert update_strategy_from_template("global_rates_pca") == "global_rates_pca"


def test_seasonality_calendar_adapter():
    """Verify SeasonalityCalendarAdapter generates entry/exit signals during DOY window."""
    adapter = SeasonalityCalendarAdapter({"start_doy": 100, "window_days": 30, "direction": "Long"})
    assert adapter.name == "SeasonalityCalendar"

    dates = pd.date_range("2026-01-01", periods=150, freq="D")
    df = pd.DataFrame({"close": 100.0}, index=dates)
    signals = adapter.generate_signals(df)

    assert not signals.empty
    assert "target_position" in signals.columns
    # Check that inside DOY 100-129 target_position is 1.0
    in_season = (dates.dayofyear >= 100) & (dates.dayofyear < 130)
    assert (signals.loc[in_season, "target_position"] == 1.0).all()
    # Check that outside window target_position is 0.0
    out_of_season = dates.dayofyear < 100
    assert (signals.loc[out_of_season, "target_position"] == 0.0).all()


def test_cross_fx_vecm_and_global_rates_pca_multi_leg_params():
    """Verify CrossFXVECMAdapter and GlobalRatesPCAAdapter accept weights and dv01_ratio."""
    vecm = CrossFXVECMAdapter({
        "symbol": "EURUSD Curncy",
        "leg2": "USDJPY Curncy",
        "leg1_weight": 60.0,
        "leg2_weight": 40.0,
        "dv01_ratio": 1.25,
    })
    assert vecm.leg1_weight == 60.0
    assert vecm.leg2_weight == 40.0
    assert vecm.dv01_ratio == 1.25

    pca = GlobalRatesPCAAdapter({
        "dv01_ratio": 3.8,
        "leg1_weight": 70.0,
        "leg2_weight": 30.0,
    })
    assert pca.dv01_ratio == 3.8
    assert pca.leg1_weight == 70.0
    assert pca.leg2_weight == 30.0

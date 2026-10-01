"""Tests for Bond Issuance & Pricing tab (/bond-issuance).

Verifies auto-mounting of:
1. Canonical Issuance Calendar DataTable on initial load.
2. Historical Volume Stacked Bar Graph on initial load (with synthetic fallback).
3. Pre-populated baseline Bond Pricing metrics (4 KPI cards).
4. Full layout integrity (tabs, controls, loading containers).
"""
import pytest
import pandas as pd
from dash import html, dcc, dash_table
import dash_bootstrap_components as dbc
import plotly.graph_objects as go

from src.dash_app.tabs import bond_issuance_tab


def _find_components_by_id(component, target_id):
    """Helper to find all components with a matching id in a Dash component tree."""
    matches = []
    if getattr(component, "id", None) == target_id:
        matches.append(component)
    children = getattr(component, "children", None)
    if children is not None:
        if isinstance(children, list):
            for child in children:
                matches.extend(_find_components_by_id(child, target_id))
        else:
            matches.extend(_find_components_by_id(children, target_id))
    return matches


def _find_components_by_type(component, component_type):
    """Helper to find all components of a given type in a Dash component tree."""
    matches = []
    if isinstance(component, component_type):
        matches.append(component)
    children = getattr(component, "children", None)
    if children is not None:
        if isinstance(children, list):
            for child in children:
                matches.extend(_find_components_by_type(child, component_type))
        else:
            matches.extend(_find_components_by_type(children, component_type))
    return matches


def test_layout_structure():
    """Verify layout contains tabs, action buttons, and loading containers with pre-populated metrics."""
    res = bond_issuance_tab.layout()
    assert isinstance(res, dbc.Container)

    # Check button IDs exist in layout
    cal_btns = _find_components_by_id(res, "bond-calendar-btn")
    vol_btns = _find_components_by_id(res, "bond-volume-btn")
    calc_btns = _find_components_by_id(res, "bp-calc-btn")
    assert len(cal_btns) == 1, "Expected bond-calendar-btn in layout"
    assert len(vol_btns) == 1, "Expected bond-volume-btn in layout"
    assert len(calc_btns) == 1, "Expected bp-calc-btn in layout"

    # Check loading containers exist in layout
    cal_divs = _find_components_by_id(res, "bond-calendar-div")
    vol_divs = _find_components_by_id(res, "bond-volume-div")
    bp_outputs = _find_components_by_id(res, "bp-output")
    assert len(cal_divs) == 1, "Expected bond-calendar-div container"
    assert len(vol_divs) == 1, "Expected bond-volume-div container"
    assert len(bp_outputs) == 1, "Expected bp-output container"

    # Verify bp-output is pre-populated with baseline pricing metrics
    bp_children = bp_outputs[0].children
    assert bp_children is not None, "bp-output should be pre-populated on initial load"
    cards = _find_components_by_type(bp_children, dbc.Card)
    assert len(cards) == 4, f"Expected 4 baseline KPI cards in bp-output, got {len(cards)}"


def test_build_default_pricing_metrics():
    """Verify build_default_pricing_metrics generates 4 KPI cards with expected baseline values."""
    metrics = bond_issuance_tab.build_default_pricing_metrics()
    assert isinstance(metrics, dbc.Row)

    cards = _find_components_by_type(metrics, dbc.Card)
    assert len(cards) == 4, f"Expected 4 KPI cards, got {len(cards)}"

    headers = [getattr(c.children[0], "children", "") for c in cards if hasattr(c, "children") and len(c.children) > 0]
    expected_headers = ["Clean Price", "Dirty Price", "Accrued Interest", "Macaulay Duration"]
    for expected in expected_headers:
        assert any(expected in str(h) for h in headers), f"Header '{expected}' missing from KPI cards"


def test_fetch_calendar_initial_mount():
    """Initial call to fetch_calendar(None) must return a populated component with a DataTable."""
    output = bond_issuance_tab.fetch_calendar(None)
    assert output is not None

    tables = _find_components_by_type(output, dash_table.DataTable)
    assert len(tables) >= 1, "Expected DataTable in fetch_calendar(None) output"
    table = tables[0]

    assert len(table.data) > 0, "Issuance calendar DataTable should have rows"
    assert len(table.columns) >= 4, "Issuance calendar DataTable should have descriptive columns"
    assert table.sort_action == "native", "DataTable should support native sorting"
    assert table.filter_action == "native", "DataTable should support native filtering"


def test_fetch_calendar_fallback_on_empty(monkeypatch):
    """When _load_issuance_calendar returns None or empty, fallback to canonical schedule."""
    monkeypatch.setattr(bond_issuance_tab, "_load_issuance_calendar", lambda: pd.DataFrame())

    output = bond_issuance_tab.fetch_calendar(None)
    assert output is not None

    tables = _find_components_by_type(output, dash_table.DataTable)
    assert len(tables) >= 1, "Expected DataTable even when DAO calendar is empty"
    table = tables[0]
    assert len(table.data) >= 5, "Synthetic canonical schedule should contain multiple benchmark bonds"

    issuers = [row.get("issuer", "") for row in table.data]
    assert any("US Treasury" in s for s in issuers), "Canonical schedule should include US Treasuries"
    assert any("Bund" in s for s in issuers), "Canonical schedule should include German Bund"


def test_fetch_volume_initial_mount():
    """Initial call to fetch_volume(None) must return a populated component containing dcc.Graph."""
    output = bond_issuance_tab.fetch_volume(None)
    assert output is not None

    graphs = _find_components_by_type(output, dcc.Graph)
    assert len(graphs) >= 1, "Expected dcc.Graph in fetch_volume(None) output"
    fig = graphs[0].figure
    assert isinstance(fig, (go.Figure, dict))

    data = fig.data if isinstance(fig, go.Figure) else fig.get("data", [])
    assert len(data) >= 1, "Expected at least 1 volume trace in figure"
    layout = fig.layout if isinstance(fig, go.Figure) else fig.get("layout", {})
    assert getattr(layout, "height", None) == 420 or (isinstance(layout, dict) and layout.get("height") == 420)
    template = getattr(layout, "template", None) or (layout.get("template") if isinstance(layout, dict) else None)
    assert template is not None, "Chart should have a template configured"
    # Plotly resolves template='plotly_dark' into a Template object with dark plot_bgcolor rgb(17,17,17)
    template_layout = getattr(template, "layout", None) or (template.get("layout") if isinstance(template, dict) else None)
    bg = getattr(template_layout, "plot_bgcolor", None) if template_layout else None
    assert bg == "rgb(17,17,17)" or "dark" in str(template).lower() or template == "plotly_dark"


def test_fetch_volume_fallback_on_unavailable(monkeypatch):
    """When _load_issuance_volume throws an error or is unavailable, fallback to synthetic volume."""
    def _raise():
        raise RuntimeError("DAO dataset unavailable")

    monkeypatch.setattr(bond_issuance_tab, "_load_issuance_volume", _raise)

    output = bond_issuance_tab.fetch_volume(None)
    assert output is not None

    graphs = _find_components_by_type(output, dcc.Graph)
    assert len(graphs) >= 1, "Expected dcc.Graph fallback when DAO is unavailable"
    fig = graphs[0].figure
    data = fig.data if isinstance(fig, go.Figure) else fig.get("data", [])
    assert len(data) >= 3, "Expected 3 sector traces (Sovereigns, Financials, Non-Financial Corporates)"
    trace_names = [getattr(t, "name", "") for t in data]
    assert "Sovereigns" in trace_names
    assert "Financials" in trace_names


def test_calculate_bond_price_callback():
    """Verify calculate_bond_price produces populated cards."""
    res = bond_issuance_tab.calculate_bond_price(
        1, 100.0, 3.5, 4.0, "semiannual", "2021-01-01", "2026-01-01", "2021-01-01"
    )
    assert isinstance(res, dbc.Row)
    cards = _find_components_by_type(res, dbc.Card)
    assert len(cards) == 4

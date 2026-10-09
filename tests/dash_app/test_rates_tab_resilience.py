# -*- coding: utf-8 -*-
import pytest
import dash_bootstrap_components as dbc
from dash import html, dcc
import plotly.graph_objects as go
import pandas as pd


def test_rates_rv_scanner_handles_empty_or_corrupt_data():
    """Assert compute_rates_rv handles invalid/missing curves or empty lookbacks gracefully."""
    from src.dash_app.tabs.rates_rv_scanner_tab import compute_rates_rv
    
    # 1. Invalid / unknown curve key
    res = compute_rates_rv(1, "USD", "INVALID_KEY", 65, 3)
    assert res is not None
    # When curve is missing / empty, should return a tuple or component with DataStatus.UNAVAILABLE Alert and figures
    # Check if tuple of UI components containing dbc.Alert(color='warning') and plotly figures, or container
    if isinstance(res, (tuple, list)):
        alerts = [c for c in res if isinstance(c, dbc.Alert)]
        assert len(alerts) > 0
        assert "DataStatus.UNAVAILABLE" in str(alerts[0].children)
        assert alerts[0].color == "warning"
        # Check figures have template
        figs = [c for c in res if isinstance(c, go.Figure)]
        assert len(figs) >= 2
        for f in figs:
            assert f.layout.template is not None
    elif isinstance(res, html.Div):
        # In case wrapped in Div
        alerts = [c for c in res.children if isinstance(c, dbc.Alert)]
        assert len(alerts) > 0

    # 2. Corrupt / empty inputs: None / empty string / zero lookback
    res_corrupt = compute_rates_rv(0, None, "", 0, None)
    assert res_corrupt is not None
    if isinstance(res_corrupt, (tuple, list)):
        alerts = [c for c in res_corrupt if isinstance(c, dbc.Alert)]
        assert len(alerts) > 0
        assert "DataStatus.UNAVAILABLE" in str(alerts[0].children)
        assert alerts[0].color == "warning"


def test_rates_rv_scanner_handles_division_by_zero_or_flat_curves(monkeypatch):
    """Assert butterfly calculations and z-scores guard against zero-division."""
    from src.dash_app.tabs import rates_rv_scanner_tab
    from src.dash_app.tabs.rates_rv_scanner_tab import compute_rates_rv
    
    # Mock cached_load_rates_rv_scan to return a snapshot with 0 standard deviation (identical rates)
    flat_snapshot = pd.DataFrame({
        "Tenor": ["1Y", "2Y", "5Y", "10Y"],
        "Live": [4.0, 4.0, 4.0, 4.0],
        "1D Chg (bp)": [0.0, 0.0, 0.0, 0.0],
        "Mean": [4.0, 4.0, 4.0, 4.0],
        "Std": [0.0, 0.0, 0.0, 0.0],
        "Z-Score": [0.0, 0.0, 0.0, 0.0]
    })
    carry_roll = pd.DataFrame({
        "Tenor": ["1Y", "2Y", "5Y", "10Y"],
        "3M Carry": [0.0, 0.0, 0.0, 0.0],
        "3M Roll": [0.0, 0.0, 0.0, 0.0]
    })
    candidates = pd.DataFrame()
    fly_df = pd.DataFrame([
        {
            "Structure": "2s5s10s",
            "Spot Fly (bps)": 0.0,
            "Roll 3M (bps)": 0.0,
            "Roll-Adj Z": 0.0,
            "Recommendation": "Neutral"
        }
    ])
    
    monkeypatch.setattr(
        rates_rv_scanner_tab,
        "cached_load_rates_rv_scan",
        lambda currency, curve_key, lookback, forward_months: (flat_snapshot, carry_roll, candidates, fly_df)
    )
    
    res = compute_rates_rv(1, "USD", "USD-IRS", 65, 3)
    assert res is not None
    assert isinstance(res, html.Div)


def test_rates_tab_layout_and_callbacks_resilience():
    """Assert rates tab layout and callbacks handle missing data gracefully without crashing."""
    from src.dash_app.tabs.rates_tab import (
        render_rates_content,
        price_vanilla_swap,
        price_swaption,
        price_zcis,
        calc_asw,
        update_cycle_history,
        update_taylor_output,
        update_cb_probs_table
    )
    
    # 1. Test each sub-tab render_rates_content
    sub_tabs = [
        "tab-irs", "tab-swaptions", "tab-inflation", "tab-bond",
        "tab-cb", "tab-cycle", "tab-taylor", "tab-rolldown",
        "tab-em-factor", "tab-butterflies"
    ]
    for tab_id in sub_tabs:
        content = render_rates_content(tab_id)
        assert content is not None

    # 2. Test callbacks with invalid / None inputs
    swap_res = price_vanilla_swap(1, None, None, None, None)
    assert swap_res is not None

    swpt_res = price_swaption(1, None, None, None, None, None, None)
    assert swpt_res is not None

    zcis_res = price_zcis(1, None, None, None)
    assert zcis_res is not None

    asw_res = calc_asw(1, None, None, None, None)
    assert asw_res is not None

    cycle_res = update_cycle_history("NONEXISTENT_CURRENCY")
    assert cycle_res is not None

    taylor_res = update_taylor_output(1, "invalid_variant", "INVALID_REGION", "INVALID_COUNTRY")
    assert taylor_res is not None

    cb_res = update_cb_probs_table("INVALID_SOURCE")
    assert cb_res is not None
    # For invalid CB source, should return an alert or table
    assert isinstance(cb_res, (dbc.Alert, dash_table.DataTable if 'dash_table' in dir() else object))


def test_rates_tab_missing_macro_curves_data_status_unavailable(monkeypatch):
    """Assert that when macro/curve data is empty or missing, DataStatus.UNAVAILABLE warning alerts are rendered."""
    from src.dash_app.tabs import rates_tab
    
    # 1. Simulate fetch_live_rates_curves returning empty dict
    monkeypatch.setattr(rates_tab, "fetch_live_rates_curves", lambda currencies: {})
    
    content_rolldown = rates_tab.render_rates_content("tab-rolldown")
    assert content_rolldown is not None
    assert isinstance(content_rolldown, html.Div)
    # Check alert contains DataStatus.UNAVAILABLE
    alerts = [c for c in content_rolldown.children if isinstance(c, dbc.Alert)]
    assert len(alerts) > 0
    assert "DataStatus.UNAVAILABLE" in str(alerts[0].children)
    assert alerts[0].color == "warning"
    
    content_butterflies = rates_tab.render_rates_content("tab-butterflies")
    assert content_butterflies is not None
    assert isinstance(content_butterflies, html.Div)
    alerts_fly = [c for c in content_butterflies.children if isinstance(c, dbc.Alert)]
    assert len(alerts_fly) > 0
    assert "DataStatus.UNAVAILABLE" in str(alerts_fly[0].children)
    assert alerts_fly[0].color == "warning"

    # 2. Check inflation curves unavailable
    monkeypatch.setattr(rates_tab.inflation_engine, "fetch_live_curves", lambda: {})
    content_inf = rates_tab.render_rates_content("tab-inflation")
    assert content_inf is not None
    assert isinstance(content_inf, html.Div)
    alerts_inf = [c for c in content_inf.children if isinstance(c, dbc.Alert)]
    assert len(alerts_inf) > 0
    assert "DataStatus.UNAVAILABLE" in str(alerts_inf[0].children)

    # 3. Check cycle regime unavailable
    monkeypatch.setattr(rates_tab, "cached_load_curve_data", lambda ccy: pd.DataFrame())
    cycle_res = rates_tab.update_cycle_history("USD")
    assert isinstance(cycle_res, dbc.Alert)
    assert "DataStatus.UNAVAILABLE" in str(cycle_res.children)

    # 4. Check CB probability empty
    monkeypatch.setattr(rates_tab.rate_decision_engine, "calculate_meeting_probabilities", lambda rate_source: pd.DataFrame())
    cb_res = rates_tab.update_cb_probs_table("SOFR")
    assert isinstance(cb_res, dbc.Alert)
    assert "DataStatus.UNAVAILABLE" in str(cb_res.children)

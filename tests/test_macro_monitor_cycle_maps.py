import pytest
import pandas as pd
from src.dashboard.engines.macro_monitor_engine import MacroMonitorEngine
import src.dash_app.tabs.macro_monitor_tab as mmt
from dash import html

@pytest.mark.real_bloomberg_wrapper
def test_macro_monitor_cycle_map_country_differentiation():
    us_data = MacroMonitorEngine.get_cycle_map_data(365, country_code="US")
    cn_data = MacroMonitorEngine.get_cycle_map_data(365, country_code="CN")
    ez_data = MacroMonitorEngine.get_cycle_map_data(365, country_code="EZ")

    us_summary = us_data["summary"]
    cn_summary = cn_data["summary"]
    ez_summary = ez_data["summary"]

    assert not us_summary.empty
    assert not cn_summary.empty
    assert not ez_summary.empty

    us_country = us_summary["Country"].iloc[0]
    cn_country = cn_summary["Country"].iloc[0]
    ez_country = ez_summary["Country"].iloc[0]

    assert us_country == "United States"
    assert cn_country == "China"
    assert ez_country == "Eurozone"

    # Verify scores and phases are distinct across countries
    us_scores = us_summary["Score"].tolist()
    cn_scores = cn_summary["Score"].tolist()
    ez_scores = ez_summary["Score"].tolist()

    assert us_scores != cn_scores
    assert us_scores != ez_scores

@pytest.mark.real_bloomberg_wrapper
def test_macro_monitor_tab_callback_render():
    res_us = mmt.render_macro_monitor_content("tab-cycle-map", cycle_country="US")
    assert isinstance(res_us, html.Div)

    res_cn = mmt.render_macro_monitor_content("tab-cycle-map", cycle_country="CN")
    assert isinstance(res_cn, html.Div)

from unittest.mock import MagicMock, patch

import pandas as pd
from dash import dash_table
import dash_bootstrap_components as dbc

from src.dash_app.tabs.fxvol_tab import compute_options_scanners


def _walk(component):
    if isinstance(component, (list, tuple)):
        for child in component:
            yield from _walk(child)
        return
    if component is None:
        return
    yield component
    children = getattr(component, "children", None)
    if children is not None:
        yield from _walk(children)


def test_options_scanner_nested_tabs_have_active_table_content():
    calls = pd.DataFrame({"CCY": ["EURUSD"], "1m_Price": [float("nan")], "%tile": [80.0]})
    puts = pd.DataFrame({"CCY": ["EURUSD"], "1m_Price": [0.98], "%tile": [20.0]})
    scanner = MagicMock()
    scanner.calculate_scanner_metrics.return_value = {
        "Vanilla": {"CALL": calls, "PUT": puts},
        "DNT": pd.DataFrame(),
    }

    with patch("src.dash_app.tabs.fxvol_tab.get_initial_data", return_value=([], [], True, "")), patch(
        "src.pricing.options_scanner.get_options_scanner", return_value=scanner
    ):
        rendered = compute_options_scanners(1, ["EURUSD"])

    tabs = [comp for comp in _walk(rendered) if isinstance(comp, dbc.Tabs)]
    tables = [comp for comp in _walk(rendered) if isinstance(comp, dash_table.DataTable)]

    assert tabs
    assert tabs[0].active_tab == "vanilla-call"
    assert len(tables) == 2
    assert tables[0].style_cell["backgroundColor"] == "#111"
    assert tables[0].style_header["backgroundColor"] == "#222"
    assert tables[0].data[0]["1m_Price"] == "N/A"

"""
test_macro_alert_tab.py — Tests for Dash Macro Alert Tab helper and callback logic.
"""
from unittest.mock import patch

import pandas as pd
from dash import dcc

from src.dash_app.tabs.macro_alert_tab import _get_macro_state, layout, update_macro_alert


def _find_components(root, cls):
    found = []
    stack = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, cls):
            found.append(node)
        children = getattr(node, "children", None)
        if isinstance(children, (list, tuple)):
            stack.extend(children)
        elif children is not None and not isinstance(children, (str, bytes)):
            stack.append(children)
    return found


def test_layout_renders_refresh_button_and_content_container():
    root = layout()
    root_str = str(root)
    assert "macro-alert-refresh" in root_str
    assert "macro-alert-content" in root_str


def test_get_macro_state_empty():
    with patch("src.dash_app.tabs.macro_alert_tab.MacroSurpriseMonitor") as MockMonitor:
        MockMonitor.return_value.get_composite.return_value = pd.DataFrame()
        assert _get_macro_state() is None


def test_update_macro_alert_fails_closed_when_empty():
    with patch("src.dash_app.tabs.macro_alert_tab.MacroSurpriseMonitor") as MockMonitor:
        MockMonitor.return_value.get_composite.return_value = pd.DataFrame()
        rendered = update_macro_alert(1)
        assert "DataStatus.UNAVAILABLE" in str(rendered)


def test_get_macro_state_and_radar_chart_with_data():
    df = pd.DataFrame(
        [
            {
                "component": "Composite Surprise Score",
                "avg_z_score": 1.2,
                "count": 7,
                "avg_z_change_1m": 0.4,
                "avg_z_change_3m": 0.6,
                "signal": "Positive",
                "as_of_date": "2026-12-07",
            },
            {
                "component": "Chinese Macro",
                "avg_z_score": 2.1,
                "count": 6,
                "avg_z_change_1m": 0.5,
                "avg_z_change_3m": 0.8,
                "signal": "Strong Positive",
                "as_of_date": "2026-12-07",
            },
            {
                "component": "Breakeven Inflation",
                "avg_z_score": 0.5,
                "count": 4,
                "avg_z_change_1m": 0.2,
                "avg_z_change_3m": 0.3,
                "signal": "Positive",
                "as_of_date": "2026-12-07",
            },
        ]
    )
    with patch("src.dash_app.tabs.macro_alert_tab.MacroSurpriseMonitor") as MockMonitor:
        MockMonitor.return_value.get_composite.return_value = df

        state = _get_macro_state()
        assert state is not None
        assert state["current_composite_z"] == 1.2
        assert state["prev_composite_z"] == 0.8
        assert state["current_regime"] == "Expansionary / Risk-On"
        assert state["dominant_pillar"] == "Chinese Macro"

        rendered = update_macro_alert(1)
        graphs = _find_components(rendered, dcc.Graph)
        radar = next(g for g in graphs if g.id == "macro-alert-radar-chart")
        trace = radar.figure.data[0]
        # Two pillars with closed polygon loop -> length 3
        assert len(trace.r) == 3
        assert len(trace.theta) == 3
        assert trace.r[0] == trace.r[2] == 2.1

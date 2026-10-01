"""
test_macro_alert_tab.py — Tests for Macro Alert Tab UI helper logic
"""
from unittest.mock import patch
import pandas as pd
import pytest

from src.dash_app.tabs.macro_alert_tab import _get_macro_state, render_radar_chart


def test_render_radar_chart():
    pillar_data = {"Pillar A": 1.0, "Pillar B": -1.5}
    fig = render_radar_chart(pillar_data)
    assert fig is not None
    # We closed the loop, so length should be 3
    assert len(fig.data[0].r) == 3
    assert len(fig.data[0].theta) == 3
    assert fig.data[0].r[0] == 1.0
    assert fig.data[0].r[2] == 1.0


def test_get_macro_state_empty():
    import streamlit as st
    st.session_state.clear()
    with patch("src.dash_app.tabs.macro_alert_tab.MacroSurpriseMonitor") as MockMonitor:
        instance = MockMonitor.return_value
        instance.get_composite.return_value = pd.DataFrame()

        state = _get_macro_state()
        assert state is None


def test_get_macro_state_with_data():
    import streamlit as st
    st.session_state.clear()
    with patch("src.dash_app.tabs.macro_alert_tab.MacroSurpriseMonitor") as MockMonitor:
        instance = MockMonitor.return_value
        df = pd.DataFrame([
            {
                "component": "Composite Surprise Score",
                "avg_z_score": 1.2,
                "count": 7,
                "avg_monthly_change": 0.4,
                "signal": "Positive",
                "coherence": 0.86,
            },
            {
                "component": "Chinese Macro",
                "avg_z_score": 2.1,
                "count": 6,
                "avg_monthly_change": 0.5,
                "signal": "Strong Positive",
            },
            {
                "component": "Breakeven Inflation",
                "avg_z_score": 0.5,
                "count": 4,
                "avg_monthly_change": 0.2,
                "signal": "Positive",
            },
        ])
        instance.get_composite.return_value = df

        state = _get_macro_state()
        assert state is not None
        assert state["current_composite_z"] == 1.2
        assert state["prev_composite_z"] == 0.8
        assert state["current_regime"] == "Expansionary / Risk-On"
        assert state["dominant_pillar"] == "Chinese Macro"

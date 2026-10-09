import pytest
import pandas as pd
import numpy as np
import dash_bootstrap_components as dbc
from dash import html, dcc, dash_table
import plotly.graph_objects as go
from unittest.mock import MagicMock, patch

from src.dash_app.tabs.pikachu_pretrade_tabs import (
    layout,
    fetch_pos_heatmap,
    fetch_pos_ts,
    fetch_pos_gamma,
    fetch_ep_summary,
    fetch_ep_fan,
    fetch_ep_rel,
    execute_staged_trade,
    _render_positioning_heatmap_content,
)


def test_pretrade_layout_renders_without_error():
    res = layout()
    assert res is not None
    assert isinstance(res, dbc.Container)


def test_pos_heatmap_renders_safe_alert_when_empty_or_dao_error():
    # When positioning engine raises or returns empty DataFrame,
    # it must NOT fallback to hardcoded mock/benchmark data (Zero Mock policy),
    # but return a safe dbc.Alert or handle gracefully with DataStatus.UNAVAILABLE.
    with patch("src.dash_app.tabs.pikachu_pretrade_tabs.get_positioning_engine") as mock_engine:
        # 1. Test DAO error / Exception
        mock_inst = MagicMock()
        mock_inst.get_positioning_heatmap.side_effect = Exception("DAO connection timed out")
        mock_engine.return_value = mock_inst

        result = fetch_pos_heatmap(1, ["EUR", "JPY"])
        assert isinstance(result, dbc.Alert)
        assert "DAO connection timed out" in str(result.children) or "DataStatus.UNAVAILABLE" in str(result.children)

        # 2. Test Empty DataFrame from DAO
        mock_inst.get_positioning_heatmap.side_effect = None
        mock_inst.get_positioning_heatmap.return_value = pd.DataFrame()

        result_empty = fetch_pos_heatmap(1, ["EUR", "JPY"])
        assert isinstance(result_empty, dbc.Alert)
        assert "DataStatus.UNAVAILABLE" in str(result_empty.children) or "No usable" in str(result_empty.children) or "unavailable" in str(result_empty.children).lower()


def test_pos_heatmap_renders_safe_with_nan_division_in_percentage():
    # Test defensive numerics: zero-division / inf / NaN in percentage positioning changes or calculations
    df = pd.DataFrame({
        "Currency": ["EUR", "JPY", "GBP"],
        "Net Contracts": [1000, 0, -500],
        "Net % OI": [float("inf"), float("-inf"), np.nan],
        "Z-Score (1Y)": [0.5, np.nan, -1.2],
        "Z-Score (3Y)": [np.nan, 0.0, 2.5],
        "WoW Change": [0.0, np.nan, 100.0],
        "WoW Change %": [float("inf"), np.nan, -50.0],
    })

    rendered = _render_positioning_heatmap_content(currencies=["EUR", "JPY", "GBP"], df=df)
    assert isinstance(rendered, html.Div)
    # Ensure graphs and tables render without unhandled exceptions or crashing
    assert len(rendered.children) >= 1
    # Check that DataTable data has sanitized numeric values (no raw inf or unhandled NaNs crashing serialization)
    table = rendered.children[0]
    assert isinstance(table, dash_table.DataTable)
    for row in table.data:
        for val in row.values():
            assert val != float("inf")
            assert val != float("-inf")


def test_pos_timeseries_handles_empty_or_dao_error():
    with patch("src.dash_app.tabs.pikachu_pretrade_tabs.get_positioning_engine") as mock_engine:
        mock_inst = MagicMock()
        mock_inst.get_positioning_timeseries.side_effect = Exception("DB error")
        mock_engine.return_value = mock_inst

        res = fetch_pos_ts(1, "EUR", 365)
        assert isinstance(res, dbc.Alert)
        assert res.color in ("danger", "warning")

        # Empty data
        mock_inst.get_positioning_timeseries.side_effect = None
        mock_inst.get_positioning_timeseries.return_value = pd.DataFrame()
        res_empty = fetch_pos_ts(1, "EUR", 365)
        assert isinstance(res_empty, dbc.Alert)


def test_pos_gamma_handles_empty_or_dao_error():
    with patch("src.dash_app.tabs.pikachu_pretrade_tabs.get_positioning_engine") as mock_engine:
        mock_inst = MagicMock()
        mock_inst.get_gamma_dataframe.side_effect = Exception("DAO Gamma Feed failure")
        mock_engine.return_value = mock_inst

        res = fetch_pos_gamma(1, ["EUR", "JPY"])
        assert isinstance(res, dbc.Alert)

        # Empty data
        mock_inst.get_gamma_dataframe.side_effect = None
        mock_inst.get_gamma_dataframe.return_value = pd.DataFrame()
        res_empty = fetch_pos_gamma(1, ["EUR", "JPY"])
        assert isinstance(res_empty, dbc.Alert)


def test_event_playbook_callbacks_handle_dao_error():
    with patch("src.dash_app.tabs.pikachu_pretrade_tabs.get_event_playbook") as mock_playbook:
        mock_inst = MagicMock()
        mock_inst.get_playbook_summary.side_effect = Exception("Playbook DAO error")
        mock_inst.get_reaction_chart_data.side_effect = Exception("Fan chart DAO error")
        mock_inst.get_releases.side_effect = Exception("Releases DAO error")
        mock_playbook.return_value = mock_inst

        res_sum = fetch_ep_summary(1, "FOMC", ["EURUSD"], 5)
        assert isinstance(res_sum, dbc.Alert)

        res_fan = fetch_ep_fan(1, "FOMC", "EURUSD", 3)
        assert isinstance(res_fan, dbc.Alert)

        res_rel = fetch_ep_rel(1, "FOMC", 3)
        assert isinstance(res_rel, dbc.Alert)


def test_execute_staged_trade_handles_dao_error():
    with patch("src.analytics.engines.portfolio_engine.PortfolioEngine.add_trade") as mock_add:
        mock_add.side_effect = Exception("Blotter insert locked")
        res = execute_staged_trade(1, "SPX", "BUY", 10, 5000.0, "Equity", "Test order")
        assert isinstance(res, dbc.Alert)
        assert res.color == "danger"

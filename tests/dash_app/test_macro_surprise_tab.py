from __future__ import annotations

from unittest.mock import MagicMock
import pandas as pd
import pytest
from dash import html
import dash_bootstrap_components as dbc
import plotly.graph_objects as go

from src.dash_app.tabs import macro_surprise_tab
from src.data.access.types import DataResult, DataStatus, DataWarning


def test_dao_macro_taylor_inputs_namespace():
    from src.data import dao
    assert hasattr(dao, "macro"), "dao must have 'macro' attribute"
    assert hasattr(dao.macro, "taylor"), "dao.macro must have 'taylor' attribute"
    assert hasattr(dao.macro.taylor, "inputs"), "dao.macro.taylor must have 'inputs' attribute"
    assert hasattr(dao.macro.taylor.inputs, "latest_all"), "dao.macro.taylor.inputs must have 'latest_all' method"

    res = dao.macro.taylor.inputs.latest_all()
    assert isinstance(res, DataResult)


def test_update_macro_surprise_unavailable_data(monkeypatch):
    # Mock fetch_macro_surprise_inputs returning UNAVAILABLE
    def mock_fetch_unavailable():
        return DataResult(
            data=None,
            status=DataStatus.UNAVAILABLE,
            warnings=(
                DataWarning(
                    code="DATA_UNAVAILABLE",
                    message="Macro data temporarily unavailable in database",
                    severity="critical",
                ),
            ),
        )

    monkeypatch.setattr(macro_surprise_tab, "fetch_macro_surprise_inputs", mock_fetch_unavailable)

    status_msg, gauge_div, table_div, fig, details_table = macro_surprise_tab.update_macro_surprise(1)

    assert isinstance(fig, go.Figure)
    # Check that chart has the unavailable warning
    layout_dict = fig.to_dict()["layout"]
    assert "annotations" in layout_dict
    assert any("unavailable" in ann.get("text", "").lower() for ann in layout_dict["annotations"])

    # Check warning status message or alert is present
    assert status_msg is not None


def test_update_macro_surprise_empty_data(monkeypatch):
    # Mock fetch_macro_surprise_inputs returning empty DataFrame
    def mock_fetch_empty():
        return DataResult(
            data=pd.DataFrame(),
            status=DataStatus.VALID,
        )

    monkeypatch.setattr(macro_surprise_tab, "fetch_macro_surprise_inputs", mock_fetch_empty)

    status_msg, gauge_div, table_div, fig, details_table = macro_surprise_tab.update_macro_surprise(1)

    assert isinstance(fig, go.Figure)
    layout_dict = fig.to_dict()["layout"]
    assert "annotations" in layout_dict
    assert any("unavailable" in ann.get("text", "").lower() for ann in layout_dict["annotations"])


def test_update_macro_surprise_valid_data():
    status_msg, gauge_div, table_div, fig, details_table = macro_surprise_tab.update_macro_surprise(1)

    assert isinstance(fig, go.Figure)
    assert status_msg is not None

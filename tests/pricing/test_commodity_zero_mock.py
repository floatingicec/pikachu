import pytest
import pandas as pd
from unittest.mock import patch

from src.dash_app.tabs.commodity_tab import update_curves


def test_commodity_curve_zero_mock_enforcement():
    """Verify that when futures curve data is missing or DAO raises,
    update_curves returns a zero-mock alert/banner and never generates
    hardcoded synthetic baseline prices (e.g. 75.50 for WTI).
    """
    with patch("src.dash_app.tabs.commodity_tab.cached_get_futures_curve") as mock_curve:
        mock_curve.side_effect = RuntimeError("DAO market data unavailable")
        
        metrics, table, fig = update_curves("WTI")
        
        # Check that no synthetic 75.50 or fake curve exists
        fig_dict = fig.to_dict() if hasattr(fig, "to_dict") else {}
        data_traces = fig_dict.get("data", [])
        if data_traces:
            y_values = data_traces[0].get("y", [])
            assert 75.50 not in y_values, "Forbidden mock price 75.50 found in curve data!"
        
        # Verify alert banner in metrics or table
        metrics_str = str(metrics.to_plotly_json() if hasattr(metrics, "to_plotly_json") else metrics)
        assert (
            "Term Structure Unavailable" in metrics_str
            or "UNAVAILABLE" in metrics_str
            or "unavailable" in metrics_str.lower()
        ), "Expected unavailable alert banner when data is absent."


def test_commodity_curve_valid_data():
    """Verify that when real data is available, update_curves renders correctly."""
    mock_df = pd.DataFrame({
        "Contract": ["CL1 Comdty", "CL2 Comdty", "CL3 Comdty"],
        "Price": [72.50, 71.80, 71.20],
        "Month_Offset": [0, 1, 2],
    })
    mock_df.attrs["asof_date"] = "2026-10-14"
    
    with patch("src.dash_app.tabs.commodity_tab.cached_get_futures_curve", return_value=mock_df):
        metrics, table, fig = update_curves("WTI")
        assert metrics is not None
        assert table is not None
        assert fig is not None
        fig_dict = fig.to_dict()
        assert len(fig_dict.get("data", [])) > 0

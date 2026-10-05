import pytest
from src.dash_app.tabs.bond_issuance_tab import fetch_calendar


def test_bond_issuance_concession_forecaster():
    result = fetch_calendar(cal_clicks=1)
    assert result is not None
    result_str = str(result)
    
    # Assert Concession Forecaster presence and metrics
    assert "Upcoming Sovereign Auction Concession & DV01 Overhang Forecaster" in result_str
    assert "Estimated DV01 Overhang" in result_str
    assert "Upcoming Bond Issuance Calendar" in result_str

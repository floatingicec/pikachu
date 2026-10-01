import pytest
import pandas as pd
from unittest.mock import MagicMock, patch, ANY
from src.dash_app.tabs.equity_tab import render_china_edb_tab

# Mock the dao and streamlit
@pytest.fixture
def mock_dao():
    with patch('src.dash_app.tabs.equity_tab.dao') as mocked_dao:
        mocked_dao.market.history = MagicMock()
        yield mocked_dao

@pytest.fixture
def mock_st():
    with patch('src.dash_app.tabs.equity_tab.st') as mocked_st:
        # Mock streamlit widgets
        mocked_st.radio.return_value = "Stock Connect Flows"
        mocked_st.columns.return_value = (MagicMock(), MagicMock())
        yield mocked_st

def test_render_china_edb_tab_fetches_from_dao(mock_dao, mock_st):
    # Setup mock data for dao
    mock_history = MagicMock()
    mock_history.require_usable.return_value = pd.DataFrame({'SHSZ300 Index': [1.0]})
    mock_dao.market.history.return_value = mock_history
    
    # Run the function (we expect it to call dao.market.history)
    render_china_edb_tab()
    
    # Verify dao call
    mock_dao.market.history.assert_any_call(symbols=("SHSZ300 Index",), start=ANY, end=ANY)

def test_render_china_edb_tab_handles_empty_data(mock_dao, mock_st):
    # Setup empty mock data
    mock_history = MagicMock()
    mock_history.require_usable.return_value = pd.DataFrame()
    mock_dao.market.history.return_value = mock_history
    
    # Run the function
    render_china_edb_tab()
    
    # Verify streamlit error is called
    mock_st.error.assert_called()


def test_load_equity_definitions_handles_data_result():
    from src.dash_app.tabs.equity_tab import load_equity_definitions
    from src.data.access.types import DataResult, DataStatus
    from src.data import dao
    fake_res = DataResult(data={"waterfall": ["SPY", "AAPL"], "treemap": ["MSFT"]}, status=DataStatus.VALID)
    with patch.object(type(dao.datasets), "load", return_value=fake_res):
        defs = load_equity_definitions()
        assert isinstance(defs, dict)
        assert "waterfall" in defs
        assert "SPY" in defs["waterfall"]


import pytest
from unittest.mock import MagicMock, patch
from src.dash_app.tabs.vision_quant_tab import VisionQuantEngine

@pytest.fixture
def mock_dao():
    with patch('src.data.dao.registry') as mock_reg, \
         patch('src.data.dao.market') as mock_market:
        yield mock_reg, mock_market

def test_asset_universe_registry_lookup_failure(mock_dao):
    mock_reg, _ = mock_dao
    mock_reg.resolve_ticker.side_effect = ValueError("Ticker not found")
    engine = VisionQuantEngine()
    with pytest.raises(ValueError, match="Ticker not found"):
        engine.get_assets_universe(["UNKNOWN_TICKER"])

def test_dynamic_lookback_parameterization(mock_dao):
    _, mock_market = mock_dao
    engine = VisionQuantEngine()
    engine.compute_price_history("SPX Index")
    args, kwargs = mock_market.history.call_args
    lookback_param = kwargs.get('lookback', None) 
    assert lookback_param != 730, f"Found hardcoded lookback: {lookback_param}"

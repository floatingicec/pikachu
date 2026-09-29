import pytest
import pandas as pd
from unittest.mock import MagicMock, patch
from src.dashboard.engines.cfets_engine import CFETSEngine
from src.data import dao
from src.data.access.types import DataStatus

def test_fetch_raw_prices_raises_when_dao_is_empty():
    """Asserts that CFETSEngine raises when DAO returns no usable data."""
    # We create a mock that returns a result with data=pd.DataFrame() (empty)
    mock_result = MagicMock()
    mock_result.data = pd.DataFrame()
    
    with patch.object(type(dao.market), 'history', return_value=mock_result), \
         patch('pathlib.Path.exists', return_value=False):
        CFETSEngine._cached_raw = None
        
        # As per instructions, we expect unavailability handling.
        # If the engine is supposed to raise, this is it.
        with pytest.raises(RuntimeError):
            CFETSEngine.fetch_raw_prices()


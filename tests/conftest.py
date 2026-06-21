import pytest
import pandas as pd
import numpy as np
from unittest.mock import patch, MagicMock

@pytest.fixture(autouse=True)
def mock_bloomberg_api():
    """
    Autouse fixture to mock Bloomberg API calls globally.
    Ensures that running tests without a physical Bloomberg Terminal will not hang or fail.
    """
    with patch("src.core.api_bloomberg.bdh") as mock_bdh, \
         patch("src.core.api_bloomberg.bdp") as mock_bdp:
        
        # Setup mock return values for Historical Data (bdh)
        def bdh_side_effect(tickers, flds, start_date, end_date, *args, **kwargs):
            dates = pd.date_range(start=start_date, end=end_date, freq='B')
            field_list = flds if isinstance(flds, list) else [flds]
            data = {fld: np.random.randn(len(dates)) * 2 + 100 for fld in field_list}
            df = pd.DataFrame(data, index=dates)
            df.index.name = 'datetime'
            return df
        
        mock_bdh.side_effect = bdh_side_effect
        
        # Setup mock return values for Reference Data (bdp)
        mock_bdp.return_value = pd.DataFrame({"PX_LAST": [100.0]})
        
        yield {"bdh": mock_bdh, "bdp": mock_bdp}

@pytest.fixture
def mock_db_engine():
    """Provides a mocked database engine for tests."""
    engine = MagicMock()
    return engine
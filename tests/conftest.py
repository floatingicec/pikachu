import sys
from unittest.mock import MagicMock
for _mod in ("blpapi", "pdblp", "blp", "bql"):
    if _mod not in sys.modules:
        sys.modules[_mod] = MagicMock()

import pytest
import pandas as pd
import numpy as np
from unittest.mock import patch, MagicMock

import sqlalchemy
orig_create_engine = sqlalchemy.create_engine
def fake_create_engine(url, *args, **kwargs):
    if 'sqlite' in str(url):
        return orig_create_engine(url, *args, **kwargs)
    mock_eng = MagicMock()
    # If anything calls connect or begin, it raises
    mock_eng.connect.side_effect = Exception("DB Connection Mocked for tests")
    mock_eng.begin.side_effect = Exception("DB Connection Mocked for tests")
    return mock_eng

sqlalchemy.create_engine = fake_create_engine


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_bloomberg_wrapper: exercise api_bloomberg wrapper code with test fakes instead of the global Bloomberg API mock",
    )



@pytest.fixture(autouse=True)
def mock_bloomberg_api(request):
    """
    Autouse fixture to mock Bloomberg API calls globally.
    Ensures that running tests without a physical Bloomberg Terminal will not hang or fail.
    """
    if request.node.get_closest_marker("real_bloomberg_wrapper"):
        yield {}
        return

    try:
        import src.core.api_bloomberg
    except ImportError:
        yield {}
        return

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

@pytest.fixture(autouse=True)
def mock_sql_engines(monkeypatch):
    '''
    Globally mock database connections to prevent tests from hanging on unreachable network IPs.
    Returns empty DataFrames or raises exceptions to trigger graceful degradation paths.
    '''
    import sqlalchemy
    import pandas as pd
    
    # Store original create_engine to allow sqlite memory db
    orig_create_engine = sqlalchemy.create_engine
    
    def fake_create_engine(url, *args, **kwargs):
        if 'sqlite' in str(url):
            return orig_create_engine(url, *args, **kwargs)
        
        # For remote DBs, return a MagicMock that raises an exception when connect is called
        mock_eng = MagicMock()
        mock_eng.connect.side_effect = Exception("DB Connection Mocked for tests")
        return mock_eng

    monkeypatch.setattr(sqlalchemy, "create_engine", fake_create_engine)
    
    try:
        from src.core import db_pool
        monkeypatch.setattr(db_pool, "get_pooled_engine", lambda *args, **kwargs: fake_create_engine("mysql://mock"))
    except ImportError:
        pass
        
    def fake_read_sql(*args, **kwargs):
        raise Exception("Mock read_sql")
        
    # We patch pd.read_sql to raise an error so functions using it gracefully fallback
    monkeypatch.setattr(pd, "read_sql", fake_read_sql)
    monkeypatch.setattr(pd, "read_sql_query", fake_read_sql)

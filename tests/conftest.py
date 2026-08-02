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

    # Patch new provider layer
    p1 = None
    p2 = None
    try:
        from src.data.access.providers.bloomberg import BloombergProvider
        from src.data.access.providers.wind import WindProvider
        from src.data.access.providers.base import ProviderBatch
        import uuid
        from datetime import datetime, timezone

        def fake_bbg_fetch(self, request):
            dates = pd.date_range(start=request.start, end=request.end, freq='B')
            if len(request.fields) == 1:
                data = {}
                for symbol in request.symbols:
                    data[symbol] = np.random.randn(len(dates)) * 2 + 100.0
                df = pd.DataFrame(data, index=dates)
            else:
                columns = pd.MultiIndex.from_product([request.symbols, request.fields])
                data = {}
                for col in columns:
                    data[col] = np.random.randn(len(dates)) * 2 + 100.0
                df = pd.DataFrame(data, index=dates)
            return ProviderBatch(
                request_id=uuid.uuid4().hex,
                provider="bloomberg",
                request=request,
                frame=df,
                received_at=datetime.now(timezone.utc),
                provider_timestamp=None,
                symbol_map={symbol: symbol for symbol in request.symbols},
                raw_metadata={},
            )

        def fake_wind_fetch(self, request):
            dates = pd.date_range(start=request.start, end=request.end, freq='B')
            if len(request.fields) == 1:
                data = {}
                for symbol in request.symbols:
                    data[symbol] = np.random.randn(len(dates)) * 2 + 100.0
                df = pd.DataFrame(data, index=dates)
            else:
                columns = pd.MultiIndex.from_product([request.symbols, request.fields])
                data = {}
                for col in columns:
                    data[col] = np.random.randn(len(dates)) * 2 + 100.0
                df = pd.DataFrame(data, index=dates)
            return ProviderBatch(
                request_id=uuid.uuid4().hex,
                provider="wind",
                request=request,
                frame=df,
                received_at=datetime.now(timezone.utc),
                provider_timestamp=None,
                symbol_map={symbol: symbol for symbol in request.symbols},
                raw_metadata={},
            )

        p1 = patch.object(BloombergProvider, "fetch_history", fake_bbg_fetch)
        p2 = patch.object(WindProvider, "fetch_history", fake_wind_fetch)
        p1.start()
        p2.start()
    except ImportError:
        pass

    # Legacy patches for backward compatibility
    mock_bdh = MagicMock()
    mock_bdp = MagicMock()
    try:
        import src.core.api_bloomberg
        mock_bdh = patch("src.core.api_bloomberg.bdh").start()
        mock_bdp = patch("src.core.api_bloomberg.bdp").start()
    except ImportError:
        pass

    yield {"bdh": mock_bdh, "bdp": mock_bdp}

    if p1 is not None:
        p1.stop()
    if p2 is not None:
        p2.stop()
    try:
        import src.core.api_bloomberg
        patch.stopall()
    except ImportError:
        pass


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

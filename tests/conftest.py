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
    if 'sqlite' in str(url) or 'mariadb' in str(url) or '192.168.8.113' in str(url):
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
    if request.node.get_closest_marker("real_bloomberg_wrapper") or "test_providers" in request.node.nodeid or "providers" in request.node.nodeid:
        yield {}
        return

    # Patch new provider layer
    p1 = None
    p2 = None
    try:
        from src.data.access.providers.bloomberg import BloombergProvider
        from src.data.access.providers.public_market import PublicMarketProvider
        from src.data.access.providers.wind import WindProvider
        from src.data.access.providers.base import ProviderBatch, ProviderHealth
        import uuid
        from datetime import datetime, timezone

        def fake_bbg_fetch(self, request):
            dates = pd.date_range(start=request.start, end=request.end, freq='B')
            rows = []
            for d in dates:
                d_str = d.strftime('%Y-%m-%d')
                for sym in request.symbols:
                    val = 100.0 + float(np.random.randn() * 0.5)
                    row = {
                        'trade_date': d_str,
                        'symbol': str(sym),
                        'open_price': val,
                        'high_price': val + 1.0,
                        'low_price': val - 1.0,
                        'close_price': val,
                        'volume': 10000.0,
                        'value': val,
                    }
                    rows.append(row)
            df = pd.DataFrame(rows)
            return ProviderBatch(
                request_id=uuid.uuid4().hex,
                provider="bloomberg",
                request=request,
                frame=df,
                received_at=datetime.now(timezone.utc),
                provider_timestamp=datetime.now(timezone.utc),
                symbol_map={str(sym): str(sym) for sym in request.symbols},
                raw_metadata={},
            )

        def fake_wind_fetch(self, request):
            dates = pd.date_range(start=request.start, end=request.end, freq='B')
            rows = []
            for d in dates:
                d_str = d.strftime('%Y-%m-%d')
                for sym in request.symbols:
                    val = 100.0 + float(np.random.randn() * 0.5)
                    row = {
                        'trade_date': d_str,
                        'symbol': str(sym),
                        'open_price': val,
                        'high_price': val + 1.0,
                        'low_price': val - 1.0,
                        'close_price': val,
                        'volume': 10000.0,
                        'value': val,
                    }
                    rows.append(row)
            df = pd.DataFrame(rows)
            return ProviderBatch(
                request_id=uuid.uuid4().hex,
                provider="wind",
                request=request,
                frame=df,
                received_at=datetime.now(timezone.utc),
                provider_timestamp=datetime.now(timezone.utc),
                symbol_map={str(sym): str(sym) for sym in request.symbols},
                raw_metadata={},
            )

        from src.data.access.storage.mariadb import (
            MariaDBMarketStore,
            _prepare_frame,
            _PRICE_COLUMNS,
            _version_from_batch,
        )
        _orig_publish_version = MariaDBMarketStore.publish_version

        def _safe_test_publish_version(self, batch):
            dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
            if dialect == "sqlite":
                return _orig_publish_version(self, batch)
            # Do not persist synthetic test fixture prices into live MariaDB
            frame = _prepare_frame(batch.frame, _PRICE_COLUMNS)
            out_frame = frame.reindex(columns=_PRICE_COLUMNS).copy()
            for requested_field in batch.request.fields:
                if requested_field not in out_frame.columns and requested_field in ("value", "price", "net_position") and "close_price" in out_frame.columns:
                    out_frame[requested_field] = out_frame["close_price"]
            return _version_from_batch(batch, out_frame)

        def _offline_health(provider_name: str):
            def _fn(self):
                return ProviderHealth(
                    provider=provider_name,
                    available=False,
                    checked_at=datetime.now(timezone.utc),
                    message=f"Mocked offline in pytest ({provider_name})",
                )
            return _fn

        p1 = patch.object(BloombergProvider, "fetch_history", fake_bbg_fetch)
        p2 = patch.object(WindProvider, "fetch_history", fake_wind_fetch)
        p3 = patch.object(MariaDBMarketStore, "publish_version", _safe_test_publish_version)
        p4 = patch.object(BloombergProvider, "health", _offline_health("bloomberg"))
        p5 = patch.object(WindProvider, "health", _offline_health("wind"))
        p6 = patch.object(PublicMarketProvider, "health", _offline_health("public_market"))
        for _p in (p1, p2, p3, p4, p5, p6):
            _p.start()
    except ImportError:
        pass

    # Legacy patches for backward compatibility
    mock_bdh = MagicMock()
    mock_bdp = MagicMock()
    try:
        import src.core.api_bloomberg
        if hasattr(src.core.api_bloomberg, "bdh"):
            mock_bdh = patch("src.core.api_bloomberg.bdh").start()
        if hasattr(src.core.api_bloomberg, "bdp"):
            mock_bdp = patch("src.core.api_bloomberg.bdp").start()
    except Exception:
        pass

    yield {"bdh": mock_bdh, "bdp": mock_bdp}

    for _p_name in ("p1", "p2", "p3", "p4", "p5", "p6"):
        _p_obj = locals().get(_p_name)
        if _p_obj is not None:
            _p_obj.stop()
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
        if 'sqlite' in str(url) or 'mariadb' in str(url) or '192.168.8.113' in str(url):
            return orig_create_engine(url, *args, **kwargs)
        
        # For remote DBs, return a MagicMock that raises an exception when connect is called
        mock_eng = MagicMock()
        mock_eng.connect.side_effect = Exception("DB Connection Mocked for tests")
        return mock_eng

    monkeypatch.setattr(sqlalchemy, "create_engine", fake_create_engine)

    import sqlalchemy.inspection
    class MockInspector:
        def get_table_names(self):
            return ['fx_signal_log', 'fx_active_trades', 'curve_snapshots']
        def get_columns(self, table):
            return [{'name': 'is_optimal'}, {'name': 'forward_pips_pnl'}, {'name': 'id'}, {'name': 'symbol'}]
    try:
        sqlalchemy.inspection._inspects(MagicMock)(lambda target: MockInspector())
    except (AssertionError, KeyError):
        pass
    
    try:
        from src.core import db_pool
        monkeypatch.setattr(db_pool, "get_pooled_engine", lambda *args, **kwargs: fake_create_engine("mysql://mock"))
    except ImportError:
        pass
        
    orig_read_sql = pd.read_sql
    orig_read_sql_query = pd.read_sql_query

    def fake_read_sql(sql, con, *args, **kwargs):
        con_str = str(con).lower()
        if 'sqlite' in con_str or hasattr(con, 'cursor'):
            try:
                import warnings
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", category=UserWarning, message=".*pandas only supports SQLAlchemy connectable.*")
                    return orig_read_sql(sql, con, *args, **kwargs)
            except Exception:
                pass
        raise Exception("Mock read_sql")

    def fake_read_sql_query(sql, con, *args, **kwargs):
        con_str = str(con).lower()
        if 'sqlite' in con_str or hasattr(con, 'cursor'):
            try:
                import warnings
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", category=UserWarning, message=".*pandas only supports SQLAlchemy connectable.*")
                    return orig_read_sql_query(sql, con, *args, **kwargs)
            except Exception:
                pass
        raise Exception("Mock read_sql")

    monkeypatch.setattr(pd, "read_sql", fake_read_sql)
    monkeypatch.setattr(pd, "read_sql_query", fake_read_sql_query)





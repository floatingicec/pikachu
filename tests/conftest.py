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


_LIVE_DB_TEST_MODULES = frozenset({
    "test_p0_uat_remediation.py",
    "test_p1a_quant_pricing_remediation.py",
    "test_p1b_carry_flows_backtest_remediation.py",
    "test_p1c1_signals_demark_cross_asset_macro_alert.py",
    "test_p1c2a_macro_monitor_and_commodity.py",
    "test_p1c2b_fxvol_and_equity.py",
    "test_p2a_home_cfets_matrix_funnel_mc.py",
    "test_p2b_fxvol_bfix_signals_curves_liq.py",
    "test_p2c_pretrade_cta_seasonality_scanner_macro.py",
    "test_p2d1_xva_scenario_modelling_quantamental_vision_da.py",
    "test_p2d2_ingestion_logs_tagents_kronos_var_recreate.py",
    "test_ai_research_suite_uat_remediation.py",
    "test_nfp_nowcast_uat_remediation.py",
    "test_factor_basket_lab.py",
    "test_macro_lead_lag_signal_factory.py",
    "test_cta_multi_dealer_reversals.py",
    "test_cta_ubs_spec.py",
    "test_fx_options_scanner_viz.py",
    "test_vol_surface_3d.py",
    "test_bfix_parity_dao_defaults.py",
    "test_macro_policy_autoload.py",
    "test_cycle_map_orthogonal.py",
    "test_fx_microstructure.py",
    "test_cb_policy_monitor.py",
    "test_all_routes.py",
    "test_route_cold_load.py",
    "test_macro_p0_remediation.py",
    "test_lead_lag_adapters_and_ui.py",
    "test_lead_lag_engine.py",
    "test_phase0_containment.py",
    "test_phase2_workflow_and_signals.py",
    "test_fx_points_bfix_window.py",
    "test_korea_flows_pit.py",
})


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_bloomberg_wrapper: exercise api_bloomberg wrapper code with test fakes instead of the global Bloomberg API mock",
    )


def pytest_collection_modifyitems(config, items):
    """Auto-classify live-DB integration and Playwright E2E suites so fast offline TDD runs in seconds."""
    live_mark = pytest.mark.live_db
    e2e_mark = pytest.mark.e2e
    unit_mark = pytest.mark.unit
    for item in items:
        fname = item.path.name if hasattr(item, "path") else ""
        if fname == "test_tab_latency.py":
            item.add_marker(e2e_mark)
        elif fname in _LIVE_DB_TEST_MODULES or "live" in item.name.lower():
            item.add_marker(live_mark)
        else:
            item.add_marker(unit_mark)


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


@pytest.fixture(autouse=True)
def sandbox_live_issue_store(monkeypatch):
    """Redirect non-SQLite SQLIssueStore writes to an in-memory store so pytest never pollutes MariaDB alerts."""
    try:
        from src.data.access.quality.alerts import InMemoryIssueStore
        from src.data.access.quality.sql_alerts import SQLIssueStore
    except ImportError:
        return

    sandbox = InMemoryIssueStore()
    orig_upsert = SQLIssueStore.upsert
    orig_mut_fp = SQLIssueStore.mutate_by_fingerprint
    orig_mut_id = SQLIssueStore.mutate_by_issue_id
    orig_res_sym = SQLIssueStore.resolve_symbols
    orig_res_stale = SQLIssueStore.resolve_stale_issues

    def _is_sqlite(store) -> bool:
        return getattr(getattr(store._engine, "dialect", None), "name", "") == "sqlite"

    def _upsert(self, issue):
        return orig_upsert(self, issue) if _is_sqlite(self) else sandbox.upsert(issue)

    def _mut_fp(self, fingerprint, mutation):
        return orig_mut_fp(self, fingerprint, mutation) if _is_sqlite(self) else sandbox.mutate_by_fingerprint(fingerprint, mutation)

    def _mut_id(self, issue_id, mutation):
        return orig_mut_id(self, issue_id, mutation) if _is_sqlite(self) else sandbox.mutate_by_issue_id(issue_id, mutation)

    def _res_sym(self, dataset_id, symbols, *, codes=None, resolved_at):
        if _is_sqlite(self):
            return orig_res_sym(self, dataset_id, symbols, codes=codes, resolved_at=resolved_at)
        return sandbox.resolve_symbols(dataset_id, symbols, codes=codes, resolved_at=resolved_at)

    def _res_stale(self, *, max_age_hours=24.0, dataset_id=None, resolved_at):
        if _is_sqlite(self):
            return orig_res_stale(self, max_age_hours=max_age_hours, dataset_id=dataset_id, resolved_at=resolved_at)
        return sandbox.resolve_stale_issues(max_age_hours=max_age_hours, dataset_id=dataset_id, resolved_at=resolved_at)

    monkeypatch.setattr(SQLIssueStore, "upsert", _upsert)
    monkeypatch.setattr(SQLIssueStore, "mutate_by_fingerprint", _mut_fp)
    monkeypatch.setattr(SQLIssueStore, "mutate_by_issue_id", _mut_id)
    monkeypatch.setattr(SQLIssueStore, "resolve_symbols", _res_sym)
    monkeypatch.setattr(SQLIssueStore, "resolve_stale_issues", _res_stale)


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





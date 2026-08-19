import os, logging, warnings
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - deployment may provide env directly
    load_dotenv = None


# Load deployment settings before importing the DAO graph.  The dashboard is
# commonly started directly with this module, so relying on another entrypoint
# to load `.env` leaves configured database credentials invisible at runtime.
if load_dotenv is not None:
    load_dotenv(Path(__file__).resolve().with_name(".env"))

warnings.filterwarnings(
    "ignore",
    message=r"\s*The dash_table\.DataTable will be removed from the builtin dash components.*",
    category=DeprecationWarning,
)
os.environ['OPENBLAS_NUM_THREADS'] = '1'
os.environ['MKL_NUM_THREADS'] = '1'
os.environ['OMP_NUM_THREADS'] = '1'
os.environ['NUMEXPR_NUM_THREADS'] = '1'
os.environ['STREAMLIT_LOG_LEVEL'] = 'error'

logging.getLogger('streamlit').setLevel(logging.ERROR)
try:
    import streamlit.runtime.caching.cache_data_api as cda
    cda._LOGGER.warning = lambda *args, **kwargs: None
    import streamlit.runtime.caching.cache_resource_api as cra
    cra._LOGGER.warning = lambda *args, **kwargs: None
    import streamlit.runtime.scriptrunner_utils.script_run_context as src_ctx
    src_ctx._LOGGER.warning = lambda *args, **kwargs: None
    import streamlit.logger as st_logger
    st_logger.get_logger = lambda name: logging.getLogger('streamlit')
except Exception:
    pass
import ssl
import os
import dash
from dash import html
import dash_bootstrap_components as dbc
from dash.dependencies import Input, Output, State

_original_create_default_context = ssl.create_default_context

def _patched_create_default_context(purpose=ssl.Purpose.SERVER_AUTH, *, cafile=None, capath=None, cadata=None):
    try:
        if purpose is None:
            purpose = ssl.Purpose.SERVER_AUTH
        return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)
    except ssl.SSLError:
        ctx = ssl._create_unverified_context(cafile=cafile, capath=capath, cadata=cadata)
        return ctx

ssl.create_default_context = _patched_create_default_context

from src.dash_app.app import app
from src.data import dao
from src.dash_app.layout import get_layout
from src.dash_app.tabs import home_tab, fx_carry_tab, macro_surprise_tab, macro_scoring_tab, macro_monitor_tab, commodity_tab, macro_alert_tab
from src.dash_app.tabs import portfolio_tab, ai_command_center_tab, llm_tab, llm_profiles_tab
from src.dash_app.tabs import rates_tab, curve_hub_tab, curve_monitor_tab
from src.dash_app.tabs import backtest_tab, event_study_tab
from src.dash_app.tabs import fxvol_tab, vol_lab_tab
from src.dash_app.tabs import ai_reference_library_tab, trade_idea_funnel_tab, tagents_tab
from src.dash_app.tabs import quantlib_tab, monte_carlo_tab, scenario_tab
from src.dash_app.tabs import cross_asset_tab, signal_radar_tab, kronos_tab, cta_analysis_tab, seasonality_tab
from src.dash_app.tabs import cfets_tab, quantamental_tab, demark_tab, rates_rv_scanner_tab, equity_tab, korea_flows_tab
from src.dash_app.tabs import cb_policy_tab, bond_issuance_tab, trade_scanner_tab, trade_expression_tab, pikachu_pretrade_tabs, xva_tab
from src.dash_app.tabs import database_tab, data_ingestion_tab, variable_workshop_tab, pdf_to_md_tab, obsidian_tab, vision_quant_tab, bfix_tab
from src.dash_app.tabs import data_analysis_tab

app.layout = get_layout


def _dash_debug_enabled():
    """Return whether Dash debug mode was explicitly enabled by configuration."""
    return os.environ.get("DASH_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}

@app.callback(Output('page-content', 'children'),
              [Input('url', 'pathname')])
def display_page(pathname):
    tab_module = None
    if pathname == '/':
        tab_module = home_tab
    elif pathname == '/fx-carry':
        tab_module = fx_carry_tab
    elif pathname == '/bfix':
        tab_module = bfix_tab
    elif pathname == '/macro-surprise':
        tab_module = macro_surprise_tab
    elif pathname == '/macro-scoring':
        tab_module = macro_scoring_tab
    elif pathname == '/macro-monitor':
        tab_module = macro_monitor_tab
    elif pathname == '/commodity':
        tab_module = commodity_tab
    elif pathname == '/macro-alert':
        tab_module = macro_alert_tab
    elif pathname == '/portfolio':
        tab_module = portfolio_tab
    elif pathname == '/ai-command':
        tab_module = ai_command_center_tab
    elif pathname == '/llm':
        tab_module = llm_tab
    elif pathname == '/rates':
        tab_module = rates_tab
    elif pathname == '/curve-hub':
        tab_module = curve_hub_tab
    elif pathname == '/curve-monitor':
        tab_module = curve_monitor_tab
    elif pathname == '/backtest':
        tab_module = backtest_tab
    elif pathname == '/event-study':
        tab_module = event_study_tab
    elif pathname == '/fxvol':
        tab_module = fxvol_tab
    elif pathname == '/vol-lab':
        tab_module = vol_lab_tab
    elif pathname == '/ai-reference':
        tab_module = ai_reference_library_tab
    elif pathname == '/funnel':
        tab_module = trade_idea_funnel_tab
    elif pathname in {'/agents', '/tagents'}:
        tab_module = tagents_tab
    elif pathname == '/quantlib':
        tab_module = quantlib_tab
    elif pathname == '/monte-carlo':
        tab_module = monte_carlo_tab
    elif pathname == '/scenario':
        tab_module = scenario_tab
    elif pathname == '/cross-asset':
        tab_module = cross_asset_tab
    elif pathname == '/signal-radar':
        tab_module = signal_radar_tab
    elif pathname == '/kronos':
        tab_module = kronos_tab
    elif pathname == '/cta':
        tab_module = cta_analysis_tab
    elif pathname == '/seasonality':
        tab_module = seasonality_tab
    elif pathname == '/cfets':
        tab_module = cfets_tab
    elif pathname == '/quantamental':
        tab_module = quantamental_tab
    elif pathname == '/demark':
        tab_module = demark_tab
    elif pathname == '/rates-rv':
        tab_module = rates_rv_scanner_tab
    elif pathname == '/equity':
        tab_module = equity_tab
    elif pathname == '/korea-flows':
        tab_module = korea_flows_tab
    elif pathname == '/cb-policy':
        tab_module = cb_policy_tab
    elif pathname == '/bond-issuance':
        tab_module = bond_issuance_tab
    elif pathname == '/trade-scanner':
        tab_module = trade_scanner_tab
    elif pathname == '/trade-expression':
        tab_module = trade_expression_tab
    elif pathname == '/pretrade':
        tab_module = pikachu_pretrade_tabs
    elif pathname == '/xva':
        tab_module = xva_tab
    elif pathname == '/database':
        tab_module = database_tab
    elif pathname == '/data-ingestion':
        tab_module = data_ingestion_tab
    elif pathname == '/variable-workshop':
        tab_module = variable_workshop_tab
    elif pathname == '/pdf-parser':
        tab_module = pdf_to_md_tab
    elif pathname == '/obsidian':
        tab_module = obsidian_tab
    elif pathname == '/vision-quant':
        tab_module = vision_quant_tab
    elif pathname == '/data-analysis':
        tab_module = data_analysis_tab
    elif pathname == '/llm-profiles':
        tab_module = llm_profiles_tab
    else:
        return html.Div([
            html.H3("404 - Page not found"),
            html.P(f"The route {pathname} was not recognized.")
        ])

    if hasattr(tab_module, 'layout'):
        if callable(tab_module.layout):
            return tab_module.layout()
        else:
            import copy
            return copy.deepcopy(tab_module.layout)
    return html.Div("Module has no layout attribute.")


import socket
import time
import threading
from concurrent.futures import ThreadPoolExecutor
import dash_mantine_components as dmc
from sqlalchemy import text
# db_pool import removed for unified DAO

_feed_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="feed_status_probe")
_feed_status_cache = {}
_feed_last_check = 0.0
_feed_lock = threading.Lock()
_feed_checking = False

def _probe_feed_statuses_sync():
    status = {}

    # 1. Bloomberg (Primary Live External Feed)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.2)
        res = s.connect_ex(('127.0.0.1', 8194))
        s.close()
        status["Bloomberg"] = (res == 0)
    except Exception:
        status["Bloomberg"] = False

    # 2. Wind (Onshore Live External Feed)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.2)
        res = s.connect_ex(('127.0.0.1', 18059))
        s.close()
        status["Wind"] = (res == 0)
    except Exception:
        status["Wind"] = False

    # 3. Cache (Local Curve & DiskCache Layer)
    try:
        from diskcache import Cache
        c = Cache("cache_dir")
        status["Cache"] = True
    except Exception:
        status["Cache"] = False

    # 4. SQL DB pikachu_v2 (Core Database Hub)
    try:
        dao.admin.browse(database="pikachu_v2", table="daily_prices", limit=1).require_usable()
        status["SQL DB (pikachu_v2)"] = True
    except Exception:
        status["SQL DB (pikachu_v2)"] = False

    return status

def _update_feed_statuses_bg():
    try:
        new_status = _probe_feed_statuses_sync()
        with _feed_lock:
            global _feed_status_cache, _feed_last_check
            _feed_status_cache = new_status
            _feed_last_check = time.time()
    finally:
        global _feed_checking
        _feed_checking = False

def get_feed_statuses():
    global _feed_checking
    now = time.time()
    with _feed_lock:
        is_empty = not _feed_status_cache
        stale = (now - _feed_last_check) > 300.0
        if (is_empty or stale) and not _feed_checking:
            _feed_checking = True
            _feed_executor.submit(_update_feed_statuses_bg)
        
        if is_empty:
            return {
                "Bloomberg": False,
                "Wind": False,
                "Cache": True,
                "SQL DB (pikachu_v2)": True
            }
        return dict(_feed_status_cache)


def update_status_indicators(n_intervals):
    """Render the legacy status-indicator contract used by callback smoke tests.

    The active layout uses ``update_datafeed_status``; this adapter keeps the
    older callable available for integrations without adding another Dash
    callback or changing any component IDs.
    """
    statuses = get_feed_statuses()
    badges = [
        dmc.Badge(
            f"{name}: {'ONLINE' if online else 'OFFLINE'}",
            color="green" if online else "red",
            variant="filled",
            size="sm",
        )
        for name, online in statuses.items()
    ]
    card = dmc.Card(
        withBorder=True,
        padding="xs",
        children=dmc.Text("Feed status refreshed", size="xs"),
    )
    return badges, card


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8050))
    print(f'Serving Dash app on http://0.0.0.0:{port}...', flush=True)
    from werkzeug.serving import make_server

    # Use the WSGI server directly so the entrypoint does not emit Flask's
    # development-server warning while retaining threaded callback handling.
    http_server = make_server("0.0.0.0", port, app.server, threaded=True)
    http_server.serve_forever()

import sys, os, logging, warnings
from pathlib import Path

# --- Ensure repo root is explicitly in sys.path ------------------------------
root_dir = str(Path(__file__).resolve().parent)
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

# --- Suppress known third-party deprecation warnings ------------------------
try:
    from langchain_core._api.deprecation import LangChainPendingDeprecationWarning
    warnings.filterwarnings("ignore", category=LangChainPendingDeprecationWarning)
except ImportError:
    pass
warnings.filterwarnings("ignore", message=r".*allowed_objects.*")

# --- Centralized logging: must be the FIRST functional import ----------------
# logging_setup configures loguru sinks (stderr + outputs/system_audit.log) and
# installs an InterceptHandler that bridges stdlib logging → loguru.  Importing
# it here guarantees the bridge is active before any other module creates a
# stdlib logger.  Previously this happened as a side-effect of importing
# system_logs_tab, which was fragile.
import src.core.logging_setup  # noqa: F401  (side-effect import)
# -----------------------------------------------------------------------------

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - deployment may provide env directly
    load_dotenv = None


# Load deployment settings before importing the DAO graph.  The dashboard is
# commonly started directly with this module, so relying on another entrypoint
# to load `.env` leaves configured database credentials invisible at runtime.
if load_dotenv is not None:
    load_dotenv(Path(__file__).resolve().with_name(".env"), override=True)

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
        # Fall back to certifi CA bundle to maintain verification if Windows cert store is corrupt
        try:
            import certifi
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_verify_locations(cafile=certifi.where())
            ctx.verify_mode = ssl.CERT_REQUIRED
            ctx.check_hostname = True
            return ctx
        except Exception:
            return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)

ssl.create_default_context = _patched_create_default_context

from src.dash_app.app import app
from src.data import unified_dao
from src.dash_app.layout import get_layout
from src.dash_app.tabs import home_tab, fx_carry_tab, macro_surprise_tab, macro_scoring_tab, macro_monitor_tab, commodity_tab, macro_alert_tab, system_logs_tab
from src.dash_app.tabs import portfolio_tab, ai_command_center_tab, llm_tab, llm_profiles_tab
from src.dash_app.tabs import rates_tab, curve_hub_tab, curve_monitor_tab
from src.dash_app.tabs import backtest_tab, event_study_tab
from src.dash_app.tabs import fxvol_tab, vol_lab_tab
from src.dash_app.tabs import ai_reference_library_tab, trade_idea_funnel_tab, tagents_tab
from src.dash_app.tabs import quantlib_tab, monte_carlo_tab, scenario_tab
from src.dash_app.tabs import cross_asset_tab, signal_radar_tab, kronos_tab, cta_analysis_tab, seasonality_tab
from src.dash_app.tabs import cfets_tab, quantamental_tab, demark_tab, rates_rv_scanner_tab, equity_tab, korea_flows_tab
from src.dash_app.tabs import cb_policy_tab, bond_issuance_tab, trade_scanner_tab, trade_expression_tab, pikachu_pretrade_tabs, xva_tab
from src.dash_app.tabs import research_rag_tab
from src.dash_app.tabs import singapore_rates_tab
from src.dash_app.tabs import database_tab, data_ingestion_tab, variable_workshop_tab, pdf_to_md_tab, obsidian_tab, vision_quant_tab, bfix_tab
from src.dash_app.tabs import data_analysis_tab, modelling_tab

app.layout = get_layout


def _dash_debug_enabled():
    """Return whether Dash debug mode was explicitly enabled by configuration."""
    return os.environ.get("DASH_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}

import src.dash_app.router
from src.dash_app.router import display_page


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
        unified_dao.admin.browse(database="pikachu_v2", table="daily_prices", limit=1).require_usable()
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
                "Bloomberg": None,
                "Wind": None,
                "Cache": None,
                "SQL DB (pikachu_v2)": None,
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
            f"{name}: {'CHECKING' if online is None else ('ONLINE' if online else 'OFFLINE')}",
            color="yellow" if online is None else ("green" if online else "red"),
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


_PORT_LOCK_HANDLE = None


def _acquire_port_lock(port: int, lock_dir: Path | None = None):
    """Acquire an OS-level single-instance lock + TCP check for ``port``."""
    target_dir = Path(lock_dir) if lock_dir is not None else Path(__file__).resolve().parent / "data" / "logs"
    target_dir.mkdir(parents=True, exist_ok=True)
    lock_path = target_dir / f"pikachu_dash_{int(port)}.lock"
    lock_path.touch(exist_ok=True)
    fh = open(lock_path, "r+", encoding="utf-8")
    try:
        lock_offset = 1024
        if os.name == "nt":
            import msvcrt

            fh.seek(lock_offset)
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                try:
                    fh.seek(0)
                    existing = fh.read(lock_offset).strip() or "unknown"
                except OSError:
                    existing = "active"
                raise RuntimeError(f"Port {port} is already locked (existing PID={existing}).") from exc
        else:
            import fcntl

            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                try:
                    fh.seek(0)
                    existing = fh.read(lock_offset).strip() or "unknown"
                except OSError:
                    existing = "active"
                raise RuntimeError(f"Port {port} is already locked (existing PID={existing}).") from exc

        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", int(port)))
        except OSError as exc:
            _release_port_lock(fh)
            raise RuntimeError(f"Port {port} is already in use by another process.") from exc
        finally:
            probe.close()

        pid_text = str(os.getpid())
        fh.seek(0)
        fh.write(pid_text.ljust(lock_offset))
        fh.flush()
        return fh
    except RuntimeError:
        if not fh.closed:
            try:
                fh.close()
            except OSError:
                pass
        raise


def _release_port_lock(handle) -> None:
    """Release an acquired per-port OS lock handle safely."""
    if handle is None or getattr(handle, "closed", True):
        return
    try:
        handle.seek(1024)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        try:
            handle.close()
        except OSError:
            pass


if __name__ == '__main__':
    import atexit

    port = int(os.environ.get('PORT', 8050))
    try:
        _PORT_LOCK_HANDLE = _acquire_port_lock(port)
    except RuntimeError as _lock_err:
        logging.error("Single-instance port lock rejected startup: %s", _lock_err)
        sys.exit(2)
    atexit.register(_release_port_lock, _PORT_LOCK_HANDLE)
    pid_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".pika.pid")
    try:
        with open(pid_file, "w", encoding="utf-8") as pf:
            pf.write(str(os.getpid()))
    except Exception:
        pass
    if (
        os.environ.get("PIKACHU_DAO_WATCHDOG_ENABLED", "1").strip().lower()
        not in {"0", "false", "no", "off"}
        and "PYTEST_CURRENT_TEST" not in os.environ
    ):
        try:
            unified_dao.admin.start_watchdog()
        except Exception as _wd_err:
            logging.warning("Could not start DAO Proactive Watchdog: %s", _wd_err)
    print(f'Serving Dash app on http://0.0.0.0:{port}...', flush=True)
    try:
        from waitress import serve
        serve(app.server, host="0.0.0.0", port=port, threads=8)
    except ImportError:
        from werkzeug.serving import make_server
        http_server = make_server("0.0.0.0", port, app.server, threaded=True)
        http_server.serve_forever()


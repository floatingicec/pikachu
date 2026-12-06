import sys
from pathlib import Path
root_dir = str(Path(__file__).resolve().parents[2])
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
import logging
# NOTE: logging.basicConfig is NOT called here.  The centralized loguru config
# in src.core.logging_setup (imported early by pikachu_dash.py) installs an
# InterceptHandler with level=0 and force=True.  A competing basicConfig call
# here would either be overridden (harmless) or, if it ran first, lock in a
# less-capable ERROR-only config.  Removed to avoid ambiguity.

print("Starting app...")
import dash
from dash import Input, Output, html
import dash_bootstrap_components as dbc
import dash_mantine_components as dmc
from src.dash_app.background_manager import background_cache, background_callback_manager

_assets_dir = Path(root_dir) / "assets"
_ext_stylesheets = list(dmc.styles.ALL)
if not (_assets_dir / "00_bootstrap_cyborg.min.css").is_file():
    _ext_stylesheets.append(dbc.themes.CYBORG)
if not (_assets_dir / "01_mantine_core.min.css").is_file():
    _ext_stylesheets.append("https://unpkg.com/@mantine/core@7.13.4/styles.css")

app = dash.Dash(
    __name__,
    assets_folder=str(_assets_dir),
    suppress_callback_exceptions=True,
    external_stylesheets=_ext_stylesheets,
    background_callback_manager=background_callback_manager,
    title="Pikachu Dashboard (Dash)",
    update_title=""
)

server = app.server

# Setup Server-Side Caching
try:
    from flask_caching import Cache
    cache = Cache(app.server, config={
        'CACHE_TYPE': 'SimpleCache',
        'CACHE_DEFAULT_TIMEOUT': 300
    })
    try:
        from src.data.access.storage.mariadb import register_publish_listener

        def _invalidate_caches_on_publish(dataset_id: str) -> None:
            try:
                cache.clear()
            except Exception:
                pass
            if dataset_id in {"curves.snapshots", "curves.ir_curves"}:
                try:
                    from src.backtest.ql_curve_cache import clear_curve_cache
                    clear_curve_cache()
                except Exception:
                    pass

        register_publish_listener(_invalidate_caches_on_publish)
    except Exception as _hook_err:
        logging.debug(f"Could not attach DAO publish cache invalidation hook: {_hook_err}")
except ImportError:
    logging.warning("flask_caching not installed. Proceeding without server-side cache.")
    cache = None

print("Importing router and layout...")
from src.dash_app import router
import src.dash_app.components.copilot_widget

import importlib
import pkgutil
import src.dash_app.tabs

# Auto-import all tab modules so all @app.callback and @callback definitions register with Dash at startup
for _, _mod_name, _ in pkgutil.iter_modules(src.dash_app.tabs.__path__):
    if not _mod_name.startswith("__"):
        try:
            importlib.import_module(f"src.dash_app.tabs.{_mod_name}")
        except Exception as _e:
            logging.warning(f"Could not pre-import tab {_mod_name}: {_e}")

# Explicitly import global components (restart modal, etc.) to ensure global callbacks register
import src.dash_app.components.restart_modal

from src.dash_app.layout import get_layout
app.layout = get_layout


# ---------------------------------------------------------------------------
# Phase 0.1 â€” callback error logging (see src/dash_app/callback_guard.py).
# The live audit found 32 callbacks returning HTTP 500 with no attributable
# traceback; every failing callback now logs its id plus the full stack through
# the centralized loguru pipeline.
# ---------------------------------------------------------------------------
from src.dash_app.callback_guard import install_callback_error_logging

install_callback_error_logging(app)


# ---------------------------------------------------------------------------
# Phase 0.3 â€” health endpoint (see src/dash_app/health.py).
# ---------------------------------------------------------------------------
@server.route("/healthz")
def _healthz():
    from flask import jsonify, request

    from src.dash_app.health import build_health_payload

    probe = (request.args.get("probe") or "").strip().lower() in {"1", "true", "yes"}
    return jsonify(build_health_payload(probe=probe))



from src.dash_app.wsgi_middleware import WSGISanitizerMiddleware
server.wsgi_app = WSGISanitizerMiddleware(server.wsgi_app)

if __name__ == '__main__':
    print("Running app...")
    try:
        app.run(debug=False, host="127.0.0.1", port=8050, threaded=True)
    except Exception as e:
        print(f"Exception during run: {e}")
        import traceback
        traceback.print_exc()


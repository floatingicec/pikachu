import sys
from pathlib import Path
root_dir = str(Path(__file__).resolve().parents[2])
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
import logging
logging.basicConfig(level=logging.ERROR)

print("Starting app...")
import dash
from dash import Input, Output, html, DiskcacheManager
import dash_bootstrap_components as dbc
import dash_mantine_components as dmc
import diskcache

# Setup background callback manager
background_cache = diskcache.Cache(".dash_background_cache")
background_callback_manager = DiskcacheManager(background_cache)

app = dash.Dash(
    __name__,
    assets_folder=str(Path(root_dir) / "assets"),
    suppress_callback_exceptions=True,
    external_stylesheets=[
        dbc.themes.CYBORG,
        "https://unpkg.com/@mantine/core@7.13.4/styles.css",
    ] + dmc.styles.ALL,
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
        'CACHE_DIR': '.dash_cache',
        'CACHE_DEFAULT_TIMEOUT': 300
    })
except ImportError:
    logging.warning("flask_caching not installed. Proceeding without server-side cache.")
    cache = None

print("Importing router and layout...")
from src.dash_app import router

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

from src.dash_app.layout import get_layout
app.layout = get_layout()


if __name__ == '__main__':
    print("Running app...")
    try:
        app.run(debug=False, host="127.0.0.1", port=8050, threaded=True)
    except Exception as e:
        print(f"Exception during run: {e}")
        import traceback
        traceback.print_exc()

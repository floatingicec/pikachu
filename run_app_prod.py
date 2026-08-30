import dash
from src.dash_app.app import app
import importlib
import pkgutil
import src.dash_app.tabs
import sys, os
import traceback

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

print("Pre-loading...")
for loader, module_name, is_pkg in pkgutil.iter_modules(src.dash_app.tabs.__path__):
    try:
        importlib.import_module(f'src.dash_app.tabs.{module_name}')
    except Exception as e:
        print(f"Error loading {module_name}: {e}")
        
from src.dash_app.layout import get_layout
app.layout = get_layout()

import src.dash_app.router
app.validation_layout = dash.html.Div([get_layout(), src.dash_app.router.display_page('/')])

import logging
log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)

print("Starting server without debug mode hot reloading...")
try:
    app.run(debug=False, port=8050, host='127.0.0.1', threaded=True)
except Exception as e:
    print(f"FAILED TO START SERVER: {e}")

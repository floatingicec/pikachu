import warnings
from pathlib import Path

# Dash 3.3 emits this upstream deprecation once for every existing DataTable.
# The application intentionally retains these components to preserve the
# established table layout and callback IDs; keep unrelated warnings visible.
warnings.filterwarnings(
    "ignore",
    message=r"\s*The dash_table\.DataTable will be removed from the builtin dash components.*",
    category=DeprecationWarning,
)

import dash
import dash_bootstrap_components as dbc
import logging
from flask_caching import Cache
from dash import DiskcacheManager
import diskcache
from dash import Input, Output, html

# Setup background callback manager
background_cache = diskcache.Cache(".dash_background_cache")
background_callback_manager = DiskcacheManager(background_cache)

# Initialize the Dash app with a modern dark theme
import dash_mantine_components as dmc

app = dash.Dash(
    __name__,
    assets_folder=str(Path(__file__).resolve().parents[2] / "assets"),
    suppress_callback_exceptions=True,
    external_stylesheets=[
        dbc.themes.CYBORG,
        "https://unpkg.com/@mantine/core@7.13.4/styles.css",
        "assets/custom_theme.css"
    ] + dmc.styles.ALL,
    background_callback_manager=background_callback_manager,
    title="Pikachu Dashboard (Dash)"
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

if __name__ == '__main__':
    import sys, os; sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../'))); from src.dash_app.layout import get_layout
    import importlib
    for name in ['macro_monitor_tab', 'data_ingestion_tab']:
        importlib.import_module(f'src.dash_app.tabs.{name}')
    import src.dash_app.router
    app.layout = get_layout()
    app.validation_layout = html.Div([get_layout(), src.dash_app.router.display_page('/')])

    import click; click.echo = lambda *args, **kwargs: None; app.run(debug=False, port=8050)

@app.callback(
    Output("loading-indicator-output", "children"),
    Input("url", "pathname"),
    prevent_initial_call=False
)
def update_loading_indicator(pathname):
    route_name = pathname.strip("/") if pathname and pathname != "/" else "home"
    return dmc.Group(
        gap="xs",
        children=[
            dmc.Text("Ready", size="xs", c="green", fw=500),
            dmc.Text(f"({route_name})", size="xs", c="dimmed")
        ]
    )




import dash
import dash_bootstrap_components as dbc
import logging
from flask_caching import Cache
from dash import DiskcacheManager
import diskcache

# Setup background callback manager
background_cache = diskcache.Cache(".dash_background_cache")
background_callback_manager = DiskcacheManager(background_cache)

# Initialize the Dash app with a modern dark theme
import dash_mantine_components as dmc

app = dash.Dash(
    __name__,
    suppress_callback_exceptions=True,
    external_stylesheets=[
        dbc.themes.CYBORG,
        "https://unpkg.com/@mantine/core@7.13.4/styles.css",
        "/assets/custom_theme.css"
    ] + dmc.styles.ALL,
    background_callback_manager=background_callback_manager,
    title="Pikachu Dashboard (Dash)"
)

server = app.server

# Setup Server-Side Caching
try:
    from flask_caching import Cache
    cache = Cache(app.server, config={
        'CACHE_TYPE': 'FileSystemCache',
        'CACHE_DIR': '.dash_cache',
        'CACHE_DEFAULT_TIMEOUT': 300
    })
except ImportError:
    logging.warning("flask_caching not installed. Proceeding without server-side cache.")
    cache = None


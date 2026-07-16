import dash
import dash_bootstrap_components as dbc

# Use a dark theme to match the Streamlit dashboard aesthetic
app = dash.Dash(
    __name__,
    suppress_callback_exceptions=True,
    external_stylesheets=[dbc.themes.CYBORG],
    title="Pikachu Dashboard (Dash)"
)

server = app.server

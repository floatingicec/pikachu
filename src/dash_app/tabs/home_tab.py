from dash import html
import dash_bootstrap_components as dbc

def render():
    return html.Div([
        html.H1("Pikachu Dashboard Migration"),
        html.Hr(),
        html.P("Welcome to the new Plotly Dash MVP version of the Pikachu Dashboard."),
        html.P("Currently, the dashboard is being migrated from Streamlit. Use the sidebar to navigate to the available tabs.")
    ])

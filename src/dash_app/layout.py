from dash import html, dcc
import dash_bootstrap_components as dbc

# Sidebar style
SIDEBAR_STYLE = {
    "position": "fixed",
    "top": 0,
    "left": 0,
    "bottom": 0,
    "width": "16rem",
    "padding": "2rem 1rem",
    "backgroundColor": "#111111",
}

# Main content style
CONTENT_STYLE = {
    "marginLeft": "18rem",
    "marginRight": "2rem",
    "padding": "2rem 1rem",
}

def get_layout():
    """Return the main layout of the Dash app."""
    
    sidebar = html.Div(
        [
            html.H2("Pikachu", className="display-6"),
            html.Hr(),
            html.P("Dash UI MVP", className="lead"),
            dbc.Nav(
                [
                    dbc.NavLink("Home", href="/", active="exact"),
                    dbc.NavLink("FX Carry", href="/fx-carry", active="exact"),
                ],
                vertical=True,
                pills=True,
            ),
        ],
        style=SIDEBAR_STYLE,
    )

    content = html.Div(id="page-content", style=CONTENT_STYLE)
    
    return html.Div([
        dcc.Location(id="url", refresh=False),
        sidebar,
        content
    ])

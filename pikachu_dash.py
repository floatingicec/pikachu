import ssl

_original_create_default_context = ssl.create_default_context

def _patched_create_default_context(purpose=None, *, cafile=None, capath=None, cadata=None):
    try:
        return _original_create_default_context(purpose, cafile=cafile, capath=capath, cadata=cadata)
    except ssl.SSLError:
        ctx = ssl._create_unverified_context(cafile=cafile, capath=capath, cadata=cadata)
        return ctx

ssl.create_default_context = _patched_create_default_context

from dash import html
from dash.dependencies import Input, Output
from src.dash_app.app import app
from src.dash_app.layout import get_layout
from src.dash_app.tabs import home_tab

app.layout = get_layout()

@app.callback(Output('page-content', 'children'),
              [Input('url', 'pathname')])
def display_page(pathname):
    if pathname == '/':
        return home_tab.layout
    elif pathname == '/fx-carry':
        return html.Div([
            html.H3("FX Carry"),
            html.P("This is a placeholder for the FX Carry tab.")
        ])
    else:
        return html.Div([
            html.H1("404: Not found", className="text-danger"),
            html.Hr(),
            html.P(f"The pathname {pathname} was not recognised...")
        ])

if __name__ == '__main__':
    app.run_server(debug=True, port=8050)

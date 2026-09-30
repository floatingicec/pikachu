from dash import html, dcc, Input, Output
import dash_bootstrap_components as dbc
from src.core.logging_setup import get_recent_logs

def layout():
    return dbc.Container([
        html.H3("System Audit Logs"),
        dcc.Interval(id='log-refresh-interval', interval=5000),
        html.Pre(id='system-log-output', style={
            'height': '600px', 'overflowY': 'scroll', 'background': '#1e1e1e', 
            'color': '#0f0', 'padding': '15px'
        })
    ])

# Callback for updating the UI
def register_log_callbacks(app):
    @app.callback(
        Output('system-log-output', 'children'),
        Input('log-refresh-interval', 'n_intervals')
    )
    def update_logs(n):
        return get_recent_logs()
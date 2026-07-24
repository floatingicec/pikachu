import dash
from dash import html, dcc, dash_table, Input, Output, callback
import dash_bootstrap_components as dbc
import pandas as pd

def layout():
    return dbc.Container([
        html.H2("🗄️ Database Health Monitor", className="mb-4 text-primary"),
        html.P("System status monitor for the SQLite/PostgreSQL pikachu_v2 database.", className="lead text-muted"),
        
        html.Div([
            dbc.Button("Manual Refresh", id="db-ping-btn", color="secondary", size="sm", className="mb-2"),
            html.Span(" (Auto-refreshing every 15s)", className="text-muted ms-2")
        ]),
        dcc.Interval(id="db-poll-interval", interval=15000, n_intervals=0),
        dcc.Store(id="db-load-trigger", data=True),
        dcc.Loading(html.Div(id="db-ping-output"))
    ], fluid=True, className="mt-4")


@callback(
    Output("db-ping-output", "children"),
    Input("db-ping-btn", "n_clicks"),
    Input("db-poll-interval", "n_intervals"),
    Input("db-load-trigger", "data")
)
def ping_database(n_clicks, n_intervals, load_trigger):
    from dash import ctx
    try:
        trigger = ctx.triggered_id
    except Exception:
        trigger = None
        
    try:
        from src.core.dao import get_dashboard_dao
        dao = get_dashboard_dao()
        count_prices, count_llm, df_sample = dao.get_database_health_summary()
        
        if count_prices == 0:
            return dbc.Alert("⚠️ Warning: Table 'daily_prices' contains 0 records. Database is empty.", color="warning")

            
        metrics = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("DAILY PRICES ROWS", className="text-muted"), html.H4(f"{count_prices:,}")])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("LLM RUNS ROWS", className="text-muted"), html.H4(count_llm)])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("DATABASE ENGINE", className="text-muted"), html.H4("Online", className="text-success")])), width=4),
        ], className="mb-4")
        
        table = dash_table.DataTable(
            data=df_sample.to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in df_sample.columns],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        )
        
        return html.Div([
            metrics,
            html.H5("Recent daily_prices Sample"),
            table
        ])
    except Exception as e:
        return html.Div([
            dbc.Alert(f"❌ Error: Database Connection Failed ({e}). No mock data displayed.", color="danger")
        ])

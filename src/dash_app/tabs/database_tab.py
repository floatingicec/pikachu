import dash
from dash import html, dcc, dash_table, Input, Output, callback
import dash_bootstrap_components as dbc
import pandas as pd

def layout():
    return dbc.Container([
        html.H2("📁 Database Health Monitor", className="mb-4 text-primary"),
        html.P("System status monitor for the operational unified market store.", className="lead text-muted"),
        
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
    from src.data import dao
    from src.data.access import TableBrowseRequest
    try:
        df_sample = dao.admin.browse(
            TableBrowseRequest(
                database="main",
                table="market_daily_prices",
                limit=100,
            )
        ).require_usable()
        report = dao.admin.quality_report()
        count_prices = len(df_sample)
        
        if count_prices == 0:
            return dbc.Alert("⚠️ Warning: Table 'market_daily_prices' contains 0 records or is currently unpopulated.", color="warning")

        metrics = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("SAMPLED ROWS", className="text-muted"), html.H4(f"{count_prices:,}")])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("QUALITY STATUS", className="text-muted"), html.H4(str(report.status), className="text-info")])), width=4),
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
            html.H5("Recent market_daily_prices Sample"),
            table
        ])
    except Exception as e:
        return html.Div([
            dbc.Alert(f"❌ Error: Database Connection Failed ({e}).", color="danger")
        ])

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
        browse_result = dao.admin.browse(
            TableBrowseRequest(
                database="pikachu_v2",
                table="daily_prices",
                limit=100,
            )
        )
        if browse_result.data is None:
            warning = browse_result.warnings[0] if browse_result.warnings else None
            reason = str((warning.details if warning else {}).get("reason", "unknown"))
            if reason == "empty_result":
                return dbc.Alert(
                    "⚠️ The canonical `daily_prices` table is reachable but currently has no rows. "
                    "Run a governed DAO refresh to publish validated provider data.",
                    color="warning",
                )
            return dbc.Alert(
                "❌ Database read is unavailable "
                f"(DAO reason: {reason}). Check database credentials, schema access, and service health.",
                color="danger",
            )
        df_sample = browse_result.data
        report = dao.admin.quality_report("market.daily_prices")
        count_prices = len(df_sample)
        
        if count_prices == 0:
            return dbc.Alert("⚠️ Warning: Table 'daily_prices' contains 0 records or is currently unpopulated.", color="warning")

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
            html.H5("Recent daily_prices Sample"),
            table
        ])
    except Exception as e:
        return html.Div([
            dbc.Alert(
                "❌ Unified data service unavailable "
                f"({e}). Check database reachability and service health; "
                "this is distinct from a missing dashboard configuration.",
                color="danger",
            )
        ])

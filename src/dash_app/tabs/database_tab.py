from dash import Input, Output, State, callback, dash_table, dcc, html
import dash_bootstrap_components as dbc


ALLOWED_TABLES = {"daily_prices", "yield_curves", "fx_spot"}


def layout():
    return dbc.Container([
        html.H2("Database Health Monitor", className="mb-4 text-primary"),
        html.P("System status monitor for the operational unified market store.", className="lead text-muted"),
        html.Div([
            dbc.Button("Manual Refresh", id="db-ping-btn", color="secondary", size="sm", className="mb-2"),
            html.Span(" (Auto-refreshing every 15s)", className="text-muted ms-2"),
        ]),
        dcc.Interval(id="db-poll-interval", interval=15000, n_intervals=0),
        dcc.Store(id="db-load-trigger", data=True),
        dcc.Loading(html.Div(id="db-ping-output")),
        dbc.Card(dbc.CardBody([
            html.H5("Read-only table browser", className="mb-3"),
            dbc.Row([
                dbc.Col(dcc.Dropdown(
                    id="db-table-selector",
                    options=[
                        {"label": "Daily prices", "value": "daily_prices"},
                        {"label": "Yield curves", "value": "yield_curves"},
                        {"label": "FX spot", "value": "fx_spot"},
                    ], value="daily_prices", clearable=False,
                ), width=5),
                dbc.Col(dbc.Input(id="db-row-limit", type="number", value=100,
                                  min=1, max=10000, step=1), width=3),
                dbc.Col(dbc.Button("Run Query", id="db-query-btn", color="primary"), width=2),
                dbc.Col(dbc.Button("Export CSV", id="db-export-btn", color="success", outline=True), width=2),
                dbc.Col(dcc.Download(id="db-query-download"), width=1),
            ], className="g-2"),
                html.Div(id="db-query-status", className="mt-3"),
                html.Div(id="db-export-status", className="mt-2"),
                html.Div(id="db-query-output", className="mt-3"),
        ]), className="mt-4"),
    ], fluid=True, className="mt-4")


@callback(
    Output("db-ping-output", "children"),
    Input("db-ping-btn", "n_clicks"),
    Input("db-poll-interval", "n_intervals"),
    Input("db-load-trigger", "data"),
)
def ping_database(n_clicks, n_intervals, load_trigger):
    from src.data import dao
    from src.data.access import TableBrowseRequest
    try:
        result = dao.admin.browse(TableBrowseRequest(database="pikachu_v2", table="daily_prices", limit=100))
        if result.data is None:
            warning = result.warnings[0] if result.warnings else None
            reason = str((warning.details if warning else {}).get("reason", "unknown"))
            return dbc.Alert(f"Database read is unavailable (DAO reason: {reason}).", color="warning")
        frame = result.data
        if frame.empty:
            return dbc.Alert("daily_prices is reachable but currently has no rows.", color="warning")
        report = dao.admin.quality_report("market.daily_prices")
        metrics = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("SAMPLED ROWS", className="text-muted"), html.H4(f"{len(frame):,}")])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("QUALITY STATUS", className="text-muted"), html.H4(str(report.status), className="text-info")])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("DATABASE ENGINE", className="text-muted"), html.H4("Online", className="text-success")])), width=4),
        ], className="mb-4")
        from src.dashboard.utils import sanitize_display_df
        clean_df = sanitize_display_df(frame)
        table = dash_table.DataTable(
            data=clean_df.to_dict("records"),
            columns=[{"name": str(c), "id": str(c)} for c in clean_df.columns],
            style_table={"overflowX": "auto"}, page_size=20,
        )
        return html.Div([metrics, html.H5("Recent daily_prices Sample"), table])
    except Exception as exc:
        return dbc.Alert(f"Unified data service unavailable ({exc}).", color="danger")


@callback(
    Output("db-query-output", "children"),
    Output("db-query-status", "children"),
    Input("db-query-btn", "n_clicks"),
    State("db-table-selector", "value"),
    State("db-row-limit", "value"),
    prevent_initial_call=True,
)
def run_table_query(n_clicks, table, row_limit):
    from src.data import dao
    from src.data.access import TableBrowseRequest
    if table not in ALLOWED_TABLES:
        return html.Div(), dbc.Alert("Unsupported table selection.", color="danger")
    try:
        limit = int(row_limit or 100)
    except (TypeError, ValueError):
        return html.Div(), dbc.Alert("Row limit must be an integer from 1 to 10,000.", color="danger")
    if not 1 <= limit <= 10000:
        return html.Div(), dbc.Alert("Row limit must be from 1 to 10,000.", color="danger")
    try:
        result = dao.admin.browse(TableBrowseRequest(database="pikachu_v2", table=table, limit=limit))
        if result.data is None:
            warning = result.warnings[0] if result.warnings else None
            reason = str((warning.details if warning else {}).get("reason", "unknown"))
            return html.Div(), dbc.Alert(f"Query returned no usable data (DAO reason: {reason}).", color="warning")
        frame = result.data
        return dash_table.DataTable(
            data=frame.to_dict("records"),
            columns=[{"name": str(c), "id": str(c)} for c in frame.columns],
            page_size=20, sort_action="native", filter_action="native",
            style_table={"overflowX": "auto"},
        ), dbc.Alert(f"Loaded {len(frame):,} rows from {table}.", color="success")
    except Exception as exc:
        return html.Div(), dbc.Alert(f"Query failed safely: {exc}", color="danger")


@callback(
    Output("db-query-download", "data"),
    Output("db-export-status", "children"),
    Input("db-export-btn", "n_clicks"),
    State("db-table-selector", "value"),
    State("db-row-limit", "value"),
    prevent_initial_call=True,
)
def export_table_query(n_clicks, table, row_limit):
    from src.data import dao
    from src.data.access import TableBrowseRequest
    if table not in ALLOWED_TABLES:
        return None, dbc.Alert("Unsupported table selection.", color="danger")
    try:
        limit = max(1, min(10000, int(row_limit or 100)))
        result = dao.admin.browse(TableBrowseRequest(database="pikachu_v2", table=table, limit=limit))
        if result.data is None:
            return None, dbc.Alert("Export unavailable because the selected table returned no usable data.", color="warning")
        return dcc.send_data_frame(result.data.to_csv, f"{table}.csv", index=False), dbc.Alert(
            f"CSV export prepared for {len(result.data):,} rows from {table}.", color="success"
        )
    except Exception:
        return None, dbc.Alert("CSV export failed safely at the DAO boundary.", color="danger")

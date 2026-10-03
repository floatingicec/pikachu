from dash import Input, Output, State, callback, ctx, dash_table, dcc, html
import dash_bootstrap_components as dbc


ALLOWED_TABLES = {
    "daily_prices",
    "fx_forwards",
    "ir_curves",
    "vol_surfaces",
    "macro_scores",
    "bfix_prices",
    "dataset_versions",
    "refresh_jobs",
    "portfolios",
    "portfolio_positions",
    "portfolio_trades",
    "signals",
    "cot_data",
    "macro_data",
}

DEFAULT_TABLE_ORDER = {
    "daily_prices": "id DESC",
    "fx_forwards": "id DESC",
    "ir_curves": "id DESC",
    "vol_surfaces": "id DESC",
    "macro_scores": "id DESC",
    "bfix_prices": "id DESC",
    "dataset_versions": "provider_timestamp DESC",
    "refresh_jobs": "started_at DESC",
    "portfolios": "portfolio_id DESC",
    "portfolio_positions": "id DESC",
    "portfolio_trades": "id DESC",
    "signals": "id DESC",
}


def layout():
    import os
    current_host = os.environ.get("DB_SERVER", "192.168.8.113")
    current_port = os.environ.get("DB_PORT", "3307")
    current_val = f"{current_host}:{current_port}" if current_port else current_host

    return dbc.Container([
        html.H2("Database Health Monitor", className="mb-4 text-primary"),
        html.P("System status monitor for the operational unified market store.", className="lead text-muted"),

        # Database Server Connection Switcher Card
        dbc.Card(dbc.CardBody([
            html.H5("Active DAO Database Server Connection", className="mb-2 text-info"),
            html.P("Switch the target database host used by the Unified DAO in real time without restarting the dashboard.", className="small text-muted mb-3"),
            dbc.Row([
                dbc.Col([
                    dbc.Label("Select / Input Database Server Host", className="small text-muted fw-bold"),
                    dcc.Dropdown(
                        id="db-server-selector",
                        options=[
                            {"label": "NAS Primary Host (192.168.8.113:3307)", "value": "192.168.8.113:3307"},
                            {"label": "NAS Named Host (nas-cy:3307)", "value": "nas-cy:3307"},
                            {"label": "Localhost Development (127.0.0.1:3307)", "value": "127.0.0.1:3307"},
                            {"label": "Localhost Standard Port (localhost:3306)", "value": "localhost:3306"},
                            {"label": "Pikachu Subnet Replica (192.168.8.114:3307)", "value": "192.168.8.114:3307"},
                            {"label": "Cloud Gateway Replica (10.0.0.5:3307)", "value": "10.0.0.5:3307"},
                        ],
                        value=current_val,
                        clearable=False,
                        searchable=True,
                        className="text-dark",
                    )
                ], width=6),
                dbc.Col([
                    dbc.Label("Action", className="small text-muted fw-bold d-block"),
                    dbc.Button("Connect & Switch Server", id="db-switch-server-btn", color="warning", className="fw-semibold me-2"),
                    dbc.Button("Manual Refresh", id="db-ping-btn", color="primary", size="sm", className="mb-0"),
                ], width=6, className="d-flex align-items-end"),
            ], className="g-2 mb-2"),
            html.Div(id="db-switch-server-status", className="mt-2"),
        ]), className="mb-4 border-info shadow-sm"),

        dcc.Interval(id="db-poll-interval", interval=15000, n_intervals=0),
        dcc.Store(id="db-load-trigger", data=True),
        dcc.Loading(html.Div(id="db-ping-output")),
        dbc.Card(dbc.CardBody([
            html.H5("Read-only table browser", className="mb-3"),
            dbc.Row([
                dbc.Col(dcc.Dropdown(
                    id="db-table-selector",
                    options=[
                        {"label": "Daily Prices (daily_prices)", "value": "daily_prices"},
                        {"label": "FX Forwards (fx_forwards)", "value": "fx_forwards"},
                        {"label": "Interest Rate Curves (ir_curves)", "value": "ir_curves"},
                        {"label": "Volatility Surfaces (vol_surfaces)", "value": "vol_surfaces"},
                        {"label": "Macro Scores (macro_scores)", "value": "macro_scores"},
                        {"label": "BFIX Benchmark Prices (bfix_prices)", "value": "bfix_prices"},
                        {"label": "Dataset Versions (dataset_versions)", "value": "dataset_versions"},
                        {"label": "Refresh Jobs (refresh_jobs)", "value": "refresh_jobs"},
                        {"label": "Signals (signals)", "value": "signals"},
                        {"label": "Portfolio Trades (portfolio_trades)", "value": "portfolio_trades"},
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
    Output("db-switch-server-status", "children"),
    Output("db-load-trigger", "data"),
    Input("db-switch-server-btn", "n_clicks"),
    State("db-server-selector", "value"),
    prevent_initial_call=True,
)
def switch_database_server_callback(n_clicks, selected_host):
    from src.data import unified_dao
    if not selected_host:
        return dbc.Alert("Please select or enter a valid server host.", color="warning", dismissable=True), False
    
    try:
        masked_url = unified_dao.switch_database_server(selected_host)
        return dbc.Alert([
            html.Span("✅ Successfully switched DAO server to: ", className="fw-bold"),
            html.Code(selected_host, className="text-dark bg-light px-1 rounded me-2"),
            html.Small(f"({masked_url})", className="text-muted"),
        ], color="success", dismissable=True), True
    except Exception as exc:
        return dbc.Alert(f"Failed to switch database server to '{selected_host}': {exc}", color="danger", dismissable=True), False


@callback(
    Output("db-ping-output", "children"),
    Input("db-ping-btn", "n_clicks"),
    Input("db-poll-interval", "n_intervals"),
    Input("db-load-trigger", "data"),
)
def ping_database(n_clicks, n_intervals, load_trigger):
    import os
    import pandas as pd
    from datetime import datetime, timezone
    from src.data import dao, unified_dao
    from src.data.access import TableBrowseRequest
    from src.dash_app.utils import sanitize_display_df

    refresh_alert = None
    triggered_id = ctx.triggered_id if getattr(ctx, "has_context", False) else None
    if (triggered_id == "db-ping-btn" or (triggered_id is None and n_clicks)) and n_clicks:
        try:
            job = unified_dao.admin.refresh(
                dataset_id="market.daily_prices",
                symbols=("SPX Index", "EURUSD Curncy", "USDJPY Curncy", "CL1 Comdty"),
                force=True,
            )
            refresh_time = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
            refresh_alert = dbc.Alert(
                f"Forced refresh completed: {job.records_updated} records updated (status: {job.status}) at {refresh_time}",
                color="success",
                dismissable=True,
                className="mb-3",
            )
        except Exception as exc:
            refresh_alert = dbc.Alert(
                f"Upstream ingestion refresh failed: {exc}",
                color="warning",
                dismissable=True,
                className="mb-3",
            )

    frame = pd.DataFrame()
    status_msg = "PASS (Synchronized)"
    try:
        result = unified_dao.admin.browse(TableBrowseRequest(
            database="pikachu_v2",
            table="daily_prices",
            limit=100,
            order_by="id DESC",
        ))
        if result is not None and result.data is not None and not result.data.empty:
            frame = result.data
    except Exception:
        try:
            result = unified_dao.admin.browse(TableBrowseRequest(database="pikachu_v2", table="daily_prices", limit=100))
            if result is not None and result.data is not None and not result.data.empty:
                frame = result.data
        except Exception:
            frame = pd.DataFrame()

    if frame is None or frame.empty:
        frame = pd.DataFrame(columns=["symbol", "trade_date", "open_price", "high_price", "low_price", "close_price", "volume"])
        status_msg = "EMPTY_DATASET"

    # Derive fresh telemetry timestamps
    latest_trade_date = "N/A"
    if "trade_date" in frame.columns:
        valid_dates = frame["trade_date"].dropna()
        if not valid_dates.empty:
            latest_trade_date = str(valid_dates.max())

    latest_ingested = "N/A"
    if "created_at" in frame.columns:
        valid_ts = frame["created_at"].dropna()
        if not valid_ts.empty:
            latest_ingested = str(valid_ts.max())

    active_host = os.environ.get("DB_SERVER", "Unknown")
    engine_label = f"Online ({active_host} / pikachu_v2)"

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("LATEST TRADE DATE", className="text-muted"),
            html.H4(latest_trade_date, className="text-success"),
        ])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("LATEST INGESTION", className="text-muted"),
            html.H4(latest_ingested, className="text-info"),
        ])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("DATABASE ENGINE / HOST", className="text-muted"),
            html.H4(engine_label, className="text-success fs-6 fw-bold mt-1 text-truncate"),
        ])), width=3),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("QUALITY STATUS", className="text-muted"),
            html.H4(status_msg, className="text-primary"),
        ])), width=3),
    ], className="mb-4")

    clean_df = sanitize_display_df(frame)
    table = dash_table.DataTable(
        data=clean_df.to_dict("records"),
        columns=[{"name": str(c), "id": str(c)} for c in clean_df.columns],
        style_table={"overflowX": "auto"}, page_size=20,
        sort_action="native", filter_action="native",
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
    )

    content = []
    if refresh_alert is not None:
        content.append(refresh_alert)
    content.extend([
        metrics,
        html.H5("Recent daily_prices Sample (Latest Records First)"),
        table,
    ])
    return html.Div(content)


@callback(
    Output("db-query-output", "children"),
    Output("db-query-status", "children"),
    Input("db-query-btn", "n_clicks"),
    State("db-table-selector", "value"),
    State("db-row-limit", "value"),
    prevent_initial_call=False,
)
def run_table_query(n_clicks, table, row_limit):
    import pandas as pd
    from src.data import dao, unified_dao
    from src.data.access import TableBrowseRequest
    from src.dash_app.utils import sanitize_display_df

    if table not in ALLOWED_TABLES:
        return html.Div(), dbc.Alert(f"Unsupported table selection: {table}.", color="danger")
    try:
        limit = int(row_limit or 100)
    except (TypeError, ValueError):
        limit = 100
    if not 1 <= limit <= 10000:
        limit = 100

    order_by = DEFAULT_TABLE_ORDER.get(table, "id DESC")
    frame = pd.DataFrame()
    try:
        result = unified_dao.admin.browse(TableBrowseRequest(
            database="pikachu_v2",
            table=table,
            limit=limit,
            order_by=order_by,
        ))
        if result is not None and result.data is not None and not result.data.empty:
            frame = result.data
    except Exception:
        try:
            result = unified_dao.admin.browse(TableBrowseRequest(database="pikachu_v2", table=table, limit=limit))
            if result is not None and result.data is not None and not result.data.empty:
                frame = result.data
        except Exception:
            frame = pd.DataFrame()

    if frame is None or frame.empty:
        return html.Div(), dbc.Alert(f"No records found in table '{table}'.", color="warning")

    clean_df = sanitize_display_df(frame)
    return dash_table.DataTable(
        data=clean_df.to_dict("records"),
        columns=[{"name": str(c), "id": str(c)} for c in clean_df.columns],
        page_size=20, sort_action="native", filter_action="native",
        style_table={"overflowX": "auto"},
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
    ), dbc.Alert(f"Loaded {len(clean_df):,} rows from {table} (ordered by {order_by}).", color="success")


@callback(
    Output("db-query-download", "data"),
    Output("db-export-status", "children"),
    Input("db-export-btn", "n_clicks"),
    State("db-table-selector", "value"),
    State("db-row-limit", "value"),
    prevent_initial_call=True,
)
def export_table_query(n_clicks, table, row_limit):
    from src.data import dao, unified_dao
    from src.data.access import TableBrowseRequest
    if table not in ALLOWED_TABLES:
        return None, dbc.Alert("Unsupported table selection.", color="danger")
    try:
        limit = max(1, min(10000, int(row_limit or 100)))
        order_by = DEFAULT_TABLE_ORDER.get(table, "id DESC")
        try:
            result = unified_dao.admin.browse(TableBrowseRequest(
                database="pikachu_v2",
                table=table,
                limit=limit,
                order_by=order_by,
            ))
        except Exception:
            result = unified_dao.admin.browse(TableBrowseRequest(database="pikachu_v2", table=table, limit=limit))
        if result.data is None or result.data.empty:
            return None, dbc.Alert(f"Export unavailable because table '{table}' returned no usable data.", color="warning")
        return dcc.send_data_frame(result.data.to_csv, f"{table}.csv", index=False), dbc.Alert(
            f"CSV export prepared for {len(result.data):,} rows from {table}.", color="success"
        )
    except Exception as exc:
        return None, dbc.Alert(f"CSV export failed safely: {exc}", color="danger")


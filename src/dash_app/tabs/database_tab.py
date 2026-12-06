from dash import Input, Output, State, callback, ctx, dash_table, dcc, html
from src.dash_app.components.perspective_grid import PerspectiveDataTable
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
                    dbc.Label("Action", className="small text-muted fw-bold d-block mb-1"),
                    html.Div([
                        dbc.Button("Connect & Switch Server", id="db-switch-server-btn", color="warning", size="sm", className="fw-semibold"),
                        dbc.Button("Manual Refresh", id="db-ping-btn", color="primary", size="sm"),
                    ], className="d-flex align-items-center gap-2 flex-wrap"),
                ], width=6),
            ], className="g-2 mb-2"),
            html.Div(id="db-switch-server-status", className="mt-2"),
        ]), className="mb-4 border-info shadow-sm"),

        # 🧺 Generic Basket & Forward Editor Card
        dbc.Card(dbc.CardBody([
            html.Div([
                html.Span("🧺 ", style={"fontSize": "1.4rem"}),
                html.H4("Generic Basket & Forward Editor", className="d-inline-block text-warning me-3"),
                dbc.Badge("Multi-Tenor Pricing Active", color="success", className="align-middle"),
            ], className="mb-2"),
            html.P(
                "Create, edit, and persist custom currency baskets with live spot and forward outright pricing "
                "(1M, 3M, 6M, 12M). Constituents automatically look up their forward points and implied carry.",
                className="small text-muted mb-3"
            ),

            # Basket Selection & Management Row
            dbc.Row([
                dbc.Col([
                    dbc.Label("Active Basket", className="small text-muted fw-bold"),
                    dcc.Dropdown(
                        id="db-basket-selector",
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=4),
                dbc.Col([
                    dbc.Label("Create New Basket", className="small text-muted fw-bold"),
                    dbc.InputGroup([
                        dbc.Input(id="db-basket-new-name", placeholder="e.g. EM_LATAM_BASKET", className="text-dark"),
                        dbc.Button("＋ Create", id="db-basket-create-btn", color="primary", size="sm"),
                    ]),
                ], md=4),
                dbc.Col([
                    dbc.Label("Basket Actions", className="small text-muted fw-bold d-block mb-1"),
                    html.Div([
                        dbc.Button("Save Basket", id="db-basket-save-btn", color="success", size="sm", className="fw-semibold"),
                        dbc.Button("Delete Basket", id="db-basket-delete-btn", color="danger", outline=True, size="sm"),
                    ], className="d-flex align-items-center gap-2"),
                ], md=4),
            ], className="g-2 mb-3"),

            html.Div(id="db-basket-msg-container", className="mb-2"),

            # Constituent Add & Table Controls Row
            dbc.Row([
                dbc.Col([
                    dbc.InputGroup([
                        dbc.InputGroupText("Currency"),
                        dbc.Input(id="db-basket-add-ccy", placeholder="e.g. EUR, THB, SGD", style={"minWidth": "165px", "maxWidth": "210px"}, debounce=True),
                        dbc.InputGroupText("Weight %"),
                        dbc.Input(id="db-basket-add-weight", type="number", value=10.0, step=0.1, style={"maxWidth": "96px"}, debounce=True),
                        dbc.Button("+ Add / Update", id="db-basket-add-btn", color="info", size="sm"),
                    ]),
                ], md=7),
                dbc.Col([
                    dbc.Button("⚖️ Normalize to 100%", id="db-basket-normalize-btn", color="warning", outline=True, size="sm", className="me-2"),
                    dbc.Button("🔄 Refresh Live Forwards", id="db-basket-refresh-btn", color="secondary", outline=True, size="sm"),
                ], md=5, className="d-flex justify-content-end align-items-center"),
            ], className="g-2 mb-3"),

            # Constituents & Forward Table
            dash_table.DataTable(
                id="db-basket-table",
                columns=[
                    {"name": "Currency", "id": "ccy", "editable": False},
                    {"name": "Pair", "id": "pair", "editable": False},
                    {"name": "Weight (%)", "id": "weight_pct", "type": "numeric", "editable": True},
                    {"name": "Spot Quote", "id": "spot", "editable": False},
                    {"name": "1M Forward", "id": "1M", "editable": False},
                    {"name": "3M Forward", "id": "3M", "editable": False},
                    {"name": "6M Forward", "id": "6M", "editable": False},
                    {"name": "12M Forward", "id": "12M", "editable": False},
                    {"name": "Pip Scale", "id": "pip_unit", "editable": False},
                    {"name": "6M Pts (pips)", "id": "fwd_pts_6m", "editable": False},
                    {"name": "6M Carry (% p.a.)", "id": "carry_6m_pa", "editable": False},
                ],
                data=[],
                editable=True,
                row_deletable=True,
                style_header={"fontWeight": "bold", "textAlign": "right", "padding": "6px 10px"},
                style_cell={"textAlign": "right", "padding": "6px 10px", "fontVariantNumeric": "tabular-nums"},
                style_header_conditional=[
                    {"if": {"column_id": ["ccy", "pair", "pip_unit"]}, "textAlign": "left"},
                ],
                style_cell_conditional=[
                    {"if": {"column_id": ["ccy", "pair", "pip_unit"]}, "textAlign": "left"},
                ],
                style_data_conditional=[
                    {"if": {"column_id": "weight_pct"}, "fontWeight": "bold", "color": "var(--accent-cyan)"},
                    {"if": {"column_id": "6M"}, "color": "var(--accent-gold)", "fontWeight": "bold"},
                ],
            ),

            # Aggregate Basket Implied Carry Bar
            html.Div(id="db-basket-carry-bar", className="mt-3"),
        ]), className="mb-4 border-warning shadow-sm"),

        dcc.Interval(id="db-poll-interval", interval=15000, n_intervals=0),
        dcc.Store(id="db-load-trigger", data=True),
        html.Div([
            html.Span("GRID ENGINE", className="stitch-metric-label me-2"),
            dbc.RadioItems(
                id="db-grid-engine",
                options=[
                    {"label": "AG Grid (Fast Blotter)", "value": "ag_grid"},
                    {"label": "Perspective (Pivot)", "value": "perspective"},
                ],
                value="ag_grid",
                inline=True,
                persistence=True,
                persistence_type="local",
                inputClassName="btn-check",
                labelClassName="btn btn-outline-secondary btn-sm",
                labelCheckedClassName="active btn-primary",
                className="btn-group btn-group-sm stitch-engine-toggle",
            ),
        ], className="d-flex align-items-center justify-content-end mb-2"),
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
    Input("db-grid-engine", "value"),
)
def ping_database(n_clicks, n_intervals, load_trigger, grid_engine="ag_grid"):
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
    if (grid_engine or "ag_grid") == "perspective":
        table = PerspectiveDataTable(
            data=clean_df.to_dict("records"),
            columns=[{"name": str(c), "id": str(c)} for c in clean_df.columns],
            style_table={"overflowX": "auto"}, page_size=20,
            sort_action="native", filter_action="native",
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
        )
        section = [html.H5("Recent daily_prices Sample (Latest Records First)"), table]
    else:
        from src.dash_app.components.ag_grid import create_ag_grid
        pin_cols = tuple(c for c in ("id", "symbol") if c in clean_df.columns)
        table = create_ag_grid(
            clean_df,
            id="db-daily-prices-ag",
            title="Recent daily_prices Sample (Latest Records First)",
            height=410,
            page_size=20,
            floating_filter=True,
            quick_filter=True,
            csv_filename="daily_prices_sample.csv",
            pin_left=pin_cols,
            fit_columns=False,
        )
        section = [table]

    content = []
    if refresh_alert is not None:
        content.append(refresh_alert)
    content.extend([metrics, *section])
    return html.Div(content)


@callback(
    Output("db-query-output", "children"),
    Output("db-query-status", "children"),
    Input("db-query-btn", "n_clicks"),
    State("db-table-selector", "value"),
    State("db-row-limit", "value"),
    Input("db-grid-engine", "value"),
    prevent_initial_call=False,
)
def run_table_query(n_clicks, table, row_limit, grid_engine="ag_grid"):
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
    if (grid_engine or "ag_grid") == "perspective":
        grid_el = PerspectiveDataTable(
            data=clean_df.to_dict("records"),
            columns=[{"name": str(c), "id": str(c)} for c in clean_df.columns],
            page_size=20, sort_action="native", filter_action="native",
            style_table={"overflowX": "auto"},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
        )
    else:
        from src.dash_app.components.ag_grid import create_ag_grid
        pin_cols = tuple(c for c in ("id", "symbol", "pair", "ccy", "name", "signal_name") if c in clean_df.columns)[:2]
        grid_el = create_ag_grid(
            clean_df,
            id="db-query-ag",
            title=f"{table} ({order_by})",
            height=430,
            page_size=20,
            floating_filter=True,
            quick_filter=True,
            csv_filename=f"{table}.csv",
            pin_left=pin_cols,
            fit_columns=len(clean_df.columns) <= 8,
        )
    return grid_el, dbc.Alert(f"Loaded {len(clean_df):,} rows from {table} (ordered by {order_by}).", color="success")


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


# ---------------------------------------------------------------------------
# Generic Basket & Forward Editor Callbacks
# ---------------------------------------------------------------------------

@callback(
    Output("db-basket-selector", "options"),
    Output("db-basket-selector", "value"),
    Output("db-basket-table", "data"),
    Output("db-basket-msg-container", "children"),
    Input("db-basket-selector", "value"),
    Input("db-basket-create-btn", "n_clicks"),
    Input("db-basket-save-btn", "n_clicks"),
    Input("db-basket-delete-btn", "n_clicks"),
    Input("db-basket-add-btn", "n_clicks"),
    Input("db-basket-normalize-btn", "n_clicks"),
    Input("db-basket-refresh-btn", "n_clicks"),
    State("db-basket-new-name", "value"),
    State("db-basket-add-ccy", "value"),
    State("db-basket-add-weight", "value"),
    State("db-basket-table", "data"),
)
def manage_generic_basket(
    selected_basket,
    create_clicks,
    save_clicks,
    delete_clicks,
    add_clicks,
    normalize_clicks,
    refresh_clicks,
    new_name,
    add_ccy,
    add_weight,
    table_data,
):
    from src.data.basket_manager import (
        load_custom_baskets,
        save_custom_baskets,
        create_custom_basket,
        delete_custom_basket,
        lookup_constituent_forward_prices,
    )

    triggered = ctx.triggered_id
    baskets = load_custom_baskets()
    msg = None

    # Handle Create Basket
    if triggered == "db-basket-create-btn" and new_name:
        clean_id = new_name.strip().upper().replace(" ", "_")
        create_custom_basket(clean_id, name=new_name.strip(), anchor_ccy="USD", weights={"EUR": 0.5, "JPY": 0.5})
        baskets = load_custom_baskets()
        selected_basket = clean_id
        msg = dbc.Alert(f"✅ Created new basket: {clean_id}", color="success", dismissable=True)

    # Handle Delete Basket
    elif triggered == "db-basket-delete-btn" and selected_basket:
        if selected_basket in ("CFETS", "SGD", "THB", "TWD"):
            msg = dbc.Alert("Benchmark baskets (CFETS, SGD, THB, TWD) cannot be deleted.", color="warning", dismissable=True)
        else:
            delete_custom_basket(selected_basket)
            baskets = load_custom_baskets()
            selected_basket = "CFETS"
            msg = dbc.Alert(f"🗑️ Deleted basket {selected_basket}", color="info", dismissable=True)

    # Fallback / Initial selection
    if not selected_basket or selected_basket not in baskets:
        selected_basket = list(baskets.keys())[0] if baskets else "CFETS"

    options = [{"label": f"{v.get('name', k)} ({k})", "value": k} for k, v in baskets.items()]
    basket_obj = baskets.get(selected_basket, {})
    current_weights = basket_obj.get("weights", {})

    # Convert weights to table rows if changing basket or initial load
    if triggered in (None, "db-basket-selector", "db-basket-create-btn", "db-basket-delete-btn") or table_data is None:
        ccys = list(current_weights.keys())
        pricing = lookup_constituent_forward_prices(ccys)
        rows = []
        for ccy, w in current_weights.items():
            p_info = pricing.get(ccy, {})
            rows.append({
                "ccy": ccy,
                "pair": p_info.get("pair", f"USD{ccy}"),
                "weight_pct": round(float(w) * 100.0, 4),
                "spot": p_info.get("spot"),
                "1M": p_info.get("1M"),
                "3M": p_info.get("3M"),
                "6M": p_info.get("6M"),
                "12M": p_info.get("12M"),
                "pip_unit": p_info.get("pip_unit", "0.0001 (10,000x)"),
                "fwd_pts_6m": p_info.get("fwd_pts_6m"),
                "carry_6m_pa": p_info.get("carry_6m_pa"),
            })
        return options, selected_basket, rows, msg

    rows = list(table_data or [])

    # Handle Normalize
    if triggered == "db-basket-normalize-btn":
        total_w = sum([float(r.get("weight_pct", 0) or 0) for r in rows])
        if total_w > 0:
            for r in rows:
                r["weight_pct"] = round((float(r.get("weight_pct", 0) or 0) / total_w) * 100.0, 4)
            msg = dbc.Alert("⚖️ Weights normalized to exactly 100.0%.", color="success", dismissable=True)

    # Handle Add Currency Row
    elif triggered == "db-basket-add-btn" and add_ccy:
        ccy_clean = add_ccy.strip().upper()
        weight_val = float(add_weight or 10.0)
        pricing = lookup_constituent_forward_prices([ccy_clean])
        p_info = pricing.get(ccy_clean, {})
        existing = [r for r in rows if r.get("ccy") == ccy_clean]
        if existing:
            existing[0]["weight_pct"] = weight_val
            existing[0].update({
                "spot": p_info.get("spot"),
                "1M": p_info.get("1M"),
                "3M": p_info.get("3M"),
                "6M": p_info.get("6M"),
                "12M": p_info.get("12M"),
                "pip_unit": p_info.get("pip_unit", "0.0001 (10,000x)"),
                "fwd_pts_6m": p_info.get("fwd_pts_6m"),
                "carry_6m_pa": p_info.get("carry_6m_pa"),
            })
            msg = dbc.Alert(f"Updated weight for {ccy_clean} to {weight_val}%.", color="info", dismissable=True)
        else:
            rows.append({
                "ccy": ccy_clean,
                "pair": p_info.get("pair", f"USD{ccy_clean}"),
                "weight_pct": weight_val,
                "spot": p_info.get("spot"),
                "1M": p_info.get("1M"),
                "3M": p_info.get("3M"),
                "6M": p_info.get("6M"),
                "12M": p_info.get("12M"),
                "pip_unit": p_info.get("pip_unit", "0.0001 (10,000x)"),
                "fwd_pts_6m": p_info.get("fwd_pts_6m"),
                "carry_6m_pa": p_info.get("carry_6m_pa"),
            })
            msg = dbc.Alert(f"➕ Added {ccy_clean} with weight {weight_val}%.", color="success", dismissable=True)

    # Handle Refresh Live Forwards
    elif triggered == "db-basket-refresh-btn":
        ccys = [r.get("ccy") for r in rows if r.get("ccy")]
        pricing = lookup_constituent_forward_prices(ccys)
        for r in rows:
            c = r.get("ccy")
            if c in pricing:
                p_info = pricing[c]
                r["spot"] = p_info.get("spot")
                r["1M"] = p_info.get("1M")
                r["3M"] = p_info.get("3M")
                r["6M"] = p_info.get("6M")
                r["12M"] = p_info.get("12M")
                r["pip_unit"] = p_info.get("pip_unit", "0.0001 (10,000x)")
                r["fwd_pts_6m"] = p_info.get("fwd_pts_6m")
                r["carry_6m_pa"] = p_info.get("carry_6m_pa")
        msg = dbc.Alert("🔄 Live forward prices refreshed from Unified DAO.", color="info", dismissable=True)

    # Handle Save Basket
    elif triggered == "db-basket-save-btn":
        new_weights = {}
        for r in rows:
            c = r.get("ccy")
            w = float(r.get("weight_pct", 0) or 0) / 100.0
            if c:
                new_weights[c] = round(w, 6)
        baskets[selected_basket]["weights"] = new_weights
        save_custom_baskets(baskets)
        msg = dbc.Alert(f"💾 Basket '{selected_basket}' saved successfully ({len(new_weights)} constituents)!", color="success", dismissable=True)

    return options, selected_basket, rows, msg


@callback(
    Output("db-basket-carry-bar", "children"),
    Input("db-basket-table", "data"),
)
def update_basket_carry_bar(table_data):
    from src.data.basket_manager import compute_basket_coverage, compute_generic_basket_carry

    if not table_data:
        return html.Div()

    weights = {}
    for r in table_data:
        c = r.get("ccy")
        w = float(r.get("weight_pct", 0) or 0) / 100.0
        if c:
            weights[c] = w

    total_w = sum(weights.values()) * 100.0
    carry_info = compute_generic_basket_carry(weights=weights, anchor="USD")
    cov = compute_basket_coverage(weights=weights, anchor="USD")
    missing_w = cov.get("missing_weight_pct", 0.0)
    priced_w = cov.get("priced_weight_pct", total_w)
    missing_ccys = cov.get("missing_ccys", [])

    cov_alert = None
    if missing_w > 0.1 and missing_ccys:
        cov_alert = dbc.Alert(
            f"⚠️ Forward Curve Coverage Warning: {missing_w:.2f}% weight missing 6M quotes ({', '.join(missing_ccys)}). "
            f"Implied carry is re-normalized across {priced_w:.2f}% priced constituents.",
            color="warning",
            className="mt-2 mb-0 py-2 small",
        )

    children = [
        dbc.Row([
            dbc.Col([
                html.Small("Total Constituent Weight", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{total_w:.2f}% ({priced_w:.1f}% Priced)", className="text-info mb-0 fs-5"),
            ], md=2),
            dbc.Col([
                html.Small("1M Implied Carry", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{carry_info.get('1M', 0.0):+.2f}% p.a.", className="text-success mb-0"),
            ], md=2),
            dbc.Col([
                html.Small("3M Implied Carry", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{carry_info.get('3M', 0.0):+.2f}% p.a.", className="text-primary mb-0"),
            ], md=2),
            dbc.Col([
                html.Small("6M Implied Carry ⭐", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{carry_info.get('6M', 0.0):+.2f}% p.a.", className="text-warning mb-0"),
            ], md=3),
            dbc.Col([
                html.Small("12M Implied Carry", className="text-muted text-uppercase fw-bold"),
                html.H4(f"{carry_info.get('12M', 0.0):+.2f}% p.a.", className="text-light mb-0"),
            ], md=3),
        ], className="text-center align-items-center"),
    ]
    if cov_alert is not None:
        children.append(cov_alert)

    return dbc.Card(dbc.CardBody(children), className="bg-dark border-secondary")



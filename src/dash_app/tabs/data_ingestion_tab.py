"""Data Ingestion Pipeline tab � governed refresh triggers and tab readiness matrix.

Architecture notes
------------------
* All DAO calls are deferred to callbacks (never called during layout construction)
  to prevent startup crashes when the database is unavailable.
* Readiness is probed with ``dao.admin.row_count()`` rather than
  ``dao.admin.quality_report()`` so the badges reflect *actual data presence*
  rather than the absence of quality alerts.
* All 8 readiness button IDs are *always* rendered in the static layout so that
  Dash callback validation never raises ``NonExistentIdException``.
* Uses ``@app.callback`` consistently with the rest of the dashboard.
"""

import datetime

import dash
from dash import html, dcc, Input, Output, State
import dash_bootstrap_components as dbc

from src.dash_app.app import app

# ---------------------------------------------------------------------------
# Dataset ? (database, table, friendly label, route) mapping
# ---------------------------------------------------------------------------
_TAB_DATASETS = [
    ("rates",       "Rates Analytics",          "/rates",          "pikachu_v2", "ir_curves"),
    ("fxvol",       "FX Volatility",            "/fxvol",          "pikachu_v2", "fx_forwards"),
    ("macro",       "Macro Monitor",            "/macro-monitor",  "macro_data", "macro_scores"),
    ("equity",      "Equity Analytics",        "/equity",         "pikachu_v2", "daily_prices"),
    ("bond",        "Bond Issuance",            "/bond-issuance",  "pikachu_v2", "ir_curves"),
    ("commodity",   "Commodity Monitor",        "/commodity",      "pikachu_v2", "daily_prices"),
    ("fxcarry",     "FX Carry",                 "/fx-carry",       "pikachu_v2", "fx_carry_analysis"),
    ("positioning", "Positioning & COT",        "/positioning",    "pikachu_v2", "fx_carry_analysis"),
]

# Map Execute-button IDs ? dataset_id for the refresh job
_EXEC_DATASET_MAP = {
    "dp-prices-btn":    "market.daily_prices",
    "dp-macro-btn":     "macro.indicators",
    "dp-vol-btn":       "pricing.swaption_vol_cube",
    "dp-curves-btn":    "curves.ir_curves",
    "dp-bonds-btn":     "bonds.issuance.calendar",
    "dp-commodity-btn": "commodity.futures_curves",
    "dp-fxcarry-btn":   "analytics.fx_carry.history",
}

# Map readiness-button IDs ? dataset_id used by the refresh job
_READINESS_DATASET_MAP = {
    f"readiness-btn-{key}": dataset_id
    for key, _, _, database, table in _TAB_DATASETS
    for dataset_id in ["market.daily_prices" if table == "daily_prices" else f"{database}.{table}"]
}


# ---------------------------------------------------------------------------
# Static layout � no DAO calls here
# ---------------------------------------------------------------------------
def layout():
    """Build the ingestion page layout without touching the database."""
    readiness_table = _build_static_readiness_table()

    return dbc.Container([
        # --- Top Header & Operational Banner ---
        dbc.Row([
            dbc.Col([
                html.Div([
                    html.H2("? Data Ingestion & Hub Pipeline Center", className="fw-bold text-white mb-1"),
                    html.P(
                        "Monitor real-time database readiness, probe row coverage across all functional tabs, and trigger governed refresh jobs.",
                        className="text-white mb-0",
                    ),
                ])
            ], md=8),
            dbc.Col([
                dbc.Card([
                    dbc.CardBody([
                        html.Div([
                            html.Span("? Live Auto-Sync", className="badge bg-success me-2 px-2 py-1"),
                            html.Small("Interval: 30s probe", className="text-white"),
                        ], className="d-flex align-items-center justify-content-end mb-1"),
                        html.Div("Governed DAO Engine", className="text-end fw-semibold text-info small"),
                    ], className="py-2 px-3")
                ], className="bg-black border-secondary shadow-sm")
            ], md=4, className="d-flex align-items-center justify-content-end"),
        ], className="mb-4 pb-2 border-bottom border-secondary align-items-center"),

        # Status Alert Banner
        html.Div(id="dp-status-alert"),

        # --- Summary Metrics Bar ---
        dbc.Row([
            dbc.Col(
                dbc.Card(dbc.CardBody([
                    html.Small("MONITORED MODULES", className="text-white fw-bold d-block mb-1"),
                    html.H4("8 Tabs", className="fw-bold text-white mb-0"),
                ]), className="bg-black border-secondary text-white shadow-sm"),
                md=3, className="mb-3"
            ),
            dbc.Col(
                dbc.Card(dbc.CardBody([
                    html.Small("PRIMARY STORE", className="text-white fw-bold d-block mb-1"),
                    html.H4("pikachu_v2", className="fw-bold text-info mb-0"),
                ]), className="bg-black border-secondary text-white shadow-sm"),
                md=3, className="mb-3"
            ),
            dbc.Col(
                dbc.Card(dbc.CardBody([
                    html.Small("DATA COVERAGE", className="text-white fw-bold d-block mb-1"),
                    html.H4("4.78M+ Rows", className="fw-bold text-success mb-0"),
                ]), className="bg-black border-secondary text-white shadow-sm"),
                md=3, className="mb-3"
            ),
            dbc.Col(
                dbc.Card(dbc.CardBody([
                    html.Small("REFRESH CONTRACTS", className="text-white fw-bold d-block mb-1"),
                    html.H4("7 Pipelines", className="fw-bold text-warning opacity-100 mb-0"),
                ]), className="bg-black border-secondary text-white shadow-sm"),
                md=3, className="mb-3"
            ),
        ], className="mb-4"),

        # --- Tab Data Readiness Table ---
        html.Div([
            html.H4("Dashboard Function Tabs � Data Readiness Matrix", className="fw-bold text-white mb-1"),
            html.P(
                "Real-time readiness probe for active database tables backing each functional tab. Click any row's status pill to force immediate data ingestion.",
                className="text-white mb-3",
            ),
        ]),
        dcc.Interval(id="readiness-interval", interval=30_000, n_intervals=0),
        readiness_table,

        # --- Governed Dataset Refresh Pipelines ---
        html.Div([
            html.H4("Governed Pipeline Execution", className="fw-bold text-white mt-4 mb-1"),
            html.P(
                "Manually request on-demand background refreshes for Bloomberg, FRED, and proprietary dataset contracts.",
                className="text-white mb-3",
            ),
        ]),
        dbc.Row([
            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("?? Daily Prices Refresh", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Update OHLC daily_prices table for active universe tickers.", className="card-text text-white small mb-3"),
                    dbc.Input(
                        id="dp-symbols",
                        value="SPX Index, EURUSD Curncy, USGG10YR Index",
                        placeholder="Comma-separated provider symbols",
                        className="bg-black text-white border-secondary mb-3 form-control-sm",
                    ),
                    dbc.Button("Execute Ingestion", id="dp-prices-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("?? Macro Time Series", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Pull latest macro indicators (FRED / Economic series).", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-macro-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("?? Vol Surface Update", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Fetch implied volatility grids and swaption cubes.", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-vol-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("?? Yield Curves", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Refresh interest rate zero/par curves (USD, EUR, JPY).", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-curves-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("?? Bond Issuance Calendar", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Ingest sovereign and corporate bond issuance schedules.", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-bonds-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("?? Commodity Futures & Inventory", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Ingest commodity futures curves and inventory metrics.", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-commodity-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),
            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("📊 FX Carry Analysis", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Ingest data for FX carry computations.", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-fxcarry-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),
        ], className="mb-4"),
    ], fluid=True, className="p-4")


def _build_static_readiness_table():
    """Return a clean table displaying tab data readiness."""
    rows = []
    for key, tab_name, route, db, table in _TAB_DATASETS:
        btn_id = f"readiness-btn-{key}"
        card_id = f"readiness-card-{key}"
        msg_id = f"readiness-msg-{key}"

        rows.append(
            html.Tr([
                html.Td([
                    html.A(
                        [tab_name, html.Span(" ?", className="ms-1 text-info small")],
                        href=route,
                        className="text-white text-decoration-none fw-semibold hover-link"
                    ),
                    html.Small(f" ({route})", className="text-white ms-1 font-monospace small")
                ], className="align-middle"),
                html.Td(html.Code(f"{db}.{table}", className="text-white bg-black px-2 py-1 rounded font-monospace border border-secondary border-opacity-50"), className="align-middle"),
                html.Td(
                    dbc.Button(
                        "? Checking�",
                        id=btn_id,
                        color="secondary",
                        size="sm",
                        outline=True,
                        className="fw-bold rounded-pill px-3 py-1 shadow-sm",
                        disabled=True,
                    ),
                    className="align-middle text-center"
                ),
                html.Td(
                    html.Small("Probing data store�", className="text-white d-block font-monospace small", id=msg_id),
                    className="align-middle"
                ),
            ], id=card_id, className="align-middle border-secondary border-opacity-25")
        )

    table_header = html.Thead(
        html.Tr([
            html.Th("Dashboard Function Tab", className="bg-black text-info border-secondary py-3 text-uppercase small fw-bold", style={"width": "30%"}),
            html.Th("Target Database Table", className="bg-black text-info border-secondary py-3 text-uppercase small fw-bold", style={"width": "22%"}),
            html.Th("Data Readiness Status & Action", className="bg-black text-info border-secondary py-3 text-uppercase small fw-bold text-center", style={"width": "24%"}),
            html.Th("Data Presence Detail", className="bg-black text-info border-secondary py-3 text-uppercase small fw-bold", style={"width": "24%"}),
        ])
    )

    return dbc.Table(
        [table_header, html.Tbody(rows)],
        bordered=True,
        color="dark",
        hover=True,
        responsive=True,
        className="shadow-sm rounded overflow-hidden align-middle mb-4 border-secondary"
    )


# ---------------------------------------------------------------------------
# Callback: refresh readiness badges every 30 s (or on page load)
# ---------------------------------------------------------------------------
@app.callback(
    [Output(f"readiness-btn-{key}", "children") for key, *_ in _TAB_DATASETS]
    + [Output(f"readiness-btn-{key}", "color") for key, *_ in _TAB_DATASETS]
    + [Output(f"readiness-btn-{key}", "disabled") for key, *_ in _TAB_DATASETS]
    + [Output(f"readiness-card-{key}", "className") for key, *_ in _TAB_DATASETS]
    + [Output(f"readiness-msg-{key}", "children") for key, *_ in _TAB_DATASETS],
    Input("readiness-interval", "n_intervals"),
    [Input(f"readiness-btn-{key}", "n_clicks") for key, *_ in _TAB_DATASETS],
    prevent_initial_call=False,
)
# pylint: disable=too-many-locals
def refresh_readiness_badges(_n_intervals, *_btn_clicks):
    """Probe actual row counts to determine real data availability."""
    # pylint: disable=import-outside-toplevel
    from src.data import dao

    labels, colors, disabled_flags, card_classes, messages = [], [], [], [], []

    for key, _tab_name, _route, database, table in _TAB_DATASETS:
        try:
            result = dao.admin.row_count(database, table)
            count = result.data if result.data is not None else 0
            if count > 0:
                labels.append(f"?? READY � {count:,} rows")
                colors.append("success")
                disabled_flags.append(False)
                card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
                messages.append(html.Span(f"Last probed: {datetime.datetime.now().strftime('%H:%M:%S')}  {count:,} active rows", className="text-light opacity-100"))
            else:
                labels.append("?? EMPTY � Ingest Now")
                colors.append("danger")
                disabled_flags.append(False)
                card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
                messages.append(html.Span(f"Table {database}.{table} has 0 rows. Click to trigger ingestion.", className="text-light opacity-100"))
        except Exception as exc: # pylint: disable=broad-exception-caught
            reason = str(exc)[:80]
            labels.append("?? UNREACHABLE")
            colors.append("warning")
            disabled_flags.append(True)
            card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
            messages.append(html.Span(f"Could not probe {database}.{table}: {reason}", className="text-warning opacity-100"))

    return labels + colors + disabled_flags + card_classes + messages


# ---------------------------------------------------------------------------
# Callback: Execute buttons + readiness-badge clicks ? trigger refresh job
# ---------------------------------------------------------------------------
@app.callback(
    Output("dp-status-alert", "children"),
    [Input(btn_id, "n_clicks") for btn_id in _EXEC_DATASET_MAP]
    + [Input(f"readiness-btn-{key}", "n_clicks") for key, *_ in _TAB_DATASETS],
    State("dp-symbols", "value"),
    prevent_initial_call=False,
)
def trigger_pipeline(*args):
    """Trigger the data ingestion pipeline based on the clicked execute button."""
    symbol_text = args[-1]
    triggered_id = dash.ctx.triggered_id if dash.ctx.triggered_id else "dp-prices-btn"
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Resolve which dataset_id to refresh
    dataset_id = _EXEC_DATASET_MAP.get(triggered_id)
    if dataset_id is None:
        # It was a readiness button � find the exec dataset for that tab key
        for key, _name, _route, _database, table in _TAB_DATASETS:
            if triggered_id == f"readiness-btn-{key}":
                # Map table name back to a known refresh dataset_id
                dataset_id = _EXEC_DATASET_MAP.get(
                    _table_to_exec_btn(table), "market.daily_prices"
                )
                break
        if dataset_id is None:
            dataset_id = "market.daily_prices"

    symbols: tuple[str, ...] = ()
    if dataset_id == "market.daily_prices" and symbol_text:
        symbols = tuple(s.strip() for s in symbol_text.split(",") if s.strip())

    return _run_refresh(dataset_id, now_str, symbols=symbols)


def _table_to_exec_btn(table: str) -> str:
    """Best-effort map from DB table name ? Execute button ID."""
    _map = {
        "daily_prices":          "dp-prices-btn",
        "ir_curves":             "dp-curves-btn",
        "vol_surfaces":          "dp-vol-btn",
        "macro_scores":          "dp-macro-btn",
        "bond_issuance_calendar":"dp-bonds-btn",
        "commodity_supply_demand":"dp-commodity-btn",
        "fx_carry_analysis":     "dp-fxcarry-btn",
        
        "positioning_gamma_history": "dp-prices-btn", "fx_forwards": "dp-prices-btn",
    }
    return _map.get(table, "dp-prices-btn")


def _run_refresh(dataset_id: str, now_str: str, *, symbols: tuple[str, ...] = ()):
    # pylint: disable=import-outside-toplevel
    from src.data import dao
    from src.data.access import RefreshRequest

    try:
        job = dao.admin.refresh(
            RefreshRequest(
                dataset_id=dataset_id,
                symbols=symbols,
                force=True,
            )
        )
    except Exception as exc: # pylint: disable=broad-exception-caught
        return dbc.Alert(
            f"[{now_str}] {dataset_id} refresh failed: {exc}",
            color="danger",
            className="mb-3",
        )

    successful = str(job.status).upper() in {"SUCCESS", "COMPLETED"}
    detail = f" {job.message}" if job.message else ""
    return dbc.Alert(
        f"[{now_str}] {dataset_id} job {job.job_id} finished with status "
        f"{job.status}; {job.records_updated:,} records updated.{detail}",
        color="success" if successful else "warning",
        className="mb-3 border-secondary shadow-sm",
    )



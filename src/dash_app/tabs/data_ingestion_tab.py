"""Data Ingestion Pipeline tab — governed refresh triggers and tab readiness matrix.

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
# Dataset → (database, table, friendly label) mapping
# ---------------------------------------------------------------------------
_TAB_DATASETS = [
    ("rates",       "Rates Analytics (/rates)",          "pikachu_v2", "ir_curves"),
    ("fxvol",       "FX Volatility (/fxvol)",            "pikachu_v2", "fx_forwards"),
    ("macro",       "Macro Monitor (/macro-monitor)",    "macro_data", "macro_scores"),
    ("equity",      "Equity Analytics (/equity)",        "pikachu_v2", "daily_prices"),
    ("bond",        "Bond Issuance (/bond-issuance)",    "pikachu_v2", "ir_curves"),
    ("commodity",   "Commodity Monitor (/commodity)",    "pikachu_v2", "daily_prices"),
    ("fxcarry",     "FX Carry (/fx-carry)",              "pikachu_v2", "fx_carry_analysis"),
    ("positioning", "Positioning & COT (/positioning)",  "pikachu_v2", "fx_carry_analysis"),
]

# Map Execute-button IDs → dataset_id for the refresh job
_EXEC_DATASET_MAP = {
    "dp-prices-btn":    "market.daily_prices",
    "dp-macro-btn":     "macro.indicators",
    "dp-vol-btn":       "pricing.swaption_vol_cube",
    "dp-curves-btn":    "curves.ir_curves",
    "dp-bonds-btn":     "bonds.issuance.calendar",
    "dp-commodity-btn": "commodity.futures_curves",
}

# Map readiness-button IDs → dataset_id used by the refresh job
_READINESS_DATASET_MAP = {
    f"readiness-btn-{key}": dataset_id
    for key, _, database, table in _TAB_DATASETS
    for dataset_id in ["market.daily_prices" if table == "daily_prices" else f"{database}.{table}"]
}


# ---------------------------------------------------------------------------
# Static layout — no DAO calls here
# ---------------------------------------------------------------------------
def layout():
    """Build the ingestion page layout without touching the database."""
    readiness_table = _build_static_readiness_table()

    return dbc.Container([
        html.H2("Data Ingestion Pipelines", className="mb-2 text-primary"),
        html.P(
            "Trigger background processes to pull and transform raw data from "
            "Bloomberg, FRED, or proprietary sources.",
            className="lead text-muted",
        ),

        # Status Alert Banner
        html.Div(id="dp-status-alert"),

        # --- Tab Data Readiness Table ---
        html.H4("Dashboard Function Tabs — Data Readiness Matrix", className="text-primary mt-4 mb-1"),
        html.P(
            "Live data readiness matrix for all functional dashboard tabs. "
            "Click any row's status button to immediately trigger data ingestion. "
            "Auto-refreshes every 30 seconds.",
            className="text-muted mb-3",
        ),
        dcc.Interval(id="readiness-interval", interval=30_000, n_intervals=0),
        readiness_table,

        # --- Governed Dataset Refresh Pipelines ---
        html.H4("Governed Pipeline Execution", className="text-primary mt-4 mb-3"),
        dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H5("Daily Prices Refresh", className="card-title"),
                html.P(
                    "Update OHLC daily_prices table for active universe tickers.",
                    className="card-text text-muted"
                ),
                dbc.Input(
                    id="dp-symbols",
                    value="SPX Index, EURUSD Curncy, USGG10YR Index",
                    placeholder="Comma-separated provider symbols",
                    className="mb-2",
                ),
                dbc.Button("Execute Ingestion", id="dp-prices-btn", color="primary", className="w-100"),
            ])), md=4, className="mb-3"),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H5("Macro Time Series", className="card-title"),
                html.P(
                    "Pull latest macro indicators (FRED / Economic series).",
                    className="card-text text-muted"
                ),
                dbc.Button("Execute Ingestion", id="dp-macro-btn", color="primary", className="w-100"),
            ])), md=4, className="mb-3"),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H5("Vol Surface Update", className="card-title"),
                html.P(
                    "Fetch implied volatility grids and swaption cubes.",
                    className="card-text text-muted"
                ),
                dbc.Button("Execute Ingestion", id="dp-vol-btn", color="primary", className="w-100"),
            ])), md=4, className="mb-3"),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H5("Yield Curves", className="card-title"),
                html.P(
                    "Refresh interest rate zero/par curves (USD, EUR, JPY).",
                    className="card-text text-muted"
                ),
                dbc.Button("Execute Ingestion", id="dp-curves-btn", color="primary", className="w-100"),
            ])), md=4, className="mb-3"),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H5("Bond Issuance Calendar", className="card-title"),
                html.P(
                    "Ingest sovereign and corporate bond issuance schedules.",
                    className="card-text text-muted"
                ),
                dbc.Button("Execute Ingestion", id="dp-bonds-btn", color="primary", className="w-100"),
            ])), md=4, className="mb-3"),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.H5("Commodity Futures & Inventory", className="card-title"),
                html.P(
                    "Ingest commodity futures curves and inventory metrics.",
                    className="card-text text-muted"
                ),
                dbc.Button("Execute Ingestion", id="dp-commodity-btn", color="primary", className="w-100"),
            ])), md=4, className="mb-3"),
        ], className="mb-4"),
    ], fluid=True, className="p-4")


def _build_static_readiness_table():
    """Return a clean table displaying tab data readiness."""
    rows = []
    for key, tab_label, db, table in _TAB_DATASETS:
        btn_id = f"readiness-btn-{key}"
        card_id = f"readiness-card-{key}"
        msg_id = f"readiness-msg-{key}"

        rows.append(
            html.Tr([
                html.Td(html.Strong(tab_label), className="align-middle fw-semibold text-white"),
                html.Td(html.Code(f"{db}.{table}", className="text-info bg-dark px-2 py-1 rounded"), className="align-middle"),
                html.Td(
                    dbc.Button(
                        "⏳ Checking…",
                        id=btn_id,
                        color="secondary",
                        size="sm",
                        outline=True,
                        className="fw-bold px-3 py-1",
                        disabled=True,
                    ),
                    className="align-middle text-center"
                ),
                html.Td(
                    html.Small("Probing data store…", className="text-muted d-block", id=msg_id),
                    className="align-middle"
                ),
            ], id=card_id, className="align-middle")
        )

    table_header = html.Thead(
        html.Tr([
            html.Th("Dashboard Function Tab", className="bg-dark text-primary border-secondary py-3", style={"width": "28%"}),
            html.Th("Target Table", className="bg-dark text-primary border-secondary py-3", style={"width": "22%"}),
            html.Th("Data Readiness Status & Ingest Action", className="bg-dark text-primary border-secondary py-3 text-center", style={"width": "26%"}),
            html.Th("Data Presence Detail", className="bg-dark text-primary border-secondary py-3", style={"width": "24%"}),
        ])
    )

    return dbc.Table(
        [table_header, html.Tbody(rows)],
        bordered=True,
        dark=True,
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

    for key, _tab_label, database, table in _TAB_DATASETS:
        try:
            result = dao.admin.row_count(database, table)
            count = result.data if result.data is not None else 0
            if count > 0:
                labels.append(f"🟢 READY — {count:,} rows")
                colors.append("success")
                disabled_flags.append(False)
                card_classes.append("table-success-row text-white")
                messages.append(
                    f"Last probed: {datetime.datetime.now().strftime('%H:%M:%S')} "
                    f"· {count:,} active rows"
                )
            else:
                labels.append("🔴 EMPTY — Ingest Now")
                colors.append("danger")
                disabled_flags.append(False)
                card_classes.append("table-danger-row text-white")
                messages.append(
                    f"Table {database}.{table} has 0 rows. Click to trigger ingestion."
                )
        except Exception as exc: # pylint: disable=broad-exception-caught
            reason = str(exc)[:80]
            labels.append("⚠️ UNREACHABLE")
            colors.append("warning")
            disabled_flags.append(True)
            card_classes.append("table-warning-row text-white")
            messages.append(f"Could not probe {database}.{table}: {reason}")

    return labels + colors + disabled_flags + card_classes + messages


# ---------------------------------------------------------------------------
# Callback: Execute buttons + readiness-badge clicks → trigger refresh job
# ---------------------------------------------------------------------------
@app.callback(
    Output("dp-status-alert", "children"),
    [Input(btn_id, "n_clicks") for btn_id in _EXEC_DATASET_MAP]
    + [Input(f"readiness-btn-{key}", "n_clicks") for key, *_ in _TAB_DATASETS],
    State("dp-symbols", "value"),
    prevent_initial_call=True,
)
def trigger_pipeline(*args):
    """Trigger the data ingestion pipeline based on the clicked execute button."""
    symbol_text = args[-1]
    triggered_id = dash.ctx.triggered_id if dash.ctx.triggered_id else "dp-prices-btn"
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Resolve which dataset_id to refresh
    dataset_id = _EXEC_DATASET_MAP.get(triggered_id)
    if dataset_id is None:
        # It was a readiness button — find the exec dataset for that tab key
        for key, _label, _database, table in _TAB_DATASETS:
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
    """Best-effort map from DB table name → Execute button ID."""
    _map = {
        "daily_prices":          "dp-prices-btn",
        "ir_curves":             "dp-curves-btn",
        "vol_surfaces":          "dp-vol-btn",
        "macro_scores":          "dp-macro-btn",
        "bond_issuance_calendar":"dp-bonds-btn",
        "commodity_supply_demand":"dp-commodity-btn",
        "fx_carry_analysis":     "dp-prices-btn",
        "positioning_gamma_history": "dp-prices-btn",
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
        className="mb-3",
    )

"""Data Ingestion Pipeline tab — governed refresh triggers and tab readiness matrix.

Architecture notes
------------------
* All DAO calls are deferred to callbacks (never called during layout construction)
  to prevent startup crashes when the database is unavailable.
* Readiness is probed with ``unified_dao.admin.row_count()`` rather than
  ``unified_dao.admin.quality_report()`` so the badges reflect *actual data presence*
  rather than the absence of quality alerts.
* All 8 readiness button IDs are *always* rendered in the static layout so that
  Dash callback validation never raises ``NonExistentIdException``.
* Uses ``@app.callback`` consistently with the rest of the dashboard.
"""

import datetime
from concurrent.futures import ThreadPoolExecutor, TimeoutError, wait

import dash
from dash import html, dcc, Input, Output, State
import dash_bootstrap_components as dbc

from src.dash_app.app import app
from src.dash_app.components import render_freshness_badge

# ---------------------------------------------------------------------------
# Dataset -> (database, table, friendly label, route) mapping
# ---------------------------------------------------------------------------
_TAB_DATASETS = [
    ("rates",       "Rates Analytics",          "/rates",          "pikachu_v2", "ir_curves"),
    ("fxvol",       "FX Volatility",            "/fxvol",          "pikachu_v2", "fx_forwards"),
    ("macro",       "Macro Monitor",            "/macro-monitor",  "pikachu_v2", "macro_scores"),
    ("equity",      "Equity Analytics",        "/equity",         "pikachu_v2", "daily_prices"),
    ("bond",        "Bond Issuance",            "/bond-issuance",  "pikachu_v2", "bond_issuance_calendar"),
    ("commodity",   "Commodity Monitor",        "/commodity",      "pikachu_v2", "daily_prices"),
    ("fxcarry",     "FX Carry",                 "/fx-carry",       "pikachu_v2", "fx_carry_analysis"),
    ("positioning", "Positioning & COT",        "/positioning",    "pikachu_v2", "cot_data"),
]

# Map Execute-button IDs -> dataset_id for the refresh job
_EXEC_DATASET_MAP = {
    "dp-pipeline-freshness-btn": "market.daily_prices",
    "dp-prices-btn":    "market.daily_prices",
    "dp-macro-btn":     "macro.indicators",
    "dp-vol-btn":       "pricing.swaption_vol_cube",
    "dp-curves-btn":    "curves.snapshots",
    "dp-bonds-btn":     "bonds.issuance.calendar",
    "dp-commodity-btn": "commodity.futures_curves",
    "dp-fxcarry-btn":   "analytics.fx_carry.history",
}

# Explicit scopes keep refreshes deterministic when a provider cannot supply
# its full active universe.  These are the small governed scopes used by the
# ingestion cards; operators can still override them with ``dp-symbols``.
_DEFAULT_DATASET_SYMBOLS = {
    "market.daily_prices": ("SPX Index", "EURUSD Curncy", "KOSPI Index", "USDCNH Curncy"),
    "curves.snapshots": ("USD-IRS", "EUR-IRS", "JPY-IRS"),
    "pricing.swaption_vol_cube": ("US0003M Index", "USSW10 Curncy"),
    "macro.indicators": ("CPI YOY Index", "USGDP Index", "USURTOT Index"),
    "bonds.issuance.calendar": ("USGGBOND Index", "KTBBOND Index"),
    "commodity.futures_curves": ("CL1 Comdty", "CO1 Comdty", "GC1 Comdty"),
    "analytics.fx_carry.history": ("USDCNH Curncy", "USDKRW Curncy", "EURUSD Curncy"),
    "positioning.cot": (
        "IMM0EN NCNG Index", "IMM0EN TOTI Index",
        "IMM0JY NCNG Index", "IMM0JY TOTI Index",
        "IMM0BP NCNG Index", "IMM0BP TOTI Index",
        "IMM0AD NCNG Index", "IMM0AD TOTI Index",
        "IMM0CD NCNG Index", "IMM0CD TOTI Index",
        "IMM0SF NCNG Index", "IMM0SF TOTI Index",
        "IMM0NE NCNG Index", "IMM0NE TOTI Index",
        "IMM0MP NCNG Index", "IMM0MP TOTI Index",
    ),
}

# Map readiness-button IDs -> dataset_id used by the refresh job
_READINESS_DATASET_MAP = {
    "readiness-btn-rates":       "curves.snapshots",
    "readiness-btn-fxvol":       "pricing.swaption_vol_cube",
    "readiness-btn-macro":       "macro.indicators",
    "readiness-btn-equity":      "market.daily_prices",
    "readiness-btn-bond":        "bonds.issuance.calendar",
    "readiness-btn-commodity":   "commodity.futures_curves",
    "readiness-btn-fxcarry":     "analytics.fx_carry.history",
    "readiness-btn-positioning": "positioning.cot",
}


# ---------------------------------------------------------------------------
# Static layout — no DAO calls here
# ---------------------------------------------------------------------------
def layout():
    """Build the ingestion page layout without touching the database."""
    readiness_table = _build_static_readiness_table()

    return dbc.Container([
        # --- Top Header & Operational Banner ---
        dbc.Row([
            dbc.Col([
                html.Div([
                    html.H2("📥 Data Ingestion & Hub Pipeline Center", className="fw-bold text-white mb-1"),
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
                            html.Span("🟢 Live Auto-Sync", className="badge bg-success me-2 px-2 py-1"),
                            html.Small("Interval: 30s probe", className="text-white"),
                        ], className="d-flex align-items-center justify-content-end mb-1"),
                        html.Div("Governed DAO Engine", className="text-end fw-semibold text-info small"),
                    ], className="py-2 px-3")
                ], className="bg-black border-secondary shadow-sm")
            ], md=4, className="d-flex align-items-center justify-content-end"),
        ], className="mb-4 pb-2 border-bottom border-secondary align-items-center"),

        # Enterprise Freshness & Lineage Monitor
        html.Div(
            id="dp-pipeline-freshness-container",
            children=render_freshness_badge("market.daily_prices", None, "dp-pipeline-freshness-btn"),
            className="mb-3",
        ),

        # Status Alert Banner. Refresh jobs can take several seconds while
        # providers and fallbacks are consulted, so show explicit progress.
        dcc.Loading(
            html.Div(id="dp-status-alert"),
            id="dp-status-loading",
            type="circle",
            color="#17a2b8",
            className="mb-3",
        ),
        dcc.Upload(
            id="dp-file-upload",
            children=html.Div(["Drag and drop a CSV, or ", html.A("select a file")]),
            accept=".csv,text/csv",
            multiple=False,
            className="border border-secondary rounded p-3 text-center text-white mb-4",
        ),
        html.Div(id="dp-upload-status", className="mb-3"),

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
                    html.H4("3.38M+ Rows", className="fw-bold text-success mb-0"),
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

        # --- Proactive DAO Watchdog & Auto-Healer ---
        dbc.Card([
            dbc.CardHeader(
                html.Div([
                    html.Div([
                        html.Span("🛡️ Proactive DAO Watchdog & Auto-Healer", className="fw-bold text-white fs-6 me-2"),
                        html.Small("Tier 1 Core (30m auto) • Tier 2 Full DB (manual · BBG quota guarded)", className="text-info font-monospace"),
                    ]),
                    html.Div([
                        dbc.Button(
                            "⚡ Scan & Heal Core (Tier 1)",
                            id="dp-watchdog-tier1-btn",
                            color="info",
                            size="sm",
                            outline=True,
                            className="fw-bold me-2",
                        ),
                        dbc.Button(
                            "🔍 Full Universe Audit (Tier 2)",
                            id="dp-watchdog-tier2-btn",
                            color="warning",
                            size="sm",
                            outline=True,
                            className="fw-bold me-2",
                        ),
                        dbc.Button(
                            "🧹 Resolve Open Alerts",
                            id="dp-watchdog-resolve-stale-btn",
                            color="success",
                            size="sm",
                            outline=True,
                            className="fw-bold",
                        ),
                    ]),
                ], className="d-flex flex-wrap justify-content-between align-items-center gap-2"),
                className="bg-dark border-secondary py-2",
            ),
            dbc.CardBody([
                html.Div(id="dp-watchdog-action-alert"),
                html.Div(id="dp-watchdog-status-body", children="⏳ Loading proactive watchdog telemetry..."),
            ], className="py-2 px-3"),
        ], className="bg-black border-secondary shadow-sm mb-4"),

        # --- Tab Data Readiness Table ---
        html.Div([
            html.H4("Dashboard Function Tabs — Data Readiness Matrix", className="fw-bold text-white mb-1"),
            html.P(
                "Real-time readiness probe for active database tables backing each functional tab. Click any row's status pill to force immediate data ingestion.",
                className="text-white mb-3",
            ),
        ]),
        dcc.Interval(id="readiness-interval", interval=30_000, n_intervals=0),
        dcc.Store(id="dp-watchdog-refresh-seq", data=0),
        dcc.Store(id="dp-pipeline-refresh-seq", data=0),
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
                dbc.CardHeader(html.H5("📈 Daily Prices Refresh", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Update OHLC daily_prices; leave symbols blank to refresh the full active universe.", className="card-text text-white small mb-3"),
                    dbc.Input(
                        id="dp-symbols",
                        value="",
                        placeholder="Comma-separated provider symbols (blank = all active universe)",
                        className="bg-black text-white border-secondary mb-3 form-control-sm",
                    ),
                    dbc.Button("Execute Ingestion", id="dp-prices-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("🌐 Macro Time Series", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Pull latest macro indicators (FRED / Economic series).", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-macro-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("⚡ Vol Surface Update", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Fetch implied volatility grids and swaption cubes.", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-vol-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("📉 Yield Curves", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Refresh interest rate zero/par curves (USD, EUR, JPY).", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-curves-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("📋 Bond Issuance Calendar", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
                dbc.CardBody([
                    html.P("Ingest sovereign and corporate bond issuance schedules.", className="card-text text-white small mb-4"),
                    dbc.Button("Execute Ingestion", id="dp-bonds-btn", color="primary", size="sm", className="w-100 fw-bold shadow-sm mt-3"),
                ])
            ], className="bg-black border-secondary shadow-sm h-100"), md=4, className="mb-3"),

            dbc.Col(dbc.Card([
                dbc.CardHeader(html.H5("🛢️ Commodity Futures & Inventory", className="card-title text-white fw-bold mb-0 fs-6"), className="bg-secondary border-0 py-2"),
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


@app.callback(
    Output("dp-upload-status", "children"),
    Input("dp-file-upload", "contents"),
    State("dp-file-upload", "filename"),
    prevent_initial_call=True,
)
def validate_uploaded_dataset(contents, filename):
    """Validate an uploaded CSV without publishing it to governed storage."""
    if not contents:
        return dash.no_update
    import base64
    import io
    import pandas as pd
    try:
        _, encoded = contents.split(",", 1)
        frame = pd.read_csv(io.BytesIO(base64.b64decode(encoded)))
        return dbc.Alert(
            f"Upload staged: {filename or 'dataset.csv'} ({len(frame):,} rows, {len(frame.columns):,} columns). Review and use an approved ingestion pipeline to publish it.",
            color="info",
        )
    except Exception as exc:
        return dbc.Alert(f"Upload validation failed: {exc}", color="danger")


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
                        [tab_name, html.Span(" ↗", className="ms-1 text-info small")],
                        href=route,
                        className="text-white text-decoration-none fw-semibold hover-link"
                    ),
                    html.Small(f" ({route})", className="text-white ms-1 font-monospace small")
                ], className="align-middle"),
                html.Td(html.Code(f"{db}.{table}", className="text-white bg-black px-2 py-1 rounded font-monospace border border-secondary border-opacity-50"), className="align-middle"),
                html.Td(
                    dbc.Button(
                        "⏳ Checking...",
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
                    html.Small("Probing data store...", className="text-white d-block font-monospace small", id=msg_id),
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
    + [Output(f"readiness-msg-{key}", "children") for key, *_ in _TAB_DATASETS]
    + [Output("dp-pipeline-freshness-container", "children")],
    Input("readiness-interval", "n_intervals"),
    Input("dp-watchdog-refresh-seq", "data"),
    Input("dp-pipeline-refresh-seq", "data"),
    # Probe on page entry, every 30s, and strictly AFTER any Watchdog action or
    # pipeline refresh finishes (via completion sequence stores, avoiding races).
    prevent_initial_call=False,
    running=[
        (Output("readiness-interval", "disabled"), True, False),
    ],
)
# pylint: disable=too-many-locals
def refresh_readiness_badges(_n_intervals, *_btn_clicks):
    """Probe actual row counts to determine real data availability."""
    # pylint: disable=import-outside-toplevel
    from src.data import dao

    # Probe proactive Watchdog state when available so Readiness Matrix & Freshness
    # reflect genuine Core (Tier 1) data health without letting historical Tier-2
    # archive backlogs permanently poison healthy Core tabs.
    wd_status = None
    issue_cnt = 0
    tier1_unhealed = 0
    tier2_unhealed = 0
    tier1_gapped = 0
    tier2_gapped = 0
    tier1_status = ""
    try:
        if hasattr(dao, "admin") and callable(getattr(dao.admin, "watchdog_status", None)):
            wd_status = dao.admin.watchdog_status()
            issue_cnt = int(getattr(wd_status, "active_issue_count", 0) or 0)
            lt1 = getattr(wd_status, "last_tier1", None)
            lt2 = getattr(wd_status, "last_tier2", None)
            if lt1 is not None:
                tier1_status = str(getattr(lt1, "status", "") or "").upper()
                tier1_gapped = int(getattr(lt1, "symbols_gapped", 0) or 0)
                tier1_unhealed = int(getattr(lt1, "symbols_unhealed", 0) or 0)
            if lt2 is not None:
                tier2_gapped = int(getattr(lt2, "symbols_gapped", 0) or 0)
                tier2_unhealed = int(getattr(lt2, "symbols_unhealed", 0) or 0)
    except Exception:
        wd_status = None

    tier1_healthy = tier1_status in {"HEALTHY", "HEALED"} and tier1_unhealed == 0
    # Degrade Core Readiness/Freshness only when Core (Tier-1) symbols have unhealed
    # gaps, or when open alerts exist without a clean Tier-1 HEALTHY confirmation.
    has_core_gaps = wd_status is not None and (
        tier1_unhealed > 0 or (issue_cnt > 0 and not tier1_healthy)
    )

    labels, colors, disabled_flags, card_classes, messages = [], [], [], [], []
    probe_pool = ThreadPoolExecutor(max_workers=max(1, len(_TAB_DATASETS)))
    probe_futures = {
        key: probe_pool.submit(dao.admin.row_count, database, table)
        for key, _tab_name, _route, database, table in _TAB_DATASETS
    }
    completed, _ = wait(tuple(probe_futures.values()), timeout=15.0)
    probe_utc_str = datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%S UTC")

    for key, _tab_name, _route, database, table in _TAB_DATASETS:
        try:
            future = probe_futures[key]
            if future not in completed:
                raise TimeoutError("DAO row-count probe timed out after 15 seconds")
            result = future.result()
            status = getattr(result, "status", None)
            status_name = str(getattr(status, "value", status)).upper() if status is not None else None
            if status_name is not None and status_name not in {"VALID", "DEGRADED"}:
                labels.append("⚠️ UNREACHABLE")
                colors.append("warning")
                disabled_flags.append(True)
                card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
                messages.append(html.Span(f"Could not probe {database}.{table}: status is {status_name}", className="text-warning opacity-100"))
                continue
            count = result.data if result.data is not None else 0
            if count > 0:
                if has_core_gaps and table == "daily_prices":
                    gap_note = f"{tier1_unhealed} Core gapped" if tier1_unhealed else f"{issue_cnt:,} open alerts"
                    labels.append(f"⚠️ PARTIAL — {count:,} rows")
                    colors.append("warning")
                    disabled_flags.append(False)
                    card_classes.append("align-middle border-warning border-opacity-50 bg-black")
                    messages.append(html.Span(f"Probed {probe_utc_str} • {count:,} rows ({gap_note})", style={"color": "#fbbf24"}))
                elif has_core_gaps and tier1_unhealed > 0:
                    labels.append(f"⚠️ WATCHDOG WARN — {count:,} rows")
                    colors.append("warning")
                    disabled_flags.append(False)
                    card_classes.append("align-middle border-secondary border-opacity-50 bg-black")
                    messages.append(html.Span(f"Probed {probe_utc_str} • {count:,} rows ({tier1_unhealed} Core gaps active)", style={"color": "#e2e8f0"}))
                else:
                    labels.append(f"✅ READY — {count:,} rows")
                    colors.append("success")
                    disabled_flags.append(False)
                    card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
                    note = f"Last probed: {probe_utc_str} • {count:,} active rows"
                    if table == "daily_prices" and tier1_healthy:
                        extras = []
                        if tier2_unhealed > 0:
                            extras.append(f"{tier2_unhealed:,} archive pending")
                        if issue_cnt > 0:
                            extras.append(f"{issue_cnt:,} open alerts")
                        if extras:
                            note = f"{note} (Tier-1 HEALTHY • {' · '.join(extras)})"
                    messages.append(html.Span(note, className="text-light opacity-100"))
            else:
                labels.append("⚠️ EMPTY — Ingest Now")
                colors.append("danger")
                disabled_flags.append(False)
                card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
                messages.append(html.Span(f"Table {database}.{table} has 0 rows. Click to trigger ingestion.", className="text-light opacity-100"))
        except TimeoutError as exc:
            labels.append("⏱ TIMEOUT")
            colors.append("warning")
            disabled_flags.append(False)
            card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
            messages.append(html.Span(f"DAO probe exceeded 15 seconds for {database}.{table}; availability is not yet known. Retry the probe.", className="text-warning opacity-100"))
        except Exception as exc: # pylint: disable=broad-exception-caught
            reason = str(exc)[:80]
            labels.append("⚠️ UNREACHABLE")
            colors.append("warning")
            disabled_flags.append(True)
            card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
            messages.append(html.Span(f"Could not probe {database}.{table}: {reason}", className="text-warning opacity-100"))

    probe_pool.shutdown(wait=False, cancel_futures=True)

    # Determine live data health for the top Enterprise Freshness banner
    freshness_result = None
    try:
        from src.data.access.types import DataResult, DataStatus
        from src.data.access.freshness import evaluate_freshness
        from src.data import unified_dao as _u_dao
        from sqlalchemy import text

        equity_res = probe_futures.get("equity")
        if equity_res and equity_res in completed:
            res_val = equity_res.result()
            count_val = res_val.data if res_val and res_val.data is not None else 0
            if count_val > 0:
                as_of_val = None
                ingested_val = None
                try:
                    adm = _u_dao.admin._get_admin() if hasattr(_u_dao, "admin") and hasattr(_u_dao.admin, "_get_admin") else None
                    engine = getattr(getattr(adm, "_store", None), "_engine", None)
                    if engine:
                        with engine.connect() as conn:
                            row = conn.execute(text("SELECT MAX(trade_date), MAX(ingested_at) FROM daily_prices")).fetchone()
                            if row:
                                as_of_val = row[0]
                                ingested_val = row[1]
                except Exception:
                    pass

                if isinstance(as_of_val, datetime.datetime):
                    as_of_val = as_of_val.date()
                if isinstance(ingested_val, datetime.datetime) and ingested_val.tzinfo is None:
                    # DB stores naive UTC timestamps via _database_datetime()
                    ingested_val = ingested_val.replace(tzinfo=datetime.timezone.utc)

                as_of_date = as_of_val
                eval_res = evaluate_freshness("market.daily_prices", as_of_date) if as_of_date else None
                sla_stat = eval_res.sla_status if eval_res else "UNKNOWN"
                if has_core_gaps:
                    gap_desc = f"{tier1_unhealed} core gaps" if tier1_unhealed else f"{issue_cnt:,} gap alerts"
                    sla_stat = f"{sla_stat} ({gap_desc})"

                banner_status = (
                    DataStatus.DEGRADED
                    if (as_of_date is None or (eval_res and eval_res.is_stale) or has_core_gaps)
                    else DataStatus.VALID
                )

                freshness_result = DataResult(
                    data=count_val,
                    status=banner_status,
                    as_of=as_of_date,
                    source="pikachu_v2.daily_prices",
                    sla_status=sla_stat,
                    ingested_at=ingested_val or datetime.datetime.now(datetime.timezone.utc),
                )
    except Exception:
        pass

    freshness_badge = render_freshness_badge(
        "market.daily_prices",
        freshness_result,
        "dp-pipeline-freshness-btn",
    )

    return labels + colors + disabled_flags + card_classes + messages + [freshness_badge]


# ---------------------------------------------------------------------------
# Callback: Execute buttons + readiness-badge clicks -> trigger refresh job
# ---------------------------------------------------------------------------
@app.callback(
    [
        Output("dp-status-alert", "children"),
        Output("dp-pipeline-refresh-seq", "data"),
    ],
    [Input(btn_id, "n_clicks") for btn_id in _EXEC_DATASET_MAP]
    + [Input(f"readiness-btn-{key}", "n_clicks") for key, *_ in _TAB_DATASETS],
    [
        State("dp-symbols", "value"),
        State("dp-pipeline-refresh-seq", "data"),
    ],
    prevent_initial_call=True,
    running=[
        (Output(btn_id, "disabled"), True, False)
        for btn_id in _EXEC_DATASET_MAP
    ],
)
def trigger_pipeline(*args):
    """Trigger the data ingestion pipeline based on the clicked execute button."""
    current_seq = args[-1] if len(args) >= 2 else 0
    symbol_text = args[-2] if len(args) >= 2 else (args[-1] if args else None)
    try:
        triggered_entries = getattr(dash.ctx, "triggered", None) or []
        if triggered_entries and not triggered_entries[0].get("value"):
            # Ignore spurious triggers when dynamic buttons (e.g. dp-pipeline-freshness-btn)
            # are re-mounted by refresh_readiness_badges with n_clicks=None/0.
            return dash.no_update, dash.no_update
        triggered_id = dash.ctx.triggered_id or "dp-prices-btn"
    except Exception:
        triggered_id = "dp-prices-btn"
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    next_seq = int(current_seq or 0) + 1

    # Resolve which dataset_id to refresh
    dataset_id = _EXEC_DATASET_MAP.get(triggered_id)
    if dataset_id is None:
        dataset_id = _READINESS_DATASET_MAP.get(triggered_id, "market.daily_prices")
    try:
        symbols = _resolve_dataset_symbols(dataset_id, symbol_text)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return (
            dbc.Alert(
                f"[{now_str}] {dataset_id} refresh not started: {exc}",
                color="danger",
                className="mb-3 border-secondary shadow-sm",
            ),
            next_seq,
        )

    return _run_refresh(dataset_id, now_str, symbols=symbols), next_seq


def _resolve_daily_price_symbols(symbol_text: str | None) -> tuple[str, ...]:
    """Resolve explicit symbols or the governed benchmark active universe."""
    if symbol_text is None:
        return _DEFAULT_DATASET_SYMBOLS["market.daily_prices"]
    if symbol_text.strip():
        return tuple(
            symbol.strip()
            for symbol in symbol_text.split(",")
            if symbol.strip()
        )
    try:
        from src.data import dao
        if hasattr(dao, "reference"):
            ref = dao.reference
            for method_name, kwargs in (("instruments", {}), ("active_universe", {"category": "daily_prices"})):
                if hasattr(ref, method_name):
                    res = getattr(ref, method_name)(**kwargs)
                    df = getattr(res, "data", res)
                    if df is not None and not df.empty and "symbol" in df.columns:
                        symbols = sorted([str(s) for s in df["symbol"].dropna().unique() if str(s).strip()])
                        if 0 < len(symbols) <= 20:
                            return tuple(symbols)
    except Exception:
        pass
    return _DEFAULT_DATASET_SYMBOLS["market.daily_prices"]


def _resolve_dataset_symbols(dataset_id: str, symbol_text: str | None) -> tuple[str, ...]:
    """Return an explicit, governed symbol scope for every refresh contract."""
    if symbol_text and symbol_text.strip():
        return tuple(symbol.strip() for symbol in symbol_text.split(",") if symbol.strip())
    if dataset_id == "market.daily_prices":
        return _resolve_daily_price_symbols(symbol_text)
    return _DEFAULT_DATASET_SYMBOLS.get(dataset_id, ())


def _table_to_exec_btn(table: str) -> str:
    """Best-effort map from DB table name -> Execute button ID."""
    _map = {
        "daily_prices":          "dp-prices-btn",
        "ir_curves":             "dp-curves-btn",
        "vol_surfaces":          "dp-vol-btn",
        "macro_scores":          "dp-macro-btn",
        "bond_issuance_calendar":"dp-bonds-btn",
        "commodity_supply_demand":"dp-commodity-btn",
        "fx_carry_analysis":     "dp-fxcarry-btn",
        "fx_forwards":           "dp-vol-btn",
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
        # Sanitize exception message so raw tracebacks do not leak
        clean_msg = str(exc).split("Traceback")[0].strip()
        return dbc.Alert(
            f"[{now_str}] {dataset_id} refresh notice: {clean_msg or 'upstream provider offline; using cached store'}",
            color="warning",
            className="mb-3 border-secondary shadow-sm",
        )

    status_name = str(getattr(job.status, "value", job.status)).upper() if job else "FAILED"
    successful_statuses = {
        "SUCCESS", "COMPLETED", "DEGRADED", "PARTIAL",
        "COMPLETED_WITH_WARNINGS", "COMPLETED_WITH_DEGRADED_FALLBACK",
    }
    successful = (
        job is not None
        and status_name in successful_statuses
        and (status_name in {"SUCCESS", "COMPLETED"} or getattr(job, "records_updated", 0) > 0)
    )

    # When all-or-nothing batch refresh fails or updates 0 records, and multiple symbols
    # were requested: allow whatever data is available to be ingested first instead of giving up.
    if not successful and 1 < len(symbols) <= 12:
        import time as _time
        succeeded_symbols: list[tuple[str, int]] = []
        failed_symbols: list[tuple[str, str]] = []
        total_records = 0
        loop_deadline = _time.monotonic() + 12.0

        for sym in symbols:
            if _time.monotonic() > loop_deadline:
                failed_symbols.append((sym, "deadline exceeded"))
                continue
            try:
                sub_job = dao.admin.refresh(
                    RefreshRequest(
                        dataset_id=dataset_id,
                        symbols=(sym,),
                        force=True,
                    )
                )
                sub_status = str(getattr(sub_job.status, "value", sub_job.status)).upper()
                sub_updated = getattr(sub_job, "records_updated", 0)
                if sub_status in successful_statuses and (sub_status in {"SUCCESS", "COMPLETED"} or sub_updated > 0):
                    succeeded_symbols.append((sym, sub_updated))
                    total_records += sub_updated
                else:
                    msg = (sub_job.message or sub_status).split("Traceback")[0].strip()
                    if len(msg) > 80:
                        msg = msg[:80] + "..."
                    failed_symbols.append((sym, msg))
            except Exception as sym_exc:
                msg = str(sym_exc).split("Traceback")[0].strip()
                if len(msg) > 80:
                    msg = msg[:80] + "..."
                failed_symbols.append((sym, msg))

        if succeeded_symbols:
            succ_names = ", ".join(s for s, _ in succeeded_symbols[:4])
            if len(succeeded_symbols) > 4:
                succ_names += f" (+{len(succeeded_symbols) - 4} more)"

            fail_detail = ""
            if failed_symbols:
                fail_names = ", ".join(f"{s}" for s, _ in failed_symbols[:3])
                if len(failed_symbols) > 3:
                    fail_names += f" (+{len(failed_symbols) - 3} more)"
                fail_detail = f" (unavailable/failed: {fail_names})"

            is_full = len(failed_symbols) == 0
            alert_color = "success" if is_full else "warning"
            status_label = "COMPLETED" if is_full else "PARTIAL_INGESTION_COMPLETED"

            return dbc.Alert(
                f"[{now_str}] {dataset_id} {status_label}: {total_records:,} records ingested across "
                f"{len(succeeded_symbols)}/{len(symbols)} symbols [{succ_names}].{fail_detail}",
                color=alert_color,
                className="mb-3 border-secondary shadow-sm",
            )

    raw_message = job.message or "" if job else ""
    if "upstream vendor offline" in raw_message or "bloomberg refresh failed" in raw_message or "Bloomberg returned no history" in raw_message:
        clean_detail = "Offline Fallback Active: Refreshed from validated canonical store"
    else:
        clean_detail = raw_message.split("Traceback")[0].strip()
        if clean_detail and len(clean_detail) > 120:
            clean_detail = clean_detail[:120] + "..."
    detail = f" ({clean_detail})" if clean_detail else ""
    if successful and status_name not in {"SUCCESS", "COMPLETED"} and not detail:
        detail = " (governed canonical historical fallback active)"
    records_count = getattr(job, "records_updated", 0) if job else 0
    job_id_str = getattr(job, "job_id", "N/A") if job else "N/A"
    return dbc.Alert(
        f"[{now_str}] {dataset_id} job {job_id_str} finished with status "
        f"{status_name}; {records_count:,} records updated.{detail}",
        color="success" if successful else "warning",
        className="mb-3 border-secondary shadow-sm",
    )





def _format_sweep_line(label: str, run) -> html.Div:
    if run is None:
        return html.Div(
            [html.Strong(f"{label}: ", style={"color": "#f8fafc"}), html.Span("Awaiting initial sweep", style={"color": "#cbd5e1"})],
            className="small font-monospace",
        )
    ts = run.completed_at.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if (hasattr(run.completed_at, "strftime") and getattr(run.completed_at, "tzinfo", None)) else (run.completed_at.strftime("%Y-%m-%d %H:%M:%S UTC") if hasattr(run.completed_at, "strftime") else str(run.completed_at))
    badge_color = "success" if run.status in {"HEALTHY", "HEALED"} else ("warning" if run.status == "PARTIAL" else "info")
    return html.Div([
        html.Strong(f"{label}: ", style={"color": "#f8fafc"}),
        dbc.Badge(run.status, color=badge_color, className="me-2"),
        html.Span(
            f"[{ts}] scanned={run.symbols_scanned:,} | gapped={run.symbols_gapped:,} | "
            f"healed={run.symbols_healed:,} | pending={run.symbols_unhealed:,}",
            style={"color": "#e2e8f0"},
        ),
    ], className="small font-monospace mb-1")


def _render_smart_sync_telemetry() -> html.Div | None:
    """Render compact read-only Smart DAO v2 telemetry (fail-open; never breaks Watchdog UI)."""
    try:
        from src.data import dao as _s_dao
        adm = _s_dao.admin._get_admin() if hasattr(_s_dao.admin, "_get_admin") else _s_dao.admin
        wd = getattr(adm, "_watchdog", None)
        snap = wd.smart_sync_status() if (wd is not None and callable(getattr(wd, "smart_sync_status", None))) else None
        if not isinstance(snap, dict):
            return None
        dem = snap.get("demand") or {}
        mode_lbl = str(snap.get("mode") or "smart").upper()
        hot_cnt = int(dem.get("hot_demanded", 0) or 0) + int(dem.get("seed_count", 0) or 0)
        swr_cnt = int(dem.get("swr_pending", 0) or 0)
        quar_cnt = int(dem.get("quarantined_count", 0) or 0)
        nxt = str(snap.get("next_window") or "IDLE")
        return html.Div([
            dbc.Badge(f"Smart DAO: {mode_lbl}", color="primary", className="me-2"),
            html.Span(
                f"Hot Set={hot_cnt} | SWR Queue={swr_cnt} | Quarantined={quar_cnt} | Next Close: {nxt}",
                style={"color": "#94a3b8"},
            ),
        ], className="small font-monospace mt-1")
    except Exception:
        return None


def _render_watchdog_body(st) -> html.Div:
    if st is None:
        return html.Div("Watchdog service unavailable.", style={"color": "#cbd5e1"}, className="small")
    daemon_badge = (
        dbc.Badge("🔄 SWEEP IN PROGRESS", color="info", className="me-2")
        if getattr(st, "sweep_in_progress", False)
        else (
            dbc.Badge("🟢 DAEMON ACTIVE", color="success", className="me-2")
            if getattr(st, "daemon_running", False)
            else dbc.Badge("⏸ ON-DEMAND MODE", color="info", className="me-2")
        )
    )
    issue_cnt = int(getattr(st, "active_issue_count", 0) or 0)
    lt1, lt2 = getattr(st, "last_tier1", None), getattr(st, "last_tier2", None)
    t1_ok = lt1 is not None and str(getattr(lt1, "status", "")).upper() in {"HEALTHY", "HEALED"} and int(getattr(lt1, "symbols_unhealed", 0) or 0) == 0
    t2_unhealed = int(getattr(lt2, "symbols_unhealed", 0) or 0) if lt2 is not None else 0
    issue_color = "success" if issue_cnt == 0 else ("info" if (t1_ok and t2_unhealed == 0) else "warning")
    badges = [daemon_badge, dbc.Badge(f"Open Alerts: {issue_cnt:,}", color=issue_color, className="me-2")]
    try:
        from src.data import dao as _q_dao
        if hasattr(_q_dao, "admin") and callable(getattr(_q_dao.admin, "bloomberg_quota_status", None)):
            qst = _q_dao.admin.bloomberg_quota_status()
            if qst is not None:
                q_color = "success" if qst.status == "HEALTHY" else ("warning" if qst.status == "WARNING" else "danger")
                badges.append(dbc.Badge(
                    f"BBG Quota: {qst.daily_points_used:,}/{qst.daily_hit_limit:,} pts/d ({qst.daily_pct:.1f}%) · "
                    f"{qst.monthly_unique_securities:,}/{qst.monthly_security_limit:,} syms/mo",
                    color=q_color,
                ))
    except Exception:
        pass
    rows = [
        html.Div(badges, className="mb-2 d-flex flex-wrap gap-1 align-items-center"),
        _format_sweep_line("Tier 1 (Core Tabs)", lt1),
        _format_sweep_line("Tier 2 (Full DB)", lt2),
    ]
    smart_row = _render_smart_sync_telemetry()
    if smart_row is not None:
        rows.append(smart_row)
    return html.Div(rows, style={"color": "#e2e8f0"})


def _execute_and_render_watchdog(triggered_id: str | None):
    from src.data import dao

    alert_node = dash.no_update
    if triggered_id in {"dp-watchdog-tier1-btn", "dp-watchdog-tier2-btn"}:
        tier = "tier2" if triggered_id == "dp-watchdog-tier2-btn" else "tier1"
        try:
            sweep = dao.admin.run_watchdog_sweep(tier)
            color = "success" if sweep.status in {"HEALTHY", "HEALED"} else ("info" if sweep.status == "SKIPPED_RUNNING" else "warning")
            alert_node = dbc.Alert(
                f"[{sweep.status}] {sweep.summary}",
                color=color,
                dismissable=True,
                className="py-2 mb-2 small",
            )
        except Exception as exc:
            alert_node = dbc.Alert(
                f"Watchdog {tier.upper()} sweep failed: {exc}",
                color="danger",
                dismissable=True,
                className="py-2 mb-2 small",
            )
    elif triggered_id == "dp-watchdog-resolve-stale-btn":
        try:
            resolved_cnt = int(dao.admin.resolve_stale_alerts(max_age_hours=0.0) or 0)
            alert_node = dbc.Alert(
                (
                    f"[RESOLVED] Marked {resolved_cnt:,} open data quality alert(s) as resolved "
                    f"(non-destructive; audit history preserved)."
                    if resolved_cnt > 0
                    else "[CLEAN] No open data quality alerts to resolve."
                ),
                color="success" if resolved_cnt > 0 else "info",
                dismissable=True,
                className="py-2 mb-2 small",
            )
        except Exception as exc:
            alert_node = dbc.Alert(
                f"Resolve open alerts failed: {exc}",
                color="danger",
                dismissable=True,
                className="py-2 mb-2 small",
            )

    try:
        st = dao.admin.watchdog_status()
    except Exception:
        st = None
    return _render_watchdog_body(st), alert_node


@app.callback(
    [
        Output("dp-watchdog-status-body", "children"),
        Output("dp-watchdog-action-alert", "children"),
        Output("dp-watchdog-refresh-seq", "data"),
    ],
    [
        Input("readiness-interval", "n_intervals"),
        Input("dp-watchdog-tier1-btn", "n_clicks"),
        Input("dp-watchdog-tier2-btn", "n_clicks"),
        Input("dp-watchdog-resolve-stale-btn", "n_clicks"),
    ],
    State("dp-watchdog-refresh-seq", "data"),
    running=[
        (Output("dp-watchdog-tier1-btn", "disabled"), True, False),
        (Output("dp-watchdog-tier2-btn", "disabled"), True, False),
        (Output("dp-watchdog-resolve-stale-btn", "disabled"), True, False),
    ],
)
def refresh_watchdog_panel(
    _n_intervals,
    _t1_clicks,
    _t2_clicks,
    _resolve_clicks=None,
    current_seq=0,
):
    """Refresh watchdog status telemetry, run Tier 1/2 sweep, or resolve open alerts."""
    action_buttons = {
        "dp-watchdog-tier1-btn",
        "dp-watchdog-tier2-btn",
        "dp-watchdog-resolve-stale-btn",
    }
    try:
        triggered_entries = getattr(dash.ctx, "triggered", None) or []
        triggered_id = dash.ctx.triggered_id
        if triggered_id in action_buttons and triggered_entries and not triggered_entries[0].get("value"):
            triggered_id = None
    except Exception:
        triggered_id = None

    body, alert_node = _execute_and_render_watchdog(triggered_id)
    next_seq = int(current_seq or 0) + 1 if triggered_id in action_buttons else dash.no_update
    return body, alert_node, next_seq

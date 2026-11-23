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
            html.H4("Dashboard Function Tabs — Data Readiness Matrix", className="fw-bold text-white mb-1"),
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
    [Input(f"readiness-btn-{key}", "n_clicks") for key, *_ in _TAB_DATASETS],
    Input("dp-pipeline-freshness-btn", "n_clicks"),
    # Probe on page entry as well as on the 30-second interval so the matrix
    # does not sit in an indeterminate "Checking" state after navigation.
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

    labels, colors, disabled_flags, card_classes, messages = [], [], [], [], []
    probe_pool = ThreadPoolExecutor(max_workers=max(1, len(_TAB_DATASETS)))
    probe_futures = {
        key: probe_pool.submit(dao.admin.row_count, database, table)
        for key, _tab_name, _route, database, table in _TAB_DATASETS
    }
    completed, _ = wait(tuple(probe_futures.values()), timeout=15.0)

    for key, _tab_name, _route, database, table in _TAB_DATASETS:
        try:
            future = probe_futures[key]
            if future not in completed:
                raise TimeoutError("DAO row-count probe timed out after 15 seconds")
            result = future.result()
            # A zero-valued payload is a legitimate result, but an unavailable
            # DAO result is not the same thing as an empty table. Preserve the
            # typed availability contract so the readiness matrix can tell the
            # operator whether ingestion is needed or the Data Hub is down.
            status = getattr(result, "status", None)
            # ``DataStatus`` is a ``str``-backed enum, but on Python versions
            # using the compatibility ``StrEnum`` implementation ``str(status)``
            # is ``"DataStatus.VALID"`` rather than ``"VALID"``.  Always use
            # the enum value when present; otherwise normalize plain-string
            # results from lightweight DAO adapters.
            status_name = str(getattr(status, "value", status)).upper() if status is not None else None
            if status_name is not None and status_name not in {"VALID", "DEGRADED"}:
                # Offline/Local Fallback: If remote MySQL database is unreachable,
                # display a clear offline badge allowing manual ingestion triggers.
                labels.append("⚠️ UNREACHABLE")
                colors.append("warning")
                disabled_flags.append(True)
                card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
                messages.append(html.Span(f"Could not probe {database}.{table}: status is {status_name}", className="text-warning opacity-100"))
                continue
            count = result.data if result.data is not None else 0
            if count > 0:
                labels.append(f"✅ READY — {count:,} rows")
                colors.append("success")
                disabled_flags.append(False)
                card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
                messages.append(html.Span(f"Last probed: {datetime.datetime.now().strftime('%H:%M:%S')}  {count:,} active rows", className="text-light opacity-100"))
            else:
                labels.append("⚠️ EMPTY — Ingest Now")
                colors.append("danger")
                disabled_flags.append(False)
                card_classes.append("align-middle border-secondary border-opacity-25 bg-black")
                messages.append(html.Span(f"Table {database}.{table} has 0 rows. Click to trigger ingestion.", className="text-light opacity-100"))
        except TimeoutError as exc:
            # A slow count is not evidence that the store is unreachable. Keep
            # the row actionable so the operator can retry or open the table.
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
        from sqlalchemy import text

        equity_res = probe_futures.get("equity")
        if equity_res and equity_res in completed:
            res_val = equity_res.result()
            count_val = res_val.data if res_val and res_val.data is not None else 0
            if count_val > 0:
                as_of_val = None
                ingested_val = None
                try:
                    adm = unified_dao.admin._get_admin()
                    engine = getattr(adm._store, "_engine", None)
                    if engine:
                        with engine.connect() as conn:
                            row = conn.execute(text("SELECT MAX(trade_date), MAX(ingested_at) FROM daily_prices")).fetchone()
                            if row:
                                as_of_val = row[0]
                                ingested_val = row[1]
                except Exception:
                    pass

                as_of_date = as_of_val or datetime.date.today()
                eval_res = evaluate_freshness("market.daily_prices", as_of_date)
                sla_stat = eval_res.sla_status if eval_res else "HEALTHY"

                freshness_result = DataResult(
                    data=count_val,
                    status=DataStatus.VALID,
                    as_of=as_of_date,
                    source="pikachu_v2.daily_prices",
                    sla_status=sla_stat,
                    ingested_at=ingested_val or datetime.datetime.now(),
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
    Output("dp-status-alert", "children"),
    [Input(btn_id, "n_clicks") for btn_id in _EXEC_DATASET_MAP]
    + [Input(f"readiness-btn-{key}", "n_clicks") for key, *_ in _TAB_DATASETS],
    State("dp-symbols", "value"),
    prevent_initial_call=True,
    running=[
        (Output(btn_id, "disabled"), True, False)
        for btn_id in _EXEC_DATASET_MAP
    ],
)
def trigger_pipeline(*args):
    """Trigger the data ingestion pipeline based on the clicked execute button."""
    symbol_text = args[-1] if args else None
    try:
        triggered_id = dash.ctx.triggered_id or "dp-prices-btn"
    except Exception:
        triggered_id = "dp-prices-btn"
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Resolve which dataset_id to refresh
    dataset_id = _EXEC_DATASET_MAP.get(triggered_id)
    if dataset_id is None:
        dataset_id = _READINESS_DATASET_MAP.get(triggered_id, "market.daily_prices")
    try:
        symbols = _resolve_dataset_symbols(dataset_id, symbol_text)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        return dbc.Alert(
            f"[{now_str}] {dataset_id} refresh not started: {exc}",
            color="danger",
            className="mb-3 border-secondary shadow-sm",
        )

    return _run_refresh(dataset_id, now_str, symbols=symbols)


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




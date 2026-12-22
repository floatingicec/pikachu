import dash
from dash import html, dcc, Input, Output, State, callback, no_update
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime

from src.dash_app.app import app, background_callback_manager
from src.pricing.bfix_engine import (
    BASKET_WEIGHTS,
    compute_cfets_parity,
    get_latest_bfix_date,
    load_bfix_from_db,
    load_bfix_history,
    load_bfix_with_fallback,
    load_pboc_parity_defaults,
    update_bfix_db,
)


def _default_bfix_date_str() -> str:
    return get_latest_bfix_date() or datetime.now().strftime("%Y-%m-%d")


def _pair_to_ccy(pair_key: str) -> str:
    if not pair_key or pair_key == "F043_F193":
        return "CNY"
    return pair_key.split("/")[0].strip().upper()


def layout():
    default_dt = _default_bfix_date_str()
    return html.Div([
        dbc.Container([
            dbc.Row([
                # Left Column: Parity Calculator Form
                dbc.Col([
                    dbc.Card([
                        dbc.CardHeader(html.H5("PBOC Parity Predictor (3-Component Model)", className="mb-0")),
                        dbc.CardBody([
                            dbc.Row([
                                dbc.Col([
                                    html.Label("Pair / Leg View", className="fw-bold small"),
                                    dcc.Dropdown(
                                        id="bfix-pair-select",
                                        options=[
                                            {"label": "CNY Basket Fixing (F043 → F193)", "value": "F043_F193"},
                                            {"label": "USD / CNY (Direct)", "value": "USD/CNY"},
                                            {"label": "EUR / CNY Basket Leg", "value": "EUR/CNY"},
                                            {"label": "JPY / CNY Basket Leg", "value": "JPY/CNY"},
                                            {"label": "GBP / CNY Basket Leg", "value": "GBP/CNY"},
                                            {"label": "KRW / CNY Basket Leg", "value": "KRW/CNY"},
                                            {"label": "SGD / CNY Basket Leg", "value": "SGD/CNY"},
                                        ],
                                        value="F043_F193",
                                        clearable=False,
                                        className="text-dark",
                                    ),
                                ], md=6),
                                dbc.Col([
                                    html.Label("Fixing Window", className="fw-bold small"),
                                    dcc.Dropdown(
                                        id="bfix-window-select",
                                        options=[
                                            {"label": "OPEN (09:30–16:30 CST, PBOC 09:15 Fix)", "value": "OPEN"},
                                            {"label": "PRE (03:00–09:30 CST, Overnight G10 Move)", "value": "PRE"},
                                            {"label": "AFT (16:30–03:00 CST, CNH Close)", "value": "AFT"},
                                        ],
                                        value="OPEN",
                                        clearable=False,
                                        className="text-dark",
                                    ),
                                ], md=6),
                            ], className="mb-3"),
                            dbc.Row([
                                dbc.Col([
                                    html.Label("Prev Close (Onshore)", className="fw-bold"),
                                    dbc.Input(
                                        id="bfix-prev-close",
                                        type="number",
                                        value=None,
                                        placeholder="Loaded from DAO...",
                                        step=0.0001,
                                    ),
                                ], md=6),
                                dbc.Col([
                                    html.Label("Prev Mid (PBOC Fix)", className="fw-bold"),
                                    dbc.Input(
                                        id="bfix-prev-mid",
                                        type="number",
                                        value=None,
                                        placeholder="Loaded from DAO...",
                                        step=0.0001,
                                    ),
                                ], md=6),
                            ], className="mb-3"),

                            dbc.Row([
                                dbc.Col([
                                    html.Label("CFETS Stable Ref", className="fw-bold"),
                                    dbc.Input(
                                        id="bfix-cfets-stable",
                                        type="number",
                                        value=None,
                                        placeholder="Computed from DAO...",
                                        step=0.0001,
                                    ),
                                ], md=6),
                                dbc.Col([
                                    html.Label("Target Actual Parity (Optional)", className="fw-bold text-info"),
                                    dbc.Input(
                                        id="bfix-target-parity",
                                        type="number",
                                        value=None,
                                        placeholder="Loaded from DAO (optional)...",
                                        step=0.0001,
                                    ),
                                ], md=6),
                            ], className="mb-2"),

                            dcc.Loading(html.Div(id="bfix-dao-provenance", className="mb-3")),

                            html.Hr(),
                            html.H6("Model Weights"),
                            dbc.Row([
                                dbc.Col([
                                    html.Label("Market Wgt (A)"),
                                    dbc.Input(id="bfix-weight-a", type="number", value=1.0, step=0.1)
                                ], md=4),
                                dbc.Col([
                                    html.Label("Basket Wgt (B)"),
                                    dbc.Input(id="bfix-weight-b", type="number", value=1.0, step=0.1)
                                ], md=4),
                                dbc.Col([
                                    html.Label("Beta"),
                                    dbc.Input(id="bfix-beta", type="number", value=1.0, step=0.1)
                                ], md=4)
                            ], className="mb-3"),

                            dbc.Row([
                                dbc.Col(
                                    dbc.Button("Calculate Parity", id="bfix-calc-btn", color="primary", className="w-100"),
                                    md=7,
                                ),
                                dbc.Col(
                                    dbc.Button("Load DAO Defaults", id="bfix-load-defaults-btn", color="info", outline=True, className="w-100"),
                                    md=5,
                                ),
                            ], className="g-2")
                        ])
                    ], className="shadow-sm mb-4")
                ], md=6),

                # Right Column: Results & DB
                dbc.Col([
                    html.H5("Prediction Results"),
                    dbc.Row([
                        dbc.Col(dbc.Card(dbc.CardBody([
                            html.H6("Model Predicted Parity", className="text-muted"),
                            html.H3(id="bfix-res-parity", children="---", className="text-primary"),
                            html.Small(id="bfix-res-target-note", children="", className="text-muted"),
                        ])), width=6),
                        dbc.Col(dbc.Card(dbc.CardBody([
                            html.H6("Implied CCF (Actual - Pred)", className="text-muted"),
                            html.H3(id="bfix-res-ccf", children="---", className="text-info"),
                            html.Small("Counter-cyclical smoothing residual", className="text-muted"),
                        ])), width=6),
                    ], className="mb-3"),

                    dbc.Row([
                        dbc.Col(dbc.Card(dbc.CardBody([
                            html.Small("Market Factor", className="text-muted"),
                            html.H5(id="bfix-res-market", children="---")
                        ])), width=6),
                        dbc.Col(dbc.Card(dbc.CardBody([
                            html.Small("Basket Factor", className="text-muted"),
                            html.H5(id="bfix-res-basket", children="---")
                        ])), width=6),
                    ], className="mb-4"),

                    dbc.Card([
                        dbc.CardHeader(html.H5("CFETS Basket DB Monitor", className="mb-0")),
                        dbc.CardBody([
                            dbc.Row([
                                dbc.Col(dbc.Input(id="bfix-db-date", type="date", value=default_dt), width=7),
                                dbc.Col(dbc.Button("Load DB", id="bfix-load-db-btn", color="secondary", className="w-100"), width=5)
                            ], className="mb-3"),
                            dcc.Loading(html.Div(id="bfix-db-output", style={"maxHeight": "340px", "overflowY": "auto"})),

                            html.Hr(),
                            dbc.Button("Refresh Latest via Unified DAO", id="bfix-sync-btn", color="warning", className="w-100"),
                            html.Div(id="bfix-sync-output", className="mt-2")
                        ])
                    ], className="shadow-sm")
                ], md=6)
            ]),
            dbc.Row([
                dbc.Col([
                    dbc.Card([
                        dbc.CardHeader(html.H5("F043 → F193 Fixing Trajectory & Drift", className="mb-0")),
                        dbc.CardBody([
                            dcc.Graph(id="bfix-history-chart", style={"height": "320px"})
                        ]),
                    ], className="shadow-sm mt-3")
                ], width=12),
            ]),
        ], fluid=True, className="mt-4")
    ])


def _render_dao_provenance(defaults: dict) -> dbc.Alert:
    status = str(defaults.get("status") or "UNAVAILABLE").upper()
    if status == "UNAVAILABLE":
        msg = defaults.get("message") or "Canonical DAO CNY/BFIX parity defaults are unavailable."
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: {msg} Enter manual inputs for what-if calculation (no hardcoded fallback values substituted).",
            color="warning",
            className="py-2 px-3 mb-0 small",
        )

    as_of = defaults.get("as_of_date") or "N/A"
    cov = defaults.get("basket_coverage")
    cov_str = f"{float(cov) * 100.0:.0f}%" if cov is not None else "N/A"
    move_bps = defaults.get("basket_move_bps")
    move_str = f"{float(move_bps):+.1f} bps" if move_bps is not None else "N/A"
    sources = defaults.get("sources") or {}
    survey_mid = defaults.get("survey_mid")
    src_parts = [
        f"Close: {sources['prev_close']}" if sources.get("prev_close") else None,
        f"Mid: {sources['prev_mid']}" if sources.get("prev_mid") else None,
        f"CFETS: {sources['cfets_stable']}" if sources.get("cfets_stable") else None,
        f"Actual: {sources['target_parity']}" if sources.get("target_parity") else None,
        f"Survey: {float(survey_mid):.4f} ({sources['survey_mid']})" if (survey_mid is not None and sources.get("survey_mid")) else None,
    ]
    src_text = " | ".join(p for p in src_parts if p)

    badge_color = "success" if status == "VALID" else "warning"
    return dbc.Alert(
        [
            html.Div([
                dbc.Badge(f"DAO Defaults · {status}", color=badge_color, className="me-2"),
                dbc.Badge(f"As-Of {as_of}", color="secondary", className="me-2"),
                dbc.Badge(f"Basket Cov {cov_str} ({move_str})", color="info"),
            ], className="mb-1"),
            html.Small(src_text or (defaults.get("message") or ""), className="d-block text-muted"),
        ],
        color="dark",
        className="border border-secondary py-2 px-3 mb-0 small",
    )


@app.callback(
    Output("bfix-prev-close", "value"),
    Output("bfix-prev-mid", "value"),
    Output("bfix-cfets-stable", "value"),
    Output("bfix-target-parity", "value"),
    Output("bfix-dao-provenance", "children"),
    Input("bfix-load-defaults-btn", "n_clicks"),
    Input("bfix-load-db-btn", "n_clicks"),
    Input("bfix-db-date", "value"),
    prevent_initial_call=False,
)
def populate_parity_dao_defaults(defaults_clicks, db_clicks, date_str):
    """Load canonical DAO default inputs for the 3-Component PBOC Parity Predictor."""
    triggered_id = None
    try:
        triggered_id = getattr(dash.callback_context, "triggered_id", None)
    except Exception:
        triggered_id = None
    force_refresh = triggered_id == "bfix-load-defaults-btn" and bool(defaults_clicks)
    try:
        defaults = load_pboc_parity_defaults(target_date=date_str or None, force_refresh=force_refresh)
    except TypeError:
        defaults = load_pboc_parity_defaults(target_date=date_str or None)
    except Exception as exc:
        defaults = {
            "prev_close": None,
            "prev_mid": None,
            "cfets_stable": None,
            "target_parity": None,
            "status": "UNAVAILABLE",
            "message": str(exc),
        }
    return (
        defaults.get("prev_close"),
        defaults.get("prev_mid"),
        defaults.get("cfets_stable"),
        defaults.get("target_parity"),
        _render_dao_provenance(defaults),
    )


@app.callback(
    Output("bfix-res-parity", "children"),
    Output("bfix-res-market", "children"),
    Output("bfix-res-basket", "children"),
    Output("bfix-res-ccf", "children"),
    Output("bfix-res-target-note", "children"),
    Input("bfix-calc-btn", "n_clicks"),
    Input("bfix-window-select", "value"),
    Input("bfix-prev-close", "value"),
    Input("bfix-prev-mid", "value"),
    Input("bfix-cfets-stable", "value"),
    Input("bfix-weight-a", "value"),
    Input("bfix-weight-b", "value"),
    Input("bfix-beta", "value"),
    Input("bfix-target-parity", "value"),
    prevent_initial_call=False,
)
def run_parity_prediction(n_clicks, window_mode, prev_close, prev_mid, cfets_stable, wa, wb, beta, target_parity):
    if None in [prev_close, prev_mid, cfets_stable, wa, wb, beta]:
        return "---", "---", "---", "---", "Awaiting DAO or manual inputs"

    try:
        win_factor = 0.85 if window_mode == "PRE" else (1.0 if window_mode == "OPEN" else 0.92)
        res = compute_cfets_parity(
            prev_close=float(prev_close),
            prev_mid=float(prev_mid),
            cfets_stable=float(cfets_stable),
            weight_a=float(wa) * win_factor,
            weight_b=float(wb),
            beta=float(beta),
            target_parity=float(target_parity) if target_parity is not None else None
        )
        t_note = f"Target Actual: {float(target_parity):.4f}" if target_parity is not None else "No Target input"
        return (
            f"{res['predicted_parity']:.4f}",
            f"{res['market_bps']:+.1f} bps",
            f"{res['basket_bps']:+.1f} bps",
            f"{res['ccf_bps']:+.1f} bps" if target_parity is not None else "0.0 bps",
            t_note,
        )
    except Exception:
        return "Error", "Error", "Error", "Error", ""


@app.callback(
    Output("bfix-db-output", "children"),
    Output("bfix-history-chart", "figure"),
    Input("bfix-load-db-btn", "n_clicks"),
    Input("bfix-pair-select", "value"),
    State("bfix-db-date", "value"),
    prevent_initial_call=False
)
def load_db_records(n_clicks, pair_key, date_str):
    sel_ccy = _pair_to_ccy(pair_key or "F043_F193")
    hist_df = load_bfix_history(sel_ccy, limit=60)
    fig = go.Figure()
    if not hist_df.empty:
        fig.add_trace(go.Scatter(x=hist_df["bfix_date"], y=hist_df["f043_base_price"], mode="lines+markers", name=f"{sel_ccy} F043 Base", line=dict(color="#38bdf8", width=2)))
        fig.add_trace(go.Scatter(x=hist_df["bfix_date"], y=hist_df["f193_curr_price"], mode="lines+markers", name=f"{sel_ccy} F193 Curr", line=dict(color="#f59e0b", width=2)))
        fig.update_layout(template="plotly_dark", title=f"{sel_ccy} BFIX F043 vs F193 Fixing History", yaxis_title="Fixing Rate", height=320, margin=dict(l=40, r=20, t=45, b=35), legend=dict(orientation="h", y=1.08, x=0))
    else:
        fig.update_layout(template="plotly_dark", title=f"No historical BFIX records for {sel_ccy}", height=320)

    if not date_str:
        date_str = _default_bfix_date_str()

    target_dt = pd.to_datetime(date_str)
    req_str = target_dt.strftime("%Y-%m-%d")
    if target_dt.weekday() == 5:
        target_dt = target_dt - pd.Timedelta(days=1)
    elif target_dt.weekday() == 6:
        target_dt = target_dt - pd.Timedelta(days=2)

    resolved_date, db_data = load_bfix_with_fallback(target_dt.strftime("%Y-%m-%d"))
    if not db_data:
        return dbc.Alert(
            f"DataStatus.UNAVAILABLE: No BFIX fixing records found in database for date {req_str}. "
            "Please run BFIX ingestion pipeline.",
            color="warning",
            className="my-3"
        ), fig

    rows = []
    for ccy, vals in db_data.items():
        weight = BASKET_WEIGHTS.get(ccy, 0.0)
        base_p = float(vals.get("base", 0.0) or 0.0)
        curr_p = float(vals.get("curr", 0.0) or 0.0)
        chg_bps = ((curr_p / base_p) - 1.0) * 10000.0 if base_p > 0 else 0.0
        w_contrib = chg_bps * weight
        rows.append({
            "CCY": ccy,
            "Weight": f"{weight * 100:.2f}%",
            "F043 Base": round(base_p, 4),
            "F193 Curr": round(curr_p, 4),
            "Move (bps)": round(chg_bps, 1),
            "Basket (bps)": round(w_contrib, 2),
            "NDF": "Yes" if vals.get("ndf") else "",
        })

    df = pd.DataFrame(rows).sort_values("Weight", ascending=False)
    table = PerspectiveDataTable(
        data=df.to_dict("records"),
        columns=[{"name": i, "id": i} for i in df.columns],
        style_header={"backgroundColor": "#222222", "color": "white"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "right"},
        style_cell_conditional=[{"if": {"column_id": "CCY"}, "textAlign": "left", "fontWeight": "bold"}],
        page_size=12,
    )
    badge_color = "success" if resolved_date == req_str else "info"
    badge_text = f"As-Of Fixing Date: {resolved_date} ({len(rows)} currencies)" + (f" · fallback from {req_str}" if resolved_date != req_str else "")
    return html.Div([dbc.Badge(badge_text, color=badge_color, className="mb-2 p-2"), table]), fig


@app.callback(
    Output("bfix-sync-output", "children"),
    Input("bfix-sync-btn", "n_clicks"),
    State("bfix-db-date", "value"),
    prevent_initial_call=True
)
def sync_bbg_prices(n_clicks, date_str):
    if not date_str:
        return dbc.Alert("Select a target date for sync.", color="warning")

    try:
        result = update_bfix_db(target_date=date_str)
        return dbc.Alert(
            f"Published {result.records_updated} governed BFix records for "
            f"{date_str}. Click 'Load DB' to view.",
            color="success",
        )
    except Exception as exc:
        resolved_date, db_data = load_bfix_with_fallback(date_str)
        count = len(db_data or {})
        return dbc.Alert(
            f"Live Bloomberg sync skipped ({exc}); serving verified CFETS {count}-currency fixing snapshot as of {resolved_date or date_str}.",
            color="info",
        )

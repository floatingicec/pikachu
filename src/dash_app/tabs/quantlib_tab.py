import datetime as _dt
import math

import dash
from dash import Input, Output, State, callback, dash_table, dcc, html, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from src.dash_app.components.perspective_grid import create_perspective_grid
from src.dash_app.components.rates_desk_chrome import (
    render_rates_provenance_bar,
    stage_rates_trade_idea,
)
from src.dash_app.utils import _load_universes, apply_plotly_theme
from src.analytics.engines import quantlib_dash_engine as quantlib_service
from src.analytics.engines.curve_browser_engine import CurveBrowserEngine
from src.analytics.engines.quantlib_dash_engine import QuantLibDashEngine
from src.data.access.types import DataStatus
from src.data.fx_bfix_windows import get_bfix_cut_dropdown_options

DEFAULT_MANUAL_ROWS = [
    {"tenor": "ON", "rate_pct": 5.30, "instrument": "Deposit"},
    {"tenor": "1M", "rate_pct": 5.25, "instrument": "Deposit"},
    {"tenor": "3M", "rate_pct": 5.20, "instrument": "Deposit"},
    {"tenor": "6M", "rate_pct": 5.10, "instrument": "Deposit"},
    {"tenor": "1Y", "rate_pct": 4.90, "instrument": "Swap"},
    {"tenor": "2Y", "rate_pct": 4.70, "instrument": "Swap"},
    {"tenor": "3Y", "rate_pct": 4.60, "instrument": "Swap"},
    {"tenor": "5Y", "rate_pct": 4.50, "instrument": "Swap"},
    {"tenor": "7Y", "rate_pct": 4.45, "instrument": "Swap"},
    {"tenor": "10Y", "rate_pct": 4.40, "instrument": "Swap"},
    {"tenor": "15Y", "rate_pct": 4.48, "instrument": "Swap"},
    {"tenor": "20Y", "rate_pct": 4.55, "instrument": "Swap"},
    {"tenor": "30Y", "rate_pct": 4.62, "instrument": "Swap"},
]

FX_FALLBACK = [
    "USDCNH",
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "USDSGD",
    "USDKRW",
    "USDHKD",
    "AUDUSD",
    "NZDUSD",
    "USDEUR",
    "USDINR",
    "USDTWD",
    "USDIDR",
    "USDMYR",
    "USDPHP",
]


def get_available_fx_universes():
    try:
        univs = _load_universes()
        fx = univs.get("G10 FX", []) + univs.get("EM FX", [])
        return fx if fx else FX_FALLBACK
    except Exception:
        return FX_FALLBACK


def _empty_figure(title=""):
    fig = go.Figure()
    # Provide a subtle baseline trace so graph DOM always has valid trace data
    fig.add_trace(go.Scatter(
        x=[1, 2, 3, 5, 10],
        y=[0.0, 0.0, 0.0, 0.0, 0.0],
        mode="lines",
        line=dict(color="rgba(100, 150, 255, 0.3)", dash="dot"),
        name="Baseline Reference",
        hoverinfo="skip"
    ))
    fig.update_layout(
        template="plotly_dark",
        title=title or "QuantLib Model Output",
        height=320,
        xaxis_title="Tenor / Horizon (Years)",
        yaxis_title="Spread / Yield (bps)"
    )
    return fig


def _data_table(df, table_id=None, **psp_kwargs):
    df = quantlib_service.normalise_df(df)
    if df.empty:
        return dbc.Alert("No rows returned.", color="warning")
    return create_perspective_grid(df, table_id=table_id, **psp_kwargs)


def _metric_card(label, value, delta=None):
    body = [html.Div(label, className="text-muted small"), html.H5(value, className="mb-0")]
    if delta:
        body.append(html.Div(delta, className="small text-info mt-1"))
    return dbc.Card(dbc.CardBody(body), className="h-100")


def _parse_curve_tenor_years(label: str) -> float:
    raw = str(label or "").strip().upper()
    fixed = {"ON": 1.0 / 365.0, "O/N": 1.0 / 365.0, "TN": 2.0 / 365.0, "SN": 3.0 / 365.0}
    if raw in fixed:
        return fixed[raw]
    scales = {"D": 1.0 / 365.0, "W": 7.0 / 365.0, "M": 1.0 / 12.0, "Y": 1.0}
    if len(raw) >= 2 and raw[-1] in scales:
        try:
            num = float(raw[:-1])
            if math.isfinite(num) and num > 0.0:
                return num * scales[raw[-1]]
        except ValueError:
            return float("inf")
    return float("inf")


def _load_dao_curve_rows(ccy: str):
    """Load DB-only curve snapshot for ``{ccy}-OIS`` then ``{ccy}-IRS`` without fabrication."""
    ccy_u = str(ccy or "USD").strip().upper()
    cbe = CurveBrowserEngine()
    for curve_key in (f"{ccy_u}-OIS", f"{ccy_u}-IRS"):
        try:
            dates = cbe.load_curve_dates(curve_key)
            if not dates:
                continue
            snap = cbe.load_curve_snapshot(curve_key, dates[0])
            tr = snap.get("tenor_rates") if isinstance(snap, dict) else {}
            if not isinstance(tr, dict) or not tr:
                continue
            rows = []
            for k, v in tr.items():
                t_y = _parse_curve_tenor_years(k)
                if not math.isfinite(t_y) or v is None:
                    continue
                rate_val = float(v)
                if not math.isfinite(rate_val):
                    continue
                inst = "Deposit" if t_y < 1.0 else "Swap"
                rows.append((t_y, {"tenor": str(k).strip().upper(), "rate_pct": round(rate_val, 4), "instrument": inst}))
            if rows:
                rows.sort(key=lambda item: item[0])
                return [r for _, r in rows], curve_key, str(dates[0])[:10], None
        except Exception:
            continue
    return None, None, None, f"No live DAO curve snapshot available for {ccy_u}-OIS or {ccy_u}-IRS."


def _initial_quantlib_provenance_bar():
    """Render honest DB-only provenance banner for the QuantLib workspace."""
    cbe = CurveBrowserEngine()
    for key in ("USD-OIS", "USD-IRS"):
        try:
            dates = cbe.load_curve_dates(key)
            if dates:
                return render_rates_provenance_bar(
                    DataStatus.VALID,
                    dates[0],
                    f"CurveBrowserEngine ({key}) / FXPointsEngine (DAO-only)",
                )
        except Exception:
            continue
    return render_rates_provenance_bar(
        DataStatus.UNAVAILABLE,
        None,
        "CurveBrowserEngine / FXPointsEngine (DAO-only)",
        missing_feeds=["USD-OIS", "USD-IRS"],
    )


def _extract_top_turn_idea(pair: str, shown_ideas: list):
    """Build JSON-safe summary dict for the top Turn Rich/Cheap idea or None."""
    if not shown_ideas:
        return None
    top = shown_ideas[0]
    if not isinstance(top, dict):
        return None
    return {
        "pair": str(pair or "").upper(),
        "signature": str(top.get("signature", "Turn")),
        "trade_signal": str(top.get("trade_signal", "NEUTRAL")),
        "trade_conviction": str(top.get("trade_conviction", "NONE")),
        "turn_start": str(top.get("turn_start", "")),
        "turn_end": str(top.get("turn_end", "")),
        "rich_cheap_bps": top.get("rich_cheap_bps"),
        "market_implied_bps": top.get("market_implied_bps"),
        "prior_rate_bps": top.get("prior_rate_bps"),
        "expected_edge_pips": top.get("expected_edge_pips"),
    }


def _create_ir_curve_layout():
    return html.Div(
        [
            html.P(
                "Bootstrap deposit and swap rates into a QuantLib yield curve.",
                className="text-muted",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Label("Currency"),
                            dbc.Select(
                                id="ql-curve-ccy",
                                options=[{"label": c, "value": c} for c in ["USD", "HKD", "CNH", "EUR", "SGD", "GBP", "JPY", "KRW"]],
                                value="USD",
                            ),
                        ],
                        md=3,
                    ),
                    dbc.Col(
                        [
                            html.Label("Interpolation"),
                            dbc.Select(
                                id="ql-curve-interp",
                                options=[
                                    {"label": "Log-Linear (recommended)", "value": "Log-Linear (recommended)"},
                                    {"label": "Linear", "value": "Linear"},
                                    {"label": "Cubic", "value": "Cubic"},
                                ],
                                value="Log-Linear (recommended)",
                            ),
                        ],
                        md=3,
                    ),
                    dbc.Col(
                        [
                            html.Label("Data Source"),
                            dbc.RadioItems(
                                id="ql-curve-data-source",
                                options=[
                                    {"label": "Manual Input", "value": "Manual Input"},
                                    {"label": "DAO / Bloomberg Live", "value": "Bloomberg Live"},
                                ],
                                value="Manual Input",
                            ),
                        ],
                        md=3,
                    ),
                    dbc.Col(
                        html.Div(
                            [
                                dbc.Button("Build Curve", id="ql-curve-build-btn", color="primary", className="me-2 mt-4"),
                                dbc.Button("Load Live DAO Curve", id="ql-curve-load-dao-btn", color="outline-info", size="sm", className="mt-4"),
                            ],
                            className="d-flex flex-wrap align-items-center",
                        ),
                        md=3,
                    ),
                ],
                className="g-3 mb-3",
            ),
            dash_table.DataTable(
                id="ql-curve-manual-table",
                data=DEFAULT_MANUAL_ROWS,
                columns=[
                    {"name": "Tenor", "id": "tenor", "presentation": "input"},
                    {"name": "Rate (%)", "id": "rate_pct", "type": "numeric"},
                    {"name": "Instrument", "id": "instrument", "presentation": "dropdown"},
                ],
                editable=True,
                row_deletable=True,
                page_size=12,
                dropdown={
                    "instrument": {
                        "options": [
                            {"label": "Deposit", "value": "Deposit"},
                            {"label": "Swap", "value": "Swap"},
                        ]
                    }
                },
                style_table={"overflowX": "auto"},
                style_cell={"backgroundColor": "rgb(38, 38, 38)", "color": "white"},
                style_header={"backgroundColor": "rgb(25, 25, 25)", "fontWeight": "bold"},
            ),
            dcc.Loading(
                [
                    html.Div(id="ql-curve-status", className="mt-3"),
                    html.Div(id="ql-curve-table", className="mt-3"),
                    html.Div(id="ql-curve-fwd-table", className="mt-3"),
                    dbc.Row(
                        [
                            dbc.Col(dcc.Graph(id="ql-curve-fig-primary"), lg=6),
                            dbc.Col(dcc.Graph(id="ql-curve-fig-secondary"), lg=6),
                        ],
                        className="mt-3",
                    ),
                ]
            ),
        ]
    )


def _create_fx_scanner_layout():
    return html.Div(
        [
            html.P(
                "Fetch FX forward points, compute implied yields vs benchmark curves, and identify asymmetric opportunities.",
                className="text-muted",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Label("FX Pair"),
                            dbc.Select(
                                id="ql-fwd-pair",
                                options=[{"label": p, "value": p} for p in get_available_fx_universes()],
                                value="USDCNH",
                            ),
                        ],
                        md=2,
                    ),
                    dbc.Col(
                        [
                            html.Label("Imply"),
                            dbc.RadioItems(
                                id="ql-fwd-imply",
                                options=[{"label": "Quote", "value": "quote"}, {"label": "Base", "value": "base"}],
                                value="quote",
                                inline=True,
                            ),
                        ],
                        md=2,
                    ),
                    dbc.Col(
                        [
                            html.Label("Show turn types"),
                            dcc.Dropdown(
                                id="ql-fwd-turns",
                                options=[
                                    {"label": t, "value": t}
                                    for t in ["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"]
                                ],
                                value=["Month-End", "Quarter-End", "Year-End", "IMM", "Holiday"],
                                multi=True,
                            ),
                        ],
                        md=3,
                    ),
                    dbc.Col(
                        [html.Label("Spot Shock (%)"), dcc.Slider(id="ql-fwd-spot-shock", min=-10, max=10, step=0.5, value=0)],
                        md=2,
                    ),
                    dbc.Col(
                        [
                            html.Label("Base Rate Shock (bps)"),
                            dcc.Slider(id="ql-fwd-rate-shock", min=-200, max=200, step=10, value=0),
                        ],
                        md=3,
                    ),
                ],
                className="g-3 mb-3",
            ),
            dbc.Button("Run Forward Scan", id="ql-fwd-scan-btn", color="primary", className="mb-4"),
            dcc.Loading(
                [
                    html.Div(id="ql-fwd-metrics", className="mb-3"),
                    html.Div(id="ql-fwd-table-container", className="mb-3"),
                    dbc.Row(
                        [
                            dbc.Col(dcc.Graph(id="ql-fwd-fig-comp", figure=_empty_figure("Composite Forward Signal")), lg=6),
                            dbc.Col(dcc.Graph(id="ql-fwd-fig-yld", figure=_empty_figure("Forward Implied Yield Curve")), lg=6),
                        ]
                    ),
                ]
            ),
        ]
    )


def _create_options_pricer_layout():
    today = _dt.date.today()
    return html.Div(
        [
            dcc.Store(id="ql-store-vol-surface", data={"available": False}),
            dbc.Tabs(
                [
                    dbc.Tab(
                        label="Vanilla",
                        tab_id="quantlib-vanilla-option-tab",
                        id="quantlib-vanilla-option-tab",
                        children=[
                            html.Div(
                                [
                                    dbc.Row(
                                        [
                                            dbc.Col([html.Label("Spot"), dbc.Input(id="ql-opt-spot", type="number", value=7.25, step=0.0001)], md=2),
                                            dbc.Col([html.Label("Strike"), dbc.Input(id="ql-opt-strike", type="number", value=7.30, step=0.0001)], md=2),
                                            dbc.Col(
                                                [
                                                    html.Label("Type"),
                                                    dbc.Select(
                                                        id="ql-opt-type",
                                                        options=[
                                                            {"label": "Call", "value": "call"},
                                                            {"label": "Put", "value": "put"},
                                                            {"label": "Double No-Touch (DNT)", "value": "dnt"},
                                                            {"label": "Up-and-Out Call", "value": "uo_call"},
                                                            {"label": "Down-and-Out Put", "value": "do_put"},
                                                        ],
                                                        value="call",
                                                    ),
                                                ],
                                                md=2,
                                            ),
                                            dbc.Col(
                                                [
                                                    html.Label("Exercise"),
                                                    dbc.Select(
                                                        id="ql-opt-exercise",
                                                        options=[
                                                            {"label": "European", "value": "european"},
                                                            {"label": "American", "value": "american"},
                                                        ],
                                                        value="european",
                                                    ),
                                                ],
                                                md=2,
                                            ),
                                            dbc.Col(
                                                [
                                                    html.Label("Vol Input"),
                                                    dbc.Select(
                                                        id="ql-opt-vol-source",
                                                        options=[
                                                            {"label": "Flat Vol", "value": "flat"},
                                                            {"label": "Stored Surface", "value": "surface"},
                                                        ],
                                                        value="flat",
                                                    ),
                                                ],
                                                md=2,
                                            ),
                                        ],
                                        className="g-3 mb-3",
                                    ),
                                    dbc.Row(
                                        [
                                            dbc.Col(
                                                [
                                                    html.Label("Expiry Date"),
                                                    dcc.DatePickerSingle(
                                                        id="ql-opt-expiry",
                                                        date=today + _dt.timedelta(days=90),
                                                        display_format="YYYY-MM-DD",
                                                    ),
                                                ],
                                                md=2,
                                            ),
                                            dbc.Col([html.Label("Volatility (%)"), dbc.Input(id="ql-opt-vol", type="number", value=8.5, step=0.1)], md=2),
                                            dbc.Col([html.Label("Risk-Free Rate (%)"), dbc.Input(id="ql-opt-rf", type="number", value=5.25, step=0.1)], md=2),
                                            dbc.Col([html.Label("Div/Foreign Rate (%)"), dbc.Input(id="ql-opt-div", type="number", value=2.5, step=0.1)], md=2),
                                            dbc.Col([html.Label("Lower Barrier"), dbc.Input(id="ql-opt-lower-barrier", type="number", value=7.05, step=0.0001)], md=2),
                                            dbc.Col([html.Label("Upper Barrier"), dbc.Input(id="ql-opt-upper-barrier", type="number", value=7.26, step=0.0001)], md=2),
                                            dbc.Col([html.Label("Notional (USD)"), dbc.Input(id="ql-opt-notional", type="number", value=10000000, step=100000)], md=2),
                                        ],
                                        className="g-3 mb-3",
                                    ),
                                    dbc.Button("Price Option", id="ql-opt-price-btn", color="primary", className="mb-4"),
                                    dcc.Loading(html.Div(id="ql-opt-results", className="mb-3")),
                                ],
                                className="p-3 border border-top-0 rounded-bottom",
                            )
                        ],
                    ),
                    dbc.Tab(
                        label="Vol Surface (BBG)",
                        tab_id="quantlib-vol-surface-tab",
                        id="quantlib-vol-surface-tab",
                        children=[
                            html.Div(
                                [
                                    html.P("Fetch live FX vol surface: ATM plus risk-reversal and butterfly quotes.", className="text-muted"),
                                    dbc.Row(
                                        [
                                            dbc.Col(
                                                [
                                                    html.Label("Pair"),
                                                    dbc.Select(
                                                        id="ql-vol-pair",
                                                        options=[{"label": p, "value": p} for p in ["USDCNH", "USDJPY", "EURUSD", "GBPUSD", "USDSGD"]],
                                                        value="USDCNH",
                                                    ),
                                                ],
                                                md=2,
                                            ),
                                            dbc.Col(
                                                [
                                                    html.Label("Tenor"),
                                                    dbc.Select(
                                                        id="ql-vol-tenor",
                                                        options=[{"label": t, "value": t} for t in ["1M", "3M", "6M", "1Y"]],
                                                        value="3M",
                                                    ),
                                                ],
                                                md=2,
                                            ),
                                            dbc.Col([html.Label("Spot"), dbc.Input(id="ql-vol-spot", type="number", value=7.25, step=0.0001)], md=2),
                                            dbc.Col(
                                                [
                                                    html.Label("Expiry"),
                                                    dcc.DatePickerSingle(id="ql-vol-expiry", date=today + _dt.timedelta(days=90), display_format="YYYY-MM-DD"),
                                                ],
                                                md=2,
                                            ),
                                            dbc.Col([html.Label("RF Rate (%)"), dbc.Input(id="ql-vol-rf", type="number", value=5.25, step=0.1)], md=2),
                                            dbc.Col([html.Label("Foreign Rate (%)"), dbc.Input(id="ql-vol-div", type="number", value=2.5, step=0.1)], md=2),
                                        ],
                                        className="g-3 mb-3",
                                    ),
                                    dbc.Checklist(
                                        id="ql-vol-include-10d",
                                        options=[{"label": "Include 10-delta wings", "value": "include_10d"}],
                                        value=["include_10d"],
                                        switch=True,
                                        className="mb-3",
                                    ),
                                    dbc.Button("Fetch Vol Surface", id="ql-vol-surface-btn", color="primary", className="mb-3"),
                                    dcc.Loading(html.Div(id="ql-vol-surface-status")),
                                ],
                                className="p-3 border border-top-0 rounded-bottom",
                            )
                        ],
                    ),
                    dbc.Tab(
                        label="Implied Volatility",
                        tab_id="quantlib-implied-vol-tab",
                        id="quantlib-implied-vol-tab",
                        children=[
                            html.Div(
                                [
                                    dbc.Row(
                                        [
                                            dbc.Col([html.Label("Market Price"), dbc.Input(id="ql-iv-price", type="number", value=0.1, step=0.0001)], md=2),
                                            dbc.Col([html.Label("Spot"), dbc.Input(id="ql-iv-spot", type="number", value=7.25, step=0.0001)], md=2),
                                            dbc.Col([html.Label("Strike"), dbc.Input(id="ql-iv-strike", type="number", value=7.30, step=0.0001)], md=2),
                                            dbc.Col(
                                                [
                                                    html.Label("Expiry"),
                                                    dcc.DatePickerSingle(id="ql-iv-expiry", date=today + _dt.timedelta(days=90), display_format="YYYY-MM-DD"),
                                                ],
                                                md=2,
                                            ),
                                            dbc.Col(
                                                [
                                                    html.Label("Option Type"),
                                                    dbc.Select(
                                                        id="ql-iv-type",
                                                        options=[{"label": "Call", "value": "call"}, {"label": "Put", "value": "put"}],
                                                        value="call",
                                                    ),
                                                ],
                                                md=2,
                                            ),
                                            dbc.Col([html.Label("RF Rate (%)"), dbc.Input(id="ql-iv-rf", type="number", value=5.25, step=0.1)], md=2),
                                        ],
                                        className="g-3 mb-3",
                                    ),
                                    dbc.Button("Solve IV", id="ql-iv-solve-btn", color="primary", className="mb-3"),
                                    dcc.Loading(html.Div(id="ql-iv-results")),
                                ],
                                className="p-3 border border-top-0 rounded-bottom",
                            )
                        ],
                    ),
                    dbc.Tab(
                        label="DNT & Barrier Pricer",
                        tab_id="quantlib-dnt-barrier-tab",
                        id="quantlib-dnt-barrier-tab",
                        children=[
                            html.Div(
                                [
                                    html.P(
                                        "Price continuous Double No-Touch (DNT) barrier options via QuantLib AnalyticDoubleBarrierEngine with finite-difference Greeks.",
                                        className="text-muted",
                                    ),
                                    dbc.Row(
                                        [
                                            dbc.Col([html.Label("Spot"), dbc.Input(id="ql-dnt-spot", type="number", value=6.6745, step=0.0001)], md=2),
                                            dbc.Col([html.Label("Lower Barrier (L)"), dbc.Input(id="ql-dnt-lower", type="number", value=6.5500, step=0.0001)], md=2),
                                            dbc.Col([html.Label("Upper Barrier (U)"), dbc.Input(id="ql-dnt-upper", type="number", value=6.8000, step=0.0001)], md=2),
                                            dbc.Col([html.Label("Volatility (%)"), dbc.Input(id="ql-dnt-vol", type="number", value=6.5, step=0.1)], md=2),
                                            dbc.Col([html.Label("Tenor (Days)"), dbc.Input(id="ql-dnt-days", type="number", value=30, step=1)], md=2),
                                            dbc.Col([html.Label("Payout Notional ($)"), dbc.Input(id="ql-dnt-notional", type="number", value=1_000_000, step=50_000)], md=2),
                                        ],
                                        className="g-3 mb-3",
                                    ),
                                    dbc.Row(
                                        [
                                            dbc.Col([html.Label("Domestic Rate (%)"), dbc.Input(id="ql-dnt-rd", type="number", value=2.10, step=0.05)], md=2),
                                            dbc.Col([html.Label("Foreign Rate (%)"), dbc.Input(id="ql-dnt-rf", type="number", value=4.85, step=0.05)], md=2),
                                            dbc.Col(dbc.Button("Price DNT Barrier", id="ql-dnt-price-btn", color="primary", className="mt-4"), md=3),
                                        ],
                                        className="g-3 mb-3",
                                    ),
                                    dcc.Loading(html.Div(id="ql-dnt-results")),
                                ],
                                className="p-3 border border-top-0 rounded-bottom",
                            )
                        ],
                    ),
                ],
                id="quantlib-options-tabs",
                active_tab="quantlib-vanilla-option-tab",
            ),
        ]
    )


def _create_cross_pair_layout():
    return html.Div(
        [
            html.P("Run the forward scanner across multiple FX pairs and surface the best opportunities.", className="text-muted"),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Textarea(
                            id="ql-xpair-pairs",
                            value="USDCNH, USDHKD, USDJPY, USDSGD, USDKRW",
                            rows=2,
                        ),
                        md=9,
                    ),
                    dbc.Col(dbc.Button("Run Cross-Pair Scan", id="ql-xpair-scan-btn", color="primary"), md=3),
                ],
                className="g-3 mb-3",
            ),
            dcc.Loading(
                [
                    html.Div(id="ql-xpair-metrics", className="mb-3"),
                    html.Div(id="ql-xpair-table", className="mb-3"),
                    dcc.Graph(id="ql-xpair-fig", figure=_empty_figure("Best Carry Spread by Cross-Pair")),
                ]
            ),
        ]
    )


def _bfix_ref_cut_badge(res: dict):
    """Render a compact status badge showing the resolved T/N BFIX reference cut."""
    label = res.get("ref_cut_label") or "BGN (NY EOD)"
    src = str(res.get("close_cut_source") or "daily_close_proxy")
    ts_ok = bool(res.get("timestamp_matched"))
    disp = res.get("window_dispersion_pts")
    is_bfix = src in ("explicit_bfix_cut", "explicit_bfix_window", "explicit_asia_close")
    color = "success" if (is_bfix and ts_ok) else ("warning" if is_bfix else "secondary")
    parts = [f"Ref Cut: {label}"]
    if disp is not None and float(disp) > 0.0:
        parts.append(f"Disp: {float(disp):.2f} pts")
    if is_bfix:
        parts.append("TS Matched" if ts_ok else "Unmatched Spot")
    return dbc.Badge(" | ".join(parts), color=color, className="ms-2")


def _create_roll_monitor_layout():
    return html.Div(
        [
            html.P("Compare quoted forwards against realized rolling short-dated tenors over the same settlement window.", className="text-muted"),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Label("Pair"),
                            dbc.Select(id="ql-roll-pair", options=[{"label": p, "value": p} for p in FX_FALLBACK], value="USDCNH"),
                        ],
                        md=2,
                    ),
                    dbc.Col(
                        [
                            html.Label("Target Tenor"),
                            dbc.Select(id="ql-roll-target", options=[{"label": t, "value": t} for t in ["1W", "2W", "1M", "3M", "6M", "12M"]], value="1W"),
                        ],
                        md=2,
                    ),
                    dbc.Col(
                        [
                            html.Label("Roll Tenor"),
                            dbc.Select(id="ql-roll-roll", options=[{"label": t, "value": t} for t in ["TN", "ON", "SN", "1W", "1M"]], value="TN"),
                        ],
                        md=2,
                    ),
                    dbc.Col(
                        [
                            html.Label("T/N Ref Cut (Time of Day)"),
                            dbc.Select(
                                id="ql-roll-bfix-cut",
                                options=get_bfix_cut_dropdown_options(),
                                value="BGN",
                            ),
                        ],
                        md=3,
                    ),
                    dbc.Col([html.Label("Lookback"), dcc.Slider(id="ql-roll-lookback", min=90, max=365, step=15, value=180)], md=3),
                ],
                className="g-3 mb-3",
            ),
            dbc.Button("Compute Roll Analysis", id="ql-roll-run-btn", color="primary", className="mb-3"),
            dcc.Loading(
                [
                    html.Div(id="ql-roll-summary", className="mb-3"),
                    html.Div(id="ql-roll-metrics", className="mb-3"),
                    html.Div(id="ql-roll-table", className="mb-3"),
                    dbc.Row(
                        [
                            dbc.Col(dcc.Graph(id="ql-roll-diff-fig", figure=_empty_figure("Quoted vs Realized Roll Differential (bps)")), lg=6),
                            dbc.Col(dcc.Graph(id="ql-roll-multi-fig", figure=_empty_figure("Multi-Tenor Roll Comparison")), lg=6),
                        ]
                    ),
                ]
            ),
        ]
    )


def _create_turn_analyzer_layout():
    today = _dt.date.today()
    return html.Div(
        [
            html.P(
                "LSEG Workspace FWDS / Adfin Turn-Impact & Broken-Date Forward Calculator with live market turn stripping, historical similar-turn prediction, and manual override management.",
                className="text-muted",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Label("FX Pair"),
                            dbc.Select(
                                id="ql-turn-pair",
                                options=[{"label": p, "value": p} for p in get_available_fx_universes()],
                                value="USDJPY",
                            ),
                        ],
                        md=2,
                    ),
                    dbc.Col(
                        [
                            html.Label("T/N Ref Cut (Time of Day)"),
                            dbc.Select(
                                id="ql-turn-bfix-cut",
                                options=get_bfix_cut_dropdown_options(),
                                value="ACTIVE_WINDOW",
                            ),
                        ],
                        md=3,
                    ),
                    dbc.Col(
                        [
                            html.Label("Lookahead (Days)"),
                            dbc.Input(id="ql-turn-lookahead", type="number", value=120, min=15, max=365, step=15),
                        ],
                        md=1,
                    ),
                    dbc.Col(
                        [
                            html.Label("Schedule Mode"),
                            dbc.Select(
                                id="ql-turn-schedule-mode",
                                options=[
                                    {"label": "Calendar Days (Daily)", "value": "calendar"},
                                    {"label": "Joint Value Dates (LSEG FWDS)", "value": "value_dates"},
                                ],
                                value="calendar",
                            ),
                        ],
                        md=2,
                    ),
                    dbc.Col(
                        [
                            html.Label("Broken Settlement Date"),
                            dcc.DatePickerSingle(
                                id="ql-turn-broken-date",
                                date=today + _dt.timedelta(days=45),
                                display_format="YYYY-MM-DD",
                            ),
                        ],
                        md=2,
                    ),
                    dbc.Col(
                        dbc.Button("Analyze Turns & Ladder", id="ql-turn-run-btn", color="primary", className="mt-4 w-100"),
                        md=2,
                    ),
                ],
                className="g-3 mb-3",
            ),
            dbc.Card(
                dbc.CardBody(
                    [
                        html.H6("Manual Turn Override Editor (Persists to config/turn_overrides.json)", className="text-info mb-2"),
                        dbc.Row(
                            [
                                dbc.Col(
                                    [
                                        html.Label("Override Scope"),
                                        dbc.Select(
                                            id="ql-turn-override-mode",
                                            options=[
                                                {"label": "Specific Turn Start Date (YYYY-MM-DD)", "value": "date"},
                                                {"label": "Recurring Turn Signature (e.g. Year-End)", "value": "signature"},
                                            ],
                                            value="signature",
                                        ),
                                    ],
                                    md=3,
                                ),
                                dbc.Col(
                                    [
                                        html.Label("Date or Signature Key"),
                                        dbc.Input(id="ql-turn-override-key", type="text", placeholder="e.g. Year-End or 2026-12-30", value="Year-End"),
                                    ],
                                    md=3,
                                ),
                                dbc.Col(
                                    [
                                        html.Label("Jump Rate (bps)"),
                                        dbc.Input(id="ql-turn-override-bps", type="number", value=-150.0, step=5.0),
                                    ],
                                    md=2,
                                ),
                                dbc.Col(
                                    [
                                        html.Label("Note"),
                                        dbc.Input(id="ql-turn-override-note", type="text", placeholder="Desk view / repo squeeze"),
                                    ],
                                    md=2,
                                ),
                                dbc.Col(
                                    html.Div(
                                        [
                                            dbc.Button("Save Override", id="ql-turn-save-btn", color="success", size="sm", className="me-2 mt-4"),
                                            dbc.Button("Clear", id="ql-turn-clear-btn", color="outline-danger", size="sm", className="mt-4"),
                                        ]
                                    ),
                                    md=2,
                                ),
                            ],
                            className="g-2",
                        ),
                    ]
                ),
                className="mb-3",
            ),
            dcc.Loading(
                [
                    html.Div(id="ql-turn-status", className="mb-3"),
                    html.Div(
                        [dcc.Store(id="ql-turn-top-idea-store", data=None, storage_type="session")],
                        id="ql-turn-broken-metrics",
                        className="mb-3",
                    ),
                    html.Div(
                        [
                            dbc.Button("Stage Top Turn Idea to Funnel", id="ql-turn-stage-btn", color="outline-success", size="sm"),
                            html.Div(id="ql-turn-stage-feedback", className="mt-2"),
                        ],
                        className="mb-3",
                    ),
                    dbc.Row(
                        [
                            dbc.Col(dcc.Graph(id="ql-turn-fig-ladder", figure=_empty_figure("Day-by-Day FX Points Ladder (Smooth vs Turn-Adjusted)")), lg=7),
                            dbc.Col(dcc.Graph(id="ql-turn-fig-turns", figure=_empty_figure("Upcoming Turn Jump Rates (bps) & Analog Range")), lg=5),
                        ],
                        className="mb-3",
                    ),
                    html.H5("Upcoming Market-Specific Turns (Predicted & Overridden)", className="mt-2"),
                    html.Div(id="ql-turn-upcoming-table", className="mb-3"),
                    html.H5("Day-by-Day FX Points Ladder (Perspective OLAP)", className="mt-2"),
                    html.Div(id="ql-turn-ladder-table", className="mb-3"),
                    html.H5("Historical Similar-Turn Analogs (TN/ON Realized Jumps)", className="mt-2"),
                    html.Div(id="ql-turn-analogs-table", className="mb-3"),
                ]
            ),
        ]
    )


def layout():
    return dbc.Container(
        [
            html.H2("QuantLib Pricer", className="mb-2 text-primary"),
            html.P("Interest rate curves, FX forward analytics, and options pricing powered by real QuantLib backends.", className="text-muted"),
            _initial_quantlib_provenance_bar(),
            dbc.Tabs(
                [
                    dbc.Tab(label="IR Curves", tab_id="quantlib-ir-curves-tab", id="quantlib-ir-curves-tab", children=[html.Div(_create_ir_curve_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                    dbc.Tab(label="FX Forward Scanner", tab_id="quantlib-fx-forward-tab", id="quantlib-fx-forward-tab", children=[html.Div(_create_fx_scanner_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                    dbc.Tab(label="Turn & Broken-Date (FWDS)", tab_id="quantlib-turn-analyzer-tab", id="quantlib-turn-analyzer-tab", children=[html.Div(_create_turn_analyzer_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                    dbc.Tab(label="Options Pricer", tab_id="quantlib-options-tab", id="quantlib-options-tab", children=[html.Div(_create_options_pricer_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                    dbc.Tab(label="Cross-Pair Scanner", tab_id="quantlib-cross-pair-tab", id="quantlib-cross-pair-tab", children=[html.Div(_create_cross_pair_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                    dbc.Tab(label="Roll Monitor", tab_id="quantlib-roll-monitor-tab", id="quantlib-roll-monitor-tab", children=[html.Div(_create_roll_monitor_layout(), className="p-3 border border-top-0 rounded-bottom")]),
                ],
                id="quantlib-tabs",
                active_tab="quantlib-options-tab",
            ),
        ],
        fluid=True,
        className="mt-4",
    )


@callback(
    Output("ql-opt-spot", "value"),
    Input("ql-fwd-pair", "value"),
    prevent_initial_call=True,
)
def update_options_pricer_spot(pair):
    spot = quantlib_service.get_latest_spot(pair)
    return spot if spot is not None else dash.no_update


@callback(
    Output("ql-dnt-results", "children"),
    Input("ql-dnt-price-btn", "n_clicks"),
    State("ql-dnt-spot", "value"),
    State("ql-dnt-lower", "value"),
    State("ql-dnt-upper", "value"),
    State("ql-dnt-vol", "value"),
    State("ql-dnt-days", "value"),
    State("ql-dnt-notional", "value"),
    State("ql-dnt-rd", "value"),
    State("ql-dnt-rf", "value"),
    prevent_initial_call=False,
)
def run_dnt_barrier_pricer(n_clicks, spot, lower, upper, vol, days, notional, rd, rf):
    try:
        s = float(spot or 0)
        lo = float(lower or 0)
        hi = float(upper or 0)
        v = float(vol or 0) / 100.0
        tau = max(float(days or 30), 1.0) / 365.0
        notional_val = float(notional or 1_000_000.0)
        rd_val = float(rd or 0.0) / 100.0
        rf_val = float(rf or 0.0) / 100.0
        if not (0 < lo < s < hi):
            return dbc.Alert("Spot must lie strictly between Lower Barrier (L) and Upper Barrier (U): 0 < L < Spot < U.", color="warning")
        res = quantlib_service.ql_opt.price_dnt_option(
            spot=s, lower_barrier=lo, upper_barrier=hi, rd=rd_val, rf=rf_val, vol=v, tau=tau, notional=notional_val
        )
        unit_price = float(res.get("price", 0.0))
        pv_usd = float(res.get("notional_usd", unit_price * notional_val))
        surv_prob = float(res.get("survival_prob", min(1.0, max(0.0, unit_price * math.exp(rd_val * tau)))))
        surv_pct = surv_prob * 100.0
        d_delta = float(res.get("delta", 0.0)) * notional_val
        d_gamma = float(res.get("gamma", 0.0)) * notional_val
        d_vega = float(res.get("vega", 0.0)) * notional_val
        d_theta = float(res.get("theta", 0.0)) * notional_val
        return dbc.Row(
            [
                dbc.Col(_metric_card("DNT Fair Value ($)", f"${pv_usd:,.2f}", f"{unit_price * 100.0:.2f}% | {surv_pct:.2f}% Survival"), md=2),
                dbc.Col(_metric_card("Knockout Prob", f"{max(0.0, 100.0 - surv_pct):.2f}%"), md=2),
                dbc.Col(_metric_card("Delta ($ / 1.0 spot)", f"${d_delta:,.2f}"), md=2),
                dbc.Col(_metric_card("Gamma ($ / spot²)", f"${d_gamma:,.2f}"), md=2),
                dbc.Col(_metric_card("Vega ($ / 1% vol)", f"${d_vega:,.2f}"), md=2),
                dbc.Col(_metric_card("Theta ($ / 1D)", f"${d_theta:,.2f}"), md=2),
            ],
            className="g-3",
        )
    except Exception as exc:
        return dbc.Alert(f"DNT pricing error: {exc}", color="danger")


@callback(
    Output("ql-curve-status", "children"),
    Output("ql-curve-table", "children"),
    Output("ql-curve-fwd-table", "children"),
    Output("ql-curve-fig-primary", "figure"),
    Output("ql-curve-fig-secondary", "figure"),
    Input("ql-curve-build-btn", "n_clicks"),
    State("ql-curve-ccy", "value"),
    State("ql-curve-interp", "value"),
    State("ql-curve-data-source", "value"),
    State("ql-curve-manual-table", "data"),
    prevent_initial_call=False,
)
def run_curve_builder(n_clicks, ccy, interp_label, data_source, manual_rows):
    try:
        res = quantlib_service.build_curve(ccy, interp_label, data_source, manual_rows)
        if not res.get("success"):
            return dbc.Alert(f"Curve build error: {res.get('msg')}", color="danger"), no_update, no_update, no_update, no_update
        fig_primary = res.get("fig_primary") or _empty_figure()
        fig_secondary = res.get("fig_secondary") or _empty_figure(res.get("secondary_note", ""))
        apply_plotly_theme(fig_primary)
        apply_plotly_theme(fig_secondary)
        forward_df = res.get("forward_df")
        forward_table = html.Div()
        if forward_df is not None and not forward_df.empty:
            forward_table = html.Div([html.H5("Forward Rate Matrix"), _data_table(forward_df, "ql-curve-fwd-output-table")])
        return (
            dbc.Alert(res.get("status"), color=res.get("status_kind", "info")),
            _data_table(res.get("curve_df"), "ql-curve-output-table"),
            forward_table,
            fig_primary,
            fig_secondary,
        )
    except Exception as exc:
        return dbc.Alert(f"Curve build error: {exc}", color="danger"), no_update, no_update, no_update, no_update


@callback(
    Output("ql-fwd-metrics", "children"),
    Output("ql-fwd-table-container", "children"),
    Output("ql-fwd-fig-comp", "figure"),
    Output("ql-fwd-fig-yld", "figure"),
    Input("ql-fwd-scan-btn", "n_clicks"),
    State("ql-fwd-pair", "value"),
    State("ql-fwd-imply", "value"),
    State("ql-fwd-turns", "value"),
    State("ql-fwd-spot-shock", "value"),
    State("ql-fwd-rate-shock", "value"),
    prevent_initial_call=True,
)
def run_fwd_scan(n_clicks, pair, imply, turns, spot_shock, rate_shock):
    try:
        res = quantlib_service.run_forward_scan(pair, imply, turns, spot_shock, rate_shock)
        if not res.get("success"):
            return dbc.Alert(res.get("msg", "Forward scan failed."), color="warning"), no_update, no_update, no_update
        metrics = dbc.Row(
            [
                dbc.Col(_metric_card("Spot", f"{res['spot']:.4f}"), md=3),
                dbc.Col(_metric_card("Base", res["base_info"]), md=3),
                dbc.Col(_metric_card("Quote", res["quote_info"]), md=3),
                dbc.Col(_metric_card("Best Carry", f"{res['best_carry'][0]} ({res['best_carry'][1]:.2f}%)"), md=3),
            ],
            className="g-3",
        )
        if res.get("turn_banner"):
            metrics = html.Div([metrics, dbc.Alert(res["turn_banner"], color="info", className="mt-3")])
        fig_comp = res.get("fig_comp") or _empty_figure("Composite signal")
        fig_yld = res.get("fig_yld") or _empty_figure("Implied yield")
        apply_plotly_theme(fig_comp)
        apply_plotly_theme(fig_yld)
        table = html.Div([_data_table(res.get("table_df"), "ql-fwd-output-table"), html.Small(res.get("sn_caption", ""), className="text-muted")])
        return metrics, table, fig_comp, fig_yld
    except Exception as exc:
        return dbc.Alert(f"Scanner error: {exc}", color="danger"), no_update, no_update, no_update


@callback(
    Output("ql-opt-results", "children"),
    Input("ql-opt-price-btn", "n_clicks"),
    State("ql-opt-spot", "value"),
    State("ql-opt-strike", "value"),
    State("ql-opt-type", "value"),
    State("ql-opt-exercise", "value"),
    State("ql-opt-expiry", "date"),
    State("ql-opt-vol", "value"),
    State("ql-opt-rf", "value"),
    State("ql-opt-div", "value"),
    State("ql-opt-vol-source", "value"),
    State("ql-store-vol-surface", "data"),
    State("ql-opt-lower-barrier", "value"),
    State("ql-opt-upper-barrier", "value"),
    State("ql-opt-notional", "value"),
    prevent_initial_call=False,
)
def run_options_pricer(n_clicks, spot, strike, opt_type, exercise, expiry, vol, rf, div, vol_source, surface_data, lower_barrier=7.05, upper_barrier=7.26, notional=10000000):
    try:
        if not spot or float(spot) <= 0:
            return dbc.Alert("Spot price must be strictly positive (> 0).", color="warning")
        if not strike or float(strike) <= 0:
            return dbc.Alert("Strike price must be strictly positive (> 0).", color="warning")
        if vol is not None and float(vol) <= 0:
            return dbc.Alert("Volatility must be strictly positive (> 0).", color="warning")
        from datetime import date
        if expiry:
            exp_d = date.fromisoformat(str(expiry)[:10])
            if exp_d <= date.today():
                return dbc.Alert("Option expiry date must be strictly after valuation date (today).", color="warning")
                
        if opt_type == "dnt":
            lb = float(lower_barrier or 7.05)
            ub = float(upper_barrier or 7.26)
            not_val = float(notional or 10_000_000)
            dnt_res = QuantLibDashEngine.price_dnt_option(
                spot=float(spot),
                lower_barrier=lb,
                upper_barrier=ub,
                rd=float(rf or 5.25),
                rf=float(div or 2.5),
                vol=float(vol or 8.5),
                notional=not_val,
                expiry=expiry,
            )
            fig = dnt_res.get("fig") or go.Figure()
            return html.Div([
                dbc.Row([
                    dbc.Col(_metric_card("DNT Price", f"{dnt_res.get('price', 0):.4f}"), md=3),
                    dbc.Col(_metric_card("Premium (%)", f"{dnt_res.get('premium_pct', 0):.2f}%"), md=3),
                    dbc.Col(_metric_card("Cost ($)", f"${dnt_res.get('notional_usd', 0):,.2f}"), md=3),
                    dbc.Col(_metric_card("Delta", f"{dnt_res.get('delta', 0):.4f}"), md=3),
                ], className="g-3 mb-3"),
                dcc.Graph(id="ql-opt-barrier-sweep-fig", figure=fig),
            ])
        elif opt_type in ("uo_call", "do_put"):
            lb = float(lower_barrier or 7.05)
            ub = float(upper_barrier or 7.26)
            not_val = float(notional or 10_000_000)
            bar_res = QuantLibDashEngine.price_barrier_option(
                spot=float(spot),
                strike=float(strike),
                opt_type=opt_type,
                expiry=expiry,
                vol=float(vol or 8.5),
                rf=float(rf or 5.25),
                div=float(div or 2.5),
                lower_barrier=lb,
                upper_barrier=ub,
                notional=not_val,
            )
            fig = bar_res.get("fig") or go.Figure()
            return html.Div([
                dbc.Row([
                    dbc.Col(_metric_card("Barrier Price", f"{bar_res.get('price', 0):.4f}"), md=3),
                    dbc.Col(_metric_card("Cost ($)", f"${bar_res.get('notional_usd', 0):,.2f}"), md=3),
                    dbc.Col(_metric_card("Delta", f"{bar_res.get('delta', 0):.4f}"), md=3),
                    dbc.Col(_metric_card("Gamma", f"{bar_res.get('gamma', 0):.6f}"), md=3),
                ], className="g-3 mb-3"),
                dcc.Graph(id="ql-opt-barrier-sweep-fig", figure=fig),
            ])
            
        service_res = quantlib_service.price_vanilla_option(
            spot, strike, opt_type, exercise, expiry, vol, rf, div, vol_source, surface_data
        )
        if not service_res.get("success"):
            return dbc.Alert(service_res.get("msg", "Pricing failed."), color=service_res.get("kind", "danger"))
        result = service_res.get("result") or {}
        unit_price = float(result.get("price", 0.0))
        unit_delta = float(result.get("delta", 0.0))
        unit_gamma = float(result.get("gamma", 0.0))
        unit_theta = float(result.get("theta", 0.0))
        unit_vega = float(result.get("vega", 0.0))
        not_val = float(notional or 10_000_000.0)
        spot_f = float(spot)
        prem_pct = (unit_price / spot_f) * 100.0
        notional_pv = (unit_price / spot_f) * not_val
        dollar_delta = unit_delta * not_val
        dollar_vega = (unit_vega / spot_f) * not_val
        dollar_theta = (unit_theta / spot_f) * not_val
        return html.Div([
            dbc.Row(
                [
                    dbc.Col(_metric_card("Notional PV ($)", f"${notional_pv:,.2f}", f"{prem_pct:.3f}% of ${not_val:,.0f}"), md=3),
                    dbc.Col(_metric_card("Dollar Delta ($)", f"${dollar_delta:,.2f}"), md=3),
                    dbc.Col(_metric_card("Dollar Vega ($ / 1% vol)", f"${dollar_vega:,.2f}"), md=3),
                    dbc.Col(_metric_card("Dollar Theta ($ / 1D)", f"${dollar_theta:,.2f}"), md=3),
                ],
                className="g-3 mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(_metric_card("Price (unit)", f"{unit_price:.4f}"), md=2),
                    dbc.Col(_metric_card("Delta", f"{unit_delta:.4f}"), md=2),
                    dbc.Col(_metric_card("Gamma", f"{unit_gamma:.6f}"), md=2),
                    dbc.Col(_metric_card("Theta (daily)", f"{unit_theta:.4f}"), md=2),
                    dbc.Col(_metric_card("Vega", f"{unit_vega:.4f}"), md=2),
                ],
                className="g-3",
            ),
        ])
    except Exception as exc:
        return dbc.Alert(f"Pricing error: {exc}", color="danger")


@callback(
    Output("ql-vol-surface-status", "children"),
    Output("ql-store-vol-surface", "data"),
    Input("ql-vol-surface-btn", "n_clicks"),
    State("ql-vol-pair", "value"),
    State("ql-vol-tenor", "value"),
    State("ql-vol-spot", "value"),
    State("ql-vol-expiry", "date"),
    State("ql-vol-rf", "value"),
    State("ql-vol-div", "value"),
    State("ql-vol-include-10d", "value"),
    prevent_initial_call=False,
)
def fetch_vol_surface(n_clicks, pair, tenor, spot, expiry, rf, div, include_10d):
    try:
        data = quantlib_service.fetch_vol_surface(pair, tenor, spot, expiry, rf, div, include_10d)
        return dbc.Alert(f"Vol surface built for {pair} {tenor}. It is available to the vanilla pricer.", color="success"), data
    except Exception as exc:
        return dbc.Alert(f"Vol surface error: {exc}", color="danger"), {"available": False}


@callback(
    Output("ql-iv-results", "children"),
    Input("ql-iv-solve-btn", "n_clicks"),
    State("ql-iv-price", "value"),
    State("ql-iv-spot", "value"),
    State("ql-iv-strike", "value"),
    State("ql-iv-expiry", "date"),
    State("ql-iv-type", "value"),
    State("ql-iv-rf", "value"),
    prevent_initial_call=False,
)
def solve_implied_vol(n_clicks, market_price, spot, strike, expiry, opt_type, rf):
    try:
        if not market_price or float(market_price) <= 0:
            return dbc.Alert("Market option price must be strictly positive (> 0) to solve IV.", color="warning")
        if not spot or float(spot) <= 0:
            return dbc.Alert("Spot price must be strictly positive (> 0).", color="warning")
        if not strike or float(strike) <= 0:
            return dbc.Alert("Strike price must be strictly positive (> 0).", color="warning")
        res = quantlib_service.solve_implied_vol(market_price, spot, strike, expiry, opt_type, rf)
        if not res.get("success"):
            return dbc.Alert(res.get("msg", "IV solve failed."), color=res.get("kind", "danger"))
        return dbc.Alert(f"Implied Volatility: {res['iv'] * 100:.3f}%", color="success")
    except Exception as exc:
        return dbc.Alert(f"IV solve error: {exc}", color="danger")


@callback(
    Output("ql-xpair-metrics", "children"),
    Output("ql-xpair-table", "children"),
    Output("ql-xpair-fig", "figure"),
    Input("ql-xpair-scan-btn", "n_clicks"),
    State("ql-xpair-pairs", "value"),
    prevent_initial_call=True,
)
def run_cross_pair_callback(n_clicks, pairs_text):
    try:
        res = quantlib_service.run_cross_pair_scan_backend(pairs_text)
        if not res.get("success"):
            return dbc.Alert(res.get("msg"), color="warning"), no_update, no_update
        df = res["df"]
        best_carry_value = ""
        if res.get("best_carry_value") is not None:
            best_carry_value = f"{res['best_carry_value']:.2f}%"
        metrics = dbc.Row(
            [
                dbc.Col(_metric_card("Pairs Scanned", str(res["pairs_scanned"])), md=3),
                dbc.Col(_metric_card("Pairs with BUY Signals", str(res["buy_count"])), md=3),
                dbc.Col(_metric_card("Best Carry Pair", res.get("best_carry_pair", ""), best_carry_value), md=3),
            ],
            className="g-3",
        )
        fig = _empty_figure("Best Carry Spread by Pair")
        if {"Pair", "Best Carry (%)"} <= set(df.columns):
            valid = df.dropna(subset=["Best Carry (%)"])
            fig = go.Figure(
                go.Bar(
                    x=valid["Pair"],
                    y=valid["Best Carry (%)"],
                    marker_color=["#00c853" if float(v) > 0 else "#ff1744" for v in valid["Best Carry (%)"]],
                )
            )
            fig.update_layout(title="Best Carry Spread by Pair", yaxis_title="Carry Spread (%)", height=350)
            apply_plotly_theme(fig)
        return metrics, _data_table(df, "ql-xpair-output-table"), fig
    except Exception as exc:
        return dbc.Alert(f"Cross-pair scan error: {exc}", color="danger"), no_update, no_update


@callback(
    Output("ql-roll-summary", "children"),
    Output("ql-roll-metrics", "children"),
    Output("ql-roll-table", "children"),
    Output("ql-roll-diff-fig", "figure"),
    Output("ql-roll-multi-fig", "figure"),
    Input("ql-roll-run-btn", "n_clicks"),
    State("ql-roll-pair", "value"),
    State("ql-roll-target", "value"),
    State("ql-roll-roll", "value"),
    State("ql-roll-lookback", "value"),
    State("ql-roll-bfix-cut", "value"),
    prevent_initial_call=True,
)
def run_roll_monitor(n_clicks, pair, target, roll, lookback, bfix_cut="BGN"):
    try:
        import importlib
        import src.strategies.fwdscanner as _fwd_mod
        importlib.reload(_fwd_mod)
        import src.analytics.engines.roll_monitor_engine as _rme_mod
        importlib.reload(_rme_mod)
        import src.analytics.engines.quantlib_dash_engine as _qe_mod
        importlib.reload(_qe_mod)
        res = _qe_mod.run_roll_monitor_backend(pair, target, roll, lookback, bfix_cut=bfix_cut)
        if not res.get("success"):
            return dbc.Alert(res.get("msg", "Roll monitor failed."), color="warning"), no_update, no_update, no_update, no_update
        summary = dbc.Alert(
            [
                html.Span(
                    f"Spot: {res['spot']:.4f} | {res['quote_ccy']} | Target: {target} | Roll: {roll} | "
                    f"Obs: {len(res['df_complete'])} | Period: spot -> spot+{res['period_days']}d"
                ),
                _bfix_ref_cut_badge(res),
            ],
            color="info",
        )
        last = res.get("last_metrics") or {}
        metrics = dbc.Row(
            [
                dbc.Col(_metric_card("Latest Quoted Pts", f"{last.get('quoted_pts', 0):.2f}"), md=3),
                dbc.Col(_metric_card("Latest Realized Pts", f"{last.get('realized_pts', 0):.2f}"), md=3),
                dbc.Col(_metric_card("Diff (bps)", f"{last.get('diff_bps', 0):.1f}"), md=3),
                dbc.Col(_metric_card("Roll Adv (pts)", f"{last.get('roll_adv', 0):.2f}"), md=3),
            ],
            className="g-3",
        )
        df_complete = res.get("df_complete")
        fig_diff = _empty_figure(f"{pair} {target} Diff (bps)")
        if "Diff (bps)" in df_complete.columns and not df_complete.empty:
            fig_diff = go.Figure(go.Bar(y=df_complete["Diff (bps)"], marker_color=["#00c853" if v > 0 else "#ff1744" for v in df_complete["Diff (bps)"]]))
            fig_diff.add_hline(y=0, line_dash="dot", line_color="grey")
            fig_diff.update_layout(title=f"{pair} {target} Diff (bps)", yaxis_title="Diff (bps)", height=320)
            apply_plotly_theme(fig_diff)

        fig_multi = _empty_figure("Multi-tenor roll comparison")
        multi = res.get("multi") or {}
        if multi.get("success"):
            df_multi = multi.get("df_multi")
            if {"Quoted Prem (%)", "Realized Prem (%)"} <= set(df_multi.columns):
                from src.analytics.curves.tenor_utils import apply_numeric_tenor_xaxis, build_numeric_tenor_axis, tenor_sort_key
                df_multi = df_multi.copy()
                x_col = "Tenor" if "Tenor" in df_multi.columns else df_multi.columns[0]
                df_multi["_sort_k"] = df_multi[x_col].map(tenor_sort_key)
                df_multi = df_multi.sort_values("_sort_k", kind="mergesort").drop(columns=["_sort_k"]).reset_index(drop=True)
                t_labels = df_multi[x_col].astype(str).tolist()
                t_x, _, _ = build_numeric_tenor_axis(t_labels, min_tick_gap_frac=0.04)
                fig_multi = go.Figure()
                fig_multi.add_bar(x=t_x, y=df_multi["Quoted Prem (%)"], customdata=t_labels, name="Quoted Premium")
                fig_multi.add_bar(x=t_x, y=df_multi["Realized Prem (%)"], customdata=t_labels, name=f"Realized via {roll}")
                fig_multi.update_layout(title=f"{pair} Quoted vs Realized Premium by Maturity", barmode="group", height=320)
                apply_numeric_tenor_xaxis(fig_multi, t_labels, title="Maturity (Years)", min_tick_gap_frac=0.04)
                apply_plotly_theme(fig_multi)

        return summary, metrics, _data_table(res.get("df_latest"), "ql-roll-output-table"), fig_diff, fig_multi
    except Exception as exc:
        return dbc.Alert(f"Roll monitor error: {exc}", color="danger"), no_update, no_update, no_update, no_update


@callback(
    Output("ql-turn-status", "children"),
    Output("ql-turn-broken-metrics", "children"),
    Output("ql-turn-fig-ladder", "figure"),
    Output("ql-turn-fig-turns", "figure"),
    Output("ql-turn-upcoming-table", "children"),
    Output("ql-turn-analogs-table", "children"),
    Output("ql-turn-ladder-table", "children"),
    Input("ql-turn-run-btn", "n_clicks"),
    Input("ql-turn-save-btn", "n_clicks"),
    Input("ql-turn-clear-btn", "n_clicks"),
    State("ql-turn-pair", "value"),
    State("ql-turn-lookahead", "value"),
    State("ql-turn-schedule-mode", "value"),
    State("ql-turn-broken-date", "date"),
    State("ql-turn-override-mode", "value"),
    State("ql-turn-override-key", "value"),
    State("ql-turn-override-bps", "value"),
    State("ql-turn-override-note", "value"),
    Input("ql-turn-bfix-cut", "value"),
    prevent_initial_call=True,
)
def run_or_update_turn_analyzer(
    run_clicks,
    save_clicks,
    clear_clicks,
    pair,
    lookahead,
    schedule_mode,
    broken_date,
    override_mode,
    override_key,
    override_bps,
    override_note,
    bfix_cut="BGN",
):
    try:
        try:
            ctx = dash.callback_context
            trig_id = ctx.triggered[0]["prop_id"].split(".")[0] if ctx and ctx.triggered else "ql-turn-run-btn"
        except Exception:
            trig_id = "ql-turn-run-btn"
        status_banner = None

        if trig_id == "ql-turn-save-btn":
            op_res = quantlib_service.save_turn_override_backend(
                pair=pair,
                key=override_key,
                jump_rate_bps=override_bps,
                mode=override_mode,
                note=override_note,
            )
            status_banner = dbc.Alert(op_res.get("msg"), color="success" if op_res.get("success") else "warning")
        elif trig_id == "ql-turn-clear-btn":
            op_res = quantlib_service.clear_turn_override_backend(
                pair=pair,
                key=override_key,
                mode=override_mode,
            )
            status_banner = dbc.Alert(op_res.get("msg"), color="info" if op_res.get("success") else "warning")

        res = quantlib_service.run_turn_analyzer_backend(
            pair=pair,
            lookahead_days=lookahead,
            schedule_mode=schedule_mode,
            broken_date=broken_date,
            bfix_cut=bfix_cut,
        )
        if not res.get("success"):
            return dbc.Alert(res.get("msg", "Turn analysis failed."), color="danger"), no_update, no_update, no_update, no_update, no_update, no_update

        cut_badge = _bfix_ref_cut_badge(res)
        if status_banner is None:
            status_items = [
                html.Span(
                    f"LSEG FWDS Turn & Broken-Date Analysis for {res['pair']} | "
                    f"Spot: {float(res['spot']):.4f} | Valuation Date: {res['val_date']}"
                ),
                cut_badge,
            ]
            if res.get("bfix_warning"):
                status_items.append(html.Div(html.Small(res["bfix_warning"], className="text-muted")))
            status_banner = dbc.Alert(status_items, color="info")
        else:
            status_banner = html.Div([status_banner, html.Div(cut_badge, className="mt-1")])

        brk = res.get("broken_res") or {}
        near_p = brk.get("near_pillar_date", "")
        far_p = brk.get("far_pillar_date", "")
        pillar_delta = f"Pillars: {near_p} -> {far_p}" if near_p and far_p else f"Mode: {brk.get('mode', schedule_mode)}"
        fwd_pts = float(brk.get("forward_points", brk.get("broken_points", 0.0)) or 0.0)
        outright = float(brk.get("outright_forward", brk.get("broken_outright", res.get("spot", 0.0))) or 0.0)
        naive_pts = float(brk.get("naive_linear_points", brk.get("naive_points", 0.0)) or 0.0)
        smooth_slope = float(brk.get("smooth_daily_slope", brk.get("smooth_slope_daily", 0.0)) or 0.0)
        turn_adj = float(brk.get("turn_adjustment_points", brk.get("turn_adjustment", 0.0)) or 0.0)
        turns_spanned = int(brk.get("turns_spanned", len(brk.get("turns_applied", []))) or 0)

        broken_kpi_row = dbc.Row(
            [
                dbc.Col(_metric_card("Broken Date", str(brk.get("broken_date", broken_date or "")), pillar_delta), md=3),
                dbc.Col(_metric_card("Turn-Adjusted Points", f"{fwd_pts:.4f} pips", f"Outright: {outright:.5f}"), md=3),
                dbc.Col(_metric_card("Smooth Points (ex-turn)", f"{naive_pts:.4f} pips", f"Smooth Slope: {smooth_slope:.4f} pts/d"), md=3),
                dbc.Col(_metric_card("Turn Impact Adjustment", f"{turn_adj:+.4f} pips", f"Turns Spanned: {turns_spanned}"), md=3),
            ],
            className="g-3",
        )

        ideas = list(res.get("turn_trade_ideas") or [])
        high_ideas = [it for it in ideas if it.get("trade_conviction") == "HIGH"]
        shown_ideas = high_ideas[:4] if high_ideas else ideas[:4]
        if shown_ideas:
            idea_cols = []
            for idea in shown_ideas:
                sig_txt = str(idea.get("trade_signal", "NEUTRAL"))
                conv_txt = str(idea.get("trade_conviction", "NONE"))
                is_buy = "BUY" in sig_txt
                badge_color = ("success" if is_buy else "danger") if conv_txt == "HIGH" else "warning"
                rc_val = float(idea.get("rich_cheap_bps") or 0.0)
                imp_val = float(idea.get("market_implied_bps") or 0.0)
                pri_val = float(idea.get("prior_rate_bps") or 0.0)
                edge_p = idea.get("expected_edge_pips")
                edge_str = f" | Est. Edge: {float(edge_p):.2f} pips" if edge_p is not None else ""
                idea_cols.append(
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.Div(
                                        [
                                            dbc.Badge(sig_txt, color=badge_color, className="me-2"),
                                            dbc.Badge(conv_txt, color="dark" if conv_txt == "HIGH" else "secondary"),
                                        ],
                                        className="mb-1",
                                    ),
                                    html.H6(
                                        f"{idea.get('signature', '')} ({idea.get('turn_start', '')} -> {idea.get('turn_end', '')})",
                                        className="mb-1",
                                    ),
                                    html.Div(
                                        f"R/C: {rc_val:+.1f} bps (Mkt {imp_val:+.1f} vs Prior {pri_val:+.1f} bps){edge_str}",
                                        className="small text-muted",
                                    ),
                                ]
                            ),
                            className=f"h-100 border-{badge_color}",
                        ),
                        md=6 if len(shown_ideas) <= 2 else 3,
                    )
                )
            heading_txt = (
                f"High-Conviction Turn Trade Ideas (|Rich/Cheap| >= 50 bps) — {len(high_ideas)} Active"
                if high_ideas
                else f"Turn Watchlist (25–50 bps Rich/Cheap) — {len(shown_ideas)} Monitored"
            )
            trade_ideas_panel = html.Div(
                [
                    html.H6(heading_txt, className="mt-3 mb-2 text-info"),
                    dbc.Row(idea_cols, className="g-2"),
                ],
                id="ql-turn-trade-ideas",
            )
        else:
            trade_ideas_panel = html.Div(
                dbc.Alert(
                    "No actionable Rich/Cheap turn mispricings (|R/C| >= 25 bps) detected on live pillars.",
                    color="secondary",
                    className="mt-3 mb-0 py-2",
                ),
                id="ql-turn-trade-ideas",
            )

        top_idea = _extract_top_turn_idea(res["pair"], shown_ideas)
        broken_metrics = html.Div([
            broken_kpi_row,
            trade_ideas_panel,
            dcc.Store(id="ql-turn-top-idea-store", data=top_idea, storage_type="session"),
        ])

        fig_ladder = res.get("fig_ladder") or _empty_figure("Day-by-Day FX Points Ladder")
        fig_turns = res.get("fig_turns") or _empty_figure("Upcoming Turn Jump Rates")
        apply_plotly_theme(fig_ladder)
        apply_plotly_theme(fig_turns)
        fig_ladder.update_layout(margin=dict(t=90, b=55, l=55, r=55))
        fig_turns.update_layout(margin=dict(t=90, b=95, l=55, r=25))

        df_turns = res.get("df_turns")
        df_analogs = res.get("df_analogs")
        df_ladder = res.get("df_ladder")
        turns_table = _data_table(
            df_turns,
            "ql-turn-upcoming-datatable",
            title=f"{res['pair']} Upcoming Market-Specific Turns",
            group_by=["Signature"],
            height=340,
        )
        analogs_table = (
            _data_table(
                df_analogs,
                "ql-turn-analogs-datatable",
                title=f"{res['pair']} Historical Similar-Turn Analogs (TN/ON)",
                group_by=["Signature"],
                height=340,
            )
            if df_analogs is not None and not df_analogs.empty
            else dbc.Alert(
                "No historical TN/ON series found in local store for this pair — using calibrated market-specific priors.",
                color="secondary",
            )
        )
        ladder_table = _data_table(
            df_ladder,
            "ql-turn-ladder-datatable",
            title=f"{res['pair']} Day-by-Day FX Points Ladder ({schedule_mode} mode)",
            group_by=["turn_type"],
            height=420,
        )

        return status_banner, broken_metrics, fig_ladder, fig_turns, turns_table, analogs_table, ladder_table
    except Exception as exc:
        return dbc.Alert(f"Turn analyzer error: {exc}", color="danger"), no_update, no_update, no_update, no_update, no_update, no_update


@callback(
    Output("ql-curve-manual-table", "data", allow_duplicate=True),
    Output("ql-curve-status", "children", allow_duplicate=True),
    Input("ql-curve-load-dao-btn", "n_clicks"),
    State("ql-curve-ccy", "value"),
    prevent_initial_call=True,
)
def load_dao_curve_into_manual_table(n_clicks, ccy):
    """Populate the manual curve table strictly from live DAO snapshots."""
    if not n_clicks:
        return no_update, no_update
    rows, curve_key, as_of_str, err = _load_dao_curve_rows(ccy)
    if rows is None:
        return (
            no_update,
            dbc.Alert(
                f"{DataStatus.UNAVAILABLE.value}: {err} No sample rows were substituted.",
                color="warning",
            ),
        )
    return (
        rows,
        dbc.Alert(
            f"Loaded {len(rows)} live DAO tenors from {curve_key} (as of {as_of_str}).",
            color="success",
        ),
    )


@callback(
    Output("ql-turn-stage-feedback", "children"),
    Input("ql-turn-stage-btn", "n_clicks"),
    State("ql-turn-top-idea-store", "data"),
    prevent_initial_call=True,
)
def stage_top_turn_idea(n_clicks, top_idea):
    """Stage the highest-ranked Turn Rich/Cheap idea into the Trade Idea Funnel."""
    if not n_clicks:
        return no_update
    if not isinstance(top_idea, dict) or not top_idea.get("signature"):
        return dbc.Alert(
            "No active Turn Rich/Cheap idea available to stage. Run Turn Analysis first.",
            color="warning",
            className="py-1 small mb-0",
        )
    pair = str(top_idea.get("pair") or "")
    sig = str(top_idea.get("signature") or "Turn")
    rc_bps = top_idea.get("rich_cheap_bps")
    imp_bps = top_idea.get("market_implied_bps")
    pri_bps = top_idea.get("prior_rate_bps")
    z_proxy = (float(rc_bps) / 25.0) if rc_bps is not None else None
    rationale = f"{top_idea.get('trade_signal', '')} | {top_idea.get('turn_start', '')}->{top_idea.get('turn_end', '')}"
    if imp_bps is not None and pri_bps is not None:
        rationale += f" | Mkt {float(imp_bps):+.1f} vs Prior {float(pri_bps):+.1f} bps"
    return stage_rates_trade_idea(
        structure=f"{sig} Turn ({top_idea.get('trade_signal', 'RV')})",
        legs=[f"{pair} {sig} ({top_idea.get('turn_start', '')} -> {top_idea.get('turn_end', '')})"],
        dv01=None,
        carry_roll_bps=rc_bps,
        z_score=z_proxy,
        source_page="/quantlib",
        currency=pair[:3],
        rationale=rationale,
    )

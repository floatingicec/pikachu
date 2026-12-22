# -*- coding: utf-8 -*-
"""3-Layer Cross-Asset Book Stress & 2nd-Order Greek P&L Lab Component.

Powered directly by:
  - Layer 1: ``MarketEnvironment.from_dao()`` + ``.bump(...)`` + ``compute_greek_pnl_attribution``
  - Layer 2: ``RatesPricerAdapter``, ``FxPricerAdapter``, ``CommoditiesPricerAdapter``
  - Layer 3: ``PricerRegistry`` & ``compute_book_scenario_pnl``

Purely additive component mounted inside ``scenario_tab.py`` with strict
``allow_nan=False`` JSON serialization and AG Grid tables.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Tuple

import dash
from dash import Input, Output, callback, dcc, html
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go

from src.dash_app.components.ag_grid import create_ag_grid
from src.pricing import (
    MarketEnvironment,
    compute_book_scenario_pnl,
    compute_greek_pnl_attribution,
    price_instrument,
)
from src.pricing.common.contracts import (
    BaseInstrument,
    CommodityOptionInstrument,
    FxBarrierInstrument,
    FxDualDigitalInstrument,
    InterestRateSwapInstrument,
)

logger = logging.getLogger(__name__)


def _clean_num(val: Any) -> float | None:
    try:
        f = float(val)
        return round(f, 2) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _build_default_cross_asset_book(env: MarketEnvironment) -> List[BaseInstrument]:
    """Construct a live multi-asset institutional book anchored to current DAO levels."""
    book: List[BaseInstrument] = []
    sgd_5y = env.get_rate("SGD", 5.0)
    if sgd_5y is not None:
        book.append(
            InterestRateSwapInstrument(
                "SGD_5Y_SORA_PAY_10M",
                currency="SGD",
                maturity_years=5,
                fixed_rate=sgd_5y,
                notional=10_000_000.0,
                payer=True,
            )
        )
    usd_5y = env.get_rate("USD", 5.0)
    if usd_5y is not None:
        book.append(
            InterestRateSwapInstrument(
                "USD_5Y_SOFR_RCV_10M",
                currency="USD",
                maturity_years=5,
                fixed_rate=usd_5y,
                notional=10_000_000.0,
                payer=False,
            )
        )
    eur = env.get_fx_spot("EURUSD")
    jpy = env.get_fx_spot("USDJPY")
    if eur and eur > 0:
        book.append(
            FxBarrierInstrument(
                "EURUSD_3M_ERKO_1M",
                pair="EURUSD",
                strike=round(eur * 1.01, 4),
                barrier=round(eur * 1.05, 4),
                tenor_months=3,
                is_call=True,
                monitoring="european",
                notional=1_000_000.0,
            )
        )
    if jpy and jpy > 0:
        book.append(
            FxBarrierInstrument(
                "USDJPY_3M_RKO_SLV_1M",
                pair="USDJPY",
                strike=round(jpy * 1.01, 2),
                barrier=round(jpy * 1.055, 2),
                tenor_months=3,
                is_call=True,
                monitoring="continuous",
                notional=1_000_000.0,
            )
        )
    if eur and jpy and eur > 0 and jpy > 0:
        book.append(
            FxDualDigitalInstrument(
                "EUR_JPY_3M_DUAL_DIG_1M",
                pair1="EURUSD",
                pair2="USDJPY",
                strike1=round(eur * 1.01, 4),
                strike2=round(jpy * 0.99, 2),
                is_call1=True,
                is_call2=False,
                tenor_months=3,
                notional=1_000_000.0,
            )
        )
    gc = env.get_commodity_price("GC", 0)
    if gc and gc > 0 and env.get_commodity_vol("GC") is not None:
        book.append(
            CommodityOptionInstrument(
                "GC_3M_CALL_500OZ",
                symbol="GC",
                strike=round(gc * 1.02, 1),
                tenor_years=0.25,
                is_call=True,
                quantity=5.0,
                contract_multiplier=100.0,
            )
        )
    return book


def compute_cross_asset_lab_payload(
    *,
    usd_bp: float = 50.0,
    sgd_bp: float = 25.0,
    eurusd_pct: float = -2.0,
    usdjpy_pct: float = 2.0,
    fx_vol_pts: float = 1.5,
    corr_shift: float = 0.10,
    gold_pct: float = 3.0,
    data_access=None,
) -> Dict[str, Any]:
    """Run live cross-asset 3-layer stress scenarios and aggregate 2nd-order Greek P&L attribution."""
    env_base = MarketEnvironment.from_dao(
        pairs=("EURUSD", "USDJPY", "USDSGD"),
        tenor_months=(3,),
        curve_keys=("USD_SOFR_OIS", "SGD-OIS", "EUR-OIS", "JPY-OIS"),
        commodities=("GC",),
        data_access=data_access,
    )
    book = _build_default_cross_asset_book(env_base)
    if not book:
        return {"status": "UNAVAILABLE", "reason": "No canonical live curves/spots available in MarketEnvironment."}

    custom_shock: Dict[str, Any] = {
        "rates_bp": {"USD": float(usd_bp), "SGD": float(sgd_bp)},
        "fx_pct": {"EURUSD": float(eurusd_pct) / 100.0, "USDJPY": float(usdjpy_pct) / 100.0},
        "vol_pts": {"ALL": float(fx_vol_pts)},
        "corr_shift": float(corr_shift),
        "commodity_pct": {"GC": float(gold_pct) / 100.0},
    }
    scenarios = {
        "custom_shock": custom_shock,
        "hawkish_usd": {"rates_bp": {"USD": +50.0, "SGD": +25.0}, "fx_pct": {"EURUSD": -0.02, "USDJPY": +0.02}},
        "risk_off_vol": {"fx_pct": {"USDJPY": -0.03}, "vol_pts": {"ALL": +2.0}, "commodity_pct": {"GC": +0.04}},
    }

    df_scen = compute_book_scenario_pnl(book, env_base, scenarios)

    # Aggregate 2nd-Order Greek P&L Attribution on the Custom Shock across the book
    env_custom = env_base.bump(**custom_shock)
    agg_greek: Dict[str, float] = {
        "Delta": 0.0,
        "Gamma": 0.0,
        "Theta": 0.0,
        "Vega": 0.0,
        "Vanna": 0.0,
        "Volga": 0.0,
        "DV01 (Rates)": 0.0,
        "Cega (Corr)": 0.0,
        "Unexplained": 0.0,
    }
    total_actual = 0.0
    for inst in book:
        v0 = price_instrument(inst, env_base)
        v1 = price_instrument(inst, env_custom)
        if not (v0.is_valid and v1.is_valid):
            continue
        d_spot = 0.0
        d_vol = 0.0
        d_rate_bp = 0.0
        d_rho = 0.0
        if inst.instrument_kind == "irs":
            ccy = getattr(inst, "currency", "USD")
            d_rate_bp = float(sgd_bp) if ccy == "SGD" else float(usd_bp)
        elif inst.instrument_kind == "commodity_option":
            gc0 = env_base.get_commodity_price("GC", 0) or 0.0
            d_spot = gc0 * (float(gold_pct) / 100.0)
            d_rate_bp = float(usd_bp)
        elif inst.instrument_kind == "fx_dual_digital":
            d_rho = float(corr_shift)
        else:
            p = getattr(inst, "pair", "")
            sp0 = env_base.get_fx_spot(p) or 0.0
            pct_sh = float(eurusd_pct) if "EUR" in p else float(usdjpy_pct)
            d_spot = sp0 * (pct_sh / 100.0)
            d_vol = float(fx_vol_pts) / 100.0

        attr = compute_greek_pnl_attribution(
            v0,
            v1,
            d_spot=d_spot,
            d_vol=d_vol,
            dt_years=0.0,
            d_rate_bp=d_rate_bp,
            d_rho=d_rho,
        )
        total_actual += attr.actual_pnl_usd
        agg_greek["Delta"] += attr.delta_pnl
        agg_greek["Gamma"] += attr.gamma_pnl
        agg_greek["Theta"] += attr.theta_pnl
        agg_greek["Vega"] += attr.vega_pnl
        agg_greek["Vanna"] += attr.vanna_pnl
        agg_greek["Volga"] += attr.volga_pnl
        agg_greek["DV01 (Rates)"] += attr.rates_pnl
        agg_greek["Cega (Corr)"] += attr.cega_pnl
        agg_greek["Unexplained"] += attr.unexplained_pnl

    rows_safe: List[Dict[str, Any]] = []
    for rec in df_scen.to_dict("records"):
        rows_safe.append({
            "instrument_id": str(rec.get("instrument_id", "")),
            "asset_class": str(rec.get("asset_class", "")),
            "instrument_kind": str(rec.get("instrument_kind", "")),
            "status": str(rec.get("status", "")),
            "base_pv_usd": _clean_num(rec.get("base_pv_usd")),
            "custom_shock_pnl_usd": _clean_num(rec.get("custom_shock_pnl_usd")),
            "hawkish_usd_pnl_usd": _clean_num(rec.get("hawkish_usd_pnl_usd")),
            "risk_off_vol_pnl_usd": _clean_num(rec.get("risk_off_vol_pnl_usd")),
        })

    return {
        "status": "VALID",
        "as_of_date": env_base.as_of_date.isoformat(),
        "rows": rows_safe,
        "greek_attribution": {k: round(float(v), 2) for k, v in agg_greek.items()},
        "total_actual_pnl_usd": round(total_actual, 2),
    }


def _render_lab_outputs(payload: Dict[str, Any]) -> Tuple[Any, List[Dict[str, Any]], go.Figure, go.Figure]:
    if payload.get("status") != "VALID":
        empty = go.Figure()
        empty.update_layout(template="plotly_dark", height=320, title="Cross-Asset Book Unavailable")
        alert = dbc.Alert(payload.get("reason", "Data unavailable"), color="warning")
        return alert, [], empty, empty

    rows = payload["rows"]
    total_row = next((r for r in rows if r["instrument_id"] == "TOTAL"), {})

    def _fmt_usd(v: Any, signed: bool = False) -> str:
        if v is None:
            return "--"
        f = float(v)
        return (f"{f:+,.0f}" if signed else f"{f:,.0f}") + " USD"

    kpis = dbc.Row(
        className="g-2 mb-3",
        children=[
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("As-Of Snapshot", className="text-muted"), html.H6(payload["as_of_date"], className="mb-0 fw-bold")]), className="border-0 shadow-sm text-center"), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Book Base PV", className="text-muted"), html.H6(_fmt_usd(total_row.get("base_pv_usd")), className="mb-0 fw-bold text-info")]), className="border-0 shadow-sm text-center"), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Custom Shock P&L", className="text-muted"), html.H6(_fmt_usd(total_row.get("custom_shock_pnl_usd"), signed=True), className="mb-0 fw-bold text-warning")]), className="border-0 shadow-sm text-center"), md=3),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Hawkish USD P&L", className="text-muted"), html.H6(_fmt_usd(total_row.get("hawkish_usd_pnl_usd"), signed=True), className="mb-0 fw-bold text-primary")]), className="border-0 shadow-sm text-center"), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Risk-Off Vol P&L", className="text-muted"), html.H6(_fmt_usd(total_row.get("risk_off_vol_pnl_usd"), signed=True), className="mb-0 fw-bold text-success")]), className="border-0 shadow-sm text-center"), md=3),
        ],
    )

    inst_rows = [r for r in rows if r["instrument_id"] != "TOTAL"]
    names = [r["instrument_id"] for r in inst_rows]
    fig_scen = go.Figure()
    fig_scen.add_trace(go.Bar(name="Custom Shock", x=names, y=[r["custom_shock_pnl_usd"] for r in inst_rows], marker_color="#fd7e14"))
    fig_scen.add_trace(go.Bar(name="Hawkish USD", x=names, y=[r["hawkish_usd_pnl_usd"] for r in inst_rows], marker_color="#0d6efd"))
    fig_scen.add_trace(go.Bar(name="Risk-Off Vol", x=names, y=[r["risk_off_vol_pnl_usd"] for r in inst_rows], marker_color="#198754"))
    fig_scen.update_layout(
        title="Cross-Asset Scenario P&L by Instrument (USD)",
        barmode="group",
        template="plotly_dark",
        height=350,
        margin=dict(l=50, r=20, t=42, b=60),
        legend=dict(orientation="h", y=1.12, x=0),
    )

    ga = payload["greek_attribution"]
    g_labels = list(ga.keys())
    g_vals = [ga[k] for k in g_labels]
    g_colors = ["#198754" if v >= 0 else "#dc3545" for v in g_vals]
    fig_greek = go.Figure()
    fig_greek.add_trace(go.Bar(x=g_labels, y=g_vals, marker_color=g_colors, text=[f"{v:+,.0f}" for v in g_vals], textposition="auto"))
    fig_greek.update_layout(
        title=f"2nd-Order Greek P&L Attribution — Custom Shock (Actual: {payload['total_actual_pnl_usd']:+,.0f} USD)",
        template="plotly_dark",
        height=350,
        margin=dict(l=50, r=20, t=42, b=50),
        yaxis_title="Attributed P&L (USD)",
    )

    return kpis, rows, fig_scen, fig_greek


def build_cross_asset_book_lab_layout() -> html.Div:
    """Layout for the 3-Layer Cross-Asset Book Stress Lab (fast cold build; computes via callback)."""
    empty_fig = go.Figure()
    empty_fig.update_layout(template="plotly_dark", height=350, title="Click 'Run 3-Layer Stress' or open tab to compute")

    return html.Div([
        html.H5("🌐 3-Layer Cross-Asset Book Stress & 2nd-Order Greek P&L Lab"),
        html.P(
            "Single immutable MarketEnvironment.from_dao() snapshot (Rates + FX SABR-SLV Exotics + Dual Digital + Commodity Black-76) shocked purely in-memory via env.bump(...).",
            className="text-muted small mb-3",
        ),
        dbc.Card(
            className="mb-3 border-secondary",
            children=dbc.CardBody([
                dbc.Row([
                    dbc.Col([dbc.Label("USD Rates (bps)", className="small fw-bold"), dbc.Input(id="xl3-usd-bp", type="number", value=50, step=5, size="sm")], md=2, sm=4),
                    dbc.Col([dbc.Label("SGD Rates (bps)", className="small fw-bold"), dbc.Input(id="xl3-sgd-bp", type="number", value=25, step=5, size="sm")], md=2, sm=4),
                    dbc.Col([dbc.Label("EURUSD (%)", className="small fw-bold"), dbc.Input(id="xl3-eur-pct", type="number", value=-2.0, step=0.5, size="sm")], md=2, sm=4),
                    dbc.Col([dbc.Label("USDJPY (%)", className="small fw-bold"), dbc.Input(id="xl3-jpy-pct", type="number", value=2.0, step=0.5, size="sm")], md=2, sm=4),
                    dbc.Col([dbc.Label("FX Vol (pts)", className="small fw-bold"), dbc.Input(id="xl3-vol-pts", type="number", value=1.5, step=0.25, size="sm")], md=1, sm=4),
                    dbc.Col([dbc.Label("Δρ Corr", className="small fw-bold"), dbc.Input(id="xl3-corr", type="number", value=0.10, step=0.05, size="sm")], md=1, sm=4),
                    dbc.Col([dbc.Label("Gold (%)", className="small fw-bold"), dbc.Input(id="xl3-gc-pct", type="number", value=3.0, step=0.5, size="sm")], md=1, sm=4),
                    dbc.Col([dbc.Label("\u00a0", className="small d-block"), dbc.Button("Run Stress", id="xl3-run-btn", color="primary", size="sm", className="w-100 fw-bold")], md=1, sm=4),
                ], className="g-2 align-items-end"),
            ]),
        ),
        dcc.Loading([
            html.Div(id="xl3-kpi-strip"),
            html.Div(
                className="mb-3",
                children=create_ag_grid(
                    [],
                    id="xl3-book-table",
                    title="Cross-Asset Book Scenario P&L Matrix (USD)",
                    auto_height=True,
                    pagination=False,
                    floating_filter=False,
                    csv_filename="cross_asset_3layer_stress.csv",
                    column_defs=[
                        {"field": "instrument_id", "headerName": "INSTRUMENT", "pinned": "left", "minWidth": 190},
                        {"field": "asset_class", "headerName": "ASSET CLASS", "minWidth": 110},
                        {"field": "instrument_kind", "headerName": "KIND", "minWidth": 125},
                        {"field": "status", "headerName": "STATUS", "minWidth": 90},
                        {"field": "base_pv_usd", "headerName": "BASE PV (USD)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toLocaleString(undefined, {maximumFractionDigits: 0})"}},
                        {"field": "custom_shock_pnl_usd", "headerName": "CUSTOM SHOCK (USD)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toLocaleString(undefined, {maximumFractionDigits: 0})"}},
                        {"field": "hawkish_usd_pnl_usd", "headerName": "HAWKISH USD (USD)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toLocaleString(undefined, {maximumFractionDigits: 0})"}},
                        {"field": "risk_off_vol_pnl_usd", "headerName": "RISK-OFF VOL (USD)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toLocaleString(undefined, {maximumFractionDigits: 0})"}},
                    ],
                ),
            ),
            dbc.Row([
                dbc.Col(dcc.Graph(id="xl3-scen-bar", figure=empty_fig), md=6),
                dbc.Col(dcc.Graph(id="xl3-greek-bar", figure=empty_fig), md=6),
            ]),
        ]),
    ])


@callback(
    Output("xl3-kpi-strip", "children"),
    Output("xl3-book-table", "rowData"),
    Output("xl3-scen-bar", "figure"),
    Output("xl3-greek-bar", "figure"),
    Input("scenario-tabs", "active_tab"),
    Input("xl3-run-btn", "n_clicks"),
    Input("xl3-usd-bp", "value"),
    Input("xl3-sgd-bp", "value"),
    Input("xl3-eur-pct", "value"),
    Input("xl3-jpy-pct", "value"),
    Input("xl3-vol-pts", "value"),
    Input("xl3-corr", "value"),
    Input("xl3-gc-pct", "value"),
    prevent_initial_call=False,
)
def update_cross_asset_book_lab(active_tab, _n_clicks, usd_bp, sgd_bp, eur_pct, jpy_pct, vol_pts, corr_sh, gc_pct):
    if active_tab != "three-layer-book":
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update
    try:
        payload = compute_cross_asset_lab_payload(
            usd_bp=float(usd_bp if usd_bp is not None else 50.0),
            sgd_bp=float(sgd_bp if sgd_bp is not None else 25.0),
            eurusd_pct=float(eur_pct if eur_pct is not None else -2.0),
            usdjpy_pct=float(jpy_pct if jpy_pct is not None else 2.0),
            fx_vol_pts=float(vol_pts if vol_pts is not None else 1.5),
            corr_shift=float(corr_sh if corr_sh is not None else 0.10),
            gold_pct=float(gc_pct if gc_pct is not None else 3.0),
        )
        return _render_lab_outputs(payload)
    except Exception as exc:
        logger.error("3-Layer Cross-Asset Book Lab error: %s", exc)
        return _render_lab_outputs({"status": "UNAVAILABLE", "reason": str(exc)})

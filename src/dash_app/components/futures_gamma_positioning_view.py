# -*- coding: utf-8 -*-
"""Live Futures Dealer Gamma (GEX) & Positioning Dashboard Component (ES1, NQ1, TY1, FV1, TU1).

Mounted inside ``cta_analysis_tab.py`` as a dedicated tab. Strictly Zero-Mock,
uses AG Grid (``create_ag_grid``), and guarantees strict ``allow_nan=False`` JSON.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import dash
from dash import Input, Output, State, callback, ctx, dcc, html
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.dash_app.components.ag_grid import create_ag_grid
from src.data.access.providers.ibkr import (
    FUTURES_SPECS,
    fetch_live_futures_quotes,
    refresh_all_ibkr_gamma_and_oi,
)
from src.risk.futures_gamma_positioning_engine import (
    MAJOR_FUTURES_ORDER,
    compute_all_markets_overview,
    compute_futures_gex_profile,
    compute_futures_positioning_detail,
)

logger = logging.getLogger(__name__)


def _num(val: Any, digits: int = 2) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _fmt(val: Any, digits: int = 2, signed: bool = False, suffix: str = "") -> str:
    n = _num(val, digits)
    if n is None:
        return "—"
    fmt_s = f"{n:+,.{digits}f}" if signed else f"{n:,.{digits}f}"
    return f"{fmt_s}{suffix}"


def _empty_fig(title: str, subtitle: str = "No live data available") -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        title=title,
        template="plotly_dark",
        height=350,
        margin=dict(l=50, r=25, t=44, b=42),
        annotations=[
            dict(
                text=subtitle,
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.5,
                showarrow=False,
                font=dict(size=12, color="#94a3b8"),
            )
        ],
    )
    return fig


def _build_strike_gex_figure(gex: Dict[str, Any]) -> go.Figure:
    mk = gex.get("market_key", "")
    lbl = gex.get("label", mk)
    if gex.get("status") != "VALID" or not gex.get("strike_profile"):
        return _empty_fig(
            f"{mk} ({lbl}) — Strike-by-Strike Dealer Gamma (GEX)",
            gex.get("reason", "Option Open Interest unavailable."),
        )

    prof = gex["strike_profile"]
    strikes = [p["strike"] for p in prof]
    call_g = [p["call_gex"] for p in prof]
    put_g = [p["put_gex"] for p in prof]
    net_g = [p["net_gex"] for p in prof]
    pin_g = [p["pin_gex"] for p in prof]
    unit = gex.get("unit", "")

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=strikes, y=call_g, name="Call GEX (+)", marker_color="rgba(25, 135, 84, 0.80)",
        customdata=[p["call_oi"] for p in prof],
        hovertemplate="Strike %{x}<br>Call GEX: %{y:+.2f} " + unit + "<br>Call OI: %{customdata:,}<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        x=strikes, y=put_g, name="Put GEX (−)", marker_color="rgba(220, 53, 69, 0.80)",
        customdata=[p["put_oi"] for p in prof],
        hovertemplate="Strike %{x}<br>Put GEX: %{y:+.2f} " + unit + "<br>Put OI: %{customdata:,}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=strikes, y=net_g, name="Net Signed GEX", mode="lines+markers",
        line=dict(color="#ffc107", width=2.5), marker=dict(size=5),
    ))
    fig.add_trace(go.Scatter(
        x=strikes, y=pin_g, name="Gross Pin-Gamma (|C|+|P|)", mode="lines",
        line=dict(color="#0dcaf0", width=1.8, dash="dot"),
    ))

    spot = gex.get("spot")
    if spot is not None:
        fig.add_vline(x=spot, line_color="#ffffff", line_width=2, line_dash="dash",
                      annotation_text=f"Spot {spot}", annotation_position="top")
    flip = gex.get("gamma_flip")
    if flip is not None:
        fig.add_vline(x=flip, line_color="#fd7e14", line_width=1.8, line_dash="dot",
                      annotation_text=f"Flip {flip}", annotation_position="bottom")

    fig.update_layout(
        title=f"{mk} ({lbl}) — Strike-by-Strike Dealer Gamma ({unit})",
        barmode="relative",
        template="plotly_dark",
        height=360,
        margin=dict(l=55, r=20, t=46, b=42),
        xaxis_title="Option Strike",
        yaxis_title=f"Gamma Exposure ({unit})",
        legend=dict(orientation="h", y=1.12, x=0),
    )
    return fig


def _build_spot_gex_curve_figure(gex: Dict[str, Any]) -> go.Figure:
    mk = gex.get("market_key", "")
    lbl = gex.get("label", mk)
    if gex.get("status") != "VALID" or not gex.get("spot_curve"):
        return _empty_fig(
            f"{mk} ({lbl}) — Net Dealer GEX Profile vs. Spot",
            gex.get("reason", "Option Open Interest unavailable."),
        )

    curve = gex["spot_curve"]
    xs = [c["spot"] for c in curve]
    ys_net = [c["net_gex"] for c in curve]
    ys_pin = [c["pin_gex"] for c in curve]
    unit = gex.get("unit", "")

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=xs, y=[y if y >= 0 else 0.0 for y in ys_net],
        fill="tozeroy", mode="none", fillcolor="rgba(25, 135, 84, 0.22)",
        name="Long Gamma Zone", showlegend=True,
    ))
    fig.add_trace(go.Scatter(
        x=xs, y=[y if y < 0 else 0.0 for y in ys_net],
        fill="tozeroy", mode="none", fillcolor="rgba(220, 53, 69, 0.22)",
        name="Short Gamma Zone", showlegend=True,
    ))
    fig.add_trace(go.Scatter(
        x=xs, y=ys_net, mode="lines", name="Net Signed GEX(S)",
        line=dict(color="#ffc107", width=3),
    ))
    fig.add_trace(go.Scatter(
        x=xs, y=ys_pin, mode="lines", name="Gross Pin-Gamma(S)",
        line=dict(color="#0dcaf0", width=1.8, dash="dot"),
    ))
    fig.add_hline(y=0.0, line_color="#6c757d", line_width=1)

    spot = gex.get("spot")
    if spot is not None:
        fig.add_vline(x=spot, line_color="#ffffff", line_width=2, line_dash="dash",
                      annotation_text=f"Live Spot {spot}", annotation_position="top")
    flip = gex.get("gamma_flip")
    if flip is not None:
        fig.add_vline(x=flip, line_color="#fd7e14", line_width=2, line_dash="dot",
                      annotation_text=f"Gamma Flip {flip}", annotation_position="bottom right")

    fig.update_layout(
        title=f"{mk} ({lbl}) — Dealer Gamma Profile Across Spot ({unit})",
        template="plotly_dark",
        height=360,
        margin=dict(l=55, r=20, t=46, b=42),
        xaxis_title="Underlying Futures Price",
        yaxis_title=f"Aggregate GEX ({unit})",
        legend=dict(orientation="h", y=1.12, x=0),
    )
    return fig


def _build_positioning_timeseries_figure(pos: Dict[str, Any]) -> go.Figure:
    mk = pos.get("market_key", "")
    lbl = pos.get("label", mk)
    cot_s = pos.get("cot_series") or []
    px_s = pos.get("price_series") or []
    if not cot_s and not px_s:
        return _empty_fig(f"{mk} ({lbl}) — CFTC TFF Positioning & Price vs. CTA Flip Triggers")

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if cot_s:
        c_dates = [r["date"] for r in cot_s]
        fig.add_trace(
            go.Bar(
                x=c_dates,
                y=[r["lev_money_net"] for r in cot_s],
                name="CFTC Leveraged Funds Net",
                marker_color=[
                    "rgba(25, 135, 84, 0.70)" if (r["lev_money_net"] or 0) >= 0 else "rgba(220, 53, 69, 0.70)"
                    for r in cot_s
                ],
            ),
            secondary_y=False,
        )
        fig.add_trace(
            go.Scatter(
                x=c_dates,
                y=[r["asset_mgr_net"] for r in cot_s],
                name="CFTC Asset Managers Net",
                mode="lines",
                line=dict(color="#0dcaf0", width=2),
            ),
            secondary_y=False,
        )

    if px_s:
        fig.add_trace(
            go.Scatter(
                x=[r["date"] for r in px_s],
                y=[r["close"] for r in px_s],
                name=f"{mk} Futures Close",
                mode="lines",
                line=dict(color="#ffffff", width=2.2),
            ),
            secondary_y=True,
        )
        f20 = pos.get("flip_20d")
        f60 = pos.get("flip_60d")
        if f20 is not None:
            fig.add_hline(y=f20, line_color="#ffc107", line_dash="dot", line_width=1.4,
                          annotation_text=f"CTA 20D Flip {f20}", secondary_y=True)
        if f60 is not None:
            fig.add_hline(y=f60, line_color="#fd7e14", line_dash="dash", line_width=1.4,
                          annotation_text=f"CTA 60D Flip {f60}", secondary_y=True)

    fig.update_layout(
        title=f"{mk} ({lbl}) — Weekly CFTC TFF Positioning vs. Futures Price & CTA Flips",
        template="plotly_dark",
        height=340,
        margin=dict(l=60, r=55, t=46, b=40),
        legend=dict(orientation="h", y=1.14, x=0),
    )
    fig.update_yaxes(title_text="CFTC Net Contracts", secondary_y=False)
    fig.update_yaxes(title_text=f"{mk} Price", secondary_y=True)
    return fig


def _build_kpi_strip(gex: Dict[str, Any], pos: Dict[str, Any]) -> dbc.Row:
    unit = gex.get("unit", "")
    spot_str = _fmt(gex.get("spot") if gex.get("spot") is not None else pos.get("spot"), 4)
    net_gex_str = (
        f"{_fmt(gex.get('net_gex'), 1, signed=True)} {unit}"
        if gex.get("status") == "VALID"
        else "Awaiting OI"
    )
    pin_str = (
        f"{_fmt(gex.get('gross_pin_gex'), 1)} {unit}"
        if gex.get("status") == "VALID"
        else "—"
    )
    flip_str = _fmt(gex.get("gamma_flip"), 4)
    walls_str = f"C {_fmt(gex.get('call_wall'), 2)} / P {_fmt(gex.get('put_wall'), 2)}"
    comp_str = f"{_fmt(pos.get('composite_position_score'), 1, signed=True)} ({pos.get('crowding_regime', '—')})"

    return dbc.Row(
        className="g-2 mb-3",
        children=[
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Active Spot", className="text-muted"), html.H6(spot_str, className="mb-0 fw-bold text-white")]), className="border-0 shadow-sm text-center"), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Net Dealer GEX", className="text-muted"), html.H6(net_gex_str, className="mb-0 fw-bold text-warning")]), className="border-0 shadow-sm text-center"), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Gross Pin-Gamma", className="text-muted"), html.H6(pin_str, className="mb-0 fw-bold text-info")]), className="border-0 shadow-sm text-center"), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Gamma Flip", className="text-muted"), html.H6(flip_str, className="mb-0 fw-bold", style={"color": "#fd7e14"})]), className="border-0 shadow-sm text-center"), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Call / Put Walls", className="text-muted"), html.H6(walls_str, className="mb-0 fw-bold text-light")]), className="border-0 shadow-sm text-center"), md=2),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("Position Score (COT+CTA)", className="text-muted"), html.H6(comp_str, className="mb-0 fw-bold text-success")]), className="border-0 shadow-sm text-center"), md=2),
        ],
    )


def build_futures_gamma_positioning_layout() -> html.Div:
    """Build the Live Futures Gamma (GEX) & Positioning view (fast cold layout)."""
    empty = _empty_fig("Loading Live Futures Gamma & Positioning...")
    market_opts = [
        {"label": f"{mk} — {FUTURES_SPECS[mk]['label']}", "value": mk}
        for mk in MAJOR_FUTURES_ORDER
    ]
    return html.Div([
        dcc.Store(id="fgp-live-spots-store", data={}),
        dbc.Card(
            className="mb-3 border-secondary",
            children=dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        dbc.Label("Select Benchmark Future", className="small fw-bold mb-1"),
                        dcc.Dropdown(
                            id="fgp-market-select",
                            options=market_opts,
                            value="TY1",
                            clearable=False,
                            className="text-dark",
                        ),
                    ], md=4, sm=12),
                    dbc.Col([
                        dbc.Label("IBKR TWS Read-Only Data Controls (127.0.0.1:7496)", className="small fw-bold d-block mb-1"),
                        dbc.Button("⚡ Live Spot Re-Mark (5 Lines)", id="fgp-live-spot-btn", color="info", size="sm", className="me-2 fw-bold"),
                        dbc.Button("🔄 Sync Full Chains & OI (TWS)", id="fgp-sync-tws-btn", color="primary", size="sm", className="fw-bold"),
                    ], md=5, sm=12),
                    dbc.Col([
                        html.Div(id="fgp-status-badge", className="text-md-end small mt-2 mt-md-0"),
                    ], md=3, sm=12),
                ], className="align-items-end g-2"),
            ]),
        ),
        dcc.Loading([
            html.Div(id="fgp-kpi-strip"),
            html.Div(
                className="mb-3",
                children=create_ag_grid(
                    [],
                    id="fgp-overview-grid",
                    title="Major Macro Futures — Dealer Gamma (GEX) & Position Estimate Overview",
                    auto_height=True,
                    pagination=False,
                    floating_filter=False,
                    csv_filename="futures_gamma_positioning.csv",
                    column_defs=[
                        {"field": "market_key", "headerName": "MARKET", "pinned": "left", "minWidth": 90},
                        {"field": "label", "headerName": "CONTRACT", "minWidth": 155},
                        {"field": "spot", "headerName": "SPOT", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(3)"}},
                        {"field": "futures_oi", "headerName": "FUTURES OI", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toLocaleString()"}},
                        {"field": "net_gex", "headerName": "NET GEX", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(1)"}},
                        {"field": "gross_pin_gex", "headerName": "PIN GAMMA", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(1)"}},
                        {"field": "gex_unit", "headerName": "UNIT", "minWidth": 115},
                        {"field": "gamma_flip", "headerName": "GAMMA FLIP", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(3)"}},
                        {"field": "call_wall", "headerName": "CALL WALL", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(2)"}},
                        {"field": "put_wall", "headerName": "PUT WALL", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(2)"}},
                        {"field": "atm_iv_pct", "headerName": "ATM IV (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(2)"}},
                        {"field": "lev_money_net", "headerName": "COT LEV NET", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toLocaleString()"}},
                        {"field": "cot_z_3y", "headerName": "COT 3Y Z", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
                        {"field": "cta_signal", "headerName": "CTA SIG", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(2)"}},
                        {"field": "composite_position_score", "headerName": "POS SCORE", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(1)"}},
                        {"field": "crowding_regime", "headerName": "REGIME", "minWidth": 135},
                    ],
                ),
            ),
            dbc.Row([
                dbc.Col(dcc.Graph(id="fgp-strike-gex-fig", figure=empty), md=6),
                dbc.Col(dcc.Graph(id="fgp-spot-curve-fig", figure=empty), md=6),
            ], className="mb-3"),
            dcc.Graph(id="fgp-positioning-fig", figure=empty),
        ]),
    ])


def render_futures_gamma_positioning_view(
    selected_market: str = "TY1",
    *,
    live_spots: Optional[Dict[str, float]] = None,
    status_note: str = "DAO Snapshot Loaded",
    data_access=None,
) -> Tuple[Any, List[Dict[str, Any]], go.Figure, go.Figure, go.Figure, Any]:
    """Pure computation/rendering entrypoint (directly unit-testable)."""
    mk = (selected_market or "TY1").upper()
    spots_map = live_spots or {}
    overview = compute_all_markets_overview(live_spots=spots_map, data_access=data_access)
    gex = compute_futures_gex_profile(mk, live_spot=spots_map.get(mk), data_access=data_access)
    pos = compute_futures_positioning_detail(mk, live_spot=spots_map.get(mk), data_access=data_access)

    kpis = _build_kpi_strip(gex, pos)
    fig_strike = _build_strike_gex_figure(gex)
    fig_curve = _build_spot_gex_curve_figure(gex)
    fig_pos = _build_positioning_timeseries_figure(pos)

    badge_color = "success" if gex.get("status") == "VALID" else "warning"
    badge = dbc.Badge(f"{status_note} · {mk} GEX: {gex.get('status')}", color=badge_color, className="p-2")

    # Strict JSON sanitization on overview rows
    safe_rows: List[Dict[str, Any]] = []
    for rec in overview:
        clean: Dict[str, Any] = {}
        for k, v in rec.items():
            if isinstance(v, float):
                clean[k] = round(v, 4) if math.isfinite(v) else None
            else:
                clean[k] = v
        safe_rows.append(clean)

    return kpis, safe_rows, fig_strike, fig_curve, fig_pos, badge


@callback(
    Output("fgp-kpi-strip", "children"),
    Output("fgp-overview-grid", "rowData"),
    Output("fgp-strike-gex-fig", "figure"),
    Output("fgp-spot-curve-fig", "figure"),
    Output("fgp-positioning-fig", "figure"),
    Output("fgp-status-badge", "children"),
    Output("fgp-live-spots-store", "data"),
    Input("fgp-market-select", "value"),
    Input("fgp-live-spot-btn", "n_clicks"),
    Input("fgp-sync-tws-btn", "n_clicks"),
    State("fgp-live-spots-store", "data"),
    prevent_initial_call=False,
)
def update_futures_gamma_positioning(selected_market, _spot_clicks, _sync_clicks, stored_spots):
    spots_map: Dict[str, float] = dict(stored_spots) if isinstance(stored_spots, dict) else {}
    status_note = "DAO Snapshot"
    try:
        trig = ctx.triggered_id
    except Exception:
        trig = None

    if trig == "fgp-live-spot-btn":
        try:
            q = fetch_live_futures_quotes()
            for mk, info in q.items():
                if info.get("spot") is not None:
                    spots_map[mk] = float(info["spot"])
            status_note = f"Live TWS Spot ({len(spots_map)} mkts)"
        except Exception as exc:
            status_note = f"TWS Spot Unavailable: {exc}"
    elif trig == "fgp-sync-tws-btn":
        try:
            res = refresh_all_ibkr_gamma_and_oi()
            n_opt = res.get("options_chains", {}).get("total_rows", 0)
            status_note = f"TWS Synced ({n_opt} FOP rows)"
            spots_map = {}
        except Exception as exc:
            status_note = f"TWS Sync Error: {exc}"

    kpis, rows, f1, f2, f3, badge = render_futures_gamma_positioning_view(
        selected_market or "TY1",
        live_spots=spots_map,
        status_note=status_note,
    )
    return kpis, rows, f1, f2, f3, badge, spots_map

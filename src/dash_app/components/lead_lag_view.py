# -*- coding: utf-8 -*-
"""Dash AG Grid & Plotly view for Timestamp-Aware Lead-Lag Discovery (`tab-lead-lag`)."""
from __future__ import annotations

import logging
import math
from typing import Any, Callable, Mapping, Optional

import dash
try:
    import dash_ag_grid as dag
    HAS_AG_GRID = True
except ImportError:
    dag = None  # type: ignore[assignment]
    HAS_AG_GRID = False
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, dcc, html, no_update
from plotly.subplots import make_subplots

from src.analytics.lead_lag.engine import LeadLagEngine
from src.analytics.lead_lag.registry import (
    BFIX_UI_CUT_OPTIONS,
    PRESET_UNIVERSES,
    list_series_options,
)
from src.dash_app.components.lead_lag_signal_factory_view import (
    build_signal_factory_layout,
    register_signal_factory_callbacks,
)
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

_BG_DARK = "#111520"
_GRID_COLOR = "#262d3d"
_TEXT_MAIN = "#e6eaf2"
_TEXT_MUTED = "#8d96a8"
_REGISTERED_APP_IDS: set[int] = set()
_SHARED_ENGINE: Optional[LeadLagEngine] = None

_VERDICT_COLORS: dict[str, str] = {
    "CONFIRMED_LEAD": "#20c997",
    "WEAK_UNCONFIRMED": "#ffd43b",
    "REVERSE_LEAD": "#4dabf7",
    "TZ_GAP_ONLY": "#ff922b",
    "STALE_INDEX_LAG": "#f06595",
    "NO_SIGNAL": "#868e96",
    "INSUFFICIENT_DATA": "#fa5252",
}


def _get_default_engine() -> LeadLagEngine:
    """Return process-scoped shared LeadLagEngine (preserves 600s TTL cache)."""
    global _SHARED_ENGINE
    if _SHARED_ENGINE is None:
        _SHARED_ENGINE = LeadLagEngine(cache_ttl_sec=600.0)
    return _SHARED_ENGINE


def _fmt_num(val: Any, fmt: str = ".3f", suffix: str = "") -> str:
    """Format finite numeric value safely, else return 'N/A'."""
    if val is None or isinstance(val, bool):
        return "N/A"
    try:
        fv = float(val)
        return f"{fv:{fmt}}{suffix}" if math.isfinite(fv) else "N/A"
    except (TypeError, ValueError):
        return "N/A"


def _json_safe_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Convert non-finite floats in a screener row to None for AG Grid JSON safety."""
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, float) and not math.isfinite(v):
            out[k] = None
        else:
            out[k] = round(v, 4) if isinstance(v, float) else v
    return out


def _apply_dark_fig(fig: go.Figure, title: str, y_title: str, height: int = 330) -> go.Figure:
    """Apply consistent institutional dark Plotly layout."""
    fig.update_layout(
        title=dict(text=title, x=0.01, y=0.96, yanchor="top", font=dict(size=13, color=_TEXT_MAIN)),
        template="plotly_dark",
        paper_bgcolor=_BG_DARK,
        plot_bgcolor=_BG_DARK,
        height=height,
        margin=dict(l=52, r=42, t=72, b=38),
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.01, x=0.0, font=dict(size=10)),
        yaxis_title=y_title,
    )
    fig.update_xaxes(showgrid=True, gridcolor=_GRID_COLOR, zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor=_GRID_COLOR, zeroline=True, zerolinecolor="rgba(255,255,255,0.22)")
    return fig


def _empty_fig(title: str, msg: str, y_title: str = "", height: int = 330) -> go.Figure:
    """Return dark-themed empty figure with centered message."""
    fig = go.Figure()
    _apply_dark_fig(fig, title, y_title, height=height)
    fig.add_annotation(text=msg, xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False, font=dict(size=12, color=_TEXT_MUTED))
    return fig


def build_status_banner(status: str, warnings: Optional[list[str]] = None) -> html.Div:
    """Render fail-closed DataStatus alert banner."""
    st = str(status or "READY").upper()
    if st == "READY":
        return html.Div(dbc.Alert("Running Lead-Lag Screener automatically for default preset universe...", color="secondary", className="py-2 mb-2 small"))
    if st == "VALID" and not warnings:
        return html.Div(dbc.Alert("DataStatus.VALID — All screened pairs passed PIT & timestamp alignment checks.", color="success", className="py-2 mb-2 small"))
    color = "danger" if "UNAVAILABLE" in st else ("warning" if "DEGRADED" in st else "info")
    msg = "; ".join(str(w) for w in (warnings or [])[:4] if w) or "No eligible observations loaded."
    return html.Div(dbc.Alert(f"DataStatus.{st}: {msg}", color=color, className="py-2 mb-2 small"))


def build_kpi_strip(kpis: Optional[Mapping[str, Any]]) -> html.Div:
    """Render 4-card summary KPI strip for universe screen."""
    k = dict(kpis or {})
    items = [
        ("Pairs Screened", f"{k.get('valid', 0)}/{k.get('total', 0)}" if k else "--", "text-info"),
        ("Confirmed Leads", str(k.get("confirmed", "--")), "text-success"),
        ("TZ-Gap / Stale Flagged", str(int(k.get("tz_gap", 0)) + int(k.get("stale_index", 0))) if k else "--", "text-warning"),
        ("Reverse Leads", str(k.get("reverse", "--")), "text-primary"),
    ]
    return html.Div(
        dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small(lbl, className="text-muted d-block"), html.H5(val, className=f"{cls} mb-0 fw-bold")]), className="bg-dark border-secondary"), xs=6, md=3)
            for lbl, val, cls in items
        ], className="g-2 mb-2")
    )


def _screener_column_defs() -> list[dict[str, Any]]:
    """Define AG Grid column specifications for the lead-lag leaderboard."""
    num_fmt = {"valueFormatter": {"function": "params.value == null ? 'N/A' : d3.format('.3f')(params.value)"}}
    p_fmt = {"valueFormatter": {"function": "params.value == null ? 'N/A' : (params.value < 0.001 ? '<.001' : d3.format('.3f')(params.value))"}}
    return [
        {"field": "pair", "headerName": "Pair (X -> Y)", "pinned": "left", "minWidth": 175, "filter": True},
        {"field": "verdict", "headerName": "Verdict", "minWidth": 155, "filter": True, "cellStyle": {"function": "({'CONFIRMED_LEAD':{color:'#20c997',fontWeight:'700'},'WEAK_UNCONFIRMED':{color:'#ffd43b',fontWeight:'700'},'REVERSE_LEAD':{color:'#4dabf7',fontWeight:'700'},'TZ_GAP_ONLY':{color:'#ff922b',fontWeight:'700'},'STALE_INDEX_LAG':{color:'#f06595',fontWeight:'700'},'INSUFFICIENT_DATA':{color:'#fa5252',fontWeight:'700'}})[params.value] || {color:'#adb5bd'}"}},
        {"field": "alignment_status", "headerName": "Alignment", "minWidth": 148},
        {"field": "effective_freq", "headerName": "Freq", "width": 72},
        {"field": "bfix_cut", "headerName": "Cut", "width": 76},
        {"field": "n_obs", "headerName": "N", "width": 76, "type": "numericColumn"},
        {"field": "best_tradable_lag", "headerName": "Lag*", "width": 76, "type": "numericColumn"},
        {"field": "best_tradable_corr", "headerName": "CCF*", "width": 86, "type": "numericColumn", **num_fmt},
        {"field": "best_tradable_t", "headerName": "HAC t*", "width": 88, "type": "numericColumn", **num_fmt},
        {"field": "q_fdr", "headerName": "q (FDR)", "width": 88, "type": "numericColumn", **p_fmt},
        {"field": "granger_xy_p", "headerName": "Grang X->Y", "width": 102, "type": "numericColumn", **p_fmt},
        {"field": "granger_yx_p", "headerName": "Grang Y->X", "width": 102, "type": "numericColumn", **p_fmt},
        {"field": "oos_r2", "headerName": "OOS R²", "width": 88, "type": "numericColumn", **num_fmt},
        {"field": "cw_p", "headerName": "CW p", "width": 82, "type": "numericColumn", **p_fmt},
        {"field": "purged_r2", "headerName": "Purged R²", "width": 98, "type": "numericColumn", **num_fmt},
        {"field": "plateau", "headerName": "Plateau", "width": 88, "type": "numericColumn", **num_fmt},
        {"field": "gg_share_x", "headerName": "GG Share X", "width": 102, "type": "numericColumn", **num_fmt},
    ]


def build_screener_grid(rows: Optional[list[Mapping[str, Any]]] = None) -> Any:
    """Build dark-themed ``dag.AgGrid`` leaderboard (delegates to shared fallback if absent)."""
    safe_rows = [_json_safe_row(r) for r in (rows or [])]
    if HAS_AG_GRID and dag is not None:
        return dag.AgGrid(
            id="ll-screener-grid",
            className="ag-theme-alpine-dark",
            columnDefs=_screener_column_defs(),
            rowData=safe_rows,
            defaultColDef={"sortable": True, "resizable": True, "filter": False},
            dashGridOptions={
                "rowSelection": "single",
                "animateRows": False,
                "domLayout": "normal",
                "suppressCellFocus": True,
            },
            style={"height": "330px", "width": "100%"},
        )
    from src.dash_app.components.ag_grid import create_ag_grid
    return create_ag_grid(
        safe_rows,
        id="ll-screener-grid",
        column_defs=_screener_column_defs(),
        height=330,
        pagination=False,
        floating_filter=False,
        show_toolbar=False,
    )


def build_ccf_figure(pair_res: Optional[Mapping[str, Any]]) -> go.Figure:
    """Plot cross-correlation bars with Bartlett & HAC 95% bands and TZ-gap lag-1 shading."""
    if not pair_res or pair_res.get("ccf_df") is None or pair_res["ccf_df"].empty:
        return _empty_fig("Cross-Correlation Function (X_{t-k} -> Y_t)", "Run screener or inspect a pair to render CCF.", "Correlation")
    df = pair_res["ccf_df"]
    align = pair_res.get("alignment")
    pair_lbl = f"{pair_res.get('x_id')} -> {pair_res.get('y_id')}"
    colors = ["#20c997" if (k > 0 and c >= 0) else ("#fa5252" if k > 0 else ("#ffd43b" if k == 0 else "#4dabf7")) for k, c in zip(df["lag"], df["corr"].fillna(0.0))]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=df["lag"], y=df["corr"], name="CCF corr", marker_color=colors))
    b_band = 1.96 * df["bartlett_se"]
    h_band = 1.96 * df["hac_se"]
    fig.add_trace(go.Scatter(x=df["lag"], y=b_band, mode="lines", name="±1.96 Bartlett", line=dict(color="#adb5bd", width=1.1, dash="dot")))
    fig.add_trace(go.Scatter(x=df["lag"], y=-b_band, mode="lines", showlegend=False, line=dict(color="#adb5bd", width=1.1, dash="dot")))
    fig.add_trace(go.Scatter(x=df["lag"], y=h_band, mode="lines", name="±1.96 NW-HAC", line=dict(color="#ffd43b", width=1.4, dash="dash")))
    fig.add_trace(go.Scatter(x=df["lag"], y=-h_band, mode="lines", showlegend=False, line=dict(color="#ffd43b", width=1.4, dash="dash")))
    if align is not None and (getattr(align, "lag1_is_tz_gap", False) or getattr(align, "status", "") == "STALE_MATRIX_INDEX"):
        tag = "TZ Gap (lag 1)" if getattr(align, "lag1_is_tz_gap", False) else "Stale Matrix (lag 1)"
        fig.add_vrect(x0=0.5, x1=1.5, fillcolor="rgba(255,146,43,0.22)", line_color="#ff922b", line_dash="dot", annotation_text=tag, annotation_position="top left", annotation_font_size=10)
    return _apply_dark_fig(fig, f"CCF: {pair_lbl} (k > 0: X leads Y)", "Correlation", height=330)


def build_irf_figure(pair_res: Optional[Mapping[str, Any]]) -> go.Figure:
    """Plot cumulative Jordà Local Projections impulse response with 95% HAC CI."""
    if not pair_res or pair_res.get("irf_df") is None or pair_res["irf_df"].empty:
        return _empty_fig("Jordà Local Projections Cumulative IRF (1σ Shock)", "Run screener or inspect a pair to render IRF.", "Cumulative Response")
    df = pair_res["irf_df"].dropna(subset=["beta"])
    if df.empty:
        return _empty_fig("Jordà Local Projections Cumulative IRF (1σ Shock)", "Insufficient observations for LP IRF.", "Cumulative Response")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["horizon"], y=df["ci_high"], mode="lines", line=dict(width=0), showlegend=False))
    fig.add_trace(go.Scatter(x=df["horizon"], y=df["ci_low"], mode="lines", fill="tonexty", fillcolor="rgba(32,201,151,0.20)", line=dict(width=0), name="95% HAC CI"))
    fig.add_trace(go.Scatter(x=df["horizon"], y=df["beta"], mode="lines+markers", name="Cumulative β(h)", line=dict(color="#20c997", width=2.2)))
    pair_lbl = f"{pair_res.get('x_id')} -> {pair_res.get('y_id')}"
    return _apply_dark_fig(fig, f"Jordà LP IRF: {pair_lbl} (1σ X shock)", "Cum. ΔY", height=330)


def build_rolling_figure(pair_res: Optional[Mapping[str, Any]]) -> go.Figure:
    """Plot trailing causal lagged correlation and Newey-West HAC t-statistic."""
    if not pair_res or pair_res.get("rolling_df") is None or pair_res["rolling_df"].empty:
        return _empty_fig("Rolling Lead-Lag Stability", "Insufficient window length or no pair selected.", "Corr")
    df = pair_res["rolling_df"]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=df["date"], y=df["corr"], mode="lines", name="Rolling Corr", line=dict(color="#4dabf7", width=2.0)), secondary_y=False)
    fig.add_trace(go.Scatter(x=df["date"], y=df["hac_t"], mode="lines", name="HAC t-stat (RHS)", line=dict(color="#ffd43b", width=1.4, dash="dot")), secondary_y=True)
    fig.add_hline(y=1.96, line_dash="dash", line_color="rgba(255,212,59,0.35)", secondary_y=True)
    fig.add_hline(y=-1.96, line_dash="dash", line_color="rgba(255,212,59,0.35)", secondary_y=True)
    lag = (pair_res.get("summary") or {}).get("best_tradable_lag")
    _apply_dark_fig(fig, f"Rolling Stability: {pair_res.get('x_id')} -> {pair_res.get('y_id')} (lag={lag})", "Corr", height=310)
    fig.update_yaxes(title_text="HAC t", showgrid=False, secondary_y=True)
    return fig


def build_validation_cards(pair_res: Optional[Mapping[str, Any]]) -> html.Div:
    """Render VECM Price Discovery and 5-Methodology Validation summary cards."""
    if not pair_res or pair_res.get("data_status") == DataStatus.UNAVAILABLE:
        warn = "; ".join(pair_res.get("warnings") or []) if pair_res else "Select a pair row from the leaderboard to inspect diagnostics."
        return html.Div(dbc.Alert(warn, color="secondary", className="py-2 small mb-0"))
    s = pair_res.get("summary") or {}
    vecm = pair_res.get("vecm") or {}
    gr = pair_res.get("granger") or {}
    ty = gr.get("toda_yamamoto") or {}
    reg = pair_res.get("regime") or {}
    verdict = str(s.get("verdict", "NO_SIGNAL"))
    v_clr = _VERDICT_COLORS.get(verdict, "#adb5bd")

    val_lines = [
        f"Verdict: {verdict} (Alignment: {s.get('alignment_status')}, Tradable Lag >= {s.get('tradable_min_lag')})",
        f"1. BH-FDR q-value: {_fmt_num(s.get('q_fdr'))} | Best Tradable Lag={s.get('best_tradable_lag')} (HAC t={_fmt_num(s.get('best_tradable_t'), '.2f')}, p={_fmt_num(s.get('best_tradable_p'))})",
        f"2. Expanding OOS R²: {_fmt_num(s.get('oos_r2'), '.4f')} | Clark-West HAC p: {_fmt_num(s.get('cw_p'))}",
        f"3. Block Bootstrap 95% CI: [{_fmt_num(s.get('boot_low'))}, {_fmt_num(s.get('boot_high'))}]",
        f"4. Purged/Embargoed K-Fold R²: {_fmt_num(s.get('purged_r2'), '.4f')} | Lag Plateau: {_fmt_num(s.get('plateau'), '.2f')}",
        f"5. VIX Regime Corr: High-Vol={_fmt_num(reg.get('high_vol_corr'))} (n={reg.get('high_vol_n', 0)}) vs Low-Vol={_fmt_num(reg.get('low_vol_corr'))} (n={reg.get('low_vol_n', 0)})",
        f"Granger (AIC={gr.get('aic_lag', '?')}): X->Y p={_fmt_num(s.get('granger_xy_p'))} | Y->X p={_fmt_num(s.get('granger_yx_p'))} | TY Wald X->Y p={_fmt_num(ty.get('x_to_y_wald_p'))}",
    ]
    vecm_lines = [
        f"Cointegrated: {'YES' if vecm.get('cointegrated') else 'NO'} (Johansen: {vecm.get('johansen_cointegrated', False)})",
        f"Engle-Granger p-val: {_fmt_num(vecm.get('eg_pvalue'))} | OU Half-Life: {_fmt_num(vecm.get('half_life'), '.1f', ' bars')}",
        f"VECM α_x: {_fmt_num(vecm.get('alpha_x'), '.4f')} | α_y: {_fmt_num(vecm.get('alpha_y'), '.4f')}",
        f"Gonzalo-Granger Share: X={_fmt_num(vecm.get('gg_share_x'), '.2%')} | Y={_fmt_num(vecm.get('gg_share_y'), '.2%')}",
        f"Hasbrouck IS Midpoint: X={_fmt_num(vecm.get('hasbrouck_mid_x'), '.2%')} | Y={_fmt_num(vecm.get('hasbrouck_mid_y'), '.2%')}",
        f"Alignment Note: {s.get('warning') or 'Synchronous close clocks.'}",
    ]
    return html.Div(dbc.Row([
        dbc.Col(dbc.Card([dbc.CardHeader(html.Span("5-Methodology Validation & Granger", style={"color": v_clr, "fontWeight": "700"})), dbc.CardBody([html.Div(t, className="small text-light mb-1") for t in val_lines])], className="bg-dark border-secondary h-100"), md=7),
        dbc.Col(dbc.Card([dbc.CardHeader(html.Span("VECM Price Discovery (Gonzalo-Granger / Hasbrouck)", className="text-info fw-bold")), dbc.CardBody([html.Div(t, className="small text-light mb-1") for t in vecm_lines])], className="bg-dark border-secondary h-100"), md=5),
    ], className="g-2"))


def _build_controls_card() -> dbc.Card:
    """Build top controls panel for presets, frequency, BFIX cut, lag, lookback, and pair picker."""
    preset_opts = [{"label": v["label"], "value": k} for k, v in PRESET_UNIVERSES.items()]
    cut_opts = [{"label": lbl, "value": val} for val, lbl in BFIX_UI_CUT_OPTIONS]
    freq_opts = [{"label": "Daily", "value": "D"}, {"label": "Weekly (Fri)", "value": "W"}, {"label": "Monthly (ME)", "value": "M"}]
    lb_opts = [{"label": "1Y", "value": 365}, {"label": "3Y", "value": 1095}, {"label": "5Y", "value": 1825}, {"label": "Max", "value": 0}]
    ser_opts = list_series_options()
    row1 = dbc.Row([
        dbc.Col([html.Label("Preset Universe", className="small text-muted"), dcc.Dropdown(id="ll-preset", options=preset_opts, value="cross_asset_daily", clearable=False, className="text-dark")], md=3),
        dbc.Col([html.Label("Frequency", className="small text-muted"), dcc.Dropdown(id="ll-freq", options=freq_opts, value="D", clearable=False, className="text-dark")], md=2),
        dbc.Col([html.Label("BFIX FX Cut", className="small text-muted"), dcc.Dropdown(id="ll-bfix-cut", options=cut_opts, value="EOD", clearable=False, className="text-dark")], md=2),
        dbc.Col([html.Label("Lookback", className="small text-muted"), dcc.Dropdown(id="ll-lookback", options=lb_opts, value=1825, clearable=False, className="text-dark")], md=2),
        dbc.Col([html.Label("Max Lag", className="small text-muted"), dcc.Slider(id="ll-max-lag", min=3, max=20, step=1, value=10, marks={3: "3", 10: "10", 20: "20"}, tooltip={"placement": "bottom"})], md=3),
    ], className="g-2 mb-2")
    row2 = dbc.Row([
        dbc.Col([html.Label("Leader (X)", className="small text-muted"), dcc.Dropdown(id="ll-x-series", options=ser_opts, value="SPX", clearable=False, className="text-dark")], md=3),
        dbc.Col([html.Label("Follower (Y)", className="small text-muted"), dcc.Dropdown(id="ll-y-series", options=ser_opts, value="NKY", clearable=False, className="text-dark")], md=3),
        dbc.Col([html.Label("Close-Clock Guard", className="small text-muted d-block"), dbc.Switch(id="ll-sync-only", label="Strictly Tradable Lags Only", value=True, className="text-light small mt-1")], md=3),
        dbc.Col([html.Label("Actions", className="small text-muted d-block"), dbc.ButtonGroup([dbc.Button("Run Screener", id="ll-run-btn", color="primary", size="sm"), dbc.Button("Inspect Pair", id="ll-pair-btn", color="info", size="sm")])], md=3),
    ], className="g-2 align-items-end")
    return dbc.Card(dbc.CardBody([row1, row2]), className="bg-dark border-secondary mb-2")


def render_lead_lag_tab() -> html.Div:
    """Render the ``Lead-Lag Discovery`` sub-tab layout (zero arguments, fast initial paint)."""
    preset_view = html.Div([
        _build_controls_card(),
        html.Div(build_status_banner("READY"), id="ll-status-banner"),
        html.Div(build_kpi_strip(None), id="ll-kpi-strip"),
        html.Div([html.Small("Click any row in the leaderboard to inspect pair charts & VECM/validation diagnostics.", className="text-muted d-block mb-1"), build_screener_grid([])], className="mb-3"),
        dbc.Row([
            dbc.Col(dcc.Graph(id="ll-ccf-chart", figure=build_ccf_figure(None), config={"displayModeBar": False}), lg=6, xs=12),
            dbc.Col(dcc.Graph(id="ll-irf-chart", figure=build_irf_figure(None), config={"displayModeBar": False}), lg=6, xs=12),
        ], className="g-2 mb-2"),
        dbc.Row([dbc.Col(dcc.Graph(id="ll-rolling-chart", figure=build_rolling_figure(None), config={"displayModeBar": False}), xs=12)], className="g-2 mb-2"),
        html.Div(build_validation_cards(None), id="ll-validation-cards"),
    ], className="pt-2")
    return html.Div([
        html.Div([
            html.H5("Timestamp-Aware Lead-Lag Discovery Engine", className="text-info fw-bold mb-0"),
            html.Small("BFIX close-clock synchronization, PIT publication-lag shifting, HAC/Granger/Jordà LP/VECM price discovery, and Systematic All-Macro Signal Factory.", className="text-muted"),
        ], className="mb-2"),
        dbc.Tabs(
            [
                dbc.Tab(label="Preset Universe & Pair Inspector", tab_id="ll-tab-presets", children=[preset_view]),
                dbc.Tab(label="Systematic All-Macro Screener & Signal Factory", tab_id="ll-tab-signal-factory", children=[build_signal_factory_layout()]),
            ],
            id="ll-inner-tabs",
            active_tab="ll-tab-presets",
        ),
    ], className="p-2")


def _register_preset_callback(dash_app: Any) -> None:
    """Sync frequency, BFIX cut, and max lag controls when preset universe changes."""
    @dash_app.callback(
        [Output("ll-freq", "value"), Output("ll-bfix-cut", "value"), Output("ll-max-lag", "value")],
        Input("ll-preset", "value"),
        prevent_initial_call=True,
    )
    def _sync_preset_defaults(preset_key: str):
        info = PRESET_UNIVERSES.get(preset_key or "")
        if not info:
            return no_update, no_update, no_update
        return info.get("default_freq", "D"), info.get("default_bfix_cut") or "EOD", int(info.get("default_max_lag", 10))


def _register_screener_callback(dash_app: Any, get_eng: Callable[[], LeadLagEngine]) -> None:
    """Register universe screener execution callback (auto-runs on tab mount)."""
    @dash_app.callback(
        [Output("ll-status-banner", "children"), Output("ll-kpi-strip", "children"), Output("ll-screener-grid", "rowData"), Output("ll-ccf-chart", "figure"), Output("ll-irf-chart", "figure"), Output("ll-rolling-chart", "figure"), Output("ll-validation-cards", "children")],
        Input("ll-run-btn", "n_clicks"),
        [State("ll-preset", "value"), State("ll-freq", "value"), State("ll-bfix-cut", "value"), State("ll-max-lag", "value"), State("ll-lookback", "value"), State("ll-sync-only", "value")],
        prevent_initial_call=False,
    )
    def _run_screener(n_clicks: int | None, preset: str, freq: str, cut: str, max_lag: int, lookback: int, sync_only: bool):
        cut_arg = None if (not cut or cut == "EOD") else cut
        res = get_eng().screen_universe(preset or "cross_asset_daily", freq=freq, max_lag=int(max_lag or 10), lookback_days=int(lookback if lookback is not None else 1825), bfix_cut=cut_arg, sync_only=bool(sync_only))
        rows = [_json_safe_row(r) for r in res.get("rows", [])]
        top_pair = next((res["pair_results"][r["pair"]] for r in res.get("rows", []) if r.get("data_status") == DataStatus.VALID.value), None)
        return (
            build_status_banner(res["data_status"].value, res.get("warnings")),
            build_kpi_strip(res.get("kpis")),
            rows,
            build_ccf_figure(top_pair),
            build_irf_figure(top_pair),
            build_rolling_figure(top_pair),
            build_validation_cards(top_pair),
        )


def _register_pair_callback(dash_app: Any, get_eng: Callable[[], LeadLagEngine]) -> None:
    """Register single-pair inspect callback (button click or AG Grid row selection)."""
    @dash_app.callback(
        [Output("ll-ccf-chart", "figure", allow_duplicate=True), Output("ll-irf-chart", "figure", allow_duplicate=True), Output("ll-rolling-chart", "figure", allow_duplicate=True), Output("ll-validation-cards", "children", allow_duplicate=True), Output("ll-status-banner", "children", allow_duplicate=True)],
        [Input("ll-pair-btn", "n_clicks"), Input("ll-screener-grid", "selectedRows")],
        [State("ll-x-series", "value"), State("ll-y-series", "value"), State("ll-freq", "value"), State("ll-bfix-cut", "value"), State("ll-max-lag", "value"), State("ll-lookback", "value"), State("ll-sync-only", "value")],
        prevent_initial_call=True,
    )
    def _inspect_pair(n_clicks: int, selected_rows: Optional[list[dict[str, Any]]], x_id: str, y_id: str, freq: str, cut: str, max_lag: int, lookback: int, sync_only: bool):
        trig = getattr(dash.ctx, "triggered_id", None)
        if trig == "ll-screener-grid":
            if not selected_rows:
                return (no_update,) * 5
            x_use = str(selected_rows[0].get("x_id") or x_id)
            y_use = str(selected_rows[0].get("y_id") or y_id)
            row_cut = selected_rows[0].get("bfix_cut")
            cut_arg = None if (not row_cut or row_cut == "EOD") else str(row_cut)
        elif n_clicks:
            x_use, y_use = str(x_id), str(y_id)
            cut_arg = None if (not cut or cut == "EOD") else str(cut)
        else:
            return (no_update,) * 5
        pair_res = get_eng().analyze_pair(x_use, y_use, freq=freq or "D", max_lag=int(max_lag or 10), lookback_days=int(lookback if lookback is not None else 1825), bfix_cut=cut_arg, sync_only=bool(sync_only))
        return (
            build_ccf_figure(pair_res),
            build_irf_figure(pair_res),
            build_rolling_figure(pair_res),
            build_validation_cards(pair_res),
            build_status_banner(pair_res["data_status"].value, pair_res.get("warnings")),
        )


def register_lead_lag_callbacks(dash_app: Any, engine_factory: Optional[Callable[[], LeadLagEngine]] = None) -> None:
    """Register all Lead-Lag callbacks once per Dash app instance."""
    app_key = id(dash_app)
    if app_key in _REGISTERED_APP_IDS:
        return
    _REGISTERED_APP_IDS.add(app_key)
    get_eng = engine_factory or _get_default_engine
    _register_preset_callback(dash_app)
    _register_screener_callback(dash_app, get_eng)
    _register_pair_callback(dash_app, get_eng)
    register_signal_factory_callbacks(dash_app)


try:
    from src.dash_app.app import app as _default_dash_app
    register_lead_lag_callbacks(_default_dash_app)
except Exception as _exc:
    logger.debug("Skipping auto-registration on src.dash_app.app: %s", _exc)

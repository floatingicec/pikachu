"""Systematic All-Macro Lead-Lag Screener & Signal Factory Dash view.

Modular companion mounted inside ``lead_lag_view.py`` (``tab-lead-lag``).
Strictly Zero-Mock: fails closed on empty/unavailable UnifiedMacroPanel data
and guarantees strict ``allow_nan=False`` JSON serialization.
"""

from __future__ import annotations

import math
from typing import Any

import dash_bootstrap_components as dbc
from dash import Input, Output, dcc, html
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.analytics.lead_lag.macro_panel import UnifiedMacroPanel
from src.analytics.lead_lag.signal_factory import (
    LeadLagSignalBuilder,
    screen_all_indicators_for_target,
)
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.utils import apply_plotly_theme
from src.data.access.types import DataStatus


_REGISTERED_SF_APPS: set[int] = set()
_SHARED_MACRO_PANEL: UnifiedMacroPanel | None = None


def _get_macro_panel() -> UnifiedMacroPanel:
    """Return process-scoped UnifiedMacroPanel singleton to reuse its 300s TTL cache."""
    global _SHARED_MACRO_PANEL
    if _SHARED_MACRO_PANEL is None:
        _SHARED_MACRO_PANEL = UnifiedMacroPanel()
    return _SHARED_MACRO_PANEL

_TARGET_OPTIONS: list[dict[str, str]] = [
    {"label": "EURUSD (EUR/USD Spot)", "value": "EURUSD"},
    {"label": "USDJPY (USD/JPY Spot)", "value": "USDJPY"},
    {"label": "DXY (US Dollar Index)", "value": "DXY"},
    {"label": "GBPUSD (GBP/USD Spot)", "value": "GBPUSD"},
    {"label": "AUDUSD (AUD/USD Spot)", "value": "AUDUSD"},
    {"label": "USDCNH (USD/CNH Spot)", "value": "USDCNH"},
    {"label": "USDKRW (USD/KRW Spot)", "value": "USDKRW"},
    {"label": "SPX (S&P 500)", "value": "SPX"},
    {"label": "NDX (Nasdaq 100)", "value": "NDX"},
    {"label": "NKY (Nikkei 225)", "value": "NKY"},
    {"label": "HSI (Hang Seng)", "value": "HSI"},
    {"label": "US10Y (US 10Y Treasury Yield)", "value": "US10Y"},
    {"label": "US2Y (US 2Y Treasury Yield)", "value": "US2Y"},
    {"label": "GOLD (Gold Spot/Fut)", "value": "GOLD"},
    {"label": "WTI (WTI Crude)", "value": "WTI"},
    {"label": "COPPER (Copper)", "value": "COPPER"},
    {"label": "HYG (US HY Credit ETF)", "value": "HYG"},
]

_VERDICT_PALETTE: dict[str, str] = {
    "CONFIRMED_LEAD": "#20c997",
    "WEAK_UNCONFIRMED": "#ffd43b",
    "REVERSE_LEAD": "#4dabf7",
    "TZ_GAP_ONLY": "#ff922b",
    "STALE_INDEX_LAG": "#f06595",
    "NO_SIGNAL": "#868e96",
}


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _safe_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    rows: list[dict[str, Any]] = []
    for rec in df.to_dict("records"):
        clean: dict[str, Any] = {}
        for k, v in rec.items():
            if isinstance(v, (float, np.floating)):
                fv = float(v)
                clean[str(k)] = round(fv, 4) if math.isfinite(fv) else None
            elif pd.isna(v):
                clean[str(k)] = None
            else:
                clean[str(k)] = v
        rows.append(clean)
    return rows


def build_signal_factory_layout() -> html.Div:
    """Build lightweight (< 2 ms) static layout for the All-Macro Signal Factory."""
    controls = dbc.Card(
        dbc.CardBody(
            dbc.Row([
                dbc.Col([
                    html.Label("Target Variable", className="small text-muted fw-semibold"),
                    dcc.Dropdown(id="ll-sf-target", options=_TARGET_OPTIONS, value="EURUSD", clearable=False, className="text-dark"),
                ], md=3, sm=6, xs=12),
                dbc.Col([
                    html.Label("Frequency", className="small text-muted fw-semibold"),
                    dcc.Dropdown(
                        id="ll-sf-freq",
                        options=[
                            {"label": "Weekly (W)", "value": "W"},
                            {"label": "Monthly (M)", "value": "M"},
                            {"label": "Daily (D)", "value": "D"},
                        ],
                        value="W",
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=2, sm=6, xs=12),
                dbc.Col([
                    html.Label("Max Lag", className="small text-muted fw-semibold"),
                    dcc.Slider(id="ll-sf-max-lag", min=2, max=12, step=1, value=8, marks={2: "2", 6: "6", 8: "8", 12: "12"}),
                ], md=3, sm=6, xs=12),
                dbc.Col([
                    html.Label("Combination Method", className="small text-muted fw-semibold"),
                    dcc.Dropdown(
                        id="ll-sf-method",
                        options=[
                            {"label": "IC-Weighted (OOS)", "value": "ic_weighted"},
                            {"label": "Equal Z-Score", "value": "equal"},
                            {"label": "Ridge OOS", "value": "ridge_oos"},
                        ],
                        value="ic_weighted",
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=2, sm=6, xs=12),
                dbc.Col([
                    html.Label("\u00a0", className="d-block small"),
                    dbc.Button("Run Screen", id="ll-sf-run-btn", color="primary", className="w-100 fw-semibold"),
                ], md=2, sm=12, xs=12),
            ], className="g-2 align-items-end"),
            className="py-2 px-3",
        ),
        className="bg-dark border-secondary mb-3",
    )
    return html.Div([
        html.Div([
            html.H5("Systematic All-Macro Screener & Signal Factory", className="text-info fw-bold mb-0"),
            html.Small(
                "Screens all PIT-aligned global macro, Citi ToT, FRED, China property/fiscal, Korea flow, and market series "
                "against any target under Benjamini-Hochberg FDR + expanding OOS composite signal construction.",
                className="text-muted",
            ),
        ], className="mb-2"),
        controls,
        dcc.Loading(
            html.Div(
                id="ll-sf-output",
                children=dbc.Alert("Running Systematic All-Macro Screener for EURUSD...", color="secondary", className="py-2 small"),
            )
        ),
    ], className="pt-2")


def _build_sf_kpi_row(target_id: str, screened: int, leaders_df: pd.DataFrame, comp: dict[str, Any]) -> dbc.Row:
    m = comp.get("metrics") or {}
    n_conf = int((leaders_df["verdict"] == "CONFIRMED_LEAD").sum()) if (not leaders_df.empty and "verdict" in leaders_df.columns) else 0
    n_active = int(m.get("n_leaders") or 0)
    curr_sig = _finite(comp.get("current_signal")) or 0.0
    direction = str(comp.get("current_direction") or "NEUTRAL")
    dir_cls = "text-success" if direction == "BULLISH" else ("text-danger" if direction == "BEARISH" else "text-info")
    sharpe = _finite(m.get("sharpe")) or 0.0
    ic_oos = _finite(m.get("ic_oos")) or 0.0
    hit = _finite(m.get("hit_rate_pct")) or 0.0
    max_dd = _finite(m.get("max_dd_pct")) or 0.0
    cagr = _finite(m.get("cagr_pct")) or 0.0

    cards = [
        ("INDICATORS SCREENED", f"{screened:,} Series", f"Target: {target_id} (PIT-aligned)", "text-info"),
        ("CONFIRMED / ACTIVE LEADERS", f"{n_conf} Conf · {n_active} Active", f"Status: {comp.get('data_status').value if hasattr(comp.get('data_status'), 'value') else comp.get('data_status')}", "text-primary"),
        ("LIVE COMPOSITE SIGNAL", f"{curr_sig:+.2f}σ · {direction}", f"Method: {comp.get('method', 'ic_weighted')}", dir_cls),
        ("OOS SIGNAL SHARPE", f"{sharpe:+.2f}", f"OOS Rank IC: {ic_oos:+.3f}", "text-success" if sharpe >= 0 else "text-danger"),
        ("OOS HIT RATE / MAX DD", f"{hit:.1f}% / {max_dd:.1f}%", f"OOS CAGR: {cagr:+.1f}%", "text-warning"),
    ]
    return dbc.Row(
        [
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.Small(t, className="text-muted d-block", style={"fontSize": "0.72rem"}),
                        html.H6(v, className=f"{c} fw-bold mb-0 mt-1"),
                        html.Small(s, className="text-muted", style={"fontSize": "0.74rem"}),
                    ], className="py-2 px-3"),
                    className="h-100 border-secondary",
                ),
                md=True, sm=6, xs=12, className="mb-2",
            )
            for t, v, s, c in cards
        ],
        className="g-2 mb-3",
    )


def _build_leaders_bar_fig(leaders_df: pd.DataFrame, target_id: str) -> go.Figure:
    fig = go.Figure()
    if leaders_df is None or leaders_df.empty:
        fig.add_annotation(text="No leading indicators passed screening.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        fig.update_layout(title=f"Top Leading Indicators for {target_id}", height=360)
        return apply_plotly_theme(fig)

    top = leaders_df.head(15).copy()
    corrs = [_finite(v) or 0.0 for v in top["corr"].tolist()]
    colors = [_VERDICT_PALETTE.get(str(v), "#868e96") for v in top["verdict"].tolist()]
    hovers = [
        f"<b>{r['series_id']}</b> ({r.get('category', '')})<br>{r.get('label', '')}<br>"
        f"Optimal Lag: k*={int(r.get('optimal_lag', 0))}<br>"
        f"Corr: {(_finite(r.get('corr')) or 0.0):+.3f} | HAC t: {(_finite(r.get('hac_t')) or 0.0):+.2f}<br>"
        f"FDR q: {(_finite(r.get('q_fdr')) or 1.0):.3f} | OOS R²: {(_finite(r.get('oos_r2')) or 0.0):+.3f}<br>"
        f"Verdict: {r.get('verdict', '')}"
        for _, r in top.iterrows()
    ]
    fig.add_trace(go.Bar(
        x=top["series_id"].astype(str).tolist(),
        y=[round(c, 4) for c in corrs],
        marker_color=colors,
        text=[f"k={int(k)}" for k in top["optimal_lag"].tolist()],
        textposition="outside",
        customdata=hovers,
        hovertemplate="%{customdata}<extra></extra>",
        name="Lead Corr",
    ))
    fig.add_hline(y=0.0, line_color="#64748b", line_width=1)
    fig.update_layout(
        title=f"Top 15 Leading Indicators → {target_id} (Colored by Verdict, Annotated with Optimal Lag k*)",
        yaxis_title="Lagged Cross-Correlation",
        height=360,
    )
    return apply_plotly_theme(fig)


def _build_contrib_bar_fig(active_df: pd.DataFrame, target_id: str) -> go.Figure:
    fig = go.Figure()
    if active_df is None or active_df.empty:
        fig.add_annotation(text="No active leaders in composite signal.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        fig.update_layout(title=f"Live Signal Attribution → {target_id}", height=360)
        return apply_plotly_theme(fig)

    work = active_df.copy()
    work["c_val"] = pd.to_numeric(work["contribution"], errors="coerce").fillna(0.0)
    work = work.reindex(work["c_val"].abs().sort_values(ascending=False).index)
    vals = [round(float(v), 4) for v in work["c_val"].tolist()]
    hovers = [
        f"<b>{r['series_id']}</b> (Lag k*={int(r.get('optimal_lag', 0))})<br>"
        f"Weight: {(_finite(r.get('weight')) or 0.0):.3f} | Sign: {int(r.get('sign', 0)):+d}<br>"
        f"Latest Z: {(_finite(r.get('latest_z')) or 0.0):+.2f}σ<br>"
        f"Contribution: {(_finite(r.get('contribution')) or 0.0):+.3f}σ"
        for _, r in work.iterrows()
    ]
    fig.add_trace(go.Bar(
        x=work["series_id"].astype(str).tolist(),
        y=vals,
        marker_color=["#20c997" if v >= 0 else "#fa5252" for v in vals],
        text=[f"{v:+.2f}" for v in vals],
        textposition="outside",
        customdata=hovers,
        hovertemplate="%{customdata}<extra></extra>",
        name="Signal Contribution",
    ))
    fig.add_hline(y=0.0, line_color="#64748b", line_width=1)
    fig.update_layout(
        title=f"Live Signal Attribution — Current Bullish (+) vs. Bearish (-) Drivers of {target_id}",
        yaxis_title="Contribution (Z-Score σ)",
        height=360,
    )
    return apply_plotly_theme(fig)


def _build_equity_signal_fig(comp: dict[str, Any], target_id: str) -> go.Figure:
    cum = comp.get("backtest_cum_ret")
    sig = comp.get("signal_series")
    if cum is None or cum.empty:
        fig = go.Figure()
        fig.add_annotation(text="OOS signal backtest series unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        fig.update_layout(title=f"Composite Lead-Lag OOS Backtest ({target_id})", height=380)
        return apply_plotly_theme(fig)

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08, row_heights=[0.65, 0.35])
    dates = [pd.Timestamp(t).strftime("%Y-%m-%d") for t in cum.index]
    cum_vals = [round(float(v) * 100.0, 2) if _finite(v) is not None else None for v in cum.values]
    fig.add_trace(
        go.Scatter(x=dates, y=cum_vals, mode="lines", name="OOS Cum Return (%)", line=dict(color="#00f5d4", width=2.2)),
        row=1, col=1,
    )
    if sig is not None and not sig.empty:
        sig_al = sig.reindex(cum.index)
        sig_vals = [round(float(v), 3) if _finite(v) is not None else 0.0 for v in sig_al.values]
        fig.add_trace(
            go.Bar(
                x=dates,
                y=sig_vals,
                name="Composite Signal (σ)",
                marker_color=["rgba(32,201,151,0.65)" if v >= 0 else "rgba(250,82,82,0.65)" for v in sig_vals],
            ),
            row=2, col=1,
        )
    fig.update_yaxes(title_text="Cum Ret (%)", row=1, col=1)
    fig.update_yaxes(title_text="Signal (σ)", row=2, col=1)
    fig.update_layout(
        title=f"Composite Lead-Lag Signal OOS Backtest & Signal Regime ({target_id} · {comp.get('method', 'ic_weighted')})",
        height=420,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    return apply_plotly_theme(fig)


def _build_leaderboard_table(leaders_df: pd.DataFrame, active_df: pd.DataFrame) -> Any:
    if leaders_df is None or leaders_df.empty:
        return dbc.Alert("No screened indicators available for leaderboard.", color="secondary", className="py-2 small")
    contrib_map = {}
    if active_df is not None and not active_df.empty and "series_id" in active_df.columns:
        contrib_map = dict(zip(active_df["series_id"].astype(str), active_df["contribution"]))

    disp = pd.DataFrame({
        "Indicator": leaders_df["series_id"].astype(str),
        "Label": leaders_df["label"].astype(str),
        "Category": leaders_df["category"].astype(str),
        "Lag k*": leaders_df["optimal_lag"].astype(int),
        "Corr": pd.to_numeric(leaders_df["corr"], errors="coerce").round(3),
        "HAC t": pd.to_numeric(leaders_df["hac_t"], errors="coerce").round(2),
        "FDR q": pd.to_numeric(leaders_df["q_fdr"], errors="coerce").round(4),
        "Granger p": pd.to_numeric(leaders_df["granger_xy_p"], errors="coerce").round(4),
        "OOS R2": pd.to_numeric(leaders_df["oos_r2"], errors="coerce").round(3),
        "Verdict": leaders_df["verdict"].astype(str),
        "Contrib": [round(float(_finite(contrib_map.get(s)) or 0.0), 3) if s in contrib_map else None for s in leaders_df["series_id"].astype(str)],
    })
    return PerspectiveDataTable(
        data=_safe_records(disp),
        columns=[{"name": c, "id": c} for c in disp.columns],
        style_table={"overflowX": "auto", "maxHeight": "360px", "overflowY": "auto"},
        style_header={"backgroundColor": "#1e2430", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111520", "color": "#e2e8f0", "textAlign": "left", "padding": "6px", "fontSize": "12px"},
    )


def render_signal_factory_results(
    target_id: str = "EURUSD",
    freq: str = "W",
    max_lag: int = 8,
    method: str = "ic_weighted",
    *,
    panel: pd.DataFrame | None = None,
    meta: pd.DataFrame | None = None,
) -> html.Div:
    """Run All-Macro Lead-Lag Screener & Signal Builder and return rendered Dash layout."""
    t_id = str(target_id or "EURUSD").strip()
    freq_u = str(freq or "W").upper()
    lag_n = max(2, int(max_lag or 8))
    meth = str(method or "ic_weighted")

    if panel is None:
        try:
            panel, meta = _get_macro_panel().build_wide_panel(freq=freq_u)
        except Exception as exc:
            return html.Div(dbc.Alert(f"DataStatus.UNAVAILABLE: UnifiedMacroPanel failed ({exc}).", color="warning"))

    if panel is None or panel.empty or t_id not in panel.columns:
        return html.Div(
            dbc.Alert(
                f"DataStatus.UNAVAILABLE: Target '{t_id}' not present in unified PIT macro panel ({freq_u}). "
                "No synthetic series were substituted.",
                color="warning",
            )
        )

    leaders_df = screen_all_indicators_for_target(t_id, panel, meta, freq=freq_u, max_lag=lag_n)
    comp = LeadLagSignalBuilder.build_composite_signal(t_id, leaders_df, panel, method=meth)
    if comp.get("data_status") == DataStatus.UNAVAILABLE and leaders_df.empty:
        return html.Div(dbc.Alert(f"DataStatus.UNAVAILABLE: Insufficient overlapping observations for {t_id}.", color="warning"))

    screened = int(leaders_df["screened_count"].iloc[0]) if (not leaders_df.empty and "screened_count" in leaders_df.columns) else max(0, panel.shape[1] - 1)
    active_df = comp.get("active_leaders_df", pd.DataFrame())

    return html.Div([
        _build_sf_kpi_row(t_id, screened, leaders_df, comp),
        dbc.Row([
            dbc.Col(dcc.Graph(id="ll-sf-leaders-bar", figure=_build_leaders_bar_fig(leaders_df, t_id)), lg=6, xs=12, className="mb-3"),
            dbc.Col(dcc.Graph(id="ll-sf-contrib-bar", figure=_build_contrib_bar_fig(active_df, t_id)), lg=6, xs=12, className="mb-3"),
        ], className="g-3"),
        dcc.Graph(id="ll-sf-equity-chart", figure=_build_equity_signal_fig(comp, t_id), className="mb-3"),
        html.H6(f"Systematic Screener Leaderboard — Top {len(leaders_df)} Deep-Validated Indicators ({t_id})", className="mb-2"),
        _build_leaderboard_table(leaders_df, active_df),
    ])


def register_signal_factory_callbacks(dash_app: Any) -> None:
    """Register auto-run Signal Factory callback once per Dash app."""
    app_key = id(dash_app)
    if app_key in _REGISTERED_SF_APPS:
        return
    _REGISTERED_SF_APPS.add(app_key)

    @dash_app.callback(
        Output("ll-sf-output", "children"),
        [
            Input("ll-sf-run-btn", "n_clicks"),
            Input("ll-sf-target", "value"),
            Input("ll-sf-freq", "value"),
            Input("ll-sf-max-lag", "value"),
            Input("ll-sf-method", "value"),
        ],
        prevent_initial_call=False,
    )
    def _run_signal_factory(n_clicks, target_id, freq, max_lag, method):
        return render_signal_factory_results(target_id=target_id, freq=freq, max_lag=max_lag, method=method)


__all__ = [
    "build_signal_factory_layout",
    "register_signal_factory_callbacks",
    "render_signal_factory_results",
]

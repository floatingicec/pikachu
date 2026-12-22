"""BNPP Bimodal Event-Risk FX Vol Dash view component.

Mounted inside ``fxvol_tab.py`` under ``tab-bimodal-event`` ("🎯 Event Risk (Bimodal Vol)").
Strictly Zero-Mock: consumes ``src.pricing.bimodal_event_vol`` (backed by UnifiedDAO),
fails closed on unavailable data, and guarantees ``allow_nan=False`` JSON serialization.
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

from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.utils import apply_plotly_theme
from src.pricing.bimodal_event_vol import DEFAULT_EVENT_PAIRS, run_bimodal_event_analysis


_REGISTERED_BIMODAL_APPS: set[int] = set()


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _clean_series(vals: Any, ndigits: int = 4) -> list[float | None]:
    out: list[float | None] = []
    for v in vals or []:
        fv = _finite(v)
        out.append(round(fv, ndigits) if fv is not None else None)
    return out


def _safe_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for rec in df.to_dict("records"):
        clean: dict[str, Any] = {}
        for k, v in rec.items():
            if isinstance(v, (float, np.floating)):
                fv = float(v)
                clean[k] = round(fv, 4) if math.isfinite(fv) else None
            elif pd.isna(v):
                clean[k] = None
            else:
                clean[k] = v
        rows.append(clean)
    return rows


def build_bimodal_event_layout(default_pair: str = "EURUSD") -> html.Div:
    """Fast (<5 ms) control bar and auto-load container for BNPP Bimodal Event-Risk FX Vol."""
    clean_def = str(default_pair or "EURUSD").replace(" Curncy", "").strip().upper()
    if clean_def not in DEFAULT_EVENT_PAIRS:
        clean_def = "EURUSD"

    controls = dbc.Card(
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Label("Focus FX Pair", className="small text-muted mb-1"),
                    dcc.Dropdown(
                        id="fxv-bi-pair",
                        options=[{"label": p, "value": p} for p in DEFAULT_EVENT_PAIRS],
                        value=clean_def,
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=2, sm=6, xs=12),
                dbc.Col([
                    html.Label("Event Days (1–60)", className="small text-muted mb-1"),
                    dbc.Input(id="fxv-bi-event-days", type="number", min=1, max=60, step=1, value=14, size="sm"),
                ], md=2, sm=6, xs=6),
                dbc.Col([
                    html.Label("Expiry Days (7–90)", className="small text-muted mb-1"),
                    dbc.Input(id="fxv-bi-expiry-days", type="number", min=7, max=90, step=1, value=30, size="sm"),
                ], md=2, sm=6, xs=6),
                dbc.Col([
                    html.Label("Jump A Override % (opt.)", className="small text-muted mb-1"),
                    dbc.Input(
                        id="fxv-bi-jump-override",
                        type="number",
                        min=0.0,
                        max=25.0,
                        step=0.25,
                        value=None,
                        placeholder="Auto (term struct)",
                        size="sm",
                    ),
                ], md=3, sm=6, xs=12),
                dbc.Col([
                    html.Label("\u00a0", className="d-block small mb-1"),
                    dbc.Button("Run Bimodal Pricing", id="fxv-bi-run-btn", color="primary", size="sm", className="w-100 fw-semibold"),
                ], md=3, sm=12, xs=12),
            ], className="g-2 mb-2 align-items-end"),
            dbc.Row([
                dbc.Col([
                    html.Label("Base Event Odds p (%)", className="small text-muted mb-0"),
                    dcc.Slider(
                        id="fxv-bi-prob-a",
                        min=10,
                        max=90,
                        step=5,
                        value=50,
                        marks={10: "10%", 30: "30%", 50: "50%", 70: "70%", 90: "90%"},
                    ),
                ], md=6, xs=12),
                dbc.Col([
                    html.Label("Target Odds Shift p_new (%)", className="small text-muted mb-0"),
                    dcc.Slider(
                        id="fxv-bi-prob-new",
                        min=10,
                        max=90,
                        step=5,
                        value=75,
                        marks={10: "10%", 25: "25%", 50: "50%", 75: "75%", 90: "90%"},
                    ),
                ], md=6, xs=12),
            ], className="g-2"),
        ], className="py-2 px-3"),
        className="bg-dark border-secondary mb-3",
    )

    return html.Div([
        html.Div([
            html.H5("BNPP Bimodal Event-Risk FX Volatility Pricer & Odds-Shift Tracker", className="text-info fw-bold mb-0"),
            html.Small(
                "Closed-form 2-component Garman-Kohlhagen log-normal mixture preserving risk-neutral forward (p·F_A + (1-p)·F_B = F_T): "
                "flat-tail wing dislocation vs. Gaussian BS and odds-shift spot/vol breakdown.",
                className="text-muted",
            ),
        ], className="mb-2"),
        controls,
        dcc.Loading(
            html.Div(
                id="fxv-bi-output",
                children=dbc.Alert("Running BNPP Bimodal Event-Risk FX Vol analysis...", color="secondary", className="py-2 small"),
            )
        ),
    ])


def _build_kpi_row(focus_pair: str, fm: dict[str, Any], prob_a: float, prob_new: float) -> dbc.Row:
    spot = _finite(fm.get("spot"))
    atm_1m = _finite(fm.get("atm_1m_pct"))
    ja = _finite(fm.get("jump_a_pct")) or 0.0
    jb = _finite(fm.get("jump_b_pct")) or 0.0
    edge_25d = _finite(fm.get("gauss_minus_bimodal_25d_call_pct")) or 0.0
    spot_shift = _finite(fm.get("spot_shift_pct")) or 0.0
    vol_shift = _finite(fm.get("fwd_1w_vol_shift_pts")) or 0.0

    spot_str = f"{spot:.4f}" if spot is not None and spot < 20 else (f"{spot:.2f}" if spot is not None else "N/A")
    atm_str = f"1M ATM {atm_1m:.2f}%" if atm_1m is not None else "1M ATM N/A"

    cards = [
        ("FOCUS SPOT & 1M VOL", spot_str, f"{focus_pair} · {atm_str}", "text-info"),
        ("IMPLIED EVENT JUMP", f"{ja:+.2f}% / {jb:+.2f}%", f"Outcome A ({prob_a*100:.0f}%) vs. B ({(1-prob_a)*100:.0f}%)", "text-primary"),
        ("GAUSS − BIMODAL 25D CALL", f"{edge_25d:+.3f}%", "% notional wing overpricing", "text-warning"),
        (f"ODDS SHIFT SPOT ({prob_a*100:.0f}→{prob_new*100:.0f}%)", f"{spot_shift:+.2f}%", "Martingale expected spot move", "text-success" if spot_shift >= 0 else "text-danger"),
        ("ODDS SHIFT FWD 1W VOL", f"{vol_shift:+.2f} vpts", "Spot-higher / vol-lower effect", "text-danger" if vol_shift < 0 else "text-info"),
    ]
    return dbc.Row(
        [
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.Small(t, className="text-muted d-block", style={"fontSize": "0.72rem"}),
                        html.H5(v, className=f"{c} fw-bold mb-0 mt-1"),
                        html.Small(s, className="text-muted", style={"fontSize": "0.74rem"}),
                    ], className="py-2 px-3"),
                    className="h-100 border-secondary bg-dark",
                ),
                md=True,
                sm=6,
                xs=12,
                className="mb-2",
            )
            for t, v, s, c in cards
        ],
        className="g-2 mb-3",
    )


def _build_fork_and_pdf_fig(smile_pdf: dict[str, Any], focus_pair: str, event_days: int, expiry_days: int) -> go.Figure:
    fig = make_subplots(
        rows=1,
        cols=2,
        column_widths=[0.56, 0.44],
        subplot_titles=(
            f"BNPP Fig. 1 — Pre-Event Cone & Post-Event Bimodal Fork ({focus_pair})",
            f"Terminal Distribution at {expiry_days}D: Bimodal vs. Gaussian PDF",
        ),
        horizontal_spacing=0.10,
    )
    t_grid = _clean_series(smile_pdf.get("t_grid"), 3)
    pre_hi = _clean_series(smile_pdf.get("pre_upper_1s"), 5)
    pre_lo = _clean_series(smile_pdf.get("pre_lower_1s"), 5)
    a_mid = _clean_series(smile_pdf.get("branch_a_mid"), 5)
    a_hi = _clean_series(smile_pdf.get("branch_a_upper"), 5)
    a_lo = _clean_series(smile_pdf.get("branch_a_lower"), 5)
    b_mid = _clean_series(smile_pdf.get("branch_b_mid"), 5)
    b_hi = _clean_series(smile_pdf.get("branch_b_upper"), 5)
    b_lo = _clean_series(smile_pdf.get("branch_b_lower"), 5)

    if t_grid:
        t_days = [round(t * 365.0, 2) if t is not None else None for t in t_grid]
        fig.add_trace(go.Scatter(x=t_days, y=pre_hi, mode="lines", name="Pre-Event ±1σ", line=dict(color="#94a3b8", dash="dot", width=1.5)), row=1, col=1)
        fig.add_trace(go.Scatter(x=t_days, y=pre_lo, mode="lines", showlegend=False, line=dict(color="#94a3b8", dash="dot", width=1.5), fill="tonexty", fillcolor="rgba(148,163,184,0.14)"), row=1, col=1)

        fig.add_trace(go.Scatter(x=t_days, y=a_hi, mode="lines", showlegend=False, line=dict(color="rgba(0,245,212,0.35)", width=1)), row=1, col=1)
        fig.add_trace(go.Scatter(x=t_days, y=a_lo, mode="lines", showlegend=False, line=dict(color="rgba(0,245,212,0.35)", width=1), fill="tonexty", fillcolor="rgba(0,245,212,0.14)"), row=1, col=1)
        fig.add_trace(go.Scatter(x=t_days, y=a_mid, mode="lines", name="Branch A (Outcome A)", line=dict(color="#00f5d4", width=2.4)), row=1, col=1)

        fig.add_trace(go.Scatter(x=t_days, y=b_hi, mode="lines", showlegend=False, line=dict(color="rgba(255,107,107,0.35)", width=1)), row=1, col=1)
        fig.add_trace(go.Scatter(x=t_days, y=b_lo, mode="lines", showlegend=False, line=dict(color="rgba(255,107,107,0.35)", width=1), fill="tonexty", fillcolor="rgba(255,107,107,0.14)"), row=1, col=1)
        fig.add_trace(go.Scatter(x=t_days, y=b_mid, mode="lines", name="Branch B (Outcome B)", line=dict(color="#ff6b6b", width=2.4)), row=1, col=1)

        fig.add_vline(x=float(event_days), line_dash="dash", line_color="#ffbe0b", row=1, col=1)

    s_grid = _clean_series(smile_pdf.get("spot_grid"), 5)
    bi_pdf = _clean_series(smile_pdf.get("bimodal_pdf"), 6)
    ga_pdf = _clean_series(smile_pdf.get("gaussian_pdf"), 6)
    if s_grid:
        fig.add_trace(go.Scatter(x=s_grid, y=bi_pdf, mode="lines", name="Bimodal Mixture PDF", line=dict(color="#00f5d4", width=2.4), fill="tozeroy", fillcolor="rgba(0,245,212,0.15)"), row=1, col=2)
        fig.add_trace(go.Scatter(x=s_grid, y=ga_pdf, mode="lines", name="Matched Gaussian PDF", line=dict(color="#f59e0b", width=2.0, dash="dash")), row=1, col=2)
        fwd = _finite(smile_pdf.get("forward"))
        if fwd is not None:
            fig.add_vline(x=fwd, line_dash="dot", line_color="#94a3b8", row=1, col=2)

    fig.update_xaxes(title_text="Days to Expiry", row=1, col=1)
    fig.update_yaxes(title_text=f"{focus_pair} Rate", row=1, col=1)
    fig.update_xaxes(title_text=f"Terminal {focus_pair} Spot", row=1, col=2)
    fig.update_yaxes(title_text="Density", row=1, col=2)
    fig.update_layout(height=400, legend=dict(orientation="h", yanchor="bottom", y=-0.22, xanchor="left", x=0.0))
    return apply_plotly_theme(fig)


def _build_smile_fig(smile_pdf: dict[str, Any], focus_pair: str) -> go.Figure:
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    mon = _clean_series(smile_pdf.get("moneyness_pct"), 2)
    bi_iv = _clean_series(smile_pdf.get("bimodal_iv_pct"), 3)
    ga_iv = _clean_series(smile_pdf.get("gaussian_iv_pct"), 3)
    diff_c = _clean_series(smile_pdf.get("gaussian_minus_bimodal_call_pct"), 4)

    if mon:
        fig.add_trace(
            go.Bar(
                x=mon,
                y=diff_c,
                name="Gauss − Bimodal Call (% Notional)",
                marker_color=["rgba(34,197,94,0.45)" if (v is not None and v >= 0) else "rgba(239,68,68,0.45)" for v in diff_c],
            ),
            secondary_y=True,
        )
        fig.add_trace(go.Scatter(x=mon, y=bi_iv, mode="lines+markers", name="Bimodal Mixture IV (%)", line=dict(color="#00f5d4", width=2.5), marker=dict(size=5)), secondary_y=False)
        fig.add_trace(go.Scatter(x=mon, y=ga_iv, mode="lines", name="Matched Gaussian Vol (%)", line=dict(color="#f59e0b", width=2.0, dash="dash")), secondary_y=False)
    else:
        fig.add_annotation(text="Smile grid unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)

    fig.update_xaxes(title_text="Strike Moneyness vs. Forward (%)")
    fig.update_yaxes(title_text="Implied Volatility (%)", secondary_y=False)
    fig.update_yaxes(title_text="Gauss − Bimodal Premium (% Notional)", secondary_y=True)
    fig.update_layout(
        title=f"Implied Volatility Smile — Bimodal Flat-Tail vs. Gaussian ({focus_pair})",
        height=390,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    return apply_plotly_theme(fig)


def _build_dislocation_bar_fig(df: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    col = "Gaussian - Bimodal 25D Call Premium (% Notional)"
    if df is None or df.empty or col not in df.columns:
        fig.add_annotation(text="Cross-pair dislocation data unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        fig.update_layout(title="BNPP Fig. 2A — Cross-Pair Gaussian − Bimodal 25D Call Dislocation", height=360)
        return apply_plotly_theme(fig)

    work = df.copy()
    work["_val"] = pd.to_numeric(work[col], errors="coerce").fillna(0.0)
    work = work.sort_values("_val", ascending=False)
    vals = [round(float(v), 4) for v in work["_val"].tolist()]
    fig.add_trace(go.Bar(
        x=work["Pair"].astype(str).tolist(),
        y=vals,
        marker_color=["#00f5d4" if v >= 0 else "#ff6b6b" for v in vals],
        text=[f"{v:+.3f}%" for v in vals],
        textposition="outside",
        name="Gauss − Bimodal 25D Call (%)",
    ))
    fig.add_hline(y=0.0, line_color="#64748b", line_width=1)
    fig.update_layout(
        title="BNPP Fig. 2A — Gaussian minus Bimodal 25D Call Premium (% Notional)",
        yaxis_title="% Notional",
        height=370,
        showlegend=False,
    )
    return apply_plotly_theme(fig)


def _build_odds_shift_fig(odds_df: pd.DataFrame, prob_a: float, prob_new: float) -> go.Figure:
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if odds_df is None or odds_df.empty or "Spot Shift (%)" not in odds_df.columns:
        fig.add_annotation(text="Odds-shift sensitivity unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        fig.update_layout(title="BNPP Fig. 2B — Odds-Shift Spot & Vol Breakdown", height=360)
        return apply_plotly_theme(fig)

    pairs = odds_df["Pair"].astype(str).tolist()
    spot_s = [round(_finite(v) or 0.0, 3) for v in odds_df["Spot Shift (%)"].tolist()]
    vol_s = [round(_finite(v) or 0.0, 3) for v in odds_df["Forward 1W Event Vol Shift (vol pts)"].tolist()]

    fig.add_trace(go.Bar(x=pairs, y=spot_s, name="Change in Spot (%)", marker_color="#4361ee", offsetgroup=1), secondary_y=False)
    fig.add_trace(go.Bar(x=pairs, y=vol_s, name="Change in Fwd 1W Vol (vpts)", marker_color="#ffbe0b", offsetgroup=2), secondary_y=True)
    fig.add_hline(y=0.0, line_color="#64748b", line_width=1, secondary_y=False)
    fig.update_yaxes(title_text="Spot Shift (%)", secondary_y=False)
    fig.update_yaxes(title_text="Fwd 1W Vol Shift (vol pts)", secondary_y=True)
    fig.update_layout(
        title=f"BNPP Fig. 2B — Odds Shift ({prob_a*100:.0f}% → {prob_new*100:.0f}%): Spot vs. Forward 1W Vol",
        barmode="group",
        height=370,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    return apply_plotly_theme(fig)


def render_bimodal_event_results(
    focus_pair: str = "EURUSD",
    event_days: int = 14,
    expiry_days: int = 30,
    prob_a_pct: float = 50.0,
    prob_new_pct: float = 75.0,
    jump_override_pct: float | None = None,
    *,
    data_access: Any = None,
) -> html.Div:
    """Run BNPP Bimodal Event-Risk analysis and render full Dash UI (Zero-Mock fail-closed)."""
    ev_d = max(1, min(60, int(event_days or 14)))
    ex_d = max(ev_d + 1, min(180, int(expiry_days or 30)))
    p_a = max(0.05, min(0.95, float(prob_a_pct if prob_a_pct is not None else 50.0) / 100.0))
    p_new = max(0.05, min(0.95, float(prob_new_pct if prob_new_pct is not None else 75.0) / 100.0))
    j_ov = _finite(jump_override_pct)

    kwargs: dict[str, Any] = {
        "focus_pair": str(focus_pair or "EURUSD").replace(" Curncy", "").strip().upper(),
        "pairs": DEFAULT_EVENT_PAIRS,
        "event_days": ev_d,
        "expiry_days": ex_d,
        "prob_a": p_a,
        "prob_new": p_new,
        "jump_a_pct": j_ov,
    }
    if data_access is not None:
        kwargs["data_access"] = data_access
    else:
        kwargs["allow_ingest"] = True

    try:
        res = run_bimodal_event_analysis(**kwargs)
    except Exception as exc:
        return html.Div(dbc.Alert(f"DataStatus.UNAVAILABLE: Bimodal event analysis failed ({exc}).", color="warning"))

    if not isinstance(res, dict) or str(res.get("data_status", "")).upper() == "UNAVAILABLE":
        warns = "; ".join(str(w) for w in (res.get("warnings") or [])) if isinstance(res, dict) else ""
        return html.Div(
            dbc.Alert(
                f"DataStatus.UNAVAILABLE: Live FX spot/vol nodes unavailable in Unified DAO. {warns}".strip(),
                color="warning",
            )
        )

    fp = str(res.get("focus_pair") or kwargs["focus_pair"])
    fm = res.get("focus_metrics") or {}
    smile_pdf = res.get("smile_pdf") or {}
    disloc_df = res.get("pair_dislocation_df")
    odds_df = res.get("odds_shift_df")
    warnings_list = [str(w) for w in (res.get("warnings") or []) if w]

    warn_banner = (
        dbc.Alert(
            "Market Term-Structure Notes: " + " · ".join(warnings_list[:4]),
            color="info",
            className="py-2 small mb-3",
        )
        if warnings_list
        else html.Div()
    )

    table_cols = [
        "Pair",
        "Spot",
        "1M ATM Vol",
        "Implied Event Jump (%)",
        "Gaussian - Bimodal 25D Call Premium (% Notional)",
        "Market vs. Bimodal Wing Richness (vol pts)",
        "Spot Shift (%)",
        "Forward 1W Event Vol Shift (vol pts)",
    ]
    if isinstance(disloc_df, pd.DataFrame) and not disloc_df.empty:
        keep_cols = [c for c in table_cols if c in disloc_df.columns]
        tbl_df = disloc_df[keep_cols].copy()
        table_el = PerspectiveDataTable(
            data=_safe_records(tbl_df),
            columns=[{"name": c, "id": c} for c in tbl_df.columns],
            style_table={"overflowX": "auto", "maxHeight": "340px", "overflowY": "auto"},
            style_header={"backgroundColor": "#1e2430", "color": "white", "fontWeight": "bold"},
            style_cell={"backgroundColor": "#111520", "color": "#e2e8f0", "textAlign": "left", "padding": "6px", "fontSize": "12px"},
        )
    else:
        table_el = dbc.Alert("No cross-pair rows available.", color="secondary", className="py-2 small")

    return html.Div([
        warn_banner,
        _build_kpi_row(fp, fm, p_a, p_new),
        dcc.Graph(id="fxv-bimodal-fork-graph", figure=_build_fork_and_pdf_fig(smile_pdf, fp, ev_d, ex_d), className="mb-3"),
        dcc.Graph(id="fxv-bimodal-smile-graph", figure=_build_smile_fig(smile_pdf, fp), className="mb-3"),
        dbc.Row([
            dbc.Col(dcc.Graph(id="fxv-bimodal-dislocation-graph", figure=_build_dislocation_bar_fig(disloc_df)), lg=6, xs=12, className="mb-3"),
            dbc.Col(dcc.Graph(id="fxv-bimodal-odds-shift-graph", figure=_build_odds_shift_fig(odds_df, p_a, p_new)), lg=6, xs=12, className="mb-3"),
        ], className="g-3"),
        html.H6(f"Cross-Pair Bimodal Event-Vol & Odds-Shift Matrix (As-Of {res.get('as_of', 'N/A')})", className="mb-2"),
        table_el,
    ])


def register_bimodal_event_callbacks(dash_app: Any) -> None:
    """Register auto-loading callback for BNPP Bimodal Event-Risk FX Vol sub-tab."""
    app_key = id(dash_app)
    if app_key in _REGISTERED_BIMODAL_APPS:
        return
    _REGISTERED_BIMODAL_APPS.add(app_key)

    @dash_app.callback(
        Output("fxv-bi-output", "children"),
        [
            Input("fxv-bi-run-btn", "n_clicks"),
            Input("fxv-bi-pair", "value"),
            Input("fxv-bi-event-days", "value"),
            Input("fxv-bi-expiry-days", "value"),
            Input("fxv-bi-prob-a", "value"),
            Input("fxv-bi-prob-new", "value"),
            Input("fxv-bi-jump-override", "value"),
        ],
        prevent_initial_call=False,
    )
    def _run_bimodal_event_cb(n_clicks, pair, event_days, expiry_days, prob_a_pct, prob_new_pct, jump_override):
        return render_bimodal_event_results(
            focus_pair=pair,
            event_days=event_days,
            expiry_days=expiry_days,
            prob_a_pct=prob_a_pct,
            prob_new_pct=prob_new_pct,
            jump_override_pct=jump_override,
        )


__all__ = [
    "build_bimodal_event_layout",
    "register_bimodal_event_callbacks",
    "render_bimodal_event_results",
]

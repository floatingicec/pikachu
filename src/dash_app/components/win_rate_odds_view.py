"""Reusable CICC Win-Rate vs. Risk-Reward Odds Frontier Dash view component.

Mounted inside ``cross_asset_tab.py`` under ``cross-asset-winrate-odds-tab``
("🎯 Win-Rate vs. Odds (CICC)"). Strictly Zero-Mock: consumes
``src.analytics.engines.win_rate_odds_engine``, fails closed cleanly on empty DAO,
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

from src.analytics.engines.win_rate_odds_engine import (
    QUADRANTS,
    UNIVERSE_LABELS,
    build_win_rate_odds_universe,
)
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.utils import apply_plotly_theme


_REGISTERED_WRO_APPS: set[int] = set()

_ASSET_CLASS_COLORS: dict[str, str] = {
    "Equities": "#00f5d4",
    "FX": "#4361ee",
    "Rates": "#f59e0b",
    "Credit": "#a855f7",
    "Commodities": "#ef4444",
}

_QUADRANT_COLORS: dict[str, str] = {
    "Sweet Spot (High Win-Rate & High Odds)": "#22c55e",
    "Convexity / Contrarian (Low Win-Rate, High Odds)": "#38bdf8",
    "Crowded Momentum (High Win-Rate, Low Odds)": "#f59e0b",
    "Avoid / Short (Low Win-Rate & Low Odds)": "#ef4444",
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


def build_win_rate_odds_layout() -> html.Div:
    """Fast (<5 ms) control bar and auto-load output container for CICC Win-Rate vs. Odds."""
    controls = dbc.Card(
        dbc.CardBody(
            dbc.Row([
                dbc.Col([
                    html.Label("Asset Universe", className="small text-muted mb-1"),
                    dcc.Dropdown(
                        id="wro-universe",
                        options=[{"label": lbl, "value": k} for k, lbl in UNIVERSE_LABELS.items()],
                        value="GLOBAL_CROSS_ASSET",
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=3, sm=6, xs=12),
                dbc.Col([
                    html.Label("Forward Horizon", className="small text-muted mb-1"),
                    dcc.Dropdown(
                        id="wro-horizon",
                        options=[
                            {"label": "21D (1M)", "value": 21},
                            {"label": "63D (3M)", "value": 63},
                            {"label": "126D (6M)", "value": 126},
                            {"label": "252D (1Y)", "value": 252},
                        ],
                        value=63,
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=2, sm=6, xs=6),
                dbc.Col([
                    html.Label("Lookback Window", className="small text-muted mb-1"),
                    dcc.Dropdown(
                        id="wro-lookback",
                        options=[
                            {"label": "2Y", "value": 2},
                            {"label": "3Y", "value": 3},
                            {"label": "5Y", "value": 5},
                        ],
                        value=3,
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=2, sm=6, xs=6),
                dbc.Col([
                    html.Label("Display Mode", className="small text-muted mb-1"),
                    dcc.Dropdown(
                        id="wro-mode",
                        options=[
                            {"label": "CICC Normalized [0–100%]", "value": "cicc"},
                            {"label": "Raw Payoff Odds + EV/Kelly Frontier", "value": "raw"},
                        ],
                        value="cicc",
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=3, sm=6, xs=12),
                dbc.Col([
                    html.Label("\u00a0", className="d-block small mb-1"),
                    dbc.Button("Refresh Frontier", id="wro-run-btn", color="primary", size="sm", className="w-100 fw-semibold"),
                ], md=2, sm=12, xs=12),
            ], className="g-2 align-items-end"),
            className="py-2 px-3",
        ),
        className="bg-dark border-secondary mb-3",
    )

    return html.Div([
        html.Div([
            html.H5("Win-Rate vs. Risk-Reward Odds Frontier (CICC Cross-Asset Framework)", className="text-info fw-bold mb-0"),
            html.Small(
                "Maps forward return Win-Rate against Valuation & Payoff Risk-Reward Odds across global equities, FX, rates, credit, "
                "and commodities — with exact EV=0 break-even & Half-Kelly contours.",
                className="text-muted",
            ),
        ], className="mb-2"),
        controls,
        dcc.Loading(
            html.Div(
                id="wro-output",
                children=dbc.Alert("Loading CICC Win-Rate vs. Odds Frontier...", color="secondary", className="py-2 small"),
            )
        ),
    ])


def _build_kpi_row(df: pd.DataFrame, q_counts: dict[str, int]) -> dbc.Row:
    q_sweet = QUADRANTS[0]
    q_conv = QUADRANTS[1]
    q_crowd = QUADRANTS[2]

    n_sweet = int(q_counts.get(q_sweet, 0))
    n_conv = int(q_counts.get(q_conv, 0))
    n_crowd = int(q_counts.get(q_crowd, 0))

    sweet_df = df[df["quadrant"] == q_sweet]
    top_sweet = str(sweet_df.iloc[0]["label"]) if not sweet_df.empty else "None"

    conv_df = df[df["quadrant"] == q_conv]
    top_conv = str(conv_df.iloc[0]["label"]) if not conv_df.empty else "None"

    k_idx = df["kelly_fraction"].idxmax()
    k_row = df.loc[k_idx]
    k_lbl = str(k_row["label"])
    k_val = float(k_row["kelly_fraction"]) * 100.0
    k_ev = float(k_row["expected_value_pct"])

    cards = [
        ("SWEET SPOT (HIGH WIN & ODDS)", f"{n_sweet} Assets", f"Top pick: {top_sweet}", "text-success"),
        ("CONVEXITY / CONTRARIAN", f"{n_conv} Assets", f"Top contrarian: {top_conv}", "text-info"),
        ("CROWDED MOMENTUM", f"{n_crowd} Assets", f"Total live screened: {len(df)}", "text-warning"),
        ("HIGHEST KELLY / EV ASSET", k_lbl, f"Kelly {k_val:+.1f}% · EV {k_ev:+.2f}%", "text-primary"),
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
                md=3,
                sm=6,
                xs=12,
                className="mb-2",
            )
            for t, v, s, c in cards
        ],
        className="g-2 mb-3",
    )


def _build_scatter_fig(
    df: pd.DataFrame,
    frontier: dict[str, Any],
    mode: str,
    universe_label: str,
    horizon_days: int,
    lookback_years: int,
) -> go.Figure:
    fig = go.Figure()
    is_raw = str(mode or "cicc").lower() == "raw"

    if not is_raw:
        # Shaded CICC Sweet Spot (top-right) & Convexity (top-left) quadrants
        fig.add_shape(
            type="rect",
            x0=50.0, x1=103.0, y0=50.0, y1=103.0,
            fillcolor="rgba(34, 197, 94, 0.12)",
            line=dict(color="rgba(34, 197, 94, 0.45)", width=1, dash="dot"),
            layer="below",
        )
        fig.add_shape(
            type="rect",
            x0=-3.0, x1=50.0, y0=50.0, y1=103.0,
            fillcolor="rgba(56, 189, 248, 0.08)",
            line=dict(width=0),
            layer="below",
        )
        fig.add_hline(y=50.0, line_dash="dash", line_color="#94a3b8", line_width=1.2)
        fig.add_vline(x=50.0, line_dash="dash", line_color="#94a3b8", line_width=1.2)
        fig.add_annotation(x=76, y=97, text="SWEET SPOT<br>(High Win-Rate & High Odds)", showarrow=False, font=dict(color="#86efac", size=10))
        fig.add_annotation(x=24, y=97, text="CONVEXITY / CONTRARIAN<br>(Low Win-Rate, High Odds)", showarrow=False, font=dict(color="#7dd3fc", size=10))
        fig.add_annotation(x=76, y=5, text="CROWDED MOMENTUM<br>(High Win-Rate, Low Odds)", showarrow=False, font=dict(color="#fcd34d", size=10))
        fig.add_annotation(x=24, y=5, text="AVOID / SHORT<br>(Low Win-Rate & Low Odds)", showarrow=False, font=dict(color="#fca5a5", size=10))
    else:
        p_vals = [round(float(p) * 100.0, 2) for p in (frontier.get("p") or [])]
        b_be = [round(float(b), 3) if _finite(b) is not None else None for b in (frontier.get("b_breakeven") or [])]
        if p_vals and b_be:
            fig.add_trace(go.Scatter(
                x=p_vals,
                y=b_be,
                mode="lines",
                name="EV = 0 Break-Even (b = (1−p)/p)",
                line=dict(color="#ef4444", width=2.2, dash="dash"),
            ))
        hk = frontier.get("half_kelly_contours") or {}
        hk_styles = [("5%", "#94a3b8", "dot"), ("10%", "#f59e0b", "dot"), ("20%", "#22c55e", "solid")]
        for key, col, dash in hk_styles:
            if key in hk:
                y_c = [round(float(v), 3) if _finite(v) is not None else None for v in hk[key]]
                fig.add_trace(go.Scatter(
                    x=p_vals,
                    y=y_c,
                    mode="lines",
                    name=f"Half-Kelly = {key}",
                    line=dict(color=col, width=1.6, dash=dash),
                ))

    for ac, grp in df.groupby("asset_class", sort=True):
        xs: list[float] = []
        ys: list[float] = []
        sizes: list[float] = []
        texts: list[str] = []
        hovers: list[str] = []
        for _, r in grp.iterrows():
            wr = (_finite(r.get("win_rate")) or 0.0) * 100.0
            odds_y = (_finite(r.get("payoff_ratio")) or 0.0) if is_raw else ((_finite(r.get("cicc_odds_score")) or 0.0) * 100.0)
            if is_raw:
                odds_y = min(odds_y, float(frontier.get("b_cap", 10.0)))
            sh = _finite(r.get("sharpe_ann")) or 0.0
            comp = _finite(r.get("composite_score")) or 0.5
            xs.append(round(wr, 2))
            ys.append(round(odds_y, 3))
            sizes.append(round(12.0 + max(0.0, min(2.0, abs(sh))) * 6.0 + comp * 4.0, 1))
            texts.append(str(r.get("label") or r.get("symbol")))
            hovers.append(
                f"<b>{r['label']}</b> ({r['symbol']} · {ac})<br>"
                f"Quadrant: <b>{r['quadrant']}</b><br>"
                f"Win Rate: {wr:.1f}% | CICC Odds: {(_finite(r.get('cicc_odds_score')) or 0.0)*100:.1f}%<br>"
                f"Payoff Ratio b: {_finite(r.get('payoff_ratio')) or 0.0:.2f}x "
                f"(Avg Win {(_finite(r.get('avg_win_pct')) or 0.0):+.2f}% / Avg Loss {(_finite(r.get('avg_loss_pct')) or 0.0):+.2f}%)<br>"
                f"EV: {(_finite(r.get('expected_value_pct')) or 0.0):+.2f}% | Kelly: {(_finite(r.get('kelly_fraction')) or 0.0)*100:+.1f}% | "
                f"Sharpe: {sh:+.2f} | DD from High: {(_finite(r.get('drawdown_from_high_pct')) or 0.0):+.1f}%"
            )

        fig.add_trace(go.Scatter(
            x=xs,
            y=ys,
            mode="markers+text",
            text=texts,
            textposition="top center",
            textfont=dict(size=10, color="#e2e8f0"),
            name=str(ac),
            marker=dict(
                size=sizes,
                color=_ASSET_CLASS_COLORS.get(str(ac), "#38bdf8"),
                line=dict(width=1.2, color="#0f172a"),
            ),
            customdata=hovers,
            hovertemplate="%{customdata}<extra></extra>",
        ))

    if not is_raw:
        fig.update_layout(
            title=f"CICC Win-Rate vs. Odds Scatter — {universe_label} ({horizon_days}D Forward / {lookback_years}Y Lookback)",
            xaxis=dict(title="Forward Win-Rate (%)", range=[-3, 103]),
            yaxis=dict(title="CICC Risk-Reward Odds Score (0–100%)", range=[-3, 103]),
            height=500,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
        )
    else:
        y_cap = min(float(frontier.get("b_cap", 10.0)), max(3.5, float(df["payoff_ratio"].max()) * 1.15))
        fig.update_layout(
            title=f"Raw Payoff Odds (b) vs. Win-Rate + EV/Kelly Frontier — {universe_label} ({horizon_days}D / {lookback_years}Y)",
            xaxis=dict(title="Forward Win-Rate p (%)", range=[5, 98]),
            yaxis=dict(title="Payoff Ratio b = Avg Win / |Avg Loss|", range=[0, y_cap]),
            height=500,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
        )
    return apply_plotly_theme(fig)


def _build_quadrant_bar_fig(quadrant_by_class: dict[str, dict[str, int]]) -> go.Figure:
    fig = go.Figure()
    if not quadrant_by_class:
        fig.add_annotation(text="Quadrant breakdown unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        fig.update_layout(title="Asset-Class Quadrant Breakdown", height=320)
        return apply_plotly_theme(fig)

    classes = sorted(quadrant_by_class.keys())
    for q in QUADRANTS:
        vals = [int(quadrant_by_class.get(c, {}).get(q, 0)) for c in classes]
        short_q = q.split("(")[0].strip()
        fig.add_trace(go.Bar(
            x=classes,
            y=vals,
            name=short_q,
            marker_color=_QUADRANT_COLORS.get(q, "#64748b"),
        ))
    fig.update_layout(
        title="Quadrant Composition by Asset Class",
        barmode="stack",
        yaxis_title="Asset Count",
        height=320,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    return apply_plotly_theme(fig)


def render_win_rate_odds_results(
    universe: str = "GLOBAL_CROSS_ASSET",
    horizon_days: int = 63,
    lookback_years: int = 3,
    mode: str = "cicc",
    *,
    data_access: Any = None,
) -> html.Div:
    """Compute CICC Win-Rate vs. Odds universe and render full Dash UI (Zero-Mock fail-closed)."""
    kwargs: dict[str, Any] = {
        "universe": str(universe or "GLOBAL_CROSS_ASSET"),
        "horizon_days": int(horizon_days or 63),
        "lookback_years": int(lookback_years or 3),
    }
    if data_access is not None:
        kwargs["data_access"] = data_access

    try:
        res = build_win_rate_odds_universe(**kwargs)
    except Exception as exc:
        return html.Div(dbc.Alert(f"DataStatus.UNAVAILABLE: Win-Rate vs. Odds engine error ({exc}).", color="warning"))

    df = res.get("df") if isinstance(res, dict) else None
    if not isinstance(res, dict) or str(res.get("data_status", "")).upper() == "UNAVAILABLE" or df is None or df.empty:
        return html.Div(
            dbc.Alert(
                "DataStatus.UNAVAILABLE: No usable price history in Unified DAO for the selected Win-Rate vs. Odds universe.",
                color="warning",
            )
        )

    warns = [str(w) for w in (res.get("warnings") or []) if w]
    warn_banner = (
        dbc.Alert("Data Coverage Notes: " + " · ".join(warns[:3]), color="info", className="py-2 small mb-3")
        if warns
        else html.Div()
    )

    disp = pd.DataFrame({
        "Asset": df["label"].astype(str),
        "Symbol": df["symbol"].astype(str),
        "Class": df["asset_class"].astype(str),
        "Quadrant": df["quadrant"].astype(str),
        "Win Rate (%)": (pd.to_numeric(df["win_rate"], errors="coerce") * 100.0).round(1),
        "CICC Odds (%)": (pd.to_numeric(df["cicc_odds_score"], errors="coerce") * 100.0).round(1),
        "Payoff b": pd.to_numeric(df["payoff_ratio"], errors="coerce").round(2),
        "Avg Win (%)": pd.to_numeric(df["avg_win_pct"], errors="coerce").round(2),
        "Avg Loss (%)": pd.to_numeric(df["avg_loss_pct"], errors="coerce").round(2),
        "EV (%)": pd.to_numeric(df["expected_value_pct"], errors="coerce").round(2),
        "Kelly (%)": (pd.to_numeric(df["kelly_fraction"], errors="coerce") * 100.0).round(1),
        "Sharpe": pd.to_numeric(df["sharpe_ann"], errors="coerce").round(2),
        "DD High (%)": pd.to_numeric(df["drawdown_from_high_pct"], errors="coerce").round(1),
        "Score": pd.to_numeric(df["composite_score"], errors="coerce").round(3),
    })

    table_el = PerspectiveDataTable(
        data=_safe_records(disp),
        columns=[{"name": c, "id": c} for c in disp.columns],
        style_table={"overflowX": "auto", "maxHeight": "400px", "overflowY": "auto"},
        style_header={"backgroundColor": "#1e2430", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111520", "color": "#e2e8f0", "textAlign": "left", "padding": "6px", "fontSize": "12px"},
        style_data_conditional=[
            {"if": {"filter_query": '{Quadrant} contains "Sweet Spot"', "column_id": "Quadrant"}, "color": "#22c55e", "fontWeight": "bold"},
            {"if": {"filter_query": '{Quadrant} contains "Convexity"', "column_id": "Quadrant"}, "color": "#38bdf8", "fontWeight": "bold"},
            {"if": {"filter_query": '{Quadrant} contains "Crowded"', "column_id": "Quadrant"}, "color": "#f59e0b", "fontWeight": "bold"},
            {"if": {"filter_query": '{Quadrant} contains "Avoid"', "column_id": "Quadrant"}, "color": "#ef4444", "fontWeight": "bold"},
        ],
    )

    return html.Div([
        warn_banner,
        _build_kpi_row(df, res.get("quadrant_counts") or {}),
        dcc.Graph(
            id="wro-scatter-graph",
            figure=_build_scatter_fig(
                df,
                res.get("frontier_curve") or {},
                mode=mode,
                universe_label=str(res.get("universe_label") or universe),
                horizon_days=int(res.get("horizon_days") or horizon_days),
                lookback_years=int(res.get("lookback_years") or lookback_years),
            ),
            className="mb-3",
        ),
        dcc.Graph(id="wro-quadrant-bar", figure=_build_quadrant_bar_fig(res.get("quadrant_by_class") or {}), className="mb-3"),
        html.H6(f"Ranked Win-Rate & Risk-Reward Odds Table — {res.get('universe_label', universe)} (As-Of {res.get('as_of', 'N/A')})", className="mb-2"),
        table_el,
    ])


def register_win_rate_odds_callbacks(dash_app: Any) -> None:
    """Register auto-loading callback for CICC Win-Rate vs. Odds Frontier view."""
    app_key = id(dash_app)
    if app_key in _REGISTERED_WRO_APPS:
        return
    _REGISTERED_WRO_APPS.add(app_key)

    @dash_app.callback(
        Output("wro-output", "children"),
        [
            Input("wro-run-btn", "n_clicks"),
            Input("wro-universe", "value"),
            Input("wro-horizon", "value"),
            Input("wro-lookback", "value"),
            Input("wro-mode", "value"),
        ],
        prevent_initial_call=False,
    )
    def _run_win_rate_odds_cb(n_clicks, universe, horizon_days, lookback_years, mode):
        return render_win_rate_odds_results(
            universe=universe,
            horizon_days=horizon_days,
            lookback_years=lookback_years,
            mode=mode,
        )


__all__ = [
    "build_win_rate_odds_layout",
    "register_win_rate_odds_callbacks",
    "render_win_rate_odds_results",
]

"""UBS Q-Series CTA Analysis & Trend Positioning Dash tab.

Replicates institutional multi-horizon EWMA trend-following positioning,
Monte Carlo 2-week expected signals, additive flow decomposition (signal vs.
volatility), pairwise signal correlation, and S&P 500 crisis-alpha regime
analytics strictly from canonical DAO market data (Zero-Mock).
"""

from __future__ import annotations

import math
from typing import Any

import dash
from dash import html, dcc, Input, Output, callback, ctx
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from src.dash_app.components.futures_gamma_positioning_view import build_futures_gamma_positioning_layout
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.tv_chart import build_line_records, create_tv_chart
from src.dash_app.utils import apply_plotly_theme


_ALL_ASSET_CLASSES = ["FX", "Equities", "Rates", "Credit", "Commodities"]


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _json_safe_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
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
        records.append(clean)
    return records


def _classify_trend_state(signal_val: float) -> str:
    if signal_val >= 0.80:
        return "Saturated Bull (>=0.80)"
    if signal_val <= -0.80:
        return "Saturated Bear (<=-0.80)"
    if signal_val > 0.30:
        return "Active Bull Trend"
    if signal_val < -0.30:
        return "Active Bear Trend"
    return "Neutral Consolidation"


def layout():
    initial_content = dbc.Alert(
        "Loading UBS Q-Series CTA positioning, Monte Carlo expected flows & correlation analytics...",
        color="secondary",
        className="py-2 small",
    )
    cta_panel = html.Div([
        dbc.Row([
            dbc.Col([
                html.Label("Target Volatility (Annualized)", className="small text-muted"),
                dcc.Slider(
                    id="cta-target-vol",
                    min=0.05,
                    max=0.30,
                    step=0.01,
                    value=0.15,
                    marks={0.05: "5%", 0.15: "15%", 0.30: "30%"},
                ),
            ], md=5, xs=12),
            dbc.Col([
                html.Label("Asset Class Filter", className="small text-muted"),
                dcc.Dropdown(
                    id="cta-asset-class-filter",
                    options=[{"label": ac, "value": ac} for ac in _ALL_ASSET_CLASSES],
                    value=list(_ALL_ASSET_CLASSES),
                    multi=True,
                    placeholder="All 5 Asset Classes",
                    className="text-dark",
                ),
            ], md=5, xs=12),
            dbc.Col([
                html.Label("\u00a0", className="d-block small"),
                dbc.Button("🔄 Refresh Data", id="cta-refresh-btn", color="primary", className="w-100"),
            ], md=2, xs=12),
        ], className="mb-4 g-2 align-items-end"),
        dcc.Loading([
            html.Div(id="cta-output-container", children=initial_content)
        ]),
    ], className="pt-3")

    return dbc.Container([
        html.H2("📐 CTA Analysis, Dealer Gamma (GEX) & Macro Positioning", className="mb-2 text-primary"),
        html.P(
            "UBS Q-Series multi-horizon CTA trend positioning plus live IBKR Dealer Gamma (GEX), Gamma Flip/Walls, "
            "and CFTC TFF + Futures OI positioning across ES1, NQ1, TY1, FV1, and TU1.",
            className="lead text-muted mb-3",
        ),
        dbc.Tabs(
            [
                dbc.Tab(label="📐 CTA Trend & Multi-Dealer Consensus", tab_id="cta-tab-main", children=[cta_panel]),
                dbc.Tab(
                    label="⚡ Live Futures Gamma (GEX) & Positioning (ES1 · NQ1 · TY1 · FV1 · TU1)",
                    tab_id="cta-tab-futures-gex",
                    children=[html.Div(build_futures_gamma_positioning_layout(), className="pt-3")],
                ),
            ],
            id="cta-top-tabs",
            active_tab="cta-tab-main",
        ),
    ], fluid=True, className="mt-4")


@callback(
    Output("cta-output-container", "children"),
    Input("cta-refresh-btn", "n_clicks"),
    Input("cta-target-vol", "value"),
    Input("cta-asset-class-filter", "value"),
    prevent_initial_call=False,
)
def update_cta_analysis(n_clicks, target_vol, asset_classes=None):
    try:
        force_refresh = bool(ctx.triggered_id == "cta-refresh-btn")
    except Exception:
        force_refresh = False
    return render_cta_analysis(
        n_clicks,
        target_vol,
        force_refresh=force_refresh,
        asset_classes=asset_classes,
    )


def _build_cta_trend_tv_chart(symbol: str):
    if not symbol:
        return html.Div()
    try:
        from src.risk.cta_momentum_engine import CTA_UNIVERSE, calculate_cta_signals, fetch_cta_prices

        px_df = fetch_cta_prices([symbol], lookback_days=500)
    except Exception as exc:
        return dbc.Alert(f"Unable to load CTA price history for {symbol}: {exc}", color="warning", className="my-2")

    if px_df is None or px_df.empty or "close_price" not in px_df.columns:
        return dbc.Alert(f"No governed price history available for {symbol}.", color="warning", className="my-2")

    work = px_df.copy()
    if "symbol" in work.columns:
        sub = work[work["symbol"].astype(str) == str(symbol)]
        if not sub.empty:
            work = sub
    work["trade_date"] = pd.to_datetime(work["trade_date"], errors="coerce")
    work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
    work = work.dropna(subset=["trade_date", "close_price"]).sort_values("trade_date").drop_duplicates("trade_date", keep="last")
    if len(work) < 10:
        return dbc.Alert(f"Insufficient price observations for {symbol} ({len(work)} bars).", color="warning", className="my-2")

    is_yield = str(symbol) in set(CTA_UNIVERSE.get("Rates", []))
    sig_df = calculate_cta_signals(work, target_vol=0.15, is_yield=is_yield)

    close_s = work["close_price"].astype(float).reset_index(drop=True)
    dates = work["trade_date"].dt.strftime("%Y-%m-%d").tolist()
    ema21 = close_s.ewm(span=21, adjust=False).mean()
    ema63 = close_s.ewm(span=63, adjust=False).mean()
    ema126 = close_s.ewm(span=126, adjust=False).mean()

    if not sig_df.empty and "signal" in sig_df.columns and len(sig_df) == len(work):
        sig_s = pd.to_numeric(sig_df["signal"], errors="coerce").fillna(0.0).reset_index(drop=True)
    else:
        sig_s = pd.Series(np.zeros(len(work), dtype=float))

    hist_data = []
    bar_meta = {}
    day_rets = close_s.pct_change().replace([np.inf, -np.inf], np.nan).fillna(0.0) * 100.0
    for d_str, sv_raw, dr_raw in zip(dates, sig_s.tolist(), day_rets.tolist()):
        sv = _finite(sv_raw) or 0.0
        dr = _finite(dr_raw) or 0.0
        hist_data.append({
            "time": d_str,
            "value": round(sv, 3),
            "color": "rgba(34, 197, 94, 0.45)" if sv >= 0 else "rgba(239, 68, 68, 0.45)",
        })
        bar_meta[d_str] = {"ret": round(dr, 2), "ewma_sig": round(sv, 3)}

    line_overlays = [
        {"name": "EMA21", "data": build_line_records(dates, ema21.tolist()), "color": "#22c55e", "lineWidth": 1},
        {"name": "EMA63", "data": build_line_records(dates, ema63.tolist()), "color": "#f59e0b", "lineWidth": 1},
    ]
    if len(work) >= 90:
        line_overlays.append(
            {"name": "EMA126", "data": build_line_records(dates, ema126.tolist()), "color": "#a855f7", "lineWidth": 1, "lineStyle": 2}
        )

    return create_tv_chart(
        id="cta-tv-chart",
        title=f"{symbol} — UBS Multi-Horizon EWMA Price & Exact Signal(t)",
        subtitle="EMA 21 / 63 / 126 overlays + exact calculate_cta_signals() Signal(t) histogram",
        badge_text="TRADINGVIEW CANVAS",
        height=410,
        area_data=build_line_records(dates, close_s.tolist()),
        default_mode="area",
        line_series=line_overlays,
        histogram={"name": "Signal(t)", "data": hist_data, "topMargin": 0.78, "bottomMargin": 0.0, "priceScaleId": "cta_sig"},
        bar_meta=bar_meta,
        show_sma_toggle=False,
        default_range="6M" if len(work) > 130 else "ALL",
        png_filename=f"cta_trend_{str(symbol).replace(' ', '_')}.png",
    )


@callback(
    Output("cta-tv-chart-container", "children"),
    Input("cta-tv-symbol", "value"),
    prevent_initial_call=True,
)
def update_cta_tv_chart(symbol):
    return _build_cta_trend_tv_chart(symbol)


def _build_signals_comparison_fig(df: pd.DataFrame) -> go.Figure:
    work = df.copy()
    work["sig_now"] = pd.to_numeric(work.get("Signal(t)"), errors="coerce").fillna(0.0)
    work["sig_exp"] = pd.to_numeric(work.get("Exp Signal(t+2w)"), errors="coerce").fillna(work["sig_now"])
    work["sig_flat"] = pd.to_numeric(work.get("Flat Signal(t+2w)"), errors="coerce").fillna(work["sig_exp"])
    work["sig_bull"] = pd.to_numeric(work.get("Bull +1s Signal"), errors="coerce").fillna(work["sig_exp"])
    work["sig_bear"] = pd.to_numeric(work.get("Bear -1s Signal"), errors="coerce").fillna(work["sig_exp"])
    work = work.sort_values("sig_now", ascending=False)

    syms = work["Symbol"].astype(str).tolist()
    hover_exp = [
        f"<b>{s}</b> ({ac})<br>Today Signal(t): {sn:+.3f}<br>MC Exp Signal(t+2w): {se:+.3f}<br>"
        f"Flat: {sf:+.3f} | Bull +1σ: {sb:+.3f} | Bear -1σ: {sr:+.3f}"
        for s, ac, sn, se, sf, sb, sr in zip(
            syms,
            work["Asset Class"].astype(str).tolist(),
            work["sig_now"].tolist(),
            work["sig_exp"].tolist(),
            work["sig_flat"].tolist(),
            work["sig_bull"].tolist(),
            work["sig_bear"].tolist(),
        )
    ]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=syms,
        y=[round(float(v), 4) for v in work["sig_now"].tolist()],
        name="Signal(t) Today",
        marker_color="#4361ee",
        hovertemplate="%{x}<br>Signal(t): %{y:+.3f}<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        x=syms,
        y=[round(float(v), 4) for v in work["sig_exp"].tolist()],
        name="MC Exp Signal(t+2w)",
        marker_color="#00f5d4",
        customdata=hover_exp,
        hovertemplate="%{customdata}<extra></extra>",
    ))
    fig.add_hline(y=0.0, line_color="#64748b", line_width=1)
    fig.add_hline(y=0.80, line_dash="dot", line_color="#22c55e")
    fig.add_hline(y=-0.80, line_dash="dot", line_color="#ef4444")
    fig.update_layout(
        title="Momentum Signals: Today Signal(t) vs. Monte Carlo Expected Signal(t+2w)",
        barmode="group",
        yaxis=dict(title="Signal [-1, +1]", range=[-1.05, 1.05]),
        height=400,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    return apply_plotly_theme(fig)


def _build_flow_decomposition_fig(df: pd.DataFrame) -> go.Figure:
    work = df.copy()
    work["flow_sig"] = pd.to_numeric(work.get("Flow: Signal Chg"), errors="coerce").fillna(0.0)
    work["flow_vol"] = pd.to_numeric(work.get("Flow: Vol Chg"), errors="coerce").fillna(0.0)
    work["flow_exp"] = pd.to_numeric(work.get("Expected Flow"), errors="coerce").fillna(work["flow_sig"] + work["flow_vol"])
    work["flow_rec"] = pd.to_numeric(work.get("Recent Flow"), errors="coerce").fillna(0.0)
    work["adv_flow"] = pd.to_numeric(work.get("Expected Flow % ADV"), errors="coerce")
    work = work.reindex(work["flow_exp"].abs().sort_values(ascending=False).index)

    syms = work["Symbol"].astype(str).tolist()
    hover_net = []
    for s, fe, fs, fv, fr, adv, adv_st in zip(
        syms,
        work["flow_exp"].tolist(),
        work["flow_sig"].tolist(),
        work["flow_vol"].tolist(),
        work["flow_rec"].tolist(),
        work["adv_flow"].tolist(),
        work.get("ADV Status", pd.Series(["UNAVAILABLE"] * len(work))).astype(str).tolist(),
    ):
        adv_txt = f"<br>Expected Flow % ADV: {adv:+.2f}% ({adv_st})" if (adv_st == "VALID" and _finite(adv) is not None) else "<br>% ADV: UNAVAILABLE (risk units)"
        hover_net.append(
            f"<b>{s}</b><br>Net Expected Flow: {fe:+.3f}u<br>"
            f"Signal Chg: {fs:+.3f}u | Vol Chg: {fv:+.3f}u<br>Recent Flow (t-2w→t): {fr:+.3f}u{adv_txt}"
        )

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=syms,
        y=[round(float(v), 4) for v in work["flow_sig"].tolist()],
        name="Flow: Signal Chg (2w)",
        marker_color="#00d4ff",
    ))
    fig.add_trace(go.Bar(
        x=syms,
        y=[round(float(v), 4) for v in work["flow_vol"].tolist()],
        name="Flow: Vol Chg (2w)",
        marker_color="#ffbe0b",
    ))
    fig.add_trace(go.Scatter(
        x=syms,
        y=[round(float(v), 4) for v in work["flow_exp"].tolist()],
        mode="markers",
        name="Net Expected Flow (t+2w)",
        marker=dict(size=9, color="#00f5d4", symbol="diamond", line=dict(width=1, color="#0f172a")),
        customdata=hover_net,
        hovertemplate="%{customdata}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=syms,
        y=[round(float(v), 4) for v in work["flow_rec"].tolist()],
        mode="markers",
        name="Recent Flow (t-2w → t)",
        marker=dict(size=7, color="#a855f7", symbol="circle-open", line=dict(width=2, color="#a855f7")),
        hovertemplate="%{x}<br>Recent Flow (t-2w→t): %{y:+.3f}u<extra></extra>",
    ))
    fig.add_hline(y=0.0, line_color="#64748b", line_width=1)
    fig.update_layout(
        title="Expected 2-Week Flow Decomposition (Signal Chg + Vol Chg) & Recent Flows (Risk Units)",
        barmode="relative",
        yaxis_title="Position Flow (Risk Units)",
        height=420,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    return apply_plotly_theme(fig)


def _build_signal_corr_heatmap(signal_corr: pd.DataFrame | None, active_symbols: list[str]) -> go.Figure:
    fig = go.Figure()
    if signal_corr is None or signal_corr.empty:
        fig.add_annotation(
            text="Pairwise CTA signal correlation matrix unavailable.",
            xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
            font=dict(color="#ffbe0b", size=13),
        )
        fig.update_layout(title="Pairwise CTA Signal Correlation Matrix (Trailing 252D)", height=420)
        return apply_plotly_theme(fig)

    keep = [s for s in active_symbols if s in signal_corr.index and s in signal_corr.columns]
    sub = signal_corr.loc[keep, keep] if len(keep) >= 2 else signal_corr
    z_df = sub.apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan).fillna(0.0)
    labels = [
        str(c).replace(" Curncy", "").replace(" Index", "").replace(" Comdty", "").replace(" US Equity", "")
        for c in z_df.columns
    ]
    z_list = [[round(float(v), 3) for v in row] for row in z_df.to_numpy(dtype=float)]
    text_list = [[f"{v:.2f}" for v in row] for row in z_list]

    fig.add_trace(go.Heatmap(
        z=z_list,
        x=labels,
        y=labels,
        colorscale="RdBu",
        zmin=-1.0,
        zmax=1.0,
        text=text_list,
        texttemplate="%{text}",
        textfont={"size": 9},
        colorbar=dict(title="Corr", thickness=12),
        hovertemplate="%{y} vs %{x}: %{z:+.2f}<extra></extra>",
    ))
    fig.update_layout(
        title="Pairwise CTA Signal Correlation Matrix (Trailing 252D Daily Signals)",
        height=480,
        margin=dict(l=70, r=20, t=50, b=70),
    )
    return apply_plotly_theme(fig)


def _build_spx_regime_panel(spx_regime: dict | None, target_vol: float) -> html.Div:
    reg = spx_regime or {}
    curr_corr = _finite(reg.get("current_corr_63d"))
    down_ret = _finite(reg.get("spx_down_cta_ann_ret"))
    up_ret = _finite(reg.get("spx_up_cta_ann_ret"))
    down_hit = _finite(reg.get("spx_down_hit_rate"))
    up_hit = _finite(reg.get("spx_up_hit_rate"))
    port_scale = _finite(reg.get("portfolio_vol_scale"))
    real_pvol = _finite(reg.get("realized_port_vol"))
    cov_pvol = _finite(reg.get("cov_port_vol"))

    kpis = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("63D CTA-SPX CORRELATION", className="text-muted d-block"),
            html.H4(f"{curr_corr:+.2f}" if curr_corr is not None else "N/A", className="text-info mb-0"),
            html.Small("Rolling 3M return correlation", className="text-muted"),
        ]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("SPX DOWN-DAYS CTA RET", className="text-muted d-block"),
            html.H4(f"{down_ret * 100:+.1f}%" if down_ret is not None else "N/A", className="text-warning mb-0"),
            html.Small(f"Hit rate: {down_hit * 100:.1f}%" if down_hit is not None else "Crisis-alpha convexity", className="text-muted"),
        ]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("SPX UP-DAYS CTA RET", className="text-muted d-block"),
            html.H4(f"{up_ret * 100:+.1f}%" if up_ret is not None else "N/A", className="text-success mb-0"),
            html.Small(f"Hit rate: {up_hit * 100:.1f}%" if up_hit is not None else "Bull-market capture", className="text-muted"),
        ]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("3Y PORTFOLIO VOL SCALE", className="text-muted d-block"),
            html.H4(f"{port_scale:.2f}x" if port_scale is not None else "N/A", className="text-primary mb-0"),
            html.Small(
                f"Realized {real_pvol * 100:.1f}% / Cov {cov_pvol * 100:.1f}% → {target_vol * 100:.0f}% target"
                if (real_pvol is not None and cov_pvol is not None)
                else f"Target vol: {target_vol * 100:.0f}%",
                className="text-muted",
            ),
        ]), className="h-100"), md=3, xs=6),
    ], className="g-2 mb-3")

    dates = list(reg.get("dates") or [])
    corrs_raw = list(reg.get("corr_63d") or [])
    clean_x, clean_y = [], []
    for d, c in zip(dates, corrs_raw):
        fc = _finite(c)
        if fc is not None:
            clean_x.append(str(d))
            clean_y.append(round(fc, 4))

    fig = go.Figure()
    if clean_x:
        fig.add_trace(go.Scatter(
            x=clean_x,
            y=clean_y,
            mode="lines",
            name="63D CTA vs. SPX Corr",
            line=dict(color="#00d4ff", width=2.2),
            fill="tozeroy",
            fillcolor="rgba(0, 212, 255, 0.12)",
            hovertemplate="%{x}<br>63D Corr: %{y:+.2f}<extra></extra>",
        ))
        fig.add_hline(y=0.0, line_dash="dash", line_color="#94a3b8")
        fig.update_layout(
            title="S&P 500 Correlation & Crisis-Alpha Regime (Rolling 63D CTA vs. SPX Return Correlation)",
            yaxis=dict(title="Correlation", range=[-1.0, 1.0]),
            height=340,
        )
    else:
        fig.add_annotation(
            text="Rolling 63D CTA-SPX correlation series unavailable.",
            xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
            font=dict(color="#ffbe0b", size=13),
        )
        fig.update_layout(title="S&P 500 Correlation & Crisis-Alpha Regime", height=320)
    fig = apply_plotly_theme(fig)

    return html.Div([kpis, dcc.Graph(id="cta-spx-regime-graph", figure=fig)])


def _short_sym(sym: str) -> str:
    return (
        str(sym)
        .replace(" Curncy", "")
        .replace(" Index", "")
        .replace(" Comdty", "")
        .replace(" US Equity", "")
    )


def _build_multi_dealer_comparison_fig(cons_df: pd.DataFrame) -> go.Figure:
    work = cons_df.copy()
    work["cons"] = pd.to_numeric(work.get("Consensus Signal"), errors="coerce").fillna(0.0)
    work["ubs"] = pd.to_numeric(work.get("UBS Signal"), errors="coerce")
    work["barc"] = pd.to_numeric(work.get("Barclays/Breakout Signal"), errors="coerce")
    work["bofa"] = pd.to_numeric(work.get("BofA/TSMOM Signal"), errors="coerce")
    work = work.sort_values("cons", ascending=False)

    syms = work["Symbol"].astype(str).tolist()
    fig = go.Figure()

    # Dispersion range whiskers (min -> max across active dealer models)
    wx: list[str | None] = []
    wy: list[float | None] = []
    for s, u, b, bf in zip(syms, work["ubs"].tolist(), work["barc"].tolist(), work["bofa"].tolist()):
        vals = [v for v in (_finite(u), _finite(b), _finite(bf)) if v is not None]
        if len(vals) >= 2:
            wx.extend([s, s, None])
            wy.extend([round(min(vals), 4), round(max(vals), 4), None])
    if wx:
        fig.add_trace(go.Scatter(
            x=wx,
            y=wy,
            mode="lines",
            name="Dealer Spread (Min–Max)",
            line=dict(color="rgba(148, 163, 184, 0.55)", width=2),
            hoverinfo="skip",
        ))

    fig.add_trace(go.Bar(
        x=syms,
        y=[round(float(v), 4) for v in work["cons"].tolist()],
        name="Multi-Dealer Consensus",
        marker=dict(color="rgba(0, 245, 212, 0.28)", line=dict(color="#00f5d4", width=1.4)),
        hovertemplate="%{x}<br>Consensus: %{y:+.3f}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=syms,
        y=[round(v, 4) if v is not None else None for v in (_finite(x) for x in work["ubs"].tolist())],
        mode="markers",
        name="UBS EWMA",
        marker=dict(size=8, color="#4361ee", symbol="circle", line=dict(width=1, color="#ffffff")),
        hovertemplate="%{x}<br>UBS EWMA: %{y:+.3f}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=syms,
        y=[round(v, 4) if v is not None else None for v in (_finite(x) for x in work["barc"].tolist())],
        mode="markers",
        name="Barclays / Breakout",
        marker=dict(size=8, color="#f59e0b", symbol="diamond", line=dict(width=1, color="#0f172a")),
        hovertemplate="%{x}<br>Barclays/Breakout: %{y:+.3f}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=syms,
        y=[round(v, 4) if v is not None else None for v in (_finite(x) for x in work["bofa"].tolist())],
        mode="markers",
        name="BofA / TSMOM",
        marker=dict(size=8, color="#a855f7", symbol="triangle-up", line=dict(width=1, color="#ffffff")),
        hovertemplate="%{x}<br>BofA/TSMOM: %{y:+.3f}<extra></extra>",
    ))

    fig.add_hline(y=0.0, line_color="#64748b", line_width=1)
    fig.add_hline(y=0.70, line_dash="dot", line_color="rgba(34, 197, 94, 0.7)")
    fig.add_hline(y=-0.70, line_dash="dot", line_color="rgba(239, 68, 68, 0.7)")
    fig.update_layout(
        title="Cross-Dealer CTA Positioning Consensus vs. Individual Models (UBS / Barclays / BofA)",
        yaxis=dict(title="Positioning Score [-1, +1]", range=[-1.08, 1.08]),
        height=420,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    return apply_plotly_theme(fig)


def _build_reversal_radar_fig(cons_df: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    xs: list[float] = []
    ys: list[float] = []
    scores: list[float] = []
    sizes: list[float] = []
    labels: list[str] = []
    hovers: list[str] = []

    for _, row in cons_df.iterrows():
        cons_v = _finite(row.get("Consensus Signal"))
        atr_v = _finite(row.get("Dist to Flip (ATR)"))
        risk_v = _finite(row.get("Reversal Risk Score"))
        if cons_v is None or atr_v is None or risk_v is None:
            continue
        sym = str(row.get("Symbol", ""))
        ac = str(row.get("Asset Class", ""))
        ubs_v = _finite(row.get("UBS Signal"))
        barc_v = _finite(row.get("Barclays/Breakout Signal"))
        bofa_v = _finite(row.get("BofA/TSMOM Signal"))
        fast_f = _finite(row.get("Flip Trigger (Fast)"))
        med_f = _finite(row.get("Flip Trigger (Med)"))
        dist_p = _finite(row.get("Dist to Flip (%)"))
        cot_z = _finite(row.get("COT Z-Score"))
        flag = str(row.get("Reversal Flag", "LOW"))
        drivers = str(row.get("Reversal Drivers", ""))

        xs.append(round(abs(cons_v), 4))
        ys.append(round(min(atr_v, 10.0), 3))
        scores.append(round(risk_v, 1))
        sizes.append(round(12.0 + 0.18 * risk_v, 1))
        labels.append(_short_sym(sym))

        ubs_s = f"{ubs_v:+.2f}" if ubs_v is not None else "N/A"
        barc_s = f"{barc_v:+.2f}" if barc_v is not None else "N/A"
        bofa_s = f"{bofa_v:+.2f}" if bofa_v is not None else "N/A"
        ff_s = f"{fast_f:.4f}" if fast_f is not None else "N/A"
        mf_s = f"{med_f:.4f}" if med_f is not None else "N/A"
        dp_s = f"{dist_p:+.2f}%" if dist_p is not None else "N/A"
        cot_s = f"{cot_z:+.2f}σ" if cot_z is not None else "Unmapped"
        hovers.append(
            f"<b>{sym}</b> ({ac}) — <b>{flag}</b> ({risk_v:.1f}/100)<br>"
            f"Consensus: {cons_v:+.3f} | UBS {ubs_s} · Barclays {barc_s} · BofA {bofa_s}<br>"
            f"Dist to Flip: {atr_v:.2f} ATR ({dp_s})<br>"
            f"Fast Flip: {ff_s} | Med Flip: {mf_s} | COT Z: {cot_s}<br>"
            f"Drivers: {drivers}"
        )

    if not xs:
        fig.add_annotation(
            text="No finite reversal radar metrics available for current filter.",
            xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
            font=dict(color="#ffbe0b", size=13),
        )
        fig.update_layout(title="CTA Reversal Risk Radar (Crowding vs. Distance to Flip Trigger)", height=420)
        return apply_plotly_theme(fig)

    y_max = max(3.5, max(ys) * 1.15)
    # Danger zone at bottom-right: Crowded (|Consensus| >= 0.65) + Near Flip Trigger (<= 1.5 ATR)
    fig.add_shape(
        type="rect",
        x0=0.65, x1=1.06, y0=-0.15, y1=1.5,
        fillcolor="rgba(239, 68, 68, 0.14)",
        line=dict(color="rgba(239, 68, 68, 0.55)", width=1, dash="dot"),
        layer="below",
    )
    fig.add_annotation(
        x=0.855, y=0.18,
        text="HIGH-RISK ZONE<br>(Crowded + Near Flip)",
        showarrow=False,
        font=dict(color="#fca5a5", size=10),
    )
    fig.add_hline(y=1.5, line_dash="dash", line_color="rgba(245, 158, 11, 0.65)")
    fig.add_vline(x=0.70, line_dash="dash", line_color="rgba(245, 158, 11, 0.65)")

    fig.add_trace(go.Scatter(
        x=xs,
        y=ys,
        mode="markers+text",
        text=labels,
        textposition="top center",
        textfont=dict(size=10, color="#e2e8f0"),
        marker=dict(
            size=sizes,
            color=scores,
            colorscale="RdYlGn_r",
            cmin=0.0,
            cmax=100.0,
            showscale=True,
            colorbar=dict(title="Risk", thickness=12),
            line=dict(width=1, color="#0f172a"),
        ),
        customdata=hovers,
        hovertemplate="%{customdata}<extra></extra>",
        name="Assets",
    ))
    fig.update_layout(
        title="CTA Reversal Risk Radar — |Consensus Crowding| vs. Distance to Nearest Flip Trigger (ATR)",
        xaxis=dict(title="|Consensus Positioning| (0 = Neutral, 1 = Saturated)", range=[-0.03, 1.08]),
        yaxis=dict(title="Distance to Nearest Opposing Flip Trigger (ATR, Lower = Tighter)", range=[-0.2, y_max]),
        height=440,
        showlegend=False,
    )
    return apply_plotly_theme(fig)


def _build_rag_cta_context_card(db_path=None) -> html.Div:
    """Compact read-only RAG context card surfacing grounded dealer CTA notes (zero LLM latency)."""
    try:
        from src.rag.retrieval.hybrid_search import query_workflow_context

        hits = query_workflow_context(
            "CTA positioning Barclays UBS BofA reversal trigger",
            top_k=4,
            db_path=db_path,
        )
    except Exception:
        hits = []

    if not hits:
        return html.Div(
            dbc.Alert(
                "No dealer CTA research context indexed yet. Capture Barclays/UBS/BofA commentary in "
                "Research Portal (/research-rag → Information Capture Hub) to enrich this panel.",
                color="secondary",
                className="py-2 small mt-3 mb-0",
            ),
            id="cta-rag-context-card",
        )

    items = []
    for h in hits[:4]:
        src = str(h.get("source") or "Research")
        pdate = str(h.get("publication_date") or "-")
        topic = str(h.get("topic") or "CTA")
        score = _finite(h.get("rrf_score"))
        score_txt = f"RRF {score:.4f}" if score is not None else ""
        snippet = str(h.get("snippet") or h.get("content") or "").strip().replace("\n", " ")
        if len(snippet) > 220:
            snippet = snippet[:217].rstrip() + "..."
        items.append(
            html.Li([
                html.Span(f"{src} ({pdate})", className="fw-semibold text-info me-2"),
                dbc.Badge(topic, color="dark", className="border border-secondary me-2"),
                html.Small(score_txt, className="text-muted me-2") if score_txt else html.Span(),
                html.Div(snippet, className="small text-light opacity-75 mt-1"),
            ], className="mb-2")
        )

    return html.Div(
        dbc.Card([
            dbc.CardHeader(
                html.Span("📚 Latest RAG Dealer CTA Context (Read-Only DuckDB · Zero LLM Latency)", className="fw-semibold small text-info"),
                className="py-2",
            ),
            dbc.CardBody(
                html.Ul(items, style={"listStyleType": "none", "paddingLeft": 0, "marginBottom": 0}),
                className="py-2",
            ),
        ], className="border-secondary bg-dark mt-3"),
        id="cta-rag-context-card",
    )


def _build_multi_dealer_radar_section(
    cons_bundle: dict[str, Any] | None,
    selected_classes: list[str],
) -> html.Div:
    header = html.Div([
        html.H5("🧭 Multi-Dealer CTA Positioning Consensus & Reversal Risk Radar", className="text-info fw-bold mt-4 mb-1"),
        html.Small(
            "Cross-model institutional CTA synthesis: UBS Q-Series EWMA · Barclays/SocGen Donchian+MA Flip Triggers · "
            "BofA/GS Vol-Adjusted TSMOM · Live CFTC COT Crowding · Optional Pillar 4 Dealer Research Extracts.",
            className="text-muted d-block mb-3",
        ),
    ])

    raw_df = cons_bundle.get("consensus_df") if isinstance(cons_bundle, dict) else None
    if raw_df is None or not isinstance(raw_df, pd.DataFrame) or raw_df.empty:
        return html.Div([
            header,
            dbc.Alert(
                "DataStatus.UNAVAILABLE: Multi-Dealer Consensus & Reversal Risk Radar inputs unavailable.",
                color="warning",
                className="mb-4",
            ),
        ])

    f_df = raw_df[raw_df["Asset Class"].isin(selected_classes)].copy() if selected_classes else raw_df.copy()
    if f_df.empty:
        return html.Div([
            header,
            dbc.Alert("No Multi-Dealer Consensus rows match the active Asset Class filter.", color="info", className="mb-4"),
        ])

    f_df = f_df.sort_values(["Reversal Risk Score", "Model Dispersion"], ascending=[False, False]).reset_index(drop=True)
    n_high = int((f_df["Reversal Flag"] == "HIGH REVERSAL RISK").sum())
    n_elev = int((f_df["Reversal Flag"] == "ELEVATED").sum())
    n_watch = int((f_df["Reversal Flag"] == "WATCH").sum())

    valid_atr = f_df.dropna(subset=["Dist to Flip (ATR)"])
    if not valid_atr.empty:
        t_row = valid_atr.loc[valid_atr["Dist to Flip (ATR)"].idxmin()]
        tight_val = f"{_short_sym(str(t_row['Symbol']))} ({float(t_row['Dist to Flip (ATR)']):.2f} ATR)"
        tight_sub = f"{t_row['Symbol']} · Fast Flip {t_row['Flip Trigger (Fast)']}"
    else:
        tight_val = "N/A"
        tight_sub = "No opposing triggers"

    d_row = f_df.loc[f_df["Model Dispersion"].idxmax()]
    disp_val = f"{_short_sym(str(d_row['Symbol']))} ({float(d_row['Model Dispersion']):.3f})"
    disp_sub = f"{d_row['Symbol']} · Cross-model σ"

    cot_cnt = int(f_df["COT Z-Score"].notna().sum()) if "COT Z-Score" in f_df.columns else 0
    rag_cnt = int(f_df["RAG Dealer Count"].sum()) if "RAG Dealer Count" in f_df.columns else 0

    radar_kpis = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("HIGH / ELEVATED REVERSAL FLAGS", className="text-muted d-block"),
            html.H5(f"{n_high} High · {n_elev} Elevated", className="text-danger mb-0" if n_high > 0 else "text-warning mb-0"),
            html.Small(f"{n_watch} Watch · {len(f_df)} Screened", className="text-muted"),
        ]), className="h-100 border-secondary"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("TIGHTEST FLIP TRIGGER (ATR)", className="text-muted d-block"),
            html.H5(tight_val, className="text-warning mb-0"),
            html.Small(tight_sub, className="text-muted"),
        ]), className="h-100 border-secondary"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("HIGHEST DEALER DISPERSION", className="text-muted d-block"),
            html.H5(disp_val, className="text-info mb-0"),
            html.Small(disp_sub, className="text-muted"),
        ]), className="h-100 border-secondary"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("SOURCES ACTIVE", className="text-muted d-block"),
            html.H5(f"3 Models · COT {cot_cnt}/{len(f_df)} · RAG {rag_cnt}", className="text-success mb-0"),
            html.Small("UBS · Barclays-Breakout · BofA-TSMOM · CFTC COT · RAG", className="text-muted"),
        ]), className="h-100 border-secondary"), md=3, xs=6),
    ], className="g-2 mb-3")

    fig_multi = _build_multi_dealer_comparison_fig(f_df)
    fig_radar = _build_reversal_radar_fig(f_df)

    tbl_df = pd.DataFrame({
        "Symbol": f_df["Symbol"].astype(str),
        "Asset Class": f_df["Asset Class"].astype(str),
        "Price": pd.to_numeric(f_df["Price"], errors="coerce").round(4),
        "UBS": pd.to_numeric(f_df["UBS Signal"], errors="coerce").round(3),
        "Barclays": pd.to_numeric(f_df["Barclays/Breakout Signal"], errors="coerce").round(3),
        "BofA": pd.to_numeric(f_df["BofA/TSMOM Signal"], errors="coerce").round(3),
        "Consensus": pd.to_numeric(f_df["Consensus Signal"], errors="coerce").round(3),
        "Dispersion": pd.to_numeric(f_df["Model Dispersion"], errors="coerce").round(3),
        "Fast Flip": pd.to_numeric(f_df["Flip Trigger (Fast)"], errors="coerce").round(4),
        "Med Flip": pd.to_numeric(f_df["Flip Trigger (Med)"], errors="coerce").round(4),
        "Dist (ATR)": pd.to_numeric(f_df["Dist to Flip (ATR)"], errors="coerce").round(2),
        "COT Z": pd.to_numeric(f_df["COT Z-Score"], errors="coerce").round(2),
        "Risk Score": pd.to_numeric(f_df["Reversal Risk Score"], errors="coerce").round(1),
        "Reversal Flag": f_df["Reversal Flag"].astype(str),
        "Reversal Drivers": f_df["Reversal Drivers"].astype(str),
    })

    radar_table = PerspectiveDataTable(
        data=_json_safe_records(tbl_df),
        columns=[{"name": c, "id": c} for c in tbl_df.columns],
        style_table={"overflowX": "auto", "maxHeight": "420px", "overflowY": "auto"},
        style_cell={"textAlign": "left", "padding": "6px", "fontSize": "12px"},
        style_header={"backgroundColor": "#1e2430", "color": "white", "fontWeight": "bold"},
        style_data={"backgroundColor": "#111520", "color": "#e2e8f0"},
        style_data_conditional=[
            {"if": {"filter_query": '{Reversal Flag} = "HIGH REVERSAL RISK"', "column_id": "Reversal Flag"}, "color": "#ff4d6d", "fontWeight": "bold"},
            {"if": {"filter_query": '{Reversal Flag} = "ELEVATED"', "column_id": "Reversal Flag"}, "color": "#ffbe0b", "fontWeight": "bold"},
            {"if": {"filter_query": '{Reversal Flag} = "WATCH"', "column_id": "Reversal Flag"}, "color": "#38bdf8", "fontWeight": "bold"},
            {"if": {"filter_query": '{Reversal Flag} = "LOW"', "column_id": "Reversal Flag"}, "color": "#22c55e"},
        ],
    )

    return html.Div([
        header,
        radar_kpis,
        dbc.Row([
            dbc.Col(dcc.Graph(id="cta-multi-dealer-graph", figure=fig_multi), lg=6, xs=12, className="mb-3"),
            dbc.Col(dcc.Graph(id="cta-reversal-radar-graph", figure=fig_radar), lg=6, xs=12, className="mb-3"),
        ], className="g-3"),
        html.H6("Multi-Dealer Reversal Flag & Flip-Trigger Monitor (Ranked by Reversal Risk Score)", className="mb-2"),
        radar_table,
        _build_rag_cta_context_card(),
    ], className="mb-4")


def render_cta_analysis(n_clicks, target_vol, force_refresh: bool = False, asset_classes=None):
    target_vol = float(target_vol or 0.15)
    try:
        from src.risk.cta_momentum_engine import CTA_UNIVERSE, get_cta_analytics_bundle

        bundle = get_cta_analytics_bundle(target_vol=target_vol, force_refresh=force_refresh)
        df = bundle.get("positioning", pd.DataFrame()) if isinstance(bundle, dict) else pd.DataFrame()
        signal_corr = bundle.get("signal_corr", pd.DataFrame()) if isinstance(bundle, dict) else pd.DataFrame()
        spx_regime = bundle.get("spx_regime", {}) if isinstance(bundle, dict) else {}
    except Exception:
        CTA_UNIVERSE = {ac: [] for ac in _ALL_ASSET_CLASSES}
        df = pd.DataFrame()
        signal_corr = pd.DataFrame()
        spx_regime = {}

    if df is None or df.empty:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: CTA positioning model inputs unavailable in Unified DAO. "
            "Please trigger market data ingestion.",
            color="warning",
            className="my-3",
        )

    selected_classes = list(asset_classes) if asset_classes else list(CTA_UNIVERSE.keys())
    if "Asset Class" in df.columns and selected_classes:
        df = df[df["Asset Class"].isin(selected_classes)].copy()

    if df.empty:
        return dbc.Alert(
            f"No CTA instruments match selected asset classes: {', '.join(selected_classes)}.",
            color="info",
            className="my-3",
        )

    sig_num = pd.to_numeric(df["Signal(t)"], errors="coerce").fillna(0.0)
    longs = df[sig_num > 0.10]
    shorts = df[sig_num < -0.10]
    neutrals = df[sig_num.abs() <= 0.10]
    avg_conv = float(sig_num.abs().mean())

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("LONG POSITIONING", className="text-muted d-block"), html.H4(f"{len(longs)} Assets", className="mb-0 text-success")]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("SHORT POSITIONING", className="text-muted d-block"), html.H4(f"{len(shorts)} Assets", className="mb-0 text-danger")]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("NEUTRAL / STALLED", className="text-muted d-block"), html.H4(f"{len(neutrals)} Assets", className="mb-0 text-warning")]), className="h-100"), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("AVG TREND CONVICTION", className="text-muted d-block"), html.H4(f"{avg_conv:.2f}", className="mb-0 text-info")]), className="h-100"), md=3, xs=6),
    ], className="g-2 mb-4 align-items-stretch")

    # Classify setups using risk-unit Expected Flow (never blank when OTC % ADV is UNAVAILABLE)
    exp_flow_num = pd.to_numeric(df.get("Expected Flow"), errors="coerce").fillna(0.0)
    m_longs = df[(sig_num > 0.10) & (exp_flow_num > 0.02)]
    m_shorts = df[(sig_num < -0.10) & (exp_flow_num < -0.02)]
    momentum_trades = pd.concat([m_longs, m_shorts]).assign(_abs_f=lambda x: pd.to_numeric(x["Expected Flow"], errors="coerce").abs()).sort_values("_abs_f", ascending=False)

    c_longs = df[(sig_num > 0.15) & (exp_flow_num < -0.02)]
    c_shorts = df[(sig_num < -0.15) & (exp_flow_num > 0.02)]
    contrarian_trades = pd.concat([c_longs, c_shorts]).assign(_abs_f=lambda x: pd.to_numeric(x["Expected Flow"], errors="coerce").abs()).sort_values("_abs_f", ascending=False)

    def _fmt_flow_detail(row: pd.Series) -> str:
        ef = _finite(row.get("Expected Flow")) or 0.0
        fs = _finite(row.get("Flow: Signal Chg")) or 0.0
        fv = _finite(row.get("Flow: Vol Chg")) or 0.0
        adv_val = _finite(row.get("Expected Flow % ADV"))
        adv_ok = str(row.get("ADV Status", "")) == "VALID" and adv_val is not None
        adv_suffix = f" · {adv_val:+.2f}% ADV" if adv_ok else ""
        return f"Exp Flow {ef:+.2f}u (Sig {fs:+.2f} / Vol {fv:+.2f}){adv_suffix}"

    mom_items = []
    if not momentum_trades.empty:
        for _, row in momentum_trades.head(8).iterrows():
            direction = "Long" if float(row["Signal(t)"]) > 0 else "Short"
            action = "Buying" if float(row["Expected Flow"]) > 0 else "Selling"
            mom_items.append(
                html.Li(
                    f"{row['Symbol']} ({row['Asset Class']}): {direction} — CTA expected to keep {action} ({_fmt_flow_detail(row)})",
                    className="mb-1 small",
                )
            )
    else:
        mom_items = [html.P("No high-conviction momentum additions expected for current filter.", className="text-muted small mb-0")]

    contra_items = []
    if not contrarian_trades.empty:
        for _, row in contrarian_trades.head(8).iterrows():
            direction = "Long" if float(row["Signal(t)"]) > 0 else "Short"
            action = "Trimming/Selling" if float(row["Expected Flow"]) < 0 else "Covering/Buying"
            contra_items.append(
                html.Li(
                    f"{row['Symbol']} ({row['Asset Class']}): Extended {direction} — CTA expected to start {action} ({_fmt_flow_detail(row)})",
                    className="mb-1 small",
                )
            )
    else:
        contra_items = [html.P("No contrarian unwind/reversal flows expected for current filter.", className="text-muted small mb-0")]

    setups = dbc.Row([
        dbc.Col(dbc.Card([
            dbc.CardHeader("🔥 Going with Momentum (Adding / Building)", className="bg-success text-white fw-semibold"),
            dbc.CardBody(html.Ul(mom_items, style={"listStyleType": "none", "paddingLeft": 0, "marginBottom": 0})),
        ], className="h-100"), md=6, xs=12, className="mb-2"),
        dbc.Col(dbc.Card([
            dbc.CardHeader("⚠️ Turning Points / Contrarian (Unwinding / Vol-Deleveraging)", className="bg-warning text-dark fw-semibold"),
            dbc.CardBody(html.Ul(contra_items, style={"listStyleType": "none", "paddingLeft": 0, "marginBottom": 0})),
        ], className="h-100"), md=6, xs=12, className="mb-2"),
    ], className="mb-4 g-2")

    # Positioning & Flow Matrix with truthful Trend State (zero fake "DeMark Signal" / "Setup 9")
    df_disp = df.copy()
    df_disp["Trend State"] = [
        _classify_trend_state(_finite(v) or 0.0) for v in df_disp["Signal(t)"].tolist()
    ]
    preferred_cols = [
        "Symbol", "Asset Class", "Price", "Trend State",
        "Signal(t)", "Fast (1M)", "Medium (3M)", "Slow (6M-12M)",
        "Signal(t-2w)", "Exp Signal(t+2w)", "Flat Signal(t+2w)", "Bull +1s Signal", "Bear -1s Signal",
        "Vol(t-2w)", "Realized Vol", "Exp Vol(t+2w)",
        "Position(t-2w)", "Position", "Scaled Position", "Max Abs Pos", "Pct Of Max Pos",
        "Recent Flow", "Expected Flow", "Flow: Signal Chg", "Flow: Vol Chg",
        "Position % ADV", "Expected Flow % ADV", "ADV Status", "As-Of",
    ]
    ordered_cols = [c for c in preferred_cols if c in df_disp.columns] + [c for c in df_disp.columns if c not in preferred_cols]
    df_disp = df_disp[ordered_cols]

    as_of_max = str(df_disp["As-Of"].max()) if "As-Of" in df_disp.columns else "N/A"
    live_adv_cnt = int((df_disp.get("ADV Status", pd.Series(dtype=str)).astype(str) == "VALID").sum())
    as_of_badge = dbc.Badge(
        f"UBS Q-Series CTA Engine · {len(df_disp)} Instruments ({df_disp['Asset Class'].nunique()} Classes) · "
        f"Vol Floor >= 4% · Leverage Cap ±3.0x · Live ADV {live_adv_cnt}/{len(df_disp)} · As-Of {as_of_max}",
        color="info",
        className="mb-3 p-2",
    )

    table = PerspectiveDataTable(
        data=_json_safe_records(df_disp),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}}
            if pd.api.types.is_numeric_dtype(df_disp[i]) else {"name": i, "id": i}
            for i in df_disp.columns
        ],
        style_table={"overflowX": "auto", "maxHeight": "430px", "overflowY": "auto"},
        style_cell={"textAlign": "left", "padding": "6px"},
        style_header={"backgroundColor": "rgb(30, 30, 30)", "color": "white", "fontWeight": "bold"},
        style_data={"backgroundColor": "rgb(50, 50, 50)", "color": "white"},
        style_data_conditional=[
            {"if": {"filter_query": "{Signal(t)} > 0.1", "column_id": "Signal(t)"}, "color": "#00c853", "fontWeight": "bold"},
            {"if": {"filter_query": "{Signal(t)} < -0.1", "column_id": "Signal(t)"}, "color": "#ff1744", "fontWeight": "bold"},
        ],
    )

    # All 4 UBS Spec Visualizations
    fig_signals = _build_signals_comparison_fig(df)
    fig_flows = _build_flow_decomposition_fig(df)
    avail_syms = [str(s) for s in df["Symbol"].dropna().tolist()]
    fig_corr = _build_signal_corr_heatmap(signal_corr, avail_syms)
    spx_panel = _build_spx_regime_panel(spx_regime, target_vol)

    # Asset Class Breakdown Tabs
    tabs_children = []
    for ac in selected_classes:
        if "Asset Class" not in df.columns:
            continue
        df_ac = df[df["Asset Class"] == ac]
        if df_ac.empty:
            tabs_children.append(dbc.Tab(label=ac, children=[html.P(f"No pricing data for {ac}", className="p-3")]))
            continue

        fig_ac = px.bar(
            df_ac,
            x="Symbol",
            y="Signal(t)",
            color="Signal(t)",
            color_continuous_scale="RdYlGn",
            range_color=[-1, 1],
            title=f"{ac} Signal Strengths",
        )
        fig_ac.update_layout(template="plotly_dark", height=300)
        adv_s = pd.to_numeric(df_ac["Position % ADV"], errors="coerce").dropna()
        adv_summary = (
            f"Max Position % ADV: {adv_s.abs().max():.2f}%"
            if not adv_s.empty
            else "Max Position % ADV: UNAVAILABLE (OTC / no live volume)"
        )
        tab_content = dbc.Row([
            dbc.Col(dcc.Graph(figure=fig_ac), md=8, xs=12),
            dbc.Col(html.Div([
                html.H6(f"{ac} Summary"),
                html.P(f"Total Assets: {len(df_ac)}"),
                html.P(f"Average Signal(t): {pd.to_numeric(df_ac['Signal(t)'], errors='coerce').mean():+.2f}"),
                html.P(f"Net Expected Flow (2w): {pd.to_numeric(df_ac['Expected Flow'], errors='coerce').sum():+.2f}u"),
                html.P(adv_summary, className="small text-muted"),
            ], className="mt-3"), md=4, xs=12),
        ], className="p-3")
        tabs_children.append(dbc.Tab(label=ac, children=[tab_content]))

    default_sym = avail_syms[0] if avail_syms else ""
    tv_drilldown = html.Div([
        dbc.Row([
            dbc.Col(html.H5("📉 Interactive Trend-Following Price & Exact Signal(t) Inspector", className="mb-0"), md=8),
            dbc.Col(
                dcc.Dropdown(
                    id="cta-tv-symbol",
                    options=[{"label": s, "value": s} for s in avail_syms],
                    value=default_sym,
                    clearable=False,
                    className="text-dark",
                ),
                md=4,
            ),
        ], className="align-items-center g-2 mt-4 mb-2"),
        dcc.Loading(html.Div(id="cta-tv-chart-container", children=_build_cta_trend_tv_chart(default_sym))),
    ])

    # Multi-Dealer CTA Positioning Consensus & Reversal Risk Radar (Pillar 3)
    try:
        from src.risk.cta_multi_dealer_engine import get_multi_dealer_cta_consensus

        cons_bundle = get_multi_dealer_cta_consensus(target_vol=target_vol, force_refresh=force_refresh)
    except Exception:
        cons_bundle = None
    multi_dealer_section = _build_multi_dealer_radar_section(cons_bundle, selected_classes)

    return html.Div([
        as_of_badge,
        metrics,
        multi_dealer_section,
        setups,
        html.H5("🎯 Momentum Signals: Today vs. Monte Carlo 2-Week Expected", className="mt-4"),
        dcc.Graph(id="cta-signals-comparison-graph", figure=fig_signals, className="mb-4"),
        html.H5("📈 Expected 2-Week Flow Decomposition (Signal Chg vs. Vol Chg) & Recent Flows", className="mt-4"),
        dcc.Graph(id="cta-flow-decomp-graph", figure=fig_flows, className="mb-4"),
        html.H5("📊 Replicated UBS Q-Series Positioning & Flow Matrix", className="mt-4"),
        table,
        html.H5("🔗 Cross-Asset CTA Signal Correlation Matrix", className="mt-5"),
        dcc.Graph(id="cta-signal-corr-heatmap", figure=fig_corr, className="mb-4"),
        html.H5("🛡️ S&P 500 Correlation & Crisis-Alpha Regime", className="mt-5"),
        spx_panel,
        tv_drilldown,
        html.H5("🔍 Asset Class Details", className="mt-5"),
        dbc.Tabs(tabs_children),
    ])

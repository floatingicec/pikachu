"""Reusable Multi-Asset Factor & Carry Basket Lab Dash component.

ID-prefixed institutional research workbench mounted in both `/fx-carry`
(`prefix="fx-fbl"`, defaulting to ``FX``) and `/cross-asset` (`prefix="ca-fbl"`,
defaulting to ``Credit / Cross-Asset``). Strictly Zero-Mock: fails closed with
``DataStatus.UNAVAILABLE`` alerts when canonical DAO panels are absent.
"""

from __future__ import annotations

import math
from typing import Any

import dash
from dash import dcc, html
from dash.dependencies import Input, Output
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.analytics.engines.factor_basket_lab import FactorBasketLab, SIZING_METHODS
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.utils import apply_plotly_theme
from src.data.access.types import DataStatus
from src.data.factor_panel_adapters import ASSET_CLASS_OPTIONS, build_asset_factor_panel


_ASSET_CLASS_SIGNAL_DEFAULTS: dict[str, list[str]] = {
    "FX": ["tot_level", "tot_chg", "rate_diff_chg", "carry_level", "momentum_3m"],
    "Rates": ["rate_diff_chg", "carry_slope", "tot_level", "momentum_3m"],
    "Equities": ["tot_level", "rate_diff_chg", "momentum_3m", "momentum_12m_1m", "low_vol"],
    "Commodities": ["momentum_3m", "momentum_12m_1m", "vol_adj_mom", "short_term_rev_21d", "carry_roll", "carry_roll_chg"],
    "Credit / Cross-Asset": ["momentum_3m", "momentum_12m_1m", "vol_adj_mom", "tot_macro_beta", "low_vol"],
}

_SIGNAL_LABELS: dict[str, str] = {
    "tot_level": "Citi ToT Level",
    "tot_chg": "Citi ToT Δ (Horizon)",
    "rate_diff_chg": "Rate Diff / Carry Δ",
    "carry_level": "3M Carry Level",
    "carry_slope": "Yield Curve Carry / Slope",
    "carry_roll": "Roll / Carry Yield",
    "carry_roll_chg": "Roll / Carry Δ",
    "momentum_3m": "3M Momentum (63D)",
    "momentum_12m_1m": "12M–1M Momentum",
    "vol_adj_mom": "Vol-Adjusted Momentum",
    "short_term_rev_21d": "1M Reversal (21D)",
    "low_vol": "Low Volatility (-Vol)",
    "tot_macro_beta": "ToT Macro Beta",
}

_DEFAULT_PRIMARY_BY_AC: dict[str, str] = {
    "FX": "carry_level",
    "Rates": "carry_slope",
    "Equities": "momentum_12m_1m",
    "Commodities": "momentum_3m",
    "Credit / Cross-Asset": "momentum_3m",
}

_DEFAULT_SWEEP_BY_AC: dict[str, str] = {
    "FX": "tot_level",
    "Rates": "rate_diff_chg",
    "Equities": "tot_level",
    "Commodities": "short_term_rev_21d",
    "Credit / Cross-Asset": "vol_adj_mom",
}

_REGISTERED_PREFIXES: set[tuple[int, str]] = set()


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
    out: list[dict[str, Any]] = []
    for rec in df.to_dict("records"):
        clean: dict[str, Any] = {}
        for k, v in rec.items():
            if isinstance(v, (float, np.floating)):
                fv = float(v)
                clean[str(k)] = round(fv, 3) if math.isfinite(fv) else None
            elif pd.isna(v):
                clean[str(k)] = None
            else:
                clean[str(k)] = v
        out.append(clean)
    return out


def _signal_options(asset_class: str) -> list[dict[str, str]]:
    sigs = _ASSET_CLASS_SIGNAL_DEFAULTS.get(asset_class, _ASSET_CLASS_SIGNAL_DEFAULTS["FX"])
    return [{"label": _SIGNAL_LABELS.get(s, s), "value": s} for s in sigs]


def _make_table(df: pd.DataFrame, *, max_height: str = "340px") -> Any:
    if df is None or df.empty:
        return dbc.Alert("No rows available for this view.", color="secondary", className="py-2 small")
    cols = [
        {"name": str(c), "id": str(c), "type": "numeric", "format": {"specifier": ".2f"}}
        if pd.api.types.is_numeric_dtype(df[c])
        else {"name": str(c), "id": str(c)}
        for c in df.columns
    ]
    return PerspectiveDataTable(
        data=_safe_records(df),
        columns=cols,
        style_table={"overflowX": "auto", "maxHeight": max_height, "overflowY": "auto"},
        style_header={"backgroundColor": "#1e2430", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111520", "color": "#e2e8f0", "textAlign": "left", "padding": "6px", "fontSize": "12px"},
    )


def build_factor_basket_lab_layout(prefix: str = "fbl", *, default_asset_class: str = "FX") -> html.Div:
    """Build lightweight (< 5 ms) static layout for the Multi-Asset Factor & Carry Basket Lab."""
    ac = default_asset_class if default_asset_class in ASSET_CLASS_OPTIONS else "FX"
    sig_opts = _signal_options(ac)
    def_primary = _DEFAULT_PRIMARY_BY_AC.get(ac, sig_opts[0]["value"])
    def_sweep = _DEFAULT_SWEEP_BY_AC.get(ac, sig_opts[min(1, len(sig_opts) - 1)]["value"])

    controls = dbc.Card(
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Label("Asset Class", className="small text-muted fw-semibold"),
                    dcc.Dropdown(
                        id=f"{prefix}-asset-class",
                        options=[{"label": x, "value": x} for x in ASSET_CLASS_OPTIONS],
                        value=ac,
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=3, sm=6, xs=12),
                dbc.Col([
                    html.Label("Primary Signal", className="small text-muted fw-semibold"),
                    dcc.Dropdown(
                        id=f"{prefix}-primary-signal",
                        options=sig_opts,
                        value=def_primary,
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=3, sm=6, xs=12),
                dbc.Col([
                    html.Label("(n, m) Sweep Signal", className="small text-muted fw-semibold"),
                    dcc.Dropdown(
                        id=f"{prefix}-sweep-signal",
                        options=sig_opts,
                        value=def_sweep,
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=2, sm=6, xs=12),
                dbc.Col([
                    html.Label("Diff Horizon", className="small text-muted fw-semibold"),
                    dcc.Dropdown(
                        id=f"{prefix}-diff-horizon",
                        options=[
                            {"label": "5D (1W)", "value": 5},
                            {"label": "21D (1M)", "value": 21},
                            {"label": "63D (3M)", "value": 63},
                        ],
                        value=21,
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=2, sm=3, xs=6),
                dbc.Col([
                    html.Label("Rebalance", className="small text-muted fw-semibold"),
                    dcc.Dropdown(
                        id=f"{prefix}-rebal-freq",
                        options=[
                            {"label": "Weekly (W)", "value": "W"},
                            {"label": "Monthly (M)", "value": "M"},
                        ],
                        value="W",
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=1, sm=3, xs=6),
                dbc.Col([
                    html.Label("\u00a0", className="d-block small"),
                    dbc.Button("Run Lab", id=f"{prefix}-run-btn", color="primary", className="w-100 fw-semibold"),
                ], md=1, sm=12, xs=12),
            ], className="g-2 align-items-end"),
        ], className="py-2 px-3"),
        className="bg-dark border-secondary mb-3",
    )

    return html.Div([
        html.H5("🧪 Multi-Asset Factor & Carry Basket Lab", className="text-info fw-bold mb-1"),
        html.P(
            "Cross-sectional top-N / bottom-M factor research: Citi ToT, Carry, Rate Diff & Momentum sweeps, "
            "9×5 Aggregation × Sizing matrix, and Regime-Conditional P&L Cycle diagnostics (strict t-1 lag).",
            className="text-muted small mb-3",
        ),
        controls,
        dcc.Loading(
            html.Div(
                id=f"{prefix}-output",
                children=dbc.Alert(
                    f"Loading {ac} factor panel & cross-sectional basket lab from Unified DAO...",
                    color="secondary",
                    className="py-2 small",
                ),
            )
        ),
    ])


def _build_sweep_heatmap(sweep_df: pd.DataFrame, metric_col: str, title: str) -> go.Figure:
    fig = go.Figure()
    if sweep_df is None or sweep_df.empty or metric_col not in sweep_df.columns:
        fig.add_annotation(text="Sweep grid unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        fig.update_layout(title=title, height=340)
        return apply_plotly_theme(fig)

    piv = sweep_df.pivot(index="n", columns="m", values=metric_col).sort_index().sort_index(axis=1)
    z_mat = [[round(float(v), 2) if _finite(v) is not None else None for v in row] for row in piv.to_numpy(dtype=float)]
    txt = [[f"{v:+.2f}" if v is not None else "N/A" for v in row] for row in z_mat]
    fig.add_trace(go.Heatmap(
        z=z_mat,
        x=[f"Short {int(m)}" for m in piv.columns],
        y=[f"Long {int(n)}" for n in piv.index],
        colorscale="RdYlGn",
        zmid=0.0,
        text=txt,
        texttemplate="%{text}",
        textfont=dict(size=11),
        colorbar=dict(title="Sharpe", thickness=12),
        hovertemplate="%{y} / %{x}<br>Sharpe: %{z:+.2f}<extra></extra>",
    ))
    fig.update_layout(title=title, xaxis_title="Bottom-M Short Leg", yaxis_title="Top-N Long Leg", height=340)
    return apply_plotly_theme(fig)


def render_factor_basket_lab_results(
    prefix: str,
    asset_class: str,
    primary_signal: str | None = None,
    sweep_signal: str | None = None,
    diff_horizon: int | None = 21,
    rebal_freq: str | None = "W",
    *,
    data_access: Any = None,
) -> html.Div:
    """Execute full FactorBasketLab workflow and render 3 interactive dark-themed sub-views."""
    ac = asset_class if asset_class in ASSET_CLASS_OPTIONS else "FX"
    horizon = int(diff_horizon or 21)
    rebal = str(rebal_freq or "W").upper()

    kwargs: dict[str, Any] = {"lookback_days": 1260, "diff_horizon_days": horizon}
    if data_access is not None:
        kwargs["data_access"] = data_access

    try:
        panel = build_asset_factor_panel(ac, **kwargs)
    except Exception as exc:
        return html.Div(
            dbc.Alert(f"DataStatus.UNAVAILABLE: Failed to build {ac} factor panel ({exc}). No synthetic data substituted.", color="warning")
        )

    if panel is None or panel.data_status == DataStatus.UNAVAILABLE or panel.total_ret.empty or not panel.signals:
        warn_txt = "; ".join(panel.warnings) if (panel is not None and panel.warnings) else "Canonical DAO panel unavailable."
        return html.Div(
            dbc.Alert(f"DataStatus.UNAVAILABLE: {ac} Factor Basket Lab blocked — {warn_txt}", color="warning")
        )

    avail_sigs = list(panel.signals.keys())
    prim_sig = primary_signal if primary_signal in avail_sigs else (_DEFAULT_PRIMARY_BY_AC.get(ac) if _DEFAULT_PRIMARY_BY_AC.get(ac) in avail_sigs else avail_sigs[0])
    swp_sig = sweep_signal if sweep_signal in avail_sigs else (_DEFAULT_SWEEP_BY_AC.get(ac) if _DEFAULT_SWEEP_BY_AC.get(ac) in avail_sigs else avail_sigs[0])

    # 1. Sweep (n, m) top/bottom grid
    sweep_df = FactorBasketLab.sweep_top_bottom_grid(panel, swp_sig, rebal_freq=rebal, sizing="equal")
    best_n, best_m = 3, 3
    best_sweep_sharpe = 0.0
    if not sweep_df.empty and sweep_df["sharpe"].notna().any():
        best_row = sweep_df.loc[sweep_df["sharpe"].idxmax()]
        best_n = int(best_row["n"])
        best_m = int(best_row["m"])
        best_sweep_sharpe = _finite(best_row["sharpe"]) or 0.0

    # 2. Aggregation x Sizing matrix
    agg_res = FactorBasketLab.compare_aggregation_and_sizing(
        panel,
        avail_sigs,
        best_n=best_n,
        best_m=best_m,
        rebal_freq=rebal,
        sizing_methods=SIZING_METHODS,
    )
    summary_df = agg_res.get("summary_df", pd.DataFrame())
    sharpe_pivot = agg_res.get("sharpe_pivot", pd.DataFrame())
    strategies = agg_res.get("strategies", {}) or {}
    best_strat = agg_res.get("best_strategy")
    best_key = str(agg_res.get("best_key") or "")

    primary_strat = FactorBasketLab.run_ranked_basket(
        panel,
        prim_sig,
        top_n=best_n,
        bottom_n=best_m,
        rebal_freq=rebal,
        sizing="equal",
    )

    # Select up to 5 strategies for P&L cycle diagnostics (best first so per-asset/drawdown show best)
    diag_strats = []
    seen_names: set[str] = set()
    for st in [best_strat, primary_strat]:
        if st is not None and not st.daily_ret.empty and st.name not in seen_names:
            diag_strats.append(st)
            seen_names.add(st.name)
    if not summary_df.empty and "sharpe" in summary_df.columns:
        for _, r in summary_df.sort_values("sharpe", ascending=False).head(6).iterrows():
            k = f"{r['combination']} | {r['sizing']}"
            st = strategies.get(k)
            if st is not None and not st.daily_ret.empty and st.name not in seen_names:
                diag_strats.append(st)
                seen_names.add(st.name)
            if len(diag_strats) >= 5:
                break

    diag_kwargs = {"data_access": data_access} if data_access is not None else {}
    diag = FactorBasketLab.run_pnl_cycle_diagnostics(diag_strats, panel, **diag_kwargs)

    # --- Executive KPI Strip ---
    best_m_dict = best_strat.metrics if best_strat is not None else {}
    kpi_specs = [
        ("UNIVERSE & AS-OF", f"{len(panel.assets)} {ac} Assets", f"{len(panel.total_ret):,} days · As-Of {panel.as_of}", "text-info"),
        (f"BEST (n, m) SWEEP ({_SIGNAL_LABELS.get(swp_sig, swp_sig)})", f"L{best_n}/S{best_m} · Sh {best_sweep_sharpe:+.2f}", f"Rebal {rebal} · Horizon {horizon}D", "text-primary"),
        ("TOP COMBO × SIZING", best_key or "N/A", f"Sharpe {(_finite(best_m_dict.get('sharpe')) or 0.0):+.2f} · Calmar {(_finite(best_m_dict.get('calmar')) or 0.0):+.2f}", "text-success"),
        ("TOP CAGR / MAX DD", f"{(_finite(best_m_dict.get('cagr_pct')) or 0.0):+.1f}% / {(_finite(best_m_dict.get('max_dd_pct')) or 0.0):.1f}%", f"Turnover {(_finite(best_m_dict.get('turnover_pa')) or 0.0):.1f}x p.a.", "text-warning"),
        ("REGIME COVERAGE", f"{len(diag.get('active_regime_groups', []))} / 4 Regimes", ", ".join(diag.get("active_regime_groups", [])[:2]) or "N/A", "text-light"),
    ]
    kpi_row = dbc.Row(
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
            for t, v, s, c in kpi_specs
        ],
        className="g-2 mb-3",
    )

    # === SUB-VIEW 1: Signal Ranking & (n, m) Sweep Heatmaps ===
    sig_df = panel.signals[prim_sig]
    latest_row = sig_df.ffill().iloc[-1].dropna().sort_values(ascending=False)
    rank_fig = go.Figure()
    if not latest_row.empty:
        rank_vals = [round(float(v), 4) for v in latest_row.values]
        rank_fig.add_trace(go.Bar(
            x=[str(x) for x in latest_row.index],
            y=rank_vals,
            marker_color=["#00c853" if v >= 0 else "#ff1744" for v in rank_vals],
            text=[f"{v:+.2f}" for v in rank_vals],
            textposition="outside",
            name=_SIGNAL_LABELS.get(prim_sig, prim_sig),
        ))
        rank_fig.add_hline(y=0.0, line_color="#64748b", line_width=1)
        rank_fig.update_layout(
            title=f"Latest Cross-Sectional Signal Ranking — {_SIGNAL_LABELS.get(prim_sig, prim_sig)} ({ac})",
            yaxis_title="Signal Value",
            height=340,
        )
    else:
        rank_fig.add_annotation(text="Signal values unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        rank_fig.update_layout(title="Latest Cross-Sectional Signal Ranking", height=340)
    rank_fig = apply_plotly_theme(rank_fig)

    latest_snapshot_rows = []
    for a in panel.assets:
        row_d: dict[str, Any] = {"Asset": a}
        for s_k in avail_sigs:
            s_val = panel.signals[s_k][a].dropna() if a in panel.signals[s_k].columns else pd.Series(dtype=float)
            row_d[_SIGNAL_LABELS.get(s_k, s_k)] = round(float(s_val.iloc[-1]), 3) if not s_val.empty and _finite(s_val.iloc[-1]) is not None else None
        latest_snapshot_rows.append(row_d)
    latest_snap_df = pd.DataFrame(latest_snapshot_rows)

    sweep_full_fig = _build_sweep_heatmap(sweep_df, "sharpe", f"Full-Sample Sharpe Sweep (n × m) — {_SIGNAL_LABELS.get(swp_sig, swp_sig)}")
    sweep_oos_fig = _build_sweep_heatmap(sweep_df, "oos_sharpe", f"Out-of-Sample Sharpe Sweep (n × m) — {_SIGNAL_LABELS.get(swp_sig, swp_sig)}")

    subview_1 = html.Div([
        dcc.Graph(id=f"{prefix}-rank-bar", figure=rank_fig, className="mb-3"),
        dbc.Row([
            dbc.Col(dcc.Graph(id=f"{prefix}-sweep-full-hm", figure=sweep_full_fig), lg=6, xs=12, className="mb-3"),
            dbc.Col(dcc.Graph(id=f"{prefix}-sweep-oos-hm", figure=sweep_oos_fig), lg=6, xs=12, className="mb-3"),
        ], className="g-3"),
        html.H6(f"Latest Signal Snapshot ({ac} · As-Of {panel.as_of})", className="mt-2 mb-2"),
        _make_table(latest_snap_df, max_height="320px"),
    ], className="pt-3")

    # === SUB-VIEW 2: Aggregation x Sizing Matrix & Overlaid Equity Curves ===
    agg_hm_fig = go.Figure()
    if isinstance(sharpe_pivot, pd.DataFrame) and not sharpe_pivot.empty:
        z_piv = [[round(float(v), 2) if _finite(v) is not None else None for v in row] for row in sharpe_pivot.to_numpy(dtype=float)]
        t_piv = [[f"{v:+.2f}" if v is not None else "N/A" for v in row] for row in z_piv]
        agg_hm_fig.add_trace(go.Heatmap(
            z=z_piv,
            x=[str(c) for c in sharpe_pivot.columns],
            y=[str(r) for r in sharpe_pivot.index],
            colorscale="RdYlGn",
            zmid=0.0,
            text=t_piv,
            texttemplate="%{text}",
            textfont=dict(size=10),
            colorbar=dict(title="Sharpe", thickness=12),
            hovertemplate="%{y} | %{x}<br>Sharpe: %{z:+.2f}<extra></extra>",
        ))
        agg_hm_fig.update_layout(
            title=f"Combination × Sizing Sharpe Matrix (L{best_n}/S{best_m}, Rebal {rebal})",
            xaxis_title="Portfolio Sizing Method",
            yaxis_title="Signal / Blend",
            height=410,
            margin=dict(l=165, r=20, t=45, b=45),
        )
    else:
        agg_hm_fig.add_annotation(text="Aggregation matrix unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        agg_hm_fig.update_layout(title="Combination × Sizing Sharpe Matrix", height=360)
    agg_hm_fig = apply_plotly_theme(agg_hm_fig)

    eq_fig = go.Figure()
    dd_fig = go.Figure()
    palette = ["#00f5d4", "#4361ee", "#ffbe0b", "#f72585", "#00d4ff", "#a855f7"]
    for idx_s, st in enumerate(diag_strats):
        dates_s = [pd.Timestamp(t).strftime("%Y-%m-%d") for t in st.cum_ret.index]
        cum_pct = [round(float(v) * 100.0, 2) if _finite(v) is not None else None for v in st.cum_ret.values]
        dd_pct = [round(float(v) * 100.0, 2) if _finite(v) is not None else None for v in st.drawdown.values]
        clr = palette[idx_s % len(palette)]
        eq_fig.add_trace(go.Scatter(x=dates_s, y=cum_pct, mode="lines", name=st.name, line=dict(color=clr, width=2.2 if idx_s == 0 else 1.5)))
        dd_fig.add_trace(go.Scatter(x=dates_s, y=dd_pct, mode="lines", name=st.name, line=dict(color=clr, width=1.6)))
    eq_fig.add_hline(y=0.0, line_dash="dot", line_color="#64748b")
    eq_fig.update_layout(
        title=f"Overlaid Cumulative Equity Curves — Top {len(diag_strats)} Strategies (% Net of TC)",
        yaxis_title="Cumulative Return (%)",
        height=370,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    eq_fig = apply_plotly_theme(eq_fig)
    dd_fig.update_layout(
        title="Underwater Drawdown Comparison (%)",
        yaxis_title="Drawdown (%)",
        height=300,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    dd_fig = apply_plotly_theme(dd_fig)

    subview_2 = html.Div([
        dcc.Graph(id=f"{prefix}-agg-sizing-hm", figure=agg_hm_fig, className="mb-3"),
        dcc.Graph(id=f"{prefix}-equity-curves", figure=eq_fig, className="mb-3"),
        dcc.Graph(id=f"{prefix}-drawdown-curves", figure=dd_fig, className="mb-3"),
        html.H6("Full Combination × Sizing Performance Matrix", className="mt-2 mb-2"),
        _make_table(summary_df.sort_values("sharpe", ascending=False) if not summary_df.empty and "sharpe" in summary_df.columns else summary_df, max_height="340px"),
    ], className="pt-3")

    # === SUB-VIEW 3: P&L Cycle & Regime Diagnostics ===
    attr_df = diag.get("attribution_df", pd.DataFrame())
    per_asset_df = diag.get("per_asset_pnl_df", pd.DataFrame())
    dd_ep_df = diag.get("drawdown_episodes_df", pd.DataFrame())
    reg_df = diag.get("regime_cycle_df", pd.DataFrame())

    attr_fig = go.Figure()
    if not attr_df.empty:
        s_names = attr_df["strategy"].astype(str).tolist()
        attr_fig.add_trace(go.Bar(
            x=s_names,
            y=[round(float(v), 2) if _finite(v) is not None else 0.0 for v in attr_df["price_ret_pct"]],
            name="Price / Spot Return (%)",
            marker_color="#4361ee",
        ))
        attr_fig.add_trace(go.Bar(
            x=s_names,
            y=[round(float(v), 2) if _finite(v) is not None else 0.0 for v in attr_df["carry_ret_pct"]],
            name="Carry / Roll Return (%)",
            marker_color="#00f5d4",
        ))
        attr_fig.add_trace(go.Scatter(
            x=s_names,
            y=[round(float(v), 2) if _finite(v) is not None else 0.0 for v in attr_df["total_ret_pct"]],
            mode="markers",
            name="Net Total Return (%)",
            marker=dict(size=9, color="#ffbe0b", symbol="diamond"),
        ))
        attr_fig.update_layout(
            title="Price / Spot vs. Carry / Roll Cumulative Attribution (%)",
            barmode="relative",
            yaxis_title="Cumulative Return (%)",
            height=350,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
        )
    else:
        attr_fig.add_annotation(text="Attribution data unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        attr_fig.update_layout(title="Price vs. Carry Attribution", height=340)
    attr_fig = apply_plotly_theme(attr_fig)

    asset_fig = go.Figure()
    if not per_asset_df.empty:
        a_vals = [round(float(v), 2) if _finite(v) is not None else 0.0 for v in per_asset_df["pnl_pct"]]
        asset_fig.add_trace(go.Bar(
            x=per_asset_df["asset"].astype(str).tolist(),
            y=a_vals,
            marker_color=["#00c853" if v >= 0 else "#ff1744" for v in a_vals],
            text=[f"{v:+.1f}%" for v in a_vals],
            textposition="outside",
            name="Asset P&L (%)",
        ))
        asset_fig.add_hline(y=0.0, line_color="#64748b", line_width=1)
        asset_fig.update_layout(
            title=f"Per-Asset Cumulative P&L Contribution — {best_strat.name if best_strat else 'Primary'}",
            yaxis_title="Cumulative P&L (%)",
            height=350,
        )
    else:
        asset_fig.add_annotation(text="Per-asset P&L unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        asset_fig.update_layout(title="Per-Asset P&L Contribution", height=340)
    asset_fig = apply_plotly_theme(asset_fig)

    reg_fig = go.Figure()
    if not reg_df.empty:
        reg_work = reg_df.copy()
        reg_work["bucket_label"] = reg_work["regime_group"].astype(str) + ": " + reg_work["regime_bucket"].astype(str)
        reg_piv = reg_work.pivot_table(index="strategy", columns="bucket_label", values="sharpe", aggfunc="mean")
        if not reg_piv.empty:
            rz = [[round(float(v), 2) if _finite(v) is not None else None for v in row] for row in reg_piv.to_numpy(dtype=float)]
            rt = [[f"{v:+.2f}" if v is not None else "" for v in row] for row in rz]
            reg_fig.add_trace(go.Heatmap(
                z=rz,
                x=[str(c) for c in reg_piv.columns],
                y=[str(r) for r in reg_piv.index],
                colorscale="RdYlGn",
                zmid=0.0,
                text=rt,
                texttemplate="%{text}",
                textfont=dict(size=10),
                colorbar=dict(title="Sharpe", thickness=12),
                hovertemplate="%{y}<br>%{x}<br>Sharpe: %{z:+.2f}<extra></extra>",
            ))
            reg_fig.update_layout(
                title="Regime-Conditional P&L Cycle Heatmap (Annualized Sharpe Across VIX / DXY / Policy / Macro Regimes)",
                height=380,
                margin=dict(l=170, r=20, t=50, b=105),
            )
    if not reg_fig.data:
        reg_fig.add_annotation(text="Regime-conditional P&L cycle table unavailable.", xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        reg_fig.update_layout(title="Regime-Conditional P&L Cycle Heatmap", height=340)
    reg_fig = apply_plotly_theme(reg_fig)

    subview_3 = html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(id=f"{prefix}-attr-bar", figure=attr_fig), lg=6, xs=12, className="mb-3"),
            dbc.Col(dcc.Graph(id=f"{prefix}-asset-pnl-bar", figure=asset_fig), lg=6, xs=12, className="mb-3"),
        ], className="g-3"),
        dcc.Graph(id=f"{prefix}-regime-hm", figure=reg_fig, className="mb-3"),
        dbc.Row([
            dbc.Col([html.H6("Top Drawdown Episodes", className="mb-2"), _make_table(dd_ep_df, max_height="260px")], lg=5, xs=12, className="mb-3"),
            dbc.Col([html.H6("Regime-Conditional P&L Cycle Table", className="mb-2"), _make_table(reg_df, max_height="260px")], lg=7, xs=12, className="mb-3"),
        ], className="g-3"),
    ], className="pt-3")

    return html.Div([
        kpi_row,
        dbc.Tabs(
            [
                dbc.Tab(label="1. Signal Ranking & (n, m) Sweep", tab_id=f"{prefix}-sub-sweep", children=[subview_1]),
                dbc.Tab(label="2. Aggregation × Sizing & Equity", tab_id=f"{prefix}-sub-agg", children=[subview_2]),
                dbc.Tab(label="3. P&L Cycle & Regime Diagnostics", tab_id=f"{prefix}-sub-diag", children=[subview_3]),
            ],
            id=f"{prefix}-subtabs",
            active_tab=f"{prefix}-sub-sweep",
        ),
    ])


def register_factor_basket_lab_callbacks(dash_app: Any, prefix: str = "fbl") -> None:
    """Register signal-sync and auto-run lab callbacks for a prefixed lab instance."""
    key = (id(dash_app), prefix)
    if key in _REGISTERED_PREFIXES:
        return
    _REGISTERED_PREFIXES.add(key)

    @dash_app.callback(
        [
            Output(f"{prefix}-primary-signal", "options"),
            Output(f"{prefix}-primary-signal", "value"),
            Output(f"{prefix}-sweep-signal", "options"),
            Output(f"{prefix}-sweep-signal", "value"),
        ],
        Input(f"{prefix}-asset-class", "value"),
        prevent_initial_call=True,
    )
    def _sync_signal_options(asset_class: str):
        ac = asset_class if asset_class in ASSET_CLASS_OPTIONS else "FX"
        opts = _signal_options(ac)
        p_val = _DEFAULT_PRIMARY_BY_AC.get(ac, opts[0]["value"])
        s_val = _DEFAULT_SWEEP_BY_AC.get(ac, opts[min(1, len(opts) - 1)]["value"])
        return opts, p_val, opts, s_val

    @dash_app.callback(
        Output(f"{prefix}-output", "children"),
        [
            Input(f"{prefix}-run-btn", "n_clicks"),
            Input(f"{prefix}-asset-class", "value"),
            Input(f"{prefix}-primary-signal", "value"),
            Input(f"{prefix}-sweep-signal", "value"),
            Input(f"{prefix}-diff-horizon", "value"),
            Input(f"{prefix}-rebal-freq", "value"),
        ],
        prevent_initial_call=False,
    )
    def _run_lab(n_clicks, asset_class, primary_signal, sweep_signal, diff_horizon, rebal_freq):
        return render_factor_basket_lab_results(
            prefix,
            asset_class or "FX",
            primary_signal=primary_signal,
            sweep_signal=sweep_signal,
            diff_horizon=diff_horizon,
            rebal_freq=rebal_freq,
        )


__all__ = [
    "build_factor_basket_lab_layout",
    "register_factor_basket_lab_callbacks",
    "render_factor_basket_lab_results",
]

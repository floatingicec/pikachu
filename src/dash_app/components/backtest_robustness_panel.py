# -*- coding: utf-8 -*-
"""Modular Dash UI builders for Walk-Forward, Sensitivity & Bootstrap analysis."""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional, Tuple

from dash import dash_table, dcc, html
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.backtest.validation import build_perturbation_grid

STRATEGY_NUMERIC_PARAMS: Dict[str, List[Tuple[str, float, bool]]] = {
    "fx_opt_straddle": [("target_delta", 0.25, False), ("tenor", 7, True)],
    "sma_crossover": [("fast_period", 10, True), ("slow_period", 20, True)],
    "rsi_oscillator": [("rsi_period", 14, True), ("upper_bound", 70, True), ("lower_bound", 30, True)],
    "momentum": [("mom_period", 10, True), ("threshold", 0.005, False)],
    "mean_reversion": [("bb_period", 20, True), ("bb_std", 2.0, False)],
    "breakout": [("lookback", 20, True)],
    "krw_flow": [("rolling_window", 60, True), ("z_window", 21, True)],
    "vol_risk": [("rv_window", 20, True), ("z_threshold", 1.5, False)],
    "global_rates_pca": [("rolling_window", 120, True), ("z_window", 60, True), ("dv01_ratio", 4.2, False)],
    "cross_fx_vecm": [("window", 90, True), ("z_threshold", 2.0, False)],
    "seasonality_calendar": [("window_days", 30, True), ("start_doy", 259, True)],
}


def get_strategy_param_options(strategy: str) -> Tuple[List[Dict[str, str]], str, Optional[str]]:
    """Return dropdown options plus default (param_x, param_y) for active strategy."""
    specs = STRATEGY_NUMERIC_PARAMS.get(str(strategy or "sma_crossover"), [("fast_period", 10, True), ("slow_period", 20, True)])
    options = [{"label": name, "value": name} for name, _, _ in specs]
    param_x = specs[0][0]
    param_y = specs[1][0] if len(specs) > 1 else None
    return options, param_x, param_y


def get_param_spec(strategy: str, param_name: Optional[str]) -> Tuple[float, bool]:
    """Return (default_value, is_int) for a strategy numeric parameter."""
    specs = STRATEGY_NUMERIC_PARAMS.get(str(strategy or ""), [])
    for name, default_val, is_int in specs:
        if name == param_name:
            return float(default_val), bool(is_int)
    return 10.0, True


def extract_active_params(
    p_vals: Optional[List[Any]],
    p_ids: Optional[List[Dict[str, Any]]],
    ps_vals: Optional[List[Any]],
    ps_ids: Optional[List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Extract numeric and string parameter dictionaries from Dash pattern-matched controls."""
    params: Dict[str, Any] = {}
    if p_vals and p_ids:
        for val, id_dict in zip(p_vals, p_ids):
            if val is not None:
                v = float(val)
                params[id_dict["name"]] = int(v) if v.is_integer() else v
    if ps_vals and ps_ids:
        for val, id_dict in zip(ps_vals, ps_ids):
            if val is not None:
                params[id_dict["name"]] = val
    return params


def get_default_wf_grid(strategy: str, base_params: Optional[Dict[str, Any]] = None) -> Dict[str, List[Any]]:
    """Build compact default walk-forward optimization grid for active strategy."""
    specs = STRATEGY_NUMERIC_PARAMS.get(str(strategy or ""), [("fast_period", 10, True), ("slow_period", 20, True)])
    base = dict(base_params or {})
    grid: Dict[str, List[Any]] = {}
    for name, default_val, is_int in specs[:2]:
        raw = base.get(name, default_val)
        try:
            bval = float(raw)
        except (TypeError, ValueError):
            bval = float(default_val)
        pts = build_perturbation_grid(bval, is_int=is_int)
        grid[name] = [pts[0], pts[len(pts) // 2], pts[-1]] if len(pts) >= 3 else pts
    return grid


def parse_wf_grid_text(
    text: Optional[str], strategy: str, base_params: Optional[Dict[str, Any]] = None
) -> Dict[str, List[Any]]:
    """Parse JSON or key=v1,v2 semicolon grid text; falls back to auto perturbation grid."""
    raw = str(text or "").strip()
    if not raw:
        return get_default_wf_grid(strategy, base_params)
    if raw.startswith("{"):
        parsed = json.loads(raw)
        return {str(k): list(v) for k, v in parsed.items() if isinstance(v, list) and v}
    grid: Dict[str, List[Any]] = {}
    for part in raw.split(";"):
        if "=" not in part:
            continue
        k, vals_str = part.split("=", 1)
        k = k.strip()
        _, is_int = get_param_spec(strategy, k)
        vals = []
        for token in vals_str.split(","):
            tok = token.strip()
            if tok:
                fv = float(tok)
                vals.append(int(round(fv)) if is_int else fv)
        if k and vals:
            grid[k] = vals
    return grid or get_default_wf_grid(strategy, base_params)


def parse_axis_range(
    min_v: Optional[float],
    max_v: Optional[float],
    steps_v: Optional[int],
    base_val: float,
    is_int: bool,
) -> List[Any]:
    """Resolve parameter sweep values from optional min/max/steps controls or +-40% preset."""
    if min_v is None or max_v is None:
        return build_perturbation_grid(base_val, is_int=is_int)
    lo, hi = float(min_v), float(max_v)
    if lo > hi:
        lo, hi = hi, lo
    n_steps = max(2, min(15, int(steps_v or 5)))
    grid = np.linspace(lo, hi, n_steps)
    seen = set()
    out: List[Any] = []
    for v in grid:
        val: Any = int(round(v)) if is_int else round(float(v), 6)
        if is_int:
            val = max(1, int(val))
        if val not in seen:
            seen.add(val)
            out.append(val)
    return out


def compact_bootstrap_summary(boot_res: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Strip heavy distribution arrays before persisting bootstrap metrics in dcc.Store."""
    if not isinstance(boot_res, dict):
        return None
    return {k: v for k, v in boot_res.items() if k != "distributions"}


def render_unavailable_alert(title: str, reason: str) -> dbc.Alert:
    """Render an explicit DataStatus.UNAVAILABLE warning alert."""
    return dbc.Alert(
        [
            html.Strong(f"{title} — DataStatus.UNAVAILABLE: "),
            html.Span(str(reason or "Insufficient canonical market observations.")),
        ],
        color="warning",
        className="mb-3",
    )


def _kpi_col(label: str, value: str, color_cls: str = "text-light", md: int = 3) -> dbc.Col:
    return dbc.Col(
        dbc.Card(dbc.CardBody([html.Small(label, className="text-muted d-block"), html.H5(value, className=f"mb-0 {color_cls}")])),
        md=md,
    )


def _gate_color(status: str) -> str:
    s = str(status or "").upper()
    if s in {"PASS", "ROBUST_PLATEAU"}:
        return "success"
    if s in {"FAIL", "OVERFIT_SPIKE", "NEGATIVE_PEAK"}:
        return "danger"
    return "warning"


def _build_wf_card() -> dbc.Card:
    return dbc.Card([
        dbc.CardHeader(html.H5("🧭 Purged Walk-Forward Backtest (IS vs OOS)", className="mb-0 text-info")),
        dbc.CardBody([
            dbc.Row([
                dbc.Col([html.Label("Window Mode"), dcc.Dropdown(id="bt-wf-mode", options=[{"label": "Expanding", "value": "expanding"}, {"label": "Rolling Fixed", "value": "rolling"}, {"label": "Purged k-Fold", "value": "kfold"}], value="expanding", clearable=False, className="text-light")], md=2),
                dbc.Col([html.Label("Folds"), dbc.Input(id="bt-wf-splits", type="number", min=2, max=12, value=4, step=1)], md=2),
                dbc.Col([html.Label("Purge Gap (days)"), dbc.Input(id="bt-wf-purge", type="number", min=0, max=60, value=5, step=1)], md=2),
                dbc.Col([html.Label("Embargo (%)"), dbc.Input(id="bt-wf-embargo", type="number", min=0, max=20, value=1.0, step=0.5)], md=2),
                dbc.Col([html.Label("Param Grid (optional key=v1,v2;...)"), dbc.Input(id="bt-wf-grid", type="text", placeholder="Blank = auto +-40% grid")], md=2),
                dbc.Col([dbc.Button("▶ Run Walk-Forward", id="bt-wf-run-btn", color="info", className="mt-4 w-100"), dbc.Checklist(id="bt-wf-nested", options=[{"label": "Nested Inner CV", "value": "nested"}], value=[], inline=True, className="small mt-1")], md=2),
            ], className="g-2 mb-3"),
            dcc.Loading(html.Div(id="bt-wf-output", children=html.P("Configure controls on Single & Portfolio tab, then click Run Walk-Forward.", className="text-muted small mb-0"))),
        ]),
    ], className="mb-4 bg-dark border-info")


def _build_sensitivity_card(default_strategy: str) -> dbc.Card:
    opts, px, py = get_strategy_param_options(default_strategy)
    return dbc.Card([
        dbc.CardHeader(html.H5("🔥 Parameter Sensitivity Surface & Plateau Stability", className="mb-0 text-warning")),
        dbc.CardBody([
            dbc.Row([
                dbc.Col([html.Label("Param X"), dcc.Dropdown(id="bt-sens-param-x", options=opts, value=px, clearable=False, className="text-light")], md=2),
                dbc.Col([html.Label("X Min / Max / Steps"), dbc.InputGroup([dbc.Input(id="bt-sens-x-min", type="number", placeholder="Auto"), dbc.Input(id="bt-sens-x-max", type="number", placeholder="Auto"), dbc.Input(id="bt-sens-x-steps", type="number", value=5, min=2, max=15)], size="sm")], md=3),
                dbc.Col([html.Label("Param Y (optional)"), dcc.Dropdown(id="bt-sens-param-y", options=[{"label": "(None — 1D)", "value": ""}] + opts, value=py or "", clearable=True, className="text-light")], md=2),
                dbc.Col([html.Label("Y Min / Max / Steps"), dbc.InputGroup([dbc.Input(id="bt-sens-y-min", type="number", placeholder="Auto"), dbc.Input(id="bt-sens-y-max", type="number", placeholder="Auto"), dbc.Input(id="bt-sens-y-steps", type="number", value=5, min=2, max=15)], size="sm")], md=3),
                dbc.Col([html.Label("Heatmap Metric"), dcc.Dropdown(id="bt-sens-metric", options=[{"label": "Sharpe Ratio", "value": "sharpe_ratio"}, {"label": "Total Return", "value": "total_return"}, {"label": "Max Drawdown", "value": "max_drawdown"}], value="sharpe_ratio", clearable=False, className="text-light")], md=2),
            ], className="g-2 mb-2"),
            dbc.Row([
                dbc.Col(dbc.Button("▶ Run Sensitivity Sweep", id="bt-sens-run-btn", color="warning", size="sm"), md=3),
                dbc.Col(dbc.Checklist(id="bt-sens-oos", options=[{"label": "OOS Folds Plateau", "value": "oos"}], value=[], inline=True, className="small mt-1"), md=4),
            ], className="mb-3"),
            dcc.Loading(html.Div(id="bt-sens-output", children=html.P("Click Run Sensitivity Sweep to evaluate parameter plateau robustness, DSR & CSCV PBO.", className="text-muted small mb-0"))),
        ]),
    ], className="mb-4 bg-dark border-warning")


def _build_bootstrap_card() -> dbc.Card:
    return dbc.Card([
        dbc.CardHeader(html.H5("🎲 Statistical Block Bootstrap Confidence Intervals", className="mb-0 text-success")),
        dbc.CardBody([
            dbc.Row([
                dbc.Col([html.Label("Resampling Method"), dcc.Dropdown(id="bt-boot-method", options=[{"label": "Stationary Block (Politis-Romano 1994)", "value": "stationary"}, {"label": "Circular Block (Politis-Romano 1992)", "value": "circular_block"}, {"label": "IID Bootstrap", "value": "iid"}], value="stationary", clearable=False, className="text-light")], md=3),
                dbc.Col([html.Label("Bootstrap Scope"), dcc.Dropdown(id="bt-boot-scope", options=[{"label": "Return Block Bootstrap", "value": "returns"}, {"label": "Pre-Signal Input Series Block", "value": "input_series"}], value="returns", clearable=False, className="text-light")], md=3),
                dbc.Col([html.Label("Iterations"), dbc.Input(id="bt-boot-iters", type="number", min=20, max=5000, value=1000, step=50)], md=2),
                dbc.Col([html.Label("Block Length"), dbc.Input(id="bt-boot-block", type="number", min=1, max=120, placeholder="Auto")], md=2),
                dbc.Col(dbc.Button("▶ Run Bootstrap CI", id="bt-boot-run-btn", color="success", className="mt-4 w-100"), md=2),
            ], className="g-2 mb-3"),
            dcc.Loading(html.Div(id="bt-boot-output", children=html.P("Resamples realized strategy returns or pre-signal OHLCV history with zero synthetic noise.", className="text-muted small mb-0"))),
        ]),
    ], className="mb-4 bg-dark border-success")


def _build_randomized_wf_card() -> dbc.Card:
    return dbc.Card([
        dbc.CardHeader(html.H5("🎯 Pillar 3: Multiple Randomized Sub-Window Backtests", className="mb-0 text-primary")),
        dbc.CardBody([
            dbc.Row([
                dbc.Col([html.Label("Draws"), dbc.Input(id="bt-rand-wf-draws", type="number", min=5, max=200, value=40, step=5)], md=3),
                dbc.Col([html.Label("Min Window (days)"), dbc.Input(id="bt-rand-wf-min-win", type="number", min=30, max=252, value=126, step=10)], md=3),
                dbc.Col(dbc.Button("▶ Run Randomized WF", id="bt-rand-wf-run-btn", color="primary", className="mt-4 w-100"), md=3),
            ], className="g-2 mb-3"),
            dcc.Loading(html.Div(id="bt-rand-wf-output", children=html.P("Samples contiguous historical start dates and window lengths to verify edge persistence.", className="text-muted small mb-0"))),
        ]),
    ], className="mb-4 bg-dark border-primary")


def _build_stress_card() -> dbc.Card:
    return dbc.Card([
        dbc.CardHeader(html.H5("🔥 Pillar 4: Historical Crisis Replay, Causal HMM Regimes & Cost Stress", className="mb-0 text-danger")),
        dbc.CardBody([
            dbc.Row([
                dbc.Col([html.Label("Cost Multipliers (comma-sep)"), dbc.Input(id="bt-stress-multipliers", type="text", value="1,2,3,5")], md=5),
                dbc.Col(dbc.Button("▶ Run Crisis & Cost Stress", id="bt-stress-run-btn", color="danger", className="mt-4 w-100"), md=3),
            ], className="g-2 mb-3"),
            dcc.Loading(html.Div(id="bt-stress-output", children=html.P("Evaluates 5 named crisis windows, causal 3-state HMM vol regimes, and 1x–5x cost drag.", className="text-muted small mb-0"))),
        ]),
    ], className="mb-4 bg-dark border-danger")


def render_robustness_panel(default_strategy: str = "momentum") -> html.Div:
    """Render the Walk-Forward, Sensitivity, Bootstrap, Randomized WF & Stress tab layout."""
    return html.Div([
        dcc.Store(id="bt-robustness-store", storage_type="session"),
        html.H4("🛡️ Strategy Robustness, Sensitivity & Block Bootstrapping", className="mt-2"),
        html.P("Institutional walk-forward out-of-sample checks, parameter plateau diagnostics, block-bootstrap bounds, randomized window stability, and crisis/cost stress.", className="text-muted small mb-3"),
        _build_wf_card(),
        _build_sensitivity_card(default_strategy),
        _build_bootstrap_card(),
        _build_randomized_wf_card(),
        _build_stress_card(),
    ])


def render_walk_forward_view(wf_res: Dict[str, Any]) -> html.Div:
    """Render walk-forward OOS equity chart, degradation badges, and fold table."""
    if not wf_res or wf_res.get("data_status") != "VALID":
        return render_unavailable_alert("Walk-Forward Backtest", (wf_res or {}).get("warning", "No walk-forward result."))
    dsr = wf_res.get("dsr") or {}
    stab = wf_res.get("parameter_stability") or {}
    gate = str(dsr.get("gate_status", "CAUTION")).upper()

    fig = go.Figure()
    is_eq = wf_res.get("is_equity_curve")
    oos_eq = wf_res.get("oos_equity_curve")
    if isinstance(is_eq, pd.Series) and not is_eq.empty:
        fig.add_trace(go.Scatter(x=is_eq.index, y=(is_eq / is_eq.iloc[0] - 1.0) * 100.0, name="In-Sample Best (%)", line=dict(color="#64748b", dash="dot")))
    if isinstance(oos_eq, pd.Series) and not oos_eq.empty:
        fig.add_trace(go.Scatter(x=oos_eq.index, y=(oos_eq / oos_eq.iloc[0] - 1.0) * 100.0, name="Stitched OOS (%)", line=dict(color="#00d2ff", width=2.5)))
    fig.update_layout(title="Purged Walk-Forward: Stitched Out-of-Sample vs In-Sample (%)", template="plotly_dark", height=340, margin=dict(l=40, r=20, t=45, b=30))

    fold_rows = [{
        "Fold": int(w["window"]),
        "Train": f"{str(w['train_start'])[:10]} -> {str(w['train_end'])[:10]}",
        "Test": f"{str(w['test_start'])[:10]} -> {str(w['test_end'])[:10]}",
        "Optimal Params": ", ".join(f"{k}={v}" for k, v in (w.get("best_params") or {}).items()) or "default",
        "IS Sharpe": f"{float(w.get('train_sharpe', 0.0)):.2f}",
        "OOS Sharpe": f"{float(w.get('test_sharpe', 0.0)):.2f}",
        "OOS Return": f"{float(w.get('test_return', 0.0)):+.2%}",
        "OOS Max DD": f"{float(w.get('test_max_dd', 0.0)):.2%}",
    } for w in wf_res.get("windows", [])]

    table = dash_table.DataTable(
        data=fold_rows,
        columns=[{"name": c, "id": c} for c in fold_rows[0]] if fold_rows else [],
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center", "padding": "6px", "fontSize": "12px"},
        page_size=12,
    )
    kpis = dbc.Row([
        _kpi_col("Avg IS / OOS Sharpe", f"{wf_res.get('avg_train_sharpe', 0.0):.2f} / {wf_res.get('avg_test_sharpe', 0.0):.2f}", "text-info"),
        _kpi_col("IS->OOS Retention", f"{wf_res.get('is_oos_sharpe_ratio', 0.0):.2f}x", "text-light"),
        _kpi_col("Param Stability", f"{stab.get('stability_ratio', 1.0):.0%} ({stab.get('n_changes', 0)} chg)", "text-warning"),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("OOS Deflated Sharpe", className="text-muted d-block"), html.H5([f"{dsr.get('dsr', 0.0):.1%} ", dbc.Badge(gate, color=_gate_color(gate))], className="mb-0")])), md=3),
    ], className="g-2 mb-3")
    return html.Div([kpis, dcc.Graph(figure=fig), table])


def _sensitivity_heatmap_figure(mat: pd.DataFrame, px: str, py: Optional[str], metric: str) -> go.Figure:
    z_vals = mat.to_numpy(dtype=float)
    fmt = ".2%" if metric in {"total_return", "max_drawdown"} else ".2f"
    text_grid = [[(f"{v:{fmt}}" if np.isfinite(v) else "") for v in row] for row in z_vals]
    fig = go.Figure(data=go.Heatmap(
        z=z_vals,
        x=[str(c) for c in mat.columns],
        y=[str(r) for r in mat.index],
        colorscale="RdYlGn",
        text=text_grid,
        texttemplate="%{text}",
    ))
    fig.update_layout(
        title=f"Parameter Sensitivity Surface ({metric.replace('_', ' ').title()})",
        xaxis_title=px,
        yaxis_title=py or "Baseline",
        template="plotly_dark",
        height=360,
        margin=dict(l=60, r=20, t=45, b=40),
    )
    return fig


def render_sensitivity_view(sens_res: Dict[str, Any], metric: str = "sharpe_ratio") -> html.Div:
    """Render 2D sensitivity heatmap, plateau score badge, DSR & PBO gate, and top table."""
    if not sens_res or sens_res.get("data_status") != "VALID":
        return render_unavailable_alert("Parameter Sensitivity", (sens_res or {}).get("warning", "No sweep result."))
    mat_key = {"total_return": "return_matrix", "max_drawdown": "max_dd_matrix"}.get(metric, "sharpe_matrix")
    mat = sens_res.get(mat_key) if sens_res.get(mat_key) is not None else sens_res["sharpe_matrix"]
    plat = sens_res.get("plateau") or {}
    dsr = sens_res.get("dsr") or {}
    pbo = sens_res.get("pbo") or {}
    p_status = str(plat.get("plateau_status", "UNAVAILABLE"))

    kpis = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("Plateau Stability Score", className="text-muted d-block"), html.H5([f"{plat.get('plateau_score', 0.0):.0%} ", dbc.Badge(p_status, color=_gate_color(p_status))], className="mb-0")])), md=3),
        _kpi_col("Peak Grid Sharpe", f"{plat.get('peak_sharpe', 0.0):.2f} ({sens_res.get('n_trials', 0)} trials)", "text-info"),
        _kpi_col("Deflated Sharpe (DSR)", f"{dsr.get('dsr', 0.0):.1%} ({dsr.get('gate_status', 'CAUTION')})", "text-light"),
        _kpi_col("CSCV PBO Overfit Prob", f"{pbo.get('pbo', 0.0):.1%} ({pbo.get('gate_status', 'CAUTION')})", "text-warning"),
    ], className="g-2 mb-3")

    fig = _sensitivity_heatmap_figure(mat, sens_res["param_x"], sens_res.get("param_y"), metric)
    top_df = sens_res["summary_df"].head(10).copy()
    for col in ("total_return", "annualized_return", "volatility", "max_drawdown"):
        if col in top_df:
            top_df[col] = top_df[col].map(lambda v: f"{float(v):+.2%}")
    if "sharpe_ratio" in top_df:
        top_df["sharpe_ratio"] = top_df["sharpe_ratio"].map(lambda v: f"{float(v):.2f}")
    table = dash_table.DataTable(
        data=top_df.to_dict("records"),
        columns=[{"name": c, "id": c} for c in top_df.columns if c != "trial"],
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center", "padding": "5px", "fontSize": "12px"},
        page_size=10,
    )
    return html.Div([kpis, dcc.Graph(figure=fig), table])


def _bootstrap_hist_figure(vals: List[float], title: str, xaxis_title: str, stats: Dict[str, float], color: str, is_pct: bool = False) -> go.Figure:
    arr = np.asarray(vals, dtype=float)
    plot_vals = arr * 100.0 if is_pct else arr
    scale = 100.0 if is_pct else 1.0
    fig = go.Figure(data=[go.Histogram(x=plot_vals, nbinsx=35, marker_color=color, opacity=0.8)])
    for key, line_c, dash in [("p05", "#ff5252", "dash"), ("median", "#ffffff", "solid"), ("p95", "#00e676", "dash")]:
        x_v = float(stats.get(key, 0.0)) * scale
        if math.isfinite(x_v):
            fig.add_vline(x=x_v, line_color=line_c, line_dash=dash, line_width=2)
    fig.update_layout(title=title, xaxis_title=xaxis_title, yaxis_title="Count", template="plotly_dark", height=320, margin=dict(l=40, r=20, t=45, b=35))
    return fig


def render_bootstrap_view(boot_res: Dict[str, Any]) -> html.Div:
    """Render block-bootstrap confidence intervals and Sharpe/MaxDD histograms."""
    if not boot_res or boot_res.get("data_status") != "VALID":
        return render_unavailable_alert("Block Bootstrap", (boot_res or {}).get("warning", "Unavailable."))
    sh, so = boot_res["sharpe"], boot_res["sortino"]
    ann, mdd = boot_res["annualized_return"], boot_res["max_drawdown"]
    kpis = dbc.Row([
        _kpi_col("95% Sharpe CI", f"[{sh['ci_low']:.2f}, {sh['ci_high']:.2f}] (Med {sh['median']:.2f})", "text-info"),
        _kpi_col("95% Sortino CI", f"[{so['ci_low']:.2f}, {so['ci_high']:.2f}]", "text-light"),
        _kpi_col("95% Ann. Ret / MaxDD CI", f"[{ann['ci_low']:.1%}, {ann['ci_high']:.1%}] | [{mdd['ci_low']:.1%}, {mdd['ci_high']:.1%}]", "text-success"),
        _kpi_col("P(Sharpe<=0) / P(Loss)", f"{boot_res['p_value']:.1%} / {boot_res['prob_loss']:.1%} (b={boot_res['block_size']}d)", "text-warning"),
    ], className="g-2 mb-3")

    dists = boot_res.get("distributions") or {}
    fig_sh = _bootstrap_hist_figure(dists.get("sharpe", []), "Bootstrap Annualized Sharpe Distribution", "Sharpe Ratio", sh, "#00d2ff", is_pct=False)
    fig_dd = _bootstrap_hist_figure(dists.get("max_drawdown", []), "Bootstrap Max Drawdown Distribution (%)", "Max Drawdown (%)", mdd, "#ff6b6b", is_pct=True)
    return html.Div([
        kpis,
        dbc.Row([dbc.Col(dcc.Graph(figure=fig_sh), md=6), dbc.Col(dcc.Graph(figure=fig_dd), md=6)]),
    ])


def _dark_datatable(rows: List[Dict[str, Any]], page_size: int = 10) -> dash_table.DataTable:
    return dash_table.DataTable(
        data=rows,
        columns=[{"name": c, "id": c} for c in rows[0]] if rows else [],
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "center", "padding": "5px", "fontSize": "12px"},
        page_size=page_size,
    )


def render_randomized_wf_view(rand_res: Dict[str, Any]) -> html.Div:
    """Render Pillar 3 randomized multi-window/asset Sharpe distribution and draw summary."""
    if not rand_res or rand_res.get("data_status") != "VALID":
        return render_unavailable_alert("Randomized Walk-Forward", (rand_res or {}).get("warning", "Unavailable."))
    sh = rand_res.get("sharpe") or {}
    dd = rand_res.get("max_drawdown") or {}
    pct_pos = float(rand_res.get("pct_positive_sharpe", 0.0))
    draws = list(rand_res.get("draws") or [])
    kpis = dbc.Row([
        _kpi_col("Median / Mean Sharpe", f"{float(sh.get('median', 0.0)):.2f} / {float(sh.get('mean', 0.0)):.2f}", "text-info"),
        _kpi_col("Positive Sharpe %", f"{pct_pos:.1%} ({rand_res.get('n_valid_draws', 0)} draws)", "text-success" if pct_pos >= 0.7 else "text-warning"),
        _kpi_col("Sharpe [P05, P95] / IQR", f"[{float(sh.get('p05', 0.0)):.2f}, {float(sh.get('p95', 0.0)):.2f}] ({float(sh.get('iqr', 0.0)):.2f})", "text-light"),
        _kpi_col("Worst Draw Max DD", f"{float(dd.get('worst', 0.0)):.2%}", "text-danger"),
    ], className="g-2 mb-3")
    sh_vals = [float(d["sharpe"]) for d in draws if math.isfinite(float(d.get("sharpe", float("nan"))))]
    fig = go.Figure(data=[go.Histogram(x=sh_vals, nbinsx=20, marker_color="#38bdf8", opacity=0.85)])
    fig.add_vline(x=0.0, line_color="#ff5252", line_dash="dash", line_width=2)
    fig.update_layout(title="Randomized Sub-Window Sharpe Distribution", xaxis_title="Sharpe Ratio", yaxis_title="Draws", template="plotly_dark", height=300, margin=dict(l=40, r=20, t=45, b=35))
    tbl_rows = [{
        "Start": str(d.get("start_date", "")), "End": str(d.get("end_date", "")),
        "Assets": ",".join(d.get("symbols", [])), "Sharpe": f"{float(d.get('sharpe', 0.0)):.2f}",
        "Ann. Ret": f"{float(d.get('annualized_return', 0.0)):+.2%}", "Max DD": f"{float(d.get('max_drawdown', 0.0)):.2%}",
    } for d in draws[:15]]
    return html.Div([kpis, dcc.Graph(figure=fig), _dark_datatable(tbl_rows, page_size=10)])


def _build_stress_tables(crisis_res: Dict[str, Any], cost_res: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    c_rows = []
    for name, info in (crisis_res.get("crisis_windows") or {}).items():
        ok = info.get("data_status") == "VALID"
        c_rows.append({
            "Crisis Window": name, "Period": f"{info.get('start', '')}..{info.get('end', '')}",
            "Status": info.get("data_status", "UNAVAILABLE"), "Obs": int(info.get("n_obs", 0)),
            "Sharpe": f"{float(info['sharpe']):.2f}" if ok else "N/A",
            "Total Ret": f"{float(info['total_return']):+.2%}" if ok else "N/A",
            "Max DD": f"{float(info['max_drawdown']):.2%}" if ok else "N/A",
        })
    h_rows = []
    for reg, info in (crisis_res.get("hmm_regimes") or {}).items():
        ok = info.get("data_status") == "VALID"
        h_rows.append({
            "Causal HMM Regime": reg, "Obs": int(info.get("n_obs", 0)),
            "Sharpe": f"{float(info['sharpe']):.2f}" if ok else "N/A",
            "Total Ret": f"{float(info['total_return']):+.2%}" if ok else "N/A",
            "Hit Rate": f"{float(info['hit_rate']):.1%}" if ok else "N/A",
        })
    t_rows = [{
        "Multiplier": f"{float(r['multiplier']):.1f}x", "Comm (bps)": f"{float(r.get('commission_bps', 0.0)):.2f}",
        "Slip (bps)": f"{float(r.get('slippage_bps', 0.0)):.2f}", "Sharpe": f"{float(r['sharpe']):.2f}",
        "Total Ret": f"{float(r['total_return']):+.2%}", "Max DD": f"{float(r['max_drawdown']):.2%}",
        "DSR": f"{float(r.get('dsr', 0.0)):.1%}",
    } for r in (cost_res.get("rows") or [])]
    return c_rows, h_rows, t_rows


def render_stress_and_crisis_view(crisis_res: Dict[str, Any], cost_res: Dict[str, Any]) -> html.Div:
    """Render Pillar 4 crisis replay, causal HMM regime table, and 1x-5x cost stress chart."""
    c_rows, h_rows, t_rows = _build_stress_tables(crisis_res or {}, cost_res or {})
    cost_ok = (cost_res or {}).get("data_status") == "VALID" and bool((cost_res or {}).get("rows"))
    surv = bool((cost_res or {}).get("survives_2x", False))
    be = (cost_res or {}).get("breakeven_cost_multiplier")
    surv_lbl, surv_cls = (("PASS", "text-success") if surv else ("FAIL", "text-danger")) if cost_ok else ("N/A", "text-secondary")
    be_txt = f"{float(be):.2f}x" if (cost_ok and be is not None) else "N/A"
    kpis = dbc.Row([
        _kpi_col("2x Cost Survival", surv_lbl, surv_cls, md=4),
        _kpi_col("Breakeven Cost Mult.", be_txt, "text-warning", md=4),
        _kpi_col("Crisis Windows Tested", f"{len(c_rows)}", "text-info", md=4),
    ], className="g-2 mb-3")
    raw_cost = (cost_res or {}).get("rows") or []
    fig = go.Figure(data=[go.Bar(
        x=[f"{float(r['multiplier']):.1f}x" for r in raw_cost],
        y=[float(r["sharpe"]) if math.isfinite(float(r["sharpe"])) else 0.0 for r in raw_cost],
        marker_color=["#00e676" if float(r["sharpe"]) > 0 else "#ff5252" for r in raw_cost],
    )])
    fig.add_hline(y=0.0, line_color="#94a3b8", line_dash="dash")
    fig.update_layout(title="Sharpe Ratio Under Transaction Cost Multipliers", xaxis_title="Friction Multiplier", yaxis_title="Sharpe", template="plotly_dark", height=290, margin=dict(l=40, r=20, t=45, b=35))
    return html.Div([
        kpis, dcc.Graph(figure=fig),
        html.H6("Named Historical Crisis Replay", className="mt-3 text-warning"),
        _dark_datatable(c_rows, page_size=8),
        dbc.Row([
            dbc.Col([html.H6("Causal 3-State HMM Vol Regimes", className="mt-3 text-info"), _dark_datatable(h_rows, page_size=6)], md=6),
            dbc.Col([html.H6("Transaction Cost Multiplier Sweep", className="mt-3 text-danger"), _dark_datatable(t_rows, page_size=8)], md=6),
        ]),
    ])


def render_promotion_decision_banner(decision: Optional[Dict[str, Any]]) -> html.Div:
    """Render unified APPROVED vs PROMOTION BLOCKED banner with failed gate badges."""
    if not isinstance(decision, dict):
        return html.Div()
    approved = bool(decision.get("approved", False))
    failed = list(decision.get("failed_gates") or [])
    badges = [dbc.Badge(g, color="danger", className="ms-2") for g in failed]
    label = "APPROVED FOR PROMOTION" if approved else "PROMOTION BLOCKED"
    return dbc.Alert(
        [html.Strong(label), *badges],
        color="success" if approved else "danger",
        className="py-2 px-3 mb-3",
    )

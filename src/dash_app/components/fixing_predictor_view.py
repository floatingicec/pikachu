"""
Modular Layout, Plotly Figure Builders, and Async Background Worker Callbacks
for APAC Rates Fixing Predictor (`/rates` sub-tab `tab-fixing-predictor` & standalone).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import logging
import math
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, dcc, html, no_update
from plotly.subplots import make_subplots

from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.rates.fixing_predictor.artifact_store import (
    _to_json_safe,
    export_fixing_html_tearsheet,
)
from src.pricing.rates.fixing_predictor.backtester import BacktestConfig
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.optimizer import (
    build_fast_sensitivity_kwargs,
    run_nested_walk_forward_optimization,
    run_parameter_sensitivity_2d,
    select_forecast_sensitivity_axes,
)
from src.pricing.rates.fixing_predictor.predictor import RealTimeFixingPredictor
from src.pricing.rates.fixing_predictor.robustness import (
    evaluate_promotion_gates,
    run_friction_stress_sweep,
    run_multiple_randomized_backtests,
    run_paired_loss_bootstrap,
    run_pnl_bootstrap,
    run_regime_and_scenario_stress,
)
from src.pricing.rates.fixing_predictor.types import BENCHMARK_SPECS, BenchmarkId

logger = logging.getLogger(__name__)
_PROXY_BANNER = "DEGRADED / RESEARCH ONLY — PROMOTION BLOCKED"

_REGISTERED_APP_IDS: set[int] = set()
_JOB_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fp-opt")
_LOCAL_JOB_CACHE: Dict[str, Dict[str, Any]] = {}


def _get_job_cache() -> Any:
    """Resolve Diskcache backend if available, else process-local dict."""
    try:
        from src.dash_app.background_manager import background_cache
        return background_cache
    except Exception:
        return _LOCAL_JOB_CACHE


def _put_job_state(job_id: str, payload: Dict[str, Any]) -> None:
    """Persist background optimization job state into cache."""
    cache = _get_job_cache()
    key = f"fp_opt_job:{job_id}"
    try:
        if hasattr(cache, "set"):
            cache.set(key, payload, expire=1800)
        else:
            cache[key] = payload
    except Exception as exc:
        logger.warning("Job cache write fallback (%s): %s", key, exc)
        _LOCAL_JOB_CACHE[key] = payload


def _get_job_state(job_id: str) -> Optional[Dict[str, Any]]:
    """Read background optimization job state from cache."""
    cache = _get_job_cache()
    key = f"fp_opt_job:{job_id}"
    try:
        val = cache.get(key) if hasattr(cache, "get") else cache.get(key)
        return val if val is not None else _LOCAL_JOB_CACHE.get(key)
    except Exception:
        return _LOCAL_JOB_CACHE.get(key)


def _dark_layout(fig: go.Figure, title: str, y_title: str = "", height: int = 340) -> go.Figure:
    """Apply consistent dark-theme styling matching rates_tab.py."""
    fig.update_layout(
        title=title,
        template="plotly_dark",
        height=height,
        yaxis_title=y_title,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=45, r=30, t=48, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0.0),
    )
    return fig


def build_unavailable_alert(status: str, warnings: Optional[List[str]] = None) -> dbc.Alert:
    """Render governance DataStatus alert banner for UNAVAILABLE or DEGRADED states."""
    st = str(status or "UNAVAILABLE").upper()
    warn_txt = "; ".join(str(w) for w in (warnings or []) if w) or "Canonical/cached history unavailable."
    color = "danger" if "UNAVAILABLE" in st else ("warning" if "DEGRADED" in st else "info")
    return dbc.Alert(f"DataStatus.{st}: {warn_txt}", color=color, className="py-2 mb-2")


def build_data_status_badge(status: str, source: str = "", extra: str = "") -> dbc.Badge:
    """Render compact DataStatus pill badge."""
    st = str(status or "UNAVAILABLE").upper()
    color = "success" if st == "VALID" else ("warning" if st == "DEGRADED" else "danger")
    parts = [f"Status: {st}"]
    if source:
        parts.append(source)
    if extra:
        parts.append(extra)
    return dbc.Badge(" | ".join(parts), color=color, className="me-2 p-2")


def build_proxy_warning_badge(is_active: bool) -> Any:
    """Render bright research-only warning banner whenever curve proxy mode is active."""
    if not is_active:
        return html.Div()
    return dbc.Alert(_PROXY_BANNER, color="warning", className="py-1 px-2 mb-2 fw-bold")


def build_intraday_status_pill(live_payload: Optional[Dict[str, Any]]) -> dbc.Badge:
    """Render live Bloomberg bdp pass-through pill (LIVE BDP vs PRE-FIX BASELINE)."""
    notes = (
        live_payload.get("microstructure_notes")
        if isinstance(live_payload, dict) and isinstance(live_payload.get("microstructure_notes"), dict)
        else (live_payload if isinstance(live_payload, dict) else {})
    )
    if bool(notes.get("intraday_live")):
        bps = float(notes.get("intraday_applied_bps", 0.0) or 0.0)
        capped = bool(notes.get("intraday_was_capped", False))
        suffix = " CAP" if capped else ""
        return dbc.Badge(
            f"LIVE BDP ({bps:+.1f} bps{suffix})",
            color="warning" if capped else "success",
            className="me-2 p-2",
        )
    return dbc.Badge("PRE-FIX BASELINE (BBG OFFLINE)", color="secondary", className="me-2 p-2")


def build_fwd30_window_strip(notes_or_payload: Optional[Dict[str, Any]]) -> html.Div:
    """Render compact HIBOR_1M [T, T+30d] turn & FOMC roll window strip."""
    notes = (
        notes_or_payload.get("microstructure_notes")
        if isinstance(notes_or_payload, dict) and isinstance(notes_or_payload.get("microstructure_notes"), dict)
        else (notes_or_payload if isinstance(notes_or_payload, dict) else {})
    )
    keys = ("fwd30_turn_count", "fwd30_turn_prior_bps_sum", "fwd30_turn_roll_delta_bps", "fwd30_fomc_count")
    if not any(k in notes for k in keys):
        return html.Div(
            dbc.Alert(
                "30d Forward Window [T, T+30d]: Click 'Refresh Live Forecast' for turn & FOMC roll metrics.",
                color="dark",
                className="py-1 px-2 mb-2 small text-muted",
            )
        )
    t_cnt = float(notes.get("fwd30_turn_count", 0.0) or 0.0)
    p_sum = float(notes.get("fwd30_turn_prior_bps_sum", 0.0) or 0.0)
    r_del = float(notes.get("fwd30_turn_roll_delta_bps", 0.0) or 0.0)
    f_cnt = float(notes.get("fwd30_fomc_count", 0.0) or 0.0)
    badges = [
        dbc.Badge(f"Turns [T,T+30d]: {t_cnt:.0f}", color="info", className="me-2 p-2"),
        dbc.Badge(f"Stripped Turn Sum: {p_sum:+.1f} bps", color="primary", className="me-2 p-2"),
        dbc.Badge(f"1d Roll Delta: {r_del:+.1f} bps", color="warning" if abs(r_del) > 0.05 else "secondary", className="me-2 p-2"),
        dbc.Badge(f"FOMC [T,T+30d]: {f_cnt:.0f}", color="dark", className="border border-secondary p-2"),
    ]
    return html.Div(badges, className="d-flex flex-wrap align-items-center mb-2")


def _fmt_opt_p(val: Any) -> str:
    """Format optional p-value or FDR q-value cleanly with N/A fallback."""
    if val is None:
        return "N/A"
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return "N/A"
    return f"{fv:.4f}" if math.isfinite(fv) else "N/A"


def _safe_rate(val: Any, default: float = 0.0) -> float:
    """Coerce survival rate or threshold to finite float with default fallback."""
    if val is None or isinstance(val, bool):
        return default
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return default
    return fv if math.isfinite(fv) else default


def _normalize_lead_lag_rows(lead_lag_stability: Optional[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], float]:
    """Normalize LeadLag leaders payload supporting both dict (column->info) and list[dict]."""
    if not isinstance(lead_lag_stability, dict):
        return [], 0.60
    thr = _safe_rate(lead_lag_stability.get("survival_threshold"), 0.60)
    raw = lead_lag_stability.get("leaders")
    if isinstance(raw, dict):
        rows = [{**({"column": k} if "column" not in v else {}), **v} for k, v in raw.items() if isinstance(v, dict)]
    elif isinstance(raw, list):
        rows = [v for v in raw if isinstance(v, dict)]
    else:
        rows = []
    rows.sort(key=lambda r: (not bool(r.get("survives_threshold")), -_safe_rate(r.get("survival_rate"), 0.0), str(r.get("column", ""))))
    return rows, thr


def build_lead_lag_table(lead_lag_stability: Optional[Dict[str, Any]]) -> html.Div:
    """Render fold-local LeadLagEngine surviving leaders table with >=60% badges."""
    rows_data, thr = _normalize_lead_lag_rows(lead_lag_stability)
    if not rows_data:
        return html.Div(dbc.Alert("LeadLag fold screen inactive or no cross-market leaders evaluated.", color="secondary", className="py-2 mb-0"))
    header = html.Thead(html.Tr([html.Th("Leader"), html.Th("Fold Survival"), html.Th("Median Granger p"), html.Th("Median FDR q"), html.Th("Threshold")]))
    body = []
    for r in rows_data:
        surv = bool(r.get("survives_threshold"))
        rate = _safe_rate(r.get("survival_rate"), 0.0)
        badge = dbc.Badge(f">= {thr:.0%}" if surv else f"< {thr:.0%}", color="success" if surv else "secondary")
        body.append(html.Tr([
            html.Td(str(r.get("column", ""))),
            html.Td(f"{rate:.0%}"),
            html.Td(_fmt_opt_p(r.get("median_granger_p"))),
            html.Td(_fmt_opt_p(r.get("median_fdr_q"))),
            html.Td(badge),
        ]))
    return html.Div(dbc.Table([header, html.Tbody(body)], bordered=True, color="dark", hover=True, size="sm"))


def build_live_kpi_cards(live_payload: Optional[Dict[str, Any]]) -> html.Div:
    """Render KPI cards for live forecast and ACI 80%/90%/99% predictive intervals."""
    if not live_payload or str(live_payload.get("data_status", "")).endswith("UNAVAILABLE"):
        return html.Div(
            dbc.Alert("Click 'Refresh Live Forecast' to load latest point-in-time prediction.", color="secondary")
        )
    ci80 = (
        f"[{live_payload['ci_80_lower']:.4f}%, {live_payload['ci_80_upper']:.4f}%]"
        if live_payload.get("ci_80_lower") is not None else "N/A"
    )
    cards = [
        ("Point Forecast", f"{float(live_payload['predicted_fixing']):.4f}%", "text-info"),
        ("ACI 80% Band", ci80, "text-light"),
        ("ACI 90% Band", f"[{live_payload['ci_90_lower']:.4f}%, {live_payload['ci_90_upper']:.4f}%]", "text-light"),
        ("ACI 99% / 1σ", f"[{live_payload['ci_99_lower']:.4f}%, {live_payload['ci_99_upper']:.4f}%] ({live_payload['uncertainty_std']*100:.1f}bp)", "text-warning"),
    ]
    return dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small(t, className="text-muted"), html.H5(v, className=cls)]), color="dark", outline=True), md=3)
        for t, v, cls in cards
    ], className="g-2 mb-2")


def build_waterfall_figure(live_payload: Optional[Dict[str, Any]]) -> go.Figure:
    """Build exact additive microstructure waterfall (Prior -> Stage1 -> Stage2 -> VWAP/FX -> Forecast)."""
    fig = go.Figure()
    if not live_payload or str(live_payload.get("data_status", "")).endswith("UNAVAILABLE"):
        return _dark_layout(fig, "Microstructure Waterfall Attribution (No Live Data)", "Rate (%)", height=310)
    prior_raw = live_payload.get("prior_fixing")
    anchor = float(live_payload.get("anchor_rate", 0.0))
    prior = float(prior_raw) if prior_raw is not None else anchor
    ml_d = float(live_payload.get("ml_spread_adjustment", 0.0))
    pred = float(live_payload.get("predicted_fixing", anchor + ml_d))
    labels = ["Prior Fixing", "Stage 1 Anchor Shift", "Stage 2 ML Residual", "Intraday VWAP / FX Update", "Forecast"]
    measures = ["absolute", "relative", "relative", "relative", "total"]
    vals = [prior, anchor - prior, ml_d, pred - (anchor + ml_d), 0.0]
    fig.add_trace(go.Waterfall(
        x=labels, y=vals, measure=measures,
        increasing=dict(marker=dict(color="#00bc8c")),
        decreasing=dict(marker=dict(color="#e74c3c")),
        totals=dict(marker=dict(color="#3498db")),
    ))
    return _dark_layout(fig, "Microstructure Waterfall Attribution", "Rate (%)", height=310)


def build_oos_walkforward_figure(oos_series: Optional[Dict[str, Any]]) -> go.Figure:
    """Build Walk-Forward OOS chart: Actual, Predicted, RW B0, 90% CI band, folds & cum PnL."""
    if not oos_series or not oos_series.get("dates"):
        return _dark_layout(go.Figure(), "Walk-Forward OOS Forecast vs. Random Walk", "Rate (%)", height=380)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    dt_x = oos_series["dates"]
    fig.add_trace(go.Scatter(x=dt_x, y=oos_series["ci_90_upper"], line=dict(width=0), showlegend=False), secondary_y=False)
    fig.add_trace(go.Scatter(
        x=dt_x, y=oos_series["ci_90_lower"], fill="tonexty",
        fillcolor="rgba(52, 152, 219, 0.18)", line=dict(width=0), name="Conformal 90% CI",
    ), secondary_y=False)
    fig.add_trace(go.Scatter(x=dt_x, y=oos_series["actual"], mode="lines", name="Actual Fixing", line=dict(color="#f8fafc", width=2)), secondary_y=False)
    fig.add_trace(go.Scatter(x=dt_x, y=oos_series["predicted"], mode="lines", name="Predicted", line=dict(color="#38bdf8", width=2)), secondary_y=False)
    fig.add_trace(go.Scatter(x=dt_x, y=oos_series["rw_b0"], mode="lines", name="RW B0", line=dict(color="#94a3b8", width=1.2, dash="dot")), secondary_y=False)
    fig.add_trace(go.Scatter(x=dt_x, y=oos_series["cum_net_pnl_bps"], mode="lines", name="Cum Net PnL (bps)", line=dict(color="#34d399", width=1.6, dash="dash")), secondary_y=True)
    for b_dt in oos_series.get("fold_boundaries", []):
        fig.add_vline(x=b_dt, line_width=1, line_dash="dash", line_color="rgba(251, 191, 36, 0.45)")
    fig.update_yaxes(title_text="Cum Net PnL (bps)", secondary_y=True)
    return _dark_layout(fig, "Walk-Forward OOS Trajectory & Net PnL", "Rate (%)", height=380)


def _p_val_badge(p_val: Any) -> Tuple[str, str]:
    """Format p-value string and gate status (<0.05 PASS, <0.10 CAUTION, >=0.10 FAIL)."""
    if p_val is None or not np.isfinite(float(p_val)):
        return "N/A", "UNAVAILABLE"
    pv = float(p_val)
    status = "PASS" if pv < 0.05 else ("CAUTION" if pv < 0.10 else "FAIL")
    return f"{pv:.4f}", status


def _gate_badge_items(opt_payload: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """Build label/value/status tuples for all v2 promotion gates and diagnostic p-values."""
    s = opt_payload.get("summary") or {}
    gates = (opt_payload.get("decision") or {}).get("gates") or {}
    plat = (opt_payload.get("sensitivity") or {}).get("skill_plateau") or {}
    rand_wf = opt_payload.get("randomized_wf") or {}
    dm_txt, dm_st = _p_val_badge((s.get("dm_vs_rw") or {}).get("p_value_one_sided"))
    spa_txt, spa_st = _p_val_badge((s.get("spa_vs_rw") or {}).get("p_value"))
    di_gate = gates.get("data_integrity") or {}
    di_val = str(di_gate.get("value") or ("CURVE_PROXY_RESEARCH_ONLY" if opt_payload.get("is_curve_proxy") else "CANONICAL"))
    di_st = str(di_gate.get("status") or ("FAIL" if opt_payload.get("is_curve_proxy") else "PASS"))
    chr_gate = gates.get("christoffersen_ind") or {}
    chr_raw = chr_gate.get("value") if chr_gate.get("value") is not None else (s.get("christoffersen_90") or {}).get("p_value_ind")
    return [
        ("Data Integrity", di_val, di_st),
        ("Sample Size", str((gates.get("sample_size") or {}).get("value", s.get("n_observations", 0))), (gates.get("sample_size") or {}).get("status", "UNAVAILABLE")),
        ("RMSE Skill", f"{float(s.get('rmse_skill_vs_rw', 0.0)):.2%}", (gates.get("rmse_skill") or {}).get("status", "UNAVAILABLE")),
        ("DM/HLN p", dm_txt, dm_st),
        ("Clark-West p", f"{float((s.get('cw_vs_rw') or {}).get('p_value_one_sided', 1.0)):.4f}", (gates.get("clark_west") or {}).get("status", "UNAVAILABLE")),
        ("Hansen SPA p", spa_txt, spa_st),
        ("CSCV Loss PBO", f"{float((s.get('loss_pbo') or {}).get('pbo', 1.0)):.3f}", (gates.get("cscv_loss_pbo") or {}).get("status", "UNAVAILABLE")),
        ("DSR", f"{float((s.get('dsr') or {}).get('dsr', 0.0)):.3f}", (gates.get("trading_dsr") or {}).get("status", "UNAVAILABLE")),
        ("Kupiec / Christ.", f"{float((s.get('kupiec_90') or {}).get('p_value', 0.0)):.3f} / {float((s.get('christoffersen_90') or {}).get('p_value', 0.0)):.3f}", (gates.get("ci90_coverage") or {}).get("status", "UNAVAILABLE")),
        ("Christoffersen Ind", _fmt_opt_p(chr_raw), str(chr_gate.get("status", "UNAVAILABLE"))),
        ("Plateau Score", f"{float(plat.get('plateau_score', 0.0)):.3f}", (gates.get("plateau_stability") or {}).get("status", "UNAVAILABLE")),
        ("Randomized WF %", f"{float(rand_wf.get('pct_beats_rw', 0.0)):.1%}", (gates.get("randomized_wf") or {}).get("status", "UNAVAILABLE")),
    ]


def build_gate_badges(opt_payload: Optional[Dict[str, Any]]) -> html.Div:
    """Render all promotion gate badges including data_integrity and christoffersen_ind."""
    if not opt_payload or opt_payload.get("status") != "OK":
        return html.Div(dbc.Alert("Run Walk-Forward Optimization to populate anti-overfitting gates.", color="secondary"))
    color_map = {"PASS": "success", "CAUTION": "warning", "FAIL": "danger"}
    cols = [
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(lbl, className="text-muted d-block"),
            html.Strong(val, className="d-block my-1"),
            dbc.Badge(st, color=color_map.get(st, "secondary")),
        ]), color="dark", outline=True), md=3)
        for lbl, val, st in _gate_badge_items(opt_payload)
    ]
    return dbc.Row(cols, className="g-2")


def build_sensitivity_heatmap_figure(sens_payload: Optional[Dict[str, Any]]) -> go.Figure:
    """Build 2D parameter sensitivity heatmap of RMSE Skill with Sharpe hover and peak annotation."""
    fig = go.Figure()
    if not sens_payload or not sens_payload.get("skill_matrix"):
        return _dark_layout(fig, "2D Parameter Plateau Sensitivity", "", height=340)
    z_skill = np.asarray(sens_payload["skill_matrix"], dtype=float)
    z_sharpe = np.asarray(sens_payload.get("sharpe_matrix", z_skill), dtype=float)
    xs = [str(x) for x in sens_payload["x_vals"]]
    ys = [str(y) for y in sens_payload["y_vals"]]
    text = [[f"Skill={z_skill[i, j]:.1%}<br>Sharpe={z_sharpe[i, j]:.2f}" for j in range(len(xs))] for i in range(len(ys))]
    fig.add_trace(go.Heatmap(x=xs, y=ys, z=z_skill, text=text, hoverinfo="text", colorscale="Viridis"))
    if np.isfinite(z_skill).any():
        r_idx, c_idx = np.unravel_index(int(np.nanargmax(z_skill)), z_skill.shape)
        fig.add_annotation(x=xs[c_idx], y=ys[r_idx], text="Peak", showarrow=True, arrowhead=2, font=dict(color="#ffffff"))
    fig.update_xaxes(title_text=str(sens_payload.get("param_x", "param_x")))
    fig.update_yaxes(title_text=str(sens_payload.get("param_y", "param_y")))
    return _dark_layout(fig, "2D Parameter Sensitivity (RMSE Skill & Net Sharpe)", str(sens_payload.get("param_y", "")), height=340)


def build_bootstrap_histogram_figure(boot_payload: Optional[Dict[str, Any]]) -> go.Figure:
    """Build block bootstrap RMSE-difference distribution histogram."""
    fig = go.Figure()
    dist = ((boot_payload or {}).get("distributions") or {}).get("rmse_diff") or []
    if not dist:
        return _dark_layout(fig, "Block Bootstrap RMSE Diff Distribution", "Count", height=340)
    fig.add_trace(go.Histogram(x=dist, nbinsx=30, marker_color="#38bdf8", opacity=0.8, name="RMSE(Model - RW)"))
    fig.add_vline(x=0.0, line_width=2, line_dash="dash", line_color="#f87171")
    p_worse = float(boot_payload.get("prob_worse_than_bench", 0.5))
    return _dark_layout(fig, f"Block Bootstrap RMSE Diff (P(Worse)={p_worse:.1%})", "Frequency", height=340)


def build_friction_curve_figure(friction_payload: Optional[Dict[str, Any]]) -> go.Figure:
    """Build 0x-5x execution friction curve with Net PnL, Sharpe, and break-even annotation."""
    sweep = (friction_payload or {}).get("sweep") or []
    if not sweep:
        return _dark_layout(go.Figure(), "Execution Friction Curve (0x-5x)", "Net PnL (bps)", height=320)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    mults = [r["multiplier"] for r in sweep]
    fig.add_trace(go.Scatter(x=mults, y=[r["net_pnl_bps"] for r in sweep], mode="lines+markers", name="Net PnL (bps)", line=dict(color="#34d399", width=2)), secondary_y=False)
    fig.add_trace(go.Scatter(x=mults, y=[r["sharpe_ratio"] for r in sweep], mode="lines+markers", name="Sharpe", line=dict(color="#f59e0b", width=2, dash="dash")), secondary_y=True)
    be_mult = friction_payload.get("breakeven_multiplier")
    be_bps = friction_payload.get("breakeven_cost_bps")
    if be_mult is not None and be_bps is not None:
        fig.add_vline(x=float(be_mult), line_dash="dot", line_color="#ef4444", annotation_text=f"BE={float(be_bps):.2f}bp")
    fig.update_xaxes(title_text="Cost Multiplier (x)")
    fig.update_yaxes(title_text="Ann. Sharpe", secondary_y=True)
    return _dark_layout(fig, "0x-5x Execution Friction Sweep", "Net PnL (bps)", height=320)


def _render_slice_html_table(title: str, slices: Optional[Dict[str, Dict[str, Any]]]) -> html.Div:
    """Render one regime/scenario slice table using Bootstrap dark table."""
    if not slices:
        return html.Div()
    header = html.Thead(html.Tr([html.Th("Slice"), html.Th("N"), html.Th("MAE (bp)"), html.Th("RMSE (bp)"), html.Th("Skill"), html.Th("Cov 90%"), html.Th("Net PnL")]))
    rows = [
        html.Tr([
            html.Td(lbl), html.Td(str(m.get("n_obs", 0))),
            html.Td(f"{float(m.get('mae_bps', 0.0)):.2f}"),
            html.Td(f"{float(m.get('rmse_bps', 0.0)):.2f}"),
            html.Td(f"{float(m.get('rmse_skill_vs_rw', 0.0)) * 100:+.1f}%"),
            html.Td(f"{float(m.get('coverage_90_pct', 0.0)):.1f}%"),
            html.Td(f"{float(m.get('net_pnl_bps', 0.0)):+.1f}"),
        ])
        for lbl, m in slices.items()
    ]
    return html.Div([html.H6(title, className="text-info mt-2"), dbc.Table([header, html.Tbody(rows)], bordered=True, color="dark", hover=True, size="sm")])


def build_regime_tables(stress_payload: Optional[Dict[str, Any]], friction_payload: Optional[Dict[str, Any]]) -> html.Div:
    """Build Regime, Turn, LERS Corridor, Macro Window, and Friction summary tables."""
    if not stress_payload:
        return html.Div(dbc.Alert("Regime & stress tables appear after optimization.", color="secondary"))
    be_bps = (friction_payload or {}).get("breakeven_cost_bps")
    be_note = dbc.Alert(
        f"Break-even cost per trade: {float(be_bps):.3f} bps" if be_bps is not None else "Break-even cost: N/A (gross <= 0)",
        color="info", className="py-2 mt-2",
    )
    return html.Div([
        _render_slice_html_table("HMM Volatility Regimes", stress_payload.get("hmm_regimes")),
        _render_slice_html_table("APAC Calendar & Turn Subgroups", stress_payload.get("calendar_subgroups")),
        _render_slice_html_table("HKD LERS Corridor & AggBal", stress_payload.get("lers_corridor")),
        _render_slice_html_table("Macro Windows", stress_payload.get("macro_windows")),
        be_note,
    ])


def _serialize_oos_series(wf_res: Any) -> Dict[str, Any]:
    """Extract JSON-safe OOS time series and fold boundaries from NestedWFResult."""
    det = wf_res.detail_df.sort_index()
    dates = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in det.index]
    folds = [int(f) for f in det["fold"].to_list()] if "fold" in det.columns else [1] * len(dates)
    boundaries = [dates[i] for i in range(1, len(folds)) if folds[i] != folds[i - 1]]
    cum_pnl = np.cumsum(pd.to_numeric(det["net_pnl_bps"], errors="coerce").fillna(0.0).to_numpy(dtype=float))
    return {
        "dates": dates,
        "actual": [round(float(x), 5) for x in det["actual_fixing"].to_list()],
        "predicted": [round(float(x), 5) for x in det["predicted_fixing"].to_list()],
        "rw_b0": [round(float(x), 5) for x in det["b0_rw"].to_list()],
        "ci_90_lower": [round(float(x), 5) for x in det["ci_90_lower"].to_list()],
        "ci_90_upper": [round(float(x), 5) for x in det["ci_90_upper"].to_list()],
        "cum_net_pnl_bps": [round(float(x), 3) for x in cum_pnl.tolist()],
        "fold_boundaries": boundaries,
    }


def _compact_fast_grid(benchmark_id: BenchmarkId) -> List[BacktestConfig]:
    """Return 6-config v2 fast grid for interactive UI optimization."""
    spec = BENCHMARK_SPECS[benchmark_id]
    kw = {"purge_gap": spec.default_purge_gap, "cost_bps": spec.default_spread_cost_bps}
    mp_shallow = {
        "max_depth": 2,
        "min_child_samples": 20,
        "reg_lambda": 12.0,
        "learning_rate": 0.03,
        "n_estimators": 60,
    }
    return [
        BacktestConfig(anchor_mode="fixed_prior", model_family="zero", **kw),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=60.0, model_family="ridge_ecm", **kw),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="ridge_ecm", **kw),
        BacktestConfig(anchor_mode="kalman_tvp", anchor_halflife=120.0, model_family="ridge_ecm", **kw),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="huber", **kw),
        BacktestConfig(
            anchor_mode="ewls_ecm", anchor_halflife=120.0,
            model_family="lgbm_huber_shallow", model_params=mp_shallow, **kw,
        ),
    ]


def _is_panel_proxy(panel_res: Any) -> bool:
    """Detect whether loaded DataResult represents an OIS front-pillar curve proxy."""
    if panel_res.data is not None and bool(panel_res.data.attrs.get("is_curve_proxy", False)):
        return True
    return any(getattr(w, "code", "") == "CURVE_PROXY_RESEARCH_ONLY" for w in (panel_res.warnings or ()))


def _package_job_output(
    b_id: BenchmarkId,
    panel_res: Any,
    wf_res: Any,
    sens_res: Dict[str, Any],
    robust_parts: Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any], Any],
    *,
    is_curve_proxy: bool = False,
) -> Dict[str, Any]:
    """Assemble strictly JSON-serializable dictionary from optimization and robustness results."""
    loss_boot, pnl_boot, stress_res, friction_res, rand_wf, decision = robust_parts
    return _to_json_safe({
        "status": "OK",
        "benchmark_id": b_id.value,
        "data_status": wf_res.data_status.value,
        "is_curve_proxy": bool(is_curve_proxy),
        "source": str(panel_res.source),
        "warnings": [w.message for w in panel_res.warnings],
        "oos_series": _serialize_oos_series(wf_res),
        "lead_lag_stability": wf_res.lead_lag_stability or {},
        "summary": {
            **wf_res.oos_summary.model_dump(),
            "dm_vs_rw": wf_res.dm_vs_rw, "cw_vs_rw": wf_res.cw_vs_rw, "spa_vs_rw": wf_res.spa_vs_rw,
            "loss_pbo": wf_res.loss_pbo, "dsr": wf_res.dsr, "kupiec_90": wf_res.kupiec_90,
            "christoffersen_90": wf_res.christoffersen_90, "is_skill_vs_rw": wf_res.is_skill_vs_rw,
            "oos_skill_vs_rw": wf_res.oos_skill_vs_rw, "is_to_oos_retention": wf_res.is_to_oos_retention,
            "winkler_90_bps": wf_res.winkler_90_bps,
        },
        "decision": decision.model_dump(),
        "sensitivity": {
            "param_x": sens_res["param_x"], "param_y": sens_res["param_y"],
            "x_vals": sens_res["x_vals"], "y_vals": sens_res["y_vals"],
            "skill_matrix": sens_res["skill_matrix"].to_numpy().tolist(),
            "sharpe_matrix": sens_res["sharpe_matrix"].to_numpy().tolist(),
            "skill_plateau": sens_res["skill_plateau"], "sharpe_plateau": sens_res["sharpe_plateau"],
        },
        "loss_bootstrap": loss_boot, "pnl_bootstrap": pnl_boot,
        "stress": stress_res, "friction": friction_res, "randomized_wf": rand_wf,
    })


def run_fixing_optimization_job(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Top-level worker executing nested WF optimization and robustness audit."""
    b_id = BenchmarkId(str(payload.get("benchmark_id", "HIBOR_ON")))
    cv_mode = str(payload.get("cv_mode", "expanding"))
    lookback = max(120, int(payload.get("lookback_days", 750)))
    cost_mult = max(0.0, float(payload.get("cost_multiplier", 1.0)))
    fast = bool(payload.get("fast", False))
    allow_proxy = bool(payload.get("allow_curve_proxy", False))
    ll_screen = bool(payload.get("lead_lag_screen", False))
    end_d = dt.date.today()
    panel_res = UnifiedFixingDAO().load_historical_panel(
        b_id, end_d - dt.timedelta(days=lookback), end_d,
        policy=AccessPolicy.BACKTEST, allow_curve_proxy=allow_proxy,
    )
    if panel_res.status == DataStatus.UNAVAILABLE or panel_res.data is None or len(panel_res.data) < 40:
        warns = [w.message for w in panel_res.warnings] if panel_res.warnings else ["Insufficient history."]
        return _to_json_safe({"status": "UNAVAILABLE", "benchmark_id": b_id.value, "data_status": "UNAVAILABLE", "warnings": warns})

    is_proxy = _is_panel_proxy(panel_res)
    spec = BENCHMARK_SPECS[b_id]
    eff_cost_bps = float(spec.default_spread_cost_bps) * cost_mult
    cands = _compact_fast_grid(b_id) if fast else None
    wf_res = run_nested_walk_forward_optimization(
        panel_res.data, b_id, outer_splits=3 if fast else 5, inner_splits=2 if fast else 3,
        cv_mode=cv_mode, candidate_configs=cands, cost_bps=eff_cost_bps,
        lead_lag_screen=ll_screen, is_curve_proxy=is_proxy, panel_status=panel_res.status,
    )
    if wf_res.data_status == DataStatus.UNAVAILABLE or wf_res.oos_summary is None:
        return _to_json_safe({"status": "UNAVAILABLE", "benchmark_id": b_id.value, "data_status": "UNAVAILABLE", "warnings": wf_res.warnings})

    rec_cfg = wf_res.recommended_config or BacktestConfig()
    param_x, param_y = select_forecast_sensitivity_axes(rec_cfg)
    sens_kw = build_fast_sensitivity_kwargs(rec_cfg, param_x, param_y) if fast else {}
    sens_res = run_parameter_sensitivity_2d(panel_res.data, b_id, rec_cfg, param_x, param_y, **sens_kw)
    det = wf_res.detail_df
    n_boot = 200 if fast else 800
    loss_boot = run_paired_loss_bootstrap(det["error_bps"], det["rw_error_bps"], n_bootstrap=n_boot)
    pnl_boot = run_pnl_bootstrap(det["net_pnl_bps"], n_bootstrap=n_boot)
    stress_res = run_regime_and_scenario_stress(det, panel_res.data, b_id)
    sweep_base = max(eff_cost_bps, 1e-6) if cost_mult > 0 else float(spec.default_spread_cost_bps)
    friction_res = run_friction_stress_sweep(det, sweep_base, n_trials=wf_res.total_trading_trials)
    rand_wf = run_multiple_randomized_backtests({b_id: panel_res.data}, {b_id: rec_cfg}, n_draws=12 if fast else 40)
    decision = evaluate_promotion_gates(wf_res, sens_res, loss_boot, stress_res, rand_wf_res=rand_wf, is_curve_proxy=is_proxy)
    return _package_job_output(b_id, panel_res, wf_res, sens_res, (loss_boot, pnl_boot, stress_res, friction_res, rand_wf, decision), is_curve_proxy=is_proxy)


def _build_control_bar() -> dbc.Card:
    """Build top controls card with benchmark, CV mode, lookback, cost mult, v2 switches, and actions."""
    b_opts = [{"label": f"{b.value} ({BENCHMARK_SPECS[b].currency})", "value": b.value} for b in BenchmarkId]
    cv_opts = [{"label": m.capitalize(), "value": m} for m in ("expanding", "rolling", "kfold")]
    return dbc.Card(dbc.CardBody([
        dbc.Row([
            dbc.Col([html.Label("Benchmark", className="small text-muted"), dcc.Dropdown(id="fp-benchmark-select", options=b_opts, value="HIBOR_ON", clearable=False, className="text-dark")], md=2),
            dbc.Col([html.Label("CV Mode", className="small text-muted"), dcc.Dropdown(id="fp-cv-mode-select", options=cv_opts, value="expanding", clearable=False, className="text-dark")], md=2),
            dbc.Col([html.Label("Lookback Days", className="small text-muted"), dbc.Input(id="fp-lookback-input", type="number", value=750, min=120, max=3000, step=30)], md=2),
            dbc.Col([html.Label("Cost Multiplier", className="small text-muted"), dbc.Input(id="fp-cost-mult-input", type="number", value=1.0, min=0.0, max=5.0, step=0.5)], md=2),
            dbc.Col([html.Label("Actions", className="small text-muted d-block"), dbc.ButtonGroup([
                dbc.Button("Refresh Live Forecast", id="fp-refresh-live-btn", color="info", size="sm"),
                dbc.Button("Run Walk-Forward Optimization", id="fp-run-opt-btn", color="primary", size="sm"),
                dbc.Button("Export HTML5 Tearsheet", id="fp-export-html-btn", color="secondary", size="sm"),
            ])], md=4),
        ], className="g-2 align-items-end"),
        dbc.Row([
            dbc.Col(dbc.Switch(id="fp-lead-lag-toggle", label="LeadLag Fold Screen", value=True, className="text-info small"), md=3),
            dbc.Col(dbc.Switch(id="fp-curve-proxy-toggle", label="Curve Proxy (Research Only)", value=False, className="text-warning small"), md=4),
        ], className="g-2 mt-2"),
    ]), color="dark", outline=True, className="mb-3")


def _empty_fig_dict(title: str, height: int = 340) -> Dict[str, Any]:
    """Build lightweight JSON figure dict (<1ms) for instant tab-switch placeholders."""
    return {
        "data": [],
        "layout": {
            "title": {"text": title},
            "template": "plotly_dark",
            "height": height,
            "plot_bgcolor": "rgba(0,0,0,0)",
            "paper_bgcolor": "rgba(0,0,0,0)",
            "margin": {"l": 45, "r": 30, "t": 48, "b": 40},
        },
    }


def render_fixing_predictor_tab() -> html.Div:
    """Render fast (<50ms) APAC Fixing Predictor sub-tab layout without synchronous work."""
    return html.Div([
        dcc.Store(id="fp-results-store", storage_type="session"),
        dcc.Store(id="fp-job-store", storage_type="session"),
        dcc.Interval(id="fp-job-poll", interval=1500, disabled=True),
        dcc.Download(id="fp-download-html"),
        html.Div([
            build_data_status_badge("READY", "Zero-Mock PIT"),
            html.Span(build_intraday_status_pill(None), id="fp-intraday-status-pill"),
        ], id="fp-data-status-badge", className="mb-2"),
        html.Div(id="fp-proxy-warning-banner"),
        html.Div(id="fp-status-alert"),
        _build_control_bar(),
        html.Div([
            build_live_kpi_cards(None),
            html.Div(build_fwd30_window_strip(None), id="fp-fwd30-window-strip"),
        ], id="fp-live-kpis"),
        dbc.Row([dbc.Col(dcc.Graph(id="fp-waterfall-chart", figure=_empty_fig_dict("Microstructure Waterfall Attribution", 310)), md=5), dbc.Col(dcc.Graph(id="fp-oos-chart", figure=_empty_fig_dict("Walk-Forward OOS Forecast vs. Random Walk", 380)), md=7)], className="mb-3"),
        html.H6("Anti-Overfitting & Promotion Gates", className="text-info mb-2"),
        html.Div(build_gate_badges(None), id="fp-gates-container", className="mb-3"),
        html.H6("Fold-Local Cross-Market LeadLag Surviving Leaders", className="text-info mb-2"),
        html.Div(build_lead_lag_table(None), id="fp-lead-lag-table", className="mb-3"),
        dbc.Row([dbc.Col(dcc.Graph(id="fp-sensitivity-heatmap", figure=_empty_fig_dict("2D Parameter Plateau Sensitivity", 340)), md=6), dbc.Col(dcc.Graph(id="fp-bootstrap-hist", figure=_empty_fig_dict("Block Bootstrap RMSE Diff Distribution", 340)), md=6)], className="mb-3"),
        dbc.Row([dbc.Col(html.Div(build_regime_tables(None, None), id="fp-regime-tables"), md=6), dbc.Col(dcc.Graph(id="fp-friction-chart", figure=_empty_fig_dict("Execution Friction Curve (0x-5x)", 320)), md=6)]),
    ])


def _register_live_callback(dash_app: Any) -> None:
    """Register live forecast refresh callback with intraday bdp pill and 30d window strip."""
    @dash_app.callback(
        [Output("fp-live-kpis", "children"), Output("fp-waterfall-chart", "figure"), Output("fp-data-status-badge", "children"), Output("fp-status-alert", "children")],
        [Input("fp-refresh-live-btn", "n_clicks"), Input("fp-benchmark-select", "value")],
        prevent_initial_call=True,
    )
    def _refresh_live_forecast(n_clicks: int, bench_val: str):
        del n_clicks
        b_id = BenchmarkId(bench_val or "HIBOR_ON")
        now = dt.datetime.now()
        predictor = RealTimeFixingPredictor()
        pred = predictor.predict(b_id, now, auto_fit=True, include_intraday_live=True)
        payload = _to_json_safe(pred.model_dump())
        prior_raw = (payload.get("microstructure_notes") or {}).get("prior_fixing")
        payload["prior_fixing"] = float(prior_raw) if prior_raw is not None else float(payload.get("anchor_rate", 0.0))
        status_str = pred.data_status.value
        badges = [
            build_data_status_badge(status_str, pred.data_source.value, pred.model_version),
            html.Span(build_intraday_status_pill(payload), id="fp-intraday-status-pill"),
        ]
        kpis = html.Div([
            build_live_kpi_cards(payload),
            html.Div(build_fwd30_window_strip(payload), id="fp-fwd30-window-strip"),
        ])
        alert = build_unavailable_alert(status_str, pred.warnings) if pred.data_status != DataStatus.VALID else html.Div()
        return kpis, build_waterfall_figure(payload), badges, alert


def _register_proxy_toggle_callback(dash_app: Any) -> None:
    """Register instant warning badge toggle for Research-Only Curve Proxy switch."""
    @dash_app.callback(
        Output("fp-proxy-warning-banner", "children"),
        Input("fp-curve-proxy-toggle", "value"),
        prevent_initial_call=True,
    )
    def _toggle_proxy_banner(allow_proxy: bool):
        return build_proxy_warning_badge(bool(allow_proxy))


def _register_launch_opt_callback(dash_app: Any) -> None:
    """Register async optimization job launch callback."""
    @dash_app.callback(
        [Output("fp-job-store", "data"), Output("fp-job-poll", "disabled"), Output("fp-status-alert", "children", allow_duplicate=True)],
        Input("fp-run-opt-btn", "n_clicks"),
        [
            State("fp-benchmark-select", "value"),
            State("fp-cv-mode-select", "value"),
            State("fp-lookback-input", "value"),
            State("fp-cost-mult-input", "value"),
            State("fp-curve-proxy-toggle", "value"),
            State("fp-lead-lag-toggle", "value"),
        ],
        prevent_initial_call=True,
    )
    def _launch_opt_job(
        n_clicks: int, bench_val: str, cv_mode: str, lookback: int,
        cost_mult: float, allow_proxy: bool, ll_screen: bool,
    ):
        if not n_clicks:
            return no_update, no_update, no_update
        job_id = str(uuid.uuid4())
        req = {
            "benchmark_id": bench_val or "HIBOR_ON", "cv_mode": cv_mode or "expanding",
            "lookback_days": lookback or 750, "cost_multiplier": cost_mult if cost_mult is not None else 1.0,
            "fast": False, "allow_curve_proxy": bool(allow_proxy), "lead_lag_screen": bool(ll_screen),
        }
        _put_job_state(job_id, {"status": "RUNNING"})

        def _worker(jid: str, arg: Dict[str, Any]) -> None:
            try:
                _put_job_state(jid, {"status": "DONE", "result": run_fixing_optimization_job(arg)})
            except Exception as exc:
                logger.exception("Async fixing optimization failed")
                _put_job_state(jid, {"status": "ERROR", "error": str(exc)})

        _JOB_POOL.submit(_worker, job_id, req)
        return {"job_id": job_id, "status": "RUNNING"}, False, dbc.Alert(f"Running walk-forward optimization ({req['benchmark_id']})...", color="info", className="py-2 mb-2")


def _register_poll_opt_callback(dash_app: Any) -> None:
    """Register async optimization job polling callback."""
    @dash_app.callback(
        [Output("fp-results-store", "data"), Output("fp-job-store", "data", allow_duplicate=True), Output("fp-job-poll", "disabled", allow_duplicate=True)],
        Input("fp-job-poll", "n_intervals"),
        State("fp-job-store", "data"),
        prevent_initial_call=True,
    )
    def _poll_opt_job(n_intervals: int, job_data: Optional[Dict[str, Any]]):
        del n_intervals
        if not job_data or job_data.get("status") != "RUNNING":
            return no_update, no_update, True
        state = _get_job_state(str(job_data.get("job_id", "")))
        if not state or state.get("status") == "RUNNING":
            return no_update, no_update, False
        if state.get("status") == "ERROR":
            return {"status": "UNAVAILABLE", "warnings": [state.get("error", "Job failed")]}, {"status": "ERROR"}, True
        return state.get("result"), {"status": "DONE"}, True


def _build_tearsheet_detail_df(oos: Dict[str, Any]) -> pd.DataFrame:
    """Build length-guarded detail DataFrame for HTML5 tearsheet export."""
    actual = list(oos.get("actual") or [])
    predicted = list(oos.get("predicted") or [])
    cum = list(oos.get("cum_net_pnl_bps") or [])
    cols: Dict[str, Any] = {"actual_fixing": actual, "predicted_fixing": predicted} if len(actual) == len(predicted) else {}
    if cols and len(cum) == len(actual):
        cols["net_pnl_bps"] = np.diff([0.0] + cum).tolist()
    return pd.DataFrame(cols)


def _register_render_results_callback(dash_app: Any) -> None:
    """Register optimization results rendering callback."""
    @dash_app.callback(
        [
            Output("fp-oos-chart", "figure"), Output("fp-gates-container", "children"),
            Output("fp-lead-lag-table", "children"), Output("fp-sensitivity-heatmap", "figure"),
            Output("fp-bootstrap-hist", "figure"), Output("fp-regime-tables", "children"),
            Output("fp-friction-chart", "figure"), Output("fp-status-alert", "children", allow_duplicate=True),
        ],
        Input("fp-results-store", "data"),
        prevent_initial_call=True,
    )
    def _render_opt_results(res_data: Optional[Dict[str, Any]]):
        if not res_data:
            return (no_update,) * 8
        if res_data.get("status") != "OK":
            alert = build_unavailable_alert(str(res_data.get("data_status", "UNAVAILABLE")), res_data.get("warnings"))
            return build_oos_walkforward_figure(None), build_gate_badges(None), build_lead_lag_table(None), build_sensitivity_heatmap_figure(None), build_bootstrap_histogram_figure(None), build_regime_tables(None, None), build_friction_curve_figure(None), alert
        alerts = []
        if res_data.get("is_curve_proxy"):
            alerts.append(build_proxy_warning_badge(True))
        if res_data.get("data_status") != "VALID":
            alerts.append(build_unavailable_alert(str(res_data.get("data_status")), res_data.get("warnings")))
        alert = html.Div(alerts) if alerts else html.Div()
        return build_oos_walkforward_figure(res_data.get("oos_series")), build_gate_badges(res_data), build_lead_lag_table(res_data.get("lead_lag_stability")), build_sensitivity_heatmap_figure(res_data.get("sensitivity")), build_bootstrap_histogram_figure(res_data.get("loss_bootstrap")), build_regime_tables(res_data.get("stress"), res_data.get("friction")), build_friction_curve_figure(res_data.get("friction")), alert


def _register_export_tearsheet_callback(dash_app: Any) -> None:
    """Register HTML5 tearsheet download callback."""
    @dash_app.callback(
        [Output("fp-download-html", "data"), Output("fp-status-alert", "children", allow_duplicate=True)],
        Input("fp-export-html-btn", "n_clicks"),
        [State("fp-benchmark-select", "value"), State("fp-results-store", "data")],
        prevent_initial_call=True,
    )
    def _export_tearsheet_cb(n_clicks: int, bench_val: str, res_data: Optional[Dict[str, Any]]):
        if not n_clicks:
            return no_update, no_update
        selected = bench_val or "HIBOR_ON"
        if not isinstance(res_data, dict) or res_data.get("status") != "OK" or res_data.get("benchmark_id") != selected:
            warn = dbc.Alert(
                f"Run Walk-Forward Optimization for {selected} before exporting HTML5 tearsheet.",
                color="warning",
                className="py-2 mb-2",
            )
            return no_update, warn
        det_df = _build_tearsheet_detail_df(res_data.get("oos_series") or {})
        bundle = {
            "benchmark_id": selected,
            "summary": res_data.get("summary"),
            "detail_df": det_df,
            "decision": res_data.get("decision"),
            "is_curve_proxy": bool(res_data.get("is_curve_proxy", False)),
            "lead_lag_stability": res_data.get("lead_lag_stability") or {},
            "stress": res_data.get("stress") or {},
            "friction": res_data.get("friction") or {},
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = export_fixing_html_tearsheet(bundle, Path(tmpdir) / f"fixing_{selected.lower()}_tearsheet.html")
            return dcc.send_string(out_path.read_text(encoding="utf-8"), filename=out_path.name), no_update


def register_fixing_predictor_callbacks(dash_app: Any) -> None:
    """Register all fixing predictor callbacks once per Dash app instance."""
    app_key = id(dash_app)
    if app_key in _REGISTERED_APP_IDS:
        return
    _REGISTERED_APP_IDS.add(app_key)
    _register_live_callback(dash_app)
    _register_proxy_toggle_callback(dash_app)
    _register_launch_opt_callback(dash_app)
    _register_poll_opt_callback(dash_app)
    _register_render_results_callback(dash_app)
    _register_export_tearsheet_callback(dash_app)


try:
    from src.dash_app.app import app as _default_dash_app
    register_fixing_predictor_callbacks(_default_dash_app)
except Exception as _exc:
    logger.debug("Skipping auto-registration on src.dash_app.app: %s", _exc)

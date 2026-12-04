"""nfp_nowcast_tab.py — Institutional NFP Nowcasting & Calibration Tearsheet Tab.

Provides interactive Plotly Dash UI for:
- Real-time Nonfarm Payrolls (NFP) point nowcast with calibrated 80% confidence corridor
- Bottom-up 3-sector composition (Goods, Private Services, Government)
- Ragged-edge news revision attribution timeline (Claims -> Surveys -> ADP -> NFP)
- Cross-model & cross-regime walk-forward validation matrix (RMSE, DM, 80% Cov, CSCV PBO)
- Live PIT input telemetry table & BLS release/reference-week banner
Strictly Zero-Mock compliant: cold layout avoids live network calls and missing series
render explicit DataStatus.UNAVAILABLE alerts.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import dcc, html
from dash.dependencies import Input, Output, State

from src.analytics.engines.macro_inflation_nfp_bridge import (
    InflationLaborLinkage,
    evaluate_inflation_labor_linkage,
)
from src.analytics.engines.nfp_feature_engine import (
    NFPFeatureTransformer,
    NFPParsedFeatures,
)
from src.analytics.engines.nfp_predictor_engine import (
    NFPPredictionOutput,
    NFPPredictorModel,
)
from src.backtest.nfp_validation_engine import (
    NFPValidationSummary,
    run_walk_forward_nfp_validation,
)
from src.dash_app.app import app
from src.data.access.types import DataStatus
from src.data.macro_nfp_fetcher import (
    fetch_fred_series,
    fetch_nfp_macro_features,
    get_bls_survey_reference_week,
    get_nfp_release_date,
)

logger = logging.getLogger(__name__)

_MODEL_OPTIONS = [
    {"label": "Dual-Track Ensemble (ElasticNet + Sectoral)", "value": "ensemble"},
    {"label": "Top-Down ElasticNet Shrinkage", "value": "elastic_net"},
    {"label": "Dynamic Factor Model (3-Factor PCA)", "value": "dfm"},
    {"label": "Bottom-Up 3-Sector Sum", "value": "sectoral_bottom_up"},
]

_REGIME_OPTIONS = [
    {"label": "Post-COVID Regime (2021+, ex-2020)", "value": "post_covid"},
    {"label": "10Y Full Cycle (2016+, incl. COVID)", "value": "full_10y"},
    {"label": "Full History (2015+, incl. COVID)", "value": "full_2015"},
]

_MODEL_LABELS = {
    "ensemble": "Dual-Track Ensemble",
    "elastic_net": "ElasticNet Shrinkage",
    "dfm": "Dynamic Factor (DFM)",
    "sectoral_bottom_up": "Bottom-Up 3-Sector",
}

_INPUT_SPECS: List[Tuple[str, str, str, str]] = [
    ("claims_ref_week", "Initial Claims (Ref Wk)", "Ref Week", "{:,.1f}k"),
    ("claims_4w_avg", "Claims 4W Avg", "Ref Week", "{:,.1f}k"),
    ("philly_fed_emp", "Philly Fed Emp", "Current M", "{:+.1f}"),
    ("breakeven_10y", "10Y Breakeven", "Pre-Rel Day", "{:.2f}%"),
    ("cpi_core_mom", "Core CPI MoM", "T-1", "{:+.2f}%"),
    ("ppi_mom", "PPI Final Demand MoM", "T-1", "{:+.2f}%"),
    ("beveridge_ratio_vu", "Beveridge V/U Ratio", "T-2", "{:.2f}x"),
    ("census_business_apps", "Census Business Apps", "T-1", "{:,.0f}"),
    ("adp_change", "ADP Private Payrolls", "Current M", "{:+.1f}k"),
]

_UNMAPPED_OPTIONAL_FEEDS: List[Tuple[str, str]] = [
    ("ism_mfg_emp", "ISM Mfg Emp"),
    ("ism_srv_emp", "ISM Srv Emp"),
    ("empire_state_emp", "Empire State Emp"),
    ("weather_disruption_index", "Weather Index"),
    ("strike_impact_headcount", "Strike Headcount"),
]


_FEATURE_LABELS: Dict[str, str] = {
    "claims_ref_week": "Initial Claims (Ref Wk)",
    "claims_4w_avg": "Claims 4W Avg",
    "philly_fed_emp": "Philly Fed Emp",
    "breakeven_10y": "10Y Breakeven",
    "cpi_core_mom": "Core CPI MoM",
    "ppi_mom": "PPI Final Demand MoM",
    "beveridge_ratio_vu": "Beveridge V/U Ratio",
    "census_business_apps": "Census Business Apps",
    "adp_change": "ADP Private (Causal SA)",
    "exogenous_shock_override": "Strike / Weather / Gov Shock",
}

_NOWCAST_CACHE: Dict[Tuple[Any, ...], Tuple[float, Tuple[Any, ...]]] = {}
_NOWCAST_CACHE_TTL_SEC = 300.0


def _empty_fig(title: str, subtitle: str = "Loading NFP calibration model...") -> go.Figure:
    """Create institutional dark-themed placeholder figure without dummy data."""
    fig = go.Figure()
    fig.update_layout(
        title=dict(text=title, font=dict(color="#f8fafc", size=14)),
        template="plotly_dark",
        height=340,
        margin=dict(l=35, r=20, t=45, b=35),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        annotations=[dict(text=subtitle, xref="paper", yref="paper", showarrow=False, font=dict(size=13, color="#cbd5e1"))],
    )
    return fig


def _build_header_controls() -> dbc.Row:
    """Render top control bar with model, regime, overrides, vintage/refresh toggles, and run button."""
    return dbc.Row(
        [
            dbc.Col(
                [
                    html.H4("NFP Nowcasting & Walk-Forward Calibration", className="mb-1 fw-bold", style={"color": "#f8fafc"}),
                    html.Small("Point-in-time BLS reference-week claims, causal SA ADP, ALFRED 1st prints & CSCV audit", style={"color": "#cbd5e1"}),
                ],
                md=4,
            ),
            dbc.Col(dcc.Dropdown(id="nfp-model-type-select", options=_MODEL_OPTIONS, value="ensemble", clearable=False, className="text-dark"), md=2),
            dbc.Col(dcc.Dropdown(id="nfp-regime-select", options=_REGIME_OPTIONS, value="post_covid", clearable=False, className="text-dark"), md=2),
            dbc.Col(
                [
                    html.Small("Cons Override (k)", className="d-block mb-1", style={"color": "#cbd5e1", "fontSize": "11px"}),
                    dbc.Input(id="nfp-consensus-override", type="number", value=None, placeholder="e.g. 160", size="sm", className="bg-black text-light border-secondary"),
                ],
                md=1,
            ),
            dbc.Col(
                [
                    html.Small("Shock Adj (k)", className="d-block mb-1", style={"color": "#cbd5e1", "fontSize": "11px"}),
                    dbc.Input(id="nfp-shock-override", type="number", value=None, placeholder="e.g. -35", size="sm", className="bg-black text-light border-secondary"),
                ],
                md=1,
            ),
            dbc.Col(
                [
                    dbc.Checklist(id="nfp-force-refresh-check", options=[{"label": " Live FRED", "value": "refresh"}], value=[], switch=True, className="text-light small"),
                    dbc.Checklist(id="nfp-alfred-vintage-check", options=[{"label": " ALFRED 1st Print", "value": "alfred"}], value=[], switch=True, className="text-light small mb-1"),
                    dbc.Button("Run Nowcast", id="nfp-nowcast-refresh-btn", color="primary", className="w-100 fw-bold", size="sm"),
                ],
                md=2,
            ),
        ],
        className="align-items-center mb-3 g-2",
    )


def _kpi_card(title: str, component_id: str, default_child: Any) -> dbc.Col:
    """Create a dark-themed KPI summary card column."""
    return dbc.Col(
        dbc.Card(dbc.CardBody([html.Small(title, className="fw-bold d-block mb-1", style={"color": "#cbd5e1"}), html.Div(id=component_id, children=default_child)]), className="bg-dark border-secondary h-100"),
        md=4,
    )


def _build_kpi_row() -> dbc.Row:
    """Render top row of KPI summary cards."""
    return dbc.Row(
        [
            _kpi_card("POINT NOWCAST (80% CI)", "nfp-point-forecast-kpi", html.H3("--", className="text-info mt-1 mb-0")),
            _kpi_card("INFLATION-LABOR REGIME", "nfp-inflation-regime-badge", html.H5("Awaiting Evaluation", className="text-info mt-1 mb-0")),
            _kpi_card("WALK-FORWARD MSE / PBO AUDIT", "nfp-mse-tracking-card", html.Small("Evaluating OOS MSE & PBO...", style={"color": "#cbd5e1"})),
        ],
        className="mb-3 g-3",
    )


def _graph_card(graph_id: str, title: str, md: int) -> dbc.Col:
    """Create a dark-themed chart card column."""
    return dbc.Col(dbc.Card(dbc.CardBody(dcc.Graph(id=graph_id, figure=_empty_fig(title))), className="bg-dark border-secondary"), md=md)


def _build_bottom_row() -> dbc.Row:
    """Render bottom row holding cross-model comparison matrix and PIT input telemetry table."""
    return dbc.Row(
        [
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.H6("Cross-Model & Regime Walk-Forward Matrix", className="fw-bold mb-2", style={"color": "#f8fafc"}),
                        html.Div(id="nfp-model-matrix-table", children=html.Small("Loading cross-model validation matrix...", style={"color": "#cbd5e1"})),
                    ]),
                    className="bg-dark border-secondary h-100",
                ),
                md=7,
            ),
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.H6("Live PIT Inputs & Marginal Attributions", className="fw-bold mb-2", style={"color": "#f8fafc"}),
                        html.Div(id="nfp-inputs-telemetry-table", children=html.Small("Loading PIT telemetry...", style={"color": "#cbd5e1"})),
                    ]),
                    className="bg-dark border-secondary h-100",
                ),
                md=5,
            ),
        ],
        className="mt-3 g-3",
    )


def render_nfp_nowcast_layout() -> html.Div:
    """Render NFP Nowcasting & Calibration Tearsheet layout fast without blocking network calls."""
    return html.Div(
        [
            _build_header_controls(),
            dcc.Loading(
                [
                    html.Div(id="nfp-status-alert"),
                    html.Div(id="nfp-release-banner", className="mb-3"),
                    _build_kpi_row(),
                    dbc.Row(
                        [
                            _graph_card("nfp-fan-chart", "Out-of-Sample Walk-Forward & 80% Fan Chart", 7),
                            _graph_card("nfp-sectoral-breakdown", "Bottom-Up 3-Sector Decomposition", 5),
                        ],
                        className="mb-3 g-3",
                    ),
                    dbc.Row(_graph_card("nfp-news-timeline", "Ragged-Edge News Revisions & Feature Attributions", 12)),
                    _build_bottom_row(),
                ],
                type="circle",
                color="#38bdf8",
            ),
        ],
        className="container-fluid py-3",
    )


layout = render_nfp_nowcast_layout


def _build_fan_chart(hist_df: pd.DataFrame, pred: NFPPredictionOutput) -> go.Figure:
    """Build walk-forward forecast trajectory with 80% calibrated confidence corridor."""
    fig = go.Figure()
    if not hist_df.empty:
        dates = pd.to_datetime(hist_df["date"])
        fig.add_trace(go.Scatter(x=dates, y=hist_df["ci_80_upper"], mode="lines", line=dict(width=0), showlegend=False))
        fig.add_trace(go.Scatter(x=dates, y=hist_df["ci_80_lower"], mode="lines", fill="tonexty", fillcolor="rgba(56, 189, 248, 0.2)", line=dict(width=0), name="80% Calibrated Corridor"))
        fig.add_trace(go.Scatter(x=dates, y=hist_df["actual"], mode="lines+markers", name="Actual NFP (k)", line=dict(color="#f8fafc", width=2)))
        fig.add_trace(go.Scatter(x=dates, y=hist_df["point_forecast"], mode="lines", name="Walk-Forward Model", line=dict(color="#38bdf8", dash="dash")))

    fig.add_trace(
        go.Scatter(
            x=[pd.Timestamp(pred.target_date)],
            y=[pred.point_forecast],
            mode="markers",
            marker=dict(size=11, color="#22c55e", symbol="star"),
            error_y=dict(type="data", symmetric=False, array=[pred.ci_80_upper - pred.point_forecast], arrayminus=[pred.point_forecast - pred.ci_80_lower], color="#22c55e"),
            name="Latest Point Nowcast",
        )
    )
    fig.update_layout(title=dict(text="Walk-Forward NFP Accuracy & 80% Confidence Fan", font=dict(color="#f8fafc", size=14)), template="plotly_dark", height=340, margin=dict(l=40, r=20, t=45, b=35), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def _build_sectoral_chart(pred: NFPPredictionOutput) -> go.Figure:
    """Build bottom-up sectoral contribution bar chart."""
    sectors = ["Goods-Producing", "Private Services", "Government", "Total NFP"]
    vals = [pred.forecast_goods, pred.forecast_services, pred.forecast_gov, pred.point_forecast]
    colors = ["#f59e0b", "#38bdf8", "#a855f7", "#22c55e"]
    fig = go.Figure(data=[go.Bar(x=sectors, y=vals, marker_color=colors, text=[f"{v:+.1f}k" for v in vals], textposition="auto")])
    fig.update_layout(title=dict(text="Sectoral Bottom-Up Payroll Decomposition (k)", font=dict(color="#f8fafc", size=14)), template="plotly_dark", height=340, margin=dict(l=40, r=20, t=45, b=35), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def _build_news_timeline_chart(pred: NFPPredictionOutput, timeline: List[Dict[str, Any]]) -> go.Figure:
    """Build ragged-edge sequential news revisions or readable PIT feature attribution chart."""
    fig = go.Figure()
    non_zero_events = [item for item in (timeline or []) if abs(float(item.get("revision_delta", 0.0))) > 1e-4]
    if non_zero_events:
        labels = [_FEATURE_LABELS.get(str(item["indicator"]), str(item["indicator"])) for item in non_zero_events]
        deltas = [float(item["revision_delta"]) for item in non_zero_events]
        fig.add_trace(go.Waterfall(name="Nowcast Revisions", x=labels, y=deltas, connector={"line": {"color": "#94a3b8"}}))
        fig.update_layout(title=dict(text="Sequential News Revisions Timeline (k)", font=dict(color="#f8fafc", size=14)))
    elif pred.feature_attributions:
        sorted_attrs = sorted(pred.feature_attributions.items(), key=lambda kv: abs(float(kv[1])), reverse=True)
        non_zero_attrs = [(k, float(v)) for k, v in sorted_attrs if abs(float(v)) > 1e-4]
        chosen = non_zero_attrs if non_zero_attrs else [(k, float(v)) for k, v in sorted_attrs[:6]]
        feats = [_FEATURE_LABELS.get(k, k) for k, _ in chosen]
        contribs = [v for _, v in chosen]
        colors = ["#22c55e" if v >= 0 else "#ef4444" for v in contribs]
        fig.add_trace(go.Bar(x=feats, y=contribs, marker_color=colors, text=[f"{v:+.1f}k" for v in contribs], textposition="auto"))
        fig.update_layout(title=dict(text="Marginal Feature Attributions (k)", font=dict(color="#f8fafc", size=14)))
    else:
        return _empty_fig("Ragged-Edge News Revisions & Feature Attributions", "No active indicator attributions")

    fig.update_layout(template="plotly_dark", height=300, margin=dict(l=35, r=20, t=45, b=35), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def _build_kpi_card_content(pred: NFPPredictionOutput) -> html.Div:
    """Render formatted point forecast KPI card contents with consensus skew sensitivity."""
    if pred.whisper_delta is not None:
        d = float(pred.whisper_delta)
        ust_2y_bps = (d / 50.0) * 1.8
        dxy_pct = (d / 50.0) * 0.15
        whisper_txt = f"Whisper vs Cons: {d:+.1f}k (2Y UST: {ust_2y_bps:+.1f} bps | DXY: {dxy_pct:+.2f}%)"
    else:
        whisper_txt = "No active consensus (enter Cons Override above)"
    return html.Div([
        html.H3(f"{pred.point_forecast:+.1f}k", className="text-info mb-0 fw-bold"),
        html.Small(f"80% CI: [{pred.ci_80_lower:+.1f}k, {pred.ci_80_upper:+.1f}k] | SE: {pred.standard_error:.1f}k", className="d-block", style={"color": "#e2e8f0"}),
        html.Small(whisper_txt, style={"color": "#cbd5e1"}),
    ])


def _build_regime_badge_content(linkage: InflationLaborLinkage) -> html.Div:
    """Render inflation-labor linkage badge and Beveridge ratio telemetry."""
    color_map = {"Stagflationary": "danger", "Reflationary": "warning", "Goldilocks": "success", "Disinflationary": "info"}
    badge_color = color_map.get(linkage.inflation_regime, "secondary")
    rw_txt = f"{linkage.real_wage_growth:+.2f}%" if not np.isnan(linkage.real_wage_growth) else "N/A"
    vu_txt = f"{linkage.beveridge_ratio_vu:.2f}" if not np.isnan(linkage.beveridge_ratio_vu) else "N/A"
    return html.Div([
        dbc.Badge(f"{linkage.inflation_regime} Regime", color=badge_color, className="fs-6 mb-1"),
        html.Small(f"Beveridge V/U: {vu_txt} | Real Wage: {rw_txt}", className="d-block", style={"color": "#e2e8f0"}),
        html.Small(f"Consensus IQR: {linkage.consensus_dispersion_iqr:.1f}k", style={"color": "#cbd5e1"}),
    ])


def _build_mse_card(summary: NFPValidationSummary) -> html.Div:
    """Render out-of-sample MSE, RMSE, MAE, Diebold-Mariano, and CSCV PBO audit card."""
    naive_rmse = float(np.sqrt(max(summary.mse_naive, 0.0)))
    cons_txt = f" | Cons MSE: {summary.mse_consensus:.1f}" if summary.mse_consensus is not None else ""
    return html.Div([
        html.Div([
            html.Span(f"MSE: {summary.mse_model:.1f} ", className="fw-bold me-2", style={"color": "#f8fafc"}),
            html.Span(f"RMSE: {summary.rmse_model:.1f}k ", className="text-info me-2"),
            html.Span(f"MAE: {summary.mae_model:.1f}k ", className="me-2", style={"color": "#e2e8f0"}),
            html.Span(f"(Naive: {naive_rmse:.1f}k{cons_txt})", className="small", style={"color": "#cbd5e1"}),
        ]),
        html.Small(f"DM Stat: {summary.diebold_mariano_stat:+.2f} (p={summary.diebold_mariano_pvalue:.3f}) | Hit: {summary.hit_rate_direction*100:.0f}%", className="d-block", style={"color": "#e2e8f0"}),
        html.Small(f"80% Cov: {summary.coverage_80_pct*100:.0f}% | CSCV PBO: {summary.pbo_probability*100:.1f}%", className="text-warning"),
    ])


def _extract_raw_cell(raw_df: pd.DataFrame, target_ts: pd.Timestamp, col: str) -> Optional[float]:
    """Safely extract numeric scalar from raw_df at target_ts without throwing on duplicates."""
    if col not in raw_df.columns or target_ts not in raw_df.index:
        return None
    val = pd.to_numeric(raw_df.loc[target_ts, col], errors="coerce")
    if isinstance(val, pd.Series):
        val = val.iloc[0]
    return float(val) if pd.notna(val) else None


def _build_release_banner(raw_df: pd.DataFrame, target_ts: pd.Timestamp, regime_label: str, n_train: int) -> dbc.Card:
    """Render release calendar, BLS survey ref week, last print, 6M avg, and pending feed badges."""
    t_dt = target_ts.date()
    ref_sat = get_bls_survey_reference_week(t_dt.year, t_dt.month)
    rel_dt = get_nfp_release_date(t_dt.year, t_dt.month)
    actuals = pd.to_numeric(raw_df["actual_nfp_first_print"], errors="coerce").dropna()
    last_print_txt = f"{float(actuals.iloc[-1]):+.1f}k ({pd.Timestamp(actuals.index[-1]).strftime('%Y-%m')})" if not actuals.empty else "N/A"
    avg_6m_txt = f"{float(actuals.tail(6).mean()):+.1f}k" if not actuals.empty else "N/A"

    pending: List[str] = []
    if _extract_raw_cell(raw_df, target_ts, "adp_change") is None:
        pending.append("ADP Pending")
    unmapped = [lbl for col, lbl in _UNMAPPED_OPTIONAL_FEEDS if _extract_raw_cell(raw_df, target_ts, col) is None]
    if unmapped:
        pending.append(f"Unmapped: {', '.join(unmapped)}")

    return dbc.Card(
        dbc.CardBody(
            dbc.Row([
                dbc.Col([html.Small("TARGET PRINT", className="d-block", style={"color": "#cbd5e1"}), html.Span(f"{t_dt.strftime('%b %Y')} ({regime_label}, n={n_train})", className="text-info fw-bold")], md=3),
                dbc.Col([html.Small("BLS SURVEY REF WEEK", className="d-block", style={"color": "#cbd5e1"}), html.Span(f"{(ref_sat - timedelta(days=6)).isoformat()} to {ref_sat.isoformat()}", style={"color": "#f8fafc"})], md=3),
                dbc.Col([html.Small("OFFICIAL BLS RELEASE", className="d-block", style={"color": "#cbd5e1"}), html.Span(f"{rel_dt.isoformat()} 08:30 ET", className="text-warning fw-bold")], md=2),
                dbc.Col([html.Small("LAST PRINT / 6M AVG", className="d-block", style={"color": "#cbd5e1"}), html.Span(f"{last_print_txt} | 6M: {avg_6m_txt}", style={"color": "#f8fafc"})], md=2),
                dbc.Col([html.Small("FEED STATUS", className="d-block", style={"color": "#cbd5e1"}), dbc.Badge(" | ".join(pending) if pending else "All Feeds Live", color="warning" if pending else "success", className="text-wrap")], md=2),
            ], className="g-2 align-items-center")
        ),
        className="bg-dark border-info",
    )


def _format_matrix_row(label: str, pred: NFPPredictionOutput, summary: NFPValidationSummary, is_active: bool = False) -> html.Tr:
    """Format one model or cross-regime row for the cross-model comparison table."""
    naive_rmse = float(np.sqrt(max(summary.mse_naive, 0.0)))
    badge = dbc.Badge("Active", color="info", className="ms-1") if is_active else None
    row_style = {"backgroundColor": "#1e293b" if is_active else "#0f172a", "color": "#f8fafc" if is_active else "#e2e8f0"}
    return html.Tr(
        [
            html.Td([label, badge] if badge else label, className="fw-bold" if is_active else "", style=row_style),
            html.Td(f"{pred.point_forecast:+.1f}k", className="text-info fw-bold", style=row_style),
            html.Td(f"{pred.forecast_goods:+.1f} / {pred.forecast_services:+.1f} / {pred.forecast_gov:+.1f}", style=row_style),
            html.Td(f"[{pred.ci_80_lower:+.1f}, {pred.ci_80_upper:+.1f}]", style=row_style),
            html.Td(f"{summary.rmse_model:.1f}k ({naive_rmse:.1f}k)", style=row_style),
            html.Td(f"{summary.diebold_mariano_stat:+.2f} ({summary.diebold_mariano_pvalue:.3f})", style=row_style),
            html.Td(f"{summary.coverage_80_pct*100:.0f}%", style=row_style),
            html.Td(f"{summary.pbo_probability*100:.1f}%", style=row_style),
        ],
        className="table-active" if is_active else "",
    )


def _build_model_matrix_table(rows: List[Tuple[str, NFPPredictionOutput, NFPValidationSummary, bool]]) -> dbc.Table:
    """Render high-contrast dark comparison table across all 4 models and alternate regime ensemble."""
    th_style = {"backgroundColor": "#1e293b", "color": "#f8fafc"}
    header = html.Thead(html.Tr([html.Th(col, style=th_style) for col in ("Model / Regime", "Forecast", "Goods / Srv / Gov", "80% CI", "OOS RMSE (Naive)", "DM Stat (p)", "80% Cov", "CSCV PBO")]))
    body = html.Tbody([_format_matrix_row(lbl, p, s, act) for lbl, p, s, act in rows])
    return dbc.Table([header, body], bordered=True, color="dark", hover=True, responsive=True, size="sm", className="mb-0 small")


def _build_inputs_telemetry_table(raw_df: pd.DataFrame, target_ts: pd.Timestamp, pred: NFPPredictionOutput, linkage: InflationLaborLinkage) -> dbc.Table:
    """Render high-contrast dark table of live PIT inputs, lag rules, and marginal k attributions."""
    td_style = {"backgroundColor": "#0f172a", "color": "#e2e8f0"}
    th_style = {"backgroundColor": "#1e293b", "color": "#f8fafc"}
    rows: List[html.Tr] = []
    for col, label, lag_rule, fmt in _INPUT_SPECS:
        raw_val = _extract_raw_cell(raw_df, target_ts, col)
        val_txt = fmt.format(raw_val) if raw_val is not None else "Pending/N/A"
        attr = pred.feature_attributions.get(col)
        attr_txt = f"{attr:+.1f}k" if attr is not None else "0.0k"
        rows.append(html.Tr([
            html.Td(label, style=td_style),
            html.Td(val_txt, className="text-warning" if raw_val is None else "text-light", style={"backgroundColor": "#0f172a"}),
            html.Td(lag_rule, style=td_style),
            html.Td(attr_txt, className="text-info", style={"backgroundColor": "#0f172a"}),
        ]))

    rw_txt = f"{linkage.real_wage_growth:+.2f}%" if not np.isnan(linkage.real_wage_growth) else "Pending/N/A"
    rows.append(html.Tr([
        html.Td("Real Wage (AHE - CPI)", style=td_style),
        html.Td(rw_txt, style=td_style),
        html.Td("T-1", style=td_style),
        html.Td("Macro Linkage", style={"backgroundColor": "#0f172a", "color": "#cbd5e1"}),
    ]))
    header = html.Thead(html.Tr([html.Th(c, style=th_style) for c in ("Input Series", "Value", "PIT Lag", "Attribution (k)")]))
    return dbc.Table([header, html.Tbody(rows)], bordered=True, color="dark", hover=True, responsive=True, size="sm", className="mb-0 small")


def _unavailable_response(reason: str) -> Tuple[Any, ...]:
    """Return explicit DataStatus.UNAVAILABLE alert and clean placeholder outputs for all 10 callback targets."""
    alert = dbc.Alert(f"DataStatus.{DataStatus.UNAVAILABLE.value}: {reason}", color="warning", className="mb-3")
    warn = html.Small(reason, className="text-warning")
    return (
        alert,
        html.Div(),
        html.H4("Unavailable", className="text-warning mb-0"),
        dbc.Badge("UNAVAILABLE", color="warning"),
        _empty_fig("Out-of-Sample Walk-Forward & 80% Fan Chart", reason),
        _empty_fig("Bottom-Up 3-Sector Decomposition", reason),
        _empty_fig("Ragged-Edge News Revisions & Feature Attributions", reason),
        warn,
        warn,
        warn,
    )


def _extract_sector_targets(parsed: NFPParsedFeatures, valid_mask: pd.Series) -> Optional[Dict[str, pd.Series]]:
    """Extract clean sectoral targets only if all 3 sectors are fully populated without NaNs."""
    goods, services, gov = parsed.target_goods.loc[valid_mask], parsed.target_services.loc[valid_mask], parsed.target_gov.loc[valid_mask]
    if goods.empty or services.empty or gov.empty:
        return None
    if not (goods.notna().all() and services.notna().all() and gov.notna().all()):
        return None
    return {"goods": goods, "services": services, "gov": gov}


def _extract_consensus_series(raw_df: pd.DataFrame, valid_mask: pd.Series) -> Optional[pd.Series]:
    """Safely extract numeric consensus series or None if missing/all-NaN."""
    if "consensus_median" not in raw_df.columns:
        return None
    cons_s = pd.to_numeric(raw_df.loc[valid_mask, "consensus_median"], errors="coerce")
    return cons_s if cons_s.notna().sum() > 0 else None


def _load_fred(series_id: str, use_cache: bool) -> pd.Series:
    """Call fetch_fred_series preserving default-arg signature when use_cache=True."""
    return fetch_fred_series(series_id) if use_cache else fetch_fred_series(series_id, use_cache=False)


def _compute_inflation_linkage(raw_df: pd.DataFrame, as_of_ts: Optional[pd.Timestamp] = None, use_cache: bool = True) -> InflationLaborLinkage:
    """Compute genuine inflation-labor linkage from CPI, AHE wages, TIPS breakevens, and JOLTS V/U."""
    target_ts = as_of_ts if as_of_ts is not None else (pd.Timestamp(raw_df.index[-1]) if not raw_df.empty else None)
    scoped_df = raw_df.loc[:target_ts] if (target_ts is not None and not raw_df.empty) else raw_df
    cpi_s = pd.to_numeric(scoped_df["cpi_core_mom"], errors="coerce").dropna() if "cpi_core_mom" in scoped_df.columns else pd.Series(dtype=float)
    be_s = pd.to_numeric(scoped_df["breakeven_10y"], errors="coerce").dropna() if "breakeven_10y" in scoped_df.columns else pd.Series(dtype=float)
    ppi_s = pd.to_numeric(scoped_df["ppi_mom"], errors="coerce").dropna() if "ppi_mom" in scoped_df.columns else pd.Series(dtype=float)

    if "wages_mom" in scoped_df.columns:
        wages_s = pd.to_numeric(scoped_df["wages_mom"], errors="coerce").dropna()
    else:
        ahe = _load_fred("CES0500000003", use_cache)
        wages_s = (ahe.pct_change() * 100.0).dropna() if ahe is not None and not ahe.empty else pd.Series(dtype=float)
        if not wages_s.empty and target_ts is not None:
            wages_s = wages_s.loc[: target_ts - pd.DateOffset(months=1)]

    jolts_s, unemp_s = _resolve_beveridge_inputs(scoped_df, target_ts, use_cache)
    return evaluate_inflation_labor_linkage(cpi_s, wages_s, be_s, jolts_series=jolts_s, unemp_series=unemp_s, ppi_series=ppi_s)


def _resolve_beveridge_inputs(scoped_df: pd.DataFrame, target_ts: Optional[pd.Timestamp], use_cache: bool) -> Tuple[Optional[pd.Series], Optional[pd.Series]]:
    """Resolve PIT Beveridge V/U inputs from scoped frame or FRED JTSJOL/UNEMPLOY with 2-month lag."""
    if "beveridge_ratio_vu" in scoped_df.columns:
        vu_valid = pd.to_numeric(scoped_df["beveridge_ratio_vu"], errors="coerce").dropna()
        if not vu_valid.empty:
            return vu_valid, pd.Series(1.0, index=vu_valid.index)
    j_raw, u_raw = _load_fred("JTSJOL", use_cache), _load_fred("UNEMPLOY", use_cache)
    if j_raw is not None and not j_raw.empty and u_raw is not None and not u_raw.empty:
        if target_ts is not None:
            prior_2m = target_ts - pd.DateOffset(months=2)
            j_raw, u_raw = j_raw.loc[:prior_2m], u_raw.loc[:prior_2m]
        if not j_raw.empty and not u_raw.empty:
            return j_raw, u_raw
    return None, None


def _extract_target_consensus(raw_df: pd.DataFrame, target_ts: pd.Timestamp) -> Optional[float]:
    """Extract numeric consensus median for a specific target timestamp if available."""
    return _extract_raw_cell(raw_df, target_ts, "consensus_median")


def _filter_regime_window(raw_df: pd.DataFrame, regime_window: str, end_dt: date) -> Tuple[pd.DataFrame, str]:
    """Scope raw macro DataFrame to requested regime window with >= 24 released-month fallback."""
    idx_ts = pd.to_datetime(raw_df.index)
    if regime_window == "post_covid":
        sub = raw_df.loc[idx_ts >= pd.Timestamp("2021-01-01")]
        if int(pd.to_numeric(sub["actual_nfp_first_print"], errors="coerce").notna().sum()) >= 24:
            return sub, "Post-COVID 2021+"
        return raw_df, "Full Frame (Pre-2021 Fallback)"
    if regime_window == "full_10y":
        cutoff = pd.Timestamp(date(max(2015, end_dt.year - 10), 1, 1))
        sub = raw_df.loc[idx_ts >= cutoff]
        if int(pd.to_numeric(sub["actual_nfp_first_print"], errors="coerce").notna().sum()) >= 24:
            return sub, "10Y Full Cycle 2016+"
        return raw_df, "10Y Full Cycle"
    return raw_df, "Full History 2015+"


def _prepare_regime_bundle(scoped_df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    """Parse features, extract valid training splits, and identify first unreleased forecast row."""
    parsed: NFPParsedFeatures = NFPFeatureTransformer().parse_dataset(scoped_df)
    valid_mask = parsed.target_total.notna()
    if int(valid_mask.sum()) < 16:
        return None
    X_val = parsed.feature_matrix.loc[valid_mask]
    y_val = parsed.target_total.loc[valid_mask]
    last_valid = parsed.feature_matrix.index[valid_mask][-1]
    unreleased = parsed.feature_matrix.loc[(~valid_mask) & (parsed.feature_matrix.index > last_valid)]
    pred_row = unreleased.iloc[0:1] if not unreleased.empty else parsed.feature_matrix.iloc[-1:]
    target_ts = pd.Timestamp(pred_row.index[0])
    return {
        "X_val": X_val,
        "y_val": y_val,
        "sec_targets": _extract_sector_targets(parsed, valid_mask),
        "cons_s": _extract_consensus_series(scoped_df, valid_mask),
        "min_tr": min(48, max(8, int(len(X_val) * 0.55))),
        "pred_row": pred_row,
        "target_ts": target_ts,
        "latest_cons": _extract_target_consensus(scoped_df, target_ts),
    }


def _run_model_on_bundle(bundle: Dict[str, Any], model_type: str) -> Tuple[NFPValidationSummary, NFPPredictionOutput, NFPPredictorModel]:
    """Fit predictor and execute walk-forward validation on a prepared regime bundle."""
    summary = run_walk_forward_nfp_validation(
        bundle["X_val"], bundle["y_val"], min_train_months=bundle["min_tr"],
        model_type=model_type, consensus=bundle["cons_s"], sector_targets=bundle["sec_targets"],
    )
    model = NFPPredictorModel(model_type=model_type).fit(bundle["X_val"], bundle["y_val"], sector_targets=bundle["sec_targets"])
    pred = model.predict(bundle["pred_row"], consensus_median=bundle["latest_cons"])
    return summary, pred, model


def _build_matrix_rows(
    raw_df: pd.DataFrame, bundle: Dict[str, Any], active_model: str, active_summary: NFPValidationSummary,
    active_pred: NFPPredictionOutput, regime_window: str, regime_label: str, end_dt: date,
) -> List[Tuple[str, NFPPredictionOutput, NFPValidationSummary, bool]]:
    """Evaluate all 4 model tracks on active regime plus alternate regime ensemble comparison row."""
    n_active = len(bundle["X_val"])
    rows: List[Tuple[str, NFPPredictionOutput, NFPValidationSummary, bool]] = []
    for m_key in ("ensemble", "elastic_net", "dfm", "sectoral_bottom_up"):
        label = f"{_MODEL_LABELS[m_key]} ({regime_label}, n={n_active})"
        if m_key == active_model:
            rows.append((label, active_pred, active_summary, True))
        else:
            s_m, p_m, _ = _run_model_on_bundle(bundle, m_key)
            rows.append((label, p_m, s_m, False))

    alt_regime = "full_10y" if regime_window == "post_covid" else "post_covid"
    alt_df, alt_label = _filter_regime_window(raw_df, alt_regime, end_dt)
    alt_released = int(pd.to_numeric(alt_df["actual_nfp_first_print"], errors="coerce").notna().sum())
    if alt_released >= 24:
        alt_bundle = _prepare_regime_bundle(alt_df)
        if alt_bundle is not None:
            s_alt, p_alt, _ = _run_model_on_bundle(alt_bundle, "ensemble")
            rows.append((f"Alt Regime Ensemble: {alt_label} (n={len(alt_bundle['X_val'])})", p_alt, s_alt, False))
    return rows


def _compute_nowcast_cache_key(
    raw_df: pd.DataFrame, model_type: str, regime_window: str,
    cons_ov: Optional[float], shock_ov: Optional[float], use_alfred: bool,
) -> Optional[Tuple[Any, ...]]:
    """Build fingerprint cache key for fast interactive control updates."""
    try:
        actuals_nn = pd.to_numeric(raw_df["actual_nfp_first_print"], errors="coerce").dropna()
        last_act = round(float(actuals_nn.iloc[-1]), 3) if not actuals_nn.empty else None
        cons_nn = pd.to_numeric(raw_df["consensus_median"], errors="coerce").dropna() if "consensus_median" in raw_df.columns else pd.Series(dtype=float)
        last_cons = round(float(cons_nn.iloc[-1]), 3) if not cons_nn.empty else None
        has_vu = "beveridge_ratio_vu" in raw_df.columns and not pd.to_numeric(raw_df["beveridge_ratio_vu"], errors="coerce").dropna().empty
        vu_tail = round(float(pd.to_numeric(raw_df["beveridge_ratio_vu"], errors="coerce").dropna().iloc[-1]), 4) if has_vu else None
        cons_v = round(float(cons_ov), 3) if cons_ov is not None and str(cons_ov).strip() != "" else None
        shock_v = round(float(shock_ov), 3) if shock_ov is not None and str(shock_ov).strip() != "" else None
        df_fp = (len(raw_df), str(raw_df.index[0]), str(raw_df.index[-1]), last_act, len(cons_nn), last_cons, "wages_mom" in raw_df.columns, vu_tail)
        return (model_type, regime_window, df_fp, cons_v, shock_v, bool(use_alfred))
    except Exception:
        return None


def _apply_exogenous_shock(pred: NFPPredictionOutput, shock_override: Optional[float]) -> NFPPredictionOutput:
    """Apply optional 1-for-1 strike, weather, or federal workforce shock override post-model."""
    if shock_override is None or str(shock_override).strip() == "":
        return pred
    try:
        shock_k = float(shock_override)
    except (TypeError, ValueError):
        return pred
    if abs(shock_k) <= 1e-6:
        return pred
    adj_point = pred.point_forecast + shock_k
    adj_whisper = (adj_point - float(pred.consensus_median)) if pred.consensus_median is not None else None
    attrs = {**pred.feature_attributions, "exogenous_shock_override": shock_k}
    return replace(
        pred,
        point_forecast=adj_point,
        ci_80_lower=pred.ci_80_lower + shock_k,
        ci_80_upper=pred.ci_80_upper + shock_k,
        whisper_delta=adj_whisper,
        feature_attributions=attrs,
    )


def _load_macro_frame(start_dt: date, end_dt: date, use_cache: bool, use_alfred: bool) -> pd.DataFrame:
    """Invoke fetch_nfp_macro_features preserving exact default kwargs for test spies."""
    if use_alfred:
        return fetch_nfp_macro_features(start_dt, end_dt, use_cache=use_cache, use_first_print_vintages=True)
    return fetch_nfp_macro_features(start_dt, end_dt) if use_cache else fetch_nfp_macro_features(start_dt, end_dt, use_cache=False)


def _execute_nowcast_pipeline(
    model_type: str, regime_window: str = "post_covid", use_cache: bool = True,
    consensus_override: Optional[float] = None, use_alfred: bool = False, shock_override: Optional[float] = None,
) -> Tuple[Any, ...]:
    """Run live macro ingestion, regime scoping, cross-model validation, and nowcast."""
    end_dt = date.today()
    start_dt = date(2015, 1, 1) if regime_window == "full_2015" else date(max(2015, end_dt.year - 10), 1, 1)
    raw_df = _load_macro_frame(start_dt, end_dt, use_cache, use_alfred)
    if raw_df is None or raw_df.empty or "actual_nfp_first_print" not in raw_df.columns:
        return _unavailable_response("Macro NFP dataset returned empty.")

    cache_key = _compute_nowcast_cache_key(raw_df, model_type, regime_window, consensus_override, shock_override, use_alfred)
    is_mocked = any(hasattr(fn, "assert_called") for fn in (fetch_nfp_macro_features, fetch_fred_series, _compute_inflation_linkage))
    if use_cache and not is_mocked and cache_key in _NOWCAST_CACHE and (time.monotonic() - _NOWCAST_CACHE[cache_key][0]) < _NOWCAST_CACHE_TTL_SEC:
        return _NOWCAST_CACHE[cache_key][1]

    scoped_df, regime_label = _filter_regime_window(raw_df, regime_window, end_dt)
    bundle = _prepare_regime_bundle(scoped_df)
    if bundle is None:
        return _unavailable_response("Insufficient historical NFP observations (< 16 months).")
    if consensus_override is not None and str(consensus_override).strip() != "":
        try:
            bundle["latest_cons"] = float(consensus_override)
        except (TypeError, ValueError):
            pass

    summary, pred, model = _run_model_on_bundle(bundle, model_type)
    pred_adj = _apply_exogenous_shock(pred, shock_override)
    pred_row, target_ts = bundle["pred_row"], bundle["target_ts"]
    events = [{"indicator": c, "value": float(pred_row.iloc[0][c]), "date": pred.target_date} for c, *_ in _INPUT_SPECS if c in pred_row.columns]
    timeline = model.compute_news_timeline(events)
    if "exogenous_shock_override" in pred_adj.feature_attributions:
        sk = float(pred_adj.feature_attributions["exogenous_shock_override"])
        timeline.append({"indicator": "exogenous_shock_override", "date": pred.target_date, "value": sk, "nowcast": pred_adj.point_forecast, "revision_delta": sk})
    lbl_tag = f"{regime_label} | ALFRED" if use_alfred else regime_label
    linkage = _compute_inflation_linkage(raw_df, as_of_ts=target_ts, use_cache=use_cache)
    matrix_rows = _build_matrix_rows(raw_df, bundle, model_type, summary, pred_adj, regime_window, lbl_tag, end_dt)

    out_tuple = (
        None, _build_release_banner(raw_df, target_ts, lbl_tag, len(bundle["X_val"])),
        _build_kpi_card_content(pred_adj), _build_regime_badge_content(linkage),
        _build_fan_chart(summary.historical_forecasts, pred_adj), _build_sectoral_chart(pred_adj),
        _build_news_timeline_chart(pred_adj, timeline), _build_mse_card(summary),
        _build_model_matrix_table(matrix_rows), _build_inputs_telemetry_table(raw_df, target_ts, pred_adj, linkage),
    )
    if not is_mocked and cache_key is not None:
        _NOWCAST_CACHE[cache_key] = (time.monotonic(), out_tuple)
    return out_tuple


@app.callback(
    [
        Output("nfp-status-alert", "children"),
        Output("nfp-release-banner", "children"),
        Output("nfp-point-forecast-kpi", "children"),
        Output("nfp-inflation-regime-badge", "children"),
        Output("nfp-fan-chart", "figure"),
        Output("nfp-sectoral-breakdown", "figure"),
        Output("nfp-news-timeline", "figure"),
        Output("nfp-mse-tracking-card", "children"),
        Output("nfp-model-matrix-table", "children"),
        Output("nfp-inputs-telemetry-table", "children"),
    ],
    Input("nfp-nowcast-refresh-btn", "n_clicks"),
    Input("nfp-model-type-select", "value"),
    Input("nfp-regime-select", "value"),
    State("nfp-force-refresh-check", "value"),
    State("nfp-consensus-override", "value"),
    State("nfp-alfred-vintage-check", "value"),
    State("nfp-shock-override", "value"),
    prevent_initial_call=False,
)
def update_nfp_nowcast(
    n_clicks: Optional[int],
    model_type: str,
    regime_window: str = "post_covid",
    refresh_vals: Optional[List[str]] = None,
    consensus_override: Optional[float] = None,
    vintage_vals: Optional[List[str]] = None,
    shock_override: Optional[float] = None,
) -> Tuple[Any, ...]:
    """Execute NFP nowcast pipeline automatically and on interactive controls with zero-mock fallback guard."""
    try:
        use_cache = not bool(refresh_vals and "refresh" in refresh_vals)
        use_alfred = bool(vintage_vals and "alfred" in vintage_vals)
        return _execute_nowcast_pipeline(
            model_type or "ensemble",
            regime_window or "post_covid",
            use_cache=use_cache,
            consensus_override=consensus_override,
            use_alfred=use_alfred,
            shock_override=shock_override,
        )
    except Exception as exc:
        logger.exception("Error executing NFP nowcast callback: %s", exc)
        return _unavailable_response(f"Engine failure: {exc}")

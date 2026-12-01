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

from datetime import date, timedelta
import logging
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


def _empty_fig(title: str, subtitle: str = "Click 'Run Nowcast' to evaluate") -> go.Figure:
    """Create institutional dark-themed placeholder figure without dummy data."""
    fig = go.Figure()
    fig.update_layout(
        title=title,
        template="plotly_dark",
        height=340,
        margin=dict(l=35, r=20, t=45, b=35),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        annotations=[dict(text=subtitle, xref="paper", yref="paper", showarrow=False, font=dict(size=13, color="#94a3b8"))],
    )
    return fig


def _build_header_controls() -> dbc.Row:
    """Render top control bar with model selector, regime selector, live refresh toggle, and run button."""
    return dbc.Row(
        [
            dbc.Col(
                [
                    html.H4("NFP Nowcasting & Walk-Forward Calibration", className="mb-1 text-light"),
                    html.Small("Point-in-time BLS reference-week claims, ADP, regional Feds, & CSCV anti-overfitting audit", className="text-muted"),
                ],
                md=4,
            ),
            dbc.Col(
                dcc.Dropdown(id="nfp-model-type-select", options=_MODEL_OPTIONS, value="ensemble", clearable=False, className="text-dark"),
                md=3,
            ),
            dbc.Col(
                dcc.Dropdown(id="nfp-regime-select", options=_REGIME_OPTIONS, value="post_covid", clearable=False, className="text-dark"),
                md=3,
            ),
            dbc.Col(
                [
                    dcc.Checklist(id="nfp-force-refresh-check", options=[{"label": " Live FRED Refresh", "value": "refresh"}], value=[], inline=True, className="text-light small mb-1"),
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
        dbc.Card(dbc.CardBody([html.Small(title, className="text-muted fw-bold"), html.Div(id=component_id, children=default_child)]), className="bg-dark border-secondary h-100"),
        md=4,
    )


def _build_kpi_row() -> dbc.Row:
    """Render top row of KPI summary cards."""
    return dbc.Row(
        [
            _kpi_card("POINT NOWCAST (80% CI)", "nfp-point-forecast-kpi", html.H3("--", className="text-info mt-1 mb-0")),
            _kpi_card("INFLATION-LABOR REGIME", "nfp-inflation-regime-badge", html.H5("Awaiting Evaluation", className="text-secondary mt-1 mb-0")),
            _kpi_card("WALK-FORWARD MSE / PBO AUDIT", "nfp-mse-tracking-card", html.Small("Run nowcast to compute OOS MSE & PBO", className="text-muted")),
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
                        html.H6("Cross-Model & Regime Walk-Forward Matrix", className="text-light mb-2"),
                        html.Div(id="nfp-model-matrix-table", children=html.Small("Run nowcast to compare models & regimes", className="text-muted")),
                    ]),
                    className="bg-dark border-secondary h-100",
                ),
                md=7,
            ),
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.H6("Live PIT Inputs & Marginal Attributions", className="text-light mb-2"),
                        html.Div(id="nfp-inputs-telemetry-table", children=html.Small("Run nowcast to inspect live PIT inputs", className="text-muted")),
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
    fig.update_layout(title="Walk-Forward NFP Accuracy & 80% Confidence Fan", template="plotly_dark", height=340, margin=dict(l=35, r=20, t=45, b=35), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def _build_sectoral_chart(pred: NFPPredictionOutput) -> go.Figure:
    """Build bottom-up sectoral contribution bar chart."""
    sectors = ["Goods-Producing", "Private Services", "Government", "Total NFP"]
    vals = [pred.forecast_goods, pred.forecast_services, pred.forecast_gov, pred.point_forecast]
    colors = ["#f59e0b", "#38bdf8", "#a855f7", "#22c55e"]
    fig = go.Figure(data=[go.Bar(x=sectors, y=vals, marker_color=colors, text=[f"{v:+.1f}k" for v in vals], textposition="auto")])
    fig.update_layout(title="Sectoral Bottom-Up Payroll Decomposition (k)", template="plotly_dark", height=340, margin=dict(l=35, r=20, t=45, b=35), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def _build_news_timeline_chart(pred: NFPPredictionOutput, timeline: List[Dict[str, Any]]) -> go.Figure:
    """Build ragged-edge sequential news revisions or feature attribution chart."""
    fig = go.Figure()
    if timeline:
        labels = [str(item["indicator"]) for item in timeline]
        deltas = [float(item["revision_delta"]) for item in timeline]
        fig.add_trace(go.Waterfall(name="Nowcast Revisions", x=labels, y=deltas, connector={"line": {"color": "#64748b"}}))
        fig.update_layout(title="Sequential News Revisions Timeline (k)")
    elif pred.feature_attributions:
        feats = list(pred.feature_attributions.keys())
        contribs = [float(v) for v in pred.feature_attributions.values()]
        fig.add_trace(go.Bar(x=feats, y=contribs, marker_color="#38bdf8"))
        fig.update_layout(title="Marginal Feature Attributions (k)")
    else:
        return _empty_fig("Ragged-Edge News Revisions & Feature Attributions", "No attributions available")

    fig.update_layout(template="plotly_dark", height=300, margin=dict(l=35, r=20, t=45, b=35), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def _build_kpi_card_content(pred: NFPPredictionOutput) -> html.Div:
    """Render formatted point forecast KPI card contents."""
    whisper_txt = f"Whisper vs Cons: {pred.whisper_delta:+.1f}k" if pred.whisper_delta is not None else "No active consensus"
    return html.Div([
        html.H3(f"{pred.point_forecast:+.1f}k", className="text-info mb-0 fw-bold"),
        html.Small(f"80% CI: [{pred.ci_80_lower:+.1f}k, {pred.ci_80_upper:+.1f}k] | SE: {pred.standard_error:.1f}k", className="text-light d-block"),
        html.Small(whisper_txt, className="text-muted"),
    ])


def _build_regime_badge_content(linkage: InflationLaborLinkage) -> html.Div:
    """Render inflation-labor linkage badge and Beveridge ratio telemetry."""
    color_map = {"Stagflationary": "danger", "Reflationary": "warning", "Goldilocks": "success", "Disinflationary": "info"}
    badge_color = color_map.get(linkage.inflation_regime, "secondary")
    rw_txt = f"{linkage.real_wage_growth:+.2f}%" if not np.isnan(linkage.real_wage_growth) else "N/A"
    vu_txt = f"{linkage.beveridge_ratio_vu:.2f}" if not np.isnan(linkage.beveridge_ratio_vu) else "N/A"
    return html.Div([
        dbc.Badge(f"{linkage.inflation_regime} Regime", color=badge_color, className="fs-6 mb-1"),
        html.Small(f"Beveridge V/U: {vu_txt} | Real Wage: {rw_txt}", className="text-light d-block"),
        html.Small(f"Consensus IQR: {linkage.consensus_dispersion_iqr:.1f}k", className="text-muted"),
    ])


def _build_mse_card(summary: NFPValidationSummary) -> html.Div:
    """Render out-of-sample MSE, RMSE, MAE, Diebold-Mariano, and CSCV PBO audit card."""
    cons_txt = f" | Cons MSE: {summary.mse_consensus:.1f}" if summary.mse_consensus is not None else ""
    return html.Div([
        html.Div([
            html.Span(f"MSE: {summary.mse_model:.1f} ", className="fw-bold text-light me-2"),
            html.Span(f"RMSE: {summary.rmse_model:.1f}k ", className="text-info me-2"),
            html.Span(f"MAE: {summary.mae_model:.1f}k ", className="text-secondary me-2"),
            html.Span(f"(Naive MSE: {summary.mse_naive:.1f}{cons_txt})", className="text-muted small"),
        ]),
        html.Small(f"DM Stat: {summary.diebold_mariano_stat:.2f} (p={summary.diebold_mariano_pvalue:.3f}) | Hit: {summary.hit_rate_direction*100:.0f}%", className="text-light d-block"),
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
                dbc.Col([html.Small("TARGET PRINT", className="text-muted d-block"), html.Span(f"{t_dt.strftime('%b %Y')} ({regime_label}, n={n_train})", className="text-info fw-bold")], md=3),
                dbc.Col([html.Small("BLS SURVEY REF WEEK", className="text-muted d-block"), html.Span(f"{(ref_sat - timedelta(days=6)).isoformat()} to {ref_sat.isoformat()}", className="text-light")], md=3),
                dbc.Col([html.Small("OFFICIAL BLS RELEASE", className="text-muted d-block"), html.Span(f"{rel_dt.isoformat()} 08:30 ET", className="text-warning fw-bold")], md=2),
                dbc.Col([html.Small("LAST PRINT / 6M AVG", className="text-muted d-block"), html.Span(f"{last_print_txt} | 6M: {avg_6m_txt}", className="text-light")], md=2),
                dbc.Col([html.Small("FEED STATUS", className="text-muted d-block"), dbc.Badge(" | ".join(pending) if pending else "All Feeds Live", color="warning" if pending else "success", className="text-wrap")], md=2),
            ], className="g-2 align-items-center")
        ),
        className="bg-dark border-info",
    )


def _format_matrix_row(label: str, pred: NFPPredictionOutput, summary: NFPValidationSummary, is_active: bool = False) -> html.Tr:
    """Format one model or cross-regime row for the cross-model comparison table."""
    naive_rmse = float(np.sqrt(max(summary.mse_naive, 0.0)))
    badge = dbc.Badge("Active", color="info", className="ms-1") if is_active else None
    return html.Tr(
        [
            html.Td([label, badge] if badge else label, className="fw-bold" if is_active else ""),
            html.Td(f"{pred.point_forecast:+.1f}k", className="text-info fw-bold"),
            html.Td(f"{pred.forecast_goods:+.1f} / {pred.forecast_services:+.1f} / {pred.forecast_gov:+.1f}"),
            html.Td(f"[{pred.ci_80_lower:+.1f}, {pred.ci_80_upper:+.1f}]"),
            html.Td(f"{summary.rmse_model:.1f}k ({naive_rmse:.1f}k)"),
            html.Td(f"{summary.diebold_mariano_stat:.2f} ({summary.diebold_mariano_pvalue:.3f})"),
            html.Td(f"{summary.coverage_80_pct*100:.0f}%"),
            html.Td(f"{summary.pbo_probability*100:.1f}%"),
        ],
        className="table-active" if is_active else "",
    )


def _build_model_matrix_table(rows: List[Tuple[str, NFPPredictionOutput, NFPValidationSummary, bool]]) -> dbc.Table:
    """Render dark comparison table across all 4 models and alternate regime ensemble."""
    header = html.Thead(html.Tr([html.Th("Model / Regime"), html.Th("Forecast"), html.Th("Goods / Srv / Gov"), html.Th("80% CI"), html.Th("OOS RMSE (Naive)"), html.Th("DM Stat (p)"), html.Th("80% Cov"), html.Th("CSCV PBO")]))
    body = html.Tbody([_format_matrix_row(lbl, p, s, act) for lbl, p, s, act in rows])
    return dbc.Table([header, body], bordered=True, color="dark", hover=True, responsive=True, size="sm", className="mb-0 small")


def _build_inputs_telemetry_table(raw_df: pd.DataFrame, target_ts: pd.Timestamp, pred: NFPPredictionOutput, linkage: InflationLaborLinkage) -> dbc.Table:
    """Render dark table of live PIT inputs, lag rules, and marginal k attributions."""
    rows: List[html.Tr] = []
    for col, label, lag_rule, fmt in _INPUT_SPECS:
        raw_val = _extract_raw_cell(raw_df, target_ts, col)
        val_txt = fmt.format(raw_val) if raw_val is not None else "Pending/N/A"
        attr = pred.feature_attributions.get(col)
        attr_txt = f"{attr:+.1f}k" if attr is not None else "0.0k"
        rows.append(html.Tr([html.Td(label), html.Td(val_txt, className="text-warning" if raw_val is None else "text-light"), html.Td(lag_rule), html.Td(attr_txt, className="text-info")]))

    rw_txt = f"{linkage.real_wage_growth:+.2f}%" if not np.isnan(linkage.real_wage_growth) else "Pending/N/A"
    rows.append(html.Tr([html.Td("Real Wage (AHE - CPI)"), html.Td(rw_txt, className="text-light"), html.Td("T-1"), html.Td("Macro Linkage", className="text-muted")]))
    header = html.Thead(html.Tr([html.Th("Input Series"), html.Th("Value"), html.Th("PIT Lag"), html.Th("Attribution (k)")]))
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


def _execute_nowcast_pipeline(model_type: str, regime_window: str = "post_covid", use_cache: bool = True) -> Tuple[Any, ...]:
    """Run live macro ingestion, regime scoping, cross-model validation, and nowcast."""
    end_dt = date.today()
    start_dt = date(2015, 1, 1) if regime_window == "full_2015" else date(max(2015, end_dt.year - 10), 1, 1)
    raw_df = fetch_nfp_macro_features(start_dt, end_dt) if use_cache else fetch_nfp_macro_features(start_dt, end_dt, use_cache=False)
    if raw_df is None or raw_df.empty or "actual_nfp_first_print" not in raw_df.columns:
        return _unavailable_response("Macro NFP dataset returned empty.")

    scoped_df, regime_label = _filter_regime_window(raw_df, regime_window, end_dt)
    bundle = _prepare_regime_bundle(scoped_df)
    if bundle is None:
        return _unavailable_response("Insufficient historical NFP observations (< 16 months).")

    summary, pred, model = _run_model_on_bundle(bundle, model_type)
    pred_row, target_ts = bundle["pred_row"], bundle["target_ts"]
    events = [{"indicator": c, "value": float(pred_row.iloc[0][c]), "date": pred.target_date} for c in ("claims_ref_week", "philly_fed_emp", "adp_change") if c in pred_row.columns]
    timeline = model.compute_news_timeline(events)
    linkage = _compute_inflation_linkage(raw_df, as_of_ts=target_ts, use_cache=use_cache)
    matrix_rows = _build_matrix_rows(raw_df, bundle, model_type, summary, pred, regime_window, regime_label, end_dt)

    return (
        None,
        _build_release_banner(raw_df, target_ts, regime_label, len(bundle["X_val"])),
        _build_kpi_card_content(pred),
        _build_regime_badge_content(linkage),
        _build_fan_chart(summary.historical_forecasts, pred),
        _build_sectoral_chart(pred),
        _build_news_timeline_chart(pred, timeline),
        _build_mse_card(summary),
        _build_model_matrix_table(matrix_rows),
        _build_inputs_telemetry_table(raw_df, target_ts, pred, linkage),
    )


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
    State("nfp-model-type-select", "value"),
    State("nfp-regime-select", "value"),
    State("nfp-force-refresh-check", "value"),
    prevent_initial_call=True,
)
def update_nfp_nowcast(
    n_clicks: int,
    model_type: str,
    regime_window: str = "post_covid",
    refresh_vals: Optional[List[str]] = None,
) -> Tuple[Any, ...]:
    """Execute NFP nowcast pipeline upon manual trigger with zero-mock fallback guard."""
    try:
        use_cache = not bool(refresh_vals and "refresh" in refresh_vals)
        return _execute_nowcast_pipeline(model_type or "ensemble", regime_window or "post_covid", use_cache=use_cache)
    except Exception as exc:
        logger.exception("Error executing NFP nowcast callback: %s", exc)
        return _unavailable_response(f"Engine failure: {exc}")

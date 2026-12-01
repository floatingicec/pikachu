"""nfp_nowcast_tab.py — Institutional NFP Nowcasting & Calibration Tearsheet Tab.

Provides interactive Plotly Dash UI for:
- Real-time Nonfarm Payrolls (NFP) point nowcast with calibrated 80% confidence corridor
- Bottom-up 3-sector composition (Goods, Private Services, Government)
- Ragged-edge news revision attribution timeline (Claims -> Surveys -> ADP -> NFP)
- Anti-overfitting walk-forward validation metrics (MSE, RMSE, MAE, Diebold-Mariano, CSCV PBO)
- Inflation-labor transmission regime badge & Beveridge V/U curve telemetry
Strictly Zero-Mock compliant: cold layout avoids live network calls and missing series
render explicit DataStatus.UNAVAILABLE alerts.
"""

from __future__ import annotations

from datetime import date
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
from src.data.macro_nfp_fetcher import fetch_fred_series, fetch_nfp_macro_features

logger = logging.getLogger(__name__)

_MODEL_OPTIONS = [
    {"label": "Dual-Track Ensemble (ElasticNet + Sectoral)", "value": "ensemble"},
    {"label": "Top-Down ElasticNet Shrinkage", "value": "elastic_net"},
    {"label": "Dynamic Factor Model (3-Factor PCA)", "value": "dfm"},
    {"label": "Bottom-Up 3-Sector Sum", "value": "sectoral_bottom_up"},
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
        annotations=[
            dict(
                text=subtitle,
                xref="paper",
                yref="paper",
                showarrow=False,
                font=dict(size=13, color="#94a3b8"),
            )
        ],
    )
    return fig


def _build_header_controls() -> dbc.Row:
    """Render top control bar with model selector and run trigger button."""
    return dbc.Row(
        [
            dbc.Col(
                [
                    html.H4("NFP Nowcasting & Walk-Forward Calibration", className="mb-1 text-light"),
                    html.Small(
                        "Point-in-time BLS reference-week claims, ADP, regional Feds, & CSCV anti-overfitting audit",
                        className="text-muted",
                    ),
                ],
                md=6,
            ),
            dbc.Col(
                dcc.Dropdown(
                    id="nfp-model-type-select",
                    options=_MODEL_OPTIONS,
                    value="ensemble",
                    clearable=False,
                    className="text-dark",
                ),
                md=4,
            ),
            dbc.Col(
                dbc.Button(
                    "Run Nowcast",
                    id="nfp-nowcast-refresh-btn",
                    color="primary",
                    className="w-100 fw-bold",
                ),
                md=2,
            ),
        ],
        className="align-items-center mb-3",
    )


def _kpi_card(title: str, component_id: str, default_child: Any) -> dbc.Col:
    """Create a dark-themed KPI summary card column."""
    return dbc.Col(
        dbc.Card(
            dbc.CardBody(
                [
                    html.Small(title, className="text-muted fw-bold"),
                    html.Div(id=component_id, children=default_child),
                ]
            ),
            className="bg-dark border-secondary h-100",
        ),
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
    return dbc.Col(
        dbc.Card(
            dbc.CardBody(dcc.Graph(id=graph_id, figure=_empty_fig(title))),
            className="bg-dark border-secondary",
        ),
        md=md,
    )


def render_nfp_nowcast_layout() -> html.Div:
    """Render NFP Nowcasting & Calibration Tearsheet layout fast without blocking network calls."""
    return html.Div(
        [
            _build_header_controls(),
            html.Div(id="nfp-status-alert"),
            _build_kpi_row(),
            dbc.Row(
                [
                    _graph_card("nfp-fan-chart", "Out-of-Sample Walk-Forward & 80% Fan Chart", 7),
                    _graph_card("nfp-sectoral-breakdown", "Bottom-Up 3-Sector Decomposition", 5),
                ],
                className="mb-3 g-3",
            ),
            dbc.Row(
                _graph_card("nfp-news-timeline", "Ragged-Edge News Revisions & Feature Attributions", 12)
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
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=hist_df["ci_80_lower"],
                mode="lines",
                fill="tonexty",
                fillcolor="rgba(56, 189, 248, 0.2)",
                line=dict(width=0),
                name="80% Calibrated Corridor",
            )
        )
        fig.add_trace(go.Scatter(x=dates, y=hist_df["actual"], mode="lines+markers", name="Actual NFP (k)", line=dict(color="#f8fafc", width=2)))
        fig.add_trace(go.Scatter(x=dates, y=hist_df["point_forecast"], mode="lines", name="Walk-Forward Model", line=dict(color="#38bdf8", dash="dash")))

    fig.add_trace(
        go.Scatter(
            x=[pd.Timestamp(pred.target_date)],
            y=[pred.point_forecast],
            mode="markers",
            marker=dict(size=11, color="#22c55e", symbol="star"),
            error_y=dict(
                type="data",
                symmetric=False,
                array=[pred.ci_80_upper - pred.point_forecast],
                arrayminus=[pred.point_forecast - pred.ci_80_lower],
                color="#22c55e",
            ),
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

    fig = go.Figure(
        data=[
            go.Bar(
                x=sectors,
                y=vals,
                marker_color=colors,
                text=[f"{v:+.1f}k" for v in vals],
                textposition="auto",
            )
        ]
    )
    fig.update_layout(
        title="Sectoral Bottom-Up Payroll Decomposition (k)",
        template="plotly_dark",
        height=340,
        margin=dict(l=35, r=20, t=45, b=35),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def _build_news_timeline_chart(
    pred: NFPPredictionOutput, timeline: List[Dict[str, Any]]
) -> go.Figure:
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

    fig.update_layout(
        template="plotly_dark",
        height=300,
        margin=dict(l=35, r=20, t=45, b=35),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def _build_kpi_card_content(pred: NFPPredictionOutput) -> html.Div:
    """Render formatted point forecast KPI card contents."""
    whisper_txt = f"Whisper vs Cons: {pred.whisper_delta:+.1f}k" if pred.whisper_delta is not None else "No active consensus"
    return html.Div(
        [
            html.H3(f"{pred.point_forecast:+.1f}k", className="text-info mb-0 fw-bold"),
            html.Small(f"80% CI: [{pred.ci_80_lower:+.1f}k, {pred.ci_80_upper:+.1f}k] | SE: {pred.standard_error:.1f}k", className="text-light d-block"),
            html.Small(whisper_txt, className="text-muted"),
        ]
    )


def _build_regime_badge_content(linkage: InflationLaborLinkage) -> html.Div:
    """Render inflation-labor linkage badge and Beveridge ratio telemetry."""
    color_map = {
        "Stagflationary": "danger",
        "Reflationary": "warning",
        "Goldilocks": "success",
        "Disinflationary": "info",
    }
    badge_color = color_map.get(linkage.inflation_regime, "secondary")
    rw_txt = f"{linkage.real_wage_growth:+.2f}%" if not np.isnan(linkage.real_wage_growth) else "N/A"
    vu_txt = f"{linkage.beveridge_ratio_vu:.2f}" if not np.isnan(linkage.beveridge_ratio_vu) else "N/A"
    return html.Div(
        [
            dbc.Badge(f"{linkage.inflation_regime} Regime", color=badge_color, className="fs-6 mb-1"),
            html.Small(f"Beveridge V/U: {vu_txt} | Real Wage: {rw_txt}", className="text-light d-block"),
            html.Small(f"Consensus IQR: {linkage.consensus_dispersion_iqr:.1f}k", className="text-muted"),
        ]
    )


def _build_mse_card(summary: NFPValidationSummary) -> html.Div:
    """Render out-of-sample MSE, RMSE, MAE, Diebold-Mariano, and CSCV PBO audit card."""
    cons_txt = f" | Cons MSE: {summary.mse_consensus:.1f}" if summary.mse_consensus is not None else ""
    return html.Div(
        [
            html.Div(
                [
                    html.Span(f"MSE: {summary.mse_model:.1f} ", className="fw-bold text-light me-2"),
                    html.Span(f"RMSE: {summary.rmse_model:.1f}k ", className="text-info me-2"),
                    html.Span(f"MAE: {summary.mae_model:.1f}k ", className="text-secondary me-2"),
                    html.Span(f"(Naive MSE: {summary.mse_naive:.1f}{cons_txt})", className="text-muted small"),
                ]
            ),
            html.Small(
                f"DM Stat: {summary.diebold_mariano_stat:.2f} (p={summary.diebold_mariano_pvalue:.3f}) | Hit: {summary.hit_rate_direction*100:.0f}%",
                className="text-light d-block",
            ),
            html.Small(
                f"80% Cov: {summary.coverage_80_pct*100:.0f}% | CSCV PBO: {summary.pbo_probability*100:.1f}%",
                className="text-warning",
            ),
        ]
    )


def _unavailable_response(reason: str) -> Tuple[Any, ...]:
    """Return explicit DataStatus.UNAVAILABLE alert and clean placeholder figures."""
    alert = dbc.Alert(f"DataStatus.{DataStatus.UNAVAILABLE.value}: {reason}", color="warning", className="mb-3")
    return (
        alert,
        html.H4("Unavailable", className="text-warning mb-0"),
        dbc.Badge("UNAVAILABLE", color="warning"),
        _empty_fig("Out-of-Sample Walk-Forward & 80% Fan Chart", reason),
        _empty_fig("Bottom-Up 3-Sector Decomposition", reason),
        _empty_fig("Ragged-Edge News Revisions & Feature Attributions", reason),
        html.Small(reason, className="text-warning"),
    )


def _extract_sector_targets(
    parsed: NFPParsedFeatures, valid_mask: pd.Series
) -> Optional[Dict[str, pd.Series]]:
    """Extract clean sectoral targets only if all 3 sectors are fully populated without NaNs."""
    goods = parsed.target_goods.loc[valid_mask]
    services = parsed.target_services.loc[valid_mask]
    gov = parsed.target_gov.loc[valid_mask]
    if goods.empty or services.empty or gov.empty:
        return None
    if not (goods.notna().all() and services.notna().all() and gov.notna().all()):
        return None
    return {"goods": goods, "services": services, "gov": gov}


def _extract_consensus_series(
    raw_df: pd.DataFrame, valid_mask: pd.Series
) -> Optional[pd.Series]:
    """Safely extract numeric consensus series or None if missing/all-NaN."""
    if "consensus_median" not in raw_df.columns:
        return None
    cons_s = pd.to_numeric(raw_df.loc[valid_mask, "consensus_median"], errors="coerce")
    return cons_s if cons_s.notna().sum() > 0 else None


def _compute_inflation_linkage(
    raw_df: pd.DataFrame, as_of_ts: Optional[pd.Timestamp] = None
) -> InflationLaborLinkage:
    """Compute genuine inflation-labor linkage from CPI, AHE wages, TIPS breakevens, and JOLTS V/U."""
    target_ts = as_of_ts if as_of_ts is not None else (pd.Timestamp(raw_df.index[-1]) if not raw_df.empty else None)
    scoped_df = raw_df.loc[:target_ts] if (target_ts is not None and not raw_df.empty) else raw_df
    cpi_s = pd.to_numeric(scoped_df["cpi_core_mom"], errors="coerce").dropna() if "cpi_core_mom" in scoped_df.columns else pd.Series(dtype=float)
    be_s = pd.to_numeric(scoped_df["breakeven_10y"], errors="coerce").dropna() if "breakeven_10y" in scoped_df.columns else pd.Series(dtype=float)
    ppi_s = pd.to_numeric(scoped_df["ppi_mom"], errors="coerce").dropna() if "ppi_mom" in scoped_df.columns else pd.Series(dtype=float)

    if "wages_mom" in scoped_df.columns:
        wages_s = pd.to_numeric(scoped_df["wages_mom"], errors="coerce").dropna()
    else:
        ahe = fetch_fred_series("CES0500000003")
        wages_mom = (ahe.pct_change() * 100.0).dropna() if ahe is not None and not ahe.empty else pd.Series(dtype=float)
        if not wages_mom.empty and target_ts is not None:
            wages_mom = wages_mom.loc[: target_ts - pd.DateOffset(months=1)]
        wages_s = wages_mom

    jolts_s: Optional[pd.Series] = None
    unemp_s: Optional[pd.Series] = None
    if "beveridge_ratio_vu" in scoped_df.columns:
        vu_valid = pd.to_numeric(scoped_df["beveridge_ratio_vu"], errors="coerce").dropna()
        if not vu_valid.empty:
            jolts_s, unemp_s = vu_valid, pd.Series(1.0, index=vu_valid.index)
    if jolts_s is None:
        j_raw, u_raw = fetch_fred_series("JTSJOL"), fetch_fred_series("UNEMPLOY")
        if j_raw is not None and not j_raw.empty and u_raw is not None and not u_raw.empty:
            if target_ts is not None:
                prior_2m = target_ts - pd.DateOffset(months=2)
                j_raw, u_raw = j_raw.loc[:prior_2m], u_raw.loc[:prior_2m]
            if not j_raw.empty and not u_raw.empty:
                jolts_s, unemp_s = j_raw, u_raw

    return evaluate_inflation_labor_linkage(
        cpi_s, wages_s, be_s, jolts_series=jolts_s, unemp_series=unemp_s, ppi_series=ppi_s
    )


def _extract_target_consensus(raw_df: pd.DataFrame, target_ts: pd.Timestamp) -> Optional[float]:
    """Extract numeric consensus median for a specific target timestamp if available."""
    if "consensus_median" not in raw_df.columns or target_ts not in raw_df.index:
        return None
    raw_c = pd.to_numeric(raw_df.loc[target_ts, "consensus_median"], errors="coerce")
    if isinstance(raw_c, pd.Series):
        raw_c = raw_c.iloc[0]
    return float(raw_c) if pd.notna(raw_c) else None


def _execute_nowcast_pipeline(model_type: str) -> Tuple[Any, ...]:
    """Run live macro ingestion, transformation, walk-forward validation, and nowcast."""
    end_dt = date.today()
    start_dt = date(max(2015, end_dt.year - 10), 1, 1)
    raw_df = fetch_nfp_macro_features(start_dt, end_dt)

    if raw_df is None or raw_df.empty or "actual_nfp_first_print" not in raw_df.columns:
        return _unavailable_response("Macro NFP dataset returned empty.")

    parsed: NFPParsedFeatures = NFPFeatureTransformer().parse_dataset(raw_df)
    valid_mask = parsed.target_total.notna()
    if int(valid_mask.sum()) < 16:
        return _unavailable_response("Insufficient historical NFP observations (< 16 months).")

    X_val = parsed.feature_matrix.loc[valid_mask]
    y_val = parsed.target_total.loc[valid_mask]
    sec_targets = _extract_sector_targets(parsed, valid_mask)
    cons_s = _extract_consensus_series(raw_df, valid_mask)
    min_tr = min(48, max(8, int(len(X_val) * 0.55)))

    summary = run_walk_forward_nfp_validation(X_val, y_val, min_train_months=min_tr, model_type=model_type, consensus=cons_s, sector_targets=sec_targets)
    model = NFPPredictorModel(model_type=model_type).fit(X_val, y_val, sector_targets=sec_targets)

    last_valid = parsed.feature_matrix.index[valid_mask][-1]
    unreleased = parsed.feature_matrix.loc[(~valid_mask) & (parsed.feature_matrix.index > last_valid)]
    pred_row = unreleased.iloc[0:1] if not unreleased.empty else parsed.feature_matrix.iloc[-1:]
    target_ts = pd.Timestamp(pred_row.index[0])

    latest_cons = _extract_target_consensus(raw_df, target_ts)
    pred = model.predict(pred_row, consensus_median=latest_cons)
    events = [
        {"indicator": c, "value": float(pred_row.iloc[0][c]), "date": pred.target_date}
        for c in ["claims_ref_week", "philly_fed_emp", "adp_change"]
        if c in pred_row.columns
    ]
    timeline = model.compute_news_timeline(events)
    linkage = _compute_inflation_linkage(raw_df, as_of_ts=target_ts)

    return (
        None,
        _build_kpi_card_content(pred),
        _build_regime_badge_content(linkage),
        _build_fan_chart(summary.historical_forecasts, pred),
        _build_sectoral_chart(pred),
        _build_news_timeline_chart(pred, timeline),
        _build_mse_card(summary),
    )


@app.callback(
    [
        Output("nfp-status-alert", "children"),
        Output("nfp-point-forecast-kpi", "children"),
        Output("nfp-inflation-regime-badge", "children"),
        Output("nfp-fan-chart", "figure"),
        Output("nfp-sectoral-breakdown", "figure"),
        Output("nfp-news-timeline", "figure"),
        Output("nfp-mse-tracking-card", "children"),
    ],
    Input("nfp-nowcast-refresh-btn", "n_clicks"),
    State("nfp-model-type-select", "value"),
    prevent_initial_call=True,
)
def update_nfp_nowcast(n_clicks: int, model_type: str) -> Tuple[Any, ...]:
    """Execute NFP nowcast pipeline upon manual trigger with zero-mock fallback guard."""
    try:
        return _execute_nowcast_pipeline(model_type or "ensemble")
    except Exception as exc:
        logger.exception("Error executing NFP nowcast callback: %s", exc)
        return _unavailable_response(f"Engine failure: {exc}")

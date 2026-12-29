"""
Singapore Rates & SORA Term Structure Dashboard Tab.
Pikachu institutional module for piecewise forward-sliced SORA OIS curves,
S$NEER basket yield comparison, cross-currency basis (XCCY), and multi-factor
SGD liquidity stress analytics with direct MAS website data provenance.
"""

from __future__ import annotations
import datetime
import logging
from typing import Dict, Any, List, Optional

import numpy as np
import pandas as pd
from dash import html, dcc, dash_table, Input, Output, State, callback_context
import dash_bootstrap_components as dbc
import plotly.graph_objects as go

from src.dash_app.app import app
from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.rates_desk_chrome import (
    DataStatus,
    render_rates_provenance_bar,
    stage_rates_trade_idea,
)
from src.pricing.rates.singapore_rates_engine import SingaporeRatesEngine
from src.analytics.engines.currency_basket_engine import SGD_NEER_WEIGHTS

logger = logging.getLogger(__name__)

PRESET_BASKET_WEIGHTS: Dict[str, Dict[str, float]] = {
    "default": dict(SGD_NEER_WEIGHTS),
    "g10": {"USD": 0.45, "EUR": 0.25, "JPY": 0.15, "GBP": 0.10, "AUD": 0.05},
    "asia_em": {"CNH": 0.35, "MYR": 0.25, "KRW": 0.15, "TWD": 0.15, "THB": 0.05, "INR": 0.05},
}

PRESET_WORKBENCH_CONFIG: Dict[str, Dict[str, str]] = {
    "default": {
        "curve_a": "SGD-OIS",
        "curve_b": "USD-OIS",
        "fly_curve": "SGD-OIS",
        "fly_t1": "2Y",
        "fly_t2": "5Y",
        "fly_t3": "10Y",
        "leg1_action": "RECEIVE",
        "leg1_curve": "SGD-OIS",
        "leg1_tenor": "5Y",
        "leg2_action": "PAY",
        "leg2_curve": "USD-OIS",
        "leg2_tenor": "5Y",
    },
    "g10": {
        "curve_a": "SGD-OIS",
        "curve_b": "EUR-OIS",
        "fly_curve": "USD-OIS",
        "fly_t1": "2Y",
        "fly_t2": "5Y",
        "fly_t3": "10Y",
        "leg1_action": "RECEIVE",
        "leg1_curve": "SGD-OIS",
        "leg1_tenor": "10Y",
        "leg2_action": "PAY",
        "leg2_curve": "EUR-OIS",
        "leg2_tenor": "10Y",
    },
    "asia_em": {
        "curve_a": "SGD-OIS",
        "curve_b": "MYR-OFFSHORE",
        "fly_curve": "MYR-OFFSHORE",
        "fly_t1": "1Y",
        "fly_t2": "3Y",
        "fly_t3": "7Y",
        "leg1_action": "PAY",
        "leg1_curve": "SGD-OIS",
        "leg1_tenor": "3Y",
        "leg2_action": "RECEIVE",
        "leg2_curve": "MYR-OFFSHORE",
        "leg2_tenor": "3Y",
    },
}


def _build_sg_provenance_bar(liq: Optional[Dict[str, Any]] = None) -> html.Div:
    """Build standardized provenance bar reflecting MAS feed availability."""
    liq_map = liq if isinstance(liq, dict) else {}
    unavail = [str(f) for f in (liq_map.get("unavailable_feeds") or []) if f]
    if not liq_map:
        status = DataStatus.UNAVAILABLE
    elif unavail or str(liq_map.get("data_status", "")).upper() == "DEGRADED":
        status = DataStatus.DEGRADED
    else:
        status = DataStatus.VALID
    return render_rates_provenance_bar(
        status=status,
        as_of_date=liq_map.get("as_of_date") or datetime.date.today().isoformat(),
        source="SingaporeRatesEngine / Unified DAO (MAS SORA & Curves)",
        snapshot_id="SGD-SORA-DESK",
        missing_feeds=unavail or None,
    )


def _add_unavailable_annotation(fig: go.Figure, message: str, yaxis_title: str) -> go.Figure:
    """Render an explicit empty-state UNAVAILABLE annotation without fabricating bars."""
    fig.add_annotation(
        text=message,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        xanchor="center",
        yanchor="middle",
        align="center",
        showarrow=False,
        font=dict(size=11, color="#b45309"),
    )
    fig.update_layout(
        margin=dict(l=20, r=20, t=20, b=20),
        xaxis=dict(visible=False),
        yaxis=dict(visible=False, title=yaxis_title),
        template="plotly_white",
    )
    return fig


def _build_kpi_cards(
    sora_tenors: Dict[str, float],
    df: Optional[pd.DataFrame] = None,
    liq: Optional[Dict[str, Any]] = None,
) -> dbc.Row:
    """Build dynamic top KPI cards computed from loaded SORA / MAS curve data."""
    liq = liq or {}
    sora_on_val = sora_tenors.get("ON", sora_tenors.get("1W", sora_tenors.get("1M", liq.get("sora_on_pct"))))
    sora_1y_val = sora_tenors.get("1Y", sora_tenors.get("12M", liq.get("sora_1y_pct")))
    sora_on_str = f"{float(sora_on_val):.3f}%" if sora_on_val is not None else "--"
    sora_1y_str = f"{float(sora_1y_val):.3f}%" if sora_1y_val is not None else "--"

    slice_1y1y = None
    if df is not None and isinstance(df, pd.DataFrame) and not df.empty and "slice_label" in df.columns:
        matching = df[df["slice_label"] == "1y1y"]
        if not matching.empty:
            slice_1y1y = matching.iloc[0]

    def _fmt_pct(val: Any) -> str:
        try:
            f = float(val)
            return f"{f:.3f}%" if np.isfinite(f) else "--"
        except (TypeError, ValueError):
            return "--"

    def _fmt_bps(val: Any) -> str:
        try:
            f = float(val)
            return f"{f:+.1f} bps" if np.isfinite(f) else "--"
        except (TypeError, ValueError):
            return "--"

    sora_1y1y = _fmt_pct(slice_1y1y["sora_yield_pct"]) if slice_1y1y is not None else "--"
    implied_1y1y = (
        _fmt_pct(slice_1y1y["implied_sgd_yield_pct"])
        if (slice_1y1y is not None and "implied_sgd_yield_pct" in slice_1y1y.index)
        else "--"
    )
    basket_1y1y = _fmt_pct(slice_1y1y["basket_yield_pct"]) if slice_1y1y is not None else "--"
    spread_1y1y = _fmt_bps(slice_1y1y["spread_bps"]) if slice_1y1y is not None else "--"

    return dbc.Row(
        className="g-2",
        children=[
            dbc.Col(
                dbc.Card(
                    className="py-2 px-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("SORA Overnight Fixing", className="text-muted"),
                        html.H5(sora_on_str, className="mb-0 fw-bold text-dark"),
                    ],
                ),
                width=2,
            ),
            dbc.Col(
                dbc.Card(
                    className="py-2 px-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("1Y SORA Par Rate", className="text-muted"),
                        html.H5(sora_1y_str, className="mb-0 fw-bold text-primary"),
                    ],
                ),
                width=2,
            ),
            dbc.Col(
                dbc.Card(
                    className="py-2 px-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("1y1y SORA Fwd", className="text-muted"),
                        html.H5(sora_1y1y, className="mb-0 fw-bold text-dark"),
                    ],
                ),
                width=2,
            ),
            dbc.Col(
                dbc.Card(
                    className="py-2 px-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("1y1y Implied SGD", className="text-muted"),
                        html.H5(implied_1y1y, className="mb-0 fw-bold", style={"color": "#fd7e14"}),
                    ],
                ),
                width=2,
            ),
            dbc.Col(
                dbc.Card(
                    className="py-2 px-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("1y1y Basket Yield", className="text-muted"),
                        html.H5(basket_1y1y, className="mb-0 fw-bold text-info"),
                    ],
                ),
                width=2,
            ),
            dbc.Col(
                dbc.Card(
                    className="py-2 px-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("1y1y Spread (Bkt - SORA)", className="text-muted"),
                        html.H5(spread_1y1y, className="mb-0 fw-bold text-success"),
                    ],
                ),
                width=2,
            ),
        ],
    )


def layout() -> html.Div:
    """Build the Singapore Rates and SORA Basket dashboard layout."""
    today_str = datetime.date.today().strftime("%Y-%m-%d")
    empty_fig = go.Figure()
    init_comp_table_data: List[Dict[str, Any]] = []
    init_compounded_data: List[Dict[str, Any]] = []
    init_liq_banner: Any = html.Div()
    init_fig1 = init_fig2 = init_fig_comp = init_fig3 = init_fig4 = empty_fig
    init_liq: Optional[Dict[str, Any]] = None
    try:
        (
            init_kpis,
            init_liq_banner,
            init_comp_table_data,
            init_fig1,
            init_fig2,
            init_fig_comp,
            init_compounded_data,
            init_fig3,
            init_fig4,
        ) = update_singapore_rates_tab(None, "swaps", today_str, SGD_NEER_WEIGHTS)
        try:
            init_liq = SingaporeRatesEngine.compute_sgd_liquidity_gauge(as_of_date=datetime.date.today())
        except Exception:
            init_liq = None
    except Exception as exc:
        logger.debug("Initial Singapore rates pre-render degraded: %s", exc)
        try:
            _, init_sora_tenors = SingaporeRatesEngine.get_latest_sora_curve()
            init_kpis = _build_kpi_cards(init_sora_tenors)
        except Exception:
            init_kpis = html.Div()

    init_sgd_5y = 2.000
    init_usd_5y = 4.030
    try:
        _, sora_c = SingaporeRatesEngine.get_latest_sora_curve()
        usd_c = SingaporeRatesEngine.get_curve_by_key("USD-OIS") or SingaporeRatesEngine.get_curve_by_key("USD-IRS") or {}
        if sora_c.get("5Y") is not None:
            init_sgd_5y = round(float(sora_c["5Y"]), 3)
        if usd_c.get("5Y") is not None:
            init_usd_5y = round(float(usd_c["5Y"]), 3)
    except Exception:
        pass


    return html.Div(
        className="p-3",
        children=[
            # Hidden session store for custom basket weights
            dcc.Store(id="sg-rates-weights-store", data=SGD_NEER_WEIGHTS, storage_type="session"),

            # 1. Header Banner with Official MAS Data Provenance
            dbc.Card(
                className="mb-3 border-0 shadow-sm",
                style={"backgroundColor": "#1a1f2c", "color": "#f8f9fa"},
                children=dbc.CardBody(
                    className="py-3 px-4",
                    children=[
                        dbc.Row(
                            className="align-items-center justify-content-between",
                            children=[
                                dbc.Col(
                                    children=[
                                        html.H4(
                                            "🇸🇬 Singapore Rates, SORA Term Structure & S$NEER Basket Analytics",
                                            className="mb-1 fw-bold text-white",
                                        ),
                                        html.P(
                                            "Piecewise forward-sliced SORA OIS yields vs. trade-weighted currency basket, Cross-Currency Basis (XCCY), and multi-factor SGD liquidity tracking.",
                                            className="mb-0 text-muted small",
                                        ),
                                    ],
                                    width="auto",
                                ),
                                dbc.Col(
                                    className="text-end",
                                    children=[
                                        html.Span("🏛️ MAS Official Sources: ", className="small text-muted me-2"),
                                        dbc.Badge(
                                            "MAS SORA Benchmark Portal",
                                            href="https://www.mas.gov.sg/bonds-and-bills/sora",
                                            target="_blank",
                                            color="info",
                                            className="me-2 text-decoration-none",
                                        ),
                                        dbc.Badge(
                                            "MAS S$NEER Framework",
                                            href="https://www.mas.gov.sg/monetary-policy/singapores-monetary-policy-framework",
                                            target="_blank",
                                            color="primary",
                                            className="me-2 text-decoration-none",
                                        ),
                                        dbc.Badge(
                                            "MAS SGS & Bills Portal",
                                            href="https://eservices.mas.gov.sg/statistics/masapi.html",
                                            target="_blank",
                                            color="secondary",
                                            className="text-decoration-none",
                                        ),
                                    ],
                                    width="auto",
                                ),
                            ],
                        )
                    ],
                ),
            ),

            # 2. Control Bar (Date, Yield Mode, Preset, Recalculate)
            _build_sg_provenance_bar(init_liq),
            dbc.Card(
                className="mb-3 shadow-sm",
                children=dbc.CardBody(
                    className="py-2 px-3",
                    children=dbc.Row(
                        className="align-items-center g-2",
                        children=[
                            dbc.Col(
                                children=[
                                    dbc.Label("As-Of Date", className="small fw-bold mb-0 text-muted"),
                                    dcc.DatePickerSingle(
                                        id="sg-rates-date-picker",
                                        date=today_str,
                                        display_format="YYYY-MM-DD",
                                        className="d-block",
                                    ),
                                ],
                                width="auto",
                            ),
                            dbc.Col(
                                children=[
                                    dbc.Label("Yield Mode", className="small fw-bold mb-0 text-muted"),
                                    dbc.RadioItems(
                                        id="sg-rates-mode-toggle",
                                        options=[
                                            {"label": "🏛️ Component Local Swaps", "value": "swaps"},
                                            {"label": "💱 Implied FX XCCY", "value": "implied_xccy"},
                                            {"label": "📜 Sovereign Bills/Bonds", "value": "bonds"},
                                        ],
                                        value="swaps",
                                        inline=True,
                                        className="small mt-1",
                                    ),
                                ],
                                width="auto",
                                className="ms-3",
                            ),
                            dbc.Col(
                                children=[
                                    dbc.Label("Basket Preset", className="small fw-bold mb-0 text-muted"),
                                    dbc.Select(
                                        id="sg-rates-preset-select",
                                        options=[
                                            {"label": "MAS S$NEER Default (13 Partners)", "value": "default"},
                                            {"label": "G10 Heavy (USD, EUR, JPY, GBP)", "value": "g10"},
                                            {"label": "Asia EM Heavy (CNH, MYR, KRW, TWD)", "value": "asia_em"},
                                        ],
                                        value="default",
                                        size="sm",
                                        className="w-auto",
                                    ),
                                ],
                                width="auto",
                                className="ms-3",
                            ),
                            dbc.Col(
                                className="ms-auto text-end",
                                children=[
                                    dbc.Button(
                                        "⚖️ Edit Basket Weights",
                                        id="sg-rates-edit-weights-btn",
                                        color="outline-secondary",
                                        size="sm",
                                        className="me-2",
                                    ),
                                    dbc.Button(
                                        "🔄 Recalculate",
                                        id="sg-rates-recalculate-btn",
                                        color="primary",
                                        size="sm",
                                        className="fw-bold",
                                    ),
                                ],
                                width="auto",
                            ),
                        ],
                    ),
                ),
            ),

            # 3. Top KPI Metric Cards
            html.Div(id="sg-rates-kpi-container", className="mb-3", children=init_kpis),

            # 4. Multi-Factor SGD Liquidity Stress Gauge Banner
            html.Div(id="sg-rates-liquidity-gauge-banner", className="mb-3", children=init_liq_banner),

            # 5. Core Comparison Table Card
            dbc.Card(
                className="mb-3 shadow-sm",
                children=[
                    dbc.CardHeader(
                        className="py-2 bg-light d-flex justify-content-between align-items-center",
                        children=[
                            html.Span(
                                "📊 Piecewise Forward Sliced Yields vs. S$NEER Basket",
                                className="fw-bold",
                            ),
                            html.Span(
                                "Exact QuantLib ISDA Dual-Curve Slicing · SORA OIS, FX-Implied SGD & S$NEER Basket",
                                className="text-muted small",
                            ),
                        ],
                    ),
                    dbc.CardBody(
                        className="p-0",
                        children=create_ag_grid(
                            init_comp_table_data,
                            id="sg-rates-comparison-table",
                            title="SORA vs Implied SGD vs NEER Basket Forward Comparison",
                            auto_height=True,
                            pagination=False,
                            floating_filter=False,
                            csv_filename="sg_rates_comparison.csv",
                            column_defs=[
                                {"field": "slice_label", "headerName": "FORWARD SLICE", "pinned": "left", "minWidth": 115},
                                {"field": "start_tenor", "headerName": "START", "minWidth": 76},
                                {"field": "end_tenor", "headerName": "END", "minWidth": 76},
                                {"field": "sora_yield_pct", "headerName": "SORA (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(3)"}},
                                {"field": "implied_sgd_yield_pct", "headerName": "IMPLIED SGD (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "tooltipField": "implied_sgd_source", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(3)"}},
                                {"field": "implied_sgd_source", "headerName": "IMP. SOURCE", "minWidth": 112},
                                {"field": "basket_yield_pct", "headerName": "BASKET (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(3)"}},
                                {"field": "spread_bps", "headerName": "SPREAD (BPS)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(1)"}},
                                {"field": "usd_sgd_xccy_basis_bps", "headerName": "USD/SGD BASIS (BPS)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(1)"}},
                                {"field": "basket_xccy_basis_bps", "headerName": "BASKET BASIS (BPS)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(1)"}},
                                {"field": "top_drivers", "headerName": "TOP CONSTITUENT DRIVERS", "minWidth": 180, "flex": 1.2, "tooltipField": "top_drivers"},
                            ],
                        ),
                    ),
                ],
            ),

            # 6. Charts Row 1: Forward Sliced Curve + XCCY Basis Term Structure
            dbc.Row(
                className="g-3 mb-3",
                children=[
                    dbc.Col(
                        width=6,
                        children=dbc.Card(
                            className="shadow-sm h-100",
                            children=[
                                dbc.CardHeader("Forward Slices: SORA vs. Implied SGD vs. S$NEER Basket", className="py-2 fw-semibold"),
                                dbc.CardBody(dcc.Graph(id="sg-rates-fwd-curve-graph", figure=init_fig1, style={"height": "320px"})),
                            ],
                        ),
                    ),
                    dbc.Col(
                        width=6,
                        children=dbc.Card(
                            className="shadow-sm h-100",
                            children=[
                                dbc.CardHeader("Cross-Currency Basis (XCCY) Term Structure", className="py-2 fw-semibold"),
                                dbc.CardBody(dcc.Graph(id="sg-rates-xccy-basis-graph", figure=init_fig2, style={"height": "320px"})),
                            ],
                        ),
                    ),
                ],
            ),

            # 7. SORA Compounded Rates Monitor Section (X-axis = Compounding Duration)
            dbc.Card(
                className="mb-3 shadow-sm",
                children=[
                    dbc.CardHeader(
                        className="py-2 bg-light d-flex justify-content-between align-items-center",
                        children=[
                            html.Span(
                                "📈 SORA Compounded Rate Monitor (Term vs Compounding Duration)",
                                className="fw-bold",
                            ),
                            html.Span(
                                "Official MAS ISDA Standard: Compounded in Arrears Annualized [P(t, t+D)]",
                                className="text-muted small",
                            ),
                        ],
                    ),
                    dbc.CardBody(
                        className="py-2 px-3",
                        children=dbc.Row(
                            className="g-3 align-items-center",
                            children=[
                                dbc.Col(
                                    width=8,
                                    children=dcc.Graph(
                                        id="sg-rates-compounded-monitor-graph",
                                        figure=init_fig_comp,
                                        style={"height": "320px"},
                                    ),
                                ),
                                dbc.Col(
                                    width=4,
                                    children=create_ag_grid(
                                        init_compounded_data,
                                        id="sg-rates-compounded-table",
                                        title="Compounded SORA Rates",
                                        auto_height=True,
                                        pagination=False,
                                        floating_filter=False,
                                        csv_filename="sg_sora_compounded.csv",
                                        column_defs=[
                                            {"field": "duration_label", "headerName": "DURATION", "minWidth": 88},
                                            {"field": "duration_days", "headerName": "DAYS", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter"},
                                            {"field": "compounded_rate_pct", "headerName": "COMPOUNDED (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(4)"}},
                                            {"field": "discount_factor", "headerName": "DISCOUNT FACTOR", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(5)"}},
                                        ],
                                    ),
                                ),
                            ],
                        ),
                    ),
                ],
            ),

            # 8. Charts Row 2: FX Swap Roll Wall & MAS Bill Issuance Schedule
            dbc.Row(
                className="g-3 mb-3",
                children=[
                    dbc.Col(
                        width=6,
                        children=dbc.Card(
                            className="shadow-sm h-100",
                            children=[
                                dbc.CardHeader("🌊 FX Swap Rollover Concentration Schedule", className="py-2 fw-semibold"),
                                dbc.CardBody(dcc.Graph(id="sg-rates-swap-wall-graph", figure=init_fig3, style={"height": "280px"})),
                            ],
                        ),
                    ),
                    dbc.Col(
                        width=6,
                        children=dbc.Card(
                            className="shadow-sm h-100",
                            children=[
                                dbc.CardHeader("🏛️ MAS Bill Issuance vs Maturity Net Drainage Pipeline", className="py-2 fw-semibold"),
                                dbc.CardBody(dcc.Graph(id="sg-rates-bill-pipeline-graph", figure=init_fig4, style={"height": "280px"})),
                            ],
                        ),
                    ),
                ],
            ),

            # 9. Top-Tier Interactive Institutional Rates RV & Trade Structuring Workbench
            dbc.Card(
                className="mb-4 shadow-sm border-0",
                style={"backgroundColor": "#ffffff"},
                children=[
                    dbc.CardHeader(
                        className="py-3 px-3 bg-dark text-white d-flex justify-content-between align-items-center",
                        children=[
                            html.Div([
                                html.Span("🛠️ Interactive Rates RV & Trade Structuring Workbench", className="fw-bold fs-5 me-2"),
                                dbc.Badge("Bloomberg CURV / Tradeweb Standard", color="warning", className="text-dark fw-bold"),
                            ]),
                            html.Span("Pick & overlay any multi-market curves, examine arbitrary spreads & flies, and evaluate live Risk/Reward", className="small text-light"),
                        ],
                    ),
                    dbc.CardBody(
                        className="p-3",
                        children=[
                            # Sub-Section A: Multi-Curve Picker & Arbitrary Spread Selector
                            dbc.Card(
                                className="mb-3 border bg-light",
                                children=dbc.CardBody(
                                    className="p-3",
                                    children=[
                                        dbc.Row(
                                            className="g-2 align-items-center",
                                            children=[
                                                dbc.Col(
                                                    children=[
                                                        dbc.Label("Base Curve (A)", className="small fw-bold text-muted mb-1"),
                                                        dcc.Dropdown(
                                                            id="wb-curve-a-select",
                                                            options=[{"label": k, "value": k} for k in SingaporeRatesEngine.get_available_curve_keys()],
                                                            value="SGD-OIS",
                                                            clearable=False,
                                                            className="small",
                                                        ),
                                                    ],
                                                    width=3,
                                                ),
                                                dbc.Col(
                                                    children=[
                                                        dbc.Label("Reference Curve (B)", className="small fw-bold text-muted mb-1"),
                                                        dcc.Dropdown(
                                                            id="wb-curve-b-select",
                                                            options=[{"label": k, "value": k} for k in SingaporeRatesEngine.get_available_curve_keys()],
                                                            value="USD-OIS",
                                                            clearable=False,
                                                            className="small",
                                                        ),
                                                    ],
                                                    width=3,
                                                ),
                                                dbc.Col(
                                                    children=[
                                                        dbc.Label("Chart Display Mode", className="small fw-bold text-muted mb-1"),
                                                        dbc.RadioItems(
                                                            id="wb-chart-mode-toggle",
                                                            options=[
                                                                {"label": "📊 Dual Curve Overlay", "value": "overlay"},
                                                                {"label": "↔️ Spread (B - A in bps)", "value": "spread"},
                                                            ],
                                                            value="spread",
                                                            inline=True,
                                                            className="small mt-1",
                                                        ),
                                                    ],
                                                    width=4,
                                                ),
                                                dbc.Col(
                                                    children=[
                                                        dbc.Button("🔄 Update Spread", id="wb-update-spread-btn", color="primary", size="sm", className="mt-3 w-100 fw-bold"),
                                                    ],
                                                    width=2,
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            ),

                            # Row of Dynamic Spread Graph & Tenor Rates Table
                            dbc.Row(
                                className="g-3 mb-3",
                                children=[
                                    dbc.Col(
                                        width=8,
                                        children=dbc.Card(
                                            className="shadow-sm h-100",
                                            children=[
                                                dbc.CardHeader("📈 Curve Overlay & Spread Term Structure", className="py-2 fw-semibold"),
                                                dbc.CardBody(dcc.Graph(id="wb-spread-graph", style={"height": "320px"})),
                                            ],
                                        ),
                                    ),
                                    dbc.Col(
                                        width=4,
                                        children=dbc.Card(
                                            className="shadow-sm h-100",
                                            children=[
                                                dbc.CardHeader("📋 Tenor Spread & Differential Matrix", className="py-2 fw-semibold"),
                                                dbc.CardBody(
                                                    className="p-0",
                                                    children=create_ag_grid(
                                                        [],
                                                        id="wb-spread-table",
                                                        title="Tenor Spread Matrix",
                                                        auto_height=True,
                                                        pagination=False,
                                                        floating_filter=False,
                                                        csv_filename="sg_wb_spread_matrix.csv",
                                                        column_defs=[
                                                            {"field": "tenor", "headerName": "TENOR", "minWidth": 82},
                                                            {"field": "curve_a_rate", "headerName": "CURVE A (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(3)"}},
                                                            {"field": "curve_b_rate", "headerName": "CURVE B (%)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(3)"}},
                                                            {"field": "spread_bps", "headerName": "SPREAD (BPS)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "cellRenderer": "StitchPnlCell", "valueFormatter": {"function": "params.value == null ? '—' : (Number(params.value) >= 0 ? '+' : '') + Number(params.value).toFixed(1)"}},
                                                        ],
                                                    ),
                                                ),
                                            ],
                                        ),
                                    ),
                                ],
                            ),

                            # Sub-Section B: Butterfly & Curvature Analyzer
                            dbc.Card(
                                className="mb-3 shadow-sm",
                                children=[
                                    dbc.CardHeader("🦋 Interactive Curve Butterfly / Curvature Analyzer (Fly Receiver/Payer)", className="py-2 fw-semibold bg-light"),
                                    dbc.CardBody(
                                        className="p-3",
                                        children=[
                                            dbc.Row(
                                                className="g-2 align-items-center mb-2",
                                                children=[
                                                    dbc.Col([
                                                        dbc.Label("Curve", className="small text-muted mb-0"),
                                                        dcc.Dropdown(
                                                            id="wb-fly-curve-select",
                                                            options=[{"label": k, "value": k} for k in ["SGD-OIS", "USD-OIS", "EUR-OIS", "MYR-OFFSHORE"]],
                                                            value="SGD-OIS",
                                                            clearable=False,
                                                            className="small",
                                                        ),
                                                    ], width=2),
                                                    dbc.Col([
                                                        dbc.Label("Left Wing (T1)", className="small text-muted mb-0"),
                                                        dcc.Dropdown(id="wb-fly-t1", options=[{"label": t, "value": t} for t in ["1Y", "2Y", "3Y"]], value="2Y", clearable=False, className="small"),
                                                    ], width=2),
                                                    dbc.Col([
                                                        dbc.Label("Belly (T2)", className="small text-muted mb-0"),
                                                        dcc.Dropdown(id="wb-fly-t2", options=[{"label": t, "value": t} for t in ["3Y", "5Y", "7Y"]], value="5Y", clearable=False, className="small"),
                                                    ], width=2),
                                                    dbc.Col([
                                                        dbc.Label("Right Wing (T3)", className="small text-muted mb-0"),
                                                        dcc.Dropdown(id="wb-fly-t3", options=[{"label": t, "value": t} for t in ["7Y", "10Y", "15Y", "20Y"]], value="10Y", clearable=False, className="small"),
                                                    ], width=2),
                                                    dbc.Col([
                                                        dbc.Button("Calculate Fly", id="wb-fly-calc-btn", color="secondary", size="sm", className="mt-3 w-100"),
                                                    ], width=2),
                                                ],
                                            ),
                                            html.Div(id="wb-fly-results-container", className="mt-2"),
                                        ],
                                    ),
                                ],
                            ),

                            # Sub-Section C: Trade Stager & Risk/Reward Calculator
                            dbc.Card(
                                className="shadow-sm border-primary",
                                children=[
                                    dbc.CardHeader("⚖️ Institutional Trade Stager & Live Risk/Reward (R:R) Calculator", className="py-2 fw-bold bg-primary text-white"),
                                    dbc.CardBody(
                                        className="p-3",
                                        children=[
                                            dbc.Row(
                                                className="g-3",
                                                children=[
                                                    # Leg 1 Configuration
                                                    dbc.Col(
                                                        width=4,
                                                        children=dbc.Card(
                                                            className="p-2 bg-light border-0",
                                                            children=[
                                                                html.H6("Leg 1 (Primary Expression)", className="fw-bold mb-2 text-primary"),
                                                                dbc.Row(className="g-1 mb-1", children=[
                                                                    dbc.Col(dbc.Select(id="wb-leg1-action", options=[{"label": "Receive Fixed", "value": "RECEIVE"}, {"label": "Pay Fixed", "value": "PAY"}], value="RECEIVE", size="sm"), width=6),
                                                                    dbc.Col(dbc.Select(id="wb-leg1-curve", options=[{"label": "SGD-OIS", "value": "SGD-OIS"}, {"label": "USD-OIS", "value": "USD-OIS"}, {"label": "EUR-OIS", "value": "EUR-OIS"}, {"label": "MYR-OFFSHORE", "value": "MYR-OFFSHORE"}], value="SGD-OIS", size="sm"), width=6),
                                                                ]),
                                                                dbc.Row(className="g-1 mb-1", children=[
                                                                    dbc.Col(dbc.Input(id="wb-leg1-tenor", placeholder="Tenor (e.g. 5Y, 1y1y)", value="5Y", size="sm"), width=6),
                                                                    dbc.Col(dbc.Input(id="wb-leg1-rate", type="number", placeholder="Rate %", value=init_sgd_5y, step=0.001, size="sm"), width=6),
                                                                ]),
                                                                dbc.Input(id="wb-leg1-dv01", type="number", placeholder="DV01 ($/bp)", value=25000, step=1000, size="sm", className="mt-1"),
                                                            ],
                                                        ),
                                                    ),

                                                    # Leg 2 Configuration
                                                    dbc.Col(
                                                        width=4,
                                                        children=dbc.Card(
                                                            className="p-2 bg-light border-0",
                                                            children=[
                                                                html.H6("Leg 2 (Hedge / Relative Leg - Optional)", className="fw-bold mb-2 text-secondary"),
                                                                dbc.Row(className="g-1 mb-1", children=[
                                                                    dbc.Col(dbc.Select(id="wb-leg2-action", options=[{"label": "Pay Fixed", "value": "PAY"}, {"label": "Receive Fixed", "value": "RECEIVE"}, {"label": "None (Outright)", "value": "NONE"}], value="PAY", size="sm"), width=6),
                                                                    dbc.Col(dbc.Select(id="wb-leg2-curve", options=[{"label": "USD-OIS", "value": "USD-OIS"}, {"label": "SGD-OIS", "value": "SGD-OIS"}, {"label": "EUR-OIS", "value": "EUR-OIS"}, {"label": "MYR-OFFSHORE", "value": "MYR-OFFSHORE"}], value="USD-OIS", size="sm"), width=6),
                                                                ]),
                                                                dbc.Row(className="g-1 mb-1", children=[
                                                                    dbc.Col(dbc.Input(id="wb-leg2-tenor", placeholder="Tenor (e.g. 5Y, 2Y)", value="5Y", size="sm"), width=6),
                                                                    dbc.Col(dbc.Input(id="wb-leg2-rate", type="number", placeholder="Rate %", value=init_usd_5y, step=0.001, size="sm"), width=6),
                                                                ]),
                                                                dbc.Input(id="wb-leg2-dv01", type="number", placeholder="DV01 ($/bp)", value=25000, step=1000, size="sm", className="mt-1"),
                                                            ],
                                                        ),
                                                    ),

                                                    # Parameters: Target & Stop
                                                    dbc.Col(
                                                        width=4,
                                                        children=dbc.Card(
                                                            className="p-2 bg-light border-0",
                                                            children=[
                                                                html.H6("Risk / Reward PM Parameters", className="fw-bold mb-2 text-dark"),
                                                                dbc.Row(className="g-1 mb-1", children=[
                                                                    dbc.Col(dbc.Label("Target (bps):", className="small text-muted"), width=6),
                                                                    dbc.Col(dbc.Input(id="wb-target-bps", type="number", value=28.9, step=0.5, size="sm"), width=6),
                                                                ]),
                                                                dbc.Row(className="g-1 mb-1", children=[
                                                                    dbc.Col(dbc.Label("Stop-Loss (bps):", className="small text-muted"), width=6),
                                                                    dbc.Col(dbc.Input(id="wb-stop-bps", type="number", value=10.1, step=0.5, size="sm"), width=6),
                                                                ]),
                                                                dbc.Row(className="g-1 mb-1", children=[
                                                                    dbc.Col(dbc.Label("Holding (Months):", className="small text-muted"), width=6),
                                                                    dbc.Col(dbc.Input(id="wb-holding-months", type="number", value=3, step=1, size="sm"), width=6),
                                                                ]),
                                                                dbc.Button("⚡ Evaluate R:R", id="wb-evaluate-rr-btn", color="success", size="sm", className="w-100 fw-bold mt-1"),
                                                                dbc.Button("Stage to Trade Funnel", id="sg-stage-trade-btn", color="primary", size="sm", className="w-100 fw-bold mt-2"),
                                                                html.Div(id="sg-stage-feedback"),
                                                            ],
                                                        ),
                                                    ),
                                                ],
                                            ),

                                            # Live Risk/Reward Evaluation Output Container
                                            html.Div(id="wb-trade-rr-container", className="mt-3"),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),

            # 10. Weight Customizer Modal
            dbc.Modal(
                id="sg-rates-weights-modal",
                size="lg",
                is_open=False,
                children=[
                    dbc.ModalHeader(dbc.ModalTitle("⚖️ Customize S$NEER Basket Currency Weights")),
                    dbc.ModalBody(
                        children=[
                            html.P(
                                "Adjust individual partner currency weights for Singapore's trade-weighted basket. Weights will be automatically re-normalized to 100%.",
                                className="small text-muted mb-2",
                            ),
                            dash_table.DataTable(
                                id="sg-rates-weights-table",
                                columns=[
                                    {"name": "Currency", "id": "ccy", "editable": False},
                                    {"name": "Weight (%)", "id": "weight", "editable": True, "type": "numeric"},
                                ],
                                editable=True,
                                style_cell={"padding": "8px", "textAlign": "center"},
                                style_header={"backgroundColor": "#f8f9fa", "fontWeight": "bold"},
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        children=[
                            dbc.Button("🔄 Reset Defaults", id="sg-rates-weights-reset-btn", color="secondary", size="sm", className="me-auto"),
                            dbc.Button("Apply & Close", id="sg-rates-weights-apply-btn", color="primary", size="sm"),
                        ]
                    ),
                ],
            ),
        ]
    )


@app.callback(
    Output("wb-curve-a-select", "value"),
    Output("wb-curve-b-select", "value"),
    Output("wb-fly-curve-select", "value"),
    Output("wb-fly-t1", "value"),
    Output("wb-fly-t2", "value"),
    Output("wb-fly-t3", "value"),
    Output("wb-leg1-action", "value"),
    Output("wb-leg1-curve", "value"),
    Output("wb-leg1-tenor", "value"),
    Output("wb-leg2-action", "value"),
    Output("wb-leg2-curve", "value"),
    Output("wb-leg2-tenor", "value"),
    Input("sg-rates-preset-select", "value"),
    prevent_initial_call=True,
)
def apply_preset_to_workbench(preset_value):
    cfg = PRESET_WORKBENCH_CONFIG.get(preset_value or "default", PRESET_WORKBENCH_CONFIG["default"])
    return (
        cfg["curve_a"],
        cfg["curve_b"],
        cfg["fly_curve"],
        cfg["fly_t1"],
        cfg["fly_t2"],
        cfg["fly_t3"],
        cfg["leg1_action"],
        cfg["leg1_curve"],
        cfg["leg1_tenor"],
        cfg["leg2_action"],
        cfg["leg2_curve"],
        cfg["leg2_tenor"],
    )


@app.callback(
    Output("sg-rates-weights-modal", "is_open"),
    Output("sg-rates-weights-table", "data"),
    Output("sg-rates-weights-store", "data"),
    Input("sg-rates-edit-weights-btn", "n_clicks"),
    Input("sg-rates-weights-apply-btn", "n_clicks"),
    Input("sg-rates-weights-reset-btn", "n_clicks"),
    Input("sg-rates-preset-select", "value"),
    State("sg-rates-weights-modal", "is_open"),
    State("sg-rates-weights-table", "data"),
    State("sg-rates-weights-store", "data"),
    prevent_initial_call=True,
)
def handle_weights_modal(n_edit, n_apply, n_reset, preset_val, is_open, table_data, current_store):
    ctx = callback_context
    if not ctx.triggered:
        return is_open, table_data or [], current_store

    trig = ctx.triggered[0]["prop_id"].split(".")[0]
    if trig == "sg-rates-preset-select":
        preset_weights = PRESET_BASKET_WEIGHTS.get(preset_val or "default", SGD_NEER_WEIGHTS)
        rows = [{"ccy": k, "weight": round(v * 100.0, 2)} for k, v in preset_weights.items()]
        return is_open, rows, preset_weights
    elif trig == "sg-rates-edit-weights-btn":
        weights = current_store or SGD_NEER_WEIGHTS
        rows = [{"ccy": k, "weight": round(v * 100.0, 2)} for k, v in weights.items()]
        return True, rows, current_store
    elif trig == "sg-rates-weights-reset-btn":
        rows = [{"ccy": k, "weight": round(v * 100.0, 2)} for k, v in SGD_NEER_WEIGHTS.items()]
        return True, rows, SGD_NEER_WEIGHTS
    elif trig == "sg-rates-weights-apply-btn":
        new_store = {}
        if table_data:
            for r in table_data:
                c = r.get("ccy")
                w = float(r.get("weight", 0.0)) / 100.0
                if c and w > 0:
                    new_store[c] = w
        return False, table_data, new_store or current_store
    return is_open, table_data or [], current_store


@app.callback(
    Output("sg-rates-kpi-container", "children"),
    Output("sg-rates-liquidity-gauge-banner", "children"),
    Output("sg-rates-comparison-table", "rowData"),
    Output("sg-rates-fwd-curve-graph", "figure"),
    Output("sg-rates-xccy-basis-graph", "figure"),
    Output("sg-rates-compounded-monitor-graph", "figure"),
    Output("sg-rates-compounded-table", "rowData"),
    Output("sg-rates-swap-wall-graph", "figure"),
    Output("sg-rates-bill-pipeline-graph", "figure"),
    Input("sg-rates-recalculate-btn", "n_clicks"),
    Input("sg-rates-mode-toggle", "value"),
    Input("sg-rates-date-picker", "date"),
    Input("sg-rates-weights-store", "data"),
)
def update_singapore_rates_tab(n_clicks, yield_mode, date_str, custom_weights):
    # 1. Parse Date
    as_of = None
    if date_str:
        try:
            as_of = datetime.datetime.strptime(date_str, "%Y-%m-%d").date()
        except Exception:
            pass

    # 2. Compute Core Engine Outputs
    try:
        _, sora_tenors = SingaporeRatesEngine.get_latest_sora_curve(as_of)
        df = SingaporeRatesEngine.compute_piecewise_comparison(
            as_of_date=as_of,
            yield_mode=yield_mode or "swaps",
            custom_weights=custom_weights,
        )
        liq = SingaporeRatesEngine.compute_sgd_liquidity_gauge(as_of_date=as_of)
    except Exception as e:
        logger.error("Error updating Singapore rates tab: %s", e)
        alert = dbc.Alert(f"Data temporarily unavailable for selected date: {e}", color="warning")
        empty_fig = go.Figure()
        return alert, html.Div(), [], empty_fig, empty_fig, empty_fig, [], empty_fig, empty_fig

    # 3. Top KPI Metric Cards (Dynamically computed from loaded SORA / MAS curve data)
    kpi_cards = _build_kpi_cards(sora_tenors, df, liq)

    # 4. Liquidity Gauge Banner
    gauge_badge = dbc.Badge(
        f"{liq['regime_label']} (Z = {liq['composite_z']:+.2f}σ)",
        color=liq["badge_color"],
        className="ms-2 px-2 py-1 fs-6",
    )
    delta_badge = dbc.Badge(
        liq["delta_1d_text"],
        color="success" if liq["delta_1d"] < 0 else "danger",
        className="ms-2 px-2 py-1",
    )

    factor_cols = []
    for f in liq["factors"]:
        factor_cols.append(
            dbc.Col(
                className="border-end px-2",
                children=[
                    html.Small(f["factor"], className="text-muted d-block text-truncate"),
                    html.Span(f["current_val"], className="fw-bold me-1"),
                    html.Small(f"({f['delta_1d']})", className="text-muted"),
                ],
                width=2,
            )
        )

    unavail_feeds = [str(f) for f in (liq.get("unavailable_feeds") or []) if f]
    has_missing_liq = bool(
        unavail_feeds
        or not liq.get("fx_swap_roll_wall")
        or not liq.get("mas_bill_pipeline")
    )
    prov_status = DataStatus.DEGRADED if has_missing_liq else DataStatus.VALID
    prov_badge = dbc.Badge(
        f"DataStatus.{prov_status.value}" + (f" ({len(unavail_feeds)} missing)" if unavail_feeds else ""),
        color="warning" if has_missing_liq else "success",
        className="ms-auto px-2 py-1 small",
    )

    liquidity_banner = dbc.Card(
        className="shadow-sm border-0 mb-3",
        style={"backgroundColor": "#f8fafd"},
        children=dbc.CardBody(
            className="py-2 px-3",
            children=[
                html.Div(
                    className="d-flex flex-wrap align-items-center mb-2",
                    children=[
                        html.Span("🌊 SGD Liquidity Stress Model:", className="fw-bold text-dark"),
                        gauge_badge,
                        delta_badge,
                        prov_badge,
                    ],
                ),
                dbc.Row(className="g-0", children=factor_cols),
            ],
        ),
    )

    # 5. Graph 1: Forward Curve Slices (SORA vs Implied SGD vs Basket)
    def _clean_series(col_name: str) -> List[Optional[float]]:
        if col_name not in df.columns:
            return []
        vals: List[Optional[float]] = []
        for v in df[col_name].tolist():
            try:
                f = float(v)
                vals.append(f if np.isfinite(f) else None)
            except (TypeError, ValueError):
                vals.append(None)
        return vals

    from src.analytics.curves.tenor_utils import apply_numeric_tenor_xaxis, build_numeric_tenor_axis, tenor_sort_key

    fig1 = go.Figure()
    slices = df["slice_label"].tolist()
    slice_x, _, _ = build_numeric_tenor_axis(slices, min_tick_gap_frac=0.04)
    fig1.add_trace(go.Scatter(
        x=slice_x,
        y=_clean_series("sora_yield_pct"),
        customdata=slices,
        mode="lines+markers",
        name="SORA Fwd Yield",
        line=dict(color="#0d6efd", width=2.5),
        hovertemplate="<b>%{customdata}</b> (mid %{x:.2f}Y)<br>SORA: %{y:.3f}%<extra></extra>",
    ))
    if "implied_sgd_yield_pct" in df.columns:
        imp_sources = df["implied_sgd_source"].tolist() if "implied_sgd_source" in df.columns else [""] * len(slices)
        fig1.add_trace(go.Scatter(
            x=slice_x,
            y=_clean_series("implied_sgd_yield_pct"),
            customdata=list(zip(slices, imp_sources)),
            mode="lines+markers",
            name="Implied SGD Fwd",
            line=dict(color="#fd7e14", width=2.5, dash="dashdot"),
            marker=dict(symbol="diamond", size=7),
            hovertemplate="<b>%{customdata[0]}</b> (mid %{x:.2f}Y)<br>Implied SGD: %{y:.3f}%<br>Source: %{customdata[1]}<extra></extra>",
        ))
    fig1.add_trace(go.Scatter(
        x=slice_x,
        y=_clean_series("basket_yield_pct"),
        customdata=slices,
        mode="lines+markers",
        name="Basket Fwd Yield",
        line=dict(color="#198754", width=2.5),
        hovertemplate="<b>%{customdata}</b> (mid %{x:.2f}Y)<br>Basket: %{y:.3f}%<extra></extra>",
    ))
    fig1.update_layout(
        margin=dict(l=45, r=20, t=24, b=38),
        yaxis=dict(ticksuffix="%"),
        legend=dict(orientation="h", y=1.15, x=0),
        template="plotly_white",
    )
    apply_numeric_tenor_xaxis(fig1, slices, title="Forward Midpoint (Years)", min_tick_gap_frac=0.04)

    # 6. Graph 2: XCCY Basis Term Structure (Proportional Forward Time Axis)
    fig2 = go.Figure()
    bar_w2 = max(0.18, min(0.45, (max(slice_x) - min(slice_x)) * 0.04)) if len(slice_x) > 1 else 0.25
    fig2.add_trace(go.Bar(
        x=slice_x, y=df["usd_sgd_xccy_basis_bps"], customdata=slices, width=bar_w2,
        name="USD/SGD Basis (bps)", marker_color="#6f42c1",
        hovertemplate="<b>%{customdata}</b> (mid %{x:.2f}Y): %{y:+.1f} bps<extra></extra>",
    ))
    fig2.add_trace(go.Scatter(
        x=slice_x, y=df["basket_xccy_basis_bps"], customdata=slices,
        mode="lines+markers", name="Basket Basis (bps)", line=dict(color="#fd7e14", width=2),
        hovertemplate="<b>%{customdata}</b> (mid %{x:.2f}Y): %{y:+.1f} bps<extra></extra>",
    ))
    fig2.update_layout(margin=dict(l=40, r=20, t=20, b=38), legend=dict(orientation="h", y=1.15, x=0), template="plotly_white")
    apply_numeric_tenor_xaxis(fig2, slices, title="Forward Midpoint (Years)", min_tick_gap_frac=0.04)

    # 7. SORA Compounded Rates Monitor (X-axis = Compounding Duration in Days)
    df_comp = SingaporeRatesEngine.compute_sora_compounded_rates(as_of_date=as_of)
    fig_comp = go.Figure()
    fig_comp.add_trace(go.Scatter(
        x=df_comp["duration_days"],
        y=df_comp["compounded_rate_pct"],
        mode="lines+markers+text",
        name="SORA Compounded Rate (%)",
        line=dict(color="#0d6efd", width=3, shape="spline"),
        marker=dict(size=8, color="#0b5ed7"),
        text=[f"{r:.3f}%" for r in df_comp["compounded_rate_pct"]],
        textposition="top center",
    ))
    fig_comp.update_layout(
        xaxis=dict(
            title="Compounding Duration (Days)",
            tickmode="array",
            tickvals=df_comp["duration_days"].tolist(),
            ticktext=df_comp["duration_label"].tolist(),
            gridcolor="#f1f3f5",
        ),
        yaxis=dict(
            title="Compounded Rate (%)",
            ticksuffix="%",
            gridcolor="#f1f3f5",
        ),
        margin=dict(l=45, r=20, t=20, b=35),
        template="plotly_white",
    )

    # 8. Graph 3: FX Swap Rollover Concentration Schedule
    fig3 = go.Figure()
    swap_wall = liq.get("fx_swap_roll_wall") or []
    if swap_wall:
        fig3.add_trace(go.Bar(
            x=[w["window"] for w in swap_wall],
            y=[w["maturing_mio_usd"] for w in swap_wall],
            marker_color=["#0dcaf0", "#ffc107", "#fd7e14", "#dc3545"],
            text=[f"${w['maturing_mio_usd']}M" for w in swap_wall],
            textposition="auto",
        ))
        fig3.update_layout(margin=dict(l=40, r=20, t=20, b=30), yaxis_title="Maturity Volume (USD M)", template="plotly_white")
    else:
        _add_unavailable_annotation(
            fig3,
            "UNAVAILABLE — MAS FX Swap Roll Wall<br>feed not populated in Unified DAO",
            "Maturity Volume (USD M)",
        )

    # 9. Graph 4: MAS Bill Issuance vs Maturity Pipeline
    fig4 = go.Figure()
    bill_pipe = liq.get("mas_bill_pipeline") or []
    if bill_pipe:
        fig4.add_trace(go.Bar(
            x=[f"{b['tenor']} ({b['auction_date'][-5:]})" for b in bill_pipe],
            y=[b["net_drainage_mio"] for b in bill_pipe],
            marker_color=["#198754" if b["net_drainage_mio"] < 0 else "#dc3545" for b in bill_pipe],
            text=[f"{b['net_drainage_mio']:+}M" for b in bill_pipe],
            textposition="auto",
        ))
        fig4.update_layout(margin=dict(l=40, r=20, t=20, b=30), yaxis_title="Net Drainage (SGD M)", template="plotly_white")
    else:
        _add_unavailable_annotation(
            fig4,
            "UNAVAILABLE — MAS Bill Issuance vs Maturity Pipeline<br>feed not populated in Unified DAO",
            "Net Drainage (SGD M)",
        )

    return kpi_cards, liquidity_banner, _sg_json_safe_records(df), fig1, fig2, fig_comp, _sg_json_safe_records(df_comp), fig3, fig4


def _sg_json_safe_records(frame: pd.DataFrame) -> list[dict]:
    """Convert DataFrame to strict JSON-safe records (NaN/Inf -> None, never 0)."""
    import math as _math
    if frame is None or frame.empty:
        return []
    cols = list(frame.columns)
    out: list[dict] = []
    for row in frame.itertuples(index=False, name=None):
        rec: dict = {}
        for c, v in zip(cols, row):
            if v is None:
                rec[c] = None
            elif isinstance(v, float):
                rec[c] = v if _math.isfinite(v) else None
            else:
                try:
                    if pd.isna(v):
                        rec[c] = None
                    else:
                        sv = v.item() if hasattr(v, "item") else v
                        rec[c] = None if (isinstance(sv, float) and not _math.isfinite(sv)) else sv
                except (TypeError, ValueError):
                    rec[c] = v
        out.append(rec)
    return out


@app.callback(
    Output("wb-spread-graph", "figure"),
    Output("wb-spread-table", "rowData"),
    Input("wb-update-spread-btn", "n_clicks"),
    Input("wb-curve-a-select", "value"),
    Input("wb-curve-b-select", "value"),
    Input("wb-chart-mode-toggle", "value"),
    prevent_initial_call=False,
)
def update_workbench_spread(n_clicks, curve_a, curve_b, chart_mode):
    curve_a = curve_a or "SGD-OIS"
    curve_b = curve_b or "USD-OIS"
    chart_mode = chart_mode or "spread"

    fig = go.Figure()
    try:
        df = SingaporeRatesEngine.compare_arbitrary_curves(curve_a, curve_b)
    except Exception as e:
        logger.error("Error comparing curves in workbench: %s", e)
        fig.add_annotation(text=f"Data unavailable for selected pair: {e}", showarrow=False)
        fig.update_layout(template="plotly_white")
        return fig, []

    if df.empty:
        fig.add_annotation(text="No shared tenor data found.", showarrow=False)
        return fig, []

    from src.analytics.curves.tenor_utils import apply_numeric_tenor_xaxis, build_numeric_tenor_axis, tenor_sort_key

    df = df.copy()
    if "tenor" in df.columns:
        df["_sort_k"] = df["tenor"].map(tenor_sort_key)
        df = df.sort_values("_sort_k", kind="mergesort").drop(columns=["_sort_k"]).reset_index(drop=True)
    tenors = df["tenor"].astype(str).tolist()
    x_yrs, _, _ = build_numeric_tenor_axis(tenors)

    if chart_mode == "overlay":
        y_a = [None if (v is None or pd.isna(v)) else float(v) for v in df["curve_a_rate"]]
        y_b = [None if (v is None or pd.isna(v)) else float(v) for v in df["curve_b_rate"]]
        fig.add_trace(go.Scatter(
            x=x_yrs, y=y_a, customdata=tenors, mode="lines+markers", name=f"{curve_a} (%)",
            line=dict(color="#0d6efd", width=2.5),
            hovertemplate=f"{curve_a} <b>%{{customdata}}</b> (%{{x:.2f}}Y): %{{y:.3f}}%<extra></extra>",
        ))
        fig.add_trace(go.Scatter(
            x=x_yrs, y=y_b, customdata=tenors, mode="lines+markers", name=f"{curve_b} (%)",
            line=dict(color="#fd7e14", width=2.5),
            hovertemplate=f"{curve_b} <b>%{{customdata}}</b> (%{{x:.2f}}Y): %{{y:.3f}}%<extra></extra>",
        ))
        fig.update_layout(yaxis_title="Yield (%)", template="plotly_white", margin=dict(l=40, r=20, t=20, b=38), legend=dict(orientation="h", y=1.15, x=0))
    else:
        # Spread mode (B - A in bps)
        spread_vals = [None if (v is None or pd.isna(v)) else float(v) for v in df["spread_bps"]]
        wb_w = max(0.35, min(0.85, (max(x_yrs) - min(x_yrs)) * 0.028)) if len(x_yrs) > 1 else 0.5
        fig.add_trace(go.Bar(
            x=x_yrs,
            y=spread_vals,
            customdata=tenors,
            width=wb_w,
            name=f"Spread: {curve_b} - {curve_a} (bps)",
            marker_color=["#198754" if (v is not None and v >= 0) else "#dc3545" for v in spread_vals],
            text=[f"{v:+.1f} bps" if v is not None else "" for v in spread_vals],
            textposition="auto",
            hovertemplate="<b>%{customdata}</b> (%{x:.2f}Y): %{y:+.1f} bps<extra></extra>",
        ))
        fig.update_layout(yaxis_title="Spread (bps)", template="plotly_white", margin=dict(l=40, r=20, t=20, b=38), legend=dict(orientation="h", y=1.15, x=0))
    apply_numeric_tenor_xaxis(fig, tenors, title="Maturity (Years)")

    return fig, _sg_json_safe_records(df)


@app.callback(
    Output("wb-fly-results-container", "children"),
    Input("wb-fly-calc-btn", "n_clicks"),
    State("wb-fly-curve-select", "value"),
    State("wb-fly-t1", "value"),
    State("wb-fly-t2", "value"),
    State("wb-fly-t3", "value"),
    prevent_initial_call=False,
)
def update_workbench_fly(n_clicks, curve_key, t1, t2, t3):
    curve_key = curve_key or "SGD-OIS"
    t1 = t1 or "2Y"
    t2 = t2 or "5Y"
    t3 = t3 or "10Y"

    try:
        fly = SingaporeRatesEngine.compute_butterfly_curvature(curve_key, t1, t2, t3)
    except Exception as e:
        return dbc.Alert(f"Cannot compute butterfly: {e}", color="warning", className="mb-0 py-2 small")

    return dbc.Row(
        className="g-2 text-center",
        children=[
            dbc.Col(
                dbc.Card(
                    className="p-2 border-0 bg-white shadow-sm",
                    children=[
                        html.Small("Fly Curvature [2×B - (W1+W3)]", className="text-muted d-block"),
                        html.H5(f"{fly['equal_weighted_fly_bps']:+.2f} bps", className="mb-0 fw-bold text-primary"),
                    ],
                ),
                width=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-2 border-0 bg-white shadow-sm",
                    children=[
                        html.Small("Duration-Weighted Fly", className="text-muted d-block"),
                        html.H5(f"{fly['duration_weighted_fly_bps']:+.2f} bps", className="mb-0 fw-bold text-dark"),
                    ],
                ),
                width=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-2 border-0 bg-white shadow-sm",
                    children=[
                        html.Small("Est. 3M Roll-Down", className="text-muted d-block"),
                        html.H5(f"{fly['roll_down_3m_bps']:+.2f} bps", className="mb-0 fw-bold text-success"),
                    ],
                ),
                width=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-2 border-0 bg-white shadow-sm",
                    children=[
                        html.Small(f"Belly ({t2}) vs Wings ({t1}/{t3})", className="text-muted d-block"),
                        html.Span(f"{fly['belly']['rate_pct']:.3f}% vs ({fly['wing1']['rate_pct']:.3f}% / {fly['wing2']['rate_pct']:.3f}%)", className="small fw-semibold"),
                    ],
                ),
                width=3,
            ),
        ],
    )


@app.callback(
    Output("wb-trade-rr-container", "children"),
    Input("wb-evaluate-rr-btn", "n_clicks"),
    State("wb-leg1-action", "value"),
    State("wb-leg1-curve", "value"),
    State("wb-leg1-tenor", "value"),
    State("wb-leg1-rate", "value"),
    State("wb-leg1-dv01", "value"),
    State("wb-leg2-action", "value"),
    State("wb-leg2-curve", "value"),
    State("wb-leg2-tenor", "value"),
    State("wb-leg2-rate", "value"),
    State("wb-leg2-dv01", "value"),
    State("wb-target-bps", "value"),
    State("wb-stop-bps", "value"),
    State("wb-holding-months", "value"),
    prevent_initial_call=False,
)
def evaluate_workbench_trade(
    n_clicks,
    l1_action, l1_curve, l1_tenor, l1_rate, l1_dv01,
    l2_action, l2_curve, l2_tenor, l2_rate, l2_dv01,
    target_bps, stop_bps, holding_months,
):
    try:
        leg1 = {
            "action": l1_action or "RECEIVE",
            "curve": l1_curve or "SGD-OIS",
            "tenor": l1_tenor or "5Y",
            "rate_pct": float(l1_rate or 2.327),
            "dv01": float(l1_dv01 or 25000),
        }
        leg2 = None
        if l2_action and l2_action != "NONE":
            leg2 = {
                "action": l2_action,
                "curve": l2_curve or "USD-OIS",
                "tenor": l2_tenor or "5Y",
                "rate_pct": float(l2_rate or 3.780),
                "dv01": float(l2_dv01 or 25000),
            }

        res = SingaporeRatesEngine.evaluate_trade_risk_reward(
            leg1=leg1,
            leg2=leg2,
            target_bps=float(target_bps or 28.9),
            stop_bps=float(stop_bps or 10.1),
            holding_months=int(holding_months or 3),
        )
    except Exception as e:
        return dbc.Alert(f"Trade evaluation error: {e}", color="danger", className="py-2 small mb-0")

    rr_badge_color = "success" if res["risk_reward_ratio"] >= 2.5 else ("warning" if res["risk_reward_ratio"] >= 1.5 else "danger")

    return dbc.Card(
        className="p-3 bg-white border shadow-sm",
        children=[
            dbc.Row(
                className="align-items-center mb-2",
                children=[
                    dbc.Col([
                        html.Span("Staged Expression: ", className="text-muted small"),
                        html.Strong(res["trade_description"], className="text-dark fs-6"),
                    ], width=7),
                    dbc.Col([
                        html.Span("Risk/Reward Ratio: ", className="text-muted small me-2"),
                        dbc.Badge(res["r_r_label"], color=rr_badge_color, className="fs-6 px-3 py-1 fw-bold"),
                    ], width=5, className="text-end"),
                ],
            ),
            html.Hr(className="my-2"),
            dbc.Row(
                className="g-2 text-center",
                children=[
                    dbc.Col([
                        html.Small("Net DV01", className="text-muted d-block"),
                        html.H6(f"${res['net_dv01']:,.0f}/bp", className="fw-bold mb-0 text-dark"),
                    ], width=2),
                    dbc.Col([
                        html.Small("Holding Carry & Roll", className="text-muted d-block"),
                        html.H6(f"{res['total_carry_bps']:+.1f} bps (${res['total_carry_dollars']:+,.0f})", className="fw-bold mb-0 text-info"),
                    ], width=3),
                    dbc.Col([
                        html.Small(f"Expected Gain (+{res['target_bps']} bps)", className="text-muted d-block"),
                        html.H6(f"+${res['expected_gain_dollars']:,.0f}", className="fw-bold mb-0 text-success"),
                    ], width=3),
                    dbc.Col([
                        html.Small(f"Max Loss (-{res['stop_bps']} bps)", className="text-muted d-block"),
                        html.H6(f"-${res['max_loss_dollars']:,.0f}", className="fw-bold mb-0 text-danger"),
                    ], width=4),
                ],
            ),
        ],
    )


def _build_sg_workbench_legs(l1_act, l1_curve, l1_tenor, l1_rate, l1_dv01, l2_act, l2_curve, l2_tenor, l2_rate, l2_dv01):
    """Build primary and optional hedge leg dicts for Trade Idea Funnel staging."""
    leg1 = {
        "action": l1_act or "RECEIVE",
        "curve": l1_curve or "SGD-OIS",
        "tenor": l1_tenor or "5Y",
        "rate_pct": float(l1_rate or 0.0),
        "dv01": float(l1_dv01 or 25000),
    }
    leg2 = None
    if l2_act and l2_act != "NONE":
        leg2 = {
            "action": l2_act,
            "curve": l2_curve or "USD-OIS",
            "tenor": l2_tenor or "5Y",
            "rate_pct": float(l2_rate or 0.0),
            "dv01": float(l2_dv01 or 25000),
        }
    return leg1, leg2


@app.callback(
    Output("sg-stage-feedback", "children"),
    Input("sg-stage-trade-btn", "n_clicks"),
    State("wb-leg1-action", "value"),
    State("wb-leg1-curve", "value"),
    State("wb-leg1-tenor", "value"),
    State("wb-leg1-rate", "value"),
    State("wb-leg1-dv01", "value"),
    State("wb-leg2-action", "value"),
    State("wb-leg2-curve", "value"),
    State("wb-leg2-tenor", "value"),
    State("wb-leg2-rate", "value"),
    State("wb-leg2-dv01", "value"),
    State("wb-target-bps", "value"),
    State("wb-stop-bps", "value"),
    State("wb-holding-months", "value"),
    prevent_initial_call=True,
)
def stage_singapore_trade_idea(
    n_clicks,
    l1_action, l1_curve, l1_tenor, l1_rate, l1_dv01,
    l2_action, l2_curve, l2_tenor, l2_rate, l2_dv01,
    target_bps, stop_bps, holding_months,
):
    """Stage evaluated Singapore workbench trade expression to Trade Idea Funnel."""
    if not n_clicks:
        return dbc.Alert("Click 'Stage to Trade Funnel' to stage a trade.", color="info", className="mt-2 mb-0 small")
    leg1, leg2 = _build_sg_workbench_legs(
        l1_action, l1_curve, l1_tenor, l1_rate, l1_dv01,
        l2_action, l2_curve, l2_tenor, l2_rate, l2_dv01,
    )
    legs_desc = [f"{leg1['action']} {leg1['curve']} {leg1['tenor']} @ {leg1['rate_pct']:.3f}%"]
    if leg2 is not None:
        legs_desc.append(f"{leg2['action']} {leg2['curve']} {leg2['tenor']} @ {leg2['rate_pct']:.3f}%")
    try:
        res = SingaporeRatesEngine.evaluate_trade_risk_reward(
            leg1=leg1, leg2=leg2, target_bps=float(target_bps or 25.0),
            stop_bps=float(stop_bps or 10.0), holding_months=int(holding_months or 3),
        )
        net_dv01, carry_bps = res.get("net_dv01"), res.get("total_carry_bps")
        rationale = f"R:R={res.get('r_r_label', 'N/A')} | Target={target_bps}bps Stop={stop_bps}bps ({holding_months}M)"
    except Exception:
        net_dv01, carry_bps = leg1["dv01"], None
        rationale = f"Target={target_bps}bps Stop={stop_bps}bps ({holding_months}M)"
    return stage_rates_trade_idea(
        structure=f"{leg1['curve']} {leg1['tenor']} Workbench Trade",
        legs=legs_desc,
        dv01=net_dv01,
        carry_roll_bps=carry_bps,
        z_score=None,
        source_page="/singapore-rates",
        currency=str(leg1["curve"]).split("-")[0][:3],
        rationale=rationale,
    )

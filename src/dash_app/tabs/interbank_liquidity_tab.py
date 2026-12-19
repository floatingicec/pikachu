# -*- coding: utf-8 -*-
"""
Interbank Liquidity Dashboard Tab: Singapore (SGD) & India (INR)
================================================================
Institutional quantitative liquidity dashboard providing:
1. Singapore (SGD): SORA vs. MAS Standing Facility Corridor, Compounded SORA (1M, 3M, 6M),
   SORA OIS Curve Spreads, and 6-Factor SGD Liquidity Stress Gauge.
2. India (INR): RBI Monetary Policy Corridor (MSF, Repo, SDF), Overnight Money Markets
   (WACR, TREPS, MIBOR), Net System LAF Liquidity (Surplus/Deficit), and NDOIS IMM Mispricing.
3. Cross-Market Transmission: Normalized comparison table of operating frameworks, corridors,
   curve slopes, and stress regimes across Singapore, India, and US.
"""

from __future__ import annotations

import datetime
from datetime import date
import logging
from typing import Dict, Any, List

import pandas as pd
from dash import html, dcc, dash_table, Input, Output, callback
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import plotly.graph_objects as go

from src.dash_app.app import app
from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine
from src.dash_app.tabs.india_rates_tab import render_india_liquidity_dashboard


logger = logging.getLogger(__name__)


def layout() -> html.Div:
    """Build the Singapore & India Interbank Liquidity dashboard layout."""
    return html.Div(
        className="p-3",
        children=[
            # Header Card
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
                                            "🏛️ Singapore & India Interbank Liquidity Monitor",
                                            className="mb-1 fw-bold text-white",
                                        ),
                                        html.P(
                                            "Central bank policy rate corridors (MAS & RBI), cash interbank benchmarks (SORA, WACR, TREPS, MIBOR), "
                                            "system liquidity surplus/deficit, and NDOIS / SORA OIS term-structure analytics.",
                                            className="mb-0 text-muted small",
                                        ),
                                    ],
                                    width="auto",
                                ),
                                dbc.Col(
                                    className="text-end",
                                    children=[
                                        html.Span("Provenances: ", className="small text-muted me-1"),
                                        dbc.Badge("MAS eServices", color="info", className="me-1"),
                                        dbc.Badge("RBI CIMS / MMO", color="success", className="me-1"),
                                        dbc.Badge("CCIL / FBIL", color="warning", className="me-1"),
                                        dbc.Badge("Bloomberg Curves", color="secondary"),
                                    ],
                                    width="auto",
                                ),
                            ],
                        ),
                    ],
                ),
            ),

            # Controls: Lookback selection and Refresh
            dbc.Card(
                className="mb-3 border-0 shadow-sm",
                children=dbc.CardBody(
                    className="py-2 px-3",
                    children=[
                        dbc.Row(
                            className="align-items-center g-2",
                            children=[
                                dbc.Col(
                                    html.Span("Analysis Horizon:", className="small fw-bold text-secondary"),
                                    width="auto",
                                ),
                                dbc.Col(
                                    dcc.RadioItems(
                                        id="liq-lookback-selector",
                                        options=[
                                            {"label": " 30 Days ", "value": 30},
                                            {"label": " 90 Days ", "value": 90},
                                            {"label": " 180 Days ", "value": 180},
                                            {"label": " 1 Year ", "value": 365},
                                        ],
                                        value=90,
                                        inline=True,
                                        inputClassName="me-1",
                                        labelClassName="me-3 small text-secondary",
                                    ),
                                    width="auto",
                                ),
                                dbc.Col(
                                    dbc.Button(
                                        "🔄 Refresh Liquidity Data",
                                        id="liq-refresh-btn",
                                        size="sm",
                                        color="primary",
                                        className="float-end",
                                    ),
                                ),
                            ],
                        )
                    ]
                )
            ),

            # Main Tabs Container
            dbc.Tabs(
                id="interbank-liquidity-tabs",
                active_tab="tab-singapore",
                className="mb-3",
                children=[
                    dbc.Tab(label="🇸🇬 Singapore (SGD SORA)", tab_id="tab-singapore"),
                    dbc.Tab(label="🇮🇳 India (INR RBI & WACR)", tab_id="tab-india"),
                    dbc.Tab(label="🌐 Cross-Market Transmission", tab_id="tab-cross-market"),
                ],
            ),

            # Dynamic Content Area
            html.Div(id="interbank-liquidity-tab-content"),
        ],
    )


# -----------------------------------------------------------------------------
# CALLBACK: Render Active Tab Content
# -----------------------------------------------------------------------------

@app.callback(
    Output("interbank-liquidity-tab-content", "children"),
    [
        Input("interbank-liquidity-tabs", "active_tab"),
        Input("liq-lookback-selector", "value"),
        Input("liq-refresh-btn", "n_clicks"),
    ],
)
def render_tab_content(active_tab: str, lookback_days: int, n_clicks: int) -> html.Div:
    """Render the view based on the selected tab."""
    lookback = lookback_days or 90

    if active_tab == "tab-singapore":
        return _render_singapore_view(lookback)
    elif active_tab == "tab-india":
        return _render_india_view(lookback)
    elif active_tab == "tab-cross-market":
        return _render_cross_market_view()

    return html.Div("Select a tab above.")


# -----------------------------------------------------------------------------
# 1. SINGAPORE TAB RENDERER
# -----------------------------------------------------------------------------

def _render_singapore_view(lookback_days: int) -> html.Div:
    """Render Singapore (SGD) SORA and funding liquidity view."""
    sg = InterbankLiquidityEngine.get_singapore_liquidity_summary(lookback_days=lookback_days)

    # Metric KPI Cards
    kpis = dbc.Row(
        className="g-3 mb-3",
        children=[
            dbc.Col(
                dbc.Card(
                    className="p-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("SORA 1M OIS Front Rate", className="text-muted d-block"),
                        html.H3(f"{sg['sora_current']:.4f}%", className="fw-bold my-1 text-primary"),
                        html.Small(
                            f"1D Change: {sg['sora_1d_change_bps']:+.1f} bps | As of {sg['as_of_date']}",
                            className="text-muted",
                        ),
                    ],
                ),
                width=12, md=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("30D Rolling Statistical Envelope", className="text-muted d-block"),
                        html.H4(
                            f"{sg['band_lower_rate']:.2f}% — {sg['band_upper_rate']:.2f}%",
                            className="fw-bold my-1 text-info",
                        ),
                        html.Small(f"30D Mean ± 1.5σ · 2Y-1M Slope {sg.get('slope_2y1m_bps', 0.0):+.1f} bps", className="text-muted"),
                    ],
                ),
                width=12, md=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("Composite SGD Funding Stress", className="text-muted d-block"),
                        html.H3(
                            f"{sg['composite_stress_z']:+.2f}σ",
                            className=f"fw-bold my-1 text-{sg['badge_color']}",
                        ),
                        dbc.Badge(sg["regime_label"], color=sg["badge_color"], className="px-2 py-1"),
                    ],
                ),
                width=12, md=3,
            ),
            dbc.Col(
                dbc.Card(
                    className="p-3 border-0 shadow-sm text-center",
                    children=[
                        html.Small("MAS Operating Framework", className="text-muted d-block"),
                        html.H5("S$NEER FX Band", className="fw-bold my-1 text-success"),
                        html.Small("Liquidity neutralized via MAS Bills (~3% MCB)", className="text-muted"),
                    ],
                ),
                width=12, md=3,
            ),
        ],
    )

    # Chart 1: SORA vs. MAS Corridor History
    hist = sg.get("sora_history", [])
    df_hist = pd.DataFrame(hist)
    
    fig_corridor = go.Figure()
    if not df_hist.empty:
        fig_corridor.add_trace(
            go.Scatter(
                x=df_hist["date"],
                y=df_hist["band_upper"],
                mode="lines",
                name="30D Rolling +1.5σ",
                line=dict(color="#dc3545", dash="dash", width=1.5),
            )
        )
        fig_corridor.add_trace(
            go.Scatter(
                x=df_hist["date"],
                y=df_hist["band_lower"],
                mode="lines",
                name="30D Rolling -1.5σ",
                line=dict(color="#198754", dash="dash", width=1.5),
                fill="tonexty",
                fillcolor="rgba(13, 110, 253, 0.08)",
            )
        )
        fig_corridor.add_trace(
            go.Scatter(
                x=df_hist["date"],
                y=df_hist["sora_rate"],
                mode="lines+markers",
                name="SGD-OIS 1M Rate",
                line=dict(color="#0d6efd", width=2.5),
                marker=dict(size=4),
            )
        )
        if "ois_2y" in df_hist.columns:
            fig_corridor.add_trace(
                go.Scatter(
                    x=df_hist["date"],
                    y=df_hist["ois_2y"],
                    mode="lines",
                    name="SGD-OIS 2Y Rate",
                    line=dict(color="#f59e0b", width=1.8, dash="dot"),
                )
            )
    fig_corridor.update_layout(
        title="SORA 1M OIS Trajectory & 30D Statistical Envelope",
        template="plotly_dark",
        height=360,
        margin=dict(l=40, r=20, t=50, b=40),
        legend=dict(orientation="h", y=1.12, x=0),
        yaxis_title="Interest Rate (%)",
        xaxis_title="Date",
    )

    # Chart 2: SORA OIS Term Structure (Proportional Numeric Maturity Axis)
    sora_curve = pd.DataFrame(sg.get("sora_curve", []))
    fig_curve = go.Figure()
    if not sora_curve.empty and "tenor" in sora_curve.columns:
        from src.analytics.curves.tenor_utils import apply_numeric_tenor_xaxis, tenor_sort_key, tenor_to_years
        sora_curve = sora_curve.copy()
        sora_curve["_sort_k"] = sora_curve["tenor"].map(tenor_sort_key)
        sora_curve = sora_curve.sort_values("_sort_k", kind="mergesort").drop(columns=["_sort_k"]).reset_index(drop=True)
        sc_tenors = sora_curve["tenor"].astype(str).tolist()
        sc_x = [tenor_to_years(t) for t in sc_tenors]
        fig_curve.add_trace(
            go.Scatter(
                x=sc_x,
                y=sora_curve["rate_pct"],
                customdata=sc_tenors,
                mode="lines+markers",
                name="SORA OIS Curve (YCSW0527 Index)",
                line=dict(color="#6f42c1", width=2.5),
                marker=dict(size=7),
                hovertemplate="SORA <b>%{customdata}</b> (%{x:.2f}Y): %{y:.3f}%<extra></extra>",
            )
        )
        apply_numeric_tenor_xaxis(fig_curve, sc_tenors, title="Maturity (Years)")
    fig_curve.update_layout(
        title="SORA OIS Curve Term Structure (Proportional Maturity Axis)",
        template="plotly_dark",
        height=360,
        margin=dict(l=40, r=20, t=50, b=40),
        yaxis_title="Rate (% p.a.)",
    )

    # 6-Factor Pillar Stress Table
    pillars = sg.get("stress_pillars", [])
    pillar_cols = [
        {"name": "Liquidity Stress Pillar", "id": "pillar"},
        {"name": "Current Raw Metric", "id": "raw_value"},
        {"name": "Standardized Z-Score", "id": "z_score"},
        {"name": "Stress Interpretation", "id": "signal"},
    ]

    return html.Div([
        kpis,
        dbc.Row(
            className="g-3 mb-3",
            children=[
                dbc.Col(dbc.Card(className="p-3 border-0 shadow-sm", children=dcc.Graph(figure=fig_corridor)), width=12, lg=7),
                dbc.Col(dbc.Card(className="p-3 border-0 shadow-sm", children=dcc.Graph(figure=fig_curve)), width=12, lg=5),
            ],
        ),
        dbc.Card(
            className="p-3 border-0 shadow-sm mb-3",
            children=[
                html.H6("🌊 SGD 6-Factor Liquidity Stress Breakdown", className="fw-bold mb-2"),
                PerspectiveDataTable(
                    columns=pillar_cols,
                    data=pillars,
                    style_as_list_view=True,
                    style_header={"backgroundColor": "#f8f9fa", "fontWeight": "bold", "color": "#495057"},
                    style_cell={"padding": "8px 12px", "fontSize": "13px"},
                    style_data_conditional=[
                        {
                            "if": {"filter_query": "{z_score} > 0.5"},
                            "color": "#dc3545",
                            "fontWeight": "bold",
                        },
                        {
                            "if": {"filter_query": "{z_score} < -0.5"},
                            "color": "#198754",
                            "fontWeight": "bold",
                        },
                    ],
                ),
            ],
        ),
    ])


# -----------------------------------------------------------------------------
# 2. INDIA TAB RENDERER
# -----------------------------------------------------------------------------

def _render_india_view(lookback_days: int) -> html.Div:
    return render_india_liquidity_dashboard(lookback_days)


# -----------------------------------------------------------------------------
# 3. CROSS-MARKET COMPARISON RENDERER
# -----------------------------------------------------------------------------

def _render_cross_market_view() -> html.Div:
    """Render cross-market institutional liquidity comparison table."""
    comp = InterbankLiquidityEngine.get_comparative_summary()
    table_data = comp.get("comparison_table", [])

    cols = [
        {"name": "Liquidity & Policy Dimension", "id": "metric"},
        {"name": "🇸🇬 Singapore (SGD)", "id": "singapore_sgd"},
        {"name": "🇮🇳 India (INR)", "id": "india_inr"},
        {"name": "🇺🇸 United States (USD)", "id": "us_usd"},
    ]

    return html.Div([
        dbc.Card(
            className="p-4 border-0 shadow-sm mb-3",
            children=[
                html.H5("🌐 Central Bank Operating Framework & Liquidity Transmission Comparison", className="fw-bold mb-3 text-dark"),
                html.P(
                    "Direct institutional comparison of policy rate corridors, liquidity balance mechanisms, and money market transmission "
                    "across the Monetary Authority of Singapore (MAS), Reserve Bank of India (RBI), and Federal Reserve (Fed).",
                    className="text-muted small mb-3",
                ),
                PerspectiveDataTable(
                    columns=cols,
                    data=table_data,
                    style_as_list_view=True,
                    style_header={"backgroundColor": "#1a1f2c", "fontWeight": "bold", "color": "#ffffff"},
                    style_cell={"padding": "12px 14px", "fontSize": "14px", "whiteSpace": "normal"},
                    style_cell_conditional=[
                        {"if": {"column_id": "metric"}, "fontWeight": "bold", "width": "22%"},
                        {"if": {"column_id": "singapore_sgd"}, "width": "26%"},
                        {"if": {"column_id": "india_inr"}, "width": "26%"},
                        {"if": {"column_id": "us_usd"}, "width": "26%"},
                    ],
                ),
            ],
        ),
    ])

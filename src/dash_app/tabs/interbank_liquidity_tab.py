# -*- coding: utf-8 -*-
"""
Interbank Liquidity & Cash Corridor Monitor (RBI & APAC)
======================================================
Focused interbank liquidity monitor for:
1. India (INR): RBI Monetary Policy Corridor (MSF, Repo, SDF), Overnight Money Markets
   (WACR, TREPS, MIBOR), Net System LAF Liquidity (Surplus/Deficit), and NDOIS IMM Mispricing.
2. Cross-Market Transmission: Normalized comparison table of operating frameworks, corridors,
   curve slopes, and stress regimes across Singapore, India, and US.

Singapore SORA OIS, S$NEER basket, and 6-factor SGD stress analytics live exclusively on
/singapore-rates (single source of truth).
"""

from __future__ import annotations

import datetime
import logging

from dash import html, dcc, Input, Output
import dash_bootstrap_components as dbc

from src.dash_app.app import app
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.rates_desk_chrome import DataStatus, render_rates_provenance_bar
from src.dash_app.tabs.india_rates_tab import render_india_liquidity_dashboard
from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine

logger = logging.getLogger(__name__)


def _render_singapore_redirect_card() -> dbc.Alert:
    """Render concise redirect notice pointing users to /singapore-rates."""
    return dbc.Alert(
        [
            html.Strong("Singapore SORA & SGD Liquidity moved: "),
            html.Span(
                "SORA OIS curves, S$NEER basket yields, and the 6-factor SGD liquidity stress gauge "
                "now live exclusively on the dedicated Singapore Rates desk. "
            ),
            dcc.Link(
                "Open Singapore Rates (/singapore-rates) →",
                href="/singapore-rates",
                className="alert-link fw-semibold",
            ),
        ],
        color="info",
        className="mb-3 py-2 small",
    )


def layout() -> html.Div:
    """Build the Interbank Liquidity & Cash Corridor Monitor (RBI & APAC) layout."""
    return html.Div(
        className="p-3",
        children=[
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
                                            "🏛️ Interbank Liquidity & Cash Corridor Monitor (RBI & APAC)",
                                            className="mb-1 fw-bold text-white",
                                        ),
                                        html.P(
                                            "Central bank policy rate corridors (RBI & APAC), cash interbank benchmarks (WACR, TREPS, MIBOR), "
                                            "system liquidity surplus/deficit, and cross-market operating framework transmission.",
                                            className="mb-0 text-muted small",
                                        ),
                                    ],
                                    width="auto",
                                ),
                                dbc.Col(
                                    className="text-end",
                                    children=[
                                        html.Span("Provenances: ", className="small text-muted me-1"),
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
            render_rates_provenance_bar(
                status=DataStatus.VALID,
                as_of_date=datetime.date.today().isoformat(),
                source="InterbankLiquidityEngine / Unified DAO (RBI & APAC)",
                snapshot_id="INTERBANK-LIQUIDITY",
            ),
            _render_singapore_redirect_card(),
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
                    ],
                ),
            ),
            dbc.Tabs(
                id="interbank-liquidity-tabs",
                active_tab="tab-india",
                className="mb-3",
                children=[
                    dbc.Tab(label="🇮🇳 India (INR RBI & WACR)", tab_id="tab-india"),
                    dbc.Tab(label="🌐 Cross-Market Transmission", tab_id="tab-cross-market"),
                ],
            ),
            html.Div(id="interbank-liquidity-tab-content"),
        ],
    )


@app.callback(
    Output("interbank-liquidity-tab-content", "children"),
    [
        Input("interbank-liquidity-tabs", "active_tab"),
        Input("liq-lookback-selector", "value"),
        Input("liq-refresh-btn", "n_clicks"),
    ],
)
def render_tab_content(active_tab: str, lookback_days: int, n_clicks: int) -> html.Div:
    """Render the active liquidity tab, redirecting legacy Singapore requests."""
    lookback = lookback_days or 90
    if active_tab == "tab-singapore":
        return _render_singapore_redirect_card()
    if active_tab == "tab-india":
        return _render_india_view(lookback)
    if active_tab == "tab-cross-market":
        return _render_cross_market_view()
    return html.Div("Select a tab above.")


def _render_india_view(lookback_days: int) -> html.Div:
    return render_india_liquidity_dashboard(lookback_days)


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

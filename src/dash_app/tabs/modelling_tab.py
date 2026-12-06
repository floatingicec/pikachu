# -*- coding: utf-8 -*-
"""
AI Profitability & Valuation Modelling Dashboard Tab
Interactive 3-Stage Dynamic Financial Calibration Engine with Real-Time Sliders and Manual Parameter Overrides.
"""

from __future__ import annotations
from dash import html, dcc, Input, Output, State, no_update
from src.dash_app.app import app
import dash_bootstrap_components as dbc
from dash_iconify import DashIconify
import plotly.graph_objects as go
import numpy as np
import pandas as pd

from src.pricing.ai_profitability_model import (
    AIProfitabilityModel,
    ModelParameters,
    PRESET_SCENARIOS,
    INDUSTRY_BENCHMARKS,
)

DARK_LAYOUT_BASE = dict(
    paper_bgcolor="rgba(15, 23, 42, 0.75)",
    plot_bgcolor="rgba(15, 23, 42, 0.55)",
    font=dict(color="#e2e8f0", family="Inter, system-ui, sans-serif", size=11),
    margin=dict(l=55, r=30, t=45, b=45),
)


def _style_fig(fig: go.Figure, **kwargs) -> go.Figure:
    layout_args = {**DARK_LAYOUT_BASE, **kwargs}
    fig.update_layout(**layout_args)
    fig.update_xaxes(gridcolor="rgba(148, 163, 184, 0.1)", zerolinecolor="rgba(148, 163, 184, 0.2)")
    fig.update_yaxes(gridcolor="rgba(148, 163, 184, 0.1)", zerolinecolor="rgba(148, 163, 184, 0.2)")
    return fig


def _format_currency_trillion(val: float) -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}${val:,.2f}T"


def layout():
    return html.Div(
        className="p-3",
        children=[
            dbc.Row(
                className="mb-3 align-items-center",
                children=[
                    dbc.Col(
                        [
                            html.Div(
                                [
                                    html.H4(
                                        "AI Profitability & Valuation Modelling",
                                        className="text-white fw-bold mb-0 d-inline-block me-2",
                                    ),
                                    dbc.Badge(
                                        "GMF Research Calibration Engine",
                                        color="primary",
                                        className="me-2",
                                    ),
                                    dbc.Badge(
                                        "Live Dynamic Sliders Enabled",
                                        color="success",
                                    ),
                                ],
                                className="d-flex align-items-center mb-1",
                            ),
                            html.Small(
                                "Drag the sliders below to dynamically recalculate AI valuation, ROIC, Tobin's Q, cash flows, and break-even scale in real-time.",
                                className="text-secondary",
                            ),
                        ],
                        md=8,
                    ),
                    dbc.Col(
                        [
                            html.Div(
                                [
                                    dbc.Button(
                                        [DashIconify(icon="akar-icons:arrow-counter-clockwise", className="me-1"), "Reset Baseline"],
                                        id="model-btn-reset",
                                        color="secondary",
                                        outline=True,
                                        size="sm",
                                        className="me-2",
                                    ),
                                    dbc.Button(
                                        [DashIconify(icon="akar-icons:info", className="me-1"), "Methodology"],
                                        id="model-btn-info-toggle",
                                        color="info",
                                        outline=True,
                                        size="sm",
                                    ),
                                ],
                                className="d-flex justify-content-end",
                            )
                        ],
                        md=4,
                    ),
                ],
            ),

            dbc.Card(
                className="bg-dark border-secondary mb-3 shadow-sm",
                children=[
                    dbc.CardBody(
                        className="py-2 px-3",
                        children=[
                            html.Div(
                                [
                                    html.Span(
                                        "Preset Scenarios: ",
                                        className="fw-bold text-light me-3 small",
                                    ),
                                    dbc.RadioItems(
                                        id="model-scenario-selector",
                                        options=[
                                            {"label": "Scenario 1: Power + Software (Bull +$10T)", "value": "scenario_1"},
                                            {"label": "Scenario 2: Enterprise IT 2.0 (Baseline +$3.1T)", "value": "scenario_2"},
                                            {"label": "Scenario 3: Cloud 2.0 (Feature -$1.2T)", "value": "scenario_3"},
                                            {"label": "Scenario 4: Utility (Commoditized -$7.9T)", "value": "scenario_4"},
                                            {"label": "Custom (Manual Drag Overrides)", "value": "custom"},
                                        ],
                                        value="scenario_2",
                                        inline=True,
                                        className="small d-inline-block",
                                        inputClassName="me-1",
                                        labelClassName="me-3 text-secondary",
                                    ),
                                ],
                                className="d-flex align-items-center flex-wrap",
                            )
                        ],
                    )
                ],
            ),

            html.Div(id="model-kpi-container", className="mb-3"),

            dbc.Row(
                [
                    dbc.Col(
                        md=4,
                        children=[
                            dbc.Card(
                                className="bg-dark border-secondary shadow-sm mb-3",
                                children=[
                                    dbc.CardHeader(
                                        html.Div(
                                            [
                                                DashIconify(icon="akar-icons:settings-horizontal", className="me-2 text-primary"),
                                                html.Span("Dynamic Parameter Controls", className="fw-bold text-white"),
                                                dbc.Badge("Live Drag Mode", color="info", className="ms-auto"),
                                            ],
                                            className="d-flex align-items-center",
                                        ),
                                        className="py-2 bg-transparent border-secondary",
                                    ),
                                    dbc.CardBody(
                                        className="p-3",
                                        children=[
                                            html.Div(
                                                [
                                                    html.H6("1. Narrative & Scale Horizon", className="text-primary small fw-bold mb-2"),
                                                    html.Div(
                                                        [
                                                            html.Div(
                                                                [
                                                                    html.Label("Terminal AI Revenue % Global GDP (σ*)", className="small text-light mb-0 fw-semibold"),
                                                                    html.Span(id="lbl-sigma-star", className="badge bg-primary ms-auto font-monospace"),
                                                                ],
                                                                className="d-flex align-items-center mb-1",
                                                            ),
                                                            dcc.Slider(
                                                                id="param-sigma-star",
                                                                min=0.002,
                                                                max=0.08,
                                                                step=0.001,
                                                                value=0.02,
                                                                updatemode="drag",
                                                                marks={0.005: "0.5%", 0.02: "2.0%", 0.03: "3.0%", 0.05: "5.0%", 0.08: "8.0%"},
                                                                className="mb-3",
                                                            ),
                                                        ]
                                                    ),
                                                    html.Div(
                                                        [
                                                            html.Div(
                                                                [
                                                                    html.Label("Waiting Horizon (T Years to Explosion)", className="small text-light mb-0 fw-semibold"),
                                                                    html.Span(id="lbl-T", className="badge bg-primary ms-auto font-monospace"),
                                                                ],
                                                                className="d-flex align-items-center mb-1",
                                                            ),
                                                            dcc.Slider(
                                                                id="param-T",
                                                                min=0,
                                                                max=10,
                                                                step=0.25,
                                                                value=5.0,
                                                                updatemode="drag",
                                                                marks={0: "0Y", 2: "2Y", 5: "5Y", 8: "8Y", 10: "10Y"},
                                                                className="mb-3",
                                                            ),
                                                        ]
                                                    ),
                                                ],
                                                className="mb-3 pb-2 border-bottom border-secondary",
                                            ),

                                            html.Div(
                                                [
                                                    html.H6("2. Technology & Unit Economics", className="text-info small fw-bold mb-2"),
                                                    html.Div(
                                                        [
                                                            html.Div(
                                                                [
                                                                    html.Label("Sales-to-Capital Ratio (s = Annual Rev / Capex)", className="small text-light mb-0 fw-semibold"),
                                                                    html.Span(id="lbl-s", className="badge bg-info ms-auto font-monospace"),
                                                                ],
                                                                className="d-flex align-items-center mb-1",
                                                            ),
                                                            dcc.Slider(
                                                                id="param-s",
                                                                min=0.3,
                                                                max=2.0,
                                                                step=0.02,
                                                                value=1.0,
                                                                updatemode="drag",
                                                                marks={0.4: "0.4x", 0.7: "0.7x", 1.0: "1.0x", 1.5: "1.5x", 2.0: "2.0x"},
                                                                className="mb-3",
                                                            ),
                                                        ]
                                                    ),
                                                    html.Div(
                                                        [
                                                            html.Div(
                                                                [
                                                                    html.Label("EBITDA Margin (m)", className="small text-light mb-0 fw-semibold"),
                                                                    html.Span(id="lbl-m", className="badge bg-info ms-auto font-monospace"),
                                                                ],
                                                                className="d-flex align-items-center mb-1",
                                                            ),
                                                            dcc.Slider(
                                                                id="param-m",
                                                                min=0.15,
                                                                max=0.75,
                                                                step=0.01,
                                                                value=0.50,
                                                                updatemode="drag",
                                                                marks={0.20: "20%", 0.35: "35%", 0.50: "50%", 0.65: "65%", 0.75: "75%"},
                                                                className="mb-3",
                                                            ),
                                                        ]
                                                    ),
                                                    html.Div(
                                                        [
                                                            html.Div(
                                                                [
                                                                    html.Label("Annual Depreciation Rate (δ)", className="small text-light mb-0 fw-semibold"),
                                                                    html.Span(id="lbl-delta", className="badge bg-info ms-auto font-monospace"),
                                                                ],
                                                                className="d-flex align-items-center mb-1",
                                                            ),
                                                            dcc.Slider(
                                                                id="param-delta",
                                                                min=0.10,
                                                                max=0.40,
                                                                step=0.01,
                                                                value=0.25,
                                                                updatemode="drag",
                                                                marks={0.15: "15% (6.7Y)", 0.25: "25% (4Y)", 0.33: "33% (3Y)"},
                                                                className="mb-3",
                                                            ),
                                                        ]
                                                    ),
                                                ],
                                                className="mb-3 pb-2 border-bottom border-secondary",
                                            ),

                                            html.Div(
                                                [
                                                    html.H6("3. Capital & Valuation Anchors", className="text-warning small fw-bold mb-2"),
                                                    html.Div(
                                                        [
                                                            html.Div(
                                                                [
                                                                    html.Label("Initial Cumulative Capex C ($T)", className="small text-light mb-0 fw-semibold"),
                                                                    html.Span(id="lbl-C", className="badge bg-warning text-dark ms-auto font-monospace"),
                                                                ],
                                                                className="d-flex align-items-center mb-1",
                                                            ),
                                                            dcc.Slider(
                                                                id="param-C",
                                                                min=0.5,
                                                                max=5.0,
                                                                step=0.1,
                                                                value=2.0,
                                                                updatemode="drag",
                                                                marks={1.0: "$1T", 2.0: "$2T", 3.5: "$3.5T", 5.0: "$5T"},
                                                                className="mb-3",
                                                            ),
                                                        ]
                                                    ),
                                                    html.Div(
                                                        [
                                                            html.Div(
                                                                [
                                                                    html.Label("Current Market AI Pricing M₀ ($T)", className="small text-light mb-0 fw-semibold"),
                                                                    html.Span(id="lbl-M0", className="badge bg-warning text-dark ms-auto font-monospace"),
                                                                ],
                                                                className="d-flex align-items-center mb-1",
                                                            ),
                                                            dcc.Slider(
                                                                id="param-M0",
                                                                min=1.0,
                                                                max=12.0,
                                                                step=0.25,
                                                                value=5.5,
                                                                updatemode="drag",
                                                                marks={2.0: "$2T", 5.5: "$5.5T", 8.0: "$8T", 11.0: "$11T"},
                                                                className="mb-3",
                                                            ),
                                                        ]
                                                    ),
                                                ],
                                                className="mb-3 pb-2 border-bottom border-secondary",
                                            ),

                                            dbc.Accordion(
                                                [
                                                    dbc.AccordionItem(
                                                        title="4. Macro Environment Parameters (r, g, Tax, GDP)",
                                                        children=[
                                                            html.Div(
                                                                [
                                                                    html.Div(
                                                                        [
                                                                            html.Div(
                                                                                [
                                                                                    html.Label("Cost of Capital / Discount Rate (r)", className="small text-secondary mb-0"),
                                                                                    html.Span(id="lbl-r", className="badge bg-secondary ms-auto font-monospace"),
                                                                                ],
                                                                                className="d-flex align-items-center mb-1",
                                                                            ),
                                                                            dcc.Slider(
                                                                                id="param-r",
                                                                                min=5.0,
                                                                                max=15.0,
                                                                                step=0.25,
                                                                                value=8.5,
                                                                                updatemode="drag",
                                                                                marks={6.0: "6%", 8.5: "8.5%", 11.0: "11%", 14.0: "14%"},
                                                                                className="mb-2",
                                                                            ),
                                                                        ]
                                                                    ),
                                                                    html.Div(
                                                                        [
                                                                            html.Div(
                                                                                [
                                                                                    html.Label("Perpetual GDP Growth Rate (g)", className="small text-light mb-0"),
                                                                                    html.Span(id="lbl-g", className="badge bg-secondary ms-auto font-monospace"),
                                                                                ],
                                                                                className="d-flex align-items-center mb-1",
                                                                            ),
                                                                            dcc.Slider(
                                                                                id="param-g",
                                                                                min=1.0,
                                                                                max=9.0,
                                                                                step=0.25,
                                                                                value=4.0,
                                                                                updatemode="drag",
                                                                                marks={2.0: "2%", 4.0: "4%", 6.0: "6%", 9.0: "9%"},
                                                                                className="mb-2",
                                                                            ),
                                                                        ]
                                                                    ),
                                                                    html.Div(
                                                                        [
                                                                            html.Div(
                                                                                [
                                                                                    html.Label("Corporate Tax Rate (Tax)", className="small text-secondary mb-0"),
                                                                                    html.Span(id="lbl-tau", className="badge bg-secondary ms-auto font-monospace"),
                                                                                ],
                                                                                className="d-flex align-items-center mb-1",
                                                                            ),
                                                                            dcc.Slider(
                                                                                id="param-tau",
                                                                                min=10.0,
                                                                                max=35.0,
                                                                                step=1.0,
                                                                                value=21.0,
                                                                                updatemode="drag",
                                                                                marks={15.0: "15%", 21.0: "21%", 30.0: "30%"},
                                                                                className="mb-2",
                                                                            ),
                                                                        ]
                                                                    ),
                                                                    html.Div(
                                                                        [
                                                                            html.Div(
                                                                                [
                                                                                    html.Label("Global Nominal GDP G0 ($T)", className="small text-secondary mb-0"),
                                                                                    html.Span(id="lbl-G0", className="badge bg-secondary ms-auto font-monospace"),
                                                                                ],
                                                                                className="d-flex align-items-center mb-1",
                                                                            ),
                                                                            dcc.Slider(
                                                                                id="param-G0",
                                                                                min=80.0,
                                                                                max=180.0,
                                                                                step=5.0,
                                                                                value=120.0,
                                                                                updatemode="drag",
                                                                                marks={100.0: "$100T", 120.0: "$120T", 150.0: "$150T"},
                                                                                className="mb-2",
                                                                            ),
                                                                        ]
                                                                    ),
                                                                ]
                                                            )
                                                        ],
                                                    )
                                                ],
                                                start_collapsed=True,
                                                className="mb-3",
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                    dbc.Col(
                        md=8,
                        children=[
                            dbc.Card(
                                className="bg-dark border-secondary shadow-sm mb-3",
                                children=[
                                    dbc.CardHeader(
                                        dbc.Tabs(
                                            id="model-viz-tabs",
                                            active_tab="tab-waterfall",
                                            className="card-header-tabs",
                                            children=[
                                                dbc.Tab(label="Valuation Breakdown & Cash Flows", tab_id="tab-waterfall"),
                                                dbc.Tab(label="σ* vs Ψ Iso-Valuation Contours", tab_id="tab-iso"),
                                                dbc.Tab(label="2D Sensitivity Matrix", tab_id="tab-heatmap"),
                                                dbc.Tab(label="Tornado & Parameter Elasticity", tab_id="tab-tornado"),
                                                dbc.Tab(label="Cash Flow Schedule Table", tab_id="tab-table"),
                                                dbc.Tab(label="Single-Stock DCF & Risk", tab_id="tab-stock-dcf"),
                                            ],
                                        ),
                                        className="py-1 bg-transparent border-secondary",
                                    ),
                                    dbc.CardBody(
                                        className="p-3",
                                        children=[
                                            html.Div(id="model-viz-content"),
                                            html.Div(
                                                id="model-stock-dcf-panel",
                                                className="mt-3 pt-3 border-top border-secondary",
                                                children=[
                                                    dbc.Row([
                                                        dbc.Col([html.Strong("Single-Stock 3-Stage DCF & Desk Risk Context", className="text-info")], md=4),
                                                        dbc.Col([
                                                            dbc.Select(
                                                                id="model-stock-ticker",
                                                                options=[
                                                                    {"label": "NVDA US Equity (NVIDIA)", "value": "NVDA US Equity"},
                                                                    {"label": "AAPL US Equity (Apple)", "value": "AAPL US Equity"},
                                                                    {"label": "MSFT US Equity (Microsoft)", "value": "MSFT US Equity"},
                                                                    {"label": "SPX Index (S&P 500)", "value": "SPX Index"},
                                                                    {"label": "NDX Index (Nasdaq 100)", "value": "NDX Index"},
                                                                ],
                                                                value="NVDA US Equity",
                                                                className="bg-dark text-light border-secondary",
                                                            )
                                                        ], md=4),
                                                        dbc.Col([
                                                            dbc.InputGroup([
                                                                dbc.InputGroupText("WACC (%)", className="bg-dark text-light border-secondary"),
                                                                dbc.Input(id="model-stock-wacc", type="number", value=9.5, min=5.0, max=20.0, step=0.25, className="bg-dark text-light border-secondary"),
                                                            ], size="sm")
                                                        ], md=2),
                                                        dbc.Col([
                                                            dbc.InputGroup([
                                                                dbc.InputGroupText("Term g (%)", className="bg-dark text-light border-secondary"),
                                                                dbc.Input(id="model-stock-tg", type="number", value=3.5, min=1.0, max=6.0, step=0.25, className="bg-dark text-light border-secondary"),
                                                            ], size="sm")
                                                        ], md=2),
                                                    ], className="g-2 align-items-center mb-2"),
                                                    html.Div(id="model-stock-dcf-output"),
                                                ],
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                ]
            ),

            dbc.Modal(
                [
                    dbc.ModalHeader(
                        dbc.ModalTitle("📘 3-Stage AI Profitability & Valuation Methodology & Parameter Guide"),
                        className="bg-dark text-white border-secondary",
                    ),
                    dbc.ModalBody(
                        [
                            dbc.Tabs(
                                [
                                    dbc.Tab(
                                        label="📖 Overview & 3 Stages",
                                        tab_id="tab-method-overview",
                                        children=[
                                            html.Div(
                                                className="p-3 text-light",
                                                children=[
                                                    html.H6("Core Framework: Is AI Value Creation or Destruction?", className="fw-bold text-primary mb-2"),
                                                    html.P(
                                                        "This model evaluates the aggregate economic profitability of the global AI ecosystem (hyperscalers, chipmakers, datacenters, and enterprise software). "
                                                        "Rather than focusing purely on top-line revenue narrative, the framework decomposes enterprise value into three temporal cash-flow stages based on fundamental unit economics (GMF Research, 2026).",
                                                        className="small text-secondary mb-3",
                                                    ),
                                                    html.Div(
                                                        className="p-3 bg-black rounded border border-secondary mb-3",
                                                        children=[
                                                            html.Div("Net Increment Enterprise Value Formulation:", className="text-warning fw-bold small mb-2"),
                                                            html.Code("Net M = V_explosion + V_waiting - V_cost", className="d-block text-info fs-6 fw-bold mb-2"),
                                                            html.Ul(
                                                                [
                                                                    html.Li([html.Span("1. V_explosion (Terminal Scale PV): ", className="fw-bold text-success"), "The discounted present value of the perpetual steady-state economic profit once AI reaches mass market penetration."]),
                                                                    html.Li([html.Span("2. V_waiting (Interim Incubation Profit PV): ", className="fw-bold text-primary"), "The present value of after-tax operating earnings generated during the gestation/waiting period before the demand inflection point."]),
                                                                    html.Li([html.Span("3. V_cost (Cumulative Capex & Maintenance Burden PV): ", className="fw-bold text-danger"), "The present value of locked-in upfront infrastructure capital plus continuous ongoing depreciation replacement costs."]),
                                                                ],
                                                                className="small text-light mb-0",
                                                            ),
                                                        ],
                                                    ),
                                                    html.H6("The Real Option Floor (Rational Management Action)", className="fw-bold text-info mt-3 mb-1"),
                                                    html.P(
                                                        "If unit economics fail to clear the cost of capital (ROIC < r, resulting in Ψ < 0), rational corporate management will pause or abandon subsequent aggressive capacity expansion at horizon T. "
                                                        "Thus, the rational downside is floored at the interim waiting earnings minus sunk construction costs, rather than compounding indefinite value destruction.",
                                                        className="small text-secondary",
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),
                                    dbc.Tab(
                                        label="⚙️ Parameters Dictionary",
                                        tab_id="tab-method-params",
                                        children=[
                                            html.Div(
                                                className="p-3 text-light",
                                                style={"maxHeight": "550px", "overflowY": "auto"},
                                                children=[
                                                    html.H6("Detailed Parameter Dictionary & Financial Working", className="fw-bold text-primary mb-3"),
                                                    html.Table(
                                                        className="table table-dark table-sm table-striped table-bordered small align-middle",
                                                        children=[
                                                            html.Thead(
                                                                html.Tr(
                                                                    [
                                                                        html.Th("Symbol", style={"width": "12%"}),
                                                                        html.Th("Parameter Name", style={"width": "22%"}),
                                                                        html.Th("Baseline", style={"width": "10%"}),
                                                                        html.Th("Financial Meaning & Working", style={"width": "56%"}),
                                                                    ],
                                                                    className="text-info",
                                                                )
                                                            ),
                                                            html.Tbody(
                                                                [
                                                                    html.Tr([
                                                                        html.Td(html.Code("σ*", className="text-warning fw-bold")),
                                                                        html.Td("Terminal GDP Revenue Share"),
                                                                        html.Td("2.0%"),
                                                                        html.Td("The percentage of global nominal GDP captured as annual AI ecosystem revenue at steady state. Scales terminal annual revenue as Revenue_T = σ* · G₀ · (1+g)^T. For example, 2.0% of $120T GDP represents ~$2.4T/year in steady-state AI sales.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("T", className="text-warning fw-bold")),
                                                                        html.Td("Waiting Horizon (Years)"),
                                                                        html.Td("5.0 yrs"),
                                                                        html.Td("The incubation horizon (in years) before mass-scale demand explosion occurs. Drives the 'Patience Tax' discount factor A_T = [(1+g)/(1+r)]^T. Each 1-year delay erodes ~4.15% of terminal valuation.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("s", className="text-warning fw-bold")),
                                                                        html.Td("Sales-to-Capital Ratio"),
                                                                        html.Td("1.0x"),
                                                                        html.Td("Capital turnover efficiency: dollars of annual AI revenue generated per $1.00 of cumulative invested capital. Pure software is ~2.5x-3.5x, semiconductors ~1.0x, cloud hyperscalers ~0.9x-1.1x, utilities ~0.4x.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("m", className="text-warning fw-bold")),
                                                                        html.Td("EBITDA Margin"),
                                                                        html.Td("50.0%"),
                                                                        html.Td("Operating cash margin before interest, tax, depreciation, and amortization. Reflects unit pricing power and operational scalability.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("δ", className="text-warning fw-bold")),
                                                                        html.Td("Depreciation Rate"),
                                                                        html.Td("25.0%"),
                                                                        html.Td("Annual physical/technological depreciation of AI infrastructure assets (e.g. 25% = 4-year useful GPU/server life; 33% = 3-year life). Higher depreciation increases ongoing maintenance capex requirements.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("C", className="text-warning fw-bold")),
                                                                        html.Td("Cumulative Initial Capex"),
                                                                        html.Td("$2.0T"),
                                                                        html.Td("Total cumulative upfront infrastructure capital deployed during Phase 1 across GPUs, custom silicon, high-voltage power grids, and liquid-cooled datacenter facilities.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("M₀", className="text-warning fw-bold")),
                                                                        html.Td("Current Market Pricing"),
                                                                        html.Td("$5.5T"),
                                                                        html.Td("Total enterprise valuation premium currently priced into global AI public equities. Used as the benchmark to evaluate market over- or under-valuation.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("r", className="text-warning fw-bold")),
                                                                        html.Td("Cost of Capital (WACC)"),
                                                                        html.Td("8.5%"),
                                                                        html.Td("The hurdle rate / discount rate, structured as Risk-Free Rate (4.0%) + Equity Risk Premium (4.5%). Sets the required benchmark return for ROIC.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("g", className="text-warning fw-bold")),
                                                                        html.Td("Perpetual GDP Growth"),
                                                                        html.Td("4.0%"),
                                                                        html.Td("Long-term perpetual nominal global GDP growth rate. Enters Gordon Growth denominators (r - g = 4.5%).")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("τ", className="text-warning fw-bold")),
                                                                        html.Td("Corporate Tax Rate"),
                                                                        html.Td("21.0%"),
                                                                        html.Td("Effective corporate income tax rate applied to operating profits and depreciation tax shields.")
                                                                    ]),
                                                                    html.Tr([
                                                                        html.Td(html.Code("G₀", className="text-warning fw-bold")),
                                                                        html.Td("Global Nominal GDP"),
                                                                        html.Td("$120.0T"),
                                                                        html.Td("Base global economic output anchor (Trillion USD) used to scale GDP penetration percentages into actual currency cash flows.")
                                                                    ]),
                                                                ]
                                                            ),
                                                        ]
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),
                                    dbc.Tab(
                                        label="📐 Core Formulas & Math",
                                        tab_id="tab-method-math",
                                        children=[
                                            html.Div(
                                                className="p-3 text-light",
                                                children=[
                                                    html.H6("Key Analytical Derivations", className="fw-bold text-primary mb-3"),
                                                    dbc.Row(
                                                        [
                                                            dbc.Col(
                                                                dbc.Card(
                                                                    dbc.CardBody(
                                                                        [
                                                                            html.H6("1. Return on Invested Capital (ROIC)", className="fw-bold text-info"),
                                                                            html.Code("ROIC = (1 - τ) · (m · s - δ)", className="d-block p-2 bg-black rounded text-warning mb-2"),
                                                                            html.Small("After-tax operating profit generated per dollar of invested capital after deducting economic depreciation. Value is created if and only if ROIC > r.", className="text-secondary"),
                                                                        ]
                                                                    ),
                                                                    className="bg-dark border-secondary mb-3",
                                                                ),
                                                                md=6,
                                                            ),
                                                            dbc.Col(
                                                                dbc.Card(
                                                                    dbc.CardBody(
                                                                        [
                                                                            html.H6("2. Tobin's Q Multiplier", className="fw-bold text-info"),
                                                                            html.Code("Tobin's Q = ((ROIC - g) / (r - g)) + 1", className="d-block p-2 bg-black rounded text-warning mb-2"),
                                                                            html.Small("Enterprise value generated per $1 of replacement capital. Q > 1.0 indicates capital multiplication; Q < 1.0 indicates capital erosion.", className="text-secondary"),
                                                                        ]
                                                                    ),
                                                                    className="bg-dark border-secondary mb-3",
                                                                ),
                                                                md=6,
                                                            ),
                                                        ]
                                                    ),
                                                    dbc.Row(
                                                        [
                                                            dbc.Col(
                                                                dbc.Card(
                                                                    dbc.CardBody(
                                                                        [
                                                                            html.H6("3. Unit Revenue NPV (Ψ)", className="fw-bold text-info"),
                                                                            html.Code("Ψ = (ROIC - r) / [s · (r - g)] = (Tobin's Q - 1) / s", className="d-block p-2 bg-black rounded text-warning mb-2"),
                                                                            html.Small("The present value of excess economic profit created per $1.00 of steady-state annual revenue. If Ψ > 0, scaling revenue adds value; if Ψ < 0, scaling revenue destroys value.", className="text-secondary"),
                                                                        ]
                                                                    ),
                                                                    className="bg-dark border-secondary mb-3",
                                                                ),
                                                                md=6,
                                                            ),
                                                            dbc.Col(
                                                                dbc.Card(
                                                                    dbc.CardBody(
                                                                        [
                                                                            html.H6("4. Patience Tax Factor (A_T)", className="fw-bold text-info"),
                                                                            html.Code("A_T = [(1 + g) / (1 + r)]^T", className="d-block p-2 bg-black rounded text-warning mb-2"),
                                                                            html.Small("Compounded discount factor capturing the opportunity cost of capital during the waiting horizon. With g=4% and r=8.5%, A_T = 0.9585^T (~4.15% decay/year).", className="text-secondary"),
                                                                        ]
                                                                    ),
                                                                    className="bg-dark border-secondary mb-3",
                                                                ),
                                                                md=6,
                                                            ),
                                                        ]
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),
                                    dbc.Tab(
                                        label="📊 Industry Benchmarks",
                                        tab_id="tab-method-benchmarks",
                                        children=[
                                            html.Div(
                                                className="p-3 text-light",
                                                children=[
                                                    html.H6("Historical Cross-Industry Unit Economics Comparison", className="fw-bold text-primary mb-2"),
                                                    html.P(
                                                        "How AI's unit economics compare with established global industries (GMF Research Cross-Section):",
                                                        className="small text-secondary mb-3",
                                                    ),
                                                    html.Table(
                                                        className="table table-dark table-sm table-striped table-bordered small align-middle",
                                                        children=[
                                                            html.Thead(
                                                                html.Tr(
                                                                    [
                                                                        html.Th("Industry Sector"),
                                                                        html.Th("GDP Share (σ)"),
                                                                        html.Th("Sales/Cap (s)"),
                                                                        html.Th("EBITDA (m)"),
                                                                        html.Th("ROIC"),
                                                                        html.Th("Unit NPV (Ψ)"),
                                                                        html.Th("Economic Paradigm"),
                                                                    ],
                                                                    className="text-info",
                                                                )
                                                            ),
                                                            html.Tbody(
                                                                [
                                                                    html.Tr([html.Td("Enterprise Software"), html.Td("1.0%"), html.Td("3.0x"), html.Td("45.0%"), html.Td(dbc.Badge("40.0%", color="success")), html.Td("+2.70"), html.Td("Asset-light, high gross margin")]),
                                                                    html.Tr([html.Td("Digital Advertising"), html.Td("0.6%"), html.Td("2.5x"), html.Td("50.0%"), html.Td(dbc.Badge("50.0%", color="success")), html.Td("+4.10"), html.Td("High operating leverage, zero marginal cost")]),
                                                                    html.Tr([html.Td("Semiconductor Fab"), html.Td("0.55%"), html.Td("1.0x"), html.Td("47.5%"), html.Td(dbc.Badge("20.0%", color="success")), html.Td("+2.60"), html.Td("High capex, strong pricing power")]),
                                                                    html.Tr([html.Td("Cloud Hyperscalers (AI Baseline)"), html.Td("2.0%"), html.Td("1.0x"), html.Td("50.0%"), html.Td(dbc.Badge("19.8%", color="primary")), html.Td("+2.50"), html.Td("Capital intensive, high scale efficiency")]),
                                                                    html.Tr([html.Td("Electricity / Utilities"), html.Td("2.5%"), html.Td("0.4x"), html.Td("37.5%"), html.Td(dbc.Badge("8.5%", color="secondary")), html.Td("0.00"), html.Td("Capital heavy, regulated rate-base")]),
                                                                    html.Tr([html.Td("Telecom (2000 Era)"), html.Td("1.5%"), html.Td("0.45x"), html.Td("35.0%"), html.Td(dbc.Badge("5.0%", color="danger")), html.Td("-1.20"), html.Td("Overbuilt fiber, pricing commoditization")]),
                                                                ]
                                                            ),
                                                        ]
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),
                                ],
                                id="model-methodology-tabs",
                                active_tab="tab-method-overview",
                            )
                        ]
                    ),
                    dbc.ModalFooter(
                        dbc.Button("Close", id="model-btn-info-close", className="ms-auto", color="secondary", n_clicks=0)
                    ),
                ],
                id="model-modal-info",
                size="xl",
                is_open=False,
            )
        ],
    )


@app.callback(
    Output("model-modal-info", "is_open"),
    [Input("model-btn-info-toggle", "n_clicks"), Input("model-btn-info-close", "n_clicks")],
    [State("model-modal-info", "is_open")],
    prevent_initial_call=True,
)
def toggle_info_modal(n1, n2, is_open):
    if n1 or n2:
        return not is_open
    return is_open


@app.callback(
    [
        Output("param-sigma-star", "value"),
        Output("param-T", "value"),
        Output("param-s", "value"),
        Output("param-m", "value"),
        Output("param-delta", "value"),
        Output("param-C", "value"),
        Output("param-M0", "value"),
        Output("param-r", "value"),
        Output("param-g", "value"),
        Output("param-tau", "value"),
        Output("param-G0", "value"),
    ],
    [Input("model-scenario-selector", "value"), Input("model-btn-reset", "n_clicks")],
    prevent_initial_call=True,
)
def handle_scenario_change(scenario_key, n_reset):
    if scenario_key and scenario_key in PRESET_SCENARIOS:
        p = PRESET_SCENARIOS[scenario_key]["params"]
        return (
            p.get("sigma_star", 0.02),
            p.get("T", 5.0),
            p.get("s", 1.0),
            p.get("m", 0.50),
            p.get("delta", 0.25),
            p.get("C", 2.0),
            5.5,
            8.5,
            4.0,
            21.0,
            120.0,
        )
    elif scenario_key == "custom":
        return no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update
    p = PRESET_SCENARIOS["scenario_2"]["params"]
    return p["sigma_star"], p["T"], p["s"], p["m"], p["delta"], p.get("C", 2.0), 5.5, 8.5, 4.0, 21.0, 120.0


@app.callback(
    [
        Output("lbl-sigma-star", "children"),
        Output("lbl-T", "children"),
        Output("lbl-s", "children"),
        Output("lbl-m", "children"),
        Output("lbl-delta", "children"),
        Output("lbl-C", "children"),
        Output("lbl-M0", "children"),
        Output("lbl-r", "children"),
        Output("lbl-g", "children"),
        Output("lbl-tau", "children"),
        Output("lbl-G0", "children"),
        Output("model-kpi-container", "children"),
        Output("model-viz-content", "children"),
    ],
    [
        Input("param-sigma-star", "value"),
        Input("param-T", "value"),
        Input("param-s", "value"),
        Input("param-m", "value"),
        Input("param-delta", "value"),
        Input("param-C", "value"),
        Input("param-M0", "value"),
        Input("param-r", "value"),
        Input("param-g", "value"),
        Input("param-tau", "value"),
        Input("param-G0", "value"),
        Input("model-viz-tabs", "active_tab"),
    ],
)
def update_modelling_view(
    sigma_star, T, s, m, delta,
    C, M0, r_pct, g_pct, tau_pct, G0,
    active_tab
):
    try:
        sigma_star = float(sigma_star if sigma_star is not None else 0.02)
        T = float(T if T is not None else 5.0)
        s = float(s if s is not None else 1.0)
        m = float(m if m is not None else 0.50)
        delta = float(delta if delta is not None else 0.25)
        C = float(C if C is not None else 2.0)
        M0 = float(M0 if M0 is not None else 5.5)
        raw_r_pct = float(r_pct if r_pct is not None else 8.5)
        raw_g_pct = float(g_pct if g_pct is not None else 4.0)
        param_warnings: list[str] = []
        clamped_r_pct = min(max(raw_r_pct, 5.0), 15.0)
        if clamped_r_pct != raw_r_pct:
            param_warnings.append(
                f"Discount rate r={raw_r_pct:.2f}% was outside [5.0%, 15.0%] and clamped to {clamped_r_pct:.2f}%."
            )
        clamped_g_pct = min(max(raw_g_pct, 1.0), 9.0)
        if clamped_g_pct != raw_g_pct:
            param_warnings.append(
                f"Perpetual growth g={raw_g_pct:.2f}% was outside [1.0%, 9.0%] and clamped to {clamped_g_pct:.2f}%."
            )

        r = clamped_r_pct / 100.0
        g = clamped_g_pct / 100.0
        tau = float(tau_pct if tau_pct is not None else 21.0) / 100.0
        G0 = float(G0 if G0 is not None else 120.0)

        params = ModelParameters(
            G0=G0, g=g, r=r, tau=tau,
            s=s, m=m, delta=delta,
            sigma_star=sigma_star, T=T,
            C=C, sigma_0=0.0012, M0=M0
        )

        model = AIProfitabilityModel(params)
        res = model.compute_valuation()
        if res.get("gordon_spread_clamped"):
            eff_g_pct = float(res.get("effective_g", g)) * 100.0
            param_warnings.append(
                f"Gordon growth floor active (r - g >= 2.50%): effective g capped at {eff_g_pct:.2f}% for r={clamped_r_pct:.2f}%."
            )

        lbl_sigma = f"{sigma_star * 100:.2f}% GDP"
        lbl_t = f"{T:.2f}Y"
        lbl_s_val = f"{s:.2f}x"
        lbl_m_val = f"{m * 100:.1f}%"
        lbl_delta_val = f"{delta * 100:.1f}%"
        lbl_c_val = f"${C:.2f}T"
        lbl_m0_val = f"${M0:.2f}T"
        lbl_r_val = f"{r * 100:.2f}%"
        lbl_g_val = (
            f"{g * 100:.2f}% (eff. {float(res.get('effective_g', g)) * 100:.2f}%)"
            if res.get("gordon_spread_clamped")
            else f"{g * 100:.2f}%"
        )
        lbl_tau_val = f"{tau * 100:.1f}%"
        lbl_g0_val = f"${G0:.0f}T"

        net_m = res["Net_M"]
        m_ratio = res["M_to_M0_Ratio"]
        psi = res["Psi"]
        roic = res["ROIC"]
        implied_sigma = res["Implied_Sigma_Star"]
        patience_tax = res["Patience_Tax_Annual"]
        fair_ps = res["Current_Fair_PS"]
        term_ps = res["Terminal_PS"]

        if net_m >= M0:
            status_color = "success"
            status_text = f"UNDERVALUED (+{res['Over_Under_Pct']:.1f}% Upside vs ${M0:.1f}T Target)"
            status_badge = "bg-success"
        elif net_m > 0:
            status_color = "warning"
            status_text = f"OVERVALUED ({res['Over_Under_Pct']:.1f}% Premium vs Target)"
            status_badge = "bg-warning text-dark"
        elif active_tab == "tab-stock-dcf":
            viz_content = dbc.Alert(
                "Single-Stock 3-Stage DCF & Risk metrics are shown in the panel directly below. "
                "Select a ticker (NVDA, AAPL, MSFT, SPX, NDX), WACC, and Terminal g to inspect live risk-adjusted intrinsic value.",
                color="info",
                className="mb-0",
            )

        else:
            status_color = "danger"
            status_text = f"VALUE DESTRUCTION (M = {_format_currency_trillion(net_m)} < $0)"
            status_badge = "bg-danger"

        kpi_cards = dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        className=f"bg-dark border-{status_color} shadow-sm h-100",
                        children=[
                            dbc.CardBody(
                                className="p-3",
                                children=[
                                    html.Div(
                                        [
                                            html.Span("NET INCREMENTAL VALUATION (M)", className="small text-secondary fw-bold"),
                                            html.Span(status_text, className=f"badge {status_badge} ms-auto small"),
                                        ],
                                        className="d-flex align-items-center mb-1",
                                    ),
                                    html.H3(
                                        _format_currency_trillion(net_m),
                                        className=f"text-{status_color} fw-bold mb-0",
                                    ),
                                    html.Div(
                                        f"Implies {m_ratio:.2f}x of target ${M0:.1f}T market pricing (Explosion PV: {_format_currency_trillion(res['Val_Explosion'])})",
                                        className="small text-secondary mt-1",
                                    ),
                                ],
                            )
                        ],
                    ),
                    md=3,
                ),
                dbc.Col(
                    dbc.Card(
                        className="bg-dark border-secondary shadow-sm h-100",
                        children=[
                            dbc.CardBody(
                                className="p-3",
                                children=[
                                    html.Div(
                                        [
                                            html.Span("UNIT REVENUE NPV (Ψ)", className="small text-secondary fw-bold"),
                                            html.Span(f"Tobin Q: {res['Tobin_Q']:.2f}", className="badge bg-secondary ms-auto small"),
                                        ],
                                        className="d-flex align-items-center mb-1",
                                    ),
                                    html.H3(
                                        f"{psi:+.2f}",
                                        className="text-info fw-bold mb-0",
                                    ),
                                    html.Div(
                                        f"After-Tax ROIC: {roic:.1%} vs {r:.1%} Cost of Capital (Spread: {(roic - r)*100:+.1f}%)",
                                        className="small text-secondary mt-1",
                                    ),
                                ],
                            )
                        ],
                    ),
                    md=3,
                ),
                dbc.Col(
                    dbc.Card(
                        className="bg-dark border-secondary shadow-sm h-100",
                        children=[
                            dbc.CardBody(
                                className="p-3",
                                children=[
                                    html.Div(
                                        [
                                            html.Span("IMPLIED BREAKEVEN SCALE σ*(M₀)", className="small text-secondary fw-bold"),
                                            html.Span(f"To Justify ${M0:.1f}T", className="badge bg-primary ms-auto small"),
                                        ],
                                        className="d-flex align-items-center mb-1",
                                    ),
                                    html.H3(
                                        f"{implied_sigma * 100:.2f}% GDP" if not np.isnan(implied_sigma) and implied_sigma > 0 else "Unattainable",
                                        className="text-white fw-bold mb-0",
                                    ),
                                    html.Div(
                                        f"Annual Rev: {_format_currency_trillion(implied_sigma * G0 * (1+g))[1:]} required in steady state",
                                        style={"color": "#cbd5e1"},
                                        className="small mt-1",
                                    ) if not np.isnan(implied_sigma) and implied_sigma > 0 else html.Div("ROIC < r destroys value at all scales", className="small text-danger mt-1"),
                                ],
                            )
                        ],
                    ),
                    md=3,
                ),
                dbc.Col(
                    dbc.Card(
                        className="bg-dark border-secondary shadow-sm h-100",
                        children=[
                            dbc.CardBody(
                                className="p-3",
                                children=[
                                    html.Div(
                                        [
                                            html.Span("PATIENCE TAX & MULTIPLES", className="small text-secondary fw-bold"),
                                            html.Span(f"T={T:.1f}Y Wait", className="badge bg-secondary ms-auto small"),
                                        ],
                                        className="d-flex align-items-center mb-1",
                                    ),
                                    html.H4(
                                        f"-${patience_tax:.2f}T / Year",
                                        className="text-warning fw-bold mb-0",
                                    ),
                                    html.Div(
                                        f"Fair Current P/S: {fair_ps:.1f}x (Mkt ~{res['Market_Current_PS']:.0f}x) | Terminal P/S: {term_ps:.2f}x",
                                        className="small text-secondary mt-1",
                                    ),
                                ],
                            )
                        ],
                    ),
                    md=3,
                ),
            ]
        )

        if active_tab == "tab-waterfall":
            fig_waterfall = go.Figure(
                go.Waterfall(
                    name="Valuation PV Breakdown",
                    orientation="v",
                    measure=["relative", "relative", "relative", "total"],
                    x=["Explosion Value (t>T)", "Waiting Value (t≤T)", "Capital Cost (-C·B_T)", "Net AI Valuation (M)"],
                    y=[res["Val_Explosion"], res["Val_Waiting"], -res["Val_Cost"], net_m],
                    text=[f"+${res['Val_Explosion']:.2f}T", f"+${res['Val_Waiting']:.2f}T", f"-${res['Val_Cost']:.2f}T", f"${net_m:.2f}T"],
                    textposition="outside",
                    connector={"line": {"color": "#64748b"}},
                    increasing={"marker": {"color": "#10b981"}},
                    decreasing={"marker": {"color": "#ef4444"}},
                    totals={"marker": {"color": "#3b82f6" if net_m > 0 else "#dc2626"}},
                )
            )
            _style_fig(
                fig_waterfall,
                title="Present Value Waterfall Components ($ Trillion)",
                yaxis_title="PV ($ Trillion)",
                height=350,
            )

            df_cf = model.generate_cash_flow_schedule(years=10, params=params)
            fig_cf = go.Figure()
            fig_cf.add_trace(go.Bar(x=df_cf["Year"], y=df_cf["Revenue"], name="Revenue", marker_color="#06b6d4"))
            fig_cf.add_trace(go.Bar(x=df_cf["Year"], y=df_cf["Capex"], name="Capex (Investment + Maintenance)", marker_color="#f59e0b"))
            fig_cf.add_trace(go.Scatter(x=df_cf["Year"], y=df_cf["FCFF"], name="FCFF (Free Cash Flow)", mode="lines+markers", line=dict(color="#10b981", width=3)))
            _style_fig(
                fig_cf,
                title=f"10-Year Annualized Revenue, Capex & FCFF Trajectory (Explosion at Year {int(round(T))+1})",
                xaxis=dict(title="Year (t)", tickmode="linear", dtick=1),
                yaxis=dict(title="$ Trillion / Year"),
                barmode="group",
                height=320,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )

            viz_content = html.Div(
                [
                    dcc.Graph(figure=fig_waterfall, config={"displayModeBar": False}, className="mb-3"),
                    dcc.Graph(figure=fig_cf, config={"displayModeBar": False}),
                ]
            )

        elif active_tab == "tab-iso":
            iso_data = model.generate_iso_valuation_curves(sigma_range=(0.001, 0.05), num_points=100)
            sigmas_pct = iso_data["sigmas_pct"]

            fig_iso = go.Figure()
            fig_iso.add_trace(
                go.Scatter(
                    x=sigmas_pct,
                    y=iso_data["psi_zero"],
                    name="Zero Value Line (M = $0T)",
                    line=dict(color="#10b981", width=2, dash="dash"),
                )
            )
            fig_iso.add_trace(
                go.Scatter(
                    x=sigmas_pct,
                    y=iso_data["psi_market"],
                    name=f"Current Pricing Line (M = ${M0:.1f}T)",
                    line=dict(color="#a855f7", width=2.5, dash="dot"),
                )
            )
            fig_iso.add_trace(
                go.Scatter(
                    x=sigmas_pct,
                    y=iso_data["psi_double_market"],
                    name=f"2x Pricing Line (M = ${2.0*M0:.1f}T)",
                    line=dict(color="#3b82f6", width=1.5, dash="dashdot"),
                )
            )
            fig_iso.add_trace(
                go.Scatter(
                    x=[sigma_star * 100.0],
                    y=[psi],
                    name="Live Slider Setting",
                    mode="markers+text",
                    text=[f"Live Setting (M={_format_currency_trillion(net_m)})"],
                    textposition="top right",
                    marker=dict(size=15, color="#f59e0b", symbol="star", line=dict(color="#ffffff", width=1.5)),
                )
            )

            for ind in INDUSTRY_BENCHMARKS:
                fig_iso.add_trace(
                    go.Scatter(
                        x=[ind["sigma"] * 100.0],
                        y=[ind["psi"]],
                        name=ind["industry"],
                        mode="markers+text",
                        text=[ind["industry"].split(" (")[0]],
                        textposition="bottom right",
                        marker=dict(size=8, color="#94a3b8"),
                        showlegend=False,
                    )
                )

            fig_iso.add_annotation(
                x=3.5, y=3.5, text=f"<b>UNDERVALUED ZONE (M > ${M0:.1f}T)</b>",
                showarrow=False, font=dict(color="#10b981", size=12),
            )
            fig_iso.add_annotation(
                x=1.2, y=1.2, text=f"<b>OVERVALUED ZONE ($0 < M < ${M0:.1f}T)</b>",
                showarrow=False, font=dict(color="#f59e0b", size=11),
            )
            fig_iso.add_annotation(
                x=0.8, y=-1.0, text="<b>VALUE DESTRUCTION ZONE (M < $0)</b>",
                showarrow=False, font=dict(color="#ef4444", size=11),
            )

            _style_fig(
                fig_iso,
                title="AI σ* vs Ψ Iso-Valuation Contours & Industry Benchmarks (Figure 4 Replication)",
                xaxis=dict(title="Terminal AI Scale σ* (% of Global GDP)", range=[0.1, 5.0]),
                yaxis=dict(title="Unit Revenue Net Present Value Ψ ($/$) ", range=[-2.5, 5.0]),
                height=520,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )

            viz_content = html.Div(
                [
                    dcc.Graph(figure=fig_iso, config={"displayModeBar": False}),
                    html.Div(
                        f"Note: Dragging the sliders on the left dynamically moves the orange star marker in real-time across the Phase Space. Current Breakeven Scale required: {implied_sigma*100:.2f}% of GDP.",
                        className="small text-secondary mt-2",
                    ),
                ]
            )

        elif active_tab == "tab-heatmap":
            sens = model.generate_sensitivity_matrix(
                param_x="sigma_star",
                param_y="m",
                range_x=[0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.04, 0.05],
                range_y=[0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65],
            )

            x_labels = [f"{x * 100:.1f}% GDP" for x in sens["range_x"]]
            y_labels = [f"{y * 100:.0f}% Margin" for y in sens["range_y"]]

            fig_heat = go.Figure(
                go.Heatmap(
                    z=sens["matrix"],
                    x=x_labels,
                    y=y_labels,
                    colorscale="RdYlGn",
                    zmid=0.0,
                    xgap=2,
                    ygap=2,
                    text=[[f"${val:.1f}T" for val in row] for row in sens["matrix"]],
                    texttemplate="%{text}",
                    textfont={"size": 10, "color": "#0f172a"},
                    colorbar=dict(title="Net M ($T)"),
                )
            )
            _style_fig(
                fig_heat,
                title="2D Sensitivity Matrix: Terminal GDP Share (σ*) vs EBITDA Margin (m)",
                xaxis_title="Terminal Revenue Scale (σ*)",
                yaxis_title="EBITDA Margin (m)",
                height=560,
                margin=dict(l=95, r=30, t=55, b=65),
            )

            viz_content = html.Div(
                [
                    dcc.Graph(figure=fig_heat, config={"displayModeBar": False}),
                ]
            )

        elif active_tab == "tab-tornado":
            base_M = net_m
            tornado_items = [
                ("Terminal Scale σ* (+1.0% GDP)", "sigma_star", sigma_star + 0.01),
                ("Sales-to-Capital s (+0.1x)", "s", s + 0.1),
                ("EBITDA Margin m (+5.0%)", "m", m + 0.05),
                ("Depreciation δ (-5.0% / Longer Life)", "delta", delta - 0.05),
                ("Waiting Period T (-1 Year Earlier)", "T", max(T - 1.0, 0.0)),
                ("Initial Capex C (-$0.5T Lower)", "C", max(C - 0.5, 0.5)),
            ]

            deltas = []
            labels = []
            for lbl, p_name, new_val in tornado_items:
                p_copy = ModelParameters(
                    G0=G0, g=g, r=r, tau=tau,
                    s=s, m=m, delta=delta,
                    sigma_star=sigma_star, T=T,
                    C=C, sigma_0=0.0012, M0=M0,
                )
                setattr(p_copy, p_name, new_val)
                new_M = AIProfitabilityModel(p_copy).compute_valuation()["Net_M"]
                d_val = new_M - base_M
                deltas.append(d_val)
                labels.append(lbl)

            fig_tornado = go.Figure()
            fig_tornado.add_trace(
                go.Bar(
                    y=labels,
                    x=deltas,
                    orientation="h",
                    marker_color=["#10b981" if d >= 0 else "#ef4444" for d in deltas],
                    text=[f"{d:+.2f}T" for d in deltas],
                    textposition="outside",
                )
            )
            _style_fig(
                fig_tornado,
                title=f"Valuation Elasticity (ΔM relative to current slider setting ${net_m:.2f}T)",
                xaxis_title="Δ Valuation ($ Trillion)",
                yaxis=dict(autorange="reversed"),
                height=420,
            )

            viz_content = html.Div(
                [
                    dcc.Graph(figure=fig_tornado, config={"displayModeBar": False}),
                ]
            )

        elif active_tab == "tab-stock-dcf":
            viz_content = dbc.Alert(
                "Single-Stock 3-Stage DCF & Risk metrics are shown in the panel directly below. "
                "Select a ticker (NVDA, AAPL, MSFT, SPX, NDX), WACC, and Terminal g to inspect live risk-adjusted intrinsic value.",
                color="info",
                className="mb-0",
            )

        else:
            df_sched = model.generate_cash_flow_schedule(years=10, params=params)
            df_display = df_sched.copy()
            df_display["Revenue"] = df_display["Revenue"].apply(lambda v: f"${v:,.2f}T")
            df_display["EBITDA"] = df_display["EBITDA"].apply(lambda v: f"${v:,.2f}T")
            df_display["Capex"] = df_display["Capex"].apply(lambda v: f"${v:,.2f}T")
            df_display["Depreciation"] = df_display["Depreciation"].apply(lambda v: f"${v:,.2f}T")
            df_display["FCFF"] = df_display["FCFF"].apply(lambda v: f"${v:,.2f}T")
            df_display["Cumulative_FCFF"] = df_display["Cumulative_FCFF"].apply(lambda v: f"${v:,.2f}T")
            df_display["Discount_Factor"] = df_display["Discount_Factor"].apply(lambda v: f"{v:.4f}")
            df_display["PV_FCFF"] = df_display["PV_FCFF"].apply(lambda v: f"${v:,.2f}T")

            table_header = [
                html.Thead(
                    html.Tr(
                        [
                            html.Th("Year", className="text-secondary"),
                            html.Th("Phase", className="text-secondary"),
                            html.Th("Revenue", className="text-secondary"),
                            html.Th("EBITDA", className="text-secondary"),
                            html.Th("Capex", className="text-secondary"),
                            html.Th("Depr", className="text-secondary"),
                            html.Th("FCFF", className="text-secondary"),
                            html.Th("Cum. FCFF", className="text-secondary"),
                            html.Th(f"DF ({r*100:.1f}%)", className="text-secondary"),
                            html.Th("PV FCFF", className="text-secondary"),
                        ]
                    )
                )
            ]

            rows = []
            for _, r_data in df_display.iterrows():
                fcff_color = "text-success" if "-" not in r_data["FCFF"] else "text-danger"
                rows.append(
                    html.Tr(
                        [
                            html.Td(r_data["Year"], className="fw-bold text-white"),
                            html.Td(r_data["Period"], className="small text-light"),
                            html.Td(r_data["Revenue"], className="text-info"),
                            html.Td(r_data["EBITDA"], className="text-light"),
                            html.Td(r_data["Capex"], className="text-warning"),
                            html.Td(r_data["Depreciation"], className="text-secondary"),
                            html.Td(r_data["FCFF"], className=f"fw-bold {fcff_color}"),
                            html.Td(r_data["Cumulative_FCFF"], className="text-light"),
                            html.Td(r_data["Discount_Factor"], className="text-secondary font-monospace"),
                            html.Td(r_data["PV_FCFF"], className="text-white fw-bold"),
                        ]
                    )
                )

            table_body = [html.Tbody(rows)]

            viz_content = html.Div(
                [
                    dbc.Table(
                        table_header + table_body,
                        bordered=True,
                        hover=True,
                        responsive=True,
                        striped=True,
                        className="table-dark table-sm align-middle mb-0",
                    )
                ]
            )

        kpi_section = (
            html.Div([
                dbc.Alert(
                    " ".join(param_warnings),
                    id="model-param-warning",
                    color="warning",
                    className="py-2 mb-2 small",
                ),
                kpi_cards,
            ])
            if param_warnings
            else kpi_cards
        )

        return (
            lbl_sigma, lbl_t, lbl_s_val, lbl_m_val, lbl_delta_val,
            lbl_c_val, lbl_m0_val, lbl_r_val, lbl_g_val, lbl_tau_val, lbl_g0_val,
            kpi_section, viz_content
        )

    except Exception as ex:
        err_alert = dbc.Alert(
            [
                html.H6("Error in Valuation Calculation Callback", className="alert-heading fw-bold"),
                html.P(str(ex), className="mb-0 small"),
            ],
            color="danger",
        )
        return "-", "-", "-", "-", "-", "-", "-", "-", "-", "-", "-", err_alert, err_alert


@app.callback(
    Output("model-stock-dcf-output", "children"),
    Input("model-stock-ticker", "value"),
    Input("model-stock-wacc", "value"),
    Input("model-stock-tg", "value"),
    prevent_initial_call=False,
)
def update_single_stock_dcf(ticker: str = "NVDA US Equity", wacc_pct: float = 9.5, tg_pct: float = 3.5):
    """Compute single-stock risk metrics & market-anchored 3-stage FCFF valuation from canonical DAO prices."""
    import datetime as _dt
    from src.data import unified_dao
    from src.data.access import AccessPolicy

    tkr = ticker or "NVDA US Equity"
    r_val = max(0.05, min(0.25, float(wacc_pct or 9.5) / 100.0))
    g_raw = max(0.005, min(0.08, float(tg_pct or 3.5) / 100.0))
    eff_g = min(g_raw, r_val - 0.02)

    spot = None
    ann_vol = None
    var_95_1d = None
    as_of = "N/A"
    try:
        res = unified_dao.market.history(
            symbols=(tkr,),
            start=_dt.date.today() - _dt.timedelta(days=180),
            end=_dt.date.today(),
            fields=("close_price",),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=_dt.datetime.now(_dt.timezone.utc),
        )
        df = getattr(res, "data", None)
        if df is not None and not df.empty:
            if {"trade_date", "close_price"}.issubset(df.columns):
                s = pd.to_numeric(df.sort_values("trade_date")["close_price"], errors="coerce").dropna()
                as_of = str(pd.to_datetime(df["trade_date"]).max())[:10]
            else:
                col = tkr if tkr in df.columns else df.columns[0]
                s = pd.to_numeric(df[col], errors="coerce").dropna()
                as_of = str(df.index.max())[:10]
            if len(s) >= 20:
                spot = float(s.iloc[-1])
                rets = s.pct_change().dropna()
                ann_vol = float(rets.tail(60).std(ddof=1) * np.sqrt(252.0))
                var_95_1d = float(np.percentile(rets.tail(60), 5))
    except Exception:
        spot = None

    if spot is None or ann_vol is None or ann_vol <= 0:
        return dbc.Alert(f"DataStatus.UNAVAILABLE: Canonical price history unavailable for {tkr}.", color="warning", className="py-2 small mb-0")

    # Market-anchored 3-stage DCF (explicit assumptions: initial FCF yield ~3.5%, 3-stage growth fade)
    fcf0 = spot * 0.035
    g_stage1 = max(eff_g + 0.08, 0.10) if "NVDA" in tkr else (eff_g + 0.05)
    pv_stage = 0.0
    fcf = fcf0
    for yr in range(1, 11):
        fade = g_stage1 + (eff_g - g_stage1) * max(0.0, (yr - 3) / 7.0)
        fcf *= (1.0 + fade)
        pv_stage += fcf / ((1.0 + r_val) ** yr)
    tv = (fcf * (1.0 + eff_g)) / max(r_val - eff_g, 0.02)
    pv_tv = tv / ((1.0 + r_val) ** 10)
    intrinsic = pv_stage + pv_tv
    upside_pct = (intrinsic / spot - 1.0) * 100.0
    daily_vol = ann_vol / np.sqrt(252.0)
    risk_notional_k = 100.0 / max(daily_vol, 1e-4)  # $100k 1D 1-sigma budget

    return dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f"{tkr} Spot (As-Of {as_of})", style={"color": "#cbd5e1"}),
            html.H5(f"${spot:,.2f}", className="text-info fw-bold mb-0"),
            html.Small(f"3-Stage Intrinsic: ${intrinsic:,.2f} ({upside_pct:+.1f}%)", style={"color": "#f8fafc"}),
        ]), className="bg-dark border-secondary"), md=4),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("60D Realized Vol / 1D 95% VaR", style={"color": "#cbd5e1"}),
            html.H5(f"{ann_vol*100:.1f}% ann.", className="text-warning fw-bold mb-0"),
            html.Small(f"1D 95% VaR: {var_95_1d*100:.2f}% | Floor r−g≥2.0%", style={"color": "#cbd5e1"}),
        ]), className="bg-dark border-secondary"), md=4),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("Risk-Parity Size ($100k/day budget)", style={"color": "#cbd5e1"}),
            html.H5(f"${risk_notional_k/1000.0:,.2f}M", className="text-success fw-bold mb-0"),
            html.Small("Market-anchored 3-stage FCF yield=3.5%", style={"color": "#cbd5e1"}),
        ]), className="bg-dark border-secondary"), md=4),
    ], className="g-2")

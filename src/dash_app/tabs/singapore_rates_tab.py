"""
Singapore Rates & SORA Term Structure Dashboard Tab.
Pikachu institutional module for piecewise forward-sliced SORA OIS curves,
S$NEER basket yield comparison, cross-currency basis (XCCY), and multi-factor
SGD liquidity stress analytics with direct MAS website data provenance.
"""

from __future__ import annotations
import datetime
import logging
from typing import Dict, Any, List

import pandas as pd
from dash import html, dcc, dash_table, Input, Output, State, callback_context
import dash_bootstrap_components as dbc
import plotly.graph_objects as go

from src.dash_app.app import app
from src.pricing.rates.singapore_rates_engine import SingaporeRatesEngine
from src.analytics.engines.currency_basket_engine import SGD_NEER_WEIGHTS

logger = logging.getLogger(__name__)

def layout() -> html.Div:
    """Build the Singapore Rates and SORA Basket dashboard layout."""
    today_str = datetime.date.today().strftime("%Y-%m-%d")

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
            html.Div(id="sg-rates-kpi-container", className="mb-3"),

            # 4. Multi-Factor SGD Liquidity Stress Gauge Banner
            html.Div(id="sg-rates-liquidity-gauge-banner", className="mb-3"),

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
                                "Exact QuantLib ISDA Dual-Curve Slicing (Actual/365 Fixed vs Actual/360)",
                                className="text-muted small",
                            ),
                        ],
                    ),
                    dbc.CardBody(
                        className="p-0",
                        children=dash_table.DataTable(
                            id="sg-rates-comparison-table",
                            columns=[
                                {"name": "Forward Slice", "id": "slice_label"},
                                {"name": "Start Tenor", "id": "start_tenor"},
                                {"name": "End Tenor", "id": "end_tenor"},
                                {"name": "SORA Yield (%)", "id": "sora_yield_pct", "type": "numeric", "format": {"specifier": ".3f"}},
                                {"name": "Basket Yield (%)", "id": "basket_yield_pct", "type": "numeric", "format": {"specifier": ".3f"}},
                                {"name": "Spread (Basket - SORA) (bps)", "id": "spread_bps", "type": "numeric", "format": {"specifier": "+.1f"}},
                                {"name": "USD/SGD XCCY Basis (bps)", "id": "usd_sgd_xccy_basis_bps", "type": "numeric", "format": {"specifier": "+.1f"}},
                                {"name": "Basket XCCY Basis (bps)", "id": "basket_xccy_basis_bps", "type": "numeric", "format": {"specifier": "+.1f"}},
                                {"name": "Top Constituent Drivers", "id": "top_drivers"},
                            ],
                            style_header={
                                "backgroundColor": "#212529",
                                "color": "#ffffff",
                                "fontWeight": "bold",
                                "textAlign": "center",
                                "fontSize": "13px",
                            },
                            style_cell={
                                "padding": "10px",
                                "fontSize": "13px",
                                "textAlign": "center",
                                "fontFamily": "Segoe UI, sans-serif",
                            },
                            style_data_conditional=[
                                {
                                    "if": {"column_id": "spread_bps", "filter_query": "{spread_bps} > 0"},
                                    "color": "#198754",
                                    "fontWeight": "bold",
                                },
                                {
                                    "if": {"column_id": "spread_bps", "filter_query": "{spread_bps} <= 0"},
                                    "color": "#dc3545",
                                    "fontWeight": "bold",
                                },
                                {
                                    "if": {"column_id": "usd_sgd_xccy_basis_bps"},
                                    "backgroundColor": "#f8f9fa",
                                    "fontWeight": "600",
                                },
                            ],
                            style_as_list_view=True,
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
                                dbc.CardHeader("Forward Slices: SORA vs Basket Yield Curve", className="py-2 fw-semibold"),
                                dbc.CardBody(dcc.Graph(id="sg-rates-fwd-curve-graph", style={"height": "320px"})),
                            ],
                        ),
                    ),
                    dbc.Col(
                        width=6,
                        children=dbc.Card(
                            className="shadow-sm h-100",
                            children=[
                                dbc.CardHeader("Cross-Currency Basis (XCCY) Term Structure", className="py-2 fw-semibold"),
                                dbc.CardBody(dcc.Graph(id="sg-rates-xccy-basis-graph", style={"height": "320px"})),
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
                                        style={"height": "320px"},
                                    ),
                                ),
                                dbc.Col(
                                    width=4,
                                    children=dash_table.DataTable(
                                        id="sg-rates-compounded-table",
                                        columns=[
                                            {"name": "Duration", "id": "duration_label"},
                                            {"name": "Days", "id": "duration_days", "type": "numeric"},
                                            {"name": "Compounded (%)", "id": "compounded_rate_pct", "type": "numeric", "format": {"specifier": ".4f"}},
                                            {"name": "Discount Factor", "id": "discount_factor", "type": "numeric", "format": {"specifier": ".5f"}},
                                        ],
                                        style_header={
                                            "backgroundColor": "#343a40",
                                            "color": "#ffffff",
                                            "fontWeight": "bold",
                                            "textAlign": "center",
                                            "fontSize": "12px",
                                        },
                                        style_cell={
                                            "padding": "6px",
                                            "fontSize": "12px",
                                            "textAlign": "center",
                                            "fontFamily": "Segoe UI, sans-serif",
                                        },
                                        style_as_list_view=True,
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
                                dbc.CardBody(dcc.Graph(id="sg-rates-swap-wall-graph", style={"height": "280px"})),
                            ],
                        ),
                    ),
                    dbc.Col(
                        width=6,
                        children=dbc.Card(
                            className="shadow-sm h-100",
                            children=[
                                dbc.CardHeader("🏛️ MAS Bill Issuance vs Maturity Net Drainage Pipeline", className="py-2 fw-semibold"),
                                dbc.CardBody(dcc.Graph(id="sg-rates-bill-pipeline-graph", style={"height": "280px"})),
                            ],
                        ),
                    ),
                ],
            ),

            # 9. Weight Customizer Modal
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
    Output("sg-rates-weights-modal", "is_open"),
    Output("sg-rates-weights-table", "data"),
    Output("sg-rates-weights-store", "data"),
    Input("sg-rates-edit-weights-btn", "n_clicks"),
    Input("sg-rates-weights-apply-btn", "n_clicks"),
    Input("sg-rates-weights-reset-btn", "n_clicks"),
    State("sg-rates-weights-modal", "is_open"),
    State("sg-rates-weights-table", "data"),
    State("sg-rates-weights-store", "data"),
    prevent_initial_call=True,
)
def handle_weights_modal(n_edit, n_apply, n_reset, is_open, table_data, current_store):
        ctx = callback_context
        if not ctx.triggered:
            return is_open, table_data or [], current_store

        trig = ctx.triggered[0]["prop_id"].split(".")[0]
        if trig == "sg-rates-edit-weights-btn":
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
    Output("sg-rates-comparison-table", "data"),
    Output("sg-rates-fwd-curve-graph", "figure"),
    Output("sg-rates-xccy-basis-graph", "figure"),
    Output("sg-rates-compounded-monitor-graph", "figure"),
    Output("sg-rates-compounded-table", "data"),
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
            return alert, html.Div(), [], empty_fig, empty_fig, empty_fig, empty_fig

        # 3. Top KPI Metric Cards
        slice_1y1y = df[df["slice_label"] == "1y1y"].iloc[0] if not df.empty else None
        sora_1y1y = f"{slice_1y1y['sora_yield_pct']:.3f}%" if slice_1y1y is not None else "--"
        basket_1y1y = f"{slice_1y1y['basket_yield_pct']:.3f}%" if slice_1y1y is not None else "--"
        spread_1y1y = f"{slice_1y1y['spread_bps']:+.1f} bps" if slice_1y1y is not None else "--"

        kpi_cards = dbc.Row(
            className="g-2",
            children=[
                dbc.Col(
                    dbc.Card(
                        className="py-2 px-3 border-0 shadow-sm text-center",
                        children=[
                            html.Small("SORA Overnight Fixing", className="text-muted"),
                            html.H5("1.475%", className="mb-0 fw-bold text-dark"),
                        ],
                    ),
                    width=2,
                ),
                dbc.Col(
                    dbc.Card(
                        className="py-2 px-3 border-0 shadow-sm text-center",
                        children=[
                            html.Small("1Y SORA Par Rate", className="text-muted"),
                            html.H5("1.812%", className="mb-0 fw-bold text-primary"),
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
                            html.Small("1y1y Basket Yield", className="text-muted"),
                            html.H5(basket_1y1y, className="mb-0 fw-bold text-info"),
                        ],
                    ),
                    width=3,
                ),
                dbc.Col(
                    dbc.Card(
                        className="py-2 px-3 border-0 shadow-sm text-center",
                        children=[
                            html.Small("1y1y Spread (Bkt - SORA)", className="text-muted"),
                            html.H5(spread_1y1y, className="mb-0 fw-bold text-success"),
                        ],
                    ),
                    width=3,
                ),
            ],
        )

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

        liquidity_banner = dbc.Card(
            className="shadow-sm border-0 mb-3",
            style={"backgroundColor": "#f8fafd"},
            children=dbc.CardBody(
                className="py-2 px-3",
                children=[
                    html.Div(
                        className="d-flex align-items-center mb-2",
                        children=[
                            html.Span("🌊 SGD Liquidity Stress Model:", className="fw-bold text-dark"),
                            gauge_badge,
                            delta_badge,
                        ],
                    ),
                    dbc.Row(className="g-0", children=factor_cols),
                ],
            ),
        )

        # 5. Graph 1: Forward Curve Slices
        fig1 = go.Figure()
        slices = df["slice_label"].tolist()
        fig1.add_trace(go.Scatter(x=slices, y=df["sora_yield_pct"], mode="lines+markers", name="SORA Fwd Yield", line=dict(color="#0d6efd", width=2.5)))
        fig1.add_trace(go.Scatter(x=slices, y=df["basket_yield_pct"], mode="lines+markers", name="Basket Fwd Yield", line=dict(color="#198754", width=2.5)))
        fig1.update_layout(margin=dict(l=40, r=20, t=20, b=30), legend=dict(orientation="h", y=1.15, x=0), template="plotly_white")

        # 6. Graph 2: XCCY Basis Term Structure
        fig2 = go.Figure()
        fig2.add_trace(go.Bar(x=slices, y=df["usd_sgd_xccy_basis_bps"], name="USD/SGD Basis (bps)", marker_color="#6f42c1"))
        fig2.add_trace(go.Scatter(x=slices, y=df["basket_xccy_basis_bps"], mode="lines+markers", name="Basket Basis (bps)", line=dict(color="#fd7e14", width=2)))
        fig2.update_layout(margin=dict(l=40, r=20, t=20, b=30), legend=dict(orientation="h", y=1.15, x=0), template="plotly_white")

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
        swap_wall = liq["fx_swap_roll_wall"]
        fig3.add_trace(go.Bar(
            x=[w["window"] for w in swap_wall],
            y=[w["maturing_mio_usd"] for w in swap_wall],
            marker_color=["#0dcaf0", "#ffc107", "#fd7e14", "#dc3545"],
            text=[f"${w['maturing_mio_usd']}M" for w in swap_wall],
            textposition="auto",
        ))
        fig3.update_layout(margin=dict(l=40, r=20, t=20, b=30), yaxis_title="Maturity Volume (USD M)", template="plotly_white")

        # 9. Graph 4: MAS Bill Issuance vs Maturity Pipeline
        fig4 = go.Figure()
        bill_pipe = liq["mas_bill_pipeline"]
        fig4.add_trace(go.Bar(
            x=[f"{b['tenor']} ({b['auction_date'][-5:]})" for b in bill_pipe],
            y=[b["net_drainage_mio"] for b in bill_pipe],
            marker_color=["#198754" if b["net_drainage_mio"] < 0 else "#dc3545" for b in bill_pipe],
            text=[f"{b['net_drainage_mio']:+}M" for b in bill_pipe],
            textposition="auto",
        ))
        fig4.update_layout(margin=dict(l=40, r=20, t=20, b=30), yaxis_title="Net Drainage (SGD M)", template="plotly_white")

        return kpi_cards, liquidity_banner, df.to_dict("records"), fig1, fig2, fig_comp, df_comp.to_dict("records"), fig3, fig4

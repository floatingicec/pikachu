
from __future__ import annotations

from datetime import date
from typing import Any

import dash
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import dcc, dash_table, html
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State

from src.dash_app.app import app
from src.dash_app.components.quality_alerts import render_quality_alerts
from src.analytics.engines.macro_surprise_engine import MacroSurpriseEngine
from src.data import dao, unified_dao
from src.data.access.types import DataResult, DataStatus, DataWarning


def _default_macro_details_fig() -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        title="4-Pillar Macro Surprise Breakdown (Z-Scores)",
        template="plotly_dark",
        height=350,
        margin=dict(l=30, r=20, t=40, b=40),
        annotations=[
            dict(
                text="Select an economy from the dropdown or click 'Refresh' to inspect live component Z-Scores",
                xref="paper",
                yref="paper",
                showarrow=False,
                font=dict(color="#a0aec0", size=13),
            )
        ]
    )
    return fig


def _empty_details_fig(message: str = "No data available") -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        title="Sub-Component Z-Scores by Indicator",
        height=350,
        template="plotly_dark",
        annotations=[
            dict(
                text=message,
                xref="paper",
                yref="paper",
                showarrow=False,
                font=dict(size=14, color="#ff1744" if "unavailable" in message.lower() or "warning" in message.lower() else "#a0aec0"),
            )
        ],
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def fetch_macro_surprise_inputs() -> DataResult[pd.DataFrame]:
    """Fetch macro inputs dynamically via DAO with canonical symbology and validation."""
    try:
        return unified_dao.macro.taylor.inputs.latest_all()
    except Exception as exc:
        return DataResult(
            data=None,
            status=DataStatus.UNAVAILABLE,
            warnings=(
                DataWarning(
                    code="MACRO_TAYLOR_INPUTS_ERROR",
                    message=f"Failed to fetch macro inputs from DAO: {exc}",
                    severity="critical",
                ),
            ),
        )


_PILLAR_OPTIONS = [
    {"label": "All Pillars (7)", "value": "ALL"},
    {"label": "Chinese Macro", "value": "Chinese Macro"},
    {"label": "US Macro", "value": "US Macro"},
    {"label": "Breakeven Inflation", "value": "Breakeven Inflation"},
    {"label": "Yield Curve", "value": "Yield Curve"},
    {"label": "FX Sentiment", "value": "FX Sentiment"},
    {"label": "Volatility & Financial Conditions", "value": "Volatility & Financial Conditions"},
    {"label": "Commodities & Cyclicals", "value": "Commodities & Cyclicals"},
]

_TIER_OPTIONS = [
    {"label": "All Tiers (Hard + Soft)", "value": "ALL"},
    {"label": "Tier-1 Hard Data (3.0x)", "value": "Hard Data"},
    {"label": "Soft Data / Market Signals (1.0x)", "value": "Soft Data"},
]


layout = html.Div([
    html.H3("Macro Surprise Momentum"),
    html.P("Composite macroeconomic momentum index across 7 macro & market pillars with Tier-1 Hard Data weighting"),
    html.Hr(),
    dbc.Row([
        dbc.Col([dbc.Button("Refresh Data", id="macro-surprise-refresh", color="primary")], width="auto"),
        dbc.Col([
            dcc.Dropdown(
                id="macro-surprise-pillar-filter",
                options=_PILLAR_OPTIONS,
                value="ALL",
                clearable=False,
                className="text-dark",
                style={"minWidth": "240px"},
            )
        ], width="auto"),
        dbc.Col([
            dcc.Dropdown(
                id="macro-surprise-tier-filter",
                options=_TIER_OPTIONS,
                value="ALL",
                clearable=False,
                className="text-dark",
                style={"minWidth": "230px"},
            )
        ], width="auto"),
    ], className="g-2 mb-3 align-items-center"),
    dcc.Loading(html.Div(id="macro-surprise-status-msg", className="mb-3")),
    
    dcc.Loading(html.Div(id="macro-surprise-gauge-container", className="mb-4")),
    html.Hr(),
    
    html.H4("Component Breakdown"),
    dcc.Loading(html.Div(id="macro-surprise-table-container", className="mb-4")),
    html.Hr(),
    
    html.H4("Detailed Signal Breakdown"),
    dcc.Loading(dcc.Graph(id="macro-surprise-details-chart", figure=_default_macro_details_fig(), className="mb-4")),
    dcc.Loading(html.Div(id="macro-surprise-details-table"))
])


@app.callback(
    [
        Output("macro-surprise-status-msg", "children"),
        Output("macro-surprise-gauge-container", "children"),
        Output("macro-surprise-table-container", "children"),
        Output("macro-surprise-details-chart", "figure"),
        Output("macro-surprise-details-table", "children")
    ],
    [
        Input("macro-surprise-refresh", "n_clicks"),
        Input("macro-surprise-pillar-filter", "value"),
        Input("macro-surprise-tier-filter", "value"),
    ]
)
def update_macro_surprise(
    n_clicks: int | None,
    pillar_filter: str | None = "ALL",
    tier_filter: str | None = "ALL",
) -> tuple[Any, Any, Any, go.Figure, Any]:
    # 0. Check data availability from DAO gate under Zero-Mock policy
    inputs_res = fetch_macro_surprise_inputs()
    if inputs_res.status == DataStatus.UNAVAILABLE or inputs_res.data is None or getattr(inputs_res.data, "empty", False):
        _, widget_alert = render_quality_alerts(inputs_res)
        return (
            widget_alert,
            html.Div(dbc.Alert("Macro surprise data unavailable.", color="secondary")),
            html.Div(),
            _empty_details_fig("Macro data temporarily unavailable in database"),
            html.Div(),
        )

    # 1. Fetch surprise components directly from MacroSurpriseEngine
    force_refresh = False
    try:
        force_refresh = dash.callback_context.triggered_id == "macro-surprise-refresh"
    except Exception:
        force_refresh = False

    try:
        composite, details, cn, be, yc, fx = MacroSurpriseEngine.fetch_all_data(force_refresh=force_refresh)
    except TypeError:
        composite, details, cn, be, yc, fx = MacroSurpriseEngine.fetch_all_data()
    except Exception as exc:
        err_res = DataResult(
            data=None,
            status=DataStatus.UNAVAILABLE,
            warnings=(
                DataWarning(
                    code="ENGINE_FETCH_FAILED",
                    message=f"MacroSurpriseEngine execution error: {exc}",
                    severity="critical",
                ),
            ),
        )
        _, widget_alert = render_quality_alerts(err_res)
        return widget_alert, html.Div(), html.Div(), _empty_details_fig(str(exc)), html.Div()

    # Guard clause against null / empty returns
    if composite is None or composite.empty:
        empty_res = DataResult(
            data=None,
            status=DataStatus.UNAVAILABLE,
            warnings=(
                DataWarning(
                    code="MACRO_DATA_EMPTY",
                    message="Macro composite dataset returned empty or null from storage.",
                    severity="warning",
                ),
            ),
        )
        _, widget_alert = render_quality_alerts(empty_res)
        return (
            widget_alert,
            html.Div(dbc.Alert("No macro composite score available.", color="secondary")),
            html.Div(),
            _empty_details_fig("No composite surprise data available"),
            html.Div(),
        )

    # Render warning alerts if data status is degraded or has warnings
    status_msg = dbc.Alert("Data refreshed successfully!", color="success", duration=3000)

    # 1. Gauge
    comp_row = composite[composite["component"] == "Composite Surprise Score"]
    gauge_div = html.Div()
    if not comp_row.empty:
        z = float(comp_row["avg_z_score"].iloc[0])
        label, color = MacroSurpriseEngine.classify_composite(z)
        coherence = float(comp_row["coherence"].iloc[0]) if "coherence" in comp_row.columns else 0.0

        if coherence >= 0.75:
            coherence_label = "HIGH CONVICTION"
            coherence_color = "#00c853"
        elif coherence >= 0.50:
            coherence_label = "MODERATE CONVICTION"
            coherence_color = "#ffa000"
        else:
            coherence_label = "LOW CONVICTION — PILLARS DIVERGING"
            coherence_color = "#ff1744"

        # Hard vs Soft Data Surprise Breakdown (3.0x Hard vs 1.0x Soft Weighting)
        breakdown = MacroSurpriseEngine.compute_hard_soft_surprise_breakdown(details)
        hard_z = breakdown.get("hard_data_z_score", 0.0)
        soft_z = breakdown.get("soft_data_z_score", 0.0)
        hard_label, hard_color = MacroSurpriseEngine.classify_composite(hard_z)
        soft_label, soft_color = MacroSurpriseEngine.classify_composite(soft_z)

        hard_soft_cards = dbc.Row([
            dbc.Col([
                dbc.Card(dbc.CardBody([
                    html.Div([
                        dbc.Badge("3.0x WEIGHT", color="info", className="float-end fw-bold"),
                        html.H6("🏛️ Tier-1 Hard Data Momentum", className="text-light fw-bold mb-1"),
                    ]),
                    html.Div([
                        html.Span(f"{hard_z:+.2f}σ", style={"fontSize": "26px", "fontWeight": "bold", "color": hard_color}),
                        dbc.Badge(hard_label, color="secondary", className="ms-2 mb-1", style={"backgroundColor": f"{hard_color}22", "color": hard_color}),
                    ], className="d-flex align-items-center mt-2"),
                    html.Small(f"{breakdown.get('hard_data_count', 0)} Indicators: CPI, PPI, NFP, Retail Sales, IP, GDP, FAI", className="text-muted d-block mt-1"),
                ]), className="bg-dark border-secondary h-100")
            ], xs=12, md=6, className="mb-2"),
            dbc.Col([
                dbc.Card(dbc.CardBody([
                    html.Div([
                        dbc.Badge("1.0x WEIGHT", color="secondary", className="float-end fw-bold"),
                        html.H6("💬 Soft Data & Market Sentiment", className="text-light fw-bold mb-1"),
                    ]),
                    html.Div([
                        html.Span(f"{soft_z:+.2f}σ", style={"fontSize": "26px", "fontWeight": "bold", "color": soft_color}),
                        dbc.Badge(soft_label, color="secondary", className="ms-2 mb-1", style={"backgroundColor": f"{soft_color}22", "color": soft_color}),
                    ], className="d-flex align-items-center mt-2"),
                    html.Small(f"{breakdown.get('soft_data_count', 0)} Indicators: PMIs, Breakevens, FX Sentiment, Yield Curve", className="text-muted d-block mt-1"),
                ]), className="bg-dark border-secondary h-100")
            ], xs=12, md=6, className="mb-2"),
        ], className="g-2 mt-3")

        gauge_div = html.Div([
            dbc.Row([
                dbc.Col([
                    html.Div(
                        [
                            html.Div("COMPOSITE SURPRISE SCORE (3x TIER-1 HARD DATA WEIGHTED)", style={"fontSize": "13px", "color": "#a0aec0", "letterSpacing": "1px", "fontWeight": "bold"}),
                            html.Div(f"{z:+.2f}σ", style={"fontSize": "52px", "fontWeight": "800", "color": color, "lineHeight": "1.2"}),
                            html.Div(label, style={"fontSize": "18px", "fontWeight": "600", "color": color, "marginTop": "4px"}),
                            html.Div(f"🎯 {coherence_label} ({coherence*100:.0f}% pillars agree on direction)", style={"fontSize": "13px", "color": coherence_color, "fontWeight": "600", "marginTop": "6px"}),
                            html.Div(f"{date.today().strftime('%d %b %Y')} · 3.0x multiplier on Tier-1 Hard Data vs 1.0x Soft Data · Time-decay weighted", style={"fontSize": "11px", "color": "#a0aec0", "marginTop": "6px"}),
                        ],
                        style={"textAlign": "center", "padding": "20px", "borderRadius": "12px", "backgroundColor": f"{color}20", "border": f"2px solid {color}"}
                    )
                ], md=8, className="offset-md-2 mb-2")
            ]),
            hard_soft_cards
        ])

    # 2. Component Table & China CPI vs PPIRM Dislocation Monitor
    comps = composite[composite["component"] != "Composite Surprise Score"].copy()
    table_children = []
    if not comps.empty:
        table_rows = []
        for _, row in comps.iterrows():
            label, c = MacroSurpriseEngine.classify_composite(row["avg_z_score"])
            table_rows.append(html.Tr([
                html.Td(row['component'], style={"fontWeight": "600"}),
                html.Td(f"{row['avg_z_score']:+.2f}", style={"color": c, "fontWeight": "700", "textAlign": "center"}),
                html.Td(html.Span(label, style={"backgroundColor": f"{c}22", "color": c, "padding": "2px 10px", "borderRadius": "10px", "fontSize": "12px", "fontWeight": "600"}), style={"textAlign": "center"}),
                html.Td(row['count'], style={"textAlign": "center"}),
                html.Td(str(row.get('as_of_date', '')), style={"textAlign": "center", "color": "#cbd5e1"}),
            ]))
        table_children.append(
            dbc.Table([
                html.Thead(html.Tr([
                    html.Th("Component"),
                    html.Th("Z-Score", style={"textAlign": "center"}),
                    html.Th("Signal", style={"textAlign": "center"}),
                    html.Th("Sub-Components", style={"textAlign": "center"}),
                    html.Th("As-Of", style={"textAlign": "center"}),
                ])),
                html.Tbody(table_rows)
            ], bordered=False, hover=True, striped=True, responsive=True, style={"backgroundColor": "#1b1c23"})
        )

    disloc = MacroSurpriseEngine.compute_china_cpi_ppi_dislocation(cn)
    if disloc.get("available"):
        stale_days = int(disloc.get("stale_days", 0))
        stale_badge = (
            dbc.Badge(f"STALE DATA ({stale_days}d old — As-Of {disloc['as_of_date']})", color="warning", text_color="dark", className="ms-2")
            if disloc.get("is_stale")
            else dbc.Badge(f"CURRENT (As-Of {disloc['as_of_date']})", color="success", className="ms-2")
        )
        spread_val = float(disloc["spread_pp"])
        spread_color = "#00c853" if spread_val > 0 else "#ff5252" if spread_val < -0.5 else "#ffa000"
        table_children.append(
            dbc.Card(
                dbc.CardBody([
                    html.Div([
                        html.Strong("🇨🇳 China Core CPI vs Industrial Input Prices (PPIRM) Dislocation Monitor", style={"color": "#f8fafc"}),
                        stale_badge,
                    ], className="d-flex align-items-center flex-wrap mb-2"),
                    dbc.Row([
                        dbc.Col([html.Small("Core CPI (ex Food & Energy YoY%)", className="d-block", style={"color": "#cbd5e1"}), html.Span(f"{disloc['cpi_val']:.2f}%", className="fw-bold fs-5 text-info")], md=3),
                        dbc.Col([html.Small("Industrial Input Prices (PPIRM YoY%)", className="d-block", style={"color": "#cbd5e1"}), html.Span(f"{disloc['ppi_val']:.2f}%", className="fw-bold fs-5 text-warning")], md=3),
                        dbc.Col([html.Small("Spread (CPI − PPIRM)", className="d-block", style={"color": "#cbd5e1"}), html.Span(f"{spread_val:+.2f} pp", style={"color": spread_color, "fontWeight": "bold", "fontSize": "1.25rem"})], md=3),
                        dbc.Col([html.Small("Transmission Regime", className="d-block", style={"color": "#cbd5e1"}), html.Span(disloc["regime"], className="fw-semibold", style={"color": "#f8fafc"})], md=3),
                    ]),
                ]),
                className="bg-dark border-secondary mt-3",
            )
        )
    table_div = html.Div(table_children)

    # 3. Details Chart & Table (apply pillar/tier filters safely)
    filtered_details = details.copy() if details is not None else pd.DataFrame()
    if not filtered_details.empty:
        if pillar_filter and pillar_filter != "ALL" and "component" in filtered_details.columns:
            filtered_details = filtered_details[filtered_details["component"] == pillar_filter]
        if tier_filter and tier_filter != "ALL" and "tier" in filtered_details.columns:
            filtered_details = filtered_details[filtered_details["tier"] == tier_filter]

    fig = go.Figure()
    details_table = html.Div()
    if filtered_details is not None and not filtered_details.empty:
        colors = [
            MacroSurpriseEngine.classify_composite(v)[1] if pd.notna(v) else "#78909c"
            for v in filtered_details["z_score"]
        ]
        fig.add_trace(go.Bar(
            x=filtered_details["sub_component"],
            y=filtered_details["z_score"],
            marker_color=colors,
            text=filtered_details["z_score"].round(2).astype(str),
            textposition="outside",
        ))
        fig.update_layout(
            title="Sub-Component Z-Scores by Indicator",
            height=350,
            template="plotly_dark",
            yaxis_title="Z-Score",
            xaxis_tickangle=-45,
            margin=dict(l=40, r=40, t=40, b=80),
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)'
        )
        fig.add_hline(y=1.5, line_dash="dot", line_color="#00c853", annotation_text="Strong +")
        fig.add_hline(y=-1.5, line_dash="dot", line_color="#ff1744", annotation_text="Strong -")
        fig.add_hline(y=0, line_dash="solid", line_color="#78909c")

        display_details = filtered_details.copy()
        for col in ["current_value", "prior_value", "monthly_change", "z_score"]:
            if col in display_details.columns:
                display_details[col] = display_details[col].round(2)
        preferred_cols = [
            "component", "sub_component", "tier", "tier_weight",
            "current_value", "prior_value", "change_fmt", "unit",
            "z_score", "z_change_1m", "z_change_3m", "as_of_date", "signal",
        ]
        ordered_cols = [c for c in preferred_cols if c in display_details.columns] + [
            c for c in display_details.columns if c not in preferred_cols and c != "monthly_change"
        ]
        display_details = display_details[ordered_cols]

        details_table = PerspectiveDataTable(
            data=display_details.to_dict('records'),
            columns=[
                {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_details[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
                for i in display_details.columns
            ],
            page_size=20,
            style_table={'overflowX': 'auto'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
            style_data_conditional=[
                {'if': {'filter_query': '{tier} = "Hard Data"', 'column_id': 'tier'}, 'color': '#00e5ff', 'fontWeight': 'bold'},
                {'if': {'filter_query': '{tier} = "Soft Data"', 'column_id': 'tier'}, 'color': '#ffa726'},
            ]
        )
    else:
        fig = _empty_details_fig("No detailed signals match the active pillar/tier filters")

    return status_msg, gauge_div, table_div, fig, details_table




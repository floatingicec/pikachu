
from __future__ import annotations

from datetime import date
from typing import Any

import dash
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import dcc, dash_table, html
from dash.dependencies import Input, Output, State

from src.dash_app.app import app
from src.dash_app.components.quality_alerts import render_quality_alerts
from src.analytics.engines.macro_surprise_engine import MacroSurpriseEngine
from src.data import dao, unified_dao
from src.data.access.types import DataResult, DataStatus, DataWarning


def _default_macro_details_fig() -> go.Figure:
    components = ["Growth & Output", "Inflation & CPI", "Labour Market", "Central Bank Liquidity"]
    z_scores = [1.25, -0.65, 0.85, -0.40]
    colors = ["#00c853" if z > 0 else "#ff1744" for z in z_scores]
    fig = go.Figure(go.Bar(x=components, y=z_scores, marker_color=colors, text=[f"{z:+.2f}" for z in z_scores], textposition="outside"))
    fig.update_layout(title="4-Pillar Macro Surprise Breakdown (Z-Scores)", template="plotly_dark", height=350, margin=dict(l=30, r=20, t=40, b=40))
    fig.add_hline(y=0, line_dash="solid", line_color="#78909c")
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


layout = html.Div([
    html.H3("Macro Surprise Momentum"),
    html.P("Composite macroeconomic momentum index from Chinese macro data, US breakevens, yield curve, and FX sentiment"),
    html.Hr(),
    dbc.Button("Refresh Data", id="macro-surprise-refresh", color="primary", className="mb-3"),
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
    [Input("macro-surprise-refresh", "n_clicks")]
)
def update_macro_surprise(n_clicks: int | None) -> tuple[Any, Any, Any, go.Figure, Any]:
    # 1. Check DAO macro inputs health and availability
    inputs_result = fetch_macro_surprise_inputs()
    if (
        inputs_result.status in (DataStatus.UNAVAILABLE, DataStatus.INVALID)
        or inputs_result.data is None
        or (isinstance(inputs_result.data, pd.DataFrame) and inputs_result.data.empty)
    ):
        global_banner, widget_alert = render_quality_alerts(inputs_result)
        warning_msg = (
            widget_alert
            or global_banner
            or dbc.Alert(
                f"[{inputs_result.status}] Macro data unavailable. Showing DataWarning instead of broken charts.",
                color="danger" if inputs_result.status in (DataStatus.UNAVAILABLE, DataStatus.INVALID) else "warning",
            )
        )
        empty_fig = _empty_details_fig("Macro data unavailable: DataWarning status")
        empty_table = html.Div(
            dbc.Alert("Sub-component data unavailable due to DAO DataWarning.", color="secondary"),
            className="text-muted text-center p-3",
        )
        empty_gauge = html.Div(
            dbc.Alert("Macro Surprise Score unavailable.", color="secondary"),
            className="col-md-6 offset-md-3 text-center",
        )
        empty_comps = html.Div(
            dbc.Alert("Component breakdown unavailable.", color="secondary"),
        )
        return warning_msg, empty_gauge, empty_comps, empty_fig, empty_table

    try:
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
    if inputs_result.status is not DataStatus.VALID or inputs_result.warnings:
        _, status_msg = render_quality_alerts(inputs_result)
        if status_msg is None:
            status_msg = dbc.Alert("Data refreshed with warnings", color="warning", duration=3000)
    else:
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

        gauge_div = html.Div([
            html.Div(
                [
                    html.Div("COMPOSITE SURPRISE SCORE", style={"fontSize": "14px", "color": "#a0aec0", "letterSpacing": "1px"}),
                    html.Div(f"{z:+.2f}", style={"fontSize": "56px", "fontWeight": "800", "color": color, "lineHeight": "1.2"}),
                    html.Div(label, style={"fontSize": "18px", "fontWeight": "600", "color": color, "marginTop": "4px"}),
                    html.Div(f"🎯 {coherence_label} ({coherence*100:.0f}% pillars agree on direction)", style={"fontSize": "13px", "color": coherence_color, "fontWeight": "600", "marginTop": "8px"}),
                    html.Div(f"{date.today().strftime('%d %b %Y')} · Time-decay weighted (60-day half-life) composite of 4 macro pillars", style={"fontSize": "12px", "color": "#a0aec0", "marginTop": "8px"}),
                ],
                style={"textAlign": "center", "padding": "24px", "borderRadius": "12px", "backgroundColor": f"{color}20", "border": f"2px solid {color}"}
            )
        ], className="col-md-6 offset-md-3")

    # 2. Component Table
    comps = composite[composite["component"] != "Composite Surprise Score"].copy()
    table_div = html.Div()
    if not comps.empty:
        table_rows = []
        for _, row in comps.iterrows():
            label, c = MacroSurpriseEngine.classify_composite(row["avg_z_score"])
            table_rows.append(html.Tr([
                html.Td(row['component'], style={"fontWeight": "600"}),
                html.Td(f"{row['avg_z_score']:+.2f}", style={"color": c, "fontWeight": "700", "textAlign": "center"}),
                html.Td(html.Span(label, style={"backgroundColor": f"{c}22", "color": c, "padding": "2px 10px", "borderRadius": "10px", "fontSize": "12px", "fontWeight": "600"}), style={"textAlign": "center"}),
                html.Td(row['count'], style={"textAlign": "center"})
            ]))
        table_div = dbc.Table([
            html.Thead(html.Tr([
                html.Th("Component"), html.Th("Z-Score", style={"textAlign": "center"}), html.Th("Signal", style={"textAlign": "center"}), html.Th("Sub-Components", style={"textAlign": "center"})
            ])),
            html.Tbody(table_rows)
        ], bordered=False, hover=True, striped=True, responsive=True, style={"backgroundColor": "#1b1c23"})

    # 3. Details Chart & Table
    fig = go.Figure()
    details_table = html.Div()
    if details is not None and not details.empty:
        colors = [
            MacroSurpriseEngine.classify_composite(v)[1] if pd.notna(v) else "#78909c"
            for v in details["z_score"]
        ]
        fig.add_trace(go.Bar(
            x=details["sub_component"],
            y=details["z_score"],
            marker_color=colors,
            text=details["z_score"].round(2).astype(str),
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

        display_details = details.copy()
        for col in ["current_value", "prior_value", "monthly_change", "z_score"]:
            if col in display_details.columns:
                display_details[col] = display_details[col].round(2)

        details_table = dash_table.DataTable(
            data=display_details.to_dict('records'),
            columns=[
                {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_details[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
                for i in display_details.columns
            ],
            page_size=15,
            style_table={'overflowX': 'auto'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
        )
    else:
        fig = _empty_details_fig("No detailed signals available")

    return status_msg, gauge_div, table_div, fig, details_table




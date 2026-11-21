# -*- coding: utf-8 -*-
"""Visual renderers and Plotly charts for Curve Hub in Dash."""
from __future__ import annotations

from typing import Any

import plotly.graph_objects as go
from dash import dcc, html, dash_table

from src.analytics.curves.curve_hub_models import HubSnapshot, build_snapshot_frame
from src.dash_app.components.perspective_grid import PerspectiveDataTable


def normalized_snapshot_meta(snapshot: HubSnapshot) -> dict[str, Any]:
    """Extract normalized metadata dictionary from HubSnapshot."""
    meta = {
        "label": snapshot.label,
        "as_of_date": snapshot.as_of_date.isoformat(),
        "series_name": snapshot.series_name,
        "asset_class": snapshot.asset_class,
        "structure_key": snapshot.structure_key,
    }
    meta.update(snapshot.meta)
    return meta


def render_snapshot_meta(snapshot: HubSnapshot) -> html.Div:
    """Render snapshot metadata as a Dash html.Div."""
    meta = normalized_snapshot_meta(snapshot)
    return html.Div(
        f"{meta['label']} | {meta['as_of_date']} | {meta['series_name']}",
        style={"fontWeight": "600", "fontSize": "14px", "marginBottom": "8px", "color": "#e6edf3"},
    )


def render_snapshot_table(snapshot: HubSnapshot):
    """Render snapshot points table as an interactive J.P. Morgan Perspective grid."""
    df = build_snapshot_frame(snapshot)
    return PerspectiveDataTable(
        data=df.to_dict("records"),
        columns=[{"name": col, "id": col} for col in df.columns],
        psp_title=f"{snapshot.series_name} Curve Snapshot Points",
        style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "padding": "6px", "backgroundColor": "#161b22", "color": "#c9d1d9"},
        style_header={"backgroundColor": "#21262d", "fontWeight": "bold", "color": "#ffffff"},
    )


def build_snapshot_chart(snapshot: HubSnapshot) -> go.Figure:
    """Build a Plotly Figure for a HubSnapshot curve."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=snapshot.x_points,
            y=snapshot.y_points,
            mode="lines+markers",
            customdata=snapshot.point_labels,
            hovertemplate="<b>%{customdata}</b><br>Value: %{y:.4f}<extra></extra>",
            name=snapshot.series_name,
        )
    )
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        title=f"{snapshot.label} - {snapshot.as_of_date.isoformat()}",
        xaxis=dict(
            tickvals=snapshot.x_points,
            ticktext=snapshot.point_labels,
            gridcolor="#1c2333",
            zerolinecolor="#1c2333",
        ),
        yaxis=dict(
            title=snapshot.series_name,
            gridcolor="#1c2333",
            zerolinecolor="#1c2333",
        ),
        height=450,
        margin=dict(l=40, r=20, t=40, b=40),
    )
    return fig


def render_snapshot_chart(snapshot: HubSnapshot) -> dcc.Graph:
    """Render snapshot curve chart as a Dash dcc.Graph."""
    return dcc.Graph(figure=build_snapshot_chart(snapshot), config={"displayModeBar": False})

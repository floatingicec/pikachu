from __future__ import annotations

from typing import Any

import plotly.graph_objects as go
import streamlit as st

from src.analytics.curves.curve_hub_models import HubSnapshot, build_snapshot_frame


def normalized_snapshot_meta(snapshot: HubSnapshot) -> dict[str, Any]:
    meta = {
        "label": snapshot.label,
        "as_of_date": snapshot.as_of_date.isoformat(),
        "series_name": snapshot.series_name,
        "asset_class": snapshot.asset_class,
        "structure_key": snapshot.structure_key,
    }
    meta.update(snapshot.meta)
    return meta


def render_snapshot_meta(snapshot: HubSnapshot) -> None:
    meta = normalized_snapshot_meta(snapshot)
    st.markdown(
        f"**{meta['label']}** | **{meta['as_of_date']}** | **{meta['series_name']}**"
    )


def render_snapshot_table(snapshot: HubSnapshot) -> None:
    st.dataframe(build_snapshot_frame(snapshot), use_container_width=True, hide_index=True)


def build_snapshot_chart(snapshot: HubSnapshot) -> go.Figure:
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
        title=f"{snapshot.label} - {snapshot.as_of_date.isoformat()}",
        xaxis=dict(tickvals=snapshot.x_points, ticktext=snapshot.point_labels),
        yaxis_title=snapshot.series_name,
        height=450,
    )
    return fig


def render_snapshot_chart(snapshot: HubSnapshot) -> None:
    st.plotly_chart(build_snapshot_chart(snapshot), use_container_width=True)



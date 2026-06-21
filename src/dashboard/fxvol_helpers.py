"""Shared UI helpers for the FX Volatility tab.

Used by the sectioned-layout pilot (Vol Monitor, Vol-Carry, Correlation).
"""
from __future__ import annotations

import logging
from typing import Callable

import pandas as pd
import streamlit as st

logger = logging.getLogger(__name__)

# ── format_dataframe ─────────────────────────────────────────────────────────


def format_dataframe(
    df: pd.DataFrame,
    column_specs: dict[str, dict],
) -> "pd.io.formats.style.Styler | pd.DataFrame":
    """Apply column_config to a DataFrame via a declarative spec dict.

    column_specs = {
        "Z-score": {"type": "progress", "min": -3, "max": 3, "format": "%.2f"},
        "Sharpe":  {"type": "number", "format": "%.2f"},
        ...
    }
    """
    if not column_specs:
        return df

    config: dict = {}
    for col, spec in column_specs.items():
        col_type = spec.get("type")
        if col_type == "number" or col_type == "percent":
            config[col] = st.column_config.NumberColumn(
                label=spec.get("label", col),
                format=spec["format"],
                help=spec.get("help"),
            )
        elif col_type == "progress":
            config[col] = st.column_config.ProgressColumn(
                label=spec.get("label", col),
                min_value=spec["min"],
                max_value=spec["max"],
                format=spec["format"],
            )
        elif col_type == "sparkline":
            config[col] = st.column_config.LineChartColumn(
                label=spec.get("label", col),
                width=spec.get("width", "small"),
                y_min=spec.get("y_min"),
                y_max=spec.get("y_max"),
            )
        elif col_type == "text":
            config[col] = st.column_config.TextColumn(
                label=spec.get("label", col),
                help=spec.get("help"),
            )
        else:
            raise ValueError(
                f"Unknown column type '{col_type}' for column '{col}'"
            )

    return df.style
# ── styled_metric_row ─────────────────────────────────────────────────────────


def styled_metric_row(
    metrics: list[tuple[str, str, str | None, list | None]],
    columns: int = 4,
) -> None:
    """Render a row of st.metric tiles with optional sparkline chart_data.

    metrics = [(label, value, delta, series), ...]
    If series is None, no sparkline is rendered.
    """
    cols = st.columns(columns)
    for idx, (label, value, delta, series) in enumerate(metrics):
        with cols[idx % columns]:
            st.metric(
                label=label,
                value=value,
                delta=delta,
                chart_data=series,
                chart_type="line",
            )

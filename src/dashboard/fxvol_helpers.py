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

# "?"? render_panel "?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?"?


def render_panel(
    title: str,
    compute_fn: Callable[[], tuple["pd.DataFrame | None", str | None]],
    render_fn: Callable[["pd.DataFrame"], None],
    controls: dict | None = None,
    panel_key: str = "",
) -> None:
    """Render a sectioned panel: optional controls popover, status-wrapped compute, render_fn.

    compute_fn returns (df, error_message). If df is None and error_message is set,
    shows a warning. If compute_fn raises, shows an error + exception behind an expander.
    """
    if controls:
        with st.popover("sT,? Settings", expanded=False):
            for key, widget in controls.items():
                # widgets are already-built Streamlit elements;
                # controls dict is reserved for future API expansion.
                pass

    with st.status(f"Loading {title}?", expanded=False, state="running") as status:
        try:
            df, error = compute_fn()
        except Exception as exc:
            logger.exception("panel %s failed", panel_key or title)
            status.update(label=f"{title} failed", state="error")
            st.error(f"{title} failed.")
            with st.expander("Traceback", expanded=False):
                st.exception(exc)
            return

        if df is None:
            status.update(label=error or f"{title}: no data", state="error")
            st.warning(error or "No data.")
            return

        status.update(label=f"{title} ready", state="complete")

    render_fn(df)

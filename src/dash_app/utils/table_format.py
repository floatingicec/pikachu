# -*- coding: utf-8 -*-
"""Dash DataTable column formatting helpers.

Audit defect AUD-0229 (Monte Carlo percentile table) rendered raw double-precision
floats such as ``100.87882033891486`` in a trader-facing table.  Tab modules built their
column definitions inline as ``{'name': str(i), 'id': str(i)}`` with no ``format`` spec,
so every float column printed at full precision.

Use :func:`numeric_columns` for any DataFrame rendered through ``dash_table.DataTable``.
"""
from __future__ import annotations

from typing import Any, Sequence

import pandas as pd

DEFAULT_SPECIFIER = ".4f"


def numeric_columns(df: pd.DataFrame, specifier: str = DEFAULT_SPECIFIER) -> list[dict[str, Any]]:
    """Return DataTable column definitions with numeric formatting applied.

    Float columns get ``type="numeric"`` and a format specifier so the browser renders a
    tradable precision instead of the raw float repr.  Non-numeric columns are returned
    unchanged.  ``None``/NaN values are rendered blank rather than as ``nan``.
    """
    columns: list[dict[str, Any]] = []
    for name in df.columns:
        column: dict[str, Any] = {"name": str(name), "id": str(name)}
        try:
            is_float = pd.api.types.is_float_dtype(df[name])
        except Exception:
            is_float = False
        if is_float:
            column["type"] = "numeric"
            column["format"] = {"specifier": specifier}
        columns.append(column)
    return columns


def round_display(df: pd.DataFrame, specifier: str = DEFAULT_SPECIFIER) -> pd.DataFrame:
    """Return a copy of ``df`` with float columns rounded for display.

    Used where a table is rendered by something other than ``dash_table.DataTable``
    (e.g. an HTML table), so the raw float repr never reaches the DOM.
    """
    decimals_text = specifier.rsplit(".", 1)[-1].rstrip("f%")
    decimals = int(decimals_text) if decimals_text.isdigit() else 4
    out = df.copy()
    for name in out.columns:
        try:
            if pd.api.types.is_float_dtype(out[name]):
                out[name] = out[name].round(max(decimals, 0))
        except Exception:
            continue
    return out


def first_numeric_column(df: pd.DataFrame, exclude: Sequence[str] = ()) -> str | None:
    """Return the first numeric column name, skipping ``exclude``."""
    for name in df.columns:
        if str(name) in set(exclude):
            continue
        try:
            if pd.api.types.is_numeric_dtype(df[name]):
                return str(name)
        except Exception:
            continue
    return None

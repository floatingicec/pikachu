"""Convert DAO pivoted history frames to long/tidy format.

The DAO's ``_public_history`` projects canonical rows into a wide/pivoted
DataFrame: when a single field is requested the columns become ticker
names and the index becomes ``datetime``. Many engines across the codebase
expect the long/tidy format with ``trade_date``, ``symbol``, and
``close_price`` columns instead. This module provides a single utility
that normalises both presentations back to long form.
"""

from __future__ import annotations

import pandas as pd


def pivoted_to_long(frame: pd.DataFrame | None, *, value_col: str = "close_price") -> pd.DataFrame:
    """Normalise a DAO history result frame to long/tidy format.

    Handles three presentations:
    1. Already long (has ``trade_date``, ``symbol``, ``close_price``)
    2. Single-field pivoted (datetime index, ticker-name columns)
    3. Multi-field pivoted (datetime index, MultiIndex (symbol, field) columns)
    """
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["trade_date", "symbol", value_col])

    df = frame.copy()

    # Case 1: already long format
    if {"trade_date", "symbol", value_col}.issubset(df.columns):
        return df

    # Reset the index (datetime) to a column
    idx_name = df.index.name
    df = df.reset_index()
    if idx_name in ("datetime", None) and "trade_date" not in df.columns:
        rename_col = "datetime" if "datetime" in df.columns else df.columns[0]
        df = df.rename(columns={rename_col: "trade_date"})
    elif idx_name == "trade_date" and "trade_date" not in df.columns:
        # reset_index may have created a column named "index"
        df = df.rename(columns={"index": "trade_date"})

    # Case 3: MultiIndex columns (symbol, field)
    if isinstance(df.columns, pd.MultiIndex):
        try:
            df = df.xs(value_col, level="field", axis=1)
        except KeyError:
            # Fall back: take the first field level
            pass

    # Case 2: columns are ticker names → melt to long
    if "symbol" not in df.columns and value_col not in df.columns:
        id_vars = ["trade_date"] if "trade_date" in df.columns else [df.columns[0]]
        df = df.melt(id_vars=id_vars, var_name="symbol", value_name=value_col)

    return df

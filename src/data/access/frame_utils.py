"""Convert DAO pivoted history frames to long/tidy format and normalize heterogeneous schemas.

The DAO's ``_public_history`` projects canonical rows into a wide/pivoted
DataFrame: when a single field is requested the columns become ticker
names and the index becomes ``datetime``. Many engines across the codebase
expect the long/tidy format with ``trade_date``, ``symbol``, and
``close_price`` columns instead. This module provides utilities that
normalise heterogeneous column presentations, date headers, and numeric types.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

DATE_CANDIDATES = (
    "trade_date",
    "date",
    "Date",
    "datetime",
    "timestamp",
    "Timestamp",
    "time",
    "Time",
    "as_of_date",
    "event_date",
    "quote_date",
    "val_date",
    "idx",
)

NUMERIC_PRICE_COLUMNS = (
    "open",
    "high",
    "low",
    "close",
    "adj_close",
    "open_price",
    "high_price",
    "low_price",
    "close_price",
    "sett_price",
    "volume",
    "open_interest",
    "spot_price",
    "atm_vol",
    "price",
    "value",
    "rate",
)


def normalize_date_column(frame: pd.DataFrame | None, *, target_col: str = "trade_date") -> pd.DataFrame:
    """Detect and alias heterogeneous date/time columns to a canonical target column."""
    if frame is None or frame.empty:
        return pd.DataFrame(columns=[target_col]) if frame is None else frame.copy()

    df = frame.copy()

    # If index is datetime and target_col is not present
    if target_col not in df.columns:
        if isinstance(df.index, pd.DatetimeIndex) or (df.index.name in DATE_CANDIDATES):
            df = df.reset_index()
            if df.columns[0] != target_col:
                df = df.rename(columns={df.columns[0]: target_col})

    if target_col not in df.columns:
        for col in DATE_CANDIDATES:
            if col in df.columns:
                df = df.rename(columns={col: target_col})
                break

    if target_col in df.columns:
        df[target_col] = pd.to_datetime(df[target_col], errors="coerce")

    return df


def normalize_price_columns(frame: pd.DataFrame | None) -> pd.DataFrame:
    """Cast standard lower-case price, rate, and volume columns to numeric types with NaN handling."""
    if frame is None or frame.empty:
        return pd.DataFrame() if frame is None else frame.copy()

    df = frame.copy()
    for col in df.columns:
        col_lower = str(col).lower().strip()
        if col_lower in NUMERIC_PRICE_COLUMNS or any(
            k in col_lower for k in ("price", "rate", "vol", "volume", "interest")
        ):
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


def normalize_market_frame(frame: pd.DataFrame | None, *, target_date_col: str = "trade_date") -> pd.DataFrame:
    """Full schema normalization: date aliasing, lower-case column normalization, and numeric casting."""
    if frame is None or frame.empty:
        return pd.DataFrame() if frame is None else frame.copy()

    df = normalize_date_column(frame, target_col=target_date_col)
    df = normalize_price_columns(df)
    return df


def pivoted_to_long(frame: pd.DataFrame | None, *, value_col: str = "close_price") -> pd.DataFrame:
    """Normalise a DAO history result frame to long/tidy format.

    Handles heterogeneous presentations:
    1. Already long (has ``trade_date``, ``symbol``, ``close_price``)
    2. Single-field pivoted (datetime index, ticker-name columns)
    3. Multi-field pivoted (datetime index, MultiIndex (symbol, field) columns)
    4. Heterogeneous date column names (Date, datetime, timestamp, etc.)
    """
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["trade_date", "symbol", value_col])

    df = frame.copy()

    # Case 3: MultiIndex columns (symbol, field) - extract requested field before reset_index
    if isinstance(df.columns, pd.MultiIndex):
        if "field" in df.columns.names:
            try:
                df = df.xs(value_col, level="field", axis=1)
            except (KeyError, ValueError):
                try:
                    first_field = df.columns.get_level_values("field")[0]
                    df = df.xs(first_field, level="field", axis=1)
                except Exception:
                    df.columns = [f"{c[0]}_{c[1]}" for c in df.columns]
        elif df.columns.nlevels == 2:
            try:
                if value_col in df.columns.get_level_values(1):
                    df = df.xs(value_col, level=1, axis=1)
                elif value_col in df.columns.get_level_values(0):
                    df = df.xs(value_col, level=0, axis=1)
                else:
                    df.columns = [str(c[0]) for c in df.columns]
            except Exception:
                df.columns = [str(c[0]) for c in df.columns]

    # Resolve date column if already in DataFrame
    if "trade_date" not in df.columns:
        for col in DATE_CANDIDATES:
            if col in df.columns:
                df = df.rename(columns={col: "trade_date"})
                break

    # Case 1: already long format
    if {"trade_date", "symbol", value_col}.issubset(df.columns):
        df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce")
        df[value_col] = pd.to_numeric(df[value_col], errors="coerce")
        return df

    # Reset the index (datetime or named index) to a column
    idx_name = df.index.name
    df = df.reset_index()
    if idx_name in ("datetime", None) and "trade_date" not in df.columns:
        rename_col = "datetime" if "datetime" in df.columns else df.columns[0]
        df = df.rename(columns={rename_col: "trade_date"})
    elif idx_name in ("trade_date", "index") and "trade_date" not in df.columns:
        df = df.rename(columns={"index": "trade_date"})

    # Check date column again after reset_index
    if "trade_date" not in df.columns:
        for col in DATE_CANDIDATES:
            if col in df.columns:
                df = df.rename(columns={col: "trade_date"})
                break

    # Case 2: columns are ticker names -> melt to long
    if "symbol" not in df.columns and value_col not in df.columns:
        id_vars = ["trade_date"] if "trade_date" in df.columns else [df.columns[0]]
        df = df.melt(id_vars=id_vars, var_name="symbol", value_name=value_col)

    if "trade_date" in df.columns:
        df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce")
    if value_col in df.columns:
        df[value_col] = pd.to_numeric(df[value_col], errors="coerce")

    return df

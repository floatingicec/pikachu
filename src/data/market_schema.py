"""Shared market-data schema helpers.

Storage tables use explicit database column names, while Python callers expect a
normalized ``datetime`` index. Keep that translation in one place.
"""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd


OUTPUT_DATE_COLUMN = "datetime"

MARKET_TABLE_DATE_COLUMNS: dict[str, str] = {
    "daily_prices": "trade_date",
    "minute_prices": "trade_time",
    "hourly_prices": "trade_time",
}

_DATE_COLUMN_FALLBACKS = ("datetime", "trade_date", "trade_time", "date")


def market_date_col(table_name: str) -> str:
    """Return the canonical storage date/time column for a market-data table."""
    return MARKET_TABLE_DATE_COLUMNS.get(table_name, OUTPUT_DATE_COLUMN)


def resolve_date_col(table_name: str, available_columns: Iterable[str]) -> str:
    """Pick the best date column from an actual table or parquet schema."""
    cols = set(available_columns)
    canonical = market_date_col(table_name)
    if canonical in cols:
        return canonical
    for candidate in _DATE_COLUMN_FALLBACKS:
        if candidate in cols:
            return candidate
    return canonical


def normalize_market_frame(df: pd.DataFrame, table_name: str | None = None) -> pd.DataFrame:
    """Normalize DB/parquet price rows to a DataFrame indexed by ``datetime``."""
    if df is None or df.empty:
        return df

    out = df.copy()
    table = table_name or ""
    date_col = resolve_date_col(table, out.columns)
    if OUTPUT_DATE_COLUMN not in out.columns and date_col in out.columns:
        out = out.rename(columns={date_col: OUTPUT_DATE_COLUMN})

    if OUTPUT_DATE_COLUMN in out.columns:
        out[OUTPUT_DATE_COLUMN] = pd.to_datetime(out[OUTPUT_DATE_COLUMN], errors="coerce")
        out = out.set_index(OUTPUT_DATE_COLUMN)
    else:
        out.index = pd.to_datetime(out.index, errors="coerce")

    out.index.name = OUTPUT_DATE_COLUMN
    out = out.drop(
        columns=["symbol", "INST", "field", "trade_date", "trade_time"],
        errors="ignore",
    )
    for col in out.select_dtypes(['object']).columns:
        out[col] = pd.to_numeric(out[col], errors='coerce')
    return out

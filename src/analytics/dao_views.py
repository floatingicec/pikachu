"""Dashboard projections built exclusively from unified DAO results."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from typing import Iterable

import pandas as pd

from src.data import dao, unified_dao
from src.data.access import AccessPolicy, DataResult, DataStatus, DataWarning


def close_history(
    symbols: Iterable[str],
    *,
    start: date | datetime,
    end: date | datetime,
) -> DataResult[pd.DataFrame]:
    """Return canonical close history as a dates-by-symbol dashboard frame."""
    requested = tuple(dict.fromkeys(symbol.strip() for symbol in symbols if symbol.strip()))
    result = unified_dao.market.history(
        symbols=requested,
        start=_as_date(start),
        end=_as_date(end),
        fields=("close_price",),
        policy=AccessPolicy.ANALYSIS,
    )
    if result.status in {DataStatus.INVALID, DataStatus.UNAVAILABLE} or result.data is None:
        return result

    frame = result.data
    # The unified market API now returns its canonical history projection in
    # wide form (DatetimeIndex with one column per requested symbol).  Keep
    # accepting the earlier long-form contract too: several dashboard callers
    # use this helper as the boundary between the DAO and Plotly/DataTable.
    # Treating a valid wide frame as an invalid schema makes live data appear
    # unavailable to users.
    if set(requested).issubset(frame.columns):
        wide = frame.copy()
        wide.index = pd.to_datetime(wide.index)
        wide = wide.reindex(columns=list(requested)).sort_index()
        wide.columns.name = None
        return replace(result, data=wide)

    required_columns = {"trade_date", "symbol", "close_price"}
    absent_columns = required_columns.difference(frame.columns)
    if absent_columns:
        return _invalid_projection(
            result,
            code="DASHBOARD_SCHEMA_INVALID",
            message="Canonical market history is missing required dashboard columns.",
            details={"columns": tuple(sorted(absent_columns))},
        )

    available = set(frame["symbol"].dropna().astype(str))
    missing_symbols = tuple(symbol for symbol in requested if symbol not in available)
    
    # Process into wide format before checking for missing symbols
    # so we can keep the available data
    projected = frame.copy()
    projected["trade_date"] = pd.to_datetime(projected["trade_date"])
    projected["close_price"] = pd.to_numeric(projected["close_price"], errors="coerce")
    wide = projected.pivot(
        index="trade_date",
        columns="symbol",
        values="close_price",
    ).sort_index()
    # It will missing some columns, so only reindex what's available
    wide = wide.reindex(columns=[s for s in requested if s in available])
    wide.columns.name = None
    
    if missing_symbols:
        warning = DataWarning(
            code="DASHBOARD_SYMBOLS_MISSING",
            message=(
                "Required market series are missing; the affected dashboard "
                "analysis has been blocked."
            ),
            severity="critical",
            details={"symbols": missing_symbols},
        )
        return replace(
            result,
            # A partial symbol set cannot satisfy a multi-series analysis
            # contract. Keep the missing-series warning and make the result
            # unusable so callers using require_usable() cannot accidentally
            # calculate on an incomplete panel.
            data=None,
            status=DataStatus.UNAVAILABLE,
            warnings=result.warnings + (warning,),
        )

    return replace(result, data=wide)


def _invalid_projection(
    result: DataResult[pd.DataFrame],
    *,
    code: str,
    message: str,
    details: dict[str, object],
    status: DataStatus = DataStatus.INVALID,
) -> DataResult[pd.DataFrame]:
    warning = DataWarning(
        code=code,
        message=message,
        severity="critical",
        details=details,
    )
    return replace(
        result,
        data=None,
        status=status,
        warnings=result.warnings + (warning,),
    )


def _as_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


__all__ = ["close_history"]


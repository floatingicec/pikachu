"""
Unit tests for DAO Schema Normalization, Date Column Aliasing, and STIR Futures Sanitization.
"""

from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd
import pytest

from src.core.llm_tools import _tool_get_fx_rate, _tool_load_series
from src.data.access import DataResult, DataStatus
from src.data.access.frame_utils import (
    normalize_date_column,
    normalize_price_columns,
    normalize_market_frame,
    pivoted_to_long,
)
from src.data.ingestion.citi_velocity_ingest import validate_ingestion_frame
from src.strategies.rate_decision import (
    RateDecisionEngine,
    sanitize_central_bank_futures_feed,
    sanitize_stir_futures,
)


def test_date_normalization_across_heterogeneous_columns():
    # Test 'Date' capitalized
    df1 = pd.DataFrame({"Date": ["2026-07-27", "2026-07-28"], "close": [7.25, 7.26]})
    norm1 = normalize_date_column(df1)
    assert "trade_date" in norm1.columns
    assert pd.api.types.is_datetime64_any_dtype(norm1["trade_date"])

    # Test 'datetime'
    df2 = pd.DataFrame({"datetime": [datetime(2026, 7, 27), datetime(2026, 7, 28)], "close": [7.25, 7.26]})
    norm2 = normalize_date_column(df2)
    assert "trade_date" in norm2.columns

    # Test 'timestamp'
    df3 = pd.DataFrame({"timestamp": ["2026-07-27", "2026-07-28"], "close": [7.25, 7.26]})
    norm3 = normalize_date_column(df3)
    assert "trade_date" in norm3.columns

    # Test 'idx'
    df4 = pd.DataFrame({"idx": ["2026-07-27", "2026-07-28"], "close": [7.25, 7.26]})
    norm4 = normalize_date_column(df4)
    assert "trade_date" in norm4.columns


def test_numeric_price_normalization_and_nan_handling():
    df = pd.DataFrame({
        "trade_date": ["2026-07-27", "2026-07-28"],
        "OPEN": ["7.24", "7.25"],
        "close_price": ["7.2550", "invalid"],
        "volume": ["1000", "NaN"],
    })
    norm = normalize_price_columns(df)
    assert pd.api.types.is_numeric_dtype(norm["OPEN"])
    assert pd.api.types.is_numeric_dtype(norm["close_price"])
    assert pd.api.types.is_numeric_dtype(norm["volume"])
    assert pd.isna(norm["close_price"].iloc[1])


def test_pivoted_to_long_handles_wide_dao_output_without_keyerror():
    # Simulate wide DAO history output (datetime index, ticker columns)
    wide_df = pd.DataFrame(
        {"CNH Curncy": [7.2450, 7.2510, 7.2580]},
        index=pd.DatetimeIndex(["2026-08-18", "2026-08-19", "2026-08-20"], name="datetime"),
    )
    long_df = pivoted_to_long(wide_df, value_col="close_price")

    assert "trade_date" in long_df.columns
    assert "symbol" in long_df.columns
    assert "close_price" in long_df.columns
    assert len(long_df) == 3
    assert long_df.iloc[-1]["symbol"] == "CNH Curncy"
    assert long_df.iloc[-1]["close_price"] == 7.2580


def test_llm_tool_get_fx_rate_runs_without_trade_date_keyerror(monkeypatch):
    # Mock DAO market history returning wide format
    class _MockMarket:
        def history(self, **kwargs):
            frame = pd.DataFrame(
                {"CNH Curncy": [7.25, 7.26]},
                index=pd.DatetimeIndex(["2026-08-19", "2026-08-20"], name="datetime"),
            )
            return DataResult(data=frame, status=DataStatus.VALID)

    class _MockDAO:
        market = _MockMarket()

    from src.core import llm_tools
    monkeypatch.setattr(llm_tools, "dao", _MockDAO())
    monkeypatch.setattr(llm_tools, "unified_dao", _MockDAO())

    result = _tool_get_fx_rate({"pair": "CNH Curncy", "days": 5})
    assert "CNH Curncy" in result
    assert "latest close: 7.2600" in result
    assert "KeyError" not in result


def test_validate_ingestion_frame_filters_zero_rates_and_stir_glitches():
    df = pd.DataFrame({
        "symbol": ["USDCNH Curncy", "USDCNH Curncy", "FF1 Comdty", "FF2 Comdty", "FF3 Comdty"],
        "close_price": [7.25, 0.0, 94.75, 100.0, 94.60],
        "volume": [1000, 1000, 500, 0, 0],
    })

    cleaned = validate_ingestion_frame(df, allow_negative_rates=False)

    # 0.0 close_price filtered
    # FF2 Comdty (100.0 with 0 volume) filtered
    # FF3 Comdty (94.60 with 0 volume) kept
    assert len(cleaned) == 3
    assert set(cleaned["symbol"].values) == {"USDCNH Curncy", "FF1 Comdty", "FF3 Comdty"}


def test_fomc_probability_with_dirty_synthetic_data():
    dirty_df = pd.DataFrame({
        "contract": ["FF1", "FF2", "FF3", "FF4", "FF5"],
        "close": [94.50, 100.00, np.nan, -1.0, 94.40],
        "volume": [1000, 0, 100, 100, 500],
        "open_interest": [5000, 0, 0, 0, 2000],
    })

    clean = sanitize_stir_futures(
        dirty_df,
        current_target_rate=5.50,
        allow_negative_rates=False,
        price_col="close",
        volume_col="volume",
        open_int_col="open_interest",
    )

    assert set(clean["contract"].values) == {"FF1", "FF5"}
    assert all(clean["close"] < 99.90)
    assert all(clean["close"] > 70.00)
    assert not clean.isna().any().any()

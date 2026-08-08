import pandas as pd

from src.data.market_schema import market_date_col, normalize_market_frame, resolve_date_col


def test_market_date_col_uses_canonical_storage_names():
    assert market_date_col("daily_prices") == "trade_date"
    assert market_date_col("minute_prices") == "trade_time"
    assert market_date_col("unknown_table") == "datetime"


def test_resolve_date_col_prefers_available_canonical_column():
    assert resolve_date_col("minute_prices", ["datetime", "trade_time"]) == "trade_time"
    assert resolve_date_col("daily_prices", ["datetime", "close_price"]) == "datetime"


def test_normalize_market_frame_returns_datetime_index_and_drops_storage_columns():
    df = pd.DataFrame(
        {
            "symbol": ["CNH Curncy"],
            "field": ["OHLC"],
            "trade_date": ["2026-07-01"],
            "close_price": [7.1],
        }
    )

    out = normalize_market_frame(df, "daily_prices")

    assert out.index.name == "datetime"
    assert out.index[0] == pd.Timestamp("2026-07-01")
    assert list(out.columns) == ["close_price"]


def test_normalize_market_frame_coerces_decimal():
    import decimal
    df = pd.DataFrame(
        {
            "symbol": ["CNH Curncy"],
            "field": ["OHLC"],
            "trade_date": ["2026-07-01"],
            "close_price": [decimal.Decimal("7.1234")],
        }
    )
    out = normalize_market_frame(df, "daily_prices")
    assert out["close_price"].dtype == "float64"
    assert out["close_price"].iloc[0] == 7.1234

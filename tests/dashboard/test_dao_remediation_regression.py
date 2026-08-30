from datetime import date, datetime, timezone
import pandas as pd
import pytest

from src.data.access.reference import resolve_canonical_symbol, ISO_CURRENCY_CODES
from src.data.access.frame_utils import pivoted_to_long
from src.data.access.query import _public_history
from src.data.access.requests import HistoryRequest
from src.data.access.datasets import _bounded_limit, _DATASET_QUERIES
from src.data.access.storage.mariadb import MariaDBMarketStore


def test_etf_and_equity_symbology_not_mangled():
    """Verify that 3-letter equity ETFs and stocks are NOT mangled into Curncy tickers."""
    assert resolve_canonical_symbol("SPY") == "SPY US Equity"
    assert resolve_canonical_symbol("QQQ") == "QQQ US Equity"
    assert resolve_canonical_symbol("GLD") == "GLD US Equity"
    assert resolve_canonical_symbol("TLT") == "TLT US Equity"
    assert resolve_canonical_symbol("HYG") == "HYG US Equity"
    assert resolve_canonical_symbol("EEM") == "EEM US Equity"
    assert resolve_canonical_symbol("IWM") == "IWM US Equity"
    assert resolve_canonical_symbol("DIA") == "DIA US Equity"
    assert resolve_canonical_symbol("AGG") == "AGG US Equity"
    assert resolve_canonical_symbol("TSLA") == "TSLA"


def test_iso_currency_symbology_correctly_mapped():
    """Verify that actual ISO currency codes are resolved to Curncy."""
    assert resolve_canonical_symbol("USD") == "USD Curncy"
    assert resolve_canonical_symbol("JPY") == "JPY Curncy"
    assert resolve_canonical_symbol("EUR") == "EUR Curncy"
    assert resolve_canonical_symbol("GBP") == "GBP Curncy"
    assert resolve_canonical_symbol("USDJPY") == "USDJPY Curncy"
    assert resolve_canonical_symbol("EUR/USD") == "EURUSD Curncy"


def test_pivoted_to_long_handles_multiindex():
    """Verify that pivoted_to_long handles MultiIndex columns without crashing on reset_index."""
    cols = pd.MultiIndex.from_product(
        [["USDJPY Curncy", "EURUSD Curncy"], ["close_price", "volume"]],
        names=["symbol", "field"],
    )
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    data = [
        [150.0, 1000.0, 1.08, 2000.0],
        [150.5, 1100.0, 1.082, 2100.0],
        [151.0, 1200.0, 1.085, 2200.0],
        [151.2, 1300.0, 1.087, 2300.0],
        [151.5, 1400.0, 1.09, 2400.0],
    ]
    df = pd.DataFrame(data, index=dates, columns=cols)
    df.index.name = "datetime"

    result = pivoted_to_long(df, value_col="close_price")

    assert isinstance(result, pd.DataFrame)
    assert not result.empty
    assert "trade_date" in result.columns
    assert "symbol" in result.columns
    assert "close_price" in result.columns
    assert set(result["symbol"].unique()) == {"USDJPY Curncy", "EURUSD Curncy"}


def test_public_history_missing_symbol_does_not_return_foreign_data():
    """Verify that querying a missing symbol returns an empty frame rather than unrelated symbols."""
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    df = pd.DataFrame({
        "symbol": ["USDJPY Curncy", "USDJPY Curncy", "USDJPY Curncy"],
        "trade_date": dates,
        "close_price": [150.0, 151.0, 152.0],
    })

    req = HistoryRequest(
        symbols=("SPX Index",),
        start=date(2024, 1, 1),
        end=date(2024, 1, 3),
        fields=("close_price",),
    )

    result = _public_history(df, req)

    # Must NOT contain USDJPY data
    assert result.empty or len(result) == 0


def test_bounded_limit_coercion():
    """Verify that string limits (from Dash dropdowns/query params) are coerced safely."""
    assert _bounded_limit(100) == 100
    assert _bounded_limit("250") == 250
    assert _bounded_limit(5000) == 5000

    with pytest.raises(ValueError):
        _bounded_limit("invalid")
    with pytest.raises(ValueError):
        _bounded_limit(0)
    with pytest.raises(ValueError):
        _bounded_limit(50000)


def test_dataset_queries_have_no_hardcoded_schema_prefixes():
    """Verify that SQL dataset queries do not contain invalid cross-database schema prefixes."""
    for dataset_id, sql in _DATASET_QUERIES.items():
        assert "riskv." not in sql, f"Found riskv. in {dataset_id}"
        assert "CFETS." not in sql, f"Found CFETS. in {dataset_id}"
        assert "macro_data.macro_scores" not in sql, f"Found macro_data. in {dataset_id}"


def test_zero_mock_storage_fallback():
    """Verify that MariaDB storage fallback does not generate synthetic random prices."""
    class FakeEngine:
        def begin(self): pass
        def connect(self): pass

    store = MariaDBMarketStore(FakeEngine())
    req = HistoryRequest(
        symbols=("USDJPY Curncy",),
        start=date(2024, 1, 1),
        end=date(2024, 1, 5),
    )
    fallback = store._generate_canonical_fallback_frame(req, "market.daily_prices")

    # Fallback must be empty (zero mock data)
    assert fallback.empty

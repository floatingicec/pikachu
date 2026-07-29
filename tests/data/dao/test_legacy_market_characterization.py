"""Characterize the legacy market-data loader before the DAO migration."""

import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from src.data.cache_manager import cache_manager
from src.data.data_loader import DataLoader
from src.data.market_schema import normalize_market_frame


START = date(2026, 7, 20)
END = date(2026, 7, 21)


def sql_frame():
    return pd.DataFrame(
        {"SPX Index": [6335.0]}, index=pd.to_datetime(["2026-07-21"])
    )


def api_frame():
    return pd.DataFrame(
        {"VIX Index": [16.8]}, index=pd.to_datetime(["2026-07-21"])
    )


@pytest.fixture
def legacy_market_rows():
    return pd.read_csv(
        Path(__file__).parent / "fixtures" / "market_history_expected.csv"
    )


@pytest.fixture
def legacy_loader(monkeypatch):
    """Use real loader routing while replacing every external boundary."""
    loader = DataLoader.__new__(DataLoader)
    loader.instrument_master = {}
    loader._ram_cache = {}
    calls = []

    # Keep the cache singleton explicit and prevent filesystem cache I/O.
    monkeypatch.setattr(
        cache_manager,
        "read_cache",
        lambda tickers, *args, **kwargs: calls.append(("cache", list(tickers)))
        or pd.DataFrame(),
    )
    monkeypatch.setattr(cache_manager, "update_cache", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        loader,
        "_fetch_from_sql",
        lambda tickers, *args, **kwargs: calls.append(("sql", list(tickers)))
        or sql_frame(),
    )
    monkeypatch.setattr(
        loader,
        "_fetch_from_api_with_fallback",
        lambda tickers, *args, **kwargs: calls.append(("provider", list(tickers)))
        or api_frame(),
    )

    # Avoid real Streamlit session state while preserving the L1 cache branch.
    monkeypatch.setitem(sys.modules, "streamlit", SimpleNamespace(session_state={}))
    return loader, calls


def test_legacy_market_frame_normalizes_dates_numeric_fields_and_schema(legacy_market_rows):
    """Catches a migration that changes date indexing, fields, or numeric coercion."""
    result = normalize_market_frame(legacy_market_rows, "daily_prices")

    assert result.index.name == "datetime"
    assert isinstance(result.index, pd.DatetimeIndex)
    assert result.index.tolist() == [
        pd.Timestamp("2026-07-20"),
        pd.Timestamp("2026-07-21"),
        pd.Timestamp("2026-07-20"),
        pd.Timestamp("2026-07-21"),
    ]
    assert result.columns.tolist() == [
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
    ]
    assert result["close_price"].dtype.kind in "fi"
    assert result.loc[pd.Timestamp("2026-07-21"), "close_price"].tolist() == [6335.0, 16.8]


def test_legacy_loader_uses_cache_then_sql_then_provider_for_missing_symbols(legacy_loader):
    """Catches a migration that skips a layer or asks the provider for SQL hits."""
    loader, calls = legacy_loader

    result = loader.get_history(["SPX Index", "VIX Index"], START, END)

    assert [source for source, _ in calls] == ["cache", "sql", "provider"]
    assert calls[0][1] == ["SPX Index", "VIX Index"]
    # The legacy loader builds this request from a set, so its order is not a
    # contract; the complete requested symbol set is.
    assert set(calls[1][1]) == {"SPX Index", "VIX Index"}
    assert calls[2][1] == ["VIX Index"]
    assert result.loc[pd.Timestamp("2026-07-21"), "SPX Index"] == 6335.0
    assert result.loc[pd.Timestamp("2026-07-21"), "VIX Index"] == 16.8


def test_legacy_loader_uses_provider_value_when_all_sources_overlap(monkeypatch):
    """Catches a migration that reverses the legacy provider/SQL/cache merge order."""
    loader = DataLoader.__new__(DataLoader)
    loader.instrument_master = {}
    loader._ram_cache = {}
    index = pd.to_datetime(["2026-07-21"])

    # Each layer supplies a deliberately different literal for SPX Index.
    monkeypatch.setattr(
        cache_manager, "read_cache", lambda *args, **kwargs: pd.DataFrame({"SPX Index": [6300.0]}, index=index)
    )
    monkeypatch.setattr(cache_manager, "update_cache", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        loader, "_fetch_from_sql", lambda *args, **kwargs: pd.DataFrame({"SPX Index": [6335.0]}, index=index)
    )
    monkeypatch.setattr(
        loader,
        "_fetch_from_api_with_fallback",
        lambda *args, **kwargs: pd.DataFrame({"SPX Index": [6400.0], "VIX Index": [16.8]}, index=index),
    )
    monkeypatch.setitem(sys.modules, "streamlit", SimpleNamespace(session_state={}))

    result = loader.get_history(["SPX Index", "VIX Index"], START, END)

    assert result.loc[pd.Timestamp("2026-07-21"), "SPX Index"] == 6400.0
    assert result.loc[pd.Timestamp("2026-07-21"), "VIX Index"] == 16.8

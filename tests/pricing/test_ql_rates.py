"""Tests for the defensive fetch_curve parser."""
import json
import pathlib
from unittest.mock import patch, MagicMock
import pandas as pd
import pytest


@pytest.fixture
def mock_bulkref_ticker_field():
    """Mock bulkref where the tenor field is named 'Ticker' (Bloomberg variant)."""
    df = pd.DataFrame({
        "security": ["YCSW0490 Index"] * 4,
        "position": [0, 1, 2, 3],
        "name": ["Ticker", "Ticker", "Ticker", "Ticker"],
        "value": ["1M", "3M", "6M", "1Y"],
    })
    yield_field_df = pd.DataFrame({
        "security": ["YCSW0490 Index"] * 4,
        "position": [0, 1, 2, 3],
        "name": ["Par Rate", "Par Rate", "Par Rate", "Par Rate"],
        "value": [5.33, 5.40, 5.20, 4.75],
    })
    return pd.concat([df, yield_field_df], ignore_index=True)


@pytest.fixture
def mock_bulkref_empty():
    return pd.DataFrame(columns=["security", "position", "name", "value"])


def test_fetch_curve_resolves_ticker_field_alias(mock_bulkref_ticker_field):
    """When bulkref uses 'Ticker' as the tenor field name, parser still works."""
    from src.pricing.ql_rates import ql_rates
    with patch("src.pricing.ql_rates.bw.bulkref", return_value=mock_bulkref_ticker_field):
        result = ql_rates.fetch_curve("YCSW0490 Index")
    assert result == {"1M": 5.33, "3M": 5.40, "6M": 5.20, "1Y": 4.75}


def test_fetch_curve_returns_none_on_empty_bulkref(mock_bulkref_empty, monkeypatch):
    """When bulkref returns empty and ticker has no fallback, returns None."""
    from src.pricing import ql_rates as mod
    import tempfile
    tmpdir = tempfile.mkdtemp()
    monkeypatch.chdir(tmpdir)
    with patch.object(mod.bw, "bulkref", return_value=mock_bulkref_empty):
        result = mod.ql_rates.fetch_curve("YCSW9999 Index")
    assert result is None


def test_fetch_curve_returns_none_when_no_fallback(mock_bulkref_empty, monkeypatch):
    """When bulkref is empty AND no static JSON, returns None."""
    from src.pricing import ql_rates as mod
    import tempfile
    tmpdir = tempfile.mkdtemp()  # empty dir, no JSON
    monkeypatch.chdir(tmpdir)
    with patch.object(mod.bw, "bulkref", return_value=mock_bulkref_empty):
        result = mod.ql_rates.fetch_curve("YCSW9999 Index")
    assert result is None


def test_fetch_curve_handles_exception(monkeypatch):
    """When bulkref raises an exception, falls back gracefully."""
    from src.pricing import ql_rates as mod
    import tempfile
    tmpdir = tempfile.mkdtemp()
    monkeypatch.chdir(tmpdir)
    with patch.object(mod.bw, "bulkref", side_effect=RuntimeError("network down")):
        result = mod.ql_rates.fetch_curve("YCSW9999 Index")
    assert result is None


def test_fetch_curve_loads_fallback_data(mock_bulkref_empty, monkeypatch):
    """When bulkref is empty, fetch_curve loads fallback data from source-relative config."""
    from src.pricing import ql_rates as mod
    import tempfile
    tmpdir = tempfile.mkdtemp()
    monkeypatch.chdir(tmpdir)
    with patch.object(mod.bw, "bulkref", return_value=mock_bulkref_empty):
        result = mod.ql_rates.fetch_curve("YCSW0490 Index")
    assert isinstance(result, dict)
    assert result.get("1M") == 5.33
    assert result.get("3M") == 5.40

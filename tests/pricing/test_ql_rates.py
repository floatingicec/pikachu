"""Tests for the defensive fetch_curve parser."""
from unittest.mock import patch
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
    from src.pricing import ql_rates as mod
    with patch.object(mod, "_fetch_bulkref", return_value=mock_bulkref_ticker_field):
        result = mod.ql_rates.fetch_curve("YCSW0490 Index")
    assert result == {"1M": 5.33, "3M": 5.40, "6M": 5.20, "1Y": 4.75}


def test_fetch_curve_returns_fallback_on_empty_bulkref(mock_bulkref_empty):
    """When bulkref returns empty, fetch_curve falls back to static JSON."""
    from src.pricing import ql_rates as mod
    fallback = {"1M": 5.33}
    with patch.object(mod, "_load_static_fallback", return_value=fallback):
        with patch.object(mod, "_fetch_bulkref", return_value=mock_bulkref_empty):
            result = mod.ql_rates.fetch_curve("YCSW0490 Index")
    assert result == fallback


def test_fetch_curve_returns_none_when_no_fallback(mock_bulkref_empty):
    """When bulkref is empty AND no static JSON, returns None."""
    from src.pricing import ql_rates as mod
    with patch.object(mod, "_load_static_fallback", return_value=None):
        with patch.object(mod, "_fetch_bulkref", return_value=mock_bulkref_empty):
            result = mod.ql_rates.fetch_curve("YCSW9999 Index")
    assert result is None


def test_fetch_curve_handles_exception():
    """When bulkref raises an exception, falls back gracefully."""
    from src.pricing import ql_rates as mod
    with patch.object(mod, "_load_static_fallback", return_value=None):
        with patch.object(mod, "_fetch_bulkref", side_effect=RuntimeError("network down")):
            result = mod.ql_rates.fetch_curve("YCSW9999 Index")
    assert result is None

def test_create_ois_curve_low_rate_scaling():
    import datetime as dt
    from src.pricing import ql_rates
    val_date = dt.date(2023, 1, 1)
    swaps_dict = {"1M": 0.25, "3M": 1.5} # 25 bps, 150 bps
    curve, _ = ql_rates.ql_rates.create_ois_curve(swaps_dict, val_date=val_date)
    
    # Extract the zero rates from the curve to ensure they are ~0.0025, not ~0.25
    nodes = curve.nodes()
    rate_1m = nodes[1][1] # First node is evaluation date (0), second is 1M
    
    # 0.25% should be roughly 0.0025 in continuous compounding
    assert 0.0024 < rate_1m < 0.0026


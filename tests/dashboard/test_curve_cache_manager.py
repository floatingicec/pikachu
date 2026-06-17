"""Tests for curve_cache_manager — all Bloomberg calls mocked by conftest."""
import json
import tempfile
from datetime import date, timedelta
from unittest.mock import patch, MagicMock, mock_open

import pandas as pd
import pytest

from src.dashboard.curve_cache_manager import (
    load_registry,
    save_registry,
    get_preloaded_curves,
    toggle_preload,
    check_curve_status,
)


def test_load_registry():
    """load_registry reads a valid JSON file."""
    data = {"curves": {"USD-IRS": {"preload": True}}}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        f_path = f.name
    try:
        result = load_registry(f_path)
        assert result == data
    finally:
        import os; os.unlink(f_path)


def test_save_registry():
    """save_registry writes valid JSON that can be read back."""
    data = {"curves": {"HKD-3m": {"preload": True, "bbg_ticker": "YCSW0040"}}}
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
        f_path = f.name
    save_registry(data, f_path)
    with open(f_path) as f:
        result = json.load(f)
    assert result == data


def test_get_preloaded_curves_filters_and_sorts():
    """get_preloaded_curves returns only curves with preload=true + bbg_ticker, sorted by priority."""
    registry = {
        "curves": {
            "USD-IRS": {"preload": True, "bbg_ticker": "YCSW0049", "refresh_priority": 2},
            "HKD-3m": {"preload": True, "bbg_ticker": "YCSW0010", "refresh_priority": 1},
            "EUR-ESTR": {"preload": False, "bbg_ticker": "YCSW0010"},
            "JPY-IRS": {"preload": True},  # missing bbg_ticker — excluded
        }
    }
    result = get_preloaded_curves(registry)
    assert len(result) == 2
    assert result[0][0] == "HKD-3m"  # priority 1 first
    assert result[1][0] == "USD-IRS"  # priority 2 second


def test_toggle_preload():
    """toggle_preload writes True/False to the JSON file."""
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
        json.dump({"curves": {"HKD-3m": {"preload": False}}}, f)
        f_path = f.name
    toggle_preload("HKD-3m", True, f_path)
    with open(f_path) as f:
        registry = json.load(f)
    assert registry["curves"]["HKD-3m"]["preload"] is True
    toggle_preload("HKD-3m", False, f_path)
    with open(f_path) as f:
        registry = json.load(f)
    assert registry["curves"]["HKD-3m"]["preload"] is False


@patch("src.dashboard.curve_cache_manager.ENGINE")
def test_check_curve_status_has_today(mock_engine):
    """check_curve_status detects today's data via MAX(as_of_date)."""
    mock_conn = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_conn.execute.return_value.fetchone.return_value = (date.today(), 10)
    result = check_curve_status("HKD-3m")
    assert result["has_today"] is True
    assert result["days_cached"] == 10


@patch("src.dashboard.curve_cache_manager.ENGINE")
def test_check_curve_status_stale(mock_engine):
    """check_curve_status reports staleness when max_date < today."""
    mock_conn = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    stale_date = date.today() - timedelta(days=3)
    mock_conn.execute.return_value.fetchone.return_value = (stale_date, 5)
    result = check_curve_status("HKD-3m")
    assert result["has_today"] is False
    assert result["staleness_days"] == 3


@patch("src.dashboard.curve_cache_manager.ENGINE")
def test_check_curve_status_never_fetched(mock_engine):
    """check_curve_status handles NULL max_date (never fetched)."""
    mock_conn = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_conn.execute.return_value.fetchone.return_value = (None, 0)
    result = check_curve_status("EUR-ESTR")
    assert result["has_today"] is False
    assert result["days_cached"] == 0
    assert result["staleness_days"] == -1


@patch("src.dashboard.curve_cache_manager.bulkref")
@patch("src.dashboard.curve_cache_manager.ENGINE")
def test_fetch_and_store_success(mock_engine, mock_bulkref):
    """fetch_and_store_curve parses bulkref result and inserts."""
    mock_conn = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_bulkref.return_value = pd.DataFrame({
        "Tenor": ["3M", "1Y", "5Y"],
        "Tenor Ticker": ["HDSW3M", "HDSW1Y", "HDSW5Y"],
        "Mid Yield": [2.988, 3.25, 3.82],
    })
    from src.dashboard.curve_cache_manager import fetch_and_store_curve
    result = fetch_and_store_curve("HKD-3m", "YCSW0040", curve_id=4)
    assert result is True
    # Verify INSERT was called with parsed JSON
    call_kwargs = mock_conn.execute.call_args[0][1]
    assert "3M" in call_kwargs["tenors"]
    assert call_kwargs["ck"] == "HKD-3m"


@patch("src.dashboard.curve_cache_manager.bulkref")
def test_fetch_and_store_bloomberg_down(mock_bulkref):
    """fetch_and_store_curve returns False when Bloomberg fails."""
    mock_bulkref.side_effect = Exception("API not running")
    from src.dashboard.curve_cache_manager import fetch_and_store_curve
    result = fetch_and_store_curve("HKD-3m", "YCSW0040")
    assert result is False


@patch("src.dashboard.curve_cache_manager.bulkref")
def test_fetch_and_store_empty_result(mock_bulkref):
    """fetch_and_store_curve returns False when bulkref returns empty."""
    mock_bulkref.return_value = pd.DataFrame()
    from src.dashboard.curve_cache_manager import fetch_and_store_curve
    result = fetch_and_store_curve("HKD-3m", "YCSW0040")
    assert result is False

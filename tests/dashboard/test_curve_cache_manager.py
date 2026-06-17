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


@patch("src.dashboard.curve_cache_manager.ENGINE")
def test_get_curve_history(mock_engine):
    """get_curve_history returns DataFrame with as_of_date and tenor_rates."""
    import json
    mock_conn = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_conn.execute.return_value.fetchall.return_value = [
        (date(2026, 6, 15), json.dumps({"3M": 2.988, "1Y": 3.25})),
        (date(2026, 6, 16), json.dumps({"3M": 3.0, "1Y": 3.27})),
    ]
    from src.dashboard.curve_cache_manager import get_curve_history
    df = get_curve_history("HKD-3m", date(2026, 6, 1), date(2026, 6, 17))
    assert len(df) == 2
    assert list(df.columns) == ["as_of_date", "tenor_rates"]
    assert df["as_of_date"].iloc[0] == date(2026, 6, 15)
    assert df["tenor_rates"].iloc[0]["3M"] == 2.988


@patch("src.dashboard.curve_cache_manager.load_registry")
@patch("src.dashboard.curve_cache_manager.ENGINE")
def test_get_monitor_data(mock_engine, mock_load_registry):
    """get_monitor_data returns DataFrame with per-curve cache stats."""
    mock_load_registry.return_value = {
        "curves": {
            "USD-IRS": {"currency": "USD", "type": "IRS", "preload": True, "bbg_ticker": "YCSW0049"},
            "HKD-3m": {"currency": "HKD", "type": "3m", "preload": False, "bbg_ticker": "YCSW0010"},
        }
    }
    mock_conn = MagicMock()
    mock_engine.connect.return_value.__enter__.return_value = mock_conn
    mock_conn.execute.return_value.fetchall.return_value = [
        ("USD-IRS", date.today(), 1305),
        ("HKD-3m", date.today() - timedelta(days=3), 5),
    ]
    from src.dashboard.curve_cache_manager import get_monitor_data
    df = get_monitor_data("fake_path.json")
    assert len(df) == 2
    assert list(df.columns) == [
        "curve_key", "currency", "type", "preload",
        "has_bbg_ticker", "days_cached", "max_date",
        "staleness_days", "up_to_date"
    ]
    usd_row = df[df["curve_key"] == "USD-IRS"].iloc[0]
    assert usd_row["preload"] == True
    assert usd_row["has_bbg_ticker"] == True
    assert usd_row["up_to_date"] == True


@patch("src.dashboard.curve_cache_manager.fetch_and_store_curve")
@patch("src.dashboard.curve_cache_manager.check_curve_status")
@patch("src.dashboard.curve_cache_manager.load_registry")
def test_preload_curves_fetches_missing(mock_load_registry, mock_check_status, mock_fetch):
    """preload_curves fetches curves missing today's data, skips up-to-date ones."""
    mock_load_registry.return_value = {
        "curves": {
            "USD-IRS": {"preload": True, "bbg_ticker": "YCSW0049", "refresh_priority": 1},
            "HKD-3m": {"preload": True, "bbg_ticker": "YCSW0010", "refresh_priority": 2},
            "EUR-ESTR": {"preload": True, "bbg_ticker": "YCSW0010", "refresh_priority": 3},
        }
    }
    # USD-IRS up to date, HKD-3m missing, EUR-ESTR fetch fails
    def status_side_effect(curve_key):
        statuses = {
            "USD-IRS": {"has_today": True, "max_date": date.today()},
            "HKD-3m": {"has_today": False, "max_date": date.today() - timedelta(days=1)},
            "EUR-ESTR": {"has_today": False, "max_date": None},
        }
        return statuses.get(curve_key, {"has_today": False})
    mock_check_status.side_effect = status_side_effect
    mock_fetch.side_effect = lambda curve_key, **kw: curve_key != "EUR-ESTR"

    from src.dashboard.curve_cache_manager import preload_curves
    fetched = preload_curves("fake_path.json", parallel=False)

    assert "HKD-3m" in fetched
    assert "USD-IRS" not in fetched  # was up to date
    assert "EUR-ESTR" not in fetched  # fetch failed
    assert len(fetched) == 1

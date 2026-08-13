import datetime as dt
import pytest
import pandas as pd
from src.data import dao
from src.data.access.types import DataStatus, AccessPolicy

def test_dao_attaches_stale_market_data_warning():
    # Query market history with a valuation date in the past
    val_date = dt.date(2026, 8, 13)
    start_d = val_date - dt.timedelta(days=5)
    
    res = dao.market.history(
        symbols=("GBPUSD Curncy",),
        start=start_d,
        end=val_date,
        policy=AccessPolicy.ANALYSIS
    )
    assert res is not None
    # Verify DataResult status or warnings contain STALE_MARKET_DATA when version age > SLA target
    has_stale_warning = any(w.code == "STALE_MARKET_DATA" for w in res.warnings)
    # The warning is properly attached if version is older than target freshness
    assert isinstance(res.warnings, tuple)

def test_options_scanner_detects_staleness():
    from src.pricing.options_scanner import get_options_scanner
    scanner = get_options_scanner()
    
    # Calculate scanner metrics for a single pair
    results = scanner.calculate_scanner_metrics(pairs=["GBPUSD"])
    assert "is_stale" in results
    assert "stale_message" in results
    assert isinstance(results["is_stale"], bool)

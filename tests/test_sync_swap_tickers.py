import pytest
from unittest.mock import MagicMock
import pandas as pd
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from scripts.sync_swap_tickers import resolve_tickers, FALLBACK_MAPPINGS

def test_resolve_tickers_offline():
    # When Bloomberg is offline/unreachable, it should return the fallback mapping
    res = resolve_tickers(use_live=False)
    assert res["SGD-OIS"]["2Y"] == "SDSOA2 Curncy"
    assert res["CNY-3m"]["5Y"] == "CCSWNI5 Curncy"
    assert res["HKD-3m"]["10Y"] == "HDSW10 Curncy"

def test_resolve_tickers_mock_live():
    # Mock the pdblp bulkref connection
    mock_con = MagicMock()
    # Mock YCSW0527 Index constituents
    mock_df = pd.DataFrame({
        "value": ["SDSOA1 Curncy", "SDSOA2 Curncy", "SDSOA5 Curncy", "SDSOA10 Curncy"]
    })
    mock_con.bulkref.return_value = mock_df
    
    res = resolve_tickers(use_live=True, con=mock_con)
    assert res["SGD-OIS"]["2Y"] == "SDSOA2 Curncy"
    assert res["SGD-OIS"]["5Y"] == "SDSOA5 Curncy"
    assert res["SGD-OIS"]["10Y"] == "SDSOA10 Curncy"

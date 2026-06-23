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
    mock_con = MagicMock()
    
    def side_effect(bbg_curve, field):
        tickers_map = {
            "YCSW0195 Index": ["JYSOA2 Curncy", "JYSOA5 Curncy", "JYSOA10 Curncy"],
            "YCSW0181 Index": ["CCSWNI2 Curncy", "CCSWNI5 Curncy", "CCSWNI10 Curncy"],
            "YCSW0057 Index": ["KWSW2 Curncy", "KWSW5 Curncy", "KWSW10 Curncy"],
            "YCSW0527 Index": ["SDSOA2 Curncy", "SDSOA5 Curncy", "SDSOA10 Curncy"],
            "YCSW0010 Index": ["HDSW2 Curncy", "HDSW5 Curncy", "HDSW10 Curncy"],
            "YCSW0146 Index": ["THBOS2 Curncy", "THBOS5 Curncy", "THBOS10 Curncy"]
        }
        tickers = tickers_map.get(bbg_curve, [])
        return pd.DataFrame({"value": tickers})
        
    mock_con.bulkref.side_effect = side_effect
    
    res = resolve_tickers(use_live=True, con=mock_con)
    
    # Assert curve-specific matches
    assert res["JPY-OIS"]["2Y"] == "JYSOA2 Curncy"
    assert res["CNY-3m"]["5Y"] == "CCSWNI5 Curncy"
    assert res["SGD-OIS"]["10Y"] == "SDSOA10 Curncy"
    assert res == FALLBACK_MAPPINGS

def test_resolve_tickers_exception():
    mock_con = MagicMock()
    mock_con.bulkref.side_effect = Exception("Bloomberg Offline")
    res = resolve_tickers(use_live=True, con=mock_con)
    # It should fallback to FALLBACK_MAPPINGS
    assert res == FALLBACK_MAPPINGS

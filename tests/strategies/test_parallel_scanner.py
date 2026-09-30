import pytest
import pandas as pd
from src.strategies.parallel_scanner import ParallelScanner

def test_parallel_scanner_execution():
    scanner = ParallelScanner(max_workers=2)
    # Using small sample for test
    tickers = ["SPX Index", "KWSWO5 Curncy"]
    result = scanner.run_all(tickers, window_days=30)
    
    assert isinstance(result, pd.DataFrame)
    assert not result.empty
    assert "Ticker" in result.columns
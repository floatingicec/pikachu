import sys
from unittest.mock import MagicMock

# Mock blpapi entirely so api_bloomberg can load
sys.modules['blpapi'] = MagicMock()
sys.modules['pdblp'] = MagicMock()
import src.core.api_bloomberg

import pandas as pd
import numpy as np
import datetime as dt
from unittest.mock import patch

def mock_bdh(tickers, fields, start, end):
    dates = pd.date_range(start, end, freq='B')
    data = {}
    for t in tickers:
        if "V" in t:
            data[t] = 10.0 + np.random.randn(len(dates)) * 0.5
        else:
            data[t] = 100 * np.cumprod(1 + np.random.randn(len(dates)) * 0.001)
    return pd.DataFrame(data, index=dates)

def mock_bdp(tickers, fields):
    # Depending on what the code expects, FF1 Comdty expects "PX_LAST", others might expect "value"
    # We will return PX_LAST for FF1 Comdty.
    data = {'PX_LAST': [95.0 + np.random.randn() for _ in tickers]}
    return pd.DataFrame(data, index=tickers)

with patch('src.core.api_bloomberg.bdh', side_effect=mock_bdh), patch('src.core.api_bloomberg.bdp', side_effect=mock_bdp):
    print("--- Testing VanillaOptionsScanner ---")
    from src.pricing.options_scanner import get_vanilla_options_scanner
    scanner = get_vanilla_options_scanner()
    res = scanner.calculate_scanner_metrics(['EURUSD', 'USDJPY'])
    print("CALL keys:", res['CALL'].columns.tolist() if not res['CALL'].empty else 'Empty')
    print(res['CALL'].head())
    
    print("\n--- Testing Macro Monitor ---")
    from src.dashboard.macro_monitor_tab import fetch_fed_funds_futures, fetch_inflation_metrics
    ff_df = fetch_fed_funds_futures()
    print("Fed Funds shape:", ff_df.shape)
    print(ff_df.head())
    
    inf_df = fetch_inflation_metrics()
    print("Inflation shape:", inf_df.shape)
    print(inf_df.head())
    print("\n[SUCCESS] Both modules ran step-by-step and returned dataframes correctly.")

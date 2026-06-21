"""
Fetch full curve data via bulkref for all target curves.
Also check what the correct curve tickers are.
"""
import sys; sys.path.insert(0, 'U:/PythonN')
import pandas as pd
from src.core import api_bloomberg as bw

# Target curves
curves = {
    'HKD-3m':  'YCSW0010 Index',   # HKD vs 3M HIBOR (confirmed)
    'SGD-OIS': 'YCSW0527 Index',   # SGD OIS SORA
    'KRW-3m':  'YCSW0203 Index',   # currently in registry (but is TWD)
    'USD-OIS': 'YCSW0490 Index',   # USD SOFR (known working)
    'SGD-3m':  'YCSW0208 Index',   # SGD vs 3M (try this for swap curve)
}

for ckey, ticker in curves.items():
    print(f'\n=== {ckey} ({ticker}) ===')
    try:
        result = bw.bulkref(ticker, 'CURVE_TENOR_RATES')
        if result is not None and not result.empty:
            print(f'  Rows: {len(result)}')
            print(f'  Columns: {list(result.columns)}')
            print(f'  Head:')
            print(result.head(30).to_string())
            
            # Try to pivot like ql_rates.fetch_curve does
            try:
                curve_data = result.pivot(index='position', columns='name', values='value')
                print(f'\n  Pivoted shape: {curve_data.shape}')
                print(f'  Columns: {list(curve_data.columns)}')
                print(curve_data.head(20).to_string())
            except Exception as e:
                print(f'  Pivot error: {e}')
        else:
            print('  No data returned')
    except Exception as e:
        print(f'  Error: {e}')

print('\nDone')

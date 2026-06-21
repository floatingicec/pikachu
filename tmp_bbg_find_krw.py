"""
Find the correct KRW curve ticker. Try various YCSW candidates.
"""
import sys; sys.path.insert(0, 'U:/PythonN')
import pandas as pd
from src.core import api_bloomberg as bw

# KRW curve_id = 57 -> YCSW0057 Index?
# Also try other formats
candidates = {
    'YCSW0057 Index': 'curve_id 57',
    'YCSW5203 Index': 'alt format',
    'YCSW00057 Index': '5-digit ID',
    'YCSW0103 Index': 'KRW NDIRS?',
}

for tkr, desc in candidates.items():
    print(f'\n=== {tkr} ({desc}) ===')
    try:
        result = bw.bulkref(tkr, 'CURVE_TENOR_RATES')
        if result is not None and not result.empty:
            # Check the NAME
            from src.core import api_bloomberg as bw2
            name_df = bw2.bdp(tkr, 'NAME')
            print(f'  NAME: {name_df}')
            print(f'  Rows: {len(result)}')
            print(result.head(10).to_string())
        else:
            print('  No data')
    except Exception as e:
        print(f'  Error: {e}')

# Also try to find KRW by looking at what YCSW tickers exist
# Test other YCSW numbers around 57
print('\n=== Testing YCSW00xx range ===')
for num in [57, 58, 59, 60, 61, 62, 63, 64, 65, 66]:
    tkr = f'YCSW00{num} Index' if num < 100 else f'YCSW0{num} Index'
    try:
        n = bw.bdp(tkr, 'NAME')
        if n is not None and not n.empty and n.iloc[0, 0]:
            print(f'  {tkr}: {n.iloc[0, 0]}')
    except:
        pass

print('\nDone')

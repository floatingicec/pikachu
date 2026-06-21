import sys; sys.path.insert(0, 'U:\\PythonN')
from src.core.cfg_base import sql_string
from sqlalchemy import create_engine, text
import json

engine = create_engine(f'{sql_string}pikachu_v2')

def run(q, **p):
    with engine.connect() as c:
        return c.execute(text(q), p).fetchall()

# Check what HKD forward data looks like
print('=== HKD forward sample ===')
rows = run("""
    SELECT trade_date, symbol, close_price 
    FROM daily_prices 
    WHERE symbol IN ('USDHKD Curncy', 'HKD+3M FMD Curncy', 'HKD+12M FMD Curncy')
      AND trade_date = '2026-06-10'
      AND field = 'OHLC'
    ORDER BY symbol
""")
for r in rows:
    print(f'  {r[1]:30s} = {r[2]}')

# Check if Bloomberg can connect
print('\n=== Bloomberg API check ===')
try:
    import blpapi
    print(f'  blpapi version: {blpapi.__version__ if hasattr(blpapi, "__version__") else "ok"}')
except Exception as e:
    print(f'  blpapi import error: {e}')

# Check xbbg (Bloomberg wrapper) 
try:
    import xbbg
    print(f'  xbbg: available')
    # Test connection
    from xbbg import blp
    result = blp.bdib('EURUSD Curncy', start='2026-06-17', end='2026-06-17')
    if result is not None and not result.empty:
        print(f'  xbbg test: {result.iloc[0].to_dict()}')
    else:
        print(f'  xbbg test: no data returned')
except Exception as e:
    print(f'  xbbg error: {e}')

# Check api_bloomberg.py for connection
print('\n=== api_bloomberg.py ===')
from src.core import api_bloomberg
# Check if it has a connection test
if hasattr(api_bloomberg, 'test_connection'):
    try:
        result = api_bloomberg.test_connection()
        print(f'  test_connection: {result}')
    except Exception as e:
        print(f'  test_connection error: {e}')
else:
    print(f'  Methods: {[m for m in dir(api_bloomberg) if not m.startswith("_")]}')

print('\nDone')

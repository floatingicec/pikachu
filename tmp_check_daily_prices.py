import sys; sys.path.insert(0, 'U:\\PythonN')
from src.core.cfg_base import sql_string
from sqlalchemy import create_engine, text

engine = create_engine(f'{sql_string}pikachu_v2')

def run(q, **p):
    with engine.connect() as c:
        return c.execute(text(q), p).fetchall()

# Check HKDI3M Index, HKD+3M, HKD+12M data
print('=== HKDI3M Index data ===')
rows = run("SELECT trade_date, close_price FROM daily_prices WHERE symbol='HKDI3M Index' AND field='OHLC' ORDER BY trade_date DESC LIMIT 5")
for r in rows:
    print(f'  {r[0]}: {r[1]}')

print()
print('=== HKD+3M FMD Curncy data ===')
rows = run("SELECT trade_date, close_price FROM daily_prices WHERE symbol='HKD+3M FMD Curncy' AND field='OHLC' ORDER BY trade_date DESC LIMIT 5")
for r in rows:
    print(f'  {r[0]}: {r[1]}')

print()
print('=== HKD+12M FMD Curncy data ===')
rows = run("SELECT trade_date, close_price FROM daily_prices WHERE symbol='HKD+12M FMD Curncy' AND field='OHLC' ORDER BY trade_date DESC LIMIT 5")
for r in rows:
    print(f'  {r[0]}: {r[1]}')

# Check what other HKD/SGD/KRW symbols exist (any field)
print()
print('=== ALL HKD/SGD/KRW symbols (any field) ===')
rows = run("SELECT DISTINCT symbol FROM daily_prices WHERE symbol LIKE '%HKD%' OR symbol LIKE '%SGD%' OR symbol LIKE '%KRW%' ORDER BY symbol")
for r in rows:
    cnt = run("SELECT COUNT(*) FROM daily_prices WHERE symbol=:s", s=r[0])[0][0]
    dmin = run("SELECT MIN(trade_date) FROM daily_prices WHERE symbol=:s", s=r[0])[0][0]
    dmax = run("SELECT MAX(trade_date) FROM daily_prices WHERE symbol=:s", s=r[0])[0][0]
    print(f'  {r[0]:40s} {cnt:5d} rows  {dmin} to {dmax}')

# Check if there's a Wind-based data fetcher in the codebase
import os, glob
wind_files = glob.glob('src/**/*wind*', root_dir='U:\\PythonN', recursive=True)
print(f'\n=== Wind-related files ===')
for f in wind_files:
    print(f'  {f}')

bloomberg_files = glob.glob('src/**/*bloomberg*', root_dir='U:\\PythonN', recursive=True)
print(f'\n=== Bloomberg-related files ===')
for f in bloomberg_files:
    print(f'  {f}')

import sys; sys.path.insert(0, 'U:\\PythonN')
from src.core.cfg_base import sql_string
from sqlalchemy import create_engine, text, inspect
import json

engine = create_engine(f'{sql_string}pikachu_v2')

def run(q, **params):
    with engine.connect() as conn:
        return conn.execute(text(q), params).fetchall()

def run1(q, **params):
    with engine.connect() as conn:
        return conn.execute(text(q), params).scalar()

# 1. daily_prices: HKD/SGD/KRW symbols
print('=== daily_prices: HKD/SGD/KRW/NDIRS symbols (field=OHLC) ===')
rows = run("""
    SELECT DISTINCT symbol FROM daily_prices
    WHERE (symbol LIKE '%HKD%' OR symbol LIKE '%HKIO%' OR symbol LIKE '%HIBOR%'
           OR symbol LIKE '%SGD%' OR symbol LIKE '%SORA%' OR symbol LIKE '%SOR%'
           OR symbol LIKE '%KRW%' OR symbol LIKE '%KWCD%' OR symbol LIKE '%KWCDC%'
           OR symbol LIKE '%NDIRS%' OR symbol LIKE '%IRS%' OR symbol LIKE '%OIS%')
      AND field = 'OHLC'
    ORDER BY symbol
""")
for r in rows:
    print(f'  {r[0]}')

# 2. ir_curves: ALL currencies 
print()
print('=== ir_curves: ALL currencies ===')
rows2 = run("SELECT DISTINCT ccy FROM ir_curves ORDER BY ccy")
for r in rows2:
    cnt = run1("SELECT COUNT(*) FROM ir_curves WHERE ccy = :c", c=r[0])
    tenors = run("SELECT DISTINCT tenor FROM ir_curves WHERE ccy = :c ORDER BY CAST(tenor AS SIGNED)", c=r[0])
    dmin = run1("SELECT MIN(curve_date) FROM ir_curves WHERE ccy = :c", c=r[0])
    dmax = run1("SELECT MAX(curve_date) FROM ir_curves WHERE ccy = :c", c=r[0])
    print(f'  {r[0]}: {cnt} rows, tenors={[t[0] for t in tenors]}, {dmin} to {dmax}')

# 3. Wind API
print()
print('=== Wind API check ===')
try:
    from WindPy import w
    w.start()
    print(f'WindPy: OK (code={w.isconnected()})')
    w.close()
except Exception as e:
    print(f'WindPy: {e}')

# 4. Bloomberg check 
print()
print('=== Bloomberg check ===')
for m in ['blp', 'blpapi', 'xbbg']:
    try:
        exec(f'import {m}')
        print(f'{m}: available')
    except:
        print(f'{m}: not available')

# 5. Missing curves from registry
print()
print('=== Missing from curve_objects (first 20) ===')
with open('U:\\PythonN\\config\\curve_registry.json') as f:
    registry = json.load(f)
existing = set(r[0] for r in run("SELECT DISTINCT curve_key FROM curve_objects"))
missing = [k for k in registry['curves'] if k not in existing]
print(f'  {len(missing)} curves missing from DB')
for k in sorted(missing)[:20]:
    c = registry['curves'][k]
    bbg = c.get('bbg_ticker', '')
    print(f'  {k:30s} {c["currency"]:5s} {c["type"]:10s} bbg={bbg}')

import sys; sys.path.insert(0, 'U:/PythonN')
from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string
import json

engine = create_engine(f'{sql_string}pikachu_v2')
with engine.connect() as c:
    rows = c.execute(text("""
        SELECT curve_key, tenor_rates
        FROM curve_objects
        WHERE curve_key IN ('HKD-3m', 'SGD-OIS', 'KRW-3m')
        AND source = 'bloomberg_swap_curve'
        ORDER BY curve_key
    """)).fetchall()
    
    for r in rows:
        print(f'{r[0]}:')
        tr = json.loads(r[1])
        for k, v in sorted(tr.items(), key=lambda x: ({'D':0,'W':1,'M':2,'Y':3}.get(x[0][-1],4), int(x[0][:-1]) if x[0][:-1].isdigit() else 999)):
            print(f'  {k:5s} = {repr(v)}')
        print()

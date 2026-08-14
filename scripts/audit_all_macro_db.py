import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

print("=== COMPLETE AUDIT OF ALL DATABASES & MACRO TABLES ON NAS-CY ===")

with engine.connect() as conn:
    dbs = [r[0] for r in conn.execute(text("SHOW DATABASES")).fetchall()]
    print("Databases on server:", dbs)
    
    for db in dbs:
        if db in ['information_schema', 'performance_schema', 'mysql', 'sys']:
            continue
        tables = [r[0] for r in conn.execute(text(f"SHOW TABLES IN {db}")).fetchall()]
        macro_tables = [t for t in tables if any(k in t.lower() for k in ['macro', 'cpi', 'infl', 'gdp', 'rate', 'policy', 'taylor', 'yield', 'cb_', 'central', 'fred', 'bloomberg', 'wind', 'econ', 'country', 'curve', 'ois'])]
        if macro_tables:
            print(f"\n--- Database: {db} (Found {len(macro_tables)} matching tables) ---")
            for t in macro_tables:
                try:
                    cnt = conn.execute(text(f"SELECT COUNT(*) FROM {db}.{t}")).scalar()
                    cols = [c[0] for c in conn.execute(text(f"DESCRIBE {db}.{t}")).fetchall()]
                    # Check if there is a date column
                    dt_cols = [c for c in cols if any(d in c.lower() for d in ['date', 'time', 'dt', 'period', 'as_of'])]
                    max_dt = None
                    if dt_cols and cnt > 0:
                        dt_col = dt_cols[0]
                        max_dt = conn.execute(text(f"SELECT MAX({dt_col}) FROM {db}.{t}")).scalar()
                    print(f"  * {db}.{t}: {cnt:,} rows | Date: {max_dt} | Cols: {cols[:6]}")
                except Exception as e:
                    print(f"  * {db}.{t}: Error: {e}")

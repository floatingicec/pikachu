import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

print("=== CHECKING MACRO & CENTRAL BANK DATA ===")
with engine.connect() as conn:
    # Check tables in pikachu_v2
    all_tables = [r[0] for r in conn.execute(text("SHOW TABLES")).fetchall()]
    print("Tables in pikachu_v2 matching macro/rate/policy/cpi/gdp:")
    for t in all_tables:
        if any(k in t.lower() for k in ['macro', 'rate', 'policy', 'cpi', 'gdp', 'cb_', 'central_bank', 'taylor']):
            cnt = conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
            print(f"  - {t}: {cnt} rows")

    # Check macro_data database
    try:
        m_tables = [r[0] for r in conn.execute(text("SHOW TABLES IN macro_data")).fetchall()]
        print("\nTables in macro_data:")
        for t in m_tables:
            cnt = conn.execute(text(f"SELECT COUNT(*) FROM macro_data.{t}")).scalar()
            print(f"  - macro_data.{t}: {cnt} rows")
            if cnt > 0:
                cols = [c[0] for c in conn.execute(text(f"DESCRIBE macro_data.{t}")).fetchall()]
                print(f"    cols: {cols}")
                sample = pd.read_sql(f"SELECT * FROM macro_data.{t} LIMIT 3", conn)
                print(f"    sample:\n{sample.to_string(index=False)}")
    except Exception as e:
        print(f"Error checking macro_data: {e}")


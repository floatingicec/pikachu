import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

print("=== CHECKING TAYLOR TABLES ===")
with engine.connect() as conn:
    tables = [r[0] for r in conn.execute(text("SHOW TABLES")).fetchall() if 'taylor' in r[0].lower()]
    print('Taylor tables in pikachu_v2:', tables)
    if 'macro_taylor_inputs' in tables:
        df = pd.read_sql("SELECT country_code, region, MIN(report_date) as min_dt, MAX(report_date) as max_dt, COUNT(*) as cnt FROM macro_taylor_inputs GROUP BY country_code, region", conn)
        print("\nmacro_taylor_inputs breakdown:")
        print(df.to_string(index=False))
        
        sample = pd.read_sql("SELECT * FROM macro_taylor_inputs ORDER BY report_date DESC LIMIT 10", conn)
        print("\nLatest 10 rows in macro_taylor_inputs:")
        print(sample.to_string(index=False))
    else:
        print("macro_taylor_inputs NOT FOUND in pikachu_v2")


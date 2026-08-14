import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/macro_data')

print("=== CHECKING MACRO_DATA.MACRO_DATA METRICS & COUNTRIES ===")
with engine.connect() as conn:
    df_metrics = pd.read_sql("SELECT DISTINCT angle, metric_name, COUNT(*) as cnt FROM macro_data GROUP BY angle, metric_name ORDER BY cnt DESC LIMIT 50", conn)
    print("Top Metrics in macro_data.macro_data:")
    print(df_metrics.to_string(index=False))
    
    df_countries = pd.read_sql("SELECT country_code, COUNT(DISTINCT metric_name) as num_metrics, MIN(report_date) as min_dt, MAX(report_date) as max_dt, COUNT(*) as total_rows FROM macro_data GROUP BY country_code", conn)
    print("\nCountries in macro_data.macro_data:")
    print(df_countries.to_string(index=False))

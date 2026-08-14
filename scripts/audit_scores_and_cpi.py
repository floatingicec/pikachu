import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

engine = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/macro_data')

print("=== MACRO SCORES & MACRO DATA AUDIT ===")
with engine.connect() as conn:
    scores = pd.read_sql("SELECT * FROM macro_scores ORDER BY report_date DESC", conn)
    print("macro_scores (all rows):")
    print(scores.to_string(index=False))
    
    # Check latest CPI by country in macro_data
    latest_cpi = pd.read_sql("""
        SELECT country_code, metric_name, metric_value, report_date, source
        FROM macro_data
        WHERE metric_name IN ('CORE_CPI', 'CPI_YOY', 'CPI_Y', 'PPI_Y', 'GDP_YOY', 'IND_PROD')
          AND report_date >= '2026-01-01'
        ORDER BY country_code, report_date DESC
    """, conn)
    print("\nLatest CPI & Growth observations in macro_data (2026):")
    print(latest_cpi.drop_duplicates(subset=['country_code', 'metric_name']).to_string(index=False))

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine
from src.risk.taylor_rule_engine import TAYLOR_COUNTRY_CONFIG

engine_macro = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/macro_data')
engine_pika = create_database_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')

print("=== AUDITING AVAILABLE MACRO DATA FOR TAYLOR COUNTRIES ===")

with engine_macro.connect() as conn:
    for code, cfg in TAYLOR_COUNTRY_CONFIG.items():
        # Check macro_data.macro_data
        cpi_rows = pd.read_sql(text(f"""
            SELECT report_date, metric_name, metric_value, source 
            FROM macro_data 
            WHERE country_code = '{code}' AND (metric_name LIKE '%CPI%' OR metric_name LIKE '%INFL%')
            ORDER BY report_date DESC LIMIT 3
        """), conn)
        
        gdp_rows = pd.read_sql(text(f"""
            SELECT report_date, metric_name, metric_value, source 
            FROM macro_data 
            WHERE country_code = '{code}' AND (metric_name LIKE '%GDP%' OR metric_name LIKE '%IND%')
            ORDER BY report_date DESC LIMIT 3
        """), conn)
        
        rate_rows = pd.read_sql(text(f"""
            SELECT report_date, metric_name, metric_value, source 
            FROM macro_data 
            WHERE country_code = '{code}' AND (metric_name LIKE '%RATE%' OR metric_name LIKE '%YIELD%' OR metric_name LIKE '%POLICY%')
            ORDER BY report_date DESC LIMIT 3
        """), conn)
        
        print(f"\n--- {code} ({cfg['name']}) ---")
        if not cpi_rows.empty:
            print(f"  Latest CPI: {cpi_rows.iloc[0]['report_date']} | {cpi_rows.iloc[0]['metric_name']} = {cpi_rows.iloc[0]['metric_value']}")
        else:
            print("  Latest CPI: NONE")
            
        if not gdp_rows.empty:
            print(f"  Latest GDP: {gdp_rows.iloc[0]['report_date']} | {gdp_rows.iloc[0]['metric_name']} = {gdp_rows.iloc[0]['metric_value']}")
        else:
            print("  Latest GDP: NONE")
            
        if not rate_rows.empty:
            print(f"  Latest Rate: {rate_rows.iloc[0]['report_date']} | {rate_rows.iloc[0]['metric_name']} = {rate_rows.iloc[0]['metric_value']}")
        else:
            print("  Latest Rate: NONE")

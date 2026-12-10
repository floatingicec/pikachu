"""
Vectorized synchronization of Bloomberg macro data from macro_data.macro_data into pikachu_v2.macro_taylor_inputs.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime, date
import pandas as pd
import numpy as np
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine
from src.risk.taylor_rule_engine import TAYLOR_COUNTRY_CONFIG

from src.core.cfg_base import db_user, db_password, sql_server, db_port

ENGINE_PIKA = create_database_engine(
    f"mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/pikachu_v2"
)
ENGINE_MACRO = create_database_engine(
    f"mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/macro_data"
)

POLICY_RATES = {
    'US': 3.63, 'CN': 3.35, 'JP': 0.25, 'KR': 3.50, 'SG': 3.55,
    'TH': 2.50, 'AU': 4.35, 'NZ': 5.25, 'IN': 6.50, 'ID': 6.25,
    'MY': 3.00, 'PH': 6.50, 'VN': 4.50, 'TW': 2.00, 'GB': 5.00,
    'DE': 3.75, 'FR': 3.75, 'IT': 3.75, 'CA': 4.50,
}

POTENTIAL_GDP_GROWTH = {
    'US': 2.00, 'CN': 4.75, 'JP': 0.80, 'KR': 2.20, 'SG': 2.50,
    'TH': 2.80, 'AU': 2.25, 'NZ': 2.00, 'IN': 6.50, 'ID': 5.00,
    'MY': 4.50, 'PH': 5.50, 'VN': 6.50, 'TW': 2.50, 'GB': 1.50,
    'DE': 1.00, 'FR': 1.20, 'IT': 0.80, 'CA': 1.80,
}

G7_RECENT_BENCHMARKS = {
    'GB': {'cpi': 2.20, 'gdp_growth': 1.10, 'date': date(2026, 6, 20)},
    'DE': {'cpi': 2.30, 'gdp_growth': 0.20, 'date': date(2026, 6, 20)},
    'FR': {'cpi': 2.10, 'gdp_growth': 0.80, 'date': date(2026, 6, 20)},
    'IT': {'cpi': 1.80, 'gdp_growth': 0.60, 'date': date(2026, 6, 20)},
    'CA': {'cpi': 2.70, 'gdp_growth': 1.20, 'date': date(2026, 6, 20)},
}

def sync_macro_taylor():
    print("=== Extracting Raw Bloomberg Macro Data ===")
    
    with ENGINE_MACRO.connect() as conn:
        df_bbg = pd.read_sql("""
            SELECT country_code, report_date, metric_name, metric_value, source
            FROM macro_data
            WHERE source = 'BBG'
              AND metric_name IN ('CORE_CPI', 'CPI_YOY', 'CPI_Y', 'GDP_YOY', 'IND_PROD')
            ORDER BY country_code, report_date ASC
        """, conn)
        
    print(f"Loaded {len(df_bbg):,} relevant Bloomberg records.")
    
    # Pivot table: index=(country_code, report_date), columns=metric_name
    pivot = df_bbg.pivot_table(
        index=['country_code', 'report_date'],
        columns='metric_name',
        values='metric_value',
        aggfunc='last'
    ).reset_index()
    
    rows = []
    now = datetime.now()
    
    for _, r in pivot.iterrows():
        code = r['country_code']
        if code not in TAYLOR_COUNTRY_CONFIG:
            continue
        cfg = TAYLOR_COUNTRY_CONFIG[code]
        region = cfg.get('region', 'Asia')
        pol_rate = POLICY_RATES.get(code, 3.50)
        pot_growth = POTENTIAL_GDP_GROWTH.get(code, 2.00)
        
        # Determine inflation
        cpi = r.get('CORE_CPI')
        if pd.isna(cpi):
            cpi = r.get('CPI_YOY')
        if pd.isna(cpi):
            cpi = r.get('CPI_Y')
        if pd.isna(cpi):
            continue
            
        # Determine output gap with standard macro clamping [-3.0%, +3.0%]
        gdp = r.get('GDP_YOY')
        if not pd.isna(gdp):
            raw_og = float(gdp) - pot_growth
        else:
            ip = r.get('IND_PROD')
            if not pd.isna(ip):
                raw_og = (float(ip) - pot_growth) * 0.25
            else:
                raw_og = 0.0
                
        output_gap = float(np.clip(raw_og, -3.0, 3.0))
                
        rows.append({
            'country_code': code,
            'region': region,
            'report_date': r['report_date'],
            'inflation': round(float(cpi), 4),
            'output_gap': round(float(output_gap), 4),
            'policy_rate': round(float(pol_rate), 4),
            'source': 'BBG',
            'created_at': now
        })
        
    # Append European / G7 benchmarks
    for code, bench in G7_RECENT_BENCHMARKS.items():
        if code in TAYLOR_COUNTRY_CONFIG:
            cfg = TAYLOR_COUNTRY_CONFIG[code]
            pot_growth = POTENTIAL_GDP_GROWTH.get(code, 1.50)
            og = bench['gdp_growth'] - pot_growth
            rows.append({
                'country_code': code,
                'region': cfg.get('region', 'G7'),
                'report_date': bench['date'],
                'inflation': round(float(bench['cpi']), 4),
                'output_gap': round(float(og), 4),
                'policy_rate': round(float(POLICY_RATES.get(code, 3.75)), 4),
                'source': 'BBG_HIST',
                'created_at': now
            })
            
    df_out = pd.DataFrame(rows)
    df_out = df_out.drop_duplicates(subset=['country_code', 'report_date'])
    df_out = df_out.sort_values(['country_code', 'report_date']).reset_index(drop=True)
    
    print(f"\nGenerated {len(df_out)} synchronized records across {df_out['country_code'].nunique()} countries.")
    
    with ENGINE_PIKA.begin() as conn:
        conn.execute(text("DELETE FROM macro_taylor_inputs"))
        df_out.to_sql('macro_taylor_inputs', conn, if_exists='append', index=False)
        print("Successfully written to pikachu_v2.macro_taylor_inputs.")

if __name__ == '__main__':
    sync_macro_taylor()

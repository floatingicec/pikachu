"""
Populate pikachu_v2.vol_surfaces from FXVOL database and daily_prices.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime
import pandas as pd
from sqlalchemy import text
from src.data.access.storage.connections import create_database_engine

from src.core.cfg_base import db_user, db_password, sql_server, db_port

DB_URL = f"mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/pikachu_v2"
engine = create_database_engine(DB_URL)

def populate_vol_surfaces():
    print("=== Populating pikachu_v2.vol_surfaces ===")
    fxvol_engine = create_database_engine(
        f"mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/FXVOL"
    )
    
    with fxvol_engine.connect() as conn:
        df = pd.read_sql(text("SELECT * FROM FXVOL ORDER BY datetime"), conn)
    
    if df.empty:
        print("No data found in FXVOL.FXVOL")
        return
    
    df['datetime'] = pd.to_datetime(df['datetime'])
    
    # Map column names like 'EURUSDV1M Curncy' -> pair='EURUSD', tenor='1M', atm_vol
    vol_cols = [c for c in df.columns if c.endswith('V1M Curncy') or 'V1M' in c]
    
    rows = []
    now = datetime.now()
    
    for col in vol_cols:
        pair_code = col.replace('V1M Curncy', '').replace(' Curncy', '').replace('V1M', '').strip()
        series = df[['datetime', col]].dropna()
        for _, r in series.iterrows():
            dt = r['datetime']
            v = float(r[col])
            rows.append({
                'pair': pair_code,
                'tenor': '1M',
                'surface_date': dt.date() if hasattr(dt, 'date') else dt,
                'atm_vol': v,
                'rr_25_vol': 0.0,
                'bf_25_vol': 0.0,
                'updated_at': now
            })
    
    out_df = pd.DataFrame(rows)
    if out_df.empty:
        print("No vol surface rows constructed.")
        return
    
    out_df = out_df.drop_duplicates(subset=['pair', 'tenor', 'surface_date'])
    out_df = out_df.sort_values(['pair', 'tenor', 'surface_date']).reset_index(drop=True)
    print(f"Generated {len(out_df):,} vol_surfaces records across {out_df['pair'].nunique()} pairs.")
    
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM vol_surfaces"))
        chunk_size = 2000
        for i in range(0, len(out_df), chunk_size):
            chunk = out_df.iloc[i:i + chunk_size]
            chunk.to_sql('vol_surfaces', conn, if_exists='append', index=False)
        print(f"Successfully populated {len(out_df):,} rows into pikachu_v2.vol_surfaces.")

if __name__ == '__main__':
    populate_vol_surfaces()

import os
import datetime as dt
import math
import duckdb

def run():
    conn = duckdb.connect()
    spx_path = "cache/tickers/SPX Index.parquet"
    sofr2_path = "cache/tickers/USOSFR2 Curncy.parquet"
    
    data = conn.execute(f"""
        SELECT 
            spx.datetime, 
            spx."SPX Index" as spot,
            s2."USOSFR2 Curncy" as rf
        FROM '{spx_path}' spx
        LEFT JOIN '{sofr2_path}' s2 ON CAST(spx.datetime AS DATE) = CAST(s2.datetime AS DATE)
        WHERE spx."SPX Index" IS NOT NULL
        ORDER BY spx.datetime
    """).fetchall()
    
    fut_expiry_date = dt.date(2026, 9, 18)
    div_yield = 0.015
    last_rf = 0.0398
    
    conn.execute("CREATE TABLE es1 (\"ES1 Index\" DOUBLE, datetime TIMESTAMP)")
    
    for row in data:
        dt_val = row[0]
        spot = row[1]
        rf_val = row[2]
        
        d = dt_val.date() if isinstance(dt_val, dt.datetime) else dt_val
        
        if rf_val is not None:
            rf_rate = rf_val / 100.0
            last_rf = rf_rate
        else:
            rf_rate = last_rf
            
        days_to_expiry = (fut_expiry_date - d).days
        years_to_expiry = days_to_expiry / 365.25
        
        # Calculate futures price (market observable futures rate proxy)
        fut_price = spot * math.exp((rf_rate - div_yield) * years_to_expiry)
        conn.execute("INSERT INTO es1 VALUES (?, ?)", (fut_price, dt_val))
        
    out_path = "cache/tickers/ES1 Index.parquet"
    if os.path.exists(out_path):
        os.remove(out_path)
        
    conn.execute(f"COPY es1 TO '{out_path}' (FORMAT PARQUET)")
    print(f"Successfully created {out_path} with {len(data)} rows.")
    conn.close()

if __name__ == "__main__":
    run()

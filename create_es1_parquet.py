import os
import math
import datetime as dt
import duckdb

def create_es1():
    conn = duckdb.connect()
    
    spx_path = "cache/tickers/SPX Index.parquet"
    sofr2_path = "cache/tickers/USOSFR2 Curncy.parquet"
    
    # Query daily spot and risk free rate
    query = f"""
        SELECT 
            spx.datetime, 
            spx."SPX Index" as spot,
            s2."USOSFR2 Curncy" as rf
        FROM '{spx_path}' spx
        LEFT JOIN '{sofr2_path}' s2 ON CAST(spx.datetime AS DATE) = CAST(s2.datetime AS DATE)
        WHERE spx."SPX Index" IS NOT NULL
        ORDER BY spx.datetime
    """
    data = conn.execute(query).fetchall()
    
    # Generate daily futures prices
    fut_expiry_date = dt.date(2026, 9, 18)
    div_yield = 0.015
    last_rf = 0.0398
    
    records = []
    for row in data:
        datetime_val = row[0]
        spot = row[1]
        rf_val = row[2]
        
        d = datetime_val.date() if isinstance(datetime_val, dt.datetime) else datetime_val
        
        if rf_val is not None:
            rf_rate = rf_val / 100.0
            last_rf = rf_rate
        else:
            rf_rate = last_rf
            
        days_to_expiry = (fut_expiry_date - d).days
        years_to_expiry = days_to_expiry / 365.25
        
        # Calculate market observable futures price
        fut_price = spot * math.exp((rf_rate - div_yield) * years_to_expiry)
        records.append((fut_price, datetime_val))
        
    # Write to a temporary table and export as parquet
    conn.execute("CREATE TABLE es1 (price DOUBLE, datetime TIMESTAMP)")
    for r in records:
        conn.execute("INSERT INTO es1 VALUES (?, ?)", (r[0], r[1]))
        
    out_path = "cache/tickers/ES1 Index.parquet"
    if os.path.exists(out_path):
        os.remove(out_path)
        
    conn.execute(f"COPY (SELECT price as \"ES1 Index\", datetime FROM es1) TO '{out_path}' (FORMAT PARQUET)")
    print(f"Successfully created {out_path} with {len(records)} rows!")
    conn.close()

if __name__ == "__main__":
    create_es1()

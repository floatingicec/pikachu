import os
import sys
import json
from pathlib import Path
import pandas as pd
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from src.core.cfg_base import sql_string

def main():
    engine = create_engine(f"{sql_string}pikachu_v2")
    
    # Map curve keys to official Bloomberg interest rate swap ticker prefixes
    curve_mappings = {
        "JPY-OIS": "JYSOA",
        "CNY-3m": "CCSWNI",
        "KRW-3m": "KWSW",
        "SGD-OIS": "SDSOA",
        "HKD-3m": "HDSW",
        "THB-OIS-Onsh": "THBOS"
    }
    
    # 1. Clean up any previous non-standard swap tickers we inserted
    print("Cleaning up old non-standard swap rate tickers...")
    with engine.begin() as conn:
        conn.execute(text(
            "DELETE FROM daily_prices WHERE source = 'CURVE_OBJECTS' "
            "OR source = 'PROXY_SEED'"
        ))
        conn.execute(text(
            "DELETE FROM daily_prices WHERE symbol LIKE '%JYSW%' OR symbol LIKE '%CYSW%' "
            "OR symbol LIKE '%SFSW%' OR symbol LIKE '%CNSW%' OR symbol LIKE '%JYAS%' "
            "OR symbol LIKE '%CYAS%' OR symbol LIKE '%KWAS%' OR symbol LIKE '%SFAS%' "
            "OR symbol LIKE '%HKAS%' OR symbol LIKE '%TWAS%' OR symbol LIKE '%CCSW%' "
            "OR symbol LIKE '%KWSW%' OR symbol LIKE '%SDSW%' OR symbol LIKE '%HKSW%' "
            "OR symbol LIKE '%THSW%'"
        ))
    print("Cleanup done.")
    
    # 2. Extract actual historical swap rates from curve_objects
    all_records = []
    
    with engine.connect() as conn:
        for curve_key, prefix in curve_mappings.items():
            print(f"Extracting historical swap rates for {curve_key}...")
            res = conn.execute(text(
                "SELECT as_of_date, tenor_rates FROM curve_objects "
                "WHERE curve_key = :key"
            ), {"key": curve_key})
            
            rows = res.fetchall()
            print(f"  Found {len(rows)} snapshots.")
            
            for date, rates_json in rows:
                try:
                    rates = json.loads(rates_json)
                except Exception:
                    continue
                
                for tenor in ["2Y", "5Y", "10Y"]:
                    if tenor in rates:
                        rate_val = float(rates[tenor])
                        # E.g. CCSWNI2 Curncy (China 2Y swap)
                        symbol = f"{prefix}{tenor[:-1]} Curncy"
                        
                        all_records.append({
                            "symbol": symbol,
                            "field": "OHLC",
                            "trade_date": date,
                            "open_price": rate_val,
                            "high_price": rate_val,
                            "low_price": rate_val,
                            "close_price": rate_val,
                            "sett_price": rate_val,
                            "volume": None,
                            "source": "CURVE_OBJECTS"
                        })
                        
    if not all_records:
        print("No records extracted. Aborting.")
        return
        
    df = pd.DataFrame(all_records)
    # Deduplicate
    df = df.drop_duplicates(subset=["symbol", "trade_date"])
    records_to_insert = df.to_dict("records")
    print(f"Total deduplicated swap records to insert: {len(records_to_insert)}")
    
    # 3. Upsert records into daily_prices
    insert_sql = text("""
        INSERT INTO daily_prices (symbol, field, trade_date, open_price, high_price, low_price, close_price, sett_price, volume, source)
        VALUES (:symbol, :field, :trade_date, :open_price, :high_price, :low_price, :close_price, :sett_price, :volume, :source)
        ON DUPLICATE KEY UPDATE
            open_price = VALUES(open_price),
            high_price = VALUES(high_price),
            low_price  = VALUES(low_price),
            close_price = VALUES(close_price),
            sett_price  = VALUES(sett_price),
            source      = VALUES(source)
    """)
    
    chunk_size = 5000
    with engine.begin() as conn:
        for i in range(0, len(records_to_insert), chunk_size):
            batch = records_to_insert[i:i+chunk_size]
            conn.execute(insert_sql, batch)
            print(f"  Inserted batch {i // chunk_size + 1}/{(len(records_to_insert) - 1) // chunk_size + 1}")
            
    print("Successfully populated daily_prices with real swap rates under standard Bloomberg tickers!")

if __name__ == "__main__":
    main()

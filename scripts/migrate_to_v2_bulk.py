import sys
import pandas as pd
from sqlalchemy import create_engine, text
import logging

sys.path.insert(0, 'U:/PythonN')
from src.core.cfg_base import sql_string

logging.basicConfig(level=logging.INFO, format='%(message)s')

def migrate_database(source_db, target_db, target_table):
    """
    Migrates data from a fragmented schema (1 table per ticker) 
    into a unified schema (1 master table).
    """
    print(f"\n{'='*60}")
    print(f"MIGRATION: {source_db} -> {target_db}.{target_table}")
    print(f"{'='*60}")
    
    # 1. Connect to databases
    src_engine = create_engine(f"{sql_string}{source_db}")
    tgt_engine = create_engine(f"{sql_string}{target_db}")
    
    # 2. Get list of all tables in the source database
    with src_engine.connect() as conn:
        tables = pd.read_sql("SHOW TABLES", conn).iloc[:, 0].tolist()
        
    # Remove metadata tables if they exist
    tables = [t for t in tables if not t.endswith('_1') and t not in ['daily_prices', 'minute_prices']]
    
    print(f"Found {len(tables)} ticker tables in {source_db} to migrate.\n")
    
    total_rows_migrated = 0
    
    for ticker in tables:
        try:
            # 3. Read data from fragmented table
            query = f"SELECT * FROM `{ticker}`"
            df = pd.read_sql(query, src_engine)
            
            if df.empty:
                print(f"  [SKIP] {ticker} (Empty table)")
                continue
                
            # 4. Standardize columns for V2 Schema
            # Rename 'datetime' to 'trade_date' or 'trade_time' based on target
            date_col = 'trade_date' if target_table == 'daily_prices' else 'trade_time'
            
            if 'datetime' in df.columns:
                df = df.rename(columns={'datetime': date_col})
            elif 'index' in df.columns:
                df = df.rename(columns={'index': date_col})
                
            # Add missing unified columns
            df['symbol'] = ticker
            if 'field' not in df.columns:
                df['field'] = 'PX_LAST'
                
            # Map standard Bloomberg column names to DB column names if necessary
            rename_map = {
                'open': 'open_price',
                'high': 'high_price',
                'low': 'low_price',
                'close': 'close_price',
                'PX_OPEN': 'open_price',
                'PX_HIGH': 'high_price',
                'PX_LOW': 'low_price',
                'PX_LAST': 'close_price',
                'PX_VOLUME': 'volume',
                'OPEN_INT': 'open_interest'
            }
            df = df.rename(columns=rename_map)
            
            # Ensure target columns exist
            target_cols = [date_col, 'symbol', 'field', 'open_price', 'high_price', 'low_price', 'close_price', 'volume']
            existing_cols = [c for c in target_cols if c in df.columns]
            
            df_insert = df[existing_cols].copy()
            
            # 5. Insert into V2 Database
            # We use to_sql with if_exists='append', and chunksize to prevent memory bloat
            df_insert.to_sql(target_table, tgt_engine, if_exists='append', index=False, chunksize=5000)
            
            rows = len(df_insert)
            total_rows_migrated += rows
            print(f"  [SUCCESS] {ticker} -> Migrated {rows} rows")
            
        except Exception as e:
            print(f"  [ERROR] Failed to migrate {ticker}: {e}")
            
    print(f"\n✅ COMPLETED: Migrated {total_rows_migrated} total rows from {source_db} to {target_db}.{target_table}")

if __name__ == "__main__":
    # Migrate Daily Data
    migrate_database(source_db='pikachu_v2', target_db="pikachu_v2", target_table="daily_prices")
    
    # Migrate Minute Data
    # migrate_database(source_db="minute_data", target_db="pikachu_v2", target_table="minute_prices")

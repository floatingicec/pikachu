import sys
from pathlib import Path
import json
import logging
import datetime as dt
import pandas as pd
from sqlalchemy import create_engine, text
import math

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import src.core.api_bloomberg as bw

logging.basicConfig(level=logging.INFO, format='%(message)s')

def chunked_list(lst, chunk_size):
    """Yield successive n-sized chunks from lst."""
    for i in range(0, len(lst), chunk_size):
        yield lst[i:i + chunk_size]

def fetch_and_update_v2():
    from src.data import dao
    comps = dao._get_components()
    engine = comps.query._canonical_store.engine
    
    # 1. Load the new universes
    try:
        from pathlib import Path
        uni_path = Path(__file__).resolve().parent.parent / "json" / "universes.json"
        with open(uni_path, "r") as f:
            universes = json.load(f)
    except Exception as e:
        print(f"Error loading universes.json: {e}")
        return

    # Extract all unique Bloomberg tickers from the universes
    # (Excluding Wind .WI or FRED tickers for this specific Bloomberg fetch)
    all_tickers = set()
    for uni_name, tickers in universes.items():
        for t in tickers:
            if not t.endswith(".WI") and not t.endswith(".FRED"):
                all_tickers.add(t)
                
    all_tickers = list(all_tickers)
    print(f"--- Starting Bloomberg Data Fetch for {len(all_tickers)} Tickers ---")
    
    # Fetch 5 years of history to ensure we have a solid baseline
    end_date = dt.datetime.now()
    start_date = end_date - dt.timedelta(days=365 * 5)
    
    # Bloomberg API can choke on too many tickers at once in a historical query,
    # so we chunk them into batches of 30.
    batch_size = 30
    total_records = []
    
    for i, ticker_batch in enumerate(chunked_list(all_tickers, batch_size)):
        print(f"Fetching batch {i+1}/{(len(all_tickers)//batch_size)+1} ({len(ticker_batch)} tickers)...")
        try:
            # We use the raw connection rather than cached because we want fresh DB insert
            df_hist = bw.bdh(ticker_batch, ["PX_LAST", "PX_VOLUME"], start_date, end_date)
            
            if df_hist is not None and not df_hist.empty:
                # Handle MultiIndex columns returned by pdblp
                if isinstance(df_hist.columns, pd.MultiIndex):
                    for ticker, field in df_hist.columns:
                        series = df_hist[(ticker, field)].dropna()
                        # Map Bloomberg fields to our DB schema
                        db_field = 'close_price' if field == 'PX_LAST' else 'volume'
                        
                        for date, val in series.items():
                            if not math.isnan(val):
                                total_records.append({
                                    'symbol': ticker,
                                    'field': db_field, # We map the actual value to this column below
                                    'trade_date': date.date(),
                                    'value': float(val)
                                })
                else:
                    # If it's single level (only one field was returned)
                    for ticker in df_hist.columns:
                        series = df_hist[ticker].dropna()
                        for date, val in series.items():
                            if not math.isnan(val):
                                total_records.append({
                                    'symbol': ticker,
                                    'field': 'close_price',
                                    'trade_date': date.date(),
                                    'value': float(val)
                                })
        except Exception as e:
            print(f"  [x] Error fetching batch {i+1}: {e}")

    if not total_records:
        print("No valid data retrieved from Bloomberg.")
        return

    # 2. Pivot the long-format records into wide-format for the database
    print(f"\nProcessing {len(total_records)} raw data points...")
    df_raw = pd.DataFrame(total_records)
    
    # Pivot so close_price and volume are separate columns for the same symbol/date
    df_pivot = df_raw.pivot_table(
        index=['symbol', 'trade_date'], 
        columns='field', 
        values='value'
    ).reset_index()
    
    # Ensure columns exist even if no data returned
    if 'close_price' not in df_pivot.columns: df_pivot['close_price'] = None
    if 'volume' not in df_pivot.columns: df_pivot['volume'] = None
    
    # Standardize schema
    df_pivot['field'] = 'OHLC'
    df_insert = df_pivot[['symbol', 'field', 'trade_date', 'close_price', 'volume']].copy()
    
    # Replace NaN with None for SQL insertion (MySQL/MariaDB driver cannot handle np.nan)
    df_insert = df_insert.replace({float('nan'): None})

    # 3. Database Insert into pikachu_v2
    print(f"--- Pushing {len(df_insert)} rows to pikachu_v2.daily_prices ---")
    try:
        with engine.begin() as conn:
            # We will use an INSERT IGNORE / ON DUPLICATE KEY UPDATE approach.
            # MariaDB supports "ON DUPLICATE KEY UPDATE"
            
            insert_stmt = text("""
                INSERT INTO daily_prices (symbol, field, trade_date, close_price, volume)
                VALUES (:symbol, :field, :trade_date, :close_price, :volume)
                ON DUPLICATE KEY UPDATE 
                close_price = VALUES(close_price),
                volume = VALUES(volume)
            """)
            
            # Convert dataframe to list of dicts for executemany
            data_to_insert = df_insert.to_dict('records')
            
            # Execute in chunks to avoid memory errors
            chunk_len = 5000
            for chunk in chunked_list(data_to_insert, chunk_len):
                conn.execute(insert_stmt, chunk)
                
        print(f"Success! Upserted {len(df_insert)} rows into 'daily_prices'")
    except Exception as e:
        print(f"Failed to insert into daily_prices: {e}")

if __name__ == "__main__":
    fetch_and_update_v2()

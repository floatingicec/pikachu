import sys
import json
import logging
import datetime as dt
import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text

sys.path.insert(0, 'U:/PythonN')
import src.core.api_bloomberg as bw
from WindPy import w

logging.basicConfig(level=logging.INFO, format='%(message)s')

def chunked_list(lst, chunk_size):
    for i in range(0, len(lst), chunk_size):
        yield lst[i:i + chunk_size]

def get_wind_data(tickers, start_date, end_date):
    """Fetch historical data from Wind Terminal for a list of tickers."""
    if not w.isconnected():
        w.start()
        
    start_str = start_date.strftime('%Y-%m-%d')
    end_str = end_date.strftime('%Y-%m-%d')
    
    records = []
    print(f"  -> Fetching {len(tickers)} tickers from Wind Terminal...")
    
    for ticker in tickers:
        # Fetch Close and Volume
        res = w.wsd(ticker, "close,volume", start_str, end_str, "")
        if res.ErrorCode != 0:
            print(f"    [x] Wind Error on {ticker}: {res.ErrorCode}")
            continue
            
        times = res.Times
        if not times:
            continue
            
        # Data is a list of lists: [[close_data], [vol_data]]
        close_data = res.Data[0] if len(res.Data) > 0 else []
        vol_data = res.Data[1] if len(res.Data) > 1 else []
        
        for i, t in enumerate(times):
            cp = close_data[i] if i < len(close_data) else np.nan
            vol = vol_data[i] if i < len(vol_data) else np.nan
            
            if pd.notna(cp):
                records.append({
                    'symbol': ticker,
                    'field': 'OHLC',
                    'trade_date': t if isinstance(t, dt.date) else t.date(),
                    'close_price': float(cp),
                    'volume': float(vol) if pd.notna(vol) else None
                })
                
    return records

def get_bloomberg_data(tickers, start_date, end_date):
    """Fetch historical data from Bloomberg for a list of tickers."""
    records = []
    print(f"  -> Fetching {len(tickers)} tickers from Bloomberg...")
    
    # Chunking for BBG to avoid timeout/limits
    for batch in chunked_list(tickers, 30):
        try:
            df_hist = bw.bdh(batch, ["PX_LAST", "PX_VOLUME"], start_date, end_date)
            if df_hist is not None and not df_hist.empty:
                if isinstance(df_hist.columns, pd.MultiIndex):
                    for ticker, field in df_hist.columns:
                        series = df_hist[(ticker, field)].dropna()
                        # Pivot later, keep flat for now
                        db_field = 'close_price' if field == 'PX_LAST' else 'volume'
                        for date, val in series.items():
                            if pd.notna(val):
                                records.append({
                                    'symbol': ticker,
                                    'field_type': db_field,
                                    'trade_date': date.date(),
                                    'value': float(val)
                                })
                else:
                    for ticker in df_hist.columns:
                        series = df_hist[ticker].dropna()
                        for date, val in series.items():
                            if pd.notna(val):
                                records.append({
                                    'symbol': ticker,
                                    'field_type': 'close_price',
                                    'trade_date': date.date(),
                                    'value': float(val)
                                })
        except Exception as e:
            print(f"    [x] BBG Error on batch: {e}")
            
    # Pivot BBG records to wide format
    if not records:
        return []
        
    df_raw = pd.DataFrame(records)
    df_pivot = df_raw.pivot_table(
        index=['symbol', 'trade_date'], 
        columns='field_type', 
        values='value'
    ).reset_index()
    
    df_pivot['field'] = 'OHLC'
    if 'close_price' not in df_pivot.columns: df_pivot['close_price'] = None
    if 'volume' not in df_pivot.columns: df_pivot['volume'] = None
    
    return df_pivot[['symbol', 'field', 'trade_date', 'close_price', 'volume']].to_dict('records')

def run_smart_router_update():
    engine = create_engine('mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2')
    
    # 1. Load Universes
    try:
        with open(r"U:\PythonN\json\universes.json", "r") as f:
            universes = json.load(f)
    except Exception as e:
        print(f"Error loading universes: {e}")
        return

    # Extract unique tickers
    all_tickers = set()
    for tickers in universes.values():
        all_tickers.update(tickers)
        
    # 2. Route Tickers
    wind_tickers = []
    bbg_tickers = []
    
    wind_suffixes = ('.WI', '.SH', '.SZ', '.HK', '.CFE', '.CZC', '.SHF', '.DCE', '.INE')
    
    for t in all_tickers:
        if t.endswith(wind_suffixes) or ('Index' not in t and 'Curncy' not in t and 'Equity' not in t and 'Comdty' not in t):
            # Fallback to Wind for Chinese mainland suffixes or un-typed tickers
            wind_tickers.append(t)
        else:
            bbg_tickers.append(t)
            
    print(f"--- Smart Router Diagnostics ---")
    print(f"Total Tickers: {len(all_tickers)}")
    print(f"Routing to Wind: {len(wind_tickers)} tickers")
    print(f"Routing to Bloomberg: {len(bbg_tickers)} tickers\n")
    
    # 3. Fetch Data (Last 5 Years)
    end_date = dt.datetime.now()
    start_date = end_date - dt.timedelta(days=365 * 5)
    
    all_records = []
    
    if wind_tickers:
        wind_records = get_wind_data(wind_tickers, start_date, end_date)
        all_records.extend(wind_records)
        
    if bbg_tickers:
        bbg_records = get_bloomberg_data(bbg_tickers, start_date, end_date)
        all_records.extend(bbg_records)
        
    if not all_records:
        print("No data fetched from any source.")
        return
        
    # 4. Upsert to pikachu_v2
    df_insert = pd.DataFrame(all_records)
    # Replace NaN with None for MariaDB
    df_insert = df_insert.replace({float('nan'): None, np.nan: None})
    
    print(f"\n--- Pushing {len(df_insert)} rows to pikachu_v2.daily_prices ---")
    try:
        with engine.begin() as conn:
            insert_stmt = text("""
                INSERT INTO daily_prices (symbol, field, trade_date, close_price, volume)
                VALUES (:symbol, :field, :trade_date, :close_price, :volume)
                ON DUPLICATE KEY UPDATE 
                close_price = VALUES(close_price),
                volume = VALUES(volume)
            """)
            
            data_to_insert = df_insert.to_dict('records')
            
            chunk_len = 5000
            for chunk in chunked_list(data_to_insert, chunk_len):
                conn.execute(insert_stmt, chunk)
                
        print(f"✅ Success! Upserted {len(df_insert)} multi-source rows into 'daily_prices'")
    except Exception as e:
        print(f"❌ Failed to insert into daily_prices: {e}")

if __name__ == "__main__":
    run_smart_router_update()

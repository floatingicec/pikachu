import json
import pandas as pd
import sys
import os
sys.path.append(os.getcwd())

from src.data.data_loader import DataLoader

def check_universes():
    print("--- Checking Universe Integrity ---")
    try:
        with open('json/worksheets.json', 'r') as f:
            ws = json.load(f)
        for name, tickers in ws.items():
            duplicates = set([x for x in tickers if tickers.count(x) > 1])
            if duplicates:
                print(f"[!] WARNING: Duplicate tickers in worksheet '{name}': {duplicates}")
            else:
                print(f"[OK] Worksheet '{name}' has {len(tickers)} unique tickers.")
    except Exception as e:
        print(f"Error reading worksheets.json: {e}")

    try:
        with open('json/instrument_master.json', 'r') as f:
            im = json.load(f)
        bbg_tickers = [v.get('bloomberg') for k,v in im.items() if v.get('bloomberg')]
        wind_tickers = [v.get('wind') for k,v in im.items() if v.get('wind')]
        
        bbg_dupes = set([x for x in bbg_tickers if bbg_tickers.count(x) > 1])
        wind_dupes = set([x for x in wind_tickers if wind_tickers.count(x) > 1])
        
        if bbg_dupes:
            print(f"[!] WARNING: Duplicate Bloomberg tickers in Instrument Master: {bbg_dupes}")
        if wind_dupes:
            print(f"[!] WARNING: Duplicate Wind tickers in Instrument Master: {wind_dupes}")
        if not bbg_dupes and not wind_dupes:
            print(f"[OK] Instrument master has fully unique mappings across {len(im)} instruments.")
    except Exception as e:
        print(f"Error reading instrument_master.json: {e}")

def test_data_connection():
    print("\n--- Testing Data Connection & Duplication ---")
    try:
        dl = DataLoader()
        print("[OK] DataLoader initialized (Database connection successful).")
        
        # Test fetch
        start = pd.Timestamp('2024-01-01')
        end = pd.Timestamp('2024-01-10')
        tickers = ['EURUSD Curncy', 'GBPUSD Curncy']
        
        print(f"Fetching {tickers} from {start.date()} to {end.date()}...")
        df = dl.get_history(tickers, start, end)
        
        if df.empty:
            print("[?] WARNING: Returned DataFrame is empty. APIs/DB might not have data for this range.")
        else:
            print(f"[OK] Fetched DataFrame shape: {df.shape}")
            
            # Check for duplication
            if df.index.duplicated().any():
                print(f"[!] WARNING: Duplicate dates found in index!")
            else:
                print("[OK] No duplicate dates in index.")
                
            dupe_cols = df.columns[df.columns.duplicated()]
            if len(dupe_cols) > 0:
                print(f"[!] WARNING: Duplicate columns found: {dupe_cols}")
            else:
                print("[OK] No duplicate columns.")
                
    except Exception as e:
        print(f"[!] ERROR during data fetch: {e}")

if __name__ == '__main__':
    check_universes()
    test_data_connection()
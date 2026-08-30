import sys
import os
import datetime as dt
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(PROJECT_ROOT)

from src.data.windpy_wrapper import fetch_edb

def test_indicators():
    end_date = dt.datetime.now()
    start_date = end_date - dt.timedelta(days=730)  # Last 2 years

    # Define indicators to test
    # Key: Description, Value: Wind EDB code
    indicators = {
        "30-City Daily Property Sales Area (S2707371)": "S2707371",
        "Real Estate Development Investment YTD (M0047918)": "M0047918",
        "National Public Budget Revenue YTD (S0183226)": "S0183226",
        "National Public Budget Expenditure YTD (S0183228)": "S0183228",
        "Northbound Flow (S0057525)": "S0057525",
        "Southbound Flow (S0057526)": "S0057526"
    }

    print(f"Testing Wind EDB Data Fetch (Range: {start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')})")
    print("=" * 100)

    for desc, code in indicators.items():
        print(f"Fetching {desc}...")
        try:
            df = fetch_edb(code, start_date, end_date)
            if df.empty:
                print(f"  [ERROR] Received empty DataFrame for code {code}")
            else:
                print(f"  [SUCCESS] Fetched {len(df)} rows.")
                print(f"     Summary Stats:")
                print(f"       Mean: {df['value'].mean():.2f} | Min: {df['value'].min():.2f} | Max: {df['value'].max():.2f}")
                print(f"     Latest 5 Rows:")
                for date_idx, row in df.tail(5).iterrows():
                    print(f"       {date_idx.strftime('%Y-%m-%d')}: {row['value']}")
        except Exception as e:
            print(f"  [ERROR] fetching {code}: {e}")
        print("-" * 100)

if __name__ == "__main__":
    test_indicators()

import os
import sys

# Ensure project root is in path
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

import pandas as pd

def test_sql_connection():
    print("\n--- Testing SQL Tables ---")
    try:
        from src.core.db_pool import get_pooled_engine
        from sqlalchemy import text
        
        # Test pikachuv2
        engine_daily = get_pooled_engine('pikachu_v2', 'maria')
        print("Connecting to database: pikachuv2 (checking daily_prices)")
        with engine_daily.connect() as conn:
            # Let's just select * to see what columns actually exist
            query = text("SELECT * FROM daily_prices LIMIT 1")
            df = pd.read_sql(query, conn)
            if not df.empty:
                print("  [SUCCESS] daily_prices columns:", df.columns.tolist())
            else:
                print("  [SUCCESS] Connected, but daily_prices table is empty.")
    except Exception as e:
        print(f"  [FAILED] DB Connection pikachuv2 (daily_prices) - {e}")
        
    try:
        from src.core.db_pool import get_pooled_engine
        from sqlalchemy import text
        # Test pikachuv2 signals table
        engine_signals = get_pooled_engine('pikachu_v2', 'maria')
        print("Connecting to database: pikachuv2 (checking signals)")
        with engine_signals.connect() as conn:
            query = text("SELECT * FROM signals LIMIT 1")
            df = pd.read_sql(query, conn)
            if not df.empty:
                print("  [SUCCESS] signals columns:", df.columns.tolist())
            else:
                print("  [SUCCESS] Connected, but signals table is empty.")
    except Exception as e:
        print(f"  [FAILED] DB Connection pikachuv2 (signals) - {e}")

def test_bloomberg_connection():
    print("\n--- Testing Bloomberg API ---")
    try:
        from src.core.api_bloomberg import bdp
        ticker = "USSW10 Curncy"
        print(f"Fetching data for {ticker}...")
        df = bdp(ticker, ["PX_LAST"])
        if not df.empty:
            print(f"  [SUCCESS] Bloomberg data for {ticker}:")
            print(df.to_string())
        else:
            print("  [FAILED] Bloomberg returned empty data or failed.")
    except Exception as e:
        print(f"  [FAILED] Bloomberg Connection - {e}")

if __name__ == "__main__":
    test_sql_connection()
    test_bloomberg_connection()

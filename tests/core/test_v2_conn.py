import os
import sys

project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

import pandas as pd

def test_pikachu_v2_connection():
    print("\n--- Testing pikachu_v2 Database ---")
    try:
        from src.core.db_pool import get_pooled_engine
        from sqlalchemy import text
        
        engine = get_pooled_engine('pikachu_v2', 'maria')
        print("Connecting to database: pikachu_v2")
        with engine.connect() as conn:
            query = text("SHOW TABLES")
            df = pd.read_sql(query, conn)
            if not df.empty:
                print("  [SUCCESS] Found tables in pikachu_v2:")
                print(df.head(10).to_string(index=False))
            else:
                print("  [SUCCESS] Connected, but pikachu_v2 database is empty.")
    except Exception as e:
        print(f"  [FAILED] DB Connection pikachu_v2 - {e}")

if __name__ == "__main__":
    test_pikachu_v2_connection()

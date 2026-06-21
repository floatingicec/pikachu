import os
import sys

# Ensure project root is in path
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

import pandas as pd

def check_databases():
    print("\n--- Checking Databases on Server ---")
    try:
        from src.core.db_pool import get_pooled_engine
        from sqlalchemy import text
        
        # Connect to mysql to list databases
        engine = get_pooled_engine('mysql', 'maria')
        with engine.connect() as conn:
            query = text("SHOW DATABASES")
            result = conn.execute(query)
            databases = [row[0] for row in result]
            print("Available Databases:")
            for db in databases:
                print(f" - {db}")
                
    except Exception as e:
        print(f"  [FAILED] Could not list databases - {e}")

if __name__ == "__main__":
    check_databases()

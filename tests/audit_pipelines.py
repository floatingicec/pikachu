import sys
import os
# Ensure project root is in path
sys.path.append(os.getcwd())

from src.data import dao
from src.dash_app.tabs.data_ingestion_tab import _TAB_DATASETS

def run_audit():
    print(f"{'Dataset':<20} | {'Table':<20} | {'Status':<15} | {'Freshness'}")
    print("-" * 75)
    
    for key, tab_name, route, db, table in _TAB_DATASETS:
        try:
            # We use the DAO load method which now includes our freshness check
            result = dao.datasets.load(f"{db}.{table}")
            status = str(result.status)
            freshness = "N/A"
            if hasattr(result, 'as_of') and result.as_of:
                freshness = str(result.as_of)
            print(f"{tab_name:<20} | {table:<20} | {status:<15} | {freshness}")
        except Exception as e:
            print(f"{tab_name:<20} | {table:<20} | {'ERROR':<15} | {str(e)[:30]}")

if __name__ == '__main__':
    run_audit()
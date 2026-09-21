import sys
import os
import sqlite3
sys.path.append(os.getcwd())

from src.data import dao
from src.data.access import RefreshRequest

db_path = r'C:\Users\carso\AppData\Local\OpenAI\Codex\.runtime\unified_data\dashboard.sqlite'

# Verify table existence just before triggering the refresh
conn = sqlite3.connect(db_path)
cursor = conn.cursor()
cursor.execute("SELECT name FROM sqlite_master WHERE name='daily_prices';")
exists = cursor.fetchone()
print(f"DEBUG: table 'daily_prices' exists: {exists is not None}")
conn.close()

dataset_id = "market.daily_prices"
print(f"Triggering ingestion for: {dataset_id}")

try:
    job = dao.admin.refresh(
        RefreshRequest(
            dataset_id=dataset_id,
            symbols=("SPX Index", "EURUSD Curncy"),
            force=True,
        )
    )
    print(f"Job triggered: {job.job_id}")
    print(f"Status: {job.status}")
except Exception as e:
    import traceback
    traceback.print_exc()
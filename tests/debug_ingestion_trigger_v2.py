import sys
import os
sys.path.append(os.getcwd())

from src.data import dao
from src.data.access import RefreshRequest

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
    print(f"Records updated: {job.records_updated}")
except Exception as e:
    import traceback
    traceback.print_exc()
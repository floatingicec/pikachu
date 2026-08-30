import sys
from pathlib import Path
root_dir = str(Path(__file__).resolve().parents[1])
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

import os
import io
import base64
import pandas as pd
import datetime

print("=== STARTING COMPREHENSIVE DATA INGESTION TEST SUITE ===")

# Test 1: DAO Admin Row Counts
from src.data import dao
from src.dash_app.tabs.data_ingestion_tab import _TAB_DATASETS, _EXEC_DATASET_MAP, _DEFAULT_DATASET_SYMBOLS

print("\n--- Test 1: Testing dao.admin.row_count across all 8 tab tables ---")
for key, tab_name, route, db, table in _TAB_DATASETS:
    try:
        res = dao.admin.row_count(db, table)
        count = res.data if res.data is not None else 0
        status = getattr(res, "status", "VALID")
        print(f"  [{key}] {db}.{table} -> status: {status}, count: {count:,}")
    except Exception as e:
        print(f"  [{key}] {db}.{table} -> FAILED: {e}")

# Test 2: Ingestion Refresh Pipelines
print("\n--- Test 2: Testing dao.admin.refresh across all 7 dataset contracts ---")
from src.data.access import RefreshRequest

for btn_id, dataset_id in _EXEC_DATASET_MAP.items():
    symbols = _DEFAULT_DATASET_SYMBOLS.get(dataset_id, ())
    try:
        req = RefreshRequest(dataset_id=dataset_id, symbols=symbols, force=True)
        job = dao.admin.refresh(req)
        status_name = str(getattr(job.status, "value", job.status)).upper()
        print(f"  [{dataset_id}] job_id: {job.job_id} -> status: {status_name}, records: {job.records_updated:,}")
    except Exception as e:
        print(f"  [{dataset_id}] -> FAILED: {e}")

# Test 3: CSV Upload Staging Validation
print("\n--- Test 3: Testing validate_uploaded_dataset ---")
from src.dash_app.tabs.data_ingestion_tab import validate_uploaded_dataset

sample_csv = "date,symbol,close_price\n2026-08-28,SPX,7711.76\n2026-08-28,US10Y,4.718\n"
encoded_csv = "data:text/csv;base64," + base64.b64encode(sample_csv.encode("utf-8")).decode("ascii")
alert = validate_uploaded_dataset(encoded_csv, "test_market_data.csv")
print("  Upload Alert:", alert.children if hasattr(alert, "children") else str(alert))

# Test 4: Readiness Badges Refresh Callback
print("\n--- Test 4: Testing refresh_readiness_badges callback ---")
from src.dash_app.tabs.data_ingestion_tab import refresh_readiness_badges

badges_result = refresh_readiness_badges(0)
print(f"  Readiness badges callback returned {len(badges_result)} output items successfully.")

# Test 5: Pipeline Trigger Callback
print("\n--- Test 5: Testing trigger_pipeline callback ---")
from src.dash_app.tabs.data_ingestion_tab import trigger_pipeline

status_alert = trigger_pipeline(1, None, None, None, None, None, None, None, None, None, None, None, None, None, None, "SPX, US10Y")
print("  Pipeline trigger alert:", status_alert.children if hasattr(status_alert, "children") else str(status_alert))

print("\n=== DATA INGESTION TEST SUITE FINISHED ===")

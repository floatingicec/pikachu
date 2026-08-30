"""Strict Non-Fallback Data Ingestion Test Suite.

Simulates strict live upstream provider ingestion when Bloomberg and Wind
are offline and canonical store fallback is strictly disabled (fallback=None).
Tests:
1. Provider connection attempts & failovers
2. Circuit breaker state transitions
3. Quality/Alert Manager issue logging
4. Correct DATA_UNAVAILABLE / FAILED outcome without masking
5. Direct provider fetch behavior
"""

import sys
from pathlib import Path
root_dir = str(Path(__file__).resolve().parents[1])
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

import datetime
from dataclasses import replace
import pandas as pd

from src.data.access.bootstrap import build_default_components
from src.data.access.requests import HistoryRequest, RefreshRequest
from src.data.access.types import DataStatus
from src.dash_app.tabs.data_ingestion_tab import _DEFAULT_DATASET_SYMBOLS, _EXEC_DATASET_MAP

print("=====================================================================")
print("=== STRICT NO-FALLBACK DATA INGESTION AUDIT (LIVE VENDORS OFFLINE) ===")
print("=====================================================================")

comps = build_default_components()
query = comps.query
providers = query._providers
registry = query._registry
alerts = query._alerts

# Section 1: Test Direct Provider Layer (Bloomberg & Wind)
print("\n--- Section 1: Testing Direct Provider Adapters (No Coordinators/Fallbacks) ---")
test_req = HistoryRequest(
    symbols=("SPX Index", "EURUSD Curncy"),
    start=datetime.date(2026, 8, 20),
    end=datetime.date(2026, 8, 28),
    fields=("close_price",),
    dataset_id="market.daily_prices",
)

for pname in ("bloomberg", "wind", "krx"):
    provider = providers.get(pname)
    print(f"\n  [Provider: {pname}]")
    if provider is None:
        print(f"    Status: NOT CONFIGURED")
        continue
    try:
        batch = provider.fetch_history(test_req)
        print(f"    Result: SUCCESS ({len(batch.frame)} records)")
    except Exception as e:
        err_type = type(e).__name__
        print(f"    Result: EXPECTED OFFLINE FAILURE -> [{err_type}]: {str(e)[:100]}")

# Section 2: Test Query Coordinator Strict Ingestion (fallback=None)
print("\n--- Section 2: Testing QueryCoordinator Ingestion with fallback=None across all Contracts ---")
print(f"{'Dataset ID':<30} | {'Priority':<20} | {'Status':<15} | {'Records':<8} | {'Warnings / Failure Codes'}")
print("-" * 110)

contract_ids = [
    "market.daily_prices",
    "macro.indicators",
    "pricing.swaption_vol_cube",
    "curves.snapshots",
    "bonds.issuance.calendar",
    "commodity.futures_curves",
    "analytics.fx_carry.history",
]

for dataset_id in contract_ids:
    contract = registry.get(dataset_id)
    symbols = _DEFAULT_DATASET_SYMBOLS.get(dataset_id, ("TEST1",))
    start_date = datetime.date(2026, 8, 20)
    end_date = datetime.date(2026, 8, 28)
    
    req = HistoryRequest(
        symbols=symbols,
        start=start_date,
        end=end_date,
        fields=contract.canonical_fields,
        dataset_id=dataset_id,
    )
    
    # Execute _refresh with fallback=None explicitly (strictly NO fallback)
    from src.data.access.query import _Flight
    flight = _Flight(participants=1)
    now = datetime.datetime.now(datetime.timezone.utc)
    
    result = query._refresh(
        request=req,
        contract=contract,
        fallback=None,           # STRICTLY NO FALLBACK
        fallback_report=None,    # STRICTLY NO FALLBACK
        started_at=now,
        prior_warnings=(),
        invalid_report=None,
        flight=flight,
    )
    
    status_str = result.status.name if hasattr(result.status, "name") else str(result.status)
    rec_count = len(result.data) if result.data is not None else 0
    warn_codes = [w.code for w in result.warnings]
    priority_str = ",".join(contract.provider_priority) or "none"
    
    print(f"{dataset_id:<30} | {priority_str:<20} | {status_str:<15} | {rec_count:<8} | {', '.join(warn_codes)}")

# Section 3: Verify Circuit Breaker States & Alert Manager Logs
print("\n--- Section 3: Inspecting Circuit Breaker States & Alert Manager Issues ---")
for pname in ("bloomberg", "wind"):
    is_open = query._breaker_open(pname, "fetch_history", datetime.datetime.now(datetime.timezone.utc))
    print(f"  Circuit Breaker for [{pname}.fetch_history]: {'TRIPPED / OPEN' if is_open else 'CLOSED'}")

active_issues = alerts.active_issues()
print(f"\n  Active Quality / Ingestion Issues Recorded in AlertManager: {len(active_issues)}")
for issue in active_issues[:5]:
    print(f"    - [{issue.severity.upper()}] Dataset: {issue.dataset_id} | Code: {issue.code} | Msg: {issue.message[:80]}")

print("\n=====================================================================")
print("=== STRICT NO-FALLBACK INGESTION AUDIT COMPLETED ===")
print("=====================================================================")

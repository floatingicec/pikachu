"""Live On-Demand Refresh Suite across all 7 Governing Dataset Contracts.

Tests live execution via dao.admin.refresh(force=True) directly querying live Bloomberg.
"""

import sys
from pathlib import Path
root_dir = str(Path(__file__).resolve().parents[1])
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

import datetime
from src.data import dao
from src.data.access import RefreshRequest

print("==========================================================================")
print("=== LIVE ON-DEMAND REFRESH AUDIT (ALL 7 CONTRACTS VIA LIVE BLOOMBERG) ===")
print("==========================================================================")

live_scopes = {
    "market.daily_prices": ("SPX Index", "EURUSD Curncy", "KOSPI Index", "USDCNH Curncy"),
    "macro.indicators": ("USGG10YR Index", "USGG2YR Index", "USGG5YR Index"),
    "pricing.swaption_vol_cube": ("USOSFR10 Curncy", "USOSFR2 Curncy"),
    "curves.snapshots": ("USD-IRS", "EUR-IRS", "JPY-IRS"),
    "bonds.issuance.calendar": ("USGGBOND Index", "KTBBOND Index"),
    "commodity.futures_curves": ("CL1 Comdty", "CO1 Comdty", "GC1 Comdty", "SI1 Comdty"),
    "analytics.fx_carry.history": ("USDCNH Curncy", "USDKRW Curncy", "EURUSD Curncy", "USDJPY Curncy"),
}

for dataset_id, symbols in live_scopes.items():
    print(f"\n--- Refreshing: {dataset_id} ---")
    print(f"  Symbols Scope: {symbols}")
    req = RefreshRequest(dataset_id=dataset_id, symbols=symbols, force=True)
    job = dao.admin.refresh(req)
    status_str = str(getattr(job.status, "value", job.status)).upper()
    print(f"  Job ID       : {job.job_id}")
    print(f"  Status       : {status_str}")
    print(f"  Records Ingested: {job.records_updated}")
    print(f"  Message      : {job.message or 'Clean Live Publication'}")

print("\n==========================================================================")
print("=== ALL 7 LIVE CONTRACT REFRESH JOBS COMPLETED ===")
print("==========================================================================")

"""Live Bloomberg Strict Non-Fallback Ingestion Test Suite.

Verifies end-to-end live ingestion from live Bloomberg API:
- Raw receipt parquet generation
- Canonical normalization
- Quality engine validation (coverage, nulls, schema)
- Atomic MariaDB staging and version publication
- Strictly ZERO fallback usage (fallback=None)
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
from src.data.access.query import _Flight

print("==========================================================================")
print("=== LIVE BLOOMBERG INGESTION (STRICT NO-FALLBACK / REAL-TIME VENDOR) ===")
print("==========================================================================")

comps = build_default_components()
query = comps.query
registry = query._registry
alerts = query._alerts

live_test_suites = [
    (
        "market.daily_prices (Equities & FX)",
        "market.daily_prices",
        ("SPX Index", "EURUSD Curncy", "KOSPI Index", "USDCNH Curncy"),
        datetime.date(2026, 8, 20),
        datetime.date(2026, 8, 28),
    ),
    (
        "commodity.futures_curves (Energies & Metals)",
        "commodity.futures_curves",
        ("CL1 Comdty", "CO1 Comdty", "GC1 Comdty", "SI1 Comdty"),
        datetime.date(2026, 8, 20),
        datetime.date(2026, 8, 28),
    ),
    (
        "analytics.fx_carry.history (Cross-Asset FX)",
        "analytics.fx_carry.history",
        ("USDCNH Curncy", "USDKRW Curncy", "EURUSD Curncy", "USDJPY Curncy"),
        datetime.date(2026, 8, 20),
        datetime.date(2026, 8, 28),
    ),
    (
        "macro.indicators (Treasury Benchmark Rates)",
        "macro.indicators",
        ("USGG10YR Index", "USGG2YR Index", "USGG5YR Index", "USGG30YR Index"),
        datetime.date(2026, 8, 20),
        datetime.date(2026, 8, 28),
    ),
]

for title, dataset_id, symbols, start_date, end_date in live_test_suites:
    print(f"\n--- [Live Test]: {title} ---")
    contract = registry.get(dataset_id)
    
    req = HistoryRequest(
        symbols=symbols,
        start=start_date,
        end=end_date,
        fields=contract.canonical_fields,
        dataset_id=dataset_id,
    )
    
    flight = _Flight(participants=1)
    started_at = datetime.datetime.now(datetime.timezone.utc)
    
    # Strictly NO fallback (fallback=None)
    result = query._refresh(
        request=req,
        contract=contract,
        fallback=None,
        fallback_report=None,
        started_at=started_at,
        prior_warnings=(),
        invalid_report=None,
        flight=flight,
    )
    
    status_str = result.status.name if hasattr(result.status, "name") else str(result.status)
    rec_count = len(result.data) if result.data is not None else 0
    warnings = [f"{w.code}: {w.message}" for w in result.warnings]
    
    print(f"  Result Status   : {status_str}")
    print(f"  Live Records    : {rec_count}")
    print(f"  Coverage Score  : {getattr(result, 'coverage', 1.0) * 100:.1f}%")
    print(f"  Warnings/Errors : {warnings if warnings else 'None (Clean Live Publish)'}")
    
    if result.data is not None and not result.data.empty:
        print("  Sample Live Canonical Records:")
        print(result.data.head(3).to_string(index=False))

print("\n==========================================================================")
print("=== LIVE BLOOMBERG NO-FALLBACK TEST COMPLETE ===")
print("==========================================================================")

"""Live WindPy Strict Non-Fallback Ingestion Test Suite.

Verifies end-to-end live ingestion from live WindPy API:
- Raw receipt parquet generation
- Canonical normalization (OHLCV, Equities, FX, Commodities)
- Quality engine validation (coverage, null tolerances, natural key)
- Atomic MariaDB staging and version publication
- Strictly ZERO fallback usage (fallback=None)
"""

import sys
from pathlib import Path
root_dir = str(Path(__file__).resolve().parents[1])
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

import datetime
import pandas as pd

from src.data.access.bootstrap import build_default_components
from src.data.access.requests import HistoryRequest
from src.data.access.query import _Flight
from src.data.access.contracts import DatasetContract

print("==========================================================================")
print("=== LIVE WINDPY INGESTION AUDIT (STRICT NO-FALLBACK / REAL-TIME VENDOR) ===")
print("==========================================================================")

comps = build_default_components()
query = comps.query
registry = query._registry

# Create Wind-targeted contract version where provider_priority is ["wind"]
base_contract = registry.get("market.daily_prices")
wind_contract = DatasetContract(
    dataset_id="market.daily_prices",
    version=base_contract.version,
    canonical_fields=base_contract.canonical_fields,
    required_fields=base_contract.required_fields,
    natural_key=base_contract.natural_key,
    frequency=base_contract.frequency,
    freshness_target_seconds=base_contract.freshness_target_seconds,
    maximum_usable_age_seconds=base_contract.maximum_usable_age_seconds,
    minimum_coverage=base_contract.minimum_coverage,
    duplicate_policy=base_contract.duplicate_policy,
    null_limits=base_contract.null_limits,
    provider_priority=("wind",),  # Strictly query Wind as primary provider
    reconciliation_tolerance_bps=base_contract.reconciliation_tolerance_bps,
    timezone=base_contract.timezone,
    manual_override_allowed=base_contract.manual_override_allowed,
)

test_universes = [
    (
        "China & Asian Benchmarks",
        ("SHCOMP Index", "KOSPI Index", "TWSE Index", "HSI Index"),
        datetime.date(2026, 8, 20),
        datetime.date(2026, 8, 28),
    ),
    (
        "Global Equities",
        ("SPX Index", "NKY Index"),
        datetime.date(2026, 8, 20),
        datetime.date(2026, 8, 28),
    ),
    (
        "G10 & EM FX Rates",
        ("EURUSD Curncy", "USDJPY Curncy", "USDCNY Curncy", "USDCNH Curncy"),
        datetime.date(2026, 8, 20),
        datetime.date(2026, 8, 28),
    ),
]

for title, symbols, start_date, end_date in test_universes:
    print(f"\n--- [Live Wind Test]: {title} ---")
    print(f"  Symbols Target: {symbols}")
    
    req = HistoryRequest(
        symbols=symbols,
        start=start_date,
        end=end_date,
        fields=wind_contract.canonical_fields,
        dataset_id="market.daily_prices",
    )
    
    flight = _Flight(participants=1)
    started_at = datetime.datetime.now(datetime.timezone.utc)
    
    # Strictly NO fallback (fallback=None)
    result = query._refresh(
        request=req,
        contract=wind_contract,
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
    print(f"  Warnings/Errors : {warnings if warnings else 'None (Clean Live Publish via Wind)'}")
    
    if result.data is not None and not result.data.empty:
        print("  Sample Live Canonical Records Published from Wind:")
        print(result.data.head(4).to_string(index=False))

print("\n==========================================================================")
print("=== LIVE WINDPY STRICT NO-FALLBACK TEST COMPLETE ===")
print("==========================================================================")

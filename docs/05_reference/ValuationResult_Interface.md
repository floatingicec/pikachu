# Technical Specification: Standardized Valuation Interface (`ValuationResult`)

## 1. Overview
To ensure systemic consistency and transparency of failure across all valuation modules (Rates, FX, Futures), this specification defines the `ValuationResult` interface. All valuation engines MUST adhere to this contract to replace silent fallbacks and unhandled exceptions with deterministic, traceable outcomes.

## 2. Core Principles
- **Transparency of Failure**: Engines must explicitly communicate success or specific failure modes (e.g., UNAVAILABLE, STALE).
- **Zero Synthetic Data**: Engines are prohibited from injecting static/default data if primary data is missing.
- **Circuit-Breaker Compliance**: Downstream systems will interpret `ValuationResult` to trigger UI/Risk alerts automatically.

## 3. Interface Definition (Python)

```python
from enum import Enum
from typing import Any, Optional, Generic, TypeVar
from dataclasses import dataclass
from loguru import logger

T = TypeVar("T")

class DataStatus(Enum):
    OK = "OK"
    UNAVAILABLE = "UNAVAILABLE"
    STALE = "STALE"
    ERROR = "ERROR"

@dataclass(frozen=True)
class ValuationResult(Generic[T]):
    value: Optional[T]
    status: DataStatus
    message: Optional[str] = None
    trace_id: Optional[str] = None

    def is_valid(self) -> bool:
        return self.status == DataStatus.OK
```

## 4. Implementation Requirements
- **Standardized Wrapping**: Every valuation function entry point must return a `ValuationResult`.
- **Exception Handling**: Engines must wrap logic in try-except blocks. Catching domain-specific exceptions must return `ValuationResult(value=None, status=DataStatus.ERROR, message=str(e), trace_id=...)`.
- **Freshness Validation**: Before calculation, engines must verify the ingestion timestamp via `UnifiedDAO`. If timestamp > 24h, return `ValuationResult(value=None, status=DataStatus.STALE)`.
- **Audit Logging**: All `UNAVAILABLE`, `STALE`, or `ERROR` states must be logged via `loguru` before the result is returned:
  ```python
  logger.warning(f"Valuation failure: {status.value} | Trace: {trace_id} | Details: {message}")
  ```

## 5. Migration Roadmap & QuantLib Engine Architecture
1. **QuantLib Native Rates Migration (Completed)**:
   - Migrated all rates and fixed income valuation engines (excluding `SingaporeRatesEngine` which is specialized) to native QuantLib C++ pricing kernels.
   - Core engines subclass `BaseQuantLibEngine` (`src/analytics/engines/base_ql_engine.py`) with strict `_validate_ready()` gates to enforce zero-mock data integrity.
   - `SwapPricingEngine` implements multi-curve Vanilla IRS discounting (`ql.VanillaSwap`, `ql.DiscountingSwapEngine`) with OIS discounting vs floating forecasting curve decoupling and 8-pillar key-rate bucket DV01.
   - `SwaptionPricingEngine` implements European swaptions via `ql.Swaption` and `ql.BachelierSwaptionEngine`.
   - `BondRVEngine` implements exact Z-spreads via `ql.CashFlows.zSpread` and `ql.ZeroCurve`.
2. **FX Engine**: Wrap Monte Carlo entry points to catch exceptions and map to `DataStatus.ERROR`/`UNAVAILABLE`.
3. **Futures**: Integrate `UnifiedDAO` freshness check; map to `DataStatus.STALE` if outdated.
4. **Validation**: All PRs must include a `pytest` suite demonstrating successful `ValuationResult` handling for each failure mode.

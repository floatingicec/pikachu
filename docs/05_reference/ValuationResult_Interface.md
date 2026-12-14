# Technical Specification: Standardized Valuation Interface (`ValuationResult`)

**Canonical Implementation:** `src/pricing/valuation_result.py` (`ValuationResult[T]`, `ValuationStatus`)

## 1. Overview
To ensure systemic consistency and transparency of failure across all valuation modules (Rates, FX, Futures, Equities), this specification defines the canonical `ValuationResult[T]` interface. All valuation engines MUST adhere to this contract to replace silent fallbacks and unhandled exceptions with deterministic, traceable, base-currency-reconciled outcomes.

## 2. Core Principles
- **Transparency of Failure**: Engines must explicitly communicate success or specific failure modes (`OK`, `DEGRADED`, `STALE`, `UNAVAILABLE`, `ERROR`).
- **Zero Synthetic Data**: Engines are prohibited from injecting static/default data if primary data is missing.
- **Circuit-Breaker Compliance**: Downstream systems interpret `ValuationResult.is_valid()` and `ValuationStatus` to trigger UI/Risk alerts automatically.
- **Base-Currency Reconciliation**: When `currency == base_currency`, `fx_rate_to_base` defaults to `1.0` and `present_value_base = present_value * fx_rate_to_base`.

## 3. Interface Definition (`src/pricing/valuation_result.py`)

```python
from __future__ import annotations

import datetime as dt
from enum import Enum
from typing import Dict, Generic, List, Optional, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ValuationStatus(str, Enum):
    OK = "OK"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"
    ERROR = "ERROR"


class ValuationResult(BaseModel, Generic[T]):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    status: ValuationStatus
    value: Optional[T] = None
    present_value: Optional[float] = None
    currency: str = "USD"
    base_currency: str = "USD"
    fx_rate_to_base: Optional[float] = None
    present_value_base: Optional[float] = None
    clean_value: Optional[float] = None
    accrued_value: Optional[float] = None
    greeks: Dict[str, float] = Field(default_factory=dict)
    pricing_model: str = ""
    valuation_date: Optional[dt.date] = None
    as_of_cutoff: Optional[dt.datetime] = None
    inputs_hash: str = ""
    execution_time_ms: float = 0.0
    trace_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    message: str = ""
    warnings: List[str] = Field(default_factory=list)

    def is_valid(self) -> bool:
        return self.status == ValuationStatus.OK and self.present_value is not None
```

## 4. Implementation Requirements & Helpers
- **Standardized Wrapping**: Every valuation function entry point must return a `ValuationResult[T]` (for QuantLib engines, via `BaseQuantLibEngine.price_result(...)` in `src/analytics/engines/base_ql_engine.py`).
- **Exception Handling**: Engines must wrap logic in try-except blocks. Missing inputs return `make_unavailable_result(...)` (`ValuationStatus.UNAVAILABLE`) and domain/computation exceptions return `make_error_result(...)` (`ValuationStatus.ERROR`).
- **Freshness Validation**: Before calculation, engines must validate ingestion timestamps via `validate_freshness(..., max_age_seconds=86_400.0)`. Missing timestamps yield `ValuationStatus.UNAVAILABLE`; timestamps older than 24h return `ValuationStatus.STALE` (or `make_stale_result(...)`).
- **Deterministic Input Hashing**: Use `compute_inputs_hash(inputs)` for a deterministic 16-character SHA-256 hex digest recorded on `inputs_hash`.
- **Audit Logging**: All non-`OK` statuses (`DEGRADED`, `STALE`, `UNAVAILABLE`, `ERROR`) must pass through `audit_valuation_result(result)`, which logs via `loguru`:
  ```python
  audit_logger.warning(
      "Valuation failure: {} | Trace: {} | Details: {}",
      result.status.value,
      result.trace_id,
      result.message or "; ".join(result.warnings),
  )
  ```

## 5. Migration Roadmap & QuantLib Engine Architecture
1. **QuantLib Native Rates Migration**:
   - Core engines subclass `BaseQuantLibEngine` (`src/analytics/engines/base_ql_engine.py`) with strict `_validate_ready()` gates to enforce zero-mock data integrity and expose `.price_result()` returning `ValuationResult[Dict[str, Any]]`.
   - `SwapPricingEngine` implements multi-curve Vanilla IRS discounting (`ql.VanillaSwap`, `ql.DiscountingSwapEngine`) with OIS discounting vs floating forecasting curve decoupling and 8-pillar key-rate bucket DV01.
   - `SwaptionPricingEngine` implements European swaptions via `ql.Swaption` and `ql.BachelierSwaptionEngine`.
   - `BondRVEngine` implements exact Z-spreads via `ql.CashFlows.zSpread` and `ql.ZeroCurve`.
2. **FX Engine**: Wrap Monte Carlo and analytical pricing entry points to map missing inputs/exceptions to `ValuationStatus.UNAVAILABLE` / `ValuationStatus.ERROR`.
3. **Futures**: Integrate `validate_freshness(...)` check; map outdated market data to `ValuationStatus.STALE`.
4. **Validation**: All PRs must include a `pytest` suite demonstrating successful `ValuationResult` handling for each failure mode.

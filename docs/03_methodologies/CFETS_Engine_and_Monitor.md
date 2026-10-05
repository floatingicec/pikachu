# CFETS Monitor & Engine Data Governance Specification

## Overview
The CFETS (China Foreign Exchange Trade System) RMB Index Monitor (`/cfets`) tracks the trade-weighted value of the Renminbi against the canonical 22-currency basket anchored to official reference rates and weights.

## Architecture & Data Flow

```
+-----------------------------------+
|       UnifiedDAO Market Data      |
|  (symbols: FX spot & USDCNH)      |
+-----------------+-----------------+
                  | policy=AccessPolicy.ANALYSIS
                  v
+-----------------+-----------------+
|      CFETSEngine Data Layer       |
|  - Validates market coverage      |
|  - Financial bounds check         |
|  - Persistent parquet cache       |
|    (.dash_cache/cfets_raw.parquet)|
+-----------------+-----------------+
                  |
                  v
+-----------------+-----------------+
|   Index & Contribution Analytics  |
|  - Geometric trade weighting      |
|  - 1M return attribution (bps)   |
|  - Anchor: 2024 Reference Rates   |
+-----------------+-----------------+
                  |
                  v
+-----------------+-----------------+
|     Dash UI (/cfets tab)          |
|  - Metric cards (Index, MoM)      |
|  - Interactive timeseries chart   |
|  - Weights distribution pie chart |
|  - Constituent contribution table |
+-----------------------------------+
```

## Key Components

### 1. Engine (`src/analytics/engines/cfets_engine.py`)
- **DAO Access Policy**: Always queries `unified_dao.market.history` with `policy=AccessPolicy.ANALYSIS`. This allows the engine to load historical spot time-series even when minor exotic currencies in the basket have low data density or minor coverage gaps (`DEGRADED` status), preventing unnecessary runtime aborts while ensuring core basket pricing integrity.
- **Cache Persistence & Financial Sanity Validation**:
  - Raw market data is cached at `.dash_cache/cfets_raw.parquet` with a 24-hour TTL.
  - Prior to accepting cached parquet data, financial sanity bounds are strictly evaluated:
    - `3.0 <= USDCNH <= 20.0`
    - `0.2 <= EURUSD <= 5.0`
  - Synthetic unit-100 baseline or corrupt mock data is automatically detected, rejected, and flushed in favor of fresh DAO retrieval.
- **Basket Components**:
  - Standard basket weights defined in `src/pricing/bfix_engine.py:BASKET_WEIGHTS`.
  - Missing weights (such as minor illiquid currencies like AED, DKK, RUB) are gracefully handled and remaining weights normalized to 100% effective weight.
  - Spot prices are inverted/converted to CNY per foreign currency unit (`rates_cny`).
- **Index Formulation**:
  - Implied index is calculated via geometric trade-weighted log-ratios relative to `BASE_RATES_2024` and `BASE_INDEX_2024` (99.54).

### 2. Dash Tab (`src/dash_app/tabs/cfets_tab.py`)
- **Initial Load**:
  - Evaluates via `compute_cfets_content()` without requiring manual user triggering.
  - Automatically loads live historical rates and renders:
    1. Current Index level metric card and 1-day/1-month changes.
    2. Historical index timeseries chart.
    3. Official basket weights pie chart.
    4. Constituent currency returns and index contribution table (bps).

## Maintenance & Troubleshooting
- **Flushing Cache**: If bad data is suspected in the cache, simply delete `.dash_cache/cfets_raw.parquet`. The engine will automatically re-fetch fresh historical quotes from the unified DAO on next execution.
- **Tests**:
  - Run `pytest tests/test_cfets_engine.py` to verify DAO ingestion and failure modes.
  - Run `pytest tests/pricing/test_bfix_engine_dao.py` to verify BFIX and CFETS snapshot parity.

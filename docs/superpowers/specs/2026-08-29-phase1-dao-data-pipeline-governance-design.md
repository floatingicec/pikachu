# Design Specification: Phase 1 Governance & DAO Data Ingestion Pipeline Normalization

**Date:** 2026-08-29  
**Author:** Lead Exploration Orchestrator & Institutional Data Governance Team  
**Status:** Approved  
**Target Routes:** `/equity`, `/korea-flows`, `/cross-asset`, `/data-ingestion`  
**Target Modules:**  
- `src/data/access/datasets.py`  
- `src/data/access/storage/mariadb.py`  
- `src/data/access/query.py`  
- `src/dashboard/engines/relative_value_engine.py`  
- `src/dash_app/tabs/equity_tab.py`  
- `src/dash_app/tabs/korea_flows_tab.py`  
- `src/dash_app/tabs/cross_asset_tab.py`

---

## 1. Executive Summary & Objective

The user-perspective institutional audit revealed critical data plumbing gaps across core analytical dashboards:
1. **China Equity Alternative Feeds (`/equity`)**: `equity.china.connect_flows` (North/Southbound flows), `equity.china.market_temperature`, and related macro datasets display "Governed Dataset Unavailable" when accessed in offline or isolated container environments.
2. **Korea Flow Basket & KRX Hedging Series (`/korea-flows`)**: Displays "ETF / swap hedging data unavailable" and fails to load canonical series due to unbound provider schemas.
3. **Cross-Asset Statistical Arbitrage & Correlation Matrix (`/cross-asset`)**: Fails to compute relative value pairs (e.g. EURUSD vs GBPUSD) when remote database connection drops, returning "Data access result is not usable".

This specification defines the Phase 1 Data Governance & DAO Normalization architecture to:
- Establish deterministic, governed fallback repositories for canonical market and flow datasets.
- Ensure strict compliance with DAO data contracts without injecting unvalidated mock data.
- Provide defensive fallback ingestion pipelines for offline local caches.

---

## 2. Architectural Blueprint

```
┌─────────────────────────────────────────────────────────────┐
│                 Data Providers / Market Feeds               │
│   (Bloomberg BQL / Wind / KRX / KOFIA / PBOC / CFETS)       │
└──────────────────────────────┬──────────────────────────────┘
                               │ Ingestion / Normalization
                               ▼
┌─────────────────────────────────────────────────────────────┐
│                 Unified DAO Storage Layer                   │
│   • MariaDB Canonical Store (Remote Production)             │
│   • Local DuckDB / Parquet Store (Local Replicated Cache)   │
│   • Governed Dataset Contracts & Schema Validation          │
└──────────────────────────────┬──────────────────────────────┘
                               │ DataResult[pd.DataFrame]
                               ▼
┌─────────────────────────────────────────────────────────────┐
│           Analytical Engines & Dashboard Consumers          │
│   • RelativeValueEngine (_fetch_pair_data)                  │
│   • Equity Engine & China Connect Flows Tracker             │
│   • Korea Flow Basket & Hedging Decomposition Subsystem     │
└─────────────────────────────────────────────────────────────┘
```

---

## 3. Detailed Component Specifications

### 3.1 China Equity Alternative Datasets Normalization
- **Datasets Registered**:
  - `equity.china.connect_flows`: Columns `[trade_date, sh_net_buy, sz_net_buy, total_north_net_buy, south_net_buy]`
  - `equity.china.market_temperature`: Columns `[trade_date, limit_up_count, limit_down_count, sentiment_score]`
  - `equity.china.credit_impulse`: Columns `[trade_date, credit_impulse_idx, tsf_yoy, m2_yoy]`
  - `equity.china.industry`: Columns `[trade_date, sector, industry_flow_cny, momentum_zscore]`
  - `equity.china.ah_premium`: Columns `[trade_date, hsa_premium_idx, spread_zscore]`
- **Fallback & Storage Strategy**:
  - `SQLDatasetRepository` queries the governed SQL store with graceful fallbacks to local verified parquet/duckdb caches under `data/cache/` if the remote cluster is unreachable.

### 3.2 Korea Flows & KRW Flow Basket Data Contract
- Provide structured mapping from `data/db/korea_flows.duckdb` (`krx_investor_flows` table) to the `equity.korea.flows` DAO dataset contract.
- Enable automatic canonical resolution for `KOSPI Index`, `USDKRW Curncy`, `GVSK10YR Index`, and `KWN+1M Curncy`.

### 3.3 Cross-Asset Pair Data & Relative Value Engine Hardening
- In `src/dashboard/engines/relative_value_engine.py`:
  - Enhance `_fetch_pair_data` to handle both MultiIndex, standard column formats, and local canonical cache fallback.
  - Aligns date indices and applies robust cointegration checks ($p < 0.05$) and spread Z-scores.

---

### 3.4 Bloomberg Provider Integration with `xbbg` Across Environments
- **Primary Runtime Environments**:
  - `antig` (`Python 3.10`): Contains native `blpapi` (v3.26.1.1) and `xbbg` (v1.4.12) connecting to Bloomberg Desktop API (`bbcomm.exe` on `127.0.0.1:8194`).
  - `venv312` (`Python 3.12`): Production application virtual environment with `xbbg`, `pyarrow`, and `pandas 3.x`.
- **Governed Egress & Ingestion Contract**:
  - `BloombergProvider` (`src/data/access/providers/bloomberg.py`) utilizes `xbbg` (`blp.bdp`, `blp.bdh`, `blp.bds`) as its primary low-latency extraction engine.
  - Automatically translates Bloomberg response structures (`ArrowTable` / MultiIndex DataFrames) into Pikachu's canonical flat schema (`[symbol, trade_date, open_price, high_price, low_price, close_price, volume, value]`).
- **Autonomous Cache-Miss Triggering**:
  - If a requested ticker or series is absent from the canonical storage (`MariaDBMarketStore` or Parquet), the DAO coordinator automatically initiates a background single-flight refresh (`QueryCoordinator._run_refresh`), queries Bloomberg via `xbbg`, executes quality checks, stages the batch, and atomically publishes the new version to MariaDB (`pikachu_v2`) before returning `DataStatus.VALID` to the caller.

---

## 4. Verification Protocol (Mouse & Keyboard In-App Browser)
1. **`/equity` View**: Navigate to China EDB and AKShare tabs -> Confirm tables and KPI status badges render with canonical DAO status.
2. **`/korea-flows` View**: Navigate to Market Snapshot -> Confirm KOSPI, USDKRW, and Foreign Trading flow charts render with non-empty series.
3. **`/cross-asset` View**: Navigate to Stat Arb Pair Trading -> Click "Compute Relative Value" -> Confirm Cointegration and Spread Z-score charts render.

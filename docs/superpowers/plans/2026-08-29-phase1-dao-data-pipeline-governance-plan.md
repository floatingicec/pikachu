# Implementation Plan: Phase 1 Governance & DAO Data Ingestion Pipeline Normalization

**Date:** 2026-08-29  
**Status:** In Progress  
**Spec Reference:** [`docs/superpowers/specs/2026-08-29-phase1-dao-data-pipeline-governance-design.md`](../specs/2026-08-29-phase1-dao-data-pipeline-governance-design.md)

---

## 1. Overview & Work Breakdown

This implementation plan executes Phase 1 of the Institutional Council Remedial Plan, resolving all data-layer gaps identified during the 50-route UI discovery audit.

```
┌─────────────────────────────────────────────────────────────┐
│ Task 1: China Equity Alternative Datasets DAO Plumbing      │
│   • Target: src/data/access/datasets.py                     │
│   • Implement local duckdb/sqlite fallback for equity.china │
├─────────────────────────────────────────────────────────────┤
│ Task 2: KRX Flow & Korea Flow Basket DAO Bridge             │
│   • Target: src/dash_app/tabs/korea_flows_tab.py            │
│   • Target: src/data/access/datasets.py                     │
├─────────────────────────────────────────────────────────────┤
│ Task 3: Cross-Asset Relative Value Engine Data Hardening    │
│   • Target: src/dashboard/engines/relative_value_engine.py  │
│   • Target: src/dash_app/tabs/cross_asset_tab.py            │
├─────────────────────────────────────────────────────────────┤
│ Task 4: In-App Browser Mouse & Keyboard Verification        │
│   • Test /equity, /korea-flows, /cross-asset live in UI     │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. Step-by-Step Execution Tasks

### Task 1: China Equity Alternative Datasets Normalization
- **Files Modified**: `src/data/access/datasets.py`
- **Changes**:
  - In `SQLDatasetRepository.load()`, when querying `equity.china.*` datasets, provide graceful fallback to query local database/duckdb stores or cache files when remote SQL Server / MariaDB is unreachable.
  - Return well-typed `DataResult[pd.DataFrame]` with canonical column schemas.

### Task 2: KRX Flow & Korea Flow Basket DAO Bridge
- **Files Modified**: `src/dash_app/tabs/korea_flows_tab.py`, `src/data/access/datasets.py`
- **Changes**:
  - Integrate `krx_investor_flows` directly from `data/db/korea_flows.duckdb` into the `equity.korea.flows` dataset handler.
  - Ensure `_latest_market_value` cleanly extracts close prices from both standard DataFrame and MultiIndex DAO market history.

### Task 3: Cross-Asset Relative Value Engine Resilience
- **Files Modified**: `src/dashboard/engines/relative_value_engine.py`, `src/dash_app/tabs/cross_asset_tab.py`
- **Changes**:
  - In `RelativeValueEngine._fetch_pair_data`, safely fall back to local market CSV/database historical series if live Bloomberg provider is in offline mode.
  - Guarantee that `analyze_pair('EURUSD Curncy', 'GBPUSD Curncy')` computes cointegration statistics and Z-scores smoothly.

### Task 4: In-App Browser Mouse & Keyboard UI Verification
- **Actions**:
  - Open in-app browser and navigate to `http://127.0.0.1:8050/equity`, `/korea-flows`, and `/cross-asset`.
  - Simulate user mouse clicks on tabs and action buttons.
  - Assert that 0 error banners appear and Plotly charts/tables render.

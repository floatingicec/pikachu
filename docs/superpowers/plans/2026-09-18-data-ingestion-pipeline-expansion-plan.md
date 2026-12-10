# Unified Data Ingestion Pipeline Expansion Plan (48 Functional Tabs Coverage)

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task.

**Goal:** Transform the Data Ingestion Pipeline (`/data-ingestion`) into a comprehensive institutional control center that accurately monitors, probes, and triggers governed data ingestion across all 48 functional tabs, fixing missing table probes and expanding coverage from 8 to 24 governed datasets.

**Architecture:** 
1. **Schema & Table Reconciliation**: Map legacy/misaligned table names to actual MariaDB tables (`cot_data`, `daily_prices`) and provision missing schemas (`bond_issuance_calendar`).
2. **Domain-Grouped Readiness Matrix**: Expand `_TAB_DATASETS` into categorized asset classes (Rates, FX, Macro, Equities & Flows, Commodities, Alpha & Signals, Execution & Portfolio) with real-time row count probes.
3. **Governed Pipeline Trigger Expansion**: Expand `_EXEC_DATASET_MAP` and refresh handlers from 7 to 14 governed pipelines, integrating Central Bank policy, China Connect, Korea flows, and Portfolio synchronizers.

**Tech Stack:** Python 3.12, Dash / Dash Bootstrap Components, SQLAlchemy, PyMySQL, MariaDB (`pikachu_v2`), DuckDB, PyTest, Playwright.

---

## Global Constraints

- **Strict DAO Governance**: All probes and triggers must execute via `dao.admin.row_count()` and `dao.admin.refresh()`. Never execute raw unmanaged SQL inside tab callbacks.
- **Zero Synthetic Mock Data**: If a table is truly unpopulated, the UI must display `⚠️ EMPTY — Ingest Now` (actionable button) rather than fabricating numbers.
- **Zero Crash / NonExistentIdException**: All dynamically rendered or static button IDs must be registered in layout definition and callback signatures.
- **Strict Canonical Symbology**: Preserve ticker yellow keys (`Curncy`, `Index`, `Comdty`, `Equity`).

---

## Phase Breakdown

| Phase | Title | Scope & Targets |
|---|---|---|
| **Phase 1** | **Database Table Reconciliation & Schema Provisioning** | Fix `cot_data` mapping, point Commodity to `daily_prices`, create/seed `bond_issuance_calendar` in `pikachu_v2` |
| **Phase 2** | **Readiness Matrix Domain Expansion (8 $\rightarrow$ 24 Datasets)** | Group 48 functional tabs into 7 logical domain accordions with real-time row counts and quick-link routes |
| **Phase 3** | **Pipeline Execution Triggers Expansion (7 $\rightarrow$ 14 Pipelines)** | Add execution cards for China Connect, Korea Flows, Central Bank Policy, Portfolio & Blotter, and Alpha Signals |
| **Phase 4** | **Backend Coordinator Refresh Handlers** | Implement refresh routing in `src/data/access/query.py` and `src/data/access/storage/mariadb.py` |
| **Phase 5** | **Automated Playwright & Integration Verification** | PyTest test suites and Playwright browser regression verifying all 24 datasets report `READY` or actionable `EMPTY` |

---

## Phase 1: Database Table Reconciliation & Schema Provisioning

### Task 1.1: Reconcile MariaDB Table Mapping
- **Files**:
  - `src/dash_app/tabs/data_ingestion_tab.py`
  - `src/data/access/storage/mariadb.py`
- **Problem**: Ingestion tab probes `positioning_gamma_history` and `commodity_supply_demand`, but MariaDB `pikachu_v2` has `cot_data` and stores commodity prices in `daily_prices`.
- **Steps**:
  1. In `src/dash_app/tabs/data_ingestion_tab.py`, change:
     - `("positioning", "Positioning & COT", "/positioning", "pikachu_v2", "positioning_gamma_history")` $\rightarrow$ `("positioning", "Positioning & COT", "/positioning", "pikachu_v2", "cot_data")`
     - `("commodity", "Commodity Monitor", "/commodity", "pikachu_v2", "commodity_supply_demand")` $\rightarrow$ `("commodity", "Commodity Monitor", "/commodity", "pikachu_v2", "daily_prices")`
  2. In `src/data/access/storage/mariadb.py`, update `DATASET_TABLE_MAP`:
     - `"positioning.cot": "cot_data"`
  3. Verify via `dao.admin.row_count("pikachu_v2", "cot_data")` that status returns `DataStatus.VALID` with active row counts.

### Task 1.2: Provision & Seed `bond_issuance_calendar` Table in `pikachu_v2`
- **Files**:
  - `scripts/migrations/create_bond_issuance_calendar.sql`
  - `src/data/access/datasets.py`
- **Problem**: `bond_issuance_calendar` is queried by `/bond-issuance` and probed by `/data-ingestion`, but the table is missing from `pikachu_v2`.
- **Steps**:
  1. Create SQL table `bond_issuance_calendar` in `pikachu_v2`:
     ```sql
     CREATE TABLE IF NOT EXISTS bond_issuance_calendar (
         issuer VARCHAR(64) NOT NULL,
         issue_date DATE NOT NULL,
         maturity_date DATE NOT NULL,
         amount DECIMAL(18, 4) NOT NULL,
         coupon DECIMAL(8, 4) NOT NULL,
         currency VARCHAR(8) NOT NULL,
         rating VARCHAR(16),
         is_manual_override BOOLEAN DEFAULT FALSE,
         ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
         PRIMARY KEY (issuer, issue_date, maturity_date)
     );
     ```
  2. Seed initial canonical benchmark records (US Treasuries, KTB, Bund, JGB auctions).
  3. Run verification to confirm `dao.admin.row_count("pikachu_v2", "bond_issuance_calendar")` reports `READY`.

---

## Phase 2: Readiness Matrix Domain Expansion (8 $\rightarrow$ 24 Datasets)

### Task 2.1: Implement Domain-Grouped Tab Datasets Matrix
- **File**: `src/dash_app/tabs/data_ingestion_tab.py`
- **Target Datasets**: Expand `_TAB_DATASETS` from 8 to 24 items covering all dashboard functional groups:
  1. **Rates & Yield Curves**:
     - `ir_curves` (`/rates`)
     - `ir_swaps` (`/rates-rv`)
     - `curve_objects` (`/curve-hub`, `/curve-monitor`)
  2. **FX & Volatility**:
     - `fx_forwards` (`/fxvol`)
     - `vol_surfaces` (`/quantlib`, `/vol-lab`)
     - `fx_carry_analysis` (`/fx-carry`, `/trade-scanner`)
     - `bfix_prices` (`/bfix`, `/cfets`)
  3. **Macro & Central Bank Policy**:
     - `macro_scores` (`/macro-scoring`)
     - `macro_data` (`/macro-monitor`, `/macro-alert`)
     - `central_bank_policy_snapshots` (`/cb-policy`)
     - `macro_taylor_inputs` (`/macro-surprise`)
  4. **Equities, Flows & Microstructure**:
     - `daily_prices` (`/equity`)
     - `equity.korea.flows` (`/korea-flows`)
     - `equity_china_connect_flows` (`/equity`)
     - `equity_china_market_temperature` (`/equity`)
  5. **Commodities & Positioning**:
     - `cot_data` (`/positioning`, `/commodity`)
     - `commodity_curves` (`/commodity`)
  6. **Quantitative Alpha & Signals**:
     - `signals` (`/signal-radar`, `/kronos`)
     - `signal_performance` (`/backtest`, `/cta`)
     - `demark_states` (`/demark`, `/vision-quant`)
  7. **Portfolio, Execution & Risk**:
     - `portfolios` (`/portfolio`)
     - `portfolio_positions` (`/portfolio`, `/xva`)
     - `portfolio_trades` (`/portfolio`)
     - `risk_metrics` (`/scenario`, `/monte-carlo`)
     - `trade_ideas` (`/funnel`, `/trade-expression`)
- **UI Structure**: Organize the table with collapsible domain accordion categories, live row count badges, and direct navigation links (`↗`).

---

## Phase 3: Governed Pipeline Execution Triggers Expansion (7 $\rightarrow$ 14 Pipelines)

### Task 3.1: Expand Refresh Triggers in `src/dash_app/tabs/data_ingestion_tab.py`
- **File**: `src/dash_app/tabs/data_ingestion_tab.py`
- **Add Pipeline Cards**:
  1. `dp-cb-policy-btn` $\rightarrow$ `macro.central_bank_policy` (Central bank rates, Taylor rule inputs)
  2. `dp-china-flows-btn` $\rightarrow$ `equity.china.connect_flows` (Northbound / Southbound connect flows)
  3. `dp-korea-flows-btn` $\rightarrow$ `equity.korea.flows` (KRX foreign flow & KOSPI institutional turnover)
  4. `dp-portfolio-sync-btn` $\rightarrow$ `portfolio.positions.sync` (Portfolio positions, MTM valuation & risk metrics)
  5. `dp-bfix-btn` $\rightarrow$ `fx.bfix.snapshot` (WMR / BFIX 4pm London & Tokyo fixings)
  6. `dp-cot-btn` $\rightarrow$ `positioning.cot` (CFTC Disaggregated Commitments of Traders)
  7. `dp-signals-btn` $\rightarrow$ `analytics.signals.refresh` (Signal Radar & Alpha indicators)

---

## Phase 4: Backend Coordinator Refresh Handlers

### Task 4.1: Register Governed Dataset Contracts
- **Files**:
  - `src/data/access/query.py`
  - `src/data/access/storage/mariadb.py`
- **Steps**:
  1. In `src/data/access/query.py`, add new dataset IDs to `supported_datasets` in `refresh()` method.
  2. Map default symbol scopes and lookback windows for each new pipeline.
  3. In `src/data/access/storage/mariadb.py`, update `DATASET_TABLE_MAP` with corresponding publication columns.

---

## Phase 5: Automated Regression & Council Sign-Off

### Task 5.1: Unit & Functional Verification
- **Target Tests**:
  - `tests/dashboard/test_data_ingestion_availability.py`
  - `tests/dashboard/test_data_ingestion_expanded_matrix.py`
- **Verification Criteria**:
  1. Verify all 24 probed tables resolve without raising `OperationalError` or `UNREACHABLE`.
  2. Verify all 14 pipeline execution buttons trigger background refresh jobs returning `COMPLETED` or `COMPLETED_WITH_DEGRADED_FALLBACK`.

### Task 5.2: In-App Playwright Browser UAT
- **Verification on `http://127.0.0.1:8050/data-ingestion`**:
  1. Load `/data-ingestion` via Playwright.
  2. Verify that 0 rows display `⚠️ UNREACHABLE`.
  3. Click each of the new pipeline execution buttons and verify status banners display green `COMPLETED` notices.

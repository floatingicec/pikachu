# Korea Market Flows BoP Framework Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transform `/korea-flows` into an institutional Balance of Payments (BoP) and FX Flow Monitor with 6 organized collapsible accordions, integrating monthly Current Account exporter supply, NPS institutional overseas accumulation, household/retail outbound demand, foreign KOSPI holdings and dynamic forward hedge scenario matrices with live daily market flows.

**Architecture:** 
1. Build a dedicated BoP data model and caching module (`src/data/korea_flows/bop.py`) backed by DuckDB (`data/db/korea_flows.duckdb`) and Unified DAO for Current Account, NPS overseas asset flows, household outbound investments, and KOSPI foreign holdings.
2. Build an analytics calculation helper (`src/data/korea_flows/fwd_hedge_model.py`) that computes the dynamic Forward Hedge Demand Matrix and Net BoP Marginal FX Pressure.
3. Integrate the 6 collapsible accordion sections into `src/dash_app/tabs/korea_flows_tab.py` with standard Dash callbacks, dark-theme styling, and synchronized on-demand refresh.

**Tech Stack:** Plotly Dash, Dash Bootstrap Components (DBC), Dash Table, Plotly Graph Objects, DuckDB, SQLAlchemy, Pandas, Pytest.

## Global Constraints
- Zero Streamlit dependency.
- All database queries must be resilient, with proper error trapping and clean dark-theme styling.
- All numbers formatted with institutional precision (KRW bn/tn, USD mn/bn).
- The "Refresh Korea Flows" button must synchronously update all BoP tables and charts through the latest trading date.
- All unit and dashboard tests must pass cleanly.

---

### Task 1: BoP Data Model & Canonical Store (`src/data/korea_flows/bop.py`)

**Files:**
- Create: `src/data/korea_flows/bop.py`
- Test: `tests/data/test_korea_flows_bop.py`

**Interfaces:**
- Produces:
  - `init_bop_tables() -> None`: Initializes `bok_bop_current_account`, `nps_overseas_investment`, `household_overseas_investment`, and `krx_kospi_foreign_holdings` in DuckDB.
  - `load_bop_current_account(force: bool = False) -> pd.DataFrame`
  - `load_nps_overseas_investment(force: bool = False) -> pd.DataFrame`
  - `load_household_overseas_investment(force: bool = False) -> pd.DataFrame`
  - `load_kospi_foreign_holdings(force: bool = False) -> pd.DataFrame`

- [ ] **Step 1: Write failing unit test `tests/data/test_korea_flows_bop.py`**
- [ ] **Step 2: Implement `src/data/korea_flows/bop.py` with the seeded institutional data tables and sync functions**
- [ ] **Step 3: Run pytest and verify all tests pass**
- [ ] **Step 4: Commit changes (`feat(data): add Korea BoP data models and tables`)**

---

### Task 2: Forward Hedge Scenario Engine & Marginal BoP Flow Math (`src/data/korea_flows/fwd_hedge_model.py`)

**Files:**
- Create: `src/data/korea_flows/fwd_hedge_model.py`
- Test: `tests/data/test_korea_flows_fwd_hedge.py`

**Interfaces:**
- Produces:
  - `calculate_fwd_hedge_demand_matrix(base_kospi: float, base_foreign_holding_tn_krw: float) -> pd.DataFrame`: Calculates USD demand from forward hedges across KOSPI scenarios (+10%, +20%, +30%, +40%) at 5%, 7.5%, and 10% hedge ratios.
  - `calculate_net_bop_flow_pressure() -> dict`: Calculates monthly net marginal flow (Exporter USD supply vs. NPS demand vs. Retail demand vs. Foreign equity net flow).

- [ ] **Step 1: Write failing unit test `tests/data/test_korea_flows_fwd_hedge.py`**
- [ ] **Step 2: Implement `src/data/korea_flows/fwd_hedge_model.py`**
- [ ] **Step 3: Run pytest and verify mathematical accuracy against the research benchmarks**
- [ ] **Step 4: Commit changes (`feat(analytics): add Korea FWD hedge demand model and BoP pressure math`)**

---

### Task 3: Dashboard Layout & 6 Organized Accordion Sections (`src/dash_app/tabs/korea_flows_tab.py`)

**Files:**
- Modify: `src/dash_app/tabs/korea_flows_tab.py`
- Test: `tests/dashboard/test_korea_flows_bop_ui.py`

**Interfaces:**
- Consumes: `bop.py` loaders, `fwd_hedge_model.py` calculators, and existing live market history.
- Produces:
  - Top KPI Scorecard (Spot USDKRW, Exporter Supply Run-Rate, NPS Outflow, Retail Outflow, Net BoP Pressure Gauge).
  - Accordion 1: BoP Summary & Marginal FX Flow Imbalance (Waterfall & Summary Table).
  - Accordion 2: Current Account (Monthly Comparison FY2025 vs FY2026, Semiconductor ~$1B/day Tracker).
  - Accordion 3: Institutional Outflows (NPS Overseas Equity vs. Debt, FX Swap Line Drawdown).
  - Accordion 4: Retail Outbound (Household Overseas Asset Demand, Daily SEIBRO Settlement).
  - Accordion 5: Financial Account Inflows & Derivatives (Foreign KOSPI holdings, FWD Hedge Matrix, Daily KRX Foreign flows).
  - Accordion 6: Domestic Microstructure & ETF Hedging (KOFIA Margin Balances, Leveraged/Inverse ETF Swap Rebalance).

- [ ] **Step 1: Write UI component tests in `tests/dashboard/test_korea_flows_bop_ui.py`**
- [ ] **Step 2: Update `layout()` in `src/dash_app/tabs/korea_flows_tab.py` to structure the top KPI cards and 6 accordions**
- [ ] **Step 3: Wire the callbacks for each accordion panel with auto-refresh and dark-theme formatting**
- [ ] **Step 4: Connect the "Refresh Korea Flows" button to trigger `bop.sync_all()` alongside daily flows**
- [ ] **Step 5: Run tests and verify 100% pass**
- [ ] **Step 6: Commit changes (`feat(dash): integrate BoP framework into Korea Market Flows tab`)**

---

### Task 4: Integration Verification, Server Restart & Route Regression

**Files:**
- Test: `tests/dash_app/test_all_routes.py`
- Script: `pika.ps1`

- [ ] **Step 1: Run full dashboard test suite (`pytest tests/dashboard/test_korea_flows_*.py tests/dash_app/test_all_routes.py -k korea`)**
- [ ] **Step 2: Restart the Dash server using the Detached Supervisor (`trigger_detached_restart()` or via PowerShell)**
- [ ] **Step 3: Commit and push changes to master**

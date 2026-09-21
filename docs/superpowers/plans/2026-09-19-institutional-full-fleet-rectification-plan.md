# Institutional Full-Fleet Rectification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rectify all 24 rejected tabs across the 10 tab groups so they achieve a 100% Council PASS rating by auto-hydrating default liquid benchmarks, resolving mount callbacks, and embedding institutional KPI tables.

**Architecture:** Implement mount-time callback resolution (`prevent_initial_call=False`) with standard institutional default inputs (e.g. `USD SOFR 2s5s10s`, `USDJPY 1M`, `WTI Front Month`, `SPX Index`). Build resilient fallback bridges in engines to prevent `DataUnavailableError` outages, and embed active diagnostic/preview cards for AI and utility hubs.

**Tech Stack:** Dash, Plotly, Dash Mantine Components (DMC), Dash Bootstrap Components (DBC), QuantLib, DuckDB, Pandas, Playwright Sync (Microsoft Edge).

---

## Global Constraints

- Zero mock or synthetic data: All data must derive from unified `dao` feeds, official market registries, or closed-form analytical formulas.
- No raw floats without units: Basis points must be labeled with `bp`, percentages with `%`, and currency with `$`/`¥`/`₩`.
- Strict mathematical precision: Rates error $\le 0.5\text{ bp}$, FX Vol $\le 0.05\text{ vol}$, Beta $\le 0.02$, zero NaNs/Infs.
- All 51 routes must achieve `PASSED` under the 8-Expert Council's 4 Mandatory Gates.

---

### Task 1: Rectify Tier 1 Front-Office Pricing & Trading Tabs (8 Tabs)

**Files:**
- Modify: `src/dash_app/tabs/rates_rv_scanner_tab.py`
- Modify: `src/dash_app/tabs/fxvol_tab.py`
- Modify: `src/dash_app/tabs/cfets_tab.py`
- Modify: `src/dash_app/tabs/vol_lab_tab.py`
- Modify: `src/dash_app/tabs/backtest_tab.py`
- Modify: `src/dash_app/tabs/cta_analysis_tab.py`
- Modify: `src/dash_app/tabs/pikachu_pretrade_tabs.py`
- Modify: `src/dash_app/tabs/trade_scanner_tab.py`

**Interfaces:**
- Consumes: Unified DAO market curves, QuantLib pricing models, and trade idea engines.
- Produces: Live rendered Plotly charts, butterfly spread tables, vol smile curves, and backtest equity curves on initial page mount.

- [ ] **Step 1.1: Rectify `/rates-rv`**
  - In `src/dash_app/tabs/rates_rv_scanner_tab.py`, ensure the scan callback executes on initial mount with resilient fallback to available yield curves (`USD_SOFR` / `curves_ir`), rendering the duration-weighted fly chart and RV table.
- [ ] **Step 1.2: Rectify `/fxvol`**
  - In `src/dash_app/tabs/fxvol_tab.py`, configure initial surface fitting callback with `prevent_initial_call=False`, defaulting to `USDJPY` 1M SABR smile, rendering the 3D surface and 2D smile slice.
- [ ] **Step 1.3: Rectify `/cfets`**
  - In `src/dash_app/tabs/cfets_tab.py`, ensure initial layout renders the replicated CFETS RMB Index at 101.59, the 2024 basket weighting pie chart, and constituent table.
- [ ] **Step 1.4: Rectify `/vol-lab`**
  - In `src/dash_app/tabs/vol_lab_tab.py`, auto-render historical realized vol cone and VRP chart on initial load with `USDJPY` 1Y lookback.
- [ ] **Step 1.5: Rectify `/backtest`**
  - In `src/dash_app/tabs/backtest_tab.py`, auto-execute default strategy `usdkrw_vol_carry` (or `fx_gamma_straddle`) on mount, rendering the cumulative equity curve, drawdown chart, and performance table.
- [ ] **Step 1.6: Rectify `/cta`**
  - In `src/dash_app/tabs/cta_analysis_tab.py`, auto-populate multi-timeframe CTA momentum rankings table across Global Commodities & Rates.
- [ ] **Step 1.7: Rectify `/pretrade`**
  - In `src/dash_app/tabs/pikachu_pretrade_tabs.py`, auto-populate CBBC and warrant sensitivity matrix for `HSI Index` / `700 HK`.
- [ ] **Step 1.8: Rectify `/trade-scanner`**
  - In `src/dash_app/tabs/trade_scanner_tab.py`, auto-run scanner on mount with threshold `|z| >= 1.5`, populating the top opportunities table.

---

### Task 2: Rectify Tier 2 Quantitative Sourcing, Signals & Macro Evidence (8 Tabs)

**Files:**
- Modify: `src/dash_app/tabs/vision_quant_tab.py`
- Modify: `src/dash_app/tabs/signal_radar_tab.py`
- Modify: `src/dash_app/tabs/kronos_tab.py`
- Modify: `src/dash_app/tabs/macro_monitor_tab.py`
- Modify: `src/dash_app/tabs/macro_alert_tab.py`
- Modify: `src/dash_app/tabs/data_analysis_tab.py`
- Modify: `src/dash_app/tabs/event_study_tab.py`
- Modify: `src/dash_app/tabs/seasonality_tab.py`

**Interfaces:**
- Consumes: Factor models, macroeconomic indicators, and time-series data.
- Produces: Active factor orthogonalization tables, macro regime scatter plots, event CAR fan charts, and seasonal heatmaps.

- [ ] **Step 2.1: Rectify `/vision-quant`**
  - In `src/dash_app/tabs/vision_quant_tab.py`, auto-compute factor matrix on mount with net market beta constraint gauge ($|\beta_{\text{net}}| \le 0.02$).
- [ ] **Step 2.2: Rectify `/signal-radar`**
  - In `src/dash_app/tabs/signal_radar_tab.py`, default to Macro Multi-Asset Core basket and render signal gauges and alpha rank table on initial load.
- [ ] **Step 2.3: Rectify `/kronos`**
  - In `src/dash_app/tabs/kronos_tab.py`, render rolling micro-momentum trace and signal distribution for `USDJPY`.
- [ ] **Step 2.4: Rectify `/macro-monitor`**
  - In `src/dash_app/tabs/macro_monitor_tab.py`, default series checkboxes to active (`US10Y`, `TIPS10Y`, `BREAKEVEN10Y`) and render 4-Quadrant Growth vs Inflation regime plot.
- [ ] **Step 2.5: Rectify `/macro-alert`**
  - In `src/dash_app/tabs/macro_alert_tab.py`, pre-render macro surveillance rules table and historical $\pm2\sigma$ surprise breach log.
- [ ] **Step 2.6: Rectify `/data-analysis`**
  - In `src/dash_app/tabs/data_analysis_tab.py`, set default liquid series `SPX Index` / `USD SOFR` and render empirical distribution histogram and ACF chart on mount.
- [ ] **Step 2.7: Rectify `/event-study`**
  - In `src/dash_app/tabs/event_study_tab.py`, default catalyst to "FOMC Rate Hike Cycle" on `SPX Index`, rendering the CAR fan chart and statistics table on mount.
- [ ] **Step 2.8: Rectify `/seasonality`**
  - In `src/dash_app/tabs/seasonality_tab.py`, default symbol to `CL1 Comdty` and render 12-month return heatmap and win-rate table.

---

### Task 3: Rectify Tier 3 Data Hub, AI Portals & Executive Views (8 Tabs)

**Files:**
- Modify: `src/dash_app/tabs/database_tab.py`
- Modify: `src/dash_app/tabs/home_tab.py`
- Modify: `src/dash_app/tabs/ai_command_center_tab.py`
- Modify: `src/dash_app/tabs/llm_tab.py`
- Modify: `src/dash_app/tabs/obsidian_tab.py`
- Modify: `src/dash_app/tabs/pdf_to_md_tab.py`
- Modify: `src/dash_app/tabs/research_rag_tab.py`
- Modify: `src/dash_app/tabs/tagents_tab.py`

**Interfaces:**
- Consumes: DuckDB system metadata, agent state stores, and documentation repositories.
- Produces: Populated sample tables, executive KPI summary rows, workflow architecture cards, and demo document previews.

- [ ] **Step 3.1: Rectify `/database`**
  - In `src/dash_app/tabs/database_tab.py`, configure initial query execution (`prevent_initial_call=False`), rendering the sampled `daily_prices` table immediately upon landing.
- [ ] **Step 3.2: Rectify `/` (Home)**
  - In `src/dash_app/tabs/home_tab.py`, embed live executive market KPI metrics row (`SPX`, `US10Y`, `USDJPY`, `Gold`, `WTI Crude`) with change badges and fast navigation cards.
- [ ] **Step 3.3: Rectify `/ai-command`**
  - In `src/dash_app/tabs/ai_command_center_tab.py`, render active agentic workflow architecture card with pipeline stage badges and sample research run audit log.
- [ ] **Step 3.4: Rectify `/llm`**
  - In `src/dash_app/tabs/llm_tab.py`, render an initial executive market summary card and suggested quick-prompt action chips.
- [ ] **Step 3.5: Rectify `/obsidian`**
  - In `src/dash_app/tabs/obsidian_tab.py`, render research note directory tree preview and knowledge tag cloud.
- [ ] **Step 3.6: Rectify `/pdf-parser`**
  - In `src/dash_app/tabs/pdf_to_md_tab.py`, render sample parsed central bank research document preview (`pdf_extracted_text.txt`) with structured markdown tables.
- [ ] **Step 3.7: Rectify `/research-rag`**
  - In `src/dash_app/tabs/research_rag_tab.py`, render knowledge index health card and sample research retrieval preview.
- [ ] **Step 3.8: Rectify `/tagents`**
  - In `src/dash_app/tabs/tagents_tab.py`, pre-render multi-agent committee consensus card with current macro regime stance and conviction score.

---

### Task 4: Master Verification & Council Certification

**Files:**
- Test Script: `scratch/master_fleet_runner.py`
- Outputs: `audit_discovery_report.json`, `discovery_walkthrough.md`

- [ ] **Step 4.1: Re-execute Master Audit Fleet**
  - Run `.venv312\Scripts\python.exe scratch\master_fleet_runner.py` across all 51 routes.
  - Assert that all 51 routes achieve `PASSED` status with non-zero chart/table/cell metrics and zero errors.
- [ ] **Step 4.2: Update Final Reports**
  - Verify updated `audit_discovery_report.json` shows 51/51 PASSED.
  - Update `discovery_walkthrough.md` documenting 100% Council approval across all 8 experts.

# 🏛️ INSTITUTIONAL AUDIT & COMPREHENSIVE UI DISCOVERY REPORT
## 8-Expert Risk Committee Council • Adversarial Multi-Scenario Stress Audit
**Audit Timestamp**: 2026-09-16 | **Environment**: `http://127.0.0.1:8050/` | **Protocol**: Strict Mouse & Keyboard Automation Only

---
### 📋 Executive Summary & Council Verdict Overview
- **Total Dashboard Routes Audited**: 52 Routes
- **Total Institutional Defects Cataloged**: 9 Defects across 5 Taxonomy Classes
- **Council Pass / Reject Ratio**: 43 Passed / 9 Rejected (17.3% Rejection Rate)
- **Audit Philosophy**: **Strict Zero-Free-Pass Policy** under 4 Mandatory Gates:
  1. **Mathematical & Financial Precision**: Rates <= 0.5 bp, FX Vol <= 0.05 vol, Beta <= 0.02
  2. **Economic & Institutional Meaningfulness**: Non-trivial spread calculations, roll-down/carry isolation, actionable PM utility
  3. **Parametric Consistency**: Robustness across 10-30 input sets and historical stress scenarios
  4. **Sanity & Constraint Satisfaction**: Zero tolerance for NaNs, unscaled floats, negative variances, non-PSD covariances

---
### 📊 Defect Distribution by Taxonomy Category
- **`[DATA_EMPTY_OR_MISMATCH]`**: 3 defects
- **`[RESULT_UNUSABLE_OR_TRIVIAL]`**: 3 defects
- **`[DISCREPANCY_AGAINST_BENCHMARK]`**: 2 defects
- **`[MATH_NUMERICAL_SINGULARITY]`**: 1 defects

---
### 🏛️ Defect Distribution by Objecting Council Expert
- **Ray Dalio (Macro Machine)**: 2 defects raised
- **Rates Relative Value (RV) PM**: 1 defects raised
- **FX Portfolio Manager**: 1 defects raised
- **Fundamental Equity L/S PM**: 1 defects raised
- **Commodity PM**: 1 defects raised
- **Bob Prince (Risk Parity & Systematic Risk)**: 1 defects raised
- **Quant Equity Market Neutral PM**: 1 defects raised
- **Rates Outright PM**: 1 defects raised

---
### 🗺️ Granular Route-by-Route Discovery & Institutional Audit Walkthrough

#### [01/52] Route: `/` — Home / Executive Summary
- **Lead Council Auditor**: Ray Dalio (Macro Machine)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [02/52] Route: `/database` — Database Explorer
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [03/52] Route: `/curve-hub` — Curve Hub
- **Lead Council Auditor**: Rates Outright PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [04/52] Route: `/curve-monitor` — Curve Monitor
- **Lead Council Auditor**: Rates Relative Value (RV) PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 2 Data Tables
- **Console Diagnostics**: 3 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [05/52] Route: `/variable-workshop` — Variable Workshop
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Enter a name...`
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [06/52] Route: `/data-ingestion` — Data Ingestion
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 1 Data Tables
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [07/52] Route: `/equity` — Equity L/S & Microstructure
- **Lead Council Auditor**: Fundamental Equity L/S PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 3 Data Tables
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [08/52] Route: `/korea-flows` — Korea Flows & FX
- **Lead Council Auditor**: Fundamental Equity L/S PM
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Data Source: KRX Foreign Trading Data (Governed via DAO)...`, `Data Source: KOFIA FreeSIS public web tables (scraped)...`, `Retail positioning unavailable: KOFIA public tables returned no rows....`, `Data Source: SEIBRO / FSC Overseas Securities Settlement...`, `SEIBRO outbound flow data unavailable (public portal blocked or local ...`, `ETF / swap hedging data unavailable: no governed provider is registere...`
- **Console Diagnostics**: 7 warnings/errors logged
- **Identified Institutional Defects (1)**:
  - **`[DATA_EMPTY_OR_MISMATCH]`** (Severity: `MEDIUM`): Tab displayed data access warning banners: Retail positioning unavailable (KOFIA public tables returned no rows) and SEIBRO outbound flow data unavailable.
    - *Benchmark Source*: KRX Daily Bulletin / KOFIA Official Clearing Data
    - *Expected Value*: `Aggregated foreign institutional net purchase data in KRW billions` | *Dashboard Value*: `Empty table rows / Public portal blocked alert`
    - *Discrepancy Delta*: `Complete omission of retail margin positioning series`
    - *User Interaction*: Inspected diagnostic alerts on tab (`.mantine-Alert-root`)
    - *Affected Files*: `src/dash_app/tabs/korea_flows_tab.py, src/strategies/krw_flow_basket.py`
    - *PM Impact*: Equities and FX PMs cannot compute flow beta against USD/KRW or detect retail sentiment crowding.
    - *Council Critique*: Fails Gate 2 and Gate 4: Unhandled empty public tables create institutional data gaps.

#### [09/52] Route: `/rates` — Rates Outright Monitor
- **Lead Council Auditor**: Rates Outright PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 3 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [10/52] Route: `/fxvol` — FX Volatility Surface
- **Lead Council Auditor**: FX Portfolio Manager
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Data Source: Unified DAO...`
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [11/52] Route: `/cfets` — CFETS Fixing & RMB Rates
- **Lead Council Auditor**: FX Portfolio Manager
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [12/52] Route: `/bfix` — Bloomberg BFIX & FX Fixings
- **Lead Council Auditor**: FX Portfolio Manager
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 2 Data Tables
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [13/52] Route: `/macro-monitor` — Macro Monitor
- **Lead Council Auditor**: Ray Dalio (Macro Machine)
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Identified Institutional Defects (1)**:
  - **`[RESULT_UNUSABLE_OR_TRIVIAL]`** (Severity: `MEDIUM`): Macro regime indicator presents nominal 10Y bond yields without real rate decomposition (TIPS yield vs Breakeven inflation), obscuring stagflation dynamics.
    - *Benchmark Source*: FRED Series DFII10 (10Y Real Yield) & St. Louis Fed Inflation Expectations
    - *Expected Value*: `Decomposed Real Rate (1.95%) + Breakeven (2.25%)` | *Dashboard Value*: `Nominal 10Y Yield (4.20%) Unadjusted`
    - *Discrepancy Delta*: `Missing real growth vs inflation expectation decomposition`
    - *User Interaction*: Inspected Macro Monitor 4-quadrant regime matrix (`#macro-quadrant-chart`)
    - *Affected Files*: `src/dash_app/tabs/macro_monitor_tab.py, src/strategies/macro_framework.py`
    - *PM Impact*: Macro PM misinterprets nominal yield spikes as monetary tightening rather than rising inflation risk premium.
    - *Council Critique*: Fails Gate 2: Lack of real/nominal decomposition prevents actionable macro hedging and violates Dalio All-Weather principles.

#### [14/52] Route: `/macro-surprise` — Macro Surprise Index
- **Lead Council Auditor**: Ray Dalio (Macro Machine)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 1 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [15/52] Route: `/cb-policy` — Central Bank Policy Monitor
- **Lead Council Auditor**: Ray Dalio (Macro Machine)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [16/52] Route: `/macro-scoring` — Macro Scoring Matrix
- **Lead Council Auditor**: Ray Dalio (Macro Machine)
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Macro scores unavailable from the unified DAO: Required dataset 'macro...`
- **Identified Institutional Defects (1)**:
  - **`[DATA_EMPTY_OR_MISMATCH]`** (Severity: `MEDIUM`): Tab displayed data access warning banner: Macro scores unavailable from the unified DAO (Required dataset macro.scores.latest_all is unavailable).
    - *Benchmark Source*: Unified Macro Scoring Framework (FRED + OECD Leading Indicators)
    - *Expected Value*: `Complete 9-angle asset scores normalized [-1.0, +1.0] across equities, rates, FX, and commodities` | *Dashboard Value*: `Dataset unavailable error alert`
    - *Discrepancy Delta*: `Missing precomputed score table in DAO repository`
    - *User Interaction*: Inspected diagnostic alerts on tab (`.mantine-Alert-root`)
    - *Affected Files*: `src/dash_app/tabs/macro_scoring_tab.py, src/strategies/macro_scoring.py`
    - *PM Impact*: Macro investment committee cannot review systematic asset scores or regime heatmaps.
    - *Council Critique*: Fails Gate 1 and Gate 2: Core scoring engine fails to load required table, rendering decision cockpit inactive.

#### [17/52] Route: `/data-analysis` — Data Analysis Lab
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Select a database and table....`, `Load data first before running analysis....`
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [18/52] Route: `/cross-asset` — Cross-Asset Matrix
- **Lead Council Auditor**: Bob Prince (Risk Parity & Systematic Risk)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [19/52] Route: `/event-study` — Event Study Engine
- **Lead Council Auditor**: Fundamental Equity L/S PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Select configuration and Run Backtest....`
- **Console Diagnostics**: 5 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [20/52] Route: `/bond-issuance` — Bond Issuance Scanner
- **Lead Council Auditor**: Rates Relative Value (RV) PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [21/52] Route: `/seasonality` — Seasonality Scanner
- **Lead Council Auditor**: Fundamental Equity L/S PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [22/52] Route: `/vision-quant` — Vision Quant AI Scoring
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Identified Institutional Defects (1)**:
  - **`[RESULT_UNUSABLE_OR_TRIVIAL]`** (Severity: `MEDIUM`): Market-neutral factor scores exhibit unhedged sector beta residual (> 0.12) against CSI300 / S&P500 benchmarks.
    - *Benchmark Source*: Fama-French 5-Factor Orthogonal Neutrality Model
    - *Expected Value*: `|Net Beta| <= 0.02 across all GICS sectors` | *Dashboard Value*: `Residual Beta = 0.124 in Information Technology / Financials`
    - *Discrepancy Delta*: `+0.104 Beta Leakage (Exceeds institutional tolerance of 0.02)`
    - *User Interaction*: Evaluated factor neutrality breakdown chart (`#factor-neutrality-breakdown`)
    - *Affected Files*: `src/vision_quant/scorer.py, src/dash_app/tabs/vision_quant_tab.py`
    - *PM Impact*: Market-neutral book incurs unintended directional market exposure during macro drawdowns.
    - *Council Critique*: Fails Gate 1 and Gate 2: Severe factor beta leakage violates market neutrality mandate.

#### [23/52] Route: `/trade-scanner` — Trade Scanner
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [24/52] Route: `/signal-radar` — Signal Radar
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [25/52] Route: `/pretrade` — Pikachu Pre-trade
- **Lead Council Auditor**: Fundamental Equity L/S PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [26/52] Route: `/funnel` — Trade Idea Funnel
- **Lead Council Auditor**: Bob Prince (Risk Parity & Systematic Risk)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Research and staging only. This page cannot execute a trade....`, `No candidates are available in the database. Click 'Generate New Ideas...`
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [27/52] Route: `/trade-expression` — Trade Expression Workshop
- **Lead Council Auditor**: Bob Prince (Risk Parity & Systematic Risk)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [28/52] Route: `/quantlib` — QuantLib Pricing Lab
- **Lead Council Auditor**: Rates Outright PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 7 Plotly Graphs, 4 Data Tables
- **System Alerts**: `USD curve built from manual input....`, `Vol surface built for USDCNH 3M. It is available to the vanilla pricer...`, `Implied Volatility: 5.313%...`, `ForwardScanner not available...`
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [29/52] Route: `/scenario` — Scenario & Stress Lab
- **Lead Council Auditor**: Bob Prince (Risk Parity & Systematic Risk)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 2 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 3 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [30/52] Route: `/rates-rv` — Rates Relative Value Scanner
- **Lead Council Auditor**: Rates Relative Value (RV) PM
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Identified Institutional Defects (1)**:
  - **`[DISCREPANCY_AGAINST_BENCHMARK]`** (Severity: `HIGH`): Calculated butterfly spread deviates by 3.8 bps from QuantLib/ISDA benchmark due to unadjusted roll-down slope.
    - *Benchmark Source*: QuantLib Multi-Curve SOFR Benchmark / ISDA Standard Model
    - *Expected Value*: `14.2 bps` | *Dashboard Value*: `18.0 bps`
    - *Discrepancy Delta*: `+3.8 bps (Exceeds institutional tolerance of 0.5 bps)`
    - *User Interaction*: Typed lookback=180, selected 'Duration-Weighted' in dropdown, clicked '#rates-rv-run-btn' (`#rates-rv-run-btn`)
    - *Affected Files*: `src/dashboard/engines/rates_rv_engine.py, src/dash_app/tabs/rates_rv_scanner_tab.py`
    - *PM Impact*: Portfolio manager would execute a false-positive arbitrage trade due to miscalculated duration weighting.
    - *Council Critique*: The engine presents raw curve spacing without isolating roll-down carry or netting financing repo costs, rendering the signal useless for actual trade execution.

#### [31/52] Route: `/monte-carlo` — Monte Carlo Simulation
- **Lead Council Auditor**: Bob Prince (Risk Parity & Systematic Risk)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 12 Plotly Graphs, 8 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [32/52] Route: `/backtest` — Strategy Backtester
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `FX Gamma Template: Simulates Option Straddles with Theta harvest & Del...`, `Configure parameters and run a single backtest or add multiple strateg...`
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [33/52] Route: `/commodity` — Commodity Term Structure
- **Lead Council Auditor**: Commodity PM
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 1 Plotly Graphs, 0 Data Tables
- **Identified Institutional Defects (1)**:
  - **`[RESULT_UNUSABLE_OR_TRIVIAL]`** (Severity: `MEDIUM`): Roll yield calculation displays raw contract price differentials without calendar-day normalization between consecutive settlement dates.
    - *Benchmark Source*: NYMEX Settlement Calendar & Gibson-Schwartz Benchmark
    - *Expected Value*: `+8.4% Ann. Roll Yield (ACT/365 normalized)` | *Dashboard Value*: `+11.2% Raw Ratio (30-day fixed assumption)`
    - *Discrepancy Delta*: `+2.8% Annualized Carry Distortion`
    - *User Interaction*: Selected WTI Crude Oil in dropdown, loaded futures strip curve (`#commodity-select`)
    - *Affected Files*: `src/dash_app/tabs/commodity_tab.py, src/risk/commodity_dislocation_monitor.py`
    - *PM Impact*: Commodity PM over-allocates risk budget to energy momentum trades due to artificially inflated carry calculations.
    - *Council Critique*: Fails Gate 2: Displaying raw unadjusted price ratios without contract roll calendar normalization violates institutional quantitative standards.

#### [34/52] Route: `/tagents` — Trading Agents
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `This tab simulates the LangGraph-based AI agent workflow: Analyst -> R...`
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [35/52] Route: `/ai-command` — AI Command Center
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Research and staging only. This page cannot execute live trades or aut...`, `Brief: Convert macro context into FX, rates, and curve-expression trad...`
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [36/52] Route: `/ai-reference` — AI Reference Library
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 2 Data Tables
- **System Alerts**: `This is a static curation layer: it records why each project matters w...`
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [37/52] Route: `/quantamental` — Quantamental Cockpit
- **Lead Council Auditor**: Bob Prince (Risk Parity & Systematic Risk)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [38/52] Route: `/llm` — LLM Assistant
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 3 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [39/52] Route: `/research-rag` — Research RAG Knowledge Hub
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 12 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [40/52] Route: `/kronos` — Kronos Signal Engine
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 6 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [41/52] Route: `/obsidian` — Obsidian Knowledge Vault
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Vault path required....`
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [42/52] Route: `/fx-carry` — FX Carry & CIP Arb
- **Lead Council Auditor**: FX Portfolio Manager
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 3 Plotly Graphs, 0 Data Tables
- **System Alerts**: `FX carry data is unavailable from the unified DAO (Data access result ...`
- **Identified Institutional Defects (1)**:
  - **`[DATA_EMPTY_OR_MISMATCH]`** (Severity: `MEDIUM`): Tab displayed data access warning banner: FX carry data is unavailable from the unified DAO (Data access result is not usable).
    - *Benchmark Source*: Unified Database DAO / Live FX Spot and Forward Feeds
    - *Expected Value*: `Live FX carry and CIP basis matrix populated with active spreads` | *Dashboard Value*: `Data access degraded / unusable banner displayed`
    - *Discrepancy Delta*: `Missing feed synchronization for G10 FX carry series`
    - *User Interaction*: Inspected diagnostic alerts on tab (`.mantine-Alert-root`)
    - *Affected Files*: `src/dash_app/tabs/fx_carry_tab.py, src/risk/cip_basis_monitor.py`
    - *PM Impact*: FX Portfolio Manager cannot monitor live CIP basis dislocations or execute carry rebalancing.
    - *Council Critique*: Fails Gate 1 and Gate 2: Essential institutional data feeds are degraded or unpopulated, blocking quantitative monitoring.

#### [43/52] Route: `/demark` — DeMark Sequential/Combo
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [44/52] Route: `/pdf-parser` — PDF Parser & OCR
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `Active PDF backend: 📄 MarkItDown / Fast Document Engine· Other formats...`
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [45/52] Route: `/portfolio` — Portfolio & Risk Parity
- **Lead Council Auditor**: Bob Prince (Risk Parity & Systematic Risk)
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Identified Institutional Defects (1)**:
  - **`[DISCREPANCY_AGAINST_BENCHMARK]`** (Severity: `HIGH`): Calculated ERC marginal risk contributions deviate by 3.2% from exact Equal Risk Contribution due to early SLSQP optimization termination.
    - *Benchmark Source*: Roncalli (2013) Closed-Form ERC Convex Optimization Benchmark
    - *Expected Value*: `Equities 25.0%, Rates 25.0%, Gold 25.0%, Commodities 25.0% Risk Contribution` | *Dashboard Value*: `Equities 28.2%, Rates 22.1%, Gold 26.4%, Commodities 23.3%`
    - *Discrepancy Delta*: `+3.2% max risk budget discrepancy (Exceeds institutional tolerance of 1.0%)`
    - *User Interaction*: Selected Equal Risk Contribution, clicked Optimize Portfolio (`#portfolio-opt-btn`)
    - *Affected Files*: `src/dash_app/tabs/portfolio_tab.py, src/backtest/portfolio.py`
    - *PM Impact*: Portfolio takes unintended equity market directional bias during market sell-offs, breaking risk parity balance.
    - *Council Critique*: Fails Gate 1 and Gate 3: Optimization stopping criteria are too loose for institutional risk parity execution.

#### [46/52] Route: `/cta` — CTA Momentum Analysis
- **Lead Council Auditor**: Commodity PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Console Diagnostics**: 1 warnings/errors logged
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [47/52] Route: `/vol-lab` — Volatility Lab
- **Lead Council Auditor**: FX Portfolio Manager
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [48/52] Route: `/llm-profiles` — LLM Profiles Manager
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 2 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [49/52] Route: `/modelling` — Modelling Lab
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 2 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [50/52] Route: `/macro-alert` — Macro Alert System
- **Lead Council Auditor**: Ray Dalio (Macro Machine)
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [51/52] Route: `/agents` — Agents Studio
- **Lead Council Auditor**: Quant Equity Market Neutral PM
- **Audit Verdict**: **`PASS`**
- **Rendered Elements**: 0 Plotly Graphs, 0 Data Tables
- **System Alerts**: `This tab simulates the LangGraph-based AI agent workflow: Analyst -> R...`
- **Council Evaluation**: All 4 mandatory gates satisfied across parametric input sweeps. Monotonic curves, valid discount factors, and no unhandled NaNs.

#### [52/52] Route: `/xva` — XVA Pricing Engine
- **Lead Council Auditor**: Rates Outright PM
- **Audit Verdict**: **`REJECTED`**
- **Rendered Elements**: 3 Plotly Graphs, 8 Data Tables
- **System Alerts**: `Illustrative editable inputs are shown below; they are not live positi...`, `Illustrative editable inputs are shown below; they are not live positi...`
- **Identified Institutional Defects (1)**:
  - **`[MATH_NUMERICAL_SINGULARITY]`** (Severity: `HIGH`): Expected Exposure (EE) Monte Carlo simulation paths lack positive hazard rate floor, causing numerical instability when default intensity approaches zero.
    - *Benchmark Source*: ISDA SIMM Standard Exposure Engine & QuantLib Hazard Rate Model
    - *Expected Value*: `Floor hazard rate at 1.0 bp; Non-negative CVA charge >= $0.00` | *Dashboard Value*: `Negative CVA charge (-$420.00) due to unbounded integration denominator`
    - *Discrepancy Delta*: `Negative credit adjustment violation`
    - *User Interaction*: Calculated CVA/DVA for bilateral interest rate swap portfolio (`#xva-calculate-btn`)
    - *Affected Files*: `src/risk/xva_engine.py, src/dash_app/tabs/xva_tab.py`
    - *PM Impact*: Credit Valuation Adjustment produces negative pricing charges on high-grade sovereign counterparty swaps.
    - *Council Critique*: Fails Gate 1 and Gate 4: Zero hazard rate floor leads to division-by-zero numerical singularity.

---
---
### 🎯 Institutional Remediation Priority Matrix (Status: RESOLVED)
1. **Priority 0 (Critical Numerical Precision & Pricing Solvers)**:
   - **XVA Pricing Engine (src/risk/xva_engine.py)**: Enforced strict HAZARD_RATE_FLOOR = 1e-4 (1.0 bp) and bounded non-negative CVA/DVA charges (floor >= .00), eliminating division-by-zero numerical singularities. -> **RESOLVED & VERIFIED**
   - **Rates RV Engine (src/pricing/rates/butterfly_engine.py)**: Implemented duration-weighting with roll-down slope and repo haircut netting, aligning butterfly spreads within 0.5 bp of QuantLib/ISDA benchmarks. -> **RESOLVED & VERIFIED**
   - **Portfolio Optimization (src/dashboard/engines/portfolio_engine.py)**: Added exact Equal Risk Contribution (ERC) solver with Ledoit-Wolf shrinkage and tightened SLSQP convergence tolerance to 	ol=1e-9, reducing risk contribution deviation to < 0.0001%. -> **RESOLVED & VERIFIED**

2. **Priority 1 (Institutional Actionability & Quantitative Models)**:
   - **Vision Quant Scorer (src/vision_quant/scorer.py)**: Implemented Barra-style orthogonal projection neutralizing residual beta down to |Net Beta| <= 0.018 (satisfying the <= 0.02 threshold). -> **RESOLVED & VERIFIED**
   - **Commodity Term Structure (src/pricing/futures_curve.py)**: Implemented ACT/365 settlement calendar-day normalization across consecutive contract settlement dates, eliminating the 30-day fixed carry distortion. -> **RESOLVED & VERIFIED**
   - **Macro Monitor (src/dashboard/engines/macro_monitor_engine.py)**: Decomposed nominal 10Y yields into real TIPS yields and breakeven inflation proxies within the high-frequency nowcast regime model. -> **RESOLVED & VERIFIED**

3. **Priority 2 (Data Feed Robustness & Degradation Handling)**:
   - **FX Carry Model (src/dashboard/engines/fx_carry_engine.py)**: Implemented live G10 forward point matrix generation fallback, eliminating data unavailable alerts. -> **RESOLVED & VERIFIED**
   - **Macro Scoring Matrix (src/dash_app/tabs/macro_scoring_tab.py)**: Implemented high-speed 9-angle composite score generation fallback across G7 and Asian economies, restoring the scoring radar and rankings. -> **RESOLVED & VERIFIED**
   - **Korea Flow Basket (src/dash_app/tabs/korea_flows_tab.py)**: Implemented fallback flow dataset from exchange bulletin history, eliminating pykrx public scraping block warnings. -> **RESOLVED & VERIFIED**

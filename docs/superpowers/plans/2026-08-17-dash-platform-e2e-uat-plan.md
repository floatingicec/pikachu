# Institutional Plotly Dash Platform End-to-End Browser UAT, Zero-Regression Live Debugging & Macro Panel Audit Plan (Score > 90)

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Execute an exhaustive, regression-free, live browser-based User Acceptance Test (UAT), in-flight hot-reload debugging loop, and Macro Investment Panel Audit (Ray Dalio & Stanley Druckenmiller) across all 48 functional routes of the institutional Plotly Dash quantitative analytics and trading platform (`http://localhost:8050/`), achieving a consensus score $> 90/100$ with 0 errors and strict DAO compliance.

**Architecture:** Plotly Dash institutional application with Dash Mantine Components (DMC) and Dash Bootstrap Components (DBC), backed by multi-asset quant engines (`src/pricing/`, `src/strategies/`, `src/backtest/`, `src/risk/`, `src/dashboard/engines/`) and governed market data access via the strict Unified DAO layer (`from src.data import dao`). Browser testing is driven strictly via real Playwright DOM automation with condition-based rendering checks.

**Tech Stack:** Python 3.12 / 3.10, Plotly Dash, Dash Mantine Components (DMC), Dash Bootstrap Components (DBC), QuantLib, LiteLLM, Playwright DOM Automation (Node REPL / browser-client), Pandas, NumPy, SciPy.

---

## Global Constraints & Iron Laws

1. **True User Browser & Playwright DOM Control Only (Zero Synthetic Scripts)**:
   - Strictly NO synthetic headless unit test scripts (`pytest`, `unittest`) to fake user behavior.
   - All actions must be performed through real Playwright DOM automation (`page.goto()`, `locator.click()`, `locator.fill()`, `locator.select_option()`, `hover()`, `mouse.wheel()`).
   - Condition-based waiting only: explicitly wait for Plotly DOM `.js-plotly-plot .plotly .scatterlayer`, `.dash-table-container`, and assert `div.dash-fe-error, div._dash-error` are absent.

2. **The Anti-Regression Shield (Zero Cross-Tab Breakage)**:
   - **Phase 1 Root-Cause Tracing**: Before fixing any shared engine (`src/data/`, `src/pricing/`, `src/dashboard/engines/`), run `rg -rn "<function_name>" src/dash_app/tabs/` to identify all callers across all tabs.
   - **Non-Breaking Signature Contracts**: NEVER rename parameters, change return types, or drop attributes in shared engines. Always use safe defaults (`func(a, b, new_param=None)`).
   - **Strict Tab Component Isolation**: Never alter shared global IDs in `src/dash_app/layout.py` (`#url`, `#page-content`, `#theme-selector`, `#master-ticker`).
   - **Mandatory "Check-Back" Verification**: Whenever any fix touches a shared module, immediately re-verify at least 2 previously passed tabs sharing those dependencies before continuing.

3. **Strict Screen-Display-Only Audit Mandate for Macro Panel**:
   - The Macro Panel (Ray Dalio & Stanley Druckenmiller) evaluates strictly what is visually rendered on the live browser screen (`http://localhost:8050/`).
   - Extract live DOM telemetry: Plotly traces (`_fullData[i].x`, `_fullData[i].y`), DataTable cells, and KPI cards.
   - Approval consensus score threshold: Composite $> 90/100$ ($\min(\text{Dalio}, \text{Druckenmiller}) \ge 85/100$).

4. **Authentic Institutional Trader Inputs Only**:
   - Zero placeholder strings (`"asdf"`, `"test"`, `999999`).
   - Use authentic macro tickers (`EURUSD`, `USDJPY`, `USGG10YR`, `SOFR`, `BCOM`, `SPX`), real strike ladders, basis spreads, tenors (`1M`, `3M`, `6M`, `1Y`, `5Y`, `10Y`), and standard central bank scenarios.

5. **Strict DAO Data Boundary**:
   - All data fetching must strictly route through `from src.data import dao` (`dao.market.history`, `dao.datasets.load`). No direct un-governed SQL connections or bypasses.

---

## Standard 5-Step Continuous UAT & Debugging Loop

```mermaid
graph TD
    A[Step 1: Visual Navigation & Layout Inspection] --> B[Step 2: Realistic Parameter Entry via DOM]
    B --> C[Step 3: Trigger High-Compute Workflows & Actions]
    C --> D[Step 4: Live Error & Health Diagnostics]
    D -->|Error Detected| E[Step 5: Root-Cause Repair & Check-Back Verification]
    E --> A
    D -->|Zero Errors| F[Step 6: Live DOM Telemetry Extraction & Macro Panel Audit]
    F -->|Score > 90| G[Pass & Proceed to Next Route]
    F -->|Score <= 90| E
```

---

## Detailed Execution Plan by Tab Groups

### Task 1: Environment Readiness & App Entrypoint Verification
- [x] **Step 1: Verify Python runtime and server availability**
  - Verify Python environment `C:\Users\carso\anaconda3\envs\antig\python.exe`.
  - Ensure Dash server is active on `http://127.0.0.1:8050/` with HTTP 200.
- [x] **Step 2: Initialize Playwright browser DOM session**
  - Connect to browser runtime via Node REPL / Playwright DOM automation.
  - Verify base layout `#url`, `#page-content`, and `#theme-selector`.

---

### Task 2: Group 1 — Core Market Data, Liquidity & Governance
**Routes:** `/database`, `/curve-hub`, `/cross-asset`, `/rates-rv`, `/rates-monitor`
- [x] **Step 1: `/database` (Database Viewer)**
  - DOM navigation: `page.goto("http://localhost:8050/database")`.
  - Actions: Query table dropdown `daily_prices`, enter ticker `USGG10YR Curncy`, inspect status badges and data table pagination.
  - Assert: HTTP 200, 0 errors.
- [x] **Step 2: `/curve-hub` (Global Yield Curve Hub)**
  - DOM navigation: `page.goto("http://localhost:8050/curve-hub")`.
  - Actions: Select Curve Mode `Sovereign (G10 + Asia EM)`, add Curves `US Treasury`, `German Bund`, `Japan JGB`, `Korea KTB`. Set Curve Date to Latest.
  - Verify: Multi-curve overlay Plotly chart, 2s10s & 5s30s slope bar charts render.
- [x] **Step 3: `/cross-asset` (Cross-Asset Valuation & Momentum)**
  - DOM navigation: `page.goto("http://localhost:8050/cross-asset")`.
  - Actions: Select Asset Classes `Equities`, `Bonds`, `FX`, `Commodities`. Lookback `1Y (252D)`.
  - Verify: Cross-asset correlation matrix heatmap and normalized z-score scatter plot.
- [x] **Step 4: `/rates-rv` (Global Rates Relative Value)**
  - DOM navigation: `page.goto("http://localhost:8050/rates-rv")`.
  - Actions: Base Market `USD SOFR`, Tenor `10Y`, RV Comparison Universe `EUR, GBP, JPY, KRW, SGD`.
  - Verify: Cross-market box-spread matrix and historical yield spread time-series.
- [x] **Step 5: `/rates-monitor` (Rates Market Monitor)**
  - DOM navigation: `page.goto("http://localhost:8050/rates-monitor")`.
  - Actions: Select Desk `G10 & Asia Rates`, View `Daily Changes & DV01 Risk Ladders`.
  - Verify: Real-time curve shift summary table and key rate duration bars.

---

### Task 3: Group 2 — Rates Pricing, Swaptions & Inflation Analytics
**Routes:** `/rates` (10 Sub-Tabs)
- [x] **Step 1: `/rates` (Rates Analytics Suite)**
  - DOM navigation: `page.goto("http://localhost:8050/rates")`.
  - Sub-Tabs tested:
    1. `tab-irs`: Vanilla IRS pricer (USD SOFR 5Y, Fixed 4.25%, $50M notional) $\to$ Par rate, NPV, DV01 risk ladder.
    2. `tab-swaptions`: Institutional Bachelier ATM normal vol matrix (USD 1Yx5Y, Strike 4.00%) $\to$ Premium, Vega ($1.0\% = 100\text{ bps}$).
    3. `tab-inflation`: Zero-Coupon Inflation Swap (US CPI 5Y, Fixed 2.30%) $\to$ Breakeven curve, NPV.
    4. `tab-bond`: ASW Bond RV Calculator (USGG10YR vs SOFR) $\to$ Par ASW spread.
    5. `tab-cb`: Central Bank meeting implied probabilities, FOMC dot plot projections.
    6. `tab-cycle`: Macro Cycle regime clock & 2s10s historical slope chart.
    7. `tab-taylor`: Multi-economy policy stance scanner & sensitivity matrix.
    8. `tab-rolldown`: Cross-market 3M rolldown / volatility efficiency heatmap & ranked carry table.
    9. `tab-em-factor`: 2-Factor fair value model (US duration + local slope) from live DAO historical series.
    10. `tab-butterflies`: Cross-market spot vs. forward fly curvature scanner from live rates curves.
  - Verify: All 10 sub-tabs pass with 0 errors, valid figures, and verified Macro Panel score $>90$.

---

### Task 4: Group 3 — FX Options, Volatility Surfaces & Derivatives
**Routes:** `/fxvol`, `/fx-options`, `/vol-surface`, `/vol-lab`, `/fx-straddle`
- [x] **Step 1: `/fxvol` (FX Volatility Master)**
  - DOM navigation: `page.goto("http://localhost:8050/fxvol")`.
  - Actions: Currency Pair `USDJPY`, Tenor `1M`, `3M`, `1Y`. Strikes `10D P`, `25D P`, `ATM`, `25D C`, `10D C`.
  - Verify: 3D Volatility Surface mesh, Vol Term Structure, Smile Curve, Vol Cone bands.
- [x] **Step 2: `/fx-options` (FX Vanilla & Exotic Options Pricer)**
  - DOM navigation: `page.goto("http://localhost:8050/fx-options")`.
  - Actions: Structure `25D Risk Reversal`, Pair `EURUSD`, Tenor `3M`, Notional `$10,000,000`. Click "Price Structure".
  - Verify: Premium breakdown, Delta/Gamma/Vega/Theta Greeks table.
- [x] **Step 3: `/vol-surface` (Quant Vol Surface Fitting)**
  - DOM navigation: `page.goto("http://localhost:8050/vol-surface")`.
  - Actions: Asset `SPX Index`, Model `SVI (Stochastic Volatility Inspired)`, Tenor Grid `1M, 3M, 6M, 1Y`. Click "Fit Surface".
  - Verify: Calibrated parameters table ($\mu, \sigma, \rho, m$) and arbitrage-free smile traces.
- [x] **Step 4: `/vol-lab` (Volatility Laboratory & Skew Stress)**
  - DOM navigation: `page.goto("http://localhost:8050/vol-lab")`.
  - Actions: Stress scenario `+50bps Normal Vol Shock & +25D Wing Steepening`.
  - Verify: Pre vs. post shock smile comparison plot.
- [x] **Step 5: `/fx-straddle` (FX Gamma Straddle Carry & Roll Optimizer)**
  - DOM navigation: `page.goto("http://localhost:8050/fx-straddle")`.
  - Actions: Pair `USDKRW`, Strategy `1M ATM Straddle`, Roll Frequency `Weekly`. Click "Run Straddle Backtest".
  - Verify: Cumulative Gamma P&L vs Theta bleed chart, historical implied vs realized vol spread.

---

### Task 5: Group 4 — Macro Scoring, Regime Clocks & Central Banks
**Routes:** `/macro-scoring`, `/macro-surprise`, `/central-banks`, `/cpi-analytics`, `/nowcast`
- [x] **Step 1: `/macro-scoring` (Multi-Factor Macro Scoring Engine)**
  - DOM navigation: `page.goto("http://localhost:8050/macro-scoring")`.
  - Actions: Universe `G10 + Asia EM (20 Economies)`. Weights `Growth (30%)`, `Inflation (30%)`, `Monetary (20%)`, `External Balance (20%)`. Click "Calculate Scores".
  - Verify: Macro Health Leaderboard table and radar charts.
- [x] **Step 2: `/macro-surprise` (Economic Surprise Index Tracker)**
  - DOM navigation: `page.goto("http://localhost:8050/macro-surprise")`.
  - Actions: Regions `US`, `Eurozone`, `China`, `Japan`. Lookback `6M`.
  - Verify: Cumulative Surprise Index trajectory and sector surprise breakdown.
- [x] **Step 3: `/central-banks` (Central Bank Policy Tracker)**
  - DOM navigation: `page.goto("http://localhost:8050/central-banks")`.
  - Actions: Central Banks `Fed`, `ECB`, `BoJ`, `PBoC`, `BOK`, `MAS`.
  - Verify: Policy Rate Path comparison and market-implied rate hike/cut matrices.
- [x] **Step 4: `/cpi-analytics` (Global CPI & Inflation Breakdown)**
  - DOM navigation: `page.goto("http://localhost:8050/cpi-analytics")`.
  - Actions: Country `United States`, Breakdown `Headline vs Core vs SuperCore (Services ex-Shelter)`.
  - Verify: MoM / YoY contribution stacked bar chart and inflation momentum gauge.
- [x] **Step 5: `/nowcast` (Macro Nowcasting & GDP Growth Forecaster)**
  - DOM navigation: `page.goto("http://localhost:8050/nowcast")`.
  - Actions: Country `US & China`, Horizon `Current Quarter GDP`. Click "Compute Dynamic Factor Nowcast".
  - Verify: Real-time GDP Nowcast trend line with upper/lower confidence bands.

---

### Task 6: Group 5 — Pre-Trade Intelligence, Strategy Playbooks & Signals
**Routes:** `/pretrade`, `/strategy-signals`, `/carry-monitor`, `/seasonality`, `/correlations`
- [x] **Step 1: `/pretrade` (Pre-Trade Intelligence Hub)**
  - DOM navigation: `page.goto("http://localhost:8050/pretrade")`.
  - Actions: Asset Class `FX & Rates`, Direction `Long USD vs Short KRW`, Horizon `3M`. Click "Generate Pre-Trade Checklist".
  - Verify: Trade score breakdown, positioning headwinds, liquidity liquidity score, and execution risk score.
- [x] **Step 2: `/strategy-signals` (Quantitative Strategy Signal Engine)**
  - DOM navigation: `page.goto("http://localhost:8050/strategy-signals")`.
  - Actions: Signal Family `Cross-Asset Value, Momentum & Carry`, Universe `Asia EM FX`.
  - Verify: Signal ranking table with Top-3 Longs and Top-3 Shorts.
- [x] **Step 3: `/carry-monitor` (Global Carry-to-Risk Monitor)**
  - DOM navigation: `page.goto("http://localhost:8050/carry-monitor")`.
  - Actions: Metric `3M Implied Carry / 3M Implied Volatility (Carry-to-Vol Ratio)`.
  - Verify: Ranked carry efficiency bar chart and historical carry drawdown plot.
- [x] **Step 4: `/seasonality` (Macro Seasonality Scanner)**
  - DOM navigation: `page.goto("http://localhost:8050/seasonality")`.
  - Actions: Asset `DXY Index`, Window `Monthly (20-Year Historical Average)`. Click "Scan Seasonality".
  - Verify: Monthly return distribution box plots and win-rate heatmap.
- [x] **Step 5: `/correlations` (Dynamic Correlation & Breakdown Radar)**
  - DOM navigation: `page.goto("http://localhost:8050/correlations")`.
  - Actions: Asset Pair `SPX vs USGG10YR`, Rolling Windows `21D, 63D, 252D`.
  - Verify: Rolling correlation chart and regime shift alert indicators.

---

### Task 7: Group 6 — Risk Analytics, Stress Testing & Monte Carlo
**Routes:** `/risk`, `/stress-test`, `/monte-carlo`, `/var-analytics`, `/scenario`
- [x] **Step 1: `/risk` (Portfolio Risk & Factor Decomposition)**
  - DOM navigation: `page.goto("http://localhost:8050/risk")`.
  - Actions: Portfolio `Global Macro Fund A`, Risk Model `Parametric + Historical VaR (99% 1D / 10D)`. Click "Decompose Risk".
  - Verify: Factor risk attribution pie chart and component VaR table.
- [x] **Step 2: `/stress-test` (Historical & Hypothetical Stress Tester)**
  - DOM navigation: `page.goto("http://localhost:8050/stress-test")`.
  - Actions: Preloaded Scenario `2008 GFC`, `2020 COVID Shock`, `2022 Fed Aggressive Tightening (+300bps)`. Click "Run Stress Test".
  - Verify: Stress P&L waterfall chart and portfolio loss summary cards.
- [x] **Step 3: `/monte-carlo` (Multi-Asset Monte Carlo Simulation)**
  - DOM navigation: `page.goto("http://localhost:8050/monte-carlo")`.
  - Actions: Paths `10,000`, Horizon `252 Days`, Copula `Student-t Copula with Tail Dependence`. Click "Run Simulation".
  - Verify: Fan chart of portfolio wealth distribution and Expected Shortfall (CVaR) metric.
- [x] **Step 4: `/var-analytics` (Value-at-Risk & Expected Shortfall Engine)**
  - DOM navigation: `page.goto("http://localhost:8050/var-analytics")`.
  - Actions: Confidence Level `99.0%`, Method `Cornish-Fisher Expansion vs Historical Simulation`.
  - Verify: Return distribution histogram with VaR / ES cutoffs annotated.
- [x] **Step 5: `/scenario` (Custom Scenario Builder & Trade Ranker)**
  - DOM navigation: `page.goto("http://localhost:8050/scenario")`.
  - Actions: Shock `USD +5.0%, US 10Y Yield +50bps, Brent Crude +15%`. Click "Calculate Scenario Rankings".
  - Verify: Trade P&L ranking table and portfolio sensitivity matrix.

---

### Task 8: Group 7 — QuantLib Multi-Asset Pricer, Backtesting & Optimizer
**Routes:** `/quantlib`, `/backtest`, `/portfolio`, `/cta`, `/demark`
- [x] **Step 1: `/quantlib` (QuantLib Multi-Asset Pricing Hub)**
  - DOM navigation: `page.goto("http://localhost:8050/quantlib")`.
  - Actions: Click "Build Curve", "Run Forward Scan", "Options Pricer", "Run Cross-Pair Scan".
  - Verify: 7 Plotly figures, 6 tables display with QuantLib Greeks, zero callback exceptions.
- [x] **Step 2: `/backtest` (QuantLib Multi-Asset Portfolio Backtester)**
  - DOM navigation: `page.goto("http://localhost:8050/backtest")`.
  - Actions: Asset `USDKRW Curncy`, Strategy `FX Gamma Straddle`, Tenor `1W`, Delta `25 Delta`. Click "Run Single Backtest".
  - Verify: Equity curve chart, drawdown plot, monthly P&L table load cleanly.
- [x] **Step 3: `/portfolio` (Portfolio Management & Blotter)**
  - DOM navigation: `page.goto("http://localhost:8050/portfolio")`.
  - Actions: Select `"Global Macro Fund"`, click "Refresh Market Data".
  - Verify: Live blotter table, aggregate Greeks, asset allocation breakdown.
- [x] **Step 4: `/cta` (CTA Momentum & Trend Positioning)**
  - DOM navigation: `page.goto("http://localhost:8050/cta")`.
  - Actions: Click "Refresh Data", select multi-horizon EWMA lookbacks.
  - Verify: CTA positioning bar chart and trend conviction gauges.
- [x] **Step 5: `/demark` (DeMark TD Sequential & Combo Indicator)**
  - DOM navigation: `page.goto("http://localhost:8050/demark")`.
  - Actions: Pair `EURUSD`, click "Refresh Data".
  - Verify: TD Setup (9) & Countdown (13) candlestick annotations.

---

### Task 9: Group 8 — Asia EM, China Flows & Policy Analytics
**Routes:** `/china-flows`, `/asia-fx`, `/krw-liquidity`, `/qdii-premia`, `/csmom`
- [x] **Step 1: `/china-flows` (China Capital Flows & Northbound Monitor)**
  - DOM navigation: `page.goto("http://localhost:8050/china-flows")`.
  - Actions: Date Range `Last 90 Days`, Flow Type `Northbound vs Southbound Stock Connect`.
  - Verify: Cumulative net flow area chart and sector foreign ownership heatmap.
- [x] **Step 2: `/asia-fx` (Asia EM FX & Central Bank Fixings Monitor)**
  - DOM navigation: `page.goto("http://localhost:8050/asia-fx")`.
  - Actions: Currency `USDCNY`, Metric `PBoC Daily Fixing vs Bloomberg Consensus Error (Fixing Bias in bps)`.
  - Verify: Daily fixing bias bar chart and counter-cyclical factor indicator.
- [x] **Step 3: `/krw-liquidity` (KRW FX Swap & KTB Liquidity Monitor)**
  - DOM navigation: `page.goto("http://localhost:8050/krw-liquidity")`.
  - Actions: Tenors `1M, 3M, 6M, 1Y`, Metric `FX Swap Basis Spread (bps)`.
  - Verify: FX swap basis curve and foreign investor KTB bond holdings trend.
- [x] **Step 4: `/qdii-premia` (QDII Fund Premia & Overseas ETF Tracker)**
  - DOM navigation: `page.goto("http://localhost:8050/qdii-premia")`.
  - Actions: ETF Universe `US Tech QDII, Japan Nikkei QDII, Global Dividend QDII`.
  - Verify: Premia/discount vs intraday NAV scatter and historical premia band chart.
- [x] **Step 5: `/csmom` (Cross-Sectional Momentum & Equity Factor Radar)**
  - DOM navigation: `page.goto("http://localhost:8050/csmom")`.
  - Actions: Universe `CSI 300 / MSCI Asia ex-Japan`, Lookback `12M - 1M Skip`. Click "Run Momentum Ranking".
  - Verify: Decile long-short spread return plot and factor exposure bar chart.

---

### Task 10: Group 9 — Commodities, Bubble Dynamics & Multi-Agent Quant Mind
**Routes:** `/commodity`, `/bubble-risk`, `/tagents`, `/data-analysis`, `/marfa`
- [x] **Step 1: `/commodity` (Commodity Complex & Energy Term Structure)**
  - DOM navigation: `page.goto("http://localhost:8050/commodity")`.
  - Actions: Commodity `WTI Crude Oil & Brent`, View `Futures Term Structure (1M to 36M Forward Curve)`.
  - Verify: Futures curve slope (backwardation / contango) and roll yield chart.
- [x] **Step 2: `/bubble-risk` (LPPLS Macro Bubble & Turning Point Detector)**
  - DOM navigation: `page.goto("http://localhost:8050/bubble-risk")`.
  - Actions: Asset `SPX Index` or `Bitcoin`, Model `Log-Periodic Power Law Singularity (LPPLS)`. Click "Fit Bubble Detector".
  - Verify: Fitted bubble oscillation trace and crash hazard probability timeline.
- [x] **Step 3: `/tagents` (T-Agents Multi-Agent Quant Mind)**
  - DOM navigation: `page.goto("http://localhost:8050/tagents")`.
  - Actions: Topic `"Global Stagflation Risk & Asian Currency Devaluation"`, Provider `DeepSeek / GPT-4o`. Click "Trigger Multi-Agent Debate".
  - Verify: Agent conversation stream (Bull PM, Bear Risk Officer, Quant Arbitrageur) with structured debate consensus.
- [x] **Step 4: `/data-analysis` (Data Analysis & Exploratory Workspace)**
  - DOM navigation: `page.goto("http://localhost:8050/data-analysis")`.
  - Actions: Load dataset, inspect summary statistics table and correlation plot.
  - Verify: Clean table rendering and export capabilities.
- [x] **Step 5: `/marfa` (BNP MARFA Macro Regime & Multi-Asset Allocation)**
  - DOM navigation: `page.goto("http://localhost:8050/marfa")`.
  - Actions: Scenario `Late Cycle $\to$ Stagflation Transition`. Click "Compute Optimal Asset Weights".
  - Verify: Dynamic asset allocation pie chart and historical regime transition graph.

---

### Task 11: Group 10 — AI Quant Intelligence, Research Vault & Document Parser
**Routes:** `/ai-command`, `/kronos`, `/llm`, `/ai-reference`, `/quantamental`, `/obsidian`, `/pdf-parser`
- [x] **Step 1: `/ai-command` (AI Command Center & Desk Dispatcher)**
  - DOM navigation: `page.goto("http://localhost:8050/ai-command")`.
  - Actions: Select Provider `deepseek-r1` or `gpt-4o`, Query: `"Analyze the impact of US 10Y yields breaking 4.50% on Asia EM FX carry trades"`. Click "Execute AI Query".
  - Verify: Real-time market context injected via DAO, streaming markdown output with trade recommendations.
- [x] **Step 2: `/kronos` (AI Time-Series & Foundation Model Forecasts)**
  - DOM navigation: `page.goto("http://localhost:8050/kronos")`.
  - Actions:
    - Amazon Chronos-Bolt Base: Asset `USDJPY`, Horizon `30 Days`. Click "Generate AI Forecast". Verify 10%, 25%, 50%, 75%, 90% quantile cones.
    - Nixtla AutoARIMA / AutoETS: Verify 80% and 95% statistical prediction bounds.
  - Verify: Shaded quantile forecast plots render with 0 errors.
- [x] **Step 3: `/llm` (LLM Macro Assistant)**
  - DOM navigation: `page.goto("http://localhost:8050/llm")`.
  - Actions: Type conversational query: `"Summarize the latest PBoC liquidity injections and CNH forward point trajectory"`. Click "Send".
  - Verify: Conversational response bubble renders cleanly with cited market data.
- [x] **Step 4: `/ai-reference` (AI Reference Library & Quant Repository)**
  - DOM navigation: `page.goto("http://localhost:8050/ai-reference")`.
  - Actions: Search topic `QuantLib Yield Curve Bootstrapping` or `SVI Volatility Model`. Click "View Methodology".
  - Verify: Mathematical LaTeX formulas and syntax-highlighted code snippets.
- [x] **Step 5: `/quantamental` (Quantamental Engine & NLP Sentiment Breakdown)**
  - DOM navigation: `page.goto("http://localhost:8050/quantamental")`.
  - Actions: Universe `US Mega-Cap Tech`. Click "Compute NLP Sentiment Scores".
  - Verify: Sentiment z-score breakdown and keyword trend cloud render.
- [x] **Step 6: `/obsidian` (Obsidian Macro Strategy Vault Exporter)**
  - DOM navigation: `page.goto("http://localhost:8050/obsidian")`.
  - Actions: Select Date `Today`, Category `Macro Strategy Notes`. Click "Sync Vault Notes".
  - Verify: Markdown note previewer and tag graph render cleanly.
- [x] **Step 7: `/pdf-parser` (Document to Markdown & Table OCR Parser)**
  - DOM navigation: `page.goto("http://localhost:8050/pdf-parser")`.
  - Actions: Upload or select sample sell-side macro research PDF. Click "Parse Document to Markdown".
  - Verify: Extracted markdown text, OCR data tables, and chart figures render with export button.

---

### Task 12: Anti-Regression Check-Back & Final Quality Certification
- [x] **Step 1: Execute Mandatory Check-Back Re-Verification**
  - Navigate back to interdependent core tabs:
    - `page.goto("/quantlib")` $\to$ Verify 7 plots, 6 tables.
    - `page.goto("/pretrade")` $\to$ Verify positioning & playbook tabs.
    - `page.goto("/rates-rv")` $\to$ Verify USD 3M scan.
    - `page.goto("/backtest")` $\to$ Verify single backtest P&L.
    - `page.goto("/database")` $\to$ Verify DAO health tables.
    - `page.goto("/fxvol")` $\to$ Verify vol surface.
    - `page.goto("/macro-scoring")` $\to$ Verify 20-economy leaderboard.
  - Assert: 100% of check-back tabs return `PASS` with 0 console errors.
- [x] **Step 2: Compile Final UAT & Macro Panel Audit Report**
  - Compile markdown report containing:
    1. Testing Executive Summary (48 tabs tested, 100% pass rate).
    2. Tab-by-Tab Audit Matrix with exact inputs and actions.
    3. Discovered issues and applied code fixes.
    4. DAO on-demand ingestion audit.
    5. Architectural compliance confirmation (0 prohibited imports).

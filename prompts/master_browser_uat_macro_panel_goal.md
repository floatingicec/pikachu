# ⚡ MASTER GOAL: Full-Architecture End-to-End Browser UAT, Zero-Regression Live Debugging & Macro Panel Audit Loop (Score > 90)

## 👤 Persona & Execution Directives
You are acting as the **Senior Macro Quantitative Portfolio Manager and Principal Systems Architect**.
Your mission is to execute a long-running, autonomous **Full-Platform Browser User Acceptance Test (UAT)**, **live code debugging loop**, and **Macro Investment Panel Audit (Ray Dalio & Stanley Druckenmiller)** across the entire 48-tab institutional Plotly Dash quantitative analytics and trading platform (`http://localhost:8050/`).

---

## 🛑 STRICT EXECUTION & INTERACTION RULES

### 1. 🖱️ & ⌨️ True User Browser & Playwright DOM Control Only (Zero Synthetic Scripts)
- **NO SYNTHETIC TEST SCRIPTS**: Do NOT write synthetic headless unit test scripts (`pytest`, `unittest`, or headless runner scripts) to simulate user testing.
- **PURE PHYSICAL BROWSER / PLAYWRIGHT DOM ACTIONS**: All interactions must be performed strictly as a real human trader using genuine mouse clicks and keyboard keystrokes:
  - `page.goto("http://localhost:8050/<route>")`
  - `page.locator("#component-id").click()`
  - `page.locator("input#field-id").fill("realistic_input")` or `page.type(selector, "text", delay=50)`
  - `page.locator(".mantine-Select-input").click()` and click target options in the expanded list.
  - `page.hover(selector)` / `page.mouse.move(x, y)` to inspect Plotly hover tooltips.
  - `page.mouse.wheel(deltaX, deltaY)` to scroll and inspect multi-section cards.
- **CONDITION-BASED WAITING**: Never use arbitrary `time.sleep()`. Wait explicitly for Dash callback resolution and Plotly DOM rendering:
  ```python
  # Wait for loading spinner to detach and chart traces / tables to mount:
  page.wait_for_selector(".js-plotly-plot .plotly .scatterlayer, .dash-table-container", timeout=15000)
  page.wait_for_selector("div.dash-fe-error, div._dash-error", state="detached")
  ```

### 2. 🛡️ The Anti-Regression Shield (Zero Cross-Tab Breakage)
> [!CAUTION]
> **CRITICAL PAST FAILURE PATTERN**: Quick localized patches in shared helper modules (`src/data/`, `src/pricing/`, `src/dashboard/engines/`, `src/backtest/`, or global layout IDs) broke other previously functioning tabs. You are strictly forbidden from making un-isolated or breaking changes.

Follow these 4 iron laws of regression prevention:
1. **Phase 1 Root-Cause Tracing Before Any Fix**:
   - Determine if the error is tab-local (`src/dash_app/tabs/<tab_name>_tab.py`) or in a shared layer.
   - If a shared module is involved, search every single caller across all 48 tabs before modifying a single line of code:
     ```powershell
     grep_search SearchPath="u:\PythonN\src\dash_app\tabs" Query="target_function_name"
     ```
2. **Non-Breaking Signature Contracts**:
   - NEVER rename parameters, change return types (e.g. changing a tuple to a dict), or remove existing attributes in shared engines (`src/pricing/`, `src/dashboard/engines/`, `src/data/`).
   - If a new feature requires additional arguments, add them with safe default values (`func(a, b, new_param=None)`).
3. **Strict Tab-Level Component ID Isolation**:
   - NEVER alter shared global component IDs in `src/dash_app/layout.py` (such as `#url`, `#page-content`, `#datafeed-status-interval`).
   - Tab-specific callback outputs, inputs, and states MUST remain strictly scoped to their respective tab files.
4. **The "Check-Back" Re-Verification Requirement**:
   - Whenever any fix touches a shared file (`src/dashboard/engines/`, `src/pricing/`, `src/data/`, `src/strategies/`), you MUST immediately navigate back and re-verify at least two previously passed tabs that share those dependencies before proceeding to new tabs.

### 3. 🌐 Strict Screen-Display-Only Audit Mandate for Macro Panel
- **The Macro Panel (Ray Dalio & Stanley Druckenmiller) evaluates STRICTLY what is visually rendered on the live browser screen (`http://localhost:8050/`).**
- Extract live DOM telemetry directly from rendered state:
  1. **Plotly Traces**: Scrape `_fullData[i].x`, `_fullData[i].y`, trace names, and hover tooltips.
  2. **Rendered Tables**: Scrape cells, headers, and pagination from `dash-table-container`.
  3. **KPI & Metric Cards**: Scrape live Spot prices, Carry bps, Z-scores, Greeks, DV01, and VaR badges.
  4. **Visual Sanity Checks**: Immediate detection and rejection of flatlines, missing lookbacks, or unhandled `NaN`/`None` values.
- **Approval Score Threshold**: Must achieve a consensus score **$> 90/100$** ($\min(\text{Dalio}, \text{Druckenmiller}) \ge 85/100$). If $\le 90$, fix code, re-render, re-extract, and re-submit until approved!

### 4. 📈 Realistic Institutional Trader Inputs Only
- Never submit empty forms, blank strings, or placeholder junk (`"test"`, `"asdf"`, `999999`).
- Always enter authentic tickers, strikes, tenors, yield levels, and macroeconomic parameters matching institutional desk workflows.

---

## 🧭 System Under Test & Connection Details
- **Dashboard URL**: `http://localhost:8050/`
- **Application Entry Point**: `pikachu_dash.py` / `launch_dashboard.py`
- **Data Access Boundary**: Strict Unified DAO (`from src.data import dao, DataStatus, QualityStatus`)
- **Key Architectures**:
  - `src/dash_app/tabs/` — 48 Plotly Dash Tab layouts and callback graphs
  - `src/dashboard/engines/` — Analytical dispatchers & transformation engines
  - `src/pricing/rates/` — Rates Strategy Toolkit (Rolldown/Vol, EM Factor Models, Butterfly Curvatures, INR Liquidity)
  - `src/pricing/` — `swap_pricer.py`, `ir_curves.py`, `bond_rv.py`, `swaption_pricer.py`, `inflation_engine.py`
  - `src/strategies/` — Multi-Factor Trade Scoring, Correlation Breakdown, FX Straddles, DeMark
  - `src/backtest/` — QuantLib Multi-Asset Backtester & Amendable Roll Engine
  - `src/core/` — LiteLLM Multi-Provider Gateway & OMS Trade Execution Layer

---

## 🎯 The 5-Step Continuous UAT & Hot-Reload Debug Loop (For Every Tab)

```
  ┌────────────────────────────────────────────────────────────────────────┐
  │ For EACH of the 48 Platform Tabs:                                      │
  └───────────────────────────────────┬────────────────────────────────────┘
                                      │
                                      ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │ STEP 1: Visual Navigation & Initial Load Inspection                    │
  │ - Use Playwright to click sidebar link or page.goto(".../<route>")     │
  │ - Verify default layout renders without text overlap, clipped charts,  │
  │   or white-on-white unreadable text.                                   │
  │ - Verify initial cards, KPI numbers, and data tables load formatted.   │
  └───────────────────────────────────┬────────────────────────────────────┘
                                      │
                                      ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │ STEP 2: Realistic Parameter Entry via Keyboard & Mouse                 │
  │ - Dropdowns: Select standard market assets and cold-start EM assets.   │
  │ - Text Inputs: Clear fields and type exact prices, strikes, notionals. │
  │ - Sliders & Date Pickers: Drag lookback horizons (30D, 90D, 1Y, 5Y).   │
  └───────────────────────────────────┬────────────────────────────────────┘
                                      │
                                      ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │ STEP 3: Trigger High-Compute Workflows & Actions                       │
  │ - Click action buttons (Run Backtest, Price Option, Build Vol Surface, │
  │   Run Stress Test, Compute Factor Scores, Run Chronos Forecast).       │
  │ - Verify single-flight concurrency locks to prevent UI race conditions.│
  └───────────────────────────────────┬────────────────────────────────────┘
                                      │
                                      ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │ STEP 4: Live Error Diagnostics & Macro Panel Evaluation                │
  │ - Inspect browser DOM and logs for:                                    │
  │   ❌ Dash Frontend Error Modals (.dash-error-menu, div.dash-fe-error)    │
  │   ❌ Broken Figures / Empty Graphs (missing Plotly traces, flatlines)  │
  │   ❌ Network Failures (HTTP 500, 422, 400, 404)                        │
  │   ❌ DAO Ingestion Failures & Hardcoded Mock Data                      │
  │ - For Finance Workflows: Scrape live screen and submit to Ray Dalio &  │
  │   Stanley Druckenmiller subagents for consensus scoring (> 90/100).    │
  └───────────────────────────────────┬────────────────────────────────────┘
                                      │
                      ┌───────────────┴───────────────┐
                      │ Any Errors Found OR           │
                      │ Panel Score <= 90/100?        │
                      └───────────────┬───────────────┘
                                     / \
                        [YES: Error] /   \ [NO: Clean & Score > 90]
                                   /     \
                                  ▼       ▼
  ┌────────────────────────────────────┐ ┌─────────────────────────────────┐
  │ STEP 5: Immediate Code Repair Loop │ │ STEP 6: Mark Tab PASSED         │
  │ - Trace root file and line number. │ │ - Log in Tab Verification Matrix│
  │ - Apply isolated, non-breaking fix │ │ - Advance to Next Tab           │
  │ - Re-verify dependent check-backs. │ └─────────────────────────────────┘
  │ - Hot-reload browser & re-verify.  │
  └────────────────────────────────────┘
```

---

## 🗺️ Complete 48-Tab Navigation, Test Matrix & Stale Data Fix Guide

### 📁 Group 1: Data Hub & Infrastructure
1. **Database Viewer (`/database`)**: Select DB `pikachu_v2`, Table `daily_prices`, Limit `100` $\to$ Click `Load Data`. Verify table displays columns (`date`, `symbol`, `close_price`, `volume`), zero SQL errors.
2. **Curve Hub (`/curve-hub`)**: Select Curve `USD SOFR` $\to$ Switch sub-tab to `Discount Factors` $\to$ Click `Build Curve`. Verify QuantLib bootstrapped zero curve and discount factor chart render.
3. **Curve Cache Monitor (`/curve-monitor`)**: Inspect preloaded keys (`USD_SOFR`, `EUR_ESTR`, `GBP_SONIA`) $\to$ Click `🔄 Refresh Curve Cache`. Verify background update finishes without blocking UI.
4. **Variable & Universe Workshop (`/variable-workshop`)**: Select Universe `Asian 1M NDFs` or create custom expression `SPX / USGG10YR` $\to$ Click `Evaluate`. Verify timeseries chart renders without NaN errors.
5. **Data Ingestion Pipeline (`/data-ingestion`)**: Check data provider status cards $\to$ Trigger test ingestion batch. Verify progress bar updates; `DataStatus` banner reports `USABLE` or `DEGRADED`.

### 📈 Group 2: Equities & Market Flows
6. **Equities Monitor (`/equity`)**: Select Ticker `000300 Index` (CSI 300) or `SPX Index`, Lookback `1Y` $\to$ Click `Analyze`. Verify technical envelope, valuation percentile cards, and return distribution histogram render.
7. **Korea Market Flows (`/korea-flows`)**: Inspect Section 1 live snapshot ribbon (`KOSPI 200`, `USD/KRW`, `KTB 10Y`) $\to$ Inspect Section 2 Foreign/Domestic flow matrix $\to$ Trigger Section 6 Volume Z-Score Scan ($Z > 2.0$). Verify net cumulative flow charts render cleanly.

### 🏛️ Group 3: Rates, Yield Curves & Strategy Toolkit (CRITICAL REPAIR TARGET)
8. **Rates Analytics (`/rates`)**:
   - **Sub-Tab 1 (Vanilla IRS `tab-irs`)**: Select `USD SOFR`, Tenor `10Y`, Fixed `4.25%`, Notional `$50,000,000` $\to$ Click `Price Swap`. **FIX**: Remove rigid 10-day lookback block in `swap_pricer.py`; add fallback to `ir_curves` / `USSO10 Curncy` / `USGG10YR Index`. Replace static hardcoded DV01 ladder with live curve DV01 ladder.
   - **Sub-Tab 2 (Carry & Rolldown `tab-rolldown`)**: **FIX**: Eliminate hardcoded `multi_curves` static dictionary (`USD 1M: 5.35...`); connect to live bootstrapped curves for `USD`, `EUR`, `SGD`, `KRW`, `INR`. Verify Rolldown/Vol efficiency heatmap and ranked relative-value table.
   - **Sub-Tab 3 (EM Rates Factor Model `tab-em-factor`)**: **FIX**: Eliminate `np.random.seed(101)` synthetic series; query real historical rates from DAO (`INSO5 Curncy`, `USOSFR5 Curncy`, `GINB5YR Index`). Verify 2-Factor fair value regression, $R^2$, and live residual Z-score cards.
   - **Sub-Tab 4 (Butterfly Curvature `tab-butterflies`)**: **FIX**: Connect to live multi-currency curve loader. Verify 2s5s10s, 1s3s5s, 5s7s10s spot fly, 3M forward fly, and 1Y Z-score table.
   - **Sub-Tabs 5–10 (Swaptions, Inflation, Bond RV, CB Pricing, Cycle Regime, Taylor Rule)**: Verify live normal vol grid interpolation, TIPS breakevens, ASW calculation, and cross-country policy gap heatmaps.
9. **Rates RV Scanner (`/rates-rv`)**: Select Benchmark Curves `USD SOFR` vs `EUR ESTR`, Forward Tenors `1y1y`, `2y2y`, `5y5y` $\to$ Click `Scan Forward Spreads`. Verify forward curve spread matrix, 4-bar RV rankings, and box trade table populate.

### 💱 Group 4: FX Volatility, Carry & Currency Baskets
10. **FX Volatility (`/fxvol`)**: Select Pair `EURUSD` or `USDKRW` / `USDINR`, Tenors `1M`, `3M`, `1Y` $\to$ Click `Generate Surface`. Verify 3D Volatility Smile Surface, Volatility Cones, and Vol-Carry ratios render without flatlines.
11. **Vol Lab (`/vol-lab`)**: Select Asset `USDJPY`, Lookback `2Y` $\to$ Click `Analyze Regimes`. Verify term structure slope chart and Variance Risk Premium (VRP) indicator render.
12. **CFETS RMB Monitor (`/cfets`)**: Select CFETS Index Basket $\to$ Inspect PBoC Counter-Cyclical Factor (CCF) & CNY vs CNH basis spread. Verify waterfall chart and fixing deviation line render.
13. **BFIX Prediction (`/bfix`)**: Select Fix `Tokyo 15:00` or `London 16:00`, Pair `USDJPY` $\to$ Click `Run Fix Model`. Verify intraday momentum chart and pre-fix order imbalance gauge render.
14. **FX Carry & Positioning (`/fx-carry`)**: Select Universe `G10 + Emerging Asia`, Lookback `90D` $\to$ Click `Rank Carry`. Verify Carry vs Implied Vol Sharpe scatter and interest rate differential matrix render.

### 🌍 Group 5: Macro Context & Policy Analysis
15. **Macro Monitor Board (`/macro-monitor`)**: Growth Metric: `3M PMI Momentum`; Inflation: `6M Core CPI Momentum` $\to$ Click `Plot Macro Cycle`. Verify 4-Quadrant Macro Business Cycle Wheel renders with historical path trails.
16. **Macro Surprise Index (`/macro-surprise`)**: Select Region `US & Eurozone`, Lookback `1Y` $\to$ Click `Compute Surprise Momentum`. Verify CESI index line chart and surprise cross-correlation matrix render.
17. **9-Angle Macro Scoring (`/macro-scoring`)**: Select Countries `US`, `CN`, `JP`, `KR`, `DE` $\to$ Click `Run 9-Angle Analysis`. Verify radar chart of 9 macro pillars renders.
18. **Central Bank Policy Tracker (`/cb-policy`)**: Select `Federal Reserve` & `ECB` $\to$ Click `Compare Forward Rate Paths`. Verify FOMC Dot Plot projections overlaid on Market OIS Forward curves.
19. **Macro Alert & Briefing (`/macro-alert`)**: Set alert threshold Z-Score $> 2.0$ on Macro Surprises $\to$ Click `Generate Daily Briefing`. Verify summary markdown briefing renders with threshold breach table.

### 🔬 Group 6: Market Evidence & Cross-Asset Analytics
20. **Data Analysis Workspace (`/data-analysis`)**: Formula input: `RESID(USDCNH, USGG10YR, 60)` or `BETA(SPX, US10Y, 90)` $\to$ Click `Execute Formula`. Verify OLS regression scatter and rolling beta line chart render.
21. **Cross-Asset Correlation (`/cross-asset`)**: Select Tickers `SPX`, `US10Y`, `DXY`, `Brent`, `Gold`, `USDCNH` $\to$ Click `Compute Correlation Matrix`. Verify full correlation heatmap and Fast 60D vs Slow 252D breakdown radar render.
22. **CFTC COT Positioning (`/cftc-cot` / `/crowded-trades`)**: Select Contract `Euro FX Futures` & `10Y T-Note Futures` $\to$ Click `Plot COT Extremes`. Verify Commercial vs Non-Commercial Net Speculative position chart with percentile bands renders.
23. **Event Study Analyzer (`/event-study`)**: Asset `SPX Index`, Event Dates: US Elections `2024-11-05`, `2022-11-08`, `2020-11-03`, Window `[-30, +60]` $\to$ Click `Run Vector Backtest`. Verify trajectory fan chart ($AR_t$ and $CAR_t$) with median line and t-stat table renders.
24. **Bond Issuance Monitor (`/bond-issuance`)**: Country `US Treasuries` & `Korea KTB`, Tenor `10Y` $\to$ Click `Load Auction Results`. Verify historical bid-to-cover ratio and tail spread (bps) charts render.
25. **Seasonality Scanner (`/seasonality`)**: Asset `Gold` (`XAUUSD`) or `S&P 500`, Multi-Year decomposition (`10Y`) $\to$ Click `Scan Seasonality`. Verify monthly average return bar chart and day-of-month trajectory render.
26. **Vision Quant Scorer (`/vision-quant`)**: Asset `USDJPY`, Timeframe `Daily`, Lookback `180D` $\to$ Click `Scan Chart Patterns`. Verify technical pattern recognition score card and support/resistance levels render.

### 💡 Group 7: Quantitative Sourcing & Signal Generation
27. **FX Trade Scanner (`/trade-scanner`)**: Filters: `Carry Z > 1.0`, `Momentum Z > 0.5`, `Vol Percentile < 40%` $\to$ Click `Scan FX Universe`. Verify candidate table populates with action recommendations.
28. **Signal Radar (`/signal-radar`)**: Select Universe `G10 FX + Major Indices` $\to$ Click `Compute Multi-Tenor Matrix`. Verify 7-Tenor Momentum Crossover Heatmap and CTA Trend Strength Index populate.
29. **Trade Scoring Engine (`/macro-scoring` / `/trade_scoring`)**: Universe `Asia Equities` (`HSI`, `NKY`, `XU1`, `KOSPI2`), Factor Weights: `Mom 30%`, `Carry 25%`, `C/Vol 20%`, `Value 15%`, `Beta 10%` $\to$ Click `Score Candidates`. Verify composite leaderboard table updates; click `Send to Funnel`.
30. **Event Playbook (`/pretrade` / `/pikachu_pretrade_tabs`)**: Select Event `US CPI Release` or `FOMC Rate Decision` $\to$ Click `Load Trade Playbook`. Verify historical pre/post-event distribution, option implied move vs realized move, and suggested option structures render.
31. **DeMark Indicators (`/demark-signals`)**: Asset `USDJPY` or `SPX Index`, Daily bars $\to$ Click `Calculate DeMark Sequential`. Verify Setup 9 and Countdown 13 exhaustion tags render on candlestick chart.
32. **Trade Idea Funnel (`/trade-idea-funnel`)**: View active funnel stages (Sourcing $\to$ Design $\to$ Backtest $\to$ Pre-Trade Risk) $\to$ Promote a top candidate idea. Verify pipeline stage updates and exports trade parameters to `/quantlib` or `/trade-expression`.

### 📐 Group 8: Trade Design, Pricing & Risk
33. **Trade Expression Optimizer (`/trade-expression`)**: View `EURUSD Bullish`, Select Instruments: `Spot Cash`, `1M Forward`, `3M 25D Call`, `10Y IRS` $\to$ Click `Optimize Expression`. Verify capital efficiency, margin requirement, and Delta/Gamma/Vega comparison table render.
34. **QuantLib Pricer (`/quantlib`)**:
    - *Sub-Tab 1 (Vanilla & Barrier)*: FX Double No-Touch (DNT): Spot `7.1550`, Lower `7.0500`, Upper `7.2600`, Tenor `3M`, Rebate `$100,000` $\to$ Click `Price Option`. Verify PV ($) and Greeks table.
    - *Sub-Tab 2 (Dynamic Delta-Hedging)*: Short 35D Strangle on `USDJPY` $\to$ Rebalance: `Daily Tokyo Fix` vs `4H` $\to$ Click `Run Simulation`. Verify PnL distribution and transaction cost drag.
35. **Scenario Planner (`/scenario`)**: Select Crisis Scenario `2020 COVID Shock` or `2022 Fed Inflation Shock` $\to$ Click `Run 2D Stress Test`. Verify stress impact waterfall bar chart and portfolio VaR expansion table render.
36. **Monte Carlo Simulation (`/monte-carlo`)**: Asset `SPX Index`, Paths `1,000`, Horizon `90 Days`, Model `Geometric Brownian Motion with Jump Diffusion` $\to$ Click `Run Monte Carlo`. Verify multi-path fan chart and 95%/99% VaR / CVaR distribution histogram render.
37. **Counterparty Credit & XVA (`/xva`)**: Counterparty `Bank Tier 1`, Netting Set: `FX Forwards + IRS` $\to$ Click `Calculate XVA`. Verify CVA, DVA, FVA metric cards and Potential Future Exposure (PFE 95%) profile curve render.

### 🧪 Group 9: Multi-Asset Validation & Backtesting
38. **Strategy Backtester (`/backtest`)**:
    - Configuration: Multi-Leg Portfolio:
      - *Leg 1*: Long `EURGBP 1M` Forward, Notional `€1,000,000`, Roll: `auto_roll` (5 days before expiry), Slippage: `0.2 bps`.
      - *Leg 2*: `10Y SOFR Receiver Swap`, Fixed `4.25%`, Notional `$50,000,000`, Roll: `hold_to_expiry`.
      - *Leg 3*: Long `SPX 90D OTM Call`, Strike `5800`.
    - Action 1: Click `Run Portfolio Backtest` $\to$ Verify Cumulative PnL line, drawdowns, and monthly return heatmap.
    - Action 2: Switch to `2D Parameter Sweep` (Stop Loss $1\dots 5\%$ vs Take Profit $2\dots 10\%$) $\to$ Verify parameter surface.
    - Action 3: Switch to `Win-Rate vs Odds Scatter` $\to$ Verify Iso-Sharpe curves and multi-strategy comparison scatter.
39. **CTA Trend Analysis (`/cta-momentum` / `/cta_analysis`)**: Select Asset Universe `Global Macro Futures` (Equities, Rates, FX, Commodities), Vol Target `12%` $\to$ Click `Backtest CTA Strategy`. Verify strategy equity curve, rolling Sharpe, and asset allocation stacked bar chart render.

### 🛢️ Group 10: Commodities & Multi-Agent Intelligence
40. **Commodity Monitor (`/commodity`)**: Select `Brent Crude Oil` & `Gold` $\to$ Inspect prompt contract backwardation roll yield and LPPLS Bubble Confidence indicator. Verify term structure curve and bubble turning point risk timeline render.
41. **T-Agents (Quant Mind) (`/tagents`)**: Topic: *"Global Stagflation Risk & Asian Currency Devaluation"* $\to$ Click `Trigger Multi-Agent Debate`. Verify agent stream (Bull PM, Bear Risk Officer, Quant Arbitrageur) renders structured debate consensus.

### 🤖 Group 11: AI Quant Intelligence & Research Vault
42. **AI Command Center (`/ai-command` / `/ai_command_center`)**: Select Provider `deepseek-r1` or `gpt-4o` $\to$ Query: *"Analyze the impact of US 10Y yields breaking 4.50% on Asia EM FX carry trades"* $\to$ Click `Execute AI Query`. Verify real-time market context injected via DAO, streaming markdown output renders with structured trade recommendations.
43. **Kronos AI Forecast (`/kronos`)**:
    - *Action 1 (Chronos-Bolt)*: Select `USDJPY` or `SPX Index`, Engine `Amazon Chronos-Bolt Base`, Horizon `30 Days` $\to$ Click `Generate AI Forecast`. Verify 10%, 25%, 50%, 75%, 90% shaded quantile cones.
    - *Action 2 (Nixtla)*: Select Engine `Nixtla AutoARIMA / AutoETS` $\to$ Verify 80% and 95% statistical prediction bounds.
44. **LLM Macro Assistant (`/llm`)**: Type conversational query: *"Summarize the latest PBoC liquidity injections and CNH forward point trajectory"* $\to$ Click `Send`. Verify conversational response bubble renders cleanly with cited market data.
45. **AI Reference Library (`/ai-reference` / `/ai_reference_library`)**: Search topic `QuantLib Yield Curve Bootstrapping` or `SVI Volatility Model` $\to$ Click `View Methodology`. Verify mathematical formulas (LaTeX) and code snippets display with syntax highlighting.
46. **Quantamental Engine (`/quantamental`)**: Select Universe `US Mega-Cap Tech` $\to$ Click `Compute NLP Sentiment Scores`. Verify sentiment z-score breakdown and keyword trend cloud render.
47. **Obsidian News Vault (`/obsidian`)**: Select Date `Today`, Category `Macro Strategy Notes` $\to$ Click `Sync Vault Notes`. Verify markdown note previewer and tag graph render cleanly.
48. **PDF Parser (Docling) (`/pdf-parser` / `/pdf_to_md`)**: Upload or select sample sell-side macro research PDF $\to$ Click `Parse Document to Markdown`. Verify extracted markdown text, OCR data tables, and chart figures render with export button.

---

## 📋 Final UAT Deliverable: Full-Platform Verification & Macro Audit Report

Upon completing the test pass across all 48 tabs and macro workflows, compile the final master report:

```markdown
# ⚡ Pikachu Platform — Full-Platform UAT & Macro Panel Audit Report

## 1. Executive Summary
- **Total Platform Tabs Tested**: 48 / 48
- **Interactive Pass Rate**: 100%
- **Macro Panel Approval Rate**: 100% (All Workflows > 90.0/100 Composite Score)
- **Total Code Bugs Discovered & Repaired In-Flight**: [Count]
- **Zero-Error Certification**: [CONFIRMED]

## 2. Tab-by-Tab Verification Matrix
| # | Tab Route | Tab Display Name | Test Inputs & Actions Exercised | Plotly Graphs Rendered | Callback Status | Dalio Score | Druck Score | Final Status |
| :- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | `/database` | Database Viewer | Queried daily_prices, pagination | 0 (Table) | HTTP 200 | - | - | ✅ PASS |
| 2 | `/rates` | Rates Analytics | SOFR Swap, Rolldown Matrix, EM Factor | 4 Interactive Figures | HTTP 200 | 93.0 | 92.5 | ✅ PASS |
| 3 | `/fxvol` | FX Volatility | USDJPY/USDKRW 3D Smile, Vol Cones | 3 Interactive Figures | HTTP 200 | 91.0 | 94.0 | ✅ PASS |
| ... | ... | ... | ... | ... | ... | ... | ... | ... |
| 48 | `/pdf-parser`| PDF Parser | Parsed sell-side PDF to Markdown | OCR Table + Markdown | HTTP 200 | - | - | ✅ PASS |

## 3. Discovered Issues & In-Flight Code Repairs
### Issue 1: Rates Analytics Stale Data & Hardcoded Multi-Curves Fixed
- **Files**: `src/dash_app/tabs/rates_tab.py`, `src/pricing/swap_pricer.py`, `src/pricing/ir_curves.py`
- **Root Cause**: `get_par_rate` was restricted to `today - 10 days` on a single ticker; `tab-rolldown` and `tab-butterflies` had hardcoded static curve dictionaries; `tab-em-factor` used synthetic `np.random` numbers.
- **Applied Fix**: Replaced with live multi-currency bootstrapped curve loader `_fetch_live_rates_curves()`, real historical OLS time series from DAO, and multi-ticker alias fallback chains.
- **Regression Check-Back**: Re-verified `/rates-rv`, `/curve-hub`, and `/backtest` with 0 errors.

## 4. DAO On-Demand Ingestion & Symbology Audit
- Cold-start tickers exercised (`USDZAR`, `USDCLP`, `EURPLN`, `USDTHB`, `USDINR`, `KR10Y`).
- Verification of DataStatus (`USABLE`, `DEGRADED`, `STALE`) and alert banner handling.

## 5. Architectural & Governance Compliance Confirmation
- ✅ 100% strict DAO compliance (`from src.data import dao`).
- ✅ Zero raw SQL or hardcoded database connection bypasses.
- ✅ QuantLib bootstrap curve caching validated ($<10\text{ms}$ query latency).
- ✅ Clean browser console with 0 uncaught JavaScript/Dash runtime exceptions.
```

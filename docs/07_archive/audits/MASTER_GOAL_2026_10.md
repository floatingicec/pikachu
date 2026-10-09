# 🎯 MASTER GOAL: Authentic Real-User Browser Automation, Deep DOM Examination & Institutional Financial Sanity Audit

## Institutional Standards (V2.0.0)
- **Compliance**: All components must pass the 4 Mandatory Audit Gates.
- **TDD (Test-Driven Development)**: Mandatory; every fix must have a reproducing test.
- **Path Portability**: Use 'PROJECT_ROOT' and 'pathlib'. No hardcoded absolute paths.
- **Circuit Breakers**: Mandatory for all DAO calls to prevent UI cascades.
- **Ticker Registry**: All assets resolved via 'src/core/dao/registry.py'.

---

## 📌 Executive Directive & Anti-Evasion Mandate

You are acting as the **Lead Exploration Orchestrator & Principal Quantitative Auditor**. Your SOLE OBJECTIVE in this run is to **DISCOVER, AUDIT, REPRODUCE, and CATALOG** all technical bugs, UI rendering defects, financial data anomalies, and institutional utility gaps across all 51 dashboard routes / 48 functional tabs strictly by interacting with the UI on `http://127.0.0.1:8050/` through authentic automated mouse and keyboard controls.

```
🛑 STRICT ANTI-EVASION IRON RULES (VIOLATION = AUDIT DISQUALIFICATION)

1. ZERO PURE-BACKEND SCRIPT SHORTCUTS:
   • You are STRICTLY FORBIDDEN from creating standalone Python scripts that import backend classes
     directly in memory (e.g. `from src.pricing... import ql_rates`) to "certify" the platform.
   • All discovery, mathematical verification, and data sanity audits MUST be observed from the 
     ACTUALLY RENDERED DOM on `http://127.0.0.1:8050/` after real browser interactions.

2. ZERO SUPERFICIAL PAGE-LOAD SCANNING:
   • Navigating to a URL (`page.goto`) and merely checking if the page loads or counting HTML tags 
     (`.js-plotly-plot`, `table`) WITHOUT multi-step interactive workflows is STRICTLY FORBIDDEN.
   • Every tab must be tested through genuine, stateful, multi-step user workflows (select dropdown 
     options, type domain-valid tickers/parameters, adjust sliders, click execution buttons, wait for network/render).

3. ZERO BLIND/MOCK TYPING:
   • You are STRICTLY FORBIDDEN from typing generic dummy strings (e.g. blindly typing "USD" into numeric, 
     date, or lookback fields). Every control must receive realistic, domain-valid inputs from the 
     Realistic Domain Input Matrix.

4. ZERO HARDCODED / PRE-FABRICATED AUDIT PASSES:
   • You are STRICTLY FORBIDDEN from hardcoding `{"total_bugs_found": 0, "status": "PASS"}` in reports.
   • Every finding in `audit_discovery_report.json` and `discovery_walkthrough.md` must be dynamically 
     generated with exact DOM selectors, user interaction sequences, console/server logs, and rendered values.
```

---

## 🏛️ The 8-Expert Institutional Auditor Council Framework

Every tab and interactive view must be audited through the domain standards and critical lens of the 8 institutional experts:

| # | Council Expert Persona | Core Domain Scope | Mandatory UI & Financial Sanity Verification |
|---|---|---|---|
| 1 | **FX Portfolio Manager** | CIP Arbitrage, Forward Points, Vol Smiles (SABR/SVI), Fixings | • Volatility smile curves must be convex and positive ($V > 0$).<br>• CIP forward points must not produce cross-currency arbitrage.<br>• BFIX and PBOC fixing models must ingest live currency feeds. |
| 2 | **Rates Outright PM** | SOFR/€STR/TONA OIS Zero Curves, DV01 Scaling, Monotonicity | • Discount factors must satisfy $0 < D(t_2) \le D(t_1) \le 1.0$.<br>• DV01 must be scaled to institutional standard ($10,000 / \text{bp}$).<br>• Day-count conventions (ACT/360, ACT/365) must be clearly stated. |
| 3 | **Rates Relative Value (RV) PM** | 2s5s10s & 5s10s30s Flies, Swap Spreads, Slope Roll-down Bias | • Butterfly spreads and box spreads must display roll-down slope adjustments.<br>• Z-score rankings must isolate structural curvature from carry slope.<br>• Weightings must reflect DV01-neutral weights. |
| 4 | **Commodity PM** | Futures Term Structure, Contango/Backwardation, Roll Yields | • Futures curves must correctly classify Contango vs Backwardation.<br>• Roll yield attribution (%/month, annualized) and convenience yield must be calculated.<br>• CFTC COT positioning must show standard deviation $\sigma$-z-scores. |
| 5 | **Fundamental Equity L/S PM** | China Connect Flows, KRX Foreign Flows, Volume Microstructure | • Northbound/Southbound flows must populate with genuine time-series.<br>• Foreign vs Retail net buying must display moving averages.<br>• No mock placeholder alerts ("governed dataset unavailable"). |
| 6 | **Quant Equity Neutral PM** | Factor Neutrality, DeMark Sequential/Combo, Vision Quant AI | • TD Setup (1–9) and TD Countdown (1–13) bars must be mathematically valid.<br>• Factor exposures must assert $|\text{Net Beta}| \le 0.05$.<br>• Feature matrices must be point-in-time without future lookahead. |
| 7 | **Ray Dalio (Macro Machine)** | 4-Quadrant Regimes, Real vs Nominal Yields, All-Weather Parity | • Growth vs Inflation quadrant mapping must update dynamically on economic releases.<br>• Real yields = Nominal Yield - Breakeven Inflation (Fisher parity).<br>• Cross-asset correlation matrices must handle multi-calendar alignment. |
| 8 | **Bob Prince (Risk Parity)** | Equal Risk Contribution (ERC), SA-CCR / XVA, Stress Robustness | • ERC weights must satisfy $RC_i = RC_j = 1/N$.<br>• Basel III SA-CCR must calculate EAD and capital charge from positions without crashing.<br>• Monte Carlo VaR / CVaR must satisfy $\text{CVaR}_{99} \ge \text{VaR}_{99} \ge \text{VaR}_{95}$. |

---

## 📋 Comprehensive 4-Step Interactive Browser Audit Protocol

For **EVERY SINGLE ROUTE** (51 routes), execute this exact 4-step sequence using Playwright:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP 1: AUTHENTIC USER WORKFLOW EXECUTION                                              │
│ • Navigate to route via page.goto() or sidebar link clicks.                            │
│ • Identify interactive controls (dropdowns, text inputs, number steppers, sliders).    │
│ • For dropdowns: Click to open (.mantine-Select-root / react-select), select specific  │
│   options via keyboard (ArrowDown + Enter) or pointer click on option element.         │
│ • For text/number inputs: Focus via click, select all (Ctrl+A / Backspace), and type   │
│   realistic domain inputs with typing delay (delay=30ms).                              │
│ • For action buttons: Hover and dispatch physical click on primary triggers            │
│   ("Run Analysis", "Price Swap", "Calculate Parity", "Run RV Scan", "Execute Backtest")│
│ • Wait for loaders (.mantine-Loader-root, .dash-spinner) to resolve (timeout: 15s).    │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP 2: LIVE DOM, NETWORK & SERVER HEALTH CAPTURE                                      │
│ • Check DOM for unhandled Dash fatal error modals (.dash-fe-error, ._dash-error).      │
│ • Listen to browser console: Capture all [error] and [pageerror] events.               │
│ • Monitor background server stderr log (_codex_dash.err.log / server stderr): Capture  │
│   uncaught Python callback exceptions (KeyError, TypeError, ValueError, ZeroDivision). │
│ • Check for warning banners (.mantine-Alert-root, .alert-warning): Check if the UI is   │
│   gracefully degrading or reporting unbridged data feeds ("DAO unavailable").          │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP 3: FINANCIAL DATA SANITY & PLOTLY TRACE INSPECTION                                │
│ • Inspect Plotly graphs (.js-plotly-plot): Verify container dimensions (>200x200).     │
│ • Inspect Plotly JavaScript chart data via DOM attribute/eval:                         │
│   Verify gd.data.length > 0, trace x/y arrays are non-empty, and contain no NaN/null.  │
│ • Inspect data tables (.dash-table-container, table, .mantine-Table-root):             │
│   Assert rows count > 0, cells (td) contain populated, formatted text (bps, %, $).     │
│ • Reject flatlined charts, unscaled floats (e.g. 0.005 instead of 50bps), and frozen   │
│   series from 1970/2000 epoch timestamps.                                              │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP 4: PARAMETER STRESS & EDGE BOUNDARY TESTING                                       │
│ • Enter edge-case inputs (e.g. 0 lookback, negative rate shift, inverted date range).  │
│ • Click calculate: Assert that the UI renders a clean diagnostic alert (dmc.Alert)     │
│   and DOES NOT crash with a red Dash popup (.dash-fe-error count == 0).                │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🎯 Realistic Domain Inputs & Interaction Matrix per Tab Group

Every tab must be audited with domain-specific inputs:

| Group & Routes | Target Controls & Selectors | Real User Action & Parameter Sequence | Expected DOM & Data Verification |
| :--- | :--- | :--- | :--- |
| **Group 1: Data Hub**<br>`/database`<br>`/curve-hub`<br>`/curve-monitor`<br>`/variable-workshop`<br>`/data-ingestion` | Table dropdowns, Curve family selects, DatePickers, Sync buttons | 1. Select `curves_ir` in database dropdown.<br>2. Select `USD_SOFR` curve family.<br>3. Pick date range `2024-01-01` to `2024-12-31`.<br>4. Click "Inspect Cache" / "Refresh". | • Tables display non-empty rows (`td > 0`).<br>• Curve plots render zero-rates & discount factors without NaN.<br>• Ingestion status displays active feeds. |
| **Group 2: Equities & Flows**<br>`/equity`<br>`/korea-flows` | Ticker inputs, EDB view switches, Flow type radios | 1. Type `SPX Index` and `005930 KS` into ticker autocomplete.<br>2. Switch EDB view to "Stock Connect Flows".<br>3. Click "Refresh Korea Flows". | • Candlestick / volume charts have active SVG paths.<br>• Foreign vs Retail net buy cumulative flow line rendered.<br>• Alerts report accurate dataset status. |
| **Group 3: Rates Analytics**<br>`/rates`<br>`/rates-rv`<br>`/cb-policy`<br>`/bond-issuance` | Curve pair selects, Tenor sliders, Fly switches, "Run RV Scan" button | 1. Select `USD SOFR` vs `EUR ESTR`.<br>2. Toggle `2s5s10s Butterfly`.<br>3. Type Lookback = `90` into `#rrv-lookback-input`.<br>4. Click `#rrv-scan-btn` ("Run RV Scan"). | • RV table populates with $\ge 20$ rows.<br>• Z-score includes roll-down slope adjustment.<br>• Shift sliders update par/forward plots dynamically. |
| **Group 4: FX Vol & Carry**<br>`/fxvol`<br>`/vol-lab`<br>`/cfets`<br>`/bfix`<br>`/fx-carry` | Pair selects (`USDJPY`, `EURUSD`, `USDCNH`), Strike sliders, "Calculate Parity" | 1. Select `USDJPY` and `1M / 3M / 1Y` tenors.<br>2. Drag delta slider from `25D Put` to `25D Call`.<br>3. Click "Calculate Parity" on `/bfix`. | • 3D Vol surface & 2D smile curves render without arbitrage kinks.<br>• CFETS tracking error table renders non-zero metrics.<br>• Carry rank table loads G10 & EM pairs. |
| **Group 5: Macro & Policy**<br>`/macro-monitor`<br>`/macro-surprise`<br>`/macro-scoring`<br>`/macro-alert` | Central Bank selects (`FED`, `ECB`, `BOJ`), Taylor Rule steppers | 1. Select `FED` and adjust Inflation Target = `2.0%`, Neutral Rate = `1.0%`.<br>2. Select `Core CPI` and `Non-Farm Payrolls` filters.<br>3. Click "Update Scorecard". | • Policy rate gap radar charts render active traces.<br>• Surprise momentum time series populated.<br>• Macro alerts display formatted timestamps. |
| **Group 6: Market Evidence**<br>`/data-analysis`<br>`/cross-asset`<br>`/event-study`<br>`/seasonality`<br>`/vision-quant` | Multi-asset selects, Event window sliders, "Load Analysis" button | 1. Select `[SPX, US10Y, DXY, CL1 Comdty]`.<br>2. Select Event = "FOMC Rate Hike Cycle".<br>3. Set Event window = `[-10d, +20d]`.<br>4. Click "Compute Relative Value" / "Run Event Study". | • Correlation heatmap renders colored cells.<br>• Cumulative abnormal return (CAR) fan chart active.<br>• Seasonality matrix displays 12 monthly columns. |
| **Group 7: Sourcing & Funnel**<br>`/trade-scanner`<br>`/signal-radar`<br>`/pretrade`<br>`/funnel`<br>`/demark` | Asset class filters, Z-score sliders, Signal checkboxes | 1. Set Z-Score threshold = `1.5`.<br>2. Filter by `G10 FX` and `EM Rates`.<br>3. Inspect Idea Funnel stage cards. | • Signal radar gauges display current score.<br>• DeMark charts show 9 Setup & 13 Countdown markers.<br>• Pre-trade risk checklist updates on asset switch. |
| **Group 8: Pricing & Derivatives**<br>`/trade-expression`<br>`/quantlib`<br>`/scenario`<br>`/monte-carlo`<br>`/xva` | Expression view radios, Notional inputs, Strike inputs, "Price Swap" / "Run MC" | 1. On `/trade-expression`: Select "Bullish", target = `160.0`, click "Evaluate Expressions".<br>2. On `/quantlib`: Enter Notional `$10M`, Strike `ATM`, click "Price Swap".<br>3. On `/monte-carlo`: Set paths = `10,000`, click "Run Simulation". | • Expression table compares Spot vs Fwd vs Call Spread.<br>• QuantLib outputs Delta, Gamma, Vega, Theta, PV.<br>• MC histogram renders with VaR 95/99% badges.<br>• SA-CCR table displays EAD & Capital Charge. |
| **Group 9: Backtesting & CTA**<br>`/backtest`<br>`/commodity`<br>`/cta`<br>`/quantamental`<br>`/tagents` | Strategy selects, Slippage steppers, "Run Backtest", Basket compares | 1. Select strategy `usdkrw_vol_carry`.<br>2. Set Slippage = `1.0 bp`, Capital = `$100,000`.<br>3. Click "Run Backtest".<br>4. Inspect Commodity Futures Curve structure. | • Cumulative equity curve & Drawdown plot render.<br>• 4-Way PnL attribution table displayed (`Spot + Carry + Curve + Slippage`).<br>• Commodity term structure shows contango/backwardation. |
| **Group 10: AI Lab & Research**<br>`/ai-command`<br>`/llm-profiles`<br>`/llm`<br>`/ai-reference`<br>`/kronos`<br>`/obsidian`<br>`/modelling` | Model dropdowns, Query textareas, Valuation parameter inputs | 1. On `/modelling`: Change Growth Rate $g = 5.0\%$, Discount Rate $r = 9.0\%$, click "Calculate Valuation".<br>2. On `/llm`: Switch model profile in dropdown.<br>3. On `/obsidian`: Click sync/search vault. | • 3-Stage DCF chart updates Net Market Cap & ROIC.<br>• LLM profiles display active badges.<br>• Markdown responses render properly. |

---

## 💥 Defect Classification Taxonomy

Every defect found during the authentic UI traversal must be categorized into the 6 institutional defect classes:

1. **`[CRASH_UNCAUGHT_EXCEPTION]`**: A button click or parameter change triggers an unhandled Python exception, displaying a red `.dash-fe-error` modal or dumping a traceback in server stderr.
2. **`[DATA_EMPTY_OR_MISMATCH]`**: A chart or table renders blank, shows `NaN`, or displays "Dataset unavailable" / "Data access result is not usable" due to broken DAO queries or missing symbol aliases.
3. **`[DATA_FINANCIAL_INSANITY]`**: Outputs violate core financial axioms (negative option prices, negative discount factors, non-convex vol smiles, inverted probabilities, or unscaled basis points).
4. **`[RESULT_UNUSABLE_OR_TRIVIAL]`**: Outputs lack institutional decision utility (e.g. raw butterfly spreads without roll-down carry adjustment, backtests without slippage, or raw floats without units).
5. **`[MATH_NUMERICAL_SINGULARITY]`**: Optimization engines fail to converge, covariance matrices are not positive semi-definite, or QuantLib throws solver exceptions.
6. **`[SERIALIZATION_FAIL]`**: Callback fails because a non-JSON serializable object (e.g. raw `pandas.Timestamp`, `QuantLib.Date`, or `numpy.ndarray`) was passed into Dash component properties.

---

## 📊 Required Deliverable Artifacts

Upon completing the comprehensive browser traversal, you must produce two primary deliverables:

### 1. `audit_discovery_report.json`
Must contain structured records for all identified bugs:
```json
[
  {
    "route": "/rates-rv",
    "tab_name": "Rates Relative Value Scanner",
    "defect_type": "RESULT_UNUSABLE_OR_TRIVIAL",
    "objecting_expert": "Rates Relative Value (RV) PM",
    "severity": "HIGH",
    "user_interaction": {
      "action": "Typed lookback=90 into #rrv-lookback-input and clicked #rrv-scan-btn",
      "selector": "#rrv-scan-btn",
      "inputs_tested": {"lookback": 90, "curve_family": "USD_SOFR"}
    },
    "symptom": "Butterfly spread Z-scores rank nominal curvature without slope roll-down carry adjustment.",
    "server_error_traceback": null,
    "browser_console_error": null,
    "affected_files": [
      "src/dashboard/engines/rates_rv_engine.py",
      "src/dash_app/tabs/rates_rv_scanner_tab.py"
    ],
    "financial_impact": "Trader cannot distinguish between genuine curve mispricing and slope steepness roll-down."
  }
]
```

### 2. `discovery_walkthrough.md`
A comprehensive, human-readable audit walkthrough report containing:
1. **Executive Audit Summary**: Total routes traversed, total interactive workflows executed, total defects discovered by severity (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`).
2. **8-Expert Council Verdict Ledger**: Tab-by-tab breakdown with domain critique from each of the 8 institutional experts.
3. **Trace & DOM Validation Proofs**: Exact details of Plotly traces inspected, table rows counted, and callback timings.
4. **Defect Catalog & Root-Cause Analysis**: Specific files, code locations, and failure mechanisms for every defect found.
5. **Actionable Remediation Roadmap**: Prioritized engineering plan to address data feed bridges, callback error boundaries, and mathematical engines.

---

## 📋 Lead Orchestrator Execution Checklist

- [ ] **Phase 0: Environment & Server Health**
  - Verify background Dash server is active on `http://127.0.0.1:8050/`.
  - Initialize Chromium browser with 1600x1000 viewport and attach console/pageerror listeners.
  - Tail `_codex_dash.err.log` / server stderr to catch Python exceptions in real time.
- [ ] **Phase 1: Stateful Multi-Step UI Traversal**
  - Execute domain-specific user workflows across all 11 tab groups (51 routes).
  - Interact with every key input, select option, stepper, and action trigger.
  - Inspect Plotly chart data arrays (`gd.data.length > 0`) and data table rows.
- [ ] **Phase 2: Council Defect Classification**
  - Evaluate rendered outputs against the 8-Expert Council domain criteria.
  - Classify every issue into the 6 defect archetypes with exact reproduction steps.
- [x] **Phase 3: Final Catalog & Deliverables Generation**
  - Export dynamically populated `audit_discovery_report.json`.
  - Generate comprehensive `discovery_walkthrough.md`.
- [x] **Phase 4: Autonomous Multi-Agent Remediation & Verification (October 2026)**
  - Remediate P0 Financial Sanity issues (Gatheral SVI no-arbitrage bounds, Euler marginal VaR decomposition).
  - Remediate P1 Benchmark Discrepancies (QuantLib duration-weighted butterfly spreads, ISDA discounted annuity swap DV01, KRX daily clearing bulletin foreign flow reconciliation, Core PCE macro cycle calibration).
  - Remediate P2 Usability & Completeness (immediate visual rendering on mount across all 30 empty tabs, Fama-French multi-factor beta attribution and turnover metrics in backtesting).
  - Pass 100% of automated regression tests in `tests/test_audit_remediation.py` and verify HTTP 200 with rendered UI components across all 51 routes.



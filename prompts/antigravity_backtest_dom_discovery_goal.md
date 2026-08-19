# 🎯 MASTER GOAL FOR ANTIGRAVITY: Direct DOM Browser Control & Exhaustive Issue Discovery for the Backtesting Suite (`/backtest`)

## 📌 Executive Objective
You are acting as the **Principal QA Automation Engineer & Quantitative Systems Diagnostician** in **Antigravity**.
Your sole mission is to execute a **100% Direct DOM Browser Traversal** on the Pikachu Backtesting Suite (`http://localhost:8050/backtest`), systematically test every control, strategy, parameter combination, and boundary condition, and generate an **Exhaustive Bug & Vulnerability Diagnostic Audit Report (`docs/backtest_issue_audit.md` & `audit_backtest.json`)**.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ 🚨 IRON DIRECTIVE: DIAGNOSTIC & ISSUE DISCOVERY PASS ONLY                              │
│ • DO NOT modify or patch any production source code during this mission.               │
│ • You MUST interact with http://localhost:8050/backtest strictly via Playwright       │
│   DOM automation (mouse clicks, keyboard typing, dropdown selecting, DOM scraping).    │
│ • Terminal Python scripts alone are strictly prohibited as proof of UI testing.        │
│ • Capture and catalog every crash modal (.dash-fe-error), blank Plotly figure,         │
│   missing table, console error, slow callback (>1s), and financial/math anomaly.       │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🗺️ Execution Roadmap

```mermaid
graph TD
    Start([1. Verify Dashboard Server at :8050]) --> Launch[2. Launch Playwright Headless Browser Session]
    Launch --> Suite1[3. Test Journey 1: FX Gamma Single Backtests & Tenor Variations]
    Suite1 --> Suite2[4. Test Journey 2: 9 Cross-Asset Strategy Templates]
    Suite2 --> Suite3[5. Test Journey 3: Quick Frequency Matrix Comparison]
    Suite3 --> Suite4[6. Test Journey 4: Custom Multi-Strategy Basket Management]
    Suite4 --> Suite5[7. Test Journey 5: Vectorized vs Event-Driven Mode Fidelity]
    Suite5 --> Suite6[8. Test Journey 6: Boundary, Negative & Edge Case Stressing]
    Suite6 --> Consolidate[9. Extract Logs from dash_stderr.log & Consolidate audit_backtest.json]
    Consolidate --> Report[10. Generate Master Diagnostic Report: docs/backtest_issue_audit.md]
    Report --> Done([Goal Achieved])
```

---

## 🖱️ Detailed DOM Test Matrix (The 6 Inspection Journeys)

For every journey, write and execute a standalone Playwright script (e.g. `scripts/audit_backtest_dom.py`) that opens Chromium, navigates to `http://localhost:8050/backtest`, performs the DOM actions, and captures the exact DOM state.

---

### 🔹 Journey 1: Single Strategy Backtest (FX Gamma Straddle & Tenors)
1. **DOM Actions to Execute**:
   - Navigate to `http://localhost:8050/backtest`.
   - Set `#bt-symbol` = `USDKRW Curncy` (and test `EURUSD Curncy`, `USDJPY Curncy`).
   - Set Dates: Start `#bt-start` = 90 days ago, End `#bt-end` = today.
   - Set `#bt-strategy` = `⚡ FX Gamma Straddle (Delta-Hedged Options)`.
   - Iterate across Tenors: `1W`, `2W`, `1M`, `3M`, `6M`, `1Y`, `10D`, `45D`.
   - Iterate across Delta Targets: `0.25`, `0.50`, `0.10`, `0.35`.
   - Iterate across Hedging Frequencies: `Daily at Tokyo Fix`, `4h_intraday`, `2h_intraday`, `1h_intraday`, `London Fix`, `NY Close`, `no_hedge`.
   - Iterate across Roll Policies: `Weekly on Friday`, `Hold to Expiration`, `Constant Maturity`.
   - Iterate across Directions: `Short Straddle`, `Long Straddle`.
   - Click `#bt-run-btn` (`🚀 Run Single Backtest`).
2. **DOM Diagnostic Checks**:
   - [ ] Does `#bt-main-content .alert-success` appear within 2000ms?
   - [ ] Are all 10 metric cards populated with non-zero, non-NaN values? (Check Total Return, Sharpe, Sortino, Max Drawdown, Win Rate, Profit Factor, Total Trades).
   - [ ] Does `#bt-main-content .js-plotly-plot` render with bounding box `height > 300px`?
   - [ ] Does `#bt-main-content .dash-table-container tbody tr` have rendered rows with valid dates, trade sides, and PnL values?
   - [ ] Are there any unhandled `.dash-fe-error` modals in the DOM?

---

### 🔹 Journey 2: Cross-Asset Strategy Template Matrix
1. **DOM Actions to Execute**:
   - For each of the remaining 9 strategy templates in `#bt-strategy`:
     1. `📈 G10 Policy Decoupling (cross_fx_vecm)`
     2. `🏛️ US Treasury Curve Steepener (global_rates_pca)`
     3. `🌏 Asian EM FX Carry & NDF Arbitrage (krw_flow)`
     4. `✨ Real Assets & Inflation Hedge (momentum)`
     5. `🛢️ Commodity Backwardation Roll (breakout)`
     6. `🛡️ Equity Tail-Risk & Volatility Skew (vol_risk)`
     7. `📊 Macro Regime & Political Cycles Tracker (mean_reversion)`
     8. `🔬 Asian Microstructure & Foreign Flow Imbalance (sma_crossover)`
     9. `RSI Trend Oscillator (rsi_oscillator)`
   - Verify that `#bt-dynamic-params` renders the correct input controls for that strategy.
   - Enter default and customized numeric values into dynamic inputs.
   - Click `#bt-run-btn` and record response time and DOM output.
2. **DOM Diagnostic Checks**:
   - [ ] Does every strategy run without crashing the Dash callback?
   - [ ] Do multi-asset strategies (like VECM or Rates PCA) handle missing secondary legs gracefully?
   - [ ] Check console error logs and backend stack traces in `dash_stderr.log`.

---

### 🔹 Journey 3: Quick Frequency Matrix Comparison
1. **DOM Actions to Execute**:
   - Select `USDKRW Curncy` + `fx_opt_straddle`.
   - Click `#bt-quick-freq-compare-btn` (`⚡ Compare All Frequencies`).
   - Check `#bt-basket-display`: Verify all 7 frequency variants appear as badges.
   - Click `#bt-run-compare-btn` (`🚀 Run Multi-Strategy Comparison`).
2. **DOM Diagnostic Checks**:
   - [ ] Does `#bt-main-content` render the Comparative Performance Scorecard table?
   - [ ] Do all 7 variants display in the table with Sharpe, Sortino, Return, and Drawdowns?
   - [ ] Do the 2 comparative Plotly charts (Cumulative Returns & Drawdowns) render with 7 distinct colored traces?
   - [ ] Check if any strategy in the basket failed silently or caused missing traces.

---

### 🔹 Journey 4: Custom Multi-Strategy Basket Management
1. **DOM Actions to Execute**:
   - Click `#bt-clear-basket-btn` $\to$ Confirm `#bt-basket-display` is cleared.
   - Configure Strategy 1 (`momentum`) $\to$ Click `#bt-add-basket-btn` (`➕ Add to Basket`).
   - Configure Strategy 2 (`mean_reversion`) $\to$ Click `#bt-add-basket-btn`.
   - Configure Strategy 3 (`vol_risk`) $\to$ Click `#bt-add-basket-btn`.
   - Click `#bt-run-compare-btn`.
2. **DOM Diagnostic Checks**:
   - [ ] Does the basket store preserve all 3 strategies with their respective parameter dictionaries?
   - [ ] Does the scorecard accurately compare all 3 custom strategies?

---

### 🔹 Journey 5: Engine Mode Comparison (Vectorized vs Event-Driven)
1. **DOM Actions to Execute**:
   - Select `#bt-mode` = `Vectorized (Fast)` $\to$ Click `#bt-run-btn`. Record execution time and metrics.
   - Select `#bt-mode` = `Event-Driven (Detailed)` $\to$ Click `#bt-run-btn`. Record execution time and metrics.
2. **DOM Diagnostic Checks**:
   - [ ] Are return metrics mathematically consistent between both modes?
   - [ ] Does Event-Driven mode generate discrete, realistic trade fill timestamps in the ledger?

---

### 🔹 Journey 6: Boundary, Negative & Stress Edge Cases
1. **DOM Actions to Execute**:
   - **Invalid Date Range**: Set Start Date = Today, End Date = 90 days ago $\to$ Click `#bt-run-btn`.
   - **Zero / Negative Capital**: Set `#bt-capital` = `0` or `-50000` $\to$ Click `#bt-run-btn`.
   - **Extreme Commission**: Set `#bt-comm` = `1000` bps $\to$ Click `#bt-run-btn`.
   - **Extreme Window**: Set SMA/RSI lookback = `5000` on a 90-day chart $\to$ Click `#bt-run-btn`.
   - **Invalid / Delisted Symbol**: Type an unknown ticker $\to$ Click `#bt-run-btn`.
2. **DOM Diagnostic Checks**:
   - [ ] Does the UI render a graceful `dbc.Alert(..., color="warning")` diagnostic banner?
   - [ ] Does the UI ever crash with an unhandled red modal (`.dash-fe-error`)?
   - [ ] Does the backend log unhandled `IndexError`, `ValueError`, or `ZeroDivisionError` in `dash_stderr.log`?

---

## 📊 Final Deliverables: Bug Catalog & Diagnostic Report

Upon completing all 6 DOM test journeys, consolidate all findings into:

### 1. `audit_backtest.json` (Machine-Readable Defect Ledger)
```json
[
  {
    "id": "BT-001",
    "journey": "Journey 2: Cross-Asset Template",
    "strategy": "cross_fx_vecm",
    "dom_trigger": "#bt-run-btn click",
    "error_type": "CRASH_UNCAUGHT_EXCEPTION | DATA_EMPTY | BLANK_PLOT | MATH_ANOMALY",
    "symptom": "Exact UI symptom observed in DOM",
    "dom_state": {
      "has_error_modal": true,
      "plot_rendered": false,
      "console_errors": ["..."]
    },
    "stack_trace": "Python traceback from dash_stderr.log",
    "root_cause": "Detailed root-cause analysis",
    "severity": "CRITICAL | HIGH | MEDIUM | LOW",
    "independent": true
  }
]
```

### 2. `docs/backtest_issue_audit.md` (Human-Readable Diagnostic Report)
A comprehensive markdown report featuring:
- **Executive Health Score**: Overall pass/fail percentage across all 6 test journeys.
- **Defect Inventory Table**: Ranked by severity and independence (Root-Cause vs Downstream Symptom).
- **DOM & Visual Glitches**: Detailed list of broken layouts, blank charts, unformatted tables, or slow callbacks (>1s).
- **Financial & Mathematical Discrepancies**: Any calculation anomalies (NaN Sharpe, impossible returns, broken trade ledger entries).
- **Prioritized Action Plan**: Clear step-by-step roadmap for future remediation.

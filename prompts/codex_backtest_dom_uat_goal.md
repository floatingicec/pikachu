# 🎯 MASTER GOAL: Direct DOM Browser Control, Exhaustive UAT & Interactive User Guide for the Backtesting Suite (`/backtest`)

## 📌 Executive Objective
You are acting as the **Lead QA Automation Engineer & Quantitative Trading Instructor**.
Your mission is to perform an exhaustive, **Direct DOM Browser UAT (User Acceptance Testing) and Debugging Suite** on the Pikachu Backtesting Module (`http://localhost:8050/backtest`), fix every bug discovered, and generate a **Crystal-Clear, Step-by-Step User Guide (`docs/backtest_user_guide.md`)** so a new user can immediately understand and master the entire backtesting system.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ 🚨 ABSOLUTE DIRECTIVE: ZERO BYPASSING THE DOM                                          │
│ • You MUST interact with http://localhost:8050/backtest strictly via Playwright       │
│   DOM automation (mouse clicks, keyboard typing, selecting dropdowns, scrolling).      │
│ • Terminal Python scripts alone are strictly prohibited as proof of UI testing.        │
│ • For every single user workflow, you must capture live DOM snapshots, verify charts   │
│   render (.js-plotly-plot), check tables (.dash-table-container), and ensure 0 errors. │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🗺️ The 4-Phase UAT & Remediation Lifecycle

```mermaid
graph TD
    Start([1. Start Dashboard Server]) --> Phase1[Phase 1: Direct DOM User Acceptance Traversal]
    Phase1 --> Workflows[Execute All 6 Core Backtest User Workflows via DOM]
    Workflows --> BugCheck{Any UI crashes, blank plots or bad math?}
    BugCheck -- Yes --> TDDLoop[Phase 2: Superpowers TDD Repair & Dual DOM Re-Verify]
    TDDLoop --> Workflows
    BugCheck -- No --> FinancialAudit[Phase 3: Backtest Financial & Metric Rigor Audit]
    FinancialAudit -- Audit Issues --> TDDLoop
    FinancialAudit -- Certified Pass --> UserGuide[Phase 4: Generate Interactive User Guide & Walkthrough]
    UserGuide --> Done([Goal Achieved])
```

---

## 🖱️ PHASE 1: Direct DOM Traversal of All Backtest Workflows

You must write and execute automated Playwright scripts that control the live browser DOM at `http://localhost:8050/backtest` across these **6 mandatory user journeys**:

### 🔹 Journey 1: Single Strategy Backtest (FX Gamma Straddle)
1. **DOM Actions**:
   - Navigate to `http://localhost:8050/backtest`.
   - Select Ticker `#bt-symbol`: `USDKRW Curncy` (or `EURUSD Curncy`).
   - Set Dates: Start `#bt-start` = 90 days ago, End `#bt-end` = today.
   - Select Strategy `#bt-strategy`: `⚡ FX Gamma Straddle (Delta-Hedged Options)`.
   - In `#bt-dynamic-params`:
     - Select Tenor `1W`, Delta `25 Delta (0.25)`, Hedge Freq `Daily at Tokyo Fix`, Roll `Weekly on Friday`, Direction `Short Straddle`.
   - Set Capital `#bt-capital`: `100000`, Commission `#bt-comm`: `2`.
   - Click `#bt-run-btn` (`🚀 Run Single Backtest`).
2. **DOM Assertions**:
   - `#bt-main-content .alert-success` appears with compute time in ms.
   - 10 Metric Cards render valid numbers (Total Return %, Sharpe, Sortino, Max Drawdown %, Total Trades > 0).
   - Plotly chart `#bt-main-content .js-plotly-plot` renders with height > 400px.
   - Trade Execution Ledger `#bt-main-content .dash-table-container tbody tr` contains trade rows.

### 🔹 Journey 2: Cross-Asset Strategy Matrix
1. **DOM Actions**:
   - Loop through all other 9 strategy templates via `#bt-strategy`:
     - `📈 G10 Policy Decoupling (cross_fx_vecm)`
     - `🏛️ US Treasury Curve Steepener (global_rates_pca)`
     - `🌏 Asian EM FX Carry & NDF Arbitrage (krw_flow)`
     - `✨ Real Assets & Inflation Hedge (momentum)`
     - `🛢️ Commodity Backwardation Roll (breakout)`
     - `🛡️ Equity Tail-Risk & Skew (vol_risk)`
     - `📊 Macro Regime Tracker (mean_reversion)`
     - `🔬 Asian Microstructure Imbalance (sma_crossover)`
     - `RSI Trend Oscillator (rsi_oscillator)`
   - For each strategy: verify dynamic parameter inputs render correctly, fill realistic values, and click `#bt-run-btn`.
2. **DOM Assertions**:
   - Confirm each strategy completes without throwing `.dash-fe-error` modals.

### 🔹 Journey 3: Quick Frequency Matrix Comparison
1. **DOM Actions**:
   - Select `USDKRW Curncy` + `fx_opt_straddle`.
   - Click `#bt-quick-freq-compare-btn` (`⚡ Compare All Frequencies`).
   - Verify `#bt-basket-display` populates with 7 frequency variants (Tokyo Fix, 4h, 2h, 1h, London Fix, NY Close, Unhedged).
   - Click `#bt-run-compare-btn` (`🚀 Run Multi-Strategy Comparison`).
2. **DOM Assertions**:
   - Confirm Comparative Scorecard table renders all 7 variants.
   - Confirm 2 overlaid comparative Plotly figures (Cumulative Returns & Drawdowns) render with distinct colored traces.

### 🔹 Journey 4: Custom Multi-Strategy Basket Management
1. **DOM Actions**:
   - Click `#bt-clear-basket-btn` $\to$ Confirm `#bt-basket-display` is cleared.
   - Configure Strategy A (`momentum`) $\to$ Click `#bt-add-basket-btn` (`➕ Add to Basket`).
   - Configure Strategy B (`mean_reversion`) $\to$ Click `#bt-add-basket-btn`.
   - Click `#bt-run-compare-btn`.
2. **DOM Assertions**:
   - Scorecard renders side-by-side metrics comparing Momentum vs Mean Reversion.

### 🔹 Journey 5: Engine Mode Comparison (Vectorized vs Event-Driven)
1. **DOM Actions**:
   - Toggle `#bt-mode` between `Vectorized (Fast)` and `Event-Driven (Detailed)`.
   - Execute backtests under both modes.
2. **DOM Assertions**:
   - Both modes complete cleanly, verifying trade ledger fidelity in event-driven mode.

### 🔹 Journey 6: Boundary & Negative Testing
1. **DOM Actions**:
   - Test empty date range (Start date > End date).
   - Test 0 initial capital, negative commission, or extreme lookback windows.
2. **DOM Assertions**:
   - Verify the UI renders graceful `dbc.Alert(..., color="warning")` diagnostic banners rather than crashing or throwing unhandled red modals (`.dash-fe-error`).

---

## 🛠️ PHASE 2: Superpowers TDD Remediation Loop (When a Bug is Found)

If any DOM step above produces an error, blank chart, crash modal, or NaN value:
1. **`superpowers:systematic-debugging`**:
   - Capture DOM inputs, UI state, and stack trace from `dash_stderr.log`. Trace error to `src/dash_app/tabs/backtest_tab.py`, `src/backtest/engine.py`, or `src/backtest/data.py`.
2. **`superpowers:test-driven-development`**:
   - Write a unit test in `tests/test_backtest_ui_flow.py` reproducing the exact failure case.
   - Fix the root cause with minimal blast radius, ensuring JSON serializability.
   - Wrap callbacks with defensive `try-except` error boundaries returning `dbc.Alert`.
3. **`superpowers:verification-before-completion`**:
   - Run `pytest tests/test_backtest_ui_flow.py`.
   - **Mandatory Playwright DOM Re-Verification**: Re-run the browser automation script to prove the UI button now executes cleanly with live chart/table rendered in the DOM.

---

## 🔬 PHASE 3: Backtest Financial & Metric Rigor Audit

Before writing the user guide, verify that the calculations on the screen make institutional financial sense:
- [ ] **Zero Look-Ahead Bias**: Ensure signals at bar $T$ only use data up to $T$, and trade executions occur at $T+1$ open or $T$ close fixing.
- [ ] **Realistic Sharpe & Drawdowns**: Annualized returns, Sharpe, and Sortino ratios use proper annualization factors ($\sqrt{252}$).
- [ ] **Trade Ledger Realism**: Ensure trade entries/exits match the equity curve delta, with realistic commission deductions (bps).
- [ ] **Overlaid Comparison Consistency**: Multi-strategy comparison traces align on the exact same date index without synthetic shifts.

---

## 📖 PHASE 4: Generate the Comprehensive Backtest User Guide (`docs/backtest_user_guide.md`)

Because the user does not know how to use the backtesting suite, write a master user manual saved to `docs/backtest_user_guide.md`. The guide must include:

1. **Dashboard Architecture & Visual Layout**:
   - Explanation of the 3 panels: Strategy Configuration, Multi-Strategy Basket, and Results Viewport.
2. **Complete Parameter Reference**:
   - Plain-English explanations of every dropdown, slider, and text box (Tenors, Delta Targets, Tokyo/London/NY Hedging Frequencies, Roll Policies, Vectorized vs Event-Driven modes).
3. **Top 5 Institutional Recipe Workflows (Step-by-Step Tutorials)**:
   - *Recipe 1*: How to backtest an FX Volatility Gamma Harvest (USDKRW 1W Straddle with Tokyo Fix Delta Hedge).
   - *Recipe 2*: How to run a Cross-Asset Momentum & Breakout Strategy on Equities / Commodities.
   - *Recipe 3*: How to benchmark Delta-Hedging Frequencies (comparing Tokyo Fix vs 1-Hour Intraday vs Unhedged).
   - *Recipe 4*: How to build a Multi-Strategy Comparison Basket.
   - *Recipe 5*: How to inspect the Trade Execution Ledger and filter by winning/losing trades.
4. **Metric Interpretation Guide**:
   - How to interpret Sharpe Ratio, Sortino Ratio, Max Drawdown %, Win Rate, and Profit Factor for institutional trading decisions.
5. **Troubleshooting & FAQs**:
   - What to do if data is missing, how date filters work, and how commission/slippage affects results.

---

## 📋 Execution Checklist for Codex

- [ ] **Phase 0: Environment & Server Check**
  - Verify Python `.venv312` and ensure Dash server is live at `http://localhost:8050/backtest`.
- [ ] **Phase 1: Execute Direct DOM Playwright Traversal**
  - Run automated browser scripts covering all 6 User Journeys.
  - Assert on DOM elements (`.js-plotly-plot`, `.dash-table-container`, `.alert-success`, `.dash-fe-error == 0`).
- [ ] **Phase 2: Remediate All Discovered Bugs**
  - Apply `systematic-debugging` $\to$ `test-driven-development` $\to$ Playwright DOM Re-Verification.
- [ ] **Phase 3: Financial & Metric Verification**
  - Validate Sharpe, Sortino, drawdowns, and trade ledger math.
- [ ] **Phase 4: Author `docs/backtest_user_guide.md` & Walkthrough**
  - Write comprehensive user guide and compile `walkthrough.md` with verification proofs.

# 🎯 MASTER ORCHESTRATION PROMPT: Multi-Subagent End-to-End UAT, Financial Data Sanity & Institutional Macro Panel Audit

---

## 📌 Executive Summary & Orchestration Architecture

You are the **Lead Orchestrator Agent**. You manage a fleet of specialized, isolated subagents following `superpowers:subagent-driven-development`, `superpowers:dispatching-parallel-agents`, and strict **Engineering & Financial Iron Laws**.

```
                               ┌──────────────────────────────────────────────┐
                               │             LEAD ORCHESTRATOR                │
                               │  - Central State & Progress Ledger           │
                               │  - Global Dependency Graph & Task Planning   │
                               │  - Subagent Lifecycle & Task Dispatch        │
                               └──────────────────────┬───────────────────────┘
                                                      │
         ┌─────────────────────────┬──────────────────┴────────────────┬─────────────────────────┐
         │                         │                                   │                         │
         ▼                         ▼                                   ▼                         ▼
┌───────────────────┐    ┌───────────────────┐               ┌───────────────────┐     ┌───────────────────┐
│   PHASE 1 FLEET   │    │   PHASE 2 FLEET   │               │   PHASE 2 REVIEW  │     │   PHASE 3 COUNCIL │
│ UI & Data Discovery│   │ TDD Implementers  │               │   Task Reviewer   │     │ Institutional     │
│   (Parallel)      │    │ (Fresh per Task)  │               │    (Per Patch)    │     │  Audit Subagents  │
│                   │    │                   │               │                   │     │                   │
│ • Mouse & Keyboard│    │ • systematic-debug│               │ • Contract Checks │     │ • Rates & Curves  │
│ • DOM & Consoles  │    │ • TDD Red-Green   │               │ • 0 Dummy Data    │     │ • Vol & Smiles    │
│ • Parameter Sanity│    │ • Dual UI-Verify  │               │ • JSON Serialized │     │ • Backtest & MLE  │
│ • Result Utility  │    │ • Defensive Alert │               │ • Economic Sanity │     │ • Data Sanity     │
│ • audit.json Logs │    │ • Minimal Diff    │               │ • Quality Sign-off│     │ • UI Performance  │
│                   │    │                   │               │                   │     │ • Dalio & Drucken │
└───────────────────┘    └───────────────────┘               └───────────────────┘     └───────────────────┘
```

---

## 🛑 Superpowers Iron Laws (Enforced by Lead Orchestrator)

### 🚨 Iron Law 1: The "Dual-Verification" Mandate (Tests Pass ≠ UI Fixed)
**A PASSING UNIT TEST IS NEVER SUFFICIENT EVIDENCE TO CLOSE A DEFECT.**  
**EVERY FIX REQUIRES BOTH BACKEND TEST EVIDENCE AND LIVE BROWSER UI PROOF.**
* **Proof A (Backend Test)**: Automated unit/regression test in `tests/` passes via `pytest` with JSON serialization check (`json.dumps(fig.to_plotly_json())` or `json.dumps(callback_output)`).
* **Proof B (Live Browser UI Proof)**: Automated browser action (Playwright / mouse & keyboard) executes the exact user flow on `http://localhost:8050/`, asserting:
  * **0 Dash frontend error modals** (`.dash-fe-error`).
  * **0 Console exception errors**, 0 warning toast popups.
  * **Plotly chart container** (`.js-plotly-plot`) is visible and rendered with non-zero dimensions (`width > 0, height > 0`).
  * **Target tables** contain rendered, populated data rows (`td > 0`).

### 🚨 Iron Law 2: "Whole Picture First" Hard Gate (No Premature Fixes)
* **NO code modifications during initial exploration.**
* The Lead Orchestrator must dispatch the UI Discovery Fleet across all dashboard tab groups and consolidate `audit.json` and `progress.md` before dispatching any implementation subagents.

### 🚨 Iron Law 3: Zero Mock / Synthetic Data Policy
* Strictly eradicate all dummy dictionaries (`multi_curves = {"USD": ...}`), fake random generators (`np.random.seed`), or hardcoded placeholder curves.
* All components must resolve live/cached market data dynamically via `from src.data import dao` (`dao.market.history`, `dao.datasets.load`, `dao.reference.instruments`).

### 🚨 Iron Law 4: Defensive Error Boundaries & Graceful Degradation
* Dash callbacks must never throw unhandled backend exceptions (`.dash-fe-error` modals) when an upstream analysis fails or live vendor data is missing.
* Callbacks must be wrapped in defensive try-except blocks returning clean `dbc.Alert(..., color="warning")` diagnostic banners.

### 🚨 Iron Law 5: The "Financial Sanity & Actionable Utility" Mandate (Calculable ≠ Valid or Useful)
* A mathematically computable output is **REJECTED** if the financial figures are economically absurd, stale, or useless to an institutional practitioner.
* **Financial Sanity Gate**: No negative option prices, unscaled raw floats where basis points (bps) or percentages (%) belong, broken triangular FX cross arbitrage, inverted probability distributions, or impossible annualized yields ($> 1,000\%$ or $< -100\%$ on standard instruments).
* **Results Utility Gate**: All analytics must answer actionable institutional investment/risk questions (e.g. benchmark comparison, risk-adjusted metrics, clear legends, scenario stress breakdowns). Empty, unscaled, or flatlined charts are treated as blocking defects.

---

## 🖱️ & ⌨️ Field Tester DOM Controls & Parameter Sanity Governance

### 1. Genuine Human-Like Interaction Rules
> [!IMPORTANT]
> **ALL UI INTERACTIONS MUST BE CONDUCTED STRICTLY VIA PHYSICAL DOM MOUSE & KEYBOARD ACTIONS.**
> 
> - **🖱️ Mouse Actions**:
>   - **Clicking & Toggling**: Use `page.click(selector)` or `element.click()` to switch tabs, trigger calculation buttons, and toggle checkboxes/radios.
>   - **Dropdown Interaction**: Click the react-select dropdown container (`Select...`), wait for the options menu to expand in the DOM, and click the option element (`div[id*="react-select"][role="option"]`).
>   - **Hovering & Tooltips**: Use `page.hover(selector)` or `page.mouse.move(x, y)` to trigger Plotly chart hover tooltips and inspect data points.
>   - **Slider Dragging**: Use `page.mouse.down()`, `page.mouse.move(x, y)`, and `page.mouse.up()` to physically adjust numeric sliders and date range pickers.
> - **⌨️ Keyboard Actions**:
>   - **Input Typing**: Use `page.type(selector, text, delay=50)` or `page.keyboard.type(text)` to type character-by-character into text inputs, numeric fields, and search boxes.
>   - **Clearing & Navigation**: Use `page.keyboard.press('Backspace')`, `page.keyboard.press('Tab')`, `page.keyboard.press('Enter')` for field clearing and keyboard selection.
> - **🚫 Strictly Prohibited Shortcuts**:
>   - ❌ **NO Synthetic Headless API Calls**: Do not bypass the UI by POSTing directly to `/_dash-update-component`.
>   - ❌ **NO Direct JS State Hacks**: Do not mutate `window.__dash_store` or manipulate React internal state.

### 2. Parameter Sanity & Boundary Matrix

| Parameter Category | Institutional Bounds / Sensible Range | Example Valid Inputs | Invalid / Unrealistic Examples |
|:---|:---|:---|:---|
| **Notionals** | \$1,000,000 to \$100,000,000 (Standard institutional sizing) | `$10,000,000`, `$25,000,000` | `$1`, `$0`, `$999,999,999,999` |
| **Option Strikes** | $ATM \pm 10\%$ (or standard delta strikes: 10D, 25D, 50D) | `1.0850` (EURUSD @ 1.0800), `4.25%` (SOFR) | `-5.0`, `0.0001`, `9999` |
| **Interest Rates & Spreads** | $-1.0\%$ to $+15.0\%$ ($-100\text{ bps}$ to $+1500\text{ bps}$) | `4.35%` (US 10Y), `1.25%` (Euribor), `+25 bps` | `150%`, `-50%` |
| **Volatilities** | $3.0\%$ to $90.0\%$ (or normal vol $20\text{ bps}$ to $250\text{ bps}$) | `8.5%` (EUR 1M), `65 bps` (USD 1Yx5Y) | `-10%`, `0%`, `500%` |
| **Tenors & Horizons** | Standard market tenors: `1W`, `1M`, `3M`, `6M`, `1Y`, `2Y`, `5Y`, `10Y`, `30Y` | `3M`, `1Y`, `5Y` | `0 days`, `150 years` |
| **Barrier Levels** | $2.0\%$ to $10.0\%$ away from spot for DNT / Barrier | Lower `1.0500`, Upper `1.1100` (Spot `1.0800`)| Barrier inside current spot |
| **Backtest Date Windows** | 1 to 10 years within valid data boundaries (e.g. 2018–2026) | `2020-01-01` to `2025-12-31` | `1900-01-01`, Future dates |

---

## 💥 UI Analysis & Financial Sanity Error Handling Protocol

When controlling the UI via mouse & keyboard and triggering an analysis (*"Run Backtest"*, *"Price Swap"*, *"Generate Vol Surface"*, *"Compute VaR"*, *"Bootstrap Curves"*), the agent MUST follow this deterministic 4-step protocol:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP A: DIAGNOSTIC CAPTURE (Do not refresh or click away)                              │
│ 1. Record exact UI input state (selected tickers, date range, slider values, toggles). │
│ 2. Inspect DOM for error modals (.dash-fe-error), stuck spinners, or blank containers. │
│ 3. Inspect rendered outputs for financial absurdity (NaNs, unscaled numbers, anomalies)│
│ 4. Extract exact Python exception & stack trace from background `dash_stderr.log`.     │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP B: TAXONOMY CLASSIFICATION & AUDIT LOGGING                                        │
│ Classify the error into one of 6 archetypes in `audit.json`:                           │
│ 1. [CRASH_UNCAUGHT_EXCEPTION]: Callback threw an unhandled Python exception.           │
│ 2. [DATA_EMPTY_OR_MISMATCH]: Lookback date has no data or ticker not resolved by DAO. │
│ 3. [DATA_FINANCIAL_INSANITY]: Stale data, price spikes/bad ticks, broken triangulation.│
│ 4. [RESULT_UNUSABLE_OR_TRIVIAL]: Flatlined output, missing units/bps, zero utility.   │
│ 5. [MATH_NUMERICAL_SINGULARITY]: Matrix not invertible, optimization didn't converge.  │
│ 6. [SERIALIZATION_FAIL]: Object is not JSON serializable (Timestamp, QuantLib object).│
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP C: THREE-TIER TDD REMEDIATION (Engine + Domain Sanity + Callback Boundary)        │
│ Tier 1 (Engine Level): Write regression test in `tests/` reproducing failure inputs.   │
│ Tier 2 (Financial Sanity): Implement domain sanity bounds and result utility checks    │
│   (proper unit scaling, economic bounds validation, risk attribution breakdown).       │
│ Tier 3 (Callback Level): Wrap callback logic in defensive try-except block returning   │
│   a structured `dbc.Alert(f"Analysis notice: {err_msg}", color="warning")`.            │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP D: DUAL VERIFICATION (Valid Execution + Financial Utility & Edge Handling)        │
│ 1. Re-run browser automation with VALID inputs: Verify chart renders, numbers make     │
│    financial sense, units are properly formatted, and insights are actionable.         │
│ 2. Re-run browser automation with EDGE/INVALID inputs: Verify clean alert renders      │
│    gracefully instead of throwing a Dash red modal (.dash-fe-error count = 0).         │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🗺️ Orchestration Lifecycle & Subagent Dispatch Workflows

### 🌐 PHASE 1: UI & Data Discovery Fleet (The Whole Picture First)
The Lead Orchestrator dispatches parallel exploration subagents to traverse all 11 tab groups via browser mouse & keyboard automation.

#### Subagent Fleet Dispatch:
* **Agent 1-A**: Group 1 (Data Hub & Ingestion) + Group 2 (Equities & Korea Flows)
* **Agent 1-B**: Group 3 (Rates & Yield Curves) + Group 4 (FX Volatility & Carry)
* **Agent 1-C**: Group 5 (Macro Context & Policy) + Group 6 (Cross-Asset Evidence)
* **Agent 1-D**: Group 7 (Quantitative Sourcing & DeMark) + Group 8 (Trade Design & Pricing)
* **Agent 1-E**: Group 9 (Multi-Asset Backtest) + Group 10 (Commodities) + Group 11 (AI Quant Lab & LLM Assistant)

#### Lead Orchestrator Consolidation:
* Ingests all subagent logs into a central ledger (`audit.json` / `progress.md`).
* Classifies each defect by layer (Layer 1 DAO & Data Sanity, Layer 2 Math/Financial Engine, Layer 3 Dash UI & Utility) and builds the Global Dependency Graph.
* Identifies Independent Root Causes and creates prioritized, atomic task units.

---

### 🔁 PHASE 2: Subagent-Driven Remediation Loop (`superpowers:subagent-driven-development`)
For each prioritized independent task, the Lead Orchestrator dispatches a dedicated **Implementer Subagent** and a **Task Reviewer Subagent**.

#### 1. Implementer Subagent Workflow:
1. **`superpowers:systematic-debugging`**: Trace error from callback to engine/DAO; formulate and verify root-cause hypothesis (technical and financial).
2. **`superpowers:test-driven-development`**:
   * Write failing unit/regression test in `tests/` reproducing the exact input state (**RED**).
   * Add financial sanity assertion (bounds, positivity, unit scaling, non-triviality).
   * Verify JSON serialization in test: `json.dumps(fig.to_plotly_json())` or `json.dumps(callback_output)`.
   * Implement minimal clean fix in calculation engine / DAO (**GREEN**).
   * Ensure outputs format numbers cleanly with institutional conventions (e.g. bps for spreads, % with 2 decimals, \$M/\$k scaling).
   * Wrap callback with defensive try-except boundary returning `dbc.Alert` on edge errors (**DEFENSIVE WRAPPER**).
   * Refactor without breaking signatures (**REFACTOR**).
3. **`superpowers:verification-before-completion`**:
   * Run `pytest` to confirm 0 failures.
   * **Execute Live Browser UI Proof**: Re-simulate user mouse & keyboard interaction on `http://localhost:8050/`. Capture DOM state proving chart rendered (`.js-plotly-plot` active), values are economically realistic, and 0 errors are present.

#### 2. Task Reviewer Subagent Workflow:
* Verifies spec compliance, non-breaking signatures, and 0 dummy data (all live DAO).
* Audits Financial Sanity & Result Utility (proper units, institutional formatting).
* Verifies JSON serialization safety and defensive error boundary coverage.
* Validates Live Browser UI Proof (does not accept unit test pass alone).

---

### 🏛️ PHASE 3: Parallel Institutional Audit Council (Termination Gate)
Once all software bugs in `audit.json` are resolved, the Lead Orchestrator dispatches specialized Verification Subagents in parallel.

```
                               ┌────────────────────────────────────────────────────────┐
                               │           PHASE 3: INSTITUTIONAL AUDIT COUNCIL         │
                               └───────────────────────────┬────────────────────────────┘
                                                           │
         ┌───────────────────────┬─────────────────────────┼─────────────────────────┬───────────────────────┐
         ▼                       ▼                         ▼                         ▼                       ▼
┌──────────────────┐   ┌──────────────────┐      ┌──────────────────┐      ┌──────────────────┐    ┌──────────────────┐
│ 1. Rates & Curves│   │ 2. FX Vol Smiles │      │ 3. Backtest/MLE  │      │ 4. Data Sanity   │    │ 5. Macro Council │
│ • Monotonic DF   │   │ • Zero Butterfly │      │ • Point-in-time  │      │ • Cross FX Triang│    │ • Ray Dalio      │
│ • QuantLib Boot  │   │ • SVI/SABR Conv  │      │ • 4-Way PnL Attr │      │ • Jump Diff Outl │    │ • S. Druckenmiller│
│ • DV01 $10k/bp   │   │ • CIP Parity     │      │ • No Lookahead   │      │ • Multi-Calendar │    │ (Score > 90/100) │
└──────────────────┘   └──────────────────┘      └──────────────────┘      └──────────────────┘    └──────────────────┘
```

#### Council Verification Protocols:

1. **Subagent A: Fixed Income, Rates & Yield Curves**:
   * Monotonicity & discount factor non-negativity across zero curves.
   * Smoothness across bootstrap tenors (1M to 30Y).
   * Par swap rates match live fixings; DV01 calibrated to standard \$10k/bp scaling.
   * Day-count conventions strictly applied (ACT/360 for SOFR/Euribor, ACT/365 for GBP/AUD, 30/360 for US Corporate).

2. **Subagent B: FX Volatility, Smiles & Derivatives**:
   * Smooth convex volatility smiles; 0 butterfly or calendar arbitrage violations.
   * SVI/SABR parameter fitting convergence with valid bounds ($\rho \in (-1,1), \alpha > 0$, vol-of-vol $> 0$).
   * CIP forward points parity: $F = S \cdot \frac{1 + r_d \cdot t}{1 + r_f \cdot t}$ across major currency pairs.
   * Greeks sanity: Call delta in $[0, 1]$, Put delta in $[-1, 0]$, $\Gamma \ge 0$, $\text{Vega} \ge 0$, $\Theta \le 0$ for standard vanillas.

3. **Subagent C: Quantitative Backtesting, Strategy & MLE**:
   * Zero lookahead bias (strict point-in-time filtering, lag on macro indicators).
   * Realistic transaction cost & slippage modeling (T-5 rolling slippage or tiered turnover impact).
   * 4-way PnL vector attribution: $\Delta\text{Total} = \Delta\text{Spot} + \Delta\text{Carry} + \Delta\text{Curve} + \Delta\text{Slippage/Fees}$.
   * Realistic Sharpe, Sortino, Max Drawdown, Calmar, and win-loss ratio calculations (no infinite Sharpe or zero-loss artifacts).

4. **Subagent D: Market Data Sanity & Plausibility**:
   * Outlier Filter: Automated Z-score / jump-diffusion checks to catch bad ticks, fat-finger prints, or negative prices on non-negative assets.
   * Cross-Asset Consistency: Triangular FX spot consistency ($\text{EURUSD} \times \text{USDJPY} \approx \text{EURJPY}$ within bid-ask bounds).
   * Stale Feed Detection: Assert no frozen zero-variance series over active trading sessions.
   * Multi-Calendar Alignment: Align international holidays across USD/EUR/KRW/INR/GBP/SGD/JPY without synthetic forward zero-fills.

5. **Subagent E: Institutional Macro Investment Council (Dalio & Druckenmiller Personas)**:
   * **🧑‍💼 Ray Dalio Audit (`aihf-ray-dalio`)**:
     * *Economic Machine & Debt Cycle Alignment (30 pts)*: Logical alignment with short/long-term credit cycles.
     * *Risk Parity & Factor Orthogonality (30 pts)*: Balanced cross-asset covariance and volatility scaling.
     * *Historical Analogue Depth (20 pts)*: Empirical cycle overlays ($T-90$ to $T+90$, multi-year paths).
     * *Visual & Telemetry Integrity (20 pts)*: Zero `NaN`s, clean axis formatting, no flatline mock traces.
   * **🧑‍💼 Stanley Druckenmiller Audit (`aihf-stanley-druckenmiller`)**:
     * *Central Bank Liquidity & Rate Turning Points (30 pts)*: Forward OIS curves and balance sheet trends clearly visible.
     * *Payoff Convexity & Asymmetric Risk/Reward (30 pts)*: Minimum 3:1 reward-to-risk ratio with quantified downside stops.
     * *Microstructure, Flows & Momentum (20 pts)*: COT positioning extremes, order flow Z-scores, and DeMark trend exhaustion clear.
     * *Actionable Trade Sizing (20 pts)*: Capital allocation %, volatility stop-loss units ($2\sigma$), and roll schedules explicitly rendered.
   * **Consensus Gate**: $\text{Average Score} \ge 90.0 / 100$ AND $\min(\text{Dalio}, \text{Druckenmiller}) \ge 85.0 / 100$.

6. **Subagent F: UI Latency, Caching & Stability**:
   * Sub-300ms callback latency on cached recalculations; validation of `@cache` decorators.
   * 100% `dbc.Alert` error boundary coverage for empty queries or edge parameter inputs.
   * Verified live rendering of all Plotly graphs across standard viewport resolutions.

---

## 📋 Execution Checklist for Lead Orchestrator

- [ ] **Phase 0: Environment Setup**
  * Verify Python `.venv312` and launch Dash server in background (`python launch_dashboard.py` or `./start_dashboard.ps1`).
  * Confirm `http://localhost:8050/` is active.

- [ ] **Phase 1: Dispatch UI & Data Discovery Subagent Fleet**
  * Launch parallel exploration subagents across tab groups 1–11 using genuine mouse & keyboard automation.
  * Audit technical health (DOM/modals), parameter sanity, financial data plausibility, and analytical utility.
  * Consolidate all defects into `audit.json`.
  * Build Global Dependency Graph and extract independent root-cause tasks.

- [ ] **Phase 2: Subagent-Driven TDD Remediation Loop**
  * Dispatch fresh implementer subagents per independent root cause (`systematic-debugging` $\to$ `test-driven-development` with financial sanity check & JSON serialization check $\to$ `verification-before-completion` with Live Browser UI Proof).
  * Dispatch task reviewer subagents to audit diff, contracts, financial sanity, and browser UI proof.
  * Iterate until `audit.json` has 0 unresolved bugs.

- [ ] **Phase 3: Dispatch Parallel Institutional Audit Council**
  * Dispatch the 6 verification subagents (Rates, FX Vol, Backtesting/MLE, Data Sanity, Macro Council [Dalio & Druckenmiller $> 90/100$], UI Latency).
  * Remediate any flagged domain, data, mathematical, or utility discrepancies.

- [ ] **Phase 4: Master Sign-Off & Walkthrough Generation**
  * Generate comprehensive `walkthrough.md` containing full bug inventory resolutions, passing test suite logs, live UI render verifications, and the 6-Subagent Institutional Certification.

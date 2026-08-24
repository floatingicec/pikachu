# 🎯 MASTER GOAL FOR CODEX: Multi-Subagent Orchestration for Real-User Browser Automation, DOM-Driven Examination Panel Traversal & Institutional Quality Audit

## 📌 Executive Summary & Orchestration Architecture

You are the **Lead Orchestrator Agent**. You do not execute all tasks in a single bloated context. Instead, you manage a fleet of specialized, isolated subagents following `superpowers:subagent-driven-development`, `superpowers:dispatching-parallel-agents`, and strict **Engineering Iron Laws**.

Your primary mission is to audit, debug, stress-test, and institutionally certify the **Pikachu Quantitative Analytics Platform** (`http://localhost:8050/`) **strictly through direct browser DOM automation using authentic mouse client and keyboard interactions, acting exactly like a professional Quantitative Portfolio Manager / Macro Trader**.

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
│ Real-User UI QA   │    │ TDD Implementers  │               │   Task Reviewer   │     │ Institutional     │
│ (Playwright / MCP)│    │ (Fresh per Task)  │               │    (Per Patch)    │     │  Audit Subagents  │
│                   │    │                   │               │                   │     │                   │
│ • Mouse Client Act│    │ • systematic-debug│               │ • Contract Checks │     │ • Rates & Curves  │
│ • Keystroke Typing│    │ • TDD Red-Green   │               │ • 0 Dummy Data    │     │ • Vol & Smiles    │
│ • Sensible Inputs │    │ • Dual UI-Verify  │               │ • JSON Serialized │     │ • Backtest & MLE  │
│ • Exam Panel Tele │    │ • Minimal Diff    │               │ • Quality Sign-off│     │ • Data & Calendar │
│ • audit.json Logs │    │ • Defensive Alert │               │ • DOM Proof Gate  │     │ • UI Performance  │
└───────────────────┘    └───────────────────┘               └───────────────────┘     └───────────────────┘
```

---

## 🛑 Superpowers Iron Laws (Enforced by Lead Orchestrator)

### 🚨 Iron Law 1: The "Real-User Browser Control" Mandate (Tests Pass ≠ UI Fixed)

```
A PASSING UNIT TEST IS NEVER SUFFICIENT EVIDENCE TO CLOSE A DEFECT.
EVERY UI AUDIT AND FIX VERIFICATION MUST BE CONDUCTED DIRECTLY IN THE LIVE BROWSER
USING PLAYWRIGHT OR BROWSER AUTOMATION PLUGINS WITH REAL MOUSE & KEYBOARD ACTIONS ONLY.
```

1. **Act Strictly Like a Real Human User in the Browser**:
   - **Mouse Client Actions**:
     - Dispatch realistic pointer events (`mousedown` -> `mouseup` -> `click`) directed at element bounding box centers.
     - Execute realistic mouse movements (`page.mouse.move(x, y)`), hover over buttons, and scroll views (`page.mouse.wheel(delta_x, delta_y)`).
   - **Keyboard Actions**:
     - Focus input boxes via mouse click (`locator.click()`), clear pre-existing values using `Ctrl+A` / `Backspace`.
     - Type parameters and tickers sequentially character-by-character (`page.keyboard.type("USDJPY", delay=50)`).
     - Navigate dropdown options via keyboard arrow keys (`ArrowDown`, `ArrowUp`) and confirm with `Enter` or `Tab`.
   - **Strict Prohibition**: Strictly forbid synthetic JavaScript DOM mutations (e.g. `element.value = ...`, `dispatchEvent(...)`) that bypass React / Dash synthetic event listeners.
2. **Dual-Proof Verification Contract**:
   - **Proof A (Backend Unit Test)**: Automated unit/regression test in `tests/` passes via `pytest` with explicit JSON serialization verification (`json.dumps(fig.to_plotly_json())` or `json.dumps(callback_output)`).
   - **Proof B (Live Browser DOM State)**: Browser automation drives the live UI on `http://localhost:8050/`, explicitly asserting:
     - **0 Dash Frontend Error Modals** (`page.locator(".dash-fe-error").count() == 0`).
     - **0 Uncaught Console Exceptions** (`page.on("console")` with zero JavaScript runtime errors).
     - **Active Visual Render**: Plotly container (`.js-plotly-plot svg.main-svg`) is present and rendered with non-zero dimensions (`width > 200, height > 200`).
     - **Active Data Tables**: Data table containers (`.dash-table-container tbody tr`, `table tbody tr`, or `.ag-row`) contain rendered rows (`count() > 0`).
     - **Active Examination Panel Telemetry**: Diagnostic status badges show valid execution status (`PASS`, `CONVERGED`, `READY`).

### 🚨 Iron Law 2: "Whole Picture First" Hard Gate (No Premature Fixes)
- **NO source code modifications during initial exploration.**
- The Lead Orchestrator must dispatch the UI Discovery Fleet across all 11 tab groups (48+ routes) using browser mouse and keyboard actions, logging findings into `audit.json` / `progress.md` **before** dispatching any implementation subagents.

### 🚨 Iron Law 3: Zero Mock / Synthetic Data Policy
- Strictly eradicate all dummy dictionaries (`multi_curves = {"USD": ...}`), fake random generators (`np.random.seed`), or hardcoded placeholder curves.
- All components must resolve live market data dynamically via `from src.data import dao` (`dao.market.history`, `dao.datasets.load`, `dao.reference.instruments`).
- All policy rates, Taylor rule inputs, and inflation series must resolve through `dao.datasets.load()`.

### 🚨 Iron Law 4: Defensive Error Boundaries & Graceful Degradation
- Dash callbacks must **never** throw unhandled backend exceptions that display red error modals (`.dash-fe-error`) to the user.
- All callbacks must be wrapped in defensive try-except blocks returning structured `dbc.Alert(..., color="warning")` or `dmc.Alert` diagnostic banners explaining the data status.

---

## 🔬 Institutional Examination Panel Requirements

Each analytical tab contains an **Examination & Diagnostic Panel** (or Control Strip) designed for professional quantitative workflows. Subagents must systematically inspect, trigger, and verify the following institutional standards:

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                 EXAMINATION PANEL ARCHITECTURE                                   │
├────────────────────────────────┬───────────────────────────────┬────────────────────────────────┤
│ 1. Parameter Config Strip      │ 2. Execution Control & State  │ 3. Quantitative Diagnostics    │
│ • Canonical Asset Selectors    │ • Primary Action Trigger      │ • Matrix Conditioning / Rank   │
│ • Tenor / Maturity Matrix      │ • Real-time Calculation Timer │ • Arbitrage & Bounds Validator │
│ • Valid Market Conventions     │ • Active Calculation Spinner  │ • Numerical Convergence Metric │
│ • Sensible Value Steppers      │ • Reset / Default State Btn   │ • Data Freshness / As-Of Badge │
├────────────────────────────────┴───────────────────────────────┴────────────────────────────────┤
│ 4. Results & Sensitivity Inspector                                                               │
│ • Vector PnL & Greek Attribution Grids (Delta, Gamma, Vega, DV01 $10k/bp)                        │
│ • Interactive Plotly Visualizers (Surface, Curve, Waterfall, Horizon Chart)                      │
│ • Defending Error Notification Trays (dbc.Alert / dmc.Alert on ill-conditioned data)             │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

### Institutional Panel Audit Checklist:
1. **Parameter Feasibility & Range Clamping**: Numerical inputs (volatility, interest rates, strike shifts, weights) must accept domain-valid inputs and reject invalid edge values gracefully without crashing.
2. **Execution State Telemetry**:
   - Primary action buttons ("Run Analysis", "Price Swap", "Bootstrap Curve", "Execute Backtest", "Run Monte Carlo", "Scan RV") must trigger visible loading states (`.mantine-Loader-root` or `.dash-spinner`).
   - Callback completion must return execution metrics (elapsed ms, convergence status, iteration count).
3. **Data Integrity & As-Of Date Pinning**: The panel must explicitly display the resolved market data timestamp / lookback range and indicate whether live fixings or historical EOD curves are utilized.
4. **Defensive Diagnostic Alarms**: When an ill-conditioned input is provided (e.g., negative variance, inverted calendar tenor, zero trading volume), the examination panel must render a clean diagnostic alert instead of failing silently or throwing a backend stack trace.

---

## 🎯 Realistic Domain Inputs Matrix for UI Traversal

Subagents traversing the UI must systematically enter domain-valid, realistic parameters corresponding to the platform's DAO universe:

| Group & Tabs | Primary UI Controls | Realistic Test Inputs & Tickers | Expected Output Verification |
| :--- | :--- | :--- | :--- |
| **Group 1: Data Hub**<br>(`/database`, `/curve-hub`, `/curve-monitor`, `/variable-workshop`, `/data-ingestion`) | • Table Selectors<br>• Curve Family Dropdowns<br>• Date Pickers<br>• Ingestion Triggers | • Tables: `market_prices`, `curves_ir`, `vol_surface`<br>• Curves: `USD_SOFR`, `EUR_ESTR`, `JPY_TONA`<br>• Dates: `2024-01-01` to `2024-12-31`<br>• Tenors: `1M`, `3M`, `6M`, `1Y`, `2Y`, `5Y`, `10Y`, `30Y` | • Data tables populate `td > 0`<br>• Zero-rate / discount curves render smoothly<br>• Ingestion logs report successful sync |
| **Group 2: Equities & Flows**<br>(`/equity`, `/korea-flows`) | • Ticker Autocompletes<br>• Metric Segmented Controls<br>• Flow Type Radios | • Tickers: `SPX Index`, `NDX Index`, `KOSPI2 Index`<br>• Lookback: `90D`, `1Y`, `3Y`<br>• Flow Sector: `Foreign Net Buying`, `Institution` | • Candlestick / volume charts active<br>• Cumulative flow time series rendered<br>• Moving averages aligned |
| **Group 3: Rates Analytics**<br>(`/rates`, `/rates-rv`) | • Curve Pair Selectors<br>• Spread Tenor Toggles<br>• Fly / Box Switches<br>• Shock Sliders (+/- bp) | • Benchmark: `US10Y`, `US02Y`, `GER10Y`, `JGB10Y`<br>• Spreads: `2s10s`, `5s30s`, `2s5s10s Fly`<br>• Shifts: `+10bp`, `-25bp`, `+50bp Parallel / Twist` | • Par rate & forward curve plots active<br>• DV01 scaled to `$10,000/bp`<br>• Carry/Roll-down heatmaps loaded |
| **Group 4: FX Vol & Carry**<br>(`/fxvol`, `/cfets`, `/bfix`) | • Currency Pair Selectors<br>• Surface Slice Controls<br>• Fixings Dropdowns<br>• Strike / Delta Sliders | • Pairs: `USDJPY`, `EURUSD`, `USDCNH`, `USDKRW`<br>• Deltas: `10D Put`, `25D Put`, `ATM`, `25D Call`, `10D Call`<br>• Expiries: `1W`, `1M`, `3M`, `6M`, `1Y` | • 3D Vol surface & 2D smile curves rendered<br>• No calendar/butterfly arbitrage violations<br>• CFETS index tracking error table populated |
| **Group 5: Macro & Policy**<br>(`/macro-monitor`, `/macro-surprise`, `/cb-policy`, `/macro-scoring`) | • Central Bank Dropdowns<br>• Taylor Rule Coefficients<br>• Release Filter Checkboxes | • Banks: `FED`, `ECB`, `BOJ`, `PBOC`, `BOK`<br>• Taylor: $\alpha=0.5, \beta=0.5$, Neutral Real Rate $= 1.0\%$<br>• Indicators: `CPI YoY`, `Core PCE`, `Non-Farm Payrolls` | • Macro scorecard radars active<br>• Policy path forecast cones rendered<br>• Surprise index historical series loaded |
| **Group 6: Market Evidence**<br>(`/data-analysis`, `/cross-asset`, `/event-study`, `/bond-issuance`, `/seasonality`, `/vision-quant`) | • Asset Basket MultiSelects<br>• Event Window Sliders<br>• Issuance Tenor Selectors<br>• Image Upload / Run Scorer | • Basket: `[SPX, US10Y, DXY, CL1 Comdty, XAU]`<br>• Event Window: `Pre: -10d, Post: +20d`<br>• Events: `FOMC Rate Decision`, `CPI Release`<br>• Issuance: `Sovereign / Semi-Gov 10Y/30Y` | • Cross-asset correlation matrix populated<br>• Event study cumulative abnormal returns (CAR) plot rendered<br>• Seasonality monthly heatmaps active |
| **Group 7: Idea Sourcing**<br>(`/trade-scanner`, `/signal-radar`, `/pretrade`) | • Strategy Type Filters<br>• Z-Score Threshold Sliders<br>• Asset Class Segmented Controls | • Strategies: `Mean Reversion`, `Momentum Trend`, `Carry`<br>• Z-Score Threshold: `|Z| > 1.5` or `2.0`<br>• Asset Class: `G10 FX`, `EM Rates`, `Equity Index` | • Ranked idea radar table with active badges<br>• Signal strength gauge charts rendered<br>• Pre-trade risk checklist active |
| **Group 8: Trade Design & Pricing**<br>(`/funnel`, `/trade-expression`, `/quantlib`, `/scenario`, `/monte-carlo`) | • Instrument Selectors<br>• Notional Inputs ($)<br>• Option Strike & Barrier Inputs<br>• Simulation Path Sliders | • Instruments: `Vanilla Swaption`, `FX Barrier`, `IRS`<br>• Notional: `$10,000,000`<br>• Strikes: `ATM +/- 50bps`<br>• MC Paths: `10,000`, Time Steps: `252` | • QuantLib PV, Delta, Gamma, Vega, Theta displayed<br>• MC distribution histogram & VaR/CVaR 95/99% badges rendered<br>• Scenario PnL ladder table populated |
| **Group 9: Strategy Validation**<br>(`/backtest`) | • Strategy Rule Selectors<br>• Rebalance Frequency Dropdowns<br>• Transaction Cost Bps<br>• Capital Allocation Inputs | • Universe: `Global Macro FX/Rates/Equities`<br>• Date Range: `2020-01-01` to `2024-12-31`<br>• Slippage: `0.5 bps`, Fee: `1.0 bps`<br>• Capital: `$100,000,000` | • Cumulative equity curve & Drawdown plot active<br>• 4-Way PnL attribution (`Spot + Carry + Curve + Slippage`)<br>• Sharpe, Sortino, Calmar, MaxDD metrics table |
| **Group 10: Commodities & Agents**<br>(`/commodity`, `/tagents`) | • Commodity Curve Selectors<br>• Agent Prompt Textareas<br>• Term Structure Toggles | • Commodities: `WTI Crude (CL)`, `Brent (CO)`, `Gold (GC)`, `Copper (HG)`<br>• Agents: `Macro Quant Mind`, `Technical Scanner` | • Term structure backwardation/contango curves rendered<br>• T-Agent reasoning thoughts & output cards active |
| **Group 11: AI Quant Lab**<br>(`/ai-command`, `/llm-profiles`, `/llm`, `/ai-reference`, `/quantamental`, `/kronos`, `/obsidian`) | • LLM Model Selector<br>• Temperature Sliders<br>• Query Prompts<br>• Vault Search Inputs | • Models: `gpt-4o`, `claude-3-5-sonnet`<br>• Temperature: `0.2`<br>• Quantamental Query: `Analyze JPY carry trade unwinding risks` | • Markdown response streaming/rendered<br>• Document embeddings similarity results table<br>• Time-series forecast overlay plotted |

---

## 💥 UI Analysis Error Handling Protocol (When "Run Analysis" Crashes)

When controlling the UI via mouse & keyboard and triggering an analysis that results in an error or stuck spinner, the agent MUST follow this deterministic 4-step protocol:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP A: DIAGNOSTIC CAPTURE (Do not refresh or navigate away)                           │
│ 1. Record exact UI input state (selected tickers, date range, slider values, toggles). │
│ 2. Inspect DOM for error modals (.dash-fe-error), stuck spinners, or blank containers. │
│ 3. Extract exact Python exception & stack trace from background `dash_server_run_err.log`│
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP B: TAXONOMY CLASSIFICATION & AUDIT LOGGING                                        │
│ Classify the error into one of 4 archetypes in `audit.json`:                           │
│ 1. [CRASH_UNCAUGHT_EXCEPTION]: Callback threw an unhandled Python exception.           │
│ 2. [DATA_EMPTY_OR_MISMATCH]: Lookback date has no data or ticker not resolved by DAO. │
│ 3. [MATH_NUMERICAL_SINGULARITY]: Matrix not invertible, optimization didn't converge.  │
│ 4. [SERIALIZATION_FAIL]: Object is not JSON serializable (Timestamp, QuantLib object).│
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP C: TWO-TIER TDD REMEDIATION (Engine Fix + Callback Error Boundary)                │
│ Tier 1 (Engine Level): Write regression test in `tests/` reproducing the exact input   │
│   parameters that caused the analysis crash. Fix underlying calculation or DAO query.  │
│ Tier 2 (Callback Level): Wrap callback logic in defensive try-except block returning   │
│   a structured `dbc.Alert(f"Analysis notice: {err_msg}", color="warning")`.            │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP D: DUAL VERIFICATION (Valid Execution + Invalid Input Graceful Handling)          │
│ 1. Re-run browser automation with VALID inputs: Verify chart renders without errors.   │
│ 2. Re-run browser automation with EDGE/INVALID inputs: Verify clean alert renders      │
│    gracefully instead of throwing a Dash red modal (.dash-fe-error count = 0).         │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🗺️ Orchestration Lifecycle & Subagent Dispatch Workflows

### 🌐 PHASE 1: UI Discovery Fleet (The Whole Picture First)
The Lead Orchestrator dispatches parallel exploration subagents to traverse all 11 tab groups via browser mouse & keyboard automation.

**Subagent Fleet Dispatch:**
- **Agent 1-A:** Group 1 (Data Hub) + Group 2 (Equities & Korea Flows)
- **Agent 1-B:** Group 3 (Rates & Yield Curves) + Group 4 (FX Volatility & Carry)
- **Agent 1-C:** Group 5 (Macro Context & Policy) + Group 6 (Cross-Asset Evidence)
- **Agent 1-D:** Group 7 (Quantitative Sourcing) + Group 8 (Trade Design & Pricing)
- **Agent 1-E:** Group 9 (Multi-Asset Backtest) + Group 10 (Commodities) + Group 11 (AI Quant Lab)

**DOM-Driven Subagent Instructions:**
1. **DOM Navigation:** Navigate to `http://localhost:8050/`. Click sidebar navigation links using authentic pointer coordinates.
2. **Examination Panel Traversal:**
   - In each tab, locate the Examination / Control Panel.
   - For every dropdown (`.mantine-Select-root`), click to open, navigate options via keyboard arrow keys or click the target option (`.mantine-Select-item`).
   - For text/number inputs (`.mantine-TextInput-root`, `.mantine-NumberInput-root`), click to focus, select all text (`Ctrl+A`), and type realistic values from the Realistic Domain Inputs Matrix.
   - For sliders (`.mantine-Slider-root`), dispatch mouse click on valid step points or type into attached numeric steppers.
   - For DatePickers, enter valid chronological intervals.
   - Click the primary action trigger button (`button.mantine-Button-root` e.g. "Run Analysis", "Price Swap", "Generate Smile", "Execute Backtest").
3. **DOM State Assertion:**
   - Wait for loader/spinners (`.dash-spinner`, `.mantine-Loader-root`) to complete.
   - Assert zero `.dash-fe-error` modals.
   - Verify `.js-plotly-plot` SVG / WebGL layers are rendered with non-zero bounding rect.
   - Verify data tables contain populated cells (`td`).
   - Verify examination status badges update to active states.
4. **Error Logging:** If any exception or broken state occurs, execute the **UI Analysis Error Handling Protocol** and append to `audit.json`.

---

### 🔁 PHASE 2: Subagent-Driven Remediation Loop (`subagent-driven-development`)
For each prioritized independent task, the Lead Orchestrator dispatches a dedicated **Implementer Subagent** and a **Task Reviewer Subagent**.

#### 1. Implementer Subagent Dispatch
- **Prompt contains:** Exact bug symptom, target files, reproduction steps, realistic parameter set, and constraints.
- **Execution Workflow:**
  - **Step 1 (`systematic-debugging`):** Trace error from callback to engine/DAO; formulate and verify root-cause hypothesis.
  - **Step 2 (`test-driven-development`):**
    - Write failing regression test in `tests/` reproducing the exact input state (**RED**).
    - Verify JSON serialization in test: `json.dumps(fig.to_plotly_json())` or `json.dumps(callback_output)`.
    - Implement minimal clean fix in calculation engine (**GREEN**).
    - Wrap callback with defensive `try-except` boundary returning `dbc.Alert` on edge errors (**DEFENSIVE WRAPPER**).
    - Refactor without breaking signatures (**REFACTOR**).
  - **Step 3 (`verification-before-completion`):**
    - Run `pytest` to confirm 0 failures.
    - **Execute Live Browser UI Proof:** Re-simulate user mouse & keyboard interaction on `http://localhost:8050/`. Capture DOM state proving chart rendered (`.js-plotly-plot` active) and 0 errors present.
  - **Deliverable:** Git diff, pytest output, JSON serialization confirmation, and live browser UI screenshot/DOM log.

#### 2. Task Reviewer Subagent Dispatch
- **Prompt contains:** Implementer diff, target specifications, and coding standards (`CLAUDE.md`).
- **Audit Checks:**
  - Spec compliance & root-cause elimination.
  - Non-breaking signature contracts preserved.
  - Zero dummy dictionaries or synthetic generators.
  - Callback JSON serialization safety verified (no unpicklable objects or raw Timestamps).
  - Defensive error boundary wrapper (`dbc.Alert` / `dmc.Alert`) in place.
  - Live Browser UI proof verified via DOM inspection (does not accept test script output alone).
- **Decision:** If issues are found, Orchestrator dispatches a targeted fix subagent. Once approved, task is marked complete in `progress.md`.

---

### 🏛️ PHASE 3: Parallel Institutional Audit Council (Termination Gate)
Once all software bugs in `audit.json` are resolved, the Lead Orchestrator dispatches 5 specialized Verification Subagents in parallel.

```
Parallel Audit Council Subagents:
1. Subagent A: Fixed Income, Rates & Yield Curves Protocol
2. Subagent B: FX Volatility & Derivatives Surface Protocol
3. Subagent C: Quantitative Backtesting & MLE Protocol (mle-reviewer)
4. Subagent D: Market Data, DAO & Symbology Protocol (database-reviewer)
5. Subagent E: UI Latency, Examination Panel & Error Boundary Protocol
```

#### Verification Protocols:
- **Subagent A (Rates & Curves):** Monotonicity, arbitrage bounds, par swap rates vs. live fixings, DV01 $10k/bp scaling, ACT/360 & ACT/365 conventions.
- **Subagent B (Vol & Smiles):** Smooth convex volatility smile, zero butterfly/calendar arbitrage, CIP forward points parity.
- **Subagent C (Backtest & MLE):** Zero lookahead bias, realistic $T-5$ rolling slippage, 4-way PnL vector attribution ($\Delta\text{Total} = \text{Spot} + \text{Carry} + \text{Curve} + \text{Slippage}$), QuantLib/Monte Carlo numerical stability.
- **Subagent D (Data & DAO):** Canonical symbology alias resolution (`dao.market.history`), international exchange calendar alignment (USD/EUR/KRW/INR/GBP/SGD/JPY) without synthetic zero-fills, zero hardcoded rates.
- **Subagent E (UI & Performance):** Sub-300ms callback latency, `@cache` validation, 100% `dbc.Alert` error boundaries, verified live rendering of all Plotly graphs and examination panel telemetry.

#### Council Decision Gate:
- ❌ **IF ANY PROTOCOL REJECTS:** Subagent outputs a structured Discrepancy Ticket $\rightarrow$ Lead Orchestrator queues a new atomic task $\rightarrow$ dispatches Phase 2 implementer subagent.
- ✅ **IF ALL 5 PROTOCOLS UNANIMOUSLY PASS (5/5 PASS):** Lead Orchestrator compiles the final `walkthrough.md` report and declares the master goal complete.

---

## 📋 Execution Checklist for Lead Orchestrator

- [ ] **Phase 0: Environment Setup**
  - Verify Python `.venv312` and launch Dash server in background (`python launch_dashboard.py` or `./start_dashboard.ps1`).
  - Confirm `http://localhost:8050/` is active and responding.
- [ ] **Phase 1: Dispatch UI Discovery Subagent Fleet**
  - Launch parallel exploration subagents across tab groups 1–11 using genuine mouse & keyboard DOM actions and realistic domain inputs.
  - Systematically exercise every examination panel, trigger buttons, and parameter inputs.
  - Consolidate all DOM/callback/server errors into `audit.json`.
  - Build Global Dependency Graph and extract independent root-cause tasks.
- [ ] **Phase 2: Subagent-Driven TDD Remediation Loop**
  - Dispatch fresh implementer subagent per independent root cause (`systematic-debugging` $\rightarrow$ `test-driven-development` with JSON serialization check $\rightarrow$ `verification-before-completion` with Live Browser UI Proof).
  - Dispatch task reviewer subagent to audit diff, contracts, and browser UI proof.
  - Iterate until `audit.json` has 0 unresolved bugs.
- [ ] **Phase 3: Dispatch Parallel Institutional Audit Council**
  - Dispatch 5 verification subagents (Rates, Vol, Backtesting/MLE, Data/DAO, UI Performance).
  - Remediate any flagged domain/mathematical discrepancies.
- [ ] **Phase 4: Master Sign-Off & Walkthrough Generation**
  - Generate comprehensive `walkthrough.md` containing full bug inventory resolutions, passing test suite logs, live UI render verifications, and the 5-Subagent Institutional Certification.

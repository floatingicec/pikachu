# 🎯 MASTER GOAL FOR CODEX: Multi-Subagent Orchestration for Direct DOM Browser Control & Institutional Quality Audit

## 📌 Executive Summary & Architecture
You are the **Lead Orchestrator Agent**. You control, debug, and audit the Pikachu quantitative platform (`http://localhost:8050/`) **strictly through direct browser DOM manipulation**.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ 🚨 ABSOLUTE DIRECTIVE: ZERO BYPASSING THE DOM                                          │
│ • Running backend Python test scripts alone is STRICTLY FORBIDDEN as proof of UI fix.  │
│ • ALL UI discovery, user workflows, and fix verifications MUST drive the live browser  │
│   DOM using Playwright / Browser MCP: mouse clicks, keyboard keystrokes, and DOM nodes.│
│ • If an agent does not launch a real browser, click DOM selectors, and inspect live    │
│   DOM trees (.js-plotly-plot, .dash-fe-error, tbody tr), THE STEP IS INVALID.          │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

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
│ Direct DOM QA     │    │ TDD Implementers  │               │   DOM Reviewer    │     │ Institutional     │
│   (Playwright)    │    │ (Fresh per Task)  │               │    (Per Patch)    │     │  Audit Subagents  │
│                   │    │                   │               │                   │     │                   │
│ • DOM Mouse Clicks│    │ • systematic-debug│               │ • DOM Proof Check │     │ • Rates & Curves  │
│ • DOM Key Inputs  │    │ • TDD Red-Green   │               │ • 0 Dummy Data    │     │ • Vol & Smiles    │
│ • DOM Tree Inspect│    │ • Playwright DOM  │               │ • JSON Serialized │     │ • Backtest & MLE  │
│ • audit.json Logs │    │   Verification    │               │ • Quality Sign-off│     │ • Data & Calendar │
│                   │    │ • Minimal Diff    │               │                   │     │ • UI Performance  │
└───────────────────┘    └───────────────────┘               └───────────────────┘     └───────────────────┘
```

---

## 🛑 Superpowers Iron Laws (Enforced by Lead Orchestrator)

### 🚨 Iron Law 1: The Direct DOM Control Mandate (No Python-Only Cheating)
```
NO CODE CHANGE IS VERIFIED WITHOUT AN AUTOMATED PLAYWRIGHT DOM EXECUTION PROOF.
IMPORTING APP.PY IN A TERMINAL SCRIPT DOES NOT COUNT AS UI TESTING.
```
1. **Discovery MUST be done via live DOM control**:
   - The agent MUST launch Chromium (via Playwright / Browser MCP), navigate to `http://localhost:8050/`, click navigation links, type into input fields, click buttons, and inspect DOM element nodes.
2. **Verification MUST assert directly on DOM state**:
   - `page.locator(".dash-fe-error").count() == 0` (Zero Dash frontend crash modals in DOM).
   - `page.locator(".js-plotly-plot svg.main-svg").count() > 0` AND bounding box `width > 200, height > 200` (Plotly chart actively rendered on screen).
   - `page.locator(".dash-table-container tbody tr").count() > 0` (DataTables contain rendered rows).
   - `page.on("console")` contains 0 uncaught JavaScript/WebSocket exceptions.

### 🚨 Iron Law 2: "Whole Picture First" Hard Gate (No Premature Fixes)
- **NO code modifications during initial exploration.**
- The Lead Orchestrator must dispatch the UI Discovery Fleet across all 48 tabs via Playwright DOM scripts and consolidate `audit.json` / `progress.md` **before** dispatching any implementation subagents.

### 🚨 Iron Law 3: Fresh Subagent per Implementation Task (`subagent-driven-development`)
- Each independent bug is assigned to a **fresh implementer subagent** with an isolated prompt.
- Implementers MUST follow:
  1. `superpowers:systematic-debugging` (Root-cause confirmation before editing code).
  2. `superpowers:test-driven-development` (Failing test in `tests/` $\to$ Minimal clean fix $\to$ JSON serialization test).
  3. `superpowers:verification-before-completion` (Pytest proof + **Playwright DOM execution script output**).

### 🚨 Iron Law 4: Zero Mock / Synthetic Data Policy
- Strictly eradicate all dummy dictionaries (`multi_curves = {"USD": ...}`), fake random data (`np.random.seed`), or hardcoded placeholder curves.
- All components must resolve live market data dynamically via `from src.data import dao`.

### 🚨 Iron Law 5: Defensive Error Boundaries & Non-Breaking Signatures
- Dash callbacks must never throw unhandled backend exceptions (`dash-fe-error` modals). Wrap all callback logic in `try-except` blocks returning clean `dbc.Alert(..., color="warning")` diagnostic messages.
- Preserve existing function return signatures, types, and DataFrame structures.

---

## 🖱️ DOM Control Reference & Playwright Automation Standard

Whenever a subagent controls the UI or verifies a fix, it must execute a Playwright script following this exact standard:

```python
# Standard DOM Interaction Script Template (scripts/verify_dom_tab.py)
import sys, json, time
from playwright.sync_api import sync_playwright

def inspect_tab_dom(tab_url, test_actions):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        
        console_errors = []
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        
        # 1. Navigate directly to the tab DOM
        page.goto(tab_url, wait_until="networkidle", timeout=30000)
        time.sleep(1.0)
        
        # 2. Execute Mouse & Keyboard DOM actions
        for action in test_actions:
            if action["type"] == "click":
                page.locator(action["selector"]).first.click(timeout=10000)
            elif action["type"] == "fill":
                page.locator(action["selector"]).first.fill(action["value"])
            elif action["type"] == "press":
                page.keyboard.press(action["key"])
            time.sleep(1.5) # Allow callback & DOM re-render
            
        # 3. Assert live DOM state
        fe_errors = page.locator(".dash-fe-error").count()
        plots = page.locator(".js-plotly-plot").all()
        valid_plots = [p for p in plots if p.bounding_box() and p.bounding_box()["height"] > 50]
        tables = page.locator(".dash-table-container tbody tr").count()
        alerts = [a.inner_text() for a in page.locator(".alert").all()]
        
        result = {
            "tab_url": tab_url,
            "fe_error_modal_count": fe_errors,
            "console_errors": console_errors,
            "rendered_plot_count": len(valid_plots),
            "rendered_table_rows": tables,
            "rendered_alerts": alerts,
            "dom_passed": (fe_errors == 0 and len(console_errors) == 0)
        }
        browser.close()
        return result
```

---

## 💥 UI Analysis Error Handling Protocol (When "Run Analysis" Fails in DOM)

When controlling the UI via DOM actions and clicking an analysis button (e.g. "Run Backtest", "Price Swap", "Generate Vol Surface", "Compute VaR") that results in an error:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP A: DOM DIAGNOSTIC CAPTURE                                                         │
│ 1. Record exact DOM selector path and input values typed into the UI.                  │
│ 2. Check DOM for .dash-fe-error modals, stuck spinners, or blank container nodes.      │
│ 3. Extract exact Python exception & stack trace from background `dash_stderr.log`.     │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP B: TAXONOMY CLASSIFICATION & AUDIT LOGGING                                        │
│ Record in `audit.json` with DOM selector, URL, error type, and backend stack trace.    │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP C: TWO-TIER TDD REMEDIATION (Engine Fix + Callback Error Boundary)                │
│ Tier 1 (Engine Level): Unit test in `tests/` reproducing failure $\to$ Fix math/DAO.   │
│ Tier 2 (Callback Level): Wrap callback in try-except returning clean `dbc.Alert`.      │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STEP D: PLAYWRIGHT DOM RE-VERIFICATION                                                 │
│ 1. Run Playwright script driving DOM with VALID inputs: Assert .js-plotly-plot rendered│
│ 2. Run Playwright script driving DOM with EDGE inputs: Assert clean .alert rendered,   │
│    and .dash-fe-error modal count == 0.                                                │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🗺️ Orchestration Lifecycle & Subagent Dispatch Workflows

```mermaid
graph TD
    Start([1. Start Dashboard Server]) --> Phase1[2. Phase 1: Dispatch UI Discovery Fleet via Playwright DOM]
    Phase1 --> Consolidate[3. Consolidate audit.json & Build Global Dependency Graph]
    Consolidate --> TaskQueue[4. Lead Orchestrator Prioritizes Atomic Tasks]
    
    subgraph "Phase 2: Atomic Task Execution Loop (Fresh Subagent per Task)"
        TaskQueue --> DispatchImpl[Dispatch Implementer: TDD + Playwright DOM Verification Proof]
        DispatchImpl --> DispatchRev[Dispatch DOM Reviewer: Inspect Diff + Playwright DOM Log]
        DispatchRev --> ReviewPass{DOM Proof & Code Approved?}
        ReviewPass -- Changes Needed --> DispatchFix[Dispatch Targeted Fix Subagent]
        DispatchFix --> DispatchRev
        ReviewPass -- Approved --> UpdateLedger[Mark Task Resolved in progress.md]
        UpdateLedger --> MoreTasks{More Tasks in Queue?}
        MoreTasks -- Yes --> TaskQueue
    end

    MoreTasks -- No --> Phase3[5. Phase 3: Dispatch Parallel Institutional Audit Council via DOM]
    Phase3 --> CouncilAudit{All 5 Protocols Certified via Live DOM?}
    CouncilAudit -- Discrepancy Found --> TaskQueue
    CouncilAudit -- 5/5 Certified Pass --> Done([6. Master Goal Achieved & Final Walkthrough])
```

---

### 🌐 PHASE 1: UI Discovery Fleet (The Whole Picture First via DOM)
*Lead Orchestrator dispatches parallel exploration subagents to traverse all 11 tab groups using Playwright DOM automation.*

```
Subagent Fleet Dispatch:
• Agent 1-A: Group 1 (Data Hub) + Group 2 (Equities & Korea Flows)
• Agent 1-B: Group 3 (Rates & Yield Curves) + Group 4 (FX Volatility & Carry)
• Agent 1-C: Group 5 (Macro Context & Policy) + Group 6 (Cross-Asset Evidence)
• Agent 1-D: Group 7 (Quantitative Sourcing) + Group 8 (Trade Design & Pricing)
• Agent 1-E: Group 9 (Multi-Asset Backtest) + Group 10 (Commodities) + Group 11 (AI Quant Lab)
```

**Subagent Instructions**:
- Must launch Playwright and navigate directly through each tab DOM URL (`http://localhost:8050/...`).
- Execute DOM mouse clicks, select options, enter text into inputs, and click calculation buttons.
- Read DOM nodes (`.dash-fe-error`, `.js-plotly-plot`, `tbody tr`, `.alert`) and console logs.
- Append all findings to `audit.json`.

**Lead Orchestrator Consolidation**:
- Ingests all subagent logs into a central ledger (`audit.json` / `progress.md`).
- Classifies each defect by layer (Layer 1 DAO, Layer 2 Math/Engine, Layer 3 Dash UI) and builds the **Global Dependency Graph**.
- Identifies **Independent Root Causes** (Layer 1/2 bugs that break multiple downstream tabs) and creates prioritized, atomic task units.

---

### 🔁 PHASE 2: Subagent-Driven Remediation Loop (`subagent-driven-development`)
*For each prioritized independent task, the Lead Orchestrator dispatches a dedicated Implementer Subagent and a Task Reviewer Subagent.*

#### 1. Implementer Subagent Dispatch
*Execution Workflow*:
- **Step 1 (`systematic-debugging`)**: Trace error from callback to engine/DAO; formulate and verify root-cause hypothesis.
- **Step 2 (`test-driven-development`)**:
  - Write failing unit/regression test in `tests/` (**RED**).
  - Verify JSON serialization in test: `json.dumps(fig.to_plotly_json())` or `json.dumps(callback_output)`.
  - Implement minimal clean fix in calculation engine (**GREEN**).
  - Wrap callback with defensive `try-except` boundary returning `dbc.Alert` on edge errors (**DEFENSIVE WRAPPER**).
  - Refactor without breaking signatures (**REFACTOR**).
- **Step 3 (`verification-before-completion`)**:
  - Run `pytest` to confirm 0 failures.
  - **Execute Live Playwright DOM Proof**: Run the DOM verification script against the live dashboard at `http://localhost:8050/`. Assert that `.js-plotly-plot` has height > 0, table rows > 0, and `.dash-fe-error` count == 0.
- *Deliverable*: Git diff, pytest output, and **Playwright DOM execution log showing live DOM assertion pass**.

#### 2. Task Reviewer Subagent Dispatch
*Audit Checks*:
- Spec compliance & root-cause elimination.
- Non-breaking signature contracts preserved.
- Zero dummy dictionaries or synthetic generators.
- Callback JSON serialization safety verified.
- Defensive error boundary wrapper (`dbc.Alert`) in place.
- **MANDATORY**: Checks that **Playwright DOM execution log** is provided and confirms live DOM elements rendered with 0 errors. **REJECTS immediately if only terminal pytest logs are provided.**
*Decision*: If issues are found, Orchestrator dispatches a targeted fix subagent. Once approved, task is marked complete in `progress.md`.

---

### 🏛️ PHASE 3: Parallel Institutional Audit Council via Live DOM (Termination Gate)
*Once all software bugs in `audit.json` are resolved, the Lead Orchestrator dispatches 5 specialized Verification Subagents in parallel to inspect live DOM outputs across all 48 tabs.*

```
Parallel Audit Council Subagents (Live DOM Inspection):
1. Subagent A: Fixed Income, Rates & Yield Curves Protocol
2. Subagent B: FX Volatility & Derivatives Surface Protocol
3. Subagent C: Quantitative Backtesting & MLE Protocol (mle-reviewer)
4. Subagent D: Market Data, DAO & Symbology Protocol (database-reviewer)
5. Subagent E: UI Latency, Caching & Error Boundary Protocol
```

#### Council Decision Gate:
- ❌ **IF ANY PROTOCOL REJECTS**: Subagent outputs a structured Discrepancy Ticket with DOM selector and tab URL $\to$ Lead Orchestrator queues a new atomic task $\to$ dispatches Phase 2 implementer subagent.
- ✅ **IF ALL 5 PROTOCOLS UNANIMOUSLY PASS (5/5 PASS VIA LIVE DOM)**: Lead Orchestrator compiles the final `walkthrough.md` report and declares the master goal complete.

---

## 📋 Execution Checklist for Lead Orchestrator

- [ ] **Phase 0: Environment Setup**
  - Verify Python `.venv312` and launch Dash server in background (`python launch_dashboard.py` or `./start_dashboard.ps1`).
  - Confirm `http://localhost:8050/` is active.
- [ ] **Phase 1: Dispatch UI Discovery Subagent Fleet via Playwright DOM**
  - Launch parallel exploration subagents driving the live DOM across tab groups 1–11.
  - Consolidate all DOM/callback/server errors into `audit.json`.
  - Build Global Dependency Graph and extract independent root-cause tasks.
- [ ] **Phase 2: Subagent-Driven TDD Remediation Loop**
  - Dispatch fresh implementer subagent per independent root cause (`systematic-debugging` $\to$ `test-driven-development` with JSON check $\to$ `verification-before-completion` with **Playwright DOM Execution Proof**).
  - Dispatch task reviewer subagent to audit diff and enforce DOM proof (rejecting python-only test claims).
  - Iterate until `audit.json` has 0 unresolved bugs.
- [ ] **Phase 3: Dispatch Parallel Institutional Audit Council via DOM**
  - Dispatch 5 verification subagents to inspect live DOM outputs (Rates, Vol, Backtesting/MLE, Data/DAO, UI Performance).
  - Remediate any flagged domain/mathematical discrepancies.
- [ ] **Phase 4: Master Sign-Off & Walkthrough Generation**
  - Generate comprehensive `walkthrough.md` containing full bug inventory resolutions, passing test suite logs, live DOM verification logs, and the 5-Subagent Institutional Certification.

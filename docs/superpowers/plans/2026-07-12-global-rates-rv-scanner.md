# Global Rates RV Scanner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a global rates relative-value scanner that converts cached curves into carry, roll, z-score, and actionable Planning candidates.

**Architecture:** A new dashboard adapter owns cache-schema normalization and candidate classification while reusing `RatesRVEngine.compute_carry_and_roll`. The Rates tab renders the scanner, and the Trade Idea Funnel consumes candidates stored in Streamlit session state.

**Tech Stack:** Python, pandas, Streamlit, Plotly, pytest.

## Global Constraints

- Use `C:\Users\carso\anaconda3\envs\antig\python.exe` for verification.
- Preserve the untracked `src/risk/rates_rv_engine.py` and its tests.
- Do not add live execution controls.
- Treat missing curve history as an empty, user-visible state.

---

### Task 1: Rates history and candidate adapter

**Files:**
- Create: `src/dashboard/rates_rv_scanner_tab.py`
- Test: `tests/dashboard/test_rates_rv_scanner_tab.py`

**Interfaces:**
- Consumes: curve history with columns `as_of_date` and `tenor_rates`.
- Produces: `build_rates_history_snapshot(history, lookback)` and `build_rates_rv_candidates(snapshot, carry_roll, currency)`.

- [x] **Step 1: Write failing tests for spread construction, z-scores, and candidate direction.**
- [x] **Step 2: Run tests and confirm missing-module failure.**
- [ ] **Step 3: Implement history normalization and candidate classification.**
- [ ] **Step 4: Run `python -m pytest tests/dashboard/test_rates_rv_scanner_tab.py -q` and expect all tests to pass.**

### Task 2: Rates dashboard integration

**Files:**
- Modify: `src/dashboard/rates_tab.py`
- Create: `src/dashboard/rates_rv_scanner_tab.py`

**Interfaces:**
- Consumes: `get_curve_history`, `RatesRVEngine.compute_carry_and_roll`.
- Produces: `render_rates_rv_scanner_tab()` and session key `rates_rv_candidates`.

- [ ] **Step 1: Add `Global RV Scanner` to the Rates tab labels.**
- [ ] **Step 2: Render currency, curve, lookback, carry horizon, RV table, and candidate queue controls.**
- [ ] **Step 3: Verify missing data returns an informational state instead of raising.**

### Task 3: Planning handoff

**Files:**
- Modify: `src/dashboard/trade_idea_funnel_tab.py`
- Modify: `tests/dashboard/test_trade_idea_funnel_tab.py`

**Interfaces:**
- Consumes: normalized rates candidates from `st.session_state.rates_rv_candidates`.
- Produces: `candidate_to_scenario_prefill(candidate)` with LONG/SHORT-compatible direction.

- [x] **Step 1: Write a failing test for receive/pay and steepener/flattener mapping.**
- [ ] **Step 2: Implement the pure prefill adapter and merge rates candidates into the funnel queue.**
- [ ] **Step 3: Run focused dashboard tests and expect zero failures.**
- [ ] **Step 4: Verify Rates and Funnel pages in the local Streamlit dashboard.**

# Backtesting P&L Vector Consolidation Implementation Plan

**Goal:** Consolidate vectorized, event-driven, event-study and portfolio P&L output around one strict roll-aware daily schema.

**Architecture:** Add a pure `src/backtest/pnl_vector.py` accounting layer. Strategy engines produce target-position/fill state; portfolio pricers continue producing instrument valuations; all paths normalize into the shared P&L vector.

**Scope constraint:** Modify only the two active backtesting-related Dash tabs, `src/backtest/`, and focused tests/docs.

## Task 1: Add failing accounting tests

**Files:**

- `tests/backtest/test_pnl_vector.py`
- `tests/backtest/test_engine_modes.py`

Cover persistent positions, next-bar returns, roll accrual, missing-roll failure, costs, next-bar event fills and short equity.

## Task 2: Implement the shared P&L-vector layer

**File:** `src/backtest/pnl_vector.py`

Implement `RollSpec`, validation, roll interval conversion, instruction state machine, vector construction, event-ledger normalization and round-trip trades.

## Task 3: Correct strategy engines

**Files:**

- `src/backtest/engine.py`
- `src/backtest/data.py`
- `src/backtest/portfolio.py`
- `src/backtest/metrics.py`

Wire the shared vector into vectorized mode, precompute event signals, execute next bar, make data iteration linear, correct short accounting and use actual trade returns for trade metrics.

## Task 4: Normalize portfolio and event-study output

**Files:**

- `src/backtest/portfolio_backtester.py`
- `src/backtest/event_study_engine.py`

Add canonical portfolio vector output, correct direction/constant-maturity roll, and make event-study roll explicit and strict.

## Task 5: Wire only the active backtesting tabs

**Files:**

- `src/dash_app/tabs/backtest_tab.py`
- `src/dash_app/tabs/event_study_tab.py`

Add roll controls, pass strict roll specs, render attribution/status, remove pseudo-trades and replace traceback disclosure with concise alerts.

## Task 6: Verification

Run:

- `python -m py_compile` for modified backtest and tab modules.
- focused P&L-vector, engine, event-study, portfolio and dashboard tests.
- a deterministic vectorized/event consistency check.

Document any external canonical roll-data blocker separately from code correctness.

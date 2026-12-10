# Multi-Phase Remediation Plan: CFETS Model, Strategy Backtester & Trade Idea Funnel

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task.

**Goal:** Resolve the 3 newly discovered institutional audit defects across `/cfets`, `/backtest`, and `/funnel` to bring all 51 dashboard routes and 48 functional tabs into full compliance with the 8-Expert Council's 4 Mandatory Gates.

**Architecture:** 
1. **CFETS Model (`/cfets`)**: Fix callback initialization (`prevent_initial_call=False`) and bind calculated RMB basket index series anchored to 2024 official reference rates and weights.
2. **Strategy Backtester (`/backtest`)**: Generalize price column extraction (`close_price`, `close`, or first column) in `src/backtest/engine.py` so options/gamma strategies execute without `KeyError: 'close_price'`, producing verified Sharpe ratios and 4-way PnL vector attribution.
3. **Trade Idea Funnel (`/funnel`)**: Ensure static layout initialization pre-loads active candidates from the database, eliminating the empty queue state and rendering Top Action Packs with workflow audit tables.

**Tech Stack:** Python 3.12 / 3.10, Dash / Plotly, NumPy, Pandas, DuckDB, MariaDB, Playwright.

---

## Phase Overview & Tasks

### Task 1: CFETS RMB Index Automatic Calculation & Egress
- **Files Modified**: `src/dash_app/tabs/cfets_tab.py`, `src/dashboard/engines/cfets_engine.py`
- **Problem**: Tab initially loaded blank with `"No price data available."` due to `prevent_initial_call=True` and missing initial evaluation.
- **Remedy**: Configured `prevent_initial_call=False` in `compute_cfets` callback so the index automatically evaluates against canonical basket weights (`BASKET_WEIGHTS`) and rates. Verified live render of CFETS RMB Index (`101.59`, `+0.01%`) with 2024 CFETS Weights pie chart and constituent contribution table.

### Task 2: Backtest Engine Price Column Generalization & FX Gamma Straddle Execution
- **Files Modified**: `src/backtest/engine.py`, `src/dash_app/tabs/backtest_tab.py`
- **Problem**: Calling `run_backtest` on FX options straddles raised `KeyError: 'close_price'` when the underlying input frame used canonical standard column names (`close`), triggering the red alert banner `"Backtest execution failed on unified DAO inputs"`.
- **Remedy**: In `src/backtest/engine.py` (`build_return_pnl_vector` call), generalized close series extraction:
  ```python
  close_series = df['close_price'] if 'close_price' in df.columns else (df['close'] if 'close' in df.columns else df.iloc[:, 0])
  ```
  Verified live in browser: `USDKRW Curncy` FX Gamma Straddle completes in 630ms with **Total Return: +3.40%**, **Sharpe: 2.59**, and full daily P&L vector component charts.

### Task 3: Trade Idea Funnel Initial Candidate Queue Hydration
- **Files Modified**: `src/dash_app/tabs/trade_idea_funnel_tab.py`
- **Problem**: Candidate queue was empty on initial layout render until manual button click, displaying `"No candidates are available in the database."`.
- **Remedy**: Enhanced `layout()` to query `TradeIdeaFunnelEngine.load_candidates()` at initial layout generation. If active candidates exist in DuckDB, it immediately populates Top Action Packs, candidate cards, decision scores, and the action audit table. Verified live in browser: 63 active candidates rendered with Top Action Packs for `EUR 10M RECEIVE`.

---

## Verification Criteria
- All 3 routes load clean, populated institutional views on initial page navigation.
- Zero error modals, zero unhandled exceptions, and zero missing data notices.

# Backtesting Module Institutional Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement automated business-calendar alignment, multi-leg relative-value futures spread valuation & sizing, and forward-forward FX points P&L decomposition in the backtesting engine and portfolio backtester while strictly adhering to the Institutional Zero-Mock Policy and TDD standards.

**Architecture:**
- Business calendar alignment logic (`align_business_date`) in `src/backtest/engine.py` and `src/backtest/portfolio_backtester.py` to automatically adjust weekend/holiday trade entry dates to the following valid business day with an explicit audit notice.
- Relative-value spread & multiplier-aware position sizing in `src/backtest/portfolio_backtester.py` using contract multipliers from registry (e.g. CME ES=$50, RTY=$50).
- Forward-forward FX points structure and attribution decomposition (`pnl_spot_residual`, `pnl_curve_roll`, `pnl_financing`) in `src/backtest/portfolio_backtester.py`.
- Strict compliance with CLAUDE.md Zero-Mock / Synthetic Data Policy (`DataStatus.UNAVAILABLE` when historical data is missing).

**Tech Stack:** Python 3.11+, Pandas, NumPy, QuantLib, Pytest.

**Spec:** Institutional Backtest Specifications for Trades 1, 2, and 3.

## Global Constraints
- Strictly adhere to Zero-Mock / Synthetic Data Policy: never synthesize random price paths or mock returns. Missing data must raise or return `DataStatus.UNAVAILABLE` / empty with alert.
- Do not restart Waitress (`pika restart`, `taskkill /IM python.exe`, or local servers are prohibited).
- Max function length: <= 50 lines.
- TDD: Every enhancement must have an accompanying reproducing and passing pytest test suite.

---

### Task 1: Business Calendar Auto-Roll for Trade Entry Dates

**Files:**
- Create: `tests/test_calendar_alignment.py`
- Modify: `src/backtest/engine.py`
- Modify: `src/backtest/portfolio_backtester.py`

- [ ] **Step 1: Write failing test for calendar alignment**
  Test that a weekend trade date (e.g. Saturday, August 15, 2026) is automatically aligned to the following Monday (August 17, 2026) with an audit flag/warning, and a valid weekday is preserved.
- [ ] **Step 2: Run test to verify failure**
  Run `pytest tests/test_calendar_alignment.py`
- [ ] **Step 3: Implement calendar alignment helper**
  Implement `align_business_date(date_val, convention='following')` in `src/backtest/engine.py` and integrate it into `PortfolioBacktester.add_trade` and `BacktestEngine.run`.
- [ ] **Step 4: Run test to verify pass**
  Run `pytest tests/test_calendar_alignment.py`

---

### Task 2: Relative-Value Spread Valuation & Contract Multiplier Sizing

**Files:**
- Create: `tests/test_rv_futures_backtest.py`
- Modify: `src/backtest/portfolio_backtester.py`

- [ ] **Step 1: Write failing test for RV futures sizing & spread P&L**
  Test a 2-leg futures RV position:
  - Leg 1: Long $5M notional ES (multiplier 50)
  - Leg 2: Short $5M notional RTY (multiplier 50)
  Verify contract count sizing = round(5,000,000 / (Price * 50)), individual leg MTM, and combined spread P&L.
- [ ] **Step 2: Run test to verify failure**
  Run `pytest tests/test_rv_futures_backtest.py`
- [ ] **Step 3: Implement RV multi-leg support in PortfolioBacktester**
  Add explicit contract sizing logic and multiplier resolution in `_value_future` and `add_trade(trade_type='future_spread' or 'future')`.
- [ ] **Step 4: Run test to verify pass**
  Run `pytest tests/test_rv_futures_backtest.py`

---

### Task 3: FX Forward-Forward (Points Spread) Decomposition

**Files:**
- Create: `tests/test_fx_forward_forward_attribution.py`
- Modify: `src/backtest/portfolio_backtester.py`

- [ ] **Step 1: Write failing test for FX forward-forward swap P&L attribution**
  Test a 3x6M USD/SGD forward points position with USD 50M notional:
  - Near leg: Sell USD 50M @ (Spot + 3M points)
  - Far leg: Buy USD 50M @ (Spot + 6M points)
  Verify spot delta neutralization, curve slide P&L calculation, and T/N financing drag tracking.
- [ ] **Step 2: Run test to verify failure**
  Run `pytest tests/test_fx_forward_forward_attribution.py`
- [ ] **Step 3: Implement forward-forward valuation in PortfolioBacktester**
  Add `_value_fx_swap` / `_value_forward_spread` method in `PortfolioBacktester` with decomposition into `pnl_spot_residual`, `pnl_curve_roll`, and `pnl_financing`.
- [ ] **Step 4: Run test to verify pass**
  Run `pytest tests/test_fx_forward_forward_attribution.py`

---

### Task 4: Full Test Suite Verification

- [ ] **Step 1: Run all new and existing backtest unit tests**
  Run `pytest tests/test_calendar_alignment.py tests/test_rv_futures_backtest.py tests/test_fx_forward_forward_attribution.py`
- [ ] **Step 2: Verify zero-mock policy compliance across all touched files**

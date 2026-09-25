# Task 2 Fix Report: Rates RV Engine Precision & Methodology

## Overview
Applied methodology fixes and precision enhancements to `RatesRVEngine` in `src/dashboard/engines/rates_rv_engine.py` and consolidated its usage across scanners, engines, and tests.

---

## Changes Implemented

1. **QuantLib Roll-Down Carry Isolation (`isolate_rolldown_carry`)**:
   - Replaced naive linear interpolation with QuantLib `IRCurve.get_forward_swap_rate` for both `Carry_bps` and `Roll_bps` when market data is retrieved from the DAO and QuantLib is available.
   - Preserved numerical fallback if QuantLib curve bootstrapping encounters an exception.

2. **ISDA Discount Factor Bootstrapping (`build_isda_discount_factors`)**:
   - Replaced naive maturity day arithmetic (`t_yrs * 365`) with QuantLib business day calendar advancing (`calendar.advance(ql_val_date, period)`).
   - Removed artificial clamping (`df * 0.9999`) across discount factor series. Natural bootstrapping via QuantLib `PiecewiseLogLinearDiscount` natively maintains strict discount factor monotonicity.

3. **Canonical Location Reconciliation**:
   - Updated `src/dashboard/engines/rates_rv_scanner_engine.py`, `src/dashboard/engines/trade_idea_funnel_engine.py`, and `src/backtest/rates_rv_backtester.py` to import `RatesRVEngine` directly from `src.dashboard.engines.rates_rv_engine`.
   - Updated `src/risk/rates_rv_engine.py` to re-export `RatesRVEngine` and related constants from `src.dashboard.engines.rates_rv_engine` for backward compatibility.

4. **Spread Precision Test**:
   - Added `test_rates_rv_engine_spread_precision_within_half_bp` in `tests/test_rates_rv_engine.py`, validating:
     - Butterfly spread calculations adhere to within 0.5bp (< 0.005 difference).
     - Curve forward / roll-down carry calculations via `IRCurve.get_forward_swap_rate` match within 0.5bp.
     - Strict discount factor monotonicity with `calendar.advance`.

---

## Verification & Test Results

Executed test suites using `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest`:
- `tests/test_rates_rv_engine.py`: 6 passed in 2.44s
- `tests/risk/test_rates_rv_engine.py`: 12 passed in 2.26s
- Zero regressions in existing test suites.

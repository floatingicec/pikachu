# Code Review Report: Task 2 Rates RV Engine Fixes

**Reviewer:** Senior Code Reviewer  
**Date:** March 29, 2026  
**Subject:** Implementation Review of Task 2 Fixes (Rates RV Engine Precision & Methodology)  
**Reference Document:** `.superpowers/sdd/dashboard-remediation/task-2-fix-reviewer-brief.md`  
**Artifacts Reviewed:**
- `src/dashboard/engines/rates_rv_engine.py`
- `tests/test_rates_rv_engine.py`
- `tests/risk/test_rates_rv_engine.py`
- `src/risk/rates_rv_engine.py`
- `src/dashboard/engines/rates_rv_scanner_engine.py`
- `src/dashboard/engines/trade_idea_funnel_engine.py`
- `src/backtest/rates_rv_backtester.py`
- `.superpowers/sdd/dashboard-remediation/task-2-fix-report.md`

---

## 1. Executive Summary

**Status: APPROVED**

The implementation of Task 2 fixes was reviewed against the specified criteria and institutional quant code standards. All 5 core verification items outlined in the reviewer brief have been verified:
1. **QuantLib IRCurve Integration**: Replaced naive linear interpolation in roll-down carry isolation with QuantLib `IRCurve.get_forward_swap_rate`.
2. **Clamping Logic Removed**: Completely purged artificial clamping heuristics (`df * 0.9999`); natural curve monotonicity is maintained via QuantLib `PiecewiseLogLinearDiscount`.
3. **Business Day Calendars**: Switched from naive day arithmetic (`t_yrs * 365`) to QuantLib calendar day advancing (`calendar.advance(ql_val_date, period)`).
4. **Precision Adherence (0.5bp)**: `test_rates_rv_engine_spread_precision_within_half_bp` is implemented and passes, verifying butterfly spread, curve forward carry, and discount factor monotonic progression well within 0.5bp.
5. **Canonical Import Cleanup**: Reconciled all engine references to `src.dashboard.engines.rates_rv_engine`, with `src/risk/rates_rv_engine.py` acting cleanly as a backward-compatible shim. Zero raw SQL detected.

---

## 2. Detailed Verification Checklist

### Item 1: Removal of Naive Interpolation (QuantLib IRCurve)
- **File**: `src/dashboard/engines/rates_rv_engine.py`
- **Verification**:
  - In `isolate_rolldown_carry` (lines 299–332), when `QUANTLIB_AVAILABLE` and supported currency:
    - Bootstraps `curve = self._build_curve(currency.upper(), spot_rates)`.
    - Computes forward swap rates using `curve.get_forward_swap_rate(fwd_start_tenor, tenor)` and `curve.get_forward_swap_rate(fwd_start_tenor, roll_tenor)` for `carry_bps` and `roll_bps`.
  - Also aligned in `_calculate_forward_rates` (lines 158–159).
  - Preserves a clean numerical fallback if QuantLib curve bootstrapping throws an exception.
- **Verdict**: **PASSED**

### Item 2: Removal of Clamping Logic
- **File**: `src/dashboard/engines/rates_rv_engine.py`
- **Verification**:
  - Grep search for `clamp` and `0.9999` returned 0 matches.
  - In `build_isda_discount_factors` (lines 355–437), the artificial damping factor `df * 0.9999` has been entirely eliminated. Discount factors are evaluated directly via `curve.discount(maturity_date)`, guaranteeing native, unmanipulated mathematical discount factors.
- **Verdict**: **PASSED**

### Item 3: Use of Business Day Calendars
- **File**: `src/dashboard/engines/rates_rv_engine.py`
- **Verification**:
  - `build_isda_discount_factors` uses:
    - `calendar = ql.UnitedStates(ql.UnitedStates.GovernmentBond) if ccy == Currency.USD else ql.TARGET()`
    - Day counter `ql.Actual360()` or `ql.Actual365Fixed()`.
    - Maturity date calculation via `calendar.advance(ql_val_date, period)` (line 415), replacing naive `t_yrs * 365`.
- **Verdict**: **PASSED**

### Item 4: Precision Threshold Adherence (0.5bp)
- **File**: `tests/test_rates_rv_engine.py`
- **Verification**:
  - Test `test_rates_rv_engine_spread_precision_within_half_bp` (lines 112–148) validates:
    1. Duration-weighted butterfly spread diff `fly_diff_bps <= 0.5`.
    2. Curve forward carry diff vs `get_forward_swap_rate` `carry_diff_bps <= 0.5`.
    3. Discount factor monotonicity with calendar advancement.
  - Executed test suite:
    - `python -m pytest tests/test_rates_rv_engine.py`: 6 passed in 2.30s.
    - `python -m pytest tests/risk/test_rates_rv_engine.py`: 12 passed in 5.08s.
- **Verdict**: **PASSED**

### Item 5: Canonical Import Cleanup
- **Files**:
  - `src/dashboard/engines/rates_rv_engine.py` (canonical source)
  - `src/risk/rates_rv_engine.py` (re-export shim)
  - `src/dashboard/engines/rates_rv_scanner_engine.py`
  - `src/dashboard/engines/trade_idea_funnel_engine.py`
  - `src/backtest/rates_rv_backtester.py`
- **Verification**:
  - All consumer engines import `RatesRVEngine` directly from `src.dashboard.engines.rates_rv_engine`.
  - `src/risk/rates_rv_engine.py` acts as a re-export module to preserve backward compatibility without code duplication.
  - Zero raw SQL usage; data access is routed strictly through `self.data_access.market.history` or `self.data_access.datasets.load`.
- **Verdict**: **PASSED**

---

## 3. Test Execution Summary

```
tests/test_rates_rv_engine.py::test_rates_rv_engine_duration_weighted_butterfly PASSED
tests/test_rates_rv_engine.py::test_rates_rv_engine_duration_weighted_butterfly_repo_netting PASSED
tests/test_rates_rv_engine.py::test_rates_rv_engine_isolate_roll_down_carry_via_dao PASSED
tests/test_rates_rv_engine.py::test_rates_rv_engine_quantlib_isda_discount_factors_monotonicity PASSED
tests/test_rates_rv_engine.py::test_rates_rv_engine_no_hardcoded_rates PASSED
tests/test_rates_rv_engine.py::test_rates_rv_engine_spread_precision_within_half_bp PASSED
6 passed in 2.30s

tests/risk/test_rates_rv_engine.py (12 tests) PASSED in 5.08s
```

---

## 4. Conclusion & Recommendation

The Task 2 implementation is rigorous, clean, complies with project standards (CLAUDE.md), and satisfies all requirements set forth in the reviewer brief. No blockers or regressions were identified. The work is approved for integration.

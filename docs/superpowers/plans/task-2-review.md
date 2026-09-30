# Task 2 Review: Analytical Engine Correction & xbbg Compatibility Verification

**Review Date:** 2026-09-22  
**Review Target:** Task 2 implementation of `xbbg` migration plan (`docs/superpowers/plans/2026-09-22-xbbg-migration-plan.md`)  
**Reviewed Engine File:** `src/dashboard/engines/rates_curve_engine.py`  
**Related Components & Tests:**
- `src/pricing/ql_rates.py`
- `tests/dashboard/test_rates_curve_engine.py`
- `tests/pricing/test_ql_rates.py`
- `tests/core/test_bloomberg_migration.py`

---

## 1. Executive Summary

Task 2 has been thoroughly reviewed against institutional quant standards, QuantLib curve bootstrapping mechanics, and project constraints.

**Verdict: APPROVED (ALL GATES PASSED)**

The implementation in `src/dashboard/engines/rates_curve_engine.py` fixes a critical bootstrapping defect where money market tenors were conflated with swaps, causing QuantLib pillar collisions. The outputs for zero rates, discount factor curves, and forward rate matrices were verified for mathematical precision and strict monotonicity across all supported currencies (`USD`, `EUR`, `HKD`, `CNH`, `SGD`). All 14 tests across the three test modules pass cleanly in the `antig` environment.

---

## 2. Detailed Verification

### Criterion 1: Tenor Assignment (Deposit vs. Swap)
- **Before:**
  In `build_auto_curve` under `"Bloomberg Live"`, incoming tenors from `ql_rates.fetch_curve` were assigned via:
  ```python
  md = self.create_sample_market_data(currency)
  md.swaps = [(k, v / 100) for k, v in curve_dict.items()]
  ```
  This created duplicate pillars between the sample market data deposits and the incoming curve tenors, leading to runtime failures (`RuntimeError: more than one instrument with pillar ...`).
- **After Fix:**
  A clean `MarketData` instance is created, correctly segregating money market deposits and interest rate swaps:
  ```python
  md = self.MarketData(
      currency=currency,
      valuation_date=_dt.date.today(),
      source=1,
  )
  for k, v in curve_dict.items():
      r = float(v) / 100.0
      if k.endswith("Y"):
          md.add_swap(k, r)
      elif k in ("ON", "TN", "1W", "2W", "3W", "1M", "2M", "3M", "6M", "9M", "12M"):
          md.add_deposit(k, r)
  ```
- **Evaluation:** Conforms to ISDA & QuantLib market standard curve bootstrapping conventions.

### Criterion 2: Robustness of Zero Rates, Discount Factors & Forward Matrix
Live calculation check on USD curve (`Log-Linear` interpolation):
- **Zero Rate Curve:** Smoothly term-structured from $5.3146\%$ ($1\text{M}$) to $3.9204\%$ ($10\text{Y}$).
- **Discount Factor Monotonicity:**
  - $1\text{M}$: $0.995581$
  - $3\text{M}$: $0.986546$
  - $6\text{M}$: $0.974352$
  - $12\text{M}$: $0.953487$
  - $2\text{Y}$: $0.919308$
  - $3\text{Y}$: $0.888219$
  - $5\text{Y}$: $0.826984$
  - $7\text{Y}$: $0.763325$
  - $10\text{Y}$: $0.672008$
  - **Result:** $DF(T_i) > DF(T_{i+1})$ holds strictly across all tenors ($\text{Strict Monotonicity} = \text{True}$).
- **Forward Rate Matrix:**
  Successfully calculated forward spreads for $1\text{M}\times3\text{M}$, $3\text{M}\times6\text{M}$, $6\text{M}\times12\text{M}$, $1\text{Y}\times2\text{Y}$, $2\text{Y}\times5\text{Y}$, and $5\text{Y}\times10\text{Y}$.
- **Multi-Currency Robustness:**
  Tested across all supported currencies (`USD`, `EUR`, `HKD`, `CNH`, `SGD`) under `Sample Data` and `Bloomberg Live` fallbacks — all returned `success=True`.

### Criterion 3: Test Suite Execution in `antig` Environment
Ran the full 14-test regression suite under `C:\Users\carso\anaconda3\envs\antig\python.exe` (`Python 3.10.20`, `QuantLib 1.41`):
```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/test_rates_curve_engine.py tests/pricing/test_ql_rates.py tests/core/test_bloomberg_migration.py -v
```

**Results:**
- `tests/dashboard/test_rates_curve_engine.py`: 5 passed
  - `test_build_auto_curve_sample_data` PASSED
  - `test_build_auto_curve_bloomberg_live_no_fallback_msg` PASSED
  - `test_build_auto_curve_bloomberg_live_fallback` PASSED
  - `test_build_auto_curve_exception_includes_fallback_msg` PASSED
  - `test_build_auto_curve_quantlib_not_installed` PASSED
- `tests/pricing/test_ql_rates.py`: 5 passed
  - `test_fetch_curve_resolves_ticker_field_alias` PASSED
  - `test_fetch_curve_returns_fallback_on_empty_bulkref` PASSED
  - `test_fetch_curve_returns_none_when_no_fallback` PASSED
  - `test_fetch_curve_handles_exception` PASSED
  - `test_create_ois_curve_low_rate_scaling` PASSED
- `tests/core/test_bloomberg_migration.py`: 4 passed
  - `test_bdp_facade_with_xbbg` PASSED
  - `test_bdp_facade_single_field_value_compat` PASSED
  - `test_bdh_facade_with_xbbg` PASSED
  - `test_bulkref_and_bds_facade_with_xbbg` PASSED

**Total: 14 passed in 4.52s (0 failed, 0 errors).**

---

## 3. Findings & Recommendation

1. **Bug Resolution:** The deposit vs swap segregation in `RatesCurveEngine.build_auto_curve` completely resolves the QuantLib duplicate pillar conflict.
2. **Defensive Fallback:** Fallback messages and graceful static configuration fallback in `ql_rates` ensure UI stability under live Bloomberg connection drops.
3. **No Regressions:** Bloomberg facade routing via `xbbg` maintains full backward compatibility for `bdp`, `bdh`, and `bulkref`/`bds`.

**Conclusion:** Task 2 implementation is certified institutional-grade and ready for merge.

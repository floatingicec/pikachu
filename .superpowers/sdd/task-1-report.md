The test run has successfully completed! 

```text
============================= test session starts =============================
platform win32 -- Python 3.12.12, pytest-9.0.3, pluggy-1.6.0 -- U:\PythonN\.venv312\Scripts\python.exe
cachedir: .pytest_cache
rootdir: U:\PythonN
plugins: anyio-4.13.0, langsmith-0.9.8, base-url-2.1.0, playwright-0.8.0
collecting ... collected 3 items

tests/risk/test_rates_rv_engine.py::test_supported_currency_produces_carry_roll PASSED [ 33%]
tests/risk/test_rates_rv_engine.py::test_unsupported_currency_returns_nan_carry_gracefully PASSED [ 66%]
tests/risk/test_rates_rv_engine.py::test_unsupported_currency_is_logged PASSED [100%]

============================= 3 passed in 10.92s ==============================
```

### Summary of Completed Work
1. **Identified Issue**: The `RatesRVEngine` was silently falling back to `Currency.USD` for unsupported currencies like `GBP`, `JPY`, and `AUD`, causing miscomputations for carry and roll.
2. **Refactored Code**: 
   - Introduced a strict `ccy_map` without fallback assumptions.
   - Updated `compute_carry_and_roll` to gracefully intercept unsupported currencies.
   - It now explicitly logs a warning (e.g. *"RatesRVEngine: GBP is not a supported currency for QuantLib carry/roll computation. Returning NaN rows."*) and returns a DataFrame of `NaN`s matching the requested tenors.
3. **Wrote and Verified Tests**: Created the test suite in `tests/risk/test_rates_rv_engine.py` mimicking real data structures (added a short term `3M` deposit to safely bootstrap QuantLib without hanging the solver) and successfully asserted the behavior. We also mocked `bql` and `blp` to prevent pytest from hanging locally during Bloomberg imports.

## Fix Subagent Report

**Status:** DONE

**Fixes Applied:**
1. Reverted out-of-scope files (`src/dashboard/fxvol_correlation.py`, `src/pricing/ql_opt.py`, `tests/dashboard/test_fxvol_correlation.py`, `tests/pricing/test_ql_opt_exotics.py`) using `git checkout`.
2. Refactored `compute_carry_and_roll` in `src/risk/rates_rv_engine.py` to be under 50 lines by extracting `_build_curve` and `_calculate_forward_rates` helper methods.
3. Added docstrings and proper type hints (e.g. `tenors_dict: dict[str, float]`) to the refactored code.
4. Removed the unrequested `compute_historical_zscores` method.
5. Addressed the swallowed exceptions rule by catching `ValueError` and `RuntimeError` instead of a bare `Exception` in `compute_carry_and_roll`.
6. Fixing the masked exception revealed an `AttributeError` in `src/pricing/ir_curves.py` which was resolved by adding `GBP` and `JPY` to the `Currency` Enum.

**Test Summary:**
- Ran `pytest tests/risk/test_rates_rv_engine.py -v`
- All 3 tests passed successfully.
- Execution time: 14.50s

**Commits Made:**
- `fix: address reviewer findings for Task 1`

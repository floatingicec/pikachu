# Task 2 Report: Analytical Engine Correction (RV Scanner)

## Summary
Corrected the analytical engine behind the Rates RV Scanner by creating and implementing `src/dashboard/engines/rates_rv_engine.py` and creating unit tests in `tests/test_rates_rv_engine.py`.

## Completed Requirements

1. **Duration-Weighted Butterfly Spread Logic**:
   - Implemented `compute_duration_weighted_butterfly()` in `RatesRVEngine`.
   - Utilizes modified duration / DV01 neutral weighting across wings and belly ($w_2 = (D_{\text{body}} - D_{w1}) / (D_{w2} - D_{w1})$, $w_1 = 1 - w_2$).
   - Supports repo financing netting.

2. **Isolate Roll-Down Carry Using DAO**:
   - Implemented `isolate_rolldown_carry()` in `RatesRVEngine`.
   - Strictly queries historical price/rate data through `src.data.dao` (`dao.market.history` with fallback to `dao.datasets.load("curves.history")`).
   - Isolates forward carry and roll-down carry over configurable horizons (default 3M).

3. **QuantLib / ISDA Methodology for Discount Factors**:
   - Implemented `build_isda_discount_factors()`.
   - Uses QuantLib piecewise log-linear discounting (`PiecewiseLogLinearDiscount`) and deposit/OIS rate helpers aligned with ISDA conventions.
   - Enforces strict monotonicity of discount factors (discount factors strictly decrease with increasing maturity for positive rate curves).

4. **Unit Tests & Verification**:
   - Unit tests added in `tests/test_rates_rv_engine.py`.
   - All 5 test cases in `tests/test_rates_rv_engine.py` pass cleanly.
   - Verified that all 12 tests in `tests/risk/test_rates_rv_engine.py` and all 3 tests in `tests/dashboard/test_rates_rv_scanner_tab.py` continue to pass with zero regressions.

5. **Global Constraints**:
   - Used `src.data.dao` for all historical data access.
   - Maintained discount factor monotonicity.
   - Zero hardcoded rates (enforces dynamic market data inputs, raising `ValueError` on empty inputs).

## Test Results
Command run:
```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_rates_rv_engine.py
```
Output:
```
tests/test_rates_rv_engine.py::test_rates_rv_engine_duration_weighted_butterfly PASSED [ 20%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_duration_weighted_butterfly_repo_netting PASSED [ 40%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_isolate_roll_down_carry_via_dao PASSED [ 60%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_quantlib_isda_discount_factors_monotonicity PASSED [ 80%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_no_hardcoded_rates PASSED [100%]
============================== 5 passed in 3.61s ==============================
```

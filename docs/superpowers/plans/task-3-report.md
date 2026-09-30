# Task 3 Report: FX Scanner Financial Integrity & xbbg Migration Fix

## 1. Executive Summary
As part of the Dashboard Remediation (Task 3), `src/dashboard/engines/fx_scanner_engine.py` and its regression tests in `tests/dashboard/engines/test_fx_scanner_engine.py` were audited and updated to ensure strict compliance with:
- The new `xbbg`-based institutional Bloomberg API facade.
- Strict PBOC/CFETS official fixing alignment (`CNY F043 Curncy`) with real-time `bdp` fallback.
- Gaussian $N(0, 1)$ Z-score parameter validation and extreme outlier/non-finite protection.
- Complete resilience against missing, empty, or `NaN` data from Bloomberg sources without engine crashes.
- Sub-daily metric freshness checks using `pd.Timestamp` math.
- Trade deduplication governed by DAO instrument metadata and canonical symbology.

All 17 related tests pass cleanly in the `antig` Python environment.

---

## 2. Key Architecture & Code Remediation

### 2.1 xbbg Facade & Bloomberg Provider Interaction
- **Canonical DAO Access**: Rates and historical time-series queries route through `dao.market.history(...)` with zero raw SQL.
- **xbbg / bdp Fixing Fallback (`fetch_live_fixing_via_bdp`)**:
  When historical table entries are missing or contain `NaN`, the engine invokes `fetch_live_fixing_via_bdp(PBOC_FIXING_SYMBOL)` which leverages `src.core.api_bloomberg.bdp` (powered by `xbbg.blp.bdp`).
  - Correctly extracts `PX_LAST` or `value` from either pivoted or long results.
  - Returns `None` on connection or query failures without raising uncaught exceptions.

### 2.2 PBOC / CFETS Official Fixing Alignment
- **Canonical Tickers**:
  - Official PBOC fixing: `CNY F043 Curncy`
  - Onshore Spot: `USDCNY Curncy`
  - Offshore Spot: `USDCNH Curncy`
  - Forward Points: `USDCNHH1M Curncy`
  - NDF: `CCN+1M Curncy`
- **Fixing Basis**:
  Computes the official fixing differential in basis points:
  $$\text{fixing\_diff\_bps} = \frac{\text{spot} - \text{fixing}}{\text{fixing}} \times 10,000$$

### 2.3 Bloomberg Data Resilience (NaN / Empty Handling)
- Added sanitization `series.replace([np.inf, -np.inf], np.nan)`.
- When all elements are NaN or the market history payload is empty, the engine cleanly returns empty DataFrames / Series of NaNs rather than crashing.
- `validate_zscore()` safely catches `NaN`, `np.inf`, `-np.inf`, and values exceeding the 5-sigma boundary ($|z| > 5.0$).

### 2.4 Sub-Daily Freshness & Timestamp Math
- Uses `pd.Timestamp` to compute elapsed hours between `as_of_reference` and the latest `analysis_date`.
- Accurately detects staleness exceeding `max_staleness_hours` (e.g. 24.0h) and returns an explicit `FXScanResult` with `is_fresh=False` and status message rather than displaying stale cache.

### 2.5 Trade Deduplication
- `filter_duplicate_trades()` maps candidate tickers through `dao.reference.resolve_canonical()`.
- Validates canonical symbols against `dao.reference.instruments()`.
- Eliminates alias duplicates (e.g. `USDJPY`, `USD/JPY`, `USDJPY Curncy`), guaranteeing uniqueness.

---

## 3. Test Verification (`antig` Environment)

Target test suite executed:
```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/engines/test_fx_scanner_engine.py tests/test_rates_rv_engine.py tests/dashboard/test_dash_trade_scanner_tab.py tests/dashboard/test_trade_scanner_confidence.py
```

Output:
```
============================= test session starts =============================
platform win32 -- Python 3.10.20, pytest-9.0.3, pluggy-1.6.0 -- C:\Users\carso\anaconda3\envs\antig\python.exe
cachedir: .pytest_cache
rootdir: \\192.168.8.113\Prive\PythonN
configfile: pytest.ini
plugins: anyio-4.12.1, dash-4.4.0, langsmith-0.10.2, base-url-2.1.0, playwright-0.8.0
collecting ... collected 17 items

tests/dashboard/engines/test_fx_scanner_engine.py::test_fx_scanner_fetch_spot_and_forward_rates_strict_pboc_cfets PASSED [  5%]
tests/dashboard/engines/test_fx_scanner_engine.py::test_fx_scanner_xbbg_facade_bdp_fixing_fallback PASSED [ 11%]
tests/dashboard/engines/test_fx_scanner_engine.py::test_fx_scanner_nan_and_empty_bloomberg_data_resilience PASSED [ 17%]
tests/dashboard/engines/test_fx_scanner_engine.py::test_fx_scanner_deduplicate_trades_using_dao_metadata PASSED [ 23%]
tests/dashboard/engines/test_fx_scanner_engine.py::test_fx_scanner_validate_zscore_canonical_normal_distribution PASSED [ 29%]
tests/dashboard/engines/test_fx_scanner_engine.py::test_fx_scanner_sub_daily_freshness_and_staleness PASSED [ 35%]
tests/dashboard/engines/test_fx_scanner_engine.py::test_fx_scanner_run_scan_with_empty_or_nan_carry_data PASSED [ 41%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_duration_weighted_butterfly PASSED [ 47%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_duration_weighted_butterfly_repo_netting PASSED [ 52%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_isolate_roll_down_carry_via_dao PASSED [ 58%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_quantlib_isda_discount_factors_monotonicity PASSED [ 64%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_no_hardcoded_rates PASSED [ 70%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_spread_precision_within_half_bp PASSED [ 76%]
tests/dashboard/test_dash_trade_scanner_tab.py::test_trade_scanner_maps_dao_carry_columns_to_display_rows PASSED [ 82%]
tests/dashboard/test_dash_trade_scanner_tab.py::test_trade_scanner_maps_dao_signal_columns_to_display_rows PASSED [ 88%]
tests/dashboard/test_trade_scanner_confidence.py::test_trade_scanner_uses_explicit_confidence PASSED [ 94%]
tests/dashboard/test_trade_scanner_confidence.py::test_trade_scanner_does_not_invent_missing_confidence PASSED [100%]

============================= 17 passed in 3.02s ==============================
```

All verification criteria for Task 3 have been met without regressions.

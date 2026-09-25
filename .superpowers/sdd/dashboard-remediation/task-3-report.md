# Task 3 Report: FX Scanner Financial Integrity Fix

## Objective
Implement financial integrity remediation for the FX Trade Scanner as specified in `.superpowers/sdd/dashboard-remediation/task-3-brief.md`:
1. Use `src.data.dao` to fetch FX spot and forward rates, ensuring strict PBOC/CFETS official fixing alignment.
2. Filter duplicate trades using the DAO instrument metadata.
3. Validate Z-scores against canonical Normal distribution parameters $N(0, 1)$.
4. Add comprehensive unit tests in `tests/test_fx_scanner_engine.py` ensuring metric freshness, real-time enforcement, and trade uniqueness.
5. Adhere to global constraints: zero raw SQL, canonical symbology, no stale cache.

## Changes Implemented

1. **Analytical Engine Implementation (`src/dashboard/engines/fx_scanner_engine.py`):**
   - **PBOC/CFETS Fixing Alignment:**
     - Implemented `fetch_fx_rates()` fetching spot and forward prices via `dao.market.history()`.
     - Explicitly incorporates official PBOC fixing reference rates (`CNY F043 Curncy`), onshore/offshore spot (`USDCNY Curncy`, `USDCNH Curncy`), forward points (`USDCNHH1M Curncy`), and NDF (`CCN+1M Curncy`).
     - Calculates basis and fixing deviations in basis points (`fixing_diff_bps = (spot - fixing) / fixing * 10,000`).
   - **Trade Deduplication via DAO Instrument Metadata:**
     - Implemented `filter_duplicate_trades()` querying `dao.reference.instruments()`.
     - Maps raw ticker aliases and slash notations (e.g., `USD/JPY`, `USDJPY`, `USDJPY Curncy`) to canonical storage representations using `dao.reference.resolve_canonical()`.
     - Verifies candidate inclusion against the DAO-governed instrument universe and eliminates duplicate entries, ensuring exactly one clean idea per canonical instrument.
   - **Gaussian $N(0, 1)$ Z-Score Validation:**
     - Implemented `validate_zscore()`, `compute_validated_zscore()`, and `calculate_normal_pvalue()` using error function `erf()`.
     - Enforces finite checks, rejects extreme unphysical outliers (> 5 sigma), and gracefully handles zero-variance / degenerate inputs.
   - **Real-Time Freshness Enforcement:**
     - Implemented `run_fx_scan(as_of_date, max_staleness_hours)`.
     - Checks timestamp boundaries on datasets (`analytics.fx_carry.latest`), flagging stale data when timestamps exceed the allowed SLA window rather than serving stale cache.

2. **Unit Test Suite (`tests/test_fx_scanner_engine.py`):**
   - Followed strict TDD (Red-Green-Refactor).
   - `test_fx_scanner_fetch_spot_and_forward_rates_strict_pboc_cfets`: Verifies DAO market history querying, spot/forward extraction, and strict PBOC central parity fixing calculation.
   - `test_fx_scanner_deduplicate_trades_using_dao_metadata`: Verifies filtering of duplicate pair aliases down to unique canonical DAO instruments.
   - `test_fx_scanner_validate_zscore_canonical_normal_distribution`: Validates standard normal percentiles, degenerate variance handling, and outlier rejection.
   - `test_fx_scanner_metric_freshness_and_real_time`: Verifies freshness detection vs stale dataset handling.
   - `test_fx_scanner_no_raw_sql_and_canonical_symbology`: Enforces zero raw SQL and canonical symbol formatting.

## Verification & Test Results
Command executed:
```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_fx_scanner_engine.py tests/test_rates_rv_engine.py tests/dashboard/test_dash_trade_scanner_tab.py tests/dashboard/test_trade_scanner_confidence.py
```
Output:
```
============================= 15 passed in 3.92s ==============================
tests/test_fx_scanner_engine.py::test_fx_scanner_fetch_spot_and_forward_rates_strict_pboc_cfets PASSED [  6%]
tests/test_fx_scanner_engine.py::test_fx_scanner_deduplicate_trades_using_dao_metadata PASSED [ 13%]
tests/test_fx_scanner_engine.py::test_fx_scanner_validate_zscore_canonical_normal_distribution PASSED [ 20%]
tests/test_fx_scanner_engine.py::test_fx_scanner_metric_freshness_and_real_time PASSED [ 26%]
tests/test_fx_scanner_engine.py::test_fx_scanner_no_raw_sql_and_canonical_symbology PASSED [ 33%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_duration_weighted_butterfly PASSED [ 40%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_duration_weighted_butterfly_repo_netting PASSED [ 46%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_isolate_roll_down_carry_via_dao PASSED [ 53%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_quantlib_isda_discount_factors_monotonicity PASSED [ 60%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_no_hardcoded_rates PASSED [ 66%]
tests/test_rates_rv_engine.py::test_rates_rv_engine_spread_precision_within_half_bp PASSED [ 73%]
tests/dashboard/test_dash_trade_scanner_tab.py::test_trade_scanner_maps_dao_carry_columns_to_display_rows PASSED [ 80%]
tests/dashboard/test_dash_trade_scanner_tab.py::test_trade_scanner_maps_dao_signal_columns_to_display_rows PASSED [ 86%]
tests/dashboard/test_trade_scanner_confidence.py::test_trade_scanner_uses_explicit_confidence PASSED [ 93%]
tests/dashboard/test_trade_scanner_confidence.py::test_trade_scanner_does_not_invent_missing_confidence PASSED [100%]
```

## Compliance Check
- [x] Data access strictly via `src.data.dao` (`dao.market.history`, `dao.reference.instruments`, `dao.datasets.load`).
- [x] Zero raw SQL.
- [x] Strict canonical symbology (`resolve_canonical`, yellow keys `Curncy`).
- [x] Strict PBOC/CFETS fixing alignment (`CNY F043 Curncy`).
- [x] Z-score distribution validation against Gaussian $N(0, 1)$.
- [x] Real-time freshness enforcement.

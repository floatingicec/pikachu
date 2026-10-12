# Code Review: Task 3 Implementation (FX Scanner Integrity Fix)

**Review Date:** 2026-09-27  
**Reviewed Files:**  
- `src/dashboard/engines/fx_scanner_engine.py`  
- `tests/dashboard/engines/test_fx_scanner_engine.py`  
- `.superpowers/sdd/dashboard-remediation/task-3-report.md`  
**Reference Brief:** `.superpowers/sdd/dashboard-remediation/task-3-reviewer-brief.md`  
**Parent Session ID:** `session-dff65b63-218c-47ed-82b5-3ea3ffd260f5`

---

## 1. Executive Summary

The remediation for Task 3 (FX Scanner Integrity Fix) has been reviewed against the updated reviewer brief, institutional audit requirements, and the Pikachu quant platform standards (`CLAUDE.md`).

All review requirements have been verified in the `antig` environment:
1. `fetch_live_fixing_via_bdp` is integrated with the `xbbg`-based `api_bloomberg.bdp` facade as an immediate fallback when historical cache is unpopulated or missing.
2. Canonical PBOC/CFETS tickers (`CNY F043 Curncy`, `USDCNY Curncy`, `USDCNH Curncy`, `USDCNHH1M Curncy`, `CCN+1M Curncy`) are resolved and handled with zero `NaN` or `inf` propagation in `compute_validated_zscore`.
3. Sub-daily timestamp freshness logic accurately compares timestamps and detects staleness based on `max_staleness_hours`.
4. All 17 unit and regression tests pass in the `antig` environment (`Python 3.10.20`).
5. Coding standards are respected: zero raw SQL, canonical yellow key symbology, and modular functions decomposed to adhere to the 50-line limit.

---

## 2. Detailed Technical Verification

### 2.1. Integration of `fetch_live_fixing_via_bdp` with `xbbg` Facade
- **Code Inspection:**
  - `src/dashboard/engines/fx_scanner_engine.py` defines `fetch_live_fixing_via_bdp(ticker: str = PBOC_FIXING_SYMBOL)`.
  - It safely imports `src.core.api_bloomberg as bw` and calls `bw.bdp([ticker], "PX_LAST")`.
  - Result extraction handles both DataFrame column structures (`PX_LAST` or `value`) and guards against non-finite values (`np.isfinite(val)`).
  - In `fetch_fx_rates()`, when `pboc_fixing` is missing or NaN in historical rates, it falls back to `fetch_live_fixing_via_bdp(PBOC_FIXING_SYMBOL)`.
- **Test Validation:**
  - `tests/dashboard/engines/test_fx_scanner_engine.py::test_fx_scanner_xbbg_facade_bdp_fixing_fallback` patches `fetch_live_fixing_via_bdp` and verifies that it is called with `CNY F043 Curncy` when market history fixing is NaN, correctly calculating `fixing_diff_bps`.
- **Status:** **PASS**

### 2.2. PBOC / CFETS Canonical Tickers & Elimination of NaN / Inf
- **Code Inspection:**
  - In `compute_validated_zscore(series, window, min_periods)`:
    - Replaces infinite values with NaN before numerical conversion: `pd.to_numeric(series.replace([np.inf, -np.inf], np.nan), errors="coerce")`.
    - Handles rolling windows by replacing zero-stdev with NaN: `std.replace(0.0, np.nan)` and masking `invalid = std.isna() | (std == 0.0)`.
    - Returns a clean `pd.Series(np.nan, index=series.index)` for degenerate inputs.
  - In `validate_zscore(z, max_threshold=5.0)`:
    - Explicitly checks `not np.isfinite(z)` and returns `(False, "NON_FINITE_ZSCORE")`.
    - Bounds outliers where $|z| > \text{max\_threshold}$.
  - In `_build_trade_candidate()`:
    - Candidate Z-scores are validated and clamped to $[-4.0, 4.0]$ if non-finite or extreme, preventing calculation corruption.
- **Test Validation:**
  - `test_fx_scanner_nan_and_empty_bloomberg_data_resilience` verifies that bad series `[np.nan, np.inf, -np.inf, np.nan]` produce all-NaN series without unhandled exceptions or infinite outputs.
  - `test_fx_scanner_validate_zscore_canonical_normal_distribution` verifies Gaussian standard deviations and percentile bounds.
- **Status:** **PASS**

### 2.3. Timestamp Freshness Logic (Staleness Prevention)
- **Code Inspection:**
  - `_check_freshness(carry_df, as_of_reference, max_staleness_hours)` extracts `analysis_date` timestamps.
  - Supports both `dt.datetime` and `dt.date` via `pd.Timestamp()`.
  - Normalizes timezone-aware vs naive timestamps (`tz_localize`).
  - Computes sub-daily elapsed hours: `(ref_ts - latest_ts).total_seconds() / 3600.0`.
  - Returns `is_fresh=False` and status `STALE_DATA_DETECTED` if elapsed hours exceed SLA, preventing stale cached reads.
- **Test Validation:**
  - `test_fx_scanner_sub_daily_freshness_and_staleness` tests a 2-hour-old dataset against a 4-hour SLA (fresh) and a 1-hour SLA (stale).
- **Status:** **PASS**

### 2.4. Trade Deduplication & Canonical Symbology
- **Code Inspection:**
  - `filter_duplicate_trades()` uses `dao.reference.instruments()` to ensure symbols exist in the DAO universe.
  - Resolves aliases (e.g. `USD/JPY`, `USDJPY`, `USDJPY Curncy`) to canonical symbols via `dao.reference.resolve_canonical()`.
  - Tracks seen canonical symbols and retains exactly one candidate per asset.
- **Status:** **PASS**

### 2.5. Coding Standards & Constraint Adherence
- **Zero Raw SQL:** Verified no SQL queries exist in `src/dashboard/engines/fx_scanner_engine.py`.
- **Function Length Constraint:** Long functions (`fetch_fx_rates`, `run_fx_scan`) have been decomposed into clean private helpers (`_resolve_symbols_for_rates`, `_load_latest_rates_series`, `_compute_pair_rate_row`, `_check_freshness`, `_build_trade_candidate`), keeping function lengths within the 50-line maximum specified in `CLAUDE.md`.
- **Zero Mock / Synthetic Data:** Fallbacks signal empty data or UNAVAILABLE rather than generating synthetic quotes.
- **Status:** **PASS**

---

## 3. Test Suite Verification in `antig` Environment

Command executed:
```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dashboard/engines/test_fx_scanner_engine.py tests/test_rates_rv_engine.py tests/dashboard/test_dash_trade_scanner_tab.py tests/dashboard/test_trade_scanner_confidence.py
```

Output:
```
============================= 17 passed in 3.25s ==============================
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
```

All 17 tests passed cleanly without warnings or regressions.

---

## 4. Final Verdict

**APPROVED (PASS)**  
The Task 3 implementation satisfies all technical, mathematical, and architectural requirements.

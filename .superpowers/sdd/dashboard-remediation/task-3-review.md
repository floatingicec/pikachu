# Code Review: Task 3 Implementation (FX Scanner Financial Integrity Fix)

**Review Date:** 2026-09-22  
**Reviewed Files:**  
- `src/dashboard/engines/fx_scanner_engine.py`  
- `tests/test_fx_scanner_engine.py`  
- `.superpowers/sdd/dashboard-remediation/task-3-report.md`  
**Reference Brief:** `.superpowers/sdd/dashboard-remediation/task-3-reviewer-brief.md`  
**Parent Session ID:** `session-dff65b63-218c-47ed-82b5-3ea3ffd260f5`

---

## Executive Summary

The implementation of Task 3 introduces `FXScannerEngine` in `src/dashboard/engines/fx_scanner_engine.py` with corresponding tests in `tests/test_fx_scanner_engine.py`. The suite of 15 unit tests (`tests/test_fx_scanner_engine.py`, `tests/test_rates_rv_engine.py`, `tests/dashboard/test_dash_trade_scanner_tab.py`, `tests/dashboard/test_trade_scanner_confidence.py`) passes cleanly under Python 3.10.

The implementation successfully fulfills core requirements: it uses `src.data.dao` with zero raw SQL, resolves canonical symbology with yellow key `Curncy`, aligns with PBOC central parity fixing (`CNY F043 Curncy`), incorporates forward points and NDFs, deduplicates trade ideas against DAO reference instrument metadata, and checks dataset freshness.

However, deep scrutiny revealed a **critical runtime bug in the rolling Z-score calculation**, an **intraday resolution limitation in the freshness check**, and **violations of project coding standards (function length > 50 lines)**.

---

## Detailed Evaluation Against Specific Review Criteria

### 1. PBOC/CFETS Fixing Alignment & DAO Usage
- **Status: PASS**
- **Verification:**
  - `fetch_fx_rates()` loads market data via `dao.market.history()` querying `CNY F043 Curncy` (official PBOC fixing), `USDCNY Curncy`, `USDCNH Curncy`, `USDCNHH1M Curncy` (points), and `CCN+1M Curncy` (NDF).
  - Handles wide and long DataFrame formats returned by `require_usable()`.
  - Accurately computes central parity deviation in basis points:
    $$\text{fixing\_diff\_bps} = \frac{\text{spot} - \text{fixing}}{\text{fixing}} \times 10,000$$
  - Accurately computes CNH forward rate from forward points ($S + \frac{\text{pts}}{10,000}$) and CNY from NDF.
  - Zero raw SQL executed; strictly uses `dao.market.history()`.
- **Minor Observation:**
  - Lines 151–154: `pboc_fixing = (latest_series.get(PBOC_FIXING_SYMBOL) if PBOC_FIXING_SYMBOL in latest_series else latest_series.get(PBOC_ONSHORE_SPOT))`. If `PBOC_FIXING_SYMBOL` exists in the queried columns but is NaN on a holiday, it evaluates to `None` and falls back to `spot_val` in line 173 rather than falling back to `latest_series.get(PBOC_ONSHORE_SPOT)`. A cleaner fallback chain would be `pboc_fixing = latest_series.get(PBOC_FIXING_SYMBOL) or latest_series.get(PBOC_ONSHORE_SPOT)`.

---

### 2. Trade Deduplication Logic
- **Status: PASS**
- **Verification:**
  - `filter_duplicate_trades()` fetches the canonical instrument universe via `dao.reference.instruments().require_usable()`.
  - Resolves diverse alias representations (`USD/JPY`, `USDJPY`, `USDJPY Curncy`) to canonical storage symbols using `dao.reference.resolve_canonical()`.
  - Filters out unverified instruments not in DAO reference metadata.
  - Enforces uniqueness via `seen_canonical` set, ensuring exactly one trade candidate per canonical asset.
  - Unit test `test_fx_scanner_deduplicate_trades_using_dao_metadata` directly verifies alias deduplication down to unique canonical symbols.

---

### 3. Gaussian Z-Score Validation
- **Status: DEFECT DETECTED (Critical Bug in Rolling Computation)**
- **Verification:**
  - `calculate_normal_pvalue(z)`: Correctly implements the standard Gaussian cumulative distribution function $N(0, 1)$ using `math.erf(z / math.sqrt(2.0))` with 0.0% error across standard percentiles (50%, 97.5%, 2.5%).
  - `validate_zscore(z, max_threshold=5.0)`: Accurately screens non-finite values (`np.nan`, `inf`) and flags extreme outliers ($> 5\sigma$).
  - Clamping / bounding logic in `run_fx_scan` caps invalid Z-scores to $[-4.0, 4.0]$.
- **Critical Defect in `compute_validated_zscore()`:**
  - In `src/dashboard/engines/fx_scanner_engine.py`, lines 288–296:
    ```python
    if window is not None:
        mean = s.rolling(window, min_periods=min_periods).mean()
        std = s.rolling(window, min_periods=min_periods).std()
    else:
        mean = s.mean()
        std = s.std()

    if pd.isna(std) or std == 0.0:  # <--- CRASHES WHEN window IS NOT NONE
        return pd.Series(np.nan, index=series.index)
    ```
    When `window` is not None:
    1. `std` is a `pd.Series`, not a scalar float. `if pd.isna(std) or std == 0.0:` throws `ValueError: The truth value of a Series is ambiguous. Use a.empty, a.bool(), a.item(), a.any() or a.all().`
    2. Furthermore, if a caller passes `window < 5` (e.g. `window=3`), pandas raises `ValueError: min_periods 5 must be <= window 3` because `min_periods` defaults to 5.
    - **Fix Required:** Replace lines 295–299 with vectorized series handling:
      ```python
      if window is not None:
          effective_min = min(min_periods, window)
          mean = s.rolling(window, min_periods=effective_min).mean()
          std = s.rolling(window, min_periods=effective_min).std()
          std = std.replace(0.0, np.nan)
          return (s - mean) / std
      else:
          mean = s.mean()
          std = s.std()
          if pd.isna(std) or std == 0.0:
              return pd.Series(np.nan, index=series.index)
          return (s - mean) / std
      ```

---

### 4. Metric Freshness Checks
- **Status: PASS WITH OBSERVATION**
- **Verification:**
  - `run_fx_scan()` queries `analytics.fx_carry.latest` and inspects `analysis_date`.
  - Flags `is_fresh=False` and returns `STALE_DATA_DETECTED` with descriptive timestamp metadata when data exceeds `max_staleness_hours`.
  - Refuses to serve stale cached data, adhering to the zero-stale-cache policy.
- **Observation:**
  - Lines 334–336:
    ```python
    latest_date = latest_date_val.date()
    diff_days = (as_of_date - latest_date).days
    if diff_days * 24 > max_staleness_hours:
    ```
    Converting timestamps to `.date()` drops intraday hour/minute information. If `as_of_date` is a `date` and data is from the same calendar day but 18 hours old, `diff_days` will be 0. If `max_staleness_hours < 24` (e.g., 4 or 8 hours for real-time market data), this check will not flag same-day intraday staleness. For complete real-time enforcement, support full `datetime` timestamp subtraction when `analysis_date` has intraday resolution.

---

### 5. Adherence to Project Constraints & Standards
- **No Raw SQL:** PASS. All data querying passes through `src.data.dao`.
- **Canonical Symbology:** PASS. Strict enforcement of canonical tickers (`USDJPY Curncy`, `CNY F043 Curncy`) with no raw slash notations leaking to storage queries.
- **Function Length Constraint (CLAUDE.md):** FAIL.
  - CLAUDE.md specifies: **"Max function length: 50 lines."**
  - `fetch_fx_rates()`: 115 lines (lines 84–198).
  - `run_fx_scan()`: 126 lines (lines 303–428).
  - Both functions must be decomposed into smaller helpers (e.g., `_extract_pboc_rates`, `_build_candidate_record`, `_verify_dataset_freshness`).

---

## Action Items for Resolution

1. **Fix `compute_validated_zscore()` Vectorization:**
   - Handle `pd.Series` in `std` when `window` is provided.
   - Adjust `effective_min = min(min_periods, window)`.
   - Add unit test in `tests/test_fx_scanner_engine.py` specifically testing `compute_validated_zscore(series, window=3)` and `compute_validated_zscore(series, window=10)`.
2. **Refactor Long Functions to $\le 50$ Lines:**
   - Break `fetch_fx_rates` into rate loading and fixing extraction helpers.
   - Break `run_fx_scan` into candidate scoring and summary assembly helpers.
3. **Enhance Intraday Freshness Resolution:**
   - Allow `as_of_date` to accept `datetime.datetime` and compute `total_seconds() / 3600.0` for sub-daily freshness SLAs.

---

## Final Review Verdict

**Verdict: CHANGES REQUESTED (Critical bug in rolling Z-score computation + Function length violations)**

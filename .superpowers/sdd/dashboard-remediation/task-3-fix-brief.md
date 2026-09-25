# Task 3 Fix: FX Scanner Precision & Code Compliance

**Context:** The previous implementation had a series truth-value crash in Z-score computation, violated function length constraints (max 50 lines), and used an insufficient timestamp truncation.

**Files:**
- src/dashboard/engines/fx_scanner_engine.py

**Required Changes:**
1. **Z-Score Computation:** Refactor compute_validated_zscore to handle pd.Series properly using std.isna() or (std == 0.0). Ensure window logic respects min_periods.
2. **Function Length:** Refactor etch_fx_rates and un_fx_scan into modular sub-functions (each < 50 lines).
3. **Freshness:** Change timestamp logic to use pd.Timestamp.now() with sub-24h staleness checks.

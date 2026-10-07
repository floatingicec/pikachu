# Task 1 Brief: Strengthen Unit Test Contract for 8 Indicators

## Requirements
Modify `tests/analytics/test_macro_dislocation_radar.py`:
1. Assert `len(dislocations) == 8`.
2. For every item in `dislocations`, assert:
   - "theme", "asset", "current_val", "z_score", "direction", "status", "catalyst" in `d`.
   - `not math.isnan(d["z_score"])` and `not np.isnan(d["z_score"])`.
   - `"nan" not in str(d["current_val"]).lower()`.
3. Assert specific scale constraints:
   - For `d["asset"] == "Global Manufacturing PMI"`: `35.0 <= float(d["current_val"]) <= 65.0`.
   - For `d["asset"] == "US 10Y Breakeven"`: `"%" in d["current_val"]`.
   - For `d["asset"] == "US 2s10s Spread"`: `"bps" in d["current_val"]`.
4. Assert theme coverage contains:
   - "Rates Curve"
   - "Inflation"
   - "Global PMI"
   - "Growth Proxy"
   - "Credit Spread"
   - "Macro FX"
   - "Equity Volatility"
   - "Asian Basket"
5. Run `pytest tests/analytics/test_macro_dislocation_radar.py -v` to verify it fails with `AssertionError: Expected exactly 8 dislocation cards, got 6` (TDD Red).
6. Commit the failing test.

## Report File
Write full execution details to: `.superpowers/sdd/2026-10-08-macro-radar-expansion/task-1-report.md`

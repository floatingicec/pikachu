# Task 2 Brief: Implement 10Y Breakeven, Copper/Gold, and Global PMI Nowcast in Engine

## Requirements
Modify `src/analytics/engines/macro_monitor_engine.py`:
1. In `compute_cross_asset_dislocations(cls, lookback_days: int = 180, *, data_access=None)`:
   - Extend `symbols` list to:
     `['USGG2YR Index', 'USGG10YR Index', 'HYG US Equity', 'SPX Index', 'DXY Curncy', 'VIX Index', 'HG1 Comdty', 'XAU Curncy', 'USGGBE10 Index']`
2. Implement **US 10Y Breakeven Inflation Rate**:
   - Ticker: `USGGBE10 Index`
   - Clean extraction: `be = prices['USGGBE10 Index'].dropna()`
   - Rolling stats: 120-day lookback, `min_periods=min(30, len(be))`
   - Value: `f"{curr_be:.2f}%"`
   - Theme: `"Inflation"`
   - Asset: `"US 10Y Breakeven"`
   - Direction: `"Inflation Re-acceleration"` if $z > 0$ else `"Disinflationary Drift"`
   - Status: `"Inflation Unanchoring Risk"` if $z \ge 1.5$ else (`"Deflationary Drag"` if $z \le -1.5$ else (`"Elevated Pricing Pressures"` if $z \ge 0.8$ else (`"Sub-Target Softening"` if $z \le -0.8$ else `"Well-Anchored"`)))
   - Catalyst: `"Fed 2% inflation target credibility, energy commodity pass-through, and fiscal term premium."`
3. Implement **Copper / Gold Ratio (Growth Proxy)**:
   - Tickers: `HG1 Comdty` and `XAU Curncy`
   - Clean extraction & alignment:
     `hg = prices['HG1 Comdty'].dropna()`
     `xau = prices['XAU Curncy'].dropna()`
     `cg_comb = pd.DataFrame({'hg': hg, 'xau': xau}).ffill().dropna()`
     `cg_ratio = (cg_comb['hg'] / cg_comb['xau']) * 1000.0`
   - Rolling stats: 120-day lookback, `min_periods=min(30, len(cg_ratio))`
   - Value: `f"{curr_cg:.2f}"`
   - Theme: `"Growth Proxy"`
   - Asset: `"Copper / Gold Ratio"`
   - Direction: `"Reflation / Cyclical Expansion"` if $z > 0$ else `"Growth Slowdown / Safe Haven Demand"`
   - Status: `"Reflation Momentum"` if $z \ge 1.5$ else (`"Growth Contraction Alert"` if $z \le -1.5$ else (`"Cyclical Expansion"` if $z \ge 0.8$ else (`"Defensive Rotation"` if $z \le -0.8$ else `"Balanced Growth"`)))
   - Catalyst: `"Global manufacturing PMIs and copper supply vs real-rate-driven gold positioning."`
4. Implement **Market-Implied Global Manufacturing PMI Nowcast**:
   - Derive growth z-score:
     `z_cg` from Copper/Gold
     `z_spx` from SPX 63-day return z-score (or 0.0 if SPX unavailable)
     `z_credit` from HYG z-score (or 0.0)
     `z_growth = 0.5 * z_cg + 0.3 * z_spx + 0.2 * z_credit`
     `curr_pmi = min(65.0, max(35.0, 50.0 + 3.2 * z_growth))`
   - Value: `f"{curr_pmi:.1f}"`
   - Z-score: `round(z_growth, 2)`
   - Theme: `"Global PMI"`
   - Asset: `"Global Manufacturing PMI"`
   - Direction: `"Expansionary Tailwind"` if $curr_pmi \ge 50.0$ else `"Contractionary Headwind"`
   - Status: `"Accelerating Expansion"` if $curr_pmi \ge 53.0$ else (`"Industrial Recession Alert"` if $curr_pmi \le 47.0$ else (`"Moderate Expansion"` if $curr_pmi \ge 50.0$ else `"Mild Contraction"`))
   - Catalyst: `"Cyclical manufacturing new orders, global supply chain lead times, and industrial trade velocity."`
5. Append all 8 items, defensively clean up against any NaNs, and sort descending by absolute Z-score.
6. Run `pytest tests/analytics/test_macro_dislocation_radar.py -v` and confirm it PASSED (TDD Green).
7. Commit changes.

## Report File
Write full execution details to: `.superpowers/sdd/2026-10-08-macro-radar-expansion/task-2-report.md`

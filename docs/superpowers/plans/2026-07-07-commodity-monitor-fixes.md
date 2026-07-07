# Commodity Monitor Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve Commodity Monitor issues by ordering futures curve tickers correctly, removing mock fallback structures, and implementing true Bloomberg data logic.

**Architecture:** 
- Fix alphabetical ordering bug in `FuturesCurvePricer.get_futures_curve()` using `.reindex(tickers)`.
- Replace the static/unrealistic fallback in `src/dashboard/commodity_tab.py` with `pricer.get_futures_curve(commodity)`.
- Replace fake/mock commodity spreads in `CommoditySpreadPricer` with true Bloomberg data (using multi-ticker logic for Brent/WTI and Soybean Crush).
- Remove random-walk mock data generators from `PreciousMetalsPricer` and instead raise `ValueError` on failure, letting the dashboard display error/warning messages.
- Fix name error on undefined `weeks` in `render_fundamentals_tab()`.

**Tech Stack:** Python, Streamlit, Pandas, NumPy, Bloomberg API (pdblp), pytest.

---

### Task 1: Futures Curve Ordering & Dashboard Fallback

**Files:**
- Modify: `src/pricing/futures_curve.py`
- Modify: `src/dashboard/commodity_tab.py`

- [x] Fix the alphabetical ordering bug in `get_futures_curve` by reindexing the Bloomberg DataFrame with the raw tickers.
- [x] Update the dashboard fallback in `render_futures_curve_tab()` to call `pricer.get_futures_curve(commodity)` instead of a hardcoded 100.0 flat mock.

### Task 2: Spread Calculations & Mock Elimination

**Files:**
- Modify: `src/pricing/commodity_spreads.py`
- Modify: `src/pricing/precious_metals.py`
- Modify: `src/dashboard/commodity_tab.py`

- [x] Replace `BOC1 Comdty` Soybean Crush ticker with a dynamic calculation from `SM1 Comdty`, `BO1 Comdty`, and `S 1 Comdty`.
- [x] Fix the `Brent/WTI` spread ticker `CO1-CL1 Index` by fetching `CO1 Comdty` and `CL1 Comdty` and subtracting.
- [x] Remove the random walk mock data fallback in `PreciousMetalsPricer` and raise a `ValueError` if neither Bloomberg nor the database returns data.
- [x] Wrap `render_precious_metals_tab()` with a try-except block to display warning/error message.
- [x] Fix `weeks` NameError in `render_fundamentals_tab()`.

### Task 3: Verification

**Files:**
- No source changes.

- [ ] Reload `localhost:8503` in-app browser.
- [ ] Confirm Precious Metals tab displays live Gold Spot price (~$4150+).
- [ ] Confirm Futures Curves tab displays curves in chronological order (GC1 to GC12).
- [ ] Confirm Spreads tab loads all 5 spreads (including Brent/WTI and Crush) from Bloomberg.

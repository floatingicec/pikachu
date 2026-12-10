# BNP Phase 1 Analytics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add Phase 1 BNP-inspired analytics to Pikachu: Gold Bubble Monitor, FX MarFA PCA Screener, and Commodity Dislocation Monitor.

**Architecture:** Keep analytics in `src/risk` as deterministic pandas/NumPy modules with synthetic-data unit tests and optional live-data fetch wrappers. Wire them lazily into existing Streamlit commodity and cross-asset tabs without creating a standalone BNP MarFA universe or API.

**Tech Stack:** Python, pandas, NumPy, scikit-learn if available via existing environment, Streamlit, Plotly, pytest.

## Global Constraints

- Do not create `config/data/bnp_marfa_universe.json`, `src/data/bnp_marfa.py`, or a `BNP MarFA` DataHub universe.
- Do not generate mock/random dashboard signals for the new BNP modules; show empty/missing-data states instead.
- Remove active `USSW10 Curncy` references rather than inventing a replacement ticker.
- New analytics functions must be testable with synthetic DataFrames and must tolerate empty or insufficient data.
- Dashboard imports for new risk modules should stay inside render functions to preserve lazy tab startup.

---

## Task 1: Add Analytics Tests First

**Files:**
- `tests/risk/test_gold_lppls_monitor.py`
- `tests/risk/test_fx_marfa_pca_screener.py`
- `tests/risk/test_commodity_dislocation_monitor.py`

**Steps:**
1. Add tests for `compute_gold_bubble_monitor` using a steadily accelerating synthetic gold price series. Assert output contains `date`, `price`, `confidence`, `regime`, and `drawdown_from_peak`, and latest confidence is bounded `[0, 1]`.
2. Add tests for `compute_fx_marfa_screener` using five synthetic FX series. Assert summary and ranking output exist, include residual z-score columns, and sort by absolute z-score descending.
3. Add tests for `compute_commodity_dislocations` using synthetic commodity price columns. Assert ratio/spread z-score output is non-empty, bounded classifications are present, and missing inputs produce an empty DataFrame rather than an exception.
4. Run the three tests and confirm they fail because modules/functions do not exist yet.

**Command:**
`python -m pytest tests/risk/test_gold_lppls_monitor.py tests/risk/test_fx_marfa_pca_screener.py tests/risk/test_commodity_dislocation_monitor.py`

---

## Task 2: Implement Risk Analytics Modules

**Files:**
- `src/risk/gold_lppls_monitor.py`
- `src/risk/fx_marfa_pca_screener.py`
- `src/risk/commodity_dislocation_monitor.py`

**Steps:**
1. Implement `compute_gold_bubble_monitor(prices, window=126)` with a deterministic LPPLS-inspired proxy: rolling log-return acceleration, distance above moving average, realized-vol normalization, confidence clipped to `[0, 1]`, and BNP regime labels.
2. Implement `fetch_gold_price_history(days=900)` as an optional SQL wrapper returning `date`, `price`; return empty DataFrame on unavailable DB/dependencies.
3. Implement `compute_fx_marfa_screener(price_df, n_components=3, lookback=252)` using log returns, standardization, NumPy SVD PCA, reconstructed fair-value returns, cumulative residual z-scores, and latest ranking.
4. Implement `fetch_fx_price_history(days=900)` for the covered FX tickers with empty fallback.
5. Implement `compute_commodity_dislocations(price_df, lookback=252)` for available pairs/ratios: gold/silver ratio, Brent-WTI spread, copper-gold ratio, oil-gold ratio, copper-silver ratio. Return `metric`, `value`, `z_score`, `signal`, `available_inputs`.
6. Implement `fetch_commodity_price_history(days=900)` with empty fallback.
7. Run focused tests and confirm green.

---

## Task 3: Wire Dashboard Panels

**Files:**
- `src/dashboard/commodity_tab.py`
- `src/dashboard/cross_asset_tab.py`

**Steps:**
1. In `commodity_tab.py`, add sub-tabs for `Gold Bubble Monitor` and `Commodity Dislocations`.
2. Add `render_gold_bubble_monitor_tab()` with metrics for confidence, regime, drawdown, and a price/confidence Plotly chart.
3. Add `render_commodity_dislocation_tab()` with z-score table and bar chart.
4. In `cross_asset_tab.py`, add a fifth tab `FX MarFA PCA`.
5. Fix existing cross-asset tab index assignments while editing: CIP uses index 1, FX Correlation uses index 2, Funding Stress uses index 3, MarFA uses index 4.
6. Add `render_fx_marfa_pca_tab()` with explained-variance metrics, z-score ranking table, and bar chart.
7. Compile changed files.

---

## Task 4: Remove Active USSW10 References

**Files:**
- `config/data/universes.json`
- `json/universes.json`
- `json/instrument_master.json`
- `json/wind_route_map.json`
- `config/data/computed_instruments.json`

**Steps:**
1. Remove `USSW10 Curncy` from active universe lists and instrument master.
2. Remove `US 10y ASW` computed object from `computed_instruments.json` because it depends on `USSW10 Curncy` and no replacement ticker is approved.
3. Remove `USSW10 Curncy` route-map entry if present.
4. Verify JSON files parse.
5. Run DataHub/MARFA config tests.

---

## Task 5: Verification

**Commands:**
- `python -m pytest tests/risk/test_gold_lppls_monitor.py tests/risk/test_fx_marfa_pca_screener.py tests/risk/test_commodity_dislocation_monitor.py`
- `python -m pytest tests/data/test_bnp_marfa_universe.py`
- `python -m py_compile src/risk/gold_lppls_monitor.py src/risk/fx_marfa_pca_screener.py src/risk/commodity_dislocation_monitor.py src/dashboard/commodity_tab.py src/dashboard/cross_asset_tab.py`
- `python -m json.tool config/data/computed_instruments.json >/tmp/computed_instruments.json.check`
- `python -m json.tool json/instrument_master.json >/tmp/instrument_master.json.check`
- `python -m json.tool json/universes.json >/tmp/universes.json.check`
- `python -m json.tool config/data/universes.json >/tmp/config_universes.json.check`
- `rg "USSW10 Curncy|USSW10" config json src tests`

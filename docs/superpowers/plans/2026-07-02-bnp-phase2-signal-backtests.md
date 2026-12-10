# BNP Phase 2 Signal Backtests Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a BNP signal layer with full backtests for gold LPPLS regimes, FX MarFA residuals, and commodity dislocations.

**Architecture:** Build one orchestration module in `src/risk/bnp_signal_layer.py` that consumes Phase 1 outputs and returns normalized signal tables plus backtest dictionaries. Wire a new lazy Streamlit sub-tab in `src/dashboard/cross_asset_tab.py` to show combined signals and backtest stats/charts without mock data.

**Tech Stack:** Python, pandas, NumPy, Streamlit, Plotly, pytest-compatible direct function checks.

## Global Constraints

- Do not create a standalone BNP MarFA universe or DataHub accessor.
- Do not use random/mock live signals in dashboard fallbacks.
- Backtests must use shifted/next-day returns to avoid same-day look-ahead.
- Empty or insufficient inputs must return empty DataFrames, not exceptions.
- Keep dashboard imports lazy inside render functions.

---

## Task 1: Add Failing Tests

**Files:**
- `tests/risk/test_bnp_signal_layer.py`

**Interfaces Under Test:**
- `build_gold_signal(monitor_df, mode="flat_late") -> pd.DataFrame`
- `backtest_gold_signal(monitor_df, mode="flat_late") -> dict[str, pd.DataFrame]`
- `build_fx_marfa_signals(screener_result, threshold=1.5) -> pd.DataFrame`
- `backtest_fx_marfa(price_df, lookback=126, threshold=1.0, holding_days=5) -> dict[str, pd.DataFrame]`
- `build_commodity_signals(dislocation_df, threshold=1.5) -> pd.DataFrame`
- `backtest_commodity_dislocations(price_df, lookback=126, threshold=1.0, holding_days=5) -> dict[str, pd.DataFrame]`

**Steps:**
1. Write synthetic monitor data for gold with confidence values crossing no-bubble, early, and late regimes.
2. Assert gold signal maps early bubble to long and late bubble to risk warning/flat by default.
3. Assert gold backtest returns `returns`, `stats`, and `trades`; stats include `sharpe`, `max_drawdown`, `hit_rate`, and `sample_size`.
4. Write synthetic FX screener result with rich/cheap/neutral residual z-scores and assert normalized signal schema.
5. Write synthetic wide FX prices with a deliberately mean-reverting shock and assert backtest output is non-empty and daily exposure is bounded.
6. Write synthetic commodity dislocation table and assert leg/rationale mapping for high and low ratio signals.
7. Write synthetic commodity wide prices and assert pair backtest output is non-empty.
8. Run the test file and confirm it fails because `src.risk.bnp_signal_layer` does not exist.

**Command:**
`python -m pytest tests/risk/test_bnp_signal_layer.py`

Expected in this environment: pytest may fail before collection due missing `pytz` in shared `tests/conftest.py`; direct import checks will be used after implementation.

---

## Task 2: Implement `src/risk/bnp_signal_layer.py`

**Files:**
- `src/risk/bnp_signal_layer.py`

**Steps:**
1. Add helper `_empty_signals()` returning the normalized signal schema.
2. Add helper `_performance_stats(strategy_returns, benchmark_returns=None, turnover=None)` using 252-day annualization.
3. Add helper `_max_drawdown(cumulative_returns)`.
4. Implement `build_gold_signal()` from latest monitor row.
5. Implement `backtest_gold_signal()` with shifted position and buy-and-hold benchmark.
6. Implement `build_fx_marfa_signals()` from Phase 1 `ranking` output.
7. Implement rolling `backtest_fx_marfa()` by recomputing Phase 1 screener per date, creating z-score fade positions, normalizing by gross exposure, and applying positions to next-day log returns.
8. Implement `build_commodity_signals()` with explicit leg/rationale mapping.
9. Implement `backtest_commodity_dislocations()` with rolling z-score pair positions and next-day leg returns.
10. Implement `get_bnp_signal_dashboard()` that calls Phase 1 live fetchers and returns combined current signals plus available backtests.

---

## Task 3: Wire Dashboard

**Files:**
- `src/dashboard/cross_asset_tab.py`

**Steps:**
1. Add a `BNP Signals` tab after `FX MarFA PCA`.
2. Add `render_bnp_signals_tab()` with lazy import from `src.risk.bnp_signal_layer`.
3. Render summary cards for active signals, strongest signal, and risk warnings.
4. Render combined signal DataFrame.
5. Render expanders for Gold, FX, and Commodity backtest stats.
6. Render cumulative return Plotly charts when returns are available.
7. Ensure earlier tab import failures still do not abort the whole cross-asset tab.

---

## Task 4: Verification And Review

**Commands:**
- `python -m py_compile src/risk/bnp_signal_layer.py src/dashboard/cross_asset_tab.py`
- `python - <<'PY' ... direct tests from tests/risk/test_bnp_signal_layer.py ... PY`
- `python -m pytest tests/risk/test_bnp_signal_layer.py`
- `python -m pytest tests/risk/test_gold_lppls_monitor.py tests/risk/test_fx_marfa_pca_screener.py tests/risk/test_commodity_dislocation_monitor.py tests/risk/test_bnp_signal_layer.py`

Expected blocker if environment is unchanged: pytest imports `tests/conftest.py`, which imports Bloomberg code requiring missing `pytz`.

**Review:**
- Request focused code review for `src/risk/bnp_signal_layer.py`, `src/dashboard/cross_asset_tab.py`, and `tests/risk/test_bnp_signal_layer.py`.

## Self-Review

- The plan covers all approved Phase 2 design items.
- No placeholders or deferred implementation steps remain.
- Backtest output types and dashboard behavior are explicit.
- Verification includes both compile/direct checks and the normal pytest command.

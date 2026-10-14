# APAC Rates Fixing Predictor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an institutional intraday rates fixing predictor for HKD HIBOR, SGD SORA, and THB THOR, integrating data feeds (DAO/xbbg and public central bank fallbacks), econometric macro anchors, GBDT microstructure residual models, real-time Bayesian VWAP convergence, and an interactive UI tab in the Dash Rates Suite (`/rates`).

**Architecture:** A three-stage quantitative prediction engine: Stage 1 calculates macro/policy rate anchors and CIP implied yields; Stage 2 predicts liquidity/turn microstructure residuals using LightGBM; Stage 3 applies an intraday Bayesian Kalman/VWAP filter updating in real time as morning trade/quote ticks arrive prior to official fix publication. Integrated into `src/dash_app/tabs/rates_tab.py` with full walk-forward out-of-sample backtesting.

**Tech Stack:** Python 3.10+, NumPy, Pandas, SciPy, LightGBM, Plotly, Dash, Dash Bootstrap Components, PyTest.

## Global Constraints

- No external network or Bloomberg license required for running tests (DAO provides high-fidelity synthetic mock data fallback).
- Production-grade typing, docstrings, and robust error handling across all modules.
- UI tab must register cleanly in `src/dash_app/tabs/rates_tab.py` under tab ID `tab-fixing-predictor`.

---

### Task 1: Market Data Adapter & Synthetic Mock Engine

**Files:**
- Create: `src/pricing/rates/fixing_predictor/__init__.py`
- Create: `src/pricing/rates/fixing_predictor/dao_market_data.py`
- Create: `tests/pricing/test_fixing_predictor_data.py`

**Interfaces:**
- Consumes: `src.data.unified_dao`, `src.core.api_bloomberg`
- Produces: `FixingMarketDataAdapter.get_latest_snapshot(benchmark: str) -> dict`, `FixingMarketDataAdapter.get_historical_series(benchmark: str, start_date: str, end_date: str) -> pd.DataFrame`

- [ ] **Step 1: Write the failing test**
Create `tests/pricing/test_fixing_predictor_data.py` verifying that `FixingMarketDataAdapter` fetches snapshots and time-series for "HKD_HIBOR", "SGD_SORA", and "THB_THOR" with required fields (`fixing`, `policy_rate`, `sofr`, `fx_spot`, `fx_fwd`, `aggregate_balance`).

- [ ] **Step 2: Run test to verify it fails**
Run: `pytest tests/pricing/test_fixing_predictor_data.py -v`
Expected: FAIL (ModuleNotFoundError)

- [ ] **Step 3: Implement `FixingMarketDataAdapter`**
Create `src/pricing/rates/fixing_predictor/__init__.py` and `src/pricing/rates/fixing_predictor/dao_market_data.py` with live Bloomberg `xbbg` hooks and realistic synthetic generators for offline/test environments.

- [ ] **Step 4: Run test to verify it passes**
Run: `pytest tests/pricing/test_fixing_predictor_data.py -v`
Expected: PASS

- [ ] **Step 5: Commit**
```bash
git add src/pricing/rates/fixing_predictor/dao_market_data.py tests/pricing/test_fixing_predictor_data.py
git commit -m "feat(rates): add market data adapter with mock fallback for fixing predictor"
```

---

### Task 2: Microstructure & Calendar Feature Engineering

**Files:**
- Create: `src/pricing/rates/fixing_predictor/microstructure_features.py`
- Create: `tests/pricing/test_fixing_predictor_features.py`

**Interfaces:**
- Consumes: Raw market snapshots and time series from Task 1.
- Produces: `MicrostructureFeatureEngineer.build_features(df: pd.DataFrame, benchmark: str) -> pd.DataFrame`

- [ ] **Step 1: Write the failing test**
Create `tests/pricing/test_fixing_predictor_features.py` asserting calculation of:
- `cip_implied_yield` and `cip_basis_bps`
- `is_month_end`, `is_quarter_end`, `days_to_turn`
- `aggregate_balance_delta_pct`
- `rolling_vol_5d_bps`

- [ ] **Step 2: Run test to verify it fails**
Run: `pytest tests/pricing/test_fixing_predictor_features.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `MicrostructureFeatureEngineer`**
Write `src/pricing/rates/fixing_predictor/microstructure_features.py` with vectorized pandas operations and financial day-count conventions ($360/365$).

- [ ] **Step 4: Run test to verify it passes**
Run: `pytest tests/pricing/test_fixing_predictor_features.py -v`
Expected: PASS

- [ ] **Step 5: Commit**
```bash
git add src/pricing/rates/fixing_predictor/microstructure_features.py tests/pricing/test_fixing_predictor_features.py
git commit -m "feat(rates): add microstructure and calendar feature engineering for fixing predictor"
```

---

### Task 3: Two-Stage Hybrid Predictor & Bayesian Real-Time Filter

**Files:**
- Create: `src/pricing/rates/fixing_predictor/anchors.py`
- Create: `src/pricing/rates/fixing_predictor/models/base.py`
- Create: `src/pricing/rates/fixing_predictor/models/hybrid_lightgbm.py`
- Create: `src/pricing/rates/fixing_predictor/models/bayesian_kalman.py`
- Create: `tests/pricing/test_fixing_predictor_models.py`

**Interfaces:**
- Consumes: Engineered features from Task 2.
- Produces: `HybridFixingPredictor.fit(df: pd.DataFrame)`, `HybridFixingPredictor.predict(row: dict) -> dict`, `BayesianIntradayFilter.update(prior_pred: float, intraday_vwap: float, elapsed_ratio: float) -> dict`

- [ ] **Step 1: Write the failing test**
Create `tests/pricing/test_fixing_predictor_models.py` verifying model training, anchor decomposition, residual bounds, and monotonic convergence of the Bayesian filter as `elapsed_ratio -> 1.0`.

- [ ] **Step 2: Run test to verify it fails**
Run: `pytest tests/pricing/test_fixing_predictor_models.py -v`
Expected: FAIL

- [ ] **Step 3: Implement models**
Implement Stage 1 policy anchor in `anchors.py`, abstract interface in `models/base.py`, LightGBM model with monotonic constraints in `models/hybrid_lightgbm.py`, and Bayesian updating in `models/bayesian_kalman.py`.

- [ ] **Step 4: Run test to verify it passes**
Run: `pytest tests/pricing/test_fixing_predictor_models.py -v`
Expected: PASS

- [ ] **Step 5: Commit**
```bash
git add src/pricing/rates/fixing_predictor/anchors.py src/pricing/rates/fixing_predictor/models/ tests/pricing/test_fixing_predictor_models.py
git commit -m "feat(rates): implement two-stage hybrid predictor and bayesian intraday filter"
```

---

### Task 4: Walk-Forward Backtester & Analytical CLI

**Files:**
- Create: `src/pricing/rates/fixing_predictor/backtester.py`
- Create: `src/pricing/rates/fixing_predictor/cli.py`
- Create: `tests/pricing/test_fixing_predictor_backtester.py`

**Interfaces:**
- Consumes: Models from Task 3 and Data Adapter from Task 1.
- Produces: `FixingBacktester.run_walk_forward(benchmark: str, lookback_days: int) -> dict`, CLI executable command.

- [ ] **Step 1: Write the failing test**
Create `tests/pricing/test_fixing_predictor_backtester.py` testing walk-forward evaluation returning RMSE, MAE, directional accuracy, and turn-of-month error metrics.

- [ ] **Step 2: Run test to verify it fails**
Run: `pytest tests/pricing/test_fixing_predictor_backtester.py -v`
Expected: FAIL

- [ ] **Step 3: Implement Backtester and CLI**
Implement `backtester.py` and `cli.py` (with argparse supporting `--benchmark`, `--mode`, `--lookback`).

- [ ] **Step 4: Run test to verify it passes**
Run: `pytest tests/pricing/test_fixing_predictor_backtester.py -v`
Expected: PASS

- [ ] **Step 5: Commit**
```bash
git add src/pricing/rates/fixing_predictor/backtester.py src/pricing/rates/fixing_predictor/cli.py tests/pricing/test_fixing_predictor_backtester.py
git commit -m "feat(rates): add walk-forward backtester and CLI tool for fixing predictor"
```

---

### Task 5: Dash UI Integration in Rates Tab (`/rates`)

**Files:**
- Modify: `src/dash_app/tabs/rates_tab.py`
- Create: `src/dash_app/components/fixing_predictor_view.py`
- Create: `tests/dash_app/test_fixing_predictor_ui.py`

**Interfaces:**
- Consumes: `FixingMarketDataAdapter`, `HybridFixingPredictor`, `BayesianIntradayFilter`
- Produces: Rendered layout and Dash callbacks for `tab-fixing-predictor`

- [ ] **Step 1: Write the failing test**
Create `tests/dash_app/test_fixing_predictor_ui.py` checking that `render_rates_content("tab-fixing-predictor")` renders without error and returns all required charts and cards.

- [ ] **Step 2: Run test to verify it fails**
Run: `pytest tests/dash_app/test_fixing_predictor_ui.py -v`
Expected: FAIL

- [ ] **Step 3: Implement UI Component and Register Sub-Tab**
Create `src/dash_app/components/fixing_predictor_view.py` with:
- Live Gauge & Forecast Card with 95% Confidence Interval
- Waterfall Attribution Chart
- Intraday Convergence Tracking Plot
- Backtest Metrics DataTable
Register the tab in `src/dash_app/tabs/rates_tab.py`.

- [ ] **Step 4: Run test to verify it passes**
Run: `pytest tests/dash_app/test_fixing_predictor_ui.py -v`
Expected: PASS

- [ ] **Step 5: Commit**
```bash
git add src/dash_app/components/fixing_predictor_view.py src/dash_app/tabs/rates_tab.py tests/dash_app/test_fixing_predictor_ui.py
git commit -m "feat(ui): add APAC fixing predictor dashboard tab to rates analytics suite"
```

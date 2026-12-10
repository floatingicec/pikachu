# CTA Momentum Analysis Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Implement the UBS CTA trend-following and position-tracking proxy engine using `daily_prices` database tables and expose it as a new "CTA Analysis" tab under the "Analysis" section in the Streamlit dashboard.

**Architecture:**
- **Engine**: `src/risk/cta_momentum_engine.py` will fetch historical prices for a set of cross-asset symbols. It computes:
  - 4-horizon EWMA trend signals (1M/3M/6M/12M lookbacks) with tanh scaling to `[-1, 1]`.
  - Sizing via vol-targeting (inverse of 3M realized rolling daily return volatility).
  - 2-week expected forward signals based on momentum velocity, and expected flows.
- **UI**: `src/dashboard/cta_analysis_tab.py` will render:
  - Macro badges / overview statistics.
  - Positioning & expected flows table/heatmap.
  - S&P 500 correlation and regime analysis panels.
  - Asset class specific panels (FX, Equities, Rates, Commodities).
- **Handoff**: Add navigation section to `src/dashboard/pikachu.py`.

**Tech Stack:** Python 3.10+, Pandas, NumPy, SQLAlchemy, Plotly, Streamlit.

## Global Constraints
- Maximum function length of 50 lines.
- Type hints on all public functions.
- Parameterized SQL queries (no string concatenation).
- No direct DataFrame mutation.
- Use `db_pool` for shared connection mapping.
- No hardcoded secrets.

---

## Tasks

### Task 1: Create CTA Momentum Engine
**Files**: `src/risk/cta_momentum_engine.py`
**Interfaces**:
- `fetch_cta_prices(symbols: List[str], lookback_days: int = 500) -> pd.DataFrame`
- `calculate_ewma_signal(prices: pd.Series, lookback: int) -> pd.Series`
- `calculate_cta_signals(df: pd.DataFrame, target_vol: float = 0.15) -> pd.DataFrame`
- `get_cta_positioning() -> pd.DataFrame`

**Steps**:
1. Retrieve database connection via `create_engine` (matching `sql_string pikachu_v2` standard).
2. Fetch daily OHLC close prices for target symbols:
   - FX: `EURUSD Curncy`, `USDJPY Curncy`, `GBPUSD Curncy`, `AUDUSD Curncy`, `USDCAD Curncy`, `USDCNH Curncy`
   - Equities: `SPX Index`, `NDX Index`, `DAX Index`, `HSI Index`, `NKY Index`
   - Rates: `USOSFR2 Curncy`, `USOSFR10 Curncy`, `USOSFR30 Curncy`, `JYSOA10 Curncy`
   - Commodities: `CL1 Comdty`, `CO1 Comdty`, `HG1 Comdty`, `SI1 Comdty`, `PL1 Comdty`, `C 1 Comdty`
3. Compute EWMA signals for each lookback window `w` in `[21, 63, 126, 252]`:
   - Fast span = `w / 4`, Slow span = `w`.
   - Raw signal = `(fast_ewma - slow_ewma) / rolling_vol(w)`.
   - Bounded signal = `np.tanh(raw_signal)`.
4. Average the 4 timeframe signals for each date to get the final `Signal(t)`.
5. Size positions by: `Signal(t) * (Target_Vol / Realized_Vol)`. Realized Vol = 3M rolling daily return standard deviation * `sqrt(252)`.
6. Forecast 2w-forward signal: `Exp_Signal(t+10) = np.clip(Signal(t) + (Signal(t) - Signal(t-10)), -1, 1)`.
7. Compute expected flows: `Exp_Flow = Exp_Signal(t+10) - Signal(t)`.
8. Express positioning & flows as % of ADV (mock ADV values since actual ADV is not in `daily_prices`).
9. Build tests in `tests/risk/test_cta_momentum_engine.py` verifying signals, sizing, and flow calculations.

### Task 2: Create CTA Analysis Dashboard Tab
**Files**: `src/dashboard/cta_analysis_tab.py`
**Interfaces**:
- `render_cta_analysis_tab() -> None`

**Steps**:
1. Check session state caches for the calculations.
2. Render overall CTA positioning stats (count of long vs. short, net bias, average conviction).
3. Display trade recommendations classified as:
   - **Going with the Momentum**: current signal and expected flow have same sign (both long and adding, or both short and adding).
   - **Contrarian / Mean-Reverting**: current signal and expected flow have opposite signs.
4. Render a comprehensive overview table with:
   - Symbol, Asset Class, Current Price, Current Signal, 2W Ago Signal, Expected 2W Signal, Realized Vol, Sizing, Expected Flow (% ADV).
5. Render visualization panels:
   - Plotly bar charts showing current position vs. expected flows.
   - Pairwise correlation heatmap of CTA signals.
6. Support interactive inputs:
   - Volatility target slider (default 15%).
   - Asset class filter.

### Task 3: Hook into Main Sidebar Navigation
**Files**: `src/dashboard/pikachu.py`

**Steps**:
1. Add `("📐 CTA Analysis", "cta_analysis")` under `📐 ANALYSIS` section in `SECTIONS` mapping.
2. Add `"cta_analysis": "📐 CTA Analysis Dashboard"` in `SECTION_TITLES` dictionary.
3. Map `"cta_analysis": ("src.dashboard.cta_analysis_tab", "render_cta_analysis_tab")` in `_LAZY_SECTION_MAP` configuration.
4. Verify navigation renders and does not trigger any JS/Streamlit errors when selected.

---

## Verification Plan

### Test Commands:
1. Run engine unit tests:
   ```bash
   & "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/risk/test_cta_momentum_engine.py
   ```
2. Run full test suite:
   ```bash
   & "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/
   ```
3. Audit dashboard tab render using Playwright:
   - Open browser to `http://localhost:8503`.
   - Click "📐 ANALYSIS" to expand.
   - Click "📐 CTA Analysis".
   - Confirm page title/header renders, table is not empty, and Plotly charts load successfully.
   - Check console logs for errors/warnings.

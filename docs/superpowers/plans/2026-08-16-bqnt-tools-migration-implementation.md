# BQNT Institutional Tools Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate and integrate 4 core quantitative analytics and relative-value tools from Bloomberg Quant (`V:\BQNT`) into the Pikachu platform: Multi-Factor Trade Scoring, Multi-Tenor Momentum Crossover Matrix, Global Rates Forward RV Matrix, and Correlation Breakdown Radar.

**Architecture:** Modular layered architecture where independent computation engines in `src/strategies/` and `src/dashboard/engines/` consume governed market data via `dao.market.history` and curve data via QuantLib/DAO, exposed through reactive Streamlit UI tabs in `src/dashboard/` connected to the Trade Idea Funnel.

**Tech Stack:** Python 3.12, NumPy, Pandas, SciPy, Scikit-Learn, Plotly Graph Objects, Streamlit, QuantLib, Pytest.

## Global Constraints

- **Data Access via DAO**: Always use `from src.data import dao` (`dao.market.history`, `dao.datasets.load`). Never use raw SQL queries or hardcoded database drivers in UI components or calculation engines.
- **Canonical Symbology**: Use standard symbols (`USDJPY`, `SPX`, `US10Y`, `EURUSD`, `BCOM`) resolved through DAO.
- **Null Safety & Resilience**: All calculation engines must handle missing dates, market holidays, zero-variance assets, and degraded data gracefully with fallback calculations.
- **TDD Requirement**: Every module and engine must have dedicated unit tests in `tests/` verifying calculation accuracy and edge-case resilience.

---

### Task 1: Correlation Breakdown & Statistical Dislocation Radar Engine

**Files:**
- Create: `src/strategies/correlation_breakdown.py`
- Test: `tests/strategies/test_correlation_breakdown.py`

**Interfaces:**
- Consumes: Historical price/return DataFrame from `dao.market.history`
- Produces: `compute_correlation_breakdown(prices_df: pd.DataFrame, fast_window: int = 5, slow_window: int = 260, zscore_lookback: int = 22) -> CorrelationBreakdownResult`
- `CorrelationBreakdownResult` dataclass with `fast_corr: pd.DataFrame`, `slow_corr: pd.DataFrame`, `corr_zscores: pd.DataFrame`, `anomaly_scores: pd.Series`, `broken_pairs: list[dict]`

- [ ] **Step 1: Write the failing unit tests for Correlation Breakdown Engine**

```python
# tests/strategies/test_correlation_breakdown.py
import numpy as np
import pandas as pd
import pytest
from src.strategies.correlation_breakdown import compute_correlation_breakdown, CorrelationBreakdownResult

def test_correlation_breakdown_basic():
    np.random.seed(42)
    dates = pd.date_range("2023-01-01", periods=300, freq="B")
    # Asset A and B strongly correlated historically
    base = np.cumsum(np.random.randn(300))
    a = base + np.random.randn(300) * 0.1
    b = base + np.random.randn(300) * 0.1
    # Asset C independent
    c = np.cumsum(np.random.randn(300))
    # Break correlation between A and B in the last 10 days
    b[-10:] = b[-10:] - np.linspace(0, 10, 10)
    
    df = pd.DataFrame({"AssetA": a, "AssetB": b, "AssetC": c}, index=dates)
    result = compute_correlation_breakdown(df, fast_window=5, slow_window=100, zscore_lookback=22)
    
    assert isinstance(result, CorrelationBreakdownResult)
    assert not result.fast_corr.empty
    assert not result.corr_zscores.empty
    assert "AssetA" in result.anomaly_scores.index
    assert result.anomaly_scores["AssetA"] >= 0.0
    assert result.corr_zscores.loc["AssetA", "AssetB"] == result.corr_zscores.loc["AssetB", "AssetA"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/strategies/test_correlation_breakdown.py -v`  
Expected: FAIL with `ModuleNotFoundError: No module named 'src.strategies.correlation_breakdown'`

- [ ] **Step 3: Implement `src/strategies/correlation_breakdown.py`**

```python
# src/strategies/correlation_breakdown.py
from dataclasses import dataclass
from typing import Dict, List, Optional
import numpy as np
import pandas as pd

@dataclass
class CorrelationBreakdownResult:
    fast_corr: pd.DataFrame
    slow_corr: pd.DataFrame
    corr_zscores: pd.DataFrame
    anomaly_scores: pd.Series
    broken_pairs: List[Dict[str, any]]

def compute_correlation_breakdown(
    prices_df: pd.DataFrame,
    fast_window: int = 5,
    slow_window: int = 260,
    zscore_lookback: int = 22,
    zscore_threshold: float = 1.5,
) -> CorrelationBreakdownResult:
    """
    Computes fast vs slow rolling correlation divergence and statistical anomaly scores.
    """
    if prices_df.empty or len(prices_df) < max(fast_window, 10):
        empty_df = pd.DataFrame()
        return CorrelationBreakdownResult(
            fast_corr=empty_df, slow_corr=empty_df, corr_zscores=empty_df,
            anomaly_scores=pd.Series(dtype=float), broken_pairs=[]
        )
    
    # Calculate returns
    returns = prices_df.pct_change().dropna()
    assets = list(returns.columns)
    n_assets = len(assets)
    
    if len(returns) < fast_window:
        empty_df = pd.DataFrame(index=assets, columns=assets)
        return CorrelationBreakdownResult(
            fast_corr=empty_df, slow_corr=empty_df, corr_zscores=empty_df,
            anomaly_scores=pd.Series(0.0, index=assets), broken_pairs=[]
        )

    # Fast correlation (last N days)
    fast_corr = returns.tail(fast_window).corr().fillna(0.0)
    
    # Slow baseline correlation
    slow_slice = returns.tail(min(len(returns), slow_window))
    slow_corr = slow_slice.corr().fillna(0.0)
    
    # Compute rolling correlation history to get mean and std of pairwise correlation
    corr_zscores = pd.DataFrame(0.0, index=assets, columns=assets)
    broken_pairs = []
    
    # If we have enough history, compute rolling correlation z-scores
    min_roll = max(fast_window * 2, 20)
    if len(returns) >= min_roll:
        for i in range(n_assets):
            for j in range(i + 1, n_assets):
                a1, a2 = assets[i], assets[j]
                r1 = returns[a1]
                r2 = returns[a2]
                roll_corr = r1.rolling(fast_window).corr(r2).dropna()
                if len(roll_corr) >= zscore_lookback:
                    hist_sample = roll_corr.tail(zscore_lookback)
                    mu = hist_sample.mean()
                    sigma = hist_sample.std()
                    curr_val = roll_corr.iloc[-1]
                    z = (curr_val - mu) / sigma if sigma > 1e-6 else 0.0
                else:
                    z = 0.0
                
                corr_zscores.loc[a1, a2] = round(float(z), 2)
                corr_zscores.loc[a2, a1] = round(float(z), 2)
                
                if abs(z) >= zscore_threshold:
                    broken_pairs.append({
                        "asset_1": a1,
                        "asset_2": a2,
                        "fast_corr": round(float(fast_corr.loc[a1, a2]), 2),
                        "slow_corr": round(float(slow_corr.loc[a1, a2]), 2),
                        "zscore": round(float(z), 2),
                        "status": "Breakdown Divergence" if z < -zscore_threshold else "Surge Convergence"
                    })
    
    # Asset SUM Anomaly Score: sum of absolute correlation z-scores across all peers
    anomaly_scores = corr_zscores.abs().sum(axis=1).round(2)
    anomaly_scores.name = "SUM Anomaly Score"
    
    return CorrelationBreakdownResult(
        fast_corr=fast_corr,
        slow_corr=slow_corr,
        corr_zscores=corr_zscores,
        anomaly_scores=anomaly_scores,
        broken_pairs=broken_pairs,
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/strategies/test_correlation_breakdown.py -v`  
Expected: PASS (all tests green)

---

### Task 2: Correlation Breakdown Radar UI Integration in Cross-Asset Tab

**Files:**
- Modify: `src/dashboard/cross_asset_tab.py`
- Test: `tests/dashboard/test_cross_asset_breakdown_ui.py`

**Interfaces:**
- Consumes: `compute_correlation_breakdown` from `src.strategies.correlation_breakdown`
- Produces: `render_correlation_breakdown_radar(prices_df: pd.DataFrame)` section inside `render_cross_asset_tab()`

- [ ] **Step 1: Write unit test for UI rendering helper**

```python
# tests/dashboard/test_cross_asset_breakdown_ui.py
import pandas as pd
import numpy as np
from src.strategies.correlation_breakdown import compute_correlation_breakdown

def test_breakdown_calculation_with_market_sample():
    dates = pd.date_range("2024-01-01", periods=100, freq="B")
    df = pd.DataFrame({
        "SPX Index": np.cumsum(np.random.randn(100)),
        "USGG10YR Index": np.cumsum(np.random.randn(100)),
        "BDIY Index": np.cumsum(np.random.randn(100)),
        "GC1 Comdty": np.cumsum(np.random.randn(100)),
    }, index=dates)
    res = compute_correlation_breakdown(df, fast_window=5, slow_window=60)
    assert res.corr_zscores.shape == (4, 4)
    assert len(res.anomaly_scores) == 4
```

- [ ] **Step 2: Implement UI section in `src/dashboard/cross_asset_tab.py`**

Add `render_correlation_breakdown_radar()` with Plotly heatmaps for Correlation Z-Score Matrix, Anomaly Leaderboard Bar, and Dislocation Table.

- [ ] **Step 3: Run test to verify passes**

Run: `pytest tests/dashboard/test_cross_asset_breakdown_ui.py -v`  
Expected: PASS

---

### Task 3: Multi-Tenor Momentum Crossover Signal Engine

**Files:**
- Create: `src/dashboard/engines/momentum_crossover_engine.py`
- Test: `tests/dashboard/test_momentum_crossover_engine.py`

**Interfaces:**
- Consumes: Price Series or DataFrame across assets
- Produces: `compute_momentum_crossover_matrix(prices_df: pd.DataFrame, tenors: list[int] = [10, 20, 40, 80, 160, 262, 524], zscore_window: int = 262) -> MomentumCrossoverResult`
- `MomentumCrossoverResult` with `summary_table: pd.DataFrame`, `spread_zscores: dict[str, pd.DataFrame]`, `tenor_pairs: list[str]`

- [ ] **Step 1: Write failing unit test for Momentum Crossover Engine**

```python
# tests/dashboard/test_momentum_crossover_engine.py
import numpy as np
import pandas as pd
import pytest
from src.dashboard.engines.momentum_crossover_engine import compute_momentum_crossover_matrix, MomentumCrossoverResult

def test_momentum_crossover_matrix():
    np.random.seed(42)
    dates = pd.date_range("2021-01-01", periods=600, freq="B")
    # Strong upward trend
    up_trend = np.linspace(100, 200, 600) + np.random.randn(600) * 2
    # Strong downward trend
    down_trend = np.linspace(200, 100, 600) + np.random.randn(600) * 2
    # Sideways
    flat = 100 + np.random.randn(600) * 2
    
    df = pd.DataFrame({"BullAsset": up_trend, "BearAsset": down_trend, "FlatAsset": flat}, index=dates)
    res = compute_momentum_crossover_matrix(df, tenors=[10, 20, 40, 80, 160, 262, 524])
    
    assert isinstance(res, MomentumCrossoverResult)
    assert not res.summary_table.empty
    assert "BullAsset" in res.summary_table.index
    assert res.summary_table.loc["BullAsset", "Agg Signal"] > res.summary_table.loc["BearAsset", "Agg Signal"]
    assert "10D/20D" in res.summary_table.columns
    assert "262D/524D" in res.summary_table.columns
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/dashboard/test_momentum_crossover_engine.py -v`  
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `src/dashboard/engines/momentum_crossover_engine.py`**

Implement multi-tenor moving average computation, pairwise spread normalization, rolling z-score standardization, and cross-sectional ranking.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/dashboard/test_momentum_crossover_engine.py -v`  
Expected: PASS

---

### Task 4: Multi-Tenor Momentum Crossover UI Integration in Signal Radar

**Files:**
- Modify: `src/dashboard/signal_radar_tab.py`
- Test: `tests/dashboard/test_signal_radar_tab.py`

**Interfaces:**
- Consumes: `compute_momentum_crossover_matrix` from `src.dashboard.engines.momentum_crossover_engine`
- Produces: `render_momentum_crossover_view(prices_df: pd.DataFrame)` tab in Signal Radar

- [ ] **Step 1: Write integration tests for Signal Radar UI adapter**
- [ ] **Step 2: Integrate `render_momentum_crossover_view` into `src/dashboard/signal_radar_tab.py` with Plotly color scale heatmap and interactive drilldown**
- [ ] **Step 3: Run tests to verify**

---

### Task 5: Global Rates Forward RV & Spread Engine

**Files:**
- Create: `src/dashboard/engines/rates_forward_rv_engine.py`
- Test: `tests/dashboard/test_rates_forward_rv_engine.py`

**Interfaces:**
- Consumes: Governed swap rates / bond yields from DAO across USD, EUR, GBP, AUD, NZD, SGD, HKD, KRW, CNH
- Produces: `compute_rates_forward_rv_matrix(history_dict: dict[str, pd.DataFrame]) -> RatesForwardRVResult`
- `RatesForwardRVResult` with:
  - `price_matrix: pd.DataFrame` (Rows: Currencies, Columns: 1Y, 1Y1Y, 2Y1Y, 3Y2Y, 5Y5Y, 1Y1Y-1Y, 2Y1Y-1Y1Y, 3Y2Y-2Y1Y, 5Y5Y-3Y2Y, 2Y-1Y, 5Y-2Y, 10Y-5Y, 30Y-10Y)
  - `net_change_matrix: pd.DataFrame`
  - `rankings_df: pd.DataFrame` (Price, Net Change, Z-Score, Realized Vol per currency)

- [ ] **Step 1: Write failing unit test for Rates Forward RV Engine**
- [ ] **Step 2: Run test to verify it fails**
- [ ] **Step 3: Implement `src/dashboard/engines/rates_forward_rv_engine.py`**
- [ ] **Step 4: Run test to verify it passes**

---

### Task 6: Global Rates Forward RV UI Integration in Rates RV Scanner

**Files:**
- Modify: `src/dashboard/rates_rv_scanner_tab.py`
- Test: `tests/dashboard/test_rates_forward_rv_ui.py`

**Interfaces:**
- Consumes: `compute_rates_forward_rv_matrix` from `src.dashboard.engines.rates_forward_rv_engine`
- Produces: 4-panel comparison bar charts + cross-currency forward swap matrix table in `src/dashboard/rates_rv_scanner_tab.py`

- [ ] **Step 1: Write UI tests for rates RV scanner tab**
- [ ] **Step 2: Add 4-Bar Rankings (Price, 3M Net Change, Z-Score, Realized Vol) and Forward Spread Matrix to `rates_rv_scanner_tab.py`**
- [ ] **Step 3: Run tests to verify**

---

### Task 7: Multi-Factor Trade Scoring Engine

**Files:**
- Create: `src/strategies/trade_scoring_engine.py`
- Test: `tests/strategies/test_trade_scoring_engine.py`

**Interfaces:**
- Consumes: Universe prices, roll yields, and benchmark series from DAO
- Produces: `compute_trade_scores(universe_prices: pd.DataFrame, roll_yields: pd.DataFrame, benchmark_prices: pd.DataFrame, weights: TradeScoringWeights) -> TradeScoringResult`
- `TradeScoringResult` with:
  - `leaderboard_df: pd.DataFrame` (Ticker, Composite Score, Rank)
  - `breakdown_df: pd.DataFrame` (Momentum, Mom XS, Carry 1M/12M, Carry XS, Carry/Vol, Value, Value XS)
  - `correlations_df: pd.DataFrame` (Correlation & Beta to SPX and US10Y)

- [ ] **Step 1: Write failing unit test for Trade Scoring Engine**
- [ ] **Step 2: Run test to verify it fails**
- [ ] **Step 3: Implement `src/strategies/trade_scoring_engine.py` with multi-factor decomposition**
- [ ] **Step 4: Run test to verify it passes**

---

### Task 8: Multi-Factor Trade Scoring Dashboard Tab & Navigation

**Files:**
- Create: `src/dashboard/trade_scoring_tab.py`
- Modify: `src/dashboard/pikachu.py` (Register `("🎯 Trade Scoring", "trade_scoring")` under `PLANNING: IDEA SOURCING`)
- Test: `tests/dashboard/test_trade_scoring_tab.py`

**Interfaces:**
- Consumes: `TradeScoringEngine` from `src.strategies.trade_scoring_engine`
- Produces: Interactive Streamlit page with factor weight sliders, composite score bar chart, detailed factor breakdown table, and "Send to Funnel" integration

- [ ] **Step 1: Write UI tests for `trade_scoring_tab.py`**
- [ ] **Step 2: Implement `src/dashboard/trade_scoring_tab.py`**
- [ ] **Step 3: Update `src/dashboard/pikachu.py` navigation sections**
- [ ] **Step 4: Run test suite to verify tab loads cleanly**

---

### Task 9: Full Test Suite & End-to-End System Verification

**Files:**
- Run complete test suite: `pytest tests/strategies/ tests/dashboard/ -v`
- Verify theme compatibility and UI load in Streamlit without runtime warnings or unhandled exceptions.

- [ ] **Step 1: Run all unit tests**
- [ ] **Step 2: Verify zero regression in existing dashboard tabs**
- [ ] **Step 3: Update documentation and walkthrough**

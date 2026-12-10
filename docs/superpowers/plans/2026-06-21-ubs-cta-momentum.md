# UBS CTA Momentum Strategy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the UBS CTA Momentum signal generator using 3-tier EMA crossovers, 252d volatility normalization, and tanh() squashing.

**Architecture:** A single new strategy class `UbsCtaMomentumSignal` inheriting from `BaseStrategy`. Mathematical logic is encapsulated in a pure-function helper `_calculate_momentum_score` for easy unit testing. The `generate` method orchestrates data loading and outputs the `Signal` dataclass.

**Tech Stack:** Python 3.10, pandas, numpy, pytest.

---

### Task 1: Core Mathematical Helper (`_calculate_momentum_score`)

**Files:**
- Create: `src/strategies/implementations/ubs_cta_momentum.py`
- Create: `tests/strategies/test_ubs_cta_momentum.py`

- [ ] **Step 1: Write the failing tests for the math helper**
Write the following into `tests/strategies/test_ubs_cta_momentum.py`:

```python
import pandas as pd
import numpy as np
import pytest
from src.strategies.implementations.ubs_cta_momentum import _calculate_momentum_score

def test_calculate_momentum_score_empty():
    """Returns None if insufficient data."""
    res = _calculate_momentum_score(pd.Series([], dtype=float))
    assert res is None

def test_calculate_momentum_score_trending():
    """An artificially upward-trending series should produce a strong positive score."""
    # Create 600 days of smoothly rising prices
    prices = pd.Series(np.linspace(100, 200, 600))
    res = _calculate_momentum_score(prices)
    
    assert res is not None
    assert res["raw_signal"] > 0.5  # Strong long
    assert res["fast_z"] > 0
    assert res["medium_z"] > 0
    assert res["slow_z"] > 0

def test_calculate_momentum_score_bounds():
    """Extreme price shocks should be squashed between -1.0 and 1.0."""
    prices = pd.Series(np.linspace(100, 101, 500))
    # Massive spike at the end
    prices = pd.concat([prices, pd.Series([500, 1000, 2000])], ignore_index=True)
    res = _calculate_momentum_score(prices)
    
    assert res is not None
    assert -1.0 <= res["raw_signal"] <= 1.0
```

- [ ] **Step 2: Run test to verify it fails**
Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_ubs_cta_momentum.py -v`
Expected: FAIL with `ModuleNotFoundError` or `ImportError`.

- [ ] **Step 3: Write minimal implementation**
Write the following into `src/strategies/implementations/ubs_cta_momentum.py`:

```python
import numpy as np
import pandas as pd
from typing import Optional

def _calculate_momentum_score(prices: pd.Series) -> Optional[dict]:
    """
    Computes the UBS CTA momentum score.
    Returns a dict with 'raw_signal', 'fast_z', 'medium_z', 'slow_z' or None if insufficient data.
    """
    if len(prices) < 253:
        return None

    # Calculate 3 EMA spreads
    fast_spread = prices.ewm(span=8).mean() - prices.ewm(span=24).mean()
    medium_spread = prices.ewm(span=16).mean() - prices.ewm(span=64).mean()
    slow_spread = prices.ewm(span=32).mean() - prices.ewm(span=128).mean()

    # Calculate 252-day rolling volatility of daily price changes
    daily_diff = prices.diff()
    rolling_vol = daily_diff.rolling(window=252).std()

    # Get latest values
    latest_vol = rolling_vol.iloc[-1]
    if pd.isna(latest_vol) or latest_vol == 0:
        return None

    # Z-score the latest spreads
    fast_z = fast_spread.iloc[-1] / latest_vol
    medium_z = medium_spread.iloc[-1] / latest_vol
    slow_z = slow_spread.iloc[-1] / latest_vol

    # Composite Z and response function (tanh)
    composite_z = (fast_z + medium_z + slow_z) / 3.0
    raw_signal = np.tanh(composite_z)

    return {
        "raw_signal": float(raw_signal),
        "fast_z": float(fast_z),
        "medium_z": float(medium_z),
        "slow_z": float(slow_z)
    }
```

- [ ] **Step 4: Run test to verify it passes**
Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_ubs_cta_momentum.py -v`
Expected: PASS

- [ ] **Step 5: Commit**
```bash
git add src/strategies/implementations/ubs_cta_momentum.py tests/strategies/test_ubs_cta_momentum.py
git commit -m "feat(strategies): add ubs cta momentum math helper and tests"
```

---

### Task 2: Strategy Class Integration (`UbsCtaMomentumSignal`)

**Files:**
- Modify: `src/strategies/implementations/ubs_cta_momentum.py`
- Modify: `tests/strategies/test_ubs_cta_momentum.py`

- [ ] **Step 1: Write the failing test**
Append to `tests/strategies/test_ubs_cta_momentum.py`:

```python
from unittest.mock import patch
from src.strategies.signal_base import Signal
from src.strategies.implementations.ubs_cta_momentum import UbsCtaMomentumSignal

@patch.object(UbsCtaMomentumSignal, 'load_data')
def test_generate_long_signal(mock_load_data):
    """Generates a Long signal for an uptrending asset."""
    prices = np.linspace(100, 200, 600)
    df = pd.DataFrame({'close': prices}, index=pd.date_range("2021-01-01", periods=600))
    mock_load_data.return_value = df
    
    strategy = UbsCtaMomentumSignal()
    signal = strategy.generate("EURUSD")
    
    assert isinstance(signal, Signal)
    assert signal.asset == "EURUSD"
    assert signal.strategy == "ubs_cta_momentum"
    assert signal.direction == "long"
    assert signal.entry_price == 200.0
    assert signal.confidence > 0.5
    assert "fast_z" in signal.meta

@patch.object(UbsCtaMomentumSignal, 'load_data')
def test_generate_short_signal(mock_load_data):
    """Generates a Short signal for a downtrending asset."""
    prices = np.linspace(200, 100, 600)
    df = pd.DataFrame({'close': prices}, index=pd.date_range("2021-01-01", periods=600))
    mock_load_data.return_value = df
    
    strategy = UbsCtaMomentumSignal()
    signal = strategy.generate("USDJPY")
    
    assert signal.direction == "short"

@patch.object(UbsCtaMomentumSignal, 'load_data')
def test_generate_neutral_signal(mock_load_data):
    """Generates a Neutral signal for a flat asset."""
    # Flat line + tiny noise
    np.random.seed(42)
    prices = 100.0 + np.random.normal(0, 0.01, 600)
    df = pd.DataFrame({'close': prices}, index=pd.date_range("2021-01-01", periods=600))
    mock_load_data.return_value = df
    
    strategy = UbsCtaMomentumSignal()
    signal = strategy.generate("GBPUSD")
    
    assert signal.direction == "neutral"
```

- [ ] **Step 2: Run test to verify it fails**
Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_ubs_cta_momentum.py -v`
Expected: FAIL with `ImportError` for `UbsCtaMomentumSignal`.

- [ ] **Step 3: Write minimal implementation**
Append to `src/strategies/implementations/ubs_cta_momentum.py`:

```python
from src.strategies.signal_base import BaseStrategy, Signal

class UbsCtaMomentumSignal(BaseStrategy):
    name = "ubs_cta_momentum"
    required_days = 504  # 2 years

    def generate(self, asset: str) -> Optional[Signal]:
        df = self.load_data(asset, days=self.required_days)
        if df is None or len(df) < 253:
            return None

        # Determine correct price column
        price_col = 'close' if 'close' in df.columns else 'close_price'
        if price_col not in df.columns:
            return None

        prices = df[price_col].dropna()
        scores = _calculate_momentum_score(prices)
        if scores is None:
            return None

        raw_signal = scores["raw_signal"]
        
        # Threshold mapping
        if raw_signal > 0.3:
            direction = "long"
        elif raw_signal < -0.3:
            direction = "short"
        else:
            direction = "neutral"

        last_price = float(prices.iloc[-1])
        
        # Simple stop/target mapping (e.g. 2% away for demonstration)
        if direction == "long":
            target = last_price * 1.02
            stop = last_price * 0.98
        elif direction == "short":
            target = last_price * 0.98
            stop = last_price * 1.02
        else:
            target = 0.0
            stop = 0.0

        return Signal(
            asset=asset,
            direction=direction,
            strategy=self.name,
            confidence=round(abs(raw_signal), 4),
            entry_price=round(last_price, 4),
            target_price=round(target, 4),
            stop_price=round(stop, 4),
            rationale=f"UBS CTA Momentum: Score={raw_signal:.2f}",
            meta=scores
        )
```

- [ ] **Step 4: Run test to verify it passes**
Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_ubs_cta_momentum.py -v`
Expected: PASS

- [ ] **Step 5: Commit**
```bash
git add src/strategies/implementations/ubs_cta_momentum.py tests/strategies/test_ubs_cta_momentum.py
git commit -m "feat(strategies): implement UbsCtaMomentumSignal base strategy"
```

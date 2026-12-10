# Cross-Sectional Momentum (CSMOM) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a Cross-Sectional Momentum strategy that dynamically registers a strategy class for each defined universe and ranks assets against their specific peers.

**Architecture:** A single file `csmom.py` in `implementations/` that loops over `UNIVERSES` and dynamically injects `CSMOM_<UniverseName>` classes into its namespace. `signal_registry.py` will auto-discover these.

**Tech Stack:** Python 3.10, pandas, pytest, unittest.mock.

---

### Task 1: Dynamic Strategy Generation & Signal Logic

**Files:**
- Create: `src/strategies/implementations/csmom.py`
- Create: `tests/strategies/test_csmom.py`

- [ ] **Step 1: Write the failing tests**
Write the following into `tests/strategies/test_csmom.py`:

```python
import pandas as pd
import pytest
from unittest.mock import patch, MagicMock
from src.strategies.signal_base import Signal

# Import the module to trigger dynamic generation
import src.strategies.implementations.csmom as csmom_module

class TestCSMOMDynamicGeneration:
    def test_dynamic_classes_created(self):
        """Ensure classes like CSMOM_G10_FX are injected into the module."""
        # Find any class starting with CSMOM_
        csmom_classes = [
            getattr(csmom_module, name) 
            for name in dir(csmom_module) 
            if name.startswith("CSMOM_") and type(getattr(csmom_module, name)) == type
        ]
        assert len(csmom_classes) > 0, "No dynamic CSMOM classes found."
        
        # Instantiate the first one found
        strategy = csmom_classes[0]()
        assert strategy.name.startswith("csmom_")
        assert hasattr(strategy, "universe_assets")

class TestCSMOMSignalGeneration:
    @patch('src.strategies.implementations.csmom.MomentumAnalytics')
    def test_generate_returns_none_if_not_in_universe(self, mock_analytics):
        # Create a mock instance
        strategy = csmom_module._make_csmom_class("TEST_UNI", ["A", "B"])()
        
        # Evaluate an asset not in ["A", "B"]
        res = strategy.generate("C")
        assert res is None

    @patch.object(csmom_module.BaseStrategy, 'load_data')
    @patch('src.strategies.implementations.csmom.MomentumAnalytics')
    def test_generate_long_signal(self, mock_analytics, mock_load):
        strategy = csmom_module._make_csmom_class("TEST_UNI", ["A", "B"])()
        
        # Mock load_data to return a dummy dataframe
        mock_load.return_value = pd.DataFrame({'close': [100]*1200}, index=pd.date_range("2020-01-01", periods=1200))
        
        # Mock the momentum analytics output
        # Returns: df_css, list_of_dfs
        df_css = pd.DataFrame({'csZ_0': [1.5], 'csZ_1': [-1.5]}, index=pd.date_range("2023-05-01", periods=1))
        df_out = [pd.DataFrame({'aggSZ': [2.0]}), pd.DataFrame({'aggSZ': [-2.0]})]
        mock_analytics.momentum.return_value = (df_css, df_out)
        
        # Generate for asset "A" (index 0)
        signal = strategy.generate("A")
        
        assert isinstance(signal, Signal)
        assert signal.direction == "long"
        assert signal.strategy == "csmom_test_uni"
        assert signal.confidence == 1.0
        assert signal.meta["csZ"] == 1.5

    @patch.object(csmom_module.BaseStrategy, 'load_data')
    @patch('src.strategies.implementations.csmom.MomentumAnalytics')
    def test_generate_short_signal(self, mock_analytics, mock_load):
        strategy = csmom_module._make_csmom_class("TEST_UNI", ["A", "B"])()
        mock_load.return_value = pd.DataFrame({'close': [100]*1200}, index=pd.date_range("2020-01-01", periods=1200))
        
        # Asset "B" is index 1, its csZ is -1.5
        df_css = pd.DataFrame({'csZ_0': [1.5], 'csZ_1': [-1.5]}, index=pd.date_range("2023-05-01", periods=1))
        mock_analytics.momentum.return_value = (df_css, [pd.DataFrame(), pd.DataFrame()])
        
        signal = strategy.generate("B")
        assert signal.direction == "short"
        assert signal.confidence == 1.0
        assert signal.meta["csZ"] == -1.5
```

- [ ] **Step 2: Run test to verify it fails**
Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_csmom.py -v`
Expected: FAIL with `ModuleNotFoundError` or `ImportError`.

- [ ] **Step 3: Write minimal implementation**
Write the following into `src/strategies/implementations/csmom.py`:

```python
import pandas as pd
from typing import Optional
from src.strategies.signal_base import BaseStrategy, Signal, UNIVERSES
from src.data.analytics.momentum import MomentumAnalytics

def _make_csmom_class(universe_name: str, assets: list) -> type:
    """Dynamically generates a Cross-Sectional Momentum strategy class for a specific universe."""
    
    clean_name = universe_name.replace(" ", "_").replace("-", "_").lower()
    
    class _CSMOM(BaseStrategy):
        name = f"csmom_{clean_name}"
        required_days = 1200  # Needs 524 days for long MA + 252 for Z-score + buffer
        universe_assets = assets

        def generate(self, asset: str) -> Optional[Signal]:
            # 1. Reject if asset is not in this specific universe
            if asset not in self.universe_assets:
                return None

            # 2. Load data for all peers
            dfs = []
            valid_assets = []
            asset_idx = -1
            
            for peer in self.universe_assets:
                df = self.load_data(peer, days=self.required_days)
                if df is not None and not df.empty and len(df) > 800:
                    dfs.append(df)
                    if peer == asset:
                        asset_idx = len(valid_assets)
                    valid_assets.append(peer)

            # If our target asset failed to load, or we have no peers to compare against
            if asset_idx == -1 or len(dfs) < 2:
                return None

            # 3. Compute cross-sectional momentum
            df_css, df_out_list = MomentumAnalytics.momentum(dfs)
            
            if df_css is None or df_css.empty:
                return None

            # 4. Extract target asset score
            col_name = f'csZ_{asset_idx}'
            if col_name not in df_css.columns:
                return None

            latest_csz = float(df_css[col_name].iloc[-1])
            
            # Fetch latest price from the raw df for the signal entry price
            target_df = dfs[asset_idx]
            price_col = 'close' if 'close' in target_df.columns else 'close_price'
            last_price = float(target_df[price_col].iloc[-1])

            # 5. Determine direction
            if latest_csz > 1.0:
                direction = "long"
                target = last_price * 1.02
                stop = last_price * 0.98
            elif latest_csz < -1.0:
                direction = "short"
                target = last_price * 0.98
                stop = last_price * 1.02
            else:
                direction = "neutral"
                target = 0.0
                stop = 0.0

            confidence = min(abs(latest_csz), 1.0) if direction != "neutral" else 0.0

            return Signal(
                asset=asset,
                direction=direction,
                strategy=self.name,
                confidence=round(confidence, 4),
                entry_price=round(last_price, 4),
                target_price=round(target, 4),
                stop_price=round(stop, 4),
                rationale=f"CSMOM vs {universe_name}: Z-Score = {latest_csz:.2f}",
                meta={
                    "csZ": round(latest_csz, 4),
                    "universe": universe_name,
                    "peers_evaluated": len(valid_assets)
                }
            )

    _CSMOM.__name__ = f"CSMOM_{universe_name.replace(' ', '')}"
    return _CSMOM

# Dynamically inject a strategy class for each universe into the module namespace
# so signal_registry.py discovers them.
for u_name, u_assets in UNIVERSES.items():
    cls = _make_csmom_class(u_name, u_assets)
    globals()[cls.__name__] = cls
```

- [ ] **Step 4: Run test to verify it passes**
Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/strategies/test_csmom.py -v`
Expected: PASS

- [ ] **Step 5: Commit**
```bash
git add src/strategies/implementations/csmom.py tests/strategies/test_csmom.py
git commit -m "feat(strategies): implement dynamic universe-specific cross-sectional momentum"
```

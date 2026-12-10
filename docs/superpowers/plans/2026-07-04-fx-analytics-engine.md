# FX Analytics Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Promote the FX volatility code into a unified FX analytics engine that owns carry, vol, curve-structure, and vol-carry correlation calculations, while keeping the Streamlit tab as a thin renderer.

**Architecture:** `src/risk/fx_analytics_engine.py` will hold the real FX analytics implementation. `src/risk/vol_analyzer.py` and `src/risk/vol_carry_analyzer.py` will become compatibility shims that delegate to the new engine so existing imports keep working. `src/dashboard/fxvol_tab.py` will stop importing the separate correlation analyzer and will read all FX outputs from the shared engine.

**Tech Stack:** Python, pandas, NumPy, SQLAlchemy, Streamlit, pytest.

---

### Task 1: Add the new FX analytics engine

**Files:**
- Create: `src/risk/fx_analytics_engine.py`
- Test: `tests/risk/test_fx_analytics_engine.py`

- [ ] **Step 1: Write the failing test**

```python
from src.risk.fx_analytics_engine import FXAnalyticsEngine

def test_fx_engine_exposes_vol_and_carry_correlation():
    engine = FXAnalyticsEngine()
    assert hasattr(engine, "compute_vol_carry")
    assert hasattr(engine, "compute_vol_carry_correlation")
    assert hasattr(engine, "get_vol_carry_history")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/risk/test_fx_analytics_engine.py::test_fx_engine_exposes_vol_and_carry_correlation -v`
Expected: FAIL because `FXAnalyticsEngine` does not exist yet.

- [ ] **Step 3: Write minimal implementation**

```python
from src.risk.vol_analyzer import VolAnalyzer

class FXAnalyticsEngine(VolAnalyzer):
    pass
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/risk/test_fx_analytics_engine.py::test_fx_engine_exposes_vol_and_carry_correlation -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/risk/fx_analytics_engine.py tests/risk/test_fx_analytics_engine.py
git commit -m "feat: add fx analytics engine shell"
```

### Task 2: Move FX correlation into the engine

**Files:**
- Modify: `src/risk/fx_analytics_engine.py`
- Modify: `src/risk/vol_carry_analyzer.py`
- Test: `tests/risk/test_fx_analytics_engine.py`

- [ ] **Step 1: Write the failing test**

```python
import pandas as pd
from src.risk.fx_analytics_engine import FXAnalyticsEngine

def test_fx_engine_computes_vol_carry_correlation():
    carry = pd.DataFrame({
        "pair": ["EURUSD", "EURUSD", "EURUSD"],
        "analysis_date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
        "carry_bps": [1.0, 1.1, 1.2],
        "carry_zscore": [0.1, 0.2, 0.3],
    })
    spots = pd.DataFrame({
        "trade_date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
        "pair": ["EURUSD", "EURUSD", "EURUSD"],
        "close_price": [1.0, 1.01, 1.02],
        "return": [None, 0.01, 0.0099],
    })
    engine = FXAnalyticsEngine()
    result = engine.compute_vol_carry_correlation(carry, spots)
    assert "vol_carry_corr" in result.columns
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/risk/test_fx_analytics_engine.py::test_fx_engine_computes_vol_carry_correlation -v`
Expected: FAIL because the method is not yet implemented on the new engine.

- [ ] **Step 3: Write minimal implementation**

```python
from src.risk.vol_carry_analyzer import compute_vol_carry_correlation, get_vol_carry_history

class FXAnalyticsEngine(VolAnalyzer):
    def compute_vol_carry_correlation(self, carry_df, spot_returns_df):
        return compute_vol_carry_correlation(carry_df, spot_returns_df)

    def get_vol_carry_history(self, lookback_days: int = 365):
        return get_vol_carry_history(lookback_days)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/risk/test_fx_analytics_engine.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/risk/fx_analytics_engine.py src/risk/vol_carry_analyzer.py tests/risk/test_fx_analytics_engine.py
git commit -m "feat: move fx carry correlation into engine"
```

### Task 3: Make dashboard and legacy wrappers use the engine

**Files:**
- Modify: `src/dashboard/fxvol_tab.py`
- Modify: `src/risk/vol_analyzer.py`
- Modify: `src/risk/vol_carry_analyzer.py`
- Test: `tests/dashboard/test_fxvol_tab.py`

- [ ] **Step 1: Write the failing test**

```python
def test_fxvol_tab_uses_engine_for_correlation(monkeypatch):
    import src.dashboard.fxvol_tab as tab
    assert hasattr(tab, "render_fxvol_tab")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/dashboard/test_fxvol_tab.py::test_fxvol_tab_uses_engine_for_correlation -v`
Expected: FAIL until the dashboard stops importing the removed correlation path.

- [ ] **Step 3: Write minimal implementation**

```python
from src.risk.fx_analytics_engine import FXAnalyticsEngine

def get_fx_analytics_engine():
    if not hasattr(get_fx_analytics_engine, "_instance"):
        get_fx_analytics_engine._instance = FXAnalyticsEngine()
    return get_fx_analytics_engine._instance
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/dashboard/test_fxvol_tab.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/dashboard/fxvol_tab.py src/risk/vol_analyzer.py src/risk/vol_carry_analyzer.py tests/dashboard/test_fxvol_tab.py
git commit -m "refactor: route fx dashboard through analytics engine"
```

### Task 4: Verify the live tab

**Files:**
- No code changes expected

- [ ] **Step 1: Run the focused FX tests**

Run: `pytest tests/risk/test_fx_analytics_engine.py tests/dashboard/test_fxvol_tab.py -v`
Expected: all pass.

- [ ] **Step 2: Reload the Streamlit app and inspect the FX Volatility tab**

Run the live server, open `FX > FX Volatility`, and confirm the Vol-Carry table and correlation panel still render.

- [ ] **Step 3: Commit any final cleanup**

```bash
git add .
git commit -m "refactor: unify fx analytics engine"
```

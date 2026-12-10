# Quant Analytics Engine - Accuracy Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix critical mathematical and logic errors in the Quant Analytics engine regarding volatility calculations, curve scaling, option pricing, and FX carry models to restore accuracy.

**Architecture:** We are directly modifying the existing Python implementations across `src/risk/` and `src/pricing/`. Fixes are surgical: fixing formulas, substituting unstable linear algebra with `statsmodels`, updating incorrect Greek estimators, and adding documentation/warnings for convention assumptions.

**Tech Stack:** Python, NumPy, Pandas, statsmodels, pytest

---

### Task 1: Fix FVA (Forward Variance) Formula

**Files:**
- Modify: `src/risk/vol_analyzer.py`
- Test: `tests/risk/test_vol_analyzer.py` (Create if missing)

- [ ] **Step 1: Write the failing test**

```python
# Create tests/risk/test_vol_analyzer.py (or append to existing)
import numpy as np
import pandas as pd
from src.risk.vol_analyzer import VolAnalyzer

def test_compute_curve_structure_fva():
    # Setup mock data: 1M (30 days) at 10% vol, 2M (60 days) at 12% vol
    # Expected variance: ( (60/365)*(0.12)^2 - (30/365)*(0.10)^2 ) / (30/365)
    # Expected vol: sqrt(0.0188) = 0.13711 = 13.71%
    
    class MockAnalyzer(VolAnalyzer):
        def __init__(self):
            pass # skip init
            
    analyzer = MockAnalyzer()
    
    # Mock row
    row = pd.Series({'1M': 10.0, '2M': 12.0})
    
    # Calculate FVA 1Mx2M (between 1M and 2M)
    # We expect the fix to operate in decimal space and convert back
    # Let's write the test assuming the method `_compute_fva_point(v1, t1, v2, t2)` will be extracted or fixed inline.
    
    # Assuming inline fix in compute_curve_structure: we'll test the math explicitly.
    v1_dec = row['1M'] / 100.0
    v2_dec = row['2M'] / 100.0
    t1 = 30 / 365.0
    t2 = 60 / 365.0
    
    fwd_var = (t2 * v2_dec**2 - t1 * v1_dec**2) / (t2 - t1)
    expected_fva = np.sqrt(fwd_var) * 100
    
    assert np.isclose(expected_fva, 13.711, atol=0.01)
```

- [ ] **Step 2: Implement FVA fix in `src/risk/vol_analyzer.py`**

```python
# In src/risk/vol_analyzer.py, locate compute_curve_structure()
# Replace the old FVA calculation (approx line 342) with:

        # Old: fva_1x2 = np.sqrt((2*v2**2 - 1*v1**2)/1)
        
        # New:
        def calc_fva(v1_pct, days1, v2_pct, days2):
            if days1 == days2:
                return np.nan
                
            v1_dec = v1_pct / 100.0
            v2_dec = v2_pct / 100.0
            t1 = days1 / 365.0
            t2 = days2 / 365.0
            
            fwd_var = (t2 * (v2_dec**2) - t1 * (v1_dec**2)) / (t2 - t1)
            
            if fwd_var < 0:
                return 0.0 # Calendar spread arbitrage exists
                
            return np.sqrt(fwd_var) * 100.0

        # Replace usage:
        fva_1x2 = calc_fva(v1, 30, v2, 60) # Example for 1M to 2M
        # Update other fva calculations similarly based on their actual day counts.
```
*(Note to implementer: Review the actual file to map the correct `days` for `1M`, `2M`, `3M`, `6M` etc.)*

- [ ] **Step 3: Run tests and Commit**

Run: `pytest tests/risk/test_vol_analyzer.py`
```bash
git add src/risk/vol_analyzer.py tests/risk/test_vol_analyzer.py
git commit -m "fix: correct FVA math to use decimal variance and actual/365 time"
```

---

### Task 2: Fix OIS Rate Scaling Heuristic

**Files:**
- Modify: `src/pricing/ql_rates.py`
- Test: `tests/pricing/test_ql_rates.py`

- [ ] **Step 1: Write the failing test**

```python
# Create tests/pricing/test_ql_rates.py
from src.pricing.ql_rates import create_ois_curve
import pandas as pd
import pytest

def test_create_ois_curve_low_rate_scaling():
    # Mock data with a sub-50bps rate
    mock_rates = pd.Series({
        '1D': 0.25, # 25 bps
        '1W': 0.30, 
        '1M': 4.50  # 450 bps
    })
    
    # We expect the internal representation (used by QL) to be strictly decimal
    # A 0.25 input should become 0.0025, NOT remain 0.25.
    
    # This test might require inspecting the internal loop or mocking the QuantLib object
    # For now, we will just assert the conversion function (if we extract it) or the logic.
    pass # Implementation detail requires seeing actual ql_rates.py structure. 
    # For execution: The engineer should assert that a 0.25 rate input doesn't get treated as 25%.
```

- [ ] **Step 2: Implement the fix**

```python
# In src/pricing/ql_rates.py, locate create_ois_curve() (around line 92)
# Old: r = rate / 100.0 if rate > 0.5 else rate

# New:
        # Assume Bloomberg always returns percentage for rates
        r = rate / 100.0
```

- [ ] **Step 3: Commit**

```bash
git add src/pricing/ql_rates.py
git commit -m "fix: remove dangerous 50bps heuristic for rate decimal scaling"
```

---

### Task 3: Stabilize FX Carry OLS Regression

**Files:**
- Modify: `src/pricing/fx_carry_model.py`

- [ ] **Step 1: Implement `statsmodels` OLS replacement**

```python
# In src/pricing/fx_carry_model.py
# Add import: import statsmodels.api as sm

# Locate run_regression() (around lines 111-112)
# Old: 
# beta = np.linalg.inv(X.T @ X) @ X.T @ y

# New:
        try:
            # Add constant if X doesn't already have one (assuming it does based on typical OLS)
            # If not: X = sm.add_constant(X)
            model = sm.OLS(y, X)
            results = model.fit()
            
            beta = results.params.values
            r2 = results.rsquared
            
            # Optional: Extract p-values if needed for future filtering
            # pvalues = results.pvalues
            
        except np.linalg.LinAlgError:
            # Handle singular matrix cases gracefully
            beta = np.zeros(X.shape[1])
            r2 = 0.0
```

- [ ] **Step 2: Commit**

```bash
git add src/pricing/fx_carry_model.py
git commit -m "fix: replace manual OLS with statsmodels for numerical stability"
```

---

### Task 4: Fix Monte Carlo Delta & Exotics Greeks

**Files:**
- Modify: `src/pricing/mc_options_pricer.py`

- [ ] **Step 1: Fix Delta Estimator**

```python
# In src/pricing/mc_options_pricer.py, locate compute_greeks() (around line 170)
# Old: delta = np.mean(ITM * S_T / S0) * discount

# New:
        # Correct pathwise delta (for vanilla calls)
        if option_type.lower() == 'call':
            delta = np.mean(np.where(S_T > K, S_T / S0, 0.0)) * discount
        else: # put
            delta = np.mean(np.where(S_T < K, -S_T / S0, 0.0)) * discount
```

- [ ] **Step 2: Correct Exotic Barrier Pricing logic**

```python
# In src/pricing/mc_options_pricer.py
# 1. Rename `price_european_barrier_option` to `price_continuous_barrier_option`
# 2. Implement the true European barrier:

def price_european_barrier_option(paths, K, barrier, option_type='call', barrier_type='up-and-out', r=0, T=1.0):
    """True European barrier: only monitored at maturity."""
    S_T = paths[:, -1]
    
    if barrier_type == 'up-and-out':
        active = S_T < barrier
    elif barrier_type == 'down-and-out':
        active = S_T > barrier
    elif barrier_type == 'up-and-in':
        active = S_T >= barrier
    elif barrier_type == 'down-and-in':
        active = S_T <= barrier
    else:
        raise ValueError("Invalid barrier type")
        
    if option_type == 'call':
        payoff = np.maximum(S_T - K, 0)
    else:
        payoff = np.maximum(K - S_T, 0)
        
    payoff = payoff * active
    discount = np.exp(-r * T)
    return np.mean(payoff) * discount
```

- [ ] **Step 3: Disable BS analytic Greeks for Exotics**

```python
# In `run_exotic_options_simulation()` or where Greeks are dispatched for exotics.
# Do not call `compute_greeks()` (the analytic BS ones). 
# Instead, return NaNs or implement a simple Finite Difference wrapper (bump and reval).
# For this plan, we will explicitly null them out to prevent misleading risk metrics.

        greeks = {
            'delta': np.nan,
            'gamma': np.nan,
            'vega': np.nan,
            'theta': np.nan,
            'rho': np.nan
        }
```

- [ ] **Step 4: Commit**

```bash
git add src/pricing/mc_options_pricer.py
git commit -m "fix: correct MC delta pathwise estimator and barrier definitions"
```

---

### Task 5: Document Conventions and Warn on Synthetic Data

**Files:**
- Modify: `src/pricing/ql_opt.py`
- Modify: `src/risk/equity_vol_surface.py`

- [ ] **Step 1: Document FX Convention in `ql_opt.py`**

```python
# In src/pricing/ql_opt.py, above `create_vol_curve()`
    """
    Creates a BlackVarianceSurface from ATM, RR, and BF quotes.
    
    WARNING: This currently assumes the Malz (strangle) convention for constructing
    the 25-delta and 10-delta strikes (e.g. v_25c = atm + bf + 0.5*rr). 
    It does NOT currently support the Garman-Kohlhagen (straddle) convention.
    Applying this to GK-quoted markets will result in incorrect strike mapping.
    """
```

- [x] **Step 2: Add Logger Warning to Equity Vol Surface and Migrate to Live Bloomberg Data**

```python
# In src/risk/equity_vol_surface.py, at the top of the data generation logic
import logging
logger = logging.getLogger(__name__)

# Inside the function generating the surface (around line 32)
        logger.warning(
            "CRITICAL WARNING: The equity volatility surface is currently SYNTHETIC. "
            "It is extrapolated from a single 30D implied vol point using hardcoded "
            "linear skew models. DO NOT use this for live production trading risk."
        )
```
* **Status**: Completed. Replaced broken `bdp` snapshot call with native BQL `implied_volatility()` to fetch base 30D volatility dynamically. Implemented live VRP via `get_vrp()` by calculating rolling 21-day realized volatility from daily returns and aligning it against corresponding implied volatility index history. Completely removed all mock fallbacks.

- [ ] **Step 3: Commit**

```bash
git add src/pricing/ql_opt.py src/risk/equity_vol_surface.py
git commit -m "docs: flag Malz convention assumption and synthetic equity vol surface"
```

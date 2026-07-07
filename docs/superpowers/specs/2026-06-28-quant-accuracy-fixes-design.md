# Quant Analytics Engine - Accuracy Fixes Design Spec

## Overview
This design document outlines the critical mathematical and logical fixes required for the Quant Analytics engine (`rates/FX/volatility`). The goal is to address existing bugs that cause the platform to output incorrect financial calculations, focusing strictly on accuracy and correctness before addressing performance or structural refactoring.

## Scope of Fixes

### 1. Forward Variance (FVA) Calculation
**File:** `src/risk/vol_analyzer.py`
*   **Issue:** The formula for forward variance operates on percentage volatilities (e.g., `8.5` instead of `0.085`). Squaring percentages without converting to decimals yields mathematically incorrect variance results, off by a factor of 10,000.
*   **Resolution:**
    *   Convert implied volatilities to decimals (`v / 100.0`).
    *   Apply actual/365 time weighting for tenors.
    *   Calculate forward variance: `(t2 * v2_dec**2 - t1 * v1_dec**2) / (t2 - t1)`.
    *   Convert the result back to percentage volatility for the output.
    *   Implement safety checks for negative forward variance (which indicates calendar spread arbitrage).

### 2. OIS Rate Scaling
**File:** `src/pricing/ql_rates.py`
*   **Issue:** A heuristic `rate / 100.0 if rate > 0.5 else rate` is used to scale rates. This silently corrupts rates in low-yield environments (e.g., SOFR, CNH, HKD) where rates can legitimately fall below 50bps (0.5%).
*   **Resolution:**
    *   Remove the heuristic.
    *   Assume Bloomberg rates are consistently provided in percentage terms.
    *   Enforce a strict decimal conversion: `rate / 100.0`.

### 3. FX Carry Regression Stability
**File:** `src/pricing/fx_carry_model.py`
*   **Issue:** The Ordinary Least Squares (OLS) regression relies on manual matrix inversion `np.linalg.inv(X.T @ X)`. This is numerically unstable, particularly given the high correlation among macroeconomic factors.
*   **Resolution:**
    *   Replace manual matrix inversion with `statsmodels.api.OLS(y, X).fit()`.
    *   Extract necessary outputs (coefficients, R-squared) from the `statsmodels` result.

### 4. Monte Carlo Greeks and Estimators
**File:** `src/pricing/mc_options_pricer.py`
*   **Issue 1 (Delta Estimator):** The pathwise delta estimator `mean(ITM * S_T / S0) * discount` is mathematically incorrect.
*   **Issue 2 (Exotic Greeks):** Exotic options (barrier, window) inappropriately return analytic Black-Scholes Greeks, ignoring path dependency.
*   **Issue 3 (European Barrier):** The `price_european_barrier_option()` function checks the barrier across all simulated steps (continuous monitoring), which is actually an American-style barrier.
*   **Resolution:**
    *   Fix the pathwise delta estimator to properly use the chain rule `E[I(S_T>K) * S_T/S0]`.
    *   Replace analytical Greeks for exotic options with finite difference (bump-and-reval) calculations for Delta and Gamma.
    *   Rename the continuous monitoring function to `price_continuous_barrier_option()` and implement a true European barrier function that only checks the terminal step `paths[:, -1] >= barrier`.

### 5. Volatility Surface Conventions and Data
**Files:** `src/pricing/ql_opt.py`, `src/risk/equity_vol_surface.py`
*   **Issue 1 (FX Convention):** Strike construction from 25-delta risk reversals and butterflies assumes the Malz (strangle) convention without validation, leading to incorrect strikes if the market uses Garman-Kohlhagen (straddle).
*   **Issue 2 (Equity Surface):** The equity vol surface fabricates an entire grid from a single 30D implied vol point using hardcoded linear equations, presenting synthetic data as live market data.
*   **Resolution:**
    *   Explicitly document and set the FX convention to `malz` in `ql_opt.py`.
    *   For `equity_vol_surface.py`, added a clear, prominent warning log indicating the surface is synthetic.
    *   **Live Bloomberg Data Migration (Completed)**: Replaced the broken `30Day_Implied_Volatility` snapshot fetch with native BQL `implied_volatility()` to fetch the base 30D volatility dynamically. Overwrote `get_vrp()` to compute live Variance Risk Premium using rolling 21-day realized volatility of daily returns matched with corresponding implied volatility index history (VIX/VXN/RVX/V2X). Removed all mock data fallbacks.

## Error Handling and Validation
*   Ensure division-by-zero checks are in place for forward variance calculations (e.g., when `t1 == t2`).
*   Validate that `statsmodels` handles singular matrices gracefully if multicollinearity is extreme.
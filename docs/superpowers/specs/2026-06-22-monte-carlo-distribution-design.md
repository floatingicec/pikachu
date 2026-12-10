# S&P 500 & Multi-Asset Future Price Distribution Forecast Design Spec

## Overview
Expand the existing "Monte Carlo Simulation Hub" tab (`monte_carlo`) in the Pikachu Dashboard by adding a new sub-tab: **"Asset Forecast Distribution"**. 

This feature will forecast and overlay future price probability density distributions using three distinct quantitative models:
1. **Geometric Brownian Motion (GBM):** Lognormal distribution calibrated to recent historical realized volatility.
2. **Historical Bootstrap:** Empirical distribution sampled from rolling historical price return windows.
3. **Option-Implied PDF (Gram-Charlier Expansion):** Risk-neutral probability density computed analytically from the latest VIX Index (for implied volatility) and SKEW Index (for implied skewness and tails) levels.

## Technical Details

### 1. Data Requirements & Database Integration
- **Asset Spot Price:** Loaded dynamically from `daily_prices` (e.g. `SPX Index` or any other configured ticker).
- **VIX Index:** Loaded from `daily_prices` (latest `VIX Index` price).
- **SKEW Index:** Fallback default to `135.0` (moderate skew) if not present in the database or BCon connection.
- **Historical Returns:** S&P 500 daily close prices over a 5-year lookback to feed the Bootstrap sampler.

### 2. Implemented Models

#### A. Geometric Brownian Motion (GBM)
We simulate $N$ paths ($N=10,000$) over the user-selected horizon $T$ (in days, converted to years $t = T/252$):
$$S_t = S_0 \exp\left(\left(\mu - \frac{1}{2}\sigma^2\right)t + \sigma \sqrt{t} Z\right)$$
where $\sigma$ is the annualized standard deviation computed from the last 252 trading days.

#### B. Historical Bootstrap
We sample return paths by drawing $N$ sequences of length $T$ days with replacement from the historical returns vector. The final price for each path is:
$$S_t = S_0 \prod_{i=1}^T (1 + r_i)$$
This captures fat tails, skewness, and empirical clustering without assuming normal returns.

#### C. Option-Implied PDF (Gram-Charlier Expansion)
Instead of fetching thousands of strikes live from Bloomberg, we construct the risk-neutral probability density function analytically using a Gram-Charlier expansion of the standard normal density $\phi(x)$:
$$f(x) = \phi(x) \left[ 1 + \frac{S}{6} H_3(x) + \frac{K - 3}{24} H_4(x) \right]$$
- **Implied Volatility ($\sigma$):** Sourced from the latest VIX Index close (divided by 100).
- **Implied Skewness ($S$):** Derived from the latest SKEW Index close:
  $$S = \frac{100 - \text{SKEW}}{10}$$
- **Implied Kurtosis ($K$):** Estimated using historical averages or a default parameter ($K = 3.5$).
- **$H_3(x)$ and $H_4(x)$:** Third and fourth Hermite polynomials:
  $$H_3(x) = x^3 - 3x$$
  $$H_4(x) = x^4 - 6x^2 + 3$$
- **Variable Mapping:** The standardized variable is $x = \frac{\ln(S_T/S_0) - (r - 0.5\sigma^2)t}{\sigma\sqrt{t}}$.

### 3. User Interface (UI) Layout
- **Inputs Panel:**
  - Asset Ticker (default: `SPX Index` / `ES1 Index`)
  - Target Forecast Horizon (Slider: 5d to 252d)
  - Custom Spot Price / Implied Vol override controls
  - Interactive Target Price (e.g. for probability calculations)
- **Overlay PDF Chart:** Plotly area chart displaying the three smooth density curves superimposed.
- **Interactive Calculator Card:**
  - Displays probability of finishing above/below the target price.
  - Displays 5th, 25th, 50th, 75th, and 95th percentile price points.

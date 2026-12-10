# UBS CTA Momentum Strategy — Design Spec

**Date:** 2026-06-21  
**Status:** Pending Review

---

## Goal

Implement an institutional-grade CTA Momentum signal generator that closely replicates the methodology outlined in the UBS Q-Series paper: *"CTAs: How $375 bln Influences Global Assets?"* (Pages 18-20). The strategy will evaluate an asset's price action and generate bounded signals [-1.0 to 1.0] for the Pikachu `Signal` engine.

---

## Architecture

* **File Location:** `src/strategies/implementations/ubs_cta_momentum.py`
* **Class Name:** `UbsCtaMomentumSignal(BaseStrategy)`
* **Engine Integration:** Because it inherits from `BaseStrategy`, the existing `signal_registry.py` will auto-discover it. It will natively surface in the **Signal Radar** and **Trade Scanner** tabs alongside existing strategies.

---

## The Mathematics (The Core Logic)

The algorithm operates in four distinct phases to map raw price data into a standardized conviction score.

### 1. Data Loading
- **Required History:** Minimum 2 years (~504 trading days) to allow the 1-year (252d) rolling volatility to calculate, and the longest EMA (128d) to stabilize.

### 2. Multi-Frequency EMA Crossovers (The Trend)
Calculate 3 separate exponential moving average (EMA) spreads (fast, medium, slow) on the daily close prices. This prevents single-timeframe whipsaw.
- **Fast:** `EMA(8) - EMA(24)`
- **Medium:** `EMA(16) - EMA(64)`
- **Slow:** `EMA(32) - EMA(128)`

### 3. Volatility Normalization
As defined by UBS, the raw price spread must be normalized by underlying volatility so that highly volatile assets don't overpower stable ones.
- **Volatility Metric:** 252-day (1-year) rolling standard deviation of daily price changes ($\Delta P = P_t - P_{t-1}$).
- **Z-Scoring:** Divide each of the 3 EMA spreads by the rolling volatility.
- **Aggregation:** Average the 3 volatility-adjusted spreads together to get a `Composite_Z`.

### 4. The Response Function (Cap & Floor)
Momentum strategies reduce their sensitivity to price changes once a trend becomes extreme.
- Apply the hyperbolic tangent function: `Raw_Signal = tanh(Composite_Z)`.
- This creates an S-curve that naturally bounds the output strictly between `-1.0` (Maximal Short) and `+1.0` (Maximal Long).

---

## Signal Output Rules

The `generate(self, asset: str)` method outputs a `Signal` dataclass.

* **Direction:**
  * `Long` if `Raw_Signal > 0.3`
  * `Short` if `Raw_Signal < -0.3`
  * `Neutral` if between `-0.3` and `+0.3`
* **Confidence:** The absolute value of `Raw_Signal` (0.0 to 1.0).
* **Meta (for UI inspection):** Dictionary containing the explicit values of `Fast_Z`, `Medium_Z`, `Slow_Z`, and `Raw_Signal` to allow analysts to see exactly why a trade fired.

---

## Testing Plan

A new test file `tests/strategies/test_ubs_cta_momentum.py` will be created with:
1. **Trend following behavior test:** Feed an artificially upward-trending price series, verify it outputs a `Long` signal.
2. **Bounds test:** Verify that regardless of extreme price shocks, the `Raw_Signal` in `meta` never exceeds `1.0` or falls below `-1.0`.
3. **Volatility scaling test:** Feed two assets with the same % return but different volatilities; verify the lower-volatility asset yields a higher absolute signal.

# Cross-Sectional Momentum (CSMOM) Signal — Design Spec

**Date:** 2026-06-21  
**Status:** Pending Review

---

## Goal
Integrate the existing, highly robust `MomentumAnalytics.momentum` engine into Pikachu's Signal Registry. This will create a `CrossSectionalMomentumSignal` that evaluates an asset against its peers, generating market-neutral Relative Strength signals.

---

## Architecture

* **File Location:** `src/strategies/implementations/csmom.py`
* **Class Name:** `CrossSectionalMomentumSignal(BaseStrategy)`
* **Dependencies:** Uses `src.data.analytics.momentum.MomentumAnalytics` to do the heavy mathematical lifting.

---

## Data Flow & Integration Logic

Because the `BaseStrategy.generate(asset)` method evaluates one asset at a time, but CSMOM requires a universe of peers, the strategy will act as a "universe-aware wrapper".

### 1. Universe Resolution
When `generate("EURUSD")` is called, the strategy looks up `EURUSD` in the `UNIVERSES` dictionary (defined in `signal_base.py`). 
* If it belongs to "G10 FX", it extracts the full list of G10 peers.
* If the asset doesn't belong to a predefined universe, it cannot be ranked cross-sectionally. Returns `None`.

### 2. Data Fetching
* The strategy fetches price data for *all* peers in that universe using the base class `load_data(peer, days=1200)`. 
* *Note on lookback:* We need at least 1200 days because the underlying math requires 524 days for the longest moving average + 252 days for the rolling Z-score + a buffer to ensure valid data at the tail end.

### 3. Computation Handoff
* The strategy passes the list of peer DataFrames directly to `MomentumAnalytics.momentum(dfs)`.
* It tracks the list index of our target `asset`.
* It extracts the final Cross-Sectional Z-Score (`csZ`) for our target asset on the most recent trading day.

### 4. Signal Output Rules
The strategy translates the `csZ` score into an actionable `Signal` dataclass:

* **Direction:**
  * `Long` if `csZ > +1.0` (The asset's momentum is outperforming its universe average by > 1 standard deviation).
  * `Short` if `csZ < -1.0` (The asset is drastically underperforming its peers).
  * `Neutral` if between `-1.0` and `+1.0`.
* **Confidence:** Scaled based on the absolute value of the Z-score (capped at 1.0). For example, a `csZ` of 1.5 equates to extremely high confidence.
* **Meta (for UI inspection):** Dictionary containing the raw `csZ` score, the universe used, and the asset's absolute momentum aggregate score.

---

## Testing Plan
A new test file `tests/strategies/test_csmom.py` will be created with:
1. **Universe resolution test:** Ensure it correctly identifies the peer group and drops out gracefully if an asset lacks a peer group.
2. **Signal generation test:** Mock a scenario where Asset A drastically outperforms Asset B and Asset C. Ensure Asset A gets a `Long` signal and Asset C gets a `Short` signal.
# Cross-Sectional Momentum (CSMOM) Signal — Design Spec

**Date:** 2026-06-21  
**Status:** Pending Review

---

## Goal
Integrate the existing, highly robust `MomentumAnalytics.momentum` engine into Pikachu's Signal Registry. This will create a `CrossSectionalMomentumSignal` that evaluates an asset against its peers, generating market-neutral Relative Strength signals.

---

## Architecture

* **File Location:** `src/strategies/implementations/csmom.py`
* **Class Names:** Dynamically generated per universe (e.g., `CSMOM_G10_FX`, `CSMOM_Asia_Equities`)
* **Dependencies:** Uses `src.data.analytics.momentum.MomentumAnalytics` to do the heavy mathematical lifting.

---

## Data Flow & Integration Logic

Because an asset can belong to multiple universes (e.g., AUDUSD in "G10 FX" and "Commodities"), comparing it against a merged or arbitrary universe ruins the relative strength calculation. 

To solve this, the module dynamically creates a unique strategy class for every universe defined in `UNIVERSES`.

### 1. Dynamic Registration
When `csmom.py` is imported by the registry, it loops through `UNIVERSES.items()`. For each `universe_name`, it dynamically creates a class inheriting from `BaseStrategy`. The `name` property is set to `csmom_{universe_name_lowercased}`. These are injected into the module's global namespace so `signal_registry.py` discovers them automatically.

### 2. Universe-Specific Evaluation
When `generate("AUDUSD")` is called on the `CSMOM_G10_FX` instance:
* It checks if `AUDUSD` is in its specific universe list. If not, it immediately returns `None`.
* It fetches price data for *all* peers in that specific universe using the base class `load_data(peer, days=1200)`. 
* *Note on lookback:* We need at least 1200 days because the underlying math requires 524 days for the longest moving average + 252 days for the rolling Z-score + a buffer.

### 3. Computation Handoff
* The strategy passes the list of peer DataFrames directly to `MomentumAnalytics.momentum(dfs)`.
* It extracts the final Cross-Sectional Z-Score (`csZ`) for our target asset on the most recent trading day.

### 4. Signal Output Rules
The strategy translates the `csZ` score into an actionable `Signal` dataclass:

* **Direction:**
  * `Long` if `csZ > +1.0` (The asset's momentum is outperforming its specific universe average by > 1 standard deviation).
  * `Short` if `csZ < -1.0` (The asset is drastically underperforming its peers).
  * `Neutral` if between `-1.0` and `+1.0`.
* **Confidence:** Scaled based on the absolute value of the Z-score (capped at 1.0).
* **Meta (for UI inspection):** Dictionary containing the raw `csZ` score, the exact universe evaluated, and the asset's absolute momentum aggregate score.

---

## Testing Plan
A new test file `tests/strategies/test_csmom.py` will be created with:
1. **Dynamic Generation Test:** Ensure that if there are 4 universes defined, 4 distinct strategy classes are generated and registered.
2. **Signal generation test:** Mock a scenario where Asset A outperforms Asset B. Ensure Asset A gets a `Long` signal and the `strategy` string reflects the correct universe.
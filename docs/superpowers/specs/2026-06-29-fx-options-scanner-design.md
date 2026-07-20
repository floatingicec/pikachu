# FX Options Scanner Design Specification

## Overview
Replace the existing dummy option scanner in `src/pricing/options_scanner.py` with a full, mathematically precise pricing engine backed by QuantLib (`src/pricing/ql_opt.py`). The scanner will support three option classes: **Vanilla**, **Digital** (Cash-or-Nothing), and **Double No-Touch (DNT)**. It will natively fetch required interest rates, forwards, and volatility surfaces to generate accurate pricing and Greeks.

## Architecture & Components

### 1. Data Sourcing & Rates Pipeline (`options_scanner.py`)
To avoid simplifying assumptions, the engine will compute implied dividend yields (foreign rates) dynamically:
- **Domestic Rate ($R_d$)**: Pulled from the USD OIS / swap curve located in `curve_objects` (via `src/pricing/ql_rates.py` or similar DB fetchers).
- **FX Forward Points**: Queried from `daily_prices` (e.g., `EUR3M Curncy` or similar standard forward tickers) matching the requested tenor.
- **Implied Foreign Rate ($R_f$)**: Backed out using Covered Interest Parity: $R_f = R_d - \ln(F/S) / T$.
- **Volatility Surface**: Use Bloomberg API (`bw.bdh` / `bw.bdp`) to fetch Spot, ATM, 25d Risk Reversal, and 25d Butterfly. Create a `BlackVarianceSurface` using existing `ql_opt.create_vol_surface_from_market()` methods to accurately price barrier/digital probabilities.

### 2. Options Math Engine (`src/pricing/ql_opt.py`)
The QuantLib utility class requires expansion to handle the new metrics:
- **Vanilla & Digital Pricing**: Utilize standard `AnalyticEuropeanEngine`. Digital options will use `CashOrNothingPayoff` with a payout of 1.0.
- **Halfway Decay**: A helper method that computes the initial price $P_0(t=T)$, fast-forwards the valuation date to $T/2$, re-prices holding spot and vol constant to get $P_{0.5}$, and calculates $(P_0 - P_{0.5}) / P_0 \times 100$.
- **DNT Solver**: 
  - Construct a `DoubleBarrierOption` with `DoubleBarrier.KnockOut` and `CashOrNothingPayoff`.
  - Use `AnalyticDoubleBarrierBinaryEngine` (confirmed available in QL build).
  - Wrap the QL pricer in a `scipy.optimize.brentq` routine. The objective function will target `price(OTMS) - 0.10 = 0`, solving for the symmetric OTM percentage (`OTMS`).
  - Calculate `Spot in range`: `(Spot - Lower Bar) / (Upper Bar - Lower Bar) * 100`.

### 3. Dashboard UI (`src/dashboard/fxvol_tab.py`)
- Rename the 5th sub-tab from `"🍦 Vanilla Scanner"` to `"🍦 Options Scanners"`.
- Provide a structured vertical layout inside the tab containing three distinct sub-sections:
  1. **Vanilla Options**: Split into Calls and Puts tables (3m @ 2.5% OTM, 6m @ 5.0% OTM, 1y @ 10.0% OTM).
  2. **Digital Options**: Split into Calls and Puts tables matching the Vanilla OTMS structure.
  3. **DNT Pricing**: Tables for 1m, 3m, and 1y tenors displaying the solved OTMS, lower/upper barriers, fixed 10% price, spot in range, and vol percentiles.
- Apply Pandas Styler colormaps to highlight extremes (e.g., Red/Green shading for percentiles and `Spot in range` metrics).

## Data Flow
1. User clicks **"🔄 Compute Options"** in the UI.
2. `OptionsScanner.calculate_scanner_metrics()` fires.
3. Retrieves 1-year historical vol (for percentiles), current spot, swap rates, and forwards.
4. For each pair and tenor, solves for $R_f$ and builds the `BlackVarianceSurface`.
5. For Vanilla/Digital: computes exact BS price and halfway decay.
6. For DNT: iterates `brentq` over `[0.001, 0.500]` bounds to find the OTMS yielding a 10% premium.
7. Aggregates results into Pandas DataFrames and renders them to the Streamlit view.

## Error Handling & Fallbacks
- If an exact FX forward is missing, fall back to historical average basis or assume $R_f \approx R_d$ as a last resort, logging a warning.
- Catch `ValueError` in `brentq` if a 10% DNT price is impossible (e.g., implied volatility is too high/low to hit 10% within the bounds), returning `NaN` for that cell rather than crashing the loop.
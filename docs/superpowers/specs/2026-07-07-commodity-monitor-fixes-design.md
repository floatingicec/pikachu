# Commodity Monitor Fixes Design Specification

## Overview
This design spec addresses accuracy bugs and unrealistic mock data fallbacks in the Commodity Monitor module of the quantitative analytics dashboard. It ensures that precious metals prices, commodity futures curves, and historical spreads reflect real-time/historical Bloomberg terminal data instead of randomized walks or flat base values.

## Architectural Changes

### 1. Futures Curve Reindexing & Ordering
- **Problem:** When fetching futures contracts (e.g. `GC1 Comdty` to `GC12 Comdty`), pdblp returns data frames sorted alphabetically by default (`GC1`, `GC10`, `GC11`, `GC12`, `GC2`...). This creates highly distorted shape visualizations of futures curves.
- **Solution:** Reindex the Bloomberg DataFrame with the source input `tickers` list (representing month offsets 1 through 12 chronological order) before returning it.

### 2. Soybean Crush Spread Calculation
- **Problem:** The Soybean Crush ticker `BOC1 Comdty` is not populated or returned by the Bloomberg terminal.
- **Solution:** Calculate the crush spread dynamically by fetching the underlying components:
  - `SM1 Comdty` (Soybean Meal, $/ton)
  - `BO1 Comdty` (Soybean Oil, cents/lb)
  - `S 1 Comdty` (Soybeans, cents/bu)
- **Formula:** 
  $$\\text{Crush (cents/bu)} = (\\text{SM1} \\times 2.2) + (\\text{BO1} \\times 11) - \\text{S1}$$
  This replicates standard physical processing crush margin math.

### 3. Brent/WTI Spread Calculation
- **Problem:** The spread ticker `CO1-CL1 Index` does not support historical values via pdblp.
- **Solution:** Fetch `CO1 Comdty` and `CL1 Comdty` separate dataframes, align indices, and subtract the prices.

### 4. Mock Elimination in Precious Metals
- **Problem:** `PreciousMetalsPricer.get_macro_drivers()` fell back to generating mock random walks when Bloomberg failed, leading to wrong gold prices (e.g. `$1866.44`).
- **Solution:** Eliminate mock generator. Attempt to query local database table `daily_prices` (calculating real rates via `USGG7YR Index - USGGBE10 Index`). If that also fails, raise a `ValueError` which the Streamlit frontend traps and displays as a user warning.

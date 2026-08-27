# Implementation Plan: Institutional Revamp for FX, Rates Outright & Rates Relative Value (RV) Engines

**Date:** 2026-08-25  
**Version:** 1.0.0  
**Status:** In-Progress  
**Target Domains:**
1. **FX Portfolio Management & Turn-Aware Broken-Date Engine**
2. **Rates Outright: Monotone Convex Zero Curves & Standardized DV01 Normalization**
3. **Rates Relative Value: Roll-Down Adjusted Butterflies & CTD Futures Basis**

---

## Phase 1: FX Engine Revamp & Turn-Aware Broken-Date Calendar Roll

### 1.1 Core Objectives & Mathematical Specifications
- **Broken-Date Daily Interpolation**: Generate an exact, continuous $d \in [0, 365]$ calendar-day forward point ladder from spot.
- **Turn Stripping & Isolation Engine**:
  - Extract discrete jump premiums for **Turn of the Year (TOY)**, **Quarter-End (Q1-Q4)**, **Month-End**, and **Central Bank Rate Decision Dates**.
  - Formula: $\Delta\text{PipRoll}(d) = \text{Forward Points}(d) - \text{Forward Points}(d-1) = \text{Daily Carry}(d) + \mathbb{I}_{\text{Turn}}(d) \cdot \text{Turn Premium}(d)$.
- **CIP & Cross-Currency Basis Arbitrage Scanner**:
  - Solve for cross-currency basis $x_{\text{ccy}}(T)$: $F(T) = S_0 \cdot \frac{1 + (r_{\text{quote}} + x_{\text{ccy}})\tau}{1 + r_{\text{base}}\tau}$.
  - Ingest sovereign OIS discount curves (SOFR, €STR, TONA, SONIA) via `dao.market.history`.
- **SVI/SABR Vol Surface Wing Calibration**:
  - Implement Roger Lee moment formula bounds on 10D Put to 10D Call wings to prevent negative butterfly and calendar arbitrage.
- **Triangular FX & Fixing Diagnostics**:
  - Zero-arbitrage cross verification: $|S_{\text{EUR/JPY}} - (S_{\text{EUR/USD}} \times S_{\text{USD/JPY}})| \le \text{Spread}$.
  - CFETS / PBOC fixing model: Decompose daily fixing vs. closing model run to estimate Counter-Cyclical Factor (CCF) pips.

### 1.2 Target Module Deliverables
- `src/pricing/fx_broken_date_engine.py`: Daily calendar-day roll, turn isolation, and broken-date interpolation.
- `src/pricing/cip_basis_engine.py`: CIP basis scanner, cross-currency basis curve builder.
- `src/pricing/fx_surface_engine.py`: SVI/SABR parameterization with no-arbitrage wing constraints.
- `src/dash_app/tabs/fx_forward_scanner_tab.py`: New sub-tab: *Calendar Day Roll & Turn Analyzer*.
- `src/dash_app/tabs/fxvol_tab.py`: SVI surface wings and dynamic Greek calibration.

---

## Phase 2: Rates Outright: Monotone Convex Curves & Key Rate DV01

### 2.1 Core Objectives & Mathematical Specifications
- **Monotone Convex / Tension Spline Bootstrapping (Hagan & West)**:
  - Replace raw cubic splines with `QuantLib.MonotonicConvexZero` curve bootstrapping to enforce positive instantaneous forward rates $f(t) \ge 0$ and strictly monotonic discount factors $P(0, T_1) > P(0, T_2)$.
- **Standardized Key Rate DV01 Risk Normalization**:
  - Compute standardized \$10,000/bp DV01 scaling across standard market pillars: `[1M, 3M, 6M, 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 20Y, 30Y]`.
  - Shift simulator: Parallel ($\pm 25\text{bps}$), Curve Steepening/Flattening (2s10s, 5s30s), and Curvature shocks.

### 2.2 Target Module Deliverables
- `src/pricing/curve_bootstrapper.py`: Monotone convex curve fitting via QuantLib.
- `src/pricing/sofr_ois_engine.py`: OIS zero curves, central bank meeting jump-date dates, and discount factors.
- `src/dashboard/engines/curve_browser_engine.py`: Standardized \$10k/bp DV01 normalization and curve shift simulator.
- `src/dash_app/tabs/rates_curve_tab.py`: Monotonic discount factor and zero rate visualization.

---

## Phase 3: Rates Relative Value (RV): Carry-Adjusted Flies & CTD Basis

### 3.1 Core Objectives & Mathematical Specifications
- **Roll-Down Carry Adjusted Butterflies**:
  - Calculate 3-month forward roll-down adjustments for 2s5s10s and 5s10s30s butterflies to remove false-positive mean-reversion signals caused by steep curve carry:
    $$\text{Fly}_{\text{Carry-Adj}} = \text{Fly}_t + \left(2 \cdot \text{Roll}_{5\text{Y}} - \text{Roll}_{2\text{Y}} - \text{Roll}_{10\text{Y}}\right) \cdot \Delta t$$
  - Implement regression-weighted (DV01-neutral / PCA duration-neutral) fly weights: $w = [-\beta_1, 1.0, -\beta_2]$.
- **Treasury Futures Basis & Implied Repo Rate (IRR) Engine**:
  - Calculate Implied Repo Rate (IRR), Gross Basis, Net Basis, and identify Cheapest-to-Deliver (CTD) switch scenarios under curve movements.

### 3.2 Target Module Deliverables
- `src/dashboard/engines/rates_rv_engine.py`: Roll-down carry adjusted butterfly scanner and DV01-neutral weight solver.
- `src/pricing/ctd_basis_engine.py`: Treasury futures basis and IRR calculator.
- `src/dash_app/tabs/rates_rv_scanner_tab.py`: Carry-adjusted butterfly heatmap, Z-score historical timeline, and CTD monitor.

---

## Phase 4: UAT & In-App Browser Verification Protocol

1. **Strict DAO Compliance**:
   - All data inputs must resolve via `dao.market.history(...)` and `dao.datasets.load(...)`.
   - Zero mock data or hardcoded curve series.
2. **In-App Browser Mouse & Keyboard Verification**:
   - Click navigation to the revamped FX Forward Scanner, Rates Outright, and Rates RV tabs.
   - Click dropdowns, drag tenor sliders, and type scenario shift values.
   - Confirm zero frontend errors (`.dash-fe-error`).
3. **8-Expert Institutional Council Certification**:
   - Execute `python scripts/institutional_audit_council.py` to confirm full compliance across FX PM, Rates Outright PM, and Rates RV PM benchmarks.

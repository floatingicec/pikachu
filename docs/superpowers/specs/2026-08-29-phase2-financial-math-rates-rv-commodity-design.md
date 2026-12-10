# Design Specification: Phase 2 Financial Mathematics & Relative Value Engine Hardening

**Date:** 2026-08-29  
**Author:** Lead Quant & Rates/Commodity PM Guild  
**Status:** Approved  
**Strict Mandate:** 100% Unified DAO Data Ingestion Only (`from src.data import dao`).  
**Target Routes:** `/rates-rv`, `/commodity`, `/rates`  
**Target Modules:**  
- `src/risk/rates_rv_engine.py`  
- `src/pricing/futures_curve.py`  
- `src/dash_app/tabs/rates_rv_scanner_tab.py`  
- `src/dash_app/tabs/commodity_tab.py`

---

## 1. Executive Summary & Quantitative Scope

Phase 2 hardens the mathematical formulas and institutional metrics across two key engines:
1. **Rates Relative Value (RV) Engine**:
   - Upgrades butterfly spreads (2s5s10s, 5s10s30s) from unweighted nominal spreads to **DV01-weighted & regression-weighted** fly structures:
     $$\text{Fly}_{\text{DV01}} = w_1 R_1 - R_{\text{belly}} + w_2 R_2$$
     where weights are duration/tenor-balanced ($w_1 = \frac{T_3 - T_2}{T_3 - T_1}, w_2 = \frac{T_2 - T_1}{T_3 - T_1}$).
   - Incorporates **Curve Slope Roll-Down Adjustment** in 3M Z-score ranking to isolate genuine structural curvature dislocation from steepness carry.
2. **Commodity Futures Term Structure & Roll Yield**:
   - Enhances `FuturesCurvePricer` with explicit annualized **Roll Yield (%/month & %/year)** attribution and **Convenience Yield** decomposition:
     $$\text{Roll Yield} = -\frac{P_{T_2} - P_{T_1}}{P_{T_1}} \cdot \frac{12}{T_2 - T_1}$$
   - Identifies backwardation carry vs contango drag for institutional portfolio allocations.

---

## 2. Mathematical Formulations

### 2.1 DV01-Weighted Butterfly Construction
For tenors $T_1 < T_{\text{belly}} < T_2$:
- **2s5s10s Fly** ($T_1=2, T_{\text{belly}}=5, T_2=10$):
  $$w_{2Y} = \frac{10 - 5}{10 - 2} = 0.625, \quad w_{10Y} = \frac{5 - 2}{10 - 2} = 0.375$$
  $$\text{Fly}_{2s5s10s} = 0.625 R_{2Y} - R_{5Y} + 0.375 R_{10Y}$$
- **5s10s30s Fly** ($T_1=5, T_{\text{belly}}=10, T_2=30$):
  $$w_{5Y} = \frac{30 - 10}{30 - 5} = 0.80, \quad w_{30Y} = \frac{10 - 5}{30 - 5} = 0.20$$
  $$\text{Fly}_{5s10s30s} = 0.80 R_{5Y} - R_{10Y} + 0.20 R_{30Y}$$

### 2.2 Slope Roll-Down Adjustment
- Expected 3M roll-down carry along the slope:
  $$\text{RollCarry}_{\text{fly}} = w_1 \cdot \text{Roll}_{T_1} - \text{Roll}_{\text{belly}} + w_2 \cdot \text{Roll}_{T_2}$$
- **Adjusted Fly Level**:
  $$\text{Fly}_{\text{adj}} = \text{Fly}_{\text{live}} - \text{RollCarry}_{\text{fly}}$$
- **Adjusted Z-Score**:
  $$Z_{\text{adj}} = \frac{\text{Fly}_{\text{adj}} - \mu_{\text{fly}}}{\sigma_{\text{fly}}}$$

---

## 3. Verification Protocol
1. **Rates RV Unit Tests**: Verify that 2s5s10s and 5s10s30s fly calculations produce weighted spreads matching duration neutrality.
2. **Commodity Curve Calculations**: Verify roll yield attribution across WTI, Brent, Gold, and Copper futures.
3. **Browser UI Traversal**: Validate rendering on `/rates-rv` and `/commodity` via simulated mouse and keyboard control.

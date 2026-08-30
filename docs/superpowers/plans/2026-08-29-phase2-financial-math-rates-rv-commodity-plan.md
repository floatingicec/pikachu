# Implementation Plan: Phase 2 Financial Mathematics & Relative Value Engine Hardening

**Date:** 2026-08-29  
**Status:** In Progress  
**Spec Reference:** [`docs/superpowers/specs/2026-08-29-phase2-financial-math-rates-rv-commodity-design.md`](../specs/2026-08-29-phase2-financial-math-rates-rv-commodity-design.md)  
**Strict Mandate:** 100% Unified DAO Data Access Only (`from src.data import dao`).

---

## 1. Execution Tasks Breakdown

```
┌─────────────────────────────────────────────────────────────┐
│ Task 1: Upgrade Butterfly Spreads & DV01 Weighting          │
│   • Target: src/risk/rates_rv_engine.py                     │
│   • Implement weighted 2s5s10s (0.625/1.0/0.375) and        │
│     5s10s30s (0.80/1.0/0.20) fly structures.               │
├─────────────────────────────────────────────────────────────┤
│ Task 2: Implement Slope Roll-Down Adjustment                │
│   • Target: src/risk/rates_rv_engine.py                     │
│   • Compute slope carry deduction for pure curvature Z-score│
├─────────────────────────────────────────────────────────────┤
│ Task 3: Commodity Futures Roll Yield & Convenience Yield    │
│   • Target: src/pricing/futures_curve.py                    │
│   • Add annualized %/month roll yield and convenience yield │
├─────────────────────────────────────────────────────────────┤
│ Task 4: In-App Browser Mouse & Keyboard Validation          │
│   • Target: /rates-rv, /commodity                           │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. Detailed Task Implementation

### Task 1 & 2: Rates RV Engine DV01 Weighting & Roll-Down Adjustment
- Update `DEFAULT_CURVE_SPREADS` in `src/risk/rates_rv_engine.py` to support weighted butterfly definitions.
- In `_compute_spreads`, apply duration-weighted formulas for `2Y5Y10Y_fly` and `5Y10Y30Y_fly`.
- In `generate_trade_ideas`, adjust spread Z-scores for 3M roll-down carry.

### Task 3: Commodity Futures Roll Yield & Convenience Yield
- In `src/pricing/futures_curve.py`, calculate:
  - 1M, 3M, and 12M annualized roll yields.
  - Estimated convenience yield.

### Task 4: In-App Browser Verification
- Trigger scan on `/rates-rv` and verify weighted butterfly candidates.
- Inspect term structure on `/commodity` and verify roll yield metrics.

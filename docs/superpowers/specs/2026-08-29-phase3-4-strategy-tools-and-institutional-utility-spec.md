# Design Specification: Phase 3 & 4 Strategy Tooling, Pricer Bridges & Institutional Decision-Utility

**Date:** 2026-08-29  
**Author:** Institutional Lead Architect & PM Guild  
**Status:** Approved  
**Strict Mandate:** 100% Unified DAO Data Ingestion Only (`from src.data import dao`).  
**Target Routes:** `/quantlib`, `/trade-expression`, `/xva`, `/backtest`  
**Target Modules:**  
- `src/strategies/fwdscanner.py`  
- `src/dashboard/engines/quantlib_dash_engine.py`  
- `src/dashboard/engines/trade_expression_engine.py`  
- `src/risk/xva_engine.py`  
- `src/dash_app/tabs/xva_tab.py`  
- `src/dash_app/tabs/backtest_tab.py`

---

## 1. Executive Summary & Objectives

This specification covers:
1. **Phase 3 (Strategy Tooling & Pricer Bridges)**:
   - **QuantLib Forward Scanner Bridge**: Connect `ForwardScanner` and `FXPointsEngine` to live/cached yield curve tenors and spot rates so CIP forward points and carry curves evaluate seamlessly in real time.
   - **Trade Expression Optimizer**: Integrate linear (Spot, Forward) and non-linear (Vanilla Options, Call Spreads, Risk Reversals) payoffs using QuantLib analytics with full transparency.
2. **Phase 4 (Institutional Decision-Utility & Risk Netting)**:
   - **XVA Portfolio Loader**: Enable 1-click loading of live DAO risk positions into SA-CCR (Basel III) and FVA calculations.
   - **Strategy Backtester Baseline Comparison**: Pre-populate default comparative benchmark baskets (e.g. Trend Following, Momentum, Carry, 60/40 benchmark) to eliminate empty basket friction.

---

## 2. Quantitative Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                 Unified DAO Storage Layer                   │
│   (market.daily_prices, fx_forwards.snapshot, ir_curves)    │
└──────────────────────────────┬──────────────────────────────┘
                               │ DataResult[pd.DataFrame]
                               ▼
┌─────────────────────────────────────────────────────────────┐
│              Pricing & Strategy Engines                     │
│   • ForwardScanner (Covered Interest Parity Forward Points) │
│   • TradeExpressionEngine (Non-Linear Payoffs & Greeks)     │
│   • XVA Engine (SA-CCR EAD = α × [RC + PFE] & FVA)          │
│   • Multi-Strategy Backtester Basket Comparator             │
└──────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────┐
│                Institutional Dash Views                     │
│   • /quantlib -> Forward Scanner & Vol Smile                │
│   • /trade-expression -> Spot vs Fwd vs Option Comparison   │
│   • /xva -> SA-CCR & FVA Risk Profiles                      │
│   • /backtest -> Comparative Strategy Leaderboard           │
└─────────────────────────────────────────────────────────────┘
```

---

## 3. Verification Protocol
1. Verify QuantLib forward scan execution via mouse clicks on `/quantlib`.
2. Evaluate trade expressions on `/trade-expression` and verify the comparative payoff table.
3. Test XVA and Backtest tabs in the in-app browser.

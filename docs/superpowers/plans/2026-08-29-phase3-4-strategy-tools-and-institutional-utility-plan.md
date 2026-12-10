# Implementation Plan: Phase 3 & 4 Strategy Tooling, Pricer Bridges & Institutional Decision-Utility

**Date:** 2026-08-29  
**Status:** In Progress  
**Spec Reference:** [`docs/superpowers/specs/2026-08-29-phase3-4-strategy-tools-and-institutional-utility-spec.md`](../specs/2026-08-29-phase3-4-strategy-tools-and-institutional-utility-spec.md)  
**Strict Mandate:** 100% Unified DAO Data Access Only (`from src.data import dao`).

---

## 1. Execution Breakdown

```
┌─────────────────────────────────────────────────────────────┐
│ Task 1: Connect QuantLib Forward Scanner to DAO Feeds       │
│   • Target: src/strategies/fwdscanner.py                    │
│   • Target: src/dashboard/engines/fx_points_engine.py       │
├─────────────────────────────────────────────────────────────┤
│ Task 2: Reconnect Trade Expression Optimizer Spot/Fwd Feed  │
│   • Target: src/dashboard/engines/trade_expression_engine.py│
│   • Supply canonical spot, forward points, and IV parameters│
├─────────────────────────────────────────────────────────────┤
│ Task 3: XVA Live Portfolio Netting & Fallback Clear Alert   │
│   • Target: src/dash_app/tabs/xva_tab.py                    │
│   • Target: src/risk/xva_engine.py                          │
├─────────────────────────────────────────────────────────────┤
│ Task 4: Strategy Backtester Benchmark Initialization       │
│   • Target: src/dash_app/tabs/backtest_tab.py               │
│   • Pre-populate default comparative baskets on initial load│
└─────────────────────────────────────────────────────────────┘
```

---

## 2. In-App Browser Verification
- Open in-app browser and navigate to `/quantlib`, `/trade-expression`, `/xva`, and `/backtest`.
- Simulate mouse clicks and keyboard typing to verify smooth execution.

# Pikachu 3-Layer Quantitative Pricing Architecture

Implemented incrementally on branch `dec19threelayers` with **zero breaking changes** to existing pricers, Dash tabs, or legacy imports.

```text
┌─────────────────────────────────────────────────────────────────────────┐
│  Layer 3: Cross-Asset Engines (Built ONCE, asset-agnostic)              │
│  src/pricing/registry.py · compute_book_scenario_pnl · Greek P&L Explain│
│  src/risk/ (Scenarios, XVA) · src/backtest/ (Validation, Sweeps)        │
├─────────────────────────────────────────────────────────────────────────┤
│  Layer 2: Asset-Class Specialist Packages (SEPARATE, convention-pure)   │
│  src/pricing/rates/        -> RatesPricerAdapter   (QuantLib IRS/OIS)   │
│  src/pricing/fx/           -> FxPricerAdapter      (SABR-5P/TS-SLV/DD)  │
│  src/pricing/commodities/  -> CommoditiesPricerAdapter (Strip/Black-76) │
│  src/pricing/vol/          -> Variance/Bimodal/MC specialist solvers    │
│  All implement:  price(instrument, env: MarketEnvironment) -> ValuationResult
├─────────────────────────────────────────────────────────────────────────┤
│  Layer 1: Shared Quant Kernel (src/pricing/common/)                     │
│  market_env.py      -> Immutable MarketEnvironment + .from_dao()/.bump()│
│  contracts.py       -> Typed Instruments, ValuationResult, PricerProtocol│
│  calendars.py       -> QuantLib JointCalendar dual-ccy FX value dates   │
│  vol_arbitrage.py   -> Butterfly & Calendar static no-arbitrage checks  │
│  pnl_attribution.py -> 2nd-order Taylor Greek P&L & cross-asset book P&L│
└─────────────────────────────────────────────────────────────────────────┘
```

## Design Rules
1. **Zero Math Rewrites**: Existing flat modules in `src/pricing/` stay untouched at their original paths; Layer 2 packages re-export them lazily (PEP 562) and wrap them via thin `PricerProtocol` adapters.
2. **Single Market Snapshot**: Cross-asset workflows load `MarketEnvironment.from_dao(as_of_date)` once (preferring `USD_SOFR_OIS` over lagging `USD-OIS`) and run shocks purely in-memory via `env.bump(...)`.
3. **Strict Zero-Mock**: Missing curves, spots, smiles, or futures strips return `ValuationResult.unavailable(..., status=DataStatus.UNAVAILABLE)` — never fabricated constants.
4. **New Code Placement**: Place shared primitives in `src/pricing/common/` and new asset-class instruments/pricers inside `src/pricing/{rates,fx,commodities,vol}/`.

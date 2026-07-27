# Unified Data Access Refactor Progress

Last verified: 2026-07-27

Branch: `codex/unified-data-access`

Execution plan: `docs/superpowers/plans/2026-07-26-unified-data-access.md`

## Verified task status

| Task | Status | Evidence |
|---|---|---|
| 0-8 | Complete | Characterization, contracts, registry, provider adapters, storage, quality, snapshots, and query coordination are committed. |
| 9 | Complete | Lazy singleton facade committed in `57fc5d8`; facade and import-safety tests passed with no import-time I/O. |
| 10 | Production hardening required | Data Hub quality/refresh/edit APIs and UI were committed in `4568a1b`, but the default refresh coordinator and SQL manual-edit implementation still need production wiring before final acceptance. |
| 11 | Complete for the planned consumer suite | Market/pricing/risk/strategy migration committed in `abbc610`; the consumer migration suite passes. Additional persistence callers discovered by the repository-wide audit are being handled in Task 12. |
| 12 | In progress | Reference, datasets, trading, admin, dashboard, strategy, risk, pricing, and LLM-tool slices are committed. Remaining callers are listed below. |
| 13-16 | Pending | Snapshot pinning, parity/boundary enforcement, legacy deletion, and final verification have not started. |

## Task 12 completed slices

- Public `reference`, `datasets`, and `trading` namespaces with repository-backed unavailable-data results.
- Bounded admin catalog/browse APIs and typed curve publication.
- Dashboard tabs and analytics engines migrated away from `get_dashboard_dao()` and private engines.
- Signal reads/writes moved through `dao.trading`; application callers no longer import `signal_db`.
- Market-backed risk monitors migrated for commodity dislocation, FX MarFA, gold LPPLS, regimes, crowded trades, and vol carry.
- Strategy market data migrated for rates/FX signals, seasonality, EM equities, and DeMark; synthetic OHLC fallbacks removed.
- Curve Hub commodity and FX-forward reads moved to typed datasets; fabricated commodity curves removed.
- LLM data tools use public DAO history and bounded admin browsing; arbitrary SQL execution removed.
- Portfolio risk limits, funding stress, and macro-surprise inputs moved to typed datasets/history.
- Swaption volatility and Monte Carlo inputs moved to the DAO; random/static missing-data fallbacks removed.

## Task 12 remaining work

- Migrate `cb_policy_monitor`, `cip_basis_monitor`, `cycle_regime_clock`, and `global_liquidity_monitor`.
- Migrate `hsi_morning_momentum`, `ir_curves`, `macro_runner`, and remaining `core.oms` persistence.
- Remove remaining application use of `data_loader`, `s_data_load`, dashboard engine helpers, and direct provider wrappers.
- Move dashboard precomputation out of `src.data` and route all derived-data publication through typed DAO mutations.
- Migrate legacy computation modules to receive inputs through `dao`.
- Finish production implementations for admin refresh and audited edits.
- Run the complete Task 12 regression set and the repository-wide direct-persistence audit.

## Latest verification

- `tests/pricing/test_mc_forecast_data_access.py` plus market consumer migration: 85 passed, 7 skipped.
- Macro-surprise plus market consumer migration: 90 passed, 7 skipped.
- Curve Hub, dataset repository, commodity pricing, and consumer migration: 105 passed, 7 skipped.
- Known compile warnings are reserved for Task 16.

# Backtesting P&L Vector Consolidation Design

**Status:** Implemented and live-UI verified  
**Last updated:** 2026-08-18  
**Active routes:** `/backtest`, `/event-study`

## Goal

Make the active Strategy Backtesting and Event Study tabs produce explicit, auditable P&L vectors. A run may be spot-only only when the user selects no roll. Once a roll treatment is selected, dated roll inputs are mandatory and missing roll data blocks the run instead of becoming zero.

## Delivered State

The shared accounting boundary, engine integrations, strict roll behavior, and the two active Dash-tab controls described below are implemented. The current build was exercised through rendered dashboard controls using mouse and keyboard only.

Delivered behavior:

- Vectorized instructions become persistent target positions and earn next-bar P&L.
- Event-driven signals are generated once, executed on the next bar, and normalized into the shared schema.
- Commission and slippage are applied to turnover rather than every return observation.
- Manual annualized and daily roll accrue over actual calendar-day gaps, including weekends.
- Canonical roll uses a dated market series and blocks when required observations are unavailable.
- Spot-only runs are explicitly marked `SPOT_ONLY`; configured and complete roll runs are marked `COMPLETE`.
- Trade ledgers are built only from observed position changes. No pseudo-trade or hard-coded fallback row is allowed.
- Portfolio output exports the canonical vector and uses `NATIVE_UNCONVERTED` when reporting-currency conversion is still required.

## Scope

This change is limited to:

- `src/dash_app/tabs/backtest_tab.py`
- `src/dash_app/tabs/event_study_tab.py`
- `src/backtest/`
- focused tests for those modules and tabs

No unrelated dashboard tab, pricing module, risk module, or data-access contract will be changed.

## Architecture

`src/backtest/pnl_vector.py` is the shared accounting boundary. It has no UI or data-access dependency; callers supply marks, positions, costs, and explicit roll inputs.

It will provide:

- `RollSpec`: explicit roll mode, units, source, value/series and strictness.
- `RollDataRequiredError`: raised whenever requested roll data is absent or incomplete.
- conversion of discrete strategy instructions into persistent target positions.
- interval roll accrual using actual calendar-day gaps.
- canonical daily P&L-vector construction for vectorized returns and event equity ledgers.
- round-trip trade construction from position history without fabricated fallback trades.

The canonical P&L-vector schema is:

| column | meaning |
|---|---|
| `date` | valuation date |
| `instrument` | dashboard symbol |
| `position` | signed target position or exposure |
| `mark` | valuation mark |
| `daily_spot_pnl` | cash P&L from the underlying mark move |
| `daily_carry_pnl` | carry/slide attribution when provided |
| `daily_curve_pnl` | curve attribution when provided |
| `daily_roll_pnl` | explicit roll accrual/execution P&L |
| `daily_transaction_cost` | commissions, slippage and roll friction |
| `daily_fx_conversion_pnl` | reporting-currency conversion effect |
| `daily_residual_pnl` | unexplained remainder |
| `daily_total_pnl` | sum of all daily components |
| `cumulative_total_pnl` | cumulative cash P&L |
| `equity` | capital plus cumulative P&L |
| `data_status` | `COMPLETE`, `SPOT_ONLY`, or `NATIVE_UNCONVERTED` when reporting-currency conversion is still required |
| `roll_source` | explicit roll provenance |

Existing return fields and `BacktestResult` attributes remain available. New fields are optional and backward compatible.

The roll calculation for an annualized basis-point input is:

```text
interval_roll_bps[t] = roll_bps[t-1] * calendar_days(t-1, t) / 365
roll_return[t]       = held_position[t] * interval_roll_bps[t] / 10,000
```

`held_position[t]` is the prior target position. Therefore a positive roll input benefits a long position and penalizes a short position. A newly opened position does not earn roll until it has been held across a valuation interval.

## Vectorized Mode

- Generate signals once.
- Interpret BUY/SELL/CLOSE values as instructions and convert them through a state machine into persistent positions.
- Apply next-bar returns to the prior target position.
- Apply commission and slippage to turnover.
- Accrue explicitly configured roll over each calendar interval.
- Return the canonical P&L vector and real round-trip trades.

## Event-Driven Mode

- Generate the full vectorized signal frame once, not once per bar.
- Execute a signal on the next bar, not the same close that generated it.
- Use `Strategy.on_bar` only when no vector signal frame is available.
- Iterate aligned bars in linear time without repeated historical DataFrame masks.
- Correct signed short-position cash/equity accounting.
- Accrue explicitly configured roll to positions held across the interval.
- Normalize its equity, cost and roll ledgers into the canonical P&L-vector schema.

## Portfolio Backtester

- Preserve instrument-specific daily revaluation and attribution.
- Add canonical P&L-vector export.
- Apply FX direction consistently.
- Make constant-maturity roll genuinely daily.
- Expose roll execution P&L separately from residual.
- Keep its existing result dictionary contract intact.

## Roll Contract

Supported modes:

- `none`: intentional spot-only calculation.
- `annualized_bps`: annualized roll/carry in basis points, accrued using actual calendar days.
- `daily_bps`: roll in basis points per calendar day.
- canonical market mode in the UI: loads a dated annualized-bps series and converts it into a strict `RollSpec`.

The accepted UI aliases normalize as follows:

| UI/API value | normalized accounting mode |
|---|---|
| `spot_only` | `none` |
| `manual_annualized_bps` | `annualized_bps` |
| `canonical_annualized_bps` | `annualized_bps` |
| `manual_daily_bps` | `daily_bps` |

For strict roll modes:

- missing series blocks the run;
- missing observations for an active holding interval block the run;
- zero is a valid observed value, but absence is not zero;
- the selected pricing cut is provenance metadata and never a hard-coded multiplier.

## Dashboard

Both active tabs expose:

- explicit roll treatment;
- manual roll value when applicable;
- a clear spot-only/complete status;
- P&L attribution output;
- no fabricated trade ledger rows;
- graceful, concise error alerts without Python tracebacks.

### Strategy Backtester (`/backtest`)

Visible roll choices are:

- `Spot only (no roll)`;
- `Canonical FX carry (annualized bps, NY 5pm)`;
- `Manual annualized roll (bps/year)`;
- `Manual daily roll (bps/calendar day)`.

The manual value field is enabled only for manual modes. Successful runs render a paginated daily P&L table containing spot, roll, transaction-cost, residual, total, cumulative, status, and source columns, followed by a truthful round-trip ledger. A requested canonical series that is unavailable removes prior results and renders a concise blocking error.

### Event Study Analyzer (`/event-study`)

Visible roll choices are:

- `Spot only (no roll)`;
- `Canonical market roll (annualized bps)`;
- `Manual annualized roll (bps/year)`;
- `Manual daily roll (bps/calendar day)`.

The engine produces a daily vector for each event path and returns it in `pnl_vectors`. The current UI summarizes those paths into performance cards, mean/underwater charts, and a per-event blotter with spot, roll, and total return. The selected pricing cut is reported in result provenance.

## Testing

Focused automated tests cover:

- instruction-to-position persistence;
- next-bar application and cash attribution;
- commission and slippage turnover costs;
- annualized and daily roll accrual over weekend gaps;
- strict missing-roll failure;
- vectorized/event position-method consistency;
- next-bar event execution;
- signed short equity accounting;
- portfolio canonical-vector reconciliation;
- dashboard roll controls and removal of fabricated trades.

Focused verification on 2026-08-18 collected 19 tests across the shared vector, both engine modes, portfolio export, Event Study data access, and dashboard roll controls; all 19 passed in the `antig` environment.

### Live UI acceptance record — 2026-08-18

| Route and scenario | observed result | acceptance |
|---|---|---|
| Backtest, vectorized, spot-only | `SPOT_ONLY / none`; roll column zero; +3.23%; one marked trade | pass |
| Backtest, vectorized, manual 365 bps/year | `COMPLETE / manual-ui`; approximately -$10 per one-day interval and -$30 per weekend for the short position; +2.36% | pass |
| Backtest, event-driven, manual 365 bps/year | `COMPLETE / manual-ui`; roll changes sign with position; 14 real trades; +2.75% | pass |
| Backtest, canonical USDKRW roll unavailable | manual input disabled; run blocked with a concise missing-history alert; stale results removed | pass |
| Event Study, long USDJPY, spot-only | `SPOT_ONLY / none / 5pm_ny`; 11 events; roll return zero | pass |
| Event Study, long USDJPY, manual 365 bps/year | `COMPLETE / manual`; +90 bps roll for each 90-calendar-day event path | pass |
| Event Study, long USDJPY, canonical roll | `COMPLETE / unified_dao:USDJPY:5pm_ny`; approximately -2.9 to -3.3 bps roll per event | pass |
| Event Study, missing manual value | concise validation alert and prior results cleared | pass, but validation is delayed |

The numeric returns above are a UAT snapshot, not permanent golden values; market-data revisions can change them. Status, provenance, sign, weekend accrual, blocking, and reconciliation behavior are the normative assertions.

## Known Gaps and Follow-up Requirements

These items were observed after implementation and are not represented as completed capabilities:

1. **Engine-mode semantic parity:** identical Backtest controls produced one persistent vectorized trade but 14 alternating event-driven trades. If `Engine Mode` is intended to change only execution mechanics, both paths must consume the same strategy target-position contract. Otherwise the UI must explain that the modes implement different strategy semantics.
2. **Event Study audit surface:** daily event-path vectors exist in the engine but are not exposed in the UI. The tab also lacks notional, reporting currency, transaction-cost, and residual controls/output, so it cannot yet audit a real trade's cash P&L from the UI alone.
3. **Data-health consistency:** global `100% Canonical`, provider `ON`, and zero-quality-issue banners can coexist with missing-column, provider-timeout, circuit-breaker, and fallback-store alerts. Shell health, selected-series coverage, source freshness, and roll completeness must be reported separately.
4. **Validation ordering:** missing manual roll is validated only after several seconds of data work. Required UI inputs must be rejected before DAO access.
5. **Shared terminology and provenance:** the two tabs currently use different canonical labels and `manual-ui` versus `manual` source values. A shared roll-control component and provenance vocabulary remain required.
6. **Accessibility:** manual-roll inputs and the holding-horizon slider need explicit accessible names/values; result tabs need `aria-selected` state.
7. **Performance telemetry:** measured end-to-end time does not separate data acquisition from accounting computation. `Vectorized (Fast)` cannot be evaluated from the current single aggregate timing.

## Non-Goals

- No replacement of the unified DAO.
- No modification of non-backtesting tabs.
- No claim that one generic close-price return formula prices every derivative; derivative valuation remains in instrument adapters/`PortfolioBacktester`.
- No synthetic market roll data.

## Self-Review

- Same-day look-ahead is explicitly prohibited.
- Roll absence cannot silently become zero after the user requests roll.
- Existing public signatures gain optional keyword arguments only.
- Existing result attributes remain available.
- UI changes are confined to the two active backtesting-related tabs.

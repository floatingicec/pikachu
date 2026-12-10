# BNP Phase 2 Signal And Backtest Layer Design

## Goal

Turn the Phase 1 BNP-inspired monitors into actionable, testable signal engines with historical backtests and a combined dashboard view.

## Scope

Phase 2 will add one reusable signal/backtest layer on top of the existing Phase 1 modules:

- Gold LPPLS-style regime strategy and buy-and-hold comparison.
- FX MarFA residual mean-reversion strategy backtests.
- Commodity dislocation mean-reversion strategy backtests.
- A combined current-signal table for dashboard use.

This phase will not create a standalone BNP MarFA universe, DataHub accessor, or mocked signal data. It will use existing Phase 1 fetchers and return empty states when data is unavailable.

## Architecture

Add `src/risk/bnp_signal_layer.py` as a thin orchestration module. It will call:

- `src/risk/gold_lppls_monitor.py`
- `src/risk/fx_marfa_pca_screener.py`
- `src/risk/commodity_dislocation_monitor.py`

The new module will expose pure functions for unit testing and optional live wrappers for dashboard use:

- `build_gold_signal(monitor_df, mode="flat_late")`
- `backtest_gold_signal(monitor_df, mode="flat_late")`
- `build_fx_marfa_signals(screener_result, threshold=1.5)`
- `backtest_fx_marfa(price_df, lookback=252, threshold=1.5, holding_days=10)`
- `build_commodity_signals(dislocation_df, threshold=1.5)`
- `backtest_commodity_dislocations(price_df, lookback=252, threshold=1.5, holding_days=10)`
- `get_bnp_signal_dashboard()`

All current-signal functions will return a normalized DataFrame schema:

| column | meaning |
|---|---|
| `module` | `Gold Bubble`, `FX MarFA`, or `Commodity Dislocation` |
| `instrument` | ticker, pair, ratio, or metric name |
| `signal` | concise signal label |
| `direction` | `Long`, `Short`, `Flat`, `Pair`, or `Risk Warning` |
| `score` | signed score such as CI or z-score |
| `confidence` | normalized absolute conviction from 0 to 1 |
| `horizon` | expected signal horizon |
| `rationale` | human-readable explanation |
| `risk_note` | caveat or stop/risk context |

Backtest functions will return a dictionary with:

- `returns`: DataFrame of strategy and benchmark returns.
- `stats`: single-row DataFrame with annualized return, annualized vol, Sharpe, max drawdown, hit rate, turnover, and sample size.
- `trades`: event-level DataFrame where available.

## Gold Backtest

Gold uses the Phase 1 confidence indicator history.

Position mapping:

- `CI <= 0.1`: flat.
- `0.1 < CI <= 0.7`: long gold.
- `CI > 0.7`: default flat, with optional `mode="short_late"` for tactical short.

The backtest will use next-day returns to avoid look-ahead. It will compare strategy returns against buy-and-hold gold. Statistics will use daily annualization with 252 trading days.

## FX MarFA Backtest

FX MarFA uses rolling PCA residuals. For each date with enough lookback:

- z-score above threshold creates a short residual position.
- z-score below negative threshold creates a long residual position.
- position is held for `holding_days` unless a new signal replaces it.

The implementation will use next-day log returns from the same price matrix. Cross-sectional positions will be dollar-normalized by total absolute exposure so a day with many signals is not mechanically higher risk than a day with one signal.

## Commodity Backtest

Commodity dislocation backtests will focus on ratio/spread metrics with clear tradable legs:

- Gold/Silver Ratio: high means short gold/long silver; low means long gold/short silver.
- Brent-WTI Spread: high means short Brent/long WTI; low means long Brent/short WTI.
- Copper/Gold Ratio: high means short copper/long gold; low means long copper/short gold.
- Oil/Gold Ratio: high means short WTI/long gold; low means long WTI/short gold.
- Copper/Silver Ratio: high means short copper/long silver; low means long copper/short silver.

Positions will use next-day log returns and equal notional long/short legs. A signal is active while the z-score remains beyond threshold or for the configured holding period, whichever is simpler and deterministic in implementation. The initial implementation will prefer holding-period signals for easier testability.

## Dashboard

Add a `BNP Signals` sub-tab to `src/dashboard/cross_asset_tab.py`. It will show:

- Combined current signal table.
- Summary cards: number of active signals, highest-confidence signal, strongest risk warning.
- Expanders for Gold, FX, and Commodity backtest stats.
- Plotly cumulative return charts for available backtests.

The tab will render empty-state messages when live SQL dependencies are unavailable. It will not create random fallback signals.

## Error Handling

- Empty inputs return empty DataFrames and `available=False` summaries.
- Missing module data should not abort the full dashboard tab.
- Backtests with fewer than 30 observations return empty stats.
- Division by zero in volatility, drawdown, or exposure normalization returns `NaN` stats rather than exceptions.

## Testing

Add `tests/risk/test_bnp_signal_layer.py` covering:

- Gold signal mapping at each confidence regime.
- Gold backtest uses shifted positions and produces strategy/benchmark stats.
- FX MarFA signal conversion from residual z-scores.
- FX backtest creates dollar-normalized positions and avoids same-day look-ahead.
- Commodity signal leg mapping for high and low dislocations.
- Commodity backtest computes long/short pair returns.
- Empty inputs return empty signal/backtest outputs.

Existing pytest collection is currently blocked in this environment by missing `pytz` from shared `tests/conftest.py`. Verification will include direct function checks plus the normal pytest command, with the dependency blocker documented if still present.

## Non-Goals

- No full nonlinear LPPLS fitting in this phase.
- No expansion into uncovered rates/equity/credit MarFA universes.
- No live order-generation or portfolio construction.
- No invented replacement for removed `USSW10 Curncy`.

## Self-Review

- No placeholders remain.
- Scope is one coherent implementation: normalized BNP signals plus backtests.
- Backtest assumptions explicitly avoid same-day look-ahead.
- Dashboard behavior is empty-safe and avoids mock data.

# Event Study Analyzer and Strategy Backtester UI/Architecture Gap Report

**Date:** 2026-08-17  
**Application tested:** Dash application at `http://localhost:8050`  
**Method:** Code trace plus end-user UAT through visible dashboard controls. All trade configuration and execution actions were performed through the dashboard UI. No callback endpoint or engine function was invoked to manufacture a UI result.

## Executive conclusion

The Event Study Analyzer is usable for exploratory post-event path analysis, but its outputs do not consistently implement the contracts in `fin_workflow.md`. It is particularly unsafe for rates because a percentage change in a yield is relabeled as basis-point P&L, and it can silently move old event dates forward by more than a year to the first available observation.

The Strategy Backtester is currently blocked for ordinary users. All three selected macro templates failed through the UI with `Backtest execution failed: Data access result is not usable`. The primary architectural cause is that `BacktestData` requests `AccessPolicy.BACKTEST`, while the governed data layer requires a pinned snapshot; neither `BacktestData` nor the Dash UI supplies or exposes a snapshot ID. The page nevertheless shows `100% Canonical`, `Quality issues: 0`, and `Strategy Backtester: READY`.

The macro template names also overstate what is implemented. The labels in the UI describe multi-leg institutional trades, but most are aliases for generic single-series technical signals.

**Recommendation:** treat event-study results as exploratory only and do not use Strategy Backtester output for trading decisions until the P0 items below are resolved.

## How to reach and use the two pages

### Event Study Analyzer

1. In the left navigation, expand **Analysis: Market Evidence**.
2. Click **Event Study Analyzer**.
3. Choose Asset Class, Ticker, Direction, Holding Horizon, Trigger Event Type, and Roll Pricing Cut.
4. Click **Run Vector Backtest**.
5. Review the warnings first, then Total Trades, Win Rate, Avg P&L, Sharpe, VaR, return-path chart, and simulated-trades blotter.

Important limitations: results remain visible after an input changes, so make sure the blotter belongs to the latest run. `Daily Roll pricing Cut` is meaningful only for FX in the current engine. Rates output is not a valid DV01/P&L calculation.

### Strategy Backtester

1. In the left navigation, expand **Planning: Validation**.
2. Click **Strategy Backtester**.
3. Select a ticker and date range, then choose a Strategy Template.
4. Set strategy parameters, Engine Mode, Initial Capital, and Commission.
5. Click **Run Single Backtest**.

At present, the normal UI workflow stops at the governed-data error. There is no snapshot selector, data-coverage check, or actionable remediation link.

## Three macro trades selected from `fin_workflow.md`

The three trades were selected because both pages expose related controls or named templates:

| Trade | Guide workflow | Event-study expression | Backtest template expression |
|---|---|---|---|
| G10 policy decoupling | 8.1 | Short USD/JPY after central-bank rate changes | G10 Policy Decoupling, EUR/USD primary leg, USD/JPY hedge leg |
| US Treasury curve steepener | 8.2 | Long US 10Y yield series after central-bank rate changes, 6-month horizon | US Treasury Curve Steepener on USGG10YR |
| Gold / real-yield inflation hedge | 8.4 | Long Gold after macro-surprise peaks | Real Assets & Inflation Hedge on GC1 |

These are approximations because the UI does not provide the multi-leg sizing, DV01 hedge, forward roll, real-yield overlay, stop, or target controls specified by the guide.

## UI UAT results

### 1. G10 policy decoupling

**Event Study controls:** FX / USDJPY / Short / 3 months / Central Bank Rate Changes / 5pm NY.

Result: execution succeeded with 11 simulated events. The UI reported 27.3% win rate, -350.3 bps average P&L, -0.88 Sharpe, and 1,117.7 bps 95% VaR. It also displayed provider/canonical warnings. The result is a single USD/JPY directional event study, not the guide's 50/50 EUR/USD-forward plus short-USD/JPY-forward trade.

**Strategy Backtester controls:** EURUSD Curncy / G10 Policy Decoupling / USDJPY Curncy hedge leg / Vectorized / 2 bps commission. Both `2024-01-02–2026-08-01` and `2022-03-01–2024-08-01` were tried.

Result: both attempts failed with `Data access result is not usable`. The template initially defaulted the hedge leg to `USDTWD Curncy`, contradicting its own label.

### 2. US Treasury curve steepener

**Event Study controls:** Rates / USGG10YR / Long / 6 months / Central Bank Rate Changes / 5pm NY.

Result: execution succeeded with 11 events. The UI reported 81.8% win rate, +1,953.1 bps average P&L, 1.31 Sharpe, and 713.2 bps 95% VaR.

The values are dimensionally wrong for a rates trade. For example, the move from 2.1849% to 3.3578% was displayed as +5,368.2 bps because the engine calculated a 53.68% relative change in the yield and multiplied it by 100. The actual yield change is approximately +117.3 bps, before DV01 conversion. No 2Y leg or DV01-neutral hedge exists in this event study.

**Strategy Backtester controls:** USGG10YR Index / US Treasury Curve Steepener / `2022-03-01–2024-08-01` / Vectorized.

Result: failed with `Data access result is not usable`. The named template maps to `global_rates_pca`; it is not a 2s10s spread adapter and does not expose DV01 weights or futures roll controls.

### 3. Gold / real-yield inflation hedge

**Event Study controls:** Commodities / GOLD / Long / 3 months / Macro Surprise Peak (>1.5) / 5pm NY.

Result: execution succeeded with 7 events. The UI reported 42.9% win rate, -130.3 bps average P&L, -0.26 Sharpe, and 1,079.5 bps 95% VaR.

Two 2021 triggers were both backfilled to the same 2022-03-07 Gold observation, producing duplicate entry and exit paths. This is not a valid event observation and materially contaminates the summary.

**Strategy Backtester controls:** GC1 Comdty / Real Assets & Inflation Hedge / `2022-03-01–2024-08-01` / Vectorized. The visible default Momentum Threshold was 20%; it was corrected to 0.2% before execution.

Result: failed with `Data access result is not usable`. The named template maps only to the generic momentum strategy. It does not include real yields, DXY, CFTC positioning, DeMark confirmation, or the 2x ATR trailing stop described in the guide.

## Prioritized gaps

### P0 — blocks use or can produce materially false results

1. **Backtest data contract cannot be satisfied through the UI.**
   - `src/backtest/data.py:146-153` calls `dao.market.history(..., policy=AccessPolicy.BACKTEST)` and immediately calls `require_usable()`.
   - `src/data/access/query.py:596-621` requires a pinned snapshot for point-in-time history when one cannot be created automatically.
   - `BacktestData.load_from_sql()` has no `snapshot_id` or `data_context` argument, and `src/dash_app/tabs/backtest_tab.py:725-738` does not create or pass either one.
   - Impact: ordinary single-template backtests fail before strategy execution.
   - Fix: make snapshot creation/selection an explicit pre-run step; pass a `DataAccessContext` through `BacktestData`; display snapshot ID, cutoff, source, coverage, and warning details in the result.

2. **Rates event-study math is dimensionally incorrect.**
   - `src/backtest/event_study_engine.py:251-265` applies percent-price-return math to every asset class and relabels the result as bps.
   - Impact: a 117 bp yield move appeared as 5,368 bps.
   - Fix: define asset-class adapters. Rates should use yield change in bps and, for trade P&L, DV01/convexity with position direction. Futures and swaps need contract-specific valuation.

3. **Event dates outside data coverage are silently moved to the first later observation.**
   - `src/backtest/event_study_engine.py:220-239` uses `get_indexer(..., method="bfill")` without a maximum tolerance.
   - Impact: two distinct 2021 Gold events became identical 2022 trades.
   - Fix: reject events outside coverage or beyond a small trading-calendar tolerance; show excluded events and reasons.

4. **The trade ledger can fabricate transactions.**
   - `src/dash_app/tabs/backtest_tab.py:93-130` synthesizes periodic pseudo-trades from an equity curve, alternates `LONG STRADDLE`/`SHORT STRADDLE`, and finally falls back to a hard-coded 2023 trade with +8.20% return.
   - Impact: the page can present invented entries, exits, side, and P&L as a realized execution ledger.
   - Fix: never synthesize trade records. If no execution ledger exists, display `No execution-level records produced` and explain the engine mode limitation.

5. **Event-driven short accounting is incorrect.**
   - `src/backtest/portfolio.py:179-184` adds the absolute market value of short positions to equity.
   - `src/backtest/portfolio.py:329-359` opens/adds shorts without consistent sale-proceeds and liability accounting.
   - Impact: detailed-mode equity and P&L can jump by notional and be wrong even when the UI says success.
   - Fix: represent signed position value or cash plus marked liability consistently; add long/short round-trip accounting tests.

### P1 — major functional or trust gaps

6. **Macro template labels are aliases, not implemented trade structures.**
   - `src/dash_app/tabs/backtest_tab.py:166-176` maps institutional names to `cross_fx_vecm`, `global_rates_pca`, `krw_flow`, `momentum`, `breakout`, `vol_risk`, `mean_reversion`, and `sma_crossover`.
   - The mappings do not implement the legs and constraints in `fin_workflow.md:725-905`.
   - Fix: either rename them honestly (`Cross-FX VECM`, `Single-Series Momentum`, etc.) or implement typed multi-leg templates with explicit construction, weights, hedges, rolls, and risk rules.

7. **The active Dash `/backtest` page does not implement the portfolio workflow in the guide.**
   - `fin_workflow.md:530-542` describes adding FX, swap, and option trades with a global window and portfolio metrics.
   - The active Dash layout at `src/dash_app/tabs/backtest_tab.py:204-275` provides only single-strategy/basket controls.
   - A portfolio builder exists in the inactive Streamlit implementation at `src/dashboard/backtest_tab.py:24-105`.
   - Fix: choose one supported UI architecture and move the portfolio builder into the active Dash page, or update the guide to match the delivered product.

8. **G10 template does not load its second leg.**
   - `src/dash_app/tabs/backtest_tab.py:725-729` loads only `[symbol]`.
   - `src/strategies/backtest_adapters.py:167-176` expects the hedge leg to already be present in `BacktestData`.
   - Impact: after the snapshot blocker is removed, the VECM template still fails for unavailable second-leg history.
   - Fix: resolve required symbols from the strategy contract before one governed multi-symbol request.

9. **Vectorized mode ignores slippage and misuses impulse signals as positions.**
   - `src/backtest/engine.py:441-457` has no slippage parameter.
   - `src/backtest/engine.py:497-506` multiplies returns by the shifted raw signal and deducts only commission.
   - Crossover/breakout strategies emit entry/exit impulses, not a persistent target-position series.
   - Impact: the default fast mode does not honor the stated execution assumptions and can be invested for only one day after a crossover.
   - Fix: require a `target_position` contract, forward-fill positions, and apply turnover-based commission and slippage consistently.

10. **Performance cards label daily return observations as trades.**
    - `src/backtest/metrics.py:144-174` counts every nonzero positive/negative daily return as a winning/losing trade.
    - Impact: Total Trades, Win Rate, Avg Trade Return, and Profit Factor are not trade-level metrics.
    - Fix: compute these from closed positions/round trips; label return-distribution statistics separately.

11. **Default windows and parameters are internally inconsistent.**
    - The Dash UI defaults to 90 days (`src/dash_app/tabs/backtest_tab.py:243-245`) while the rates PCA default rolling window is 120 observations and VECM is 90 plus normalization history.
    - G10 defaults to `USDTWD Curncy` despite the label naming USD/JPY (`src/dash_app/tabs/backtest_tab.py:442-449`).
    - Gold Momentum Threshold displays 20% because `param_value('threshold', 0.2, display_scale=100.0)` scales the default again (`src/dash_app/tabs/backtest_tab.py:398-404`), and callback collection does not convert percent back to decimal.
    - Fix: strategy-aware minimum windows, correct units, input validation, and sensible defaults.

12. **Ready/quality banners contradict execution reality.**
    - During all three failures the shell displayed `100% Canonical`, zero quality/missing issues, and `Strategy Backtester: READY`.
    - Impact: users cannot distinguish application availability from dataset/snapshot readiness.
    - Fix: separate shell health, provider health, selected-instrument coverage, and backtest-snapshot readiness.

### P2 — usability, diagnostics, and maintainability

13. **Errors discard actionable warning details.** `DataAccessError` carries structured warnings, but the UI renders only `Data access result is not usable`. Show code, message, affected dataset/symbol, requested window, snapshot state, and remediation.

14. **Results stay visible after configuration changes.** Inputs can describe Gold while the blotter still shows the prior rates or FX run. Add a dirty-state banner or clear results when material inputs change.

15. **The event-study page does not implement the guide's pre-event window or statistics.** `fin_workflow.md:124-147` specifies T-90 to T+90, median path, and IQR. `event_study_engine.py:133-137` queries only ten days before the earliest trigger and outputs a post-entry mean with one standard deviation (`event_study_engine.py:292-303`). Update the engine or the guide.

16. **Roll controls overpromise.** Non-FX assets expose a roll-pricing cut even though there is no carry series. Commodity and equity mappings return no forward symbol (`event_study_engine.py:89-114`), so roll is zero while the page promises Spot + Carry/Roll vectors.

17. **Comparison mode hides failures.** `src/dash_app/tabs/backtest_tab.py:593-615` silently continues on exceptions. A partial result does not list failed strategies or reasons.

18. **Engine exceptions can be swallowed.** `src/backtest/engine.py:233-278` catches all signal-generation exceptions in event-driven mode and returns no signal. This can turn a broken strategy into a flat, apparently successful backtest.

19. **Duplicate UI stacks have diverged.** Production starts the Dash stack (`run_app_prod.py:1-22`), while a separate Streamlit implementation remains under `src/dashboard/`. Controls, defaults, portfolio capabilities, and error handling differ. Consolidate or designate one as legacy and remove it from practitioner documentation.

20. **Custom-date validation and debug output need hardening.** The Dash event callback accepts arbitrary comma-separated strings and, on an exception, returns a full traceback to the UI (`src/dash_app/tabs/event_study_tab.py:205-209`). Validate dates inline and log correlation IDs server-side instead of exposing stack traces.

## Test coverage findings

Targeted command:

```text
.venv312\Scripts\python.exe -m pytest \
  tests\backtest\test_event_study.py \
  tests\backtest\test_event_study_engine_data_access.py \
  tests\backtest\test_backtest_data_dao.py \
  tests\strategies\test_backtest_adapters_dao.py \
  tests\dashboard\test_event_study_layout.py \
  tests\dashboard\test_backtest_dao_ui.py -q
```

Result: **14 passed, 2 failed** in 197.63 seconds.

- `test_event_study_engine_invalid_pair` failed because an invalid pair returned success rather than a blocked/unavailable result.
- `test_backtest_outage_message_names_unified_dao` failed because it references a removed `run_backtest_callback` function.
- The passing `BacktestData` DAO test uses a fake result whose `require_usable()` always returns data and therefore does not model the production snapshot requirement.
- There is no end-to-end test that selects each named macro template, resolves all required symbols, pins a snapshot, runs both modes, and verifies that displayed trade metrics come from real round trips.

An existing same-day DOM audit (`docs/backtest_issue_audit.md`) reported a 26.9% health score and independently observed failures across G10, Treasury, Real Assets, Commodity, Tail Risk, comparison, and event-driven journeys. The current UAT confirms that the main backtest journey remains unusable and now fails earlier at the governed-data boundary.

## Recommended repair sequence

1. Wire snapshot creation/selection and structured data diagnostics end to end.
2. Remove fabricated ledger fallbacks and fix short accounting before allowing Event-Driven mode.
3. Introduce typed strategy contracts listing required symbols, fields, minimum history, units, and execution assumptions; load all required data in one snapshot-consistent request.
4. Correct rates event-study math and event-date coverage rules.
5. Rename placeholder templates or implement their actual multi-leg constructions.
6. Make vectorized positions/costs correct and compute trade metrics from closed trades.
7. Align `fin_workflow.md` with the active Dash UI and retire the duplicate Streamlit path.
8. Add browser-level acceptance tests for the three workflows above, including failure-state assertions and lineage/snapshot display.


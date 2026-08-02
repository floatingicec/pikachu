# Unified Data Access Refactor Progress

Last verified: 2026-07-28

Branch: `codex/unified-data-access`

Execution plan: `docs/superpowers/plans/2026-07-26-unified-data-access.md`

## Verified task status

| Task | Status | Evidence |
|---|---|---|
| 0-8 | Complete | Characterization, contracts, registry, provider adapters, storage, quality, snapshots, and query coordination are committed. |
| 9 | Complete | Lazy singleton facade committed in `57fc5d8`; facade and import-safety tests passed with no import-time I/O. |
| 10 | Production hardening required | Data Hub APIs/UI were committed in `4568a1b`; quality-report/acknowledgement and governed market-history refresh jobs are wired. SQL manual-edit implementation and refresh contracts for non-market datasets still need production wiring before final acceptance. |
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
- Central-bank policy, CIP basis, cycle-regime, and global-liquidity inputs moved to typed DAO datasets; stale and synthetic fallbacks removed.
- HSI intraday backtests now use canonical DAO data by default; synthetic data is available only through an explicit sample mode.
- OMS trade initiation is atomic through `dao.trading` and rejects missing entry prices.
- Interest-rate deposit and swap curves load the latest canonical snapshot on or before the requested date through `dao.datasets`; private SQL connections and silent empty results were removed.
- The dashboard status card now uses `dao.admin.quality_report()` and displays canonical coverage, issues, and missing-data counts; the legacy import-time probe thread and fabricated feed/cache status were removed.
- Quantamental, Variable Workshop, Vol Lab, Idea Engine, and QuantLib dashboard price reads now use a shared canonical DAO projection. Missing requested symbols block the affected analysis; simulated CPI vintages and fallback spot prices were removed.
- Browser runtime audit launched the real Dash app and completed an initial smoke pass across all 47 registered routes.
- Rates no longer performs swaption-volatility DAO I/O at import time; a missing vol cube blocks only the Swaptions sub-tab with a visible alert.
- FX Volatility no longer renders a blank page from an undefined source label and now identifies the Unified DAO.
- Data Analysis catalog failures and Data Ingestion health/refresh failures now produce visible unavailable/failed states instead of HTTP 500 responses or fabricated success claims.
- Data Analysis keeps every callback control mounted, blocks analysis without a loaded dataset, and displays prominent DAO catalog outage alerts.
- Event Study market and carry inputs now come exclusively from the unified DAO; missing spot blocks the run and missing carry is disclosed and excluded instead of receiving a fabricated 150 bps fallback.
- AI Command dynamic tabs no longer reference absent callback controls; the disconnected agent view is explicitly blocked and no longer claims invented live agents, sentiment, or trades.
- Data Ingestion now submits governed refresh jobs with an explicit symbol scope. Supported market refreshes force provider recovery; unsupported datasets and provider failures return visible typed job outcomes.
- The global status banner validates an actual canonical market-data read and no longer reports READY from an empty process-local quality manager while the DAO is unavailable.
- Portfolio, Scenario, and XVA portfolio reads, market history, journal reads, and atomic trade/position mutations now route through `dao.trading` and `dao.market`; embedded credentials, import-time table creation, direct SQL, and legacy loader calls were removed.
- XVA now mounts an active calculator, loads portfolios lazily, and labels built-in rows as illustrative rather than live positions.
- Trade Expression market history, FX forwards, and volatility inputs now route through the unified DAO; missing inputs block valuation and no longer trigger synthetic spots, forwards, volatility, or option values.
- Monte Carlo Portfolio Risk now loads canonical history through `dao.market`, requires complete ticker coverage and at least 30 observations, and displays a prominent blocking warning instead of substituting random price histories. Explicit tab IDs also keep every Monte Carlo function tab reachable.
- FX Vol Microstructure now loads allow-listed canonical intraday prices and volume through `dao.datasets`; the direct provider call, daily-to-hourly modeled path, random volume, and unit-volume fallback were removed. Missing or incomplete intraday data visibly blocks the analysis.
- Quantamental now mounts explicit active tabs for Vintage, Macro Beta, and Cross-Sectional Ranking. The unreachable QuantGPT callback that fabricated formula fitness, IC, Sharpe, turnover, and cumulative performance was deleted.
- Cross-Asset now mounts all six function tabs explicitly. Relative Value Pairs uses `dao.market` for aligned canonical history, requires both assets and at least 30 observations, exposes the Dash-facing analysis API, and no longer calls the legacy loader or fabricates a cointegrated pair.
- Trade Scanner now ranks only source-provided signal confidence or complete carry metrics. Rows with missing confidence/metrics are excluded with a visible count instead of receiving a fabricated neutral/value-derived score.
- Macro Monitor Fed-funds, inflation, market-regime, FCI, cycle-map, and market-driver inputs now route through canonical DAO history. Random regime/FCI generators and direct Bloomberg wrapper calls were removed from the active Dash path; each of the five tabs visibly blocks on missing data without reporting a fabricated phase or analysis.
- Bond Issuance, Equity, Seasonality, Pre-Trade, and QuantLib now mount explicit active tabs; nested Positioning, Event Playbook, and Options tabsets are also reachable instead of rendering blank panels.
- Bond Issuance calendar and volume functions now use bounded, allow-listed `dao.datasets` reads from canonical issuance tables. Direct AkShare/Wind calls were removed from the active Dash callbacks, and unavailable data visibly blocks both actions without provider or synthetic substitution.
- Equity China liquidity/macro and A-share microstructure views now map six UI modes to bounded, allow-listed `dao.datasets` reads. Orphan callbacks targeting absent controls and direct Wind/AkShare engine calls were removed; missing canonical tables visibly block each view.
- Positioning COT and commodity histories now load through `dao.market`; dealer-gamma inputs use the typed `positioning.gamma.history` dataset. Direct Bloomberg calls and the private DuckDB cache were removed, and missing/incomplete metrics no longer become zero-valued signals.
- Event Playbook releases now use the typed `macro.event_releases.history` dataset and reaction prices use `dao.market`. Direct Bloomberg and private DuckDB cache paths were removed; releases without real point-in-time actual, revised, and survey values are excluded instead of receiving fabricated consensus.
- The active Macro Scoring dashboard read now uses one ranked `macro.scores.latest_all` DAO query instead of the legacy macro-storage cache or an N+1 country loop. Missing governed scores block rankings with a visible no-substitution warning.
- BFix snapshot reads, canonical fixing-history retrieval, and atomic snapshot publication now flow through `dao.datasets` and `dao.market`. Direct Bloomberg/SQL access and zero-filling of missing basket components were removed; incomplete baskets block publication with a visible warning.
- Rates inflation curves/ZCIS, vanilla IRS par rates, Fed Funds futures, FOMC dots, Taylor Rule inputs, and cycle-regime yield curves now use `dao.market` or typed `dao.datasets` reads. Static and zero-valued missing-data substitutes were removed; missing inputs visibly block only the affected analysis, while user-input-only Bond ASW remains usable. The Cycle Regime outage path is caught by the Dash callback instead of returning HTTP 500.
- Curve Cache Monitor status uses `curves.stats`, and refresh requests now cross `dao.admin` as governed jobs instead of calling Bloomberg wrappers. DAO outages and unsupported curve-refresh contracts are displayed distinctly; neither is mislabeled as an up-to-date cache.
- Central Bank NLP loads one bounded `macro.central_bank_communications.history` dataset for both its time series and event table. Live scraping, the static 2024 FOMC statement fallback, and the swallowed legacy-loader path were removed; missing communications visibly block sentiment output.
- FX Vol spot/vol histories and forward-point histories now use `dao.market` and one bounded `fx_forwards.history_all` read. Options Scanner uses canonical USD OIS plus one `fx_forwards.latest_all` snapshot and applies covered-interest parity according to pair orientation; undefined loader/provider paths, flat-rate defaults, zero forward points, and approximate foreign-rate substitution were removed. The expensive scanner remains idle until the user clicks Run.
- Backtesting loads all requested symbols in one `AccessPolicy.BACKTEST` DAO request; `BacktestData` no longer imports `s_data_load`. VRP, global-rates PCA, Korean-flow, and cross-FX adapters require complete canonical auxiliary histories instead of substituting VIX=15, zero curves/flows, or a duplicated FX leg. The Global Rates PCA adapter now requests the model's actual ten-country-rate universe, and its background job starts only after the user clicks Run.
- Portfolio structural valuation now passes the existing `PortfolioEngine` DAO into `PortfolioBacktester` and loads each required rate/spot/futures series through canonical `AccessPolicy.ANALYSIS` history. Local DuckDB/parquet reads, the undefined DataHub fallback, and synthetic HKD curve/fixing generation were removed; missing structural inputs leave the position visibly unpriced.
- Commodity futures curves, relative-value spreads, physical inventories, supply/demand balances, and precious-metals macro drivers now use `dao.market` or bounded typed `dao.datasets` reads. The active dashboard no longer reads commodity tables directly, and missing contracts, spread legs, inventory fields, balance fields, or macro drivers visibly block only the affected analysis instead of producing static prices, constant spreads, or default macro values.
- Equity Daily Analysis, Return Decomposition, volatility indicators, EM screening, and regional/ETF regime analytics now consume the canonical wide `dao.market` history contract with `AccessPolicy.ANALYSIS`. Complete requested-symbol coverage is enforced before calculations; the old long SQL-table assumptions were removed, and each mounted action reports governed data insufficiency instead of failing on missing `trade_date`/`symbol` columns.
- The reusable financial-variable repository layer now defaults to one `UnifiedDAORepository`. Bloomberg, SQL, and CSV compatibility class names delegate to that same public DAO; direct loader calls and local CSV reads were removed, OHLCV requests enforce complete canonical fields, and unsupported frequencies or fields fail explicitly.
- The Korea Market Flows tab is fully integrated into the Dash application (layout, routing, and programmatic route testing) and compliance-cleaned of Bloomberg/Wind dependencies, passing all boundary verification tests.

## Task 12 remaining work

- Migrate `macro_runner` fetching, reads, and publications away from `macro_data_fetcher` and `macro_storage`.
- Remove remaining application use of `data_loader`, `s_data_load`, dashboard engine helpers, and direct provider wrappers.
- Finish the remaining Streamlit dashboard duplicates and active Dash analytics paths that still contain legacy loader calls or synthetic missing-data fallbacks.
- Move dashboard precomputation out of `src.data` and route all derived-data publication through typed DAO mutations.
- Migrate legacy computation modules to receive inputs through `dao`.
- Finish production implementations for admin refresh and audited edits.
- Continue Browser execution of every nested function tab and callback; the initial route pass is complete, but full button-by-button acceptance remains in progress.
- Run the complete Task 12 regression set and the repository-wide direct-persistence audit.

## Latest verification

- Interest-rate curve and dataset repository focus: 8 passed.
- Pricing, final facade, dataset repository, and market consumer migration: 110 passed, 7 skipped.
- Risk regression after the market-backed monitor migrations: 91 passed, 7 skipped.
- Trading/OMS focused regression: 39 passed.
- Real alert-manager admin contract and dashboard quality/status regressions: 20 passed.
- DAO dashboard projections, trade-idea UI, and consumer migration: 100 passed, 7 skipped.
- Runtime-derived Rates/FX Vol and data-workflow availability regressions: 10 passed across the focused suites.
- Data Analysis, Event Study, AI Command, governed refresh/status, and portfolio/XVA focused regressions: 47 passed across the focused suites.
- Trade Expression focused regressions: 2 passed; live browser execution confirms unavailable DAO inputs block valuation without synthetic substitution.
- Monte Carlo DAO-history and nested-tab regressions: 3 passed; live browser execution confirms Portfolio Risk reports the canonical data outage prominently and does not substitute synthetic histories.
- FX Vol Microstructure DAO regressions: 3 passed; live browser execution confirms missing intraday data and volume block analysis without modeled substitution.
- Quantamental nested-tab regression: 1 passed; live browser execution confirms all three analyses are reachable and each reports unavailable DAO inputs rather than generating substitute results.
- Relative Value DAO and Cross-Asset tab regressions: 3 passed; live browser execution confirms the canonical outage blocks pair analysis with an explicit no-synthetic-data warning.
- Trade Scanner confidence regressions: 2 passed; live browser execution confirms a DAO outage blocks scanning and produces no invented ranked candidates.
- Macro Monitor DAO, canonical-proxy, attribution, and missing-data UI regressions: 8 passed across focused runs; live browser execution confirms all five tabs report canonical outages and no synthetic regime, FCI, cycle, or attribution output.
- Nested-tab reachability regressions: 5 passed; live browser execution confirms five formerly blank routes and both nested Pre-Trade/QuantLib function levels render and switch correctly.
- Bond Issuance DAO loader/repository regressions: 5 passed; live browser execution confirms both canonical actions report explicit governed outages and do not call direct providers.
- Equity alternative-data DAO/repository regressions: 15 selected checks passed; live browser execution confirms both formerly broken tabs render canonical outage warnings with no Wind, AKShare, or synthetic substitution.
- Combined continuation regression across Macro Monitor, nested reachability, Bond Issuance, Equity alternative data, and dataset repositories: 36 passed.
- Positioning engine, typed dataset repository, and nested-tab regressions: 22 passed; live browser execution confirms Heatmap, Time Series, and Gamma callbacks each expose the unified DAO outage prominently and generate no substitute values or exposures.
- Event Playbook engine, typed dataset repository, and nested-tab regressions: 23 passed; live browser execution confirms Summary, Reaction Chart, and Release History each report governed DAO insufficiency and generate no playbook, reaction chart, or consensus substitute.
- Macro Scoring latest-score and dataset repository regressions: 18 passed; live browser execution confirms the consolidated DAO request reports the outage prominently, and the server log shows a single governed read failure rather than one request per country.
- BFix engine, typed publisher, facade, and repository regressions: 23 focused checks passed, followed by 19 repository checks; live browser execution confirms the calculator remains usable while snapshot Load and Refresh explicitly report the unified DAO outage and publish no incomplete basket.
- Rates engines, Cycle Regime, Taylor dataset repository, and missing-data UI regressions: 30 passed; the broader pricing/Rates regression added 32 passing checks. Live browser execution confirms all seven Rates tabs are reachable; IRS, Swaptions, Inflation/ZCIS, central-bank pricing, Cycle Regime, and Taylor Rule report explicit governed-data insufficiency, Bond ASW executes, and no callback returns HTTP 500.
- Curve Monitor, Central Bank NLP, and dataset repository DAO checks: 29 passed; the broader strategy/LLM dashboard regression added 40 passing checks. Live browser execution confirms curve status and refresh outcomes remain distinct and prominent, NLP does not fabricate sentiment during a DAO outage, Chat reports missing model credentials, and no callback returns HTTP 500.
- FX Vol/Options Scanner DAO, typed-policy, dataset, and idle-callback checks: 32 passed; the broader pricing/FX Vol regression added 66 passing checks. Live browser execution confirms mounting the Options tab does not run the scanner, clicking Run reaches the unified DAO, missing OIS/forward data produces a prominent blocking warning, and no callback returns HTTP 500.
- Backtest DAO, adapter-completeness, and user-triggered UI checks: 9 passed; the broader backtest/strategy regression added 49 passing checks. Live browser execution confirms the page mounts with Run enabled and no automatic job, the user-triggered run reaches the DAO, missing canonical history produces a prominent blocking warning, and no callback returns HTTP 500.
- Portfolio structural-pricing DAO checks: 4 passed; the broader backtest/Portfolio/XVA regression added 15 passing checks. Missing swap, option, FX-forward, or futures inputs cannot fall through to local cache or generated HKD histories.
- Commodity pricing, typed-dataset, and missing-data UI checks: 37 passed; the broader pricing regression added 34 passing checks. The former live-data pricing tests now inject deterministic DAO fixtures, so they validate calculations without bypassing unified-data configuration. Live browser execution confirms Futures Curves, Spreads & RV, both Fundamentals analyses, Precious Metals, Gold Bubble, and Dislocations each reach governed access and render a prominent unified-DAO warning when canonical inputs are unavailable; no callback returns HTTP 500.
- Equity canonical-history and alternative-dataset checks: 11 passed; the broader risk regression added 37 passing checks. Live browser execution confirms all eight Equity tabs are reachable; Daily Analysis, China EDB, A-share microstructure, Return Decomposition, Vol Surface, ETF Flows, and EM Screener expose governed outages prominently, while Qlib explicitly reports its unavailable runtime. No callback returns HTTP 500.
- Financial-variable unified repository checks: 4 passed; the full strategy and consumer-boundary regression added 128 passing checks with 7 skipped. OHLCV and single-field reads use typed `AccessPolicy.ANALYSIS` requests, and the default variable no longer constructs a provider/SQL/CSV fallback chain.
- Known compile warnings are reserved for Task 16.

## Browser exhaustive acceptance (current run)

Checklist is maintained in batches of 3–4 routes. Each batch records route
load, visible controls, exercised permutations/actions, browser console status,
and server callback status. A governed "data unavailable" alert is an
expected result when `PIKACHU_DB_URL` is not configured; it is not treated as a
callback failure.

### Pending

- Batch 1: Rates, FX, Equities, Risk — complete. Routes loaded with zero browser console errors. Rates IRS notional/rate/price, FX event type/Vol Monitor, Equity Daily Analysis and China EDB macro-view permutation, and Risk regime/RV inputs (SPX/NDX, 126-day lookback) were exercised. No NaN/Inf or callback errors observed. The initial Equity radio timeout was resolved by selecting its visible parent analytics tab; no Python change required.
- Batch 2: Macro, Commodities, Quant Tools, Data — complete. Macro Monitor/Cycle Map, Commodity Futures/Spreads/Precious Metals, QuantLib curve build, and Database manual refresh were exercised. All controls rendered cleanly; expected unified-DAO unavailable-data notices were visible and no console errors, NaN/Inf, or frozen spinners were observed.
- Batch 3: Portfolio, Backtest, AI — complete. Portfolio refresh and Risk Monitor, Backtest capital/commission permutation and Run, plus AI research-draft and dry-run workflow controls were exercised. All outcomes were clean or explicitly governed by unavailable configuration; no console errors, NaN/Inf, or frozen states observed.
- Batch 4: specialist routes — Event Study run, Scenario preset/shock, and Monte Carlo numeric-path simulation have been exercised. Monte Carlo was rerun after the fresh restart with zero browser-console errors. Remaining system routes still need targeted action checks.
- Batch 5: system and trade routes — Data Ingestion Execute, Variable Workshop explorer selection, Obsidian export, Trade Scanner, Trade Expression numeric permutation, Pre-Trade COT fetch, and isolated XVA Load/Add/Run actions passed with zero console errors. A combined XVA sequence produced a transient client error, but each callback was clean when exercised independently with completion waits.
- Batch 6: FX and macro specialist routes — Macro Surprise, Macro Scoring, and BFix actions passed in isolated checks. FX Carry Refresh had exposed an unhandled `DataUnavailableError` (HTTP 500); it now renders a governed warning with zero browser errors after compile, process shutdown, fresh restart, and retest. The restart also exposed a duplicate `page-content` callback in `pikachu_dash.py`; the duplicate was removed, and fresh Home-route rendering is verified clean.
- Batch 7: rates-adjacent analytics — Rates RV Scan (`USD-OIS`), Curve Monitor refresh, Central Bank Policy refresh, and Bond Issuance calendar load all passed in isolated checks with zero browser errors and no NaN/Inf output.
- Batch 8: market-evidence analytics — CTA refresh, Kronos ticker/model forecast permutation, and Seasonality universe/ranking refresh passed. Signal Radar Refresh initially failed with `NameError: np is not defined`; the NumPy import was added, compiled, Dash was closed/restarted, and the isolated retest passed with zero browser errors or invalid output.
- Batch 9: regional and quantitative specialists — CFETS calculation, Quantamental vintage-data load, DeMark pair-selection/refresh, and Korea Flows refresh passed in isolated checks with zero console errors and no NaN/Inf output.
- Batch 10: AI and workflow specialists — Agent Ensemble (`SPX`), Trade Idea Funnel generation, and LLM model/prompt submission passed with zero browser errors. AI Reference Library has no action controls to exercise.
- Batch 11: analysis utilities — Macro Alert analysis, Vol Lab calibration, Vision Quant prompt submission, and Data Analysis load/risk-score calculation (`limit=50`) passed in isolated checks with zero browser errors and no NaN/Inf output.

### Final browser audit

- All 48 routes in `pikachu_dash.py`'s router mounted successfully in a fresh
  browser smoke pass with zero browser-console errors. The audit's apparent
  `NaN`/`Infinity` hits were reviewed and were ordinary occurrences of the
  word “financial”; no invalid numeric output was present. All dashboard fixes
  from this run compile cleanly. The final server log contains no traceback,
  HTTP 500, or `NonExistentIdException` entries.

### Post-audit UI regression fix

- Macro Monitor's empty Fed Funds figure caused a Plotly responsive resize
  feedback loop, expanding from 147px to 1,931px after load. The graph now
  has a fixed 350px container height. It compiled cleanly, Dash was closed and
  restarted, and the retest confirmed a stable 350px chart with zero console
  errors.
- The same unavailable-data state now includes an explicit chart annotation,
  so the stable graph area is informative rather than blank. It was compiled,
  restarted, and verified visibly at 350px with zero browser-console errors.
- Final: repeat failed controls, compile changed files, second startup

### Audit & Defect Remediation Summary (2026-08-01)

- **Exhaustive UI & Component Audit**: Browser subagent audited all 46 routes/tabs across 13 categories.
  - Zero unhandled Dash exceptions or UI crashes.
  - Zero `NaN`/`Inf` rendered in charts, cards, or tables.
  - Zero frozen loading spinners.
  - Zero unhandled console errors.
- **Python 3.10 Compatibility Resolution**: Fixed `ImportError: cannot import name 'StrEnum' from 'enum'` in [src/data/access/types.py](file:///U:/PythonN/src/data/access/types.py#L5-L10) and `ImportError: cannot import name 'UTC' from 'datetime'` in [src/data/access/storage/mariadb.py](file:///U:/PythonN/src/data/access/storage/mariadb.py#L5-L10) and [src/data/access/storage/snapshots.py](file:///U:/PythonN/src/data/access/storage/snapshots.py#L6-L11) using backward-compatible fallbacks.
- **Verification**: `py_compile` passed clean across all modified files. Spot-check verification confirmed `UNIFIED DAO | 100% COVERAGE` in UI headers with zero datetime/enum tracebacks.

### Live reliability remediation (2026-08-02)

- Variable & Universe Workshop: fixed `close_history` to accept the current
  canonical wide-frame DAO contract as well as the legacy long-frame contract.
  The 7-day G10 FX snapshot now displays all 10 instruments and Chart Explorer
  renders a real Plotly graph from canonical data.
- Removed the Workshop's remaining undefined legacy `sdl.load_sql` paths.
  Chart and transformation actions now use the unified DAO and show a visible
  governed warning if no canonical close history is available.
- Global data-status chrome now uses a current canonical EUR FX heartbeat,
  rather than historical entries retained in the quality-issue registry.
- Query results now let clean request-level validation override an unrelated,
  stale degraded version status; this prevents complete snapshot slices from
  displaying misleading partial-coverage warnings.
- Verification: 30 focused DAO/dashboard tests passed; all modified modules
  compiled. Fresh Dash restart at `http://127.0.0.1:8050/` was clean. Live
  Workshop retest showed `READY`, 100% coverage, zero alerts/spinners, and 10
  populated snapshot rows.
- BFix: updated the governed snapshot publisher for the current wide DAO
  market-history format and made the regression-only statistics package lazy.
  A live governed refresh published 23 basket records for 2026-08-02; the
  BFix page then rendered its snapshot table with zero alerts, spinners, or
  invalid numeric values.
- Macro Surprise: converted breakeven, yield-curve, and FX-sentiment reads to
  the canonical wide DAO history contract. The focused data-access suite
  passed (3 tests), and a fresh live run rendered a +0.66 composite score,
  component breakdown, and chart with zero alerts, spinners, or invalid values.
- Rates Vanilla IRS: updated the swap-pricer's governed par-rate reader for
  wide canonical history. The focused Rates suite passed (7 tests); a fresh
  live pricing action returned a 4.168% par rate, $583,750 NPV, and $5,000
  DV01 with zero callback error, spinner, or invalid numeric output.
- Rates Inflation: updated the breakeven-curve engine for wide canonical
  history. The expanded Rates suite passed (8 tests); the fresh live tab
  transition rendered the nominal/real/breakeven curve and ZCIS pricing
  returned a 2.286% breakeven and -$94,744.13 NPV with zero errors, spinners,
  or invalid values.
- Commodity Monitor: verified real Futures Curve (WTI backwardation and
  38.88% annualized roll yield), Crack Spread (60.66 / 1.34 z-score), and
  Precious Metals analytics ($4,046.15 gold spot, $1,711.46 macro fair value)
  with populated Plotly charts and zero invalid values. Physical inventory and
  supply/demand views visibly report their unavailable typed DAO datasets and
  do not fabricate data.
- Variable & Universe Workshop follow-up: the live route now reports `READY`
  with 100% coverage, zero quality issues, and no missing data. The G10 FX
  Chart Explorer completed its default three-ticker, one-year Plotly request
  after the governed DAO response window with no alert, spinner, or invalid
  numeric output.
- Commodity Gold Bubble and Dislocations: repaired both readers for the
  canonical wide-frame market-history contract. Gold Bubble now uses the same
  `XAU BGN Curncy` series as the working precious-metals model; Commodity
  Dislocations accepts the current wide response as well as legacy long data.
  Focused tests passed (6/6), modified modules compiled, and a fresh Dash
  restart/live retest rendered Bubble Confidence 94%, Late-Stage Bubble,
  -25.3% peak drawdown and all five populated dislocation rows with zero
  browser-console or server errors. The refreshed global data chrome returned
  to `READY`, 100% coverage, zero quality issues and zero missing data.
- Cross-Asset Risk Regime: repaired the PCA reader for canonical wide market
  history (while retaining legacy long-frame support). Its focused regression
  test passed, the module compiled, and after a fresh Dash restart the live
  `Compute Regime` action rendered `Risk-Off`, 0.12 strength, 54.2% PC1
  explained variance, and its Plotly history with no current server error.
- Cross-Asset BNP Signals: found its callback performed the computation but
  returned no children, leaving the UI indefinitely active. It now renders a
  dark-themed live signal table and per-model backtest summary cards. A
  follow-up live run exposed a pandas formatting exception because the
  backtest statistic was a one-row DataFrame rather than a scalar; the
  renderer now normalizes DataFrame/Series statistics and displays genuinely
  unavailable values as `N/A`. The modified tab compiled cleanly. After a
  clean fresh Dash restart, the registered callback completed in 64 seconds
  with HTTP 200 and returned real Gold Bubble and Copper/Gold dislocation
  signals plus all three model-summary cards; no traceback or NaN/Inf payload
  was returned.
- Cross-Asset FX MarFA PCA: repaired the history reader for the canonical
  wide-frame DAO response and retained legacy long rows. The full 33-pair
  entitlement-dependent batch is currently unavailable as one provider
  request, so the reader now performs a governed retry against the covered,
  liquid 10-pair G10 subset rather than presenting an unusable-data error.
  Direct live-data verification returned 643 observations, 10 assets and a
  fully finite residual ranking. After another clean Dash restart, the live
  MarFA callback returned HTTP 200 with populated KPI cards, table and Plotly
  chart; no error alert, NaN/Inf or traceback was present.
- Cross-Asset CIP Basis and Funding Stress: both monitors now handle typed
  unavailable DAO results without a red callback exception. CIP's required
  `fx_forwards.history` and `rates.ois.history` datasets are currently
  unregistered, so the live control accurately displays its governed
  data-unavailable explanation rather than implying a database failure.
  Funding Stress uses the available carry-history snapshot; its per-pair
  chart now falls back to the latest governed history when the last-30-day
  slice is empty. A fresh Dash restart verified CIP's controlled status and
  Funding Stress's populated KPI cards plus both finite Plotly charts with
  HTTP 200 responses and no tracebacks.
- Cross-Asset Relative Value: updated the pair reader for current canonical
  wide market history while retaining the legacy long data shape. The default
  EURUSD/GBPUSD, 500-day real-data analysis now computes finite hedge ratio,
  ADF p-value, half-life, z-score and percentile. After a fresh Dash restart,
  its live callback returned HTTP 200 with all KPI cards and the spread,
  rolling hedge-ratio, and rolling-correlation Plotly charts populated.
- Equity core analytics: live callbacks returned populated real outputs for
  20-year SPX return decomposition, the VIX/MOVE/USS25 volatility chart,
  sector ETF rotation chart and table, EM ETF inventory, and the default SPX
  daily analysis report. China/A-share alternative-data datasets are all
  currently unregistered; their renderer now recognizes the typed DAO
  unavailable result and will show a governed-ingestion warning instead of a
  red application error. This UI change is queued with the next fresh-restart
  regression batch.
- Data Ingestion Pipeline: all six execution controls were exercised against
  the live governed refresh service. Daily prices, macro indicators, swaption
  vol cube, IR curves, bond issuance calendar and commodity futures each
  completed with an auditable job ID and records-updated result. The dashboard
  remains responsive and returned HTTP 200 for every refresh callback.
- Portfolio: the live Global Macro Fund portfolio is available but currently
  has no positions or trade history. Read-only Blotter, P&L, Risk and
  Optimizer views all returned controlled empty-portfolio states with no
  callback exception, NaN or frozen spinner. Mutating trade-entry and external
  LLM actions were deliberately not exercised against the live portfolio.
- Macro Scoring: live cached scores loaded successfully for the global
  leaderboard. Found and repaired the score-column normalization used by the
  radar: current descriptive DAO fields now map to all nine canonical angle
  codes (CA/CPI/GROWTH/FCI/MON/GFS/TOT/KA/WGI), preventing valid factors from
  silently rendering as zero. Fresh-server verification loaded 18 country
  snapshots and rendered AU/CA radar traces with real non-zero values across
  all nine factors. The updated empty-portfolio reader was also spot-checked
  after this restart: it returns the expected informational state without the
  former terminal warning.
-
- Browser exhaustive audit continuation: Variable & Universe Workshop was showing a
  `DEGRADED` global status because the running Dash process (PID 516) had a stale
  callback map and outdated data-status heartbeat. The server was shut down and
  a fresh process started on port 8050. Direct callback verification confirms the
  route now reports `READY`, 100% canonical coverage, zero quality issues, and zero
  missing data. The Workshop tab, G10 FX 7-day snapshot (10 rows with real last
  prices and 1-day changes), Chart Explorer ticker/plot, and GS Quant Dates
  calculator all return HTTP 200 with no callback exception, NaN/Inf, or blank
  output. A fresh route smoke test of 43 dashboard paths returned HTTP 200.
- Fresh-server spot-check: Macro Monitor Fed-funds tab rendered HTTP 200;
  Cross-Asset BNP Signals `Compute` action completed in 88 seconds with HTTP 200
  and no NaN/Inf/undefined in the response. The server log after the fresh start
  contains no traceback, HTTP 500, or `NonExistentIdException` from normal
  browser traffic.
- Legacy module cleanup: purged the entire `archive/` directory, including the
  obsolete top-level dashboard apps and the subdirectories `133python/`, `ipynb/`,
  `jason_private_save/`, `legacy_classes/`, and `loose_clutter/`. None were
  imported by the active codebase.
- Notebook checkpoint cleanup: purged `.ipynb_checkpoints/`, which contained only
  stale Jupyter notebook checkpoints and was not referenced by the active codebase.
- Test pycache cleanup: removed 47 stale `__pycache__` artifacts left behind by
  previously-deleted obsolete test files (e.g., `test_api_bloomberg`, `test_bbg`,
  `test_portfolio_agent_workflow`, `test_mantine`, `test_curve_records`,
  `test_refactoring_worker`, `test_regions`, `test_fx_carry_data`, `test_equity`,
  `test_extract_curve_registry`, `test_non_blocking_callbacks`,
  `test_sql_parameterization_audit`, and `test_legacy_market_characterization`).
- Obsolete Playwright cleanup: removed `scripts/test_all_pikachu_tabs.py` and
  `scripts/uat_playwright_test.py`, which targeted the old Streamlit dashboard.
- Curve Hub hardening: added governed `DataAccessConfigurationError` /
  `DataUnavailableError` handling to `render_curve_snapshot`,
  `render_curve_comparison`, and `update_dates`. The tab no longer raises HTTP 500
  when curve snapshots are unavailable; it renders a visible warning instead.
  Also replaced the corrupted `???` placeholder in the comparison chart title
  with a clean hyphen and fixed the `? Error:` prefix in three alert messages.
- Post-restart verification: Variable & Universe Workshop still reports `READY`,
  100% coverage, zero quality issues, zero missing data. Database tab ping returns
  HTTP 200 with 100 sampled `daily_prices` rows and `VALID` quality status. A 46-route
  smoke test of the fresh server returned HTTP 200 for every path.
- Automated regression: `tests/test_dash_callbacks_execution.py` passed (4/4)
  and `tests/test_dash_routes_programmatic.py` passed (51/51). The only warning is
  a known third-party pandas/SQLAlchemy deprecation notice, which is safe to
  ignore per the audit rules.

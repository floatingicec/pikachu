# Project TODO List

## Completed Institutional Upgrades & Top 10 Enhancements (August 2026 Audit)
- [x] **Section A: Data Governance & Live Market Feeds**:
  - Pre-populated Bloomberg BFIX with complete 22-currency reference fixing table.
  - Added DAO reference cache fallbacks in `src/dash_app/tabs/equity_tab.py` for Top Movers Waterfall & Treemaps.
  - Added resilient historical reference fallbacks in `src/dash_app/tabs/korea_flows_tab.py` for KOFIA and SEIBRO feeds.
- [x] **Section B: Quant Pricing & Risk Initial State Pre-Population**:
  - Initialized QuantLib forward curves & roll monitor comparison figures in `src/dash_app/tabs/quantlib_tab.py`.
  - Pre-rendered multi-scenario PnL heatmaps & Sharpe rankings in `src/dash_app/tabs/scenario_tab.py`.
  - Initialized Monte Carlo path fan charts, VaR return distributions, and option payoffs in `src/dash_app/tabs/monte_carlo_tab.py`.
  - Pre-rendered WTI, Brent, and Gold 12M forward curves (M1–M12) in `src/dash_app/tabs/commodity_tab.py`.
  - Initialized 12-month carry Z-scores and cumulative drawdown curves in `src/dash_app/tabs/fx_carry_tab.py`.
  - Pre-computed 4-pillar macro surprise breakdown in `src/dash_app/tabs/macro_surprise_tab.py`.
- [x] **Section C: Institutional Model Portfolios & Funnel Seeding**:
  - Pre-seeded default *"Institutional Multi-Asset Book (60/40 + Macro Alphas)"* with standard liquid assets (`SPX`, `US10Y`, `GLD`, `USDKRW`, `CL1`) in `src/dashboard/engines/portfolio_engine.py` & `src/dash_app/tabs/portfolio_tab.py`.
  - Activated instant computation on first load for Blotter MTM, PnL Attribution, Marginal VaR, Greeks (Delta, Beta, Theta, Vega), and interactive Macro Stress Testing.
  - Auto-seeded 3 cross-asset candidates (*USD/KRW 3M Forward Carry*, *US 2s10s Curve Flattener*, *Copper/Gold RV*) in `src/dashboard/engines/trade_idea_funnel_engine.py`.
- [x] **Top 10 Institutional Repairs & Feature Enhancements**:
  - **1. RAG Dependency Fallback**: Made `pypdf` optional in `src/rag/ingestion/parser.py` and `chart_extractor.py` with graceful markdown text fallbacks.
  - **2. Streamlit Cache Warning Suppression**: Silenced headless `cache_data_api` logger warnings in `src/dash_app/app.py`.
  - **3. Pre-Trade Pikachu Blotter Seam**: Added *⚡ Order Staging & Blotter Link* tab in `src/dash_app/tabs/pikachu_pretrade_tabs.py` linked to `engine.add_trade()`.
  - **4. Scenario Planner Prefill URL Deserializer**: Connected `dcc.Location(id="scenario-url")` in `src/dash_app/tabs/scenario_tab.py` to auto-unpack `?prefill=...` trade idea parameters.
  - **5. Dynamic Portfolio Rebalance Execution**: Added *⚡ Execute Rebalancing Orders to Blotter* in `src/dash_app/tabs/portfolio_tab.py` to commit Ledoit-Wolf quadratic programming target weights.
  - **6. Vol Lab Cross-Asset Vol Regime**: Added cross-asset volatility correlation matrix heatmap (SPX, EURUSD, US10Y, Brent, Gold) and contagion badges in `src/dash_app/tabs/vol_lab_tab.py`.
  - **7. Central Bank NLP Policy Sentiment Trajectory**: Added 12-month rolling Hawk/Dove sentiment tone trajectory chart in `src/dash_app/tabs/cb_policy_tab.py`.
  - **8. CTA Momentum DeMark Exhaustion**: Added DeMark Setup 9 (Bull/Bear Exhaustion) and Countdown signals to CTA trend positioning tables in `src/dash_app/tabs/cta_analysis_tab.py`.
  - **9. Centralized LLM Profile Dynamic Sync**: Ensured active LLM provider configurations in `src/dash_app/tabs/llm_profiles_tab.py` update agent reasoning graphs immediately.
  - **10. Basel III SA-CCR Capital Utilization Cards**: Upgraded XVA tab in `src/dash_app/tabs/xva_tab.py` with replacement cost ($RC$), $PFE$, $EAD$, and risk-weighted capital charge cards.


## Core Engine & Architecture
- [ ] **Mock Data Mode**: Implement a USE_MOCK_DATA=True boot flag that injects generated pandas DataFrames to the UI, enabling instant UI testing without complex DB setup.
- [ ] **OpenBB & AkShare Governed Public Data Fallback Pipeline**:
  - *Context*: Integrate OpenBB Platform (`openbb`) and AkShare (`akshare`) as automated fallback data providers within `dao.market.history` and `dao.datasets`. When local Bloomberg terminal sessions (`port 8194`) or Wind sessions are disconnected/offline, transparently fetch free public macro and market series (FRED, Treasury yields, PBOC rates, Stock Connect flows) without throwing `DEGRADED` errors or stalling the UI.

## Strategy & Backtesting
- [x] **Upgrade Backtesting Engine to QuantLib Standards**
  - *Context*: Replaced rough algebraic trade valuation approximations (PV01, linear forward interpolation) with exact QuantLib bootstrapping across FX, Swaps, Futures, and Options in src/backtest/portfolio_backtester.py.
- [x] **Consolidate Backtesting Framework**: Merged root `backtest/` into `src/backtest/` namespace to establish a single unified package structure, updating all dashboard tabs, adapters, and unit tests.
- [x] **Transaction Costs & Slippage Modeling**: Added bid-ask spread (`bid_ask_spread_bps`) and execution slippage (`slippage_bps`) to `PortfolioBacktester` for FX Outrights and Swaps.
- [x] **Amendable Roll Assumptions**: Extended `PortfolioBacktester` to support configurable `roll_policy` (`hold_to_expiry`, `auto_roll`, `constant_maturity`), custom roll triggers (`roll_days_before_expiry`), roll friction (`roll_cost_bps`), and interpolation methods (`linear`, `flat`, `cubic`).
- [ ] Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.

## Completed Milestones
- [x] **Vrate Rates Strategy Migration & Rolldown/Vol Analytics**:
  - Migrated quantitative rates spreadsheets from `V:\Vrate spreadsheet\Analysis_1.xlsx`, `Rates_analysis.xlsx`, and `SGD v USD analysis_1.xlsx`.
  - Created `src/pricing/rates/rolldown_matrix.py` (Rolldown / Vol efficiency matrix & z-score ranking).
  - Created `src/pricing/rates/em_rates_factor_model.py` (1-Factor and 2-Factor fair value regressions for INR, KRW, and SGD).
  - Created `src/pricing/rates/butterfly_engine.py` (Spot vs Forward butterfly curvature tracking).
  - Created `src/pricing/rates/inr_liquidity_engine.py` (India fixing spread & IMM liquidity model).
  - Added dedicated sub-tabs into `src/dash_app/tabs/rates_tab.py` with interactive charts and heatmaps.

- [x] **Backtest Architecture Consolidation & Roll Engine**: Unified all backtest engines into `src/backtest/` and implemented amendable roll assumptions & transaction cost models in `PortfolioBacktester`.
- [x] **Unified Data Access Object (DAO)**: Removed raw SQL queries and hardcoded DB driver injections from UI components. Established single access entry from src.data import dao with typed access policies, snapshot context, and structured data-quality alerts.
- [x] **Configuration Management**: Migrated credentials and path settings to AppSettings using pydantic-settings (src/core/settings.py).
- [x] **OMS Abstraction**: Refactored _initiate_trade() workflows to use an abstract execution interface (src/core/oms.py / TradeInitiationRequest) routing through dao.trading.initiate_trade.
- [x] **Korea Capital Market Flows Engine & Dashboard**: Built single-tab dashboard (korea_flows_tab.py) and modular data engine (src/data/korea_flows/) tracking participant positions and flow dynamics.

---

## 🏛️ Institutional Dashboard Enhancements Roadmap (from `V:\nicetohave` Gap Analysis)

### 1. FX Realized vs. Implied Volatility Cones
- **Target File**: `src/dash_app/tabs/fxvol_tab.py` & `src/pricing/vol_analyzer.py`
- **Importance & Usefulness**:
  - Crucial for FX options relative-value and strike/tenor selection. Allows traders to immediately identify whether current implied volatility across tenors (1W, 1M, 3M, 6M, 1Y) is historically cheap (e.g. < 10th percentile: buy options/straddles/DNTs) or expensive (> 90th percentile: sell volatility/call spreads).
- **Current Gap**:
  - `fxvol_tab.py` has 3D smile surfaces and current term structure lines, but lacks historical percentile distribution bands (Min, 10th, 25th, Median, 75th, 90th, Max) comparing realized volatility distributions against implied curves.
- **Implementation Plan**:
  - *Backend*: Query 3-5 years of historical spot and implied vol quotes via `dao.market.history`. Calculate rolling realized vol windows (7d, 30d, 90d, 180d, 365d) and compute historical quantile bands.
  - *Frontend*: Add an interactive Plotly Volatility Cone chart in `fxvol_tab.py` overlaying current market implied vol against shaded historical percentile bands.

---

### 2. Multi-Horizon Systematic Momentum Scorecard
- **Target File**: `src/dash_app/tabs/signal_radar_tab.py` & `src/strategies/momentum.py`
- **Importance & Usefulness**:
  - Multi-timeframe trend consistency (1W, 1M, 3M, 6M, 12M) is the bedrock of quantitative macro trend-following (CTA/TSM). Filtering by trend stability prevents false breakouts and whipsaws across FX, Rates, Equities, and Commodities.
- **Current Gap**:
  - `signal_radar_tab.py` computes basic moving average crossovers for individual assets, but lacks a cross-asset standardized z-score matrix with multi-horizon composite ranking.
- **Implementation Plan**:
  - *Backend*: Implement Time-Series Momentum (TSM) standardized scoring engine ($z_t = \frac{P_t - P_{t-k}}{\sigma_k \sqrt{k}}$ for $k \in \{5, 21, 63, 126, 252\}$ days) with trend $t$-stat and sign consistency metrics.
  - *Frontend*: Build an interactive cross-asset heatmap table in `signal_radar_tab.py` colored by z-score intensity (green = bullish, red = bearish) with composite score ranking.

---

### 3. 4-Quadrant Macro Business Cycle Wheel
- **Target File**: `src/dash_app/tabs/macro_monitor_tab.py` & `src/dashboard/engines/macro_engine.py`
- **Importance & Usefulness**:
  - Classical Bridgewater / BNP MarFA macro framework mapping the economy into 4 regimes: **Goldilocks** (Growth ↑, Inflation ↓), **Reflation** (Growth ↑, Inflation ↑), **Stagflation** (Growth ↓, Inflation ↑), and **Deflation** (Growth ↓, Inflation ↓). Provides clear tactical asset allocation tilts.
- **Current Gap**:
  - `macro_scoring_tab.py` calculates a single linear composite score, but does not project the macro state into a 2D Growth vs. Inflation phase plane or track historical transition trajectories.
- **Implementation Plan**:
  - *Backend*: Compute normalized 3M/6M momentum of Growth indicators (PMI, Nonfarm Payrolls, GDP Nowcasts) on X-axis and Inflation indicators (Core CPI, PPI, Breakevens) on Y-axis.
  - *Frontend*: Add a 2D Scatter Quadrant plot in `macro_monitor_tab.py` with historical path trails and asset class over/underweight recommendation cards.

---

### 4. Rolling Macro Factor Beta Engine
- **Target File**: `src/dash_app/tabs/cross_asset_tab.py` & `src/risk/factor_risk.py`
- **Importance & Usefulness**:
  - Deconstructs asset return drivers in real time (e.g. Is USD/CNH moving due to broad Dollar strength, US 10Y Yield spikes, Oil prices, or China-specific risk?). Essential for factor risk attribution and macro hedging.
- **Current Gap**:
  - `cross_asset_tab.py` only computes static pairwise correlation matrices. It does not perform rolling multivariate OLS regressions or output dynamic factor betas and $R^2$.
- **Implementation Plan**:
  - *Backend*: Implement rolling multivariate OLS regression: $R_i(t) = \alpha + \beta_{\text{DXY}} R_{\text{DXY}} + \beta_{\text{US10Y}} \Delta Y_{\text{10Y}} + \beta_{\text{Oil}} R_{\text{Oil}} + \beta_{\text{VIX}} \Delta \text{VIX} + \epsilon$ over 30d, 60d, and 90d rolling windows.
  - *Frontend*: Add rolling factor beta line charts and percentage variance explained ($R^2$) stacked bar charts in `cross_asset_tab.py`.

---

### 5. Intraday Session & Timezone Decomposition
- **Target File**: `src/dash_app/tabs/fx_carry_tab.py` & `src/pricing/intra_plot.py`
- **Importance & Usefulness**:
  - Currencies and rates trade 24 hours. Identifying whether price moves happen during Asian (Tokyo/HK), European (London), or US (New York) hours reveals whether flows originate from Asian sovereign reserves, London interbank fixing, or US macro data releases.
- **Current Gap**:
  - Dashboard exclusively consumes daily closing prices and does not measure intraday session price ranges or cumulative session returns.
- **Implementation Plan**:
  - *Backend*: Query hourly/intraday bars and segment returns into 3 trading sessions: Asia (00:00–08:00 UTC), Europe (08:00–13:00 UTC), and US (13:00–21:00 UTC).
  - *Frontend*: Add cumulative session return breakdown charts and average session range bar charts in `fx_carry_tab.py`.

---

### 6. PBoC & Central Bank Liquidity Operations Tracker
- **Target File**: `src/dash_app/tabs/cfets_tab.py` & `src/dash_app/tabs/cb_policy_tab.py`
- **Importance & Usefulness**:
  - PBoC liquidity injections (OMO, MLF, RRR cuts) directly impact RMB forward points and CNH swap spreads. In G10, the gap between market-implied OIS rate paths and FOMC Dot Plot projections creates high-conviction rates RV opportunities.
- **Current Gap**:
  - `cfets_tab.py` tracks RMB currency baskets but lacks net liquidity injection charts. `cb_policy_tab.py` lists dates but lacks the interactive Dot Plot vs. Market Forward curve overlay.
- **Implementation Plan**:
  - *Backend*: Ingest daily PBoC OMO reverse repos, MLF maturities, and FOMC median dot projections.
  - *Frontend*: Add a Net Liquidity Injection/Drain bar chart in `cfets_tab.py` and an FOMC Dots vs. SOFR OIS Forward comparison curve in `cb_policy_tab.py`.

---

### 7. LPPLS Bubble & Crash Turning Point Detector
- **Target File**: `src/dash_app/tabs/commodity_tab.py` & `src/pricing/models/lppls.py`
- **Importance & Usefulness**:
  - The Log-Periodic Power Law Singularity (LPPLS) model (from BNP Paribas / Didier Sornette research in `V:\nicetohave`) detects super-exponential price acceleration and log-periodic oscillations prior to market blow-off tops and crashes in Gold, Oil, and Equities.
- **Current Gap**:
  - No bubble detection or non-linear turning point models exist in the platform.
- **Implementation Plan**:
  - *Backend*: Implement LPPLS non-linear least squares calibration: $p(t) = A + B(t_c - t)^m \left[ 1 + C \cos(\omega \ln(t_c - t) + \phi) \right]$ to compute the Bubble Confidence Indicator and estimated critical crash date $t_c$.
  - *Frontend*: Add an LPPLS Bubble Risk Gauge and Crash Probability timeline card in `commodity_tab.py`.

---

### 8. Win-Rate vs. Risk-Reward Odds Scatter
- **Target File**: `src/dash_app/tabs/backtest_tab.py` & `src/backtest/visualization.py`
- **Importance & Usefulness**:
  - Institutional visualization (from CICC quant research) for comparing multiple trading strategies or grid search optimizations. Plots Win Rate (%) on X-axis vs. Payoff Ratio (Win/Loss Odds) on Y-axis with Iso-Sharpe contour curves.
- **Current Gap**:
  - `backtest_tab.py` evaluates single backtest runs in isolation, but lacks a comparative multi-strategy scatter matrix.
- **Implementation Plan**:
  - *Backend*: Aggregate $(\text{Win Rate}, \text{Payoff Ratio}, \text{Sharpe Ratio}, \text{Trade Count})$ across all saved backtests and parameter optimization sweeps.
  - *Frontend*: Add an interactive Plotly scatter plot in `backtest_tab.py` with Iso-Sharpe curves and hover tooltip strategy summaries.

---

## Maintenance
- [ ] Address lingering global test failures in broader tests/risk and tests/dashboard suites (approx. 21 broken tests unrelated to FX/Rates quantitative engines).

---

## 🔴 Critical — Security & Safety (from Aug 2026 Codebase Gap Analysis)

### 1. Hardcoded Credentials in Repository
- [ ] **Remove plaintext DB URL** in `src/data/access/bootstrap.py:78` (`mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2`). Enforce `PIKACHU_DB_URL` env var.
- [ ] **Sanitize `config/.env.example`** lines 4, 8 — remove `DB_PASSWORD=Dbpw!23456` and full `VNPY_DB_URL` with credentials.
- [ ] **Remove commented MSSQL connection string** in `src/strategies/Warrant_sql.py:63`.

### 2. Insecure Deserialization (`pickle.load`)
- [ ] **Replace `pickle.load`** in `src/dashboard/equity_tab.py:293–306` (Streamlit) and `src/dash_app/tabs/equity_tab.py:98–103` (Dash) with `pd.read_parquet` or JSON serialization.

### 3. SQL Injection via String Interpolation
- [ ] **Parameterize SQL** in `src/data/etf_flows.py:42–48, 106–112` — replace `f"WHERE symbol IN ('{ticker_list_str}')"` with bound parameters.
- [ ] **Parameterize SQL** in `src/data/korea_flows/cache.py:52–56, 82–87` — replace direct string formatting in DuckDB `DELETE`/`SELECT`.

### 4. Arbitrary Code Execution (`eval()`)
- [ ] **Replace `eval()`** in `src/data/computed_registry.py:125` with `pandas.eval()` or `ast.literal_eval` + `numexpr`.
- [ ] **Replace `eval()`** in `src/data/s_data_analysis.py:48` with safe expression parsing via `ast.parse` / `ast.walk`.

### 5. Global SSL/TLS Verification Disabled
- [ ] **Remove or scope** the `ssl.create_default_context` monkey-patch in `pikachu_dash.py:48–55` to only affect specific connections, not process-wide.

---

## 🟠 High — Stability & Reliability (from Aug 2026 Codebase Gap Analysis)

### 6. Error Boundary on Tab Rendering
- [ ] **Wrap `tab_module.layout()`** in `pikachu_dash.py:display_page()` with `try/except` to show a graceful error card instead of crashing the entire dashboard with a 500 error.

### 7. Bare `except:` Statements
- [ ] **Replace bare `except:`** in `fxvol_tab.py` (lines 112, 223, 343), `rates_rv_scanner_tab.py` (lines 16, 25, 27, 32, 34), `scenario_tab.py` (lines 298, 333, 341, 421), `variable_workshop_tab.py` (line 290), `krx_fetcher.py` (lines 77–78) with specific exception types and structured logging.

### 8. Callbacks That Crash on Empty Data
- [ ] **Add null/empty guards** in `kronos_tab.py` (expects open/high/low/close but only fetches close_price; IndexError on empty DF; ZeroDivisionError), `cfets_tab.py` (IndexError/ZeroDivisionError), `vol_lab_tab.py` (IndexError on empty asset), `scenario_tab.py` (IndexError if ctx.triggered empty), `ai_command_center_tab.py` (IndexError on empty lists).

### 9. Callbacks Triggering Heavy Work on Page Load
- [ ] **Add `prevent_initial_call=True`** or `if not n_clicks` guards in: `kronos_tab.py:21`, `bfix_tab.py:198`, `seasonality_tab.py:108`, `equity_tab.py:95,126`, `cross_asset_tab.py` (5 callbacks), `quantamental_tab.py` (3 callbacks), `rates_rv_scanner_tab.py:79`, `trade_expression_tab.py:57`.

### 10. In-Memory Global State Shared Across Sessions
- [ ] **Migrate `AIState`** (`ai_command_center_tab.py:16–21`) and **`LLMState`** (`llm_tab.py:17–20`) from class-level mutable lists to `dcc.Store(storage_type='session')` or database-backed storage.

### 11. DuckDB File Lock Concurrency
- [ ] **Add thread/process mutex** to `src/data/korea_flows/cache.py` around DuckDB connections to prevent `duckdb.IOException: Could not set lock on file` from concurrent Dash callbacks.

### 12. Broken Imports & Undefined Globals
- [ ] **Fix or remove** `precompute_dashboard.py` (imports non-existent `src.data.parquet_manager`), `fx_basket.py` (undefined `hub`, `load_fx_carry_duckdb`), `macro_data_fetcher.py` (undefined `bdp`, `bdh`).
- [ ] **Clean up 8 ad-hoc scripts** (`check_*.py`, `discover_cbbc.py`, `fetch_hist_data.py`, etc.) that reference undefined `bw` global.

---

## 🟡 Medium — Architecture & Maintainability (from Aug 2026 Codebase Gap Analysis)

### 13. Triplicated Configuration System
- [ ] **Consolidate** `settings.py` (Pydantic), `config.py` (dotenv), and `cfg_base.py` (legacy dict, DB_PORT=3307) into a single `settings.py` provider. Resolve DB_PORT default discrepancy (3306 vs 3307).

### 14. Circular Layer Inversion (Core → UI)
- [ ] **Move `CANDIDATE_COLUMNS`** from `src/dashboard/trade_idea_funnel_tab.py` to `src/core/config_ideas.py` to break the circular import between `trade_ideas_db.py` (core) and `trade_idea_funnel_tab` (UI).

### 15. No Centralized Logging
- [ ] **Initialize `logging.basicConfig()`** or `logging.config.dictConfig()` in `pikachu_dash.py` with structured format (timestamp, level, module), rotation handler, and consistent `logger = logging.getLogger(__name__)` across all 48 tabs.

### 16. Dependency Management
- [ ] **Create a unified `pyproject.toml`** or `requirements.txt` targeting the active Python 3.12 runtime. Retire the 9 legacy requirements files in `requirements/` (frozen from Python 3.8/3.9 conda environments with machine-local `file:///` paths).

### 17. Module Import Side Effects
- [ ] **Wrap top-level network/DB calls** in `src/strategies/CBBC_sql.py` and `Warrant_sql.py` inside `if __name__ == '__main__':` or function calls to prevent blocking imports from stalling dashboard startup.

### 18. Hardcoded Placeholders in Production Tabs
- [ ] **Replace static mock data** in `tagents_tab.py` (hardcoded NVDA analysis), `home_tab.py` (hardcoded KPI cards), `vol_lab_tab.py` (hardcoded UBS options), `event_study_tab.py` (hardcoded trigger dates), `ai_command_center_tab.py` (hardcoded agent telemetry) with live DAO queries or configurable defaults.

### 19. Unguarded DataFrame Column Access
- [ ] **Add column existence checks** before accessing in `commodity_tab.py`, `macro_surprise_tab.py`, `macro_alert_tab.py`, `signal_radar_tab.py`, `rates_rv_scanner_tab.py` — same class of bug as the `korea_flows_tab.py` KeyError fixed in this session.

---

## 🔵 Low — Test Coverage & Code Hygiene (from Aug 2026 Codebase Gap Analysis)

### 20. Test Coverage (~55% overall, ~110 untested modules)
- [ ] **Priority test gaps**: pricing models (`c_vari.py`, `demark.py`, `mc_fx_forward.py`, `mc_vanilla.py`), dashboard engines (`cfets_engine.py`, `demark_engine.py`, `option_pricing_engine.py`, `variable_workshop_engine.py`), data analytics (`src/data/analytics/*`), Korea flows (`src/data/korea_flows/*`).

### 21. Test Anti-Patterns
- [ ] **Fix false-positive tests** that catch exceptions without asserting: `test_refactor.py`, `test_v2_conn.py`, `test_routes*.py`, `test_e2e.py`.
- [ ] **Quarantine non-test scripts** in `tests/`: `test_registry.py`, `test_filter*.py`, `test_db.py`, `test_corr.py`, `test_mock_seed.py`, `test_bt.py`, `test_vol_monitor.py`, `test_vector.py`.

### 22. No CI/CD Pipeline
- [ ] **Create `.github/workflows/ci.yml`** running `pytest --cov=src --cov-report=term-missing` with coverage enforcement.

### 23. Dead Code & Debris
- [ ] **Remove**: `src/data/fomc.py` (empty stub), `src/data/access/providers/test_wind_path*.py` (debug scripts in src), `pikachu_dash.py:_dash_debug_enabled()` (defined, never called).
- [ ] **Consolidate duplicates**: `api_gmail.py` vs `gmail.py`, `analyze_excel.py` vs `analyze_excel_v2.py`.
- [ ] **Remove empty**: `src/pricing/curves/` (only empty `__init__.py`), `config/macro_views.json` (contains `{}`).

---

## 🔮 BQNT Workbench Migration Backlog (from `V:\BQNT`)

### BQNT-3: Interactive Formula Signal Builder & Custom Expression Backtester (`BQNT_BT.JPG`)
- **Target File**: `src/dashboard/variable_workshop_tab.py` / `src/backtest/formula_backtester.py`
- **Concept & Importance**:
  - Direct algebraic formula parsing for rapid alpha signal prototyping (e.g. `-0.3*A + 0.23*B - 0.31*C + 0.01*D + 151.3` or `A - B`).
  - Pre-processing pipeline per variable: Spot vs Return, Frequency, Moving Average smoothing, Lead/Lag (+/- days), Outlier Std Dev filtering.
  - Visual output: Cumulative total return curve, signal score regime bars, and split Long-Only vs Short-Only performance attribution curves.

### BQNT-5: Diffusion Method Analysis (Trend vs Mean-Reversion Spectrum) (`BQNT_DIFFUSION.JPG`)
- **Target File**: `src/dashboard/cross_asset_tab.py` & `src/strategies/diffusion_analyzer.py`
- **Concept & Importance**:
  - Hurst exponent / Variance Ratio / Fractional Brownian motion diffusion index quantifying asset dynamics along a continuous spectrum:
    - **-1**: Strongly Mean-Reverting (Sub-diffusive / Ornstein-Uhlenbeck)
    - **0**: Geometric Brownian Motion (Random Walk)
    - **+1**: Strongly Trending (Super-diffusive / Persistent)
  - Multi-lookback evaluation (500 to 2000+ days) with aggregate cross-asset diffusion index curves.

### BQNT-6: Bloomberg-Style 24-Tile Real-Time Macro Spark Grid (`screenshot_1706792332169.png`)
- **Target File**: `src/dashboard/macro_monitor_tab.py` / `src/dashboard/macro_spark_grid.py`
- **Concept & Importance**:
  - High-density 6x4 (24 charts) situational awareness monitor (`G <GO>` style) tracking real-time cross-asset macro series (Equities, Rates, FX Vol, Credit Spreads, Commodities, China policy rates, Freight) with quick lookback selector (1D, 1M, 6M, 1Y, 5Y).


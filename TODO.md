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
- [ ] **Asynchronous Data Fetching Migration**: Decouple data fetching from UI rendering in Dash callbacks to implement an asynchronous provider-consumer model. Use 'Long Callbacks' or dcc.Store hydration patterns to ensure the UI renders immediately with 'Fetching...' states, preventing browser freezes during heavy API calls (e.g., Bloomberg/Wind).
- [ ] **OpenBB & AkShare Governed Public Data Fallback Pipeline**:
  - *Context*: Integrate OpenBB Platform (`openbb`) and AkShare (`akshare`) as automated fallback data providers within `dao.market.history` and `dao.datasets`. When local Bloomberg terminal sessions (`port 8194`) or Wind sessions are disconnected/offline, transparently fetch free public macro and market series (FRED, Treasury yields, PBOC rates, Stock Connect flows) without throwing `DEGRADED` errors or stalling the UI.
- [ ] **ArcticDB High-Performance Quantitative Data Store Evaluation**:
  - *Context*: Evaluate Man Group's `arcticdb` (serverless DataFrame database on S3/NVMe) for historical tick-level quotes, multi-currency curve object caching, and high-frequency time-series panels to reduce MariaDB / SQLite query latency and provide native point-in-time data versioning.


## Strategy & Backtesting
- [x] **Upgrade Backtesting Engine to QuantLib Standards**
- [x] **Consolidate Backtesting Framework**
- [x] **Transaction Costs & Slippage Modeling**
- [x] **Amendable Roll Assumptions**
- [ ] Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.

## Completed Milestones
- [x] **Vrate Rates Strategy Migration & Rolldown/Vol Analytics**
- [x] **Backtest Architecture Consolidation & Roll Engine**
- [x] **Unified Data Access Object (DAO)**
- [x] **Configuration Management**
- [x] **OMS Abstraction**
- [x] **Korea Capital Market Flows Engine & Dashboard**

---

## 🏛️ Institutional Dashboard Enhancements Roadmap (from `V:\nicetohave` Gap Analysis)

### 1. FX Realized vs. Implied Volatility Cones
### 2. Multi-Horizon Systematic Momentum Scorecard
### 3. 4-Quadrant Macro Business Cycle Wheel
### 4. Rolling Macro Factor Beta Engine
### 5. Intraday Session & Timezone Decomposition
### 6. PBoC & Central Bank Liquidity Operations Tracker
### 7. LPPLS Bubble & Crash Turning Point Detector
### 8. Win-Rate vs. Risk-Reward Odds Scatter

## Maintenance
- [ ] Address lingering global test failures in broader tests/risk and tests/dashboard suites (approx. 21 broken tests unrelated to FX/Rates quantitative engines).

---

## 🔴 Critical — Security & Safety (from Aug 2026 Codebase Gap Analysis)

### 1. Hardcoded Credentials in Repository
- [ ] Remove plaintext DB URL in `src/data/access/bootstrap.py`
- [ ] Sanitize `config/.env.example`
- [ ] Remove commented MSSQL connection string in `src/strategies/Warrant_sql.py`

### 2. Insecure Deserialization (`pickle.load`)
- [ ] Replace `pickle.load` in `src/dashboard/equity_tab.py` and `src/dash_app/tabs/equity_tab.py`

### 3. SQL Injection via String Interpolation
- [ ] Parameterize SQL in `src/data/etf_flows.py`
- [ ] Parameterize SQL in `src/data/korea_flows/cache.py`

### 4. Arbitrary Code Execution (`eval()`)
- [ ] Replace `eval()` in `src/data/computed_registry.py` and `src/data/s_data_analysis.py`

### 5. Global SSL/TLS Verification Disabled
- [ ] Remove or scope the `ssl.create_default_context` monkey-patch in `pikachu_dash.py`

---

## 🟠 High — Stability & Reliability (from Aug 2026 Codebase Gap Analysis)

### 6. Error Boundary on Tab Rendering
- [ ] Wrap `tab_module.layout()` in `pikachu_dash.py:display_page()`

### 7. Bare `except:` Statements
- [ ] Replace bare `except:` in `fxvol_tab.py`, `rates_rv_scanner_tab.py`, `scenario_tab.py`, `variable_workshop_tab.py`, `krx_fetcher.py`

### 8. Callbacks That Crash on Empty Data
- [ ] Add null/empty guards in `kronos_tab.py`, `cfets_tab.py`, `vol_lab_tab.py`, `scenario_tab.py`, `ai_command_center_tab.py`

### 9. Callbacks Triggering Heavy Work on Page Load
- [ ] Add `prevent_initial_call=True` to non-critical tab callbacks

### 10. In-Memory Global State Shared Across Sessions
- [ ] Migrate `AIState` and `LLMState` from class-level mutable lists to `dcc.Store`

### 11. DuckDB File Lock Concurrency
- [ ] Add thread/process mutex to `src/data/korea_flows/cache.py`

### 12. Broken Imports & Undefined Globals
- [ ] Fix or remove `precompute_dashboard.py`, `fx_basket.py`, `macro_data_fetcher.py`

---

## 🟡 Medium — Architecture & Maintainability (from Aug 2026 Codebase Gap Analysis)

### 13. Triplicated Configuration System
- [ ] Consolidate `settings.py`, `config.py`, and `cfg_base.py`

### 14. Circular Layer Inversion (Core → UI)
- [ ] Move `CANDIDATE_COLUMNS` from `src/dashboard/trade_idea_funnel_tab.py` to `src/core/config_ideas.py`

### 15. No Centralized Logging
- [ ] Initialize `logging.basicConfig()` and adopt standard structured logging

### 16. Dependency Management
- [ ] Create a unified `pyproject.toml` targeting Python 3.12

### 17. Module Import Side Effects
- [ ] Wrap top-level network/DB calls in `src/strategies/CBBC_sql.py` and `Warrant_sql.py`

### 18. Hardcoded Placeholders in Production Tabs
- [ ] Replace static mock data in `tagents_tab.py`, `home_tab.py`, `vol_lab_tab.py`, `event_study_tab.py`, `ai_command_center_tab.py`

### 19. Unguarded DataFrame Column Access
- [ ] Add column existence checks

---

## 🔵 Low — Test Coverage & Code Hygiene (from Aug 2026 Codebase Gap Analysis)

### 20. Test Coverage (~55% overall, ~110 untested modules)
- [ ] Priority test gaps in pricing models, dashboard engines, and Korea flows

### 21. Test Anti-Patterns
- [ ] Fix false-positive tests and quarantine non-test scripts

### 22. No CI/CD Pipeline
- [ ] Create `.github/workflows/ci.yml`

### 23. Dead Code & Debris
- [ ] Remove unused stubs, scripts, and duplicate files

---

## 🔮 BQNT Workbench Migration Backlog (from `V:\BQNT`)

### BQNT-3: Interactive Formula Signal Builder & Custom Expression Backtester (`BQNT_BT.JPG`)
### BQNT-5: Diffusion Method Analysis (Trend vs Mean-Reversion Spectrum) (`BQNT_DIFFUSION.JPG`)
### BQNT-6: Bloomberg-Style 24-Tile Real-Time Macro Spark Grid (`screenshot_1706792332169.png`)

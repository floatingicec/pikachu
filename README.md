# Pikachu — Quantitative Analytics & Macro Trading Platform

**Version:** V2.7.3  
**Audit & Governance Status:** 52-Route Institutional Fleet Certified, Zero-Mock Policy Compliant, 3-Track Audit Remediation & Critical Security Hardening + Tier 0 Quantitative Engine Remediation + V2.7.3 Live-Data Integrity, FX Turns/CB-Step Ladder, Delta-Scaled SVI & Event Study Remediation Verified  

Pikachu is an institutional-grade quantitative analytics, pricing, portfolio optimization, and risk management platform designed for macro trading, rates RV, options pricing, systematic backtesting, multi-agent research, and read-only AI/MCP interoperability across 52 dashboard routes and 49 functional tabs.

---

## 🏛️ Core Architecture & Subsystems

```
Pikachu Platform Architecture (52 Routes / 10 Functional Groups)
├── 📈 Group 1 & 3: Rates, Curves & Fixed Income (Desk Alpha)
│   ├── Unified Front-to-Back Rates Curve Engine: Live & DB canonical `1W/ON–30Y` SOFR (`USOSFR*`), HIBOR (`HIHD*`+`HDSW*`), CNY NDIRS (`CNRR007`+`CCSWNI*`), ESTR, SONIA, TONA & SORA shared across `ForwardScanner`, `IRCurve`, `/rates` & `/quantlib`
│   ├── SOFR/IRS term structures, Key-Rate DV01, OIS bootstrapping (/rates, /curve-hub, /curve-monitor)
│   ├── Vanilla IRS multi-curve pricing with Pay/Receive Fixed directional selection (/rates)
│   ├── Singapore Rates dynamic workbench: Live SORA curves, SGS auction calendar, cross-market RV (/singapore-rates)
│   ├── Interbank Liquidity: Singapore (SORA vs MAS Corridor) & India (RBI LAF Corridor, WACR, TREPS, NDOIS IMM) (/interbank-liquidity)
│   ├── 2s5s10s / 5s10s30s butterfly spreads, swap spreads, DV01-neutral weights (/rates-rv)
│   └── Cross-Currency Basis Forward Matrix: 0x3M, 3x6M, 6x9M, 9x12M term structure, basis slope & butterfly curvature (/rates-rv)
├── 💱 Group 4: FX Volatility & Cross-Currency Basis (Desk Alpha)
│   ├── CFETS RMB fixing & PBOC parity predictor with CIX tracking (/cfets)
│   ├── Bloomberg BFIX snapshot parity & execution pricing (/bfix)
│   ├── Asian 1M NDF forward point and outright arbitrage (PHP, MYR, KRW, TWD, INR, IDR) (/fx-carry)
│   ├── Cross-Currency CIP carry, FX Forward Points with LSEG/Academic Turns, OIS Central Bank Meeting Steps & Day-by-Day Points Ladder (/fx-carry)
│   ├── Central Bank FX Intervention & 25D Risk Reversal Skew Shock Detector (/fxvol)
│   └── Volatility surface calibration: Garman-Kohlhagen DNS/PA-Delta market-strangle smiles, Hagan SABR, Delta-Scaled Closed-Form Arbitrage-Free SVI (with 25D BF & Cubic Spline rendering), Calendar/Butterfly & Dupire diagnostics (/fxvol, /vol-lab)
├── 📊 Group 2: Equities & Regional Market Microstructure (Desk Beta)
│   ├── Cash equity monitor, index depth & microstructural imbalance (/equity)
│   └── Korea market flows: KRX foreign institutional flow, SEIBRO depository holdings, BOK BOP (/korea-flows)
├── 🌍 Group 5 & 6: Macro Regime, Risk & Cross-Asset Evidence (Desk Gamma)
│   ├── Economics & Macro Monitor Board: Fed policy expectations, live TIPS 10Y Real Yield Decomposition (Fisher Identity KPI-to-Chart Parity), inflation metrics, business cycle (/macro-monitor)
│   ├── Macro Surprise Index & China CPI/PPI dislocation monitors (/macro-surprise)
│   ├── US Nonfarm Payrolls (NFP) Nowcasting & Walk-Forward Calibration: Point-in-time FRED pipeline, dual-track ElasticNet/DFM/3-sector ensemble, Beveridge V/U inflation bridge & direct MSE-loss CSCV PBO audit (/nfp-nowcast)
│   ├── Central Bank Policy Snapshots: Taylor Rule models (7 variants + Eurozone EZ), meeting distributions (/cb-policy, /macro-scoring)
│   ├── Cross-Asset Relative Value: Correlation matrices, PCA factor decomposition, Engle-Granger/Johansen VECM & OU half-life pair scanning (/cross-asset)
│   ├── 3-State Gaussian HMM Volatility Regimes (Baum-Welch EM + Viterbi) & Live Funding-Stress Risk Overlays (src/risk/cross_asset_vol.py, src/strategies/risk_overlays.py)
│   ├── Multi-Asset Event Study Analyzer: Symmetric [T-X, T+Y] Trajectory Fan Chart, spot/canonical/manual roll attribution & future-date clamping (/event-study)
│   ├── Bilateral XVA Term Structure & Potential Future Exposure (PFE) Horizon Profile (T=0..10Y) (/xva)
│   └── Fat-Tailed Student-t Copula Portfolio Simulation & Dollar VaR/CVaR (/monte-carlo)
├── ⚡ Group 7, 8 & 9: Quantitative Sourcing, Pricing, Portfolio Optimization & Systematic Backtesting (Desk Delta & Epsilon)
│   ├── DeMark Sequential / Combo (Setup 9 / Countdown 13) Multi-Asset Scanner (Daily/Weekly) (/demark)
│   ├── Institutional Portfolio Optimization: ERC, Markowitz, HRP, NCO, Rockafellar-Uryasev Min-CVaR LP, Black-Litterman + Macro/RAG Views & Ledoit-Wolf/OAS shrinkage (/portfolio, /skfolio)
│   ├── Multi-Asset Portfolio Historical Simulation: Auto-roll, 4-Way Taylor series PnL attribution (/backtest)
│   ├── Institutional Backtest Validation & Factor Diagnostics: Purged/Embargoed Expanding & Rolling WF CV (`run_walk_forward_backtest`), 1D/2D Parameter Sensitivity & Plateau Stability (`analyze_parameter_sensitivity`), Politis-Romano Block Bootstrapping (`bootstrap_performance_ci`), PSR/DSR, CSCV PBO, Spearman Rank IC/Quantile tearsheets, NumPy Vectorized Sweep, Robustness UI tab & 1-click HTML5 Tearsheet export (/backtest)
│   ├── Empirical AUD/NZD Double No-Touch (DNT) Barrier Backtester & Knockout Matrix (/backtest)
│   ├── Seasonality Day-of-Year path overlay, 10Y scanner & monthly win-rate heatmaps (/seasonality)
│   ├── CTA Momentum & Time-Series Trend models: Fast/medium/slow speeds & positioning extremes (/cta)
│   ├── QuantLib Option Strategy Builder & continuous DNT / barrier Greeks pricer (/quantlib, /trade-expression)
│   ├── Paper/Live OMS Execution Bridge: PaperOMS, IBKROMS (dual-authorized live-port guard), FIX 4.4 FIXOMS & PreTradeRiskGuard kill-switches (src/core/oms*.py)
│   └── Trade Idea Funnel: Multi-factor scoring, z-score filters, candidate sizing (/funnel, /trade-scanner)
└── 🤖 Group 10: AI Quant Lab, Multi-Agent Debate, RAG, MCP Gateway & Data Infrastructure (Desk Zeta)
    ├── Live LangGraph Multi-Agent Trading Debate: 5-node DAO/RAG-grounded Analyst/Bull/Bear/Risk/PM committee (/tagents)
    ├── Read-Only Local MCP Server & OpenBB-Pattern REST/OpenAPI 3.1 Gateway: 22 quant/DAO/RAG/Tier-0 tools + 3 MCP resources (run_gateway.py, src/gateway/)
    ├── Kronos AI Forecast: Amazon Chronos-Bolt, Nixtla StatsForecast, and deep pattern models (/kronos)
    ├── Research RAG: 25 institutional sources across 6 domains (MSF Institutional Architecture) (/research-rag)
    ├── AI Command Center: Control plane for research runs & hypothesis staging (/ai-command)
    └── Dual-Storage Data Hub: Unified DAO, MariaDB/SQLite fallback & Pip-Scaled Generic Basket Forward Editor (/database)
```

---

## 📚 Standard Documentation Suite (Diátaxis Hierarchy)

```
docs/
├── 01_product/           # Product vision, PRD, and roadmap
│   ├── PRD.md            # Master Product Requirements Document
│   └── ROADMAP.md        # Consolidated product backlog & enhancements
├── 02_architecture/      # Engineering blueprints, schemas & data ingestion
│   ├── SYSTEM_ARCHITECTURE.md # System architecture, layers, and IPC
│   ├── MASTER_SPECIFICATION.md# Engineering specifications, algorithms & storage
│   └── DATA_INGESTION.md # Data feed dictionary, dual storage backends, and schemas
├── 03_methodologies/     # Mathematical research papers & quantitative models
│   ├── Backtest_Robustness_Methodology.md # 5 backtesting pillars: bootstrap, purged k-fold CV, randomized backtests, stress regimes & parameter plateaus
│   ├── NFP_Nowcasting_Methodology.md # Point-in-time NFP nowcasting, DFM/ElasticNet, Beveridge V/U, CSCV PBO
│   ├── CFETS_Engine.md   # PBOC fixing, Bloomberg CIX formula, cross-currency basis
│   ├── FX_Vol_Surface.md # SABR, SVI, Vanna-Volga pricing
│   ├── Rates_RV_Beta.md  # Key-Rate DV01, SOFR/IRS term structures
│   ├── China_Trade_Flows.md # Stock Connect, AH premium, National Team
│   └── CTA_Momentum.md   # Time-Series Momentum, trend-following strategies
├── 04_workflows/         # Front-office trader & operational workflows
│   ├── financial_workflows.md # Macro, Vol, Rates RV, and Backtesting walkthroughs (35 Workflows)
│   └── operational_uat.md# System testing, UAT & database health guides
├── 05_reference/         # Formal interface contracts & return schemas
│   ├── API_CONTRACTS.md  # Unified DAO, LiteLLM gateway, and research schemas
│   └── ValuationResult.md# Standardized pricer return interface
├── 06_runbooks/          # Operational runbooks & troubleshooting
│   ├── deployment.md     # WSGI setup, Waitress, port mappings, and credentials
│   └── bloomberg-restart.md # Bloomberg terminal connection recovery
└── 07_archive/           # Historical audit logs & walkthroughs (Point-in-Time)
    ├── audits/           # Code reviews and defect remediation logs
    └── walkthroughs/     # E2E browser audit reports & persistence ledgers
```

---

## 🛡️ Governance & Quality Standards

1. **Strict Zero-Mock / Synthetic Data Policy (`CLAUDE.md`):**
   * The platform strictly forbids generating synthetic random walks (`np.random.normal`), unlabelled pseudo-random series (`RandomState(42)`), sine waves (`np.sin`), hardcoded mock positions, or static benchmark price dictionaries when market data is unavailable.
   * All missing or unpopulated data series signal `DataStatus.UNAVAILABLE` or `DataStatus.DEGRADED` with an actionable `dbc.Alert` warning prompting data ingestion.
2. **Dual-Backend Storage Engine Dialect Neutrality:**
   * **Production**: MariaDB 10.11+ via native C-connector (`mariadb+mariadbconnector://`) with InnoDB row-level locking and atomic connection-scoped temporary staging tables.
   * **Local / Testing**: Standalone SQLite engine with auto-provisioned schema (`_ensure_sqlite_tables`), native `rowid` primary key resolution, and `DROP TABLE IF EXISTS` syntax compatibility.
   * Database qualifiers (e.g. `pikachu_v2.`) are normalized automatically to prevent syntax mismatch.
3. **Sub-Millisecond Router Performance & Hot-Reload Safety:**
   * Dynamic `importlib.reload()` calls inside the routing layer are gated behind `DASH_HOT_RELOAD=1`. In production and normal operation, warm route switches resolve in $< 1\text{ ms}$, eliminating worker thread starvation on Waitress WSGI.
4. **Zero-Cold-Load Pre-Rendered Layouts:**
   * Analytical views (`/portfolio`, `/vol-lab`, `/kronos`, `/macro-monitor`) pre-render initial figures, metrics cards, and blotters directly on mount with `prevent_initial_call=True`. Analysts are greeted with immediate data density rather than blank containers or 30-second blocking vendor timeouts.
5. **Defensive Numerics & Parquet Pushdown Filtering:**
   * All ratio, pricing, and volume-weighted metrics include denominator guards (`volume > 0`) to prevent `ZeroDivisionError`.
   * Parquet reads use PyArrow sequential pushdown filters strictly typed with `datetime.date` objects against `date32[day]` columns, preventing `ArrowNotImplementedError`.
6. **Asynchronous Execution & Process-Level Task Isolation:**
   * Long-running compute tasks (universe-scale RV scans, multi-year backtests, Monte Carlo simulations) run decoupled via `TaskManager` on isolated worker processes (`multiprocessing.Process`).
   * **Instant Kill Switch**: Running tasks are assigned OS PIDs with a 1-click termination hook (`psutil.Process(pid).kill()`), immediately freeing CPU and RAM without GIL contention.
   * **Tab Navigation Resilience**: Results are cached by `job_id` on disk (`.dash_background_cache/jobs/`), allowing PMs to switch tabs freely without losing state.
7. **Strict Browser Audit & Zero-Server-Restart Guarantee:**
   * Platform verification operates exclusively via passive HTTP/Playwright browser automation against `http://127.0.0.1:8050/`. Server kill commands (`taskkill /IM python.exe`, `pika restart`) are strictly prohibited during audit cycles.
   * Audit log parsers apply recency filtering (`--recent-hours`, `--since`) to eliminate stale evidence leakage.
8. **Persistent AI Copilot & Single-Page In-App Navigation:**
   * **Multi-Session Disk Persistence**: Conversation histories are stored in `data/copilot_sessions/{id}.json` via `CopilotSessionManager`, surviving browser refreshes and tab navigations via local storage session pointers (`dcc.Store(id="copilot-active-session-id", storage_type="local")`).
   * **In-App Navigation Interceptor**: Internal Markdown links in chat (e.g. `[Rates RV](/rates-rv)`) are intercepted client-side by `assets/copilot_nav.js` to trigger single-page route changes without opening new browser tabs or reloading the page.
   * **Viewport Grounding ("See What the User Sees")**: Current route pathname and master ticker are dynamically resolved via `CopilotContextResolver` and injected into the ReAct agent prompt, grounding conversational reasoning directly in the active dashboard view.
9. **Production DB Isolation, Canonical Primary-Key Ordering & Live KPI Parity (V2.7.3):**
   * **Test-Fixture Write Guard (`tests/conftest.py`)**: Mock provider fixtures (`fake_bbg_fetch` / `fake_wind_fetch`) intercept `MariaDBMarketStore.publish_version` on non-SQLite engines so `pytest` runs can never persist synthetic `100.0 ± 0.5` observations into live MariaDB (`pikachu_v2.daily_prices`).
   * **Canonical Primary-Key Ordering (`src/data/access/storage/mariadb.py`)**: `_read_rows` orders by `ORDER BY dp.trade_date, dp.symbol, dp.{id_col}` rather than `dp.field`, preventing older legacy `OHLC` rows from shadowing newer canonical `close_price` records.
   * **Cross-Component KPI-to-Chart Parity**: Summary KPI cards (e.g., `/macro-monitor` 10Y TIPS decomposition) are bound directly to the latest live chart observation rather than static fallback defaults.

---

## 🚀 Getting Started

### Prerequisites
* Python 3.10+ (Python 3.12 recommended)
* QuantLib C++ Python bindings (`QuantLib-Python`)
* MariaDB 10.11+ or SQLite backend for Unified DAO

### Startup
To start the multi-tab Plotly Dash application via the institutional WSGI server:
```bash
python pikachu_dash.py
```
The interface is served on `http://127.0.0.1:8050` with 52 routes across 49 specialized quantitative analytics tabs.

To start the local **Read-Only REST/OpenAPI 3.1 Gateway** or **MCP Server (stdio)** for external notebooks and AI agents:
```powershell
# Verify gateway capabilities, OpenAPI 3.1 spec, and MCP tool manifest
python run_gateway.py --check

# Launch local read-only REST API gateway on http://127.0.0.1:8060
python run_gateway.py --mode rest --port 8060

# Run local read-only MCP Server over JSON-RPC 2.0 stdio
python run_gateway.py --mode mcp
```

### Verification & Testing
```powershell
# Run Backtest Walk-Forward, Sensitivity, Block Bootstrap, UI & Routes Suites (160 Passing)
pytest tests/backtest/test_institutional_validation.py tests/backtest/test_walkforward_sensitivity_bootstrap.py `
       tests/backtest/test_tier1_institutional_features.py tests/backtest/test_engine_modes.py `
       tests/backtest/test_pnl_vector.py tests/backtest/test_dnt_barrier_backtester.py `
       tests/dash_app/test_backtest_tab.py tests/dash_app/test_backtest_robustness_ui.py tests/dash_app/test_all_routes.py -v

# Run Unified Front-to-Back Rates Loader, FX Turns & Asia Close Verification Suites (154 Passing)
pytest tests/dashboard/test_rates_curve_engine.py tests/pricing/test_ql_rates.py tests/dashboard/test_dash_quantlib_migration.py `
       tests/strategies/test_fwdscanner.py tests/dashboard/test_fx_points_engine.py tests/pricing/test_fx_forward_pricer.py `
       tests/strategies/test_turn_detector.py tests/test_fx_turn_and_asia_close_verification.py -v

# Run V2.7.3 Live-Data Integrity, SVI Smile, Macro Parity & Event Study Suites (59 Passing)
pytest src/tests/test_fx_skew.py src/tests/test_macro_quadrants.py `
       tests/backtest/test_event_study.py tests/backtest/test_event_study_engine_data_access.py `
       tests/dashboard/test_event_study_layout.py tests/dash_app/test_event_study_latency.py `
       tests/dashboard/test_data_ingestion_availability.py tests/test_data_analysis_ingestion_pm_workflow.py -v

# Run V2.7.1 Tier 0 Engine Remediation + 22-Tool Gateway & MCP Suite (45 Py3.13 / 47 Py3.10 Passing)
pytest src/tests/test_tier0_remediation.py tests/gateway/test_tier0_gateway_tools.py tests/gateway/test_gateway_api_and_mcp.py -v

# Run V2.7.0 5-Priority Strategic Upgrade Verification Suite (128 Py3.13 / 130 Py3.10 Passing)
pytest tests/analytics/test_portfolio_optimizers.py tests/dashboard/test_skfolio_portfolio_tab.py `
       tests/core/test_trading_agents_graph.py tests/dashboard/test_tagents_tab.py `
       tests/backtest/test_institutional_validation.py tests/gateway/test_gateway_api_and_mcp.py `
       tests/core/test_oms_execution_bridge.py tests/core/test_oms_data_access.py -v

# Run FX Forward Pip-Scaling & Basket Forward Editor Tests (31 Passing)
pytest tests/pricing/test_fx_forward_pricer.py tests/data/test_generic_basket_editor.py `
       tests/dashboard/test_database_tab_basket_editor.py tests/analytics/test_currency_basket_engine.py -v

# Run Financial Workflow Remediation Suites (113/113 Passing)
pytest tests/backtest/test_dnt_barrier_backtester.py tests/dashboard/test_backtest_portfolio_and_dnt.py
pytest tests/dashboard/test_rates_xccy_and_taylor.py tests/risk/test_taylor_rule_engine.py
pytest tests/dashboard/test_quantlib_dnt_and_intervention.py tests/strategies/test_fwdscanner.py
pytest tests/risk/test_xva_mc_event_remediation.py tests/dashboard/test_monte_carlo_dao_history.py

# Run DAO storage engine verification (SQLite & MariaDB compatibility)
pytest tests/data/dao/test_storage.py

# Run cold-load latency benchmark across core routes
pytest tests/dash_app/test_route_cold_load.py

# Run Copilot multi-session persistence & in-app navigation E2E verification
python scripts/verify_copilot_persistence.py

# Run browser persistence verification across analytical fleet
python scripts/audit_browser/verify_persistence.py
```

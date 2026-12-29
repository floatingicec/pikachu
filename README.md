# Pikachu — Quantitative Analytics & Macro Trading Platform

**Version:** V2.9.1 (Wave 1 Consolidated — December 29, 2026)  
**Audit & Governance Status:** 103-Route / 57-Tab Institutional Fleet Certified (`8/8` `verify_issues_eliminated.py`, `346` callbacks), Zero-Mock Policy Compliant, 3-Layer Quantitative Pricing Architecture (`MarketEnvironment` + `ValuationResult` + `PricerProtocol`), AI Copilot Page-Command Bus + 32-Capability Dynamic Orchestration + DAO-First `pikachu-quant-mcp` (`run_mcp_server.py`), Rates Forward RV Grid & Real-Vol Rolldown, IBKR TWS Read-Only Live Futures Dealer Gamma (GEX), UBS Neo Parity FX Exotics Suite, Four-Pillar Quant Research Suite + DAO/TLS/Alert Hygiene Verified  

Pikachu is an institutional-grade quantitative analytics, pricing, portfolio optimization, and risk management platform designed for macro trading, rates RV, FX & futures options pricing, systematic backtesting, multi-agent research, and DAO-first AI Copilot / MCP interoperability across `103` dashboard routes (`57` routed targets / `60` tab modules).

---

## 🏛️ Core Architecture & Subsystems

```
Pikachu Platform Architecture (103 Routes / 57 Routed Targets / 10 Functional Groups)
├── 📈 Group 1 & 3: Rates, Curves & Fixed Income (Desk Alpha)
│   ├── Unified Front-to-Back Rates Curve Engine: Live & DB canonical `1W/ON–30Y` SOFR (`USOSFR*`), HIBOR (`HIHD*`+`HDSW*`), CNY NDIRS (`CNRR007`+`CCSWNI*`), ESTR, SONIA, TONA & SORA shared across `ForwardScanner`, `IRCurve`, `/rates` & `/quantlib`
│   ├── SOFR/IRS term structures, Key-Rate DV01, OIS bootstrapping (/rates, /curve-hub, /curve-monitor)
│   ├── Vanilla IRS multi-curve pricing with Pay/Receive Fixed directional selection (/rates)
│   ├── Singapore Rates dynamic workbench: Live SORA curves, Piecewise Forward Sliced Yields with Implied SGD Rate (live FX Swap CIP + `SGD-OFFSHORE` + `USD_SOFR_OIS`), SGS auction calendar, cross-market RV (/singapore-rates)
│   ├── Interbank Liquidity: Singapore (SORA vs MAS Corridor) & India (RBI LAF Corridor, WACR, TREPS, NDOIS IMM) (/interbank-liquidity)
│   ├── 2s5s10s / 5s10s30s butterfly spreads, swap spreads, DV01-neutral weights (/rates-rv)
│   └── Cross-Currency Basis Forward Matrix: 0x3M, 3x6M, 6x9M, 9x12M term structure, basis slope & butterfly curvature (/rates-rv)
├── 💱 Group 4: FX Volatility & Cross-Currency Basis (Desk Alpha)
│   ├── CFETS RMB fixing & PBOC parity predictor with CIX tracking (/cfets)
│   ├── Bloomberg BFIX snapshot parity & PBOC 3-Component Parity Predictor with live DAO defaults (/bfix)
│   ├── Multi-Asset Factor & Carry Basket Lab (FX 16-pair Citi ToT Top-3/Bottom-3, ΔRate-Diff (n,m) Sweeps, 7×5 Aggregation/Sizing Matrix, P&L Cycle Diagnostics across FX/Rates/Equities/Commodities/Credit) + CIP Carry & LSEG FX Turns (/fx-carry, /cross-asset)
│   ├── FX Exotics Structuring Suite & UBS Neo Parity: 5-pillar Residual-Spline-SABR, Breeden-Litzenberger Digital/ERKO, 65/35 Multi-Tenor Dupire-LV/VV TS-SLV, 2D Craig-Sneyd ADI Heston-SLV PDE, One-Touch/No-Touch/DNT & 2-Pair Gaussian-Copula Dual Digital grids, plus Intraday Microstructure VWAP/Liquidity Profile (/fxvol)
│   └── 3D Volatility Surfaces (Gatheral SVI numeric √T/Linear-T mesh + live Butterfly/Calendar No-Arbitrage & QuantLib JointCalendar Value-Date Strip + live Bloomberg Equity IV surfaces on /equity), Garman-Kohlhagen DNS/PA-Delta smiles & Hagan SABR (/fxvol, /equity, /vol-lab)
├── 📊 Group 2: Equities & Regional Market Microstructure (Desk Beta)
│   ├── Cash equity monitor, index depth & microstructural imbalance (/equity)
│   └── Korea market flows: KRX foreign institutional flow, SEIBRO depository holdings, BOK BOP (/korea-flows)
├── 🌍 Group 5 & 6: Macro Regime, Risk & Cross-Asset Evidence (Desk Gamma)
│   ├── Economics & Macro Monitor Board: Orthogonal Academic Cycle Map (69 daily inputs, zero SPX pollution), Unified 498-Indicator PIT Macro Lead-Lag Screener & Signal Factory, live TIPS 10Y Real Yield Decomposition, auto-loading across all 7 Macro & Policy tabs (/macro-monitor)
│   ├── Macro Surprise Index & China CPI/PPI dislocation monitors (/macro-surprise)
│   ├── US Nonfarm Payrolls (NFP) Nowcasting & Walk-Forward Calibration: Point-in-time FRED pipeline, dual-track ElasticNet/DFM/3-sector ensemble, Beveridge V/U inflation bridge & direct MSE-loss CSCV PBO audit (/nfp-nowcast)
│   ├── Central Bank Policy Tracker: Live CME FedWatch FF1..FF12 meeting probabilities, 6-meeting FOMC path, live USD OIS curve fallback, Taylor Rule models & Hawk/Dove classifier (/cb-policy, /macro-scoring)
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
│   ├── 3-Layer Quantitative Pricing Architecture & Cross-Asset Book Stress Lab: Immutable `MarketEnvironment` + `ValuationResult` + `PricerProtocol` (`src/pricing/common/`), specialist Rates/FX/Commodities/Vol adapters & `PricerRegistry`, interactive cross-asset scenario shocks + 2nd-order Greek P&L attribution (`Delta/Gamma/Theta/Vega/Vanna/Volga/DV01/Cega`) (/scenario)
│   ├── Multi-Dealer CTA Positioning, Reversal Radar & Live Futures Dealer Gamma (GEX): UBS Q-Series (22 assets / 5 classes) + Barclays Breakout + BofA TSMOM + Live CFTC TFF COT + IBKR TWS Read-Only Futures OI & FOP Chains (`ES1, NQ1, TY1, FV1, TU1`: live Black-76 GEX profile, Gamma Flip, Call/Put Walls, DV01/bp Gamma & Composite Positioning) (/cta)
│   ├── QuantLib Option Strategy Builder & continuous DNT / barrier Greeks pricer (/quantlib, /trade-expression)
│   ├── Paper/Live OMS Execution Bridge: PaperOMS, IBKROMS (dual-authorized live-port guard), FIX 4.4 FIXOMS & PreTradeRiskGuard kill-switches (src/core/oms*.py)
│   └── Trade Idea Funnel: Multi-factor scoring, z-score filters, candidate sizing (/funnel, /trade-scanner)
└── 🤖 Group 10: AI Quant Lab, Multi-Agent Debate, RAG, MCP Gateway & Data Infrastructure (Desk Zeta)
    ├── AI Copilot Orchestrator & Unified Capability Registry: LangGraph ReAct Copilot with typed Page-Command Bus (`/backtest` single & 1W–3M FX carry matrix automation), 26 lean bound tools + 2-step `discover_capabilities` / `invoke_capability` orchestration across 32 DAO-first engines (9 domains: `fx`, `vol`, `rates`, `macro`, `risk`, `portfolio`, `backtest`, `signals`, `agents`), SiliconFlow profile failover & DAO-centralized Perplexity Sonar web fallback (`src/core/capabilities/`, `src/core/copilot_commands.py`, `src/data/access/providers/perplexity.py`)
    ├── Read-Only DAO-First MCP Server & Client Loader (`pikachu-quant-mcp`): JSON-RPC 2.0 MCP over stdio and loopback Flask HTTP (`127.0.0.1:8055`) exposing 16 allowlisted read-only tools (including `discover_capabilities` & `invoke_capability`) + 4 MCP resources (`pikachu://dao/tools`, `pikachu://dao/databases`, `pikachu://research/macro-themes`, `pikachu://capabilities/catalog`), plus Waitress-safe external MCP client loader (`run_mcp_server.py`, `src/gateway/mcp_server.py`, `src/core/mcp_client.py`, `config/mcp_servers.json`)
    ├── Live LangGraph Multi-Agent Trading Debate: 5-node DAO/RAG-grounded Analyst/Bull/Bear/Risk/PM committee (/tagents)
    ├── Kronos AI Forecast: Amazon Chronos-Bolt, Nixtla StatsForecast, and deep pattern models (/kronos)
    ├── Research RAG & Information Capture Hub: 3-Way RRF (BM25 + TF-IDF + DuckDB Dense Embeddings), 1,074+ indexed chunks, Bloomberg Commentary & Dealer Inbox Collector, 7-Basket Google Trends Collector, 25-Source Data Catalog & 6-Dealer Harvester Fleet (/research-rag)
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
│   ├── THREE_LAYER_PRICING_ARCHITECTURE.md # 3-Layer Quant Kernel, adapters & cross-asset registry
│   └── DATA_INGESTION.md # Data feed dictionary, dual storage backends, IBKR/BBG feeds & schemas
├── 03_methodologies/     # Mathematical research papers & quantitative models
│   ├── Backtest_Robustness_Methodology.md # Walk-forward CV, sensitivity plateau scoring & block bootstrapping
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
8. **Persistent AI Copilot, Page-Command Bus, Dynamic Orchestration & DAO-First Intelligence (V2.9.1):**
   * **Multi-Session Disk Persistence**: Conversation histories are stored in `data/copilot_sessions/{id}.json` via `CopilotSessionManager`, surviving browser refreshes and tab navigations via local storage session pointers (`dcc.Store(id="copilot-active-session-id", storage_type="local")`).
   * **In-App Navigation & Typed Page-Command Bus**: Internal Markdown links (e.g. `[Rates RV](/rates-rv)`) are intercepted client-side by `assets/copilot_nav.js`, while `CopilotPageCommand` (`src/core/copilot_commands.py`) and `configure_backtest_page` drive `/backtest` controls (Single & Cross-Asset Matrix 1W–3M FX Carry) via `copilot-page-command` and `copilot-page-context` stores. `VALID_ROUTES` stays synced with `router.TAB_MAP`.
   * **Viewport Grounding ("See What the User Sees")**: Current route pathname, master ticker, and route-matched `page_state` are resolved via `CopilotContextResolver` and injected into the ReAct agent prompt.
   * **32-Capability Registry & DAO-Centralized Intelligence**: `discover_capabilities` and `invoke_capability` (`src/core/capabilities/`) dynamically validate and invoke 32 read-only engines across 9 domains with zero direct Bloomberg/Streamlit imports. `UnifiedDAO` auto-fetches on DB miss (`free.*` / `macro.china.*` views) and provides opt-in Perplexity Sonar web fallback (`src/data/access/providers/perplexity.py`).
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
The interface is served on `http://127.0.0.1:8050` via Waitress (`pika start` / `pika restart` via `pika.ps1`) with `103` routes across `57` routed tab targets (`60` tab modules).

To start the local **Read-Only DAO-First MCP Server (`pikachu-quant-mcp`)** for external AI clients (Antigravity, Claude Desktop, notebooks):
```powershell
# Print ready-to-paste MCP client configuration snippet
python run_mcp_server.py --print-client-config

# Run local read-only MCP Server over JSON-RPC 2.0 stdio (default, clean stdout)
python run_mcp_server.py

# Launch local read-only MCP HTTP server on http://127.0.0.1:8055 (/health and POST /mcp)
python run_mcp_server.py --http --host 127.0.0.1 --port 8055
```

### Verification & Testing
```powershell
# Run V2.9.1 AI Copilot, 32-Capability Registry, DAO Intelligence & MCP Server Suites (39 Passing)
pytest tests/core/test_capability_registry.py tests/gateway/test_pikachu_mcp.py `
       tests/core/test_copilot_dao_intelligence.py tests/dash_app/test_copilot_page_interaction.py `
       tests/dash_app/test_copilot_widget.py tests/data_access/test_canonical_positioning_research_dao.py -v --tb=short

# Run V2.8.0 Four-Pillar Wishlist + Error-Log Hygiene Suites (100+ Passing)
pytest tests/unit/test_factor_basket_lab.py tests/unit/test_macro_lead_lag_signal_factory.py `
       tests/unit/test_cta_multi_dealer_reversals.py tests/unit/test_rag_information_capture.py `
       tests/unit/test_cta_ubs_spec.py tests/unit/test_fx_options_scanner_viz.py `
       tests/unit/test_error_log_hygiene.py tests/data_access/test_public_market_cooldown.py -q

# Run Full Non-Playwright Suite (1,006 Passing in base + 8 Passing in antig = 1,014/1,014)
pytest tests src/tests --ignore=src/tests/test_tab_latency.py -q --tb=short
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/dash_app/test_ag_grid_component.py -q

# Run Platform Defect Elimination Gate (8/8 Passing, 60/60 tabs imported)
python verify_issues_eliminated.py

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


# Pikachu — Quant Analytics Project

## Project Overview
A quantitative analytics platform for macro trading, options pricing, and risk management. 
**Audit Status:** Architecturally remediated and institutional-grade compliant (V2.7.3 — 52-Route Institutional Fleet Certified, Zero-Mock Policy Compliant, Live-Data Integrity, FX Turns/CB-Step Ladder, Delta-Scaled SVI, Macro KPI Parity & Event Study Remediation Verified).

## Methodology & Standards
- **Institutional Audit Compliance**: Every component must pass 4 mandatory gates: Mathematical Precision, Economic Utility, Parametric Robustness, and Financial Sanity, evaluated against the 8-Expert Institutional Auditor Council standards.
- **Strict Zero-Mock / Synthetic Data Policy**: Strictly enforced across all 52 routes / 49 functional tabs and backend calculation engines. When DAO market data is unavailable or unpopulated, fallbacks must signal `DataStatus.UNAVAILABLE` or `DataStatus.DEGRADED` with an actionable alert warning; generating synthetic random walks (`np.random.normal`), unlabelled pseudo-random arrays (`RandomState(42)`), sine waves (`np.sin`), hardcoded mock positions, or static benchmark price dictionaries is strictly prohibited.
- **Live-Data Integrity, FX Turns/CB-Step Ladder, SVI Calibration & Event Study Remediation (V2.7.3)**:
  - **FX Forward Points Turns, Central Bank OIS Steps & Day-by-Day Ladder (`src/pricing/fx_forward_pricer.py`, `src/strategies/turn_detector.py`, `src/pricing/turn_predictor.py`)**: Implemented LSEG/academic turn-jump adjustments (month-end, quarter-end, year-end, local holiday turns), exact turn accrual-window boundary resolution & contemporaneous stripping evolution, front-end central bank meeting-date OIS step pricing, and a day-by-day FX points ladder explicitly flagging Turn and CB Meeting step dates.
  - **Unified Front-to-Back Rates Curve Engine (`src/pricing/rates/live_curve_loader.py`, `src/analytics/engines/rates_curve_engine.py`, `src/strategies/fwdscanner.py`, `src/pricing/ir_curves.py`)**: Consolidated `ForwardScanner`, `IRCurve`, and `/rates` / `/quantlib` onto one 3-tier `ON/1W–30Y` rates loader (`api_bloomberg.bdp` -> read-only canonical SQL `daily_prices` -> institutional baseline) with benchmark-aware day-count (`ACT/360` vs `ACT/365`) for USD SOFR (`SOFRRATE`/`USOSFR*`), HKD HIBOR (`HIHD*`+`HDSW*`), and CNH/CNY NDIRS (`CNRR007`+`CCSWNI*`).
  - **Startup Reliability & Canonical Store Hardening (`src/data/access/storage/mariadb.py`, `src/data/access/query.py`, `assets/execution_hud.js`)**: Hardened `_prepare_frame` and `_canonical_slice` against all-NULL price rows shadowing valid observations; changed `_read_rows` tie-break ordering from `dp.field` to `dp.{id_col}` so newer canonical `close_price` rows always supersede legacy `OHLC` rows; added 60s TTL caching to `sync_freshness.get_latest_market_date` and `home_tab.update_snapshot`; updated `execution_hud.js` to ignore background `dcc.Interval` polls.
  - **Test-Fixture DB Isolation & `/cfets` Basket Sanitization (`tests/conftest.py`, `src/analytics/engines/currency_basket_engine.py`)**: Patched `MariaDBMarketStore.publish_version` inside `mock_bloomberg_api` so non-SQLite connections never persist synthetic `100.0 ± 0.5` test rows into live MariaDB (purged 38,553 leaked rows across 67 poisoned `dataset_version`s); added defensive scale-jump outlier masking (`|ln(x / median)| > 0.40`) in `CurrencyBasketEngine.fetch_spot_rates`.
  - **Macro Monitor TIPS 10Y Real Yield KPI-to-Chart Parity (`src/dash_app/tabs/macro_monitor_tab.py`, `src/analytics/engines/macro_monitor_engine.py`)**: Bound `_build_real_yield_decomposition_widget` KPI cards directly to the latest live `hist_df` observation instead of calling `decompose_treasury_yield()` with empty defaults (`4.25% / 1.95% / 2.30%`); switched `_load_close_history` from `AccessPolicy.BACKTEST` to `AccessPolicy.ANALYSIS` and expanded calendar lookback (`int(days * 1.6) + 30`) for 180 trading days.
  - **Arbitrage-Free Delta-Scaled SVI Smile Calibration (`src/analytics/engines/fxvol_engine.py`, `src/dash_app/tabs/fxvol_tab.py`)**: Replaced fixed unscaled `k = ±0.06, ±0.12` and hardcoded `b = 0.5 * w_atm / sigma` with Black-Scholes delta-scaled log-moneyness ($k_\Delta = z_\Delta \sigma_{\text{ATM}}\sqrt{T}$), $\sigma = \max(0.015, 1.5 k_{25\text{D}})$, market `25D Butterfly` (`25B`) querying, and closed-form Raw SVI calibration enforcing Gatheral + Breeden-Litzenberger bounds; rendered smooth cubic spline smiles (`shape="spline", smoothing=1.1`).
  - **Event Study Analyzer Remediation (`src/backtest/event_study_engine.py`, `src/dash_app/tabs/event_study_tab.py`)**: Clamped `query_end` to `datetime.now().date()` to prevent future FOMC dates from triggering slow degraded provider fetches; forward-filled canonical FX carry series across trailing spot dates with an explicit warning; surfaced exact engine failure messages in the UI instead of generic `DataStatus.UNAVAILABLE` banners.
- **3-Track Audit Remediation & Critical Security Hardening (V2.7.2)**:
  - **QuantLib & Rates/FX Precision**: Standardized `ql.Settings.instance().evaluationDate` across all 9 pricing/backtest engines; fixed `BondPricingEngine` negative-time curve anchoring (`settlement_days=0`), `SwapPricingEngine` weekend IBOR fixings, `/rates-rv` canonical curve-key aliases & XCCY basis components, `/rates` IRS payer/receiver toggle, and `/quantlib` long-end tenors + DNT & Barrier Pricer sub-tab.
  - **Zero-Mock UI & Parametric Hardening**: Replaced static fallbacks and `1,000,000` mock volumes in `/signal-radar` and `DataAnalysisEngine`; fixed `/page-editor` string character-splitting & Sidebar Group resolution; enforced a 250 bps Gordon growth floor ($r - g \ge 2.5\%$) + validation alerts in `AIProfitabilityModel` / `/modelling`; bound `/equity` What-If sliders to active benchmark constituents; anchored `/korea-flows` KOSPI hedge targets via DAO with per-PID DuckDB lock fallback; restored `/backtest` Portfolio & DNT widgets and Sortino KPI.
  - **Critical Security Hardening (`ROADMAP.md` §1–5)**: Purged hardcoded credentials (`config/.env.example`, `src/strategies/Warrant_sql.py`), replaced `pickle.load` in `src/dash_app/tabs/equity_tab.py` with JSON/Parquet, parameterized SQL in `src/data/etf_flows.py` + regex identifier validation in `src/data/korea_flows/cache.py`, replaced builtin `eval()` with safe AST/operator parsers (`src/data/computed_registry.py`, `src/data/s_data_analysis.py`), and scoped the Windows `certifi` TLS fallback in `pikachu_dash.py` behind opt-in `PIKACHU_SSL_CERTIFI_FALLBACK` (`CERT_REQUIRED`).
- **Tier 0 Quantitative Engine Remediation & Hardening (V2.7.1)**:
  - **Garman-Kohlhagen FX Option Conventions (`src/pricing/ql_opt.py`)**: `ql_opt.solve_strike_for_delta` supports `'spot'`, `'forward'`, `'pa_spot'`, and `'pa_forward'` delta conventions with upper-branch bracketing for unimodal premium-adjusted calls; `ql_opt.calibrate_gk_smile` and `ql_opt.create_vol_curve(..., convention='gk_straddle')` compute exact Delta-Neutral Straddle (DNS) ATM strikes and Brent-calibrated market-strangle wing vols (`strangle_price_error < 1e-6`), alongside backward-compatible `'malz'`.
  - **Vol Surface Arbitrage & Dupire Diagnostics (`src/risk/vol_surface_fitting.py`)**: `check_surface_arbitrage` audits cross-tenor calendar arbitrage ($\Delta w(k, T) < 0$ at fixed log-moneyness) and per-slice butterfly arbitrage (undiscounted Black-76 call convexity $C''(K) < 0$ and Gatheral density $g(k) < 0$); `compute_local_vol_with_diagnostics` explicitly surfaces negative Dupire denominators and calendar variance fallbacks alongside the arbitrage report.
  - **3-State Gaussian HMM Regime Clustering & Transitions (`src/risk/cross_asset_vol.py`, `src/risk/regime_transition_detector.py`)**: `fit_gaussian_hmm` implements Rabiner-scaled Baum-Welch EM + log-space Viterbi decoding with canonical mean ordering (`Low < Normal < Crisis`), empirical stochastic transition matrix $A$, and posterior state probabilities; `detect_vol_regime(..., method='hmm')` and `compute_hmm_transition_metrics` wire next-step transition probabilities into `TransitionSnapshot` and `get_transition_history`.
  - **Live Vol-Regime & Funding-Stress Risk Overlay (`src/strategies/risk_overlays.py`)**: Replaced the stubbed `check_funding_stress()` with live `funding_stress_composite.get_latest_stress()` evaluation and added `evaluate_risk_overlay` combining inverse-vol sizing, funding-stress haircuts, and HMM vol-regime scaling (`Low: 1.0x`, `Normal: 0.85x`, `Crisis: 0.40x`) with explicit `data_status="UNAVAILABLE"` under Zero-Mock rules.
  - **True Cointegration / VECM Engine & OU Half-Life (`src/strategies/cross_fx_vecm.py`)**: Added discrete AR(1)/OU half-life (`estimate_ou_half_life`), `CrossFXCointegration.analyze_pair` (Engle-Granger ADF, Johansen trace test, rank-1 VECM error-correction `vecm_alpha`, hedge ratio, current z-score), optional `require_cointegration=True` gating on `generate_signal`, and universe-wide `scan_cointegrated_pairs`.
- **Strategic Upgrade Suite & Institutional Engines (V2.7.0)**:
  - **Institutional Portfolio Optimization (`/portfolio`, `/skfolio`)**: `src/analytics/engines/portfolio_optimizers.py` & `PortfolioEngine.generate_rebalance_trades` implement Ledoit-Wolf/OAS/EWMA shrinkage + spectral PSD floor (`1e-8`), Maillard ERC, Lopez de Prado HRP & NCO, exact Rockafellar-Uryasev Min-CVaR LP (HiGHS via `scipy.optimize.linprog`, with optional `skfolio` backend acceleration), Black-Litterman equilibrium prior + Idzorek confidence-calibrated posterior, and zero-mock `SidecarStore` Macro/RAG view extraction.
  - **Live LangGraph Multi-Agent Trading Debate (`/tagents`)**: `src/core/trading_agents_graph.py` implements a 5-node compiled `StateGraph` (`market_evidence -> analyst_team -> researcher_debate -> risk_overseer -> pm_decision`) grounded in live `UnifiedDAO` market history and `SidecarStore` research, with active→backup `llm_profiles` failover, transparent deterministic `"Quantitative Evidence Fallback (LLM Offline)"`, strict `ABSTAIN_DATA_UNAVAILABLE` on missing DAO data, and hard `research_only=True` / `can_execute_trade=False` guardrails.
  - **Institutional Backtest Validation, Walk-Forward, Sensitivity, Bootstrapping & HTML Tearsheet (`/backtest`)**: `src/backtest/validation.py`, `src/backtest/metrics.py`, `src/backtest/optimization.py`, `src/dash_app/components/backtest_robustness_panel.py`, and `src/dash_app/tabs/backtest_tab.py` provide `PurgedWalkForwardCV` / `PurgedWalkForwardAnalysis` (`expanding` & `rolling`) / `run_walk_forward_backtest`, `analyze_parameter_sensitivity` + Moore-neighbor Plateau Stability Score (`±40%` auto grid & vectorized/adapter sweeps), Politis-Romano `bootstrap_performance_ci` (`stationary`, `circular_block`, `iid` with `< 20` / zero-variance `DataStatus.UNAVAILABLE` guards & `PerformanceMetrics.compute_bootstrap_ci`), exact Bailey & Lopez de Prado (2014) PSR & DSR, Bailey et al. (2017) CSCV PBO, Alphalens-grade Spearman Rank IC / Quantile tearsheet (`compute_factor_tearsheet`), NumPy `VectorizedSweepEngine`, `/backtest` `"Walk-Forward, Sensitivity & Bootstrap"` tab, and 1-click offline HTML5 tearsheet export (`export_html_tearsheet`).
  - **Read-Only Local MCP Server & OpenBB-Pattern REST/OpenAPI 3.1 Gateway**: `src/gateway/` (`schemas.py`, `service.py`, `api_server.py`, `mcp_server.py`) and `run_gateway.py` expose 22 strictly read-only, zero-mock handlers across UnifiedDAO, QuantLib/FX Pricers (inc. `calibrate_gk_fx_smile`, `check_vol_surface_arbitrage`), FX/Rates/Tier-0 Scanners (inc. `detect_hmm_vol_regime`, `evaluate_risk_overlay`, `analyze_fx_cointegration`), and Research RAG over auto-selected FastAPI/Starlette/Flask REST (`/api/v1/...`, `/openapi.json`, `/docs`, `/mcp`) and JSON-RPC 2.0 MCP stdio (+ official `mcp.server.Server` binding).
  - **Paper/Live OMS Execution Bridge & Pre-Trade Risk Kill-Switches**: `src/core/oms_risk_guard.py`, `src/core/oms_adapters.py`, and `src/core/oms.py` implement `PreTradeRiskGuard` (notional, gross/net exposure, portfolio/incremental VaR, fat-finger price collar, rate limits, daily loss circuit breaker, emergency kill-switch with immutable audit log) guarding `PaperOMS`, `IBKROMS` (dual-authorized live-port lock blocking `7496`/`4001` unless `allow_live=True` and `PIKACHU_OMS_LIVE_ENABLED=1`), and `FIXOMS` (FIX 4.4 `35=D`/`35=F`/`35=8` with exact SOH/BodyLength/CheckSum framing).
  - **Per-Currency FX Forward Pip Scaling & Spot-Synchronized Basket Resolver**: `FXForwardPricer.pip_scale` / `pip_value` (`src/pricing/fx_forward_pricer.py`) enforces Bloomberg `FWD_SCALE` conventions (`1.0` for `KRW/IDR/TWD/PHP/CLP/COP/VND/ARS`, `100.0` for `JPY/THB/INR/HUF`, `1000.0` for `CZK`, `10000.0` for standard 4-decimal pairs), wired into `src/data/basket_manager.py` and the `/database` Generic Basket & Forward Editor (`Pip Value` column + live `daily_prices` swap points & scale-invariant re-anchoring).
- **Financial Workflow Remediation & Calculation Kernels (V2.6.0)**:
  - **Empirical Double No-Touch (DNT) Barrier Backtesting**: `DNTBarrierBacktester` (`src/backtest/dnt_barrier_backtester.py`) evaluates historical first-passage barrier breaches across user-defined corridors ($\pm 1.0\%$ to $\pm 2.5\%$) on High/Low or Close bars and compares against QuantLib `AnalyticDoubleBarrierEngine` fair probabilities to quantify systematic selling edge.
  - **QuantLib DNT Greeks & Barrier Pricing**: `price_dnt_option` in `src/pricing/ql_opt.py` uses continuous barrier monitoring via QuantLib digital spread with finite-difference Greeks (`delta`, `gamma`, `vega`, `theta`).
  - **Global Cross-Currency Basis Term Structure**: `compute_xccy_forward_basis_matrix` in `src/analytics/engines/rates_rv_scanner_engine.py` constructs $0\times 3\text{M}, 3\times 6\text{M}, 6\times 9\text{M}, 9\times 12\text{M}$ forward IRS vs FX implied curves, forward basis slope, and butterfly curvature across major FX pairs (`USDKRW`, `USDJPY`, `EURUSD`, `USDTWD`, `USDINR`).
  - **Central Bank FX Intervention Detector**: `detect_fx_intervention` in `src/analytics/engines/fxvol_engine.py` identifies intervention shocks using multi-metric threshold scoring ($Z_{\text{Vol}} > 2.5$, 1-day spot return $\le -1.5\%$, 5-day momentum $Z_{\text{Mom}} \le -2.0$) and 25D Risk Reversal skew inversions.
  - **Bilateral XVA & PFE Profiles**: `compute_xva_profile` in `src/risk/xva_engine.py` computes $EE(t)$, $PFE_{95}(t)$, $PFE_{99}(t)$, CVA, DVA, FVA across $T=0\dots 10\text{Y}$.
  - **Fat-Tailed Student-t Copula Simulation**: `src/risk/mc_portfolio_risk.py` supports heavy-tailed non-Gaussian portfolio return distributions ($\nu=5$) with custom weight aggregation and dollar ($) VaR/CVaR metrics.
  - **Multi-Asset Portfolio Simulation & 4-Way Taylor Attribution**: `PortfolioBacktester` (`src/backtest/portfolio_backtester.py`) simulates multi-asset books with automated FX rolls, constant maturity swaps, and decomposes total PnL into `Spot`, `Carry`, `Curve Shift`, `Roll`, and `Residual`.
  - **Multi-Asset DeMark Sequential/Combo Scanner**: `DeMarkEngine` (`src/analytics/engines/demark_engine.py`) monitors G10 FX, Gold, SPX, 10Y yields, and Crude Oil on Daily/Weekly resampled bars with exhaustion alerts.
- **Dual Storage Engine Dialect Neutrality**: Primary production uses MariaDB (`pikachu_v2`), with zero-config standalone fallback to SQLite (`data/db/market.db`). All staging table operations must remain dialect-neutral: use `id_col = "rowid" if dialect == "sqlite" else "id"`, execute automated schema provisioning (`_ensure_sqlite_tables`), and avoid hardcoded database qualifiers (e.g. `pikachu_v2.`) in temporary staging queries.
- **PyArrow Date Pushdown Filtering**: PyArrow dataset filters on `date32[day]` columns require Python `datetime.date` objects. Never pass date strings (`"2020-01-01"`) or pandas timestamps to `filters=[('trade_date', '>=', ...)]`, which triggers `ArrowNotImplementedError`.
- **Router Hot-Reload Safety & Performance**: Hot-module reloading inside `src/dash_app/router.py` must be strictly guarded behind `if os.environ.get("DASH_HOT_RELOAD") == "1":`. Unconditional reloading degrades warm route switching to multi-second delays; guarded caching delivers sub-millisecond ($<1\text{ms}$) navigation.
- **Controlled Concurrency & WSGI Protection**: The Waitress WSGI daemon on `http://127.0.0.1:8050/` is an externally managed, shared persistent service. Never run `pika restart`, `taskkill /IM python.exe`, or launch local webservers. Automated browser test harnesses must limit concurrency to $\le 2$ concurrent browser contexts, stagger interactive clicks by $\ge 500\text{ms}$, and enforce a 15s circuit-breaker.
- **Harness & Subprocess Safety (Anti-Freeze Guard)**:
  1. **Persistent Shell Safety & Tool Call Contracts**: In DSH, shell commands run via `pwsh`. Every `pwsh` tool invocation MUST strictly provide both required parameters:
     - `command`: exact PowerShell string to execute.
     - `description`: concise active-voice summary of the command.
     - Never pass hallucinated parameter names such as `code` or empty payloads `{}`. Prefer built-in `read`/`edit`/`write` tools for file inspections and modifications rather than ephemeral python patcher scripts.
  2. **Approval Policy Continuity**: Avoid toggling approval policies mid-turn. Launch or configure autonomous runs at session initialization to avoid stale payload replay and parameter desynchronization.
  3. **Persistent Shell Safety**: In DSH, `pwsh` runs synchronously inside a persistent PTY. Never launch GUI binaries (`chrome.exe`), dev servers, or blocking scripts directly via `&`. Always use `Start-Process -FilePath ... -ArgumentList ...` or query via HTTP (`curl.exe` or Python `requests`).
  4. **No Recursive Network Drive Scanning**: Never perform synchronous `Get-ChildItem -Recurse` or broad `glob` scans on network/SMB shares (`V:\...`, `\\192.168.8.113\...`). For SMB paths, target exact file paths, use non-recursive queries (`-Depth 1`), or run a detached Python script with an explicit timeout to avoid tool call timeouts (e.g. 30s timeout).
  5. **No Dynamic Skill Loading in PTC**: In `run_code`, NEVER call `tools.skill({ name: 'browser-skill' })` or similar dynamic skill injectors. All browser capabilities are already pre-loaded and must be called directly via `tools.mcp__chrome__*` or standard `mcp__chrome__*` tools.
  6. **Dashboard Queries**: Query the local dashboard (`http://localhost:8050/`) via direct HTTP requests (`curl.exe` or Python `requests`) rather than launching browser contexts.
- **Audit Tooling Recency Filter**: Browser audit aggregation tools must filter server logs by recency (`--recent-hours 24.0`) to prevent historic tracebacks from inflating current test run defect counts.
- **Session State Isolation**: Multi-analyst UI sessions must maintain isolated state. Never store client conversation history or tactical parameters in module-level global variables; all state must reside in client-scoped stores (e.g. `dcc.Store(storage_type='session')`).
- **Asynchronous Execution & Process-Level Task Isolation**: Heavy background operations (multi-year backtesting, universe-scale seasonality scans, rates RV scans, multi-asset PCA regressions) must run asynchronously via `TaskManager` on isolated worker processes (`multiprocessing.Process`) with instant OS-level PID kill capability (`psutil.Process(pid).kill()`) and disk result caching (`.dash_background_cache/jobs/`), allowing PMs to navigate tabs freely without state loss or worker thread starvation. Inactive tabs must defer on initial load via `prevent_initial_call=True`.
- **TDD (Test-Driven Development)**: Mandatory for all new development and remediation. Every bug fix must include a reproducing test case.
- **Path Portability**: All system paths must be project-relative using `PROJECT_ROOT` and `pathlib.Path`. Hardcoded OS-specific absolute paths are strictly prohibited.
- **Circuit Breaker Pattern**: Required for all DAO-layer data fetching to prevent cascading UI failures.
- **Centralized Ticker Registry**: All asset symbols must be resolved through `src/core/dao/registry.py`.
- **Governance & Freshness**: Automated calendar and SLA policy enforcement (`FeedSLAPolicy`, `evaluate_freshness`), dynamic database observation timestamps (`MAX(trade_date)`, `MAX(ingested_at)` from `pikachu_v2`), and real-time provenance tracking (`render_freshness_badge`). Governed ingestion routines include `run_wind_ingestion.py` (Option A Wind Terminal runner), `src/strategies/run_seasonality_ingestion.py` (seasonality briefing data mart cache), and `unified_dao.admin.refresh` across 7 registered dataset contracts. The 'Force Ingestion Sync' control employs dual-callback event wiring to simultaneously trigger background ingestion and re-render lineage metrics.
- **Systematic Observability**: Centralized logging via `loguru` with UI-integrated audit logs.
  - **Config**: `src/core/logging_setup.py` — configures loguru sinks (stderr + `outputs/system_audit.log` with 10 MB rotation) and installs an `InterceptHandler` that bridges all stdlib `logging` calls → loguru.  Also calls `logging.captureWarnings(True)` to route `warnings.warn()` into the same pipeline.
  - **Initialization**: Explicitly imported at startup in `pikachu_dash.py` (must remain an early import before any other module creates a stdlib logger).
  - **Viewing logs**: File at `outputs/system_audit.log`; Dashboard "System Audit & Compliance Logs" tab (`src/dash_app/tabs/system_logs_tab.py`) with auto-refresh, filtering, and KPI cards; stderr in development console.
  - **Convention**: Modules use `import logging; logger = logging.getLogger(__name__)` (stdlib pattern, routed through InterceptHandler).  Direct `from loguru import logger` is acceptable but not required.
- **Institutional Lifecycle Analytics**: Integrated 5-phase Fed lifecycle detection (Hiking, Terminal Rate Plateau, Pivot, Cutting, Neutral Plateau) for contextual signal filtering.
- **Universe-Scale Seasonality**: Implemented parallelized background scanning engine with cached Data Mart storage for full-database coverage.
- **Backtesting Robustness**: Added Institutional Quick-Start Templates, automated backtest error diagnostics, and parameter tooltips for enhanced usability.
- **Multi-Factor Scorecarding**: Institutional cross-asset scorecarding (Momentum, Carry, Economic Momentum) integrated via `UnifiedDAO`.
- **US NFP Nowcasting & Anti-Overfitting Validation Suite (`/nfp-nowcast`)**: Point-in-time FRED CSV ingestion (`src/data/macro_nfp_fetcher.py`, Parquet cache in `data/cache/macro/`, BLS 12th-day survey week and first-Friday calendar cutoffs), causal expanding-window standardization and 3-factor PCA (`src/analytics/engines/nfp_feature_engine.py`), dual-track `ElasticNetCV` / DFM / 3-sector (`PAYEMS = USGOOD + CES0800000001 + USGOVT`) engine with 80% empirical quantile intervals (`src/analytics/engines/nfp_predictor_engine.py`), Beveridge $V/U$ inflation-labor regime bridge (`src/analytics/engines/macro_inflation_nfp_bridge.py`), causal walk-forward Diebold-Mariano + direct MSE-loss CSCV PBO audit (`src/backtest/nfp_validation_engine.py`), and Dash tearsheet (`src/dash_app/tabs/nfp_nowcast_tab.py`).
- **Institutional Data Catalog & Multi-Source RAG**: Codified 25 institutional sources across 6 domains (MSF Institutional Architecture) with 14 fixed income microstructure feeds (TGA, STRIPS, auctions, COT, FR2004, TIC), zero-latency query routing (<5ms), and dual-verification Playwright assertions.
- **Dual-Tier AI Profile Resilience**: Real-time failover between `⭐ Active` primary and `🛡️ Backup` secondary AI engines with seamless mutual exclusion.
- **Persistent AI Copilot & In-App Navigation**: The embedded Pikachu AI Copilot (`src/dash_app/components/copilot_widget.py`) maintains multi-session conversation histories persisted to disk (`data/copilot_sessions/`) via `CopilotSessionManager`. It hydrates automatically on browser reload via `dcc.Store(id="copilot-active-session-id", storage_type="local")`. Internal Markdown links (e.g. `[Rates RV](/rates-rv)`) are intercepted client-side by `assets/copilot_nav.js` to trigger single-page route transitions without full page reloads or opening new browser tabs. Active viewport context (`url.pathname` and `master-ticker.value`) is resolved via `CopilotContextResolver` and injected into the ReAct agent prompt to ground conversational reasoning in the user's active view.

## Directory Structure
```
src/
  analytics/    # Domain calculation engines (inc. portfolio_optimizers, currency_basket, rates_rv_scanner, fxvol, demark)
  backtest/     # Consolidated backtesting engines (inc. validation DSR/PBO/IC/HTML tearsheet, DNT barrier, portfolio backtester)
  core/         # Bloomberg API, Gmail API, config, LiteLLM gateway, LLM profiles, LangGraph TradingAgents, OMS & PreTradeRiskGuard
  dash_app/     # Plotly Dash UI tabs, routes & components (52 routes / 49 functional tabs)
  dashboard/    # Streamlit dashboard & calculation engines
  data/         # Data fetching, storage, market data pipelines, Unified DAO, pip-scaled basket manager
  gateway/      # Local read-only MCP Server (JSON-RPC 2.0 / mcp SDK) & OpenBB-pattern REST/OpenAPI 3.1 API Gateway
  pricing/      # Options pricers, IR curves, FX carry, QuantLib engines (inc. DNT Greeks pricer, FXForwardPricer)
  rag/          # Institutional Research RAG, 25-source data catalog, sidecars, MTM blotter
  risk/         # Risk analytics, scenario pricing, positioning, XVA (inc. bilateral CVA/PFE profile, Student-t copula)
  strategies/   # Trading signals, macro frameworks (inc. signal scorecards, seasonality scanner, forward scanner)
  vision_quant/ # Multi-factor scoring engines
  dashboard/utils/ # Caching and performance utilities
config/         # Environment configs, LLM profiles, curve registry
data/market/    # Market data CSVs/Excel
docs/           # Standardized documentation suite (Diátaxis structure)
  01_product/   # PRD.md, ROADMAP.md
  02_architecture/ # SYSTEM_ARCHITECTURE.md, MASTER_SPECIFICATION.md, DATA_INGESTION.md
  03_methodologies/ # Mathematical models & research papers
  04_workflows/ # financial_workflows.md, operational_uat.md
  05_reference/ # API_CONTRACTS.md, ValuationResult_Interface.md
  06_runbooks/  # deployment.md, bloomberg-restart.md
  07_archive/   # Historical audit reports & walkthroughs
outputs/        # Charts, reports, backtest results, system logs
```

## Agent System (Pikachu Team & pstack Integration)
Specialized agents and pstack skills are configured across four operational pods (see `src/agents/AGENTS.md`):

| Pod | Role / Skill | Responsibility |
|-----|--------------|----------------|
| **Architecture & Design** | `architect`, `how`, `why`, `valuation-quant-consultant` | Type sketching, API contracts, QuantLib curve design |
| **Domain Implementation** | `poteto-agent`, `rates-rv-specialist`, `fx-vol-specialist`, `tdd` | Pricing engines, backtesters, TDD with real market data |
| **Adversarial Review** | `interrogate`, `quant-auditor`, `data-auditor`, `arena` | Adversarial stress testing, Zero-Mock enforcement |
| **Verification & UI** | `comment-sicko`, `unslop`, `playwright-ui-tester` | Deslopping code/prose, live browser automation on port 8050 |

### How to Invoke an Agent or pstack Skill
```python
# 1. Load an engineering skill or playbook
skill(name='architect')
skill(name='interrogate')
skill(name='unslop')

# 2. Delegate a scoped role through pstack_spawn
pstack_spawn(
    role='poteto-agent',
    description='Implement SOFR fly',
    prompt='...'
)

# 3. Coordinate durable teammates in Agent Teams
send_message(target='quant-auditor', message='...')
```

## Code Standards
- **DAO-First**: Always use `src.data.dao` for all data access. Never execute raw SQL or local data-reading logic.
- **Zero Mock / Synthetic Data**: Strictly enforced. Fallbacks must signal `DataStatus.UNAVAILABLE` with an alert; never generate random numbers (`np.random.normal`) or hardcode static prices/returns.
- **Defensive Numerics**: All ratio and pricing calculations must guard against zero-division (e.g. volume sums, option strikes, time-to-expiry) and sanitize user inputs before invoking C++ kernels.
- **Secrets Management**: No hardcoded credentials. Use `os.getenv` with `OLLAMA_API_KEY`, `USER_IDENTITY`, etc.
- **Logging**: Use `import logging; logger = logging.getLogger(__name__)` in all modules.  The `InterceptHandler` in `src/core/logging_setup.py` routes everything through loguru to the centralized audit log.  Never use `print(..., file=sys.stderr)` for error reporting — use `logger.error()`.  Do not call `logging.basicConfig()` in application modules; the centralized config handles it.
- **Testing**: All public functions require `pytest` coverage.
- **Max Function Length**: 50 lines.

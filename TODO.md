# Project TODO List

## Completed Institutional Upgrades: Track 4 — High Stability & Reliability Hardening (V2.7.2 — November 2026)
- [x] **§6 — Tab Error Boundary & 404 Resiliency (`src/dash_app/router.py`)**: Added missing `_render_error_boundary` call for missing layouts, styled 404 alert, and UNC launch path guard in `restart_modal.py`.
- [x] **§7 — Elimination of Bare `except:` Statements Across `src/`**: Removed all 15 bare `except:` statements across `fxvol_tab.py`, `rates_rv_scanner_tab.py`, `scenario_tab.py`, `variable_workshop_tab.py`, `vol_surface_fitting.py`, and `prediction_new*.py` (zero bare excepts remain in `src/`).
- [x] **§8 — Empty Data & Null Callback Guards**: Added defensive guards preventing crashes in `cfets_tab.py`, `vol_lab_tab.py`, `scenario_tab.py`, `kronos_tab.py`, and `ai_command_center_tab.py`.
- [x] **§9 — Prevent Initial Call on Heavy Computations**: Added `prevent_initial_call=True` on heavy button-driven calculations (`monte_carlo_tab.py`, `xva_tab.py`, `quantamental_tab.py`, `obsidian_tab.py`, `vol_lab_tab.py`, `backtest_tab.py`, `scenario_tab.py`).
- [x] **§10 — Session State Isolation**: Cleaned up class-level mutable state in `LLMState` (`llm_tab.py`), added thread lock synchronization and session stores in `AIState` (`ai_command_center_tab.py`).
- [x] **§11 — DuckDB Concurrency & Mutex Protection**: Added process/thread mutex lock + tempfile clone fallback in `src/core/trade_ideas_db.py` mirroring `src/data/korea_flows/cache.py`.
- [x] **§12 — Legacy Scripts & Undefined Globals Cleanup**: Fixed imports and global variable bindings in `src/data/precompute_dashboard.py` and `src/data/fx_basket.py`.
- [x] **TDD Verification**: Created `tests/core/test_stability_and_reliability_audit.py` (6/6 passed); combined verification suite: **92/92 passed** on Python 3.13.9 and **92/92 passed** on `antig` Python 3.10.20.

## Completed Institutional Upgrades: 3-Track Audit Remediation & Critical Security Hardening (V2.7.2 — November 2026)
- [x] **Track 1.1 — QuantLib Pricing & Bond Issuance Precision**: Fixed `evaluationDate` across 9 QuantLib modules, eliminated `BondPricingEngine` negative-time error (`settlement_days=0` & anchored `FlatForward`), populated weekend `Euribor6M`/IBOR fixings in `SwapPricingEngine`, added `annuity`/`engine` to `SwaptionPricer`, and added FX-adjusted USD DV01 overhang in `bond_issuance_tab.py` (`tests/pricing/test_bond_and_swap_quantlib_fixes.py`).
- [x] **Track 1.2 — Cluster C (`/rates-rv`, `/riskv`, `/quantlib`, `/rates`)**: Added canonical curve-key aliases in `RatesRVScannerEngine`, wired XCCY basis components in `rates_rv_scanner_tab.py`, added `/trade-idea-funnel` route alias, added `irs-pay-rec` payer/receiver selector in `rates_tab.py`, added `15Y/20Y/30Y` tenors in `ir_curves.py`, and mounted the DNT & Barrier Pricer sub-tab in `quantlib_tab.py` (`tests/dashboard/test_cluster_c_rates_and_quantlib_fixes.py`).
- [x] **Track 1.3 — Cluster F (`/signal-radar`, `/data-analysis`)**: Replaced static `fallback_signals` with batched `UnifiedDAO` blotter + conviction chart (`signals-radar-chart`) in `signal_radar_tab.py`; removed hardcoded `1,000,000` mock volume & `np.random.randn` from `DataAnalysisEngine` (`tests/dashboard/test_cluster_f_signal_radar_and_data_analysis_fixes.py`).
- [x] **Track 1.4 — Cluster E (`/page-editor`, `/modelling`, `/equity`, `/korea-flows`)**: Fixed string character-splitting & Sidebar Group resolution in `page_editor_tab.py`; enforced 250 bps Gordon growth spread floor + clamping warning banner in `AIProfitabilityModel`/`modelling_tab.py`; bound `/equity` What-If slider labels & baseline to active benchmark; anchored `/korea-flows` KOSPI hedge targets via DAO with per-PID DuckDB lock fallback (`tests/dashboard/test_cluster_e_equity_korea_modelling_page_editor_fixes.py`).
- [x] **Track 2.1 — Restored Pre-Existing Test Suites**: Fixed `tests/dashboard/test_router_51_routes.py`, `tests/dashboard/test_backtest_portfolio_and_dnt.py`, and `tests/dash_app/test_backtest_tab.py` (14/14 passing).
- [x] **Track 3.1 — Critical Security Hardening (`ROADMAP.md` §1–5)**: Sanitized `config/.env.example` & `src/strategies/Warrant_sql.py`, removed `pickle.load` in `src/dash_app/tabs/equity_tab.py`, parameterized SQL in `src/data/etf_flows.py` + identifier whitelist in `src/data/korea_flows/cache.py`, replaced `eval()` with safe AST/operator parsers in `src/data/computed_registry.py` & `src/data/s_data_analysis.py`, and scoped `certifi` TLS fallback in `pikachu_dash.py` (`tests/core/test_security_hardening_audit.py`).
- [x] **Dual-Environment Verification**: **85/85 passed** in both Python 3.13.9 and `antig` Python 3.10.20.

## Completed Institutional Upgrades: Tier 0 Quantitative Engine Remediation & DSH Cordis Plugin Suite (V2.7.1 — November 2026)
- [x] **P1 (#8) — Garman-Kohlhagen FX Option Conventions (`src/pricing/ql_opt.py`)**:
  - Extended `ql_opt.solve_strike_for_delta` with `delta_type` (`'spot'`, `'forward'`, `'pa_spot'`, `'pa_forward'`) and added `ql_opt.calibrate_gk_smile` / `create_vol_curve(..., convention='gk_straddle')` for exact DNS ATM strikes and Brent-calibrated market-strangle wing vols (`strangle_price_error < 1e-6`).
- [x] **P2 (#5) — Vol Surface Calendar & Butterfly Arbitrage Diagnostics (`src/risk/vol_surface_fitting.py`)**:
  - Added `check_surface_arbitrage` (cross-tenor total-variance calendar checks + Black-76 call convexity & Gatheral $g(k)$ butterfly checks) and `compute_local_vol_with_diagnostics`.
- [x] **P3 (#14) — Live Vol-Regime & Funding-Stress Risk Overlay (`src/strategies/risk_overlays.py`)**:
  - Replaced stubbed `check_funding_stress()` with live `funding_stress_composite.get_latest_stress()` and added `evaluate_risk_overlay` with HMM regime scaling and Zero-Mock `data_status="UNAVAILABLE"` reporting.
- [x] **P4 (#28) — Real 3-State Gaussian HMM & Regime Transition Matrix (`src/risk/cross_asset_vol.py`, `src/risk/regime_transition_detector.py`)**:
  - Implemented `fit_gaussian_hmm` (Rabiner-scaled Baum-Welch EM + Viterbi decoding), upgraded `detect_vol_regime(..., method='hmm')`, and wired `compute_hmm_transition_metrics` into `TransitionSnapshot` and `get_transition_history`.
- [x] **P5 (#11) — True Cointegration / VECM Engine & OU Half-Life (`src/strategies/cross_fx_vecm.py`)**:
  - Added `estimate_ou_half_life`, `CrossFXCointegration.analyze_pair` (Engle-Granger ADF, Johansen trace, rank-1 VECM `vecm_alpha`), optional `require_cointegration=True` gating, and `scan_cointegrated_pairs`.
- [x] **Tier 0 Gateway & MCP Tool Exposure (`src/gateway/`)**:
  - Wired all 5 Tier 0 V2.7.1 engines (`calibrate_gk_fx_smile`, `check_vol_surface_arbitrage`, `detect_hmm_vol_regime`, `evaluate_risk_overlay`, `analyze_fx_cointegration`) into `src/gateway/` (expanding the read-only OpenAPI 3.1 REST & MCP Server to **22 tools / 26 routes / 3 resources**; `tests/gateway/test_tier0_gateway_tools.py` + Gateway + Tier 0: 45/45 Py3.13 & 47/47 Py3.10 passed).
- [x] **Verification**: `pytest src/tests/test_tier0_remediation.py` + regression suites — **38/38 passed**; DSH Cordis plugins (`pikachu-guardrails`, `pikachu-ops`, `pikachu-quant-preview`) — **14/14 Node tests passed**.

## Completed Institutional Upgrades: 5-Priority Strategic Quant Upgrade Roadmap & FX Forward Pip-Scaling Fix (V2.7.0 — November 2026)
- [x] **Priority 1 — Institutional Portfolio Optimization (`/portfolio` & `/skfolio`)**:
  - Created `src/analytics/engines/portfolio_optimizers.py` implementing Ledoit-Wolf / OAS / EWMA covariance shrinkage with spectral PSD floor (`1e-8`), Maillard strictly convex **ERC**, Lopez de Prado **HRP** and **NCO**, exact Rockafellar-Uryasev **Min-CVaR LP** (HiGHS via `scipy.optimize.linprog`, plus optional `skfolio` backend acceleration), **Black-Litterman** equilibrium prior + Idzorek confidence-calibrated posterior, and zero-mock `SidecarStore` Macro/RAG view extraction (`extract_macro_rag_views`).
  - Wired all 6 optimizers into `PortfolioEngine.generate_rebalance_trades` (`src/analytics/engines/portfolio_engine.py`) and upgraded `src/dash_app/tabs/portfolio_tab.py` (`/skfolio` auto-selects `tab-opt`, covariance selector, BL views textarea, `Load Macro/RAG Views` toggle, Euler risk-contribution chart, and Zero-Mock `DataStatus.UNAVAILABLE` alerts replacing hardcoded `_benchmark_positions`).
- [x] **Priority 2 — Live LangGraph Multi-Agent Trading Debate (`/tagents`)**:
  - Created `src/core/trading_agents_graph.py` implementing a compiled 5-node LangGraph `StateGraph` (`market_evidence -> analyst_team -> researcher_debate -> risk_overseer -> pm_decision`) grounded in live `UnifiedDAO` market history and `SidecarStore` research, with strict `ABSTAIN_DATA_UNAVAILABLE` on missing DAO data, active→backup `llm_profiles` failover, transparent `"Quantitative Evidence Fallback (LLM Offline)"`, and hard `research_only=True` / `can_execute_trade=False` guardrails.
  - Bridged `run_multi_agent_debate` into `src/core/agentic_workflow.py` and purged all static NVDA / RSI 68.5 / P/E 72x / +120% YoY mocks from `src/dash_app/tabs/tagents_tab.py`.
- [x] **Priority 3 — Institutional Backtest Validation, Factor Diagnostics & 1-Click HTML Tearsheets (`/backtest`)**:
  - Created `src/backtest/validation.py` implementing `PurgedWalkForwardCV`, exact Bailey & Lopez de Prado (2014) **PSR/DSR**, Bailey et al. (2017) **CSCV PBO**, Alphalens-grade **Factor Diagnostics** (`compute_factor_tearsheet`), NumPy `VectorizedSweepEngine`, and standalone offline HTML5 `export_html_tearsheet`.
  - Wired into `src/backtest/metrics.py`, `src/backtest/optimization.py` (`PurgedWalkForwardAnalysis`, `VectorizedGridSearch`), and `src/dash_app/tabs/backtest_tab.py` (Overfitting Guard card + 1-click `dcc.Download` HTML export).
- [x] **Priority 4 — Local Read-Only MCP Server & OpenBB-Pattern REST/OpenAPI 3.1 Gateway**:
  - Created `src/gateway/` (`schemas.py`, `service.py`, `api_server.py`, `mcp_server.py`) and `run_gateway.py` exposing 17 read-only, zero-mock handlers across UnifiedDAO, QuantLib/FX Pricers, FX/Rates Scanners, and Research RAG over auto-selected `FastAPI -> Starlette -> Flask` REST + OpenAPI 3.1.0 and JSON-RPC 2.0 MCP stdio (+ official `mcp` SDK & 3 MCP resources).
- [x] **Priority 5 — Paper/Live OMS Execution Bridge & Pre-Trade Risk Kill-Switches**:
  - Created `src/core/oms_risk_guard.py` (`PreTradeRiskGuard` with notional, gross/net exposure, VaR, fat-finger collar, rate limit, daily loss breaker, and emergency kill-switch) and `src/core/oms_adapters.py` (`PaperOMS`, `IBKROMS` with dual-authorized live-port lock, FIX 4.4 `FIXOMS`), wired into `get_oms(backend=...)` in `src/core/oms.py`.
- [x] **FX Forward Pip-Scaling & Spot-Synchronized Basket Resolver (`/database`)**:
  - Expanded `FXForwardPricer.pip_scale` / `pip_value` (`src/pricing/fx_forward_pricer.py`) across Bloomberg `FWD_SCALE` conventions (`1.0`/`100.0`/`1000.0`/`10000.0`), wired live swap points & scale-invariant re-anchoring in `src/data/basket_manager.py`, and exposed the `Pip Value` column in `src/dash_app/tabs/database_tab.py` (31/31 tests passing).
- [x] **Dual-Environment Automated Verification (V2.7.0)**:
  - Python 3.13.9: **128/128 passed**; `antig` Python 3.10.20: **130/130 passed**; live MCP stdio handshake & all 4 upgraded Dash routes verified `200 OK`.

## Completed Institutional Upgrades: Financial Workflow Remediation, Multi-Asset Backtesting, XCCY Basis & Exotic Barriers (V2.6.0 — October 2026 Audit)
- [x] **P1: Multi-Asset Portfolio Historical Simulation with Auto-Roll & 4-Way Taylor Attribution (Workflows 5.1 & 5.2)**:
  - Wired `PortfolioBacktester` into `/backtest` (`src/dash_app/tabs/backtest_tab.py`, `#pb-run-btn`) supporting multi-asset trades across FX Outrights (`USDCNH Curncy` auto-roll), Interest Rate Swaps (`USOSFR10 Curncy` constant-maturity), and Options (`SPX Index` 5800 Call).
  - Fixed runtime `NameError` in `portfolio_backtester.py:345` on FX leg interpolation.
  - Implemented 4-way Taylor series PnL attribution stacked bar chart decomposing returns into `Spot`, `Carry`, `Curve Shift`, `Roll`, and `Residual`.
  - Added Portfolio Performance Summary KPI cards (Total PnL $, Ann Return %, Sharpe, Max DD %) and Monthly PnL Heatmap.
- [x] **P1: Empirical AUD/NZD Double No-Touch (DNT) Barrier Historical Backtester (Workflow 5.3)**:
  - Created `src/backtest/dnt_barrier_backtester.py` implementing `DNTBarrierBacktester` with rolling first-passage breach simulation ($\tau_{\text{lower}}, \tau_{\text{upper}}, \tau_{\text{KO}}$ on High/Low or Close bars across $\pm 1.0\%$ to $\pm 2.5\%$ corridors).
  - Integrated QuantLib `ql.AnalyticDoubleBarrierEngine` fair value pricing and systematic selling edge calculation (`survival_rate_pct - ql_implied_fair_pct`).
  - Wired interactive DNT Workbench into `/backtest` (`#dnt-backtest-btn`) with empirical survival vs knockout matrix table, knockout day histogram, and tunnel corridor trajectory chart.
- [x] **P1: Global Cross-Currency Basis Term Structure & Arbitrage Matrix ($0\times 3\text{M}\dots 9\times 12\text{M}$) (Workflow 4.5)**:
  - Implemented `compute_xccy_forward_basis_matrix` in `src/analytics/engines/rates_rv_scanner_engine.py` across `USDKRW`, `USDJPY`, `EURUSD`, `USDTWD`, `USDINR`.
  - Computes 4 consecutive 3-month forward quarters ($0\times 3\text{M}, 3\times 6\text{M}, 6\times 9\text{M}, 9\times 12\text{M}$) using local day counts, IRS vs FX implied yields, basis slope ($9\times 12\text{M} - 0\times 3\text{M}$), and butterfly curvature.
  - Wired live interactive UI into `/rates-rv` (`#rrv-xccy-btn`) with IRS vs FX Implied forward curve chart and 4-bar basis spectrum bar chart.
- [x] **P1: QuantLib Double No-Touch (DNT) Greeks Pricer & Asian NDF Extension (Workflows 4.1, 4.3 & 8.9)**:
  - Implemented `price_dnt_option` in `src/pricing/ql_opt.py` using QuantLib `ql.DoubleBarrierOption` and `ql.AnalyticDoubleBarrierEngine` digital spread with finite-difference Greeks (`delta`, `gamma`, `vega`, `theta`).
  - Added DNT, Up & Out Call, and Down & Out Put with lower/upper barrier inputs in `/quantlib` (`Options Pricer` subtab) and `/fxvol`.
  - Extended Asian NDF coverage with `USDPHP` and `USDMYR` in `ForwardScanner` (`src/strategies/fwdscanner.py`).
  - Refactored `CIPBasisMonitor` to query currency-specific swap/policy rates per currency instead of USD SOFR.
- [x] **P1: Central Bank FX Intervention & 25D Risk Reversal Skew Shock Detector (Workflow 1.2)**:
  - Implemented `detect_fx_intervention` in `src/analytics/engines/fxvol_engine.py` scoring multi-metric market shocks ($Z_{\text{Vol}} > 2.5$, 1-day drop $\le -1.5\%$, 5-day momentum $Z_{\text{Mom}} \le -2.0$).
  - Wired Intervention Candidate Table and ATM Vol vs 25D RR Skew Inversion Chart into `/fxvol` (`#fxv-intervention-btn`).
- [x] **P1: Bilateral XVA Term Structure & Potential Future Exposure (PFE) Horizon Profile (Workflow 6.3)**:
  - Implemented `compute_xva_profile` in `src/risk/xva_engine.py` calculating Expected Exposure $EE(t)$, $PFE_{95}(t)$, $PFE_{99}(t)$ across $T=0\dots 10\text{Y}$.
  - Added 3rd sub-tab `CVA & PFE Profile` in `/xva` with counterparty CDS spread and recovery inputs, CVA/DVA/FVA KPIs, and interactive exposure diffusion curve.
- [x] **P1: Fat-Tailed Student-t Copula Simulation & Dollar VaR/CVaR (Workflow 6.2)**:
  - Extended `src/risk/mc_portfolio_risk.py` with `method='student_t'` ($\nu=5$ degrees of freedom) and portfolio weighting.
  - Added `Student-t Copula (Fat-Tailed)` option, `10 Days` horizon mark, and dollar ($) VaR/CVaR KPIs in `/monte-carlo`.
- [x] **P1: Multi-Asset DeMark Sequential/Combo & Zero-Mock Enforcement (Workflows 1.1, 3.1, 3.2, 3.3, 8.10)**:
  - Extended `DeMarkEngine` to multi-asset universe (`XAUUSD`, `SPX`, `USGG10YR`, `CL1`) with Daily/Weekly resampling and unified exhaustion summary table in `/demark`.
  - Purged silent synthetic fallbacks (`RandomState(42)`, `np.sin`) in favor of strict `DataStatus.UNAVAILABLE` / `DataStatus.DEGRADED` alerts.
  - Extended `TaylorRuleEngine` to all 7 policy variants (`classic`, `modified`, `balanced`, `inertial`, `forward_looking`, `open_economy`, `asymmetric`) + Eurozone `EZ`.
  - Added Pay/Receive Fixed selector in `/rates` Vanilla IRS pricer.
  - Replaced hardcoded SORA KPI strings with dynamic curve-calculated values and wired preset selector in `/singapore-rates`.
  - Fixed `EventStudyEngine._unified_dao` reference and wired symmetric $[T-X, T+Y]$ pre/post fan trajectory charts in `/event-study`.
- [x] **P0: Automated Verification Suite (113/113 Passed)**:
  - Full automated pytest suite passing across all 4 workstreams with 0 failures or warnings:
    - Workstream A (Backtesting & DNT): 24/24 tests passed
    - Workstream B (Rates, XCCY Basis & Taylor): 30/30 tests passed
    - Workstream C (QuantLib, FX Intervention & NDF): 39/39 tests passed
    - Workstream D (Risk, XVA, Monte Carlo & Macro): 20/20 tests passed

## Completed Institutional Upgrades: Authenticated Research Harvester Fleet, Watchlist Editor & Human-Like Pacing (V2.5.0 — October 2026 Audit)
- [x] **P0: Authenticated Multi-Dealer Research Harvester Fleet (JPMM, Citi Velocity, GS Marquee)**:
  - Implemented polymorphic crawler fleet (`BasePortalHarvester`, `JPMMHarvester`, `CitiVelocityHarvester`, `GSMarqueeHarvester`) in `src/rag/ingestion/harvesters/` with browser channel priority (Chrome primary, Edge fallback) and secure session bootstrap via `PortalAuthManager`.
  - Added session state isolation in `config/browser_state/*.json` (git-ignored) with automatic expiry checks and cookie lifetime hygiene filtering out tracking cookies.
- [x] **P0: Configurable Dealer Rules Engine & Deduplication Manifest Store**:
  - Implemented `HarvesterRulesEngine` in `src/rag/ingestion/rules_engine.py` reading declarative institutional filtering policies from `config/harvester_rules.yaml` (authors, keywords, categories, asset classes).
  - Implemented high-performance DuckDB-backed `ManifestStore` in `src/rag/ingestion/manifest_store.py` (`data/research_manifest/manifest.duckdb`) providing duplicate prevention via external report ID and content SHA-256 hash.
- [x] **P0: Human-Like Randomized Download Pacing**:
  - Implemented human-like randomized sleep delay (`random.uniform(min_sec, max_sec)`) between batch downloads in `HarvestManager` (`src/rag/ingestion/harvest_manager.py`), defaulting to 20s–120s with full YAML/UI customizability.
  - Telemetry logs explicit `PACING_WAIT` audit events capturing sleep duration, document index, and portal metadata.
- [x] **P1: Card Inline Pacing Controls & Interactive Watchlist Modal Editor in Dash UI**:
  - Added Subtab 7 (`📡 Research Harvester Fleet`) in `src/dash_app/tabs/research_rag_tab.py` with portal health indicators, 1-click interactive login bootstrap buttons (Chrome & Edge), live waterfall execution tracer with elapsed timing per child span, recent downloads manifest blotter, and external source audit console with JSON inspect modal.
  - Upgraded dealer portal cards with inline min/max pacing numeric inputs (`#card-pacing-min-{pid}`, `#card-pacing-max-{pid}`) and instant save buttons (`#btn-save-card-pacing-{pid}`).
  - Added comprehensive interactive Watchlist Modal Editor (`#harvester-rules-modal`) with removable pill badges (`dcc.Dropdown(multi=True)`) and inline input adders (`+ Add Author / Keyword / Category`) for real-time config updates via `HarvesterRulesEngine.save_portal_config()`.
- [x] **P0: Full Automated & E2E Playwright Verification Suite**:
  - 71/71 automated unit & integration tests passing in `tests/rag/` with 0 failures or warnings.
  - Playwright browser E2E test `tests/rag/verify_harvester_ui.py` verified Subtab 7 mounting, card inline pacing inputs, inline save callbacks, modal opening/closing, pill badging, execution waterfall with 6 child spans, manifest blotter, audit console JSON modal, and 0 `.dash-fe-error`. Screenshot saved to `harvester_fleet_ui.png`.

## Completed Institutional Upgrades: Persistent Multi-Session, Context-Aware & In-App Interactive Copilot (V2.4.0 — October 2026 Audit)
- [x] **P0: Copilot Session Persistence Across Browser Reloads**:
  - Implemented `CopilotSessionManager` in `src/core/copilot_session_manager.py` providing atomic file writes to `data/copilot_sessions/{id}.json` with automated title derivation from initial prompts, timestamps, and master index (`index.json`).
  - Added `dcc.Store(id="copilot-active-session-id", storage_type="local")` and hydration callback (`hydrate_or_switch_session`) in `src/dash_app/components/copilot_widget.py`, restoring active conversations directly from disk on page refresh.
- [x] **P0: In-App Single-Page Link Navigation Interceptor**:
  - Created client-side interceptor `assets/copilot_nav.js` to catch clicks on internal links (`href.startsWith('/')`) in chat.
  - Intercepts link clicks and triggers single-page transitions via `window.dash_clientside.set_props('url', { pathname: href })` or `history.pushState`, preventing browser reloads or duplicate browser tabs.
- [x] **P1: Viewport Context Grounding ("See What the User Sees")**:
  - Implemented `CopilotContextResolver` in `src/core/copilot_context.py` mapping all 51 dashboard routes.
  - Automatically extracts `url.pathname` and `master-ticker.value` and injects structured system instructions (`### CURRENT USER VIEWPORT CONTEXT`) into `run_copilot` to ground conversational reasoning in the active view.
- [x] **P1: Multi-Session Drawer UI**:
  - Added `+ New Chat` button (`#copilot-new-chat-btn`), collapsible past sessions panel (`#copilot-history-collapse`), active selection indicators, and individual delete buttons.
- [x] **P0: End-to-End Playwright Browser Verification Suite**:
  - Built and verified `scripts/verify_copilot_persistence.py` running an authentic 15-step browser verification sequence against the live server on port 8050 with 100% pass rate.

## Completed Institutional Upgrades: QuantLib Core Rates Engine Migration (V2.3.0 — October 2026 Audit)
- [x] **P0: QuantLib Native Engine Migration for Rates and Fixed Income**:
  - Enforced institutional standard: all rates and fixed income valuation engines (with the explicit user-authorized exception of `SingaporeRatesEngine`) migrated to native QuantLib C++ pricing kernels.
  - Subclassed `BaseQuantLibEngine` in `src/analytics/engines/base_ql_engine.py` enforcing `required_fields`, parameter completeness verification, and strict Zero-Mock compliance.
  - Implemented multi-curve Vanilla IRS pricing in `SwapPricingEngine` (`src/analytics/engines/swap_pricing_engine.py`) with decoupled CSA/OIS discounting (`ql.YieldTermStructureHandle`) vs. floating index forecasting curves (`ql.Sofr`, `ql.Euribor6M`), exact par rate convergence, and 8-pillar Key Rate / Bucket DV01 sensitivities (1Y–30Y).
  - Wired high-level `SwapPricer.price_vanilla_swap` (`src/pricing/swap_pricer.py`) to delegate directly to `SwapPricingEngine`.
  - Implemented European Swaption pricing in `SwaptionPricingEngine` (`src/analytics/engines/swaption_pricing_engine.py`) and wired `SwaptionPricer.price_swaption` (`src/pricing/swaption_pricer.py`) to compute Bachelier normal vol premium, true underlying swap annuity (PVR01), and analytical Vega via `ql.Swaption` and `ql.BachelierSwaptionEngine`.
  - Refactored Bond RV Z-spread in `BondRVEngine.compute_z_spread` (`src/pricing/bond_rv.py`) to construct a `ql.ZeroCurve` and solve exact semi-annual compounding spreads via `ql.CashFlows.zSpread`.
  - Integrated full automated test suite `tests/pricing/test_quantlib_rates_suite.py` passing 5/5 institutional validation gates.

## Completed Institutional Upgrades & 51-Route Fleet Certification (V2.2.0 — October 2026 Audit)
- [x] **P0: 51-Route Institutional Fleet Certification & Zero-Mock Policy Compliance**:
  - Full authentic Playwright browser automation audit across all 51 routes / 48 functional tabs under the 8-Expert Institutional Auditor Council standards.
  - Achieved 100% Council approval (51/51 PASSED), 0 Dash fatal error modals (`.dash-fe-error`), 0 unhandled console errors, and 0 uncaught Python callback exceptions.
  - Validated 240 interactive Plotly charts, 88 financial data tables, and 4,541 populated numerical cells.
- [x] **P0: Dual Storage Engine Architecture & Dialect Neutrality (`src/data/access/storage/mariadb.py`)**:
  - Resolved MariaDB vs SQLite dialect divergence: dynamic `id_col = "rowid" if dialect == "sqlite" else "id"`, schema auto-provisioning (`_ensure_sqlite_tables`), and portable temporary staging table DDL.
  - Verified 16/16 tests passing in `tests/data/dao/test_storage.py` and 7/7 in `tests/dashboard/test_dao_remediation_regression.py`.
- [x] **P1: Economics & Macro Monitor Board Latency Rectification (`/macro-monitor`)**:
  - Traced and resolved ~30s synchronous cold load: replaced remote vendor timeouts with `AccessPolicy.BACKTEST`, sequential PyArrow pushdown partition scanning on `date32[day]`, in-memory cache arrays, and zero-latency pre-rendered layout mounts.
  - Verified 14/14 cold load latency benchmarks passing in `tests/dash_app/test_route_cold_load.py` with `/macro-monitor` dropping to $<1\text{s}$.
- [x] **P1: Dynamic Sub-Millisecond Routing & Pre-rendered State Mounts**:
  - Guarded module hot-reloading in `src/dash_app/router.py` with `DASH_HOT_RELOAD` environment flag, reducing warm route transitions to $<1\text{ms}$.
  - Added pre-rendered default layout mounts (`prevent_initial_call=True`) across Tier 1-3 tabs (`/rates-rv`, `/fxvol`, `/cfets`, `/vol-lab`, `/kronos`, `/portfolio`, `/ai-command`).
- [x] **P2: Audit Tooling Hardening & Recency Filtering**:
  - Added `--recent-hours 24.0` filter to `scripts/audit_browser/aggregate_audit.py` and isolated per-route tracebacks in `scripts/audit_browser/run_route_audit.py` to prevent stale historical log leakage.

## Completed Institutional Upgrades & Valuation / Live Bloomberg Verification (October 2026)
- [x] **P0: MSF Institutional Data Catalog & Multi-Source RAG Integration**:
  - Decoded and integrated all 25 institutional sources across 6 domains (`Macro & Central Banks`, `Rates & Curves`, `Flows & Microstructure`, `Corporate Disclosures`, `Dealer Research`, `News & Events`) into `src/rag/catalog/institutional_catalog.py` and `src/rag/schemas/data_catalog.py`.
  - Implemented 14-feed Fixed Income Microstructure Suite in Flows API (TGA cash/fiscal flows, Fed Z.1 demand, MSPD Table 5 STRIPS, JPM auction tails & dealer splits, bill spreads, buybacks, central bank balance sheets, CFTC COT/TFF futures positioning, CIP FX hedge carry, JPM/TRACE liquidity dispersion, money markets, Primary Dealer FR2004 inventory, TIC foreign holdings).
  - Integrated zero-latency (<5ms) multi-source intent routing into `QueryPlanner.plan_query` matching quantitative and flow feeds alongside research notes.
  - Added 6th tab `🏛️ Institutional Data Catalog` in `src/dash_app/tabs/research_rag_tab.py` with dynamic domain filtering, instant search, responsive cards, and automated quantitative feed suggestions in the RAG search view.
  - Completed Dual-Verification: 27/27 automated unit tests passing in `tests/rag/` and verified in live Edge browser via Playwright with 0 `.dash-fe-error` modals.
- [x] **P0: Cross-Currency & Rates Valuation Engines Audit & Verification**:
  - Full audit of 9 valuation engines in `src/pricing/` (`ql_opt`, `ir_curves`, `swaption_pricer`, `mc_options_pricer`, `mc_fx_forward`, `bond_rv`, `inflation_engine`, `rates/rolldown_matrix`, `variance_swap`).
  - Verified live analytical pricing outputs (QuantLib options, Bachelier swaption normal vol, ZCIS breakevens, DV01 risk extraction, ASW/Z-spreads, rolldown carry metrics).
  - Confirmed Zero-Mock policy compliance across all pricing stubs.
- [x] **P1: Asian & G7 Sovereign Curves, Swaps & FX Live Bloomberg Audit**:
  - Validated canonical Bloomberg tickers with live BAPI connection across G7 and Asian markets:
    - G7 Government Curves: US (`USGG`), Germany (`GTDEM`), Japan (`GJGB`), UK (`GUKG`), Australia (`GACGB`), Canada (`GCAN`).
    - Asian Markets: Korea (`KWSWOF` Onshore IRS, `KWSWNI` Offshore NDIRS, `KWN+1M-12M` NDF outrights, `KWCDC Index`), Taiwan (`NTN+1M-12M`, `TAIBOR3M`), Hong Kong (`HKSO`, `HD+1M-12M`, `HIHD03M`), China (`CFETS`, `CCN+1M-12M`, `SHIBOR3M`), Singapore (`SDSOFR`, `SIBOR3M`).
  - Added institutional canonical mapping aliases to `src/data/access/reference.py` for automated curve lineage tracing.
  - Formulated and documented generalized Workflow 4.5 ("Cross-Currency Basis & FX-IRS Term Structure") in `fin_workflow.md`.

## Completed Institutional Upgrades & 38-Defect Remediation (October 2026 Institutional Audit)
- [x] **P0: Financial Sanity & No-Arbitrage Violations**:
  - Enforced Gatheral (2004) no-arbitrage boundary conditions ($b \ge 0$, min total variance $\ge 0$, slope wing bounds $b(1+|\rho|) \le 2$, and no butterfly arbitrage $4b\sigma \le 1+|\rho|$) in `src/risk/vol_surface_fitting.py` (`fit_svi`) and `/fxvol` Vol Monitor.
  - Remediated Euler marginal VaR decomposition in `src/analytics/engines/portfolio_engine.py`: applied eigenvalue clipping on covariance matrix to guarantee positive semi-definiteness and non-negative Marginal Risk Contributions (MRC $\ge 0$) for long positions.
- [x] **P1: Institutional Benchmark Alignment**:
  - Remediated 2s5s10s butterfly spread weighting in `src/pricing/rates/butterfly_engine.py`: replaced linear tenor fractions with modified duration weights $w_{\text{wing}} = D_{\text{body}} / (2 D_{\text{wing}})$, bringing spreads into exact alignment with QuantLib/ISDA benchmarks.
  - Remediated Vanilla IRS DV01 in `src/pricing/swap_pricer.py`: replaced undiscounted nominal calculation with ISDA semi-annual discounted annuity formula $A = \sum_{i=1}^{2M} \frac{0.5}{(1 + y/2)^i}$, fixing the $84,210 to benchmark $86,450 10Y $100M discrepancy.
  - Reconciled Korea foreign cumulative cash buying in `src/data/korea_flows/chart.py` with official KRX daily clearing bulletin data.
  - Re-calibrated Macro Monitor regime classification thresholds with Core PCE and growth releases in `src/analytics/engines/macro_monitor_engine.py`.
- [x] **P2: Usability, Factor Attribution & Visual Mount Completeness**:
  - Added Fama-French multi-factor beta decomposition table (`|Beta| <= 0.02` neutrality gate, Alpha, Mkt-RF, SMB, HML, $R^2$), Max Drawdown Duration (days), and Annualized Turnover % in `src/dash_app/tabs/backtest_tab.py`.
  - Added canonical commodity strip ticker resolution and dynamic `asof_date` freshness badge in `src/pricing/futures_curve.py` and `src/dash_app/tabs/commodity_tab.py`.
  - Resolved empty initial view states across all 30 previously unrendered tabs (`/rates`, `/fxvol`, `/vol-lab`, `/commodity`, `/cb-policy`, `/macro-scoring`, `/cta`, `/kronos`, `/portfolio`, `/variable-workshop`, `/research-rag`).
  - Added regression test suite `tests/test_audit_remediation.py` with 10/10 automated tests passing.

## Completed Institutional Upgrades & Top 10 Enhancements (August 2026 Audit)
- [x] **Section A: Data Governance & Live Market Feeds**:
  - Pre-populated Bloomberg BFIX with complete 22-currency reference fixing table.
  - Added DAO reference cache fallbacks in `src/dash_app/tabs/equity_tab.py` for Top Movers Waterfall & Treemaps.
  - Added resilient historical reference fallbacks in `src/dash_app/tabs/korea_flows_tab.py` for KOFIA and SEIBRO feeds.
  - Remediated CFETS Monitor data pipeline (`src/analytics/engines/cfets_engine.py`): applied `AccessPolicy.ANALYSIS` for resilient multi-currency basket loading, introduced strict cache financial sanity bounds checking to reject mock 100-baseline datasets, and documented governance in `docs/methodologies/CFETS_Engine_and_Monitor.md`.
  - Remediated Korea Market Flows data freshness and SLA governance: unified all three flow datasets (`equity.korea.flows`, `equity.korea.retail`, `equity.korea.seibro`) under `UnifiedDAO.datasets`, derived financial freshness from `max(trade_date)` rather than read time, enabled `force_refresh=True` in `unified_dao.datasets.load` wired to the UI refresh button, and added Playwright scraper fallback to `KRXProvider`.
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
- [ ] **Hierarchical LangGraph Multi-Agent Architecture for Pikachu**:
  - *Context*: Unify and elevate Pikachu's AI capabilities (`src/core/copilot_graph.py`, `src/core/agent_graph.py`, `src/core/agentic_workflow.py`) into a production-grade, hierarchical multi-agent fleet.
  - **Architecture & Supervisor**:
    - [ ] Implement `MacroSupervisorGraph` with conditional intent routing across specialized agent nodes.
    - [ ] Incorporate LangGraph Checkpointing (`MemorySaver` / MariaDB `pikachu_v2` / DuckDB) to support persistent agent states, session resumption, and time-travel debugging.
    - [ ] Implement token-level and tool-execution event streaming (`graph.astream_events()`) to Dash UI via Server-Sent Events (SSE).
  - **Specialized Quant Agent Fleet**:
    - [ ] **Quant Pricing & Valuation Agent**: Wrap `src/analytics/engines/portfolio_engine.py` and QuantLib to solve zero-coupon OIS curves, forward points $F(t, T) = S_t \frac{DF_f(T)}{DF_d(T)}$, and SABR/SVI vol surfaces.
    - [ ] **Asia & Korea Flows Specialist**: Monitor real-time microstructure from DuckDB/MariaDB (`krx_investor_flows`, `kofia_retail_flows`, `seibro_outbound_flows`), detecting retail vs foreign imbalances and NDF hedging flows.
    - [ ] **Macro & Central Bank Specialist**: Ingest central bank policy statements and BQL snapshots (`update_all_cb_snapshots.py`) to quantify hawkish/dovish score shifts and interest rate differential regimes.
    - [ ] **Adversarial Risk & Execution Agent**: Red-team proposed trade ideas using Almgren-Chriss market impact models, historical stress tests (2008, 2020, 2022), and institutional risk gates before emitting normalized trade tickets into `src/data/models/trade.py`.
- [ ] **Background Task Manager & Global Task Center (Process-Based Execution & Instant Kill Switch)**:
  - *Context*: Decouple heavy quantitative calculations (Rates RV Scanner, Cross-Asset RV pairs, Monte Carlo, Backtest) from Dash web request threads. Enable PMs to switch tabs freely without losing computation results, and provide a global header drawer with live elapsed timers and an instant OS-level 1-click **[✕ Kill]** button.
  - *Spec*: `docs/superpowers/specs/2026-10-09-background-task-manager-design.md`
  - *Key Components*: `src/core/task_manager.py` (process-based worker lifecycle, PID registry, disk result caching), `src/dash_app/components/task_center.py` (global header widget & drawer), and in-tab auto-reconnection hooks.
- [ ] **Mock Data Mode**: Implement a USE_MOCK_DATA=True boot flag that injects generated pandas DataFrames to the UI, enabling instant UI testing without complex DB setup.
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
- [ ] **Backtesting Methodology Gaps (`docs/03_methodologies/Backtest_Robustness_Methodology.md`)**:
  - [ ] Wire `PurgedWalkForwardCV(mode="kfold")` (disjoint pre/post purged & embargoed training segments) into `PurgedWalkForwardAnalysis`, `run_walk_forward_backtest`, and `/backtest` `bt-wf-mode`.
  - [ ] Implement **Multiple Randomized Backtests** runner sampling deterministic seeded asset subsets and contiguous chronological time windows with cross-draw OOS distribution metrics.
  - [ ] Add `/backtest` (`bt-tab-robustness`) **Historical Scenario & Stress Replay** (named macro/crisis windows plus $1\times\text{–}5\times$ slippage/spread shock sweeps).
  - [ ] Add optional pre-signal **input market-series block bootstrapping** (strictly labeled as resampled canonical history under Zero-Mock rules).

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

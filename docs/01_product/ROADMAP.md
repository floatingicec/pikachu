# Project Roadmap & Completed Institutional Upgrades

## Completed Institutional Upgrades: Wave 1 Consolidation — Copilot Orchestration, DAO-First MCP, QuantLib 1.43 & Desk Engines (V2.9.1 — December 29, 2026)
- [x] **P0: AI Copilot Typed Page-Command Bus & `/backtest` Automation (`src/core/copilot_commands.py`, `tool_schema.py`, `copilot_ui_tools.py`, `copilot_graph.py`, `copilot_context.py`, `backtest_tab.py`, `strategy_matrix_panel.py`)**:
  - Replaced `kwargs`-wrapped backend tool schemas with strict Pydantic v2 models (`json_schema_to_pydantic`), synced `VALID_ROUTES` with `router.TAB_MAP` (`103` routes / `57` targets), purged synthetic fallbacks in backtest/plot/event-study/paper-trade tools, and wired `configure_backtest_page` + `copilot-page-command` / `copilot-page-context` stores for interactive Single & Cross-Asset Matrix (1W–3M FX Carry) runs.
- [x] **P0: DAO-Centralized Copilot Intelligence & Perplexity Sonar (`src/data/access/providers/perplexity.py`, `src/data/access/facade.py`, `src/core/llm_tools.py`, `llm_providers.py`)**:
  - Enforced strictly DAO-first Copilot access with zero direct Bloomberg imports; added parent-contract auto-fetch-on-miss for `free.*` / `macro.china.*` dataset views, bounded-TTL `PerplexityWebProvider` (`PERPLEXITY_API_KEY`), opt-in Research RAG web fallback (`allow_web_fallback=True`), `get_latest_quotes`, `get_reference_data`, `get_macro_themes`, and `web_research_perplexity`, while preserving SiliconFlow `profile_to_provider_config()` wiring.
- [x] **P0: DAO-First Read-Only MCP Server (`pikachu-quant-mcp`) & Waitress-Safe Client Loader (`run_mcp_server.py`, `src/gateway/mcp_server.py`, `src/core/mcp_client.py`, `config/mcp_servers.json`)**:
  - Delivered JSON-RPC 2.0 MCP (2024-11-05) over clean stdio (default) and loopback Flask HTTP (`127.0.0.1:8055`, `/health`, `POST /mcp`) exposing `16` allowlisted read-only tools + `4` MCP resources (`pikachu://dao/tools`, `pikachu://dao/databases`, `pikachu://research/macro-themes`, `pikachu://capabilities/catalog`).
  - Added synchronous Waitress-safe `HTTPMCPClient` (60s failure cooldown) and Windows-safe `StdioMCPClient` (daemon stdout queue & stderr drainer threads) merged into `build_copilot_tools(include_mcp=True)`.
- [x] **P0: Unified 32-Capability Registry, 2-Step Dynamic Orchestration & QuantLib 1.43 Swap Fix (`src/core/capabilities/`, `src/analytics/engines/swap_pricing_engine.py`)**:
  - Built lazy-loaded, Pydantic-validated `CapabilityRegistry` registering `32` read-only DAO-first engines across `9` domains (`fx`, `vol`, `rates`, `macro`, `risk`, `portfolio`, `backtest`, `signals`, `agents`) callable from both Copilot and `pikachu-quant-mcp` via `discover_capabilities` and `invoke_capability` (keeping bound Copilot tools lean at `26`).
  - Removed legacy `import streamlit` from `src/core/llm_tools.py` (`build_scenario` now queries `PREDEFINED_SCENARIOS` headless).
  - Fixed QuantLib 1.43 `_preserve_index_history` compatibility in `src/analytics/engines/swap_pricing_engine.py` via `_INDEX_STUB_CACHE` and `Index.timeSeries()` / `clearFixings()` / `addFixings()`.
- [x] **P0: Wave 1 Parallel Desk Streams Consolidated on `master`**:
  - **Rates Quant (`rates-quant`)**: Forward RV Grid (`rates_forward_rv_engine.py`), real per-tenor horizon RV rolldown from DAO history, long-end 20Y/30Y slope extrapolation, and staleness flags (`rates_tab.py`).
  - **FX Forward (`fx-forward`)**: Promoted `>=50bps` Turn Rich/Cheap trade ideas (`turn_predictor.py`, `quantlib_tab.py`) and removed negative-carry short bias in `ForwardScanner`.
  - **Korea Flows & Shared AG Grid (`korea`)**: Institutional display overhaul, ECOS `802Y001` sync, and shared AG Grid theme polish (`korea_flows_*`, `ag_grid.py`).
  - **Research RAG Harvester (`rag`)**: Tightened harvester relevance scoring and 5-layer AI chain scope (`config/harvester_rules.yaml`, `rag_harvester_view.py`).

## Completed Institutional Upgrades: 3-Layer Quant Architecture, IBKR Live Futures GEX & UBS Neo FX Exotics Parity (V2.9.0 — December 2026, branch `dec19threelayers`)
- [x] **P0: Incremental 3-Layer Quantitative Pricing Architecture (`src/pricing/common/`, `src/pricing/{rates,fx,commodities,vol}/`, `src/pricing/registry.py`)**:
  - Built Layer 1 Shared Quant Kernel: immutable `MarketEnvironment` (`from_dao()` preferring `USD_SOFR_OIS` + in-memory `.bump()` shocks), typed Instruments & strict-JSON `ValuationResult`, `PricerProtocol`, QuantLib dual-currency `JointCalendar` FX value dates (`fx_value_dates`), static Butterfly & Calendar no-arbitrage validator (`validate_vol_surface_arbitrage`), and exact 2nd-order Taylor Greek P&L Attribution (`compute_greek_pnl_attribution`, `compute_book_scenario_pnl`).
  - Added Layer 2 PEP 562 lazy domain packages & thin adapters (`RatesPricerAdapter`, `FxPricerAdapter`, `CommoditiesPricerAdapter`) with zero legacy path breakage (`docs/02_architecture/THREE_LAYER_PRICING_ARCHITECTURE.md`).
  - Wired **🌐 3-Layer Cross-Asset Book Lab** into `/scenario` (`src/dash_app/components/cross_asset_book_lab.py`) and live **Butterfly/Calendar No-Arb & JointCalendar Strip** into `/fxvol`.
- [x] **P0: IBKR TWS Read-Only Futures OI / FOP Provider & Live Futures Dealer Gamma (GEX) + Positioning Suite (`ES1, NQ1, TY1, FV1, TU1`)**:
  - Built strictly `readonly=True` `ib_async` provider (`src/data/access/providers/ibkr.py`, CLI `scripts/sync_ibkr_futures_gamma.py`) populating MariaDB `futures_daily_oi` and `futures_options_chain_eod` (governed DAO datasets `market.futures_oi.history`, `market.futures_options_chain.latest`).
  - Built `src/risk/futures_gamma_positioning_engine.py` & `src/dash_app/components/futures_gamma_positioning_view.py` (mounted inside `/cta`): live Black-76 strike-by-strike GEX, Gamma Flip, Call/Put Walls, Net GEX(S) spot curve (`$M/1%` for ES1/NQ1; `$k DV01/1bp` + Gross Pin-Gamma for TY1/FV1/TU1), and weekly CFTC TFF COT + daily CTA + `ΔPrice × ΔOI` composite positioning.
  - Verified live TWS sync (`450` daily futures rows + `224` FOP rows; live GEX active for `TY1`, `FV1`, `TU1`; `ES1`/`NQ1` fail closed cleanly until CME L1 OI subscription is enabled).
- [x] **P0: FX Exotics Structuring Suite & UBS Neo T-Pricer Parity (`src/pricing/fx_sabr_slv_pricer.py`, `fx_exotics_grid_engine.py`, `fx_dual_digital_pricer.py`, `scripts/sync_fx_vol_smile_bbg.py`)**:
  - Implemented 5-pillar Residual-Spline-on-SABR (`0.0 bps` pillar fit), Breeden-Litzenberger static Digital/ERKO replication, 65/35 Multi-Tenor Dupire-LV/VV TS-SLV continuous barriers & One-Touch/No-Touch/DNT, 2D Craig-Sneyd ADI Heston-SLV PDE (`~28 ms`), CB event-day variance clocks, and 2-pair Gaussian-Copula Dual Digital + Cega (`83.9%` inside UBS Neo Bid/Ask across 31 multi-moneyness sets).
- [x] **P1: Singapore Rates & SORA Implied SGD Forward Slices (`src/pricing/rates/singapore_rates_engine.py`, `src/dash_app/tabs/singapore_rates_tab.py`)**:
  - Added exact money-market CIP (`1m1m–6m6m` via `USDSGD` + `SGD1M..12M` + `USOSFR*`) and canonical `SGD-OFFSHORE` (`1y1y–5y5y`) Implied SGD forward yields across table, 3-trace forward curve chart, and KPI strip, aligned to `USD_SOFR_OIS`.

## Completed Institutional Upgrades: Four-Pillar Quant Research Suite & Platform Hardening (V2.8.0 — December 2026)
- [x] **P0: Multi-Asset Factor & Carry Basket Lab (`src/data/fx_tot_loader.py`, `src/data/factor_panel_adapters.py`, `src/analytics/engines/factor_basket_lab.py`, `src/dash_app/components/factor_basket_lab_view.py`)**:
  - Ingested 5Y daily history (`1,307` bars) across all 18 live Bloomberg Citi Terms of Trade indices (`CTOTUSD`..`CTOTTWD Index`) + extended G10/EM FX spot/3M swaps, sovereign yields, and bond ETFs.
  - Built pluggable `AssetFactorPanel` adapters supporting `FX` (16), `Rates` (11), `Equities` (15), `Commodities` (10), `Credit / Cross-Asset` (13), and custom baskets with universal strictly causal (`t-1`) ranked Top-3/Bottom-3 baskets, 25-cell `(n, m)` sweeps, `7×5` Signal Aggregation × Position Sizing comparisons, and 4-regime P&L Cycle Diagnostics mounted in `/fx-carry` and `/cross-asset`.
- [x] **P0: Unified Global Macro Lead-Lag Panel & Signal Factory (`src/analytics/lead_lag/macro_panel.py`, `src/analytics/lead_lag/signal_factory.py`, `src/dash_app/components/lead_lag_signal_factory_view.py`)**:
  - `UnifiedMacroPanel` dynamically discovers `852` PIT-aligned specs (`498` usable weekly stationary indicators across `daily_prices`, `macro_data`, 30 FRED parquets, China property/fiscal, `korea_flows.duckdb`, 18 `CTOT` indices, and optional Google Trends cache).
  - Screens `~497` indicators per target in `< 2.1s` (vectorized CCF + Newey-West HAC, bidirectional Granger, BH-FDR, expanding OOS $R^2$, block bootstrap CI) and builds causal OOS composite signals (`ic_weighted`, `equal`, `ridge_oos`) mounted in `lead_lag_view.py`.
- [x] **P0: UBS Q-Series CTA + Multi-Dealer Consensus & Reversal Risk Radar (`src/risk/cta_momentum_engine.py`, `src/risk/cta_multi_dealer_engine.py`, `src/dash_app/tabs/cta_analysis_tab.py`)**:
  - Upgraded UBS Q-Series engine to `22` assets across `5` asset classes (random-walk de-saturated EWMA, Monte Carlo 2W expected signals, exact additive Signal vs. Vol flow decomposition, 3Y covariance vol scale, SPX crisis-alpha regime).
  - Added Multi-Dealer Consensus Engine combining UBS EWMA + Barclays/SocGen Breakout & Multi-MA (exact Fast/Med Flip Trigger Prices & ATR distances) + BofA/GS TSMOM + live CFTC COT (`14/22`) + RAG Dealer CTA Extracts into a `0–100` Reversal Risk Radar.
- [x] **P0: Information Capture RAG, Bloomberg Commentary & Google Trends (`src/rag/ingestion/collectors/`, `src/rag/retrieval/`, `scripts/ingest_rag_corpus.py`, `src/dash_app/tabs/research_rag_tab.py`)**:
  - Built SHA-256 deduplicated Bloomberg Commentary & Research Inbox collector (with structured `dealer_cta_mentions` extraction wired into CTA Reversal Radar) and 7-basket Google Trends collector (cached time series wired into `UnifiedMacroPanel` + surge narratives into RAG).
  - Upgraded DuckDB `chunks` with nullable `embedding DOUBLE[]` and 3-Way RRF (BM25 + TF-IDF + Dense Cosine), seeded `1,074` live chunks across `15` methodology docs, and added 8th tab `Information Capture Hub` (`layout() < 5 ms`).
- [x] **P0: Analytical Fleet Upgrades, DAO Watchdog & Error-Log Remediation**:
  - Delivered Orthogonal Academic Cycle Map (`69` daily inputs), FX `/fxvol` Microstructure intraday volume proxy (90d live 15m Bloomberg bars), 3D SVI & live Bloomberg Equity Vol Surfaces, 5-KPI/5-chart FX Options Scanner visual dashboard, live CME FedWatch `FF1..FF12` CB Policy Tracker with `daily_prices` USD OIS fallback, auto-loading across all 7 Macro & Policy tabs, PBOC Parity 3-Component DAO defaults, and local `C:\PythonN\pika.ps1` CLI.
  - Eliminated live log/alert root causes: routed CFTC-only `IMM0*` out of `BloombergProvider`, migrated CFTC/FRED/Yahoo fetchers to `requests.get(..., verify=True)`, fixed `MariaDBMarketStore` canonical ordering & healed `239` corrupted 2026 `OHLC` rows, fixed intraday unclosed-today calendar false positives and boot `EMPTY_CANONICAL_FRAME`, and certified **`1,014/1,014` active tests green** + **`8/8` `verify_issues_eliminated.py` (`60/60` tabs)**.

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

## Completed Institutional Upgrades: Tier 0 Quantitative Engine Remediation & DSH Cordis Plugin Suite (V2.7.1 — November 2026)
- [x] **P1 (#8) — Garman-Kohlhagen FX Option Conventions (`src/pricing/ql_opt.py`)**:
  - Extended `ql_opt.solve_strike_for_delta` with `delta_type` (`'spot'`, `'forward'`, `'pa_spot'`, `'pa_forward'`) including upper-branch bracketing for unimodal premium-adjusted calls.
  - Added `ql_opt.calibrate_gk_smile` and `convention='gk_straddle'` in `ql_opt.create_vol_curve` for exact Delta-Neutral Straddle (DNS) ATM strikes and market-strangle wing calibration (`strangle_price_error < 1e-6`), retaining `'malz'` backward compatibility.
- [x] **P2 (#5) — Vol Surface Calendar & Butterfly Arbitrage Diagnostics (`src/risk/vol_surface_fitting.py`)**:
  - Added `check_surface_arbitrage` auditing cross-tenor calendar arbitrage ($\Delta w(k, T) < 0$ at fixed log-moneyness) and per-slice butterfly arbitrage (undiscounted Black-76 call convexity $C''(K) < 0$ and Gatheral density factor $g(k) < 0$).
  - Added `compute_local_vol_with_diagnostics` exposing Dupire negative-denominator / negative-calendar-variance fallback counts and coordinates alongside the arbitrage audit report.
- [x] **P3 (#14) — Live Vol-Regime & Funding-Stress Risk Overlay (`src/strategies/risk_overlays.py`)**:
  - Replaced stubbed `check_funding_stress()` with live `src.risk.funding_stress_composite.get_latest_stress()` evaluation.
  - Added `evaluate_risk_overlay` combining inverse-vol sizing, funding-stress haircuts, and HMM volatility regime multipliers (`Low: 1.0x`, `Normal: 0.85x`, `Crisis: 0.40x`) with Zero-Mock `data_status="UNAVAILABLE"` reporting.
- [x] **P4 (#28) — Real 3-State Gaussian HMM & Regime Transition Matrix (`src/risk/cross_asset_vol.py`, `src/risk/regime_transition_detector.py`)**:
  - Implemented Rabiner-scaled Baum-Welch EM + log-space Viterbi decoding (`fit_gaussian_hmm`) producing mean-ordered regimes (`Low < Normal < Crisis`), empirical transition matrix $A$, and posterior state probabilities.
  - Upgraded `detect_vol_regime(..., method='hmm')` and wired `compute_hmm_transition_metrics` (`hmm_state`, `hmm_transition_prob`) into `TransitionSnapshot` and `get_transition_history`.
- [x] **P5 (#11) — True Cointegration / VECM Engine & OU Half-Life (`src/strategies/cross_fx_vecm.py`)**:
  - Added `estimate_ou_half_life`, `CrossFXCointegration.analyze_pair` (Engle-Granger ADF, Johansen trace test, rank-1 VECM error-correction `vecm_alpha`, hedge ratio, current z-score), optional `require_cointegration=True` gating on `generate_signal`, and universe-wide `scan_cointegrated_pairs`.
- [x] **Tier 0 Gateway & MCP Tool Exposure (`src/gateway/`)**:
  - Wired all 5 Tier 0 V2.7.1 engines into the read-only OpenAPI 3.1 REST & JSON-RPC 2.0 MCP Gateway (`calibrate_gk_fx_smile`, `check_vol_surface_arbitrage`, `detect_hmm_vol_regime`, `evaluate_risk_overlay`, `analyze_fx_cointegration`), expanding the read-only gateway to **22 tools / 26 OpenAPI routes / 3 MCP resources** (`tests/gateway/test_tier0_gateway_tools.py`: 7/7 passed; combined Gateway + Tier 0 suite: 45/45 Py3.13 & 47/47 Py3.10 passed).
- [x] **TDD & Regression Verification (`src/tests/test_tier0_remediation.py`)**:
  - **38/38 passed** (7 new Tier 0 TDD tests + 31 existing options, FX skew, rates RV, and backtest slippage regression tests).
- [x] **DSH Cordis Ops, Guardrails & Quant Preview Plugins (`~/.dsh/plugins/pikachu-*`)**:
  - Built and tested `@local/pikachu-guardrails` (6/6 tests: WSGI, SMB, Zero-Mock, PyArrow guards), `@local/pikachu-ops` (5/5 tests: `:8050` health, 24h `system_audit.log` tail, targeted `pytest` runner), and `@local/pikachu-quant-preview` (3/3 tests: BetterSidebar Plotly JSON & quant CSV viewers).

## Completed Institutional Upgrades: 5-Priority Strategic Quant Upgrade Roadmap & FX Forward Pip-Scaling Fix (V2.7.0 — November 2026)
- [x] **Priority 1 — Institutional Portfolio Optimization (`/portfolio` & `/skfolio`)**:
  - Created `src/analytics/engines/portfolio_optimizers.py` implementing Ledoit-Wolf / OAS / EWMA covariance shrinkage with spectral PSD floor (`1e-8`), Maillard strictly convex **ERC**, Lopez de Prado **HRP** (hierarchical clustering + quasi-diagonalization + recursive bisection) and **NCO** (silhouette-selected nested clustered optimization), exact Rockafellar-Uryasev **Min-CVaR LP** (`scipy.optimize.linprog` HiGHS, plus optional `skfolio` backend acceleration), **Black-Litterman** equilibrium prior + Idzorek confidence-calibrated posterior, and strictly zero-mock `SidecarStore` Macro/RAG view extraction (`extract_macro_rag_views`).
  - Wired all 6 optimizers into `PortfolioEngine.generate_rebalance_trades` (`src/analytics/engines/portfolio_engine.py`) and upgraded `src/dash_app/tabs/portfolio_tab.py` (`/skfolio`, `/risk-parity`, `/cvar-tail` auto-select `tab-opt`, covariance selector, BL views textarea, `Load Macro/RAG Views` toggle, Euler risk-contribution chart, and removal of hardcoded `_benchmark_positions` in favor of explicit `DataStatus.UNAVAILABLE` alerts).
- [x] **Priority 2 — Live LangGraph Multi-Agent Trading Debate (`/tagents`)**:
  - Created `src/core/trading_agents_graph.py` implementing a compiled 5-node LangGraph `StateGraph` (`market_evidence -> analyst_team -> researcher_debate -> risk_overseer -> pm_decision`) grounded in live `UnifiedDAO` market history (RSI-14, EMA-20/50, MACD hist, 5D/20D/60D momentum, realized vol, max drawdown, 95%/99% historical VaR/CVaR) and `SidecarStore` research excerpts.
  - Enforced strict Zero-Mock abstention (`data_status="UNAVAILABLE"`, `action="ABSTAIN_DATA_UNAVAILABLE"`), active→backup `llm_profiles` failover, transparent `"Quantitative Evidence Fallback (LLM Offline)"`, and hard `research_only=True` / `can_execute_trade=False` guardrails.
  - Bridged `run_multi_agent_debate` into `src/core/agentic_workflow.py` (`_TOOL_CATALOG["trading_agents_debate"]`) and purged all static NVDA / RSI 68.5 / P/E 72x / +120% YoY mocks from `src/dash_app/tabs/tagents_tab.py` with `prevent_initial_call=True` and session-scoped `dcc.Store`.
- [x] **Priority 3 — Institutional Backtest Validation, Factor Diagnostics & 1-Click HTML Tearsheets (`/backtest`)**:
  - Created `src/backtest/validation.py` implementing `PurgedWalkForwardCV` (zero-leakage purged + embargoed `kfold` and causal `walk_forward`), Bailey & Lopez de Prado (2014) **PSR** & **Deflated Sharpe Ratio (DSR)**, Bailey et al. (2017) **CSCV Probability of Backtest Overfitting (PBO)**, Alphalens-grade **Factor Diagnostics** (`compute_factor_tearsheet`: Spearman Rank IC, Pearson IC, ICIR, multi-horizon IC decay, quantile returns/monotonicity, $Q_{\text{top}}-Q_{\text{bottom}}$ spread & Sharpe, turnover), NumPy `VectorizedSweepEngine`, and standalone offline HTML5 `export_html_tearsheet`.
  - Wired `probabilistic_sharpe` & `deflated_sharpe` into `PerformanceMetrics` (`src/backtest/metrics.py`), added `PurgedWalkForwardAnalysis` & `VectorizedGridSearch` into `src/backtest/optimization.py`, and surfaced the Institutional Overfitting Guard card + 1-click `dcc.Download` HTML tearsheet export in `src/dash_app/tabs/backtest_tab.py`.
- [x] **Priority 4 — Local Read-Only MCP Server & OpenBB-Pattern REST/OpenAPI 3.1 Gateway**:
  - Created `src/gateway/` (`schemas.py`, `service.py`, `api_server.py`, `mcp_server.py`) and `run_gateway.py` CLI exposing 17 strictly read-only, zero-mock, Pydantic v2 validated handlers across UnifiedDAO, QuantLib/FX Pricers, FX/Rates Scanners, and Research RAG.
  - Auto-selects `FastAPI -> Starlette ASGI -> Flask WSGI` with native OpenAPI 3.1.0 (`/openapi.json`, `/docs`, `/health`, `/api/v1/...`, `/mcp`) and standards-compliant JSON-RPC 2.0 MCP stdio server (+ official `mcp.server.Server` binding & 3 MCP resources).
- [x] **Priority 5 — Paper/Live OMS Execution Bridge & Pre-Trade Risk Kill-Switches**:
  - Created `src/core/oms_risk_guard.py` (`PreTradeRiskGuard`: single-order notional, gross/net exposure, portfolio & incremental VaR, fat-finger price collar, rate limits, daily loss circuit breaker, emergency kill-switch with tamper-resistant audit trail) and `src/core/oms_adapters.py` (`PaperOMS`, `IBKROMS` with dual-authorized live-port guard locking `7496`/`4001`, and FIX 4.4 `FIXOMS` with exact SOH/`BodyLength`/`CheckSum` framing & `35=D`/`35=F`/`35=8` lifecycle).
  - Extended `get_oms(backend="sql"|"paper"|"ibkr"|"fix")` in `src/core/oms.py` preserving full backward compatibility with `SQLOMS` and `tests/core/test_oms_data_access.py`.
- [x] **FX Forward Pip-Scaling & Spot-Synchronized Basket Resolver (`/database`)**:
  - Expanded `FXForwardPricer.pip_scale` / `pip_value` (`src/pricing/fx_forward_pricer.py`) to full Bloomberg `FWD_SCALE` conventions (`1.0` for `KRW/IDR/TWD/PHP/CLP/COP/VND/ARS`; `100.0` for `JPY/THB/INR/HUF`; `1000.0` for `CZK`; `10000.0` for standard 4-decimal pairs).
  - Updated `src/data/basket_manager.py` to prioritize live `daily_prices` swap points with currency-specific pip scaling, re-anchor fallback `fx_forwards` via scale-invariant forward factors, and display the `Pip Value` column in `src/dash_app/tabs/database_tab.py` (31/31 tests passing).
- [x] **Dual-Environment Automated Verification (V2.7.0)**:
  - Python 3.13.9: **128/128 passed** across all 5 priority + regression test suites; `antig` Python 3.10.20: **130/130 passed** (including Starlette ASGI & official `mcp` SDK); all 4 upgraded Dash routes verified `200 OK` in-process and live MCP stdio handshake verified.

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
  - Enhanced SEIBRO overseas settlement pipeline: decoupled offshore settlement schedule from domestic KOSPI exchange trading calendar (ensuring foreign flows on Korean holidays such as Hangul Day are ingested), implemented direct WebSquare XML servlet communication (`callServletService.jsp`) with automatic pagination and Korean security type filtering, and integrated dual-persistence to canonical `daily_prices` (`symbol = 'equity.korea.seibro'`).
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

- [x] **1. FX Realized vs. Implied Volatility Cones** (`/fxvol` Vol Cone & 3D Vol Surface)
- [x] **2. Multi-Horizon Systematic Momentum Scorecard** (`/cta` UBS Q-Series + Multi-Dealer Consensus & Reversal Radar)
- [x] **3. 4-Quadrant Macro Business Cycle Wheel** (`/macro-scoring` Orthogonal Academic Cycle Map)
- [x] **4. Rolling Macro Factor Beta Engine** (`/cross-asset` & `/fx-carry` Multi-Asset Factor & Carry Basket Lab + Unified Lead-Lag Signal Factory)
- [x] **5. Intraday Session & Timezone Decomposition** (`/fxvol` Microstructure Intraday Volume Proxy, 90d live 15m Bloomberg bars)
- [ ] **6. PBoC & Central Bank Liquidity Operations Tracker (Excess Reserve Rate)** *(Pending — requires dedicated PBoC excess reserve / OMO balance-sheet series)*
- [x] **7. LPPLS Bubble & Crash Turning Point Detector** (`/cross-asset` BNP Signals & Gold LPPLS regimes)
- [x] **8. Win-Rate vs. Risk-Reward Odds Scatter (CICC Framework)** (`src/analytics/engines/win_rate_odds_engine.py`, `src/dash_app/components/win_rate_odds_view.py`, mounted in `/cross-asset` → `🎯 Win-Rate vs. Odds (CICC)`)
- [x] **9. BNPP Bimodal Event-Risk FX Vol Pricer & Odds-Shift Tracker** (`src/pricing/bimodal_event_vol.py`, `src/dash_app/components/bimodal_event_vol_view.py`, mounted in `/fxvol` → `🎯 Event Risk (Bimodal Vol)`)

## Maintenance
- [ ] Address lingering global test failures in broader tests/risk and tests/dashboard suites (approx. 21 broken tests unrelated to FX/Rates quantitative engines).

---

## 🔴 Critical — Security & Safety (from Aug 2026 Codebase Gap Analysis)

### 1. Hardcoded Credentials in Repository
- [x] Remove plaintext DB URL in `src/data/access/bootstrap.py`
- [x] Sanitize `config/.env.example`
- [x] Remove commented MSSQL connection string in `src/strategies/Warrant_sql.py`

### 2. Insecure Deserialization (`pickle.load`)
- [x] Replace `pickle.load` in `src/dash_app/tabs/equity_tab.py` (replaced with Parquet/JSON serialization; `src/dashboard/equity_tab.py` retired)

### 3. SQL Injection via String Interpolation
- [x] Parameterize SQL in `src/data/etf_flows.py`
- [x] Parameterize SQL and validate table/column identifiers in `src/data/korea_flows/cache.py`

### 4. Arbitrary Code Execution (`eval()`)
- [x] Replace `eval()` in `src/data/computed_registry.py` and `src/data/s_data_analysis.py`

### 5. Global SSL/TLS Verification Disabled
- [x] Remove or scope the `ssl.create_default_context` monkey-patch in `pikachu_dash.py`

---

## 🟠 High — Stability & Reliability (from Aug 2026 Codebase Gap Analysis)

### 6. Error Boundary on Tab Rendering
- [x] Wrap `tab_module.layout()` in `router.py:display_page()` with resilient `_render_error_boundary`

### 7. Bare `except:` Statements
- [x] Replace bare `except:` across `src/` (`fxvol_tab.py`, `rates_rv_scanner_tab.py`, `scenario_tab.py`, `variable_workshop_tab.py`, `vol_surface_fitting.py`, `prediction_new*.py`)

### 8. Callbacks That Crash on Empty Data
- [x] Add null/empty guards in `kronos_tab.py`, `cfets_tab.py`, `vol_lab_tab.py`, `scenario_tab.py`, `ai_command_center_tab.py`

### 9. Callbacks Triggering Heavy Work on Page Load
- [x] Add `prevent_initial_call=True` to non-critical heavy callbacks (`monte_carlo_tab.py`, `xva_tab.py`, `quantamental_tab.py`, `obsidian_tab.py`, `vol_lab_tab.py`, `backtest_tab.py`, `scenario_tab.py`)

### 10. In-Memory Global State Shared Across Sessions
- [x] Migrate `AIState` and `LLMState` to thread-safe management and session-isolated `dcc.Store`

### 11. DuckDB File Lock Concurrency
- [x] Add thread/process mutex and per-PID snapshot fallback in `src/data/korea_flows/cache.py` and `src/core/trade_ideas_db.py`

### 12. Broken Imports & Undefined Globals
- [x] Fix imports and global bindings in `src/data/precompute_dashboard.py`, `src/data/fx_basket.py`, `src/data/macro_data_fetcher.py`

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



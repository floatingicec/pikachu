# System Architecture

This document serves as the "North Star" for the Pikachu quantitative analytics and dashboard platform. It outlines how data flows from external providers into the dual storage engine and analytical data hub, gets processed by domain-specific engines, and is served across 52 dashboard routes and 49 functional tabs via Dash.

## Institutional Standards (V2.7.2)
- **Compliance**: All components must pass the 4 Mandatory Audit Gates (Mathematical Precision, Economic Utility, Parametric Robustness, and Financial Sanity) evaluated by the 8-Expert Institutional Auditor Council.
- **Audit Remediation & Security Hardening (V2.7.2)**: Standardized QuantLib `evaluationDate` across all pricing/backtest engines; eliminated `BondPricingEngine` negative-time errors, `SwapPricingEngine` missing IBOR weekend fixings, `/rates-rv` curve-key mismatches, `/signal-radar` static mock fallbacks, `/data-analysis` hardcoded `1,000,000` OTC FX volumes, `/page-editor` character-splitting, `/modelling` Gordon growth $r \to g$ singularities (250 bps floor + clamping banners), `/equity` hardcoded HK sliders on KOSPI 200, and `/korea-flows` KOSPI scaling/DuckDB lock contention. Hardened security across all 5 ROADMAP §1–5 categories: zero hardcoded credentials, JSON/Parquet cache serialization (no `pickle.load`), parameterized SQL + regex identifier validation, safe AST/operator expression evaluation (no `eval()`), and scoped opt-in `certifi` TLS fallback with `ssl.CERT_REQUIRED` in `pikachu_dash.py`.
- **Tier 0 Quantitative Engine Hardening (V2.7.1)**: Garman-Kohlhagen FX market-strangle & premium-adjusted delta conventions (`src/pricing/ql_opt.py`), calendar/butterfly & Dupire vol-surface arbitrage auditing (`src/risk/vol_surface_fitting.py`), 3-state Gaussian HMM regime clustering & transitions (`src/risk/cross_asset_vol.py`, `src/risk/regime_transition_detector.py`), live funding-stress + HMM risk overlays (`src/strategies/risk_overlays.py`), and Engle-Granger/Johansen VECM + OU half-life pair scanning (`src/strategies/cross_fx_vecm.py`).
- **Strict Zero-Mock Policy**: Strictly enforced across all 52 dashboard routes / 49 functional tabs and backend calculation engines (including `/portfolio`, `/skfolio`, `/tagents`, `/backtest`, and `src/gateway/`). When DAO market data is unavailable or unpopulated, components must signal `DataStatus.UNAVAILABLE` with an actionable warning banner.
- **Read-Only External Interoperability & Execution Safety**: External AI agents and research notebooks connect via the strictly read-only MCP Server / REST OpenAPI 3.1 Gateway (`src/gateway/`, `run_gateway.py`, `read_only=True`, `can_execute_trade=False`). Optional brokerage routing via `OMSInterface` (`src/core/oms.py`, `oms_adapters.py`, `oms_risk_guard.py`) defaults to `PAPER` mode and enforces `PreTradeRiskGuard` kill-switches plus dual authorization (`allow_live=True` AND `PIKACHU_OMS_LIVE_ENABLED=1`) before any live port access.
- **Dual Storage Dialect Neutrality**: Primary production uses MariaDB (`pikachu_v2`), with zero-config standalone fallback to SQLite (`data/db/market.db`). Staging queries dynamically bind `id_col = "rowid" if dialect == "sqlite" else "id"`.
- **PyArrow Pushdown Filtering**: PyArrow dataset filters on `date32[day]` columns enforce Python `datetime.date` typing, bypassing DuckDB random seek latency over network shares.
- **Sub-Millisecond Dynamic Routing**: Module hot-reloading in `src/dash_app/router.py` is guarded with `DASH_HOT_RELOAD` to ensure $<1\text{ms}$ route latency.
- **TDD (Test-Driven Development)**: Mandatory; every fix must have a reproducing test.
- **Path Portability**: Use 'PROJECT_ROOT' and 'pathlib'. No hardcoded absolute paths.
- **Circuit Breakers**: Mandatory for all DAO calls to prevent UI cascades.
- **Ticker Registry**: All assets resolved via 'src/core/dao/registry.py'.

## High-Level Data Flow

```mermaid
graph TD
    %% Data Sources
    subgraph "External Providers & Institutional Feeds"
        BBG[Bloomberg / pdblp]
        Wind[WindPy]
        YF[Yahoo Finance]
        AK[AkShare]
        Crawl[Crawl4AI]
        MSFCatalog[MSF Institutional Catalog: FRED, BLS, ECB, BoE, SEC EDGAR, BIS, IMF]
        FlowsAPI[Flows API: TGA, STRIPS, Auctions, COT, FR2004, TIC]
    end

    %% Core Infrastructure
    subgraph "Core Infrastructure (src/core/)"
        Settings[AppSettings / Config]
        LLM[Active ⭐ & Backup 🛡️ AI Model Profiles]
        OMS[OMS Execution Bridge: SQL / Paper / IBKR / FIX + PreTradeRiskGuard]
        Copilot[LangGraph ReAct Copilot & 5-Node TradingAgents Debate]
        TaskManager[Background Task Manager & Process Workers]
    end

    %% Read-Only External Gateway Layer
    subgraph "Read-Only External Gateway (src/gateway/)"
        RESTGateway[OpenBB-Pattern REST & OpenAPI 3.1 Server :8060]
        MCPGateway[JSON-RPC 2.0 / Official MCP Stdio Server]
    end

    %% Research & RAG Intelligence Layer
    subgraph "Institutional RAG & Data Catalog (src/rag/)"
        PDFs[Sell-Side PDFs / Dealer Notes]
        Sidecars[Multi-Modal Sidecar Store]
        Schemas[Schemas: DataCatalogEntry, TradeIdea, HawkDove]
        Catalog[25-Source Institutional Registry & Matcher]
        Planner[4-Stage Multi-Source Query Planner]
        Normalizer[Trade Normalizer & DAO Pricer]
        MTM[Unified DAO MTM Valuation]
        HawkDove[2-Tier CB Hawk/Dove Classifier]
        HybridSearch[Hybrid RRF + Recency Retrieval]
    end

    %% Data Hub Layer
    subgraph "Data Hub (src/data/)"
        Repo[Data Repositories & Fetchers]
        DAO[DAO Layer - src/data/access/]
        Analytics[Analytics - src/data/analytics/]
        Storage[(Dual Storage: MariaDB / SQLite)]
        Parquet[(Parquet Store: PyArrow Pushdown)]
    end

    %% Strategy & Signal Layer
    subgraph "Strategies (src/strategies/)"
        Signals[Signal Engines & Registries]
        MacroFW[Macro Framework & Scoring]
        EventPB[Event Playbooks]
    end

    %% Analytics & Pricing Layer
    subgraph "Analytics & Pricing"
        Engines[Dashboard Engines - src/dashboard/engines/]
        Risk[Risk Analytics - src/risk/]
        Pricing[Pricing Models - src/pricing/]
        Backtest[Backtesting - src/backtest/]
    end

    %% UI Layer
    subgraph "Presentation Layer (51 Routes / 10 Groups)"
        DashRouter[Dynamic Sub-ms Router - src/dash_app/router.py]
        DashTabs[Dash Tabs - src/dash_app/tabs/]
        DashApp[pikachu_dash.py]
        StreamlitApp[src/dashboard/pikachu.py]
    end

    %% Relationships — Ingestion
    BBG --> Repo
    Wind --> Repo
    YF --> Repo
    AK --> Repo
    Crawl --> Repo

    Repo <--> Storage
    Storage --> DAO
    Parquet --> DAO
    DAO --> Analytics

    %% Relationships — Processing
    DAO --> Engines
    DAO --> Pricing
    DAO --> Risk
    DAO --> RESTGateway
    DAO --> MCPGateway
    Pricing --> RESTGateway
    Pricing --> MCPGateway
    Sidecars --> RESTGateway
    Sidecars --> MCPGateway
    Signals --> Engines
    MacroFW --> Engines

    %% Relationships — Presentation
    Engines --> DashTabs
    Pricing --> DashTabs
    Backtest --> DashTabs
    Risk --> DashTabs
    DashRouter --> DashTabs
    DashTabs --> DashApp
```

---

## Directory Structure

```
pikachu/
├── fin_workflow.md             # Master Financial Practitioner Workflows (mirrors docs/04_workflows/financial_workflows.md)
├── workflow.md                 # Master System Integrity, UAT & Database Health Guide (mirrors docs/04_workflows/operational_uat.md)
├── TODO.md                     # Project roadmap & backlog (mirrors docs/01_product/ROADMAP.md)
├── docs/                       # Diataxis Standardized Documentation Suite
│   ├── 01_product/             # PRD.md, ROADMAP.md
│   ├── 02_architecture/        # SYSTEM_ARCHITECTURE.md, MASTER_SPECIFICATION.md, DATA_INGESTION.md
│   ├── 03_methodologies/       # Peer-reviewed quantitative methodologies
│   ├── 04_workflows/           # Financial & operational UAT workflows
│   ├── 05_reference/           # API contracts, schemas & pricer interfaces
│   ├── 06_runbooks/            # Operational runbooks (deployment, bloomberg)
│   └── 07_archive/             # Historical audit logs, walkthroughs, legacy plans
├── run_gateway.py              # CLI entrypoint for Read-Only REST/OpenAPI 3.1 Gateway & MCP Server
├── src/                        # All source packages
│   ├── analytics/              # Domain engines (portfolio_optimizers, currency_basket, rates_rv_scanner, fxvol, demark)
│   ├── core/                   # Infrastructure: settings, LiteLLM gateway, LangGraph TradingAgents, OMS & PreTradeRiskGuard, alerts
│   ├── data/                   # Data hub: ingestion, DAO, analytics, pip-scaled basket_manager
│   │   ├── access/             # Unified DAO layer (facade, query, contracts, trading)
│   │   ├── analytics/          # Data-layer analytics (momentum, risk metrics, events)
│   │   └── korea_flows/        # Korea capital market flows engine
│   ├── gateway/                # Read-only OpenBB-pattern REST/OpenAPI 3.1 API & JSON-RPC 2.0 MCP Server (22 tools, 3 resources)
│   ├── dashboard/              # Streamlit UI + calculation engines
│   │   ├── engines/            # Calculation engines (Chronos-Bolt, Docling, Kronos, Macro)
│   │   ├── widgets/            # Reusable UI components
│   │   └── *_tab.py            # Streamlit tab files (46 files)
│   ├── dash_app/               # Dash UI (primary)
│   │   ├── tabs/               # Dash tab files (48 tabs)
│   │   └── components/         # Shared Dash components
│   ├── strategies/             # Trading signals, macro frameworks, event playbooks
│   │   └── implementations/    # Strategy implementation details
│   ├── pricing/                # Options, IR curves, FX, Nixtla StatsForecast, Monte Carlo
│   │   ├── curves/             # Yield curve construction
│   │   └── models/             # Pricing model implementations
│   ├── rag/                    # Institutional Sell-Side Research RAG & Data Catalog
│   │   ├── catalog/            # 25-source institutional catalog registry & query matchers
│   │   ├── schemas/            # Schemas: DataCatalogEntry, TradeIdea, HawkDove
│   │   ├── synthesis/          # Sidecar store, 10-day macro themes, topical digest
│   │   ├── extractors/         # Quantitative report extractors and trade normalizers
│   │   ├── pricing/            # Unified DAO Mark-to-Market portfolio valuation
│   │   ├── scorers/            # 2-Tier Central Bank Hawk/Dove Cascade and Heuristics
│   │   └── retrieval/          # Hybrid search (RRF k=60), recency decay, and query planner
│   ├── risk/                   # Risk analytics (36 modules)
│   ├── backtest/               # Consolidated backtesting engine (Portfolio, Event Study, RV)
│   ├── models/                 # ML models (Kronos, Chronos-Bolt)
│   ├── agents/                 # Agent definitions (code review, MLE review, security)
│   ├── ai_quant_lab/           # ML model serving
│   └── vision_quant/           # Image-based quant scoring
├── config/                     # Environment configs, curve registry, data contracts
├── scripts/                    # Operational scripts, migrations, data population
├── tests/                      # Test suites mirroring src/ structure
│   ├── core/                   # LiteLLM & Agent Graph tests
│   ├── dashboard/              # Chronos-Bolt, Docling & UI tests
│   ├── pricing/                # StatsForecast & pricer tests
│   ├── backtest/               # Backtest unit & integration tests
│   └── data/                   # DAO staleness & query tests
├── data/                       # Data storage
│   ├── db/                     # DuckDB database files
│   ├── market/                 # Market data (CSVs, Excel)
│   ├── parquet/                # Parquet file cache
│   ├── cache/                  # General cache
│   ├── raw/                    # Raw ingested data
│   └── snapshots/              # Data snapshots
├── docs/                       # Documentation
│   ├── MASTER_SPECIFICATION.md # Master technical blueprint
│   ├── ARCHITECTURE.md         # System-wide architecture diagram (this file)
│   ├── methodologies/          # Quant methodology whitepapers
│   ├── plans/                  # Implementation plans
│   └── runbooks/               # Operational runbooks
├── skills/                     # Agent skill definitions
├── pikachu_dash.py             # Dash app entry point
└── pikachu.py                  # Root entry point
```

---

## Component Architecture

The project is structured around a strict separation of concerns, broken down into the following key packages:

### 1. Core Infrastructure (`src/core/`)
*   **Role**: Shared infrastructure services consumed by all other packages.
*   **Key Modules**:
    *   `settings.py` — Centralized `AppSettings` via pydantic-settings (credentials, paths, env config).
    *   `llm_providers.py` — Universal **LiteLLM Gateway** (`LiteLLMProvider`) supporting 100+ LLMs (Anthropic Claude, OpenAI GPT, DeepSeek, Google Gemini, Groq, Ollama) with automated fallback routing and unified tool-calling.
    *   `agent_graph.py` & `agentic_workflow.py` — LangGraph-compiled multi-round tool loops and 7-stage research-to-approval workflow.
    *   `llm_agent.py` / `llm_tools.py` — Agent orchestration and tool registries.
    *   `oms.py` — Abstract Order Management System interface (`TradeInitiationRequest`).
    *   `alert_engine.py` — Alerting and notification infrastructure.
    *   `date_engine.py` — Trading calendar and date utilities.
    *   `economic_calendar.py` — Economic event calendar management.
    *   `task_manager.py` — Centralized **Background Task Manager** (`TaskManager`): Process-based asynchronous worker pool, OS-level instant task kill switch (`psutil` PID termination), job registry, disk result caching, and UI auto-reconnection.
    *   `trade_ideas_db.py` — Trade idea storage and retrieval.
    *   `oauth2.py` / `api_gmail.py` — Authentication and email integration.

### 2. Data Hub (`src/data/`)
*   **Role**: Handles all data ingestion, caching, storage, and access.
*   **External Providers**: Bloomberg (pdblp), WindPy, Yahoo Finance, AkShare (A-share/PBOC/SAFE/Customs data), Crawl4AI (dynamic web scraping), and OpenBB/AkShare public fallback.
*   **Storage**: Primary operational database schemas (`pikachu_v2`, `macro_data`, `daily_data`, `riskv`) on Synology MariaDB 10.11 (`192.168.8.113:3307`), with DuckDB / Parquet offline fallback.
    *   *Storage Architecture & Performance Governance*:
        *   **C-Connector Driver**: Uses `mariadb+mariadbconnector` natively, unlocking 2.5x–13x throughput acceleration over Tailscale/PyMySQL.
        *   **Index Hygiene & Lean Footprint**: `daily_prices` relies on composite index `idx_symbol_date_field` (`symbol`, `trade_date`, `field`), deprecating redundant sub-indexes to minimize B-tree memory bloat.
        *   **Page Compression**: Heavy time-series and JSON blob tables (`curve_objects`, `daily_prices`) leverage `ROW_FORMAT=COMPRESSED KEY_BLOCK_SIZE=8` to maximize InnoDB buffer pool efficiency.
        *   **Flush Optimization**: Configured with `innodb_flush_log_at_trx_commit = 2` for high-throughput batch pipeline execution.
*   **Sub-packages**:
    *   `access/` — **Unified Data Access Object (DAO)** layer:
        *   `facade.py` — Single governed entry point (`from src.data import dao`) with typed access policies, snapshot context, and transparent egress column preservation.
        *   `reference.py` — **Reference & Symbology Domain**: Enforces the Single Canonical Identifier Principle (`resolve_canonical_symbol`, `CANONICAL_TICKER_MAP`), mapping caller shorthands (`USDJPY`, `USD/JPY`, `SPX`, `US10Y`, `FED_RATE`) to canonical storage keys (`USDJPY Curncy`, `SPX Index`, etc.).
        *   `query.py` — Coordinates versioned queries, cache freshness SLA targets, and fallback mechanisms.
        *   `contracts.py` — Versioned dataset policy contracts.
        *   `datasets.py` — Macro & rate governance datasets, including `macro.taylor.inputs.latest_all` (live 100% database-driven policy rates from `curve_objects` and Bloomberg series).
        *   `trading.py` — Mediates trade execution data with the OMS.
    *   `macro_nfp_fetcher.py` — Point-in-time public FRED CSV ingestion for NFP nowcasting (`PAYEMS = USGOOD + CES0800000001 + USGOVT`), BLS 12th-day survey week alignment (`ICSA`), first-Friday release calendar rules, and local Parquet caching (`data/cache/macro/`).
    *   `analytics/` — Data-layer analytics: `event_impact.py`, `momentum.py`, `risk_metrics.py`, `time_series.py`.
    *   `korea_flows/` — Korea capital market participant flows engine.
*   **Best Practice**: Tabs and Engines should **never** make direct raw SQL queries or direct API calls to Bloomberg/Wind. They must access data through the DAO layer (`dao.market.history`, `dao.datasets.load`, `dao.reference.instruments`), which handles caching, canonical symbology normalization, fallback, and quality checks.

### 3. Strategies & Signals (`src/strategies/`)
*   **Role**: Trading signal generation, macro frameworks, and systematic strategy logic.
*   **Key Modules**:
    *   `macro_framework.py` / `macro_scoring.py` / `macro_runner.py` — Macro regime identification and scoring.
    *   `signal_engine.py` / `signal_registry.py` / `signal_base.py` — Signal generation infrastructure.
    *   `event_playbook.py` — Event-driven trade playbooks.
    *   `turn_detector.py` — Market turning point detection (funding turns: quarter-ends, month-ends, Golden Week, Chuseok).
    *   `seasonality_scanner.py` — Seasonal pattern analysis across 13 cross-asset universes.
    *   `financial_data.py` — Fundamental data processing.
    *   Domain strategies: `fwdscanner.py` (FX Forward Scanner, CIP basis dislocations, and forward-forward slice boundaries), `krw_flow_basket.py`, `rates_fx_signals.py`, CBBC/Warrants (`CBBC.py`, `Warrant_sql.py`).

### 4. Analytics & Engines (`src/dashboard/engines/` and `src/analytics/engines/`)
*   **Role**: The "brain" of the platform. Converts raw data into tradable signals and analytics for dashboard consumption.
*   **Institutional QuantLib Core Engines (`src/analytics/engines/`)**:
    *   `base_ql_engine.py` — Standard institutional base class (`BaseQuantLibEngine`) enforcing parameter completeness (`required_fields`), runtime data encapsulation, and Zero-Mock compliance.
    *   `swap_pricing_engine.py` — Institutional QuantLib Vanilla Fixed-vs-Floating IRS engine (`ql.VanillaSwap`, `ql.DiscountingSwapEngine`) with multi-curve architecture (OIS CSA discounting vs. floating index forecasting), exact par swap rate resolution, and 8-pillar key-rate bucket DV01 sensitivities.
    *   `swaption_pricing_engine.py` — Institutional QuantLib European Swaption engine (`ql.Swaption`, `ql.EuropeanExercise`, `ql.BachelierSwaptionEngine`) with normal volatility quoting, underlying swap annuity (PVR01), and analytical Vega.
    *   `bond_pricing_engine.py` — QuantLib Fixed Rate Bond engine (`ql.FixedRateBond`, `ql.DiscountingBondEngine`) for clean/dirty pricing, accrued interest, Macaulay/modified duration, and convexity.
    *   `option_pricing_engine.py` — QuantLib European Option engine (`ql.AnalyticEuropeanEngine`, `ql.BlackScholesMertonProcess`) with complete analytical Greeks (Delta, Gamma, Vega, Theta, Rho).
*   **Analytics & Strategy Engines**:
    *   `macro_monitor_engine.py` — Processes macro data into regime probabilities (Expansion, Slowdown) and Financial Conditions Indices (FCI). [Read the BNP Macro Methodology](../03_methodologies/BNP_MarFA%20Macro.md).
    *   `nfp_feature_engine.py`, `nfp_predictor_engine.py`, & `macro_inflation_nfp_bridge.py` — Point-in-time US Nonfarm Payrolls nowcasting suite: causal expanding-window standardization, 3-factor PCA/Ridge DFM, dual-track `ElasticNetCV` + 3-sector bottom-up ensemble, empirical 80% prediction intervals, Beveridge curve $V/U$ slack, and 4-quadrant inflation-labor regime classification (`/nfp-nowcast`). [Read the NFP Nowcasting Methodology](../03_methodologies/NFP_Nowcasting_Methodology.md).
    *   `roll_monitor_engine.py` — Evaluates quoted outright forward points vs. realized sequential rolling points, computing roll alpha, basis diffs, and multi-tenor performance.
    *   `rates_curve_engine.py` — Wraps QuantLib to construct zero curves, forward curves, and pricing structures.
    *   `relative_value_engine.py` — Computes Z-scores, cointegration, and pair-trading signals.
    *   `portfolio_engine.py` — Portfolio construction and analytics.
    *   `fxvol_engine.py` — FX volatility surface analytics.
    *   `idea_engine.py` / `trade_idea_funnel_engine.py` — Trade idea pipeline.
    *   `kronos_engine.py` — ML-based regime detection.
    *   `pdf_to_markdown_engine.py` — Document processing for research ingestion.

### 5. Pricing Models (`src/pricing/`)
*   **Role**: Domain-specific pricing and valuation implementations. Rates and fixed income engines (with the explicit exception of `SingaporeRatesEngine`) are powered by native QuantLib C++ kernels.
*   **Key Modules**:
    *   `swap_pricer.py` — Rates derivatives pricer delegating directly to `SwapPricingEngine` for vanilla IRS par rate resolution, NPV, and portfolio DV01 laddering, alongside basis swap analysis.
    *   `swaption_pricer.py` — Swaption volatility surface interpolator delegating directly to `SwaptionPricingEngine` for Bachelier normal option pricing.
    *   `bond_rv.py` — Sovereign bond relative value engine utilizing `ql.CashFlows.zSpread` and `ql.ZeroCurve` for exact semi-annual compounding z-spreads, alongside CTD futures basket analysis.
    *   `ir_curves.py` — Interest rate curve bootstrapping (QuantLib).
    *   `rates/butterfly_engine.py` — Spot & forward butterfly curvature engine (2s5s10s, 1s2s5s) with convexity/concavity flags.
    *   `rates/singapore_rates_engine.py` — Domain-specific Singapore rates pricer: piecewise forward slice pricing (`1m1m`, `3m3m`, `6m6m`, `1y1y`), S$NEER basket yields, and SORA/SOFR spreads.
    *   `rates/interbank_liquidity_engine.py` — Unified Singapore & India interbank liquidity engine: SORA vs. MAS Standing Facility corridor, RBI LAF policy corridor (MSF, Repo, SDF), WACR/TREPS/MIBOR spreads, system liquidity surplus/deficit, and NDOIS IMM mispricing.
    *   `mc_options_pricer.py` / `mc_fx_forward.py` / `mc_price_paths.py` — Monte Carlo pricing framework.
    *   `ql_opt.py` / `ql_rates.py` — QuantLib options and rates wrappers.
    *   `fx_carry_model.py` / `fx_carry_data.py` — FX carry trade analytics.
    *   `demark.py` — DeMark sequential indicator implementation.
    *   `bfix_engine.py` — BFIX fixing analytics.
    *   Sub-packages: `curves/` (yield curve construction), `models/` (model implementations).

### 6. Institutional Research RAG, Data Catalog & Flows Intelligence (`src/rag/`)
*   **Role**: Sell-side multi-modal research ingestion, zero-latency sidecars, 25-source institutional data catalog, 14-feed fixed income microstructure flows, hybrid search, Unified DAO trade blotter, and central bank rhetoric scoring.
*   **Key Modules**:
    *   `catalog/institutional_catalog.py` & `schemas/data_catalog.py` — **MSF Institutional 25-Source Data Catalog Registry**: Strongly typed registry covering 6 domains: Macro & Central Banks (FRED, BLS, ECB, BoE, Bundesbank, ONS, Eurostat, BIS, OECD, IMF, World Bank, Japan e-Stat/BoJ, MAS, BOK, RBI), Rates & Curves (Unified DAO), Flows & Microstructure (Flows API), Corporate Filings (SEC EDGAR, Companies House, EDINET, OpenDART), Dealer Research (Agent Hub), and News/Events (Wires, Macro Calendar, Yahoo Finance).
    *   `catalog/institutional_catalog.py` (`flows_api`) — **Fixed Income Microstructure Suite (14 Feeds)**: DTS TGA balance/fiscal flows, Fed Z.1 F.210/L.210 demand by holder category, MSPD Table 5 STRIPS, JPM auction tails & bidder splits, constant-maturity bill spreads, Treasury buybacks/WAM, central bank balance sheets (Fed/ECB/BoE/BoC/BoJ/RBA), CFTC COT/TFF futures positioning, CIP FX hedge carry, JPM/TRACE liquidity dispersion, money markets (SOFR/repo), Primary Dealer FR2004 inventory, and TIC foreign holdings.
    *   `synthesis/sidecar_store.py` — High-speed in-memory sidecar catalog and document registry (`data/processed/<DocID>/`).
    *   `schemas/trade_idea.py` & `schemas/hawk_dove.py` — Pydantic quantitative schemas and strict abstention gates (`ABSTAIN_LOW_CONFIDENCE`).
    *   `extractors/trade_normalizer.py` — Trade normalization and pricing formula verification (FX Outrights, Garman-Kohlhagen Options, IRS).
    *   `pricing/dao_pricer.py` — Unified DAO Mark-to-Market valuation and real-time PnL blotters (Zero-Amadis).
    *   `scorers/hawk_dove_cascade.py` — 2-Tier Central Bank speech classifier (Heuristic Lexicon + Active LLM Arbiter).
    *   `retrieval/hybrid_search.py` & `retrieval/query_planner.py` — BM25 + Vector RRF ranking ($k=60$) with 90-day half-life recency decay, strategist persona resolution, and multi-source quantitative routing via `match_sources_for_query`.
    *   `src/dash_app/tabs/research_rag_tab.py` — Unified 6-subtab Research Portal with dedicated `🏛️ Institutional Data Catalog` explorer, real-time domain filtering, and grounded research consensus coupled with recommended flow feeds.

### 7. Risk Analytics (`src/risk/`)
*   **Role**: Risk measurement, scenario analysis, and monitoring.
*   **Key Modules**:
    *   `vol_analyzer.py` / `vol_carry_analyzer.py` / `vol_surface_fitting.py` — Volatility analytics suite.
    *   `positioning_engine.py` — Market positioning analysis.
    *   `mc_portfolio_risk.py` — Monte Carlo portfolio risk.
    *   `nonlinear_stress_engine.py` — Nonlinear stress testing.
    *   `tail_hedge_advisor.py` — Tail risk hedging recommendations.
    *   `macro_surprise_monitor.py` — Macro surprise tracking.
    *   `regime_detector.py` / `regime_transition_detector.py` / `regional_regime_detector.py` — Multi-level regime detection.
    *   `cta_momentum_engine.py` — CTA trend-following replication.
    *   `xva_engine.py` — XVA (Credit/Funding/Capital valuation adjustments).
    *   `taylor_rule_engine.py` — Taylor rule implementation for rate fair value.

### 8. Backtesting (`src/backtest/` and `backtest/`)
*   **Role**: Strategy backtesting and performance analysis.
*   **`src/backtest/`** — Core backtesting engines integrated with the platform:
    *   `portfolio_backtester.py` — Full QuantLib-based portfolio backtesting (FX, Swaps, Futures, Options).
    *   `event_study_engine.py` — Event-driven backtesting.
    *   `rates_rv_backtester.py` — Rates relative value backtesting.
    *   `nfp_validation_engine.py` — Causal expanding walk-forward NFP validator, Student-$t$ Diebold-Mariano test, empirical 80% coverage, and direct MSE-loss CSCV PBO auditor.
    *   `c_ws.py` — Custom worksheet backtesting.
*   **`backtest/`** (root) — Standalone backtesting framework with its own `engine.py`, `strategy.py`, `portfolio.py`, `optimization.py`, `visualization.py`, and `metrics.py`. Designed for independent use outside the dashboard.

### 9. Presentation Layer

The platform currently has **two parallel UI frameworks**:

#### Dash UI (Primary) — `src/dash_app/` and `pikachu_dash.py`
*   **Role**: The primary Dash-based UI framework.
*   **Mechanism**: `pikachu_dash.py` or `run_app_prod.py` initializes the Dash app and router. `src/dash_app/tabs/` contains 48 isolated, componentized tabs. `src/dash_app/components/` provides shared UI building blocks.
*   **Key Tabs**: FX Vol, Macro Monitor, NFP Nowcast (`/nfp-nowcast` in `src/dash_app/tabs/nfp_nowcast_tab.py` with `prevent_initial_call=True` cold-load deferral, regime window switcher, 4-model matrix, and live FRED telemetry), Rates, Cross-Asset, Curve Hub, Portfolio, QuantLib, Seasonality, Signal Radar, Trade Scanner, XVA, Research Portal RAG (`/research-rag`), Central Bank Policy (`/cb-policy`), and LLM Profiles (`/llm-profiles`).
*   **Global Task Center & Decoupled Execution**: Long-running scans (Rates RV, Cross-Asset RV pairs, Monte Carlo, Backtest) run asynchronously via `TaskManager`. A persistent header widget (`src/dash_app/components/task_center.py`) exposes active task count, elapsed timers, a slide-out drawer, and an instant OS-level 1-click **[✕ Kill]** button. Tabs re-attach or load finished results automatically upon return without losing state.

#### Persistent AI Copilot, Viewport Context & In-App SPA Navigation
*   **Role**: Embedded conversational intelligence assistant grounding quantitative analysis directly in the active dashboard view with multi-session persistence across browser reloads.
*   **Key Components**:
    *   `src/dash_app/components/copilot_widget.py` — Slide-out Mantine drawer UI with active profile badges, session switching panel, `+ New Chat` trigger, and hydration callback restoring active turns from disk on page refresh via `dcc.Store(id="copilot-active-session-id", storage_type="local")`.
    *   `src/core/copilot_session_manager.py` — Atomic server-side JSON session storage (`data/copilot_sessions/{id}.json`) with automated title derivation, timestamps, and master index (`index.json`).
    *   `src/core/copilot_context.py` — Viewport context resolver mapping all 51 dashboard routes. Dynamically extracts `url.pathname` and `master-ticker.value` and injects structured system instructions (`### CURRENT USER VIEWPORT CONTEXT`) into `run_copilot` so the agent understands the active screen.
    *   `assets/copilot_nav.js` — Client-side delegated click listener intercepting internal route links (`href.startsWith('/')`) in chat. Dispatches single-page route changes via `window.dash_clientside.set_props('url', { pathname: href })` without opening new tabs or triggering page refreshes.
    *   `scripts/verify_copilot_persistence.py` — 15-step authentic Playwright browser verification suite confirming persistence, in-app SPA jumping, and context grounding.

#### Streamlit UI (Legacy) — `src/dashboard/`
*   **Role**: The original Streamlit-based UI, still fully operational.
*   **Scope**: 46 tab files with parallel implementations of standard tabs. `src/dashboard/pikachu.py` (80KB) serves as the Streamlit entry point.
*   **Status**: Active but targeted for eventual consolidation into the Dash UI.

### 10. Supporting Packages

| Package | Role | Status |
|---|---|---|
| `src/models/kronos/` | ML-based regime detection model | Active |
| `src/ai_quant_lab/` | ML model serving (`ml_service.py`) | Active |
| `src/vision_quant/` | Image-based quant scoring (`scorer.py`, `utils.py`) | Active |
| `src/agents/` | Agent prompt definitions for code review workflows | Active |
| `src/metrics/` | *(Empty — placeholder)* | Unused |
| `src/presentation/` | *(Empty — placeholder)* | Unused |

---

## Operational Tooling

### Scripts (`scripts/`)
75 operational scripts covering:
*   **Data Population**: `populate_ir_fx.py`, `populate_curve_objects.py`, `populate_historical_curves.py`, `update_universes_full.py`.
*   **Migrations**: `migrate_db_v2.py`, `run_db_migrate_cross.py`, `scripts/migrations/`.
*   **MCP Servers**: `bloomberg_mcp.py`, `fred_mcp.py`, `mysql_mcp.py`.
*   **Verification**: `data_integrity_check.py`, `verify_curve_registry.py`.
*   **Analysis**: `option_pnl_attribution.py`, `portfolio_pnl_attribution.py`, `trade_valuation.py`.

### Configuration (`config/`)
*   `curve_registry.json` — Master curve definition registry.
*   `data_contracts/` — Data contract specifications.
*   `.env.example` — Environment variable template.

### Tests (`tests/`)
Test suites mirroring the `src/` package structure: `tests/backtest/`, `tests/core/`, `tests/dashboard/`, `tests/data/`, `tests/pricing/`, `tests/rates/`, `tests/risk/`, `tests/strategies/`, `tests/architecture/`, `tests/security/`.

---

## Core Methodologies

The quantitative engines in this project are built on established institutional research frameworks. The original methodology documents and whitepapers are consolidated in the `docs/03_methodologies/` directory.

*   [Methodologies Index](file:///u:/PythonN/docs/03_methodologies/README.md)
*   **Key Models**:
    *   **Macro Regimes**: BNP Paribas MarFA Macro Regime Identification.
    *   **CTA Momentum**: UBS Q-Series CTA replication.
    *   **Statistical Arbitrage**: Deutsche Bank Mean Reversion & Factors.

## Adding a New Feature

When adding a new feature or tab to the platform, follow this sequence:
1.  **Data**: Add the required symbols/tickers to the DuckDB `ticker_registry`. Ensure `src/data/` fetchers are pulling and caching the data correctly. Define data contracts in `config/data_contracts/` if needed.
2.  **Strategy (if applicable)**: If the feature involves signal generation, add the logic to `src/strategies/` with a base class from `signal_base.py` and register it in `signal_registry.py`.
3.  **Engine**: Build a new calculation engine in `src/dashboard/engines/` that consumes data through the DAO layer (`src/data/access/facade.py`) and outputs structured DataFrames or dictionaries. Write unit tests for the engine logic.
4.  **UI Tab**: Create a new tab file in `src/dash_app/tabs/` that imports the engine, defines the Dash layout, and maps callbacks to the engine's methods.
5.  **Router**: Register the new tab in `pikachu_dash.py` (or the Dash router configuration).

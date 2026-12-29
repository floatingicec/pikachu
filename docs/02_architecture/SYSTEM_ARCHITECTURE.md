# System Architecture

This document serves as the "North Star" for the Pikachu quantitative analytics and dashboard platform. It outlines how data flows from external providers into the dual storage engine and analytical data hub, gets processed by domain-specific engines, and is served across `103` dashboard routes (`57` routed targets / `60` tab modules / `346` callbacks) via Dash and the DAO-first MCP server (`pikachu-quant-mcp`).

## Institutional Standards (V2.9.1)
- **AI Copilot Orchestration & DAO-First MCP (`src/core/capabilities/`, `src/core/copilot_commands.py`, `src/gateway/mcp_server.py`, `run_mcp_server.py`)**: 2-step dynamic discovery (`discover_capabilities` / `invoke_capability`) over `32` read-only DAO-first engines across `9` domains (`fx`, `vol`, `rates`, `macro`, `risk`, `portfolio`, `backtest`, `signals`, `agents`), typed Dash Page-Command Bus (`copilot-page-command` / `copilot-page-context`), DAO-centralized Perplexity Sonar web fallback (`src/data/access/providers/perplexity.py`), and JSON-RPC 2.0 MCP over stdio/loopback HTTP (`16` tools, `4` resources) plus Waitress-safe external MCP client loader (`src/core/mcp_client.py`).
- **3-Layer Quantitative Pricing Architecture**: `src/pricing/common/` (Layer 1 shared `MarketEnvironment`, `ValuationResult`, `PricerProtocol`, QuantLib `JointCalendar`, static Butterfly/Calendar no-arbitrage checks, 2nd-order Greek P&L attribution) → `src/pricing/{rates,fx,commodities,vol}/` (Layer 2 specialist adapters & PEP 562 lazy facades) → `src/pricing/registry.py` (Layer 3 cross-asset book revaluation & scenario stress). See `docs/02_architecture/THREE_LAYER_PRICING_ARCHITECTURE.md`.
- **Compliance**: All components must pass the 4 Mandatory Audit Gates (Mathematical Precision, Economic Utility, Parametric Robustness, and Financial Sanity) evaluated by the 8-Expert Institutional Auditor Council (`8/8` `verify_issues_eliminated.py`, `60/60` tabs imported cleanly).
- **Strict Zero-Mock Policy**: Strictly enforced across all `103` dashboard routes / `57` routed tab targets and backend calculation engines. When DAO market data is unavailable or unpopulated, components must signal `DataStatus.UNAVAILABLE` with an actionable warning banner.
- **Dual Storage Dialect Neutrality & Canonical Ordering**: Primary production uses MariaDB (`pikachu_v2` on `192.168.8.113:3307`), with zero-config standalone fallback to SQLite (`data/db/market.db`). Staging queries bind `id_col = "rowid" if dialect == "sqlite" else "id"`, and MariaDB reads order by canonical authority (`dataset_version IS NOT NULL`, `COALESCE(ingested_at, created_at)`, `close_price`, `id`) so stale legacy `OHLC` rows never shadow newer canonical records.
- **PyArrow Pushdown Filtering**: PyArrow dataset filters on `date32[day]` columns enforce Python `datetime.date` typing, bypassing DuckDB random seek latency over network shares.
- **Sub-Millisecond Dynamic Routing**: Module hot-reloading in `src/dash_app/router.py` is guarded with `DASH_HOT_RELOAD` to ensure $<1\text{ms}$ route latency.
- **TDD (Test-Driven Development)**: Mandatory; every fix must have a reproducing test.
- **Path Portability**: Use `PROJECT_ROOT` (`C:\PythonN`) and `pathlib`. No hardcoded absolute or SMB paths.
- **Circuit Breakers & TLS Hygiene**: Mandatory for all DAO calls; public HTTP fetchers (`CFTC`, `FRED`, `Yahoo`) use `requests.get(..., verify=True)` (`certifi` TLS) with per-host negative-cache cooldowns and intraday unclosed-today calendar capping (`utc_now.hour < 22`).
- **Ticker Registry**: All assets resolved via `src/core/dao/registry.py`.

## High-Level Data Flow

```mermaid
graph TD
    %% Data Sources
    subgraph "External Providers & Institutional Feeds"
        BBG[Bloomberg / pdblp]
        IBKR[IBKR TWS Read-Only: ES/NQ/ZN/ZF/ZT OI & FOP Chains]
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
        OMS[OMS Abstraction]
        Copilot[LangGraph ReAct Copilot]
        TaskManager[Background Task Manager & Process Workers]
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
    subgraph "Presentation Layer (101 Routes / 60 Tab Modules / 10 Groups)"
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
├── src/                        # All source packages
│   ├── core/                   # Infrastructure: settings, LiteLLM gateway, LangGraph, OMS, alerts
│   ├── data/                   # Data hub: ingestion, DAO, analytics
│   │   ├── access/             # Unified DAO layer (facade, query, contracts, trading)
│   │   ├── analytics/          # Data-layer analytics (momentum, risk metrics, events)
│   │   └── korea_flows/        # Korea capital market flows engine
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
    *   `llm_providers.py` — Multi-provider LLM gateway (Anthropic, OpenAI, DeepSeek, SiliconFlow, Google Gemini, Groq, Perplexity Sonar, Ollama, LiteLLM) with automated failover routing and unified tool-calling.
    *   `copilot_graph.py`, `copilot_commands.py`, `copilot_ui_tools.py`, `tool_schema.py` — LangGraph ReAct Copilot with strict Pydantic v2 tool schemas (zero `kwargs` wrapping), typed Page-Command Bus (`configure_backtest_page`), and SiliconFlow `profile_to_provider_config()` support.
    *   `capabilities/` (`__init__.py`, `registry.py`, `fx_vol.py`, `rates_macro.py`, `risk_portfolio_signals.py`) — Unified thread-safe Capability Registry exposing `32` lazy-loaded, read-only DAO-first quant engines across `9` domains via `discover_capabilities` and `invoke_capability`.
    *   `mcp_client.py` & `src/gateway/mcp_server.py` (`run_mcp_server.py`, `config/mcp_servers.json`) — DAO-first read-only MCP server (`pikachu-quant-mcp`: `16` tools, `4` resources over stdio and loopback Flask HTTP `127.0.0.1:8055`) and Waitress-safe external MCP client loader (`HTTPMCPClient`, `StdioMCPClient`, `MCPClientManager`).
    *   `agent_graph.py` & `agentic_workflow.py` — LangGraph-compiled multi-round tool loops and 7-stage research-to-approval workflow.
    *   `llm_agent.py` / `llm_tools.py` — Agent orchestration and DAO-backed tool registries (zero direct Bloomberg or Streamlit imports).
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
    *   `c_ws.py` — Custom worksheet backtesting.
*   **`backtest/`** (root) — Standalone backtesting framework with its own `engine.py`, `strategy.py`, `portfolio.py`, `optimization.py`, `visualization.py`, and `metrics.py`. Designed for independent use outside the dashboard.

### 9. Presentation Layer

The platform currently has **two parallel UI frameworks**:

#### Dash UI (Primary) — `src/dash_app/` and `pikachu_dash.py`
*   **Role**: The primary Dash-based UI framework.
*   **Mechanism**: `pikachu_dash.py` or `run_app_prod.py` initializes the Dash app and router. `src/dash_app/tabs/` contains 48 isolated, componentized tabs. `src/dash_app/components/` provides shared UI building blocks.
*   **Key Tabs**: FX Vol, Macro Monitor, Rates, Cross-Asset, Curve Hub, Portfolio, QuantLib, Seasonality, Signal Radar, Trade Scanner, XVA, Research Portal RAG (`/research-rag`), Central Bank Policy (`/cb-policy`), and LLM Profiles (`/llm-profiles`).
*   **Global Task Center & Decoupled Execution**: Long-running scans (Rates RV, Cross-Asset RV pairs, Monte Carlo, Backtest) run asynchronously via `TaskManager`. A persistent header widget (`src/dash_app/components/task_center.py`) exposes active task count, elapsed timers, a slide-out drawer, and an instant OS-level 1-click **[✕ Kill]** button. Tabs re-attach or load finished results automatically upon return without losing state.

#### Persistent AI Copilot, Page-Command Bus, Dynamic Orchestration & In-App SPA Navigation
*   **Role**: Embedded conversational intelligence assistant grounding quantitative analysis directly in the active dashboard view, automating page workflows, orchestrating 32 backend quant engines, and persisting sessions across browser reloads.
*   **Key Components**:
    *   `src/dash_app/components/copilot_widget.py` — Slide-out Mantine drawer UI with active profile badges, session switching panel, `+ New Chat` trigger, multi-chart rendering, `copilot-page-command` dispatch, and disk hydration via `dcc.Store(id="copilot-active-session-id", storage_type="local")`.
    *   `src/core/copilot_commands.py` — Typed `CopilotPageCommand` contract, route/horizon normalizers, matrix row matching, and `VALID_ROUTES` synchronization with `router.TAB_MAP` (`103` routes). Drives `/backtest` Single and Cross-Asset Matrix (1W–3M FX Carry) panels with command-ID deduplication.
    *   `src/core/capabilities/` — Unified Capability Registry (`32` read-only DAO-first engines across `9` domains) exposed via `discover_capabilities` and `invoke_capability` to both the embedded Copilot (`26` bound tools) and `pikachu-quant-mcp` (`16` MCP tools, `4` resources).
    *   `src/core/copilot_session_manager.py` — Atomic server-side JSON session storage (`data/copilot_sessions/{id}.json`) with automated title derivation, timestamps, and master index (`index.json`).
    *   `src/core/copilot_context.py` — Viewport context resolver mapping active `url.pathname`, `master-ticker.value`, and route-matched `copilot-page-context` (`page_state`) into structured `### CURRENT USER VIEWPORT CONTEXT` instructions for `run_copilot`.
    *   `src/data/access/providers/perplexity.py` & `src/data/access/facade.py` — DAO-centralized `PerplexityWebProvider` (bounded TTL cache, fail-closed without `PERPLEXITY_API_KEY`), opt-in Research RAG web fallback (`allow_web_fallback=True`), and dataset parent-contract auto-fetch-on-miss for `free.*` / `macro.china.*` view IDs.
    *   `assets/copilot_nav.js` — Client-side delegated click listener intercepting internal route links (`href.startsWith('/')`) in chat via `window.dash_clientside.set_props('url', { pathname: href })`.
    *   `scripts/verify_copilot_persistence.py` — 15-step authentic Playwright browser verification suite confirming persistence, in-app SPA jumping, and context grounding.

#### J.P. Morgan (FINOS) Perspective WebAssembly OLAP Grid (`src/dash_app/components/perspective_grid.py`)
*   **Role**: Zero-new-`pip`-dependency interactive financial datagrid, 2D pivot table, heatmap, and treemap viewer embedded in Dash via Apache Arrow IPC (`pyarrow`) + browser WebAssembly (`@finos/perspective`).
*   **Key Components**:
    *   `src/dash_app/components/perspective_grid.py` — Serializes `pd.DataFrame` / `Styler` objects into base64 Apache Arrow IPC streams (`dataframe_to_arrow_b64`), auto-detects financial signal columns (`Carry`, `Z-Score`, `Composite`, `Basis`, `bps`, `Jump`, `Slope`, `pts_per_day`, `PnL`, `Return`, `$`) for positive/negative color bars and heatmap gradients (`infer_perspective_config`), and exposes `.data` / `.columns` on `PerspectiveGridContainer` for backward compatibility.
    *   `assets/perspective_bridge.js` & `assets/perspective_theme.css` — Lazily loads `@finos/perspective@3.1.3` (`Pro Dark` theme), serializes per-container WASM table mounts (`_pspMountQueue` + `_pspMountSeq`), powers a delegated 1-click Trader Toolbar (**Grid**, **Pivot / Group**, **Bar**, **Line**, **Scatter**, **Heatmap**, **Treemap**, **CSV**), orders `viewer.delete()` before `table.delete()` on teardown, and falls back seamlessly to a styled `dash_table.DataTable` with an offline badge and client-side CSV export when air-gapped.
    *   **Fleet-Wide Deployment (48/52 DataTable Tabs + Shared Renderers)**: Deployed across 48 tabs (138+ analytical tables via `create_perspective_grid` and drop-in `PerspectiveDataTable`) including `/` (`home_tab` Executive Cross-Asset Snapshot), `/quantlib`, `/backtest`, `/fx-carry`, `/fxvol`, `/rates`, `/rates-rv`, `/curve-hub`, `/cross-asset`, `/portfolio`, `/macro-monitor`, `/signal-radar`, `/trade-scanner`, `curve_hub_renderers.py`, and `rag_harvester_view.py`, while preserving 14 editable/selectable/callback-prop input tables on native `DataTable`.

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
*   `turn_overrides.json` — Persistent manual FX turn jump overrides (`by_date` and `by_signature`) for the LSEG `FWDS` Turn & Broken-Date engine.
*   `data_contracts/` — Data contract specifications.
*   `.env.example` — Environment variable template.

### Tests (`tests/`)
Test suites mirroring the `src/` package structure: `tests/backtest/`, `tests/core/`, `tests/dash_app/`, `tests/dashboard/`, `tests/data/`, `tests/pricing/`, `tests/rates/`, `tests/risk/`, `tests/strategies/`, `tests/architecture/`, `tests/security/`.

---

## Core Methodologies

The quantitative engines in this project are built on established institutional research frameworks. The original methodology documents and whitepapers are consolidated in the `docs/03_methodologies/` directory.

*   [Methodologies Index](file:///c:/PythonN/docs/03_methodologies/README.md)
*   **Key Models**:
    *   **Macro Regimes & Cycle Map**: BNP Paribas MarFA Macro Regime Identification + Orthogonal 69-Input Howard Marks Cycle Map (`src/data/cycle_map_inputs.py`) + Unified 498-Indicator PIT Lead-Lag Signal Factory (`src/analytics/lead_lag/`).
    *   **Multi-Asset Factor & Carry Baskets**: 18-CCY Citi Terms of Trade (`CTOT*`), Δ-Rate-Diff `(n, m)` sweeps, `7×5` Aggregation × Sizing Matrix, and 4-Regime P&L Cycle Diagnostics (`src/analytics/engines/factor_basket_lab.py`).
    *   **Multi-Dealer CTA Momentum & Reversals**: UBS Q-Series CTA replication + Barclays/SocGen Breakout Flip Triggers + BofA/GS TSMOM + Live CFTC COT + RAG Dealer Context (`src/risk/cta_multi_dealer_engine.py`).
    *   **Statistical Arbitrage & Information Capture**: Deutsche Bank Mean Reversion & Factors + 3-Way RRF Research RAG with Bloomberg Commentary & Google Trends (`src/rag/`).

## Adding a New Feature

When adding a new feature or tab to the platform, follow this sequence:
1.  **Data**: Add the required symbols/tickers to the DuckDB `ticker_registry`. Ensure `src/data/` fetchers are pulling and caching the data correctly. Define data contracts in `config/data_contracts/` if needed.
2.  **Strategy (if applicable)**: If the feature involves signal generation, add the logic to `src/strategies/` with a base class from `signal_base.py` and register it in `signal_registry.py`.
3.  **Engine**: Build a new calculation engine in `src/dashboard/engines/` that consumes data through the DAO layer (`src/data/access/facade.py`) and outputs structured DataFrames or dictionaries. Write unit tests for the engine logic.
4.  **UI Tab**: Create a new tab file in `src/dash_app/tabs/` that imports the engine, defines the Dash layout, and maps callbacks to the engine's methods.
5.  **Router**: Register the new tab in `pikachu_dash.py` (or the Dash router configuration).

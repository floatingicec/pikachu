# Master Technical Specification & System Architecture Blueprint
**Pikachu — Quantitative Macro Analytics, Pricing & Backtesting Platform**

> [!NOTE]
> This master document provides a comprehensive, self-contained technical specification for the platform. It details system architecture, layer contracts, data schemas, mathematical pricing formulas, backtesting algorithms, and step-by-step rebuild instructions.

---

## 1. System Overview & Technology Stack

## Institutional Standards (V2.9.0)
- **3-Layer Quantitative Pricing Architecture (`dec19threelayers`, V2.9.0)**:
  - **Layer 1 Shared Quant Kernel (`src/pricing/common/`)**: Immutable `MarketEnvironment` (single-shot `from_dao()` preferring `USD_SOFR_OIS` + pure in-memory `.bump()` shocks), typed `BaseInstrument` & `ValuationResult` contracts, `PricerProtocol`, QuantLib dual-currency `JointCalendar` FX value dates (`fx_value_dates`), static Butterfly & Calendar no-arbitrage validator (`validate_vol_surface_arbitrage`), and exact 2nd-order Taylor Greek P&L Attribution (`compute_greek_pnl_attribution`, `compute_book_scenario_pnl`).
  - **Layer 2 Specialist Domain Packages & Thin Adapters**: `src/pricing/{rates,fx,commodities,vol}/` wrap existing verified pricers via PEP 562 lazy facades (zero legacy path breakage) + `RatesPricerAdapter`, `FxPricerAdapter`, and `CommoditiesPricerAdapter`.
  - **Layer 3 Registry & Cross-Asset Book Stress Lab**: `src/pricing/registry.py` (`price_instrument`, `price_book`) powers the interactive **🌐 3-Layer Cross-Asset Book Lab** in `/scenario` (`src/dash_app/components/cross_asset_book_lab.py`) and the live **Butterfly/Calendar No-Arb & JointCalendar Strip** on `/fxvol`. See `docs/02_architecture/THREE_LAYER_PRICING_ARCHITECTURE.md`.
- **IBKR TWS Read-Only Futures OI / FOP Provider & Live Futures Gamma (GEX) + Positioning Suite (V2.9.0)**:
  - Strictly `readonly=True` `ib_async` provider (`src/data/access/providers/ibkr.py`, CLI `scripts/sync_ibkr_futures_gamma.py`) for `ES1` (`ES`/CME), `NQ1` (`NQ`/CME), `TY1` (`ZN`/CBOT), `FV1` (`ZF`/CBOT), and `TU1` (`ZT`/CBOT), persisting daily futures OHLCV+OI (`futures_daily_oi`) and batched near-ATM FOP option chains (`futures_options_chain_eod`) exposed via DAO datasets `market.futures_oi.history` and `market.futures_options_chain.latest`.
  - `src/risk/futures_gamma_positioning_engine.py` & `src/dash_app/components/futures_gamma_positioning_view.py` (mounted inside `/cta`) deliver live Black-76 Dealer GEX profiles (`$M/1%` for ES1/NQ1; `$k DV01/1bp` + Gross Pin-Gamma for TY1/FV1/TU1), Gamma Flip, Call/Put Walls, and weekly CFTC TFF COT + daily CTA + `ΔPrice × ΔOI` composite positioning.
- **FX Exotics Structuring Suite (UBS Neo T-Pricer Parity) & Singapore Implied SGD Forward Slices (V2.9.0)**:
  - `src/pricing/fx_sabr_slv_pricer.py`, `fx_exotics_grid_engine.py`, `fx_dual_digital_pricer.py`, and `scripts/sync_fx_vol_smile_bbg.py` implement 5-pillar Residual-Spline-on-SABR (`0.0 bps` pillar fit), Breeden-Litzenberger static Digital & ERKO replication, 65/35 Multi-Tenor Dupire-LV/VV TS-SLV continuous barriers & touches, 2D Craig-Sneyd ADI Heston-SLV PDE, CB event-day variance clocks, and 2-pair Gaussian-Copula Dual Digitals (`83.9%` within UBS Neo Bid/Ask across 31 multi-moneyness sets).
  - `SingaporeRatesEngine.compute_piecewise_comparison` (`src/pricing/rates/singapore_rates_engine.py`, `singapore_rates_tab.py`) exposes **Implied SGD Rate** across all 7 forward slices (`1m1m–6m6m` live FX Swap CIP + `1y1y–5y5y` `SGD-OFFSHORE`, aligned to `USD_SOFR_OIS`).
- **6-Dealer RAG Research Harvester Fleet & Operational Hardening (V2.8.1)**:
  - **Expanded Institutional Coverage**: Supports 6 authenticated sell-side research portals — **JPMM**, **Citi Velocity**, **Goldman Sachs Marquee** (headed Chrome + silent SSO refresh via `/s/home`), **BNP Paribas Markets 360** (`PUT /contentportal/research-service/v1.1/research_documents` + `/evo/slink/` PDF capture), **Deutsche Bank Research** (`GET /research/api/1.0/research/latest?itemsPerPage=20` + `namedFileProxy` PDF capture), and **Morgan Stanley Matrix** (`portal-content-service` + `frontmatter`).
  - **Subscription-Aware Scope & 4-Layer Deduplication**: Every harvester merges the analyst's live portal subscription list (`discover_subscription_reports()`, tagged `from_subscription=True`) alongside the main feed and watchlist searches, enforcing `max_lookback_days` (14d) with 4-layer dedup (`report_id`, normalized title, `.manifest.json`, and post-download SHA-256).
  - **Organic Human-Like Pacing & Declarative Recipes**: `sample_human_delay()` enforces right-skewed Beta(2.0, 3.2) dwell intervals (`35s–180s`), initial 2.5–6.5s page-glance pauses, subtle scroll jitter, and 8–22s inter-portal switch delays across all 6 downloaders; **Teach Navigation** records browser sessions into deterministic YAML recipes (`config/harvester_recipes/<portal>.yaml`).
  - **Fleet Observability & Restart Reliability**: Persistent **Last Fleet Run** summary strip & per-card fetched/stored PDF counts in `/research-rag`, backed by `fleet_summary` trace spans; `SERVER_BOOT_ID` (`/healthz` `boot_id`) verification across `pika.ps1`, `scripts/restart_runner.py`, and `restart_modal.py`.
- **Compliance**: All components must pass the 4 Mandatory Audit Gates (Mathematical Precision, Economic Utility, Parametric Robustness, Financial Sanity) evaluated by the 8-Expert Institutional Auditor Council across 52 routes / 49 functional tabs.
- **Strict Zero-Mock Policy**: Strictly enforced across all 52 dashboard routes / 49 functional tabs, backend calculation engines, live LangGraph multi-agent debate (`/tagents`), portfolio optimization (`/portfolio`, `/skfolio`), live risk overlays (`src/strategies/risk_overlays.py`), Signal Radar (`/signal-radar`), Data Analysis (`/data-analysis`), and the read-only MCP/REST Gateway (`src/gateway/`). When DAO market data is unavailable or unpopulated, components must signal `DataStatus.UNAVAILABLE` with an actionable warning banner.
- **3-Track Audit Remediation & Critical Security Hardening (V2.7.2)**:
  - **QuantLib SWIG & Curve Precision**: Standardized `ql.Settings.instance().evaluationDate` across all 9 pricing/backtest engines; anchored `BondPricingEngine` `FlatForward` curves to `min(settle_date, bond.settlementDate())` with `settlement_days=0`; populated `Euribor6M` / IBOR weekend fixings in `SwapPricingEngine`; added canonical curve-key aliases (`EUR-ESTR→EUR-OIS`, `HKD-HIBOR→HKD-OIS`, `CNH-SHIBOR→CNH-OFFSHORE`, `SGD-SORA→SGD-OIS`, `KRW-MSB→KRW-3m-Offsh`) in `RatesRVScannerEngine`, payer/receiver IRS direction in `/rates`, and long-end tenors + DNT & Barrier Pricer sub-tab in `/quantlib`.
  - **UI & Parametric Robustness**: Zero-mock OTC FX volatility-shock Z-scores in `DataAnalysisEngine`, fast batched `UnifiedDAO` blotter + conviction chart in `/signal-radar`, safe multiline serialization + Sidebar Group resolution in `/page-editor`, 250 bps Gordon growth spread floor ($r - g \ge 2.5\%$) with explicit UI clamping alerts in `AIProfitabilityModel` / `/modelling`, dynamic benchmark-aware What-If sliders in `/equity`, and realistic DAO-backed KOSPI forward hedge targets + per-PID DuckDB lock fallback in `/korea-flows`.
  - **Security Hardening (ROADMAP §1–5)**: Removed hardcoded credentials (`config/.env.example`, `src/strategies/Warrant_sql.py`, verified `bootstrap.py`), eliminated `pickle.load`/`pickle.dump` in `src/dash_app/tabs/equity_tab.py` in favor of JSON/Parquet, parameterized SQL queries (`src/data/etf_flows.py`) and enforced regex identifier validation (`src/data/korea_flows/cache.py`), replaced `eval()` with safe AST / operator evaluators (`src/data/computed_registry.py`, `src/data/s_data_analysis.py`), and scoped the Windows `certifi` TLS fallback in `pikachu_dash.py` behind opt-in `PIKACHU_SSL_CERTIFI_FALLBACK` with `ssl.CERT_REQUIRED` and `check_hostname=True`.
- **Tier 0 Quantitative Engine Hardening (V2.7.1)**: Garman-Kohlhagen FX market-strangle & premium-adjusted delta conventions (`src/pricing/ql_opt.py`), calendar/butterfly & Dupire vol-surface arbitrage auditing (`src/risk/vol_surface_fitting.py`), 3-state Gaussian HMM regime clustering & transition probabilities (`src/risk/cross_asset_vol.py`, `src/risk/regime_transition_detector.py`), live funding-stress + HMM risk overlays (`src/strategies/risk_overlays.py`), and Engle-Granger/Johansen VECM + OU half-life pair scanning (`src/strategies/cross_fx_vecm.py`).
- **Dual Storage Dialect Neutrality**: Primary production uses MariaDB (`pikachu_v2`), with zero-config standalone fallback to SQLite (`data/db/market.db`). Staging queries bind `id_col = "rowid" if dialect == "sqlite" else "id"`.
- **PyArrow Pushdown Filtering**: PyArrow dataset filters on `date32[day]` columns require Python `datetime.date` objects, bypassing DuckDB random seek latency over SMB/network shares.
- **Router Hot-Reload Safety**: Guard `importlib.reload()` behind `if os.environ.get("DASH_HOT_RELOAD") == "1":` to maintain $<1\text{ms}$ routing.
- **TDD (Test-Driven Development)**: Mandatory; every fix must have a reproducing test.
- **Path Portability**: Use 'PROJECT_ROOT' and 'pathlib'. No hardcoded absolute paths.
- **Circuit Breakers**: Mandatory for all DAO calls to prevent UI cascades.
- **Ticker Registry**: All assets resolved via 'src/core/dao/registry.py'.

Pikachu is an institutional-grade quantitative platform designed for macro trading, FX/Rates options pricing, risk management, and portfolio backtesting across 52 dashboard routes and 49 functional tabs.

### Technology Stack
- **Core Language**: Python 3.12+
- **Quantitative Engine**: QuantLib (SWIG Python bindings)
- **Currency Basket & Pricing Engines**: Multi-Currency Geometric Basket Engine (`src/analytics/engines/currency_basket_engine.py`), PBOC Fixing Predictor (`src/pricing/bfix_engine.py`), Anchor FX Cross Triangulation & Forward CIP Curves (`CFETS`, `SGD`, `THB`, `TWD`, Custom)
- **AI & Time-Series Foundation Models**: Amazon Chronos-Bolt, Nixtla StatsForecast, Kronos Foundation Model
- **Multi-Model LLM Gateway & Orchestration**: LiteLLM (100+ LLM Backends with Failover), LangGraph (7-Stage Agentic Research Graph)
- **Document Intelligence**: IBM Docling (`TableFormer` for multi-column broker reports), Microsoft MarkItDown
- **Data Access & Storage**: Dual Storage Engine (MariaDB 10.11+ / SQLite 3) + PyArrow Analytical Parquet + DuckDB
- **User Interface**: Plotly Dash + Dash Mantine Components (DMC) + Dash Bootstrap Components, Streamlit
- **Data Processing**: Pandas, NumPy, SciPy, PyArrow
- **Settings & Config**: `pydantic-settings`, PyYAML
- **Test Framework**: Pytest + Playwright Browser Automation


---

## 2. System Architecture & Directory Map

```
u:\PythonN\
├── fin_workflow.md             # Master Financial Practitioner Workflows (mirrors docs/04_workflows/financial_workflows.md)
├── workflow.md                 # Master System Integrity, UAT & Database Health Guide (mirrors docs/04_workflows/operational_uat.md)
├── TODO.md                     # Project backlog & roadmap enhancements (mirrors docs/01_product/ROADMAP.md)
├── docs/                       # Diataxis Standardized Documentation Suite
│   ├── 01_product/             # PRD.md, ROADMAP.md
│   ├── 02_architecture/        # SYSTEM_ARCHITECTURE.md, MASTER_SPECIFICATION.md, DATA_INGESTION.md
│   ├── 03_methodologies/       # Peer-reviewed quantitative methodologies
│   ├── 04_workflows/           # Financial & operational UAT workflows
│   ├── 05_reference/           # API contracts, schemas & pricer interfaces
│   ├── 06_runbooks/            # Operational runbooks (deployment, bloomberg)
│   └── 07_archive/             # Historical audit logs, walkthroughs, legacy plans
├── src/                        # Production Source Code
│   ├── core/                   # Infrastructure: settings, LiteLLM gateway, LangGraph agents, OMS
│   ├── data/                   # Data Access Object (DAO) & storage
│   ├── pricing/                # 3-Layer Quant Pricing: common/ (MarketEnv/Contracts/Calendars/No-Arb/PnL), rates/, fx/, commodities/, vol/, registry.py
│   ├── backtest/               # Backtesting engines (Portfolio, Event Study, RV)
│   ├── dashboard/              # Dashboard calculation engines (Chronos-Bolt, Docling, Kronos)
│   ├── dash_app/               # Dash application tabs & UI callbacks
│   ├── risk/                   # Volatility analyzer & scenario risk
│   └── strategies/             # Trading signals & strategy adapters
├── tests/                      # Pytest Test Suites
│   ├── core/                   # LiteLLM provider & agent graph tests
│   ├── dashboard/              # Chronos-Bolt, Docling & UI tests
│   ├── pricing/                # StatsForecast & options/swap pricer tests
│   ├── backtest/               # Backtest unit & integration tests
│   └── data/                   # DAO staleness & query tests
├── run_ingestion.py            # Governed market data ingestion CLI
├── pikachu_dash.py             # Dashboard application entrypoint
└── requirements.txt            # System dependencies
```

---

## 3. Layer Specifications & Contracts

### 3.1 Core Layer (`src/core/`)
- **`settings.py`**: Manages environment variables and application paths using `pydantic-settings`.
- **`llm_providers.py`**: Universal LLM Gateway featuring `LiteLLMProvider(BaseProvider)` supporting 100+ LLMs (Anthropic Claude, OpenAI GPT, DeepSeek, Google Gemini, Groq, local Ollama) with automated failover routing and unified tool-calling.
- **`agent_graph.py` & `agentic_workflow.py`**: LangGraph-compiled multi-round agent tool loops and 7-stage research-to-approval state graph (`intake` $\rightarrow$ `research_plan` $\rightarrow$ `tool_run_queue` $\rightarrow$ `synthesis` $\rightarrow$ `risk_challenge` $\rightarrow$ `human_approval` $\rightarrow$ `handoff`).
- **`oms.py`**: Abstract Order Management System (OMS) interface (`TradeInitiationRequest`) routing trade execution requests to `dao.trading.initiate_trade`.

### 3.2 Data Access Object (DAO) Layer (`src/data/`)
The DAO provides a single, governed facade (`from src.data import dao`) enforcing strict query policies, quality controls, and dataset contracts.

#### Access Policies (`AccessPolicy`)
1. **`ANALYSIS`** *(Default)*: Reads from local canonical database. If data is stale, attaches warnings without blocking UI.
2. **`INTERACTIVE`**: High-speed local read. Bounded attempt to refresh stale data with visible degradation warnings.
3. **`BACKTEST`**: Point-in-time snapshot reads enforcing immutable data reproducibility with `snapshot_id` or `knowledge_cutoff`.
4. **`LIVE`**: Forces live upstream provider queries bypassing local cache.
5. **`ADMIN_EDIT`**: Audited manual corrections producing new versioned canonical records without modifying raw Parquet.

#### Data Staleness & Quality Governance (`src/data/access/query.py`)
- **Staleness Target**: Evaluated against `contract.freshness_target_seconds` (e.g., 26 hours for daily prices).
- **Quality Status**: When data age exceeds freshness target:
  - Attach `DataWarning(code="STALE_MARKET_DATA", message="Market data is stale (X days old, exceeding SLA target of Yh).")`.
  - Set `DataResult.status = DataStatus.DEGRADED`.
- **Fallback Usability Limit**: Stale data is accepted as fallback only if $\text{age} \le \text{contract.maximum\_usable\_age\_seconds}$. Beyond this limit, data is rejected as `DataStatus.UNAVAILABLE`.
- **Zero-Mock Policy**: `MariaDBMarketStore` strictly enforces zero fabricated mock ticks. On storage absence or provider outage, the DAO returns `DataStatus.UNAVAILABLE` with explanatory `DataWarning` rather than pseudo-random hash ticks.
- **Foreign Symbol Isolation**: `QueryCoordinator._public_history` strictly isolates requested symbols. If a symbol is missing from the canonical store, it returns a structured empty DataFrame rather than falling back to unrelated assets.

#### Macro & Central Bank Governance Datasets
- **`macro.taylor.inputs.latest_all`**: Returns live point-in-time policy rates, inflation metrics, neutral real rates ($r^*$), and output gaps across 19 global economies.
- **Data Source Ground Truth**: 100% database-driven, extracting short rates from `curve_objects` (1M OIS/IRS fixings) and `daily_prices` (`FEDL01 Index`, `CNRR007 Index`), combined with Bloomberg CPI and GDP metrics from `macro_data`.
- **Schema Uniformity**: All analytical dataset SQL queries in `src/data/access/datasets.py` operate against standard unqualified table names in the active database connection (`pikachu_v2`), eliminating hardcoded `riskv.*` or `CFETS.*` schema assumptions.

#### Database Storage Infrastructure & Dual Engine Dialects (`MariaDBMarketStore`)
- **Dual Engine Deployment**:
  - **Production Primary**: MariaDB 10.11+ on Synology NAS (`Hanazono`: `192.168.8.113:3307`, database `pikachu_v2`), connected via native C-connector driver (`mariadb+mariadbconnector://`).
  - **Zero-Config Standalone Fallback**: SQLite 3 (`data/db/market.db` via `sqlite:///{path}`) for local standalone operation without external network dependencies.
- **Dialect Neutrality & Primary Key Handling**:
  - MariaDB utilizes auto-increment integer IDs (`id BIGINT AUTO_INCREMENT PRIMARY KEY`).
  - SQLite tables omit synthetic auto-increment keys and leverage SQLite's native 64-bit `rowid`. Staging joins resolve dynamically:
    ```python
    id_col = "rowid" if dialect == "sqlite" else "id"
    ```
  - Staging tables drop cleanly (`DROP TABLE IF EXISTS staging_dp`) and omit database qualifiers (`pikachu_v2.`) for seamless cross-engine execution.
  - Automatic schema provisioning: `_ensure_sqlite_tables()` auto-creates all missing tables and composite indexes in SQLite.
- **Index & Storage Hygiene**:
  - `daily_prices` utilizes composite index `idx_symbol_date_field` (`symbol`, `trade_date`, `field`) for covering leftmost time-series lookups.
  - Large tabular and JSON blob tables (`curve_objects`, `daily_prices`) employ InnoDB page compression (`ROW_FORMAT=COMPRESSED KEY_BLOCK_SIZE=8`) on MariaDB.
- **Analytical Parquet Storage & PyArrow Pushdown Filtering**:
  - Sequential partition scanning via PyArrow (`dataset.to_table(filter=...)`) provides high-throughput queries over network/SMB storage, replacing random-seek DuckDB reads.
  - Pushdown filter predicates on `date32[day]` columns enforce strict Python `datetime.date` typing (preventing `ArrowNotImplementedError`).

#### External Quant & Bank Library Data-Source Evaluation (2026-12-18 — Architecture Decision Record)
Evaluation of open-source libraries published by **J.P. Morgan**, **Goldman Sachs**, **Microsoft Qlib**, and **Jane Street** strictly as candidate data sources for `UnifiedDAO` (benchmarking against existing Bloomberg, Wind, KRX, 9 Free Feeds, and sandboxed LSE Option Chain Backup):

| Organization | Libraries / Platforms | Live Data Source? | Access Model | Decision / Notes |
| :--- | :--- | :--- | :--- | :--- |
| **J.P. Morgan** | `macrosynergy`, `dataquery-api`, `jpmorganchase/fusion` (`pyfusion`) | SDKs only → **DataQuery**, **JPMaQS**, **Fusion** | OSS clients free; data requires institutional JPMM OAuth credentials | **Deferred — High Value if Entitled**: JPMaQS delivers revision-free point-in-time macro indicators across 50+ currency zones; DataQuery provides desk-marked FX option vol surfaces (300+ pairs, 20y, event calendar weights) that can offload Bloomberg quota. Implement `JPMDataQueryProvider` only once JPMM API credentials are provisioned. |
| **Goldman Sachs** | `goldmansachs/gs-quant` | SDK + local `timeseries` math → **Marquee Data Catalog** (`api.marquee.gs.com`) | Apache-2.0 client free; data requires Marquee `client_id` / `client_secret` | **Deferred — High Value if Entitled**: Without Marquee credentials, zero live market data is available. With institutional entitlements, unlocks 400+ datasets (GS FCI, CAI, GIR macro, Prime positioning/crowding, thematic baskets, cross-asset vol). Implement `GSMarqueeProvider` only once Marquee API credentials are provisioned. |
| **Microsoft Qlib** | `microsoft/qlib` (+ community `chenditc/investment_data`) | Research framework + web scrapers (Yahoo US / CSI CN) | Free | **Do Not Integrate as Primary Source**: Native US Yahoo collectors are inferior to Bloomberg/SEC/Kenneth French; official CSI300 constituent scraper broke post-2022 (Issue `#1922`) and is redundant with live Wind. Optional future utility is limited to `chenditc/investment_data` (daily DoltHub/GitHub Release A-share backup if Wind is unavailable) or reusing `Alpha158`/`Alpha360` factor expressions on canonical DAO tables. |
| **Jane Street** | `janestreet/base`, `core`, `async`, `hardcaml`, `pythonlib`; Kaggle competitions | **No live data API** (systems/OCaml libs only; static anonymized Kaggle snapshots) | Free | **Rejected for DAO Ingestion**: Zero live market-data feeds; Kaggle releases contain anonymized `feature_00..78` with no tickers or real dates (useful only for offline ML model benchmarking via existing `free.kaggle` adapter). |

### 3.3 Canonical Symbology & Ticker Normalization Specification (`src/data/access/reference.py`)

The Unified DAO enforces the **Single Canonical Identifier Principle**:

```
                         [Incoming Query Formats]
             ┌─────────────────────┬─────────────────────┐
             │   Shorthand: USDJPY │   Slash: USD/JPY    │
             │   Equity ETF: SPY   │   Bond Yield: US10Y │
             └──────────┬──────────┴──────────┬──────────┘
                        │                     │
                        ▼                     ▼
          ┌─────────────────────────────────────────────────┐
          │     DAO Reference Resolver (reference.py)       │
          │  Maps all aliases to ONE Canonical Storage Key  │
          │             "USDJPY" ──► "USDJPY Curncy"        │
          │             "SPY"    ──► "SPY US Equity"        │
          │             "SPX"    ──► "SPX Index"            │
          │             "US10Y"  ──► "USGG10YR Index"       │
          └────────────────────────┬────────────────────────┘
                                   │
                                   ▼
             ┌───────────────────────────────────────────┐
             │       Storage Query (daily_prices)        │
             │      WHERE symbol = 'USDJPY Curncy'       │
             └─────────────────────┬─────────────────────┘
                                   │
                                   ▼
             ┌───────────────────────────────────────────┐
             │       Egress Preservation (facade.py)     │
             │   DataFrame Columns Mapped to Caller Keys │
             └───────────────────────────────────────────┘
```

1. **One Canonical Identifier per Instrument**: Storage tables (`daily_prices`) store fully qualified symbols (e.g. `USDJPY Curncy`, `SPY US Equity`, `SPX Index`, `FEDL01 Index`, `USGG10YR Index`).
2. **Transparent Ingress Normalization**: Callers may query using standard aliases (`USDJPY`, `USD/JPY`, `SPY`, `QQQ`, `GLD`, `TLT`, `SPX`, `VIX`, `DXY`, `XAU`, `US10Y`, `FED_RATE`), and `ReferenceService` normalizes them automatically before SQL dispatch.
3. **Strict ISO Currency Whitelisting**: 3-letter strings are checked against an authoritative `ISO_CURRENCY_CODES` whitelist before assigning `Curncy` yellow keys, preventing equity tickers (e.g., `SPY`, `QQQ`, `GLD`, `TLT`) from being falsely converted to currencies.
4. **Egress Column Preservation**: The returned `DataResult[pd.DataFrame]` renames columns back to the caller's requested symbol names, preventing `KeyError` in client strategies and backtesting models.


### 3.4 Governed Universes Specification (`config/data/universes.json` / `json/universes.json`)

The platform maintains immutable, governed multi-asset asset universes for scanning, variable exploration, and backtesting.

#### Asian 1-Month NDF Outrights Universe (`asian_1m_ndfs`)
Canonical Bloomberg outright ticker mapping verified with complete historical coverage in the canonical market store:
- **`KWN+1M Curncy`**: South Korean Won 1-Month NDF Outright Rate (~1,440+)
- **`IRN+1M Curncy`**: Indian Rupee 1-Month NDF Outright Rate (~83 - 87)
- **`IHN+1M Curncy`**: Indonesian Rupiah 1-Month NDF Outright Rate (~15,500 - 16,500)
- **`PPN+1M Curncy`**: Philippine Peso 1-Month NDF Outright Rate (~56 - 59)
- **`MRN+1M Curncy`**: Malaysian Ringgit 1-Month NDF Outright Rate (~4.40 - 4.80)

*Note*: Canonical outright tickers (`KWN+1M`, `IRN+1M`, etc.) represent the outright forward exchange rate ($S + F$), strictly differentiated from forward points tickers (`KWN1M`, `IRN1M`) which only represent the swap difference.

### 3.5 Sub-Millisecond Routing & Pre-rendered Layout Caching (`src/dash_app/router.py`)
- **Router Hot-Reload Safety**: Module reloading in `src/dash_app/router.py` is conditionally executed only when `os.environ.get("DASH_HOT_RELOAD") == "1"`. Guarded routing eliminates multi-second import bottlenecks, serving warm page transitions in $<1\text{ms}$.
- **Zero-Cold-Load Pre-rendering**: Heavy analytical dashboards (`/macro-monitor`, `/fxvol`, `/rates-rv`, `/cfets`, `/kronos`, `/vol-lab`, `/portfolio`, `/ai-command`) mount instantly with pre-rendered initial state layouts and `prevent_initial_call=True`, avoiding synchronous computation freezes on first navigation.
- **Waitress WSGI Protection Standards**: Test harnesses enforce a concurrency limit of $\le 2$ contexts, $500\text{ms}$ delay between complex clicks, and a $15\text{s}$ circuit-breaker to safeguard the persistent WSGI daemon.

### 3.6 Korea Market Flows & Microstructure Pipeline (`src/dash_app/tabs/korea_flows_tab.py`)

The Korea Flows tab provides real-time and historical cross-asset flow analytics:
1. **Live Market Snapshot Bar**:
   - **KOSPI Index (`KOSPI Index`)**: Seoul main equity benchmark.
   - **USD/KRW Spot (`USDKRW Curncy`)**: Onshore FX spot rate.
   - **KTB 10Y Benchmark (`GVSK10YR Index`)**: Korea 10-Year Sovereign Yield Benchmark (~3.20% - 3.40%).
   - **KOSDAQ Index (`KOSDAQ Index`)**: Technology / small-cap equity benchmark.
   - **KRW 1M NDF Outright (`KWN+1M Curncy`)**: Offshore 1-month outright forward level.
2. **Unified DAO Governance & Financial Freshness SLA**:
   - All three flow datasets are governed and cataloged in `UnifiedDAO`:
     - `equity.korea.flows`: KRX Foreign Net Cash Equity & Futures contracts.
     - `equity.korea.retail`: KOFIA domestic retail margin balances & customer deposits.
     - `equity.korea.seibro`: SEIBRO overseas securities settlement (retail/institutional outbound).
   - **True Financial Freshness**: Instead of checking read-time timestamps, `SQLDatasetRepository` derives `as_of = max(trade_date)` and computes `freshness_seconds = (now - as_of)`. If `freshness_seconds > freshness_target_seconds` (26h / SLA), the DAO marks the dataset as stale and dispatches on-demand ingestion.
   - **Interactive Force Refresh**: The UI button `kr-refresh-btn` dispatches `unified_dao.datasets.load(..., force_refresh=True)`, triggering `admin.refresh()` on backend providers (`KRXProvider` with Playwright fallback).
   - **Offshore Calendar Decoupling & Direct Ingestion**: SEIBRO outbound settlement schedules operate on international trade and clearing dates, independent of domestic Korean market holidays (e.g., Hangul Day). Ingestion queries the SEIBRO WebSquare servlet service directly (`callServletService.jsp`) with XML action payloads and multi-page pagination, persisting genuine gross buy, sell, and signed net flows (`buy - sell`) directly into the canonical `daily_prices` store under `symbol = 'equity.korea.seibro'`.
3. **Storage Slicing & Rate Field Compatibility**:
   - Rate benchmarks and IRS swap series stored in MariaDB `daily_prices` under packaged `field = 'OHLC'` or `field = 'close_price'` are normalized by `QueryCoordinator._canonical_slice` and `_public_history` to prevent validation drops.
4. **Offline Fallback & Bloomberg Pre-Check**:
   - `_is_bloomberg_listening(port=8194)` conducts an instant non-blocking socket test, bypassing vendor subprocess delays when local Bloomberg terminal sessions are offline.
### 3.7 Next-Gen Time-Series Forecasting Layer (`src/dashboard/engines/` & `src/pricing/`)

1. **Amazon Chronos-Bolt Engine (`src/dashboard/engines/chronos_bolt_engine.py`)**:
   - Zero-shot pretrained transformer foundation model from AWS AI Labs.
   - Operates **~250x faster** than standard Chronos via direct patch projection.
   - Generates probabilistic multi-quantile forecast cones ($10\%, 25\%, 50\%, 75\%, 90\%$) for FX spot and yield curves.
   - Includes deterministic drift & volatility fallback for offline testing.
2. **Nixtla StatsForecast Engine (`src/pricing/stats_forecast_engine.py`)**:
   - High-performance statistical time-series forecasting wrapping C/Numba implementations of **AutoARIMA**, **AutoETS**, **AutoTheta**, and **SeasonalNaive**.
   - Generates $80\%$ and $95\%$ prediction intervals with zero-GPU requirements.

### 3.8 Document Intelligence & Table Recognition Layer (`src/dashboard/engines/pdf_to_markdown_engine.py`)

1. **IBM Docling Engine (`DoclingEngine`)**:
   - Industry-standard layout analysis and `TableFormer` model for complex, multi-column sell-side broker research reports (e.g. J.P. Morgan Markets, Goldman Sachs).
   - Reconstructs nested financial data tables into clean GFM Markdown.
2. **Dynamic Multi-Engine Fallback Pipeline (`DocumentConverter`)**:
   - Automatic routing: `Docling` (SOTA Financial Layout) $\rightarrow$ `PaddleOCR` (Scanned CJK Documents) $\rightarrow$ `MarkItDown` (Universal Fallback).

### 3.9 Master Workflow Architecture (`fin_workflow.md` vs `workflow.md`)

The platform's operational workflows are strictly segregated into two dedicated documents (canonical files in `docs/04_workflows/` with root mirrors):
1. **`docs/04_workflows/financial_workflows.md`** *(mirrored to `fin_workflow.md`)*:
   - 24 end-to-end quantitative macro, pricing, delta-hedging, and backtesting workflows across 8 domains (including Workflow 8.9 Asian FX Swap Points & Forward Slices).
   - Includes a standardized, copy-pasteable boilerplate template at the top of the file for PM additions.
2. **`docs/04_workflows/operational_uat.md`** *(mirrored to `workflow.md`)*:
   - 7 structured verification procedures covering database ingestion freshness, DAO alias governance, 51-route / 48-tab automated Playwright browser audit loops, curve caching, OMS trade initiation, and QuantLib roll monitor performance.

---

## 4. Quantitative Pricing & Volatility Specifications (`src/pricing/`)

### 4.1 QuantLib FX Outright Pricing
FX forward outright valuation uses dual discount curves ($DF_{\text{domestic}}, DF_{\text{foreign}}$):
$$F_{t, T} = S_t \times \frac{DF_{\text{foreign}, t}(T)}{DF_{\text{domestic}, t}(T)}$$
$$\text{PV}_t = \left( F_{t, T} - F_{\text{contract}} \right) \times \text{Notional} \times DF_{\text{domestic}, t}(T)$$

### 4.2 Black-Scholes Vanilla FX Options (`ql_opt.van_opt`)
Uses Garman-Kohlhagen / Black-Scholes formula for FX options:
$$d_1 = \frac{\ln(S/K) + \left(r_d - r_f + \frac{1}{2}\sigma^2\right) T}{\sigma \sqrt{T}}, \quad d_2 = d_1 - \sigma \sqrt{T}$$
$$\text{Call Price} = S e^{-r_f T} N(d_1) - K e^{-r_d T} N(d_2)$$
$$\text{Put Price} = K e^{-r_d T} N(-d_2) - S e^{-r_f T} N(-d_1)$$

### 4.3 Vanna-Volga Volatility Surface (`ql_opt.create_vol_curve`)
Interpolates volatility smiles across strikes using ATM volatility ($\sigma_{\text{ATM}}$), 25-Delta Risk Reversal ($\text{RR}_{25}$), and 25-Delta Butterfly ($\text{BF}_{25}$):
$$\sigma_{\text{Call}, 25D} = \sigma_{\text{ATM}} + \text{BF}_{25} + \frac{1}{2}\text{RR}_{25}$$
$$\sigma_{\text{Put}, 25D} = \sigma_{\text{ATM}} + \text{BF}_{25} - \frac{1}{2}\text{RR}_{25}$$

### 4.4 Double No-Touch (DNT) Barrier Engine (`ql_opt.solve_dnt_barrier`)
- **Engine**: QuantLib `AnalyticDoubleBarrierEngine`.
- **Payoff**: Cash-or-Nothing Double Knock-Out payoff approximated via a tight Call Spread over $[L, U]$:
  $$\text{DNT Price} = \frac{\text{DoubleKnockOutCall}(K_1) - \text{DoubleKnockOutCall}(K_2)}{\epsilon}$$
  where $K_1 = 0.5 \times L, K_2 = K_1 + 0.0001$.

### 4.5 Gatheral (2004) SVI No-Arbitrage Volatility Surface Calibration (`src/risk/vol_surface_fitting.py`)
Parametrizes total implied variance $w(k) = \sigma^2(k) T$ as a function of log-moneyness $k = \ln(K / F_t)$:
$$w(k) = a + b \left( \rho (k - m) + \sqrt{(k - m)^2 + \sigma^2} \right)$$
Enforces institutional Gatheral (2004) no-arbitrage boundary constraints:
1. **Variance Convexity**: $b \ge 0$, ensuring $\frac{\partial^2 w}{\partial k^2} \ge 0$.
2. **Asymptote Slopes**: $|\rho| < 1$, ensuring bounded left/right wing slopes $b(\rho \pm 1)$.
3. **Smoothness / Scale**: $\sigma > 0$.
4. **Non-Negative Minimum Variance**: $\min_k w(k) = a + b \sigma \sqrt{1 - \rho^2} \ge 0$.
5. **No Butterfly Arbitrage**: $4 b \sigma \le 1 + |\rho|$ and wing slope bound $b(1 + |\rho|) \le 2$.

### 4.6 Semi-Annual Discounted Annuity Vanilla IRS DV01 Pricing (`src/pricing/swap_pricer.py`)
Replaces undiscounted nominal approximations with the ISDA semi-annual discounted annuity formula:
$$\text{DV01} = \text{Notional} \times 10^{-4} \times A(y, M)$$
where the semi-annual discount annuity $A$ is:
$$A(y, M) = \sum_{i=1}^{2M} \frac{0.5}{\left(1 + \frac{y}{2}\right)^i} = \frac{1 - \left(1 + \frac{y}{2}\right)^{-2M}}{y}$$
On a 10Y $100M par swap at $y = 4.0\%$, $A \approx 8.1757$, scaling DV01 precisely to $\$81,757.07$ (matching QuantLib benchmarks within 0.01%).

### 4.7 QuantLib Modified Duration-Weighted Butterfly Spread Engine (`src/pricing/rates/butterfly_engine.py`)
Computes curve curvature across wings $T_{\text{wing1}}, T_{\text{wing2}}$ and body $T_{\text{body}}$ (e.g. 2s5s10s):
$$\text{Fly} = y_{\text{body}} - \left( w_1 y_1 + w_2 y_2 \right)$$
Weights are calibrated according to modified duration neutrality:
$$w_i = \frac{D_{\text{body}}}{2 \cdot D_i}, \quad \text{where } D_k = \frac{T_k}{1 + y_k}$$
This ensures zero first-order DV01 sensitivity to parallel curve shifts and isolates genuine roll-down carry and convexity.

### 4.8 Euler Marginal VaR Decomposition & Risk Budgeting (`src/analytics/engines/portfolio_engine.py`)
Applies Euler's homogeneous function theorem to portfolio parametric and historical Value-at-Risk:
$$\text{VaR}_p = \sum_{i=1}^N w_i \frac{\partial \text{VaR}_p}{\partial w_i} = \sum_{i=1}^N \text{MVaR}_i$$
$$\text{MRC}_i = \frac{w_i \cdot \text{MVaR}_i}{\text{VaR}_p} = \frac{w_i (\Sigma w)_i}{w^T \Sigma w}$$
Enforces positive semi-definiteness on covariance matrix $\Sigma$ via spectral clipping ($\lambda_i \leftarrow \max(\lambda_i, 10^{-7})$), ensuring non-negative risk contributions ($\text{MRC}_i \ge 0$) for long-only portfolios and exact 100% Euler budgeting.

### 4.9 Swaption Normal Volatility Engine (`src/pricing/swaption_pricer.py`)
Implements standard Bachelier normal volatility swaption valuation for post-LIBOR benchmark interest rate swaps:
$$\text{Payer} = A \cdot \left[ (F - K) N(d) + \sigma_N \sqrt{T} n(d) \right], \quad d = \frac{F - K}{\sigma_N \sqrt{T}}$$
where $A = \sum_{i=1}^n \tau_i P(0, T_i)$ is the forward swap annuity, $\sigma_N$ is the normal volatility in basis points, and $n(\cdot), N(\cdot)$ are the standard Gaussian density and cumulative distribution functions. Vega sensitivity is extracted analytically as $\mathcal{V} = A \sqrt{T} n(d)$.

### 4.10 Multi-Currency Yield Curve Bootstrapper (`src/pricing/ir_curves.py`)
Constructs zero-coupon yield and discount curves using QuantLib piecewise log-linear interpolation across multiple market instruments:
- **Cash Deposits**: Money market deposit rate helpers ($O/N$ through $3\text{M}$).
- **FRAs / Short-End Futures**: Forward Rate Agreement rate helpers ($3\times 6\text{M}, 6\times 9\text{M}, 9\times 12\text{M}$).
- **Par Interest Rate Swaps (IRS)**: Dual-curve bootstrapping with fixed leg semi-annual/annual payments against floating index benchmarks (SOFR, EURIBOR, TONAR, BOK 91D CD).
- **Forward-Forward Discount Factors**: Extracts exact forward discount factors $DF(t_1, t_2) = \frac{P(0, t_2)}{P(0, t_1)}$ and forward swap rates $S(t_1, t_2)$.

### 4.11 Zero-Coupon Inflation Swap & Breakeven Engine (`src/pricing/inflation_engine.py`)
Values Zero-Coupon Inflation Swaps (ZCIS) and sovereign inflation breakeven curves:
$$\text{NPV} = N \cdot P(0, T) \left[ (1 + \pi_{\text{market}})^T - (1 + K)^T \right]$$
where $\pi_{\text{market}}$ is the market breakeven inflation rate inferred from the spread between sovereign nominal yields and TIPS/linker real yields, and inflation $\text{DV01}$ evaluates sensitivity to a 1 bp parallel shift in expectations: $\text{DV01}_{\text{inf}} = \frac{\partial \text{NPV}}{\partial \pi_{\text{market}}}$.

### 4.12 Sovereign Bond RV, ASW & CTD Engine (`src/pricing/bond_rv.py`)
Computes fixed-income relative value metrics against benchmark discount curves:
- **Asset Swap Spread (ASW)**: Solves for par-par or market-value spread $s$ over floating swap benchmark:
  $$P_{\text{bond}} = \sum_{k=1}^m C_k P(0, t_k) + 100 P(0, t_m) + s \sum_{k=1}^m \tau_k P(0, t_k)$$
- **Zero-Volatility Spread (Z-Spread)**: Solves for the constant spread $z$ added to zero rates that equates the discounted bond cash flows to dirty market price:
  $$P_{\text{dirty}} = \sum_{k=1}^m \frac{C_k}{\left(1 + \frac{z(t_k) + z}{2}\right)^{2 t_k}}$$
- **Cheapest-to-Deliver (CTD)**: Determines delivery optimization across bond futures baskets via gross basis, net basis, and implied repo rate (IRR).

### 4.13 Rates Carry & Rolldown Matrix (`src/pricing/rates/rolldown_matrix.py`)
Decomposes total sovereign curve return into static carry and curve rolldown over arbitrary forward horizons $\Delta t$ (e.g. 1M, 3M, 6M):
$$\text{Carry} = y(T) \cdot \Delta t$$
$$\text{Rolldown} = -D_{\text{mod}}(T - \Delta t) \cdot \left[ y(T - \Delta t) - y(T) \right]$$
$$\text{Efficiency Ratio} = \frac{\text{Carry} + \text{Rolldown}}{\sigma_{\text{historical}} \sqrt{\Delta t}}$$

### 4.14 Canonical FX Forward & NDF Pricing Engine (`src/pricing/fx_forward_pricer.py` & `src/data/basket_manager.py`)
Provides analytical valuation, per-currency Bloomberg `FWD_SCALE` pip scaling, and Covered Interest Parity (CIP) pricing for outrights, baskets, and calendar spreads:
- **Per-Currency Pip Scale & Pip Value (`FXForwardPricer.pip_scale`, `pip_value`)**:
  $$F_{\text{outright}} = S_{\text{spot}} + \frac{\text{Points}}{\text{Pip Scale}}, \quad \text{Pip Value} = \frac{1}{\text{Pip Scale}}$$
  - `Pip Scale = 1.0` ($\text{pip} = 1.0$): `KRW`, `IDR`, `TWD`, `PHP`, `CLP`, `COP`, `VND`, `ARS`
  - `Pip Scale = 100.0` ($\text{pip} = 0.01$): `JPY`, `THB`, `INR`, `HUF`
  - `Pip Scale = 1000.0` ($\text{pip} = 0.001$): `CZK`
  - `Pip Scale = 10000.0` ($\text{pip} = 0.0001$): Standard 4-decimal G10 & EM pairs (`EUR`, `GBP`, `AUD`, `NZD`, `CAD`, `CHF`, `CNH`, `SGD`, `HKD`, `MYR`, `MXN`, `ZAR`, `TRY`, `PLN`, `NOK`, `SEK`, etc.)
- **Spot-Synchronized Basket Forward Resolver (`src/data/basket_manager.py`)**:
  - Priority 1 applies live `daily_prices` Bloomberg swap points directly to live spot via `FXForwardPricer.points_to_outright`.
  - Priority 2 re-anchors fallback `fx_forwards` quotes to live spot via the scale-invariant forward factor $F(T) = S_{\text{live}} \times \frac{F_{\text{ref}}(T)}{S_{\text{ref}}}$ and expresses `fwd_pts_6m` in true market pips alongside the `/database` UI `Pip Value` column.
- **Covered Interest Parity (CIP) Theoretical Forward**:
  $$F_{\text{theoretical}} = S \times \frac{1 + r_{\text{quote}} \cdot \tau}{1 + r_{\text{base}} \cdot \tau}$$
- **Quote Implied Yield & Cross-Currency Basis (bps)**:
  $$r_{\text{quote, implied}} = \left[ \frac{F}{S} \cdot (1 + r_{\text{base}} \cdot \tau) - 1 \right] \cdot \frac{1}{\tau}$$
  $$\text{CIP Basis (bps)} = (r_{\text{quote, implied}} - r_{\text{quote, benchmark}}) \times 10{,}000$$
- **Calendar Spread Forward-Forward & Roll Yield**:
  $$F(t_1, t_2) = \frac{F(t_2)}{F(t_1)}, \quad \text{Roll Yield} = \frac{F(t_2) - F(t_1)}{F(t_1) \cdot (t_2 - t_1)}$$

### 4.15 Institutional Portfolio Optimization Suite (`src/analytics/engines/portfolio_optimizers.py`)
Extends `/portfolio` and `/skfolio` (`PortfolioEngine.generate_rebalance_trades`) with six regularized portfolio construction algorithms unified behind `optimize_portfolio() -> OptimizationOutput`:
1. **Covariance Shrinkage & PSD Regularization (`estimate_covariance`)**: Supports Ledoit-Wolf (`sklearn.covariance.LedoitWolf`), Oracle Approximating Shrinkage (`OAS`), EWMA, and sample covariance with spectral eigenvalue floor ($\lambda_{\min} \ge 10^{-8}$) for ill-conditioned ($T < N$) panels.
2. **Equal Risk Contribution (`solve_erc_weights`)**: Strictly convex Maillard et al. (2010) log-barrier optimization with SLSQP fallback.
3. **Hierarchical Risk Parity (`solve_hrp_weights`)**: Lopez de Prado (2016) correlation distance $d_{ij} = \sqrt{\frac{1}{2}(1 - \rho_{ij})}$, single-linkage clustering, quasi-diagonalization, and inverse-variance recursive bisection.
4. **Nested Clustered Optimization (`solve_nco_weights`)**: Lopez de Prado (2019) silhouette-selected clustering with intra-cluster minimum-variance weights followed by inter-cluster covariance reduction.
5. **Exact Minimum-CVaR LP (`solve_cvar_weights`)**: Rockafellar-Uryasev (2000) convex linear program solved via HiGHS (`scipy.optimize.linprog`), with automatic acceleration via `skfolio.optimization.MeanRisk(risk_measure=RiskMeasure.CVAR)` when installed:
   $$\min_{w, \zeta, u \ge 0} \; \zeta + \frac{1}{(1 - \alpha) T} \sum_{t=1}^{T} u_t \quad \text{s.t. } u_t \ge -r_t^\top w - \zeta, \; \sum_i w_i = 1, \; l \le w \le u_{\max}$$
6. **Black-Litterman + Macro/RAG Views (`black_litterman_posterior`, `extract_macro_rag_views`)**: Computes implied equilibrium returns $\Pi = \delta \Sigma w_{\text{mkt}}$ and Idzorek confidence-calibrated view uncertainty $\Omega = \text{diag}(\tau P \Sigma P^\top \frac{1 - c_k}{c_k})$ to derive posterior $(\mu_{\text{BL}}, \Sigma_{\text{BL}})$. Integrates directly with `SidecarStore` normalized dealer trade ideas (strictly zero-mock; emits `DataStatus.UNAVAILABLE` warning when no matching sidecars exist).

---

## 5. Portfolio Backtesting & Roll Engine (`src/backtest/`)

The backtesting engine (`PortfolioBacktester`) simulates historical multi-asset portfolios with exact QuantLib revaluation, transaction costs, and amendable roll policies.

### 5.1 Daily PnL Decomposition
$$\Delta \text{PnL}_t = \text{PnL}_{\text{Spot}} + \text{PnL}_{\text{Carry}} + \text{PnL}_{\text{Shift}} + \text{Residual}$$
- **Spot PnL**: $(S_t - S_{t-1}) \times \text{Notional}$
- **Carry PnL**: Point decay over time $\Delta t$ at constant curve shape.
- **Shift PnL**: Return generated by changes in discount curve shapes.

### 5.2 Transaction Costs & Slippage Modeling
When initializing trades or executing rolls, effective rates incorporate execution costs:
$$\text{Effective Spot Rate} = S_t \pm \left( \text{slippage\_bps} + \frac{1}{2} \text{bid\_ask\_bps} \right) \times 10^{-4}$$

### 5.3 Amendable Roll Assumptions
Configurable per trade via `pb.add_trade()`:
- **`roll_policy`**:
  - `'hold_to_expiry'`: Hold until contract maturity $T$.
  - `'auto_roll'`: Triggers when $T - t \le \text{roll\_days\_before\_expiry}$. Realizes MTM PnL, deducts `roll_cost_bps`, extends maturity by `roll_tenor_days`, and resets contract rate.
  - `'constant_maturity'`: Daily rebalancing to maintain a constant tenor.
- **`interpolation_method`**: `'linear'`, `'flat'`, or `'cubic'`.

### 5.4 Institutional Factor Attribution & Risk Ratios (`src/dash_app/tabs/backtest_tab.py`)
Augments standard cumulative return statistics with institutional multi-factor risk decomposition:
1. **Fama-French Multi-Factor Beta Regression**:
   $$R_{p, t} - R_{f, t} = \alpha + \beta_{\text{Mkt}} (R_{m, t} - R_{f, t}) + \beta_{\text{SMB}} \text{SMB}_t + \beta_{\text{HML}} \text{HML}_t + \epsilon_t$$
   - Employs an automated gate threshold check: $|\beta_{\text{Mkt}}| \le 0.02$ for pure market-neutral mandates, alerting PMs of equity beta leakage.
2. **Execution & Risk Statistics**:
   - **Annualized Turnover %**: $\frac{\sum_t |\Delta \text{Position}_t \times S_t|}{2 \times \text{Initial Capital}} \times \frac{252}{N}$.
   - **Max Drawdown Duration (Days)**: Peak-to-recovery duration monitoring tail liquidity and capital lockup risk.

### 5.5 Institutional Backtest Validation, Factor Diagnostics & HTML Tearsheet (`src/backtest/validation.py`)
Provides anti-overfitting validation, cross-sectional factor evaluation, fast parameter sweeps, and portable tearsheet generation integrated into `metrics.py`, `optimization.py`, and `/backtest`:
1. **Purged & Embargoed Cross-Validation (`PurgedWalkForwardCV`, `PurgedWalkForwardAnalysis`)**: Enforces zero overlap between training observations and $[t_{\text{test\_start}} - g_{\text{purge}}, \; t_{\text{test\_end}} + n_{\text{embargo}}]$ across both K-fold and strictly causal walk-forward modes.
2. **Probabilistic & Deflated Sharpe Ratio (`probabilistic_sharpe_ratio`, `deflated_sharpe_ratio`)**: Exact Bailey & Lopez de Prado (2014) formulation adjusting Sharpe standard error for sample skewness ($\gamma_3$) and kurtosis ($\gamma_4$) and penalizing trial selection bias via expected maximum Sharpe across $N$ trials using the Euler-Mascheroni approximation.
3. **Combinatorial Symmetric Cross-Validation PBO (`probability_of_backtest_overfitting`)**: Exact Bailey et al. (2017) CSCV partitioning the $T \times N$ strategy returns matrix into $S$ even blocks, measuring out-of-sample relative rank $\bar{\omega}_c$, logit $\lambda_c = \ln(\bar{\omega}_c / (1 - \bar{\omega}_c))$, $\text{PBO} = P(\lambda_c \le 0)$, and OOS degradation slope.
4. **Alphalens-Grade Factor Diagnostics (`compute_factor_tearsheet`)**: Computes daily Spearman Rank IC, Pearson IC, ICIR, $t$-stat, multi-horizon IC decay, quantile mean returns & monotonicity, $Q_{\text{top}} - Q_{\text{bottom}}$ spread & Sharpe, and rank autocorrelation/turnover.
5. **Vectorized Sweep & Standalone HTML5 Tearsheet (`VectorizedSweepEngine`, `export_html_tearsheet`)**: Fast NumPy MA-crossover and momentum sweeps with strict 1-bar causal execution lag feeding directly into DSR/PBO, plus self-contained offline HTML5 tearsheets (KPI grid, DSR/PBO gate badges, inline SVG equity curve, Year $\times$ Month + YTD return heatmap, top-5 drawdowns) wired to 1-click `dcc.Download` in `/backtest`.

---

## 6. AI Copilot, Live Multi-Agent Trading Debate & Read-Only MCP Gateway (`src/core/`, `src/gateway/`)

The platform integrates an omnipresent **LangGraph ReAct AI Copilot** connected directly to the Dash Action Bus and backend quantitative calculation engines.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        AI COPILOT ARCHITECTURE                         │
├───────────────────────────────────┬────────────────────────────────────┤
│ Component                         │ Role & Integration Target          │
├───────────────────────────────────┼────────────────────────────────────┤
│ LangGraph StateGraph ReAct Agent  │ `src/core/copilot_graph.py`        │
│ Multi-LLM Profile Switcher        │ `src/core/llm_profiles.py` (+SF/PX)│
│ Typed Tool Schema & Command Bus   │ `tool_schema.py`, `copilot_commands`│
│ Unified 32-Capability Registry    │ `src/core/capabilities/` (9 domains)│
│ Backend Headless DAO/Quant Tools  │ `src/core/llm_tools.py`            │
│ Frontend UI Mutation & Plot Tools │ `src/core/copilot_ui_tools.py`     │
│ DAO-First MCP Server & Client     │ `src/gateway/mcp_server.py`, `mcp_client.py`│
│ Floating Chat Drawer & Action Bus │ `src/dash_app/components/`         │
└───────────────────────────────────┴────────────────────────────────────┘
```

### 6.1 Backtesting, Page-Command Bus & 32-Capability Dynamic Orchestration
- **`configure_backtest_page` & `CopilotPageCommand` (`src/core/copilot_ui_tools.py`, `src/core/copilot_commands.py`)**:
  - Emits multi-action `__ui_actions__` (`navigate` + `page_command`) consumed by `copilot-page-command` and deduplicated in `backtest_tab.py` / `strategy_matrix_panel.py`.
  - Drives both `/backtest` **Single** mode (`symbol`, `strategy`, `mode`, `start_date`, `end_date`, `initial_capital`, `commission_bps`, `roll_mode`) and **Cross-Asset Matrix** mode (e.g. `USDJPY` 1W/2W/1M/3M FX Carry with `auto_run=True`), while publishing active `copilot-page-context` back into `CopilotContextResolver`.
- **`run_backtest` (`src/core/llm_tools.py`)**:
  - Headless zero-mock backtesting: routes FX carry strategies (`carry`, `long_spot_carry`, `short_spot_carry`, `carry_direction`) to `run_strategy_matrix` (`1W`–`3M`) and single-asset strategies to `BacktestEngine` (`daily_*_pnl` attribution). Fails closed with `DataStatus.UNAVAILABLE` on missing data.
- **2-Step Dynamic Capability Orchestration (`src/core/capabilities/`, `discover_capabilities`, `invoke_capability`)**:
  - Keeps bound Copilot tools lean (**26 tools** with strict Pydantic v2 `args_schema` via `src/core/tool_schema.py`, zero `"kwargs"`), while unlocking **32 lazy-loaded, read-only DAO-first engines** across **9 domains** (`fx`: 5, `vol`: 4, `rates`: 6, `macro`: 5, `risk`: 3, `portfolio`: 2, `backtest`: 1, `signals`: 5, `agents`: 1).
  - Validates inputs (both `dict` and JSON-stringified `params`) via Pydantic v2, fails closed with `DataStatus.UNAVAILABLE`, and eliminates legacy `streamlit` imports (`build_scenario` queries `PREDEFINED_SCENARIOS` directly).
- **DAO-Centralized Intelligence & Perplexity Sonar (`src/data/access/providers/perplexity.py`, `facade.py`)**:
  - Zero direct Bloomberg imports in Copilot/MCP modules; `load_series`, `get_fx_rate`, `get_latest_quotes`, `get_reference_data`, `fetch_economics`, `search_research_rag`, `get_macro_themes`, and `web_research_perplexity` route exclusively through `UnifiedDAO` (auto-fetching parent contracts on miss for `free.*` / `macro.china.*` view IDs and falling back to Perplexity Sonar when opted in).
- **`plot_backtest_attribution` & `plot_backtest_equity_curve` (`src/core/copilot_ui_tools.py`)**:
  - Emit interactive zero-mock Plotly figures directly into the chat drawer (supports rendering multiple `chart_figures` per turn).

### 6.2 UI Action Bus & State Synchronization
The Copilot emits structured `UIAction` payloads (`navigate`, `page_command`, `filter`, `chart`, `alert`) consumed by Dash `dcc.Store` (`copilot-page-command`, `copilot-page-context`, `url`):
- **Navigation**: Dynamically switches active routes across all `103` routes (`VALID_ROUTES` synced with `router.TAB_MAP`).
- **Parameter Mutation & Deduplication**: Updates target tickers, horizons, strategies, and date ranges on `/backtest` without page reloads, guarded by `bt-last-cmd-id` / `smx-last-cmd-id`.
- **In-Chat Rendering**: Renders interactive Plotly JSON figures and Mantine alert notifications.

### 6.3 Live LangGraph Multi-Agent Trading Debate (`src/core/trading_agents_graph.py` & `/tagents`)
Replaces static mock UI components with a real compiled 5-node LangGraph `StateGraph`:
1. **`market_evidence`**: Pulls canonical OHLC history via `UnifiedDAO` and computes RSI-14, EMA-20/50, MACD hist, 5D/20D/60D momentum, annualized realized vol, max drawdown, 95%/99% historical 1D VaR/CVaR, and 20D Z-score alongside matching `SidecarStore` research excerpts. Signals `data_status="UNAVAILABLE"` and `ABSTAIN_DATA_UNAVAILABLE` if DAO data is absent.
2. **`analyst_team`**: Synthesizes Technical, Macro/Fundamental, and Research RAG/Sentiment analyst views using active→backup `llm_profiles` failover, or transparent deterministic scoring labeled `"Quantitative Evidence Fallback (LLM Offline)"`.
3. **`researcher_debate`**: Executes configurable 1–3 rounds of Bullish vs Bearish structured debate citing observed metrics and dates.
4. **`risk_overseer`**: Enforces volatility-targeted sizing caps, VaR/drawdown checks, and data freshness gates.
5. **`pm_decision`**: Produces weighted scorecard verdict (`LONG`, `SHORT`, `HOLD`, `ABSTAIN_DATA_UNAVAILABLE`) with full `audit_log` and immutable `research_only=True`, `can_execute_trade=False` guardrails. Bridged into `src/core/agentic_workflow.py` (`run_multi_agent_debate`).

### 6.4 DAO-First Read-Only MCP Server (`pikachu-quant-mcp`) & External MCP Client Loader (`src/gateway/mcp_server.py`, `run_mcp_server.py`, `src/core/mcp_client.py`)
- **DAO-First Read-Only MCP Server (`PikachuMCPServer`, `src/gateway/mcp_server.py`)**:
  - Implements JSON-RPC 2.0 MCP (`2024-11-05`) with zero direct Bloomberg imports and zero `src.dash_app.app` imports (ensuring clean stdio stdout).
  - Enforces a strict read-only allowlist (`READ_ONLY_MCP_TOOLS`, **16 tools**): `load_series`, `get_fx_rate`, `get_latest_quotes`, `get_reference_data`, `fetch_economics`, `list_tables`, `query_db`, `search_research_rag`, `get_macro_themes`, `web_research_perplexity`, `run_backtest`, `run_signal_radar`, `price_option`, `run_event_study`, `discover_capabilities`, and `invoke_capability` (unlocking all **32** registered quant engines). Mutating tools (e.g., `initiate_paper_trade`) are rejected with JSON-RPC `-32602`.
  - Exposes **4 read-only JSON resources**: `pikachu://dao/tools`, `pikachu://dao/databases`, `pikachu://research/macro-themes`, and `pikachu://capabilities/catalog`.
  - Transports (`run_mcp_server.py`): newline-delimited **stdio** (`serve_stdio`, default, all logs redirected to `sys.stderr`), loopback **Flask HTTP** (`create_mcp_http_app` on `127.0.0.1:8055` serving `GET /health` and `POST /mcp`, rejecting PUT/DELETE with `405`), plus `build_official_mcp_server()` adapter when the `mcp` SDK is installed.
- **Waitress-Safe External MCP Client Loader (`src/core/mcp_client.py`, `config/mcp_servers.json`)**:
  - Synchronous `HTTPMCPClient` (with 60s circuit-breaker cooldown and `${ENV_VAR}` header expansion) and Windows-safe `StdioMCPClient` (daemon stdout queue & stderr drainer threads) managed by `MCPClientManager`.
  - Merged into `build_copilot_tools(include_mcp=True)` with `allow_tools`/`deny_tools` filtering, optional name prefixing, and automatic collision skipping against built-in tools.

### 6.5 Paper/Live OMS Execution Bridge & Pre-Trade Risk Kill-Switches (`src/core/oms_risk_guard.py`, `oms_adapters.py`, `oms.py`)
- **Pre-Trade Risk Guard (`PreTradeRiskGuard`)**: Evaluates every `OrderIntent` prior to routing against single-order max notional, portfolio gross/net exposure caps, portfolio & incremental VaR limits, fat-finger price collar vs reference price, sliding-window per-minute/daily order rate limits, daily cumulative loss circuit breaker, and an emergency kill-switch (`engage_kill_switch` / `reset_kill_switch` with required authorizer and immutable audit trail).
- **Execution Adapters (`ExecutionOMSInterface(OMSInterface)`)**:
  - `SQLOMS` (default): UnifiedDAO trade blotter persistence.
  - `PaperOMS`: Deterministic simulated fills with configurable slippage bps, full lifecycle (`SUBMITTED`, `PARTIALLY_FILLED`, `FILLED`, `CANCELLED`, `REJECTED`), and thread-safe position/realized PnL ledger.
  - `IBKROMS`: Interactive Brokers contract mapper (FX/Equity/Future) with optional `ib_async`/`ib_insync` runtime import, injectable client transport, paper default port `7497`, and dual-authorized live-port guard blocking `7496`/`4001` or `ExecutionMode.LIVE` unless `allow_live=True` AND `PIKACHU_OMS_LIVE_ENABLED=1`.
  - `FIXOMS`: FIX 4.4 execution engine with exact SOH (`\x01`), `BodyLength` (tag `9`), mod-256 `CheckSum` (tag `10`), `35=D` NewOrderSingle, `35=F` OrderCancelRequest, `35=8` ExecutionReport parser & state reconciliation, sequence tracking, and pre-wire risk enforcement.

---

## 7. Institutional Sell-Side Research RAG & Macro Intelligence Portal (`src/rag/`)

The platform integrates an institutional-grade multi-modal research intelligence engine designed to parse, synthesize, and value trade ideas and central bank rhetoric from major sell-side investment bank publications (J.P. Morgan, Goldman Sachs, Morgan Stanley, BNP Paribas, Citi, Minsheng).

```
┌────────────────────────────────────────────────────────────────────────┐
│                   INSTITUTIONAL RAG & DATA CATALOG PIPELINE            │
├───────────────────────────────────┬────────────────────────────────────┤
│ Component                         │ Role & File Target                 │
├───────────────────────────────────┼────────────────────────────────────┤
│ Zero-Latency Sidecar Store        │ `src/rag/synthesis/sidecar_store.py` │
│ Pydantic Schemas & Abstention     │ `src/rag/schemas/`                 │
│ Quantitative Trade Normalizer     │ `src/rag/extractors/trade_normalizer`│
│ Unified DAO MTM Valuation Engine  │ `src/rag/pricing/dao_pricer.py`    │
│ 2-Tier CB Hawk/Dove Classifier    │ `src/rag/scorers/hawk_dove_cascade`│
│ Hybrid Search & RRF with Decay    │ `src/rag/retrieval/hybrid_search.py`│
│ Strategist Persona Lens Registry  │ `src/rag/schemas/strategists.py`   │
│ Data Catalog Registry & Schemas   │ `src/rag/catalog/institutional_catalog.py` │
│ Data Catalog Types & Metadata     │ `src/rag/schemas/data_catalog.py`  │
│ Multi-Source Query Planner        │ `src/rag/retrieval/query_planner.py`│
│ Research RAG & Catalog Portal     │ `src/dash_app/tabs/research_rag_tab.py` │
└───────────────────────────────────┴────────────────────────────────────┘
```

### 7.1 Multi-Modal Sidecars & Zero-Latency Metadata (`src/rag/synthesis/sidecar_store.py`)
- Standardized directory layout: `data/processed/<DocID>/` with `<DocID>_source.md`, `sidecar.json`, and extracted chart figures (`figures/`).
- In-memory sidecar catalog providing sub-millisecond document metadata lookups, dealer attribution, macro theme filtering, and trade idea indexing.

### 7.2 Strict Schema Validation & Abstention Gates (`src/rag/schemas/`)
- **`TradeIdeaSchema`**: Enforces strict quantitative fields: `ticker`, `direction`, `asset_class`, `instrument_type`, `entry_level`, `target_level`, `stop_loss`, `horizon_months`, `confidence_score` ($0.0 - 1.0$), and `catalysts`.
- **Abstention Gate**: If document text contains ambiguous or non-actionable commentary, the extraction engine returns an empty trade list with an abstention flag (`ABSTAIN_LOW_CONFIDENCE`), eliminating hallucinated phantom trades.

### 7.3 Quantitative Trade Normalizer & Unified DAO Pricing (`src/rag/extractors/` & `src/rag/pricing/`)
- Zero proprietary Amadis dependencies — 100% unified with canonical `src.data.dao`.
- **FX Forward Outrights**: Prices forward contracts via dual discount curves: $F(t,T) = S_t \times \frac{DF_f(T)}{DF_d(T)}$.
- **FX Options**: Prices European calls and puts with exact Garman-Kohlhagen closed-form formulas and computes analytical Delta sensitivities.
- **Interest Rate Swaps (IRS)**: Calculates net present value (NPV) across fixed and floating legs using par swap forward rates and zero-coupon discount curves.
- **Live MTM Blotter**: Real-time portfolio revaluation computing Mark-to-Market PnL, % return, distance to target/stop, and risk-weighted exposure.

### 7.4 2-Tier Central Bank Hawk/Dove Cascade Classifier (`src/rag/scorers/`)
- **Tier 1 (Heuristic Lexicon Scorer)**: Instant deterministic frequency scoring of hawkish vs dovish terms across central bank transcripts.
- **Tier 2 (Active LLM Arbiter)**: Transparent escalation to the active primary AI engine when heuristic polarity is ambiguous ($|S| < 0.20$) or conflicting across sections.
- **Dual-Linked UI**: Live classifier available under `ANALYSIS: MACRO CONTEXT` (`/cb-policy`) and integrated directly within the Research Portal (`/research-rag`).

### 7.5 Hybrid Retrieval, RRF Ranking & Recency Decay (`src/rag/retrieval/`)
- **Reciprocal Rank Fusion (RRF $k=60$)**: Merges dense semantic vector embeddings with sparse BM25 keyword matching for optimal financial nomenclature retrieval.
- **Exponential Half-Life Recency Decay**: $\text{Score} = \text{RRF} \times \exp\left( - \frac{\ln(2) \cdot \Delta t}{90\text{ days}} \right)$, prioritizing recent dealer research while preserving foundational thematic papers.

### 7.6 MSF Institutional Data Catalog Registry (`src/rag/catalog/` & `src/rag/schemas/data_catalog.py`)
Codifies **25 institutional data sources** across **6 core financial & macroeconomic domains** derived from MSF institutional research and data catalog architecture:

| ID | Data Source | Domain Category | Access Protocol | Cadence | Key Series / Endpoints | Reliability Tier |
|---|---|---|---|---|---|---|
| `fred` | Federal Reserve Economic Data (FRED) | Macro & Central Banks | REST API | Daily | DGS2/10/30, T5YIE/T10YIE, FEDFUNDS, OAS spreads, WALCL, RRP | Tier-1 Sovereign (St. Louis Fed) |
| `bls` | Bureau of Labor Statistics (BLS) | Macro & Central Banks | REST API | Monthly | CPI-U, Core CPI, Shelter/OER, Non-Farm Payrolls, JOLTS, ECI | Tier-1 Sovereign (US Dept of Labor) |
| `ecb_sdw` | European Central Bank (SDW) | Macro & Central Banks | SDMX Web Service | Daily | DFR, €STR benchmark, AAA Euro yield curves, HICP inflation, M3 | Tier-1 Central Bank (ECB) |
| `boe_iadb` | Bank of England (IADB) | Macro & Central Banks | REST API | Daily | Bank Rate, SONIA daily rate, Gilt spot curves, Sterling EER | Tier-1 Central Bank (Bank of England) |
| `bundesbank` | Deutsche Bundesbank | Macro & Central Banks | SDMX Web Service | Daily | German sovereign curves (Bund/Bobl/Schatz), Target2 balances | Tier-1 Central Bank (Bundesbank) |
| `uk_ons` | UK Office for National Statistics | Macro & Central Banks | REST API | Monthly | UK CPI/CPIH/RPI, UK GDP, UK Labour Market & regular pay | Tier-1 Sovereign (UK ONS) |
| `eurostat` | Eurostat European Statistics | Macro & Central Banks | SDMX Web Service | Monthly | Harmonised EU27 HICP inflation, quarterly GDP, Debt-to-GDP | Tier-1 Sovereign (European Commission) |
| `bis` | Bank for International Settlements | Macro & Central Banks | SDMX Web Service | Monthly | Global central bank policy rates (40+ ccy), REER/NEER, Credit gaps | Tier-1 Multilateral ('Central Banks' Bank') |
| `oecd` | OECD Data Explorer | Macro & Central Banks | SDMX Web Service | Monthly | Composite Leading Indicators (CLI), Economic Outlook projections | Tier-1 Multilateral (OECD) |
| `imf` | IMF (WEO & IFS) | Macro & Central Banks | REST API | Quarterly | Real GDP growth forecasts, General govt gross debt % GDP, IFS | Tier-1 Multilateral (IMF) |
| `world_bank` | World Bank (WDI) | Macro & Central Banks | REST API | Annual | Global GDP current/constant USD, external debt stocks, demographics | Tier-1 Multilateral (World Bank) |
| `japan_estat_boj` | Japan e-Stat & Bank of Japan | Macro & Central Banks | REST API | Daily | Japan National/Tokyo CPI, Tankan D.I., JGB yields, BoJ operations | Tier-1 Sovereign (Statistics Japan / BoJ) |
| `singapore_mas` | Singapore MAS & data.gov.sg | Macro & Central Banks | REST API | Daily | USD/SGD, S$NEER basket proxies, SORA benchmark, SGS sovereign yields | Tier-1 Central Bank (MAS) |
| `bok_ecos` | Bank of Korea (BOK ECOS) | Macro & Central Banks | REST API | Daily | BOK Base Policy Rate, Korea KTB yields (3Y, 10Y, 30Y), KORIBOR | Tier-1 Central Bank (Bank of Korea) |
| `india_rbi` | Reserve Bank of India (DBIE) | Macro & Central Banks | REST API | Daily | RBI Policy Repo, G-Sec 10Y yields, CPI Combined, FX Reserves | Tier-1 Central Bank (RBI) |
| `amadis_dao` | Unified DAO / Sovereign Rates DSL | Rates & Sovereign Curves | Python DAO | Daily | Multi-ccy sovereign curves (SOFR, €STR, SONIA, SORA, TONA), spreads | Tier-1 Institutional Benchmark (Internal DAO) |
| `flows_api` | Flows API (Ecotech Fixed Income) | Flows & Microstructure | REST API / DAO | Daily | **14 Fixed Income Microstructure Feeds** (TGA, Z.1, Auctions, COT, TIC) | Tier-1 Curated Microstructure |
| `sec_edgar` | SEC EDGAR & XBRL Financials | Corporate Disclosures | XBRL API | Real-Time | 10-K, 10-Q, 8-K, Form 4 insider, 13F institutional, XBRL facts | Tier-1 Public Regulatory (US SEC) |
| `uk_companies_house` | UK Companies House | Corporate Disclosures | REST API | Daily | UK statutory accounts, balance sheets, director appointments | Tier-1 Public Regulatory (UK Govt) |
| `japan_edinet` | Japan FSA EDINET | Corporate Disclosures | XBRL API | Daily | Yukashoken Hokokusho (Annual Securities Reports), TSE XBRL | Tier-1 Public Regulatory (Japan FSA) |
| `korea_dart` | South Korea FSS OpenDART | Corporate Disclosures | REST API | Daily | OpenDART business reports, KRX financial statements, dividends | Tier-1 Public Regulatory (Korea FSS) |
| `agent_hub_research` | Agent Hub / MSF Research Library | Sell-Side Dealer Research | Local DuckDB / Chroma | Daily | 9 Primary Dealer strategy notes, normalized trade blotter, charts | Primary Dealer Strategy Desks |
| `news_wires` | News Wires & FinBERT Stream | News & Macro Events | RSS Stream | Intraday | Real-time Reuters/BBC wires with fine-tuned FinBERT sentiment | Institutional News Wires & FinBERT |
| `macro_calendar` | Institutional Macro Calendar | News & Macro Events | REST API | Daily | Central bank rate decisions (FOMC, ECB, BoE, BoJ), CPI/NFP schedules | Tier-1 Event Infrastructure |
| `yahoo_finance` | Yahoo Finance Fallback | News & Macro Events | REST API | Real-Time | Global equities, ETFs, FX spot crosses, commodity futures candles | Public Market Data Fallback |

### 7.7 Institutional Flows & Fixed Income Microstructure Engine (`flows_api`)
The Flows API (Ecotech) models institutional fixed income market microstructure across 14 dedicated feeds:
1. **Bank Balance Sheets**: Fed H.8 commercial banking assets and liabilities, Bank of England MFI balance sheets, and ECB MFI credit aggregates.
2. **US Treasury Cash & TGA Dynamics**: Daily Treasury Statement (DTS) fiscal cash flows, tax receipts, net outlays, TGA cash balance, and debt ceiling days-of-cash runway.
3. **Fed Z.1 Financial Accounts Treasury Demand**: Holder category net flows (F.210) and total holdings (L.210) across Households, Foreign, Mutual Funds, Depository Institutions, Pension Funds, and Broker-Dealers.
4. **Treasury STRIPS Decomposition**: Monthly Statement of Public Debt (MSPD) Table 5 tracking outstanding principal and coupon strips, gross and net stripped volumes.
5. **Treasury Auction Results & Tails**: J.P. Morgan auction tail metrics by tenor (2Y, 5Y, 7Y, 10Y, 20Y, 30Y), bidder allocation splits (Primary Dealers, Direct Bidders, Indirect Bidders), and dealer allotment %.
6. **Constant-Maturity Bill Spreads**: Treasury bill spreads (4w, 8w, 13w, 17w, 26w, 52w) vs OIS and Fed Funds target range.
7. **Treasury Buybacks & DMO Issuance**: Weighted Average Maturity (WAM), debt rollover schedule, T-bill share % of marketable debt, and TBAC debt projections.
8. **Central Bank Balance Sheets**: Fed, ECB, BoE, BoC, BoJ, and RBA total assets with 1w, 4w, 13w, and 52w rolling diffs in USD consolidated terms.
9. **CFTC Commitments of Traders (COT & TFF)**: Net speculative and asset manager positioning (contracts long/short), open interest, and concentration ratios in Treasury futures (TU, FV, TY, UXY, US, WN) and G10 FX futures.
10. **FX Hedge Costs & Carry**: 3-month forward carry pickup and Covered Interest Parity (CIP) cross-currency basis heatmaps.
11. **US Treasury Market Liquidity**: J.P. Morgan Treasury bid-ask spreads, curve dispersion index, ASW / spline fitted yield spread by On-the-Run (OTR) vs Off-the-Run (OFTR) status, and FINRA TRACE daily volume.
12. **Money Markets**: SOFR, EFFR, TGCR, BGCR, Tri-Party Repo rates, FICC DVP repo volumes, and ON RRP facility take-up.
13. **Fed OMO & Primary Dealer Inventory (FR2004)**: Weekly net dealer positioning across maturity buckets (<2Y, 2-3Y, 3-6Y, 6-11Y, >11Y, TIPS, MBS).
14. **Treasury International Capital (TIC)**: Monthly foreign official and private holdings of US Treasuries by jurisdiction (Japan, China, UK, Belgium, Cayman Islands) and estimated portfolio duration.

### 7.8 4-Stage Multi-Source Query Planner & Intent Routing (`src/rag/retrieval/query_planner.py`)
The query planner coordinates multi-source intent detection:
1. **Query Rewrite & Normalization**: Strips conversational ambiguity and resolves pronouns referencing previous conversation turns.
2. **Domain Classification**: Extracts region (US, Euro, UK, Japan, Asia EM) and topic (Inflation, Rates, FX, Monetary Policy, Money Markets).
3. **Strategist Persona Lens**: Resolves author names to registered sell-side personas (e.g., Jan Hatzius, Matthew Hornbach, Fabio Bassi, Lu Ting).
4. **Data Catalog Multi-Source Matching (`match_sources_for_query`)**: Executes zero-latency (<5ms) keyword, entity, and regex matching against the 25 institutional sources. Identifies quantitative feeds (e.g., Flows API for Treasury supply/auctions, BLS/FRED for inflation, SEC EDGAR for 10-K filings) and embeds them directly into `QueryPlan.suggested_data_sources`.
5. **Grounded Response Synthesis**: Synthesizes structured citations [[1]], [[2]] from dealer PDFs alongside a *"Recommended Quantitative & Flow Data Feeds"* section.

### 7.9 Interactive Dash UI: Institutional Data Catalog & Multi-Source Explorer
Integrated into [`src/dash_app/tabs/research_rag_tab.py`](file:///u:/PythonN/src/dash_app/tabs/research_rag_tab.py):
- **6th Sub-Tab**: `🏛️ Institutional Data Catalog` accessible alongside Interactive Research RAG, Sidecar Explorer, Chart Gallery, Trade Blotter, and Macro Themes.
- **Metric KPI Cards**: *Total Catalog Feeds (25)*, *Coverage Domains (6)*, *Flows & Microstructure (14 Feeds)*, *Zero-Latency Routing (< 5 ms)*.
- **Domain Filter Chips**: One-click filtering across All Sources, Macro & Central Banks, Rates & Sovereign Curves, Institutional Flows & Microstructure, Corporate Disclosures & Filings, Sell-Side Dealer Research, and News & Macro Events.
- **Full-Text Live Search**: Filter catalog cards by name, keyword, ticker, or series with instant visual reactivity.
- **Responsive Source Cards**: Display category badges, protocols, update cadences, reliability tiers, auth requirements, key series monospace tags, and sample institutional queries.
- **Interactive RAG Search Integration**: The `🔍 Interactive Research RAG` tab dynamically renders matching quantitative feeds above research citations whenever user intent corresponds to quantitative or flow datasets.

### 7.10 Dual-Verification Testing & Quality Governance Mandate
All RAG and Data Catalog features must pass the **Dual-Verification Mandate**:
1. **Backend Test Evidence**: 100% automated pytest coverage in [`tests/rag/`](file:///u:/PythonN/tests/rag/) (71 passing unit and integration tests) asserting schema validity, multi-source routing, harvester rules, and zero-mock policy compliance.
2. **Live Browser UI Proof (Playwright)**: End-to-end automated browser execution in [`tests/rag/verify_harvester_ui.py`](file:///u:/PythonN/tests/rag/verify_harvester_ui.py) validating:
   - 0 Dash frontend error modals (`.dash-fe-error`).
   - 0 console exception errors.
   - Verified DOM rendering of all 7 main tabs including Subtab 7 (`📡 Research Harvester Fleet`).
   - Live portal health indicators and 1-click login bootstrap triggers.
   - Card inline pacing controls, modal opening/closing, and interactive watchlist mutations.
   - Execution waterfall charts with 6 child spans and external source audit console with JSON payload inspect modal.
   - Dual-tier AI profile badges (`⭐ Active`, `🛡️ Backup`) and Unified DAO status preserved.
   - Artifact screenshots captured and persisted to brain directory (`harvester_fleet_ui.png`).

### 7.11 Authenticated Research Harvester Fleet (`src/rag/ingestion/harvesters/`)
The platform integrates an authenticated sell-side research crawling fleet providing direct ingestion of macro and strategy publications:
- **`BasePortalHarvester` ([`src/rag/ingestion/harvesters/base.py`](file:///u:/PythonN/src/rag/ingestion/harvesters/base.py))**: Abstract base class defining the standard harvesting lifecycle: `authenticate()`, `discover_reports()`, `filter_reports()`, and `download_report()`.
- **`JPMMHarvester` ([`src/rag/ingestion/harvesters/jpmm.py`](file:///u:/PythonN/src/rag/ingestion/harvesters/jpmm.py))**: Crawls J.P. Morgan Markets (`https://jpmm.com`), navigating the Markets Research portal, extracting report metadata, and downloading research PDFs.
- **`CitiVelocityHarvester` ([`src/rag/ingestion/harvesters/citi_velocity.py`](file:///u:/PythonN/src/rag/ingestion/harvesters/citi_velocity.py))**: Automates Citi Velocity research discovery across macro, FX, and rates publications.
- **`GSMarqueeHarvester` ([`src/rag/ingestion/harvesters/gs_marquee.py`](file:///u:/PythonN/src/rag/ingestion/harvesters/gs_marquee.py))**: Crawls Goldman Sachs Marquee research portal with session re-use and document extraction.
- **Factory Registration (`get_harvester`)**: Polymorphic instantiator loading the appropriate dealer scraper with injected `PortalAuthManager`, `HarvesterRulesEngine`, `ManifestStore`, `ExternalSourceAuditLogger`, and `RAGTracer`.

### 7.12 Dealer Rules Engine, Watchlist Editor & Human-Like Download Pacing
- **Declarative YAML Rules ([`config/harvester_rules.yaml`](file:///u:/PythonN/config/harvester_rules.yaml))**:
  - Configures per-dealer crawling behaviors, enabling/disabling individual desks.
  - Watchlist matching against authors, tickers, keywords, and publication categories.
- **Interactive Rules Editor & Persistence API (`HarvesterRulesEngine.save_portal_config`)**:
  - Dynamically mutates configuration in memory and serializes back to YAML on disk without platform restart.
  - Supports both card-level inline pacing inputs and rich modal editing.
- **Human-Like Randomized Download Pacing**:
  - Enforces randomized delays $\Delta t \sim \mathcal{U}(\text{min\_sec}, \text{max\_sec})$ (default 20s–120s) between consecutive report downloads in a batch.
  - Prevents dealer security throttling, anti-scraping blocks, and credential invalidation.
  - Emits real-time `PACING_WAIT` audit telemetry for full observability.

### 7.13 End-to-End Tracing Waterfall & External Source Audit Telemetry Console
- **`RAGTracer` Execution Spans ([`src/rag/tracing/tracer.py`](file:///u:/PythonN/src/rag/tracing/tracer.py))**:
  - Hierarchical trace spans capturing timing breakdown across ingestion stages:
    $$\text{Total Duration} = \tau_{\text{acquisition}} + \tau_{\text{docling\_parse}} + \tau_{\text{trade\_extract}} + \tau_{\text{vector\_index}} + \tau_{\text{sidecar\_gen}}$$
  - Saved as structured JSON in `data/rag_traces/` and visualized as horizontal execution waterfalls in Dash.
- **`ExternalSourceAuditLogger` Audit Trail ([`src/rag/audit/audit_logger.py`](file:///u:/PythonN/src/rag/audit/audit_logger.py))**:
  - Persists all network and dealer interactions to `data/audit/external_sources.duckdb`.
  - Records timestamp, dealer portal, action type (`LOGIN`, `DOWNLOAD`, `PACING_WAIT`, `PARSE`, `INDEX`), status (`SUCCESS`, `FAILURE`, `ABSTAIN`), and payload metadata.

### 7.14 Dash Subtab 7: Research Harvester Fleet Control Center
Exposed in [`src/dash_app/tabs/research_rag_tab.py`](file:///u:/PythonN/src/dash_app/tabs/research_rag_tab.py) and [`src/dash_app/components/rag_harvester_view.py`](file:///u:/PythonN/src/dash_app/components/rag_harvester_view.py):
- **Subtab 7 Header & Metrics**: Global status badges, total harvested documents, active session counts, and storage volume.
- **Portal Health Cards**: Responsive cards for JPMM, Citi Velocity, and GS Marquee displaying authentication state (Active 🟢, Expired 🔴, Unconfigured ⚪), hours remaining, and 1-click login bootstrap buttons (Chrome & Edge).
- **Inline Pacing Controls**: Card-level min/max pacing number inputs (`#card-pacing-min-{pid}`, `#card-pacing-max-{pid}`) with immediate `Save Pacing` action buttons (`#btn-save-card-pacing-{pid}`).
- **Interactive Watchlist Modal Editor**:
  - Triggered by `✏️ Edit Watchlist & Rules` button on each card.
  - Multi-select pill badges (`dcc.Dropdown(multi=True)`) displaying active authors, tickers, keywords, and categories with individual `×` removal.
  - Inline input groups (`+ Add Author / Keyword / Category`) for dynamic addition of custom strings.
  - Min/max download pacing seconds configuration with instant persistence via `HarvesterRulesEngine.save_portal_config()`.
- **Execution Waterfall & Job Trace Explorer**: Visual horizontal waterfall graphs showing elapsed latency per pipeline stage for recent RAG ingestion jobs.
- **Recent Downloads & Manifest Blotter**: Interactive table showing ingested reports, dealer source, publication date, report title, file size, and deduplication SHA-256 hash.
- **External Source Audit & Debug Console**: Filterable live event table with 1-click `Inspect JSON` payload modal.

---

## 8. Two-Tier Active & Backup Model Management & Failover (`src/core/`)

The platform implements an institutional **Two-Tier AI Model Management and Resilient Failover Architecture** ensuring zero downtime during API disruptions.

```
┌────────────────────────────────────────────────────────────────────────┐
│                   ACTIVE & BACKUP AI GOVERNANCE                        │
├───────────────────────────────────┬────────────────────────────────────┤
│ Component                         │ Role & File Target                 │
├───────────────────────────────────┼────────────────────────────────────┤
│ Profile Model Registry & API      │ `src/core/llm_profiles.py`         │
│ Profile Storage Configuration     │ `config/llm_profiles.json`         │
│ Model Manager UI & Ping Probes    │ `src/dash_app/tabs/llm_profiles_tab`│
│ Agent Execution Failover Handler  │ `src/core/llm_agent.py`            │
│ Copilot State Machine Failover    │ `src/core/copilot_graph.py`        │
│ LangGraph Workflow Failover       │ `src/core/agent_graph.py`          │
│ Vision Multimodal Failover        │ `src/dash_app/tabs/vision_quant_tab`│
└───────────────────────────────────┴────────────────────────────────────┘
```

### 8.1 Dual-Tier Assignment & Catalog Hierarchy
- **`⭐ Active Profile` (`is_default: true`)**: The platform-wide primary engine. All agent graphs, Copilot sessions, macro syntheses, and vision tabs default to this engine.
- **`🛡️ Backup Profile` (`is_backup: true`)**: The user-designated fallback engine. If the primary engine encounters a timeout (504), rate limit (429), or authentication error, the runner automatically redirects execution to the backup engine.
- **Catalog Ordering Hierarchy**:
  1. `Priority 0`: Active Profile (Gold Star ⭐)
  2. `Priority 1`: Backup Profile (Blue Shield 🛡️)
  3. `Priority 2`: Operational / Ready with configured credentials (Green Dot 🟢)
  4. `Priority 3`: Unconfigured Profiles (White Dot ⚪)

### 8.2 Interactive Model Management UI
- **Live KPI Dashboard**: Visual status indicators for Active Engine, Backup Failover, Total Profiles, and Environment API Keys.
- **Card Actions**: Instant assignment via `⭐ Set Active` and `🛡️ Set Backup` buttons with automatic mutual exclusion and disk persistence.
- **Diagnostic Probes**: Single-click connection latency testing and live `/models` endpoint discovery.

---

## 9. Step-by-Step System Rebuild Instructions

To rebuild the platform from scratch:

### Step 1: Environment Setup
```powershell
# 1. Create Python 3.12 Virtual Environment
python -m venv .venv312
.\.venv312\Scripts\Activate.ps1

# 2. Install Core Dependencies
pip install QuantLib pandas numpy scipy plotly dash dash-bootstrap-components dash-mantine-components dash-iconify langchain-core langchain-openai langgraph pytest pydantic-settings
```

### Step 2: Source Code Assembly Order
1. **Core Settings, Profiles & OMS**: Implement `src/core/settings.py`, `src/core/llm_profiles.py`, and `src/core/oms.py`.
2. **DAO Data Layer**: Implement `src/data/access/types.py`, `src/data/access/query.py`, and `src/data/access/facade.py`.
3. **QuantLib Pricing Layer**: Implement `src/pricing/ql_opt.py` and `src/pricing/options_scanner.py`.
4. **Institutional RAG & Valuation Layer**: Implement `src/rag/synthesis/`, `src/rag/schemas/`, `src/rag/extractors/`, and `src/rag/pricing/`.
5. **Portfolio Backtesting Engine**: Implement `src/backtest/portfolio_backtester.py` and `src/backtest/engine.py`.
6. **AI Copilot & UI Tools**: Implement `src/core/copilot_graph.py`, `src/core/llm_tools.py`, and `src/core/copilot_ui_tools.py`.
7. **Dash UI & Engine Adapters**: Implement `src/dash_app/tabs/` (including `research_rag_tab.py`, `cb_policy_tab.py`, and `llm_profiles_tab.py`).

### Step 3: Verification Test Execution
Run the verification test suites:
```powershell
# Active & Backup AI profile verification
.\.venv312\Scripts\python.exe u:\PythonN\run_profile_tests.py

# Full Institutional RAG & DAO test suite
.\.venv312\Scripts\python.exe u:\PythonN\run_rag_tests.py
```

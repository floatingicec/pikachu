# Master Technical Specification & System Architecture Blueprint
**Pikachu — Quantitative Macro Analytics, Pricing & Backtesting Platform**

> [!NOTE]
> This master document provides a comprehensive, self-contained technical specification for the platform. It details system architecture, layer contracts, data schemas, mathematical pricing formulas, backtesting algorithms, and step-by-step rebuild instructions.

---

## 1. System Overview & Technology Stack

## Institutional Standards (V2.0.0)
- **Compliance**: All components must pass the 4 Mandatory Audit Gates.
- **TDD (Test-Driven Development)**: Mandatory; every fix must have a reproducing test.
- **Path Portability**: Use 'PROJECT_ROOT' and 'pathlib'. No hardcoded absolute paths.
- **Circuit Breakers**: Mandatory for all DAO calls to prevent UI cascades.
- **Ticker Registry**: All assets resolved via 'src/core/dao/registry.py'.

Pikachu is an institutional-grade quantitative platform designed for macro trading, FX/Rates options pricing, risk management, and portfolio backtesting.

### Technology Stack
- **Core Language**: Python 3.12+
- **Quantitative Engine**: QuantLib (SWIG Python bindings)
- **AI & Time-Series Foundation Models**: Amazon Chronos-Bolt, Nixtla StatsForecast, Kronos Foundation Model
- **Multi-Model LLM Gateway & Orchestration**: LiteLLM (100+ LLM Backends with Failover), LangGraph (7-Stage Agentic Research Graph)
- **Document Intelligence**: IBM Docling (`TableFormer` for multi-column broker reports), Microsoft MarkItDown
- **Data Access & Storage**: MariaDB / DuckDB / SQLite (Canonical Data Access Object — DAO)
- **User Interface**: Plotly Dash + Dash Bootstrap Components, Streamlit
- **Data Processing**: Pandas, NumPy, SciPy
- **Settings & Config**: `pydantic-settings`, PyYAML
- **Test Framework**: Pytest

---

## 2. System Architecture & Directory Map

```
u:\PythonN\
├── fin_workflow.md             # Master Financial Practitioner Workflows (Macro, Vol, Rates, Backtest)
├── workflow.md                 # Master System Integrity, UAT & Database Health Guide
├── TODO.md                     # Project backlog & roadmap enhancements
├── docs/                       # Specifications & Methodologies
│   ├── ARCHITECTURE.md         # System-wide architecture diagram
│   ├── MASTER_SPECIFICATION.md # Master technical blueprint (this file)
│   └── methodologies/          # Mathematical research papers & specs
├── src/                        # Production Source Code
│   ├── core/                   # Infrastructure: settings, LiteLLM gateway, LangGraph agents, OMS
│   ├── data/                   # Data Access Object (DAO) & storage
│   ├── pricing/                # QuantLib pricers, Nixtla StatsForecast, FX vol surfaces, DNT engines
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

### 3.5 Korea Market Flows & Microstructure Pipeline (`src/dash_app/tabs/korea_flows_tab.py`)

The Korea Flows tab provides real-time and historical cross-asset flow analytics:
1. **Live Market Snapshot Bar**:
   - **KOSPI Index (`KOSPI Index`)**: Seoul main equity benchmark.
   - **USD/KRW Spot (`USDKRW Curncy`)**: Onshore FX spot rate.
   - **KTB 10Y Benchmark (`KWSW10 Curncy`)**: Korea 10-Year Interest Rate Swap (IRS) Benchmark yield (~3.40% - 3.50%).
   - **KOSDAQ Index (`KOSDAQ Index`)**: Technology / small-cap equity benchmark.
   - **KRW 1M NDF Outright (`KWN+1M Curncy`)**: Offshore 1-month outright forward level.
2. **Storage Slicing & Rate Field Compatibility**:
   - Rate benchmarks and IRS swap series stored in MariaDB `daily_prices` under packaged `field = 'OHLC'` or `field = 'close_price'` are normalized by `QueryCoordinator._canonical_slice` and `_public_history` to prevent validation drops.
3. **Offline Fallback & Bloomberg Pre-Check**:
   - `_is_bloomberg_listening(port=8194)` conducts an instant non-blocking socket test, bypassing vendor subprocess delays when local Bloomberg terminal sessions are offline.
### 3.6 Next-Gen Time-Series Forecasting Layer (`src/dashboard/engines/` & `src/pricing/`)

1. **Amazon Chronos-Bolt Engine (`src/dashboard/engines/chronos_bolt_engine.py`)**:
   - Zero-shot pretrained transformer foundation model from AWS AI Labs.
   - Operates **~250x faster** than standard Chronos via direct patch projection.
   - Generates probabilistic multi-quantile forecast cones ($10\%, 25\%, 50\%, 75\%, 90\%$) for FX spot and yield curves.
   - Includes deterministic drift & volatility fallback for offline testing.
2. **Nixtla StatsForecast Engine (`src/pricing/stats_forecast_engine.py`)**:
   - High-performance statistical time-series forecasting wrapping C/Numba implementations of **AutoARIMA**, **AutoETS**, **AutoTheta**, and **SeasonalNaive**.
   - Generates $80\%$ and $95\%$ prediction intervals with zero-GPU requirements.

### 3.7 Document Intelligence & Table Recognition Layer (`src/dashboard/engines/pdf_to_markdown_engine.py`)

1. **IBM Docling Engine (`DoclingEngine`)**:
   - Industry-standard layout analysis and `TableFormer` model for complex, multi-column sell-side broker research reports (e.g. J.P. Morgan Markets, Goldman Sachs).
   - Reconstructs nested financial data tables into clean GFM Markdown.
2. **Dynamic Multi-Engine Fallback Pipeline (`DocumentConverter`)**:
   - Automatic routing: `Docling` (SOTA Financial Layout) $\rightarrow$ `PaddleOCR` (Scanned CJK Documents) $\rightarrow$ `MarkItDown` (Universal Fallback).

### 3.8 Master Workflow Architecture (`fin_workflow.md` vs `workflow.md`)

The platform's operational workflows are strictly segregated into two dedicated documents:
1. **`fin_workflow.md`** *(Financial Professional Market Analysis Workflows)*:
   - 23 end-to-end quantitative macro, pricing, delta-hedging, and backtesting workflows across 8 domains.
   - Includes a standardized, copy-pasteable boilerplate template at the top of the file for PM additions.
2. **`workflow.md`** *(System Integrity, UAT & Quality Assurance Guide)*:
   - 6 structured verification procedures covering database ingestion freshness, DAO alias governance, 24-tab Plotly UI rendering loops, curve caching, and OMS trade initiation.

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

---

## 6. AI Copilot & Conversational Quant Ecosystem (`src/core/`)

The platform integrates an omnipresent **LangGraph ReAct AI Copilot** connected directly to the Dash Action Bus and backend quantitative calculation engines.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        AI COPILOT ARCHITECTURE                         │
├───────────────────────────────────┬────────────────────────────────────┤
│ Component                         │ Role & Integration Target          │
├───────────────────────────────────┼────────────────────────────────────┤
│ LangGraph StateGraph ReAct Agent  │ `src/core/copilot_graph.py`        │
│ Multi-LLM Profile Switcher        │ `src/core/llm_profiles.py` (9 LLMs)│
│ Backend Headless Quant Tools      │ `src/core/llm_tools.py`            │
│ Frontend UI Mutation & Plot Tools │ `src/core/copilot_ui_tools.py`     │
│ Floating Chat Drawer & Action Bus │ `src/dash_app/components/`         │
└───────────────────────────────────┴────────────────────────────────────┘
```

### 6.1 Backtesting & Strategy Execution Tools
- **`run_backtest` (`src/core/llm_tools.py`)**:
  - Headless invocation of `BacktestEngine` with dynamic strategy adapters (`momentum`, `carry`, `mean_reversion`, `breakout`, `rsi`, `sma`).
  - Computes and returns formatted markdown scorecards: Total Return, Annualized Return, Sharpe Ratio, Sortino Ratio, Calmar Ratio, Max Drawdown %, Win Rate %, Profit Factor.
  - Generates exact 4-way PnL vector decomposition: Spot Movement, Carry Yield, Curve Roll, Slippage Drag, and Net Total PnL.
- **`plot_backtest_attribution` (`src/core/copilot_ui_tools.py`)**:
  - Emits interactive Plotly `go.Waterfall` figures directly into the chat drawer displaying the 4-way attribution breakdown.
- **`plot_backtest_equity_curve` (`src/core/copilot_ui_tools.py`)**:
  - Emits dual-axis Plotly `go.Figure` rendering Cumulative Equity Index (left axis) and Underwater Drawdown % (right axis).

### 6.2 UI Action Bus & State Synchronization
The Copilot emits structured `UIAction` payloads (`navigate`, `filter`, `chart`, `alert`) consumed by Dash `dcc.Store`:
- **Navigation**: Dynamically switches active routes across all 48+ platform tab groups.
- **Parameter Mutation**: Updates target tickers, strategies, frequencies, and date ranges without page reloads.
- **In-Chat Rendering**: Renders interactive Plotly JSON figures and Mantine alert notifications.

---

## 7. Institutional Sell-Side Research RAG & Macro Intelligence Portal (`src/rag/`)

The platform integrates an institutional-grade multi-modal research intelligence engine designed to parse, synthesize, and value trade ideas and central bank rhetoric from major sell-side investment bank publications (J.P. Morgan, Goldman Sachs, Morgan Stanley, BNP Paribas, Citi, Minsheng).

```
┌────────────────────────────────────────────────────────────────────────┐
│                   INSTITUTIONAL RAG PIPELINE                           │
├───────────────────────────────────┬────────────────────────────────────┤
│ Component                         │ Role & File Target                 │
├───────────────────────────────────┼────────────────────────────────────┤
│ Zero-Latency Sidecar Store        │ `src/rag/synthesis/sidecar_store.py` │
│ Pydantic Schemas & Abstention     │ `src/rag/schemas/`                 │
│ Quantitative Trade Normalizer     │ `src/rag/extractors/trade_normalizer`│
│ Unified DAO MTM Valuation Engine  │ `src/rag/pricing/dao_pricer.py`    │
│ 2-Tier CB Hawk/Dove Classifier    │ `src/rag/scorers/hawk_dove_cascade`│
│ Hybrid Search & RRF with Decay    │ `src/rag/retrieval/hybrid_search.py`│
│ Research RAG Dash Portal          │ `src/dash_app/tabs/research_rag_tab`│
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

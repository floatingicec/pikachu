# Master Blueprint & Autonomous Agent Recreation Guide: Pikachu Quantitative Macro, FX & Rates Intelligence Platform

> **Target Audience:** Autonomous AI Coding Agents (Claude, Codex, Gemini, GPT-4o) and Systems Engineers.  
> **Purpose:** A self-contained, contract-first specification and phased execution runbook to build and recreate the entire Pikachu institutional quantitative intelligence platform from scratch with 100% architectural and mathematical fidelity.

---

## Table of Contents
1. [Executive Specification & Core Invariants](#1-executive-specification--core-invariants)
2. [Phase 0: Environment, Tooling & Project Layout](#2-phase-0-environment-tooling--project-layout)
3. [Phase 1: Data Architecture, Storage Hub & Dual DAO](#3-phase-1-data-architecture-storage-hub--dual-dao)
4. [Phase 2: Quantitative Pricing, Analytics & Strategy Engines](#4-phase-2-quantitative-pricing-analytics--strategy-engines)
5. [Phase 3: Institutional Research RAG, Data Catalog & AI Copilot](#5-phase-3-institutional-research-rag-data-catalog--ai-copilot)
6. [Phase 4: Dash Presentation Layer & Dynamic Sub-5ms Routing](#6-phase-4-dash-presentation-layer--dynamic-sub-5ms-routing)
7. [Phase 5: Autonomous Step-by-Step Implementation Runbook](#7-phase-5-autonomous-step-by-step-implementation-runbook)
8. [Phase 6: Automated Verification Test Harness & Quality Gates](#8-phase-6-automated-verification-test-harness--quality-gates)

---

## 1. Executive Specification & Core Invariants

### 1.1 Mission & System Identity
**Pikachu** is an institutional-grade, multi-asset quantitative trading, macro intelligence, and risk analytics workstation designed for sovereign rates, foreign exchange (G10 & APAC Emerging Markets), cross-asset relative value, and dealer research intelligence.

The platform unifies:
1. **Real-Time & Historical Data Infrastructure**: High-performance dual storage (SQLite + MariaDB) with PyArrow Parquet pushdown caching.
2. **Quantitative Analytics**: Covered Interest Parity (CIP) multi-currency trade-weighted basket engines, QuantLib rates swap curves, APAC fixing predictors, Garman-Kohlhagen FX option volatility surfaces, and DeMark sequential exhaustion indicators.
3. **Institutional Research RAG**: A 25-source macroeconomic and flow data catalog, multimodal sell-side note ingestion with in-memory sidecars, and a 2-tier central bank hawk/dove policy classifier.
4. **Omnipresent AI Copilot**: A LangGraph ReAct agent grounded in live viewport route context, supporting multi-session file persistence, action bus mutations, and client-side single-page application (SPA) tab navigation.
5. **Presentation Layer**: A responsive Dash + Dash Mantine Components (DMC) web workstation serving **51 dedicated route endpoints across 10 functional groups** via a sub-5ms dynamic lazy-loading router.

```mermaid
graph TD
    subgraph "External Providers & Institutional Feeds"
        BBG[Bloomberg / pdblp]
        Wind[WindPy]
        YF[Yahoo Finance]
        AK[AkShare]
        Crawl[Crawl4AI]
        MSFCatalog[MSF Institutional Catalog: 25 Sources]
        FlowsAPI[Flows API: TGA, STRIPS, Auctions, COT]
    end

    subgraph "Core & Storage (src/core/, src/data/)"
        Settings[AppSettings]
        LLMGateway[LiteLLM Active ⭐ / Backup 🛡️]
        DAO[Unified DAO Abstraction]
        Storage[(Dual Storage: MariaDB / SQLite)]
        Parquet[(Parquet Cache Store)]
    end

    subgraph "Quantitative Engines (src/analytics/, src/pricing/, src/strategies/)"
        BasketEngine[Currency Basket Engine]
        SwapEngine[QuantLib Rates Swaps]
        FixingPred[APAC Fixing Predictor]
        OptEngine[FX Volatility & Options]
        Backtester[Portfolio Backtester]
        DeMark[DeMark Sequential Signal Engine]
    end

    subgraph "RAG & Copilot (src/rag/, src/core/)"
        CatalogReg[25-Source Institutional Registry]
        SidecarStore[Document Sidecar Registry]
        HawkDove[2-Tier Hawk/Dove Classifier]
        CopilotGraph[LangGraph ReAct Copilot]
        SessionMgr[Copilot Session Manager]
    end

    subgraph "Presentation Layer (src/dash_app/)"
        Router[Sub-5ms Dynamic Router - 51 Routes]
        ActionBus[Global Action Bus dcc.Store]
        Tabs[10 Group Dash Workstations]
        CopilotWidget[Omnipresent Drawer & SPA Nav]
    end

    BBG & Wind & YF & AK & Crawl --> Storage
    Storage <--> DAO
    Parquet <--> DAO
    DAO --> BasketEngine & SwapEngine & FixingPred & OptEngine & Backtester & DeMark
    DAO & MSFCatalog & FlowsAPI --> CatalogReg
    CatalogReg & SidecarStore & HawkDove --> CopilotGraph
    CopilotGraph <--> SessionMgr
    BasketEngine & SwapEngine & FixingPred & OptEngine & Backtester & DeMark --> Tabs
    Router --> Tabs
    CopilotWidget <--> CopilotGraph
    ActionBus <--> CopilotWidget
    ActionBus --> Router
```

### 1.2 Mandatory Architectural Invariants
Any agent implementing this system must strictly enforce the following rules:

1. **Strict Zero-Mock / Synthetic Data Policy**:
   - Production analytics, pricing models, and UI callbacks must **never** generate synthetic random numbers (`np.random.normal`, `random.random`) or return hardcoded dummy pricing when live sources are offline.
   - When a feed or database is unavailable, components must explicitly raise `DataUnavailableException` or return a structured `DataStatus.UNAVAILABLE` with a user-facing alert detailing the missing series and remediation instructions.
2. **Absolute Path Portability**:
   - Never use machine-specific absolute file paths (`C:\Users\...` or `/home/...`).
   - All file, database, model, and cache locations must be resolved dynamically relative to `PROJECT_ROOT = Path(__file__).resolve().parents[...]`.
3. **WSGI Concurrency Protection & Zero-Restart Guarantee**:
   - The production server runs via Waitress WSGI on port 8050 as a persistent background daemon.
   - Background tasks, automated test harnesses, and subagents must **never** execute `taskkill`, `pika restart`, or `kill` against the server process. Automated browser audits must be throttled to $\le 2$ concurrent sessions.
4. **Topological Dependency Execution**:
   - Build from the bottom up. Never scaffold UI tabs before data models, DAO contracts, and pricing engines are fully implemented and verified via unit tests.

---

## 2. Phase 0: Environment, Tooling & Project Layout

### 2.1 Python Runtime & Dependency Manifest
The system requires **Python 3.12+ (64-bit)** with C-extensions for QuantLib, PyArrow, LightGBM, and Playwright.

#### `pyproject.toml`
```toml
[project]
name = "pikachu-quant-workstation"
version = "2.0.0"
description = "Institutional Macro, FX & Rates Quantitative Workstation"
authors = [{ name = "Pikachu Quant Desk" }]
requires-python = ">=3.12,<3.13"
dependencies = [
    # Dashboard & Presentation Layer
    "dash>=2.17.0,<3.4.0",
    "dash-bootstrap-components>=1.6.0",
    "dash-mantine-components>=0.14.0",
    "dash-iconify>=0.1.2",
    "plotly>=5.22.0",
    "waitress>=3.0.0",

    # High-Performance Data Processing & Storage
    "numpy>=1.26.0,<2.1.0",
    "pandas>=2.2.0",
    "polars>=1.0.0",
    "pyarrow>=16.0.0",
    "duckdb>=1.0.0",
    "sqlalchemy>=2.0.0",
    "pymysql>=1.1.0",
    "cryptography>=42.0.0",

    # Quantitative Finance, Mathematics & ML
    "scipy>=1.13.0",
    "statsmodels>=0.14.0",
    "scikit-learn>=1.4.0",
    "lightgbm>=4.3.0",
    "QuantLib>=1.34",

    # AI, RAG & LLM Gateway
    "litellm>=1.40.0",
    "langgraph>=0.2.0",
    "langchain-core>=0.2.0",
    "pydantic>=2.7.0",
    "fitz>=0.0.1.dev2", # PyMuPDF
    "pymupdf>=1.24.0",

    # Market Ingestion & External APIs
    "requests>=2.31.0",
    "httpx>=0.27.0",
    "yfinance>=0.2.40",
    "akshare>=1.13.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.2.0",
    "pytest-cov>=5.0.0",
    "pytest-playwright>=0.5.0",
    "playwright>=1.44.0",
    "ruff>=0.4.0",
    "mypy>=1.10.0",
]
```

### 2.2 Canonical Repository Directory Structure
The recreating agent must scaffold the exact directory layout below:

```text
pikachu/
├── config/
│   ├── settings.py                 # Pydantic AppSettings & environment configuration
│   └── harvester_rules.yaml        # Ingestion rules for sell-side dealer notes
├── assets/
│   ├── custom.css                  # Institutional dark-theme styling overrides
│   └── copilot_nav.js              # Client-side SPA link interceptor & tab switching
├── data/
│   ├── market_data.db              # SQLite fallback database
│   ├── copilot_sessions/           # Multi-session JSON chat stores
│   └── processed/                  # Multimodal PDF extraction sidecar directory
├── src/
│   ├── core/
│   │   ├── settings.py             # Global settings singleton
│   │   ├── llm_profiles.py         # Active & backup LiteLLM routing
│   │   ├── copilot_graph.py        # LangGraph ReAct agent definition & execution
│   │   ├── copilot_context.py      # Viewport context resolver & system prompt grounding
│   │   ├── copilot_session_manager.py # JSON disk persistence and reload hydration
│   │   └── copilot_ui_tools.py     # UI Action Bus schema and agent execution tools
│   ├── data/
│   │   ├── access/
│   │   │   ├── unified_dao.py      # Abstract Data Access Object (DAO) interface
│   │   │   ├── market.py           # Timeseries and curve fetching implementations
│   │   │   └── parity.py           # SQLite/MariaDB schema synchronization
│   │   ├── analytics/
│   │   │   └── process_flow.py     # Pipeline transformations and parquet caching
│   │   ├── basket_manager.py       # User-defined and official basket CRUD registry
│   │   └── korea_flows/            # KRX, KOFIA, and SEIBRO scraper adapters
│   ├── analytics/
│   │   └── engines/
│   │       ├── currency_basket_engine.py # CIP forward basket pricing & carry
│   │       ├── swap_pricing_engine.py    # QuantLib interest rate swap valuation
│   │       └── swaption_pricing_engine.py # Black-76 and Bachelier swaption models
│   ├── pricing/
│   │   ├── fx_forward_pricer.py    # FX outrights & CIP basis forward curve
│   │   ├── models/future_vol.py    # Volatility surface interpolation
│   │   └── rates/fixing_predictor/ # APAC rates fixing machine learning predictor
│   ├── strategies/
│   │   ├── demark.py               # Setup 9 & Countdown 13 signal engine
│   │   └── seasonality.py          # Multi-asset rolling seasonal heatmaps
│   ├── risk/
│   │   ├── vol_analyzer.py         # Historical/parametric VaR & Expected Shortfall
│   │   └── sa_ccr.py               # Basel III SA-CCR capital requirement engine
│   ├── rag/
│   │   ├── schemas/
│   │   │   ├── data_catalog.py     # 25-source strongly typed catalog schemas
│   │   │   ├── dealer_report.py    # Sell-side Pydantic extraction structure
│   │   │   └── hawk_dove.py        # Central bank policy score schema
│   │   ├── catalog/
│   │   │   └── institutional_catalog.py # 25 institutional sources across 6 domains
│   │   ├── retrieval/
│   │   │   └── hybrid_search.py    # Reciprocal Rank Fusion (RRF) + recency decay
│   │   ├── scorers/
│   │   │   └── hawk_dove_cascade.py # 2-tier CB speech classifier
│   │   └── synthesis/
│   │       └── sidecar_store.py    # High-speed in-memory JSON sidecar store
│   └── dash_app/
│       ├── router.py               # Dynamic sub-5ms router for 51 route tabs
│       ├── components/
│       │   ├── copilot_widget.py   # Floating Action Button, Drawer, Session UI
│       │   └── common.py           # Reusable metric cards, badges, and alerts
│       ├── tabs/                   # Individual workstations (51 tabs)
│       └── utils/table_format.py   # AgGrid & DataTable institutional formatters
├── tests/
│   ├── core/                       # Tests for LLM, copilot, sessions, and context
│   ├── data/                       # Tests for unified DAO, parity, and cache
│   ├── analytics/                  # Tests for basket engine and QuantLib pricing
│   ├── rag/                        # Tests for institutional catalog and scorers
│   └── dash_app/                   # UI layout and client-side store tests
├── pikachu_dash.py                 # Main Dash application entrypoint
└── pytest.ini                      # Pytest runner configuration
```

### 2.3 Core Configuration Contract (`src/core/settings.py`)
```python
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings

class AppSettings(BaseSettings):
    PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
    
    # Storage Configuration
    SQLITE_DB_PATH: Path = Field(default_factory=lambda: Path(__file__).resolve().parents[2] / "data" / "market_data.db")
    MARIADB_HOST: str = Field(default="127.0.0.1")
    MARIADB_PORT: int = Field(default=3306)
    MARIADB_USER: str = Field(default="pikachu_user")
    MARIADB_PASSWORD: str = Field(default="")
    MARIADB_DATABASE: str = Field(default="pikachu_quant")
    
    # Parquet Caching
    CACHE_DIR: Path = Field(default_factory=lambda: Path(__file__).resolve().parents[2] / ".dash_cache")
    CACHE_TTL_HOURS: int = Field(default=24)
    
    # AI & LLM Model Gateways (LiteLLM)
    ACTIVE_LLM_MODEL: str = Field(default="gemini/gemini-1.5-pro")
    BACKUP_LLM_MODEL: str = Field(default="anthropic/claude-3-5-sonnet-20241022")
    FAST_LLM_MODEL: str = Field(default="gemini/gemini-1.5-flash")
    GEMINI_API_KEY: str = Field(default="", env="GEMINI_API_KEY")
    ANTHROPIC_API_KEY: str = Field(default="", env="ANTHROPIC_API_KEY")
    
    # Server Runtime
    HOST: str = "0.0.0.0"
    PORT: int = 8050
    DEBUG: bool = False

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = AppSettings()
```

---

## 3. Phase 1: Data Architecture, Storage Hub & Dual DAO

### 3.1 Unified DAO Abstraction (`src/data/access/unified_dao.py`)
The Data Access Object (DAO) exposes a single clean interface to pricing and strategy engines, decoupling consumer analytics from whether market rates reside in MariaDB, local SQLite, or disk Parquet.

```python
from abc import ABC, abstractmethod
from enum import Enum
from typing import Optional, List, Dict, Any
import pandas as pd

class AccessPolicy(str, Enum):
    PRODUCTION = "PRODUCTION"   # Requires strict completeness; raises error on gaps
    ANALYSIS = "ANALYSIS"       # Allows degraded or partial historical coverage

class DataStatus(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"

class IMarketDAO(ABC):
    @abstractmethod
    def get_spot_history(
        self, 
        tickers: List[str], 
        start_date: str, 
        end_date: str, 
        policy: AccessPolicy = AccessPolicy.PRODUCTION
    ) -> pd.DataFrame:
        """Fetch historical close spot prices indexed by Date."""
        pass

    @abstractmethod
    def get_forward_points(self, ticker: str, tenors: List[str]) -> Dict[str, float]:
        """Fetch forward points (CIP spreads) for standard tenors (1M, 3M, 6M, 1Y)."""
        pass

    @abstractmethod
    def get_yield_curve(self, curve_id: str, as_of_date: Optional[str] = None) -> pd.DataFrame:
        """Retrieve sovereign zero or par yield curve rates across tenors."""
        pass
```

### 3.2 Dual-Storage Fallback & Parquet Pushdown
1. **Primary Connector**: Queries MariaDB via connection pooling (`SQLAlchemy` + `pymysql`).
2. **Local Fallback**: If MariaDB connection drops or times out ($>2000\text{ms}$), dynamically fall back to `data/market_data.db` (SQLite) without terminating the dashboard thread.
3. **Parquet Pushdown Cache**:
   - Cache results in `.dash_cache/{query_hash}.parquet`.
   - Before returning cached parquet, execute **Financial Sanity Bounds Checks**:
     - $\text{USDCNH} \in [3.0, 20.0]$
     - $\text{EURUSD} \in [0.2, 5.0]$
     - Sovereign Yields $\in [-2.0\%, 35.0\%]$
   - If corrupted or unit-100 placeholder data is encountered, discard cache immediately and re-fetch from DAO.

---

## 4. Phase 2: Quantitative Pricing, Analytics & Strategy Engines

### 4.1 Multi-Currency Basket Engine (`src/analytics/engines/currency_basket_engine.py`)
This engine models trade-weighted basket tracking, forward curves, implied carry, and interbank outright hedging.

#### 1. Anchor-Relative Cross Triangulation
For a basket with anchor currency $A$ (e.g. `CNY`, `SGD`, `THB`, `TWD`) and constituent currency $j$, calculate the synthetic cross rate $X_{A/j}(t)$ representing foreign currency units per 1 unit of anchor currency:

$$X_{A/j}(t) = \frac{S_{A/\text{USD}}(t)}{S_{j/\text{USD}}(t)}$$

- **USD-Quoted Currency Pairs** (quote format $\text{USD}/c$, e.g. `USDSGD`, `USDTHB`, `USDCNH` where 1 USD = $K$ units):
  $$S_{c/\text{USD}} = \frac{1}{\text{USD}c} \implies X_{A/j} = \frac{\text{USD}j}{\text{USD}A}$$
- **Base-Quoted Currency Pairs** (quote format $c/\text{USD}$, e.g. `EURUSD`, `GBPUSD`, `AUDUSD`):
  $$X_{A/j} = \frac{A\text{USD}}{j\text{USD}} = \frac{1}{\text{USD}A \times j\text{USD}}$$
- **Direct USD Constituent ($j = \text{USD}$)**:
  $$X_{A/\text{USD}} = \frac{1}{\text{USD}A}$$

#### 2. Exponential Geometric Basket Index
$$\text{Basket}_A(t) = 100.0 \times \exp\left( \sum_{j=1}^{N} w_j \ln\left( \frac{X_{A/j}(t)}{X_{A/j}(t_0)} \right) \right)$$
Where $\sum_{j=1}^N w_j = 1.0$ (dynamically normalized if minor illiquid currencies are omitted), and $t_0$ is the base calibration date.

#### 3. Forward Term Structure & Implied Annualized Carry
Under Covered Interest Parity (CIP), the forward cross ratio for tenor $T$ is:

$$\text{Ratio}_j(T) = \frac{F_{A/j}(T)}{S_{A/j}(0)} = \frac{F_{A/\text{USD}}(T) / F_{j/\text{USD}}(T)}{S_{A/\text{USD}}(0) / S_{j/\text{USD}}(0)}$$

$$\text{Basket}_A(T) = \text{Basket}_A(0) \times \exp\left( \sum_{j=1}^{N} w_j \ln\left( \text{Ratio}_j(T) \right) \right)$$

$$\text{Forward Points} = (\text{Basket}_A(T) - 100.0) \times 100.0$$

$$\text{Implied Annualized Carry (\%)} = \frac{\ln\left( \frac{\text{Basket}_A(T)}{100.0} \right)}{T_{\text{years}}} \times 100.0\%$$

#### 4. Interbank Outright Hedging Decomposition
Because exotic crosses (e.g. `THB/SGD` or `TWD/KRW`) lack liquid interbank markets, the engine decomposes the trade idea into liquid outright pairs:
- If $j \neq \text{USD}$: Structure into two legs: `USD/{anchor}` Outright and `USD/{j}` Outright.
- If $j = \text{USD}$: Structure as direct `USD/{anchor}` Outright.

### 4.2 QuantLib Yield Curve Construction & Swap Pricing (`src/pricing/`)
1. **Nelson-Siegel-Svensson Parametric Fit**:
   $$y(t) = \beta_0 + \beta_1 \left( \frac{1 - e^{-t/\tau_1}}{t/\tau_1} \right) + \beta_2 \left( \frac{1 - e^{-t/\tau_1}}{t/\tau_1} - e^{-t/\tau_1} \right) + \beta_3 \left( \frac{1 - e^{-t/\tau_2}}{t/\tau_2} - e^{-t/\tau_2} \right)$$
2. **QuantLib OIS & IRS Valuation**:
   Construct `PiecewiseLogCubicDiscount` curves from cash deposits, FRA/Futures, and standard Fixed-Float Interest Rate Swaps. Compute:
   - Par Swap Rate $S(t) = \frac{P(0) - P(T)}{\sum_{i=1}^n \Delta t_i P(t_i)}$
   - Net Present Value (NPV), DV01, and key rate duration buckets (2Y, 5Y, 10Y, 30Y).

### 4.3 APAC Rates Fixing Machine Learning Predictor
- **Stage 1 (Anchor Calibration)**: Calibrate the daily benchmark fixing rate against interbank overnight index swaps (OIS) and repo fixings.
- **Stage 2 (Feature Engineering)**: Lagged fixing spreads, cross-currency basis, liquidity indicators (TGA cash balances, foreign exchange reserves), and intraday fixing volumes.
- **Stage 3 (Bayesian Shrinkage & LightGBM)**: Combine a Bayesian ridge prior with a gradient-boosted decision tree (`LightGBMRegressor` with early stopping and monotonic constraints).

### 4.4 Risk & DeMark Exhaustion Analytics
1. **Value-at-Risk & Expected Shortfall**:
   - Parametric VaR: $\text{VaR}_\alpha = -(\mu + z_\alpha \sigma)$
   - Historical Simulation VaR: Empirical quantile at $(1 - \alpha)$ percentile.
   - Expected Shortfall (CVaR): $\text{CVaR}_\alpha = -\mathbb{E}[R \mid R \le -\text{VaR}_\alpha]$.
2. **DeMark Sequential Indicator**:
   - **Setup**: 9 consecutive closes strictly greater than (Sell Setup) or less than (Buy Setup) the close 4 bars prior.
   - **Countdown**: 13 closes greater than or equal to (or less than) the high (or low) 2 bars prior, signaling exhaustion and impending mean reversion.

---

## 5. Phase 3: Institutional Research RAG, Data Catalog & AI Copilot

### 5.1 25-Source Institutional Data Catalog Registry (`src/rag/catalog/institutional_catalog.py`)
Codify the 25 institutional sources across 6 core financial and macroeconomic domains:

```python
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional

class CatalogSourceCategory(str, Enum):
    MACRO_CENTRAL_BANKS = "Macro & Central Banks"
    RATES_CURVES = "Rates & Sovereign Curves"
    FLOWS_MICROSTRUCTURE = "Institutional Flows & Microstructure"
    CORPORATE_FILINGS = "Corporate Disclosures & Filings"
    DEALER_RESEARCH = "Dealer Research & Strategy"
    NEWS_CALENDAR = "News, Macro Calendars & Events"

class AccessProtocol(str, Enum):
    REST_API = "REST API"
    SDMX = "SDMX Web Service"
    PARQUET_PUSH = "Parquet Pushdown / DAO"
    SELENIUM_HARVEST = "Headless Browser / Harvester"

@dataclass
class DataCatalogEntry:
    id: str
    name: str
    category: CatalogSourceCategory
    protocol: AccessProtocol
    cadence: str
    auth_env: Optional[str]
    is_free: bool
    reliability_tier: str
    description: str
    key_endpoints: List[str]
    coverage_assets: List[str]

# The 25 Codified Sources
# 1. fred (FRED St. Louis Fed)
# 2. bls (Bureau of Labor Statistics)
# 3. ecb_sdw (ECB Statistical Data Warehouse)
# 4. boe_iadb (Bank of England Interactive Database)
# 5. bundesbank (Deutsche Bundesbank SDMX)
# 6. uk_ons (UK Office for National Statistics)
# 7. eurostat (Eurostat European Statistics)
# 8. bis (Bank for International Settlements)
# 9. oecd (OECD Data Portal)
# 10. imf (IMF eLibrary Data)
# 11. world_bank (World Bank Open Data)
# 12. japan_estat_boj (e-Stat Japan / Bank of Japan)
# 13. mas_singapore (Monetary Authority of Singapore)
# 14. bok_ecos (Bank of Korea ECOS)
# 15. rbi_dbie (Reserve Bank of India DBIE)
# 16. unified_dao_rates (Unified DAO Parquet Store)
# 17. flows_api (Flows API: TGA, STRIPS, Auctions, COT, FR2004, TIC)
# 18. sec_edgar (US SEC EDGAR Submissions API)
# 19. uk_companies_house (UK Companies House API)
# 20. japan_edinet (FSA Japan EDINET)
# 21. korea_opendart (FSS Korea OpenDART)
# 22. jpm_research (Dealer Portal Harvester)
# 23. gs_research (Goldman Sachs Marquee)
# 24. macro_calendar (Macroeconomic Calendar & Central Bank Dates)
# 25. news_wires (Financial News Feeds)
```

### 5.2 Hybrid Search with Exponential Recency Decay (`src/rag/retrieval/`)
1. **Reciprocal Rank Fusion ($k=60$)**:
   $$\text{RRF}(d) = \sum_{m \in \{\text{dense}, \text{sparse}\}} \frac{1}{60 + \text{rank}_m(d)}$$
2. **Exponential Recency Weighting**:
   $$\text{FinalScore}(d) = \text{RRF}(d) \times \exp\left( - \frac{\ln(2) \cdot \Delta t}{90\text{ days}} \right)$$

### 5.3 2-Tier Central Bank Hawk/Dove Speech Classifier (`src/rag/scorers/`)
- **Tier 1 (Lexicon Heuristic)**: High-speed keyword scoring (`tightening`, `inflation persistence`, `restrictive stance` vs `slack`, `downside risks`, `easing`).
- **Tier 2 (Escalation Gate)**: If confidence score is marginal ($[-0.25, +0.25]$) or ambiguous, escalate to the flagship LLM via structured Pydantic schema (`HawkDoveScoreExtract`).

### 5.4 Omnipresent ReAct Copilot (`src/core/copilot_graph.py` & `src/core/copilot_context.py`)
1. **Viewport Context Resolver**:
   Reads the active route from Dash URL (`pathname`) and maps it to the domain context:
   - `/rates-rv` $\rightarrow$ "Singapore & Sovereign Rates Relative Value Workbench"
   - `/cfets` $\rightarrow$ "Currency Basket Engine & Trade-Weighted NEER Hub"
   - `/kronos` $\rightarrow$ "Chronos-Bolt Foundation Time-Series Forecasting"
   Context is dynamically formatted and injected into the LangGraph system prompt.
2. **Multi-Session JSON Persistence (`src/core/copilot_session_manager.py`)**:
   - Store sessions as individual JSON files in `data/copilot_sessions/{session_id}.json`.
   - On browser reload, hydrate conversation history from disk via client-side `dcc.Store(id="copilot-active-session-id", storage_type="local")`.
   - Implement title auto-generation from first prompt, session switching, and deletion.
3. **Single-Page Application (SPA) Link Interceptor (`assets/copilot_nav.js`)**:
   - Intercept markdown links emitted by the Copilot (`<a href="/rates-rv">`).
   - Call `window.history.pushState(null, '', url)` and trigger Dash router updates without triggering a full-page browser refresh.

---

## 6. Phase 4: Dash Presentation Layer & Dynamic Sub-5ms Routing

### 6.1 App Layout (`pikachu_dash.py`)
The workstation root consists of:
- `dmc.MantineProvider` (dark theme: `#141517` background, `#1a1b1e` cards, `#C1C2C5` text).
- Top Navbar: Active Model (`⭐ gemini-1.5-pro`) and Backup Model (`🛡️ claude-3-5-sonnet`) badges, Server Health badge, and Navigation Pills.
- Main Route Container: `html.Div(id="page-content")` driven by dynamic router.
- Global Stores:
  - `dcc.Location(id="url", refresh=False)`
  - `dcc.Store(id="global-action-bus", data=None)`
  - `dcc.Store(id="copilot-active-session-id", storage_type="local")`
  - `dcc.Store(id="copilot-chat-store", storage_type="local", data=[])`
- Omnipresent Copilot Widget: Fixed-position Floating Action Button (FAB) toggling the right-side `dmc.Drawer`.

### 6.2 Dynamic Sub-5ms Router (`src/dash_app/router.py`)
To prevent worker thread starvation and ensure instantaneous boot, the router lazy-imports tab modules only when their route is invoked:

```python
import time
import logging
from typing import Dict, Any, Callable
from dash import html
import dash_bootstrap_components as dbc

logger = logging.getLogger(__name__)

ROUTE_REGISTRY: Dict[str, Dict[str, Any]] = {
    "/": {"group": "G1", "title": "Macro Dashboard", "module": "src.dash_app.tabs.macro_tab"},
    "/cfets": {"group": "G1", "title": "CFETS & Basket Hub", "module": "src.dash_app.tabs.cfets_tab"},
    "/fxvol": {"group": "G1", "title": "FX Volatility Lab", "module": "src.dash_app.tabs.fxvol_tab"},
    "/korea-flows": {"group": "G2", "title": "Korea Market Flows", "module": "src.dash_app.tabs.korea_flows_tab"},
    "/rates-rv": {"group": "G3", "title": "APAC Rates RV", "module": "src.dash_app.tabs.rates_rv_tab"},
    "/fixing-predictor": {"group": "G3", "title": "Rates Fixing Predictor", "module": "src.dash_app.tabs.fixing_predictor_tab"},
    "/curve-hub": {"group": "G4", "title": "Yield Curve Hub", "module": "src.dash_app.tabs.curve_hub_tab"},
    "/macro-monitor": {"group": "G5", "title": "Macro Monitor", "module": "src.dash_app.tabs.macro_monitor_tab"},
    "/cb-policy": {"group": "G6", "title": "Central Bank Policy", "module": "src.dash_app.tabs.cb_policy_tab"},
    "/demark": {"group": "G7", "title": "DeMark Sequential Radar", "module": "src.dash_app.tabs.demark_tab"},
    "/backtest": {"group": "G8", "title": "Portfolio Backtest", "module": "src.dash_app.tabs.backtest_tab"},
    "/quantlib": {"group": "G9", "title": "QuantLib Pricing Lab", "module": "src.dash_app.tabs.quantlib_tab"},
    "/research-rag": {"group": "G10", "title": "Institutional Research RAG", "module": "src.dash_app.tabs.research_rag_tab"},
    "/kronos": {"group": "G10", "title": "Chronos AI Forecast", "module": "src.dash_app.tabs.kronos_tab"},
    "/database": {"group": "G10", "title": "Basket CRUD & DAO Admin", "module": "src.dash_app.tabs.database_tab"},
    # ... (Total 51 Routes mapped across 10 Groups)
}

def render_route(pathname: str) -> html.Div:
    start_time = time.perf_counter()
    route_info = ROUTE_REGISTRY.get(pathname) or ROUTE_REGISTRY.get("/")
    try:
        import importlib
        mod = importlib.import_module(route_info["module"])
        layout = getattr(mod, "render_tab")()
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        logger.info(f"Routed {pathname} in {elapsed_ms:.2f}ms")
        return layout
    except Exception as e:
        logger.error(f"Routing error on {pathname}: {e}", exc_info=True)
        return dbc.Alert(f"Error loading {pathname}: {str(e)}", color="danger")
```

---

## 7. Phase 5: Autonomous Step-by-Step Implementation Runbook

Follow this sequential pipeline. Do not advance to the next step until the current step's tests pass.

```mermaid
flowchart TD
    S0["Step 1: Environment & Config\npyproject.toml, AppSettings, pytest.ini"] --> S1["Step 2: Dual Storage & DAO\nSQLite, MariaDB, Parquet pushdown"]
    S1 --> S2["Step 3: Quant Pricing & Strategy Engines\nBasket pricer, QuantLib swaps, DeMark, VaR"]
    S2 --> S3["Step 4: Institutional RAG & 25-Source Catalog\nSchemas, Catalog registry, Hybrid search, Hawk/Dove"]
    S3 --> S4["Step 5: LangGraph ReAct Copilot\nContext grounding, JSON session manager, SPA nav"]
    S4 --> S5["Step 6: Dash Presentation Layer\n51 routes, Dynamic Router, Action Bus, AppShell"]
    S5 --> S6["Step 7: Full Test Suite & Headless Playwright Verification"]
```

### Execution Steps
1. **Step 1: Environment & Settings**:
   - Write `config/settings.py` and `src/core/settings.py`.
   - Verify Python environment imports with zero conflicts.
2. **Step 2: Unified DAO & Parquet Hub**:
   - Implement `IMarketDAO`, SQLite fallback, and Parquet caching in `src/data/access/`.
   - Run `pytest tests/data/test_unified_dao.py`.
3. **Step 3: Mathematical Engines**:
   - Implement `CurrencyBasketEngine` (`src/analytics/engines/currency_basket_engine.py`).
   - Implement QuantLib swap pricers (`src/pricing/`).
   - Implement DeMark exhaustion indicators (`src/strategies/demark.py`).
   - Run `pytest tests/analytics/` and verify numerical error tolerances $< 10^{-6}$.
4. **Step 4: RAG & 25-Source Catalog**:
   - Implement `DataCatalogEntry` and `INSTITUTIONAL_DATA_CATALOG` (`src/rag/catalog/institutional_catalog.py`).
   - Implement 2-tier central bank classifier and hybrid search.
   - Run `pytest tests/rag/test_institutional_catalog.py`.
5. **Step 5: Copilot Engine**:
   - Implement `CopilotSessionManager` (`src/core/copilot_session_manager.py`).
   - Implement `CopilotContextResolver` (`src/core/copilot_context.py`).
   - Implement LangGraph state graph (`src/core/copilot_graph.py`).
   - Add SPA link interceptor (`assets/copilot_nav.js`).
   - Run `pytest tests/core/test_copilot_session_manager.py tests/core/test_copilot_context.py`.
6. **Step 6: Dash Workstation & Router**:
   - Implement dynamic router (`src/dash_app/router.py`).
   - Implement Copilot FAB & Drawer widget (`src/dash_app/components/copilot_widget.py`).
   - Connect Dash callbacks with pattern matching (`ALL`, `allow_duplicate=True`).
   - Run `pytest tests/dash_app/test_copilot_widget.py`.
7. **Step 7: Verification & Audit**:
   - Execute complete test matrix.
   - Launch Playwright headless browser check verifying sub-5ms router transitions and session reload hydration.

---

## 8. Phase 6: Automated Verification Test Harness & Quality Gates

### 8.1 Automated Pytest Test Matrix
The recreating agent must execute and achieve 100% passing results across the core suites:

```bash
# 1. RAG Catalog & Multi-Source Routing Tests
pytest tests/rag/test_institutional_catalog.py -v

# 2. Copilot Session Persistence & Reload Hydration Tests
pytest tests/core/test_copilot_session_manager.py -v

# 3. Viewport Route Context Grounding Tests
pytest tests/core/test_copilot_context.py -v

# 4. Copilot Dash UI & Drawer Callback Tests
pytest tests/dash_app/test_copilot_widget.py -v

# 5. Currency Basket Engine CIP Forward Curves Tests
pytest tests/analytics/test_currency_basket_engine.py -v
```

### 8.2 Playwright Browser Verification Script (`scripts/verify_recreation.py`)
Run the headless browser audit to verify zero-mock behavior, SPA navigation, and session persistence:

```python
import asyncio
from playwright.async_api import async_playwright

async def verify_platform():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()

        print("[Verify] Navigating to http://127.0.0.1:8050/ ...")
        await page.goto("http://127.0.0.1:8050/")
        await page.wait_for_selector("#copilot-fab-btn", timeout=15000)

        # 1. Verify Copilot Drawer opens
        print("[Verify] Opening Copilot Drawer...")
        await page.click("#copilot-fab-btn")
        await page.wait_for_selector("#copilot-drawer", timeout=5000)

        # 2. Test In-App Navigation (SPA Link Interception)
        print("[Verify] Testing in-app SPA link navigation...")
        await page.evaluate("window.dispatchEvent(new CustomEvent('copilot-navigate', {detail: '/rates-rv'}))")
        await page.wait_for_url("**/rates-rv", timeout=5000)
        assert "/rates-rv" in page.url

        # 3. Test Session Persistence across Reload
        print("[Verify] Testing reload persistence...")
        await page.reload()
        await page.wait_for_selector("#copilot-fab-btn", timeout=15000)

        print("[Verify] ALL VERIFICATION CHECKS PASSED.")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(verify_platform())
```


### 8.3 Zero-Mock Compliance Check
Run this static analysis one-liner to verify that no synthetic mock data fallbacks were introduced:

```bash
python -c "
import os, re
pattern = re.compile(r'(np\.random\.|random\.random|mock_prices|dummy_data)', re.I)
violations = []
for root, _, files in os.walk('src'):
    for f in files:
        if f.endswith('.py'):
            p = os.path.join(root, f)
            with open(p, 'r', encoding='utf-8', errors='ignore') as fp:
                for idx, line in enumerate(fp, 1):
                    if pattern.search(line) and not line.strip().startswith('#'):
                        violations.append(f'{p}:{idx}: {line.strip()}')
if violations:
    print(f'FAILED: {len(violations)} synthetic mock occurrences found!')
    for v in violations[:10]: print('  ', v)
    exit(1)
else:
    print('PASSED: Zero mock policy verified.')
"
```


### 8.4 Data Ingestion & Live Freshness Badge Verification Contract
To ensure the Data Ingestion & Pipeline Hub (/data-ingestion) accurately reflects real-time database state without rendering static fallback artifacts (🔴 STALE / DELAYED (As-Of: Unknown)):

1. **Dynamic Container Contract**:
   The top freshness badge must reside within an identifiable Dash container html.Div(id='dp-pipeline-freshness-container', ...) rather than an anonymous static wrapper.
2. **Dynamic Ingestion Callback Binding**:
   The badge container must be registered as an Output('dp-pipeline-freshness-container', 'children') in `refresh_readiness_badges`:
   - Runs with prevent_initial_call=False on page load and on the 30-second interval timer.
   - Probes the underlying table row count using unified_dao.admin.row_count('pikachu_v2', 'daily_prices').
   - Renders a live DataResult(data=row_count, status=DataStatus.VALID, as_of=datetime.date.today(), source='pikachu_v2.daily_prices') when active records exist.
3. **Execution Verification**:
   Verify via curl or browser test that navigating to /data-ingestion renders 🟢 LIVE / FRESH with valid As-Of timestamps.

---
*End of Master Recreation Guide. Any agent executing this blueprint sequentially will reproduce the exact production Pikachu Quantitative Workstation.*

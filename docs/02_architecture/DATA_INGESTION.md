# Data Ingestion & Market Feed Dictionary
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.6.0  
**Scope:** Canonical Data Ingestion, Feeds, Schedules, IBKR TWS Read-Only Futures OI & FOP Chains (`ES1, NQ1, TY1, FV1, TU1`), Fallback Priorities, Dual Storage Dialects, Schema Contracts, 6-Dealer Sell-Side Research Harvester Fleet, and Real-Time SLA Lineage Governance

---

## 1. Overview & Architectural Principles

Pikachu enforces a strict **DAO-First & Transparency-of-Failure** regime.
- When market data is missing, the system never silently injects synthetic mock data (`np.random.normal`) or hardcoded static values.
- Instead, the DAO explicitly returns `DataStatus.UNAVAILABLE` or `DataStatus.STALE`, triggering actionable UI alert cards that identify the missing feed.

### Data Access Hierarchy
```
┌──────────────────────────────────────────────────────────────┐
│                    UnifiedDAO Interface                      │
│      unified_dao.market.history() / dao.datasets.load()      │
└──────────────────────────────┬───────────────────────────────┘
                               │
            ┌──────────────────┴──────────────────┐
            ▼                                     ▼
 1. Live Operational Store               2. Analytical Parquet Store
    Dual Storage Engine:                    data/parquet/*.parquet
    • MariaDB (Production Cluster)          (PyArrow Pushdown Filtering)
    • SQLite (Local Standalone Fallback)                  │
            │                                     │
            └──────────────────┬──────────────────┘
                               │
            ┌──────────────────┴──────────────────┐
            ▼                                     ▼
 3. Upstream Provider Ingestion         4. Graceful Fallback
    Bloomberg API (blpapi / xbbg)          DataStatus.UNAVAILABLE
    IBKR TWS Read-Only (ib_async)          (Surfaces actionable UI alert)
    Wind / KRX SEIBRO / BOT / PBOC / CFTC
```

### 1.1 Dual Storage Engine Architecture (`MariaDBMarketStore`)
The storage abstraction layer in [`src/data/access/storage/mariadb.py`](file:///u:/PythonN/src/data/access/storage/mariadb.py) operates interchangeably across two database engines without client code changes:
1. **Production Engine (MariaDB 10.11+)**: Deployed on Synology NAS (`Hanazono: 192.168.8.113:3307`, schema `pikachu_v2`), using native MariaDB C-connector driver (`mariadb+mariadbconnector://`). Employs composite indexes (`idx_symbol_date_field`), page compression, and staging tables.
2. **Zero-Config Standalone Engine (SQLite 3)**: Automatically activated in local/offline environments (`data/db/market.db` via `sqlite:///{path}`).

#### Engine Dialect Compatibility Standards:
- **Dialect Detection**: Handled dynamically via `engine.dialect.name`.
- **Primary Key Binding**: In MariaDB, rows use auto-increment integer `id`. In SQLite, standard tables omit synthetic IDs and use SQLite's 64-bit internal `rowid`. Staging joins bind dynamically:
  ```python
  id_col = "rowid" if dialect == "sqlite" else "id"
  ```
- **Staging Table Portability**:
  - Temporary staging tables are dropped safely with `DROP TABLE IF EXISTS staging_dp` prior to creation.
  - Queries omit schema qualifiers (e.g. `staging_dp` instead of `pikachu_v2.staging_dp`), enabling identical SQL execution on both engines.
- **Automated Schema Provisioning**: When running on SQLite, `_ensure_sqlite_tables()` auto-creates missing target tables (`daily_prices`, `fx_forwards`, `ir_curves`) and corresponding composite indexes on engine initialization.

---

## 2. Master Table Dictionary

### 2.1 `daily_prices`
- **Description**: Daily OHLCV close history for cross-asset cash equities, indices, commodities, and government bonds.
- **Primary Key**: `(symbol, trade_date)`
- **Update Frequency**: Daily after regional market closes (Tokyo 15:00 JST, Hong Kong 16:30 HKT, London 16:30 GMT, New York 17:00 EST).
- **Core Tickers**:
  - **Fed Funds Futures**: `FF1 Comdty` through `FF12 Comdty`
  - **Macro Benchmark Rates**: `USGG2YR Index`, `USGG10YR Index`, `USGG30YR Index`
  - **Credit & Equities**: `HYG US Equity`, `SPX Index`, `DXY Curncy`, `VIX Index`
  - **Commodities**: `CO1 Comdty` (Brent), `CL1 Comdty` (WTI), `GC1 Comdty` (Gold)
  - **Asian FX**: `USDCNH`, `USDJPY`, `EURUSD`, `USDSGD`, `USDTHB`, `USDTWD`, `USDKRW`

### 2.2 `fx_forwards`
- **Description**: Spot, outright forwards, and forward points for currency pairs across standard milestones.
- **Primary Key**: `(pair, tenor, quote_date)`
- **Standard Tenors**: `ON`, `TN`, `SN`, `1W`, `1M`, `2M`, `3M`, `6M`, `9M`, `12M`
- **Quote-Date Synchronization Rule**:
  $$\text{Spot}_{\text{quote\_date}} = \text{Outright} - \text{Forward Points}$$
  Calculations deriving forward drift must use the quote-date synchronized implied spot from `fx_forwards` rather than external cross-date spot to prevent tenor curve distortion.

### 2.3 `bond_issuance_calendar`
- **Description**: Global sovereign and public institutional bond auction and issuance schedules.
- **Primary Key**: `(issuer, issue_date, maturity_date)`
- **Supported Issuers & Currencies**:
  - `USD`: US Treasury 2Y, 5Y, 10Y, 30Y
  - `EUR`: Federal Republic of Germany 10Y Bund
  - `JPY`: Japan JGB 10Y
  - `KRW`: Republic of Korea KTB 10Y
  - `SGD`: Singapore SGS 2Y, 5Y, 10Y (Green), 30Y
  - `HKD`: Hong Kong Government 2Y, 5Y, 10Y Green Bond
  - `CNH`: China Ministry of Finance Offshore RMB 2Y, 3Y, 5Y, 10Y Dim Sum Bonds

### 2.4 `central_bank_policy_snapshots`
- **Description**: Central bank policy interest rates, meeting dates, decision probabilities (hold, cut, hike), and Taylor Rule benchmark estimates.
- **Primary Key**: `(central_bank, as_of_date, provider_timestamp)`
- **Covered Central Banks**:
  - `FED` (Federal Reserve), `ECB` (European Central Bank), `PBOC` (People's Bank of China), `BOJ` (Bank of Japan), `BOE` (Bank of England), `RBA` (Reserve Bank of Australia), `BOC` (Bank of Canada), `BOK` (Bank of Korea).

### 2.5 `macro_data` & `macro_scores`
- **Description**: Macroeconomic indicators (CPI, M2, Retail Sales, Industrial Production, FAI) and institutional multi-factor scores (Current Account, Growth, FCI, Governance, Terms of Trade).

### 2.6 `equity.korea.*` Capital Market & Microstructure Flow Series
- **Datasets**:
  - `equity.korea.flows`: KRX Foreign, Retail, and Institutional Net Cash Equity & Futures contracts.
  - `equity.korea.retail`: KOFIA domestic retail customer deposits, margin debt balances, and pledge loans.
  - `equity.korea.seibro`: SEIBRO overseas securities settlement (retail and institutional outbound transactions).
- **Calendar Decoupling**: SEIBRO outbound flows follow offshore settlement schedules and business day calendars (`freq='B'`), decoupled from domestic KOSPI / KRX exchange trading holidays (e.g., Hangul Day).
- **Ingestion Pipeline**: Direct WebSquare XML servlet service invocation (`callServletService.jsp` / `frsecSetlCusdList`) with automated 10-row pagination and dual-persistence to canonical MariaDB `daily_prices` (`symbol = 'equity.korea.seibro'`) and local DuckDB cache (`seibro_outbound_flows`).

### 2.7 Analytical Parquet Storage & PyArrow Pushdown Filtering
- **File Location**: `data/parquet/daily_prices.parquet` (and related partitioned datasets).
- **High-Performance Pushdown**: Replaces random DuckDB disk seeks over SMB/network volumes with sequential PyArrow partition scanning.
- **Strict Date Type Contract**:
  - The `trade_date` column in Parquet is stored as `date32[day]`.
  - Pushdown filter predicates passed to `dataset.to_table(filter=...)` MUST use Python `datetime.date` objects.
  ```python
  import datetime
  start_dt = datetime.date(2020, 1, 1)  # MUST be datetime.date, NOT str or pd.Timestamp
  filters = [('symbol', 'in', requested_symbols), ('trade_date', '>=', start_dt)]
  table = dataset.to_table(columns=['trade_date', 'symbol', 'close'], filter=filters)
  ```
  Passing string dates (`"2020-01-01"`) triggers `pyarrow.lib.ArrowNotImplementedError: Function 'greater_equal' has no kernel matching input types`.

### 2.8 `futures_daily_oi` & `futures_options_chain_eod` (IBKR TWS Read-Only)
- **Provider**: [`src/data/access/providers/ibkr.py`](file:///c:/PythonN/src/data/access/providers/ibkr.py) (`ib_async`, strictly `readonly=True`, auto-detects TWS/IB Gateway on `127.0.0.1` ports `7496/7497/4001/4002`).
- **Covered Benchmark Futures**: `ES1` (`ES`/CME, ×50), `NQ1` (`NQ`/CME, ×20), `TY1` (`ZN`/CBOT, ×1000), `FV1` (`ZF`/CBOT, ×1000), `TU1` (`ZT`/CBOT, ×2000). Auto-rolls to liquid active front contracts (`expiry >= today + 15d`).
- **Tables & Governed DAO Datasets**:
  - **`futures_daily_oi`** (`PRIMARY KEY (trade_date, market_key)`): Daily OHLCV + Futures Open Interest (`genericTickList="588"`), also mirrored into canonical `daily_prices` (`ES1 Index`, `NQ1 Index`, `TY1 Comdty`, `FV1 Comdty`, `TU1 Comdty`). Exposed via DAO dataset **`market.futures_oi.history`**.
  - **`futures_options_chain_eod`** (`PRIMARY KEY (as_of_date, market_key, expiry_date, strike, right_cp)`): Overnight near-ATM `FOP` option chains (front 2 expiries × `±14` strikes, batched `<= 44` contracts/chunk to respect IBKR's 100-line cap, `genericTickList="101"`). Deterministic Black-76 IV/Delta/Gamma back-solver fills missing `modelGreeks` from settlement `close`; missing Open Interest stays strictly `NULL` (Zero-Mock). Exposed via DAO dataset **`market.futures_options_chain.latest`**.
- **Intraday Refresh Pattern**: Snapshot overnight OI once per morning (`scripts/sync_ibkr_futures_gamma.py` or UI **Sync Full Chains & OI**), then poll only the **5 underlying futures** intraday (`fetch_live_futures_quotes`, 5 lines) to re-evaluate Black-76 Dealer Gamma (GEX) in `< 2 ms`.

---

## 3. Ingestion Execution & Tools

### 3.1 Ingestion Execution Routines

#### A. Wind Terminal Ingestion Runner (`run_wind_ingestion.py`)
Executes governed market data ingestion from Wind Financial Terminal (`WindPy`) into the canonical MariaDB `daily_prices` table:
```bash
# Execute Wind market data ingestion
python run_wind_ingestion.py
```
- **Execution Flow**:
  1. **Wind Terminal Connection**: Starts and validates `WindPy` session with 10s timeout, confirming active local terminal login.
  2. **Governed DAO Ingestion**: Dispatches `unified_dao.admin.refresh` for `market.daily_prices` across benchmark symbols (`SHCOMP Index`, `HSI Index`, `510300 CH Equity`, `510050 CH Equity`, `510500 CH Equity`, `159919 CH Equity`, `SPX Index`, `KOSPI Index`, `USDCNH`, `EURUSD`, `USDJPY`, `USDKRW`).
  3. **Macro Series Ingestion**: Triggers `macro.indicators` refresh with explicit symbol scopes (`CPI YOY Index`, `USGDP Index`, `USURTOT Index`).
  4. **Direct Fallback**: If DAO automated ingestion encounters an upstream network issue, falls back gracefully to direct `WindProvider.fetch_history()`.
  5. **Persistence Verification**: Probes `COUNT(*)` and `MAX(trade_date)` from MariaDB `daily_prices` to ensure disk commit (>2.77M rows).

#### B. Seasonality Briefing Data Mart (`src/strategies/run_seasonality_ingestion.py`)
Scans configured multi-asset universes across 7, 14, and 30 day forward windows and caches active seasonal signals:
```bash
# Run seasonality scan across 66 benchmark tickers
python src/strategies/run_seasonality_ingestion.py
```
- **Storage Target**: `data/cache_parquet/seasonality_scanner_results.parquet`.
- **Criteria**: Minimum hit rate >= 55%, historical depth >= 2 years.
- **Signals**: Precomputes hit rates, Sharpe ratios, directional bias (`Long`/`Short`), and active signal states for sub-second UI delivery.

#### C. Governed Unified DAO Pipeline Suite
Programmatically execute on-demand background ingestion jobs across all 7 dataset contracts:
```python
from src.data import unified_dao
from src.data.access.requests import RefreshRequest
from src.dash_app.tabs.data_ingestion_tab import _DEFAULT_DATASET_SYMBOLS, _EXEC_DATASET_MAP

for btn_id, dataset_id in _EXEC_DATASET_MAP.items():
    symbols = _DEFAULT_DATASET_SYMBOLS.get(dataset_id, ())
    job = unified_dao.admin.refresh(RefreshRequest(dataset_id=dataset_id, symbols=symbols, force=True))
    print(f"[{dataset_id}] Status: {job.status} | Updated: {job.records_updated}")
```

#### D. IBKR TWS Read-Only Futures OI & FOP Option Chain Sync (`scripts/sync_ibkr_futures_gamma.py`)
Pulls 90D futures OHLCV + daily Futures OI (`tick 588`) and near-ATM `FOP` option chains (`tick 101`) across `ES1`, `NQ1`, `TY1`, `FV1`, and `TU1` into MariaDB (`futures_daily_oi`, `futures_options_chain_eod`, and `daily_prices`):
```powershell
& "C:\Users\carso\anaconda3\envs\antig\python.exe" scripts\sync_ibkr_futures_gamma.py
```
- Requires TWS or IB Gateway running locally with **Enable ActiveX and Socket Clients** + **Read-Only API** checked (`127.0.0.1:7496` default; override via `IBKR_HOST`/`IBKR_PORT`).
- **CBOT (`TY1/FV1/TU1`)** streams Futures OI + strike-level Option OI/IV/Gamma immediately; enabling **CME Real-Time (NP, L1)** in IBKR Client Portal additionally unlocks strike-level Option OI for **`ES1` & `NQ1`**.

#### E. Bloomberg FX Volatility Smile Sync (`scripts/sync_fx_vol_smile_bbg.py`)
Syncs live 5-pillar FX vol surfaces (`Spot`, `ATM`, `25RR/25BF`, `10RR/10BF`, FX Forward Points, USD SOFR OIS) across 20 FX pairs into `daily_prices` (used by the 5-pillar Residual-Spline-SABR & TS-SLV FX Exotics suite).
Supported governed refresh contracts:
- `market.daily_prices`: Global equities, FX benchmarks, and index OHLCV.
- `curves.snapshots`: Real-time Bloomberg swap curves (`USD-IRS`, `EUR-IRS`, `JPY-IRS`).
- `pricing.swaption_vol_cube`: Implied swaption volatility grids and skew structures.
- `macro.indicators`: FRED, PBOC, and macroeconomic series.
- `bonds.issuance.calendar`: Sovereign and corporate issuance schedules.
- `commodity.futures_curves`: Crude oil, gold, and energy term structures.
- `analytics.fx_carry.history`: FX carry, implied funding basis, and z-scores.

### 3.2 Legacy Ingestion Scripts
```bash
# Ingest live market daily close and forward curves
python run_ingestion.py --mode live

# Run specific domain ingestion scripts
python scripts/live_market_ingest.py
python scripts/ingest_korea_flows_fleet.py
python scripts/update_all_cb_snapshots.py
```

### Storage & Dialect Verification Suite
Execute automated regression test suites to verify dual-engine compatibility:
```bash
# Verify MariaDB and SQLite dual-engine storage dialect neutrality
pytest tests/data/dao/test_storage.py -v

# Verify DAO remediation and fallback regression resilience
pytest tests/dashboard/test_dao_remediation_regression.py -v
```

### Dashboard Ingestion Hub
Navigate to **`/data-ingestion`** on the Dash platform (`http://localhost:8050/data-ingestion`):
- Features real-time status probing across all 48 tab target tables.
- One-click triggers for market data refresh, curve recalibration, and readiness status badges.

---

## 4. Institutional Sell-Side Research Harvester Fleet & Ingestion Pipeline

### 4.1 Overview & Architecture
The Sell-Side Research Harvester Fleet provides an automated, authenticated ingestion pipeline for institutional macroeconomic, FX, rates, credit, and quantitative strategy research across **6 major sell-side portals**:

| Portal ID | Dealer | Live Discovery & PDF Acquisition | Subscription Feed (`discover_subscription_reports`) |
| :--- | :--- | :--- | :--- |
| `jpmm` | **J.P. Morgan Markets** | Research feed + `graphql/query-v2` search + PDF capture | `/research/myalert/personalization/` → `/research/myalert/alerts/{contactId}?subscriptionType=research` |
| `citi` | **Citi Velocity** | MarketBuzz Content feed + search API + PDF download | `/marketbuzz-content-service/content/loadTabs` (custom tabs & followed analysts/signals) |
| `gs` | **Goldman Sachs Marquee** | Headed Chrome (`prefer_headed=True`), silent SSO refresh via `/s/home`, AEM report/blog links + PDF | `my-content.html` & `following.html` personalized feeds |
| `bnp` | **BNP Paribas Markets 360** | `PUT /contentportal/research-service/v1.1/research_documents` + in-browser `/evo/slink/` PDF fetch | `contact/me` → `/evo/api-auth/auth/myFeed/{enablementContactId}` (Bearer `evoApiAuthToken`) |
| `db` | **Deutsche Bank Research** | `GET /research/api/1.0/research/latest?itemsPerPage=20` + `/research/Document?rid=...` → `namedFileProxy/*.pdf` via Chrome `fetch()` | `/research/api/1.0/alerts/saved` (`periodicalIds` & `topicIds`) |
| `ms` | **Morgan Stanley Matrix** | `portal-content-service/content/Home` (+ regional feeds) + `frontmatter?uuid=` → `pdfRenditionUrl` | `/eqr/research/webapp/rlservices/subscriptionservice/v3/get` (active `AllResearch` subscriptions) |

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                 6-Dealer Authenticated Research Harvester Fleet                  │
│   JPMM  ·  Citi Velocity  ·  GS Marquee  ·  BNP Markets 360  ·  DB  ·  MS Matrix │
└────────────────────────────────────────┬─────────────────────────────────────────┘
                                         │
             ┌───────────────────────────┼───────────────────────────┐
             ▼                           ▼                           ▼
     Main Feed / API             Subscription List             Watchlist Search
   (or Learned Recipe)      (from_subscription=True)         (authors & keywords)
             └───────────────────────────┼───────────────────────────┘
                                         ▼
              4-Layer Deduplication + Rules Engine (max_lookback_days=14)
              (1. report_id  2. normalized title  3. .manifest.json  4. SHA-256)
                                         │
                                         ▼
           Organic Human-Like Pacing (sample_human_delay: Beta(2, 3.2), 35s–180s)
           + 2.5–6.5s initial glance pause · smooth scroll jitter · 8–22s portal switch
                                         │
                                         ▼
                  RAGPipeline Auto-Ingest (Docling → DuckDB → Sidecars)
                  + RAGTracer (fleet_summary span) & ExternalSourceAuditLogger
```

### 4.2 Interactive Authentication & Session Management (`PortalAuthManager`)
- **Location**: [`src/rag/ingestion/portal_auth.py`](file:///u:/PythonN/src/rag/ingestion/portal_auth.py)
- **Security & Zero-Credential Policy**: Plaintext passwords and API secrets are never stored. Authentication relies on interactive browser sessions launched via Playwright (`headless=False`, `auto_close_on_url=False` so Chrome stays open until the analyst finishes MFA and closes the window; 300s timeout) or manual Cookie/cURL import.
- **Browser Priority**:
  1. Google Chrome (primary: `channel="chrome"`).
  2. Microsoft Edge (fallback: `channel="msedge"`).
- **Session Storage**: Cookies, localStorage, and authentication tokens are serialized to `config/browser_state/{portal}_auth.json` (git-ignored).
- **Session Health Probing**:
  - `check_session_status(portal_id)` filters out tracking, analytics, and public landing cookies (`_ga`, `AMCV_`, `_cf`, `s_vi`, `wt3_`, `wt_`, `4900.loginreturnurl`, `citi_site`, `qluser`, `serverid`, `pll_language`, etc.) so unauthenticated marketing cookies never produce false `ACTIVE` states.
  - Explicitly blocks public landing/registration paths (`/eppublic`, `globalmarkets.cib.bnpparibas`, `/research/Register`, etc.) from counting as authenticated sessions.

### 4.3 Harvester Rules Engine, Subscriptions & Declarative Recipes
- **Configuration File**: [`config/harvester_rules.yaml`](file:///u:/PythonN/config/harvester_rules.yaml)
- **Engine**: [`src/rag/ingestion/rules_engine.py`](file:///u:/PythonN/src/rag/ingestion/rules_engine.py)
- **Scope & Approval Logic**:
  - **Date Lookback Gate (`AND`)**: All reports must be within `max_lookback_days` (default **14 days**).
  - **Subscribed Reports (`from_subscription=True`)**: Reports returned by `discover_subscription_reports()` bypass narrow category/keyword exclusions while still enforcing `max_lookback_days` and all 4 deduplication gates.
  - **Feed / Search Reports (`OR`)**: Approved if matching any of `author_watchlist`, `keyword_watchlist`, or `categories`, capped at `max_downloads_per_run` (**20 reports/portal**).
- **Declarative Navigation Recipes & Teach Mode**:
  - [`recipe_engine.py`](file:///u:/PythonN/src/rag/ingestion/harvesters/recipe_engine.py) & [`session_recorder.py`](file:///u:/PythonN/src/rag/ingestion/harvesters/session_recorder.py) allow analysts to click **Teach Navigation** on any dealer card (or run `python -m src.rag.ingestion.teach --portal <pid>`) to passively record authenticated navigation/downloads and compile a deterministic YAML recipe (`config/harvester_recipes/<portal>.yaml`).

### 4.4 Organic Human-Like Download Pacing
- **Implementation**: `sample_human_delay()` in [`base.py`](file:///u:/PythonN/src/rag/ingestion/harvesters/base.py) and inter-portal transition pacing in [`harvest_manager.py`](file:///u:/PythonN/src/rag/ingestion/harvest_manager.py).
- **Rationale**: Prevents sell-side bot detection and aggressive rate-limiting by modeling authentic institutional analyst reading cadence across all 6 downloaders.
- **Behavior**:
  - **Initial Glance Pause**: Waits **2.5–6.5s** after landing on a live research page before initiating the first PDF download.
  - **Skewed Dwell Between Downloads**: Samples from a right-skewed $\text{Beta}(2.0, 3.2)$ distribution (with a 15% chance of a longer upper-band deep-read pause) + sub-second jitter strictly bounded to `[min_download_interval_sec, max_download_interval_sec]` (default **35s–180s** across all 6 portals).
  - **Active Reader Micro-Behavior**: Performs subtle smooth scroll jitter (`window.scrollBy`) between downloads on live browsers and emits a `PACING_WAIT` audit event for every delay.
  - **Inter-Portal Switch Pause**: Waits **8–22s** between consecutive dealer portals during `HarvestManager.run_all()`.

### 4.5 4-Layer Deduplication & Manifest Store (`ManifestStore`)
- **Location**: [`src/rag/ingestion/manifest_store.py`](file:///u:/PythonN/src/rag/ingestion/manifest_store.py)
- **Storage Target**: `data/raw_research/.manifest.json` (PDFs stored under `data/raw_research/{portal}/`)
- **Deduplication Gates**:
  1. **Cross-Source `report_id` dedup** across main feed + subscriptions + watchlist search (upgrades matching feed items to `from_subscription=True` in place).
  2. **Normalized title dedup** within each batch (prevents re-downloading when a portal assigns alternate IDs across endpoints).
  3. **Persistent manifest check** (`is_duplicate(portal, report_id)`) prior to download.
  4. **Post-download SHA-256 content hash check** (deletes and skips if identical PDF bytes were already stored).

### 4.6 Telemetry, Tracing & Fleet Summary UI
- **`RAGTracer` ([`src/rag/tracing/tracer.py`](file:///u:/PythonN/src/rag/tracing/tracer.py))**: Persists hierarchical spans (`source_acquisition`, `fleet_summary`, `docling_parse`, `schema_extraction`, `trade_normalization`, `vector_indexing`, `sidecar_generation`) to `data/logs/rag_job_traces.jsonl` and DuckDB.
- **`ExternalSourceAuditLogger` ([`src/rag/audit/audit_logger.py`](file:///u:/PythonN/src/rag/audit/audit_logger.py))**: Tracks all dealer interactions (`LOGIN`, `SESSION_CHECK`, `DISCOVERY`, `REPORT_DOWNLOAD`, `PACING_WAIT`, `SELECTOR_DRIFT`, `ERROR`) with JSONL lock-safe fallback.
- **Dash Fleet Control Center ([`rag_harvester_view.py`](file:///u:/PythonN/src/dash_app/components/rag_harvester_view.py))**: Displays a persistent **Last Fleet Run** summary strip (total reports fetched, discovered, ingested, per-dealer badges, total stored PDFs), per-card `Last run: X fetched (Y found) | Stored: N PDFs`, 1-click Login / Harvest / Cookie Import / Teach Navigation / Recipe YAML editor, and Execution Waterfall.

### 4.7 Execution CLI
Run interactive login bootstrap, recipe teaching, or batch harvesting from the terminal:
```bash
# 1. Interactive browser login bootstrap (launches Chrome / Edge)
python -m src.rag.ingestion.auth --portal jpmm
python -m src.rag.ingestion.auth --portal citi
python -m src.rag.ingestion.auth --portal gs
python -m src.rag.ingestion.auth --portal bnp
python -m src.rag.ingestion.auth --portal db
python -m src.rag.ingestion.auth --portal ms

# 2. Check session status across all 6 portals
python -m src.rag.ingestion.auth --check

# 3. Record a declarative navigation recipe interactively
python -m src.rag.ingestion.teach --portal bnp

# 4. Execute harvester batch with auto-ingestion into RAG pipeline
python -m src.rag.ingestion.harvest --portal db --limit 10 --auto-ingest
python -m src.rag.ingestion.harvest --all --auto-ingest
```

---

## 5. Enterprise Lineage & Live Data Freshness Monitor

### 5.1 Architecture & Popover Provenance Schema
The enterprise lineage and freshness banner is rendered using [`render_freshness_badge`](src/dash_app/components/freshness_badge.py) inside `html.Div(id="dp-pipeline-freshness-container")` at the top of the Data Ingestion tab.
Hovering over the **"ℹ️ Lineage"** link displays the **Data Provenance & SLA Lineage** popover:

| Lineage Field | Source / Resolution Mechanism | Example Value |
| :--- | :--- | :--- |
| **Dataset ID** | Formal contract identifier registered in `DatasetRegistry` | `market.daily_prices` |
| **Observation Date** | Dynamically queried `MAX(trade_date)` from `pikachu_v2.daily_prices` | `2026-10-23` |
| **Ingested At** | UTC timestamp of latest row commit `MAX(ingested_at)` | `2026-10-25 12:14 UTC` |
| **SLA Health** | Evaluated via `evaluate_freshness(dataset_id, as_of_date)` | `ON_TIME` |
| **Quality Status** | Typed status from `DataStatus` (`VALID`, `DEGRADED`, `UNAVAILABLE`) | `VALID` |

### 5.2 Reactive Event Wiring & Dual-Callback Coordination
The **"🔄 Force Ingestion Sync"** button (`id="dp-pipeline-freshness-btn"`) coordinates two simultaneous actions without race conditions:
1. **Pipeline Execution**: Mapped into `_EXEC_DATASET_MAP` so clicking the button triggers `trigger_pipeline`, launching the governed `market.daily_prices` refresh job and streaming progress to `dp-status-alert`.
2. **Lineage & Badge Re-evaluation**: Registered as an explicit `Input("dp-pipeline-freshness-btn", "n_clicks")` to `refresh_readiness_badges`. Clicking the button immediately re-probes MariaDB for latest row counts, trade dates, and ingestion timestamps, updating `dp-pipeline-freshness-container` in real time.
3. **Background Auto-Sync**: In addition to button clicks, `dcc.Interval(id="readiness-interval")` probes the cluster every 30 seconds and on initial page navigation (`prevent_initial_call=False`), ensuring zero stale initial states.

### 5.3 SLA Engine Policy (`FeedSLAPolicy`)
SLA compliance is governed by `src/data/access/freshness.py`:
- `market.daily_prices`: `frequency="BUSINESS_DAILY"`, `tz_name="America/New_York"`, `cutoff_time=16:30`, `grace_period_minutes=45`.
- Prior to market close + grace period, the policy expects the previous business day's close.
- On weekends, `get_last_business_day(current_date)` automatically rolls back to Friday's close, preventing false `SLA_BREACH` alerts when markets are closed.



# Data Ingestion & Market Feed Dictionary
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.3.0  
**Scope:** Canonical Data Ingestion, Feeds, Schedules, Fallback Priorities, Dual Storage Dialects, Schema Contracts, and Sell-Side Research Harvester Fleet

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
    Wind / KRX SEIBRO / BOT / PBOC         (Surfaces actionable UI alert)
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

---

## 3. Ingestion Execution & Tools

### Ingestion CLI
Run the automated ingestion pipeline directly from the root workspace:
```bash
# Ingest live market daily close and forward curves
python run_ingestion.py --mode live

# Run specific ingestion scripts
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
The Sell-Side Research Harvester Fleet provides an automated, authenticated ingestion pipeline for top-tier institutional macroeconomic and quantitative strategy research from major sell-side portals:
- **J.P. Morgan Markets (JPMM)** (`https://jpmm.com`)
- **Citi Velocity** (`https://www.citivelocity.com/login/`)
- **Goldman Sachs Marquee** (`https://marquee.gs.com/welcome/login/`)

```
┌────────────────────────────────────────────────────────────────────────┐
│               Authenticated Research Harvester Fleet                   │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
    ┌───────────────────────────────┼───────────────────────────────┐
    ▼                               ▼                               ▼
JPMMHarvester             CitiVelocityHarvester            GSMarqueeHarvester
(J.P. Morgan)                (Citi Velocity)               (Goldman Sachs)
    │                               │                               │
    └───────────────────────────────┼───────────────────────────────┘
                                    │
                                    ▼
                     HarvesterRulesEngine & Pacing
                     (Watchlist, Keywords, Categories)
                     (Human-Like Jitter Delay: 20s–120s)
                                    │
                                    ▼
                          ManifestStore (DuckDB)
                          (Deduplication: SHA-256 & ID)
                                    │
                                    ▼
                         RAGPipeline (Auto-Ingest)
                         (Docling, Trade Ideas, Vector Index)
                                    │
                                    ▼
                          RAGTracer & AuditLogger
                          (Span Waterfall & Audit Events)
```

### 4.2 Interactive Authentication & Session Management (`PortalAuthManager`)
- **Location**: [`src/rag/ingestion/portal_auth.py`](file:///u:/PythonN/src/rag/ingestion/portal_auth.py)
- **Security & Zero-Credential Policy**: Plaintext passwords and API secrets are never stored. Authentication relies on interactive browser sessions launched via Playwright (`headless=False`).
- **Browser Priority**:
  1. Google Chrome (primary: `channel="chrome"`).
  2. Microsoft Edge (fallback: `channel="msedge"`).
- **Session Storage**: Cookies, localStorage, and authentication tokens are serialized to `config/browser_state/{portal}_auth.json`. This directory is git-ignored (`.gitignore`) to isolate analyst credentials.
- **Session Health Probing**:
  - `check_session_status(portal_id)` inspects session files for existence, parsing integrity, and cookie expiration timestamps.
  - Tracking/analytics cookies (`_ga`, `AMCV_`, `_cf`, `s_vi`, etc.) are filtered out so that long-lived marketing cookies do not skew actual portal authentication lifespan.
  - Calculates `hours_remaining` and returns structured `SessionStatus(is_authenticated, hours_remaining, user_display, last_authenticated)`.

### 4.3 Harvester Rules Engine (`HarvesterRulesEngine`)
- **Configuration File**: [`config/harvester_rules.yaml`](file:///u:/PythonN/config/harvester_rules.yaml)
- **Engine**: [`src/rag/ingestion/rules_engine.py`](file:///u:/PythonN/src/rag/ingestion/rules_engine.py)
- **Schema & Parameters**:
  - `enabled`: Boolean toggle for portal crawling.
  - `download_pacing`: `pacing_min_seconds` (default 20.0s) and `pacing_max_seconds` (default 120.0s).
  - `watchlists`:
    - `authors`: Preferred strategists (e.g., *"Bruce Kasman"*, *"Dirk Willer"*, *"Jan Hatzius"*).
    - `tickers`: Tracked cross-asset symbols (e.g., `SPX`, `US10Y`, `EURUSD`, `USDCNH`).
    - `keywords`: Macro & tactical themes (e.g., *"neutral rate"*, *"term premium"*, *"soft landing"*).
    - `categories`: High-conviction publication series (e.g., *"Global Data Watch"*, *"Emerging Markets Strategy"*).
- **Matching Logic**:
  - `should_download(metadata)` checks if candidate reports match enabled rules (author, ticker, keyword, or category).
  - `save_portal_config(portal_id, updates)` updates in-memory dictionaries and atomically writes updated configuration back to disk with immediate hot-reloading.

### 4.4 Human-Like Randomized Download Pacing
- **Implementation**: [`src/rag/ingestion/harvest_manager.py`](file:///u:/PythonN/src/rag/ingestion/harvest_manager.py)
- **Rationale**: Prevents sell-side bot detection, rate limiting, and aggressive socket throttling by simulating authentic institutional analyst reading and browsing intervals.
- **Behavior**:
  - Prior to initiating each download in a batch after the first document (`if idx > 0 and max_sec > 0:`), the harvester calculates a randomized float delay:
    $$\Delta t \sim \mathcal{U}(\text{min\_sec}, \text{max\_sec})$$
  - Emits a structured `PACING_WAIT` event to `ExternalSourceAuditLogger` recording exact sleep duration, report title, and target dealer portal.
  - Interactive pacing controls are editable directly on each portal card in the Dash UI (`#card-pacing-min-{pid}`, `#card-pacing-max-{pid}`) and inside the Watchlist Modal Editor.

### 4.5 Deduplication Manifest Store (`ManifestStore`)
- **Location**: [`src/rag/ingestion/manifest_store.py`](file:///u:/PythonN/src/rag/ingestion/manifest_store.py)
- **Storage Target**: `data/research_manifest/manifest.duckdb`
- **Deduplication Gates**:
  1. `is_downloaded(report_id, file_hash)`: Verifies if the dealer document ID or SHA-256 file hash already exists in the manifest table.
  2. `record_download(record)`: Atomically registers newly acquired PDFs with file path, dealer source, publication date, title, authors, file size, SHA-256 hash, and ingestion timestamp.

### 4.6 Telemetry: Tracing & Audit Logging
- **`RAGTracer` ([`src/rag/tracing/tracer.py`](file:///u:/PythonN/src/rag/tracing/tracer.py))**: Hierarchical span profiler persisting job metadata, overall status, and child span breakdowns (`download`, `parser`, `trade_extractor`, `vector_indexing`, `sidecar_generation`) to `data/rag_traces/{job_id}.json`.
- **`ExternalSourceAuditLogger` ([`src/rag/audit/audit_logger.py`](file:///u:/PythonN/src/rag/audit/audit_logger.py))**: Append-only DuckDB audit log (`data/audit/external_sources.duckdb`) tracking all dealer interactions (`LOGIN`, `SESSION_CHECK`, `QUERY`, `DOWNLOAD`, `PACING_WAIT`, `PARSE`, `INDEX`, `ERROR`) with full JSON context.

### 4.7 Execution CLI
Run interactive login bootstrap or batch harvesting from the terminal:
```bash
# 1. Interactive browser login bootstrap (launches Chrome / Edge)
python -m src.rag.ingestion.auth --portal jpmm
python -m src.rag.ingestion.auth --portal citi_velocity
python -m src.rag.ingestion.auth --portal gs_marquee

# 2. Check session status across all portals
python -m src.rag.ingestion.auth --check

# 3. Execute harvester batch with auto-ingestion into RAG pipeline
python -m src.rag.ingestion.harvest --portal jpmm --limit 10 --auto-ingest
python -m src.rag.ingestion.harvest --all --auto-ingest
```


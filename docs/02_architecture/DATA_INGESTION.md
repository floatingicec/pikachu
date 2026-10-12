# Data Ingestion & Market Feed Dictionary
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.2.0  
**Scope:** Canonical Data Ingestion, Feeds, Schedules, Fallback Priorities, Dual Storage Dialects, and Schema Contracts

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

### 2.6 Analytical Parquet Storage & PyArrow Pushdown Filtering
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

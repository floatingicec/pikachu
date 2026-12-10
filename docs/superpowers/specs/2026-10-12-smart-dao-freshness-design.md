# Enterprise-Grade Smart Cache-Aside DAO & Ingestion Reorganization Design

**Date**: 2026-10-12  
**Status**: APPROVED DESIGN / SPECIFICATION  
**Target Systems**: `src/data/access/`, `src/data/ingestion/`, `src/dash_app/components/`, `src/dash_app/tabs/`  
**Reference Standards**: Palantir Foundry, Goldman Sachs SecDB, Beacon Platform, Bloomberg BQL / B-PIPE

---

## 1. Executive Summary & Enterprise Requirements

Historical institutional trading and quantitative risk systems fail when data is either silently stale, unverified, or disconnected from the query engine. A simple cache or manual sync script is insufficient for a production-grade multi-asset platform.

This specification elevates the Pikachu Quantitative Data Architecture to an **Enterprise-Grade Smart Cache-Aside System** equipped with:
1. **Intelligent Calendar Freshness & Auto-Ingest Dispatching**: Automatic read-time detection of missing data with transparent provider dispatching.
2. **Bi-Temporal As-Of & Ingestion Time Tracking**: True point-in-time provenance (`as_of_date` vs `ingested_at`) eliminating lookahead bias and auditing data revisions.
3. **Feed SLA & Deadman Status**: Predictive expectations of market release times (e.g. KRX Cash Close at 16:00 KST, BOK Balance of Payments monthly release) flagging upstream delays.
4. **Last Known Good (LKG) Graceful Degradation & Amber Watermarks**: Never crashing or rendering blank charts when external vendors fail; clearly surfacing fallback state.
5. **Interactive UI Lineage & Provenance Drawer**: Giving quants and risk managers one-click auditability into raw vendor origin, checksums, and quality health.

---

## 2. End-to-End System Architecture

```
                       UI Tab / Analytical Model Query:
          dao.datasets.load("equity.korea.flows", filters={"limit": 100})
                                      │
                                      ▼
               ┌──────────────────────────────────────────────┐
               │         Calendar & SLA Policy Engine         │
               │  - Market Timezone & Cutoff (e.g. 16:00 KST) │
               │  - Frequency: Business Daily / Monthly       │
               │  - Expected As-Of Date vs. Latest Record     │
               └──────────────────────┬───────────────────────┘
                                      │
                     ┌────────────────┴────────────────┐
                     ▼                                 ▼
            [Within Freshness SLA]             [Stale / SLA Breach]
                     │                                 │
                     │                                 ▼
                     │                 ┌────────────────────────────────┐
                     │                 │   Smart Ingestion Dispatcher   │
                     │                 │ - Selects Priority Provider:   │
                     │                 │   Primary (KRX/BOK) -> Sec     │
                     │                 │ - Strict Bounded Timeout (8s)  │
                     │                 │ - Emits Ingestion Audit Event  │
                     │                 └───────────────┬────────────────┘
                     │                                 │
                     │                 ┌───────────────┴───────────────┐
                     │                 ▼                               ▼
                     │          [Fetch Success]                 [Vendor Timeout]
                     │                 │                               │
                     │                 ▼                               ▼
                     │       Publish to Canonical:             Activate LKG Fallback:
                     │       - as_of = 2026-10-12              - as_of = 2026-10-08
                     │       - ingested_at = Now               - ingested_at = Previous
                     │       - Status: VALID                   - Status: DEGRADED (LKG)
                     │                 │                               │
                     └─────────────────┴───────────────┬───────────────┘
                                                       │
                                                       ▼
                                            Return DataResult[T]:
                                            - data: pd.DataFrame
                                            - status: VALID | DEGRADED
                                            - as_of: datetime
                                            - ingested_at: datetime
                                            - lineage: DataLineage (Provider, Hash, SLA)
                                            - warnings: tuple[DataWarning]
                                                       │
                                                       ▼
                                       ┌───────────────────────────────┐
                                       │  Universal UI Freshness Badge │
                                       │ 🟢 Live / Fresh (2026-10-12)  │
                                       │ ℹ️ Lineage Popover [ 🔄 Sync ]│
                                       └───────────────────────────────┘
```

---

## 3. Detailed Component Architecture

### 3.1. Calendar & Feed SLA Policy (`src/data/access/freshness.py`)

A pure domain service that models market calendar expectations and SLA cutoffs:

```python
@dataclass(frozen=True)
class FeedSLAPolicy:
    dataset_id: str
    frequency: str                     # 'REALTIME', 'BUSINESS_DAILY', 'MONTHLY'
    timezone: str                      # 'Asia/Seoul', 'America/New_York', 'UTC'
    cutoff_time: str                   # '16:00' (local market close)
    grace_period_minutes: int = 30     # Minutes after cutoff before flagging SLA breach
    upstream_provider: str = "primary"
```

- **`evaluate_freshness(dataset_id: str, latest_record_time: datetime | date | None) -> FreshnessEvaluation`**:
  - Computes `expected_as_of_date`: The latest date the market was open and trading concluded before now.
  - If `latest_record_time < expected_as_of_date`:
    - Checks if current time is past `cutoff_time + grace_period_minutes`.
    - If yes: flags `SLA_BREACH` and `is_stale = True`.
    - If no: flags `PENDING_MARKET_CLOSE` (not stale, market still trading today).

### 3.2. Central Ingestion Dispatcher (`src/data/access/dispatcher.py`)

Provides a unified, asynchronous registry connecting dataset contracts to actual ingestion fetchers:

```python
class IngestionDispatcher:
    """Enterprise ingestion coordinator with bounded concurrency and timeouts."""

    def __init__(self, timeout_seconds: float = 8.0):
        self._registry: dict[str, Callable[..., pd.DataFrame]] = {}
        self._timeout = timeout_seconds
        self._executor = ThreadPoolExecutor(max_workers=4)

    def register(self, dataset_id: str, handler: Callable[..., pd.DataFrame]) -> None:
        self._registry[dataset_id] = handler

    def dispatch(self, dataset_id: str, force: bool = False) -> IngestionResult:
        ...
```

**Standard Handler Bindings**:
- `equity.korea.flows`: KRX Foreign Investor Cash & Futures Ingestor (`sync_korea_flows`).
- `bop.korea.*`: Bank of Korea Balance of Payments & Customs Flash Ingestor (`sync_all_bop_data`).
- `market.daily_prices`: Multi-asset daily price bar consolidator (`sync_daily_prices`).
- `macro.indicators`: Central Bank & Economic releases (FRED / ECOS).
- `pricing.swaption_vol_cube`: Implied volatility cube updater.

### 3.3. Bi-Temporal Data Model & Provenance (`src/data/access/types.py`)

Extends `DataResult` and `DataLineage` to store bi-temporal timestamps and quality audit records:
- `as_of: datetime`: Real-world observation date/time (Valid Time).
- `ingested_at: datetime`: Transaction time when the record entered our system.
- `sla_status: Literal["ON_TIME", "DELAYED", "PENDING_CLOSE", "UNKNOWN"]`
- `provider: str`: Exact origin provider (`KRX_API`, `BOK_ECOS`, `BLOOMBERG_BPIPE`, `DUCKDB_LKG`).
- `content_hash: str`: SHA-256 fingerprint for data integrity.

### 3.4. Graceful LKG (Last Known Good) Fallback in DAO Facade (`src/data/access/facade.py`)

When `dao.datasets.load(...)` or `dao.market.history(...)` is called:
1. Evaluates `evaluate_freshness(...)`.
2. If stale and not in `BACKTEST` mode:
   - Triggers `IngestionDispatcher.dispatch(...)`.
   - If dispatch succeeds within 8 seconds: returns newly published data (`status=DataStatus.VALID`).
   - If dispatch times out or provider network fails:
     - Retrieves **Last Known Good (LKG)** cache.
     - Sets `status=DataStatus.DEGRADED`.
     - Injects `DataWarning(code="LKG_DEGRADED_FALLBACK", message="Upstream feed unavailable. Operating on Last Known Good cache as of YYYY-MM-DD")`.
3. Ensures zero unhandled exceptions reach the UI layout or callbacks.

---

## 4. UI Reorganization: Standardized Freshness & Lineage Bar

### 4.1. Universal Freshness Component (`src/dash_app/components/freshness_badge.py`)

Renders a compact, high-density institutional banner atop dashboard tabs:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ 🟢 Status: LIVE (As-Of: 2026-10-12) │ Provider: KRX Governed Store │ ℹ️ Lineage │ 🔄 Force Sync │
└────────────────────────────────────────────────────────────────────────────────────────┘
```
Or in degraded state:
```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ ⚠️ Status: LKG CACHE (As-Of: 2026-10-08) │ Upstream: KRX Connection Busy │ ℹ️ Lineage │ 🔄 Retry Sync │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

**Features**:
1. **Interactive Lineage Drawer / Tooltip (`ℹ️ Lineage`)**:
   - Shows:
     - Observation Date (`as_of`): `2026-10-12 16:00:00 KST`
     - System Timestamp (`ingested_at`): `2026-10-12 01:25:14 UTC`
     - Data Ingestion Provider: `KRX Open API v2`
     - Checksum / Rows: `51 rows / 0 null violations`
2. **One-Click Force Ingestion (`🔄 Force Sync`)**:
   - Dispatches a governed backend sync immediately, showing a live spinner and updating all graphs on the active tab without page reload.

---

## 5. Implementation Roadmap & Verification

1. **Step 1: Freshness & SLA Engine**:
   - Implement `src/data/access/freshness.py` with market calendar rules for US, Korea, and Global macro.
2. **Step 2: Ingestion Dispatcher**:
   - Implement `src/data/access/dispatcher.py` binding `equity.korea.flows`, `bop.korea.*`, and `market.daily_prices`.
3. **Step 3: DAO Facade Integration**:
   - Enhance `UnifiedDAO.datasets.load` and `UnifiedDAO.market.history` with auto-dispatch and LKG fallback.
4. **Step 4: UI Component Integration**:
   - Build `src/dash_app/components/freshness_badge.py` and mount onto `korea_flows_tab.py` and `data_ingestion_tab.py`.
5. **Step 5: Rigorous Verification**:
   - Pytest unit tests for freshness evaluation, timeout handling, and LKG fallback.
   - Live browser verification confirming interactive refresh and real-time updates.

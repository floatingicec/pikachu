# Unified Data Access Architecture

**Date:** 2026-07-26
**Status:** Approved design; implementation planning pending
**Scope:** Project-wide data access for the Pikachu daily investment dashboard, research engines, analysis workflows, and backtests

## 1. Purpose

Pikachu will expose one project-wide data access object for all persisted and externally sourced data. The refactor will consolidate the overlapping `DataHub`, `DataLoader`, `s_data_load`, `DashboardDAO`, cache managers, and backend data-fetch functions into one stable public interface with internally separated provider, storage, quality, snapshot, and alerting components.

The delivered architecture must prioritize correctness, provenance, reproducibility, and visible degradation over convenience. Fresh primary data is preferred, but validated stale or secondary-source data remains usable with prominent warnings. Missing or invalid data must never be represented as a successful empty DataFrame.

## 2. Terminology

- **Data Hub:** The user-facing dashboard feature for viewing, editing, refreshing, and investigating data and data-quality issues.
- **Unified DAO:** The only programmatic data-access object exposed to dashboard tabs, engines, backtests, and other application code.
- **Provider adapter:** Internal integration with Bloomberg, Wind, or an approved web source.
- **Storage adapter:** Internal integration with MariaDB, DuckDB, raw Parquet, or analytical snapshots.
- **Canonical data:** Validated, normalized, versioned data approved for application use.
- **Raw data:** Immutable provider responses retained for audit and replay.
- **Snapshot:** An immutable, point-in-time dataset version used for reproducible research and backtests.

## 3. Goals

1. Provide one public import and one stable data-access contract:

   ```python
   from src.data import dao
   ```

2. Prevent dashboard tabs, analytical engines, pricing code, strategies, and backtests from importing providers, SQLAlchemy, connection pools, or storage implementations directly.
3. Always attempt to provide the latest data required by the applicable dataset freshness contract.
4. Permit validated fallback or stale data with structured, unavoidable warnings.
5. Reject data that fails its minimum schema, coverage, freshness, or integrity contract.
6. Preserve immutable raw responses and complete lineage for canonical values and manual corrections.
7. Make backtests reproducible through immutable snapshot identifiers.
8. Remove the existing `DataLoader`, `s_data_load`, and programmatic `DataHub` implementations before the refactor is merged.
9. Reuse proven implementation logic where possible without preserving competing public interfaces.

## 4. Non-goals

- Moving quantitative calculations into the DAO.
- Introducing a distributed microservice or message-bus platform in the first refactor.
- Hitting live providers on every dashboard callback when canonical data already satisfies its freshness contract.
- Silently fabricating, interpolating, or substituting data to make a widget appear complete.
- Preserving compatibility shims in the final merged architecture.

## 5. Architectural Boundary

The Unified DAO supplies validated and traceable data. Engines calculate. Dashboard tabs present. The Data Hub dashboard administers the data estate.

```mermaid
flowchart LR
    UI["Dashboard tabs"] --> Services["Application services and analytical engines"]
    Research["Backtests and research workflows"] --> Services
    Services --> DAO["Unified DAO"]
    DataHubUI["Data Hub dashboard"] --> DAO

    DAO --> Query["Query and refresh coordinator"]
    Query --> Quality["Quality engine"]
    Query --> Providers["Provider registry"]
    Query --> Storage["Storage registry"]
    Query --> Snapshots["Snapshot manager"]
    Quality --> Alerts["Alert manager"]

    Providers --> Bloomberg["Bloomberg"]
    Providers --> Wind["Wind"]
    Providers --> Web["Approved web sources"]

    Storage --> MariaDB["Canonical MariaDB"]
    Storage --> Raw["Immutable raw Parquet"]
    Storage --> DuckDB["DuckDB analytical snapshots"]
```

Internal components remain focused and independently testable even though callers receive one public object.

The private implementation lives under `src/data/access/`. It must not be named `src/data/dao/`, because importing a `src.data.dao` submodule would overwrite the parent package's public `dao` attribute. Application code imports only `dao` from `src.data`; it does not import the private implementation package.

## 6. Public API

The DAO is a composed facade with domain namespaces:

```python
dao.market.history(...)
dao.market.latest(...)
dao.reference.instruments(...)
dao.reference.calendar(...)
dao.datasets.load(...)
dao.trading.signals(...)
dao.trading.positions(...)
dao.admin.browse(...)
dao.admin.edit(...)
dao.admin.refresh(...)
dao.admin.quality_report(...)
```

The `datasets` namespace loads persisted derived datasets. It does not calculate signals, prices, risks, or portfolio analytics. Calculation remains in domain engines.

All public query methods return `DataResult[T]`, never a bare DataFrame and never `None` as an error signal.

```python
DataResult(
    data=df,
    status=DataStatus.DEGRADED,
    source="PARQUET_SNAPSHOT",
    as_of=as_of,
    retrieved_at=retrieved_at,
    coverage=0.997,
    freshness_seconds=7200,
    missing=("2026-07-24",),
    warnings=(warning,),
    lineage=(lineage_record,),
    snapshot_id="market-prices-01K...",
    correlation_id="request-01K...",
)
```

### 6.1 Data statuses

- `VALID`: Satisfies every applicable data contract.
- `DEGRADED`: Usable but stale, incomplete within permitted tolerance, or obtained from an allowed fallback source.
- `INVALID`: Retrieved data failed validation and cannot be used.
- `UNAVAILABLE`: No data meeting the minimum usability contract exists.

`DataResult.require_usable()` returns data for `VALID` and `DEGRADED`, records warning context, and raises a typed exception for `INVALID` or `UNAVAILABLE`.

### 6.2 Access policies

- `INTERACTIVE`: Make a bounded attempt to refresh stale data, then return the newest usable version with warnings while refresh state remains visible.
- `ANALYSIS`: Refresh and validate all required inputs, attach every degradation warning to the analysis context, and reject unusable inputs.
- `BACKTEST`: Resolve and pin immutable point-in-time snapshots. Version resolution is bounded by a knowledge cutoff so a run cannot see revisions or observations that were unavailable at that time. A run may not silently mix dataset versions.
- `ADMIN_EDIT`: Create audited corrections and a new canonical version without modifying raw provider data or existing snapshots.

## 7. Retrieval, Ingestion and Publication Flow

1. Normalize the request and resolve its dataset contract and market calendar.
2. Determine whether the latest canonical version satisfies the freshness requirement.
3. **Autonomous Cache/Storage Miss Ingestion Trigger**:
   - If canonical data is missing, incomplete, or stale, the coordinator immediately and automatically triggers an in-flight background refresh job (`_run_refresh`) rather than merely returning an empty DataFrame.
   - For market history and pricing (`dao.market.history`), queries are routed to `BloombergProvider` (powered by `xbbg`) or configured public/exchange gateways.
   - For derived tabular datasets (`dao.datasets.load`), storage misses dispatch an on-demand governed refresh request to the registered provider before falling back to local DuckDB/Parquet stores.
4. If refresh is required, coalesce concurrent requests using a single-flight key based on dataset and normalized request parameters.
5. Fetch from the highest-priority healthy provider using bounded timeouts and transient-error retries.
6. Persist the unmodified provider response to the immutable raw store.
7. Normalize into the canonical schema.
8. Apply schema, calendar, coverage, duplicate, null, range, discontinuity, and reconciliation checks.
9. Publish a complete canonical dataset version transactionally through a staging step.
10. Produce any configured immutable analytical snapshot.
11. Return the newest usable result and persist structured issues when the result is degraded, invalid, or unavailable.

If refresh fails, the coordinator evaluates prior canonical or snapshot versions against the maximum usable age and coverage contract. An acceptable prior version is returned as `DEGRADED`; an unacceptable version results in `INVALID` or `UNAVAILABLE`.

## 8. Storage Model

### 8.1 Immutable raw zone

Provider responses are retained without transformation under a deterministic structure such as:

```text
data/raw/{provider}/{dataset}/{retrieval_date}/{request_id}.parquet
```

Raw retention enables audits, replaying normalization, and investigation of provider revisions.

### 8.2 Canonical operational store

MariaDB `pikachu_v2` remains the authoritative operational database. It supports the existing schemas and concurrent dashboard ingestion and reads. Canonical records include, either directly or through version metadata:

- source
- provider timestamp
- availability timestamp used for point-in-time selection
- ingestion timestamp
- dataset version
- quality status
- normalization/schema version
- manual-override indicator

Canonical publication uses staging and a transaction so a failed batch cannot partially update a visible version.

### 8.3 Analytical snapshot layer

Validated canonical versions are exported as immutable Parquet snapshots and queried through DuckDB for large historical analysis, backtests, reproducible research, and offline operation. DuckDB is an analytical execution layer rather than a competing operational source of truth.

## 9. Internal Components

```text
UnifiedDAO
 ├── QueryCoordinator
 ├── DatasetRegistry
 ├── QualityEngine
 ├── SnapshotManager
 ├── AlertManager
 ├── ProviderRegistry
 │    ├── BloombergProvider (powered by xbbg across antig/venv312)
 │    ├── WindProvider
 │    └── WebProvider
 └── StorageRegistry
      ├── MariaDBStore
      ├── RawParquetStore
      └── DuckDBSnapshotStore
```

- **QueryCoordinator:** Source priority, freshness decisions, single-flight refresh, fallback selection, and result construction.
- **DatasetRegistry:** Dataset identifiers, schemas, calendars, source priorities, and quality contracts.
- **BloombergProvider (powered by xbbg):** Institutional extraction engine leveraging `xbbg` on top of Bloomberg C++ Desktop API (`blpapi` connecting to `127.0.0.1:8194`). Operates across both `antig` (Python 3.10) and `venv312` (Python 3.12) to provide low-latency BDP, BDH, and BDS queries with automatic session recovery and chunking. On cache/storage misses across all functional tabs, requests are routed to the provider to automatically initiate background ingestion, validate quality, and publish new canonical versions without manual intervention.
- **QualityEngine:** Validation and reconciliation with structured issue output.
- **SnapshotManager:** Immutable snapshot creation, resolution, and retention.
- **AlertManager:** Issue persistence, deduplication, acknowledgement, and downstream notification.
- **ProviderRegistry:** Provider selection and health without exposing provider libraries to callers.
- **StorageRegistry:** Operational, raw, and analytical persistence without leaking database engines.

## 10. Reuse and Removal

Useful implementation logic will be extracted as follows:

| Existing implementation | Destination |
|---|---|
| `api_bloomberg.py` | `BloombergProvider` internals |
| `windpy_wrapper.py` | `WindProvider` internals |
| `db_pool.py` | Shared storage connection management after removal of silent SQLite fallback |
| `market_schema.py` | Canonical normalization and schema validation |
| `coverage_registry.py` | Dataset coverage metadata and registry migration input |
| `cache_manager.py` and `parquet_manager.py` | One version-aware Parquet/snapshot adapter |
| `DataLoader` source resolution and fallback | `QueryCoordinator` and provider adapters |
| Programmatic `DataHub` resilience concepts | Corrected coordinator, cache, and provider circuit breakers |
| `DashboardDAO` persistence queries | Domain storage repositories behind DAO namespaces |
| Backend `fetch_*` SQL | Market or dataset repository methods |
| `s_data_load` provider/storage logic | Focused provider and storage adapters |

Before merge, the project deletes `src/data/data_loader.py`, `src/data/s_data_load.py`, the programmatic DataHub implementation, obsolete cache paths, overlapping DAO methods, direct backend data fetches, duplicate health probes, and unused backup files.

The dashboard feature retains the user-facing name **Data Hub**.

## 11. Data Quality Contracts

Every supported dataset declares:

- canonical columns and data types
- natural key and duplicate policy
- frequency and market calendar
- freshness target and maximum usable age
- minimum coverage
- null thresholds by field
- plausible ranges and discontinuity limits
- provider priority and permitted fallbacks
- cross-source reconciliation requirements and tolerances
- adjustment and timezone conventions
- manual-override policy

Contracts are versioned. A canonical dataset version records which contract version approved it.

## 12. Alerts and Missing Data

Warnings are structured data, not log strings. A `DataIssue` records:

- severity and category
- dataset, symbols, fields, and affected dates
- attempted sources and failure reasons
- first occurrence and most recent occurrence
- impacted dataset and snapshot versions
- acknowledgement and resolution state
- correlation IDs for relevant requests and refresh jobs

Issues feed the global dashboard banner, affected widget warning, Data Hub quality screen, operational logs, and configured external notifications. Individual dashboard tabs cannot suppress DAO quality status.

## 13. Manual Corrections

Data Hub edits require authenticated identity, reason, old and new values, timestamp, affected natural key, and approval state when configured. An edit creates a correction record and a new canonical version. It never overwrites raw data or changes an existing snapshot.

## 14. Reliability and Performance

- One process-wide DAO owns shared connection pools, executors, and bounded caches.
- L1 cache keys include dataset and canonical version; cached frames are immutable internally and copied at API boundaries.
- Provider circuit breakers operate per provider and operation rather than globally.
- Retries are limited to transient failures and use bounded exponential backoff.
- Every provider, database, and refresh operation has an explicit time budget.
- Refresh and publication jobs are idempotent.
- Multiple simultaneous stale requests share one refresh.
- Interactive reads use L1 and canonical MariaDB; large research reads use pinned DuckDB/Parquet snapshots.
- Provider access is driven by freshness contracts rather than dashboard callback frequency.

## 15. Observability and Audit

The DAO records request latency, cache hits, selected source, freshness, coverage, provider failures, retries, validation failures, refresh duration, fallback usage, and dataset version. Every request has a correlation ID and can be traced from a displayed value to canonical version, normalization job, raw response, and any manual correction.

## 16. Verification Strategy

1. Contract tests for every provider and storage adapter.
2. Golden-data tests for normalization, calendars, adjustments, and quality rules.
3. Fallback tests covering primary failure, secondary success, stale data, invalid data, and total outage.
4. Fault-injection tests for timeouts, partial responses, malformed schemas, duplicates, and interrupted writes.
5. Snapshot reproducibility tests requiring identical inputs for the same snapshot ID.
6. Integration tests covering isolated MariaDB, DuckDB, and Parquet lifecycles.
7. Architecture tests rejecting prohibited imports and legacy access paths.
8. UI tests proving degraded and missing-data warnings remain visible.
9. Compile, type, migration, and critical workflow checks in CI.

## 17. Migration and Cutover

### Phase 1: Characterize and inventory

Catalogue all legacy and direct access paths, build sanitized golden fixtures, add characterization tests, define contracts, and record latency and coverage baselines.

### Phase 2: Build internal foundations

Implement typed results and errors, provider and storage contracts, coordinators, raw retention, version metadata, quality checks, alerts, and additive schema migrations. Existing callers remain unchanged during this phase.

### Phase 3: Build one complete vertical slice

Implement market history through refresh, raw retention, validation, canonical publication, result construction, dashboard warning, and snapshot creation. This proves the full architecture before broad migration.

### Phase 4: Shadow comparison

Run legacy and unified paths for identical requests and compare row counts, coverage, values, tolerances, adjustments, timezones, calendars, nulls, duplicates, source selection, and latency. A dataset family cannot cut over until it satisfies its declared parity criteria.

### Phase 5: Migrate by domain

Migrate in this order:

1. Market prices and reference data
2. Rates, curves, volatility, and macro series
3. Backtesting and research datasets
4. Stored signals, trades, and positions
5. Data Hub administration and editing
6. Remaining Dash and legacy Streamlit callers

For each domain, migrate engines before dashboard callbacks, then run parity and failure tests.

### Phase 6: Production cutover

Pause ingestion writes, perform a final refresh and reconciliation, publish final validated versions, switch all callers, execute critical dashboard/analysis/backtest smoke tests, resume ingestion, and monitor quality and fallback alerts. Rollback uses the prior application release and additive database schema rather than retaining old access code in the new release.

### Phase 7: Mandatory cleanup

Delete legacy implementations and enforce zero prohibited imports before merge.

## 18. Acceptance Criteria

- The only application-facing data import is `from src.data import dao`.
- `data_loader.py`, `s_data_load.py`, and the programmatic DataHub implementation are deleted.
- No provider imports exist outside approved provider adapters.
- No SQLAlchemy or connection-pool access exists outside approved storage and admin repositories.
- No public data-access method returns a bare DataFrame, `None`, or an empty DataFrame to represent failure.
- Every public data-access method returns a typed `DataResult` or a typed mutation result.
- Every supported dataset has a versioned quality contract.
- Missing, stale, fallback, and invalid data produce persisted structured issues and visible UI warnings.
- Manual edits are audited and create new canonical versions.
- Backtests and formal analyses record immutable snapshot IDs.
- Shadow comparisons meet dataset-specific parity thresholds.
- Compilation, unit, integration, architecture, snapshot, fault-injection, and critical UI tests pass.

## 19. Risks and Mitigations

- **Hidden legacy behavior:** Characterization tests and shadow comparisons precede cutover.
- **Scope expansion:** The first vertical slice proves the architecture; migration remains domain-ordered.
- **Provider outages during cutover:** Final canonical versions and validated snapshots remain available with explicit degradation status.
- **Schema drift:** Versioned contracts and staging validation prevent partial canonical publication.
- **Performance regression:** Baselines and per-domain latency gates are collected before migration.
- **Operational rollback:** Database changes remain additive through initial rollout, and rollback uses the previous application release.

## 20. Architectural Decision

Pikachu will use a unified DAO as its sole programmatic data-access surface. The Data Hub name is reserved for the dashboard feature. Internally, the DAO remains modular, with MariaDB as the canonical operational store, immutable raw Parquet for audit and replay, and DuckDB over versioned Parquet snapshots for analytical and backtest workloads. Existing data-access implementations are sources of reusable logic, not permanent interfaces, and are deleted before merge.

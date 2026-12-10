# Unified Data Access Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace every competing data-access path with one typed, validated, observable `dao` exported by `src.data`, and delete `DataLoader`, `s_data_load`, and the programmatic `DataHub` before merge.

**Architecture:** Build a modular-monolith DAO with a query coordinator over provider, storage, quality, snapshot, and alert adapters. MariaDB remains the canonical operational store; immutable raw Parquet preserves provider responses; versioned Parquet queried through DuckDB provides reproducible analytical snapshots. Migrate callers through tested vertical slices, shadow-compare results, then delete all legacy entry points.

**Tech Stack:** Python 3.11+, pandas, SQLAlchemy, MariaDB, DuckDB, PyArrow/Parquet, pytest, Dash, standard-library dataclasses/protocols/concurrency.

## Global Constraints

- The only application-facing data import after cutover is `from src.data import dao`.
- Dashboard tabs and analytical engines may not import provider libraries, SQLAlchemy, connection pools, or storage adapters.
- All public reads return `DataResult[T]`; `None` and empty DataFrames may not represent errors.
- Fresh primary data is preferred; validated stale or secondary data is usable only with structured, prominent global and widget-level warnings.
- Invalid or unavailable data must stop the affected analysis through a typed error.
- Provider responses are immutable; manual edits create audited canonical versions.
- Backtests and formal analyses pin immutable snapshot IDs.
- `src/data/data_loader.py`, `src/data/s_data_load.py`, and the programmatic DataHub implementation must be deleted before merge.
- No compatibility shim remains in the merged architecture.
- Preserve unrelated worktree changes and stage only files belonging to the current task.

---

## Planned File Structure

```text
src/data/
  __init__.py                         # exports the lazy singleton `dao`
  access/                             # private implementation package; avoids colliding with `src.data.dao`
    __init__.py                       # internal types and factory exports
    types.py                          # statuses, warnings, lineage, DataResult
    requests.py                       # immutable request and mutation types
    contracts.py                      # dataset contract model and registry
    facade.py                         # UnifiedDAO and namespace facades
    bootstrap.py                      # dependency wiring; no import-time I/O
    query.py                          # freshness, refresh, fallback, result policy
    providers/
      base.py                         # provider protocols and batches
      bloomberg.py                    # Bloomberg adapter
      wind.py                         # Wind adapter
      web.py                          # approved HTTP/official-source adapters
    storage/
      base.py                         # storage protocols
      connections.py                  # extracted SQLAlchemy engine lifecycle
      mariadb.py                      # canonical operational repository
      raw_parquet.py                  # immutable raw store
      snapshots.py                    # Parquet/DuckDB snapshot repository
    quality/
      models.py                       # ValidationReport and DataIssue
      engine.py                       # contract validation and reconciliation
      alerts.py                       # issue persistence and acknowledgement
config/data_contracts/
  market_daily_prices.v1.json         # first complete dataset contract
sql/unified_data_access_schema.sql     # additive metadata/version/issue schema
tests/data/dao/                        # unit, integration, architecture, parity tests
```

Existing provider and storage modules are retained only until their logic is extracted and all callers are migrated.

---

### Task 0: Restore a Compilable Baseline

**Files:**
- Delete: `src/core/timedate.py` (unreferenced scratch/notebook statements; repository search has no callers)
- Modify: `src/risk/cip_basis_monitor.py`
- Modify: `src/strategies/Warrant_sql.py`
- Create: `tests/architecture/test_python_sources_compile.py`

**Interfaces:**
- Produces: a source tree that Python can compile before architectural refactoring begins; makes no runtime or data-access behavior changes.

- [ ] **Step 1: Write the repository compilation regression test**

```python
def test_every_python_source_compiles():
    failures = []
    for root in (Path("src"), Path("tests"), Path("sql"), Path("scripts")):
        for path in root.rglob("*.py"):
            try:
                py_compile.compile(str(path), doraise=True)
            except py_compile.PyCompileError as exc:
                failures.append(f"{path}: {exc.msg}")
    assert failures == []
```

- [ ] **Step 2: Verify RED**

Run: `U:\PythonN\.venv312\Scripts\python.exe -m pytest tests/architecture/test_python_sources_compile.py -v`

Expected: FAIL naming `src/core/timedate.py`, `src/risk/cip_basis_monitor.py`, and `src/strategies/Warrant_sql.py`.

- [ ] **Step 3: Apply only baseline syntax repairs**

Delete `src/core/timedate.py` after re-confirming it has no importers. In `cip_basis_monitor.py`, restore the three `ENGINE`/`with` blocks to the function indentation already implied by their surrounding code. In `Warrant_sql.py`, align `connection.close()` and `engine.dispose()` with their owning top-level database workflow. Do not migrate data access in this task; Tasks 11–12 own those behavioral changes.

- [ ] **Step 4: Verify GREEN**

Run: `U:\PythonN\.venv312\Scripts\python.exe -m pytest tests/architecture/test_python_sources_compile.py -v`

Expected: PASS with no compilation errors. Record existing `SyntaxWarning` output as a baseline concern for Task 16 rather than suppressing it.

- [ ] **Step 5: Commit**

```powershell
git add -A src/core/timedate.py src/risk/cip_basis_monitor.py src/strategies/Warrant_sql.py tests/architecture/test_python_sources_compile.py
git commit -m "fix: restore compilable Python baseline"
```

---

### Task 1: Freeze Legacy Behavior with Characterization Tests

**Files:**
- Create: `tests/data/dao/test_legacy_market_characterization.py`
- Create: `tests/data/dao/fixtures/market_history_expected.csv`
- Modify: `tests/conftest.py`

**Interfaces:**
- Consumes: Current `DataLoader`, `s_data_load`, `market_schema`, and cache behavior.
- Produces: Golden expectations for dates, output shape, field names, cache/SQL/provider fill order, and missing-symbol handling used by Tasks 4–9.

- [ ] **Step 1: Add a deterministic market fixture**

```csv
datetime,symbol,open_price,high_price,low_price,close_price,volume
2026-07-20,SPX Index,6300,6320,6290,6310,100
2026-07-21,SPX Index,6310,6340,6305,6335,110
2026-07-20,VIX Index,16.1,16.8,15.9,16.4,200
2026-07-21,VIX Index,16.4,17.0,16.2,16.8,210
```

- [ ] **Step 2: Write characterization tests around normalization and source precedence**

```python
START = date(2026, 7, 20)
END = date(2026, 7, 21)


@pytest.fixture
def legacy_market_rows():
    return pd.read_csv(
        Path(__file__).parent / "fixtures" / "market_history_expected.csv"
    )


@pytest.fixture
def legacy_loader(monkeypatch):
    loader = DataLoader.__new__(DataLoader)
    loader.instrument_master = {}
    loader._ram_cache = {}
    monkeypatch.setattr(cache_manager, "read_cache", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(cache_manager, "update_cache", lambda *a, **k: None)
    monkeypatch.setattr(loader, "_fetch_from_sql", lambda *a, **k: sql_frame())
    monkeypatch.setattr(loader, "_fetch_from_api_with_fallback", lambda *a, **k: api_frame())
    return loader


def sql_frame():
    return pd.DataFrame({"SPX Index": [6335.0]}, index=pd.to_datetime(["2026-07-21"]))


def api_frame():
    return pd.DataFrame({"VIX Index": [16.8]}, index=pd.to_datetime(["2026-07-21"]))


def test_legacy_market_frame_normalizes_dates_and_numeric_fields(legacy_market_rows):
    result = normalize_market_frame(legacy_market_rows, "daily_prices")
    assert result.index.name == "datetime"
    assert isinstance(result.index, pd.DatetimeIndex)
    assert result["close_price"].dtype.kind in "fi"


def test_legacy_loader_uses_sql_then_provider_for_missing_symbols(legacy_loader):
    result = legacy_loader.get_history(["SPX Index", "VIX Index"], START, END)
    assert result.loc[pd.Timestamp("2026-07-21"), "SPX Index"] == 6335.0
    assert result.loc[pd.Timestamp("2026-07-21"), "VIX Index"] == 16.8
```

- [ ] **Step 3: Run the characterization tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_legacy_market_characterization.py -v`

Expected: PASS against current behavior. If import-time service initialization blocks collection, isolate imports behind fixtures and record that behavior in a failing regression test rather than increasing the timeout.

- [ ] **Step 4: Commit the characterization baseline**

```powershell
git add tests/data/dao/test_legacy_market_characterization.py tests/data/dao/fixtures/market_history_expected.csv tests/conftest.py
git commit -m "test(data): characterize legacy market access"
```

---

### Task 2: Add Typed Results, Requests, and Errors

**Files:**
- Create: `src/data/access/types.py`
- Create: `src/data/access/requests.py`
- Create: `src/data/access/__init__.py`
- Create: `tests/data/dao/test_types.py`

**Interfaces:**
- Produces: `DataStatus`, `AccessPolicy`, `DataWarning`, `DataLineage`, `DataResult[T]`, `DataAccessError`, `DataInvalidError`, `DataUnavailableError`, `HistoryRequest`, `DatasetRequest`, `TableBrowseRequest`, `EditRequest`, and `RefreshRequest`.

- [ ] **Step 1: Write failing result-policy tests**

```python
def test_require_usable_accepts_degraded_and_preserves_warning():
    frame = pd.DataFrame({"SPX Index": [1.0]})
    warning = DataWarning(code="STALE", message="Two hours old", severity="warning")
    result = DataResult(data=frame, status=DataStatus.DEGRADED, warnings=(warning,))
    assert result.require_usable().equals(frame)


@pytest.mark.parametrize("status", [DataStatus.INVALID, DataStatus.UNAVAILABLE])
def test_require_usable_rejects_unusable_status(status):
    result = DataResult[pd.DataFrame](data=None, status=status)
    with pytest.raises(DataAccessError):
        result.require_usable()
```

- [ ] **Step 2: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_types.py -v`

Expected: FAIL because `src.data.access.types` does not exist.

- [ ] **Step 3: Implement immutable request metadata and typed results**

```python
class DataStatus(StrEnum):
    VALID = "VALID"
    DEGRADED = "DEGRADED"
    INVALID = "INVALID"
    UNAVAILABLE = "UNAVAILABLE"


class AccessPolicy(StrEnum):
    INTERACTIVE = "INTERACTIVE"
    ANALYSIS = "ANALYSIS"
    BACKTEST = "BACKTEST"
    ADMIN_EDIT = "ADMIN_EDIT"


@dataclass(frozen=True)
class DataWarning:
    code: str
    message: str
    severity: Literal["info", "warning", "critical"]
    details: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class DataLineage:
    dataset_id: str
    dataset_version: str
    contract_version: int
    source: str
    available_at: datetime
    raw_uri: str | None
    content_hash: str


@dataclass(frozen=True)
class DataResult(Generic[T]):
    data: T | None
    status: DataStatus
    source: str | None = None
    as_of: datetime | None = None
    retrieved_at: datetime | None = None
    coverage: float = 0.0
    freshness_seconds: float | None = None
    missing: tuple[str, ...] = ()
    warnings: tuple[DataWarning, ...] = ()
    lineage: tuple[DataLineage, ...] = ()
    snapshot_id: str | None = None
    correlation_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def require_usable(self) -> T:
        if self.status is DataStatus.INVALID:
            raise DataInvalidError(self.warnings)
        if self.status is DataStatus.UNAVAILABLE or self.data is None:
            raise DataUnavailableError(self.warnings)
        return self.data
```

Define the request types as frozen dataclasses:

```python
@dataclass(frozen=True)
class HistoryRequest:
    symbols: tuple[str, ...]
    start: date
    end: date
    fields: tuple[str, ...] = ("close_price",)
    frequency: str = "DAILY"
    policy: AccessPolicy = AccessPolicy.INTERACTIVE
    snapshot_id: str | None = None
    knowledge_cutoff: datetime | None = None


@dataclass(frozen=True)
class DatasetRequest:
    dataset_id: str
    filters: Mapping[str, object] = field(default_factory=dict)
    policy: AccessPolicy = AccessPolicy.INTERACTIVE
    snapshot_id: str | None = None
    knowledge_cutoff: datetime | None = None


@dataclass(frozen=True)
class TableBrowseRequest:
    database: str
    table: str
    columns: tuple[str, ...] = ()
    filters: Mapping[str, object] = field(default_factory=dict)
    limit: int = 100


@dataclass(frozen=True)
class EditRequest:
    dataset_id: str
    natural_key: Mapping[str, object]
    changes: Mapping[str, object]
    actor: str
    reason: str


@dataclass(frozen=True)
class RefreshRequest:
    dataset_id: str
    symbols: tuple[str, ...] = ()
    force: bool = False
```

`HistoryRequest.__post_init__` strips and de-duplicates symbols/fields while preserving order, rejects empty symbols, empty fields, or `end < start`, and rejects a naive `knowledge_cutoff`. `TableBrowseRequest.__post_init__` bounds `limit` to `1..10_000`. In this task, identifier-bearing requests enforce a conservative syntax (`^[A-Za-z][A-Za-z0-9_.-]*$` for dataset IDs and `^[A-Za-z_][A-Za-z0-9_]*$` for database/table/column identifiers); Task 3 performs registry membership resolution before any storage call. Defensively copy every input mapping to `MappingProxyType(dict(value))` in `__post_init__` so frozen requests and warnings cannot be mutated through caller-owned dictionaries.

- [ ] **Step 4: Run the result and request tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_types.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/types.py src/data/access/requests.py src/data/access/__init__.py tests/data/dao/test_types.py
git commit -m "feat(data): add typed data access contracts"
```

---

### Task 3: Implement the Versioned Dataset Contract Registry

**Files:**
- Create: `src/data/access/contracts.py`
- Create: `config/data_contracts/market_daily_prices.v1.json`
- Create: `tests/data/dao/test_contracts.py`

**Interfaces:**
- Consumes: `HistoryRequest`.
- Produces: `DatasetContract`, `DatasetRegistry.get(dataset_id, version=None)`, and `DatasetRegistry.for_history(request)`.

- [ ] **Step 1: Write failing registry tests**

```python
def test_daily_prices_contract_has_explicit_quality_limits(registry):
    contract = registry.get("market.daily_prices")
    assert contract.version == 1
    assert contract.natural_key == ("symbol", "trade_date", "field")
    assert contract.minimum_coverage == pytest.approx(0.995)
    assert contract.required_fields == ("close_price",)
    assert contract.maximum_usable_age_seconds > contract.freshness_target_seconds
    assert contract.provider_priority == ("bloomberg", "wind")
```

- [ ] **Step 2: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_contracts.py -v`

Expected: FAIL because the registry is absent.

- [ ] **Step 3: Add the first declarative contract**

```json
{
  "dataset_id": "market.daily_prices",
  "version": 1,
  "canonical_fields": ["open_price", "high_price", "low_price", "close_price", "volume"],
  "required_fields": ["close_price"],
  "natural_key": ["symbol", "trade_date", "field"],
  "frequency": "business_daily",
  "freshness_target_seconds": 93600,
  "maximum_usable_age_seconds": 604800,
  "minimum_coverage": 0.995,
  "duplicate_policy": "reject",
  "null_limits": {"close_price": 0.0, "open_price": 0.02, "high_price": 0.02, "low_price": 0.02},
  "provider_priority": ["bloomberg", "wind"],
  "reconciliation_tolerance_bps": 5.0,
  "timezone": "UTC",
  "manual_override_allowed": true
}
```

Implement strict JSON loading that rejects unknown keys, duplicate dataset/version pairs, invalid coverage ranges, and maximum usable age below the freshness target.

- [ ] **Step 4: Run registry tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_contracts.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/contracts.py config/data_contracts/market_daily_prices.v1.json tests/data/dao/test_contracts.py
git commit -m "feat(data): add versioned dataset registry"
```

---

### Task 4: Extract Provider Adapters

**Files:**
- Create: `src/data/access/providers/base.py`
- Create: `src/data/access/providers/bloomberg.py`
- Create: `src/data/access/providers/wind.py`
- Create: `src/data/access/providers/wind_worker.py`
- Create: `src/data/access/providers/web.py`
- Create: `src/data/access/providers/__init__.py`
- Modify: `src/core/api_bloomberg.py`
- Modify: `src/data/windpy_wrapper.py`
- Modify: `tests/conftest.py`
- Modify: `tests/core/test_api_bloomberg.py`, `tests/core/test_bbg.py`, `tests/core/test_bbg2.py`
- Test: `tests/data/dao/test_providers.py`

**Interfaces:**
- Consumes: `HistoryRequest`.
- Produces: `ProviderBatch`, `ProviderHealth`, the `MarketDataProvider` protocol with `fetch_history(request)` and `health()`, and an `ApprovedWebProvider` protocol whose dataset-specific implementations use bounded HTTP clients and the same batch/error contract.

- [ ] **Step 1: Write failing provider contract tests using fake provider clients**

```python
def test_bloomberg_adapter_returns_provider_shaped_batch(fake_bloomberg_client, request):
    provider = BloombergProvider(client=fake_bloomberg_client)
    batch = provider.fetch_history(request)
    assert batch.provider == "bloomberg"
    assert batch.request == request
    assert not batch.frame.empty
    assert batch.received_at.tzinfo is not None


def test_wind_adapter_uses_instrument_mapping(fake_wind_client, request):
    provider = WindProvider(client=fake_wind_client, instrument_map={"SPX Index": "SPX.GI"})
    batch = provider.fetch_history(request)
    assert batch.symbol_map == {"SPX Index": "SPX.GI"}
```

- [ ] **Step 2: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_providers.py -v`

Expected: FAIL because provider adapters do not exist.

- [ ] **Step 3: Implement adapters around existing wrappers**

```python
class MarketDataProvider(Protocol):
    name: str

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch: ...
    def health(self) -> ProviderHealth: ...


@dataclass(frozen=True)
class ProviderBatch:
    request_id: str
    provider: str
    request: HistoryRequest
    frame: pd.DataFrame
    received_at: datetime
    provider_timestamp: datetime | None
    symbol_map: Mapping[str, str]
    raw_metadata: Mapping[str, object]
```

Extract Bloomberg session/request logic from `api_bloomberg.py` into the adapter while preserving `bdh(..., raise_errors=True)` semantics. Extract Wind lifecycle logic from `windpy_wrapper` behind one bounded lock owned by the adapter. Add a reusable bounded HTTP client in `web.py` for approved official and licensed sources. Adapters must raise typed provider exceptions and must not return an empty frame as success. The old wrapper modules remain only until Task 15 confirms all callers are migrated, then they are deleted.

- [ ] **Step 4: Run provider tests and current Bloomberg wrapper tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_providers.py tests/core/test_api_bloomberg.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/providers src/core/api_bloomberg.py src/data/windpy_wrapper.py tests/conftest.py tests/core/test_api_bloomberg.py tests/core/test_bbg.py tests/core/test_bbg2.py tests/data/dao/test_providers.py
git commit -m "refactor(data): extract market provider adapters"
```

---

### Task 5: Add Canonical and Raw Storage Adapters

**Files:**
- Create: `src/data/access/storage/base.py`
- Create: `src/data/access/storage/connections.py`
- Create: `src/data/access/storage/mariadb.py`
- Create: `src/data/access/storage/raw_parquet.py`
- Create: `src/data/access/storage/__init__.py`
- Create: `sql/unified_data_access_schema.sql`
- Create: `sql/run_unified_data_access_migration.py`
- Modify: `src/core/db_pool.py`
- Modify: `tests/core/test_v2_conn.py`, `tests/data/test_db.py`
- Test: `tests/data/dao/test_storage.py`
- Test: `tests/data/dao/test_schema_migration.py`

**Interfaces:**
- Produces: `CanonicalMarketStore`, `RawStore`, `MariaDBMarketStore.read_history`, `MariaDBMarketStore.publish_version`, and `RawParquetStore.write_batch`.

- [ ] **Step 1: Write failing storage contract tests**

```python
def test_publish_version_is_atomic(mariadb_store, valid_canonical_batch):
    version = mariadb_store.publish_version(valid_canonical_batch)
    loaded = mariadb_store.read_history(valid_canonical_batch.request)
    assert loaded.version_id == version.version_id
    assert loaded.frame.equals(valid_canonical_batch.frame)


def test_raw_store_is_append_only(raw_store, provider_batch):
    first = raw_store.write_batch(provider_batch)
    second = raw_store.write_batch(provider_batch)
    assert first.path == second.path
    assert first.content_hash == second.content_hash
```

- [ ] **Step 2: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_storage.py tests/data/dao/test_schema_migration.py -v`

Expected: FAIL because stores and schema are absent.

- [ ] **Step 3: Add additive metadata tables and canonical columns**

```sql
CREATE TABLE IF NOT EXISTS dataset_versions (
    version_id VARCHAR(64) PRIMARY KEY,
    dataset_id VARCHAR(128) NOT NULL,
    contract_version INT NOT NULL,
    source VARCHAR(64) NOT NULL,
    provider_timestamp DATETIME NULL,
    available_at DATETIME NOT NULL,
    ingested_at DATETIME NOT NULL,
    quality_status VARCHAR(16) NOT NULL,
    coverage DOUBLE NOT NULL,
    raw_uri TEXT NOT NULL,
    content_hash VARCHAR(128) NOT NULL,
    published BOOLEAN NOT NULL DEFAULT FALSE,
    INDEX idx_dataset_published (dataset_id, published, ingested_at)
);

-- The migration runner adds these only when information_schema reports them absent:
-- daily_prices.dataset_version VARCHAR(64) NULL
-- daily_prices.provider_timestamp DATETIME NULL
-- daily_prices.available_at DATETIME NULL
-- daily_prices.ingested_at DATETIME NULL
-- daily_prices.is_manual_override BOOLEAN NOT NULL DEFAULT FALSE
```

`run_unified_data_access_migration.py` reads the database URL from the environment variable named by `--database-url-env`, creates tables with `CREATE TABLE IF NOT EXISTS`, checks `information_schema.columns` before each `ALTER TABLE ... ADD COLUMN`, and fails nonzero on any statement error. This replaces the interactive, warning-and-continue behavior of `migrate_to_v2.py` for this migration. Use a staging table plus `engine.begin()` to publish rows and mark one complete version visible atomically. Extract engine creation and pooling into `storage/connections.py`; remove `db_pool.py`'s SQLite fallback immediately, and delete `db_pool.py` at final cutover. Configuration or driver failures must raise `DataStoreConfigurationError`.

- [ ] **Step 4: Implement deterministic raw paths and hashes**

```python
path = root / provider / dataset_id.replace(".", "/") / received_at.date().isoformat()
filename = f"{request_id}.parquet"
content_hash = hashlib.sha256(pd.util.hash_pandas_object(frame, index=True).values.tobytes()).hexdigest()
```

Write to a temporary sibling file and use `Path.replace()` for atomic publication. If the deterministic target exists with a different hash, raise `RawDataConflictError`.

- [ ] **Step 5: Run storage tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_storage.py tests/data/dao/test_schema_migration.py -v`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add src/data/access/storage src/core/db_pool.py sql/unified_data_access_schema.sql sql/run_unified_data_access_migration.py tests/core/test_v2_conn.py tests/data/test_db.py tests/data/dao/test_storage.py tests/data/dao/test_schema_migration.py
git commit -m "feat(data): add canonical and raw stores"
```

---

### Task 6: Implement Quality Validation and Structured Issues

**Files:**
- Create: `src/data/access/quality/models.py`
- Create: `src/data/access/quality/engine.py`
- Create: `src/data/access/quality/alerts.py`
- Create: `src/data/access/quality/__init__.py`
- Modify: `sql/unified_data_access_schema.sql`
- Test: `tests/data/dao/test_quality.py`
- Test: `tests/data/dao/test_alerts.py`

**Interfaces:**
- Consumes: `ProviderBatch`, normalized canonical frames, and `DatasetContract`.
- Produces: `ValidationReport`, `DataIssue`, `QualityEngine.validate`, and `AlertManager.record/report/acknowledge`.

- [ ] **Step 1: Write failing quality tests**

```python
def test_missing_business_date_degrades_with_structured_issue(quality_engine, contract):
    frame = frame_missing_one_expected_date()
    report = quality_engine.validate(frame, contract, CALENDAR)
    assert report.status is DataStatus.DEGRADED
    assert report.coverage < 1.0
    assert report.issues[0].code == "MISSING_EXPECTED_OBSERVATION"


def test_duplicate_natural_key_is_invalid(quality_engine, contract):
    report = quality_engine.validate(frame_with_duplicate_key(), contract, CALENDAR)
    assert report.status is DataStatus.INVALID
    assert any(issue.code == "DUPLICATE_NATURAL_KEY" for issue in report.issues)


def test_missing_requested_symbol_is_invalid(quality_engine, contract):
    report = quality_engine.validate(frame_without("SPX Index"), contract, CALENDAR,
                                     requested_symbols=("SPX Index", "VIX Index"))
    assert report.status is DataStatus.INVALID
    assert any(issue.code == "MISSING_REQUIRED_SYMBOL" for issue in report.issues)
```

- [ ] **Step 2: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_quality.py tests/data/dao/test_alerts.py -v`

Expected: FAIL because quality components do not exist.

- [ ] **Step 3: Implement validation and issue models**

```python
@dataclass(frozen=True)
class DataIssue:
    issue_id: str
    dataset_id: str
    code: str
    severity: Literal["info", "warning", "critical"]
    message: str
    symbols: tuple[str, ...]
    affected_dates: tuple[str, ...]
    first_seen: datetime
    last_seen: datetime
    correlation_id: str
    resolved_at: datetime | None = None


@dataclass(frozen=True)
class ValidationReport:
    status: DataStatus
    coverage: float
    missing: tuple[str, ...]
    issues: tuple[DataIssue, ...]
```

Validate schema before values, then natural-key uniqueness, calendar coverage, null thresholds, ranges, discontinuities, and configured reconciliation tolerance. Persist issue fingerprints so repeated failures update one issue rather than flooding the UI.

- [ ] **Step 4: Add issue persistence schema**

```sql
CREATE TABLE IF NOT EXISTS data_issues (
    issue_id VARCHAR(64) PRIMARY KEY,
    fingerprint VARCHAR(128) NOT NULL UNIQUE,
    dataset_id VARCHAR(128) NOT NULL,
    code VARCHAR(64) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    payload_json JSON NOT NULL,
    first_seen DATETIME NOT NULL,
    last_seen DATETIME NOT NULL,
    acknowledged_by VARCHAR(128) NULL,
    acknowledged_at DATETIME NULL,
    resolved_at DATETIME NULL
);
```

- [ ] **Step 5: Run quality and alert tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_quality.py tests/data/dao/test_alerts.py -v`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add src/data/access/quality sql/unified_data_access_schema.sql tests/data/dao/test_quality.py tests/data/dao/test_alerts.py
git commit -m "feat(data): add quality contracts and alerts"
```

---

### Task 7: Add Immutable Analytical Snapshots

**Files:**
- Create: `src/data/access/storage/snapshots.py`
- Modify: `sql/unified_data_access_schema.sql`
- Test: `tests/data/dao/test_snapshots.py`

**Interfaces:**
- Produces: `SnapshotManifest`, `SnapshotStore.create`, `SnapshotStore.resolve`, and `SnapshotStore.read_history`.

- [ ] **Step 1: Write failing reproducibility tests**

```python
def sha256_frame(frame: pd.DataFrame) -> str:
    ordered = frame.sort_index().sort_index(axis=1)
    return hashlib.sha256(
        pd.util.hash_pandas_object(ordered, index=True).values.tobytes()
    ).hexdigest()


def test_same_snapshot_id_returns_identical_bytes(snapshot_store, canonical_version):
    manifest = snapshot_store.create(canonical_version)
    first = snapshot_store.read_history(manifest.snapshot_id, canonical_version.request)
    mutate_canonical_store_after_snapshot()
    second = snapshot_store.read_history(manifest.snapshot_id, canonical_version.request)
    pd.testing.assert_frame_equal(first, second)
    assert sha256_frame(first) == manifest.content_hash
```

- [ ] **Step 2: Verify the test fails**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_snapshots.py -v`

Expected: FAIL because snapshot storage does not exist.

- [ ] **Step 3: Implement immutable Parquet manifests and DuckDB reads**

```python
@dataclass(frozen=True)
class SnapshotManifest:
    snapshot_id: str
    dataset_id: str
    dataset_version: str
    contract_version: int
    path: Path
    content_hash: str
    created_at: datetime
    row_count: int
    minimum_datetime: datetime
    maximum_datetime: datetime
```

Store manifests in `dataset_snapshots`; write snapshots through a temporary file and atomic rename; verify the stored hash on every resolve. Use parameterized DuckDB `read_parquet(?)` queries for requested symbols and dates.

- [ ] **Step 4: Run snapshot tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_snapshots.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/storage/snapshots.py sql/unified_data_access_schema.sql tests/data/dao/test_snapshots.py
git commit -m "feat(data): add immutable analytical snapshots"
```

---

### Task 8: Implement the Query and Refresh Coordinator

**Files:**
- Create: `src/data/access/query.py`
- Test: `tests/data/dao/test_query_coordinator.py`
- Test: `tests/data/dao/test_query_faults.py`

**Interfaces:**
- Consumes: Registry, providers, stores, quality engine, alerts, snapshots, `HistoryRequest`.
- Produces: `QueryCoordinator.history(request) -> DataResult[pd.DataFrame]`.

- [ ] **Step 1: Write failing policy and fallback tests**

```python
def test_current_canonical_data_avoids_provider(coordinator, provider, current_version):
    result = coordinator.history(history_request())
    assert result.status is DataStatus.VALID
    provider.fetch_history.assert_not_called()


def test_provider_failure_returns_validated_stale_data_with_warning(coordinator, provider, stale_version):
    provider.fetch_history.side_effect = ProviderUnavailableError("terminal offline")
    result = coordinator.history(history_request(policy=AccessPolicy.INTERACTIVE))
    assert result.status is DataStatus.DEGRADED
    assert result.source == stale_version.source
    assert any(w.code == "PRIMARY_REFRESH_FAILED" for w in result.warnings)


def test_expired_fallback_is_unavailable(coordinator, provider, expired_version):
    provider.fetch_history.side_effect = ProviderUnavailableError("terminal offline")
    result = coordinator.history(history_request())
    assert result.status is DataStatus.UNAVAILABLE
    with pytest.raises(DataUnavailableError):
        result.require_usable()
```

- [ ] **Step 2: Write a failing single-flight test**

```python
def test_concurrent_requests_share_one_refresh(coordinator, provider):
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: coordinator.history(history_request()), range(8)))
    assert provider.fetch_history.call_count == 1
    assert all(result.status is DataStatus.VALID for result in results)
    assert all(result.data is not None for result in results)
```

- [ ] **Step 3: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_query_coordinator.py tests/data/dao/test_query_faults.py -v`

Expected: FAIL because the coordinator is absent.

- [ ] **Step 4: Implement bounded refresh and result policy**

Use one `Future[DataResult]` per normalized request key and remove it only after waiters obtain the completed future. Provider breakers are keyed by `(provider_name, operation)`; a failure for one ticker does not disable unrelated storage reads or providers. Apply provider priority from the dataset contract, persist every raw batch before normalization, validate before publication, and record every degraded/invalid/unavailable issue.

Internal canonical frames use long rows keyed by datetime, symbol, and field. Public history results use a DatetimeIndex; a single requested field yields symbol columns, while multiple fields yield `(symbol, field)` MultiIndex columns.

- [ ] **Step 5: Run coordinator and fault tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_query_coordinator.py tests/data/dao/test_query_faults.py -v`

Expected: PASS, including one provider call for eight concurrent requests.

- [ ] **Step 6: Commit**

```powershell
git add src/data/access/query.py tests/data/dao/test_query_coordinator.py tests/data/dao/test_query_faults.py
git commit -m "feat(data): coordinate validated refresh and fallback"
```

---

### Task 9: Expose the Lazy Unified DAO Facade

**Files:**
- Create: `src/data/access/facade.py`
- Create: `src/data/access/bootstrap.py`
- Modify: `src/data/access/__init__.py`
- Modify: `src/data/__init__.py`
- Test: `tests/data/dao/test_facade.py`
- Test: `tests/data/dao/test_import_safety.py`

**Interfaces:**
- Produces: the singleton exported as `src.data.dao`, `UnifiedDAO`, and the first complete `market` namespace. Later tasks add `admin`, `reference`, `datasets`, and `trading` before cutover.

- [ ] **Step 1: Write failing facade and lazy-import tests**

```python
def test_single_public_dao_exposes_market_namespace():
    from src.data import dao
    assert dao.market
    assert callable(dao.market.history)


def test_import_does_not_connect_to_provider_or_database(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", fail_if_called)
    importlib.reload(importlib.import_module("src.data"))
```

- [ ] **Step 2: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_facade.py tests/data/dao/test_import_safety.py -v`

Expected: FAIL because the facade is absent.

- [ ] **Step 3: Implement lazy dependency wiring**

```python
@dataclass(frozen=True)
class DAOComponents:
    query: QueryCoordinator


class UnifiedDAO:
    def __init__(self, factory: Callable[[], DAOComponents]):
        self._factory = factory
        self._components: DAOComponents | None = None
        self._lock = threading.Lock()

    def _get_components(self) -> DAOComponents:
        with self._lock:
            if self._components is None:
                self._components = self._factory()
            return self._components
```

Namespace methods delegate to internal services but never expose engines, sessions, connections, or providers. `src/data/__init__.py` constructs the lazy facade without filesystem, provider, or database I/O.

- [ ] **Step 4: Run facade tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_facade.py tests/data/dao/test_import_safety.py -v`

Expected: PASS and complete without network or database access.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/facade.py src/data/access/bootstrap.py src/data/access/__init__.py src/data/__init__.py tests/data/dao/test_facade.py tests/data/dao/test_import_safety.py
git commit -m "feat(data): expose unified DAO facade"
```

---

### Task 10: Add Data Hub Quality, Refresh, and Edit APIs

**Files:**
- Create: `src/data/access/admin.py`
- Modify: `src/data/access/facade.py`
- Modify: `src/dash_app/tabs/database_tab.py`
- Modify: `src/dash_app/tabs/data_ingestion_tab.py`
- Modify: `src/dash_app/layout.py`
- Create: `tests/data/dao/test_admin.py`
- Create: `tests/dashboard/test_data_quality_alerts.py`

**Interfaces:**
- Produces: `dao.admin.quality_report`, `refresh`, `browse`, `edit`, `acknowledge_issue`, and visible Dash alert components.

- [ ] **Step 1: Write failing admin edit and alert tests**

```python
KEY = {"symbol": "SPX Index", "trade_date": "2026-07-21", "field": "close_price"}


def test_manual_edit_creates_new_version_and_audit_record(admin, published_version):
    result = admin.edit(EditRequest(dataset_id="market.daily_prices", natural_key=KEY,
                                    changes={"close_price": 6337.5}, actor="pm@example.com",
                                    reason="Verified vendor correction"))
    assert result.previous_version == published_version.version_id
    assert result.new_version != result.previous_version
    assert result.audit_id


def test_degraded_result_renders_global_and_widget_warning(dash_app, degraded_result):
    global_alert, widget_alert = render_quality_alerts(degraded_result)
    assert "stale" in collect_text(global_alert).lower()
    assert "source" in collect_text(widget_alert).lower()
```

- [ ] **Step 2: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_admin.py tests/dashboard/test_data_quality_alerts.py -v`

Expected: FAIL because admin and shared alert rendering are absent.

- [ ] **Step 3: Implement audited correction records and shared UI warnings**

Add `data_corrections` and `refresh_jobs` tables to `sql/unified_data_access_schema.sql`. `admin.edit` validates the corrected canonical version before publishing it. Replace independent feed probes with DAO quality and refresh status. The global banner and affected widget both render source, as-of time, freshness, coverage, and missing ranges.

- [ ] **Step 4: Run admin and dashboard tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_admin.py tests/dashboard/test_data_quality_alerts.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/admin.py src/data/access/facade.py src/dash_app/tabs/database_tab.py src/dash_app/tabs/data_ingestion_tab.py src/dash_app/layout.py sql/unified_data_access_schema.sql tests/data/dao/test_admin.py tests/dashboard/test_data_quality_alerts.py
git commit -m "feat(data-hub): surface quality refresh and audited edits"
```

---

### Task 11: Migrate Market, Pricing, Risk, and Strategy Consumers

**Files:**
- Modify market/backtest callers: `src/backtest/c_ws.py`, `src/backtest/event_study_engine.py`, `src/backtest/gptbt.py`, `src/backtest/portfolio_backtester.py`
- Modify Dash tab callers: `src/dash_app/tabs/fxvol_tab.py`, `src/dash_app/tabs/macro_monitor_tab.py`, `src/dash_app/tabs/monte_carlo_tab.py`, `src/dash_app/tabs/quantamental_tab.py`, `src/dash_app/tabs/signal_radar_tab.py`, `src/dash_app/tabs/variable_workshop_tab.py`, `src/dash_app/tabs/vol_lab_tab.py`
- Modify remaining dashboard vendor callers: `src/dash_app/tabs/bond_issuance_tab.py`, `src/dash_app/tabs/equity_tab.py`, `src/dashboard/bond_issuance_tab.py`, `src/dashboard/equity_tab.py`, `src/dashboard/fxvol_tab.py`, `src/dashboard/macro_monitor_tab.py`, `src/dashboard/quantlib_tab.py`, `src/dashboard/pikachu.py`, `src/core/economic_calendar.py`
- Modify remaining legacy dashboard callers: `src/dashboard/engines/equity_engine.py`, `src/dashboard/monte_carlo_tab.py`, `src/dashboard/portfolio_tab.py`, `src/dashboard/quantamental_tab.py`, `src/dashboard/signal_radar_tab.py`, `src/dashboard/variable_workshop_tab.py`, `src/dashboard/vol_lab_tab.py`
- Modify Korea flows callers: `src/dashboard/korea_flows_tab.py`, `src/data/korea_flows/etf_swap_fetcher.py`
- Modify dashboard engine callers: `src/dashboard/engines/idea_engine.py`, `src/dashboard/engines/macro_monitor_engine.py`, `src/dashboard/engines/portfolio_engine.py`, `src/dashboard/engines/quantlib_dash_engine.py`, `src/dashboard/engines/relative_value_engine.py`, `src/dashboard/engines/trade_expression_engine.py`
- Modify pricing callers: `src/pricing/bfix_engine.py`, `src/pricing/bond_rv.py`, `src/pricing/c_vari.py`, `src/pricing/commodity_spreads.py`, `src/pricing/futures_curve.py`, `src/pricing/fx_carry_data.py`, `src/pricing/inflation_engine.py`, `src/pricing/option_strategy_builder.py`, `src/pricing/options_scanner.py`, `src/pricing/precious_metals.py`, `src/pricing/ql_opt.py`, `src/pricing/ql_rates.py`, `src/pricing/swap_pricer.py`, `src/pricing/variance_swap.py`
- Modify risk callers: `src/risk/cta_momentum_engine.py`, `src/risk/equity_vol_surface.py`, `src/risk/fx_analytics_engine.py`, `src/risk/market_driver_engine.py`, `src/risk/positioning_engine.py`, `src/risk/vol_analyzer.py`
- Modify additional risk/strategy callers: `src/risk/taylor_rule_engine.py`, `src/strategies/CBBC.py`, `src/strategies/macro_bt.py`
- Modify strategy callers: `src/strategies/backtest_adapters.py`, `src/strategies/CBBC_plt1.py`, `src/strategies/CBBC_sql.py`, `src/strategies/central_bank_nlp.py`, `src/strategies/China_routine.py`, `src/strategies/event_playbook.py`, `src/strategies/financial_data.py`, `src/strategies/fwdscanner.py`, `src/strategies/implementations/carry.py`, `src/strategies/implementations/demark_signal.py`, `src/strategies/rate_decision.py`, `src/strategies/Warrant_sql.py`
- Modify ingestion/diagnostic callers: `src/data/check_hsi_options.py`, `src/data/check_options_prices.py`, `src/data/check_vol_tickers.py`, `src/data/discover_cbbc.py`, `src/data/etf_flows.py`, `src/data/example_bql_upsert.py`, `src/data/fetch_hist_data.py`, `src/data/final_option_check.py`, `src/data/find_sofr_tickers.py`, `src/data/fed_scraper.py`, `src/data/fx_basket.py`, `src/data/macro_data_fetcher.py`, `src/data/Multi_dm.py`
- Modify model/example callers: `src/models/kronos/examples/get_akshare_date_2024-2025_x.py`, `src/models/kronos/examples/get_date_new.py`, `src/models/kronos/examples/prediction_cn_markets_day.py`, `src/models/kronos/examples/prediction_new.py`, `src/models/kronos/examples/prediction_new_GUI.py`
- Modify vision callers: `src/vision_quant/scorer.py`, `src/vision_quant/utils.py`
- Create: `tests/data/dao/test_market_consumer_migration.py`
- Modify: `tests/pricing/test_commodity_pricing.py`, `tests/pricing/test_fx_carry_data.py`, `tests/pricing/test_options_scanner.py`, `tests/pricing/test_ql_opt_exotics.py`, `tests/pricing/test_ql_rates.py`
- Modify: `tests/risk/test_cta_momentum_engine.py`, `tests/risk/test_fx_analytics_engine.py`, `tests/risk/test_vol_analyzer.py`
- Modify: `tests/strategies/test_event_playbook.py`, `tests/strategies/test_fwdscanner.py`
- Modify: `tests/backtest/test_event_study.py`, `tests/backtest/test_portfolio_backtester.py`, `tests/backtest/test_workflows.py`
- Modify: `tests/dashboard/test_dash_fxvol_options.py`, `tests/dashboard/test_macro.py`, `tests/dashboard/test_portfolio_engine.py`, `tests/dashboard/test_dash_quantlib_migration.py`

**Interfaces:**
- Consumes: `dao.market.history`, `DataResult.require_usable`, and `AccessPolicy`.
- Produces: consumers with no direct market loader/provider access.

- [ ] **Step 1: Add an initial migration test for a representative engine in each domain**

```python
@pytest.mark.parametrize("path", MARKET_CONSUMER_PATHS)
def test_consumer_imports_only_public_data_entrypoint(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    assert not (imported & FORBIDDEN_DATA_MODULES)
    assert "src.data" in imported
```

Define `MARKET_CONSUMER_PATHS` from the exact source paths in this task and `FORBIDDEN_DATA_MODULES` as the legacy loaders, `src.core.api_bloomberg`, provider packages, SQLAlchemy, and database-pool modules.

- [ ] **Step 2: Verify the tests fail for legacy consumers**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_market_consumer_migration.py -v`

Expected: FAIL for modules still importing legacy loaders or providers.

- [ ] **Step 3: Migrate consumers domain by domain**

Replace direct access with the public facade only:

```python
from src.data import dao

result = dao.market.history(
    symbols=tuple(tickers),
    start=start_date,
    end=end_date,
    fields=("close_price",),
    policy="ANALYSIS",
)
prices = result.require_usable()
```

Engines accept a DAO dependency in constructors where tests require isolation. Do not reproduce fallback or caching logic in consumers. Preserve warnings in the engine result so Dash callbacks can render them.

- [ ] **Step 4: Run each domain suite after its migration**

Run:

```powershell
\.venv312\Scripts\python.exe -m pytest tests/pricing -q
\.venv312\Scripts\python.exe -m pytest tests/risk -q
\.venv312\Scripts\python.exe -m pytest tests/strategies -q
\.venv312\Scripts\python.exe -m pytest tests/backtest -q
\.venv312\Scripts\python.exe -m pytest tests/dashboard -q
```

Expected: Each suite passes before moving to the next domain.

- [ ] **Step 5: Commit each migrated domain separately**

```powershell
git add src/pricing/bfix_engine.py src/pricing/bond_rv.py src/pricing/c_vari.py src/pricing/commodity_spreads.py src/pricing/futures_curve.py src/pricing/fx_carry_data.py src/pricing/inflation_engine.py src/pricing/option_strategy_builder.py src/pricing/options_scanner.py src/pricing/precious_metals.py src/pricing/ql_opt.py src/pricing/ql_rates.py src/pricing/swap_pricer.py src/pricing/variance_swap.py tests/pricing/test_commodity_pricing.py tests/pricing/test_fx_carry_data.py tests/pricing/test_options_scanner.py tests/pricing/test_ql_opt_exotics.py tests/pricing/test_ql_rates.py
git commit -m "refactor(pricing): use unified data access"
git add src/risk/cta_momentum_engine.py src/risk/equity_vol_surface.py src/risk/fx_analytics_engine.py src/risk/market_driver_engine.py src/risk/positioning_engine.py src/risk/taylor_rule_engine.py src/risk/vol_analyzer.py tests/risk/test_cta_momentum_engine.py tests/risk/test_fx_analytics_engine.py tests/risk/test_vol_analyzer.py
git commit -m "refactor(risk): use unified data access"
git add src/strategies/backtest_adapters.py src/strategies/CBBC.py src/strategies/CBBC_plt1.py src/strategies/CBBC_sql.py src/strategies/central_bank_nlp.py src/strategies/China_routine.py src/strategies/event_playbook.py src/strategies/financial_data.py src/strategies/fwdscanner.py src/strategies/implementations/carry.py src/strategies/implementations/demark_signal.py src/strategies/macro_bt.py src/strategies/rate_decision.py src/strategies/Warrant_sql.py tests/strategies/test_event_playbook.py tests/strategies/test_fwdscanner.py
git commit -m "refactor(strategies): use unified data access"
git add src/backtest/c_ws.py src/backtest/event_study_engine.py src/backtest/gptbt.py src/backtest/portfolio_backtester.py src/dashboard/engines/idea_engine.py src/dashboard/engines/macro_monitor_engine.py src/dashboard/engines/portfolio_engine.py src/dashboard/engines/quantlib_dash_engine.py src/dashboard/engines/relative_value_engine.py src/dashboard/engines/trade_expression_engine.py
git add src/dash_app/tabs/fxvol_tab.py src/dash_app/tabs/macro_monitor_tab.py src/dash_app/tabs/monte_carlo_tab.py src/dash_app/tabs/quantamental_tab.py src/dash_app/tabs/signal_radar_tab.py src/dash_app/tabs/variable_workshop_tab.py src/dash_app/tabs/vol_lab_tab.py tests/backtest/test_event_study.py tests/backtest/test_portfolio_backtester.py tests/backtest/test_workflows.py tests/dashboard/test_dash_fxvol_options.py tests/dashboard/test_macro.py tests/dashboard/test_portfolio_engine.py tests/dashboard/test_dash_quantlib_migration.py tests/data/dao/test_market_consumer_migration.py
git commit -m "refactor(dashboard): use unified data access"
git add src/core/economic_calendar.py src/dash_app/tabs/bond_issuance_tab.py src/dash_app/tabs/equity_tab.py src/dashboard/bond_issuance_tab.py src/dashboard/equity_tab.py src/dashboard/fxvol_tab.py src/dashboard/macro_monitor_tab.py src/dashboard/quantlib_tab.py src/dashboard/pikachu.py
git add src/dashboard/engines/equity_engine.py src/dashboard/monte_carlo_tab.py src/dashboard/portfolio_tab.py src/dashboard/quantamental_tab.py src/dashboard/signal_radar_tab.py src/dashboard/variable_workshop_tab.py src/dashboard/vol_lab_tab.py
git add src/dashboard/korea_flows_tab.py src/data/korea_flows/etf_swap_fetcher.py
git add src/data/check_hsi_options.py src/data/check_options_prices.py src/data/check_vol_tickers.py src/data/discover_cbbc.py src/data/etf_flows.py src/data/example_bql_upsert.py src/data/fetch_hist_data.py src/data/final_option_check.py src/data/find_sofr_tickers.py src/data/fed_scraper.py src/data/fx_basket.py src/data/macro_data_fetcher.py src/data/Multi_dm.py
git add src/models/kronos/examples/get_akshare_date_2024-2025_x.py src/models/kronos/examples/get_date_new.py src/models/kronos/examples/prediction_cn_markets_day.py src/models/kronos/examples/prediction_new.py src/models/kronos/examples/prediction_new_GUI.py src/vision_quant/scorer.py src/vision_quant/utils.py
git commit -m "refactor(data): route remaining vendor reads through unified access"
```

---

### Task 12: Split and Migrate Stored Analytics, Trading, and Administration Data

**Files:**
- Create: `src/data/access/reference.py`
- Create: `src/data/access/datasets.py`
- Create: `src/data/access/trading.py`
- Modify: `src/data/access/admin.py`
- Modify: `src/data/access/facade.py`
- Modify: `src/dash_app/tabs/backtest_tab.py`, `src/dash_app/tabs/commodity_tab.py`, `src/dash_app/tabs/data_analysis_tab.py`, `src/dash_app/tabs/data_ingestion_tab.py`, `src/dash_app/tabs/database_tab.py`, `src/dash_app/tabs/equity_tab.py`, `src/dash_app/tabs/kronos_tab.py`, `src/dash_app/tabs/obsidian_tab.py`, `src/dash_app/tabs/trade_scanner_tab.py`
- Modify: `src/dashboard/backtest_tab.py`, `src/dashboard/curve_cache_manager.py`, `src/dashboard/engines/curve_browser_engine.py`, `src/dashboard/trade_scanner_tab.py`, `src/dashboard/utils.py`
- Modify additional backtest/core persistence callers: `src/backtest/hsi_morning_momentum.py`, `src/backtest/ql_curve_cache.py`, `src/core/alert_engine.py`, `src/core/llm_tools.py`, `src/core/oms.py`
- Modify additional dashboard persistence callers: `src/dashboard/curve_hub_commodity_adapter.py`, `src/dashboard/curve_hub_fx_forwards_adapter.py`, `src/dashboard/engines/cfets_engine.py`, `src/dashboard/engines/demark_engine.py`, `src/dashboard/engines/fx_carry_engine.py`, `src/dashboard/kronos_tab.py`, `src/dashboard/pikachu.py`
- Modify additional pricing persistence callers: `src/pricing/ir_curves.py`, `src/pricing/mc_forecast.py`, `src/pricing/swaption_pricer.py`
- Modify additional risk persistence callers: `src/risk/cb_policy_monitor.py`, `src/risk/cip_basis_monitor.py`, `src/risk/commodity_dislocation_monitor.py`, `src/risk/crowded_trade_monitor.py`, `src/risk/cycle_regime_clock.py`, `src/risk/funding_stress_composite.py`, `src/risk/fx_marfa_pca_screener.py`, `src/risk/global_liquidity_monitor.py`, `src/risk/gold_lppls_monitor.py`, `src/risk/macro_surprise_monitor.py`, `src/risk/regime_detector.py`, `src/risk/regional_regime_detector.py`, `src/risk/vol_carry_analyzer.py`
- Modify additional strategy persistence callers: `src/strategies/em_equity_screen.py`, `src/strategies/macro_runner.py`, `src/strategies/rates_fx_signals.py`, `src/strategies/seasonality_scanner.py`
- Modify remaining signal/risk store callers: `src/dashboard/vision_quant_tab.py`, `tests/test_refactoring_worker2.py`, `tests/strategies/test_rates_fx_signals.py`
- Modify legacy computation modules to receive data through `dao`: `src/data/s_data_analysis.py`, `src/data/s_data_plot.py`, `src/data/s_data_prep.py`
- Extract and delete at cutover: `src/data/macro_storage.py`, `src/risk/riskv_db.py`, `src/strategies/signal_db.py`, `src/data/s_sql.py`
- Move and modify: `src/data/precompute_dashboard.py` -> `src/dashboard/precompute_dashboard.py`
- Modify: `src/strategies/routine.py`
- Test: `tests/data/dao/test_dataset_repository.py`
- Test: `tests/data/dao/test_trading_repository.py`
- Test: `tests/data/dao/test_final_facade_namespaces.py`
- Modify: `tests/data/test_refactoring_worker1.py`, `tests/dashboard/test_dashboard_data.py`, `tests/strategies/test_rates_fx_signals.py`, `tests/test_non_blocking_callbacks.py`, `tests/test_refactoring_worker2.py`, `tests/test_sql_parameterization_audit.py`, `tests/test_sync_swap_tickers.py`

**Interfaces:**
- Produces: `dao.reference.instruments/calendar`, `dao.datasets.load`, typed carry/signal/risk dataset queries, `dao.trading.signals`, `positions`, and trade mutations; expands admin metadata browsing without exposing `_engine()`.

- [ ] **Step 1: Write failing repository tests for existing DAO behavior**

```python
def test_latest_carry_is_loaded_through_dataset_namespace(dao, seeded_store):
    result = dao.datasets.load(DatasetRequest("analytics.fx_carry.latest"))
    frame = result.require_usable()
    assert set(["pair", "analysis_date", "carry_bps", "carry_zscore"]).issubset(frame.columns)


def test_admin_browse_never_exposes_engine(dao):
    assert not hasattr(dao.admin, "_engine")
    result = dao.admin.browse(TableBrowseRequest(database="pikachu_v2", table="daily_prices", limit=5))
    assert result.require_usable().shape[0] <= 5


def test_final_facade_exposes_every_approved_namespace():
    from src.data import dao
    assert all(hasattr(dao, name) for name in (
        "market", "reference", "datasets", "trading", "admin"
    ))
```

- [ ] **Step 2: Verify the tests fail**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_dataset_repository.py tests/data/dao/test_trading_repository.py tests/data/dao/test_final_facade_namespaces.py -v`

Expected: FAIL because the namespaces are incomplete.

- [ ] **Step 3: Move current DAO SQL behind focused namespaces**

Move carry, signal-log, active-trade, risk, and stored-analysis queries into `datasets.py` or `trading.py`. Extract `macro_storage.py` into dataset repositories, `riskv_db.py` into reference/dataset repositories, `signal_db.py` into the trading repository, and the legitimate writes in `s_sql.py` into typed admin refresh/publish operations. Keep database catalog, table information, bounded raw browsing, health, refresh, correction, and issue acknowledgement in `admin.py`. Replace `CurveBrowserEngine` and other `get_dashboard_dao()._engine()` calls with typed dataset queries. Move the dashboard precompute job out of `src.data`; it may calculate derived views in `src.dashboard`, but all reads and persisted derived-dataset writes go through the public DAO. Update `src/strategies/routine.py` to invoke the moved job. The old storage modules remain read-only and unimported after this step, ready for deletion in Task 15.

- [ ] **Step 4: Migrate all `get_dashboard_dao()` callers and run focused tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_dataset_repository.py tests/data/dao/test_trading_repository.py tests/data/dao/test_final_facade_namespaces.py tests/dashboard/test_routes_data.py -v`

Expected: PASS and `rg -n "get_dashboard_dao|\._engine\(\)" src --glob "*.py"` returns no application call sites.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/reference.py src/data/access/datasets.py src/data/access/trading.py src/data/access/admin.py src/data/access/facade.py tests/data/dao/test_dataset_repository.py tests/data/dao/test_trading_repository.py tests/data/dao/test_final_facade_namespaces.py
git commit -m "feat(data): add reference dataset and trading namespaces"
git add src/dash_app/tabs/backtest_tab.py src/dash_app/tabs/commodity_tab.py src/dash_app/tabs/data_analysis_tab.py src/dash_app/tabs/data_ingestion_tab.py src/dash_app/tabs/database_tab.py src/dash_app/tabs/equity_tab.py src/dash_app/tabs/kronos_tab.py src/dash_app/tabs/obsidian_tab.py src/dash_app/tabs/trade_scanner_tab.py
git add src/dashboard/backtest_tab.py src/dashboard/curve_cache_manager.py src/dashboard/curve_hub_commodity_adapter.py src/dashboard/curve_hub_fx_forwards_adapter.py src/dashboard/engines/cfets_engine.py src/dashboard/engines/curve_browser_engine.py src/dashboard/engines/demark_engine.py src/dashboard/engines/fx_carry_engine.py src/dashboard/kronos_tab.py src/dashboard/pikachu.py src/dashboard/trade_scanner_tab.py src/dashboard/utils.py src/dashboard/vision_quant_tab.py tests/dashboard/test_dashboard_data.py
git commit -m "refactor(dashboard): remove direct persistence access"
git add src/backtest/hsi_morning_momentum.py src/backtest/ql_curve_cache.py src/core/alert_engine.py src/core/llm_tools.py src/core/oms.py src/pricing/ir_curves.py src/pricing/mc_forecast.py src/pricing/swaption_pricer.py
git add src/risk/cb_policy_monitor.py src/risk/cip_basis_monitor.py src/risk/commodity_dislocation_monitor.py src/risk/crowded_trade_monitor.py src/risk/cycle_regime_clock.py src/risk/funding_stress_composite.py src/risk/fx_marfa_pca_screener.py src/risk/global_liquidity_monitor.py src/risk/gold_lppls_monitor.py src/risk/macro_surprise_monitor.py src/risk/regime_detector.py src/risk/regional_regime_detector.py src/risk/vol_carry_analyzer.py
git add src/strategies/em_equity_screen.py src/strategies/macro_runner.py src/strategies/rates_fx_signals.py src/strategies/seasonality_scanner.py tests/strategies/test_rates_fx_signals.py tests/test_non_blocking_callbacks.py tests/test_refactoring_worker2.py tests/test_sql_parameterization_audit.py tests/test_sync_swap_tickers.py tests/data/test_refactoring_worker1.py
git commit -m "refactor(data): route persisted domain data through DAO"
git add src/data/s_data_analysis.py src/data/s_data_plot.py src/data/s_data_prep.py src/data/precompute_dashboard.py src/dashboard/precompute_dashboard.py src/strategies/routine.py
git commit -m "refactor(data): isolate computation and precompute jobs"
```

---

### Task 13: Pin Backtests and Formal Analyses to Snapshots

**Files:**
- Create: `src/data/access/context.py`
- Modify: `src/backtest/c_ws.py`
- Modify: `src/backtest/portfolio_backtester.py`
- Modify: `src/backtest/event_study_engine.py`
- Modify: `src/dashboard/engines/idea_engine.py`, `src/dashboard/engines/macro_monitor_engine.py`, `src/dashboard/engines/portfolio_engine.py`, `src/dashboard/engines/quantlib_dash_engine.py`, `src/dashboard/engines/relative_value_engine.py`, `src/dashboard/engines/trade_expression_engine.py`
- Create: `tests/backtest/test_data_snapshot_reproducibility.py`

**Interfaces:**
- Produces: `DataAccessContext`, `dao.snapshot_context`, and recorded snapshot IDs in backtest/analysis outputs.

- [ ] **Step 1: Write a failing reproducibility test**

```python
def test_market_read_reuses_pinned_snapshot(dao, history_kwargs):
    with dao.snapshot_context() as context:
        first = dao.market.history(**history_kwargs, data_context=context).require_usable()
        snapshot_ids = dict(context.snapshot_ids)
    mutate_canonical_prices()
    pinned = DataAccessContext.pinned(snapshot_ids)
    second = dao.market.history(**history_kwargs, data_context=pinned).require_usable()
    pd.testing.assert_frame_equal(first, second)
    assert dict(pinned.snapshot_ids) == snapshot_ids


def test_backtest_records_snapshot_ids(backtester, data_context):
    backtester.run_backtest(data_context=data_context)
    assert backtester.data_snapshot_ids == dict(data_context.snapshot_ids)


def test_backtest_never_selects_version_available_after_cutoff(dao, history_kwargs):
    context = DataAccessContext(policy=AccessPolicy.BACKTEST,
                                knowledge_cutoff=datetime(2026, 7, 21, tzinfo=UTC))
    result = dao.market.history(**history_kwargs, data_context=context)
    assert all(line.available_at <= context.knowledge_cutoff for line in result.lineage)
```

- [ ] **Step 2: Verify the test fails**

Run: `\.venv312\Scripts\python.exe -m pytest tests/backtest/test_data_snapshot_reproducibility.py -v`

Expected: FAIL because backtests do not record or reuse snapshots.

- [ ] **Step 3: Implement snapshot context propagation**

```python
@dataclass
class DataAccessContext:
    policy: AccessPolicy = AccessPolicy.BACKTEST
    knowledge_cutoff: datetime | None = None
    requested_snapshots: dict[str, str] = field(default_factory=dict)
    resolved_snapshots: dict[str, str] = field(default_factory=dict)

    @property
    def snapshot_ids(self) -> Mapping[str, str]:
        return MappingProxyType(self.resolved_snapshots)

    @classmethod
    def pinned(cls, snapshot_ids: Mapping[str, str]) -> "DataAccessContext":
        return cls(requested_snapshots=dict(snapshot_ids))
```

Every DAO read inside a backtest resolves or reuses the context's dataset snapshot. Snapshot resolution may select only canonical versions whose `available_at` is at or before `knowledge_cutoff`; this is the point-in-time guard against revisions and look-ahead bias. Add a `data_context` keyword to the listed backtest/analysis entry points, persist the final snapshot map as `data_snapshot_ids` in their existing result object or result dictionary, and display it in tearsheet metadata.

- [ ] **Step 4: Run backtest reproducibility and regression suites**

Run: `\.venv312\Scripts\python.exe -m pytest tests/backtest/test_data_snapshot_reproducibility.py tests/backtest -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/context.py src/backtest/c_ws.py src/backtest/portfolio_backtester.py src/backtest/event_study_engine.py src/dashboard/engines/idea_engine.py src/dashboard/engines/macro_monitor_engine.py src/dashboard/engines/portfolio_engine.py src/dashboard/engines/quantlib_dash_engine.py src/dashboard/engines/relative_value_engine.py src/dashboard/engines/trade_expression_engine.py tests/backtest/test_data_snapshot_reproducibility.py
git commit -m "feat(backtest): pin immutable data snapshots"
```

---

### Task 14: Add Shadow Parity and Architectural Enforcement

**Files:**
- Create: `src/data/access/parity.py`
- Create: `tests/data/dao/test_parity.py`
- Create: `tests/data/dao/test_architecture_boundaries.py`
- Create: `scripts/compare_data_access_paths.py`

**Interfaces:**
- Produces: `ParityReport`, deterministic legacy-versus-DAO comparison, and repository-wide forbidden-import enforcement.

- [ ] **Step 1: Write failing parity and architecture tests**

```python
def test_parity_report_detects_value_and_coverage_drift():
    report = compare_frames(legacy_frame(), unified_frame_with_one_difference(), tolerance_bps=5.0)
    assert not report.passed
    assert report.value_mismatches == 1
    assert report.coverage_delta != 0.0


def test_no_forbidden_data_access_imports():
    violations = scan_imports(Path("src"), allowed_roots={
        Path("src/data/access/providers"), Path("src/data/access/storage")
    })
    assert violations == []
```

- [ ] **Step 2: Verify architecture tests identify current violations**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_parity.py tests/data/dao/test_architecture_boundaries.py -v`

Expected: Parity unit tests fail before implementation; the architecture test reports remaining direct `sqlalchemy`, Bloomberg, Wind, `data_loader`, `s_data_load`, and `s_data_hub` imports.

- [ ] **Step 3: Implement deterministic comparison and AST import scanning**

`ParityReport` compares row count, requested-date coverage, normalized columns, timezone, duplicates, nulls, source, and values using dataset-specific tolerances. The architecture scanner parses imports with `ast` rather than text matching so comments and strings do not create false positives. It forbids SQLAlchemy/database drivers outside `src/data/access/storage`, financial-vendor SDKs and financial HTTP clients outside `src/data/access/providers`, legacy data modules everywhere, and imports of `src.data.access` by application code. Explicitly exempt non-financial network clients in `src/core/llm_providers.py` and `src/core/hybrid_rag.py`; those are service integrations, not investment data sources.

- [ ] **Step 4: Run shadow comparison against sanitized representative datasets**

Run: `\.venv312\Scripts\python.exe scripts/compare_data_access_paths.py --fixtures tests/data/dao/fixtures --output outputs/data_access_parity.json`

Expected: Exit 0 only when every configured dataset meets coverage and value tolerances; the JSON report records both paths, contract versions, and mismatch counts.

- [ ] **Step 5: Commit**

```powershell
git add src/data/access/parity.py tests/data/dao/test_parity.py tests/data/dao/test_architecture_boundaries.py scripts/compare_data_access_paths.py
git commit -m "test(data): enforce parity and architecture boundaries"
```

---

### Task 15: Delete Legacy Implementations and Duplicate Infrastructure

**Files:**
- Delete: `src/data/data_loader.py`
- Delete: `src/data/s_data_load.py`
- Delete: `src/data/s_data_hub.py`
- Delete: `src/core/dao.py.bak`
- Delete: `src/core/dao.py`
- Delete: `src/core/api_bloomberg.py`
- Delete: `src/core/db_pool.py`
- Delete: `src/data/cache_manager.py`
- Delete: `src/data/parquet_manager.py`
- Delete: `src/data/coverage_registry.py`
- Delete: `src/data/windpy_wrapper.py`
- Delete: `src/data/windpy_worker.py`
- Delete: `src/data/macro_storage.py`
- Delete: `src/data/s_sql.py`
- Delete: `src/risk/riskv_db.py`
- Delete: `src/strategies/signal_db.py`
- Delete: `tests/data/test_coverage_registry.py`
- Modify: `pikachu_dash.py`
- Modify: `src/dash_app/layout.py`
- Modify: `docs/ARCHITECTURE.md`
- Test: `tests/data/dao/test_architecture_boundaries.py`

**Interfaces:**
- Consumes: all completed DAO namespaces and migrated consumers.
- Produces: one public data-access path and one health/alert implementation.

- [ ] **Step 1: Prove there are no remaining callers**

Run:

```powershell
rg -n "data_loader|s_data_load|s_data_hub|get_dashboard_dao|api_bloomberg|windpy_wrapper|macro_storage|riskv_db|signal_db|s_sql|db_pool|WindPy|from sqlalchemy|import sqlalchemy" src --glob "*.py"
```

Expected: Matches exist only inside approved `src/data/access/providers/` and `src/data/access/storage/` paths, plus migration comments scheduled for removal in this task.

- [ ] **Step 2: Delete legacy modules and duplicate health/cache code**

Use `apply_patch` deletions after resolving the exact tracked paths. Remove Streamlit cache coupling from the Dash entry point. Replace both `pikachu_dash.py` and old DataHub feed probes with `dao.admin.quality_report()` and `dao.admin.refresh_status()`.

- [ ] **Step 3: Update architecture documentation**

Document the final flow:

```text
providers -> immutable raw -> validation -> canonical MariaDB
          -> versioned snapshots -> Unified DAO -> engines/tabs/backtests
```

Reserve “Data Hub” for the dashboard feature and link to the design specification.

- [ ] **Step 4: Run boundary and import tests**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao/test_architecture_boundaries.py tests/data/dao/test_import_safety.py -v`

Expected: PASS with zero legacy or forbidden imports.

- [ ] **Step 5: Commit**

```powershell
git add -A src/data/data_loader.py src/data/s_data_load.py src/data/s_data_hub.py src/data/cache_manager.py src/data/parquet_manager.py src/data/coverage_registry.py src/data/windpy_wrapper.py src/data/windpy_worker.py src/data/macro_storage.py src/data/s_sql.py src/core/dao.py src/core/dao.py.bak src/core/api_bloomberg.py src/core/db_pool.py src/risk/riskv_db.py src/strategies/signal_db.py
git add pikachu_dash.py src/dash_app/layout.py docs/ARCHITECTURE.md tests/data/dao/test_architecture_boundaries.py tests/data/dao/test_import_safety.py tests/data/test_coverage_registry.py
git commit -m "refactor(data): remove legacy data access paths"
```

---

### Task 16: Final Migration, Reliability, and UI Verification

**Files:**
- Modify: `src/data/s_data_analysis.py`
- Modify: `src/pricing/c_vari.py`
- Modify: `scripts/force_bind.py`
- Modify: `scripts/populate_ir_fx.py`
- Record: `outputs/data_access_parity.json` as a generated, ignored artifact rather than committing it.

If verification exposes another defect, return to the task that owns that exact file, add the path and a failing test there, then rerun this task; do not make unplanned catch-all edits here.

**Interfaces:**
- Verifies every interface and acceptance criterion from the design specification.

- [ ] **Step 1: Apply the additive database migration in an isolated test database**

Run: `\.venv312\Scripts\python.exe sql/run_unified_data_access_migration.py --database-url-env UNIFIED_DATA_TEST_URL --check-idempotent`

Expected: Exit 0 after applying the schema twice inside the runner; table/column counts are unchanged on the second pass and no data is removed.

- [ ] **Step 2: Compile every Python source and fail on warnings**

Run: `U:\PythonN\.venv312\Scripts\python.exe -W error -m pytest tests/architecture/test_python_sources_compile.py -v`

Expected initially: FAIL on any remaining invalid escape sequence. Convert only the affected regex/path literals to raw strings, rerun, and require exit 0 with no syntax errors or warnings.

- [ ] **Step 3: Run focused DAO and architecture verification**

Run: `\.venv312\Scripts\python.exe -m pytest tests/data/dao -q`

Expected: All DAO, quality, snapshot, parity, fault, import-safety, and architecture tests pass.

- [ ] **Step 4: Run the complete regression suite**

Run: `\.venv312\Scripts\python.exe -m pytest -q`

Expected: Exit 0 with zero failures, errors, or collection timeouts.

- [ ] **Step 5: Run type checking and diff hygiene**

Run:

```powershell
\.venv312\Scripts\python.exe -m pyright
git diff --check
git diff --cached --check
git status --short
```

Expected: Pyright reports no new DAO errors; diff check is clean; status contains no generated raw, cache, snapshot, or parity artifacts.

- [ ] **Step 6: Execute critical dashboard acceptance checks**

Verify programmatically and through the existing Dash runtime harness:

- fresh data renders without warning;
- stale fallback renders both global and widget warnings;
- missing required data blocks the affected analysis;
- Data Hub shows issue lineage and refresh state;
- manual correction produces a new version and audit record;
- a backtest tearsheet shows pinned snapshot IDs;
- provider outage does not block unrelated canonical reads.

Run: `\.venv312\Scripts\python.exe -m pytest tests/dashboard/test_data_quality_alerts.py tests/dashboard/test_pikachu_dash_runtime.py tests/backtest/test_data_snapshot_reproducibility.py -v`

Expected: PASS.

- [ ] **Step 7: Verify deletion and single-entry requirements**

Run:

```powershell
Test-Path src/data/data_loader.py
Test-Path src/data/s_data_load.py
Test-Path src/data/s_data_hub.py
rg -n "from src\.data import dao" src --glob "*.py"
```

Expected: All three `Test-Path` commands print `False`; application consumers import the unified `dao`.

- [ ] **Step 8: Commit warning repairs, if the RED run required them**

```powershell
git add src/data/s_data_analysis.py src/pricing/c_vari.py scripts/force_bind.py scripts/populate_ir_fx.py
git commit -m "fix: make Python compilation warning-clean"
```

Skip this commit if earlier migrations already removed every warning. If verification exposes any other defect, return to its owning task, add a failing regression test, implement the fix, review it, and rerun Task 16.

---

## Execution Checkpoints

- **Checkpoint A — Foundation:** Tasks 1–3 reviewed before provider or storage extraction.
- **Checkpoint B — Vertical slice:** Tasks 4–9 demonstrate complete market-history retrieval with quality status and no import-time I/O.
- **Checkpoint C — User workflow:** Task 10 demonstrates Data Hub alerts, refresh, and audited correction.
- **Checkpoint D — Migration:** Tasks 11–14 prove domain migration, snapshot reproducibility, and shadow parity.
- **Checkpoint E — Clean cutover:** Tasks 15–16 delete legacy code and satisfy all repository-wide gates.

The branch must not merge at an intermediate checkpoint because the approved design requires a clean final architecture with no compatibility shims.

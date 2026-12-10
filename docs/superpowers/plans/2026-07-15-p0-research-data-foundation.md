# P0 Research Data Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Pikachu research outputs source-aware, point-in-time correct, quality-gated, persisted, reproducible, and approval-controlled before they enter Planning.

**Architecture:** Add typed request/result and run-context contracts around the existing four-tier DataHub rather than rewriting it. Persist registries, research lineage, validation, evidence, approvals, and handoffs in `pikachu_v2`; migrate the AI Command Center and the approved CFETS Methodology A workflow as the first consumers.

**Tech Stack:** Python 3.12, dataclasses, pandas, SQLAlchemy 2-style statements, MariaDB 10.6+, Streamlit, LangGraph, pytest, zoneinfo, Windows PowerShell, `antig` conda environment.

## Global Constraints

- Use `C:\Users\carso\anaconda3\envs\antig\python.exe` for Python and pytest.
- Store all new persistent records in the existing `pikachu_v2` MariaDB database.
- Use MariaDB-compatible `DATETIME(6)` for new timestamp columns; do not add `TIMESTAMPTZ`.
- Preserve `DataHub.get(...) -> DataFrame | None` and `DataHub.get_bulk(...) -> dict[str, DataFrame]` for legacy callers.
- A cache is a transport layer and must retain the original provider attribution.
- Missing required market data remains missing; never substitute zero.
- USDCNH, NDF, previous close, interpolation, or synthetic values are proxies unless the requested semantics explicitly match.
- `as_of` and `market_cutoff` timestamps must be timezone-aware.
- Completed run parameters, input fingerprints, validation results, and artifacts are append-only.
- `INVALID` blocks analysis publication, approval, and Planning handoff.
- `WARNING` requires explicit human acknowledgement before Planning handoff.
- No autonomous process may approve itself or execute a trade.
- Preserve unrelated working-tree changes. Before every commit, inspect `git diff --cached --name-only` and commit only task-owned files.

---

## File Structure

- `src/core/research_context.py`: run identity, timing boundary, actor, code version, and deterministic JSON/fingerprinting helpers.
- `src/data/market_data_contracts.py`: canonical request, observation, provenance, result, fallback policy, and provider capability types.
- `src/data/provider_registry.py`: explicit provider adapter/capability registration and health snapshots.
- `src/data/instrument_registry.py`: effective-dated canonical-to-provider instrument mapping.
- `src/data/market_registry_repository.py`: durable provider, capability, instrument, and effective-dated mapping reads/upserts.
- `src/data/market_data_service.py`: compatibility facade over the existing DataHub with normalization, provenance, validation, and optional lineage persistence.
- `src/data/research_repository.py`: transactional research-run, input, step, evidence, artifact, validation, approval, and handoff persistence.
- `src/validation/market_data_quality.py`: common deterministic quality checks and status aggregation.
- `src/validation/point_in_time.py`: cutoff, split, lag, and recursive-stability checks.
- `src/validation/asset_class_rules.py`: FX, FX options, rates, and CFETS-specific rules.
- `src/dashboard/datahub_diagnostics_tab.py`: provider capability, health, stale-series, mapping, and fallback diagnostics.
- `src/dashboard/research_runs_tab.py`: persisted run ledger, detail, replay request, approval, and handoff view models/UI.
- `src/dashboard/ai_command_center_tab.py`: create persisted run cards and persist LangGraph workflow steps instead of relying on session state.
- `src/core/agentic_workflow.py`: accept a persisted run context and expose stable step results for storage.
- `src/dashboard/pikachu.py`: route the two new diagnostics views without changing existing navigation conventions.
- `sql/pikachu_v2_schema.sql`: canonical production DDL for P0 tables.
- `tests/core/test_research_context.py`: timing, serialization, and fingerprints.
- `tests/data/test_market_data_contracts.py`: request/result invariants.
- `tests/data/test_provider_registry.py`: capability and health behavior.
- `tests/data/test_instrument_registry.py`: effective-dated mapping behavior.
- `tests/data/test_market_registry_repository.py`: durable registry idempotency and overlap behavior.
- `tests/data/test_research_repository.py`: lifecycle, idempotency, immutability, approval, and replay persistence.
- `tests/data/test_market_data_service.py`: DataHub compatibility facade, provenance, fallback, quality, and lineage.
- `tests/validation/test_market_data_quality.py`: common quality checks.
- `tests/validation/test_point_in_time.py`: cutoff, lookahead, and recursive checks.
- `tests/validation/test_asset_class_rules.py`: asset-class semantics.
- `tests/dashboard/test_datahub_diagnostics_tab.py`: diagnostics view models and routing.
- `tests/dashboard/test_research_runs_tab.py`: run detail, replay, approval, and handoff view models.
- `tests/dashboard/test_ai_command_center_tab.py`: persisted AI run behavior and research-only boundary.
- `tests/integration/test_p0_cfets_lineage.py`: CFETS canonical inputs, timing, lineage, validation, replay, and handoff gate.

---

### Task 1: Research Context and Canonical Contracts

**Files:**
- Create: `src/core/research_context.py`
- Create: `src/data/market_data_contracts.py`
- Create: `tests/core/test_research_context.py`
- Create: `tests/data/test_market_data_contracts.py`

**Interfaces:**
- Produces: `ResearchRunContext`, `canonical_json(value) -> str`, `fingerprint(value) -> str`.
- Produces: `QualityStatus`, `FallbackPolicy`, `ProviderCapability`, `MarketDataRequest`, `MarketObservation`, `MarketDataProvenance`, and `MarketDataResult`.

- [ ] **Step 1: Write failing research-context tests**

```python
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from src.core.research_context import ResearchRunContext, canonical_json, fingerprint


UTC = ZoneInfo("UTC")


def test_context_requires_timezone_aware_cutoffs():
    with pytest.raises(ValueError, match="timezone-aware"):
        ResearchRunContext.new(
            run_type="cfets_preliminary",
            workflow_version="1",
            as_of=datetime(2026, 7, 15, 7, 35),
            market_cutoff=datetime(2026, 7, 15, 7, 30),
            actor="scheduler",
            code_version="abc123",
        )


def test_fingerprint_is_stable_across_dictionary_order():
    assert canonical_json({"b": 2, "a": 1}) == '{"a":1,"b":2}'
    assert fingerprint({"b": 2, "a": 1}) == fingerprint({"a": 1, "b": 2})


def test_new_context_is_research_only_by_default():
    context = ResearchRunContext.new(
        run_type="ai_research",
        workflow_version="1",
        as_of=datetime(2026, 7, 15, 0, 0, tzinfo=UTC),
        market_cutoff=datetime(2026, 7, 15, 0, 0, tzinfo=UTC),
        actor="user:pm",
        code_version="abc123",
    )
    assert context.research_only is True
    assert context.can_execute_trade is False
```

- [ ] **Step 2: Write failing market-data contract tests**

```python
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from src.data.market_data_contracts import (
    FallbackPolicy, MarketDataProvenance, MarketDataRequest,
    MarketDataResult, QualityStatus,
)


UTC = ZoneInfo("UTC")


def test_request_rejects_naive_as_of():
    with pytest.raises(ValueError, match="timezone-aware"):
        MarketDataRequest(
            canonical_instrument_id="FX.USDCNY.SPOT",
            field="close",
            frequency="D",
            start_at=datetime(2026, 7, 1, tzinfo=UTC),
            end_at=datetime(2026, 7, 14, tzinfo=UTC),
            as_of=datetime(2026, 7, 15),
            market_cutoff=datetime(2026, 7, 14, 16, 30, tzinfo=UTC),
            fallback_policy=FallbackPolicy.NONE,
        )


def test_result_fingerprint_includes_data_and_provenance():
    frame = pd.DataFrame({"value": [7.10]}, index=pd.to_datetime(["2026-07-14"], utc=True))
    provenance = MarketDataProvenance(
        provider_id="bloomberg", provider_instrument_id="USDCNY Curncy",
        source_provider_id="bloomberg", retrieved_at=datetime(2026, 7, 15, tzinfo=UTC),
        fallback_used=False, proxy_used=False,
    )
    result = MarketDataResult.from_frame(frame, provenance, QualityStatus.VALID, ())
    assert len(result.dataset_fingerprint) == 64
```

- [ ] **Step 3: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\core\test_research_context.py tests\data\test_market_data_contracts.py -q
```

Expected: collection fails because both modules are absent.

- [ ] **Step 4: Implement immutable context and contracts**

Use frozen dataclasses and string enums. `fingerprint` must hash UTF-8 canonical JSON with SHA-256. DataFrame fingerprints must use a deterministic split representation containing ISO timestamps, ordered columns, nulls, and scalar values; do not use pickle.

```python
class QualityStatus(str, Enum):
    VALID = "VALID"
    WARNING = "WARNING"
    INVALID = "INVALID"


class FallbackPolicy(str, Enum):
    NONE = "NONE"
    SAME_SEMANTICS = "SAME_SEMANTICS"
    EXPLICIT_PROXY = "EXPLICIT_PROXY"


@dataclass(frozen=True)
class ResearchRunContext:
    run_id: str
    run_type: str
    workflow_version: str
    as_of: datetime
    market_cutoff: datetime
    actor: str
    code_version: str
    research_only: bool = True
    can_execute_trade: bool = False
    parent_run_id: str | None = None
```

Validate non-empty identifiers, timezone-aware timestamps, `market_cutoff <= as_of`, and the invariant that `research_only` contexts cannot execute trades.

- [ ] **Step 5: Run tests and commit**

Run the Task 1 pytest command. Expected: all tests PASS.

```powershell
git add src/core/research_context.py src/data/market_data_contracts.py tests/core/test_research_context.py tests/data/test_market_data_contracts.py
git diff --cached --name-only
git commit -m "Add canonical research data contracts"
```

---

### Task 2: Provider and Effective-Dated Instrument Registries

**Files:**
- Create: `src/data/provider_registry.py`
- Create: `src/data/instrument_registry.py`
- Create: `src/data/market_registry_repository.py`
- Create: `tests/data/test_provider_registry.py`
- Create: `tests/data/test_instrument_registry.py`
- Create: `tests/data/test_market_registry_repository.py`

**Interfaces:**
- Consumes: Task 1 enums and request/result types.
- Produces: `ProviderDefinition`, `ProviderHealth`, `ProviderAdapter`, `ProviderRegistry.register`, `resolve`, `capabilities`, and `health_snapshot`.
- Produces: `InstrumentDefinition`, `ProviderInstrumentMapping`, `InstrumentRegistry.resolve(canonical_id, provider_id, at)`, and `import_legacy_master(path)`.
- Produces: `MarketRegistryRepository.upsert_provider`, `upsert_capability`, `upsert_instrument`, `upsert_mapping`, `load_provider_registry`, and `load_instrument_registry`.

- [ ] **Step 1: Write failing registry tests**

```python
from datetime import date

import pytest

from src.data.market_data_contracts import ProviderCapability
from src.data.provider_registry import ProviderDefinition, ProviderRegistry
from src.data.instrument_registry import (
    InstrumentDefinition, InstrumentRegistry, ProviderInstrumentMapping,
)


def test_provider_resolution_honors_capability_and_priority():
    registry = ProviderRegistry()
    registry.register(ProviderDefinition("wind", "Wind", 20, frozenset({ProviderCapability.ECONOMIC_SERIES})))
    registry.register(ProviderDefinition("bloomberg", "Bloomberg", 10, frozenset({ProviderCapability.HISTORICAL_PRICE})))
    assert registry.resolve(ProviderCapability.HISTORICAL_PRICE).provider_id == "bloomberg"


def test_effective_mapping_changes_without_overlap():
    registry = InstrumentRegistry()
    registry.add_instrument(InstrumentDefinition("FX.USDCNY.SPOT", "USD/CNY", "FX", "spot", "CNY", "Asia/Shanghai", "CNY_PER_USD"))
    registry.add_mapping(ProviderInstrumentMapping("FX.USDCNY.SPOT", "bloomberg", "CNY Curncy", date(2020, 1, 1), date(2025, 12, 31)))
    registry.add_mapping(ProviderInstrumentMapping("FX.USDCNY.SPOT", "bloomberg", "USDCNY Curncy", date(2026, 1, 1), None))
    assert registry.resolve("FX.USDCNY.SPOT", "bloomberg", date(2026, 7, 15)).provider_instrument_id == "USDCNY Curncy"


def test_mapping_overlap_is_rejected():
    registry = populated_registry()
    with pytest.raises(ValueError, match="overlap"):
        registry.add_mapping(overlapping_mapping())
```

Add durable repository tests using an injected SQLite engine:

```python
def test_durable_registry_upserts_are_idempotent(registry_repository, provider_definition):
    registry_repository.upsert_provider(provider_definition)
    registry_repository.upsert_provider(provider_definition)
    assert registry_repository.count_providers() == 1


def test_repository_rejects_effective_date_overlap(registry_repository, active_mapping):
    registry_repository.upsert_mapping(active_mapping)
    with pytest.raises(ValueError, match="overlap"):
        registry_repository.upsert_mapping(replace(active_mapping, valid_from=date(2026, 6, 1)))


def test_registry_can_be_rehydrated_after_restart(registry_repository, seeded_registry):
    providers = registry_repository.load_provider_registry()
    instruments = registry_repository.load_instrument_registry()
    assert providers.resolve(ProviderCapability.HISTORICAL_PRICE).provider_id == "bloomberg"
    assert instruments.resolve("FX.USDCNY.SPOT", "bloomberg", date(2026, 7, 15)).provider_instrument_id
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_provider_registry.py tests\data\test_instrument_registry.py tests\data\test_market_registry_repository.py -q
```

Expected: collection fails because registry modules are absent.

- [ ] **Step 3: Implement explicit in-process registries**

Provider registration must reject duplicate IDs and arbitrary dynamic import strings. Resolution filters enabled providers by capability and optional preference order, then uses ascending numeric priority. Health errors store only exception class plus the first 200 characters of `str(exc)`.

Instrument mapping resolution uses `valid_from <= at` and `(valid_to is null or valid_to >= at)`. Legacy JSON import maps only known keys (`name`, `bloomberg`, `wind`) and reports rejected records instead of guessing asset class or quote convention.

`MarketRegistryRepository` uses an injected engine and transactional upserts. It checks existing effective-date intervals in the same transaction before writing mappings. It stores registry data in the five registry tables created by Task 3; unit tests create equivalent SQLite metadata locally so Task 2 remains independently testable.

- [ ] **Step 4: Run tests and commit**

Run the Task 2 pytest command. Expected: all tests PASS.

```powershell
git add src/data/provider_registry.py src/data/instrument_registry.py src/data/market_registry_repository.py tests/data/test_provider_registry.py tests/data/test_instrument_registry.py tests/data/test_market_registry_repository.py
git diff --cached --name-only
git commit -m "Add market provider and instrument registries"
```

---

### Task 3: P0 MariaDB Schema and Research Repository

**Files:**
- Create: `src/data/research_repository.py`
- Create: `tests/data/test_research_repository.py`
- Modify: `sql/pikachu_v2_schema.sql`

**Interfaces:**
- Consumes: `ResearchRunContext`, canonical JSON, fingerprints, and quality enums.
- Produces: `RunStatus`, `ReplayMode`, `ResearchRepository.create_run`, `start_run`, `finish_run`, `record_input`, `record_step`, `record_validation`, `record_evidence`, `record_artifact`, `approve_run`, `create_handoff`, `load_run_detail`, and `create_replay`.

- [ ] **Step 1: Write failing lifecycle and gate tests**

Use an injected SQLAlchemy SQLite engine for unit tests while asserting MariaDB DDL separately.

```python
def test_run_and_input_survive_repository_recreation(tmp_engine, context, valid_input):
    repo = ResearchRepository(tmp_engine)
    repo.create_schema()
    repo.create_run(context, parameters={"window": 60})
    repo.record_input(context.run_id, valid_input)
    repo.finish_run(context.run_id, RunStatus.COMPLETED)
    detail = ResearchRepository(tmp_engine).load_run_detail(context.run_id)
    assert detail["run"]["status"] == "COMPLETED"
    assert detail["inputs"][0]["dataset_fingerprint"] == valid_input.dataset_fingerprint


def test_invalid_run_cannot_be_approved(tmp_engine, invalid_run_id):
    repo = ResearchRepository(tmp_engine)
    with pytest.raises(ValueError, match="INVALID"):
        repo.approve_run(invalid_run_id, actor="user:pm", warning_acknowledged=False)


def test_warning_run_requires_acknowledgement(tmp_engine, warning_run_id):
    repo = ResearchRepository(tmp_engine)
    with pytest.raises(ValueError, match="acknowledgement"):
        repo.approve_run(warning_run_id, actor="user:pm", warning_acknowledged=False)


def test_refresh_replay_creates_child_run(tmp_engine, completed_run_id):
    replay = ResearchRepository(tmp_engine).create_replay(
        completed_run_id, ReplayMode.REFRESH, actor="user:pm", new_as_of=aware("2026-07-16T00:00:00Z")
    )
    assert replay.parent_run_id == completed_run_id
    assert replay.run_id != completed_run_id
```

Add tests for invalid lifecycle transitions, immutable completed parameters, idempotent step attempts, exact replay fingerprint requirements, distinct approval actor, and duplicate handoff idempotency.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_research_repository.py -q
```

Expected: collection fails because the repository is absent.

- [ ] **Step 3: Add the complete SQL schema**

Add the 13 tables named in the design. Use application-generated `CHAR(36)` UUID primary keys, `DATETIME(6)`, `JSON`, restrictive foreign keys, and indexes on status/time, run ID, provider/instrument, and parent run ID.

The core gate columns must include:

```sql
CREATE TABLE IF NOT EXISTS research_runs (
    run_id CHAR(36) PRIMARY KEY,
    parent_run_id CHAR(36) NULL,
    run_type VARCHAR(64) NOT NULL,
    workflow_version VARCHAR(64) NOT NULL,
    status VARCHAR(16) NOT NULL,
    quality_status VARCHAR(16) NULL,
    parameters_json JSON NOT NULL,
    as_of DATETIME(6) NOT NULL,
    market_cutoff DATETIME(6) NOT NULL,
    actor VARCHAR(128) NOT NULL,
    code_version VARCHAR(64) NOT NULL,
    research_only BOOLEAN NOT NULL DEFAULT TRUE,
    can_execute_trade BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME(6) NOT NULL,
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    error_class VARCHAR(128) NULL,
    error_message VARCHAR(200) NULL,
    CONSTRAINT fk_research_parent FOREIGN KEY (parent_run_id) REFERENCES research_runs(run_id)
) ENGINE=InnoDB;
```

The remaining table names are `market_data_providers`, `market_data_capabilities`, `market_data_provider_capabilities`, `market_instruments`, `market_instrument_mappings`, `research_run_steps`, `research_run_inputs`, `research_evidence`, `research_artifacts`, `research_validation_results`, `research_approvals`, and `research_handoffs`.

- [ ] **Step 4: Implement repository transactions and invariants**

Default construction must be:

```python
class ResearchRepository:
    def __init__(self, engine=None):
        self.engine = engine or get_pooled_engine("pikachu_v2", "maria")
```

Use `engine.begin()` for each state transition. Validate transitions in Python and repeat critical approval/handoff checks inside the same transaction after selecting the run and validations. Exact replay copies original fingerprints and fails if any are null; refresh replay creates a draft child with a new context.

- [ ] **Step 5: Verify schema and commit**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_research_repository.py -q
rg -n "TIMESTAMPTZ" sql\pikachu_v2_schema.sql
```

Expected: repository tests PASS. The `rg` command may find legacy definitions but must show no `TIMESTAMPTZ` in the newly added P0 block.

```powershell
git add src/data/research_repository.py tests/data/test_research_repository.py sql/pikachu_v2_schema.sql
git diff --cached --name-only
git commit -m "Add persistent research lineage repository"
```

---

### Task 4: Common Quality Validation

**Files:**
- Create: `src/validation/__init__.py`
- Create: `src/validation/market_data_quality.py`
- Create: `tests/validation/test_market_data_quality.py`

**Interfaces:**
- Consumes: `MarketDataRequest`, `MarketObservation`, `MarketDataResult`, and `QualityStatus`.
- Produces: `ValidationResult`, `ValidationReport`, `QualityPolicy`, `validate_market_data(request, observations, provenance, policy) -> ValidationReport`.

- [ ] **Step 1: Write failing deterministic check tests**

```python
def test_future_availability_is_invalid(request_at_cutoff):
    report = validate_market_data(
        request_at_cutoff,
        [observation(available_at="2026-07-15T09:16:00+08:00")],
        direct_provenance(),
        QualityPolicy(minimum_rows=1, max_staleness_days=2),
    )
    assert report.status is QualityStatus.INVALID
    assert "availability_after_cutoff" in report.reason_codes


def test_explicit_proxy_is_warning_not_valid(proxy_request):
    report = validate_market_data(proxy_request, valid_observations(), proxy_provenance(), default_policy())
    assert report.status is QualityStatus.WARNING
    assert "proxy_used" in report.reason_codes


def test_missing_required_rows_is_invalid(valid_request):
    report = validate_market_data(valid_request, [], direct_provenance(), QualityPolicy(minimum_rows=1))
    assert report.status is QualityStatus.INVALID
    assert "insufficient_history" in report.reason_codes
```

Add tests for duplicate timestamps, unknown units, unknown quote convention, stale observations, impossible non-finite values, permitted same-semantics fallback, and worst-status aggregation.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\validation\test_market_data_quality.py -q
```

Expected: collection fails because validation modules are absent.

- [ ] **Step 3: Implement pure checks and aggregation**

Every check returns a stable reason code, measured value, threshold, affected instruments, and user-safe message. Status ordering is `VALID < WARNING < INVALID`; report status is the maximum. Policies are immutable and workflow-specific.

Do not mutate or fill the caller's observations. Validation may identify excluded rows, but normalization occurs in the market-data service.

- [ ] **Step 4: Run tests and commit**

Run the Task 4 pytest command. Expected: all tests PASS.

```powershell
git add src/validation/__init__.py src/validation/market_data_quality.py tests/validation/test_market_data_quality.py
git diff --cached --name-only
git commit -m "Add shared market data quality checks"
```

---

### Task 5: Point-in-Time and Asset-Class Validation

**Files:**
- Create: `src/validation/point_in_time.py`
- Create: `src/validation/asset_class_rules.py`
- Create: `tests/validation/test_point_in_time.py`
- Create: `tests/validation/test_asset_class_rules.py`

**Interfaces:**
- Produces: `validate_availability_cutoff`, `validate_time_split`, `validate_lagged_feature`, and `validate_recursive_stability`.
- Produces: `validate_fx_semantics`, `validate_fx_option_semantics`, `validate_rates_semantics`, and `validate_cfets_semantics`.

- [ ] **Step 1: Write failing no-lookahead and recursive tests**

```python
def test_training_window_cannot_include_target_timestamp():
    result = validate_time_split(
        train_index=pd.to_datetime(["2026-07-13", "2026-07-15"], utc=True),
        target_time=pd.Timestamp("2026-07-15", tz="UTC"),
    )
    assert result.status is QualityStatus.INVALID
    assert result.reason_code == "training_overlaps_target"


def test_recursive_stability_detects_full_sample_normalization():
    series = pd.Series(range(40), index=pd.date_range("2026-01-01", periods=40, tz="UTC"), dtype=float)
    result = validate_recursive_stability(series, leaking_full_sample_zscore, checkpoints=(20, 30, 40), tolerance=1e-12)
    assert result.status is QualityStatus.INVALID
    assert result.reason_code == "recursive_feature_instability"
```

- [ ] **Step 2: Write failing semantic tests**

```python
def test_usdcnh_cannot_satisfy_usdcny_without_explicit_proxy():
    result = validate_fx_semantics(request("FX.USDCNY.SPOT", FallbackPolicy.SAME_SEMANTICS), delivered("FX.USDCNH.SPOT"))
    assert result.status is QualityStatus.INVALID
    assert result.reason_code == "onshore_offshore_mismatch"


def test_cfets_preliminary_rejects_same_day_fixing():
    result = validate_cfets_semantics(cfets_preliminary_inputs(include_target_fixing=True))
    assert result.status is QualityStatus.INVALID
    assert result.reason_code == "target_fixing_leakage"


def test_fx_option_unknown_delta_convention_is_invalid():
    result = validate_fx_option_semantics(option_metadata(delta_convention=None))
    assert result.status is QualityStatus.INVALID
    assert result.reason_code == "unknown_delta_convention"
```

Add rates tests for day-count, compounding, settlement lag, currency mismatch, and tenor ordering.

- [ ] **Step 3: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\validation\test_point_in_time.py tests\validation\test_asset_class_rules.py -q
```

Expected: collection fails because both modules are absent.

- [ ] **Step 4: Implement checks without model coupling**

The recursive validator calls a supplied feature function on each prefix and compares overlapping values by timestamp. It reports maximum absolute drift and the first unstable timestamp. Asset rules inspect explicit metadata; they do not infer conventions from numeric ranges or ticker spelling.

- [ ] **Step 5: Run tests and commit**

Run the Task 5 pytest command. Expected: all tests PASS.

```powershell
git add src/validation/point_in_time.py src/validation/asset_class_rules.py tests/validation/test_point_in_time.py tests/validation/test_asset_class_rules.py
git diff --cached --name-only
git commit -m "Add point-in-time and asset validation"
```

---

### Task 6: Canonical Market Data Service over Existing DataHub

**Files:**
- Create: `src/data/market_data_service.py`
- Create: `tests/data/test_market_data_service.py`
- Modify: `src/data/s_data_hub.py`

**Interfaces:**
- Consumes: Tasks 1-5 plus the existing `DataHub` and optional `ResearchRepository`.
- Produces: `MarketDataService.fetch(request, context=None) -> MarketDataResult` and `fetch_many(requests, context=None) -> dict[str, MarketDataResult]`.
- Adds: internal DataHub origin metadata without changing legacy public return types.

- [ ] **Step 1: Write failing compatibility and provenance tests**

```python
def test_legacy_datahub_get_still_returns_dataframe(fake_hub_sources):
    result = fake_hub_sources.hub.get("EURUSD Curncy", days=5, field="close_price")
    assert isinstance(result, pd.DataFrame)


def test_cached_result_preserves_bloomberg_as_source_provider(service_with_cached_bloomberg):
    result = service_with_cached_bloomberg.fetch(valid_request())
    assert result.provenance.provider_id == "cache"
    assert result.provenance.source_provider_id == "bloomberg"


def test_incompatible_fallback_returns_invalid_without_zero(fake_service):
    result = fake_service.fetch(usdcny_request(FallbackPolicy.SAME_SEMANTICS))
    assert result.quality_status is QualityStatus.INVALID
    assert result.data.empty
    assert "onshore_offshore_mismatch" in result.quality_reasons


def test_fetch_with_context_persists_input_lineage(service, repository, context):
    result = service.fetch(valid_request(run_id=context.run_id), context)
    detail = repository.load_run_detail(context.run_id)
    assert detail["inputs"][0]["dataset_fingerprint"] == result.dataset_fingerprint
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_market_data_service.py -q
```

Expected: collection fails because the service is absent.

- [ ] **Step 3: Add internal retrieval receipts to DataHub**

Keep `get` and `get_bulk` signatures and values unchanged. Add an internal `get_bulk_with_receipts(...)` path, or an injected retrieval callback, returning `(frames, receipts)` where each receipt contains delivery tier, original provider, provider instrument, retrieval time, and fallback state. Legacy methods discard receipts.

Do not derive original provider from the final DataFrame. Cache writes must store receipt metadata beside cached frames.

- [ ] **Step 4: Implement canonical orchestration**

Resolve instrument mapping and provider capability, retrieve data, normalize timestamps and a single `value` column, build provenance, run common plus asset validation, fingerprint the normalized result, then persist input and validation records if a context/repository is supplied.

If lineage persistence fails, raise `LineagePersistenceError` and do not return a publishable result.

- [ ] **Step 5: Run compatibility tests and commit**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_market_data_service.py tests\data\test_market_data_contracts.py tests\data\test_provider_registry.py tests\data\test_instrument_registry.py -q
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests -q --ignore=tests/integration
```

Expected: focused tests PASS; existing unit suite has no new DataHub-shape regression.

```powershell
git add src/data/market_data_service.py src/data/s_data_hub.py tests/data/test_market_data_service.py
git diff --cached --name-only
git commit -m "Add provenance-aware market data service"
```

---

### Task 7: Persist the Agentic Research Workflow

**Files:**
- Modify: `src/core/agentic_workflow.py`
- Modify: `src/dashboard/ai_command_center_tab.py`
- Modify: `tests/dashboard/test_ai_command_center_tab.py`
- Create: `tests/core/test_agentic_workflow_persistence.py`

**Interfaces:**
- Consumes: `ResearchRunContext` and `ResearchRepository`.
- Produces: `create_persisted_research_run(...) -> str` and `run_persisted_research_workflow(run_id, repository) -> dict`.

- [ ] **Step 1: Write failing persistence and safety tests**

```python
def test_create_run_card_persists_before_workflow(repository):
    run_id = create_persisted_research_run(
        prompt="Review USD rates steepener versus USDJPY upside",
        preset_id="macro_rates_fx_desk",
        selected_tools=["llm_agent", "rates_rv_scanner"],
        repository=repository,
        actor="user:pm",
        now=aware("2026-07-15T05:00:00Z"),
        code_version="abc123",
    )
    assert repository.load_run_detail(run_id)["run"]["status"] == "DRAFT"


def test_workflow_steps_are_persisted_and_stop_at_human_approval(repository, draft_run_id):
    output = run_persisted_research_workflow(draft_run_id, repository)
    detail = repository.load_run_detail(draft_run_id)
    assert output["status"] == "awaiting_human_approval"
    assert [step["step_key"] for step in detail["steps"]][-1] == "human_approval"
    assert detail["run"]["can_execute_trade"] is False
```

Retain the existing catalog and run-card tests. Add a restart simulation by constructing a new repository and loading the same run.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_ai_command_center_tab.py tests\core\test_agentic_workflow_persistence.py -q
```

Expected: new tests fail because persistence entry points are absent.

- [ ] **Step 3: Persist before invoke and after every graph step**

Create the run before invoking LangGraph. Persist each stable workflow stage as an attempted step with input/output hashes and sanitized warnings. Do not persist raw provider credentials or hidden LLM chain-of-thought. Store user-visible evidence, tool results, concise rationale, and decision metadata only.

Replace session-state run history as the source of truth. Session state may hold selected filters and the current run ID.

- [ ] **Step 4: Run tests and commit**

Run the Task 7 pytest command. Expected: all tests PASS.

```powershell
git add src/core/agentic_workflow.py src/dashboard/ai_command_center_tab.py tests/dashboard/test_ai_command_center_tab.py tests/core/test_agentic_workflow_persistence.py
git diff --cached --name-only
git commit -m "Persist agentic research workflow runs"
```

---

### Task 8: Research Ledger, Approval, Replay, and Planning Handoff UI

**Files:**
- Create: `src/dashboard/research_runs_tab.py`
- Create: `tests/dashboard/test_research_runs_tab.py`
- Modify: `src/dashboard/ai_command_center_tab.py`
- Modify: `src/dashboard/trade_idea_funnel_tab.py`
- Modify: `tests/dashboard/test_trade_idea_funnel_tab.py`

**Interfaces:**
- Consumes: repository run-detail, replay, approval, and handoff methods.
- Produces: `build_run_rows`, `build_run_detail`, `build_approval_request`, `build_replay_request`, `build_handoff_payload`, and `render_research_runs_tab`.
- Produces: `build_research_handoff_candidates(handoffs) -> pd.DataFrame` for the existing Trade Idea Funnel.

- [ ] **Step 1: Write failing pure view-model tests**

```python
def test_invalid_run_disables_approval():
    detail = run_detail(quality_status="INVALID")
    view = build_run_detail(detail)
    assert view["approval_enabled"] is False
    assert "INVALID" in view["approval_reason"]


def test_warning_approval_requires_checked_acknowledgement():
    assert build_approval_request(run_detail(quality_status="WARNING"), "user:pm", False) is None


def test_refresh_replay_is_labeled_as_new_child_run():
    request = build_replay_request("run-1", mode="REFRESH", new_as_of=aware("2026-07-16T00:00:00Z"))
    assert request["parent_run_id"] == "run-1"
    assert request["exact_reproduction"] is False


def test_handoff_contains_evidence_and_invalidation_conditions():
    payload = build_handoff_payload(approved_detail())
    assert payload["source_run_id"]
    assert payload["supporting_evidence_ids"]
    assert payload["invalidation_conditions"]
```

Add a Planning-entry test in `tests/dashboard/test_trade_idea_funnel_tab.py`:

```python
def test_research_handoff_candidate_retains_audit_and_risk_fields():
    result = build_research_handoff_candidates([approved_handoff_fixture()])
    row = result.iloc[0]
    assert row["source_run_id"] == "run-approved-1"
    assert row["source"] == "Research Run"
    assert row["quality_status"] == "VALID"
    assert row["invalidation_conditions"] == "US CPI below 2.5%; 2s10s below -25bp"
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_research_runs_tab.py tests\dashboard\test_trade_idea_funnel_tab.py -q
```

Expected: collection fails because the module is absent.

- [ ] **Step 3: Implement ledger and guarded actions**

Render status/quality filters, run table, selected-run context, parameters, input lineage, validation, workflow timeline, evidence/counter-evidence, artifacts, code version, exact/refresh replay, approval, and Planning handoff state.

The UI calls repository gates and displays repository errors; it must not duplicate or weaken them. Approval actor comes from the authenticated/current user context where available and never from an LLM output.

Load approved, unconsumed research handoffs into the existing Trade Idea Funnel as read-only candidates. Preserve `source_run_id`, quality, evidence references, risk conditions, and invalidation conditions when the user stages a candidate in Scenario Planner. Unapproved, invalid, or already rejected handoffs are excluded by the repository query rather than filtered only in Streamlit.

- [ ] **Step 4: Run tests and commit**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_research_runs_tab.py tests\dashboard\test_ai_command_center_tab.py tests\dashboard\test_trade_idea_funnel_tab.py -q
```

Expected: all tests PASS.

```powershell
git add src/dashboard/research_runs_tab.py tests/dashboard/test_research_runs_tab.py src/dashboard/ai_command_center_tab.py src/dashboard/trade_idea_funnel_tab.py tests/dashboard/test_trade_idea_funnel_tab.py
git diff --cached --name-only
git commit -m "Add persistent research run ledger"
```

---

### Task 9: DataHub Diagnostics UI

**Files:**
- Create: `src/dashboard/datahub_diagnostics_tab.py`
- Create: `tests/dashboard/test_datahub_diagnostics_tab.py`
- Modify: `src/dashboard/pikachu.py`

**Interfaces:**
- Consumes: provider registry health/capability snapshots, instrument mapping diagnostics, and repository fallback history.
- Produces: `build_provider_rows`, `build_mapping_issues`, `build_fallback_summary`, and `render_datahub_diagnostics_tab`.

- [ ] **Step 1: Write failing diagnostics tests**

```python
def test_provider_rows_expose_source_health_and_capabilities():
    rows = build_provider_rows(provider_snapshot_fixture())
    assert rows[0]["Provider"] == "Bloomberg"
    assert "historical_price" in rows[0]["Capabilities"]
    assert rows[0]["Last Success"] == "2026-07-15 07:31:00+08:00"


def test_mapping_issues_identify_unknown_quote_convention():
    issues = build_mapping_issues(instrument_fixture(quote_convention=None))
    assert issues[0]["Reason"] == "unknown_quote_convention"


def test_fallback_summary_counts_proxy_separately():
    summary = build_fallback_summary(input_lineage_fixture())
    assert summary["same_semantics_fallbacks"] == 2
    assert summary["explicit_proxies"] == 1
```

Add a source-inspection test that the new route calls `render_datahub_diagnostics_tab()`.

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_datahub_diagnostics_tab.py -q
```

Expected: collection fails because the module and route are absent.

- [ ] **Step 3: Implement diagnostics and routing**

Follow the current dashboard navigation pattern. Show connection state, capabilities, last success, bounded error, key stale series, incomplete mappings, fallback/proxy counts, and recent invalid requests. Do not expose credentials, connection strings, or raw exception traces.

- [ ] **Step 4: Run tests and commit**

Run the Task 9 pytest command. Expected: all tests PASS.

```powershell
git add src/dashboard/datahub_diagnostics_tab.py tests/dashboard/test_datahub_diagnostics_tab.py src/dashboard/pikachu.py
git diff --cached --name-only
git commit -m "Add DataHub provider diagnostics"
```

---

### Task 10: CFETS P0 Pilot Integration

**Files:**
- Follow: `docs/superpowers/plans/2026-07-15-cfets-methodology-a.md`
- Modify: `src/data/cfets_input_service.py`
- Modify: `src/data/cfets_input_repository.py`
- Modify: `src/dashboard/cfets_input_tab.py`
- Modify: `src/dashboard/cfets_methodology_a_tab.py`
- Create: `tests/integration/test_p0_cfets_lineage.py`

**Interfaces:**
- Consumes: completed Tasks 1-9 and every interface produced by the existing CFETS implementation plan.
- Produces: canonical CFETS requests, persisted P0 run/input/validation lineage, exact/refresh replay behavior, and approval-gated Planning handoff.

- [ ] **Step 1: Complete the existing CFETS implementation plan through Task 7**

Execute `docs/superpowers/plans/2026-07-15-cfets-methodology-a.md` in order using TDD. Where that plan defines a local market-data adapter or run table, implement the domain calculations and capture behavior but delegate provider retrieval and shared run lineage to `MarketDataService` and `ResearchRepository` from this plan.

Keep CFETS domain tables for effective weights, raw domain observations, contributions, model runs, and model outputs. Do not duplicate provider, generic research-run, approval, or handoff tables.

- [ ] **Step 2: Write failing P0 integration tests**

```python
def test_preliminary_cfets_run_persists_cut_aware_lineage(cfets_service, research_repository):
    summary = cfets_service.capture_preliminary(date(2026, 7, 15), now=shanghai("2026-07-15T07:35:00"))
    detail = research_repository.load_run_detail(summary.research_run_id)
    assert detail["run"]["market_cutoff"] == shanghai("2026-07-15T07:30:00")
    assert {row["canonical_instrument_id"] for row in detail["inputs"]} >= {"FX.USDCNY.SPOT"}
    assert all(row["provider_id"] for row in detail["inputs"])
    assert not any(row["field"] == "official_fixing" for row in detail["inputs"])


def test_post_fixing_links_actual_and_preliminary_runs(cfets_service, research_repository, preliminary_run):
    summary = cfets_service.capture_post_fixing(date(2026, 7, 15), now=shanghai("2026-07-15T09:20:00"))
    detail = research_repository.load_run_detail(summary.research_run_id)
    assert detail["run"]["parent_run_id"] == preliminary_run.research_run_id
    assert any(row["field"] == "official_fixing" for row in detail["inputs"])


def test_target_fixing_leakage_blocks_prediction(leaking_cfets_service, research_repository):
    summary = leaking_cfets_service.capture_preliminary(date(2026, 7, 15))
    detail = research_repository.load_run_detail(summary.research_run_id)
    assert detail["run"]["quality_status"] == "INVALID"
    assert detail["handoffs"] == []


def test_exact_replay_requires_matching_cfets_input_fingerprints(repository, completed_cfets_run):
    repository.remove_test_snapshot_reference(completed_cfets_run)
    with pytest.raises(ReplayUnavailableError):
        repository.create_replay(completed_cfets_run, ReplayMode.EXACT, actor="user:pm")
```

- [ ] **Step 3: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\integration\test_p0_cfets_lineage.py -q
```

Expected: integration tests fail until CFETS capture uses the canonical service and repository.

- [ ] **Step 4: Connect CFETS capture and UI to P0 services**

Create one research run per preliminary capture and a child run per post-fixing completion. Use canonical instrument IDs and explicit capabilities for previous close, basket cuts, and official fixing. Persist shared validation before domain calculations. Reference the generic research run ID from CFETS domain run/output tables.

Show provider, observation time, availability time, quality, reason codes, and generic run link in Model Inputs and Methodology A. Disable prediction below the approved valid-history requirement and disable handoff for invalid runs.

- [ ] **Step 5: Verify CFETS and commit**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\pricing\test_cfets_inputs.py tests\data\test_cfets_input_repository.py tests\data\test_cfets_input_service.py tests\pricing\test_cfets_methodology_a.py tests\dashboard\test_cfets_input_tab.py tests\dashboard\test_cfets_methodology_a_tab.py tests\integration\test_p0_cfets_lineage.py -q
```

Expected: all CFETS and P0 integration tests PASS.

```powershell
git add src/data/cfets_input_service.py src/data/cfets_input_repository.py src/dashboard/cfets_input_tab.py src/dashboard/cfets_methodology_a_tab.py tests/integration/test_p0_cfets_lineage.py
git diff --cached --name-only
git commit -m "Integrate CFETS with P0 research lineage"
```

---

### Task 11: Database Deployment and Controlled Registry Seed

**Files:**
- Create: `scripts/p0_foundation_migrate.py`
- Create: `tests/scripts/test_p0_foundation_migrate.py`
- Create: `docs/operations/p0-research-foundation.md`

**Interfaces:**
- Consumes: P0 SQL metadata, `MarketRegistryRepository`, provider definitions, and legacy instrument importer.
- Produces CLI: `python scripts/p0_foundation_migrate.py --check|--apply|--seed-registries`.

- [ ] **Step 1: Write failing dry-run and idempotency tests**

```python
def test_check_does_not_mutate_database(fake_database):
    assert main(["--check"], engine=fake_database.engine) == 0
    assert fake_database.executed_ddl == []


def test_seed_is_idempotent(fake_database, legacy_master_path):
    assert main(["--seed-registries", "--instrument-master", legacy_master_path], engine=fake_database.engine) == 0
    first = fake_database.registry_counts()
    assert main(["--seed-registries", "--instrument-master", legacy_master_path], engine=fake_database.engine) == 0
    assert fake_database.registry_counts() == first


def test_rejected_legacy_mappings_are_reported_not_guessed(fake_database, ambiguous_master_path):
    code = main(["--seed-registries", "--instrument-master", ambiguous_master_path], engine=fake_database.engine)
    assert code == 2
    assert fake_database.rejections[0]["reason"] == "unknown_quote_convention"
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\scripts\test_p0_foundation_migrate.py -q
```

Expected: collection fails because the migration CLI is absent.

- [ ] **Step 3: Implement check/apply/seed commands**

`--check` compares required tables and columns without mutation. `--apply` runs only `CREATE TABLE IF NOT EXISTS` and additive indexes/columns defined by P0 metadata. `--seed-registries` upserts known Bloomberg, Wind, SQL, cache, and derived provider definitions and imports unambiguous legacy instrument mappings.

Return `0` for success, `2` for completed-with-rejections, and `1` for migration failure. Never log connection strings or credentials.

- [ ] **Step 4: Document rollback and operational verification**

Document backup, `--check`, `--apply`, registry seed, table-count verification, provider-health verification, and the fact that rollback disables P0 routes but retains append-only audit tables. Do not document destructive table drops as routine rollback.

- [ ] **Step 5: Run tests and commit**

Run the Task 11 pytest command. Expected: all tests PASS.

```powershell
git add scripts/p0_foundation_migrate.py tests/scripts/test_p0_foundation_migrate.py docs/operations/p0-research-foundation.md
git diff --cached --name-only
git commit -m "Add P0 foundation migration tooling"
```

---

### Task 12: Integrated Verification and Browser QA

**Files:**
- Modify only files required by verified defects found during this task.
- Record verification results in the final implementation summary; do not commit generated screenshots or local database credentials.

**Interfaces:**
- Consumes: all previous tasks.
- Produces: verified P0 foundation with no known acceptance-criteria failure.

- [ ] **Step 1: Run focused and full automated verification**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\core\test_research_context.py tests\data\test_market_data_contracts.py tests\data\test_provider_registry.py tests\data\test_instrument_registry.py tests\data\test_research_repository.py tests\data\test_market_data_service.py tests\validation tests\dashboard\test_ai_command_center_tab.py tests\dashboard\test_research_runs_tab.py tests\dashboard\test_datahub_diagnostics_tab.py tests\integration\test_p0_cfets_lineage.py -q
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests -q
C:\Users\carso\anaconda3\envs\antig\python.exe -m compileall -q src scripts
```

Expected: all selected and full-suite tests PASS; compileall exits `0`. If unrelated pre-existing failures remain, capture their exact test IDs and prove the P0 focused suite passes.

- [ ] **Step 2: Apply and verify the local MariaDB schema**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe scripts\p0_foundation_migrate.py --check
C:\Users\carso\anaconda3\envs\antig\python.exe scripts\p0_foundation_migrate.py --apply
C:\Users\carso\anaconda3\envs\antig\python.exe scripts\p0_foundation_migrate.py --seed-registries
C:\Users\carso\anaconda3\envs\antig\python.exe scripts\p0_foundation_migrate.py --check
```

Expected: first check reports missing or complete schema without mutation; apply succeeds; seed returns `0` or documented `2` for rejected ambiguous legacy mappings; final check reports all required P0 tables and columns present.

- [ ] **Step 3: Perform in-app browser QA at `http://localhost:8501/`**

Use the in-app browser control skill. Verify:

1. DataHub Diagnostics opens and lists provider capabilities without credentials.
2. AI Command Center creates a persisted draft run.
3. Research Runs still shows that run after a browser refresh.
4. Dry-run workflow stops at human approval and displays persisted steps.
5. An invalid fixture/run cannot be approved.
6. A warning run requires acknowledgement.
7. Exact and refresh replay are clearly distinguished.
8. CFETS Model Inputs shows source, timing, quality, and run linkage.
9. CFETS Methodology A remains locked when valid history is insufficient.
10. Approved runs create a Planning handoff but no execution action.
11. All amended pages load at desktop width and a narrow viewport without horizontal page overflow.

- [ ] **Step 4: Fix only reproduced defects using TDD**

For every defect, first add a failing focused test, run it to confirm the failure, make the smallest fix, rerun the focused test, then rerun the Task 12 focused suite. Do not refactor unrelated dashboard code during QA.

- [ ] **Step 5: Review acceptance criteria and commit final fixes**

Confirm all 12 acceptance criteria in `docs/superpowers/specs/2026-07-15-p0-research-data-foundation-design.md`. Inspect:

```powershell
git status --short
git diff --check
git diff --cached --name-only
```

If Task 12 produced fixes, stage only those files and commit:

```powershell
git commit -m "Verify P0 research data foundation"
```

If no fixes were required, do not create an empty commit.

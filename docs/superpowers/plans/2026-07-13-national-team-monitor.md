# China National Team Monitor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a persisted China National Team holdings and ETF-activity monitor inside Wind EDB Analytics, with controlled backfill and auditable evidence classifications.

**Architecture:** Isolated Wind subprocess calls feed typed normalizers, an ingestion service, and idempotent repositories in `pikachu_v2`; analytics operate on normalized pandas frames, and Streamlit reads only persisted SQL snapshots. New focused modules own the feature, while `equity_tab.py` contains only routing.

**Tech Stack:** Python 3, pandas, NumPy, SQLAlchemy, MariaDB 10.6+, WindPy subprocess worker, Streamlit, Plotly, pytest.

## Global Constraints

- Use the existing MariaDB database named exactly `pikachu_v2`.
- Run Python and pytest with `C:\Users\carso\anaconda3\envs\antig\python.exe`.
- Wind calls must remain in the isolated subprocess; Streamlit must never import WindPy directly.
- Dashboard reads come from SQL; refresh actions ingest into SQL before the UI reloads.
- ETF activity is `inferred`, market context is `contextual`, and disclosed shareholder records are `confirmed`.
- UI copy must say `potential National Team activity`; it must not attribute ETF flows as confirmed state transactions.
- No synthetic fallback data.
- Latest holdings refresh covers eight calendar quarter-ends; historical backfill is controlled one quarter at a time from 2015 onward.
- Every bounded ingestion writes atomically, is idempotent, and records an ingestion run.
- Preserve unrelated working-tree and staged changes. Inspect diffs before editing existing files and commit only task-owned paths.

---

## File Structure

- `src/data/national_team_models.py`: dataclasses, enums, entity/ETF seed constants, and shared types.
- `src/data/national_team_repository.py`: MariaDB DDL, idempotent upserts, ingestion-run state, and dashboard reads.
- `src/data/national_team_normalizers.py`: Wind response-shape normalization and exact entity matching.
- `src/data/national_team_ingestion.py`: bounded refresh/backfill orchestration and transaction boundaries.
- `src/analytics/national_team_analytics.py`: holdings changes, concentration, ETF flows, anomaly and event calculations.
- `src/dashboard/national_team_monitor_tab.py`: six-tab Streamlit UI and pure view-model helpers.
- `src/data/windpy_worker.py`: generic `wset` action and JSON-safe Wind result serialization.
- `src/data/windpy_wrapper.py`: typed `fetch_wset` and multi-field time-series entry points.
- `src/dashboard/equity_tab.py`: add the `National Team Monitor` route only.
- `sql/pikachu_v2_schema.sql`: canonical production DDL for National Team tables.
- `tests/data/test_national_team_repository.py`: schema, upsert, run-state, and rollback tests.
- `tests/data/test_national_team_normalizers.py`: Wind payload and entity matching tests.
- `tests/data/test_national_team_ingestion.py`: orchestration, resume, and partial-failure tests.
- `tests/analytics/test_national_team_analytics.py`: deterministic calculation tests.
- `tests/dashboard/test_national_team_monitor_tab.py`: view-model, evidence wording, and empty/stale-state tests.
- `tests/data/test_windpy_national_team.py`: subprocess command and wrapper contract tests.

### Task 1: Shared Domain Contracts and Entity Registry

**Files:**
- Create: `src/data/national_team_models.py`
- Create: `tests/data/test_national_team_models.py`

**Interfaces:**
- Produces: `EvidenceClass`, `RunStatus`, `NationalTeamEntity`, `ETFUniverseItem`, `normalize_entity_name(name: str) -> str`, `default_entities() -> tuple[NationalTeamEntity, ...]`, and `default_etf_universe() -> tuple[ETFUniverseItem, ...]`.

- [ ] **Step 1: Write failing contract tests**

```python
from src.data.national_team_models import (
    EvidenceClass, default_entities, default_etf_universe, normalize_entity_name,
)


def test_default_registry_contains_required_entity_families():
    categories = {entity.category for entity in default_entities()}
    assert {"central_huijin", "csfc", "safe_platform", "china_reform"} <= categories


def test_entity_normalization_handles_spacing_and_legal_suffixes():
    assert normalize_entity_name(" 中央汇金投资有限责任公司 ") == "中央汇金投资"


def test_etf_universe_contains_broad_market_core():
    codes = {item.wind_code for item in default_etf_universe()}
    assert {"510300.SH", "510500.SH", "510050.SH", "512100.SH"} <= codes
    assert EvidenceClass.INFERRED.value == "inferred"
```

- [ ] **Step 2: Verify the tests fail**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_models.py -q`

Expected: FAIL with `ModuleNotFoundError: No module named 'src.data.national_team_models'`.

- [ ] **Step 3: Implement immutable contracts and seed registries**

```python
from dataclasses import dataclass
from enum import Enum
import re


class EvidenceClass(str, Enum):
    CONFIRMED = "confirmed"
    INFERRED = "inferred"
    CONTEXTUAL = "contextual"


class RunStatus(str, Enum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"


@dataclass(frozen=True)
class NationalTeamEntity:
    entity_key: str
    canonical_name_zh: str
    canonical_name_en: str
    category: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class ETFUniverseItem:
    wind_code: str
    display_name: str
    category: str


def normalize_entity_name(name: str) -> str:
    normalized = re.sub(r"\s+", "", str(name or "")).strip()
    for suffix in ("有限责任公司", "股份有限公司", "有限公司"):
        if normalized.endswith(suffix):
            normalized = normalized.removesuffix(suffix)
    return normalized
```

Populate `default_entities()` with Central Huijin, CSFC, Buttonwood, Fengshan, Kunteng, China Reform Holdings, and CNIC aliases. Populate `default_etf_universe()` with every ETF code listed in the approved specification, preserving the three categories `broad_market`, `central_soe`, and `financial`.

- [ ] **Step 4: Run and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_models.py -q`

Expected: `3 passed`.

```powershell
git add src/data/national_team_models.py tests/data/test_national_team_models.py
git commit -m "Add National Team domain registry"
```

### Task 2: SQL Schema and Repository

**Files:**
- Create: `src/data/national_team_repository.py`
- Create: `tests/data/test_national_team_repository.py`
- Modify: `sql/pikachu_v2_schema.sql`

**Interfaces:**
- Consumes: `RunStatus` from Task 1.
- Produces: `NationalTeamRepository(engine)`, `create_schema()`, `start_run(run_type, start, end) -> str`, `finish_run(run_id, status, counts, error=None)`, `upsert_holdings(conn, rows)`, `upsert_etf_daily(conn, rows)`, `replace_anomalies(conn, rows, start, end)`, `completed_holding_quarters() -> set[date]`, and read methods `load_overview()`, `load_holdings()`, `load_etf_daily()`, `load_anomalies()`, `load_run_history()`.

- [ ] **Step 1: Write failing repository tests against SQLite**

```python
from datetime import date
from sqlalchemy import create_engine, text
from src.data.national_team_repository import NationalTeamRepository


def test_holding_upsert_is_idempotent():
    repo = NationalTeamRepository(create_engine("sqlite+pysqlite:///:memory:"))
    repo.create_schema()
    row = {"report_date": date(2024, 12, 31), "entity_key": "central_huijin",
           "wind_code": "600000.SH", "shareholder_rank": 1, "shares_held": 100.0,
           "holding_ratio": 0.5, "source_shareholder_name": "中央汇金投资有限责任公司"}
    with repo.engine.begin() as conn:
        repo.upsert_holdings(conn, [row])
        repo.upsert_holdings(conn, [{**row, "shares_held": 120.0}])
    with repo.engine.connect() as conn:
        assert conn.execute(text("select count(*) from national_team_holdings")).scalar_one() == 1
        assert conn.execute(text("select shares_held from national_team_holdings")).scalar_one() == 120.0
```

Also test run transitions, rollback after an exception inside `engine.begin()`, and completed-quarter selection that includes only `succeeded` holdings runs.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_repository.py -q`

Expected: FAIL because the repository does not exist.

- [ ] **Step 3: Implement portable schema creation and dialect-specific upsert**

Use SQLAlchemy `MetaData` and `Table` definitions for tests and repository operations. Define the seven approved tables, including `national_team_entity_aliases` and `national_team_rejected_rows`. For upserts, select `sqlalchemy.dialects.mysql.insert(...).on_duplicate_key_update(...)` when `engine.dialect.name` is `mysql` or `mariadb`, and `sqlalchemy.dialects.sqlite.insert(...).on_conflict_do_update(...)` for SQLite tests.

Use this constructor and database default:

```python
class NationalTeamRepository:
    def __init__(self, engine=None):
        if engine is None:
            from src.core.db_pool import get_pooled_engine
            engine = get_pooled_engine("pikachu_v2", "maria")
        self.engine = engine
        self.metadata = build_metadata()
```

Append equivalent MariaDB 10.6+ `CREATE TABLE IF NOT EXISTS` definitions and indexes to `sql/pikachu_v2_schema.sql`; use `DATETIME`, not the existing non-MariaDB `TIMESTAMPTZ` spelling, for all new tables.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_repository.py -q`

Expected: all repository tests PASS.

```powershell
git add src/data/national_team_repository.py tests/data/test_national_team_repository.py sql/pikachu_v2_schema.sql
git commit -m "Add National Team persistence schema"
```

### Task 3: Generic Wind WSET and Multi-Field Contracts

**Files:**
- Modify: `src/data/windpy_worker.py`
- Modify: `src/data/windpy_wrapper.py`
- Create: `tests/data/test_windpy_national_team.py`

**Interfaces:**
- Produces: `fetch_wset(dataset: str, options: str) -> dict`, `fetch_wsd_fields(tickers: str, fields: str, start: datetime, end: datetime, options: str = "") -> dict`.
- Constraint: preserve existing `fetch_edb`, `fetch_wsd`, and `fetch_wsd_df` behavior.

- [ ] **Step 1: Write failing wrapper tests with a mocked worker call**

```python
from src.data import windpy_wrapper


def test_fetch_wset_passes_dataset_and_options(monkeypatch):
    captured = {}
    monkeypatch.setattr(windpy_wrapper, "_run_worker", lambda payload: captured.update(payload) or
                        {"ErrorCode": 0, "Fields": ["shname"], "Data": [["中央汇金"]]})
    result = windpy_wrapper.fetch_wset("shareholder", "reportdate=20241231;stockcode=all")
    assert captured == {"action": "wset", "dataset": "shareholder",
                        "options": "reportdate=20241231;stockcode=all"}
    assert result["ErrorCode"] == 0
```

Add tests proving worker output serialization retains `Fields`, `Codes`, `Times`, and all `Data` arrays, and proving legacy wrapper functions still parse their existing responses.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_windpy_national_team.py -q`

Expected: FAIL because `_run_worker` and `fetch_wset` are absent.

- [ ] **Step 3: Add JSON request transport without shell interpolation**

Refactor the wrapper to invoke the worker with a base64-encoded JSON payload as one subprocess argument. Build the argument list directly; never use `shell=True`. The worker dispatches:

```python
if action == "wset":
    res = w.wset(request["dataset"], request["options"])
elif action == "wsd_fields":
    res = w.wsd(request["tickers"], request["fields"], request["start"],
                request["end"], request.get("options", ""))
```

Serialize `ErrorCode`, `Fields`, `Codes`, `Times`, and `Data`. Preserve the old CLI argument parser as a compatibility branch until every existing caller migrates.

- [ ] **Step 4: Run regression tests and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_windpy_national_team.py tests\data\test_s_data_hub.py -q`

Expected: all selected tests PASS.

Before editing or committing, inspect `git diff -- src/data/windpy_worker.py src/data/windpy_wrapper.py` and integrate the pre-existing user changes. Do not replace either file wholesale.

```powershell
git add src/data/windpy_worker.py src/data/windpy_wrapper.py tests/data/test_windpy_national_team.py
git commit -m "Extend isolated Wind data contracts"
```

### Task 4: Wind Payload Normalization and Exact Entity Matching

**Files:**
- Create: `src/data/national_team_normalizers.py`
- Create: `tests/data/test_national_team_normalizers.py`

**Interfaces:**
- Consumes: registries from Task 1.
- Produces: `EntityMatcher.match(name: str) -> NationalTeamEntity | None`, `normalize_shareholder_payload(payload, report_date, matcher) -> NormalizationResult`, and `normalize_etf_payload(payload, etf_codes) -> NormalizationResult`; `NormalizationResult` contains `accepted: list[dict]`, `rejected: list[dict]`, and `missing_fields: tuple[str, ...]`.

- [ ] **Step 1: Write payload-shape and rejection tests**

```python
def test_shareholder_normalizer_maps_fields_case_insensitively(matcher):
    payload = {"ErrorCode": 0, "Fields": ["SHNAME", "WIND_CODE", "SHNUM", "SHRATIO"],
               "Data": [["中央汇金投资有限责任公司"], ["600000.SH"], [100.0], [0.5]]}
    result = normalize_shareholder_payload(payload, date(2024, 12, 31), matcher)
    assert result.accepted[0]["entity_key"] == "central_huijin"
    assert result.accepted[0]["shares_held"] == 100.0


def test_unknown_shareholder_is_rejected_not_fuzzy_matched(matcher):
    payload = shareholder_payload(name="中央汇金资产管理计划")
    result = normalize_shareholder_payload(payload, date(2024, 12, 31), matcher)
    assert result.accepted == []
    assert result.rejected[0]["reason_code"] == "unknown_entity_alias"
```

Also cover row-oriented data, missing fields, unequal column lengths, invalid dates, and null numeric fields.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_normalizers.py -q`

Expected: FAIL because the normalizer module is absent.

- [ ] **Step 3: Implement deterministic normalization**

Create a field alias map including `shname`, `wind_code`/`stockcode`, `shnum`, `shratio`, `reportdate`, `fund_netvalue`, `fund_share`, `fund_asset`, `close`, `volume`, `amt`/`turn`, and `premium_rate`/`premiun_rate`. Convert column-oriented Wind data to records only after validating all array lengths. Match entities only through normalized exact aliases.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_normalizers.py tests\data\test_national_team_models.py -q`

Expected: all selected tests PASS.

```powershell
git add src/data/national_team_normalizers.py tests/data/test_national_team_normalizers.py
git commit -m "Normalize National Team Wind datasets"
```

### Task 5: Deterministic Holdings and ETF Analytics

**Files:**
- Create: `src/analytics/__init__.py`
- Create: `src/analytics/national_team_analytics.py`
- Create: `tests/analytics/test_national_team_analytics.py`

**Interfaces:**
- Produces: `calculate_holding_changes(holdings) -> DataFrame`, `calculate_concentration(holdings, value_col="market_value") -> dict`, `calculate_etf_signals(etf_daily, window=60, z_threshold=2.0, flow_asset_threshold=0.01) -> tuple[DataFrame, DataFrame]`, `find_coordinated_events(signals, minimum_etfs=3) -> DataFrame`, and `calculate_event_returns(events, index_prices, horizons=(1, 5, 20)) -> DataFrame`.

- [ ] **Step 1: Write exact calculation tests**

```python
def test_holdings_changes_identify_entry_exit_and_resize():
    result = calculate_holding_changes(sample_two_quarter_holdings())
    assert result.set_index("wind_code").loc["A.SH", "change_type"] == "increased"
    assert result.set_index("wind_code").loc["B.SH", "change_type"] == "full_exit"
    assert result.set_index("wind_code").loc["C.SH", "change_type"] == "new_entry"


def test_concentration_uses_normalized_weights():
    result = calculate_concentration(pd.DataFrame({"market_value": [60.0, 40.0]}))
    assert result["hhi"] == pytest.approx(0.52)
    assert result["effective_positions"] == pytest.approx(1 / 0.52)


def test_etf_evidence_is_always_inferred():
    _, anomalies = calculate_etf_signals(sample_etf_daily(), window=3, z_threshold=1.0)
    assert set(anomalies["evidence_class"]) == {"inferred"}
```

Add tests for zero assets, insufficient rolling history, coordinated events, and forward returns without look-ahead.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\analytics\test_national_team_analytics.py -q`

Expected: FAIL because the analytics module is absent.

- [ ] **Step 3: Implement vectorized calculations**

Sort all inputs by security/date before shifts. Compute `estimated_net_flow = fund_units.diff() * fund_nav`, `flow_to_assets = estimated_net_flow / fund_assets`, and rolling z-scores using only observations through the current date. Keep threshold values and `calculation_version="v1"` in every anomaly record. Do not infer ownership from any ETF calculation.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\analytics\test_national_team_analytics.py -q`

Expected: all analytics tests PASS.

```powershell
git add src/analytics/__init__.py src/analytics/national_team_analytics.py tests/analytics/test_national_team_analytics.py
git commit -m "Add National Team monitoring analytics"
```

### Task 6: Controlled Ingestion and Resumable Backfill

**Files:**
- Create: `src/data/national_team_ingestion.py`
- Create: `tests/data/test_national_team_ingestion.py`

**Interfaces:**
- Consumes: Tasks 1-5.
- Produces: `quarter_ends(start: date, end: date) -> tuple[date, ...]`, `latest_quarter_ends(as_of: date, count=8)`, and `NationalTeamIngestionService.refresh_holdings(quarters, force=False)`, `refresh_etfs(codes, start, end)`. Each returns `IngestionSummary` with completed, skipped, partial, and failed periods.

- [ ] **Step 1: Write orchestration tests with fake Wind and repository adapters**

```python
def test_backfill_skips_completed_quarters_unless_forced():
    repo = FakeRepository(completed={date(2024, 9, 30)})
    wind = FakeWindClient()
    service = NationalTeamIngestionService(repo, wind, matcher())
    summary = service.refresh_holdings([date(2024, 9, 30), date(2024, 12, 31)])
    assert summary.skipped == (date(2024, 9, 30),)
    assert wind.requested_quarters == [date(2024, 12, 31)]


def test_failed_quarter_does_not_discard_prior_success():
    service = configured_service(fail_on=date(2024, 12, 31))
    summary = service.refresh_holdings([date(2024, 9, 30), date(2024, 12, 31)])
    assert summary.completed == (date(2024, 9, 30),)
    assert summary.failed == (date(2024, 12, 31),)
```

Also test latest-eight-quarter generation, rejected-row persistence, partial field availability, and anomaly replacement only for the affected ETF range.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_ingestion.py -q`

Expected: FAIL because the ingestion module is absent.

- [ ] **Step 3: Implement bounded transactions and status transitions**

For holdings, execute one run and one `engine.begin()` transaction per quarter. Query every configured alias, normalize and deduplicate rows by natural key, persist rejections, enrich quarter-end security attributes, and finish the run after commit. For ETFs, chunk date ranges to at most 366 calendar days per Wind call and upsert by ETF/date before recomputing affected anomalies.

Catch exceptions outside the transaction, sanitize messages to exception class plus a 200-character message, and call `finish_run(..., RunStatus.FAILED, ...)`. A missing optional ETF field yields `PARTIAL`; missing identifiers or all data yields `FAILED`.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_ingestion.py tests\data\test_national_team_repository.py tests\data\test_national_team_normalizers.py -q`

Expected: all selected tests PASS.

```powershell
git add src/data/national_team_ingestion.py tests/data/test_national_team_ingestion.py
git commit -m "Add controlled National Team ingestion"
```

### Task 7: Six-View Dashboard and Wind EDB Routing

**Files:**
- Create: `src/dashboard/national_team_monitor_tab.py`
- Create: `tests/dashboard/test_national_team_monitor_tab.py`
- Modify: `src/dashboard/equity_tab.py:80-91`

**Interfaces:**
- Consumes: `NationalTeamRepository`, `NationalTeamIngestionService`, and analytics outputs.
- Produces: `build_monitor_status(snapshot, now) -> dict`, `evidence_label(value) -> str`, `build_backfill_preview(start, end, completed) -> dict`, and `render_national_team_monitor_tab()`.

- [ ] **Step 1: Write pure view-model and routing tests**

```python
def test_inferred_evidence_copy_does_not_claim_attribution():
    label = evidence_label("inferred")
    assert "Potential National Team activity" in label
    assert "confirmed" not in label.lower()


def test_backfill_preview_counts_only_pending_quarters():
    preview = build_backfill_preview(date(2024, 3, 31), date(2024, 12, 31),
                                     {date(2024, 6, 30)})
    assert preview["pending_count"] == 3
    assert preview["requires_confirmation"] is True


def test_equity_tab_routes_national_team_monitor():
    source = Path("src/dashboard/equity_tab.py").read_text(encoding="utf-8")
    assert '"National Team Monitor"' in source
    assert "render_national_team_monitor_tab()" in source
```

Also test fresh/stale/empty status and verify there is no random or synthetic fallback in the new module.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_national_team_monitor_tab.py -q`

Expected: FAIL because the dashboard module and route do not exist.

- [ ] **Step 3: Implement the dashboard**

Create `render_national_team_monitor_tab()` with tabs named exactly `Overview`, `ETF Activity`, `Disclosed Holdings`, `Allocation`, `History & Backfill`, and `Data Status`. Instantiate the repository through a cached resource, but do not cache mutations. Cache SQL reads with a short TTL and clear those cached functions after successful refresh.

Refresh buttons must be inside forms. The latest-quarter action displays the eight quarter dates; custom backfill displays pending count and requires a checkbox confirmation. Disable backfill submission without confirmation. Show the last valid snapshot with a warning when refresh fails.

Use distinct badges: `Confirmed disclosure`, `Potential National Team activity (inferred)`, and `Market context`. Every signal table includes source date, calculation method, threshold, evidence class, and freshness.

Modify the existing radio list in `render_china_edb_tab()` to include `National Team Monitor`, then route to the new renderer. Inspect and preserve pre-existing `equity_tab.py` changes.

- [ ] **Step 4: Run dashboard tests and static verification**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_national_team_monitor_tab.py -q`

Expected: all dashboard tests PASS.

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m py_compile src\dashboard\national_team_monitor_tab.py src\dashboard\equity_tab.py`

Expected: exit code `0` with no output.

- [ ] **Step 5: Commit**

```powershell
git add src/dashboard/national_team_monitor_tab.py tests/dashboard/test_national_team_monitor_tab.py src/dashboard/equity_tab.py
git commit -m "Add National Team monitor dashboard"
```

### Task 8: Integrated Verification and Browser QA

**Files:**
- Modify only files needed to correct failures found by this task.

**Interfaces:**
- Consumes: all prior tasks.
- Produces: verified vertical slice from mocked Wind payload to SQL-backed dashboard.

- [ ] **Step 1: Add a mocked vertical-slice test**

Add `test_mock_wind_payload_reaches_dashboard_queries` to `tests/data/test_national_team_ingestion.py`. Use an in-memory repository, one confirmed holding payload, and one ETF payload. Assert that repository reads return one holding with evidence `confirmed`, ETF anomalies use `inferred`, and a second identical ingestion leaves row counts unchanged.

- [ ] **Step 2: Run the full focused suite**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_national_team_models.py tests\data\test_national_team_repository.py tests\data\test_windpy_national_team.py tests\data\test_national_team_normalizers.py tests\analytics\test_national_team_analytics.py tests\data\test_national_team_ingestion.py tests\dashboard\test_national_team_monitor_tab.py -q
```

Expected: all selected tests PASS with no failures or errors.

- [ ] **Step 3: Run nearby regressions**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_pikachu_routing.py tests\data\test_s_data_hub.py -q
```

Expected: all selected tests PASS.

- [ ] **Step 4: Verify all six views in the in-app browser**

Open the running Streamlit app, navigate to Equity, Wind EDB Analytics, and National Team Monitor. Click each of the six views. Verify:

- Empty SQL state shows a factual no-data message and no synthetic charts.
- Overview labels disclosed and inferred events differently.
- ETF Activity shows methods and thresholds.
- Disclosed Holdings and Allocation filters render without exceptions.
- History & Backfill previews pending quarters and requires confirmation.
- Data Status shows table freshness, missing data, runs, and rejected rows.
- A mocked or safely bounded refresh failure preserves the previous snapshot and shows a stale warning.

Capture one screenshot of Overview and one of History & Backfill under `outputs/test_playwright/` for local QA only; do not stage generated screenshots.

- [ ] **Step 5: Review diffs and commit integration corrections**

Run: `git diff --check`

Expected: no whitespace errors in task-owned files.

Run: `git status --short` and confirm unrelated files remain untouched by this implementation.

If integration corrections were required:

```powershell
git add <only-the-corrected-task-owned-files>
git commit -m "Verify National Team monitor integration"
```

If no corrections were required, do not create an empty commit.

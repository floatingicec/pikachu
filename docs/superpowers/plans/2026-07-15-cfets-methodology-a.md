# CFETS Model Inputs and Methodology A Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a cut-aware, SQL-persisted CFETS model-input tracker first, then add the Sun (2025) rolling two-pillar inferred-CCF fixing forecast and walk-forward evaluation.

**Architecture:** Focused modules separate effective-dated configuration, deterministic input calculations, SQL persistence, capture orchestration, forecasting, and Streamlit rendering. Standalone commands perform scheduled captures; the dashboard reads persisted records and dispatches explicit manual retries.

**Tech Stack:** Python 3, pandas, NumPy, statsmodels, SQLAlchemy, MariaDB 10.6+, Bloomberg wrapper, Streamlit, Plotly, pytest, Windows Task Scheduler.

## Global Constraints

- Use `C:\Users\carso\anaconda3\envs\antig\python.exe` for Python and pytest.
- Store all new tables in the existing `pikachu_v2` database.
- Use `Asia/Shanghai` for model cuts and store timezone-aware timestamps.
- Preliminary forecasts may use only observations at or before the configured morning cut and must never use the same day's published fixing.
- Missing market values remain null; zero is invalid and must never be used as a fallback.
- Label residual output `inferred CCF intensity`, never official PBOC CCF.
- Keep observation horizon, calibration window, and EWMA half-life independent.
- Disable prediction below 20 `VALID` historical observations.
- Scheduled jobs run as standalone commands, not inside Streamlit.
- Preserve unrelated staged and working-tree changes. Inspect current diffs before editing `src/dashboard/cfets_tab.py`, and commit only task-owned files.

---

## File Structure

- `src/pricing/cfets_inputs.py`: domain types, quote normalization, effective weights, coverage, and basket calculations.
- `src/data/cfets_input_repository.py`: table metadata, schema initialization, audit writes, active derived records, and dashboard reads.
- `src/data/cfets_input_service.py`: preliminary/post-fixing capture orchestration and manual retry.
- `src/pricing/cfets_methodology_a.py`: rolling two-pillar fit, inferred residuals, EWMA forecast, intervals, and walk-forward comparison.
- `src/dashboard/cfets_input_tab.py`: Model Inputs renderer and pure view-model helpers.
- `src/dashboard/cfets_methodology_a_tab.py`: Methodology A renderer and control mapping.
- `src/dashboard/cfets_tab.py`: internal sub-tab routing only; preserve the existing Basket Tracker.
- `scripts/cfets_input_capture.py`: scheduler-safe CLI for preliminary and post-fixing stages.
- `sql/pikachu_v2_schema.sql`: production MariaDB DDL.
- `tests/pricing/test_cfets_inputs.py`: deterministic input-calculation tests.
- `tests/data/test_cfets_input_repository.py`: schema, idempotency, audit, activation, and rollback tests.
- `tests/data/test_cfets_input_service.py`: cut enforcement and capture workflow tests.
- `tests/pricing/test_cfets_methodology_a.py`: estimation and no-look-ahead tests.
- `tests/dashboard/test_cfets_input_tab.py`: input status and manual-retry view tests.
- `tests/dashboard/test_cfets_methodology_a_tab.py`: controls, lock state, wording, and reconciliation tests.
- `tests/scripts/test_cfets_input_capture.py`: CLI arguments and exit-code tests.

## Phase 1: Tracked Model Inputs

### Task 1: Effective-Dated Configuration and Basket Input Calculations

**Files:**
- Create: `src/pricing/cfets_inputs.py`
- Create: `tests/pricing/test_cfets_inputs.py`

**Interfaces:**
- Produces: `QuoteConvention`, `InputQuality`, `InstrumentSpec`, `WeightSpec`, `RawObservation`, `CurrencyContribution`, `DailyInputResult`, `normalize_quote(observation) -> float`, `select_weight_set(rows, fixing_date) -> tuple[WeightSpec, ...]`, and `calculate_daily_inputs(...) -> DailyInputResult`.

- [ ] **Step 1: Write failing normalization and sign tests**

```python
from datetime import date, datetime
from zoneinfo import ZoneInfo
import pytest
from src.pricing.cfets_inputs import (
    QuoteConvention, RawObservation, calculate_daily_inputs, normalize_quote,
)


SH = ZoneInfo("Asia/Shanghai")


def test_normalize_quote_uses_registry_direction_not_numeric_heuristic():
    obs = RawObservation("EUR", "EURUSD", datetime(2026, 7, 14, 16, 30, tzinfo=SH),
                         1.20, QuoteConvention.USD_PER_CCY)
    assert normalize_quote(obs) == pytest.approx(1.20)


def test_positive_basket_adjustment_means_weaker_cny():
    result = calculate_daily_inputs(
        fixing_date=date(2026, 7, 15), previous_close=7.10,
        close_observations=close_fixture(), morning_observations=weaker_cny_fixture(),
        weights=weight_fixture(), forecast_cut=datetime(2026, 7, 15, 7, 30, tzinfo=SH),
    )
    assert result.basket_adjustment_bps > 0
    assert sum(x.contribution_bps for x in result.contributions) == pytest.approx(
        result.basket_adjustment_bps
    )
```

Add explicit tests for direct/inverse conventions, zero rejection, unknown convention, a post-cut timestamp, 95%/80% coverage boundaries, missing weights without renormalization, and NDF fallback classification.

- [ ] **Step 2: Run the tests to verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\pricing\test_cfets_inputs.py -q`

Expected: FAIL with `ModuleNotFoundError` for `src.pricing.cfets_inputs`.

- [ ] **Step 3: Implement immutable inputs and deterministic calculation**

Use frozen dataclasses. `RawObservation` must include currency, ticker, `observed_at`, raw value, quote convention, cut type, fallback metadata, and retrieval time. Reject naive timestamps.

Implement the weighted geometric move using log space:

```python
weighted_log_move = sum(weight * np.log(morning / close) for each included currency)
geometric_move = np.exp(weighted_log_move) - 1.0
basket_adjustment_bps = -geometric_move * 10_000.0
```

The negative sign reflects the canonical CNY-per-foreign direction: a rise in the foreign-currency basket requires a lower USDCNY fixing to preserve basket stability. Unit tests must lock this convention. Do not renormalize missing weights. Set quality to `VALID` at coverage `>= 0.95`, `WARNING` from `0.80` to `< 0.95` or with an allowed fallback, and `INVALID` below `0.80` or for required-field/timing violations.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\pricing\test_cfets_inputs.py -q`

Expected: all input-calculation tests PASS.

```powershell
git add src/pricing/cfets_inputs.py tests/pricing/test_cfets_inputs.py
git commit -m "Add cut-aware CFETS input calculations"
```

### Task 2: SQL Schema and Input Repository

**Files:**
- Create: `src/data/cfets_input_repository.py`
- Create: `tests/data/test_cfets_input_repository.py`
- Modify: `sql/pikachu_v2_schema.sql`

**Interfaces:**
- Consumes: Task 1 dataclasses.
- Produces: `CFETSInputRepository(engine=None)`, `create_schema()`, `seed_weight_set(rows)`, `seed_instruments(rows)`, `start_run(...) -> str`, `record_raw_inputs(conn, run_id, rows)`, `activate_daily_input(conn, result, run_id)`, `complete_run(...)`, `load_active_daily_inputs(...)`, `load_contributions(...)`, `load_run_history(...)`, and `count_valid_history(as_of_date) -> int`.

- [ ] **Step 1: Write failing SQLite repository tests**

```python
from sqlalchemy import create_engine, text
from src.data.cfets_input_repository import CFETSInputRepository


def test_retry_preserves_raw_audit_and_replaces_only_active_derived_record():
    repo = CFETSInputRepository(create_engine("sqlite+pysqlite:///:memory:"))
    repo.create_schema()
    run1 = persist_success(repo, basket_bps=10.0)
    run2 = persist_success(repo, basket_bps=12.0)
    assert repo.raw_count(fixing_date="2026-07-15") == 2 * len(raw_fixture())
    active = repo.load_active_daily_inputs(start="2026-07-15", end="2026-07-15")
    assert active.iloc[0]["active_run_id"] == run2
    assert active.iloc[0]["basket_adjustment_bps"] == 12.0
```

Also test transaction rollback, completed-run counts, concurrent active-run guard, effective weight selection, and post-fixing linkage to its preliminary run.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_cfets_input_repository.py -q`

Expected: FAIL because the repository is absent.

- [ ] **Step 3: Implement metadata and dialect-specific upserts**

Define all eight approved tables with SQLAlchemy metadata: `cfets_weight_sets`, `cfets_instrument_registry`, `cfets_input_runs`, `cfets_raw_inputs`, `cfets_daily_inputs`, `cfets_currency_contributions`, `cfets_model_runs`, and `cfets_model_outputs`. Use SQLite conflict updates in tests and MariaDB `ON DUPLICATE KEY UPDATE` in production.

Default engine construction must be:

```python
from src.core.db_pool import get_pooled_engine
engine = engine or get_pooled_engine("pikachu_v2", "maria")
```

Append matching MariaDB `DATETIME` DDL and indexes to `sql/pikachu_v2_schema.sql`. Do not reuse the separate legacy `CFETS` database.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_cfets_input_repository.py -q`

Expected: all repository tests PASS.

```powershell
git add src/data/cfets_input_repository.py tests/data/test_cfets_input_repository.py sql/pikachu_v2_schema.sql
git commit -m "Add persistent CFETS model inputs"
```

### Task 3: Preliminary and Post-Fixing Capture Service

**Files:**
- Create: `src/data/cfets_input_service.py`
- Create: `tests/data/test_cfets_input_service.py`

**Interfaces:**
- Consumes: Task 1 calculations, Task 2 repository, and an injected market-data adapter.
- Produces: `CaptureStage`, `CaptureSummary`, `CFETSInputService.capture_preliminary(fixing_date, trigger_type="manual", force=False)`, and `capture_post_fixing(...)`.

- [ ] **Step 1: Write failing orchestration tests using fakes**

```python
def test_preliminary_capture_never_requests_same_day_fixing():
    market = FakeMarketData()
    service = CFETSInputService(repository(), market, clock_at("2026-07-15T07:35:00+08:00"))
    summary = service.capture_preliminary(date(2026, 7, 15))
    assert summary.status == "succeeded"
    assert "official_fixing" not in market.request_types


def test_post_fixing_reuses_preliminary_features():
    repo = repository_with_preliminary(basket_bps=18.0)
    market = FakeMarketData(actual_fixing=7.1450)
    service = CFETSInputService(repo, market, clock_at("2026-07-15T09:20:00+08:00"))
    service.capture_post_fixing(date(2026, 7, 15))
    completed = repo.load_active_daily_inputs("2026-07-15", "2026-07-15", stage="post_fixing")
    assert completed.iloc[0]["basket_adjustment_bps"] == 18.0
```

Add tests for partial Bloomberg results, invalid future timestamps, fallback metadata, failed-run non-activation, force retry, and China business-day resolution.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_cfets_input_service.py -q`

Expected: FAIL because the service is absent.

- [ ] **Step 3: Implement bounded transaction workflow**

Define a `MarketDataAdapter` protocol with `fetch_previous_close`, `fetch_basket_cut`, and `fetch_official_fixing`. Adapt existing Bloomberg calls behind this protocol; do not import Bloomberg in calculation code.

Each capture creates a run, fetches outside the SQL transaction, then records raw inputs, contributions, active derived record, and successful status in one `engine.begin()` block. On exception, record a sanitized failed status outside the rolled-back transaction. Post-fixing capture loads and copies the active preliminary feature vector before adding the actual fixing.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\data\test_cfets_input_service.py tests\pricing\test_cfets_inputs.py tests\data\test_cfets_input_repository.py -q`

Expected: all selected tests PASS.

```powershell
git add src/data/cfets_input_service.py tests/data/test_cfets_input_service.py
git commit -m "Add CFETS input capture workflow"
```

### Task 4: Scheduler-Safe Capture CLI

**Files:**
- Create: `scripts/cfets_input_capture.py`
- Create: `tests/scripts/test_cfets_input_capture.py`
- Create: `docs/operations/cfets-input-schedule.md`

**Interfaces:**
- Consumes: `CFETSInputService`.
- Produces CLI: `python scripts/cfets_input_capture.py --stage preliminary|post-fixing [--date YYYY-MM-DD] [--force]`.

- [ ] **Step 1: Write failing CLI parsing and exit-code tests**

```python
def test_cli_maps_partial_capture_to_nonzero_exit(monkeypatch):
    monkeypatch.setattr(cli, "build_service", lambda: FakeService(status="partial"))
    assert cli.main(["--stage", "preliminary", "--date", "2026-07-15"]) == 2


def test_cli_maps_success_to_zero(monkeypatch):
    monkeypatch.setattr(cli, "build_service", lambda: FakeService(status="succeeded"))
    assert cli.main(["--stage", "post-fixing", "--date", "2026-07-15"]) == 0
```

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\scripts\test_cfets_input_capture.py -q`

Expected: FAIL because the CLI is absent.

- [ ] **Step 3: Implement CLI and exact scheduler documentation**

Return `0` for succeeded, `2` for partial/invalid inputs, and `1` for failed execution. Log run ID, fixing date, stage, status, and quality without credentials.

Document two Windows Task Scheduler actions using the `antig` Python executable, working directory `U:\PythonN`, weekdays at 07:35 and 09:20, retry every five minutes up to three times, and manual commands for a selected date.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\scripts\test_cfets_input_capture.py -q`

Expected: all CLI tests PASS.

```powershell
git add scripts/cfets_input_capture.py tests/scripts/test_cfets_input_capture.py docs/operations/cfets-input-schedule.md
git commit -m "Add scheduled CFETS input captures"
```

### Task 5: Model Inputs Sub-Tab

**Files:**
- Create: `src/dashboard/cfets_input_tab.py`
- Create: `tests/dashboard/test_cfets_input_tab.py`
- Modify: `src/dashboard/cfets_tab.py:285`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces: `build_input_status(latest, valid_count) -> dict`, `build_retry_request(date, stage, confirmed) -> dict | None`, and `render_cfets_input_tab()`.

- [ ] **Step 1: Write failing pure view-model and routing tests**

```python
def test_invalid_inputs_explain_why_prediction_is_locked():
    status = build_input_status({"quality_status": "INVALID", "quality_reasons": ["coverage_below_80"]}, 12)
    assert status["prediction_enabled"] is False
    assert "20 VALID" in status["lock_reason"]


def test_manual_retry_requires_confirmation():
    assert build_retry_request(date(2026, 7, 15), "preliminary", False) is None
```

Add a source-inspection test asserting the three exact sub-tab labels and no random/synthetic fallback in `cfets_input_tab.py`.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_cfets_input_tab.py -q`

Expected: FAIL because the renderer and routing do not exist.

- [ ] **Step 3: Implement input status, history, waterfall, and retry UI**

Render latest close/fixing/gap/basket metrics, coverage and quality badge, currency contribution waterfall, F043/F193 table, missing/stale/fallback list, `1D`–`3M` history, run audit table, raw/derived CSV downloads, and confirmed manual retry form.

Refactor `render_cfets_tab()` only enough to route `Basket Tracker`, `Model Inputs`, and `Methodology A: Two-Pillar CCF`. Keep current tracker functions intact. Methodology A displays a locked-state panel until Task 7.

- [ ] **Step 4: Verify Phase 1**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\pricing\test_cfets_inputs.py tests\data\test_cfets_input_repository.py tests\data\test_cfets_input_service.py tests\scripts\test_cfets_input_capture.py tests\dashboard\test_cfets_input_tab.py -q
```

Expected: all Phase 1 tests PASS.

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m py_compile src\pricing\cfets_inputs.py src\data\cfets_input_repository.py src\data\cfets_input_service.py src\dashboard\cfets_input_tab.py scripts\cfets_input_capture.py`

Expected: exit code `0`.

- [ ] **Step 5: Commit**

Inspect `git diff -- src/dashboard/cfets_tab.py` and preserve its pre-existing user changes.

```powershell
git add src/dashboard/cfets_input_tab.py tests/dashboard/test_cfets_input_tab.py src/dashboard/cfets_tab.py
git commit -m "Add CFETS model input tracker"
```

## Phase 2: Methodology A Prediction

### Task 6: Rolling Two-Pillar and EWMA CCF Engine

**Files:**
- Create: `src/pricing/cfets_methodology_a.py`
- Create: `tests/pricing/test_cfets_methodology_a.py`

**Interfaces:**
- Produces: `MethodologyAConfig`, `TwoPillarFit`, `MethodologyAForecast`, `fit_two_pillar(history, config)`, `infer_ccf_history(history, config)`, `forecast_methodology_a(history, live_input, config)`, and `walk_forward_compare(history, config)`.

- [ ] **Step 1: Write failing unit and no-look-ahead tests**

```python
def test_forecast_reconciles_from_previous_close():
    forecast = forecast_methodology_a(history_fixture(), live_input(basket_bps=20), config())
    expected = forecast.previous_close + (
        forecast.intercept_bps + forecast.basket_effect_bps + forecast.expected_ccf_bps
    ) / 10_000
    assert forecast.predicted_fixing == pytest.approx(expected)


def test_walk_forward_never_uses_current_actual_fixing():
    spy = SpyFrame(history_fixture())
    walk_forward_compare(spy, config(calibration_window=60, ewma_half_life=10))
    assert spy.max_training_date_for("2026-07-15") < date(2026, 7, 15)
```

Add tests for 20-row lock, independent controls, winsorization preserving raw residuals, empirical interval coverage inputs, and identical evaluation dates across all three baselines.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\pricing\test_cfets_methodology_a.py -q`

Expected: FAIL because the engine is absent.

- [ ] **Step 3: Implement paper-aligned estimation and explicit forecast extension**

Calculate `gap_bps = 10_000 * (actual_fixing - previous_close)`. Fit `gap_bps ~ const + basket_adjustment_bps` on trailing `VALID` rows with statsmodels OLS. Store raw residuals as inferred CCF intensity. Optionally winsorize a copy before applying pandas EWM with user-selected half-life.

Walk-forward outputs must include previous-close, two-pillar, and Methodology A predictions. Build confidence intervals from prior walk-forward errors only; return unavailable intervals when history is insufficient.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\pricing\test_cfets_methodology_a.py -q`

Expected: all model tests PASS.

```powershell
git add src/pricing/cfets_methodology_a.py tests/pricing/test_cfets_methodology_a.py
git commit -m "Add CFETS methodology A model"
```

### Task 7: Methodology A Sub-Tab and Persisted Model Runs

**Files:**
- Create: `src/dashboard/cfets_methodology_a_tab.py`
- Create: `tests/dashboard/test_cfets_methodology_a_tab.py`
- Modify: `src/dashboard/cfets_tab.py`

**Interfaces:**
- Consumes: Tasks 2 and 6.
- Produces: `parse_methodology_controls(values) -> MethodologyAConfig`, `build_forecast_decomposition(forecast) -> DataFrame`, and `render_cfets_methodology_a_tab()`.

- [ ] **Step 1: Write failing control and wording tests**

```python
def test_controls_are_independent():
    config = parse_methodology_controls({"observation_horizon": "1D", "calibration_window": "3M",
                                         "ewma_half_life": 17, "confidence_level": 0.95})
    assert config.observation_horizon == 1
    assert config.calibration_window == 60
    assert config.ewma_half_life == 17


def test_decomposition_uses_inferred_ccf_wording():
    rows = build_forecast_decomposition(forecast_fixture())
    assert "Expected inferred CCF" in set(rows["Component"])
    assert "Official CCF" not in " ".join(rows["Component"])
```

Add locked-state, confidence-unavailable, model-run persistence, and forecast reconciliation tests.

- [ ] **Step 2: Verify failure**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_cfets_methodology_a_tab.py -q`

Expected: FAIL because the renderer is absent.

- [ ] **Step 3: Implement forecast, CCF, diagnostics, and walk-forward views**

Render independent controls, the forecast decomposition, empirical interval, quality metadata, inferred CCF chart, raw versus winsorized residuals, rolling beta/intercept/adjusted R-squared, and baseline comparison metrics. Cite Sun (2025) and label EWMA forecasting as the project extension.

Persist model configuration and outputs through Task 2 repository methods. Replace the locked placeholder route in `cfets_tab.py` with the renderer.

- [ ] **Step 4: Verify and commit**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_cfets_methodology_a_tab.py tests\pricing\test_cfets_methodology_a.py -q`

Expected: all selected tests PASS.

```powershell
git add src/dashboard/cfets_methodology_a_tab.py tests/dashboard/test_cfets_methodology_a_tab.py src/dashboard/cfets_tab.py
git commit -m "Add CFETS methodology A workbench"
```

### Task 8: Integrated Verification and Browser QA

**Files:**
- Modify only task-owned files needed to correct verified failures.

**Interfaces:**
- Consumes: all prior tasks.
- Produces: verified scheduled-input-to-forecast vertical slice.

- [ ] **Step 1: Add one end-to-end mocked capture test**

In `tests/data/test_cfets_input_service.py`, add a test that captures 25 historical valid dates, completes each fixing, runs Methodology A for the next date, and asserts raw rows, active derived rows, inferred residuals, model output, and three baseline predictions all exist without duplicate records after retry.

- [ ] **Step 2: Run the complete focused suite**

Run:

```powershell
C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\pricing\test_cfets_inputs.py tests\data\test_cfets_input_repository.py tests\data\test_cfets_input_service.py tests\scripts\test_cfets_input_capture.py tests\dashboard\test_cfets_input_tab.py tests\pricing\test_cfets_methodology_a.py tests\dashboard\test_cfets_methodology_a_tab.py -q
```

Expected: all selected tests PASS.

- [ ] **Step 3: Run nearby regression tests and compilation**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests\dashboard\test_pikachu_routing.py -q`

Expected: all selected tests PASS.

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m py_compile src\dashboard\cfets_tab.py src\dashboard\cfets_input_tab.py src\dashboard\cfets_methodology_a_tab.py src\pricing\cfets_inputs.py src\pricing\cfets_methodology_a.py src\data\cfets_input_repository.py src\data\cfets_input_service.py scripts\cfets_input_capture.py`

Expected: exit code `0`.

- [ ] **Step 4: Verify the three CFETS sub-tabs in the in-app browser**

Using the running Streamlit app and the `antig` environment, navigate to `CFETS Model` and verify:

- Basket Tracker behavior remains intact.
- Model Inputs shows quality, coverage, contributions, raw observations, history, run status, and confirmed retry.
- Invalid/empty inputs display factual messages and no synthetic values.
- Methodology A is locked below 20 valid rows.
- With test-backed persisted data, Methodology A renders independent controls, reconciliation, inferred CCF wording, diagnostics, and baseline comparison.
- Changing observation horizon does not alter calibration window or EWMA half-life.

Capture local QA screenshots under `outputs/test_playwright/`; do not stage them.

- [ ] **Step 5: Final diff review**

Run: `git diff --check`

Expected: no whitespace errors in task-owned files.

Run: `git status --short` and confirm unrelated staged and working-tree changes are preserved.

If corrections were required, stage only corrected task-owned files and commit:

```powershell
git commit -m "Verify CFETS methodology A integration" -- <corrected-task-owned-files>
```

If no corrections were required, do not create an empty commit.

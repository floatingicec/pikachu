# Phase 3: Authenticated Research Harvester Fleet, Audit & Tracing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an automated institutional research harvester fleet for J.P. Morgan Markets (`jpmm.com`), Citi Velocity (`citivelocity.com/login/`), and Goldman Sachs Marquee (`marquee.gs.com/welcome/login/`) with interactive Chrome/Edge login bootstrap, YAML rules filtering, end-to-end RAG job tracing, external source audit telemetry, and an interactive Dash control center.

**Architecture:** A modular harvester architecture with `BasePortalHarvester` and concrete dealer harvesters (`JPMMHarvester`, `CitiVelocityHarvester`, `GSMarqueeHarvester`) backed by `PortalAuthManager` (managing Chrome/Edge persistent sessions). Captures PDFs into `data/raw_research/{portal}/`, checks deduplication in `manifest.json`, and triggers `RAGPipeline.ingest_pdf()` wrapped in structured `RAGJobTrace` spans and `ExternalSourceAuditLogger` events persisted to DuckDB and JSONL. Surfaced via Subtab 7 (`📡 Dealer Harvester Fleet`) in `research_rag_tab.py`.

**Tech Stack:** Python 3.10+, Playwright (`channel="chrome"`, fallback `channel="msedge"`), DuckDB, Pydantic, Dash / Dash Bootstrap Components / Dash Mantine Components, Pytest.

## Global Constraints

- **Zero Credential Hardcoding**: Never store credentials or passwords in plaintext. Analysts type credentials interactively in the visible browser window.
- **Session State Isolation**: `config/browser_state/*.json` must be git-ignored.
- **Browser Priority**: Google Chrome primary (`channel="chrome"`), Microsoft Edge fallback (`channel="msedge"`).
- **Exact URLs**: JPMM `https://jpmm.com`, Citi Velocity `https://www.citivelocity.com/login/`, GS Marquee `https://marquee.gs.com/welcome/login/`.
- **Zero Mock / Synthetic Data Policy**: Live downloads and parsed artifacts must strictly adhere to genuine institutional schemas.
- **Non-Breaking UI**: Preserve existing 6 subtabs in `research_rag_tab.py` and AI profile badges.

---

### Task 1: RAG Job Tracing & External Source Audit Telemetry Subsystem

**Files:**
- Create: `src/rag/tracing/tracer.py`
- Create: `src/rag/audit/audit_logger.py`
- Create: `src/rag/tracing/__init__.py`
- Create: `src/rag/audit/__init__.py`
- Test: `tests/rag/test_tracing_and_audit.py`

**Interfaces:**
- Consumes: None (telemetry foundation).
- Produces:
  - `TraceSpan`: Dataclass (`span_id`, `span_name`, `status`, `start_time`, `end_time`, `duration_ms`, `input_summary`, `output_summary`, `error_message`, `stack_trace`).
  - `RAGJobTrace`: Dataclass (`trace_id`, `job_type`, `source`, `doc_id`, `status`, `start_time`, `end_time`, `duration_ms`, `initiator`, `spans`, `artifacts_created`).
  - `RAGTracer`: Context manager & API for starting jobs, wrapping spans, and persisting traces to `data/logs/rag_job_traces.jsonl` and DuckDB table `rag_job_traces` / `rag_trace_spans`.
  - `ExternalSourceAuditEvent`: Dataclass (`event_id`, `timestamp`, `source_id`, `source_name`, `action_type`, `status`, `latency_ms`, `endpoint_or_url`, `request_details`, `response_details`, `artifacts_generated`, `error_message`, `stack_trace`).
  - `ExternalSourceAuditLogger`: API for recording external network interactions to `data/logs/rag_external_audit.jsonl` and DuckDB table `external_sources_audit`.

- [ ] **Step 1: Write failing unit test for Tracing and Audit Logger**

Create `tests/rag/test_tracing_and_audit.py`:
```python
import json
import uuid
from pathlib import Path
import duckdb
import pytest

from src.rag.tracing.tracer import RAGTracer, RAGJobTrace, TraceSpan
from src.rag.audit.audit_logger import ExternalSourceAuditLogger, ExternalSourceAuditEvent


def test_rag_tracer_lifecycle(tmp_path):
    log_file = tmp_path / "test_traces.jsonl"
    db_file = tmp_path / "test_rag.duckdb"

    tracer = RAGTracer(jsonl_path=log_file, db_path=db_file)
    with tracer.start_job(job_type="PDF_INGESTION", source="jpmm", doc_id="TEST_DOC_001") as job:
        assert job.trace_id is not None
        assert job.status == "RUNNING"

        with tracer.span("docling_parse", input_data={"pages": 10}) as span:
            span.output_summary = {"markdown_len": 5000, "tables": 2}

        with tracer.span("vector_indexing") as span:
            span.output_summary = {"chunks": 25}

    assert job.status == "SUCCESS"
    assert job.duration_ms > 0
    assert len(job.spans) == 2
    assert job.spans[0].span_name == "docling_parse"
    assert job.spans[0].output_summary["markdown_len"] == 5000
    assert job.spans[1].span_name == "vector_indexing"

    # Verify JSONL
    assert log_file.exists()
    with open(log_file, "r", encoding="utf-8") as f:
        line = f.readline()
        record = json.loads(line)
        assert record["trace_id"] == job.trace_id
        assert len(record["spans"]) == 2

    # Verify DuckDB
    con = duckdb.connect(str(db_file), read_only=True)
    traces = con.execute("SELECT * FROM rag_job_traces WHERE trace_id = ?", [job.trace_id]).fetchall()
    assert len(traces) == 1
    spans = con.execute("SELECT * FROM rag_trace_spans WHERE trace_id = ?", [job.trace_id]).fetchall()
    assert len(spans) == 2
    con.close()


def test_external_source_audit_logger(tmp_path):
    log_file = tmp_path / "test_audit.jsonl"
    db_file = tmp_path / "test_rag.duckdb"

    logger = ExternalSourceAuditLogger(jsonl_path=log_file, db_path=db_file)
    event = logger.log_event(
        source_id="jpmm",
        source_name="J.P. Morgan Markets",
        action_type="REPORT_DOWNLOAD",
        status="SUCCESS",
        latency_ms=124.5,
        endpoint_or_url="https://jpmm.com/research/download/12345",
        request_details={"report_id": "12345"},
        response_details={"status_code": 200, "bytes": 102400},
        artifacts_generated=["data/raw_research/jpmm/test.pdf"],
    )

    assert event.event_id is not None
    assert log_file.exists()

    # Verify DuckDB
    con = duckdb.connect(str(db_file), read_only=True)
    rows = con.execute("SELECT source_id, action_type, status, latency_ms FROM external_sources_audit WHERE event_id = ?", [event.event_id]).fetchall()
    assert len(rows) == 1
    assert rows[0] == ("jpmm", "REPORT_DOWNLOAD", "SUCCESS", 124.5)
    con.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/rag/test_tracing_and_audit.py -v`
Expected: FAIL (ModuleNotFoundError: No module named 'src.rag.tracing').

- [ ] **Step 3: Implement `src/rag/tracing/tracer.py` and `src/rag/audit/audit_logger.py`**

Create `src/rag/tracing/tracer.py` with dataclasses, thread-local active trace context, JSONL write, and DuckDB table initialization (`rag_job_traces`, `rag_trace_spans`).
Create `src/rag/audit/audit_logger.py` with `ExternalSourceAuditEvent`, JSONL write, DuckDB table initialization (`external_sources_audit`), and query API `get_recent_audit_logs(limit, source_id, status)`.
Create `src/rag/tracing/__init__.py` and `src/rag/audit/__init__.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/rag/test_tracing_and_audit.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/rag/tracing/ src/rag/audit/ tests/rag/test_tracing_and_audit.py
git commit -m "feat(rag): add RAG job tracing and external source audit telemetry subsystem"
```

---

### Task 2: Interactive Browser Authentication & Persistent Session Manager

**Files:**
- Create: `src/rag/ingestion/portal_auth.py`
- Test: `tests/rag/test_portal_auth.py`

**Interfaces:**
- Consumes: `ExternalSourceAuditLogger` from `src.rag.audit.audit_logger`.
- Produces:
  - `BrowserChannel` (Enum: `CHROME`, `MSEDGE`).
  - `PortalAuthManager`:
    - `get_available_browsers() -> List[str]`
    - `get_storage_state_path(portal: str) -> Path`
    - `check_session_status(portal: str) -> Dict[str, Any]`
    - `launch_interactive_login(portal: str, browser_choice: str = "chrome", timeout_seconds: int = 300) -> bool`
    - `get_authenticated_context(p, portal: str, headless: bool = True, browser_choice: str = "chrome") -> Tuple[Any, bool]`

- [ ] **Step 1: Write failing unit tests for `PortalAuthManager`**

Create `tests/rag/test_portal_auth.py`:
```python
import json
import time
from pathlib import Path
import pytest
from src.rag.ingestion.portal_auth import PortalAuthManager, PORTAL_LOGIN_URLS


def test_portal_urls_defined():
    assert "jpmm" in PORTAL_LOGIN_URLS
    assert "citi" in PORTAL_LOGIN_URLS or "citi_velocity" in PORTAL_LOGIN_URLS
    assert "gs" in PORTAL_LOGIN_URLS or "gs_marquee" in PORTAL_LOGIN_URLS
    assert "jpmm.com" in PORTAL_LOGIN_URLS["jpmm"]


def test_session_status_unconfigured(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    status = mgr.check_session_status("jpmm")
    assert status["status"] == "NOT_CONFIGURED"
    assert status["cookie_count"] == 0


def test_session_status_active_and_expired(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    state_file = mgr.get_storage_state_path("jpmm")

    # Write active session (expires in 10 hours)
    future_time = time.time() + 36000
    state_data = {
        "cookies": [
            {"name": "session_token", "value": "xyz123", "domain": "jpmm.com", "expires": future_time}
        ],
        "origins": []
    }
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "ACTIVE"
    assert status["cookie_count"] == 1
    assert "hours_remaining" in status

    # Overwrite with expired session
    past_time = time.time() - 3600
    state_data["cookies"][0]["expires"] = past_time
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "EXPIRED"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/rag/test_portal_auth.py -v`
Expected: FAIL (ModuleNotFoundError: No module named 'src.rag.ingestion.portal_auth').

- [ ] **Step 3: Implement `src/rag/ingestion/portal_auth.py`**

Implement browser detection checking Chrome executable paths first (`C:\Program Files\Google\Chrome\Application\chrome.exe`), then Edge (`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`).
Implement `launch_interactive_login()` using Playwright (`headless=False`), redirect detection, storage state writing, and audit event recording. Ensure `config/browser_state/` directory is created and `.gitignore` includes `config/browser_state/*.json`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/rag/test_portal_auth.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/rag/ingestion/portal_auth.py tests/rag/test_portal_auth.py
git commit -m "feat(rag): add PortalAuthManager with Chrome/Edge interactive login bootstrap"
```

---

### Task 3: Harvester Rules Engine & Deduplication Manifest Store

**Files:**
- Create: `config/harvester_rules.yaml`
- Create: `src/rag/ingestion/rules_engine.py`
- Create: `src/rag/ingestion/manifest_store.py`
- Test: `tests/rag/test_rules_and_manifest.py`

**Interfaces:**
- Consumes: None.
- Produces:
  - `HarvesterRulesEngine`: Loads `config/harvester_rules.yaml`, evaluates if report matches author, category, or keyword watchlists, checks lookback date window.
  - `ManifestStore`: Reads/writes `data/raw_research/.manifest.json`, checks `is_duplicate(portal, report_id, sha256)` and `register_download(report_data)`.

- [ ] **Step 1: Write failing unit test for rules and manifest store**

Create `tests/rag/test_rules_and_manifest.py`:
```python
from datetime import datetime, timedelta
from pathlib import Path
import pytest
from src.rag.ingestion.rules_engine import HarvesterRulesEngine, PortalRuleConfig
from src.rag.ingestion.manifest_store import ManifestStore


def test_rules_engine_matching(tmp_path):
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        browser:
          default_channel: "chrome"
        jpmm:
          enabled: true
          author_watchlist: ["Bruce Kasman", "Joseph Lupton"]
          keyword_watchlist: ["Global Data Watch", "FOMC"]
          categories: ["Economic Research"]
          max_lookback_days: 7
          max_downloads_per_run: 5
        """
    )
    engine = HarvesterRulesEngine(config_path=rules_file)
    assert engine.is_portal_enabled("jpmm")
    assert not engine.is_portal_enabled("citi")

    recent_date = (datetime.utcnow() - timedelta(days=2)).strftime("%Y-%m-%d")
    old_date = (datetime.utcnow() - timedelta(days=15)).strftime("%Y-%m-%d")

    # Match by author
    assert engine.should_harvest("jpmm", title="Markets Today", authors=["Bruce Kasman"], category="Other", pub_date=recent_date)
    # Match by keyword
    assert engine.should_harvest("jpmm", title="FOMC Preview Note", authors=["Unknown"], category="Other", pub_date=recent_date)
    # Reject: too old
    assert not engine.should_harvest("jpmm", title="Global Data Watch", authors=["Bruce Kasman"], category="Economic Research", pub_date=old_date)
    # Reject: no match
    assert not engine.should_harvest("jpmm", title="Random Equity Note", authors=["Random"], category="Other", pub_date=recent_date)


def test_manifest_store_deduplication(tmp_path):
    store = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    assert not store.is_duplicate("jpmm", report_id="5455782", sha256="abc123hash")

    store.record_download(
        portal="jpmm",
        report_id="5455782",
        title="Global Data Watch",
        authors=["Bruce Kasman"],
        pub_date="2026-09-19",
        file_path="data/raw_research/jpmm/test.pdf",
        sha256="abc123hash"
    )

    assert store.is_duplicate("jpmm", report_id="5455782", sha256="different_hash")
    assert store.is_duplicate("jpmm", report_id="9999999", sha256="abc123hash")
    assert not store.is_duplicate("citi", report_id="5455782", sha256="another_hash")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/rag/test_rules_and_manifest.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `config/harvester_rules.yaml`, `rules_engine.py`, and `manifest_store.py`**

Create `config/harvester_rules.yaml` with the full 3-portal specification.
Implement `HarvesterRulesEngine` parsing YAML with lookback verification.
Implement `ManifestStore` with atomic file persistence and SHA-256 calculation.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/rag/test_rules_and_manifest.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add config/harvester_rules.yaml src/rag/ingestion/rules_engine.py src/rag/ingestion/manifest_store.py tests/rag/test_rules_and_manifest.py
git commit -m "feat(rag): add harvester rules engine and deduplication manifest store"
```

---

### Task 4: Polymorphic Research Harvester Fleet (JPMM, Citi, GS)

**Files:**
- Create: `src/rag/ingestion/harvesters/base.py`
- Create: `src/rag/ingestion/harvesters/jpmm.py`
- Create: `src/rag/ingestion/harvesters/citi_velocity.py`
- Create: `src/rag/ingestion/harvesters/gs_marquee.py`
- Create: `src/rag/ingestion/harvesters/__init__.py`
- Test: `tests/rag/test_harvesters.py`

**Interfaces:**
- Consumes: `PortalAuthManager`, `HarvesterRulesEngine`, `ManifestStore`, `ExternalSourceAuditLogger`.
- Produces:
  - `DiscoveredReport` dataclass (`portal`, `report_id`, `title`, `authors`, `publication_date`, `category`, `download_url_or_selector`).
  - `BasePortalHarvester` abstract class.
  - `JPMMHarvester`: Implements JPMM navigation, search, and download intercept.
  - `CitiVelocityHarvester`: Implements Citi Velocity navigation, search, and download intercept.
  - `GSMarqueeHarvester`: Implements GS Marquee navigation, search, and download intercept.

- [ ] **Step 1: Write unit tests for harvesters (with mocked Page)**

Create `tests/rag/test_harvesters.py` testing report discovery, filter matching, and download path formatting for JPMM, Citi Velocity, and GS Marquee.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/rag/test_harvesters.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `BasePortalHarvester` and concrete harvesters**

Implement `src/rag/ingestion/harvesters/base.py`, `jpmm.py`, `citi_velocity.py`, and `gs_marquee.py`.
Include safe element querying, retry logic, timeout handling, and download streams via Playwright `expect_download()`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/rag/test_harvesters.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/rag/ingestion/harvesters/ tests/rag/test_harvesters.py
git commit -m "feat(rag): implement polymorphic dealer harvester fleet for JPMM, Citi, GS"
```

---

### Task 5: Harvest Manager & Ingestion Pipeline Auto-Trigger with Trace Propagation

**Files:**
- Create: `src/rag/ingestion/harvest_manager.py`
- Create: `src/rag/ingestion/auth.py` (CLI entrypoint)
- Create: `src/rag/ingestion/harvest.py` (CLI entrypoint)
- Modify: `src/rag/pipeline.py` (inject tracing spans and trace_id linkage)
- Test: `tests/rag/test_harvest_pipeline_integration.py`

**Interfaces:**
- Consumes: `RAGTracer`, `ExternalSourceAuditLogger`, `ManifestStore`, `RAGPipeline`, `BasePortalHarvester`.
- Produces:
  - `HarvestManager.run_harvest(portal, auto_ingest=True, trace=None) -> Dict[str, Any]`
  - `HarvestManager.run_all(auto_ingest=True) -> Dict[str, Any]`
  - Extended `RAGPipeline.ingest_pdf(pdf_path, trace=None) -> Dict[str, Any]` recording child spans:
    `span:source_acquisition`, `span:document_parsing`, `span:schema_extraction`, `span:trade_normalization`, `span:vector_embedding_indexing`, `span:sidecar_generation`.
  - Sidecar JSON now containing `"trace_id"`.

- [ ] **Step 1: Write integration test for HarvestManager and Traced Pipeline**

Create `tests/rag/test_harvest_pipeline_integration.py` simulating downloading a mock PDF to `data/raw_research/jpmm/` and verifying that `HarvestManager` records the trace, spans, audit log, manifest entry, and triggers `RAGPipeline.ingest_pdf()` cleanly.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/rag/test_harvest_pipeline_integration.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `harvest_manager.py`, update `pipeline.py`, add CLI entrypoints**

Update `RAGPipeline.ingest_pdf()` in `src/rag/pipeline.py` to wrap each stage in a trace span if a `RAGTracer` / trace is provided. Add CLI commands in `src/rag/ingestion/auth.py` and `src/rag/ingestion/harvest.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/rag/test_harvest_pipeline_integration.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/rag/ingestion/harvest_manager.py src/rag/ingestion/auth.py src/rag/ingestion/harvest.py src/rag/pipeline.py tests/rag/test_harvest_pipeline_integration.py
git commit -m "feat(rag): integrate HarvestManager with RAGPipeline auto-ingest and trace propagation"
```

---

### Task 6: Dash UI Control Center, Waterfall Execution Tracer & Live Audit Console

**Files:**
- Modify: `src/dash_app/tabs/research_rag_tab.py`
- Test: `tests/rag/verify_harvester_ui.py` (Playwright E2E)

**Interfaces:**
- Consumes: `PortalAuthManager`, `HarvestManager`, `RAGTracer`, `ExternalSourceAuditLogger`, `ManifestStore`.
- Produces:
  - Subtab 7: `📡 Research Harvester Fleet` in `rag-main-tabs`.
  - Top Portal Health Cards (JPMM, Citi, GS: `🟢 Active`, `🔴 Expired`, `⚪ Not Configured`).
  - Action buttons: "🔑 Login Bootstrap (Chrome)", "▶️ Run Harvest Now", "Auto-Ingest" toggle.
  - Recent Ingestion Blotter with `Trace ID` badges.
  - Execution Waterfall / Job Trace Explorer cards with timing breakdown.
  - Real-time External Source Audit & Debug console with JSON modal.

- [ ] **Step 1: Implement Subtab 7 UI and Dash callbacks in `research_rag_tab.py`**

Add subtab, layout components, callbacks for checking session status, triggering login bootstrap, running harvests, viewing waterfall traces, and filtering audit logs.

- [ ] **Step 2: Syntax and sanity check**

Run: `python -m py_compile src/dash_app/tabs/research_rag_tab.py`
Expected: Returncode 0.

- [ ] **Step 3: Write and run Playwright E2E browser verification**

Create `tests/rag/verify_harvester_ui.py` to load Dash app at `http://localhost:8050/`, click `📡 Research Harvester Fleet` tab, assert 0 errors, assert all cards/buttons present, assert trace waterfall renders, and take screenshot `harvester_fleet_ui.png`.
Run: `python tests/rag/verify_harvester_ui.py`
Expected: 0 errors, screenshot saved.

- [ ] **Step 4: Commit**

```bash
git add src/dash_app/tabs/research_rag_tab.py tests/rag/verify_harvester_ui.py
git commit -m "feat(dash): add Research Harvester Fleet subtab with tracing waterfall and audit console"
```

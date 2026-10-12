# Research Harvester Watchlist Editor & Human-Like Pacing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable users to view and edit the author watchlist, keyword watchlist, research categories, and lookback window per dealer card via an interactive modal dialog with tag-based pills, while adding direct card-level editable human-like download pacing (20 to 120 seconds) between consecutive research PDF downloads.

**Architecture:** Extend `config/harvester_rules.yaml` and `HarvesterRulesEngine` with pacing parameters and atomic YAML mutation APIs. Add randomized analyst reading delay (`PACING_WAIT` audit event) in `BasePortalHarvester`. Integrate card-level pacing inputs and a unified Dash modal dialog featuring `dcc.Dropdown(multi=True, creatable=True)` pill dropdowns into `rag_harvester_view.py`.

**Tech Stack:** Python 3.13, Dash / Dash Bootstrap Components, Dash Iconify, PyYAML, Playwright, Pytest.

## Global Constraints

- **Exact Pacing Default**: Min 20.0s, Max 120.0s between consecutive downloads within the same harvest batch.
- **Atomic YAML Persistence**: Updates to dealer rules must update `config/harvester_rules.yaml` without corrupting YAML formatting or other dealer sections.
- **Hot-Reload**: In-memory `HarvesterRulesEngine` instances must reload immediately upon configuration changes without requiring Dash server restart.
- **Zero Frontend Errors**: All Dash layouts, callbacks, and modals must maintain 0 `.dash-fe-error` across all 7 subtabs.
- **Preserve Existing Tests**: All 69 existing tests in `tests/rag/` must remain passing.

---

### Task 1: Configuration Schema & Rules Engine Persistence

**Files:**
- Modify: `config/harvester_rules.yaml:12-117`
- Modify: `src/rag/ingestion/rules_engine.py:34-115`
- Test: `tests/rag/test_rules_and_manifest.py`

**Interfaces:**
- Consumes: `HarvesterRulesEngine`, `PortalRuleConfig`
- Produces: `PortalRuleConfig.min_download_interval_sec`, `PortalRuleConfig.max_download_interval_sec`, `HarvesterRulesEngine.save_portal_config(portal: str, **kwargs) -> PortalRuleConfig`

- [ ] **Step 1: Write failing tests for pacing config and save_portal_config**

Add tests to `tests/rag/test_rules_and_manifest.py`:
```python
def test_pacing_config_defaults_and_save(tmp_path):
    """Verifies PortalRuleConfig loads min/max download interval and save_portal_config updates YAML."""
    test_yaml = tmp_path / "rules.yaml"
    test_yaml.write_text("""
jpmm:
  enabled: true
  name: "J.P. Morgan Markets"
  login_url: "https://jpmm.com"
  research_url: "https://markets.jpmorgan.com/research/CFP?page=home"
  min_download_interval_sec: 25.0
  max_download_interval_sec: 90.0
  categories: ["Economic Research"]
  author_watchlist: ["Bruce Kasman"]
  keyword_watchlist: ["FOMC"]
  max_lookback_days: 14
  max_downloads_per_run: 20
""", encoding="utf-8")

    engine = HarvesterRulesEngine(config_path=test_yaml)
    cfg = engine.get_portal_config("jpmm")
    assert cfg is not None
    assert cfg.min_download_interval_sec == 25.0
    assert cfg.max_download_interval_sec == 90.0

    # Test updating and saving config
    updated = engine.save_portal_config(
        "jpmm",
        author_watchlist=["Bruce Kasman", "Mislav Matejka"],
        keyword_watchlist=["FOMC", "Equity Strategy"],
        min_download_interval_sec=30.0,
        max_download_interval_sec=100.0,
    )
    assert updated.min_download_interval_sec == 30.0
    assert "Mislav Matejka" in updated.author_watchlist
    assert "Equity Strategy" in updated.keyword_watchlist

    # Verify reloaded from disk
    engine2 = HarvesterRulesEngine(config_path=test_yaml)
    cfg2 = engine2.get_portal_config("jpmm")
    assert cfg2.min_download_interval_sec == 30.0
    assert "Mislav Matejka" in cfg2.author_watchlist
```

- [ ] **Step 2: Run pytest to verify tests fail**

Run: `pytest tests/rag/test_rules_and_manifest.py::test_pacing_config_defaults_and_save -v`
Expected: FAIL (`AttributeError` or missing parameters)

- [ ] **Step 3: Implement pacing fields and save_portal_config**

In `src/rag/ingestion/rules_engine.py`:
- Update `PortalRuleConfig` dataclass:
  ```python
  min_download_interval_sec: float = 20.0
  max_download_interval_sec: float = 120.0
  ```
  And in `from_dict`:
  ```python
  min_download_interval_sec=float(data.get("min_download_interval_sec", 20.0)),
  max_download_interval_sec=float(data.get("max_download_interval_sec", 120.0)),
  ```
- Implement `save_portal_config(self, portal: str, **kwargs) -> PortalRuleConfig`:
  - Normalize portal name.
  - Read existing raw YAML from `self.config_path`.
  - Update portal dict with kwargs (ensuring lists and floats).
  - Write atomically to a temp file and replace `self.config_path`.
  - Call `self.load_config()` to refresh `self._portal_configs`.
  - Return updated `PortalRuleConfig`.
- In `config/harvester_rules.yaml`:
  Add `min_download_interval_sec: 20` and `max_download_interval_sec: 120` to `jpmm`, `citi`, and `gs` sections.

- [ ] **Step 4: Run pytest to verify tests pass**

Run: `pytest tests/rag/test_rules_and_manifest.py -v`
Expected: PASS (all tests green)

- [ ] **Step 5: Commit**

```bash
git add config/harvester_rules.yaml src/rag/ingestion/rules_engine.py tests/rag/test_rules_and_manifest.py
git commit -m "feat(rag): add pacing configuration and save_portal_config API in rules engine"
```

---

### Task 2: Human-Like Pacing in Base Harvester Fleet

**Files:**
- Modify: `src/rag/ingestion/harvesters/base.py:215-280`
- Test: `tests/rag/test_harvesters.py`

**Interfaces:**
- Consumes: `HarvesterRulesEngine.get_portal_config()`, `ExternalSourceAuditLogger.log_event()`
- Produces: `PACING_WAIT` audit events, randomized sleep between downloads

- [ ] **Step 1: Write failing test for harvester human-like pacing**

Add test to `tests/rag/test_harvesters.py`:
```python
def test_harvester_human_pacing_between_downloads(tmp_path, monkeypatch):
    """Verifies that BasePortalHarvester applies human-like sleep and logs PACING_WAIT for multi-download batches."""
    out_dir = tmp_path / "pacing_test"
    rules_mock = MagicMock(spec=HarvesterRulesEngine)
    portal_cfg = PortalRuleConfig(
        enabled=True,
        min_download_interval_sec=20.0,
        max_download_interval_sec=60.0
    )
    rules_mock.get_portal_config.return_value = portal_cfg
    rules_mock.should_harvest.return_value = True

    audit_mock = MagicMock(spec=ExternalSourceAuditLogger)
    manifest_mock = MagicMock(spec=ManifestStore)
    manifest_mock.is_duplicate.return_value = False

    harvester = JPMMHarvester(
        rules_engine=rules_mock,
        audit_logger=audit_mock,
        manifest_store=manifest_mock,
        output_dir=out_dir,
    )

    r1 = DiscoveredReport(portal="jpmm", report_id="101", title="Report One", download_url_or_selector="https://jpmm.com/101")
    r2 = DiscoveredReport(portal="jpmm", report_id="102", title="Report Two", download_url_or_selector="https://jpmm.com/102")

    sleep_calls = []
    monkeypatch.setattr("time.sleep", lambda s: sleep_calls.append(s))

    # Mock download_report to return a fake path
    def fake_dl(page, r):
        p = out_dir / f"{r.report_id}.pdf"
        p.write_bytes(b"%PDF-1.4 test")
        return p
    monkeypatch.setattr(harvester, "download_report", fake_dl)
    monkeypatch.setattr(harvester, "discover_reports", lambda page, limit: [r1, r2])

    page_mock = MagicMock()
    page_mock.url = "https://markets.jpmorgan.com/research/CFP?page=home"
    monkeypatch.setattr(harvester, "navigate_to_research", lambda p: True)

    downloaded = harvester.harvest_new_reports(page=page_mock, max_reports=2)
    assert len(downloaded) == 2
    # Verify sleep was called for the 2nd report with delay in [20, 60]
    assert len(sleep_calls) == 1
    assert 20.0 <= sleep_calls[0] <= 60.0

    # Verify audit event logged for PACING_WAIT
    pacing_events = [call for call in audit_mock.log_event.call_args_list if call.kwargs.get("action_type") == "PACING_WAIT"]
    assert len(pacing_events) == 1
    assert pacing_events[0].kwargs.get("status") == "SUCCESS"
```

- [ ] **Step 2: Run pytest to verify test fails**

Run: `pytest tests/rag/test_harvesters.py::test_harvester_human_pacing_between_downloads -v`
Expected: FAIL (`AssertionError: assert len(sleep_calls) == 1` with 0 calls)

- [ ] **Step 3: Implement pacing logic in BasePortalHarvester**

In `src/rag/ingestion/harvesters/base.py`:
- In `harvest_new_reports()`:
  - Query `pcfg = self.rules_engine.get_portal_config(self.portal_id)`
  - Determine `min_sec = getattr(pcfg, "min_download_interval_sec", 20.0) if pcfg else 20.0`
  - Determine `max_sec = getattr(pcfg, "max_download_interval_sec", 120.0) if pcfg else 120.0`
  - In loop `for idx, r in enumerate(filtered):`:
    ```python
    if idx > 0 and max_sec > 0:
        pacing_sec = random.uniform(min_sec, max(min_sec, max_sec))
        logger.info(f"[{self.portal_id}] Human-like pacing: waiting {pacing_sec:.1f}s before downloading next report...")
        self.audit_logger.log_event(
            source_id=self.portal_id,
            source_name=self.portal_name,
            action_type="PACING_WAIT",
            status="SUCCESS",
            latency_ms=pacing_sec * 1000.0,
            endpoint_or_url=r.download_url_or_selector,
            request_details={"report_id": r.report_id, "pacing_sec": pacing_sec},
        )
        time.sleep(pacing_sec)
    ```

- [ ] **Step 4: Run pytest to verify test passes**

Run: `pytest tests/rag/test_harvesters.py -v`
Expected: PASS (all 10 harvester tests green)

- [ ] **Step 5: Commit**

```bash
git add src/rag/ingestion/harvesters/base.py tests/rag/test_harvesters.py
git commit -m "feat(rag): add randomized human-like pacing delay and audit telemetry between downloads"
```

---

### Task 3: Card-Level Inline Pacing Controls & Rules Configuration Modal UI

**Files:**
- Modify: `src/dash_app/components/rag_harvester_view.py:220-330`
- Modify: `src/dash_app/tabs/research_rag_tab.py:450-550`

**Interfaces:**
- Consumes: `HarvesterRulesEngine.get_portal_config()`, `HarvesterRulesEngine.save_portal_config()`
- Produces: Inline card pacing inputs (`card-pacing-min-{pid}`, `card-pacing-max-{pid}`, `btn-save-card-pacing-{pid}`), Configuration button (`btn-config-{pid}`), Modal (`harvester-rules-modal`), Dash callbacks for modal open, modal save, and card inline pacing save.

- [ ] **Step 1: Update Card Layout with Inline Pacing & Configure Button**

In `src/dash_app/components/rag_harvester_view.py` inside `render_portal_health_cards()`:
- Read `pacing_min = getattr(pcfg, "min_download_interval_sec", 20.0) if pcfg else 20.0`
- Read `pacing_max = getattr(pcfg, "max_download_interval_sec", 120.0) if pcfg else 120.0`
- Add inline pacing control row to card body:
  - Label: `Timer icon` + `Download Pacing:`
  - Min input: `dbc.Input(id=f"card-pacing-min-{pid}", type="number", value=int(pacing_min), min=0, max=600, step=1, size="sm", style={"width": "68px"})`
  - Max input: `dbc.Input(id=f"card-pacing-max-{pid}", type="number", value=int(pacing_max), min=1, max=600, step=1, size="sm", style={"width": "68px"})`
  - Save button: `dbc.Button(DashIconify(icon="carbon:save", width=14), id=f"btn-save-card-pacing-{pid}", color="secondary", outline=True, size="sm")`
- Add action button:
  - `dbc.Button([DashIconify(icon="carbon:settings-adjust", className="me-1"), "Configure Rules & Watchlist"], id=f"btn-config-{pid}", color="info", outline=True, size="sm", className="w-100 mb-2")`

- [ ] **Step 2: Build Reusable Watchlist & Rules Modal**

In `src/dash_app/components/rag_harvester_view.py`:
- Add `render_rules_modal() -> dbc.Modal`:
  - `dbc.ModalHeader(html.H5(id="modal-rules-title", className="fw-bold mb-0 text-light"))`
  - `dbc.ModalBody`:
    - Hidden store: `dcc.Store(id="modal-rules-portal-id")`
    - Feedback alert: `html.Div(id="modal-rules-feedback-banner")`
    - Switch: `dbc.Switch(id="modal-rules-enabled", label="Portal Enabled in Harvester Fleet", value=True)`
    - Form groups:
      - **Monitored Strategists (Author Watchlist)**: `dcc.Dropdown(id="modal-rules-authors", multi=True, creatable=True, placeholder="Type author name and press Enter to add...")`
      - **Title Keyword Watchlist**: `dcc.Dropdown(id="modal-rules-keywords", multi=True, creatable=True, placeholder="Type keyword and press Enter to add...")`
      - **Research Categories**: `dcc.Dropdown(id="modal-rules-categories", multi=True, creatable=True, placeholder="Type category and press Enter to add...")`
      - Row with **Lookback Window (days)**: `dbc.Input(id="modal-rules-lookback", type="number")` and **Max Batch Cap**: `dbc.Input(id="modal-rules-max-downloads", type="number")`
      - Row with **Pacing Min (s)** and **Pacing Max (s)**
  - `dbc.ModalFooter`:
    - `dbc.Button("Cancel", id="btn-cancel-rules-modal", color="secondary", outline=True)`
    - `dbc.Button([DashIconify(icon="carbon:save", className="me-1"), "Save & Apply Rules"], id="btn-save-rules-modal", color="success", className="fw-semibold")`
- Add `render_rules_modal()` to top-level `render_harvester_fleet_view()`.

- [ ] **Step 3: Implement Dash Callbacks for Modal & Pacing Persistence**

In `src/dash_app/tabs/research_rag_tab.py`:
1. `open_rules_modal`:
   - Inputs: `[Input(f"btn-config-{p['id']}", "n_clicks") for p in PORTALS]`
   - Determines triggered portal ID.
   - Loads `PortalRuleConfig` from `HarvesterRulesEngine`.
   - Populates pill dropdown options and values for authors, keywords, and categories.
   - Populates lookback, max_downloads, and pacing numbers.
   - Returns `is_open = True`, title, options, values.
2. `save_rules_modal`:
   - Input: `Input("btn-save-rules-modal", "n_clicks")`
   - State: portal ID, enabled, authors, keywords, categories, lookback, max_downloads, pacing min/max.
   - Calls `HarvesterRulesEngine().save_portal_config(...)`.
   - Closes modal (`is_open = False`), triggers card container refresh.
3. `save_card_pacing`:
   - Inputs: `[Input(f"btn-save-card-pacing-{p['id']}", "n_clicks") for p in PORTALS]`
   - State: min and max delay values from card inputs.
   - Calls `HarvesterRulesEngine().save_portal_config(...)` updating `min_download_interval_sec` and `max_download_interval_sec`.
   - Renders success feedback notice.

- [ ] **Step 4: Verify Python syntax and py_compile**

Run:
`python -m py_compile src/dash_app/components/rag_harvester_view.py`
`python -m py_compile src/dash_app/tabs/research_rag_tab.py`
Expected: 0 errors

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/components/rag_harvester_view.py src/dash_app/tabs/research_rag_tab.py
git commit -m "feat(dash): add card inline pacing controls and interactive watchlist modal editor"
```

---

### Task 4: E2E Playwright Verification & Visual Evidence

**Files:**
- Modify: `tests/rag/verify_harvester_ui.py`
- Test: `tests/rag/verify_harvester_ui.py`
- Artifact: `harvester_fleet_ui.png`

**Interfaces:**
- Consumes: Running Dash server on port 8050 (`http://localhost:8050/research-rag`)
- Produces: Automated verification assertions, updated screenshot artifact

- [ ] **Step 1: Update verify_harvester_ui.py with pacing & modal assertions**

In `tests/rag/verify_harvester_ui.py`:
- Assert inline pacing input fields (`card-pacing-min-jpmm`, `card-pacing-max-jpmm`) are visible with default values (e.g. 20 and 120).
- Click `btn-config-jpmm` ("Configure Rules & Watchlist").
- Assert modal `harvester-rules-modal` becomes visible.
- Assert tag-based dropdowns (`modal-rules-authors`, `modal-rules-keywords`) render pill badges.
- Click `btn-cancel-rules-modal` and assert modal closes cleanly.
- Assert 0 `.dash-fe-error`.
- Save screenshot to `harvester_fleet_ui.png`.

- [ ] **Step 2: Run verification script**

Run: `python tests/rag/verify_harvester_ui.py`
Expected: "ALL VERIFICATION CHECKS PASSED SUCCESSFULLY (100% GREEN)!" and 0 frontend errors.

- [ ] **Step 3: Run full RAG test suite**

Run: `pytest tests/rag/ -v`
Expected: 100% PASS (all unit, integration, and E2E tests passing).

- [ ] **Step 4: Commit**

```bash
git add tests/rag/verify_harvester_ui.py harvester_fleet_ui.png tests/rag/harvester_fleet_ui.png
git commit -m "test(dash): verify card inline pacing controls and interactive watchlist modal editor"
```

---

## Plan Review Checklist

1. **Spec Coverage**:
   - Card-level pacing inputs editable directly on each card: covered in Task 3.
   - Pacing range 20 to 120s between downloads: covered in Task 1 & 2.
   - Interactive tag-based dropdown pills for authors & keywords in modal: covered in Task 3.
   - Atomic YAML persistence: covered in Task 1.
   - E2E Playwright verification & screenshot: covered in Task 4.
2. **No Placeholders**: All code snippets, commands, file paths, and assertions are explicit and concrete.
3. **Type Consistency**: `min_download_interval_sec`, `max_download_interval_sec`, `PortalRuleConfig`, and `HarvesterRulesEngine.save_portal_config` are consistent across tasks.

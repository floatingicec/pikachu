# Technical Specification: Research Harvester Watchlist Editor & Human-Like Pacing

- **Author**: Antigravity Assistant & Trading Quantitative Strategy Team
- **Date**: 2026-10-13
- **Status**: Draft / Under Review
- **Subsystem**: RAG Ingestion / Harvester Fleet UI (`src/dash_app/components/rag_harvester_view.py`, `src/rag/ingestion/rules_engine.py`, `src/rag/ingestion/harvesters/base.py`, `config/harvester_rules.yaml`)

---

## 1. Overview & Objectives

This specification enhances the **Research Harvester Fleet** control center in the Dash UI (`research-rag` tab, Subtab 7) with two primary capabilities:

1. **Card-Level & Modal Watchlist / Keyword Editor**:
   - Enable users to view, add, edit, and delete monitored strategists (**Author Watchlist**), title keywords (**Keyword Watchlist**), research categories, and lookback settings per institutional portal (JPMM, Citi Velocity, GS Marquee).
   - Use tag-based pill dropdowns (`dcc.Dropdown(multi=True, creatable=True)`) allowing users to click `x` to remove items or type new names/keywords and press <kbd>Enter</kbd> to add pill tags dynamically.
   - Persist updates atomically to `config/harvester_rules.yaml` and hot-reload `HarvesterRulesEngine` in memory.
2. **Card-Level Editable Human-Like Pacing**:
   - Provide direct card-level inputs for **Min Delay (s)** and **Max Delay (s)** between consecutive research downloads.
   - Default pacing range: **20 to 120 seconds**, mimicking the natural reading and browsing behavior of an institutional macro analyst.
   - Apply randomized delays (`random.uniform(min_sec, max_sec)`) during multi-document harvest runs in `BasePortalHarvester.harvest_new_reports()` to prevent anti-bot detection and WAF rate limits.
   - Emit `PACING_WAIT` audit telemetry events into `ExternalSourceAuditLogger` for end-to-end visibility in the Live Audit Console.

---

## 2. Architecture & Data Flow

```mermaid
flowchart TD
    subgraph UI ["Dash UI (Subtab 7: Research Harvester Fleet)"]
        Card["Dealer Health Card<br/>(JPMM / Citi / GS)"]
        PacingInput["Card Inline Pacing Editor<br/>Min: [20]s  ~  Max: [120]s"]
        ConfigBtn["⚙️ Configure Rules Button"]
        Modal["Rule Configuration Modal<br/>- Authors (Pills)<br/>- Keywords (Pills)<br/>- Categories (Pills)<br/>- Lookback & Batch Cap<br/>- Pacing (Min/Max s)"]
    end

    subgraph Backend ["Harvester Engine & Telemetry"]
        RulesEngine["HarvesterRulesEngine<br/>(rules_engine.py)"]
        YAML["config/harvester_rules.yaml"]
        Harvester["BasePortalHarvester<br/>(base.py)"]
        AuditLogger["ExternalSourceAuditLogger<br/>(audit_logger.py)"]
    end

    Card --> PacingInput
    Card --> ConfigBtn
    ConfigBtn --> Modal
    PacingInput -- "Inline Save / Blur" --> RulesEngine
    Modal -- "Save & Apply" --> RulesEngine
    RulesEngine -- "Atomic Write" --> YAML
    RulesEngine -- "Hot Reload" --> RulesEngine
    RulesEngine --> Harvester
    Harvester -- "Human Delay (20-120s)" --> Harvester
    Harvester -- "PACING_WAIT event" --> AuditLogger
```

---

## 3. Detailed Component Specifications

### 3.1 YAML Configuration Schema (`config/harvester_rules.yaml`)
Each portal section is extended with `min_download_interval_sec` and `max_download_interval_sec`:
```yaml
jpmm:
  enabled: true
  name: "J.P. Morgan Markets"
  login_url: "https://jpmm.com"
  research_url: "https://markets.jpmorgan.com/research/CFP?page=home"
  min_download_interval_sec: 20.0
  max_download_interval_sec: 120.0
  categories:
    - "Economic Research"
    - "Global Asset Allocation"
    - "Equity Strategy"
    ...
  author_watchlist:
    - "Bruce Kasman"
    - "Mislav Matejka"
    ...
  keyword_watchlist:
    - "Global Data Watch"
    - "Equity Strategy"
    ...
  max_lookback_days: 14
  max_downloads_per_run: 20
```

### 3.2 Rules Engine Extension (`src/rag/ingestion/rules_engine.py`)
1. **`PortalRuleConfig` Dataclass**:
   ```python
   @dataclass
   class PortalRuleConfig:
       ...
       min_download_interval_sec: float = 20.0
       max_download_interval_sec: float = 120.0
   ```
2. **`save_portal_config(portal, config_dict)`**:
   - Atomically updates the YAML configuration file on disk.
   - Refreshes in-memory dictionary `self._portal_configs[canonical]`.
   - Returns the updated `PortalRuleConfig`.

### 3.3 Human-Like Pacing in Base Harvester (`src/rag/ingestion/harvesters/base.py`)
In `BasePortalHarvester.harvest_new_reports()`:
```python
cfg = self.rules_engine.get_portal_config(self.portal_id)
min_delay = getattr(cfg, "min_download_interval_sec", 20.0) if cfg else 20.0
max_delay = getattr(cfg, "max_download_interval_sec", 120.0) if cfg else 120.0

for idx, r in enumerate(filtered):
    # Apply human-like pacing before 2nd and subsequent downloads
    if idx > 0 and max_delay > 0:
        pacing_sec = random.uniform(min_delay, max(min_delay, max_delay))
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
    
    # Execute download...
```

### 3.4 Card-Level UI Controls (`src/dash_app/components/rag_harvester_view.py`)
In each dealer health card:
1. **Inline Pacing Control Row**:
   ```python
   html.Div([
       html.Div([
           DashIconify(icon="carbon:timer", className="me-1 text-warning"),
           html.Small("Download Pacing:", className="fw-semibold text-light me-2"),
       ], className="d-flex align-items-center mb-1"),
       html.Div([
           html.Span("Min", className="small text-muted me-1"),
           dbc.Input(
               id=f"card-pacing-min-{pid}",
               type="number",
               value=pacing_min,
               min=0,
               max=600,
               step=1,
               size="sm",
               className="me-2 text-center",
               style={"width": "68px"},
           ),
           html.Span("to", className="small text-muted me-2"),
           html.Span("Max", className="small text-muted me-1"),
           dbc.Input(
               id=f"card-pacing-max-{pid}",
               type="number",
               value=pacing_max,
               min=1,
               max=600,
               step=1,
               size="sm",
               className="me-2 text-center",
               style={"width": "68px"},
           ),
           html.Span("sec", className="small text-muted me-2"),
           dbc.Button(
               DashIconify(icon="carbon:save", width=14),
               id=f"btn-save-card-pacing-{pid}",
               color="secondary",
               size="sm",
               outline=True,
               title="Save Pacing",
           ),
       ], className="d-flex align-items-center"),
   ], className="mb-3 p-2 bg-dark bg-opacity-50 rounded border border-secondary border-opacity-25")
   ```
2. **Action Buttons in Card**:
   - `btn-config-{pid}`: "Configure Rules & Watchlist" (secondary outline, opens modal).
   - `btn-login-{pid}`: 1-click bootstrap login (primary).
   - `btn-harvest-{pid}`: Manual trigger single harvest (secondary).

### 3.5 Watchlist Configuration Modal Dialog
A single reusable modal with dynamic title and contents:
- **Title**: `⚙️ Configure Rules & Watchlist: {Dealer Name}`
- **Portal Enabled**: `dbc.Switch(id="modal-rules-enabled")`
- **Monitored Strategists (Author Watchlist)**:
  `dcc.Dropdown(id="modal-rules-authors", multi=True, creatable=True, placeholder="Type author name and press Enter to add...")`
- **Title Keyword Watchlist**:
  `dcc.Dropdown(id="modal-rules-keywords", multi=True, creatable=True, placeholder="Type keyword and press Enter to add...")`
- **Research Categories**:
  `dcc.Dropdown(id="modal-rules-categories", multi=True, creatable=True, placeholder="Type category and press Enter to add...")`
- **Lookback Window & Batch Cap**:
  `dbc.Input(id="modal-rules-lookback", type="number")` and `dbc.Input(id="modal-rules-max-downloads", type="number")`
- **Pacing Delay**:
  `dbc.Input(id="modal-rules-pacing-min", type="number")` and `dbc.Input(id="modal-rules-pacing-max", type="number")`
- **Action Buttons**:
  - `btn-cancel-rules-modal`: Dismiss without saving.
  - `btn-save-rules-modal`: Save to YAML, reload engine, update cards, close modal.

---

## 4. Error Handling & Edge Cases

1. **Negative or Inverted Pacing**:
   - If `min_delay > max_delay`, automatically swap or adjust `max_delay = max(min_delay, max_delay)`.
2. **YAML Format Preservation**:
   - Safely update specific portal dictionary keys without corrupting comments or other portals.
3. **Empty Watchlist Handling**:
   - If user clears all authors or keywords, require category matching to prevent harvesting random unrelated documents.
4. **Thread Safety**:
   - Hot-reloading of `HarvesterRulesEngine` config is thread-safe across Dash callbacks and background harvesting workers.

---

## 5. Verification Plan

1. **Unit & Integration Tests (`tests/rag/test_rules_and_manifest.py`)**:
   - Verify `PortalRuleConfig` parses `min_download_interval_sec` and `max_download_interval_sec`.
   - Verify `save_portal_config` updates YAML and in-memory config correctly.
   - Verify `BasePortalHarvester` human-like pacing logic with mocked sleep.
2. **UI Verification (`tests/rag/verify_harvester_ui.py`)**:
   - Verify modal opens upon clicking `Configure Rules & Watchlist` on any card.
   - Verify adding and removing tags in pill dropdowns.
   - Verify card inline pacing inputs update and persist.
   - Verify 0 frontend errors (`.dash-fe-error`).

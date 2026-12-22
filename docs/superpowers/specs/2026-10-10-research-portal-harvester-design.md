# Phase 3: Authenticated Sell-Side Research Harvester Fleet & External Source Audit Specification

---

## 🎯 Executive Overview & Goals

Phase 3 establishes an enterprise-grade automated research harvesting engine for the Pikachu Macro & Rates RAG platform. It automates the discovery, downloading, and indexing of institutional sell-side research PDFs across **six primary dealer portals** (updated 2026-12-18):
1. **J.P. Morgan Markets (JPMM)** (`jpmm.com` + MyAlert subscriptions)
2. **Citi Velocity** (`citivelocity.com` + MarketBuzz custom tabs/signals)
3. **Goldman Sachs Marquee** (`marquee.gs.com`, headed Chrome + silent SSO refresh + `my-content.html` / `following.html` subscriptions)
4. **BNP Paribas Markets 360** (`markets360.bnpparibas.com`, `PUT research_documents` API + `/evo/slink/` PDFs + `myFeed` subscriptions)
5. **Deutsche Bank Research** (`research.db.com`, `GET /research/api/1.0/research/latest` + `namedFileProxy` PDFs + `/alerts/saved` periodical/topic subscriptions)
6. **Morgan Stanley Matrix** (`ny.matrix.ms.com`, `portal-content-service` + `frontmatter` PDFs + `subscriptionservice/v3/get`)

### Key Pillars
* **Interactive 1-Click Browser Login Bootstrap**: Solves enterprise SSO, MFA, push approvals, and hardware tokens by launching a visible browser DOM window (**Google Chrome** primary, **Microsoft Edge** fallback; `auto_close_on_url=False` so the user completes MFA at their own pace) or importing cookies/cURL. Captures session storage, cookies, and tokens into persistent state files (`config/browser_state/{portal}_auth.json`).
* **Subscription-Aware Discovery, Declarative Recipes & 4-Layer Deduplication**: Combines each portal's live research feed, live user subscription list (`discover_subscription_reports()`), watchlist search, and optional YAML recipes (`config/harvester_recipes/<portal>.yaml`, recorded via **Teach Navigation**). Deduplicates across `report_id`, normalized title, `.manifest.json`, and post-download SHA-256 checksums.
* **Organic Human-Like Download Pacing**: Enforces right-skewed Beta(2.0, 3.2) dwell delays (`35s–180s` configurable per portal), initial 2.5–6.5s page-glance pauses, subtle smooth scroll jitter, and 8–22s inter-portal switch delays across all 6 downloaders, logging every wait as `PACING_WAIT`.
* **Automated 4-Stage Ingestion**: Automatically detects newly downloaded PDFs, checks deduplication manifests, and routes files through `RAGPipeline.ingest_pdf()` for parsing, chart extraction, trade normalization, vector indexing into DuckDB, and sidecar generation.
* **Comprehensive External Source Audit & Debug Logging**: Maintains a granular, structured audit trail of every interaction with external portals and catalog sources (authentication, queries, responses, downloads, pacing waits, selector drift bundles, errors, latency, and sha256 checksums) viewable directly in the Dash UI.
* **Dash UI Control Center**: Embeds a dedicated "📡 Dealer Harvester Fleet" management subtab into `/research-rag` featuring a persistent **Last Fleet Run** fetched-report summary strip, per-dealer fetched/stored counts, 1-click Login/Harvest/Cookie Import/Teach Navigation/Recipe YAML editor, Execution Waterfall, and live audit log inspection.

---

## 🏛️ System Architecture

```
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                               1. AUTHENTICATION & SESSION PERSISTENCE                                  │
│  User triggers: Dash UI button or CLI (`python -m src.rag.ingestion.auth --portal jpmm --browser chrome`) │
│                                                                                                        │
│   ┌───────────────────────────────────────────────────────────────────────────────────────────────┐    │
│   │ Visible Browser DOM (Google Chrome primary, Microsoft Edge fallback)                          │    │
│   │ • Launches Playwright with `headless=False`                                                   │    │
│   │ • Navigates to dealer login URL (jpmm.com, citivelocity.com/login/, marquee.gs.com)           │    │
│   │ • Analyst manually solves SSO credentials, 2FA, OTP, or push notification                    │    │
│   └───────────────────────────────────────────────┬───────────────────────────────────────────────┘    │
│                                                   │                                                    │
│   Detected Successful Login / Confirmation        │                                                    │
│   │                                               ▼                                                    │
│   └─────────────────────────────► Capture & Save Storage State:                                        │
│                                   `config/browser_state/{portal}_auth.json`                            │
│                                   (Cookies, local/session storage, expiry metadata)                    │
└───────────────────────────────────────────────────┬────────────────────────────────────────────────────┘
                                                    │
                                                    ▼
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                               2. HEADLESS HARVESTER FLEET & RULES ENGINE                               │
│  Configuration: `config/harvester_rules.yaml` (Watchlists: authors, categories, keywords, lookback)   │
│                                                                                                        │
│        ┌───────────────────────────────┬───────────────────────────────┐                               │
│        ▼                               ▼                               ▼                               │
│  ┌─────────────────────────┐     ┌─────────────────────────┐     ┌─────────────────────────┐           │
│  │      JPMMHarvester      │     │  CitiVelocityHarvester  │     │   GSMarqueeHarvester    │           │
│  │  Feed: Macro, Strategy, │     │  Feed: Global Macro,    │     │  Feed: Global Inv. Res. │           │
│  │  Global Data Watch      │     │  Rates & FX Strategy    │     │  (GIR), FICC Strategy   │           │
│  └────────────┬────────────┘     └────────────┬────────────┘     └────────────┬────────────┘           │
│               └───────────────────────────────┼───────────────────────────────┘                        │
│                                               ▼                                                        │
│                     Deduplication Gate (`data/raw_research/.manifest.json`)                            │
│                     • Skips already downloaded or indexed report IDs                                   │
│                     • Captures new PDF streams via Playwright `expect_download()`                      │
│                     • Saves to `data/raw_research/{portal}/{date}_{slug}_{id}.pdf`                     │
└───────────────────────────────────────────────┬────────────────────────────────────────────────────────┘
                                                │
                                                ▼
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                3. AUTOMATED RAG INGESTION PIPELINE                                     │
│  Auto-triggered via `RAGPipeline.ingest_pdf(pdf_path)`:                                                │
│  • Stage 1/4: Docling parser -> Structured Markdown, text chunks, and tables                          │
│  • Stage 2/4: ReportExtractor & TradeNormalizer -> PnL / MTM trade blotter formulas                   │
│  • Stage 3/4: VectorIndex -> 768-dim embeddings indexed into DuckDB (`data/db/research_rag.duckdb`)   │
│  • Stage 4/4: SidecarStore -> Generates zero-latency precomputed sidecars (`data/processed/{doc_id}`) │
└───────────────────────────────────────────────┬────────────────────────────────────────────────────────┘
                                                │
                                                ▼
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                        4. EXTERNAL SOURCE AUDIT & DEBUG LOGGER (ZERO BLIND SPOTS)                      │
│  Structured Audit Trails:                                                                              │
│  • Log file: `logs/rag_external_sources.log` (Rotating human-readable log)                             │
│  • JSONL Store: `data/logs/rag_external_audit.jsonl` (High-fidelity telemetry records)                 │
│  • DuckDB Audit Table: `external_sources_audit` (Fast SQL queries from Dash UI)                        │
│  Captures:                                                                                             │
│  • Timestamp, Source (`jpmm`, `citi`, `gs`, `fred`, etc.), Action (`AUTH`, `DISCOVERY`, `DOWNLOAD`)   │
│  • HTTP/Network status, URL endpoints, request payload, response status & latency                      │
│  • Downloaded file path, byte size, sha256 checksum                                                    │
│  • Errors, auth expiries, anti-bot challenge occurrences, and stack traces                             │
└───────────────────────────────────────────────┬────────────────────────────────────────────────────────┘
                                                │
                                                ▼
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                   5. DASH CONTROL CENTER & LOG VIEWER                                  │
│  Route: `/research-rag` -> Subtab 7: `📡 Dealer Harvester Fleet`                                       │
│  • Health Badges: JPMM (🟢/🔴), Citi Velocity (🟢/🔴), GS Marquee (🟢/🔴)                              │
│  • 1-Click Actions: "🔑 Login Bootstrap (Chrome)", "▶️ Run Harvest Now", Auto-Ingest Toggle            │
│  • Live Audit Console: Filterable real-time table of all external actions, latencies, and errors        │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🔧 Component Specifications

### 1. Authentication Manager (`src/rag/ingestion/portal_auth.py`)

#### Browser Selection & Path Resolution
1. **Primary**: Google Chrome (`channel="chrome"`).
   - Searches `C:\Program Files\Google\Chrome\Application\chrome.exe` and `C:\Program Files (x86)\Google\Chrome\Application\chrome.exe`.
2. **Fallback**: Microsoft Edge (`channel="msedge"`).
   - Searches `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` and `C:\Program Files\Microsoft\Edge\Application\msedge.exe`.

#### API Contracts
```python
class PortalAuthManager:
    """Manages browser sessions, storage state files, and authentication health."""

    def __init__(self, browser_state_dir: Optional[Path] = None):
        self.state_dir = browser_state_dir or Path("config/browser_state")
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def launch_interactive_login(
        self,
        portal: str,
        browser_choice: str = "chrome",
        timeout_seconds: int = 300,
    ) -> bool:
        """
        Launches a visible browser window (Chrome primary, Edge fallback)
        to the target dealer login URL. Waits for successful login completion,
        saves context storage state, and logs the audit event.
        """
        ...

    def get_authenticated_context(
        self,
        playwright_instance,
        portal: str,
        headless: bool = True,
        browser_choice: str = "chrome",
    ) -> Tuple[BrowserContext, bool]:
        """
        Instantiates a browser context loaded with stored cookies/tokens.
        Returns (context, is_valid).
        """
        ...

    def check_session_status(self, portal: str) -> Dict[str, Any]:
        """
        Returns {
            "portal": portal,
            "status": "ACTIVE" | "EXPIRED" | "NOT_CONFIGURED",
            "last_login": datetime,
            "expires_estimate": datetime,
            "cookie_count": int,
            "details": str
        }
        """
        ...
```

#### Portal Login Endpoints
* **JPMM**: `https://jpmm.com/` (resolves to J.P. Morgan Markets enterprise SSO).
* **Citi Velocity**: `https://www.citivelocity.com/login/`.
* **GS Marquee**: `https://marquee.gs.com/welcome/login/`.

---

### 2. Configurable Rules Engine (`config/harvester_rules.yaml`)

```yaml
version: "1.0"

browser:
  default_channel: "chrome"   # "chrome" or "msedge"
  navigation_timeout_ms: 45000
  download_timeout_ms: 60000

jpmm:
  enabled: true
  name: "J.P. Morgan Markets"
  login_url: "https://jpmm.com"
  research_url: "https://www.jpmorganmarkets.com/research"
  categories:
    - "Economic Research"
    - "Global FX Strategy"
    - "Global Rates Strategy"
    - "Global Asset Allocation"
  author_watchlist:
    - "Bruce Kasman"
    - "Joseph Lupton"
    - "Marko Kolanovic"
    - "Nikolaos Panigirtzoglou"
    - "Meera Chandan"
  keyword_watchlist:
    - "Global Data Watch"
    - "FOMC"
    - "ECB"
    - "Yield Curve"
    - "Neutral Rate"
    - "Treasury Supply"
  max_lookback_days: 7
  max_downloads_per_run: 5

citi_velocity:
  enabled: true
  name: "Citi Velocity"
  login_url: "https://www.citivelocity.com/login/"
  research_url: "https://www.citivelocity.com/research/"
  categories:
    - "Global Macro Strategy"
    - "FX Strategy"
    - "Global Rates Strategy"
  author_watchlist:
    - "Dirk Willer"
    - "Nathan Sheets"
    - "Jabaz Mathai"
  keyword_watchlist:
    - "Dot Plot"
    - "Breakevens"
    - "Fed Funds"
    - "Dollar Index"
    - "Swap Spreads"
  max_lookback_days: 7
  max_downloads_per_run: 5

gs_marquee:
  enabled: true
  name: "Goldman Sachs Marquee"
  login_url: "https://marquee.gs.com/welcome/login/"
  research_url: "https://marquee.gs.com/research/portal"
  categories:
    - "Global Investment Research"
    - "Macro Strategy"
    - "Top of Mind"
  author_watchlist:
    - "Jan Hatzius"
    - "Dominic Wilson"
    - "Kamakshya Trivedi"
    - "Alec Phillips"
  keyword_watchlist:
    - "Labor Market"
    - "Core PCE"
    - "Terminal Rate"
    - "Fiscal Deficit"
    - "Treasury Auction"
  max_lookback_days: 7
  max_downloads_per_run: 5
```

---

### 3. Harvester Core & Concrete Portals (`src/rag/ingestion/harvesters/`)

#### Base Interface (`src/rag/ingestion/harvesters/base.py`)
```python
class BasePortalHarvester(ABC):
    """Abstract base class for all sell-side dealer research harvesters."""

    def __init__(self, portal_id: str, auth_manager: PortalAuthManager, rules: Dict[str, Any]):
        self.portal_id = portal_id
        self.auth_manager = auth_manager
        self.rules = rules
        self.output_dir = Path("data/raw_research") / portal_id
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @abstractmethod
    def navigate_and_discover(self, page: Page) -> List[DiscoveredReport]:
        """Navigates to the research portal feed and extracts available report metadata."""
        pass

    @abstractmethod
    def download_report(self, page: Page, report: DiscoveredReport) -> Optional[Path]:
        """Triggers and captures the PDF download for a specific report."""
        pass

    def run_harvest(self, headless: bool = True, max_reports: Optional[int] = None) -> List[Path]:
        """Executes full harvest lifecycle: auth check -> feed query -> filter -> dedup -> download."""
        ...
```

#### Deduplication & Manifest Store (`src/rag/ingestion/manifest_store.py`)
* File: `data/raw_research/.manifest.json`
* Tracks all downloaded reports:
  ```json
  {
    "reports": {
      "jpmm_20260919_5455782": {
        "portal": "jpmm",
        "report_id": "5455782",
        "title": "Global Data Watch",
        "authors": ["Bruce Kasman", "Joseph Lupton"],
        "publication_date": "2026-09-19",
        "file_name": "JPM_Global_Data_Watch_Fo_2026-09-19_5455782.pdf",
        "file_size": 11320943,
        "sha256": "...",
        "downloaded_at": "2026-09-21T04:27:00Z",
        "ingested_doc_id": "JPM_Global_Data_Watch_Fo_2026-09-19_5455782"
      }
    }
  }
  ```
* Before initiating a download, checks whether `report_id` or `sha256` exists in manifest or if the file already exists in `data/raw_research/{portal}/`.

---

### 4. External Source Audit & Debug Logging Subsystem (`src/rag/audit/`)

To provide transparency and debug capability for all external network interactions, the audit subsystem captures events across both research dealer portals and institutional macro catalog sources (FRED, ECB, SEC EDGAR, etc.).

#### Audit Record Schema
```python
@dataclass
class ExternalSourceAuditEvent:
    event_id: str                      # UUID4
    timestamp: str                     # ISO 8601 UTC
    source_id: str                     # "jpmm" | "citi" | "gs" | "fred" | "ecb" | ...
    source_name: str                   # "J.P. Morgan Markets", etc.
    action_type: str                   # "AUTH_BOOTSTRAP" | "AUTH_CHECK" | "FEED_QUERY" | "REPORT_DOWNLOAD" | "API_FETCH" | "ERROR"
    status: str                        # "SUCCESS" | "WARNING" | "FAILURE" | "ABSTAIN"
    latency_ms: float                  # Milliseconds taken
    endpoint_or_url: str               # Target URL or endpoint
    request_details: Dict[str, Any]    # HTTP headers, query params, filter criteria
    response_details: Dict[str, Any]   # Status code, content type, items returned
    artifacts_generated: List[str]     # Paths to downloaded PDFs, generated files
    error_message: Optional[str]       # Error message if failed
    stack_trace: Optional[str]         # Full stack trace if exception raised
```

#### Dual-Sink Persistence
1. **JSONL Append-Only Log**: `data/logs/rag_external_audit.jsonl`
   * Flushed immediately with zero delay.
2. **DuckDB Audit Table**: `data/db/research_rag.duckdb` -> table `external_sources_audit`
   * Indexed by `timestamp`, `source_id`, `action_type`, and `status`.
   * Enables instantaneous SQL querying from the Dash UI:
     `SELECT * FROM external_sources_audit ORDER BY timestamp DESC LIMIT 50`.
3. **Rotating Log**: `logs/rag_external_sources.log` (10MB rotation, human-readable).

---

### 5. End-to-End RAG Job Tracing Subsystem (`src/rag/tracing/`)

To provide complete observability into what each RAG job executes (from research download to Docling parsing, trade normalization, vector indexing, and synthesis), an end-to-end distributed-style tracing subsystem is introduced.

#### Trace & Span Data Models (`src/rag/tracing/tracer.py`)
```python
@dataclass
class TraceSpan:
    span_id: str                      # UUID4
    span_name: str                    # e.g. "source_acquisition", "docling_parse", "trade_normalization", "vector_indexing", "sidecar_generation"
    status: str                       # "SUCCESS" | "FAILED" | "SKIPPED"
    start_time: str                   # ISO 8601 UTC
    end_time: str                     # ISO 8601 UTC
    duration_ms: float                # Milliseconds elapsed
    input_summary: Dict[str, Any]     # Summary of inputs (e.g. file size, page count)
    output_summary: Dict[str, Any]    # Summary of results (e.g. chunks extracted, trades normalized)
    error_message: Optional[str] = None
    stack_trace: Optional[str] = None

@dataclass
class RAGJobTrace:
    trace_id: str                     # UUID4
    job_type: str                     # "HARVEST_RUN" | "PDF_INGESTION" | "BATCH_INGEST" | "HYBRID_QUERY"
    source: str                       # "jpmm" | "citi" | "gs" | "local_upload"
    doc_id: Optional[str]             # Unique document identifier if applicable
    status: str                       # "RUNNING" | "SUCCESS" | "FAILED"
    start_time: str                   # ISO 8601 UTC
    end_time: Optional[str]           # ISO 8601 UTC
    duration_ms: Optional[float]      # Total job duration in milliseconds
    initiator: str                    # "DASH_UI" | "CLI" | "TASK_WORKER" | "COPILOT"
    spans: List[TraceSpan]            # Ordered sequence of execution steps
    artifacts_created: List[str]      # Paths to raw PDF, markdown, sidecars, database entries
```

#### Lifecycle Spans for a Standard Research Ingestion Job
1. `span:source_acquisition`: Captures download URL/stream, byte size, duration, and SHA-256 hash.
2. `span:document_parsing`: Captures Docling parser metrics — page count, markdown characters extracted, tables count, figure images extracted.
3. `span:schema_extraction`: Captures `ReportExtractor` results — dealer identification, publication date, authors detected, central bank policy tone.
4. `span:trade_normalization`: Captures `TradeNormalizer` execution — count of raw trade ideas, parsed trade assets, formula evaluations (FX outrights, Garman-Kohlhagen options, IRS swaps) via Unified DAO, and abstention reasons if rejected.
5. `span:vector_embedding_indexing`: Captures `VectorIndex` operations — chunk count generated, embedding model latency, DuckDB rows inserted.
6. `span:sidecar_generation`: Captures `SidecarStore` output — final JSON payload size and filesystem location (`data/processed/{doc_id}/sidecar.json`).

#### Dual-Sink Persistence
* **JSONL Stream**: `data/logs/rag_job_traces.jsonl` (Append-only newline-delimited JSON).
* **DuckDB Table**: `rag_job_traces` and `rag_trace_spans` in `data/db/research_rag.duckdb`.
* **Sidecar Metadata Link**: Every generated `sidecar.json` contains `"trace_id": "<uuid>"`, enabling instant bi-directional correlation between any research artifact and its execution trace.

---

### 6. Automated Pipeline Triggering (`src/rag/ingestion/harvest_manager.py`)

When `harvest_manager.run_all(auto_ingest=True)` runs:
1. Opens an active `RAGJobTrace` (`job_type="HARVEST_RUN"`).
2. Iterates over active portals in `config/harvester_rules.yaml`.
3. Verifies session validity using `PortalAuthManager`.
4. Downloads all matching new research PDFs to `data/raw_research/{portal}/`.
5. Updates `data/raw_research/.manifest.json`.
6. For each downloaded PDF:
   - Starts child trace (`job_type="PDF_INGESTION"`).
   - Calls `RAGPipeline.ingest_pdf(pdf_path, trace=child_trace)`.
   - Records child spans for parsing, trade extraction, vector store indexing, and sidecars.
7. Closes traces and flushes records to DuckDB and JSONL.

---

### 7. Dash UI Integration (`src/dash_app/tabs/research_rag_tab.py`)

We add Subtab 7: `📡 Research Harvester Fleet` to the RAG tab:

#### UI Layout
1. **Top Metrics & Controls Bar**:
   * Portal Status Badges:
     * JPMM: `🟢 Active (12h left)` | `🔴 Expired` | `⚪ Not Configured`
     * Citi Velocity: `🟢 Active` | `🔴 Expired` | `⚪ Not Configured`
     * GS Marquee: `🟢 Active` | `🔴 Expired` | `⚪ Not Configured`
   * Primary Action Buttons:
     * `[🔑 Login Bootstrap: JPMM (Chrome)]`
     * `[🔑 Login Bootstrap: Citi (Chrome)]`
     * `[🔑 Login Bootstrap: GS (Chrome)]`
     * `[▶️ Run Harvester Fleet Now]`
   * Auto-Ingest Toggle: `[✓ Auto-Ingest into Vector Store & Sidecars]`
2. **Recent Downloads & Ingestion Blotter**:
   * Table displaying: Date, Dealer, Title, Authors, PDF Link, Indexed Chunks, Extracted Trades, Sidecar Status, and `Trace ID` badge.
3. **Execution Waterfall & Job Trace Explorer**:
   * Visual timeline / waterfall cards showing each RAG job and its elapsed child spans:
     `[Source: 1.2s] ➔ [Docling Parse: 4.8s] ➔ [Trades: 0.3s] ➔ [Vector Index: 1.1s] ➔ [Sidecar: 0.1s]`.
   * Expandable modal to inspect granular span inputs, outputs, chunk counts, and error diagnostics.
4. **External Source Audit & Debug Console**:
   * Interactive search & filter for external audit logs (by Source: All/JPMM/Citi/GS/FRED, by Status: All/Success/Error).
   * Real-time refresh button and expandable JSON inspection modal for reviewing raw request headers, cookies, download metrics, and error stack traces.

---

## 🧪 Verification Matrix & Test Strategy

| Test Component | Target File | Verification Criteria |
| :--- | :--- | :--- |
| **Auth Manager Unit Tests** | `tests/rag/test_portal_auth.py` | Browser detection (Chrome/Edge), storage state save/load, session validity expiration math. |
| **Rules Engine Unit Tests** | `tests/rag/test_harvester_rules.py` | YAML schema validation, author/category/keyword filter logic, lookback date filtering. |
| **Audit Logger Unit Tests** | `tests/rag/test_external_audit.py` | JSONL writing, DuckDB table creation & insertion, log rotation, SQL querying. |
| **Deduplication Tests** | `tests/rag/test_manifest_store.py` | Manifest loading, duplicate detection by ID and SHA-256, atomic updates. |
| **Mock Harvester Integration** | `tests/rag/test_harvester_integration.py` | End-to-end simulated run: discovery -> download -> manifest update -> `RAGPipeline.ingest_pdf()` -> audit log. |
| **Browser UI / E2E Verification**| `tests/rag/verify_harvester_ui.py` | Playwright test verifying Subtab 7 renders with 0 errors, buttons trigger callbacks, and audit logs display. |

---

## 🔒 Security & Governance Constraints

1. **Zero Credential Hardcoding**: Never store plaintext passwords in repository or config files. Analyst credentials are typed solely in the visible Chrome/Edge window.
2. **Session Storage Isolation**: Session state files (`config/browser_state/*.json`) are added to `.gitignore` to prevent leaking authentication cookies or Bearer tokens.
3. **Graceful Failures**: If anti-bot challenges or session expiries occur, the harvester gracefully logs the audit failure and issues a user alert rather than terminating the Dash server or crashing background tasks.

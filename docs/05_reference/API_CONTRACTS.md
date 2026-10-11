# System API Contracts & Service Interfaces
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.2.0  
**Scope:** UnifiedDAO, Dual Storage Engine, Pricing Engines, AI Gateway, and Data Access Interfaces

---

## 1. Unified DAO Service Interface (`src.data.unified_dao`)

The `UnifiedDAO` facade is the single access point for all database queries and market data ingestion. Direct SQL execution in UI callbacks or calculation engines is strictly prohibited.

### 1.1 Market History Query Contract
```python
def history(
    symbols: tuple[str, ...],
    start: datetime.date,
    end: datetime.date,
    fields: tuple[str, ...] = ('close_price',),
    policy: AccessPolicy = AccessPolicy.ANALYSIS
) -> DataResult:
    """
    Retrieves historical price matrices for given symbols.
    
    Returns:
        DataResult:
            - status: DataStatus (VALID, STALE, UNAVAILABLE, DEGRADED)
            - data: pd.DataFrame (Indexed by datetime, columns=symbols)
            - error: Optional[str]
    """
```

### 1.2 Generic Dataset Query Contract
```python
def load(
    dataset_id: str,
    filters: dict[str, Any] | None = None
) -> DatasetResponse:
    """
    Loads registered institutional datasets.
    
    Supported dataset_id values include:
        - 'bonds.issuance.calendar'
        - 'bonds.issuance.volume'
        - 'analytics.fx_carry.latest'
        - 'equity.china.connect_flows'
        - 'equity.korea.flows'
        - 'pricing.swaption_vol_cube'
    """
```

---

## 2. Standardized Valuation Contract (`ValuationResult`)

All derivative and quantitative pricing engines must return an instance adhering to `ValuationResult`:

```python
class ValuationResult(BaseModel):
    status: Literal["SUCCESS", "DEGRADED", "FAILED"]
    pricing_model: str                   # e.g., "QuantLib-Black76", "SABR", "Vanna-Volga"
    base_currency: str                   # e.g., "USD"
    valuation_date: datetime.date
    
    # Core Valuation Metrics
    present_value: float
    currency: str
    clean_price: Optional[float] = None
    dirty_price: Optional[float] = None
    
    # First- and Second-Order Sensitivities
    greeks: Optional[Dict[str, float]] = None # {"delta": ..., "gamma": ..., "vega": ..., "theta": ..., "rho": ...}
    
    # Audit Trail & Lineage
    inputs_hash: str
    execution_time_ms: float
    warnings: List[str] = Field(default_factory=list)
```

---

## 3. LiteLLM & Agentic AI Gateway Contract (`src.core.litellm_gateway`)

The AI Command Center and Research RAG communicate through a resilient dual-tier LLM gateway:

### Request Schema
```python
class ResearchAgentRequest(BaseModel):
    prompt: str
    context_documents: List[Dict[str, Any]]
    model_override: Optional[str] = None
    temperature: float = 0.1
    max_tokens: int = 4096
    streaming: bool = False
```

### Failover Mechanics
1. **Primary Model**: Invokes configured tier-1 model (e.g. `anthropic/claude-3-5-sonnet`, `gemini-1.5-pro`).
2. **Circuit Breaker**: On HTTP 429 (Rate Limit) or 503 (Unavailable), immediately switches to backup profile.
3. **Structured Audit Log**: Every model invocation records tokens used, latency, and system prompts to `outputs/system_audit.log`.

---

## 4. Dual Storage Engine & Analytical Parquet Contract (`src.data.access.storage.mariadb`)

### 4.1 Storage Abstraction Contract
```python
class MariaDBMarketStore:
    """
    Dual storage engine supporting MariaDB 10.11+ (production) and SQLite 3 (local fallback).
    """
    def __init__(self, engine: Engine): ...
    
    # Dialect-Neutral Primary Key Property
    # MariaDB uses 'id', SQLite uses 'rowid'
    @property
    def id_col(self) -> str:
        return "rowid" if self.engine.dialect.name == "sqlite" else "id"

    def insert_daily_prices(self, df: pd.DataFrame) -> int:
        """
        Atomically stages and upserts daily price records.
        Drops existing temporary table if present and omits schema qualifiers.
        """
```

### 4.2 PyArrow Pushdown Filtering Contract
```python
def load_parquet_history(
    parquet_path: Path,
    symbols: list[str],
    start_date: datetime.date,
    end_date: datetime.date | None = None
) -> pd.DataFrame:
    """
    Contract:
        - trade_date in Parquet schema is date32[day].
        - Pushdown predicates MUST be Python datetime.date objects.
        - Passing str (e.g. '2020-01-01') or pd.Timestamp violates kernel types.
    """

---

## 5. Copilot Multi-Session & Context Grounding Contracts

### 5.1 Session Storage & Indexing Contract (`src.core.copilot_session_manager`)
```python
class CopilotSessionManager:
    """
    Manages persistent multi-session Copilot conversation histories.
    Storage layout: data/copilot_sessions/{session_id}.json + index.json
    All write operations are atomic via NamedTemporaryFile + os.replace.
    """
    def __init__(self, storage_dir: Optional[Path] = None): ...

    def create_session(
        self,
        initial_title: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Creates a new session record and prepends metadata to master index.json."""

    def save_session(
        self,
        session_id: str,
        messages: List[Dict[str, Any]],
        title: Optional[str] = None,
    ) -> None:
        """Atomically persists messages and auto-derives session title from user prompt."""

    def load_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Loads complete session history from disk or returns None if missing."""

    def list_sessions(self, limit: int = 30) -> List[Dict[str, Any]]:
        """Returns sorted list of session summaries (descending by updated_at)."""

    def delete_session(self, session_id: str) -> bool:
        """Removes session file and purges entry from master index."""

    def clear_session(self, session_id: str) -> bool:
        """Empties message history for an active session while keeping session ID."""
```

### 5.2 Viewport Context Resolver Contract (`src.core.copilot_context`)
```python
class CopilotContextResolver:
    """
    Maps 51 dashboard routes and active UI state into grounded system instructions.
    """
    @classmethod
    def resolve_context(
        cls,
        pathname: Optional[str] = None,
        master_ticker: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Returns:
            {
                "pathname": str,          # e.g. "/macro-monitor"
                "title": str,             # e.g. "Economics & Macro Monitor Board"
                "group": str,             # e.g. "macro-context"
                "summary": str,           # Quantitative description of view models
                "master_ticker": str,     # Active dashboard ticker (e.g. "USDKRW")
                "is_known_route": bool,
            }
        """

    @classmethod
    def format_system_context_prompt(cls, context: Dict[str, Any]) -> str:
        """Formats structured '### CURRENT USER VIEWPORT CONTEXT' block for LangGraph agent."""
```

### 5.3 In-App Single-Page Link Interceptor (`assets/copilot_nav.js`)
```javascript
/**
 * Interceptor Contract:
 * - Listens for delegated click events on `#copilot-chat-history a` and `#copilot-drawer a`.
 * - Intercepts internal routes (`href.startsWith('/') && !href.startsWith('//')`).
 * - Invokes event.preventDefault() and event.stopPropagation() to prevent browser reload or new-tab popups.
 * - Dispatches route transition via window.dash_clientside.set_props('url', { pathname: href }).
 * - Fallbacks: window.history.pushState + PopStateEvent, or window.location.pathname.
 */
```
```

# System API Contracts & Service Interfaces
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.9.1  
**Scope:** UnifiedDAO (inc. Auto-Fetch-on-Miss & Perplexity Sonar), Dual Storage Engine, Pricing Engines, Multi-Asset Factor Lab, Macro Lead-Lag Signal Factory, Multi-Dealer CTA Consensus, Information Capture RAG, AI Copilot Page-Command Bus, 32-Capability Registry, and `pikachu-quant-mcp` Interfaces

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

---

## 5. Currency Basket & Forward Pricing Engine Contract (`src.analytics.engines.currency_basket_engine`)

The `CurrencyBasketEngine` class encapsulates all calculations for trade-weighted currency baskets (CFETS, SGD NEER, THB NEER, TWD NEER, and custom baskets), anchor cross-rate triangulation, forward curve valuation, and synthetic interbank outright trade structuring.

### 5.1 Service Interface
```python
class CurrencyBasketEngine:
    """
    Institutional engine for multi-currency basket indexing, forward curves,
    and synthetic outright hedge structuring.
    """
    
    @classmethod
    def fetch_basket_data(
        cls,
        basket_id: str,
        start_date: str | datetime.date | None = None,
        end_date: str | datetime.date | None = None,
        custom_weights: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """
        Loads underlying spot history via UnifiedDAO (policy=ANALYSIS), computes
        anchor-relative cross rates X_{A/j}(t) = S_{A/USD}(t) / S_{j/USD}(t),
        and normalizes trade weights.
        """

    @classmethod
    def compute_basket_timeseries(
        cls,
        basket_id: str,
        start_date: str | datetime.date | None = None,
        end_date: str | datetime.date | None = None,
        base_date: str | datetime.date | None = None,
        custom_weights: dict[str, float] | None = None,
    ) -> pd.DataFrame:
        """
        Calculates the exponential geometric basket index timeseries:
        Basket_A(t) = 100.0 * exp( sum_j w_j * ln( X_{A/j}(t) / X_{A/j}(t_0) ) )
        
        Returns DataFrame with:
            - 'index': Basket index level (anchored to 100.0 at base_date)
            - 'daily_return': Daily percentage return
            - 'cumulative_return': Cumulative percentage return from base_date
        """

    @classmethod
    def fetch_basket_forward_curve(
        cls,
        basket_id: str,
        as_of_date: str | datetime.date | None = None,
        tenors: list[str] | None = None,  # Default: ['1M', '3M', '6M', '12M']
        custom_weights: dict[str, float] | None = None,
    ) -> pd.DataFrame:
        """
        Calculates forward basket term structure, forward points, and annualized carry:
        Ratio_j(T) = (F_{A/USD}(T) / S_{A/USD}(0)) / (F_{j/USD}(T) / S_{j/USD}(0))
        Basket_A(T) = Basket_A(0) * exp( sum_j w_j * ln( Ratio_j(T) ) )
        
        Returns DataFrame with columns:
            ['tenor', 'tenor_years', 'forward_level', 'forward_points', 'implied_carry_pa']
        """

    @classmethod
    def generate_forward_basket_trade_idea(
        cls,
        basket_id: str,
        tenor: str = "3M",
        direction: str = "SELL",
        as_of_date: str | datetime.date | None = None,
        custom_weights: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """
        Generates structured trade idea decomposing synthetic anchor crosses into
        executable interbank outright legs.
        
        Returns schema:
            - 'basket_id': str
            - 'anchor_currency': str (e.g. 'THB', 'SGD', 'CNY', 'TWD')
            - 'direction': 'BUY' | 'SELL'
            - 'tenor': str
            - 'implied_carry_pa': float
            - 'forward_points': float
            - 'hedges': list of dicts:
                - 'constituent': str
                - 'cross_pair': str (e.g. 'THB/SGD', 'THB/USD')
                - 'formula': str (e.g. 'THBUSD * USDSGD' or 'THBUSD Outright Leg')
                - 'weight': float
                - 'action': str ('BUY' or 'SELL')
                - 'outright_legs': str ('USD/THB & USD/SGD 3M Outrights' or 'USD/THB 3M Outright')
                - 'outright_details': list of dicts:
                    - 'pair': str (e.g. 'USD/THB')
                    - 'action': str
                    - 'tenor': str
        """
```

### 5.2 Mathematical Formulation Reference
- **Triangulation for USD-Quoted Pairs**:
  $$X_{A/j} = A\text{USD} \times \text{USD}j = \frac{\text{USD}j}{\text{USD}A}$$
- **Triangulation for Base-Quoted Pairs** (`EUR`, `GBP`, `AUD`, `NZD`):
  $$X_{A/j} = \frac{A\text{USD}}{j\text{USD}} = \frac{1}{\text{USD}A \times j\text{USD}}$$
- **USD Constituent Handling**:
  Single liquid outright leg: $\text{USD}/A$ outright. Redundant $\text{USD}/\text{USD}$ legs are strictly omitted.


---

## 6. J.P. Morgan (FINOS) Perspective Grid Contract (`src.dash_app.components.perspective_grid`)

Reusable zero-new-dependency Dash grid component backed by `pyarrow` Apache Arrow IPC and client-side `@finos/perspective` WebAssembly:

```python
def create_perspective_grid(
    df: pd.DataFrame | Styler | Any,
    table_id: str | None = None,
    title: str | None = None,
    height: int = 420,
    group_by: list[str] | None = None,
    split_by: list[str] | None = None,
    sort: list[list[str]] | None = None,
    plugin: str = "Datagrid",
    expressions: dict[str, str] | None = None,
    page_size: int = 20,
) -> PerspectiveGridContainer | dbc.Alert:
    """
    Returns a PerspectiveGridContainer (dash.html.Div subclass) exposing:
        - .data (list[dict]): JSON-safe records for backward-compatible Python/test inspection
        - .columns (list[dict]): Formatted DataTable column definitions
        - data-arrow-b64: Base64-encoded Apache Arrow IPC stream
        - data-psp-config: Strict JSON (<perspective-viewer> restore config with auto color bars/gradients)
        - Fallback dash_table.DataTable rendered on table_id when offline or headless
    """

def PerspectiveDataTable(**kwargs: Any) -> PerspectiveGridContainer | dash_table.DataTable:
    """
    Drop-in replacement for read-only dash_table.DataTable(...) calls across the fleet:
        - Auto-passes through to dash_table.DataTable if editable=True, row_selectable,
          row_deletable, dropdown, pattern-matching dict id, or empty data=[].
        - Otherwise coerces plain numeric strings to float/int and returns create_perspective_grid(...)
          with Bar/Line/Scatter/Heatmap/Treemap D3FC charting presets and preserved conditional styles.
    """
```

---

## 7. LSEG `FWDS` Turn Predictor & Manual Override Contract (`src.pricing.turn_predictor`)

Resolves market-specific FX calendar turns with 5-tier precedence (`call_override > config_date > config_signature > historical_similar > model_default`):

```python
class TurnPredictor:
    @classmethod
    def measure_historical_turns(
        cls, pair: str, hist_tn: pd.Series | None = None, hist_spot: pd.Series | None = None,
        lookback_years: int = 5, ref_date: datetime.date | None = None,
    ) -> list[dict[str, Any]]: ...

    @classmethod
    def resolve_turns(
        cls, pair: str, start_date: datetime.date | str, end_date: datetime.date | str,
        spot: float, turn_overrides: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]: ...

    @classmethod
    def set_override(
        cls, pair: str, key: str, jump_rate_bps: float | None = None,
        jump_points: float | None = None, mode: Literal["date", "signature"] = "date",
        note: str = "", path: str | Path | None = None,
    ) -> dict[str, Any]: ...
```

---

## 8. V2.8.0 Four-Pillar Analytical & RAG Contracts

### 8.1 Multi-Asset Factor & Carry Basket Lab (`src.data.factor_panel_adapters`, `src.analytics.engines.factor_basket_lab`)
```python
def build_asset_factor_panel(
    asset_class: str, *, lookback_days: int = 1260, diff_horizon_days: int = 21,
    custom_symbols: Sequence[str] | None = None, data_access=unified_dao,
) -> AssetFactorPanel: ...

class FactorBasketLab:
    @staticmethod
    def run_ranked_basket(
        panel: AssetFactorPanel, signal_name: str, *, top_n: int = 3, bottom_n: int = 3,
        rebal_freq: str = "W", sizing: str = "equal", target_vol: float = 0.10, tc_bps: float = 2.0,
    ) -> StrategyResult: ...

    @staticmethod
    def sweep_top_bottom_grid(
        panel: AssetFactorPanel, signal_name: str, *,
        n_range: Sequence[int] = (1, 2, 3, 4, 5), m_range: Sequence[int] = (1, 2, 3, 4, 5),
        rebal_freq: str = "W", sizing: str = "equal", tc_bps: float = 2.0,
    ) -> pd.DataFrame: ...

    @staticmethod
    def compare_aggregation_and_sizing(
        panel: AssetFactorPanel, signal_names: Sequence[str], *,
        best_n: int = 3, best_m: int = 3, rebal_freq: str = "W", tc_bps: float = 2.0,
    ) -> dict[str, Any]: ...

    @staticmethod
    def run_pnl_cycle_diagnostics(
        strategy_results: dict[str, StrategyResult], panel: AssetFactorPanel,
    ) -> dict[str, Any]: ...
```

### 8.2 Unified Global Macro Lead-Lag & Signal Factory (`src.analytics.lead_lag.macro_panel`, `signal_factory`)
```python
class UnifiedMacroPanel:
    def discover_catalog(self, **flags) -> dict[str, SeriesSpec]: ...
    def build_wide_panel(
        self, series_ids: Sequence[str] | None = None, *, freq: str = "W",
        start: date | None = None, end: date | None = None, min_obs: int = 36,
    ) -> tuple[pd.DataFrame, pd.DataFrame]: ...

def screen_all_indicators_for_target(
    target_id: str, panel: pd.DataFrame, meta: pd.DataFrame, *,
    freq: str = "W", max_lag: int = 8, top_k_deep_validate: int = 25,
) -> pd.DataFrame: ...

class LeadLagSignalBuilder:
    @staticmethod
    def build_composite_signal(
        target_id: str, leaders_df: pd.DataFrame, panel: pd.DataFrame, *,
        method: str = "ic_weighted", top_n_leaders: int = 8, min_train: int = 52,
    ) -> dict[str, Any]: ...
```

### 8.3 Multi-Dealer CTA Consensus & Reversal Risk (`src.risk.cta_momentum_engine`, `cta_multi_dealer_engine`)
```python
def get_cta_analytics_bundle(target_vol: float = 0.15, force_refresh: bool = False) -> dict[str, Any]: ...
def get_multi_dealer_cta_consensus(target_vol: float = 0.15, force_refresh: bool = False) -> dict[str, Any]: ...
```

### 8.4 Information Capture RAG & 3-Way RRF (`src.rag.ingestion.collectors`, `src.rag.retrieval.hybrid_search`)
```python
class BloombergCommentaryCollector:
    def extract_dealer_cta_mentions(self, text: str) -> list[dict[str, Any]]: ...
    def ingest_text_commentary(self, title: str, body: str, **meta) -> dict[str, Any]: ...
    def scan_inbox(self) -> dict[str, Any]: ...

class GoogleTrendsCollector:
    def import_csv_export(self, csv_path: Path, basket_name: str) -> pd.DataFrame: ...
    def fetch_basket(self, basket_name: str, *, timeframe: str = "today 5-y", allow_network: bool = True) -> dict[str, Any]: ...
    def publish_trend_narratives_to_rag(self) -> dict[str, Any]: ...

def query_workflow_context(
    query: str, *, vector_index=None, source_filter: str | None = None,
    topic_filter: str | None = None, top_k: int = 5,
) -> list[dict[str, Any]]: ...
```

---

## 9. V2.9.1 Copilot Page-Command Bus, 32-Capability Registry, Perplexity DAO & `pikachu-quant-mcp` Contracts

### 9.1 Typed Page-Command Bus (`src.core.copilot_commands`, `src.core.tool_schema`)
```python
class CopilotPageCommand(BaseModel):
    command_id: str
    target_route: str
    action: str                     # e.g. "configure_backtest_page"
    payload: dict[str, Any]         # normalized subtab, asset_classes, fx_pairs, windows, auto_run, etc.

def json_schema_to_pydantic(
    tool_name: str, parameters: dict[str, Any] | None
) -> type[BaseModel]: ...
```
- Dispatched from `copilot_widget.py` into `dcc.Store(id="copilot-page-command", storage_type="memory")` and consumed with command-ID deduplication in `backtest_tab.py` / `strategy_matrix_panel.py`.
- Active page summaries flow back via `dcc.Store(id="copilot-page-context", storage_type="memory")` into `CopilotContextResolver.format_system_context_prompt()`.

### 9.2 Unified 32-Capability Registry (`src.core.capabilities`)
```python
@dataclass(frozen=True)
class CapabilitySpec:
    capability_id: str              # e.g. "rates.price_swap", "vol.dnt_pricer", "macro.taylor_rule"
    domain: str                     # fx | vol | rates | macro | risk | portfolio | backtest | signals | agents
    title: str
    description: str
    parameters: dict[str, Any]      # JSON Schema object validated via json_schema_to_pydantic
    handler: Callable[[dict[str, Any]], str]
    read_only: bool = True
    tags: tuple[str, ...] = ()

def get_capability_registry() -> CapabilityRegistry: ...
def discover_capabilities(query: str = "", domain: str | None = None, limit: int = 12, read_only_only: bool = True) -> str: ...
def invoke_capability(capability_id: str, params: dict[str, Any] | str | None = None, read_only_only: bool = True) -> str: ...
```
- Strictly DAO-first and read-only (`32` engines across `9` domains); accepts both `dict` and JSON-encoded `str` `params`; fails closed with `DataStatus.UNAVAILABLE: ...` on missing data or engine errors.

### 9.3 DAO-Centralized Perplexity Sonar & Web Fallback (`src.data.access.providers.perplexity`, `src.data.access.facade`)
```python
class PerplexityWebProvider:
    def search(
        self, query: str, *, depth: str = "pro", recency: str = "week",
        domains: Sequence[str] | None = None,
    ) -> PerplexitySearchResult: ...

# UnifiedDAO Research & Dataset Extensions:
unified_dao.research.web_search(query, depth="pro", recency="week", domains=None) -> PerplexitySearchResult
unified_dao.research.search(query, ..., allow_web_fallback: bool = False) -> RAGResponse  # attaches .web_fallback on local miss
unified_dao.datasets.load(dataset_id, ...)  # auto-refreshes parent contract on miss for free.* / macro.china.* view IDs
```

### 9.4 DAO-First Read-Only MCP Server & Waitress-Safe Client (`src.gateway.mcp_server`, `src.core.mcp_client`, `run_mcp_server.py`)
```python
READ_ONLY_MCP_TOOLS: frozenset[str]  # 16 tools: 14 DAO/RAG/Backtest/Quant + discover_capabilities + invoke_capability

class PikachuMCPServer:
    def list_tools(self) -> list[dict[str, Any]]: ...
    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]: ...
    def list_resources(self) -> list[dict[str, str]]: ...  # 4 URIs incl. pikachu://capabilities/catalog
    def read_resource(self, uri: str) -> dict[str, Any]: ...
    def handle_request(self, payload: Any) -> dict[str, Any] | None: ...

def serve_stdio(server: PikachuMCPServer | None = None, in_stream=None, out_stream=None) -> None: ...
def create_mcp_http_app(server: PikachuMCPServer | None = None) -> Flask: ...  # GET /health, POST /mcp
```
- External MCP servers configured in `config/mcp_servers.json` are loaded synchronously by `MCPClientManager` (`HTTPMCPClient` with 60s cooldown; Windows-safe `StdioMCPClient`) and merged into `build_copilot_tools(include_mcp=True)`.

# System API Contracts & Service Interfaces
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.7.1  
**Scope:** UnifiedDAO, Dual Storage Engine, Pricing Engines, Vol Surface Arbitrage, HMM Regime & Cointegration Engines, Portfolio Optimizers, LangGraph Multi-Agent Debate, Backtest Validation, Read-Only MCP/REST Gateway, OMS Execution Bridge, and AI Interfaces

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

## 2. Standardized Valuation Contract (`src.pricing.valuation_result.ValuationResult`)

All derivative and quantitative pricing engines must return an instance of the canonical Pydantic `ValuationResult[T]` defined in `src/pricing/valuation_result.py` (see also `docs/05_reference/ValuationResult_Interface.md`):

```python
class ValuationStatus(str, Enum):
    OK = "OK"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"
    ERROR = "ERROR"

class ValuationResult(BaseModel, Generic[T]):
    status: ValuationStatus
    value: Optional[T] = None
    present_value: Optional[float] = None
    currency: str = "USD"
    base_currency: str = "USD"
    fx_rate_to_base: Optional[float] = None
    present_value_base: Optional[float] = None
    clean_value: Optional[float] = None
    accrued_value: Optional[float] = None
    greeks: Dict[str, float] = Field(default_factory=dict)
    pricing_model: str = ""              # e.g., "QuantLib-Black76", "SABR", "Vanna-Volga"
    valuation_date: Optional[dt.date] = None
    as_of_cutoff: Optional[dt.datetime] = None
    inputs_hash: str = ""
    execution_time_ms: float = 0.0
    trace_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    message: str = ""
    warnings: List[str] = Field(default_factory=list)

    def is_valid(self) -> bool:
        return self.status == ValuationStatus.OK and self.present_value is not None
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

## 6. Institutional Portfolio Optimizers Contract (`src.analytics.engines.portfolio_optimizers`)

```python
@dataclass
class OptimizationOutput:
    weights: Dict[str, float]
    weights_array: np.ndarray
    method: str                          # ERC | MARKOWITZ | HRP | NCO | CVAR | BLACK_LITTERMAN
    backend: str                         # "skfolio" | "scipy_native"
    covariance_method: str               # "ledoit_wolf" | "oas" | "ewma" | "sample"
    expected_return: float
    expected_vol: float
    cvar_95: float
    risk_contributions: Dict[str, float]
    views_applied: List[Dict[str, Any]]
    warnings: List[str]

def optimize_portfolio(
    returns: pd.DataFrame,
    method: str = "ERC",
    cov_method: str = "ledoit_wolf",
    market_weights: Optional[Dict[str, float]] = None,
    views: Optional[List[Dict[str, Any]]] = None,
    alpha: float = 0.95,
    max_weight: float = 1.0,
) -> OptimizationOutput: ...

def extract_macro_rag_views(
    tickers: List[str],
    sidecar_store: Any = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Extracts Black-Litterman views from SidecarStore; returns ([], [UNAVAILABLE warning]) when unmatched."""
```

---

## 7. Live LangGraph Multi-Agent Debate Contract (`src.core.trading_agents_graph`)

```python
def compile_trading_agents_graph():
    """Returns compiled 5-node LangGraph StateGraph:
    market_evidence -> analyst_team -> researcher_debate -> risk_overseer -> pm_decision."""

def run_trading_agents_debate(
    ticker: str,
    as_of_date: Optional[str] = None,
    provider: str = "active",
    use_llm: bool = True,
    debate_rounds: int = 1,
    dao_client: Any = None,
    sidecar_store: Any = None,
    llm_invoker: Any = None,
) -> Dict[str, Any]:
    """
    Returns auditable TradingAgentsState dict:
        - data_status: "VALID" | "DEGRADED" | "UNAVAILABLE"
        - final_decision: {"action": "LONG"|"SHORT"|"HOLD"|"ABSTAIN_DATA_UNAVAILABLE", ...}
        - analyst_reports, bull_case, bear_case, debate_history, risk_assessment, scorecard
        - research_only: True (immutable), can_execute_trade: False (immutable)
        - warnings, audit_log
    """
```

---

## 8. Institutional Backtest Validation & Tearsheet Contract (`src.backtest.validation`)

```python
class PurgedWalkForwardCV:
    def __init__(self, n_splits: int = 5, purge_gap: int = 5, embargo_pct: float = 0.01, mode: str = "kfold"): ...
    def split(self, n_samples: int) -> List[Tuple[np.ndarray, np.ndarray]]: ...

def probabilistic_sharpe_ratio(returns, sr_benchmark: float = 0.0, annualization: int = 252) -> Dict[str, float]: ...
def deflated_sharpe_ratio(returns, n_trials: int = 1, sr_benchmark: float = 0.0, annualization: int = 252) -> Dict[str, Any]: ...
def probability_of_backtest_overfitting(returns_matrix, n_subsamples: int = 16) -> Dict[str, Any]: ...
def compute_factor_tearsheet(factor_values: pd.DataFrame, forward_prices: pd.DataFrame, horizons=(1, 5, 21), n_quantiles: int = 5) -> Dict[str, Any]: ...
def export_html_tearsheet(returns: pd.Series, equity_curve=None, metrics=None, dsr_result=None, pbo_result=None, factor_report=None, title: str = "...", output_path=None) -> str: ...
```

---

## 9. Read-Only MCP Server & REST/OpenAPI 3.1 Gateway Contract (`src.gateway`)

### 9.1 Unified Response Envelope (`src.gateway.schemas`)
```python
class GatewayResponse(BaseModel):
    ok: bool
    data_status: str                      # "VALID" | "DEGRADED" | "UNAVAILABLE" | "INVALID"
    read_only: Literal[True] = True
    as_of: str                            # ISO-8601 UTC timestamp
    warnings: List[str] = Field(default_factory=list)
    data: Any = None
```

### 9.2 REST & MCP Endpoints (`src.gateway.api_server`, `src.gateway.mcp_server`)
- **HTTP REST (`create_gateway_app`, default `:8060`)**: `/health`, `/openapi.json` (OpenAPI 3.1.0, 26 paths), `/docs`, `/mcp` (JSON-RPC 2.0 over HTTP), plus 22 read-only endpoints under `/api/v1/dao/*`, `/api/v1/pricing/*` (inc. `gk-fx-smile`, `vol-surface-arbitrage`), `/api/v1/scanners/*` (inc. `hmm-vol-regime`, `risk-overlay`, `fx-cointegration`), and `/api/v1/rag/*`.
- **MCP JSON-RPC 2.0 (`PikachuMCPServer.handle_jsonrpc`, `run_gateway.py --mode mcp`)**: Supports `initialize`, `ping`, `tools/list`, `tools/call` (22 allowlisted tools), `resources/list`, and `resources/read` (`pikachu://catalog/sources`, `pikachu://dao/freshness`, `pikachu://dao/datasets`).

---

## 10. OMS Execution Bridge & Pre-Trade Risk Guard Contract (`src.core.oms*`)

```python
class PreTradeRiskGuard:
    def evaluate(
        self,
        intent: OrderIntent,
        reference_price: Optional[float] = None,
        current_gross_notional_usd: float = 0.0,
        current_net_notional_usd: float = 0.0,
        current_portfolio_var_usd: float = 0.0,
        estimated_order_var_usd: float = 0.0,
        realized_daily_pnl_usd: float = 0.0,
    ) -> RiskCheckResult: ...
    def engage_kill_switch(self, reason: str, actor: str = "system") -> None: ...
    def reset_kill_switch(self, authorized_by: str, reason: str = "") -> None: ...

def get_oms(backend: str = "sql", **kwargs) -> OMSInterface:
    """Factory returning SQLOMS ('sql'), PaperOMS ('paper'), IBKROMS ('ibkr'), or FIXOMS ('fix')."""
```
- **Live Safety Invariant**: `IBKROMS` and `FIXOMS` default to `ExecutionMode.PAPER` (IBKR paper port `7497`); live execution (`ExecutionMode.LIVE` or IBKR live ports `7496`/`4001`) raises unless BOTH `allow_live=True` AND `os.getenv("PIKACHU_OMS_LIVE_ENABLED") == "1"`.

---

## 11. Tier 0 Quantitative Engine Contracts (V2.7.1)

### 11.1 Garman-Kohlhagen FX Smile & Delta Conventions (`src.pricing.ql_opt`)
```python
ql_opt.solve_strike_for_delta(
    spot, expiry, val_date, rf_rate, div_yield, vol, target_delta,
    option_type="call",
    delta_type="spot",  # "spot" | "forward" | "pa_spot" | "pa_forward"
) -> float

ql_opt.calibrate_gk_smile(
    spot, expiry, val_date, rf_rate, div_yield, atm_vol, rr25, bf25,
    rr10=None, bf10=None, delta_type="spot"
) -> Dict[str, Any]  # strikes, vols, k_atm, vol_25c, vol_25p, strangle_price_error

ql_opt.create_vol_curve(
    spot, expiry, val_date, rf_rate, div_yield, atm_vol, rr25, bf25,
    rr10=None, bf10=None, convention="malz", delta_type="spot"
) -> ql.BlackVarianceSurface  # convention: "malz" | "gk_straddle"
```

### 11.2 Volatility Surface Arbitrage & Dupire Diagnostics (`src.risk.vol_surface_fitting`)
```python
def check_surface_arbitrage(
    tenors: List[float],
    strikes: List[float],
    vols_matrix: pd.DataFrame | np.ndarray,
    forwards: List[float] | None = None,
    tol: float = 1e-8,
) -> Dict[str, Any]:
    """Returns arbitrage_free, calendar_violations, butterfly_violations, calendar_count, butterfly_count."""

def compute_local_vol_with_diagnostics(
    sabr_params: Dict[str, float], spot: float, strikes: List[float],
    tenors: List[float], forwards: List[float]
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Returns (local_vol_df, {fallback_count, fallback_points, arbitrage_report})."""
```

### 11.3 Gaussian HMM Regime Clustering & Transition Metrics (`src.risk.cross_asset_vol`, `src.risk.regime_transition_detector`)
```python
def fit_gaussian_hmm(series: pd.Series, n_states: int = 3, max_iter: int = 100, tol: float = 1e-6) -> Dict[str, Any]:
    """Returns labels, means, stds, transition_matrix, state_probabilities, regimes, log_likelihood."""

def detect_vol_regime(composite_vol: pd.Series, thresholds=(0.2, 0.8), method: str = "hmm") -> pd.Series: ...

def compute_hmm_transition_metrics(series: pd.Series, n_states: int = 3) -> Dict[str, Any]:
    """Returns current_state, state_probabilities, transition_matrix, transition_prob, expected_duration_days."""
```

### 11.4 Live Vol-Regime & Funding-Stress Risk Overlay (`src.strategies.risk_overlays`)
```python
def check_funding_stress(threshold: float = 1.5) -> bool: ...

def evaluate_risk_overlay(
    annualized_vol: float,
    target_risk_usd: float = 100000.0,
    composite_vol_series: Optional[pd.Series] = None,
    funding_threshold: float = 1.5,
    stress_haircut: float = 0.50,
) -> Dict[str, Any]:
    """Returns data_status ('OK'|'UNAVAILABLE'), funding_stress, vol_regime, scale_multiplier, base_size, adjusted_size."""
```

### 11.5 Cointegration / VECM & OU Half-Life Engine (`src.strategies.cross_fx_vecm`)
```python
def estimate_ou_half_life(spread: pd.Series) -> float: ...

class CrossFXCointegration:
    def __init__(self, window=90, z_threshold=2.0, require_cointegration=False, pvalue_threshold=0.05, min_half_life=1.0, max_half_life=60.0): ...
    def analyze_pair(self, df_prices: pd.DataFrame, leg1="USDKRW", leg2="USDTWD") -> Dict[str, Any]: ...
    def generate_signal(self, df_prices: pd.DataFrame, leg1="USDKRW", leg2="USDTWD") -> pd.DataFrame: ...

def scan_cointegrated_pairs(df_prices: pd.DataFrame, window=90, pvalue_threshold=0.05, min_half_life=1.0, max_half_life=60.0, only_cointegrated=True) -> pd.DataFrame: ...
```

---

## 12. NFP Nowcasting & Inflation-Labor Contracts

### 12.1 Point-in-Time Macro Ingestion (`src.data.macro_nfp_fetcher`)
```python
@dataclass(frozen=True)
class NFPPublicDataset:
    target_date: date
    release_date: date
    claims_ref_week: float
    claims_4w_avg: float
    adp_change: Optional[float] = None
    ism_mfg_emp: Optional[float] = None
    ism_srv_emp: Optional[float] = None
    philly_fed_emp: Optional[float] = None
    empire_state_emp: Optional[float] = None
    umich_labor_diff: Optional[float] = None
    cpi_core_mom: Optional[float] = None
    ppi_mom: Optional[float] = None
    breakeven_10y: Optional[float] = None
    beveridge_ratio_vu: Optional[float] = None
    census_business_apps: Optional[float] = None
    weather_disruption_index: Optional[float] = None
    strike_impact_headcount: Optional[float] = None
    actual_nfp_first_print: Optional[float] = None
    actual_goods_first_print: Optional[float] = None
    actual_services_first_print: Optional[float] = None
    actual_gov_first_print: Optional[float] = None
    consensus_median: Optional[float] = None
    consensus_std: Optional[float] = None
    def to_dict(self) -> Dict[str, Any]: ...

def get_bls_survey_reference_week(year: int, month: int) -> date: ...
def get_nfp_release_date(year: int, month: int) -> date: ...
def compute_beveridge_ratio(vacancies: Optional[float], unemployed: Optional[float]) -> Optional[float]: ...
def fetch_fred_series(series_id: str, use_cache: bool = True) -> pd.Series: ...
def align_jobless_claims_to_ref_week(target_date: date, claims_series: Optional[pd.Series] = None) -> pd.DataFrame: ...
def fetch_nfp_macro_features(start_date: date, end_date: date, use_cache: bool = True) -> pd.DataFrame: ...
```

### 12.2 Feature Engineering & PCA Factor Extraction (`src.analytics.engines.nfp_feature_engine`)
```python
@dataclass
class NFPParsedFeatures:
    feature_matrix: pd.DataFrame
    target_total: pd.Series
    target_goods: pd.Series
    target_services: pd.Series
    target_gov: pd.Series
    feature_names: List[str]
    factor_loadings: Optional[pd.DataFrame] = None

class NFPFeatureTransformer:
    def __init__(self, n_factors: int = 3, min_periods: int = 2) -> None: ...
    def fit(self, X: pd.DataFrame, y: Optional[pd.Series] = None) -> NFPFeatureTransformer: ...
    def transform(self, X: pd.DataFrame) -> pd.DataFrame: ...
    def fit_transform(self, X: pd.DataFrame, y: Optional[pd.Series] = None) -> pd.DataFrame: ...
    def extract_macro_factors(self, X: pd.DataFrame, n_components: int = 3) -> Tuple[pd.DataFrame, pd.DataFrame]: ...
    def transform_macro_factors(self, X: pd.DataFrame) -> pd.DataFrame: ...
    def compute_idiosyncratic_adjustments(self, df: pd.DataFrame) -> pd.DataFrame: ...
    def parse_dataset(self, df: pd.DataFrame, extract_factors: bool = False, n_factors: int = 3) -> NFPParsedFeatures: ...
```

### 12.3 Dual-Track Nowcasting Engine (`src.analytics.engines.nfp_predictor_engine`)
```python
@dataclass(frozen=True)
class NFPPredictionOutput:
    target_date: date
    point_forecast: float
    forecast_goods: float
    forecast_services: float
    forecast_gov: float
    standard_error: float
    ci_80_lower: float
    ci_80_upper: float
    model_type: str                      # "ensemble" | "elastic_net" | "dfm" | "sectoral_bottom_up"
    feature_attributions: Dict[str, float]
    news_revisions_timeline: List[Dict[str, Any]]
    consensus_median: Optional[float] = None
    whisper_delta: Optional[float] = None

class NFPPredictorModel:
    def __init__(self, model_type: str = "ensemble", alpha: Optional[float] = None, l1_ratio: float = 0.5, n_factors: int = 3) -> None: ...
    def fit(self, X: Union[pd.DataFrame, NFPParsedFeatures], y: Optional[pd.Series] = None, sector_targets: Optional[Dict[str, pd.Series]] = None) -> NFPPredictorModel: ...
    def calibrate_intervals(self, residuals: np.ndarray, confidence: float = 0.80) -> Tuple[float, float]: ...
    def predict(self, X: pd.DataFrame, consensus_median: Optional[float] = None, consensus_std: Optional[float] = None, blend_consensus: bool = False) -> NFPPredictionOutput: ...
    def compute_news_timeline(self, incoming_events: List[Dict[str, Any]]) -> List[Dict[str, Any]]: ...
```

### 12.4 Anti-Overfitting Walk-Forward Validation (`src.backtest.nfp_validation_engine`)
```python
@dataclass(frozen=True)
class NFPValidationSummary:
    mse_model: float
    rmse_model: float
    mae_model: float
    mse_naive: float
    mse_consensus: Optional[float]
    diebold_mariano_stat: float
    diebold_mariano_pvalue: float
    hit_rate_direction: float
    coverage_80_pct: float
    pbo_probability: float
    historical_forecasts: pd.DataFrame

def compute_diebold_mariano(e1: Any, e2: Any, power: int = 2) -> Tuple[float, float]: ...
def run_walk_forward_nfp_validation(
    features_df: pd.DataFrame,
    target: pd.Series,
    min_train_months: int = 48,
    model_type: str = "ensemble",
    consensus: Optional[pd.Series] = None,
    sector_targets: Optional[Dict[str, pd.Series]] = None,
) -> NFPValidationSummary: ...
```

### 12.5 Inflation-Labor Transmission & Macro Regime Bridge (`src.analytics.engines.macro_inflation_nfp_bridge`)
```python
@dataclass(frozen=True)
class InflationLaborLinkage:
    real_wage_growth: float
    wage_push_inflation_pressure: float
    margin_compression_risk: float
    breakeven_momentum_zscore: float
    beveridge_ratio_vu: float
    cleveland_fed_nowcast_cpi_mom: Optional[float]
    inflation_regime: str                # "Stagflationary" | "Reflationary" | "Goldilocks" | "Disinflationary"
    consensus_dispersion_iqr: float
    whisper_skew: float

def classify_macro_regime(cpi_mom: float, real_wage_growth: float, be_zscore: float, vu_ratio: float) -> str: ...
def compute_consensus_dispersion(consensus_forecasts: Optional[Sequence[float]] = None, whisper_forecasts: Optional[Sequence[float]] = None) -> Tuple[float, float]: ...
def evaluate_inflation_labor_linkage(
    cpi_series: pd.Series,
    wages_series: pd.Series,
    breakeven_series: pd.Series,
    jolts_series: Optional[pd.Series] = None,
    unemp_series: Optional[pd.Series] = None,
    ppi_series: Optional[pd.Series] = None,
    cleveland_fed_cpi: Optional[float] = None,
    consensus_forecasts: Optional[Sequence[float]] = None,
    whisper_forecasts: Optional[Sequence[float]] = None,
) -> InflationLaborLinkage: ...
```


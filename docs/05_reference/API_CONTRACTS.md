# System API Contracts & Service Interfaces
## Pikachu Quantitative Analytics Platform

**Document Version:** 2.0.0  
**Scope:** UnifiedDAO, Pricing Engines, AI Gateway, and Data Access Interfaces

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

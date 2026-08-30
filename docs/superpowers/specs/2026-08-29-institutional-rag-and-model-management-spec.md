# 🧠 Institutional Research Portal RAG & Active/Backup AI Architecture Specification

---

## 🎯 Executive Overview & Goals

This specification details the mathematical formulas, system architecture, data schemas, retrieval mechanics, and runtime failover protocols for two core platform extensions:
1. **Institutional Sell-Side Research RAG & Macro Intelligence Portal**: An end-to-end multi-modal research ingestion, zero-latency sidecar extraction, hybrid search with Reciprocal Rank Fusion (RRF), Unified DAO mark-to-market trade blotter, and 2-Tier Central Bank Hawk/Dove speech classifier.
2. **Two-Tier Active & Backup AI Model Management Architecture**: A project-wide model profile governance layer allowing users to assign an **Active Profile** (default primary engine) and a **Backup Profile** (automatic failover fallback engine), with automated exception handling across all agents, graphs, vision pipelines, and dashboard tabs.

---

## 🏛️ System Architecture

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                 1. DOCUMENT INGESTION & SIDECARS                                 │
│  - Raw Sell-Side PDFs (J.P. Morgan, Goldman Sachs, Morgan Stanley, BNP Paribas, Citi)           │
│  - Multi-Modal Sidecars: data/processed/<DocID>/                                                 │
│    ├── <DocID>_source.md (Clean GFM Markdown text & tables via Docling TableFormer)              │
│    ├── sidecar.json      (Structured metadata: dealer, title, date, themes, trade_ideas, cb)     │
│    └── figures/          (Charts, infographics, and macro visual tables)                         │
└─────────────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                  │
                                                  ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                            2. HYBRID RETRIEVAL & QUERY PLANNING LAYER                            │
│  - Vector Embedding Similarity (Cosine metric on document chunks)                                │
│  - BM25 / Lexical Sparse Search (Exact financial terminology, tickers, rates)                   │
│  - Reciprocal Rank Fusion (RRF): Score(d) = Σ [ 1 / (k + rank_vec(d)) + 1 / (k + rank_bm25(d)) ]│
│  - Half-Life Recency Decay: RecencyFactor = exp( - ln(2) * Δdays / HalfLifeDays )                │
│  - Multi-Step Macro Query Planner (Decomposes complex macro queries into targeted sub-searches)  │
└─────────────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                  │
                                                  ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                           3. STRUCTURED EXTRACTION & ABSTENTION GATES                            │
│  - TradeIdeaSchema: Extract structured trade ideas with entry, stop, target, catalysts, rationale│
│  - Strict Abstention Gate: Returns empty trade list if confidence score < threshold (0.60)       │
│  - HawkDoveSpeechSchema: Extracts CB speaker, meeting date, tone score (-1.0 to +1.0), policy bias│
│  - 2-Tier Cascade Scorer:                                                                        │
│    • Tier 1: Regex & Heuristic Keyword Scorer (Hawkish/Dovish lexicon frequencies)              │
│    • Tier 2: Active Flagship LLM Arbiter (Invoked on ambiguous texts or polarity conflict)       │
└─────────────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                  │
                                                  ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                  4. UNIFIED DAO TRADE BLOTTER & MTM VALUATION ENGINE (ZERO AMADIS)               │
│  - Replaces all proprietary Amadis curve dependencies with Canonical Unified DAO                │
│  - Formula-verified Outright & Option Pricers:                                                   │
│    • FX Outrights:   F(t,T) = S_t * [ DF_foreign(T) / DF_domestic(T) ]                           │
│    • FX Options:     Garman-Kohlhagen (1983) Black-Scholes Vanilla Call/Put with Delta Grids     │
│    • Rate Swaps/IRS: PV = Notional * Σ [ (R_fixed - L_t) * τ_i * DF(t_i) ]                       │
│  - Live Mark-to-Market Portfolio PnL & Performance Attribution Blotters                          │
└─────────────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                  │
                                                  ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                  5. TWO-TIER ACTIVE & BACKUP MODEL GOVERNANCE & AUTO-FAILOVER                     │
│  - config/llm_profiles.json & src/core/llm_profiles.py:                                          │
│    • ⭐ Active Profile (is_default: true): Primary engine across agents, copilot, vision, tabs  │
│    • 🛡️ Backup Profile (is_backup: true): Designated fallback engine                            │
│  - Automated Exception Interceptor & Resilient Failover Handlers:                                │
│    • In src/core/llm_agent.py, copilot_graph.py, agent_graph.py, vision_quant_tab.py             │
│    • Transparently reruns requests on backup engine upon primary failure (504, timeout, auth)    │
│  - UI Model Manager (src/dash_app/tabs/llm_profiles_tab.py): Set Active, Set Backup, Ping Tests │
└─────────────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                  │
                                                  ▼
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                   6. PRESENTATION & WORKSPACES                                   │
│  - /research-rag (AI Menu): Institutional Sell-Side Research Portal & Trade Idea Synthesizer    │
│  - /cb-policy    (Macro Context Menu): Upgraded 2-Tier Central Bank Hawk/Dove Speech Analyzer   │
│  - Pikachu Copilot Slideout: Live Active ⭐ and Backup 🛡️ Profile status badges                 │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 📐 Mathematical Specifications & Algorithms

### 1. Reciprocal Rank Fusion (RRF) with Half-Life Recency Decay

For a given query $q$ and a set of candidate document chunks $D$:
1. Let $r_v(d)$ be the 1-based rank of document $d$ from dense vector embedding retrieval.
2. Let $r_l(d)$ be the 1-based rank of document $d$ from sparse BM25 / keyword retrieval.
3. The base RRF score is computed with smoothing constant $k = 60$:
   $$\text{RRF}(d) = \frac{1}{k + r_v(d)} + \frac{1}{k + r_l(d)}$$
4. The recency decay factor accounts for information obsolescence in financial research:
   $$\text{Decay}(d) = \exp\left( - \frac{\ln(2) \times \Delta t_d}{\tau_{1/2}} \right)$$
   where $\Delta t_d = \text{days between document publication date and current date}$, and $\tau_{1/2} = 90\text{ days}$ (default half-life).
5. The combined composite relevance score is:
   $$\text{Score}_{\text{final}}(d) = \text{RRF}(d) \times \left( (1 - w_{\text{rec}}) + w_{\text{rec}} \times \text{Decay}(d) \right)$$
   where $w_{\text{rec}} = 0.30$ is the recency weighting parameter.

---

### 2. Quantitative Trade Normalization & Pricing Formulas

All trade ideas extracted from dealer research are normalized into canonical quantitative structures and priced via the project's **Unified DAO (`src.data.dao`)**:

#### A. FX Forward Outright Pricing
Given Spot rate $S_t$, foreign discount curve $DF_f(T)$, and domestic discount curve $DF_d(T)$:
$$F_{t, T} = S_t \times \frac{DF_f(T)}{DF_d(T)}$$
$$\text{Mark-to-Market PV}_t = \text{Direction} \times \left( F_{t, T} - K_{\text{entry}} \right) \times \text{Notional} \times DF_d(T)$$
where $\text{Direction} = +1$ for Long, $-1$ for Short.

#### B. Garman-Kohlhagen FX Option Pricing
For European FX options with strike $K$, spot $S$, domestic rate $r_d$, foreign rate $r_f$, volatility $\sigma$, and time to expiry $T$:
$$d_1 = \frac{\ln(S/K) + \left(r_d - r_f + \frac{1}{2}\sigma^2\right)T}{\sigma \sqrt{T}}, \quad d_2 = d_1 - \sigma \sqrt{T}$$
$$\text{Call Price} = S e^{-r_f T} N(d_1) - K e^{-r_d T} N(d_2)$$
$$\text{Put Price} = K e^{-r_d T} N(-d_2) - S e^{-r_f T} N(-d_1)$$
$$\Delta_{\text{Call}} = e^{-r_f T} N(d_1), \quad \Delta_{\text{Put}} = -e^{-r_f T} N(-d_1)$$

#### C. Interest Rate Swap (IRS) Mark-to-Market
For a fixed-for-floating interest rate swap with fixed rate $R_{\text{fixed}}$, floating fixings $L_i$, payment fractions $\tau_i$, and discount factors $DF(t_i)$:
$$\text{PV}_{\text{Receiver}} = \text{Notional} \times \sum_{i=1}^n \left( R_{\text{fixed}} - S_i \right) \times \tau_i \times DF(t_i)$$
$$\text{PV}_{\text{Payer}} = - \text{PV}_{\text{Receiver}}$$
where $S_i$ is the par swap forward rate matching the floating period.

---

### 3. Central Bank Hawk/Dove 2-Tier Cascade Classifier

The speech scoring engine evaluates transcripts, press conferences, and policy statements:
1. **Tier 1: Heuristic Keyword & Lexicon Density**:
   - Computes frequencies of hawkish terms ($H = \{\text{tighten, hike, inflation pressure, above target, restrictive, upside risks}\}$) and dovish terms ($D = \{\text{cut, ease, downside risks, below target, accommodation, slack, decelerate}\}$).
   - Heuristic score:
     $$S_{\text{heur}} = \frac{|H| - |D|}{|H| + |D| + \epsilon} \in [-1.0, +1.0]$$
2. **Abstention Gate**:
   - If $|H| + |D| < \text{MinTokens}$ (insufficient signal), the heuristic classifier abstains ($S = 0.0$, flag: `ABSTAIN_LOW_SIGNAL`).
3. **Tier 2: Flagship LLM Escalation**:
   - Triggered when $|S_{\text{heur}}| < 0.20$ (ambiguous neutral zone) or polarity conflict is detected between sections.
   - Invokes the **Active AI Engine** with structured JSON output enforcing `HawkDoveSpeechSchema`.

---

## ⚙️ Model Profile Management & Failover Contracts

### Configuration Schema (`config/llm_profiles.json`)

```json
[
  {
    "name": "Antigravity Gateway (Rosematcha)",
    "provider": "custom",
    "model": "gemini-3.7-flash-high",
    "base_url": "https://model2.rosematcha.cc/antigravity/v1",
    "api_key": "password1",
    "temperature": 1.5,
    "max_tokens": 4096,
    "agent_mode": true,
    "streaming": true,
    "fallbacks": ["gemini-3.5-flash-low"],
    "description": "Antigravity high-speed multi-model gateway hosted at model2.rosematcha.cc",
    "tags": ["Antigravity", "Gemini", "Fast", "Tool-Calling"],
    "is_default": true,
    "is_backup": false
  },
  {
    "name": "gcli",
    "provider": "custom",
    "model": "gemini-3.5-flash-low",
    "base_url": "https://model2.rosematcha.cc/antigravity/v1",
    "api_key": "password1",
    "temperature": 1.4,
    "max_tokens": 2048,
    "agent_mode": true,
    "streaming": true,
    "fallbacks": [],
    "description": "Configurable endpoint for self-hosted enterprise model clusters or backup instances.",
    "tags": ["Custom", "Self-Hosted", "vLLM", "LM-Studio"],
    "is_default": false,
    "is_backup": true
  }
]
```

### Profile Registry API Contracts (`src/core/llm_profiles.py`)

| Function | Signature | Description |
| :--- | :--- | :--- |
| `get_active_profile` | `() -> Dict[str, Any]` | Returns the active profile dictionary (`is_default == True`). |
| `set_active_profile` | `(name: str) -> bool` | Designates target profile as active, unsets active on others, clears backup if previously marked. |
| `get_backup_profile` | `() -> Optional[Dict[str, Any]]` | Returns designated backup fallback profile (`is_backup == True`). |
| `set_backup_profile` | `(name: str) -> bool` | Designates target profile as backup, unsets backup on others, clears active if previously marked. |
| `get_active_and_backup_profiles` | `() -> Tuple[Dict, Optional[Dict]]` | Returns `(active_dict, backup_dict)` in one call. |
| `sort_profiles_by_catalog_order` | `(profiles: List[Dict]) -> List[Dict]` | Sorts by ranking: Active (0) $\rightarrow$ Backup (1) $\rightarrow$ Operational (2) $\rightarrow$ Unconfigured (3). |

### Failover Execution Protocol
In execution harnesses (`src/core/llm_agent.py`, `src/core/copilot_graph.py`, `src/core/agent_graph.py`, `src/dash_app/tabs/vision_quant_tab.py`):
```python
try:
    return _execute_with_config(primary_config)
except Exception as primary_exc:
    backup_profile = get_backup_profile()
    if backup_profile:
        logger.warning("Primary engine failed (%s). Failing over to Backup Profile '%s'...", primary_exc, backup_profile['name'])
        backup_config = profile_to_provider_config(backup_profile)
        return _execute_with_config(backup_config)
    raise primary_exc
```

---

## 🧪 Verification Matrix & Test Evidence

| Pillar / Component | Test Script | Verification Target | Status |
| :--- | :--- | :--- | :--- |
| **Active/Backup Governance** | [`run_profile_tests.py`](file:///u:/PythonN/run_profile_tests.py) | Active/Backup assignment, immutability, catalog hierarchy, and automatic failover | **100% PASS** ✅ |
| **Pillar 1: Schemas & Gates** | [`run_rag_tests.py`](file:///u:/PythonN/run_rag_tests.py) | Pydantic validation, Abstention gates, and schema integrity | **100% PASS** ✅ |
| **Pillar 2: Trade Normalizer** | [`run_rag_tests.py`](file:///u:/PythonN/run_rag_tests.py) | FX Outright, Options & Swap pricing formula accuracy | **100% PASS** ✅ |
| **Pillar 3: DAO MTM Valuation** | [`run_rag_tests.py`](file:///u:/PythonN/run_rag_tests.py) | Real-time mark-to-market blotter and PnL calculation via Unified DAO | **100% PASS** ✅ |
| **Pillar 4: Hawk/Dove Cascade** | [`run_rag_tests.py`](file:///u:/PythonN/run_rag_tests.py) | 2-Tier Heuristic + Active LLM cascade with abstention logic | **100% PASS** ✅ |
| **Pillar 5: Hybrid Retrieval** | [`run_rag_tests.py`](file:///u:/PythonN/run_rag_tests.py) | BM25 + Vector RRF ranking and half-life recency decay | **100% PASS** ✅ |

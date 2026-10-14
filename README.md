# Pikachu — Quantitative Analytics & Macro Trading Platform

**Version:** V2.2.0  
**Audit & Governance Status:** 51-Route Institutional Fleet Certified & Zero-Mock Policy Compliant  

Pikachu is an institutional-grade quantitative analytics, pricing, and risk management platform designed for macro trading, rates RV, options pricing, systematic backtesting, and market intelligence across 51 dashboard routes and 48 functional tabs.

---

## 🏛️ Core Architecture & Subsystems

```
Pikachu Platform Architecture (51 Routes / 10 Functional Groups)
├── 📈 Group 1 & 3: Rates, Curves & Fixed Income (Desk Alpha)
│   ├── SOFR/IRS term structures, Key-Rate DV01, OIS bootstrapping (/rates, /curve-hub, /curve-monitor)
│   ├── Singapore Rates workbench: SORA curves, SGS auction calendar, cross-market RV (/singapore-rates)
│   └── 2s5s10s / 5s10s30s butterfly spreads, swap spreads, DV01-neutral weights (/rates-rv)
├── 💱 Group 4: FX Volatility & Cross-Currency Basis (Desk Alpha)
│   ├── CFETS RMB fixing & PBOC parity predictor with CIX tracking (/cfets)
│   ├── Bloomberg BFIX snapshot parity & execution pricing (/bfix)
│   ├── Cross-Currency CIP carry & basis term structures (/fx-carry)
│   └── Volatility surface calibration: Hagan SABR, SVI, Vanna-Volga smiles (/fxvol, /vol-lab)
├── 📊 Group 2: Equities & Regional Market Microstructure (Desk Beta)
│   ├── Cash equity monitor, index depth & microstructural imbalance (/equity)
│   └── Korea market flows: KRX foreign institutional flow, SEIBRO depository holdings, BOK BOP (/korea-flows)
├── 🌍 Group 5 & 6: Macro Regime & Cross-Asset Evidence (Desk Gamma)
│   ├── Economics & Macro Monitor Board: Fed policy expectations, inflation metrics, business cycle (/macro-monitor)
│   ├── Macro Surprise Index & China CPI/PPI dislocation monitors (/macro-surprise)
│   ├── Central Bank Policy Snapshots: Taylor Rule models, meeting distributions (/cb-policy, /macro-scoring)
│   └── Cross-Asset Relative Value: Correlation matrices, PCA factor decomposition, rolling beta (/cross-asset)
├── ⚡ Group 7, 8 & 9: Quantitative Sourcing, Pricing & Systematic Backtesting (Desk Delta)
│   ├── DeMark Sequential / Combo (Setup 9 / Countdown 13) exhaustion indicators (/demark)
│   ├── Multi-Strategy Backtesting: Vectorized & event-driven engines with auto-roll & slippage (/backtest)
│   ├── CTA Momentum & Time-Series Trend models: Fast/medium/slow speeds & positioning extremes (/cta)
│   ├── QuantLib Option Strategy Builder & exotic barrier pricer (/quantlib, /trade-expression)
│   └── Trade Idea Funnel: Multi-factor scoring, z-score filters, candidate sizing (/funnel, /trade-scanner)
└── 🤖 Group 10: AI Quant Lab, RAG & Data Infrastructure (Desk Zeta)
    ├── Kronos AI Forecast: Amazon Chronos-Bolt, Nixtla StatsForecast, and deep pattern models (/kronos)
    ├── Research RAG: 25 institutional sources across 6 domains (MSF Institutional Architecture) (/research-rag)
    ├── AI Command Center: Control plane for research runs & hypothesis staging (/ai-command)
    └── Dual-Storage Data Hub: Unified DAO, MariaDB cluster, SQLite fallback, and database explorer (/database)
```

---

## 📚 Standard Documentation Suite (Diátaxis Hierarchy)

```
docs/
├── 01_product/           # Product vision, PRD, and roadmap
│   ├── PRD.md            # Master Product Requirements Document
│   └── ROADMAP.md        # Consolidated product backlog & enhancements
├── 02_architecture/      # Engineering blueprints, schemas & data ingestion
│   ├── SYSTEM_ARCHITECTURE.md # System architecture, layers, and IPC
│   ├── MASTER_SPECIFICATION.md# Engineering specifications, algorithms & storage
│   └── DATA_INGESTION.md # Data feed dictionary, dual storage backends, and schemas
├── 03_methodologies/     # Mathematical research papers & quantitative models
│   ├── CFETS_Engine.md   # PBOC fixing, Bloomberg CIX formula, cross-currency basis
│   ├── FX_Vol_Surface.md # SABR, SVI, Vanna-Volga pricing
│   ├── Rates_RV_Beta.md  # Key-Rate DV01, SOFR/IRS term structures
│   ├── China_Trade_Flows.md # Stock Connect, AH premium, National Team
│   └── CTA_Momentum.md   # Time-Series Momentum, trend-following strategies
├── 04_workflows/         # Front-office trader & operational workflows
│   ├── financial_workflows.md # Macro, Vol, Rates RV, and Backtesting walkthroughs
│   └── operational_uat.md# System testing, UAT & database health guides
├── 05_reference/         # Formal interface contracts & return schemas
│   ├── API_CONTRACTS.md  # Unified DAO, LiteLLM gateway, and research schemas
│   └── ValuationResult.md# Standardized pricer return interface
├── 06_runbooks/          # Operational runbooks & troubleshooting
│   ├── deployment.md     # WSGI setup, Waitress, port mappings, and credentials
│   └── bloomberg-restart.md # Bloomberg terminal connection recovery
└── 07_archive/           # Historical audit logs & walkthroughs (Point-in-Time)
    ├── audits/           # Code reviews and defect remediation logs
    └── walkthroughs/     # E2E browser audit reports & persistence ledgers
```

---

## 🛡️ Governance & Quality Standards

1. **Strict Zero-Mock / Synthetic Data Policy (`CLAUDE.md`):**
   * The platform strictly forbids generating synthetic random walks (`np.random.normal`), hardcoded mock positions, or static benchmark price dictionaries when market data is unavailable.
   * All missing or unpopulated data series signal `DataStatus.UNAVAILABLE` with an actionable `dbc.Alert` warning prompting data ingestion.
2. **Dual-Backend Storage Engine Dialect Neutrality:**
   * **Production**: MariaDB 10.11+ via native C-connector (`mariadb+mariadbconnector://`) with InnoDB row-level locking and atomic connection-scoped temporary staging tables.
   * **Local / Testing**: Standalone SQLite engine with auto-provisioned schema (`_ensure_sqlite_tables`), native `rowid` primary key resolution, and `DROP TABLE IF EXISTS` syntax compatibility.
   * Database qualifiers (e.g. `pikachu_v2.`) are normalized automatically to prevent syntax mismatch.
3. **Sub-Millisecond Router Performance & Hot-Reload Safety:**
   * Dynamic `importlib.reload()` calls inside the routing layer are gated behind `DASH_HOT_RELOAD=1`. In production and normal operation, warm route switches resolve in $< 1\text{ ms}$, eliminating worker thread starvation on Waitress WSGI.
4. **Zero-Cold-Load Pre-Rendered Layouts:**
   * Analytical views (`/portfolio`, `/vol-lab`, `/kronos`, `/macro-monitor`) pre-render initial figures, metrics cards, and blotters directly on mount with `prevent_initial_call=True`. Analysts are greeted with immediate data density rather than blank containers or 30-second blocking vendor timeouts.
5. **Defensive Numerics & Parquet Pushdown Filtering:**
   * All ratio, pricing, and volume-weighted metrics include denominator guards (`volume > 0`) to prevent `ZeroDivisionError`.
   * Parquet reads use PyArrow sequential pushdown filters strictly typed with `datetime.date` objects against `date32[day]` columns, preventing `ArrowNotImplementedError`.
6. **Asynchronous Execution & Process-Level Task Isolation:**
   * Long-running compute tasks (universe-scale RV scans, multi-year backtests, Monte Carlo simulations) run decoupled via `TaskManager` on isolated worker processes (`multiprocessing.Process`).
   * **Instant Kill Switch**: Running tasks are assigned OS PIDs with a 1-click termination hook (`psutil.Process(pid).kill()`), immediately freeing CPU and RAM without GIL contention.
   * **Tab Navigation Resilience**: Results are cached by `job_id` on disk (`.dash_background_cache/jobs/`), allowing PMs to switch tabs freely without losing state.
7. **Strict Browser Audit & Zero-Server-Restart Guarantee:**
   * Platform verification operates exclusively via passive HTTP/Playwright browser automation against `http://127.0.0.1:8050/`. Server kill commands (`taskkill /IM python.exe`, `pika restart`) are strictly prohibited during audit cycles.
   * Audit log parsers apply recency filtering (`--recent-hours`, `--since`) to eliminate stale evidence leakage.
8. **Persistent AI Copilot & Single-Page In-App Navigation:**
   * **Multi-Session Disk Persistence**: Conversation histories are stored in `data/copilot_sessions/{id}.json` via `CopilotSessionManager`, surviving browser refreshes and tab navigations via local storage session pointers (`dcc.Store(id="copilot-active-session-id", storage_type="local")`).
   * **In-App Navigation Interceptor**: Internal Markdown links in chat (e.g. `[Rates RV](/rates-rv)`) are intercepted client-side by `assets/copilot_nav.js` to trigger single-page route changes without opening new browser tabs or reloading the page.
   * **Viewport Grounding ("See What the User Sees")**: Current route pathname and master ticker are dynamically resolved via `CopilotContextResolver` and injected into the ReAct agent prompt, grounding conversational reasoning directly in the active dashboard view.

---

## 🚀 Getting Started

### Prerequisites
* Python 3.10+ (Python 3.12 recommended)
* QuantLib C++ Python bindings (`QuantLib-Python`)
* MariaDB 10.11+ or SQLite backend for Unified DAO

### Startup
To start the multi-tab Plotly Dash application via the institutional WSGI server:
```bash
python pikachu_dash.py
```
The interface is served on `http://127.0.0.1:8050` with 51 routes across 48 specialized quantitative analytics tabs.

### Verification & Testing
```powershell
# Run DAO storage engine verification (SQLite & MariaDB compatibility)
pytest tests/data/dao/test_storage.py

# Run cold-load latency benchmark across core routes
pytest tests/dash_app/test_route_cold_load.py

# Run Copilot multi-session persistence & in-app navigation E2E verification
python scripts/verify_copilot_persistence.py

# Run browser persistence verification across analytical fleet
python scripts/audit_browser/verify_persistence.py
```


# Pikachu — Quant Analytics Project

## Project Overview
A quantitative analytics platform for macro trading, options pricing, and risk management. 
**Audit Status:** Architecturally remediated and institutional-grade compliant (V2.1.0 — Platform-wide UAT & Zero-Mock Remediation Complete).

## Methodology & Standards
- **Institutional Audit Compliance**: Every component must pass 4 mandatory gates: Mathematical Precision, Economic Utility, Parametric Robustness, and Financial Sanity.
- **Strict Zero-Mock / Synthetic Data Policy**: Strictly enforced across all 48 UI tabs and backend calculation engines. When DAO market data is unavailable or unpopulated, fallbacks must signal `DataStatus.UNAVAILABLE` with an actionable `dbc.Alert` warning; generating synthetic random walks (`np.random.normal`), hardcoded mock positions, or static benchmark price dictionaries is strictly prohibited.
- **Session State Isolation**: Multi-analyst UI sessions must maintain isolated state. Never store client conversation history or tactical parameters in module-level global variables; all state must reside in client-scoped stores (e.g. `dcc.Store(storage_type='session')`).
- **Asynchronous Execution & Process-Level Task Isolation**: Heavy background operations (multi-year backtesting, universe-scale seasonality scans, rates RV scans, multi-asset PCA regressions) must run asynchronously via `TaskManager` on isolated worker processes (`multiprocessing.Process`) with instant OS-level PID kill capability (`psutil.Process(pid).kill()`) and disk result caching (`.dash_background_cache/jobs/`), allowing PMs to navigate tabs freely without state loss or worker thread starvation. Inactive tabs must defer on initial load via `prevent_initial_call=True`.
- **TDD (Test-Driven Development)**: Mandatory for all new development and remediation. Every bug fix must include a reproducing test case.
- **Path Portability**: All system paths must be project-relative using `PROJECT_ROOT` and `pathlib.Path`. Hardcoded OS-specific absolute paths are strictly prohibited.
- **Circuit Breaker Pattern**: Required for all DAO-layer data fetching to prevent cascading UI failures.
- **Centralized Ticker Registry**: All asset symbols must be resolved through `src/core/dao/registry.py`.
- **Governance & Freshness**: Automated freshness validation (24h threshold) and proactive ingestion triggers integrated into `UnifiedDAO`.
- **Systematic Observability**: Centralized logging via `loguru` with UI-integrated audit logs.
  - **Config**: `src/core/logging_setup.py` — configures loguru sinks (stderr + `outputs/system_audit.log` with 10 MB rotation) and installs an `InterceptHandler` that bridges all stdlib `logging` calls → loguru.  Also calls `logging.captureWarnings(True)` to route `warnings.warn()` into the same pipeline.
  - **Initialization**: Explicitly imported at startup in `pikachu_dash.py` (must remain an early import before any other module creates a stdlib logger).
  - **Viewing logs**: File at `outputs/system_audit.log`; Dashboard "System Audit & Compliance Logs" tab (`src/dash_app/tabs/system_logs_tab.py`) with auto-refresh, filtering, and KPI cards; stderr in development console.
  - **Convention**: Modules use `import logging; logger = logging.getLogger(__name__)` (stdlib pattern, routed through InterceptHandler).  Direct `from loguru import logger` is acceptable but not required.
- **Institutional Lifecycle Analytics**: Integrated 5-phase Fed lifecycle detection (Hiking, Terminal Rate Plateau, Pivot, Cutting, Neutral Plateau) for contextual signal filtering.
- **Universe-Scale Seasonality**: Implemented parallelized background scanning engine with cached Data Mart storage for full-database coverage.
- **Backtesting Robustness**: Added Institutional Quick-Start Templates, automated backtest error diagnostics, and parameter tooltips for enhanced usability.
- **Multi-Factor Scorecarding**: Institutional cross-asset scorecarding (Momentum, Carry, Economic Momentum) integrated via `UnifiedDAO`.
- **Institutional Data Catalog & Multi-Source RAG**: Codified 25 institutional sources across 6 domains (Capula / MSF architecture) with 14 fixed income microstructure feeds (TGA, STRIPS, auctions, COT, FR2004, TIC), zero-latency query routing (<5ms), and dual-verification Playwright assertions.
- **Dual-Tier AI Profile Resilience**: Real-time failover between `⭐ Active` primary and `🛡️ Backup` secondary AI engines with seamless mutual exclusion.

## Directory Structure
```
src/
  backtest/     # Consolidated backtesting engines
  core/         # Bloomberg API, Gmail API, config, LiteLLM gateway, LLM profiles
  dash_app/     # Plotly Dash primary UI tabs & components (48 tabs)
  dashboard/    # Streamlit dashboard & calculation engines
  data/         # Data fetching, storage, market data pipelines, Unified DAO
  pricing/      # Options pricers, IR curves, FX carry, QuantLib engines
  rag/          # Institutional Research RAG, 25-source data catalog, sidecars, MTM blotter
  risk/         # Risk analytics, scenario pricing, positioning, XVA
  strategies/   # Trading signals, macro frameworks (inc. signal scorecards)
  vision_quant/ # Multi-factor scoring engines
  dashboard/utils/ # Caching and performance utilities
config/         # Environment configs, LLM profiles, curve registry
data/market/    # Market data CSVs/Excel
docs/           # Standardized documentation suite (Diátaxis structure)
  01_product/   # PRD.md, ROADMAP.md
  02_architecture/ # SYSTEM_ARCHITECTURE.md, MASTER_SPECIFICATION.md, DATA_INGESTION.md
  03_methodologies/ # Mathematical models & research papers
  04_workflows/ # financial_workflows.md, operational_uat.md
  05_reference/ # API_CONTRACTS.md, ValuationResult_Interface.md
  06_runbooks/  # deployment.md, bloomberg-restart.md
  07_archive/   # Historical audit reports & walkthroughs
outputs/        # Charts, reports, backtest results, system logs
```

## Agent System
Specialized agents are available in `src/agents/`. Use them proactively:

| Task | Agent | When |
|------|-------|------|
| Strategy / signal / backtest | `mle-reviewer` | Mandatory for quant logic |
| Data pipelines / SQL | `database-reviewer` | Mandatory for DAO-layer code |
| Auth / API / secrets | `security-reviewer` | Mandatory for secrets hardening |
| Cleanup dead code | `refactor-cleaner` | Maintenance phase |

### How to Invoke an Agent
```
Task → description: "Review quant strategy"
       prompt: [apply MLE standards from src/agents/mle-reviewer.md]
```

## Code Standards
- **DAO-First**: Always use `src.data.dao` for all data access. Never execute raw SQL or local data-reading logic.
- **Zero Mock / Synthetic Data**: Strictly enforced. Fallbacks must signal `DataStatus.UNAVAILABLE` with an alert; never generate random numbers (`np.random.normal`) or hardcode static prices/returns.
- **Defensive Numerics**: All ratio and pricing calculations must guard against zero-division (e.g. volume sums, option strikes, time-to-expiry) and sanitize user inputs before invoking C++ kernels.
- **Secrets Management**: No hardcoded credentials. Use `os.getenv` with `OLLAMA_API_KEY`, `USER_IDENTITY`, etc.
- **Logging**: Use `import logging; logger = logging.getLogger(__name__)` in all modules.  The `InterceptHandler` in `src/core/logging_setup.py` routes everything through loguru to the centralized audit log.  Never use `print(..., file=sys.stderr)` for error reporting — use `logger.error()`.  Do not call `logging.basicConfig()` in application modules; the centralized config handles it.
- **Testing**: All public functions require `pytest` coverage.
- **Max Function Length**: 50 lines.

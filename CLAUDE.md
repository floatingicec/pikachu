
# Pikachu — Quant Analytics Project

## Project Overview
A quantitative analytics platform for macro trading, options pricing, and risk management. 
**Audit Status:** Architecturally remediated and institutional-grade compliant (V2.0.2).

## Methodology & Standards
- **Institutional Audit Compliance**: Every component must pass 4 mandatory gates: Mathematical Precision, Economic Utility, Parametric Robustness, and Financial Sanity.
- **TDD (Test-Driven Development)**: Mandatory for all new development and remediation. Every bug fix must include a reproducing test case.
- **Path Portability**: All system paths must be project-relative using `PROJECT_ROOT` and `pathlib.Path`. Hardcoded OS-specific absolute paths are strictly prohibited.
- **Circuit Breaker Pattern**: Required for all DAO-layer data fetching to prevent cascading UI failures.
- **Centralized Ticker Registry**: All asset symbols must be resolved through `src/core/dao/registry.py`.
- **Governance & Freshness**: Automated freshness validation (24h threshold) and proactive ingestion triggers integrated into `UnifiedDAO`.
- **Systematic Observability**: Centralized logging via `loguru` with UI-integrated audit logs.
- **Institutional Lifecycle Analytics**: Integrated 5-phase Fed lifecycle detection (Hiking, Terminal Rate Plateau, Pivot, Cutting, Neutral Plateau) for contextual signal filtering.
- **Universe-Scale Seasonality**: Implemented parallelized background scanning engine with cached Data Mart storage for full-database coverage.
- **Backtesting Robustness**: Added Institutional Quick-Start Templates, automated backtest error diagnostics, and parameter tooltips for enhanced usability.
- **Multi-Factor Scorecarding**: Institutional cross-asset scorecarding (Momentum, Carry, Economic Momentum) integrated via `UnifiedDAO`.

## Directory Structure
```
src/
  backtest/     # Consolidated backtesting engines
  core/         # Bloomberg API, Gmail API, config, utilities
  dashboard/    # Streamlit dashboard
  data/         # Data fetching, storage, market data pipelines
  pricing/      # Options pricers, IR curves, FX carry, demark
  risk/         # Risk analytics, scenario pricing, positioning
  strategies/   # Trading signals, macro frameworks (inc. signal scorecards)
  vision_quant/ # Multi-factor scoring engines
  dashboard/utils/ # Caching and performance utilities
config/         # Environment configs
data/market/    # Market data CSVs/Excel
outputs/        # Charts, reports, backtest results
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
- **Zero Mock / Synthetic Data**: Strictly enforced. Fallbacks must signal `DataStatus.UNAVAILABLE`.
- **Secrets Management**: No hardcoded credentials. Use `os.getenv` with `OLLAMA_API_KEY`, `USER_IDENTITY`, etc.
- **Logging**: All operations must utilize the standardized `loguru` middleware for trace-id propagation and audit trails.
- **Testing**: All public functions require `pytest` coverage.
- **Max Function Length**: 50 lines.

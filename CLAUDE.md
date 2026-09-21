# Pikachu — Quant Analytics Project

## Project Overview

A quantitative analytics platform for macro trading, options pricing, and risk management.

## Directory Structure

```
src/
  backtest/     # Consolidated backtesting engines (portfolio_backtester.py, engine.py, event_study_engine.py, etc.)
  core/         # Bloomberg API, Gmail API, config, utilities
  dashboard/     # Streamlit dashboard (pikachu.py)
  data/         # Data fetching, storage, market data pipelines
  pricing/      # Options pricers, IR curves, FX carry, demark
  risk/         # Risk analytics, scenario pricing, positioning
  strategies/    # Trading signals, macro frameworks, CBBC/warrants
scripts/        # Utilities, migration scripts
config/         # Environment configs, universe definitions
data/market/    # Market data CSVs, Excel files
outputs/        # Charts, reports, backtest results
```

## External Tools & Libraries Reference

- **AkShare**: `akshare` — Primary open-source scraper for A-share, GACC Customs, SAFE, and PBOC public series.
- **xbbg**: `xbbg` (powered by `blpapi`) — Preferred institutional Bloomberg API wrapper across `antig` and `venv312` for low-latency market data extraction (`bdp`, `bdh`, `bds`).
- **Crawl4AI**: `crawl4ai` (GitHub: `unclecode/crawl4ai`) — #1 open-source AI web scraper for dynamic site parsing into LLM structured JSON / markdown.
- **QuantLib**: `QuantLib` — Fixed income, IR curve bootstrapping, FX forward, and options analytics engine.


## Agent System

Specialized agents are available in `src/agents/`. Use them proactively during development:

| Task | Agent | When |
|------|-------|------|
| Strategy / signal / backtest | `mle-reviewer` | After writing quant logic |
| Data pipelines / SQL | `database-reviewer` | After writing data code |
| Auth / API / secrets | `security-reviewer` | Before any commit |
| Cleanup dead code | `refactor-cleaner` | During maintenance |

### How to Invoke an Agent

When working on a task, use the Task tool to invoke the relevant agent:

```
Task → description: "Review macro strategy code"
       prompt: [read src/agents/mle-reviewer.md and apply to src/strategies/macro_framework.py]
```

### Agent Summary

- **mle-reviewer**: Backtest integrity, look-ahead bias, signal quality, Sharpe/Calmar metrics
- **database-reviewer**: Query optimization, schema design for market/position data
- **security-reviewer**: Secrets scanning, OWASP Top 10, financial data handling
- **refactor-cleaner**: Remove dead code, consolidate duplicates

## Workflow

1. **Plan** → Use `planner` for complex features
2. **Build** → Use `tdd-guide` (write tests first)
3. **Review** → Use `code-reviewer` + `mle-reviewer` for quant changes
4. **Secure** → Use `security-reviewer` before commits
5. **Error** → Use `build-error-resolver` when builds fail

## Code Standards

- **Data Access via DAO**: Always use `from src.data import dao` (`dao.market.history`, `dao.datasets.load`, `dao.reference.instruments`). Never execute direct raw SQL queries in UI tabs or trading strategies.
- **Canonical Symbology**: Callers may pass standard shorthand aliases (`USDJPY`, `USD/JPY`, `SPY`, `QQQ`, `GLD`, `TLT`, `SPX`, `VIX`, `DXY`, `XAU`, `US10Y`, `FED_RATE`). The DAO automatically resolves them to canonical storage symbols (`USDJPY Curncy`, `SPY US Equity`, `SPX Index`, etc.) and preserves requested column names on egress.
- **Strict ISO Currency Whitelisting**: 3-letter symbols are strictly checked against ISO currency codes (`USD`, `JPY`, `EUR`, etc.) before assigning `Curncy` yellow keys, preventing equity/ETF tickers from being mangled.
- **Zero Mock / Synthetic Data**: Never fabricate synthetic or pseudo-random market data on storage/provider misses. The DAO returns `DataStatus.UNAVAILABLE` with typed `DataWarning` rather than mock ticks.
- **Zero Hardcoded Policy Rates**: All macro rates, inflation metrics, and output gaps must be loaded dynamically via DAO datasets (e.g. `macro.taylor.inputs.latest_all`).
- **Type hints on all public functions**.
- **Parameterized SQL queries** (no string concatenation).
- **No hardcoded secrets** — use `os.getenv`.
- **Immutable patterns**: copy DataFrames, don't mutate.
- **Tests for all public functions** (`pytest`).
- **Max function length**: 50 lines.

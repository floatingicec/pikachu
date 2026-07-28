# Pikachu — Quant Analytics Project

## Project Overview

A quantitative analytics platform for macro trading, options pricing, and risk management.

## Directory Structure

```
src/
  backtest/     # Backtesting engines (c_ws.py, backtest1.py, etc.)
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
- **Crawl4AI**: `crawl4ai` (GitHub: `unclecode/crawl4ai`) — #1 open-source AI web scraper for dynamic site parsing into LLM structured JSON / markdown.
- **QuantLib**: `QuantLib` — Fixed income, IR curve bootstrapping, FX forward, and options analytics engine.


## Agent System

Specialized agents are available in `src/agents/`. Use them proactively during development:

| Task | Agent | When |
|------|-------|------|
| New feature / refactor | `planner` | Before writing code |
| Any code change | `code-reviewer` | After writing code |
| Python code | `python-reviewer` | After writing Python |
| Strategy / signal / backtest | `mle-reviewer` | After writing quant logic |
| Data pipelines / SQL | `database-reviewer` | After writing data code |
| Auth / API / secrets | `security-reviewer` | Before any commit |
| New feature | `tdd-guide` | Before writing code |
| Build fails | `build-error-resolver` | When errors occur |
| Cleanup dead code | `refactor-cleaner` | During maintenance |

### How to Invoke an Agent

When working on a task, use the Task tool to invoke the relevant agent:

```
Task → description: "Review macro strategy code"
       prompt: [read src/agents/mle-reviewer.md and apply to src/strategies/macro_framework.py]
```

### Agent Summary

- **planner**: Breaks down features into steps with file paths, dependencies, and risk
- **code-reviewer**: Security, quality, Pythonic patterns checklist
- **python-reviewer**: PEP 8, type hints, pandas/NumPy best practices
- **mle-reviewer**: Backtest integrity, look-ahead bias, signal quality, Sharpe/Calmar metrics
- **database-reviewer**: Query optimization, schema design for market/position data
- **security-reviewer**: Secrets scanning, OWASP Top 10, financial data handling
- **tdd-guide**: Write tests first, 80%+ coverage, edge cases
- **build-error-resolver**: Fix Python/build errors with minimal changes
- **refactor-cleaner**: Remove dead code, consolidate duplicates

## Workflow

1. **Plan** → Use `planner` for complex features
2. **Build** → Use `tdd-guide` (write tests first)
3. **Review** → Use `code-reviewer` + `mle-reviewer` for quant changes
4. **Secure** → Use `security-reviewer` before commits
5. **Error** → Use `build-error-resolver` when builds fail

## Code Standards

- Type hints on all public functions
- Parameterized SQL queries (no string concatenation)
- No hardcoded secrets — use `os.getenv`
- Immutable patterns: copy DataFrames, don't mutate
- Tests for all public functions (pytest)
- Max function length: 50 lines

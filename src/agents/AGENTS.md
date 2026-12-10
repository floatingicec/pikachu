# Pikachu Agents

Specialized AI agents for the Pikachu quant analytics project. Each agent is designed for a specific role and should be invoked proactively during development.

## Available Agents

| Agent | Purpose | When to Use |
|-------|---------|-------------|
| `planner` | Implementation planning | Complex features, refactoring, new strategies |
| `code-reviewer` | Code quality and security | After writing/modifying any code |
| `python-reviewer` | Python-specific review | All Python code changes |
| `security-reviewer` | Vulnerability detection | Auth, data access, API endpoints, financial data |
| `mle-reviewer` | Quant/ML review | New strategies, signal changes, pricing models, backtests |
| `database-reviewer` | Data layer review | SQL, data models, market data pipelines |
| `tdd-guide` | Test-driven development | New features, bug fixes, strategy changes |
| `build-error-resolver` | Error resolution | Build failures, import errors, type errors |
| `refactor-cleaner` | Code cleanup | Removing dead code, duplicates, consolidation |

## Usage

Agents are designed to be used proactively. After writing code:

1. Use `code-reviewer` or `python-reviewer` to check quality
2. Use `security-reviewer` for any data/auth changes
3. Use `mle-reviewer` for strategy/quant changes
4. Use `tdd-guide` when building new features

For complex features, start with `planner` before writing any code.

## Workflow

- Complex feature → **planner** → break into steps → implement → **tdd-guide** → **code-reviewer**
- Strategy change → **mle-reviewer** → backtest validation → **tdd-guide** → **code-reviewer**
- Data pipeline → **database-reviewer** → **code-reviewer** → **tdd-guide**
- Bug fix → **tdd-guide** (write failing test first) → fix → **code-reviewer**

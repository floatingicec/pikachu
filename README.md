# Pikachu — Quantitative Analytics & Macro Trading Platform

**Version:** V2.1.0  
**Audit & Governance Status:** Institutional Audit & Zero-Mock Policy Compliant  

Pikachu is an institutional-grade quantitative analytics, pricing, and risk management platform designed for macro trading, rates RV, options pricing, systematic backtesting, and market intelligence.

---

## 🏛️ Core Architecture & Subsystems

```
Pikachu Platform Architecture
├── 📈 Desk Alpha (Rates & FX): CFETS RMB fixing, PBOC parity predictor, SOFR/IRS curves, rates RV scanner, FX vol surfaces, and CIP carry.
├── 📊 Desk Beta (Equities & Derivatives): Equity monitor & market microstructure, Korea KRX/SEIBRO flows, Vol Lab (SABR/SVI fitting), and QuantLib option pricing.
├── 🌍 Desk Gamma (Macro & Cross-Asset): Macro surprise index, cross-asset correlation & PCA regime detection, central bank stance analysis, and real yield monitors.
├── ⚡ Desk Delta (Strategies & Backtesting): Multi-strategy Backtrader comparative engines, universe seasonality scanners, CTA momentum analytics, and signal radars.
├── 🛡️ Desk Epsilon (Risk, Portfolio & XVA): Monte Carlo VaR/CVaR risk engine, Basel III SA-CCR & FVA pricer, Mark-to-Market portfolio blotters, and scenario shock optimizers.
└── 🤖 Desk Zeta (AI, RAG & Data Infrastructure): Institutional Research RAG (25 data sources across 6 domains), Kronos AI signal engine, dual-tier LLM gateway, and operational database explorer.
```

---

## 📚 Institutional Documentation Suite

| Document | Location | Purpose |
| :--- | :--- | :--- |
| **Product Requirements Document (PRD)** | [`docs/PRD.md`](docs/PRD.md) | Official product specification, trader personas, functional scope across all 6 desks, and governance mandates. |
| **Master Technical Specification** | [`docs/MASTER_SPECIFICATION.md`](docs/MASTER_SPECIFICATION.md) | Engineering blueprint, mathematical formulas, QuantLib pricers, database schemas, and API contracts. |
| **System Architecture Guide** | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Detailed layer architecture diagram (DAO, Ingestion, Analytics, Dash UI). |
| **Mathematical Methodology Library** | [`docs/methodologies/`](docs/methodologies/) | Quantitative research papers (CFETS Index Engine, Rates Beta, FX Vol Surface, China Trade Flows, CTA Momentum). |
| **Financial Practitioner Workflows** | [`fin_workflow.md`](fin_workflow.md) | Practical end-to-end trading workflows for Macro PMs, Rates RV, Vol Traders, and Backtesting. |
| **System Governance & Coding Rules** | [`CLAUDE.md`](CLAUDE.md) | Institutional 4-gate compliance, Zero-Mock policy, TDD mandates, and defensive numeric standards. |
| **Operational Runbooks** | [`docs/runbooks/`](docs/runbooks/) | Runbooks for data feed recovery, Bloomberg connection restarts, and database administration. |

---

## 🛡️ Governance & Quality Standards

1. **Strict Zero-Mock / Synthetic Data Policy (`CLAUDE.md`):**
   * The platform strictly forbids generating synthetic random walks (`np.random.normal`), hardcoded mock positions, or static benchmark price dictionaries when market data is unavailable.
   * All missing or unpopulated data series signal `DataStatus.UNAVAILABLE` with an actionable `dbc.Alert` warning prompting data ingestion.
2. **Session State Isolation:**
   * Multi-analyst UI sessions maintain isolated state using client-scoped storage (`dcc.Store(storage_type='session')`). User conversation history and tactical parameters never leak across concurrent browser sessions.
3. **Defensive Numerics:**
   * All pricing formulas, volume-weighted metrics (VWAP), and performance ratios include strict denominator guards (`volume > 0`) to prevent `ZeroDivisionError`.
   * Options pricers validate inputs (`spot > 0`, `strike > 0`, `vol > 0`, `expiry > today`) before invoking C++ QuantLib pricing kernels.
4. **Asynchronous Execution & Concurrency:**
   * Long-running compute tasks (multi-year backtesting, universe-scale scans) run via `DiskcacheManager` background callbacks (`background=True`) to avoid blocking the WSGI worker thread.
   * Inactive tabs on complex pages defer execution with `prevent_initial_call=True` to eliminate thread contention.

---

## 🚀 Getting Started

### Prerequisites
* Python 3.10+
* QuantLib C++ Python bindings (`QuantLib-Python`)
* PostgreSQL / SQLite backend for Unified DAO

### Startup
To start the multi-tab Plotly Dash application via the institutional WSGI server:
```bash
python pikachu_dash.py
```
The interface is served on `http://127.0.0.1:8050` with 48 specialized quantitative analytics tabs.

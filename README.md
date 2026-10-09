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

## 📚 Standard Documentation Suite (Diátaxis Hierarchy)

```
docs/
├── 01_product/           # Product vision, PRD, and roadmap
│   ├── PRD.md            # Master Product Requirements Document
│   └── ROADMAP.md        # Consolidated product backlog & enhancements
├── 02_architecture/      # Engineering blueprints, schemas & data ingestion
│   ├── SYSTEM_ARCHITECTURE.md # System architecture, layers, and IPC
│   ├── MASTER_SPECIFICATION.md# Engineering specifications & algorithms
│   └── DATA_INGESTION.md # Data feed dictionary, frequencies, and fallback rules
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
    └── walkthroughs/     # E2E browser audit reports (August & September 2026)
```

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
4. **Asynchronous Execution & Process-Level Task Isolation:**
   * Long-running compute tasks (universe-scale RV scans, multi-year backtests, Monte Carlo simulations) are decoupled from Dash web request threads via `TaskManager` running on isolated worker processes (`multiprocessing.Process`).
   * **Instant Kill Switch**: Running tasks are assigned OS PIDs with a 1-click termination hook (`psutil.Process(pid).kill()`), immediately freeing CPU and RAM without GIL contention or server lockups.
   * **Tab Navigation Resilience**: Results are cached by `job_id` on disk (`.dash_background_cache/jobs/`), allowing PMs to switch tabs freely without losing computation results.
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

# Product Requirements Document (PRD)
## Pikachu — Institutional Quantitative Analytics, Macro Trading & Risk Platform

**Document Version:** 2.7.2  
**Status:** Living Institutional Document  
**Audience:** Quantitative Portfolio Managers, Macro Traders, Quant Researchers, Risk Officers, System Architects  

---

## 1. Executive Summary & Vision

### 1.1 Product Vision
**Pikachu** is a cross-asset quantitative analytics, macro trading, pricing, and risk management platform. Designed to bridge discretionary macro thinking with institutional systematic rigor, Pikachu unifies real-time market data ingestion, central bank policy models, cross-currency basis analytics, non-linear derivatives pricing (QuantLib), and AI-driven macro research.

### 1.2 Core Target Personas
1. **Global Macro Portfolio Manager (PM)**:
   - Formulates thematic macro trade ideas across FX, fixed income, and real assets.
   - Monitors global monetary policy divergence, inflation cycles, and central bank stance (Fed, PBOC, MAS, BOT, ECB, BOJ).
2. **Rates & FX Relative Value (RV) Trader**:
   - Identifies forward carry opportunities, curve mispricings, swap spreads, and sovereign issuance calendars.
   - Tracks geometric trade-weighted currency baskets (CFETS, SORA/SGD, THB NEER, TWD) with forward curve drift.
3. **Derivatives & Volatility Trader**:
   - Analyzes FX volatility surfaces (ATM, 25Δ/10Δ Risk Reversals and Butterflies) fitted via Vanna-Volga and SVI kernels.
   - Prices exotic and structured FX/Rates payoffs (Double-No-Touch, barrier options, swaption vol cubes).
4. **Chief Risk Officer & Compliance Auditor**:
   - Enforces the **Strict Zero-Mock / Synthetic Data Policy**: ensures no production calculation runs on synthetic random walks (`np.random.normal`) or stale hardcoded dictionaries.
   - Monitors portfolio-wide Monte Carlo Value-at-Risk (VaR/CVaR), Basel III SA-CCR capital charges, and funding valuation adjustments (FVA).

---

## 2. Functional Requirements by Desk Architecture

The platform is structured into six functional trading desks and infrastructure pillars:

### 2.1 Desk Alpha: Rates, FX & Currency Baskets
- **PBOC Daily Fixings & CFETS RMB Parity**:
  - Implements the PBOC official 3-component fixing mechanism: Previous Close + Overnight Basket Movement + Counter-Cyclical Factor (CCF).
  - Codifies the updated Bloomberg CIX CFETS formula: 25 constituent currencies, scale multiplier `110.1252646566`, diluted USD/EUR weights, and expanded regional trade weights (MYR, RUB, HKD, MOP).
- **Geometric Currency Basket Engine**:
  - Custom weights and independent base date anchoring ($100.0$ benchmark) across `CFETS`, `SGD`, `THB`, and `TWD`.
  - Time-synchronized forward curve derivation ($\text{Spot} = \text{Outright} - \text{Points}$) from `fx_forwards` to eliminate inter-date quote mismatch.
  - Multi-tenor forward curves (`1W`, `1M`, `3M`, `6M`, `12M`) with annualized implied carry yields (% p.a.).
- **Forward Basket Range & Trade Idea Explorer**:
  - 180-day historical time-series trajectory of the 6-Month Forward Basket vs Spot Basket.
  - Range statistical envelopes (Min, Max, Median, and $\pm 1.5\sigma$ bands).
  - Quantitative Trade Idea synthesis: automated direction (`BUY / SELL`), entry level, median take-profit target, support/resistance stop-loss, risk-reward ratio, and constituent outright forward hedge matrix.
- **Sovereign Bond Issuance & Pricing Calendar**:
  - Global sovereign issuance registry: US Treasuries, German Bunds, Japanese JGBs, Korean KTBs, Singapore SGS, Hong Kong Institutional Government Bonds, and China Offshore Dim Sum (CNH) bonds.
  - Full-lifecycle cash flow pricing, yield-to-maturity (YTM), Macaulay duration, and convexity calculator.
- **Singapore & India Interbank Liquidity Monitor (`/interbank-liquidity`)**:
  - **Singapore (SGD)**: SORA overnight benchmark vs. MAS Standing Facility Corridor (Reference Rate $\pm 50$ bps), Compounded SORA in-arrears (1M, 3M, 6M), SORA OIS term structure (1M-10Y), and 6-factor composite SGD liquidity stress gauge.
  - **India (INR)**: RBI Liquidity Adjustment Facility (LAF) Corridor (MSF Ceiling 6.75%, Repo 6.50%, SDF Floor 6.25%) vs. market fixings: Weighted Average Call Rate (WACR), Triparty Repo (TREPS), and FBIL Overnight MIBOR.
  - **System Liquidity Position**: Net daily/outstanding liquidity injected/absorbed by RBI in ₹ Lakh Crore.
  - **INR NDOIS Forward Spread Mispricing Engine**: Models fair-value 1s2s forward spreads across Spot, IMM1, IMM2, IMM3, and IMM4 contracts vs. 5Y yields ($\text{Model 1s2s} = 15.6 \times \text{INR\_5Y} - 129.27$) to detect rich/cheap relative value dislocations.
  - **Cross-Market Transmission**: Standardized comparative table benchmarking Singapore, India, and US monetary policy frameworks, corridor widths, and term-structure slope.

### 2.2 Desk Beta: Equities, Flows & Volatility Lab
- **Market Microstructure & China Flows**:
  - Shanghai/Shenzhen Northbound & Southbound Stock Connect net flows, AH Premium tracker, and National Team intervention monitor.
  - Korean KRX & SEIBRO institutional/retail flow tracking.
- **Vol Lab, Garman-Kohlhagen FX Conventions & Arbitrage Diagnostics**:
  - Garman-Kohlhagen FX delta conventions (`spot`, `forward`, `pa_spot`, `pa_forward` with unimodal premium-adjusted call bracketing), exact Delta-Neutral Straddle (DNS) ATM strikes, and Brent-calibrated market-strangle wing smiles (`ql_opt.calibrate_gk_smile`, `convention='gk_straddle'`).
  - Parametric volatility surface reconstruction using SVI and SABR kernels with cross-tenor calendar ($\Delta w < 0$), Black-76 convexity / Gatheral $g(k)$ butterfly arbitrage auditing (`check_surface_arbitrage`), and Dupire local-vol diagnostics (`compute_local_vol_with_diagnostics`).
  - Dynamic volatility cone analysis and smile comparison.

### 2.3 Desk Gamma: Macro Monitor & Regime Modeling
- **Fed Funds Futures & Policy Expectations**:
  - Real-time term structure of 12 Fed Funds contracts (`FF1 Comdty` through `FF12 Comdty`) with implied target rate probabilities.
- **Macro Cycle Maps & Regime Probabilities**:
  - Four-quadrant business cycle tracking (Recovery, Expansion, Slowdown, Contraction).
  - Multi-country coverage (`US`, `CN`, `EZ`, `JP`, `UK`, `HK`, `GLOBAL`).
- **Financial Conditions Index (FCI)**:
  - 5-factor standardized rolling z-score model: Short Rates (2Y), Long Rates (10Y), High Yield Credit Spreads (`HYG` / `LF98OAS`), Equity valuations (`SPX`), and Trade-Weighted FX (`DXY`).
- **Inflation & Wage Monitor**:
  - Multi-country headline CPI, core inflation, PCE deflator, and wage growth indices.

### 2.4 Desk Delta: Systematic Strategies, Backtesting & Overfitting Governance
- **Backtrader, QuantLib Multi-Asset & Vectorized Backtesting Engines**:
  - Portfolio backtesting with slippage, transaction costs, auto-rolls, 4-way Taylor PnL attribution, and empirical DNT barrier backtesting.
  - Event study framework for macroeconomic releases (NFP, CPI, FOMC).
- **Institutional Backtest Validation, Factor Diagnostics & HTML Tearsheets (`src/backtest/validation.py`)**:
  - **Purged & Embargoed Walk-Forward CV** (`PurgedWalkForwardCV`, `PurgedWalkForwardAnalysis`) enforcing strict zero-leakage train/test separation.
  - **Overfitting Guards**: Exact Bailey & Lopez de Prado (2014) **Probabilistic Sharpe Ratio (PSR)** and **Deflated Sharpe Ratio (DSR)** adjusted for skewness, excess kurtosis, and trial multiplicity (`n_trials`), plus Bailey et al. (2017) **CSCV Probability of Backtest Overfitting (PBO)**.
  - **Alphalens-Grade Factor Diagnostics (`compute_factor_tearsheet`)**: Daily Spearman Rank IC, Pearson IC, ICIR, $t$-stat, multi-horizon IC decay, quantile mean returns & monotonicity, $Q_{\text{top}} - Q_{\text{bottom}}$ spread/Sharpe, and rank autocorrelation/turnover.
  - **Vectorized Sweep & 1-Click HTML Tearsheets**: Fast NumPy `VectorizedSweepEngine` / `VectorizedGridSearch` feeding directly into DSR/PBO, plus standalone offline HTML5 tearsheet export (`export_html_tearsheet`, `dcc.Download` in `/backtest`).
- **Cross-Asset Momentum & Seasonality**:
  - Universe-scale seasonality scan with parallel background execution.
  - CTA momentum trend-following strategies (UBS/Moskowitz-style Time Series Momentum).

### 2.5 Desk Epsilon: Portfolio Optimization, Risk, XVA & Execution Bridge
- **Institutional Portfolio Optimization Suite (`/portfolio`, `/skfolio`, `src/analytics/engines/portfolio_optimizers.py`)**:
  - Six production optimizers unified behind `optimize_portfolio` and `PortfolioEngine.generate_rebalance_trades`: **ERC (Maillard Risk Parity)**, **Markowitz (Max Sharpe)**, **Hierarchical Risk Parity (HRP)**, **Nested Clustered Optimization (NCO)**, **Exact Rockafellar-Uryasev Min-CVaR LP** (HiGHS solver, with optional `skfolio` backend acceleration), and **Black-Litterman** (equilibrium prior + Idzorek confidence-calibrated posterior).
  - **Shrinkage & Macro/RAG View Integration**: Ledoit-Wolf, OAS, and EWMA covariance regularization with spectral PSD floor (`1e-8`), plus zero-mock Macro/RAG view extraction from `SidecarStore` directly into Black-Litterman views and Euler risk-contribution charts.
- **Monte Carlo Risk Engine**:
  - Parametric, historical, and fat-tailed Student-t copula VaR / Conditional VaR (Expected Shortfall) at 95% and 99% confidence.
- **Mark-to-Market Blotter & Scenario Shocks**:
  - Live PnL attribution, stress-testing against historical crises (1987, 2008 GFC, 2011 European Debt Crisis, 2020 COVID shock), with strict Zero-Mock `DataStatus.UNAVAILABLE` alerts when portfolio holdings are unpopulated.
- **SA-CCR & Bilateral XVA**:
  - Standardized Approach for Counterparty Credit Risk, bilateral CVA/DVA/FVA, and $EE(t) / PFE_{95}(t) / PFE_{99}(t)$ profiles.
- **Paper/Live OMS Execution Bridge & Pre-Trade Risk Kill-Switches (`src/core/oms*.py`)**:
  - `PreTradeRiskGuard` enforcing single-order max notional, portfolio gross/net notional caps, portfolio & incremental VaR limits, fat-finger price collars, order rate limits, daily cumulative loss circuit breakers, and emergency kill-switch (`engage_kill_switch` / `reset_kill_switch` with immutable audit trail).
  - Pluggable execution adapters behind `OMSInterface`: `SQLOMS` (default blotter), `PaperOMS` (slippage simulation & position ledger), `IBKROMS` (Interactive Brokers contract mapping with dual-authorized live-port guard locking `7496`/`4001`), and `FIXOMS` (FIX 4.4 `35=D`/`35=F`/`35=8` engine with exact SOH, `BodyLength`, and `CheckSum` framing).

### 2.6 Desk Zeta: AI Command Center, Multi-Agent Debate, RAG, MCP Gateway & Data Infrastructure
- **Live LangGraph Multi-Agent Trading Debate (`/tagents`, `src/core/trading_agents_graph.py`)**:
  - 5-node compiled `StateGraph` (`market_evidence` → `analyst_team` → `researcher_debate` → `risk_overseer` → `pm_decision`) grounded in live `UnifiedDAO` market indicators (RSI-14, EMA-20/50, MACD, momentum, vol, drawdown, VaR/CVaR) and `SidecarStore` research excerpts.
  - Strict Zero-Mock abstention (`ABSTAIN_DATA_UNAVAILABLE`) on missing DAO data, active→backup `llm_profiles` failover, transparent deterministic `"Quantitative Evidence Fallback (LLM Offline)"`, session-scoped `dcc.Store`, and hard `research_only=True` / `can_execute_trade=False` guardrails.
- **3-State Gaussian HMM Regimes, Live Risk Overlays & FX Cointegration (`V2.7.1`)**:
  - Rabiner-scaled Baum-Welch EM + log-space Viterbi 3-state Gaussian HMM (`fit_gaussian_hmm`, `detect_vol_regime(..., method='hmm')`, `compute_hmm_transition_metrics`) ordering regimes `Low < Normal < Crisis` with empirical transition matrices.
  - Live `evaluate_risk_overlay` (`src/strategies/risk_overlays.py`) combining inverse-vol sizing, live `funding_stress_composite` haircuts, and HMM vol-regime multipliers (`1.0x / 0.85x / 0.40x`) under strict Zero-Mock `DataStatus.UNAVAILABLE` signaling.
  - True FX cointegration / VECM scanner (`CrossFXCointegration`, `estimate_ou_half_life`, `scan_cointegrated_pairs`) computing Engle-Granger ADF, Johansen trace, rank-1 VECM error-correction `vecm_alpha`, and OU half-life gating.
- **Read-Only Local MCP Server & OpenBB-Pattern REST/OpenAPI 3.1 Gateway (`src/gateway/`, `run_gateway.py`)**:
  - Exposes 22 strictly read-only, Pydantic-validated handlers across UnifiedDAO, QuantLib/FX Pricers (including GK smile & vol-surface arbitrage), FX/Rates/HMM/Risk-Overlay/VECM Scanners, and Research RAG over HTTP REST (`/api/v1/...`, `/openapi.json`, `/docs`, `/mcp` via auto-selected FastAPI/Starlette/Flask) and JSON-RPC 2.0 MCP stdio (+ official `mcp.server.Server` binding + 3 MCP resources) for external notebooks and AI coding agents.
- **Agentic AI Research Committee (`/ai-command`)**:
  - Multi-agent orchestration bridged to `trading_agents_debate` using LiteLLM gateway with automated model failover.
- **Institutional Research RAG (25 Sources across 6 Domains)**:
  - MSF institutional architecture querying Treasury auction results, Fed balance sheet (TGA, RRP), COT positioning, and central bank communications with sub-5ms routing.
- **Authenticated Research Harvester Fleet & Ingestion Subsystem**:
  - Multi-dealer scraping fleet (JPMM, Citi Velocity, GS Marquee) driven by `PortalAuthManager` (Chrome primary, Edge fallback) and persistent session isolation.
  - Interactive rules engine (`config/harvester_rules.yaml`) with real-time watchlist management (authors, tickers, keywords, categories) via Dash UI modal editor.
  - Anti-scraping randomized human-like download pacing (20s–120s) with dedicated `PACING_WAIT` audit telemetry.
  - High-performance deduplication manifest store (`data/research_manifest/manifest.duckdb`) and execution waterfall span tracer (`RAGTracer`).
- **Generic Basket & Forward Editor (`/database`)**:
  - Interactive CRUD interface to create, modify, normalize, and delete custom multi-asset currency baskets with spot-synchronized live swap points (`daily_prices`), scale-invariant re-anchored fallback forwards, and per-currency Bloomberg `FWD_SCALE` **Pip Value** display (`0.0001`, `0.001`, `0.01`, `1.0`).

---

## 3. Non-Functional & Governance Requirements

### 3.1 Strict Zero-Mock / Synthetic Data Policy
- **Requirement**: No production analytics or dashboard tab may generate synthetic random numbers (`np.random.normal`, `random.random`) or rely on hardcoded static pricing dictionaries when market connections fail.
- **Failure Mode**: When data is unavailable or unpopulated in the DAO, the component must return `DataStatus.UNAVAILABLE` with a user-facing `dbc.Alert` badge detailing data presence and remediation actions.

### 3.2 DAO-First Architecture
- **Requirement**: Direct SQL execution in UI callbacks or calculation engines is strictly prohibited. All queries must flow through `UnifiedDAO` (`src.data.unified_dao` or `src.data.dao`).
- **Fallback Hierarchy**:
  1. Live Operational Store (Dual Engine: MariaDB production / SQLite standalone fallback).
  2. Read-Only Analytical Parquet Store (`data/parquet/`, PyArrow pushdown filtering).
  3. Graceful degradation signaling `DataStatus.UNAVAILABLE`.

### 3.3 Session State Isolation
- **Requirement**: Client state (prompts, trade basket selections, date ranges) must remain isolated per analyst browser session using client-scoped storage (`dcc.Store(storage_type='session')`).
- **Boundary**: Module-level global state mutators are forbidden.

### 3.4 Concurrency & UI Latency
- **Requirement**: Heavy computational jobs (180D rolling factor regressions, Monte Carlo simulations, multi-asset PCA) must execute asynchronously via `DiskcacheManager` background callbacks or trigger on-demand (`prevent_initial_call=True`).
- **Latency SLO**: Core UI dashboard tabs must render initial layouts in $< 1.5$ seconds.

---

## 4. Documentation Index & Cross-References

| Document | File Path | Scope & Purpose |
| :--- | :--- | :--- |
| **Product Requirements Document (PRD)** | `docs/01_product/PRD.md` | Master product specification, user personas, functional requirements across all desks. |
| **Product Roadmap & Backlog** | `docs/01_product/ROADMAP.md` | Consolidated engineering milestones, backlog, and architecture enhancements (mirrored to `TODO.md`). |
| **System Architecture Guide** | `docs/02_architecture/SYSTEM_ARCHITECTURE.md` | High-level architecture, subsystem maps, and presentation layer mechanics. |
| **Master Technical Specification** | `docs/02_architecture/MASTER_SPECIFICATION.md` | In-depth engineering blueprint, mathematical algorithms, pricing models, database schemas. |
| **Data Ingestion Directory** | `docs/02_architecture/DATA_INGESTION.md` | Data feed dictionary, frequencies, and fallback rules. |
| **Methodology Library** | `docs/03_methodologies/` | Peer-reviewed mathematical research papers (CFETS, Rates Beta, FX Vol Surface, China Trade Flows). |
| **Financial Practitioner Workflows** | `docs/04_workflows/financial_workflows.md` | Trader walkthroughs for Macro, Volatility, Rates Relative Value, and Backtesting (mirrored to `fin_workflow.md`). |
| **System Integrity & UAT Guide** | `docs/04_workflows/operational_uat.md` | Database health checks, data ingestion verification, and end-to-end integration workflows (mirrored to `workflow.md`). |
| **API Contracts & Reference** | `docs/05_reference/` | Formal interface contracts, Unified DAO specs, and pricer interfaces (`ValuationResult`). |
| **Operational Runbooks** | `docs/06_runbooks/` | Operational troubleshooting and maintenance runbooks (e.g. `deployment.md`, `bloomberg-restart.md`). |
| **Historical Archive & Audits** | `docs/07_archive/` | Historical audit logs, E2E walkthroughs, and legacy planning records. |
| **Operating Standards & Rules** | `CLAUDE.md` | Audit compliance gates, zero-mock policy, TDD rules, and coding standards. |

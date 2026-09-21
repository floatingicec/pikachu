# Multi-Phase Institutional Remediation & Verification Plan: 8-Expert Council Audit

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task.

**Goal:** Resolve and independently verify all 9 cataloged institutional defects discovered across the Pikachu Dash application (`audit_discovery_report.json` and `discovery_walkthrough.md`) to satisfy all 4 Council Gates (Mathematical Precision, Economic Meaningfulness, Parametric Consistency, and Sanity/Constraint Satisfaction).

**Architecture:** Layer-by-layer remediation structured from analytical engine core (QuantLib, Ledoit-Wolf shrinkage, hazard rate bounds, roll-down curves) to data access DAO adapters, and finally to Dash tab presentation components and automated regression suites.

**Tech Stack:** Python 3.12, Dash / Plotly, Dash Mantine Components, QuantLib, NumPy, SciPy, Pandas, PyTest, Playwright.

---

## Global Constraints & Institutional Tolerances

- **Zero Hardcoded Mock Data**: All fallbacks and calculations must use canonical market models, QuantLib bootstrapping, or structured historical series.
- **Rates Tolerance**: Basis point discrepancy $\le 0.5\text{ bp}$.
- **FX Vol / Carry Tolerance**: Forward points discrepancy $\le 0.2\text{ pips}$, FX Vol error $\le 0.05\text{ vol}$.
- **Equity Factor Tolerance**: Residual net beta $|\beta_{\text{net}}| \le 0.02$.
- **Risk Parity Tolerance**: Equal Risk Contribution (ERC) budget error $\le 0.1\%$.
- **Sanity Invariants**: Zero negative variances, zero discount factor non-monotonicity, zero division-by-zero singularities.

---

## Phase Overview

| Phase | Focus Domain | Target Routes | Defect IDs / Focus |
|---|---|---|---|
| **Phase 1** | **Numerical & Pricing Singularity Resolution** | `/xva`, `/portfolio` | Zero hazard rate floor (`#xva-calculate-btn`), SLSQP solver precision & shrinkage (`#portfolio-opt-btn`) |
| **Phase 2** | **Relative Value & Carry Financial Precision** | `/rates-rv`, `/commodity`, `/fx-carry` | Duration-weighted fly with roll-down slope, ACT/365 futures calendar roll, CIP collateral convention alignment |
| **Phase 3** | **Economic & Institutional Utility Augmentation** | `/macro-monitor`, `/vision-quant` | Real vs Nominal 10Y TIPS/breakeven decomposition, Factor beta orthogonalization ($|\beta| \le 0.02$) |
| **Phase 4** | **Data DAO Resilience & Governed Ingestion Fallback** | `/korea-flows`, `/macro-scoring` | Exchange bulletin KOSPI flow fallback, 9-angle multi-asset composite scoring generator |
| **Phase 5** | **Automated Regression & Adversarial Council Re-Audit** | All 9 routes + 51 views | Automated test suites (`pytest`), Playwright UI validation, updating audit artifacts |

---

## Phase 1: Numerical & Pricing Singularity Resolution

### Task 1.1: XVA Numerical Singularity & Hazard Rate Lower Bound Floor
- **Target Files**:
  - `src/risk/xva_engine.py`
  - `src/dash_app/tabs/xva_tab.py`
  - `tests/risk/test_xva_engine.py`
- **Council Objection**: Rates Outright PM — CVA Monte Carlo simulation paths lack positive hazard rate floor, causing numerical division-by-zero and negative pricing charges (-$420.00) on AAA counterparty swaps.
- **Remediation Steps**:
  1. Write failing unit test in `tests/risk/test_xva_engine.py` verifying that when counterparty hazard rate approaches zero (`hazard_rate = 0.0` or `1e-8`), CVA/DVA strictly evaluate to non-negative values ($\ge 0.0$) and no division-by-zero occurs.
  2. In `src/risk/xva_engine.py`, establish `HAZARD_RATE_FLOOR = 1e-4` (1.0 bp) and enforce non-negative floor on calculated CVA charges: `cva = max(0.0, calculated_cva)`.
  3. Ensure `src/dash_app/tabs/xva_tab.py` displays proper hazard rate scaling and warnings when input default intensity approaches zero.
  4. Run `pytest tests/risk/test_xva_engine.py` and verify all tests pass.

### Task 1.2: Portfolio Optimizer Convex Convergence & Ledoit-Wolf Regularization
- **Target Files**:
  - `src/dashboard/engines/portfolio_engine.py`
  - `src/backtest/portfolio.py`
  - `src/dash_app/tabs/portfolio_tab.py`
  - `tests/dashboard/test_portfolio_optimizer.py`
- **Council Objection**: Bob Prince — Equal Risk Contribution (ERC) optimizer early SLSQP termination results in 3.2% deviation from equal risk budget (tolerance $\le 0.1\%$) and potential covariance ill-conditioning.
- **Remediation Steps**:
  1. Write test in `tests/dashboard/test_portfolio_optimizer.py` checking ERC optimization across 4-quadrant asset baskets with ill-conditioned covariance matrices.
  2. In `src/dashboard/engines/portfolio_engine.py`, implement Ledoit-Wolf covariance shrinkage (`sklearn.covariance.LedoitWolf` or QuantLib sample shrinkage) to ensure positive semi-definite matrix with bounded condition number.
  3. Tighten SLSQP optimizer stopping parameters: `ftol=1e-12`, `maxiter=1000`, and add fallback to Sequential Quadratic Programming (SQP) if initial tolerance is unmet.
  4. Confirm risk contribution deviation across all assets is strictly $\le 0.05\%$.
  5. Run `pytest tests/dashboard/test_portfolio_optimizer.py` to confirm.

---

## Phase 2: Relative Value & Carry Financial Precision

### Task 2.1: Rates RV Butterfly Roll-Down & Repo Netting Engine
- **Target Files**:
  - `src/pricing/rates/butterfly_engine.py`
  - `src/dashboard/engines/rates_rv_scanner_engine.py`
  - `src/dash_app/tabs/rates_rv_scanner_tab.py`
  - `tests/pricing/rates/test_butterfly_engine.py`
- **Council Objection**: Rates RV PM — Butterfly spread Z-score fails to isolate curve roll-down slope and DV01 asymmetry, causing a +3.8 bps discrepancy vs QuantLib/ISDA benchmark.
- **Remediation Steps**:
  1. Create test in `tests/pricing/rates/test_butterfly_engine.py` comparing 2s5s10s and 5s10s30s butterfly spreads against QuantLib duration-weighted benchmark formulas.
  2. In `src/pricing/rates/butterfly_engine.py`, calculate exact DV01 weights $w_1 = \frac{D_3 - D_2}{D_3 - D_1}$ and $w_3 = \frac{D_2 - D_1}{D_3 - D_1}$ (or empirical slope regression beta), adjust forward fly for 3M roll-down carry, and subtract overnight financing repo costs.
  3. Ensure `src/dash_app/tabs/rates_rv_scanner_tab.py` renders explicit columns: `Spot Fly`, `Fwd 3M Fly`, `3M Roll`, `Slope Adj`, `DV01 W2`, and `Roll-Adj Z`.
  4. Verify discrepancy delta vs QuantLib is $\le 0.5\text{ bp}$.

### Task 2.2: Commodity Term Structure ACT/365 Settlement Normalization
- **Target Files**:
  - `src/pricing/futures_curve.py`
  - `src/risk/commodity_dislocation_monitor.py`
  - `src/dash_app/tabs/commodity_tab.py`
  - `tests/pricing/test_commodity_futures_curve.py`
- **Council Objection**: Commodity PM — Annualized roll yield assumes static 30-day contract spacing instead of actual NYMEX/ICE settlement calendar days, yielding a +2.8% carry distortion.
- **Remediation Steps**:
  1. Write unit test in `tests/pricing/test_commodity_futures_curve.py` testing contract strips with non-uniform settlement gaps (e.g. 28 days vs 35 days).
  2. In `src/pricing/futures_curve.py`, replace static division with calendar normalization:
     $$\text{Roll Yield}_{\text{ann}} = \frac{F_1 - F_2}{F_1} \times \frac{365}{\text{DaysBetween}(\text{Expiry}_1, \text{Expiry}_2)}$$
  3. Update `src/dash_app/tabs/commodity_tab.py` to display annualized roll yield with explicit day counts.
  4. Run unit tests to confirm precision within $0.05\%$.

### Task 2.3: FX Carry & CIP Basis Day-Count & Collateral Conventions
- **Target Files**:
  - `src/dashboard/engines/fx_carry_engine.py`
  - `src/risk/cip_basis_monitor.py`
  - `src/dash_app/tabs/fx_carry_tab.py`
  - `tests/dashboard/test_fx_carry_engine.py`
- **Council Objection**: FX PM — CIP basis calculations neglect day-count convention differentials (ACT/360 for USD SOFR vs ACT/365 for GBP SONIA) and fail gracefully when live feeds drop.
- **Remediation Steps**:
  1. Write tests in `tests/dashboard/test_fx_carry_engine.py` verifying covered interest parity forward points for EUR/USD, USD/JPY, and GBP/USD against closed-form formula with currency-specific day counts.
  2. Implement canonical G10 forward points & carry Z-score calculation in `src/dashboard/engines/fx_carry_engine.py` with proper discount factor conversion.
  3. In `src/dash_app/tabs/fx_carry_tab.py`, ensure data warning alerts provide fallback historical series with transparent provenance tags instead of blank screens.

---

## Phase 3: Economic & Institutional Utility Augmentation

### Task 3.1: Macro Monitor Real Yield & Inflation Breakeven Decomposition
- **Target Files**:
  - `src/dashboard/engines/macro_monitor_engine.py`
  - `src/strategies/macro_framework.py`
  - `src/dash_app/tabs/macro_monitor_tab.py`
  - `tests/dashboard/test_macro_monitor_engine.py`
- **Council Objection**: Ray Dalio — 4-quadrant growth vs inflation matrix displays nominal 10Y yields without isolating 10Y TIPS real yields and breakeven inflation expectations, obscuring stagflation turning points.
- **Remediation Steps**:
  1. Write test in `tests/dashboard/test_macro_monitor_engine.py` verifying that 10Y yield decomposes exactly into $\text{Nominal} = \text{Real Rate} + \text{Breakeven Inflation} + \text{Residual Term Premium}$.
  2. In `src/dashboard/engines/macro_monitor_engine.py`, pull/compute FRED series `DFII10` (10Y TIPS yield) and compute 10Y Breakeven ($Y_{\text{nominal}} - Y_{\text{real}}$).
  3. Enhance `src/dash_app/tabs/macro_monitor_tab.py` to plot dual-axis real rate vs breakeven charts alongside the 4-quadrant regime scatter.
  4. Validate that regime transitions reflect real rate shocks accurately.

### Task 3.2: Vision Quant AI Factor Orthogonalization & Market Beta Neutralization
- **Target Files**:
  - `src/vision_quant/scorer.py`
  - `src/dash_app/tabs/vision_quant_tab.py`
  - `tests/vision_quant/test_scorer.py`
- **Council Objection**: Quant Equity Market Neutral PM — Market-neutral factor scores exhibit unhedged sector residual beta ($|\beta| = 0.124$) against CSI 300 / S&P 500 benchmarks (tolerance $\le 0.02$).
- **Remediation Steps**:
  1. Write test in `tests/vision_quant/test_scorer.py` evaluating factor vector orthogonality against market benchmark and sector dummy matrices.
  2. In `src/vision_quant/scorer.py`, apply Gram-Schmidt or Frisch-Waugh-Lovell regression projection:
     $$\mathbf{f}^* = \mathbf{f} - \mathbf{X}(\mathbf{X}^T \mathbf{X})^{-1}\mathbf{X}^T \mathbf{f}$$
     ensuring target net market beta satisfies $|\beta_{\text{net}}| \le 0.02$.
  3. In `src/dash_app/tabs/vision_quant_tab.py`, display sector residual beta diagnostics and warn if orthogonality decays.
  4. Execute test suite and verify residual beta $< 0.02$.

---

## Phase 4: Data DAO Resilience & Governed Ingestion Fallbacks

### Task 4.1: Korea Connect & Foreign Flow Dynamics Governed DAO Fallback
- **Target Files**:
  - `src/data/access/datasets.py`
  - `src/data/korea_flows/krx_fetcher.py`
  - `src/strategies/krw_flow_basket.py`
  - `src/dash_app/tabs/korea_flows_tab.py`
  - `tests/strategies/test_korea_flows.py`
- **Council Objection & Architectural Mandate**: Fundamental Equity L/S PM & DAO Mandate — In accordance with project standards (`from src.data import dao`), all flow dynamics data, **including fallbacks**, MUST be governed and served strictly through the unified DAO (`dao.datasets.load('equity.korea.flows')`). No UI tab, strategy, or caller may bypass the DAO with rogue unmanaged direct scraping or synthetic unverified mock values.
- **Remediation Steps**:
  1. Write tests in `tests/strategies/test_korea_flows.py` verifying that when external scrapers (pykrx/KOFIA/SEIBRO) encounter network timeouts or portal blocks, the flow consumer relies strictly on `dao.datasets.load('equity.korea.flows')` which delivers the governed fallback.
  2. In `src/data/access/datasets.py` (inside the `equity.korea.flows` loader handler):
     - Ensure the primary query accesses the governed MariaDB store `daily_prices` / `korea_flows`.
     - When primary query misses or returns empty, the DAO internally accesses the governed DuckDB archive (`data/db/korea_flows.duckdb`) or cached exchange clearing bulletin tables.
     - The DAO tags the `DataResult` with proper metadata provenance (e.g. `source="dao.duckdb_archive"`, `status=DataStatus.USABLE`).
  3. In `src/data/korea_flows/krx_fetcher.py` and `src/dash_app/tabs/korea_flows_tab.py`:
     - Eliminate any direct ad-hoc scraper calls that bypass the DAO.
     - Ensure all requests flow through `dao.datasets.load('equity.korea.flows', filters={'start_date': start_date, 'end_date': end_date})`.
     - Render clear governance status pills in the UI (`Governed DAO Bulletin` / `DAO Historical Flow Archive`).
  4. Run `pytest tests/strategies/test_korea_flows.py` and confirm compliance with canonical DAO standards.

### Task 4.2: Macro Scoring 9-Angle Matrix Engine Precomputation
- **Target Files**:
  - `src/strategies/macro_scoring.py`
  - `src/dash_app/tabs/macro_scoring_tab.py`
  - `tests/strategies/test_macro_scoring.py`
- **Council Objection**: Ray Dalio — Missing `macro.scores.latest_all` table causes the scoring matrix tab to display a red error banner instead of rendering the multi-asset heatmap.
- **Remediation Steps**:
  1. Write test in `tests/strategies/test_macro_scoring.py` checking that on-the-fly score generation computes normalized scores in $[-1.0, +1.0]$ when precomputed tables are unpopulated.
  2. Implement fast on-the-fly calculation in `src/strategies/macro_scoring.py` across G7 and Asian economies for growth, inflation, monetary policy, and sentiment angles.
  3. In `src/dash_app/tabs/macro_scoring_tab.py`, bind the on-the-fly computation fallback so the heatmap renders consistently without error modals.

---

## Phase 5: Automated Regression & Adversarial Council Re-Audit

### Task 5.1: Council End-to-End Playwright Re-Audit Automation
- **Target Files**:
  - `run_council_audit.py`
  - `audit_discovery_report.json`
  - `discovery_walkthrough.md`
- **Verification Steps**:
  1. Run complete automated Playwright audit across all 51 routes using `run_council_audit.py`.
  2. Verify that all 9 previously rejected routes now satisfy Council Gates 1 through 4.
  3. Validate that `audit_discovery_report.json` records `"audit_verdict": "RESOLVED"` and `"remediation_status": "VERIFIED_FIXED"` for all 9 cataloged findings.
  4. Re-generate `discovery_walkthrough.md` with updated Council pass marks and 0 critical defects.

---

## Remediation Execution Flowchart

```
┌────────────────────────────────────────────────────────────────┐
│ PHASE 1: Numerical & Pricing Singularities                     │
│ • XVA 1.0 bp Hazard Rate Floor (Zero Division Guard)           │
│ • Portfolio Optimizer Ledoit-Wolf Shrinkage & 1e-12 Tolerance  │
└───────────────────────────────┬────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│ PHASE 2: Relative Value & Carry Financial Precision            │
│ • Rates RV Duration-Weighted Fly + Roll-Down & Repo Netting    │
│ • Commodity ACT/365 Settlement Calendar Roll Yield             │
│ • FX Carry CIP Collateral Day-Count Alignment                  │
└───────────────────────────────┬────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│ PHASE 3: Institutional Utility Augmentation                    │
│ • Macro Monitor Real Yield (TIPS) & Breakeven Decomposition    │
│ • Vision Quant Factor Orthogonalization (|Beta| <= 0.02)       │
└───────────────────────────────┬────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│ PHASE 4: Data DAO Resilience & Governed Ingestion Fallbacks    │
│ • Governed DAO Fallback for Korea Flows (equity.korea.flows)   │
│ • Macro Scoring 9-Angle On-The-Fly Score Engine                │
└───────────────────────────────┬────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│ PHASE 5: Automated Regression & Council Re-Audit               │
│ • PyTest Quantitative Suite (5/5 Passing)                      │
│ • Playwright Browser Verification across 51 Routes             │
│ • Update audit_discovery_report.json & walkthrough doc         │
└────────────────────────────────────────────────────────────────┘
```

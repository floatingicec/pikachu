# Master Dashboard Workflows & UAT Integrity Catalog Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create the comprehensive, production-grade master `workflow.md` in the project root containing detailed Financial Professional Market Analysis Workflows (including US Election cycles, JPY intervention, and short 35D strangle delta-hedging) and UAT Database & UI Integrity Workflows, with a copy-pasteable template for user additions.

**Architecture:** A structured single-source-of-truth document at `u:\PythonN\workflow.md` segmented into Part 1 (Finance Professional Market Analysis with standardized editable schema) and Part 2 (UAT & System Integrity). Follows institutional quant standards with canonical Bloomberg tickers, DAO contracts, exact UI routes, mathematical formulations, and degraded state procedures.

**Tech Stack:** Markdown (GitHub Flavored + Alerts + LaTeX math), Plotly Dash routes, Canonical DAO API (`from src.data import dao`), QuantLib pricing engines (`src/pricing/`), and Portfolio Backtester (`src/backtest/`).

## Global Constraints
- Target file must be `u:\PythonN\workflow.md`.
- Must contain rich markdown with zero `TBD` or `TODO` placeholders.
- Canonical symbols must strictly match `src/data/access/reference.py` (e.g. `USDJPY Curncy`, `SPX Index`, `USGG10YR Index`, `SOFR`, `KWN+1M Curncy`).
- Must provide an editable template for the user to manually add new finance workflows.
- Must include the user's specific examples: (1) US Election multi-asset performance study and (2) Short 35D Strangle Delta-Hedging Simulation (Daily Tokyo Fix vs 4-Hour Rebalancing).

---

### Task 1: Scaffolding and Table of Contents & User Template Setup

**Files:**
- Create/Modify: `u:\PythonN\workflow.md`

**Interfaces:**
- Produces: Header, Quick Navigation Index, and Section 1: "Guide & Standardized Copy-Paste Template for Custom Finance Workflows".

- [ ] **Step 1: Write Document Header & Quick Navigation Table of Contents**
Write title, metadata, overview, navigation links to all 23 financial workflows and 6 UAT workflows.

- [ ] **Step 2: Write User Guide & Boilerplate Template for Adding Custom Finance Workflows**
Include a clear, commented markdown boilerplate block with instructions on how to duplicate and fill it in.

---

### Task 2: Implement Part 1 — Financial Professional Market Analysis Workflows (Domains 1 to 4)

**Files:**
- Modify: `u:\PythonN\workflow.md`

**Interfaces:**
- Consumes: `src/strategies/event_playbook.py`, `src/backtest/event_study_engine.py`, `src/dash_app/tabs/`, `src/pricing/ql_opt.py`.
- Produces: Detailed workflows for Macro Regime & Cycles (Workflows 1.1-1.4), Microstructure & Flows (Workflows 2.1-2.4), Quantitative Sourcing (Workflows 3.1-3.3), and Pricing & Volatility Surfaces (Workflows 4.1-4.4).

- [ ] **Step 1: Write Domain 1 Workflows (Macro Regime, Political Cycles & Event Studies)**
  - Workflow 1.1: US Midterm & Presidential Election Multi-Asset Performance Study (SPX, NDX, US10Y, DXY, EURUSD, USDJPY).
  - Workflow 1.2: Central Bank FX Intervention Detection & Volatility Smile Shock (MOF/BOJ USDJPY).
  - Workflow 1.3: Central Bank Taylor Rule Discrepancy & Policy Rate Mispricing.
  - Workflow 1.4: Macro Surprise Momentum & Economic Trend Trading.

- [ ] **Step 2: Write Domain 2 Workflows (Market Microstructure, Flows & Positioning Evidence)**
  - Workflow 2.1: CFTC COT Speculative Positioning Extreme Squeeze Scanner.
  - Workflow 2.2: Asian Market Microstructure & Flow Spikes (Korea KOSPI / USD-KRW, China Flows).
  - Workflow 2.3: Commodity Supply-Demand & CTA Trend Momentum Tracker.
  - Workflow 2.4: Multi-Year Seasonal Pattern & Calendar Anomaly Scanner.

- [ ] **Step 3: Write Domain 3 Workflows (Quantitative Sourcing, Scanning & Signal Generation)**
  - Workflow 3.1: Multi-Asset DeMark Sequential / Combo Trend Exhaustion.
  - Workflow 3.2: FX Carry & Valuation Mispricing Scanner.
  - Workflow 3.3: Trade Idea Funnel & Multi-Factor Scoring.

- [ ] **Step 4: Write Domain 4 Workflows (Structuring, Pricing & Volatility Surfaces)**
  - Workflow 4.1: FX Exotic Barrier & Double No-Touch (DNT) Range Pricing.
  - Workflow 4.2: Multi-Currency Yield Curve Bootstrapping & OIS/IRS Swap Valuation.
  - Workflow 4.3: Asian 1-Month NDF Outright vs Forward Point Arbitrage.
  - Workflow 4.4: Systematic Delta-Hedging of Short 35-Delta Strangle (Daily Tokyo Fix vs 4-Hour Rebalancing).

---

### Task 3: Implement Part 1 — Financial Professional Market Analysis Workflows (Domains 5 to 8)

**Files:**
- Modify: `u:\PythonN\workflow.md`

**Interfaces:**
- Consumes: `src/backtest/portfolio_backtester.py`, `src/risk/scenario_engine.py`, `src/dash_app/tabs/`.
- Produces: Detailed workflows for Backtesting & Roll Governance (Workflows 5.1-5.2), Pre-Trade Risk & Stress Testing (Workflows 6.1-6.3), AI Quant Intelligence (Workflows 7.1-7.2), and Reserved User Workspace (Domain 8).

- [ ] **Step 1: Write Domain 5 Workflows (Multi-Asset Portfolio Backtesting & Roll Governance)**
  - Workflow 5.1: Multi-Asset Portfolio Historical Simulation with Auto-Roll & Slippage.
  - Workflow 5.2: PnL Vector Attribution (Spot, Carry, Curve Shift, Residual).

- [ ] **Step 2: Write Domain 6 Workflows (Pre-Trade Risk, Scenario Stress Testing & Capital)**
  - Workflow 6.1: Macro Scenario Shock & Geopolitical Stress Testing.
  - Workflow 6.2: Parametric & Historical Monte Carlo Value-at-Risk (VaR / CVaR).
  - Workflow 6.3: Counterparty Credit Risk & XVA Profiling.

- [ ] **Step 3: Write Domain 7 Workflows (AI Quant Intelligence & Quantitative NLP)**
  - Workflow 7.1: AI Command Center & Kronos Deep-Learning Forecast Generation.
  - Workflow 7.2: Quantitative Document Mining & Obsidian Research Sync.

- [ ] **Step 4: Write Domain 8 (✏️ Custom User-Added Finance Workflows Workspace)**
  - Provide an active, ready-to-edit section initialized with the template for the user.

---

### Task 4: Implement Part 2 — UAT, UI Reliability & Database Integrity Workflows

**Files:**
- Modify: `u:\PythonN\workflow.md`

**Interfaces:**
- Consumes: `run_ingestion.py`, `src/data/dao.py`, `src/dash_app/layout.py`, `src/pricing/ir_curves.py`, `src/core/oms.py`.
- Produces: 6 comprehensive UAT verification workflows with exact commands, UI trigger steps, and Pass/Fail assertions.

- [ ] **Step 1: Write UAT Workflow 1 (Database Ingestion Freshness & Storage Schema Verification)**
- [ ] **Step 2: Write UAT Workflow 2 (DAO Query Governance & Canonical Ticker Aliasing)**
- [ ] **Step 3: Write UAT Workflow 3 (24-Tab Interactive UI & Plotly Rendering Verification Loop)**
- [ ] **Step 4: Write UAT Workflow 4 (Curve Caching & Warm-Start Bootstrapping Validation)**
- [ ] **Step 5: Write UAT Workflow 5 (Offline Graceful Degradation & Staleness Warning Checks)**
- [ ] **Step 6: Write UAT Workflow 6 (OMS Trade Initiation & Risk Boundary Validation)**

---

### Task 5: Verification & Consistency Check

**Files:**
- Test/Verify: `u:\PythonN\workflow.md`

- [ ] **Step 1: Run Markdown Structure & Link Validation Script**
Execute a python verification script to check that all section headers, markdown tables, code fences, and canonical symbols are well-formed and valid.

- [ ] **Step 2: Verify Spec Coverage & Completeness**
Confirm 100% coverage of the design specification with zero placeholders.

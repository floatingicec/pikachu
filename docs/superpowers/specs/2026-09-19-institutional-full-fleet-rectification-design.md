# Institutional Full-Fleet Rectification Design Spec
**Date**: 2026-09-19  
**Goal**: Elevate all 24 rejected tabs to FULL PASS status across the 8-Expert Council's 4 Mandatory Institutional Gates  
**Scope**: 24 Dashboard Routes across 10 Tab Groups  

---

## 1. Executive Directive & Architectural Approach

In the comprehensive institutional audit, 27 routes passed all 4 gates, while 24 routes were rejected under the Council's "Zero-Free-Pass" policy due to `[DATA_EMPTY_OR_MISMATCH]`: initial page load rendered an unpopulated state with zero charts and zero tables, requiring manual multi-step parameter configuration or button clicks.

### Core Architectural Pattern: Default Liquid Benchmark Hydration
To satisfy **Gate 2 (Economic & Institutional Meaningfulness)** and **Gate 3 (Parametric Robustness)**:
1. **Zero Unpopulated Canvases**: Every tab must immediately present a default institutional liquid benchmark (e.g. `USD SOFR 2s5s10s` butterfly, `USDJPY` 1M SABR smile, `SPX Index` volume profile, `WTI Front Month` term structure) upon first landing.
2. **Mount-Time Callback Resolution**: Configure `prevent_initial_call=False` on primary data loading and calculation callbacks so that the component tree renders charts, KPI cards, and data tables automatically without requiring a manual button trigger.
3. **Strict Data Invariants (Zero Mock Data)**: All data must be fetched through the unified `dao` layer (`from src.data import dao`) or closed-form pricing engines (`QuantLib`, analytical Taylor rule, Ledoit-Wolf shrinkage). If external services or credentials are absent, render typed institutional diagnostic summary cards rather than blank canvases.

---

## 2. Component-by-Component Rectification Specifications

### Tier 1: Front-Office Pricing, Derivatives & Backtesting (8 Tabs)

1. **`/rates-rv` — Rates Relative Value Scanner**
   - **File**: `src/dash_app/tabs/rates_rv_scanner_tab.py`
   - **Remediation**:
     - Configure the scan callback (`#rrv-scan-btn` trigger) with `prevent_initial_call=False`.
     - Provide institutional defaults: Curve Family = `USD_SOFR`, Lookback = `90D`, Fly Tenors = `2s5s10s`, Weighting = `Duration-Weighted`.
     - Automatically render the duration-weighted butterfly time series plot and the top 20 curve RV opportunities table with roll-down carry slope adjustment.

2. **`/fxvol` — FX Volatility Surface**
   - **File**: `src/dash_app/tabs/fxvol_tab.py`
   - **Remediation**:
     - Configure initial surface fitting callback with `prevent_initial_call=False`.
     - Default pair: `USDJPY`, Tenor: `1M`, Delta strikes: `[10D Put, 25D Put, ATM, 25D Call, 10D Call]`.
     - Render 3D SABR implied volatility surface and 2D smile slice with verified convexity ($\frac{\partial^2 C}{\partial K^2} > 0$).

3. **`/cfets` — CFETS RMB Fixing & Rates**
   - **File**: `src/dash_app/tabs/cfets_tab.py`
   - **Remediation**:
     - Configure `compute_cfets` callback with `prevent_initial_call=False`.
     - Render the official 2024 CFETS basket weights pie chart, index tracking time series (base 101.59), and constituent currency return contribution table.

4. **`/vol-lab` — Volatility Lab**
   - **File**: `src/dash_app/tabs/vol_lab_tab.py`
   - **Remediation**:
     - Set default ticker: `USDJPY`, Lookback: `1Y`.
     - Auto-render the historical realized volatility cone (10th, 25th, 50th, 75th, 90th percentiles) and the Implied vs Realized Volatility Risk Premium (VRP) spread chart.

5. **`/backtest` — Strategy Backtester**
   - **File**: `src/dash_app/tabs/backtest_tab.py`
   - **Remediation**:
     - Auto-run default liquid strategy: `usdkrw_vol_carry` (or `fx_gamma_straddle`) on mount with capital `$100,000` and slippage `1.0 bp`.
     - Render cumulative equity curve, underwater drawdown plot, monthly returns heatmap, and performance KPI summary table (Sharpe, Calmar, Win Rate).

6. **`/cta` — CTA Momentum Analysis**
   - **File**: `src/dash_app/tabs/cta_analysis_tab.py`
   - **Remediation**:
     - Auto-populate multi-timeframe trend rankings table across Global Commodities & Rates (`CL1`, `GC1`, `US10Y`, `EURUSD`).
     - Render normalized momentum z-score bar chart and position sizing allocation weights.

7. **`/pretrade` — Pikachu Pre-trade (CBBC / Warrants)**
   - **File**: `src/dash_app/tabs/pikachu_pretrade_tabs.py`
   - **Remediation**:
     - Default underlying code: `HSI Index` / `700 HK`.
     - Auto-render warrant and CBBC sensitivity table with effective gearing, call/put moneyness, distance to knock-out barrier, and delta exposure.

8. **`/trade-scanner` — Trade Scanner**
   - **File**: `src/dash_app/tabs/trade_scanner_tab.py`, `src/dashboard/engines/fx_scanner_engine.py`
   - **Engine Architecture & Remediation**:
     - Powered by `FXScannerEngine` with zero raw SQL through `dao.market.history`, `dao.datasets.load`, and `dao.reference.instruments`.
     - **PBOC/CFETS Parity Alignment**: Integrates official fixing (`CNY F043 Curncy`), onshore/offshore spot (`USDCNY`, `USDCNH`), forward points (`USDCNHH1M`), and NDFs (`CCN+1M`) to compute basis differentials.
     - **Instrument Canonical Deduplication**: Uses `dao.reference.resolve_canonical` to deduplicate alias inputs (e.g. `USD/JPY`, `USDJPY`, `USDJPY Curncy`) to exactly one trade idea per verified universe asset.
     - **Gaussian Z-Score Distribution Validation**:
       - Rejects unphysical outliers ($> 5\sigma$) and normalizes distribution scores.
       - Vectorized rolling Z-score calculation with strict `min_periods` check, safely handling series standard deviations and flat-variance series without truth-value ambiguity.
     - **Sub-Daily Timestamp Freshness**: Replaces naive date-only truncation with microsecond/hour timestamps (`pd.Timestamp.now()`), alerting `STALE_DATA_DETECTED` when data exceeds configured `max_staleness_hours`.
     - **Modular Code Standard**: All engine methods decomposed to strictly $\le 50$ lines.
     - Auto-run cross-asset scan on mount with threshold `|z| >= 1.5` across G10 FX and Sovereign Rates.
     - Display populated AG Grid / DataTable showing instrument, z-score, 30D roll-down carry, signal direction, and recommended expression.

---

### Tier 2: Quantitative Sourcing, Signals & Macro Evidence (8 Tabs)

9. **`/vision-quant` — Vision Quant AI Scoring**
   - **File**: `src/dash_app/tabs/vision_quant_tab.py`
   - **Remediation**:
     - Auto-compute multi-factor scoring matrix across default mega-cap basket on mount.
     - Display Frisch-Waugh-Lovell orthogonalized factor table (Value, Momentum, Quality, Low-Vol) with net market beta constraint gauge ($|\beta_{\text{net}}| \le 0.02$).

10. **`/signal-radar` — Signal Radar**
    - **File**: `src/dash_app/tabs/signal_radar_tab.py`
    - **Remediation**:
      - Default asset basket: Macro Multi-Asset Core (`SPX, US10Y, DXY, Gold, Crude`).
      - Auto-render radar signal gauges and composite alpha rank table on initial load.

11. **`/kronos` — Kronos Signal Engine**
    - **File**: `src/dash_app/tabs/kronos_tab.py`
    - **Remediation**:
      - Set default symbol `USDJPY` and auto-render order book imbalance, rolling micro-momentum trace, and short-term signal distribution.

12. **`/macro-monitor` — Macro Monitor**
    - **File**: `src/dash_app/tabs/macro_monitor_tab.py`
    - **Remediation**:
      - Default series selection to active: `US 10Y Nominal`, `10Y TIPS (Real)`, and `10Y Breakeven Inflation`.
      - Render 4-Quadrant Growth vs Inflation economic regime scatter plot and real vs nominal rate time series.

13. **`/macro-alert` — Macro Alert System**
    - **File**: `src/dash_app/tabs/macro_alert_tab.py`
    - **Remediation**:
      - Pre-render active macro surveillance rules table, tracking $\pm2.0\sigma$ surprise thresholds, policy divergence alerts, and recent economic calendar release timestamps.

14. **`/data-analysis` — Data Analysis Lab**
    - **File**: `src/dash_app/tabs/data_analysis_tab.py`
    - **Remediation**:
      - Set default liquid series `SPX Index` / `USD SOFR`.
      - Auto-render empirical return distribution histogram, Q-Q normal plot, and autocorrelation function (ACF) chart on mount.

15. **`/event-study` — Event Study Engine**
    - **File**: `src/dash_app/tabs/event_study_tab.py`
    - **Remediation**:
      - Default catalyst: "FOMC Rate Hike Cycle", Target Asset: `SPX Index`, Window: `[-10d, +20d]`.
      - Auto-render Cumulative Abnormal Return (CAR) fan chart with 95% confidence bands and statistical significance summary table.

16. **`/seasonality` — Seasonality Scanner**
    - **File**: `src/dash_app/tabs/seasonality_tab.py`
    - **Remediation**:
      - Default symbol: `CL1 Comdty` (WTI Crude Oil) and `SPX Index`.
      - Auto-render 12-month historical monthly return distribution heatmap and win-rate percentage table.

---

### Tier 3: Data Hub, AI Portals & Executive Views (8 Tabs)

17. **`/database` — Database Viewer**
    - **File**: `src/dash_app/tabs/database_tab.py`
    - **Remediation**:
      - In `run_table_query`, set `prevent_initial_call=False` with default `table="daily_prices"` and `row_limit=100`.
      - Ensure `#db-query-output` renders the recent 100 sampled rows table alongside database engine status cards immediately upon navigation.

18. **`/` — Home / Executive Summary**
    - **File**: `src/dash_app/tabs/home_tab.py`
    - **Remediation**:
      - Embed live executive market KPI row (`SPX`, `US10Y`, `USDJPY`, `Gold`, `WTI Crude`) with daily change badges.
      - Render portfolio risk overview card and direct fast-action navigation buttons to core quant engines.

19. **`/ai-command` — AI Command Center**
    - **File**: `src/dash_app/tabs/ai_command_center_tab.py`
    - **Remediation**:
      - Render active agentic workflow architecture card with live pipeline stage badges (Ingestion -> Analysis -> Sizing -> Execution) and sample research run audit log.

20. **`/llm` — LLM Assistant**
    - **File**: `src/dash_app/tabs/llm_tab.py`
    - **Remediation**:
      - Render an initial executive market summary card and clickable suggested quick-prompt chips (e.g. "Summarize 2s5s10s curve roll-down", "Explain current CFETS RMB basket tracking error").

21. **`/obsidian` — Obsidian Knowledge Vault**
    - **File**: `src/dash_app/tabs/obsidian_tab.py`
    - **Remediation**:
      - Render quant research note directory tree preview and research tag cloud with sample notes loaded from repository documentation.

22. **`/pdf-parser` — PDF Parser & OCR**
    - **File**: `src/dash_app/tabs/pdf_to_md_tab.py`
    - **Remediation**:
      - Render sample parsed central bank research document preview (`pdf_extracted_text.txt`) with structured markdown and extracted financial table components.

23. **`/research-rag` — Research RAG Portal**
    - **File**: `src/dash_app/tabs/research_rag_tab.py`
    - **Remediation**:
      - Render knowledge index health card (indexed document count, embedding model status) and pre-hydrate a sample research retrieval on "Taylor Rule Neutral Rate Sensitivity".

24. **`/tagents` — Trading Agents Studio**
    - **File**: `src/dash_app/tabs/tagents_tab.py`
    - **Remediation**:
      - Pre-render multi-agent committee consensus card (Fundamental PM, Quant PM, Risk PM) with current macro regime stance, conviction score, and position recommendations.

---

## 3. Financial Sanity, Monotonicity & Invariant Verification

For every newly hydrated view:
1. **Mathematical Monotonicity**:
   - Zero curves: $0 < D(t_2) \le D(t_1) \le 1.0$.
   - Options: $\text{Vega} > 0, \text{Gamma} > 0$, call prices decreasing with strike $\frac{\partial C}{\partial K} < 0$.
   - Risk: $\text{CVaR}_{99} \ge \text{VaR}_{99} \ge \text{VaR}_{95}$.
2. **Formatting Cleanliness**:
   - All basis points formatted with `bp` suffix (e.g. `14.2 bp`, not `0.00142`).
   - All percentages formatted with `%` suffix (e.g. `5.25%`, not `0.0525`).
   - Zero raw `NaN`, `Inf`, or `None%` tokens rendered in DOM.

---

## 4. Verification Protocol

1. **Automated Master Fleet Run**:
   - Execute `scratch/master_fleet_runner.py` via Playwright.
   - Assert all 51 routes achieve `PASSED` verdict with active charts/tables.
2. **Catalog & Walkthrough Update**:
   - Regenerate `audit_discovery_report.json` reflecting 51/51 PASSED.
   - Update `discovery_walkthrough.md` with final certification.

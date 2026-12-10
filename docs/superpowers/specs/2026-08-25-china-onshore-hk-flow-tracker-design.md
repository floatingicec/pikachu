# Design Specification: Onshore China to HK Cross-Border Equity Flow Tracker & Predictive Lead-Lag Subsystem

**Date:** 2026-08-25  
**Author:** Institutional Equities & Cross-Border Architecture Team  
**Status:** Approved  
**Target Route:** `/equities/cross-border-flows`  
**Target Modules:** `src/dashboard/engines/equity_engine.py`, `src/dashboard/equity_tab.py`, `src/dash_app/tabs/equity_tab.py`

---

## 1. Executive Summary & Business Objective

Institutional equity long/short and quantitative macro portfolio managers require real-time transparency into the transmission mechanism of onshore Mainland China liquidity deploying into Hong Kong-listed equities.

This specification details the architecture for an institutional-grade sub-tab under the **Equities Section** (`/equities/cross-border-flows`) that:
1. Ingests and normalizes onshore ETF creation/redemptions ($\Delta\text{Units}$), QDII secondary premium dislocations, and Southbound Stock Connect flows (`SHHK_NET_BUY`, `SZHK_NET_BUY`).
2. Operates **strictly through the platform's Unified Data Access Object (`from src.data import dao`)** backed by canonical Wind time series (`WindProvider`).
3. Evaluates econometric lead-lag transmission dynamics ($T \to T+1, T+2$) between onshore fund creation and forward Southbound net purchases.
4. Provides an interactive Scatter & Regression visualization suite, Quota/Premium stress monitor, and single-stock CCASS holding screener.
5. Guarantees 100% testable user-perspective verification via simulated mouse and keyboard control in the in-app browser with defensive error boundaries.

---

## 2. Architecture & Data Ingestion (Strict DAO Protocol)

### 2.1 Unified DAO Data Contracts
All market data retrieval must route through the `UnifiedDAO` facade:
- `dao.market.history(...)` for daily price, volume, and net buy turnover series.
- `dao.datasets.load(...)` for pre-calculated flow aggregations and CCASS holding snapshots.

```
┌─────────────────────────────────────────────────────────────┐
│                 Wind Terminal / WindPy                      │
│   (w.wsd: fund_share_total, NAV, SHHK_NET_BUY, SZHK_NET_BUY)│
└──────────────────────────────┬──────────────────────────────┘
                               │ Ingest & Standardize
                               ▼
┌─────────────────────────────────────────────────────────────┐
│             Unified DAO Layer (src/data/access)             │
│   • dao.market.history(HistoryRequest(...))                 │
│   • dao.datasets.load("equity_cross_border_flows")          │
└──────────────────────────────┬──────────────────────────────┘
                               │ DataResult[pd.DataFrame]
                               ▼
┌─────────────────────────────────────────────────────────────┐
│        Equity Engine (src/dashboard/engines/equity_engine.py)│
│   • Lead-Lag Shift ($T \to T+1, T+2$)                        │
│   • Robust Huber / OLS Regression ($\beta_1, R^2$, t-stats) │
│   • Rolling 30D/60D/90D Pearson & Spearman Correlations     │
└──────────────────────────────┬──────────────────────────────┘
                               │ Analytical Dataframes
                               ▼
┌─────────────────────────────────────────────────────────────┐
│          Dash UI View (src/dash_app/tabs/equity_tab.py)     │
│   • Top KPI Metric Strip                                    │
│   • Interactive Plotly Scatter & Regression Canvas          │
│   • CCASS Southbound Single-Stock Holding Screener          │
└─────────────────────────────────────────────────────────────┘
```

### 2.2 Canonical Data Model & Wind Indicator Mapping

| Indicator Domain | Wind Data Mapping | DAO Target Symbol / Contract | Mathematical Transformation |
|---|---|---|---|
| **Southbound Flow** | `SHHK_NET_BUY`, `SZHK_NET_BUY`, `HK_TOTAL_NET_BUY` | `symbols=("SHHK_NET_BUY", "SZHK_NET_BUY")` | Daily Net Buy turnover (HKD/RMB Bn), cumulative 5D/20D moving sums. |
| **Onshore HK ETFs** | `513050.SH`, `510900.SH`, `159920.SZ`, `513180.SH` (`fund_share_total`, `NAV`, `close`) | `symbols=("513050.SH", ...)` | $\Delta\text{Units}_t = \text{Units}_t - \text{Units}_{t-1}$<br>$\Delta\text{AUM}_t = \Delta\text{Units}_t \times \text{NAV}_t$<br>$\text{Premium}_t = (\text{Close}_t / \text{IOPV}_t - 1) \times 100$. |
| **CCASS Holdings** | Top 50 Southbound HK stocks (`share_hold_sh`, `share_hold_sz`, `share_hold_ratio`) | `dao.datasets.load("stock_connect_holdings")` | $\Delta\text{Shares}$, $\Delta\text{Value}$ (HKD), and Southbound Free-Float %. |
| **AH Premium** | `HSAHP.HI` (Index Level) | `symbols=("HSAHP.HI",)` | 30D/90D $Z$-score spread regime classification. |

---

## 3. Econometric Engine & Lead-Lag Analytics

### 3.1 Econometric Regression Formulation
On settlement day $T+1$ or $T+2$, market makers and authorized participants (APs) hedge onshore ETF subscription demand by purchasing physical Hong Kong shares via Southbound Connect:

$$\text{Southbound Net Flow}_{t+k} = \alpha + \beta_1 \cdot \sum_{i} \Delta\text{AUM}_{i, t} + \beta_2 \cdot \overline{\text{Premium}}_t + \varepsilon_t \quad (k \in \{1, 2\})$$

Where:
- $\Delta\text{AUM}_{i, t}$: Daily net creation value for ETF $i$ on day $t$ (RMB Billion).
- $\text{Southbound Net Flow}_{t+k}$: Realized Southbound net purchase on day $t+k$ (HKD Billion).
- $\beta_1$: Flow transmission sensitivity coefficient (expected HKD inflow per RMB 1B onshore expansion).
- Model fit evaluated via robust Huber loss and Ordinary Least Squares ($R^2$, $F$-statistic, $p$-value).

### 3.2 Rolling Cross-Correlation
Compute rolling window correlation across historical horizons:
$$r_t(k) = \text{Corr}\left(\Delta\text{AUM}_{[t-W:t]}, \text{Southbound Net Flow}_{[t-W+k:t+k]}\right) \quad W \in \{30, 60, 90\}$$

---

## 4. UI/UX Layout & Component Hierarchy

### 4.1 Header KPI Banner Strip
- `1D Total Southbound Flow`: Highlighted in green/red badge with 5D trend indicator.
- `Onshore HK ETF Net Subscription`: Estimated RMB Billion creation volume.
- `Volume-Weighted QDII Premium`: Percentage premium with quota stress indicator.
- `T+1 Flow Sensitivity ($\beta_1$)`: Dynamic elasticity estimate with statistical confidence tag.

### 4.2 Interactive Analytical Panels
1. **Interactive Scatter & Regression Plot (`#cross-border-scatter-plot`)**:
   - Lag selector dropdown: `[T+1 Next-Day Flow, T+2 Day Flow, Cumulative 5D Forward Flow]`.
   - Category selector: `[All HK ETFs, Hang Seng TECH ETFs, High Dividend ETFs]`.
   - Visual: Scatter dots with hover tooltips, fitted regression trendline, 95% confidence bands, and lower 60D rolling correlation timeline.
2. **Dual-Axis Liquidity & Quota Stress Monitor (`#cross-border-liquidity-plot`)**:
   - Dual-axis chart with daily creation bar chart and cumulative Southbound net flow overlay.
3. **Southbound Stock Connect & CCASS Holding Screener (`#cross-border-ccass-table`)**:
   - Responsive tabulator table with search filter and column sorting.
   - Click-to-inspect modal for single-stock historical Southbound holding accumulation.

---

## 5. Verification & Institutional Governance

### 5.1 Defensive UI Error Boundaries
Every callback must implement defensive `DataResult` status checks:
```python
if not result.is_usable():
    return dbc.Alert(
        f"Data unavailable for selected date range or universe: {result.status}",
        color="warning",
        className="my-2"
    )
```

### 5.2 Mouse & Keyboard In-App Browser Protocol
Automated browser testing (`control-in-app-browser` via `mcp__node_repl__js`) must:
1. Click through the Equities navigation link to open the `/equities/cross-border-flows` sub-tab.
2. Simulate mouse clicks on the lag dropdown to toggle between `T+1` and `T+2`.
3. Simulate keyboard typing into the CCASS ticker search box (`0700`, `9988`).
4. Assert zero Dash frontend error modals (`.dash-fe-error`).
5. Run `python scripts/institutional_audit_council.py` to confirm zero regression across all 8 expert standards.

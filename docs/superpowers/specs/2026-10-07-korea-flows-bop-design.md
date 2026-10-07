# Design Specification: Korea Market Flows BoP Framework Integration

**Document Version:** 1.0  
**Date:** 2026-10-07  
**Status:** DRAFT (Pending User Approval)  
**Target Route:** `/korea-flows` (`src/dash_app/tabs/korea_flows_tab.py`)  

---

## 1. Executive Summary & Objective

Transform `/korea-flows` into an institutional **Balance of Payments (BoP) & FX Flow Dissection Monitor** for South Korea (USDKRW), combining real-time daily market flow series with the macro BoP flow accounting framework surfaced in institutional research:
1. **Current Account / Exporter USD Supply (The Dominant Flow):** Tracking monthly Current Account balances ($FY2025$ vs $FY2026$), semiconductor export receivables (~USD 1bn/day or ~USD 20bn/month), and corporate FX conversion.
2. **Financial Account Outflows (Institutional & Retail Counter-Flows):** 
   - **General Government / National Pension Service (NPS):** Tracking monthly overseas asset accumulation split into overseas Equity vs. Debt.
   - **Households / Retail Outbound Flows:** Monthly overseas securities investment (Equities vs. Debt) alongside daily SEIBRO settlement volumes.
   - **Spot vs. FX Swap funding mix:** Evaluating NPS FX swap line usage vs. open market spot USD demand.
3. **Financial Account Inflows & Tail Risk (Foreign KOSPI Flows & FWD Hedging):**
   - Foreigner net buying, market cap, foreign ownership holdings and ratio ($tn\text{ KRW}$).
   - Dynamic **Forward Hedge Demand Matrix**: Model-derived USD demand across KOSPI levels ($+10\%, +20\%, +30\%, +40\%$) at $5.0\%, 7.5\%, 10.0\%$ hedging ratios.
4. **Domestic Market Microstructure & Hedging Channels:**
   - KOFIA domestic retail margin financing balances (신용공여) & customer deposits.
   - Leveraged & Inverse ETF dealer swap rebalancing pressure.

---

## 2. Architecture & Data Model (Option A: Hybrid Live + Governed Datasets)

### 2.1 Database Tables & Store Structure

The datasets will be housed in DuckDB `data/db/korea_flows.duckdb` and exposed via the Unified DAO dataset layer:

1. **`bok_bop_current_account` (DuckDB):**
   - Columns: `report_date` (DATE), `period` (VARCHAR), `ca_balance_usd_mn` (FLOAT), `goods_balance_usd_mn` (FLOAT), `services_balance_usd_mn` (FLOAT), `semiconductor_est_usd_mn` (FLOAT)
   - Pre-seeded with monthly historical records ($2025-01$ through $2026-07$) and auto-projected/extrapolated through the latest market date ($2026-10-06$) based on Samsung/SK Hynix trade momentum.

2. **`nps_overseas_investment` (DuckDB):**
   - Columns: `report_date` (DATE), `period` (VARCHAR), `equity_usd_mn` (FLOAT), `debt_usd_mn` (FLOAT), `total_usd_mn` (FLOAT), `swap_funded_pct` (FLOAT)
   - Seeded with historical data ($2025-01$ through $2026-07$) and synchronized forward.

3. **`household_overseas_investment` (DuckDB):**
   - Columns: `report_date` (DATE), `period` (VARCHAR), `equity_usd_mn` (FLOAT), `debt_usd_mn` (FLOAT), `total_usd_mn` (FLOAT)
   - Seeded with historical data ($2025-01$ through $2026-07$) and synchronized with daily SEIBRO outbound flows.

4. **`krx_kospi_foreign_holdings` (DuckDB & MariaDB):**
   - Columns: `report_date` (DATE), `kospi_close` (FLOAT), `market_cap_tn_krw` (FLOAT), `foreign_net_buy_tn_krw` (FLOAT), `foreign_holdings_tn_krw` (FLOAT), `holding_ratio_pct` (FLOAT)
   - Linked to live `daily_prices` for KOSPI Index and `equity.korea.flows`.

---

## 3. Page Layout & Component Structure (Organized Collapsible Accordion)

The dashboard layout in `src/dash_app/tabs/korea_flows_tab.py` will feature an institutional header with KPI cards followed by **6 structured collapsible accordion panels**:

### 3.1 Header & Top KPI Banner
- **Header:** "Korea Market Flows & Balance of Payments (BoP) Monitor"
- **Controls:** `[Refresh Korea Flows]` button + Live Data Status & As-Of Date (`[As of: 2026-10-06]`).
- **Macro KPI Scorecards (5 Cards):**
  1. **Spot USDKRW:** Current spot, 1D change, % move.
  2. **Exporter USD Supply Run-Rate:** ~\$20.0B / month (Semiconductor surplus).
  3. **Institutional Outflow (NPS):** Rolling monthly equity + debt demand (~-\$3.0B / month).
  4. **Retail Outbound (Households):** Rolling overseas investment demand (~-\$4.9B / month).
  5. **Net BoP Marginal Flow:** Calculated monthly net balance (+USD 12.1B / mo -> **KRW Structural Inflow Pressure**).

### 3.2 Accordion Panels

```mermaid
flowchart TD
    A["Header & Top KPI Banner (Net BoP Flow Pressure)"] --> B["1. BoP Summary & Marginal FX Flow Imbalance"]
    A --> C["2. Current Account: Exporter USD Supply (The Dominant Flow)"]
    A --> D["3. Financial Account Outflows: NPS Overseas Accumulation"]
    A --> E["4. Financial Account Outflows: Retail Overseas Investment (Deferred Demand)"]
    A --> F["5. Financial Account Inflows & Derivatives: Foreign KOSPI & FWD Hedge Tail Risk"]
    A --> G["6. Domestic Microstructure: KOFIA Margin & ETF Swap Hedging Channel"]
```

#### Accordion 1: BoP Summary & Marginal FX Flow Imbalance
- **Visuals:** 
  - Dual-panel waterfall/bar chart comparing Monthly Exporter Supply vs. NPS Demand vs. Retail Outflows vs. Foreign Equity Flows.
  - Interactive table displaying the BoP flow breakdown and net monthly pressure on USDKRW.

#### Accordion 2: Current Account — Exporter USD Supply
- **Visuals:**
  - Bar/Line chart comparing FY2025 vs FY2026 monthly Current Account surplus (Mio USD).
  - DataTable comparing FY2025 vs FY2026 side-by-side with full totals and annualized run-rate (\$399.5B).
  - Context badge highlighting Samsung & SK Hynix semiconductor supply (~\$1B/day).

#### Accordion 3: Institutional Outflows — General Government & NPS
- **Visuals:**
  - Stacked bar chart showing NPS overseas investments: Equity vs. Debt ($2025$–$2026$).
  - Breakdown DataTable with annualized figures (\$32.5B Equity, \$914M Debt).
  - Analytical commentary & callout on spot conversion vs. FX Swap facility buffers (BOK-NPS swap lines).

#### Accordion 4: Retail Outbound — Household Overseas Investment
- **Visuals:**
  - Dual chart: Monthly Household Overseas Asset Flows (Equity vs. Debt) + Daily SEIBRO Overseas Securities Settlement chart.
  - Household flows DataTable ($2025$–$2026$).
  - Callout on the J-curve effect: deferred USD demand vs. domestic mark-to-market recovery.

#### Accordion 5: Financial Account Inflows & Derivatives — Foreign KOSPI & Forward Hedging (Tail Risk)
- **Visuals:**
  - **Foreign KOSPI Position & Ratio:** Historical table & chart showing KOSPI Market Cap, Foreign Net Buy, Foreign Holdings ($tn\text{ KRW}$), and Foreign Holding Ratio ($37\% - 41\%$).
  - **Dynamic Forward Hedge Demand Matrix (Scenario Grid):**
    - Calculated table showing projected USD demand (tn KRW and USD bn equivalent) if KOSPI rallies $+10\%, +20\%, +30\%, +40\%$ from baseline (e.g., KOSPI at 6,627 / 7,290 / 7,952 / 8,615 / 9,278) across $5\%, 7.5\%, 10\%$ foreign hedging ratios.
  - Daily KRX Foreign Net Buy/Sell bar chart with hover attribution.

#### Accordion 6: Domestic Microstructure — KOFIA Margin & ETF Swap Hedging
- **Visuals:**
  - KOFIA Margin balance & customer deposit time-series chart.
  - Leveraged & Inverse ETF dealer implied rebalance table (KODEX 200 Leverage / Inverse 2X, TIGER 200 Leverage / Inverse 2X).

---

## 4. Verification & Testing Plan

1. **Unit & Data Tests:**
   - Add tests in `tests/data/test_korea_flows_bop.py` verifying DuckDB table queries and sync operations for Current Account, NPS, and Household datasets.
   - Test that the Forward Hedge Demand matrix formula calculates correctly based on current KOSPI price and foreign holding balances.
2. **Dashboard UI Tests:**
   - Test `update_bop_summary`, `update_current_account`, `update_nps_flows`, `update_household_flows`, `update_fwd_hedge_matrix` callbacks in `tests/dashboard/test_korea_flows_chart.py`.
   - Verify all 6 accordion panels render with zero `None`/`NaN` gaps and clean dark-theme styling.
3. **End-to-End Regression Test:**
   - Verify `/korea-flows` renders cleanly in `tests/dash_app/test_all_routes.py`.
   - Confirm that pressing "Refresh Korea Flows" updates all BoP modules synchronously.

# 🏛️ Institutional Remediation & Repair Design Document
## Pikachu Trading & Quantitative Analytics Platform (51 Routes / 152 Tabs)

**Document Version:** 1.0.0  
**Date:** 2026-10-24  
**Author:** Chief Risk Officer & Lead Institutional Audit Orchestrator  
**Status:** Approved Design Document  
**Related Audit Artifacts:** 
- `c:\PythonN\audit_discovery_report.json` (391 KB, 152 findings)
- `c:\PythonN\discovery_walkthrough.md` (44 KB, route-by-route audit)

---

## 1. Executive Summary & Goals

Following the comprehensive audit across all 51 dashboard routes and 152 functional tabs at `http://127.0.0.1:8050/`, the 8-Expert Council rejected all tabs for live capital allocation due to:
1. **Frontend Latency SLA Failures (Gate G7):** Mean initial route settlement latency was 4,280 ms (exceeding the 2,500 ms SLA threshold across >80% of routes).
2. **Desk Actionability & Hedging Gaps (Gate G4):** Naive 50/50 flies with unhedged curve slope risk; lack of 25D Risk Reversal and Butterfly skew decomposition; lack of single-stock idiosyncratic alpha vs. Barra factor residualization.
3. **Tail Risk Underestimation (Gates G3 & G6):** Quote Gaussian 95% VaR rather than 99% Expected Shortfall (CVaR) under fat-tailed distributions, breaching FRTB standards.
4. **WSGI Response Buffer Serialization Crash (Gate G1):** Server stderr (`dash_err.log`) confirms recurring `TypeError: can't concat tuple to bytes` during AI Copilot widget response streaming.

This design document establishes the concrete technical blueprint to repair these deficiencies across three sequential phases.

---

## 2. Phase 1: Core Architecture, WSGI Streaming Fix & Latency SLA Remediation

### 2.1 WSGI Streaming Response Fix (`dash_app/tabs/ai_command_center_tab.py`, `dash_app/router.py`)
- **Problem:** Waitress's `OverflowableBuffer.append` expects `bytes` or `str`. Yielding Dash Mantine component tuples/lists directly to the WSGI output stream raises `TypeError: can't concat tuple to bytes`.
- **Solution:** 
  1. Inspect AI Copilot streaming callbacks in `src/dash_app/tabs/ai_command_center_tab.py` and `src/dash_app/tabs/llm_tab.py`.
  2. Ensure streaming generators format chunks as JSON strings (`json.dumps(...)`) or raw UTF-8 encoded text before yielding.
  3. Implement an assertion guard in the stream wrapper:
     ```python
     def sanitize_stream_chunk(chunk):
         if isinstance(chunk, (list, tuple)):
             return json.dumps([c.to_plotly_json() if hasattr(c, "to_plotly_json") else str(c) for c in chunk])
         elif isinstance(chunk, str):
             return chunk
         return str(chunk)
     ```

### 2.2 Dynamic On-Demand Tab Layout Architecture (`src/dash_app/tabs/*`)
- **Problem:** Major routes (`/rates`, `/fxvol`, `/commodity`, `/equity`, `/pretrade`) eagerly build and serialize 7 to 11 full tab layouts into the initial DOM, transmitting massive HTML/JSON payloads ($>2.5\text{ MB}$) that cause $>4,200\text{ ms}$ render delays.
- **Solution:**
  1. Transition all multi-tab routes from static layout containers to dynamic callback-rendered containers:
     ```python
     # Example: src/dash_app/tabs/rates_tab.py
     layout = html.Div([
         dmc.Tabs(
             id="rates-main-tabs",
             value="vanilla-irs",
             children=[
                 dmc.TabsList([
                     dmc.TabsTab("Vanilla IRS", value="vanilla-irs"),
                     dmc.TabsTab("Swaptions", value="swaptions"),
                     dmc.TabsTab("Inflation", value="inflation"),
                     # ... remaining tabs
                 ])
             ]
         ),
         dcc.Loading(
             id="rates-tab-loading",
             children=html.Div(id="rates-tab-content-container")
         )
     ])

     @callback(
         Output("rates-tab-content-container", "children"),
         Input("rates-main-tabs", "value"),
         prevent_initial_call=False
     )
     def render_rates_active_tab(active_tab):
         return TAB_DISPATCHER[active_tab]()
     ```
  2. Initial navigation loads only the active tab layout ($\sim 250\text{ KB}$), cutting initial DOM paint time from $>5,000\text{ ms}$ to $<1,800\text{ ms}$, satisfying Gate G7.

### 2.3 Nested Sub-Tab Clickability & Element Visibility (`/quantlib`, `/pretrade`)
- **Problem:** Sub-tabs inside `/quantlib` (`Vanilla`, `Vol Surface`) and `/pretrade` (`Positioning Heatmap`, `Time Series`) timed out during interaction due to zero-height or unmounted CSS display containers.
- **Solution:** In Mantine tab definitions, add `forceRender=True` (or `keepMounted=True`) so nested tab selectors exist in the DOM structure with valid bounding boxes, allowing authentic mouse clicks and state changes to trigger smoothly.

### 2.4 Server-Side In-Memory Memoization (`src/core/cache.py`)
- Standardize caching for repeated analytical computations:
  - Cache key rates and discount factors with 60-second TTL.
  - Cache calibrated SABR vol surfaces with 30-second TTL.
  - Subsequent tab switches across the same session execute in $<300\text{ ms}$.

---

## 3. Phase 2: Quantitative Pricing, Relative Value & Financial Sanity

### 3.1 Rates Relative Value Duration Neutrality & Carry Isolation (`src/dash_app/tabs/rates_rv_scanner_tab.py`, `src/analytics/rates/`)
- **Remediating Naive 50/50 Fly Defect:**
  1. Add **Duration-Weighted DV01-Neutral Ratios**:
     $$w_1 = \frac{\text{DV01}_2}{\text{DV01}_1}, \quad w_2 = -1.0, \quad w_3 = \frac{\text{DV01}_2}{\text{DV01}_3}$$
  2. Add **Rolling Regression-Weighted Flies**:
     $$\Delta y_2(t) = \beta_1 \Delta y_1(t) + \beta_3 \Delta y_3(t) + \epsilon(t)$$
     Fly spread is computed on rolling residual $\epsilon(t)$ rather than raw levels.
  3. Isolate **3-Month Net Roll-Down Carry**:
     $$\text{Carry}_{\text{3M}} = [y(t + 3\text{M}) - y(t)]_{\text{long}} - [y(t + 3\text{M}) - y(t)]_{\text{short}} - \text{Net Repo Drag}$$
  4. Display hedge ratios ($w_1, w_2, w_3$) directly in the RV table and eliminate unhedged slope directionality.

### 3.2 FX Volatility Skew & Arbitrage Bounds (`src/dash_app/tabs/fxvol_tab.py`, `src/pricing/fx/`)
- **Castagna & Mercurio Skew Isolation:**
  - Display explicit $25\Delta\text{ Risk Reversal}$ ($25\Delta\text{ RR} = \sigma(25\Delta\text{ Call}) - \sigma(25\Delta\text{ Put})$) and $25\Delta\text{ Butterfly}$ ($25\Delta\text{ BF} = \frac{\sigma(25\Delta\text{ Call}) + \sigma(25\Delta\text{ Put})}{2} - \sigma(\text{ATM})$).
  - Enforce Breeden-Litzenberger risk-neutral density non-negativity:
    $$\frac{\partial^2 C(K)}{\partial K^2} \ge 0 \quad \forall K$$
  - Reject calibrated surfaces exhibiting negative implied density.
- **CFETS & CNH Basis:**
  - Add real-time Counter-Cyclical Factor (CCF) proxy tracking to `/cfets`.
  - Add USDCNY vs. USDCNH onshore/offshore basis carry drag (pips/day) to `/fx-carry`.

### 3.3 Linear Rates Meeting Ladders & DV01 Bucketing (`src/dash_app/tabs/rates_tab.py`, `src/dash_app/tabs/cb_policy_tab.py`)
- **Discrete Central Bank Meeting Ladders:**
  - Replace continuous cubic spline curves on central bank rate projections with discrete forward meeting step functions.
  - Compute market-implied rate probabilities ($P(+25\text{ bps}), P(0\text{ bps}), P(-25\text{ bps})$) for upcoming FOMC/ECB/MAS meetings.
- **Key-Rate DV01 Bucketing:**
  - Decompose Vanilla IRS risk into discrete maturity buckets: **2Y DV01, 5Y DV01, 10Y DV01, 30Y DV01** per \$10M notional.

### 3.4 Commodity Term Structure Normalization (`src/dash_app/tabs/commodity_tab.py`)
- **Calendar-Day Normalized Roll Yield:**
  $$\text{Roll Yield}_{\text{annualized}} = \left(\frac{F_1 - F_2}{F_1}\right) \times \left(\frac{365}{\text{Days to Expiry}}\right)$$
- **Prompt Spread Storage Economics:**
  - Add prompt-to-second month spread ($M1 - M2$) gauge reflecting physical storage constraints.
  - Integrate CFTC COT Managed Money net length percentiles with $\pm 2.0\sigma$ positioning flags.

### 3.5 Institutional Tail Risk & Capital Allocation (`src/dash_app/tabs/portfolio_tab.py`, `src/dash_app/tabs/monte_carlo_tab.py`)
- **FRTB Regulatory Standard (99% Expected Shortfall):**
  - Implement 99% CVaR using Student-t innovations ($\nu = 4$) and historical simulation:
    $$\text{CVaR}_{0.99} = \mathbb{E}[L \mid L \ge \text{VaR}_{0.99}]$$
- **Equal Risk Contribution (ERC) Risk Parity:**
  - Implement cyclical risk parity optimization solving:
    $$w_i \frac{\partial \sigma_p}{\partial w_i} = w_j \frac{\partial \sigma_p}{\partial w_j} \quad \forall i, j$$
  - Include explicit leverage borrowing financing drag.

---

## 4. Phase 3: Systematic Alpha, Factor Residualization & Macro Regimes

### 4.1 Fundamental Equity Factor Residualization (`src/dash_app/tabs/equity_tab.py`)
- **Barra / Fama-French Residualization:**
  - Residualize single-stock returns against market beta, size (SMB), value (HML), and momentum (UMD) factors.
  - Surface idiosyncratic alpha ($\alpha_i$) separately from market beta.
- **Short-Side Microstructure:**
  - Surface Short Interest Ratio (Days-to-Cover) and borrow fee tiers (General Collateral, Warm, Hard-to-Borrow $>500\text{ bps}$).
- **Korea Market Flows (KRX):**
  - Segment foreign flows into active hedge funds vs. passive index tracking.

### 4.2 Realistic Systematic Alpha Backtesting (`src/dash_app/tabs/backtest_tab.py`, `src/backtest/`)
- **Mandatory Execution Slippage & Borrow Drag:**
  - Deduct 2.0–5.0 bps dynamic slippage per trade.
  - Deduct 150 bps annualized borrow cost for short positions.
  - Calculate Strategy Capacity Ceiling ($AUM_{\max}$) and annualized turnover.
- **Factor Orthogonalization:**
  - Orthogonalize signals to ensure $|\text{Net Beta}| \le 0.02$.
- **DeMark Setup Perfection:**
  - Enforce TD Setup perfection (bar 8 or 9 high/low vs bar 6 or 7) and TD cancellation rules.

### 4.3 Bridgewater All-Weather 4-Quadrant Macro Machine (`src/dash_app/tabs/macro_monitor_tab.py`, `src/dash_app/tabs/macro_surprise_tab.py`)
- **4-Quadrant Economic Regime Matrix:**
  - Map indicators into:
    1. Rising Growth + Rising Inflation
    2. Falling Growth + Rising Inflation (Stagflation)
    3. Falling Growth + Falling Inflation (Deflation)
    4. Rising Growth + Falling Inflation (Goldilocks)
- **10Y TIPS Real Yield Decomposition:**
  - Display 10Y US Treasury nominal yield decomposed into 10Y TIPS real yield + 10Y breakeven inflation.
- **Macro Surprise Weighting:**
  - Weight Tier-1 Hard Data (NFP, Core CPI) at $3\times$ weight relative to sentiment surveys.

---

## 5. Verification & Acceptance Criteria

To transition from **REJECTED** to **APPROVED FOR CAPITAL ALLOCATION**, the application must pass a repeat institutional audit meeting the following criteria:

| Gate | Acceptance Threshold |
|---|---|
| **G1: Completeness** | 0 NaN/None/undefined strings, zero unrendered Plotly canvases, zero WSGI tuple serialization exceptions in `dash_err.log`. |
| **G2: Freshness** | 0 epoch timestamps (1970/2000), fixing dates match latest market business close. |
| **G3: Accuracy** | Rates RV duration-weighted fly matches ISDA/QuantLib within $\le 0.5\text{ bp}$; FX skew matches Castagna & Mercurio within $\le 0.05\text{ vol}$. |
| **G4: Desk Utility** | All single-stock views provide Barra factor betas & borrow tiers; all RV views provide duration-neutral hedge ratios and 3M net carry; all backtests include slippage and turnover. |
| **G5: Parametric Robustness** | Curves maintain monotonic discount factors across 10–30 input sweep, including historical stress regimes. |
| **G6: Financial Sanity** | 0 negative implied variances; 0 convex smile violations; positive vanilla Greeks; 99% CVaR tail risk reported. |
| **G7: Latency SLA** | Initial route navigation & DOM settle $\le 2,500\text{ ms}$; tab callback switch $\le 1,000\text{ ms}$; heavy compute $\le 15,000\text{ ms}$. |

---

*Design document completed and ready for transition to Implementation Plan.*

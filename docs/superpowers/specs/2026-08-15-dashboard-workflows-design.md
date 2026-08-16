# System Design Specification: Master Dashboard Workflows & UAT Integrity Catalog

**Date**: 2026-08-15  
**Topic**: Master Dashboard Workflows Specification (`workflow.md`)  
**Status**: APPROVED DESIGN  

---

## 1. Overview & Objectives

The goal of this specification is to establish a comprehensive, single-source-of-truth **`workflow.md`** in the project root. The document serves two primary audiences and use cases:

1. **Finance Professional / Macro PM Persona**: A rich, detailed catalog of real-world financial market analysis workflows (e.g., US Election cycle cross-asset studies, JPY intervention detection, Taylor Rule mispricing, FX Carry & Options volatility pricing, multi-asset portfolio backtesting with auto-roll, and historical scenario stress testing). It must be easily editable and expandable with a standardized copy-pasteable markdown template.
2. **System QA / Quantitative Engineering Persona**: A rigorous set of User Acceptance Testing (UAT), UI interaction, and database integrity workflows ensuring that all 24+ dashboard tabs, DAO queries, canonical symbology normalization, curve caching, and degraded mode handlers execute with zero errors.

---

## 2. Architecture & Document Structure

The document `workflow.md` is structured into two main parts with rich Markdown formatting (tables, math notation, callout alerts, code blocks, and step-by-step action sequences):

```
u:\PythonN\workflow.md
├── 📑 Table of Contents & Quick Navigation Index
│
├── 📘 PART 1: Financial Professional Market Analysis & Macro PM Workflows
│   ├── 💡 How to Add & Edit Custom Finance Workflows (Guide + Copy-Paste Template)
│   ├── 1. Macro Regime, Political Cycles & Event Studies
│   │   ├── Workflow 1.1: US Midterm & Presidential Election Multi-Asset Performance Study
│   │   ├── Workflow 1.2: Central Bank FX Intervention Detection & Volatility Smile Shock
│   │   ├── Workflow 1.3: Central Bank Taylor Rule Discrepancy & Policy Rate Mispricing
│   │   └── Workflow 1.4: Macro Surprise Momentum & Economic Trend Trading
│   ├── 2. Market Microstructure, Flows & Positioning Evidence
│   │   ├── Workflow 2.1: CFTC COT Speculative Positioning Extreme Squeeze Scanner
│   │   ├── Workflow 2.2: Asian Market Microstructure & Flow Spikes (Korea KOSPI / USD-KRW, China Flows)
│   │   ├── Workflow 2.3: Commodity Supply-Demand & CTA Trend Momentum Tracker
│   │   └── Workflow 2.4: Multi-Year Seasonal Pattern & Calendar Anomaly Scanner
│   ├── 3. Quantitative Sourcing, Scanning & Signal Generation
│   │   ├── Workflow 3.1: Multi-Asset DeMark Sequential / Combo Trend Exhaustion
│   │   ├── Workflow 3.2: FX Carry & Valuation Mispricing Scanner
│   │   └── Workflow 3.3: Trade Idea Funnel & Multi-Factor Scoring
│   ├── 4. Structuring, Pricing & Volatility Surfaces
│   │   ├── Workflow 4.1: FX Exotic Barrier & Double No-Touch (DNT) Range Pricing
│   │   ├── Workflow 4.2: Multi-Currency Yield Curve Bootstrapping & OIS/IRS Swap Valuation
│   │   ├── Workflow 4.3: Asian 1-Month NDF Outright vs Forward Point Arbitrage
│   │   └── Workflow 4.4: Systematic Delta-Hedging of Short 35D Strangle (Daily Tokyo Fix vs 4H Rebalance)
│   ├── 5. Multi-Asset Portfolio Backtesting & Roll Governance
│   │   ├── Workflow 5.1: Multi-Asset Portfolio Historical Simulation with Auto-Roll & Slippage
│   │   └── Workflow 5.2: PnL Vector Attribution (Spot, Carry, Curve Shift, Residual)
│   ├── 6. Pre-Trade Risk, Scenario Stress Testing & Capital
│   │   ├── Workflow 6.1: Macro Scenario Shock & Geopolitical Stress Testing
│   │   ├── Workflow 6.2: Parametric & Historical Monte Carlo Value-at-Risk (VaR / CVaR)
│   │   └── Workflow 6.3: Counterparty Credit Risk & XVA Profiling
│   ├── 7. AI Quant Intelligence & Quantitative NLP
│   │   ├── Workflow 7.1: AI Command Center & Kronos Deep-Learning Forecast Generation
│   │   └── Workflow 7.2: Quantitative Document Mining & Obsidian Research Sync
│   └── 8. ✏️ Custom User-Added Finance Workflows (Reserved user workspace)
│
└── 🛠️ PART 2: User Acceptance Testing (UAT), UI Reliability & Database Integrity Workflows
    ├── UAT-1: Database Ingestion Freshness & Storage Schema Verification
    ├── UAT-2: DAO Query Governance & Canonical Ticker Aliasing
    ├── UAT-3: 24-Tab Interactive UI & Plotly Rendering Verification Loop
    ├── UAT-4: Curve Caching & Warm-Start Bootstrapping Validation
    ├── UAT-5: Offline Graceful Degradation & Staleness Warning Checks
    └── UAT-6: OMS Trade Initiation & Risk Boundary Validation
```

---

## 3. Standardized Markdown Workflow Schema

Each workflow is formatted with exhaustive technical and domain depth using the following standard schema:

```markdown
### Workflow [ID]: [Title]

> [!NOTE]
> **PM Objective / Question**: [Core financial question or analytical goal]

#### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Equities | S&P 500 Index | SPX | `SPX Index` | `daily_prices` |
| Rates | US 10-Year Benchmark | US10Y | `USGG10YR Index` | `daily_prices` |
| FX | US Dollar Index | DXY | `DXY Index` | `daily_prices` |

#### 2. Input Parameters & Analytical Setup
- **Lookback / Horizon**: $T - 60$ days to $T + 60$ days
- **Event Anchors**: Historical event dates (e.g. US Midterm Elections: `2022-11-08`, `2018-11-06`, `2014-11-04`, `2010-11-02`)
- **Execution Cut & Pricing Parameters**: London 4pm / NY 5pm cut, slippage 0.5 bps

#### 3. Step-by-Step Dashboard Navigation & Actions
1. **Navigate to Tab**: Open the sidebar and click **[Tab Name]** (`/tab-route`).
2. **Configure Parameters**:
   - Set dropdown `[Dropdown ID]` to `[Selected Option]`.
   - In input field `[Field ID]`, enter `[Values]`.
3. **Execute Analysis**: Click the primary button `[Button Label]` (`id='action-btn'`).
4. **Cross-Tab Verification** *(if applicable)*: Transfer generated trade ideas to `/funnel` or `/quantlib`.

#### 4. Quantitative Formulation & Engine Contract
Mathematical specification of calculations performed (e.g. PnL attribution, Z-score formulas, Taylor Rule models, Black-Scholes Garman-Kohlhagen).

#### 5. Expected Visual Outputs & Interpretation Guidelines
- **Plotly Visuals**: Describe generated charts (e.g. Multi-Asset Return Trajectory Fan Chart, Correlation Heatmap).
- **Metric Cards & Data Tables**: Specific columns, win rates, Sharpe/Sortino ratios, drawdown percentiles.
- **Trader Decision Framework**: How a PM translates the output into actionable trade sizing, timing, or hedging.

#### 6. Degraded State Handling & Troubleshooting
- What to check if data is stale (`DataStatus.DEGRADED`).
- CLI recovery commands (`python run_ingestion.py ...`).
```

---

## 4. Detailed Specification of Workflows

### 4.1 Part 1: Finance Professional Market Analysis Workflows

#### Domain 1: Macro Regime, Political Cycles & Event Studies
1. **Workflow 1.1: US Midterm & Presidential Election Multi-Asset Performance Study**
   - **Intent**: Analyze cross-asset return trajectories (SPX, NDX, US 10Y Yields, DXY, EURUSD, USDJPY) across $T-90$ to $T+90$ days surrounding US election cycles.
   - **Tabs**: `/event-study`, `/playbook`, `/seasonality`, `/cross-asset`.
   - **Mathematical Logic**: Normalized cumulative return vector $R_{\tau}^{(k)} = \frac{P_{T_k + \tau}}{P_{T_k - X}} - 1$, cross-cycle median trajectory $\bar{R}_{\tau} = \text{median}_k(R_{\tau}^{(k)})$, and bootstrap confidence intervals.
2. **Workflow 1.2: Central Bank FX Intervention Detection & Volatility Reaction (e.g. MOF/BOJ JPY)**
   - **Intent**: Screen for unannounced FX intervention using volume surge $Z > 2.5$, 1-day price moves $> 2.0\%$, and short-term momentum spikes; assess implied volatility smile crush and risk reversal inversions.
   - **Tabs**: `/fxvol`, `/event-study`, `/cross-asset`, `/macro-monitor`.
3. **Workflow 1.3: Central Bank Taylor Rule Discrepancy & Policy Rate Mispricing**
   - **Intent**: Quantify monetary policy gaps across G10/EM central banks:
     $$i_t^* = r^* + \pi_t + 0.5(\pi_t - \pi^*) + 0.5 y_t$$
     and identify curve mispricings between actual OIS short rates and theoretical Taylor rates.
   - **Tabs**: `/cb-policy`, `/rates`, `/macro-scoring`.
4. **Workflow 1.4: Macro Surprise Momentum & Economic Trend Trading**
   - **Intent**: Identify inflection points in macroeconomic surprise indices (Citigroup / Bloomberg) to trade momentum shifts in FX spot and sovereign yield curves.
   - **Tabs**: `/macro-surprise`, `/macro-alert`, `/macro-monitor`.

#### Domain 2: Market Microstructure, Flows & Positioning Evidence
5. **Workflow 2.1: CFTC COT Speculative Positioning Extreme Squeeze Scanner**
   - **Intent**: Compute 3-year rolling percentile and $Z$-score of non-commercial net positioning across FX (EUR, JPY, GBP, AUD, CAD, CHF, MXN) and commodities (Gold, Crude Oil, Copper) to flag overextended crowding.
   - **Tabs**: `/positioning`, `/signal-radar`, `/commodity`.
6. **Workflow 2.2: Asian Market Microstructure & Flow Spikes (Korea KOSPI / USD-KRW, China Flows)**
   - **Intent**: Track foreign institutional equity flow surges ($Z_{\text{Vol}} > 2.0$) in Seoul/Shanghai to trade 5-day forward USD/KRW or USD/CNH momentum.
   - **Tabs**: `/korea-flows`, `/cfets`, `/equity`.
7. **Workflow 2.3: Commodity Supply-Demand & CTA Trend Momentum Tracker**
   - **Intent**: Model systematic trend follower (CTA) positioning beta across energy and metals, mapping distance to short/long liquidation stop triggers.
   - **Tabs**: `/commodity`, `/cta`, `/cross-asset`.
8. **Workflow 2.4: Multi-Year Seasonal Pattern & Calendar Anomaly Scanner**
   - **Intent**: Scan multi-year historical seasonality heatmaps for recurring monthly, quarterly, and turn-of-month alpha setups.
   - **Tabs**: `/seasonality`, `/data-analysis`.

#### Domain 3: Quantitative Sourcing, Scanning & Signal Generation
9. **Workflow 3.1: Multi-Asset DeMark Sequential / Combo Trend Exhaustion**
   - **Intent**: Identify TD Setup 9 and TD Countdown 13 completion signals on daily and weekly charts across equities, sovereign bonds, and FX.
   - **Tabs**: `/demark`, `/signal-radar`.
10. **Workflow 3.2: FX Carry & Valuation Mispricing Scanner**
    - **Intent**: Rank global currency pairs by risk-adjusted carry ($\text{Carry} / \sigma_{\text{implied}}$), real interest rate differentials, and current account balances.
    - **Tabs**: `/fx-carry`, `/trade-scanner`, `/vol-lab`.
11. **Workflow 3.3: Trade Idea Funnel & Multi-Factor Scoring**
    - **Intent**: Combine fundamental macro scores, flow dynamics, positioning extremes, and technical filters into scored high-conviction trade expressions.
    - **Tabs**: `/funnel`, `/macro-scoring`, `/signal-radar`.

#### Domain 4: Structuring, Pricing & Volatility Surfaces
12. **Workflow 4.1: FX Exotic Barrier & Double No-Touch (DNT) Range Pricing**
    - **Intent**: Price and calibrate Double No-Touch (DNT), One-Touch, and Knock-Out barriers on USD/CNH, EUR/USD, GBP/USD using full Vanna-Volga calibrated surfaces.
    - **Tabs**: `/quantlib`, `/fxvol`, `/vol-lab`, `/trade-expression`.
13. **Workflow 4.2: Multi-Currency Yield Curve Bootstrapping & OIS/IRS Swap Valuation**
    - **Intent**: Bootstrap discount and projection curves for SOFR, ESTR, SONIA, TONA, KTB; calculate DV01, forward par rates, and swap mark-to-market.
    - **Tabs**: `/rates`, `/curve-hub`, `/curve-monitor`, `/quantlib`.
14. **Workflow 4.3: Asian 1-Month NDF Outright vs Forward Point Arbitrage**
    - **Intent**: Price and verify outright forward rates (`KWN+1M`, `IRN+1M`, `IHN+1M`, `PPN+1M`, `MRN+1M`) against covered interest parity and spot fixings.
    - **Tabs**: `/quantlib`, `/trade-scanner`, `/rates-rv`.
15. **Workflow 4.4: Systematic Delta-Hedging Simulation of Short 35-Delta Strangle (Daily Tokyo Fix vs 4H Rebalance)**
    - **Intent**: Simulate realized PnL of a short 35D Strangle (35D Put + 35D Call) entered 1 week ago with 1W expiry, comparing daily discrete delta rebalancing at Tokyo Fixing (BFIX 3pm / 9:55am JST) against continuous 4-hour intraday rebalancing:
      $$\Delta \text{PnL}_{\text{total}} = \text{Option MTM Decay} + \sum_{k} \Delta(S_{t_k}, \sigma_{t_k}, \tau_k) \cdot (S_{t_{k+1}} - S_{t_k}) - \sum_k c \cdot |\Delta_{t_{k+1}} - \Delta_{t_k}| \cdot S_{t_k}$$
    - **Tabs**: `/vol-lab`, `/fxvol`, `/quantlib`, `/backtest`, `/bfix`.

#### Domain 5: Multi-Asset Portfolio Backtesting & Roll Governance
15. **Workflow 5.1: Multi-Asset Portfolio Historical Simulation with Auto-Roll & Slippage**
    - **Intent**: Construct a multi-asset book (FX outrights, IRS swaps, equity options), execute a historical backtest with configurable roll policies (`auto_roll`, `hold_to_expiry`, `constant_maturity`), and deduct transaction costs.
    - **Tabs**: `/backtest`, `/portfolio`.
16. **Workflow 5.2: PnL Vector Attribution (Spot, Carry, Curve Shift, Residual)**
    - **Intent**: Decompose portfolio daily returns:
      $$\Delta \text{PnL}_t = \text{PnL}_{\text{Spot}} + \text{PnL}_{\text{Carry}} + \text{PnL}_{\text{Shift}} + \text{Residual}$$
    - **Tabs**: `/backtest`, `/data-analysis`.

#### Domain 6: Pre-Trade Risk, Scenario Stress Testing & Capital
17. **Workflow 6.1: Macro Scenario Shock & Geopolitical Stress Testing**
    - **Intent**: Stress-test active positions under historical macro regimes (2008 GFC, 2020 COVID, 2022 Stagflation / Fed Hikes, US-China Trade Shock).
    - **Tabs**: `/scenario`, `/riskv`.
18. **Workflow 6.2: Parametric & Historical Monte Carlo Value-at-Risk (VaR / CVaR)**
    - **Intent**: Calculate 95% and 99% 10-day Value-at-Risk and Expected Shortfall with Student-t copulas and fat-tailed shocks.
    - **Tabs**: `/monte-carlo`, `/riskv`, `/portfolio`.
19. **Workflow 6.3: Counterparty Credit Risk & XVA Profiling**
    - **Intent**: Profile Credit Valuation Adjustment (CVA), Funding Valuation Adjustment (FVA), and peak potential future exposure (PFE).
    - **Tabs**: `/xva`, `/quantlib`.

#### Domain 7: AI Quant Intelligence & Quantitative NLP
20. **Workflow 7.1: AI Command Center & Kronos Deep-Learning Forecast Generation**
    - **Intent**: Run deep neural time-series forecasts and LLM multi-asset synthesis for daily macro briefings.
    - **Tabs**: `/ai-command`, `/kronos`, `/llm`, `/tagents`, `/quantamental`.
21. **Workflow 7.2: Quantitative Document Mining & Obsidian Research Sync**
    - **Intent**: Ingest sell-side PDF reports, extract tables and trade recommendations into Markdown, and sync to the local Obsidian knowledge vault.
    - **Tabs**: `/pdf-to-md`, `/obsidian`, `/ai-reference`.

---

### 4.2 Part 2: User Acceptance Testing (UAT), UI Reliability & Database Integrity Workflows

1. **UAT Workflow 1: Database Ingestion Freshness & Storage Schema Verification**
   - Verify table schemas, primary keys, and data freshness across `daily_prices`, `ir_curves`, `bfix_prices`, `macro_data`.
2. **UAT Workflow 2: DAO Query Governance & Canonical Ticker Aliasing**
   - Test shorthand aliases (`USDJPY`, `SPX`, `US10Y`, `FED_RATE`) resolving to canonical keys (`USDJPY Curncy`, `SPX Index`, `USGG10YR Index`, `FEDL01 Index`) with egress column preservation.
3. **UAT Workflow 3: Full 24-Tab Interactive UI & Plotly Rendering Verification**
   - Comprehensive UI execution: load each tab, input valid domain parameters, trigger callbacks, verify HTTP 200 and zero console errors.
4. **UAT Workflow 4: Curve Caching & Warm-Start Bootstrapping Validation**
   - Validate that preloaded curve sets (USD, EUR, GBP, JPY, CNY, KRW) serve in-memory requests in $<10\text{ms}$ without blocking the UI.
5. **UAT Workflow 5: Offline Graceful Degradation & Staleness Warning Checks**
   - Test non-blocking socket probes (`port=8194`) and verify that when Bloomberg/Wind feeds are offline, the dashboard displays `DEGRADED` badges rather than crashing.
6. **UAT Workflow 6: OMS Trade Initiation & Risk Boundary Validation**
   - Verify `dao.trading.initiate_trade` and parameter boundaries for simulated order execution.

---

## 5. Verification Plan

1. **File Existence & Structure Check**: Verify `workflow.md` is written at the project root with valid markdown links, alerts, and tables.
2. **Content Audit**: Verify all 22 Market Analysis workflows and all 6 UAT workflows are fully documented with zero `TBD` or `TODO` placeholders.
3. **Link & Symbology Verification**: Ensure all canonical symbols, routes, and DAO references match the actual codebase implementation.

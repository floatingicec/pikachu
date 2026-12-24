# 📈 Pikachu Platform — Financial Professional Market Analysis Workflows

> **Document Version**: 2.7  
> **Last Updated**: 2026-10-24  
> **Scope**: Dedicated financial practitioner workflow guide for **Quantitative Portfolio Managers, Macro Strategists, and Derivatives Structurers**. Contains institutional use cases across Macro Political Cycles, FX Volatility Smiles, Taylor Rules, Cross-Asset Microstructure, Exotic Barrier Pricing, Systematic Strangle Delta-Hedging, Portfolio Backtesting, and Stress Testing.
>
> 💡 **For System Testing & UAT Database Workflows**: See [`workflow.md`](file:///u:/PythonN/workflow.md).

---

## 📑 Quick Navigation Index

- [📈 Pikachu Platform — Financial Professional Market Analysis Workflows](#-pikachu-platform--financial-professional-market-analysis-workflows)
  - [📑 Quick Navigation Index](#-quick-navigation-index)
  - [💡 How to Add \& Edit Custom Finance Workflows (Guide + Template)](#-how-to-add--edit-custom-finance-workflows-guide--template)
  - [1. Macro Regime, Political Cycles \& Event Studies](#1-macro-regime-political-cycles--event-studies)
    - [Workflow 1.1: US Midterm \& Presidential Election Cross-Asset Performance Study](#workflow-11-us-midterm--presidential-election-cross-asset-performance-study)
    - [Workflow 1.2: Central Bank FX Intervention Detection \& Volatility Smile Shock (e.g. MOF/BOJ JPY)](#workflow-12-central-bank-fx-intervention-detection--volatility-smile-shock-eg-mofboj-jpy)
    - [Workflow 1.3: Central Bank Taylor Rule Discrepancy \& Policy Rate Mispricing](#workflow-13-central-bank-taylor-rule-discrepancy--policy-rate-mispricing)
    - [Workflow 1.4: Macro Surprise Momentum \& Economic Trend Trading](#workflow-14-macro-surprise-momentum--economic-trend-trading)
    - [Workflow 1.5: US Nonfarm Payrolls (NFP) Nowcasting \& Walk-Forward Calibration (/nfp-nowcast)](#workflow-15-us-nonfarm-payrolls-nfp-nowcasting--walk-forward-calibration-nfp-nowcast)
  - [2. Market Microstructure, Flows \& Positioning Evidence](#2-market-microstructure-flows--positioning-evidence)
    - [Workflow 2.1: CFTC COT Speculative Positioning Extreme Squeeze Scanner](#workflow-21-cftc-cot-speculative-positioning-extreme-squeeze-scanner)
    - [Workflow 2.2: Asian Market Microstructure \& Flow Spikes (Korea KOSPI / USD-KRW, China Flows)](#workflow-22-asian-market-microstructure--flow-spikes-korea-kospi--usd-krw-china-flows)
    - [Workflow 2.3: Commodity Supply-Demand \& CTA Trend Momentum Tracker](#workflow-23-commodity-supply-demand--cta-trend-momentum-tracker)
    - [Workflow 2.4: Multi-Year Seasonal Pattern \& Calendar Anomaly Scanner](#workflow-24-multi-year-seasonal-pattern--calendar-anomaly-scanner)
  - [3. Quantitative Sourcing, Scanning \& Signal Generation](#3-quantitative-sourcing-scanning--signal-generation)
    - [Workflow 3.1: Multi-Asset DeMark Sequential / Combo Trend Exhaustion](#workflow-31-multi-asset-demark-sequential--combo-trend-exhaustion)
    - [Workflow 3.2: FX Carry \& Valuation Mispricing Scanner](#workflow-32-fx-carry--valuation-mispricing-scanner)
    - [Workflow 3.3: Trade Idea Funnel \& Multi-Factor Scoring](#workflow-33-trade-idea-funnel--multi-factor-scoring)
  - [4. Structuring, Pricing \& Volatility Surfaces](#4-structuring-pricing--volatility-surfaces)
    - [Workflow 4.1: FX Exotic Barrier \& Double No-Touch (DNT) Range Pricing](#workflow-41-fx-exotic-barrier--double-no-touch-dnt-range-pricing)
    - [Workflow 4.2: Multi-Currency Yield Curve Bootstrapping \& OIS/IRS Swap Valuation](#workflow-42-multi-currency-yield-curve-bootstrapping--oisirs-swap-valuation)
    - [Workflow 4.3: Asian 1-Month NDF Outright vs Forward Point Arbitrage](#workflow-43-asian-1-month-ndf-outright-vs-forward-point-arbitrage)
    - [Workflow 4.4: Systematic Delta-Hedging Simulation of Short 35-Delta Strangle (Daily Tokyo Fix vs 4-Hour Rebalancing)](#workflow-44-systematic-delta-hedging-simulation-of-short-35-delta-strangle-daily-tokyo-fix-vs-4-hour-rebalancing)
    - [Workflow 4.5: Global Cross-Currency Basis (FX Swap/NDF Implied Rate vs IRS) Term Structure & Arbitrage (Spot 3M vs 3x6M vs 6x9M vs 9x12M) — Focus: Korea Short-End](#workflow-45-global-cross-currency-basis-fx-swapndf-implied-rate-vs-irs-term-structure--arbitrage-spot-3m-vs-3x6m-vs-6x9m-vs-9x12m--focus-korea-short-end)
  - [5. Multi-Asset Portfolio Backtesting \& Roll Governance](#5-multi-asset-portfolio-backtesting--roll-governance)
    - [Workflow 5.1: Multi-Asset Portfolio Historical Simulation with Auto-Roll \& Slippage](#workflow-51-multi-asset-portfolio-historical-simulation-with-auto-roll--slippage)
    - [Workflow 5.2: PnL Vector Attribution (Spot, Carry, Curve Shift, Residual)](#workflow-52-pnl-vector-attribution-spot-carry-curve-shift-residual)
    - [Workflow 5.3: AUD/NZD 1-Month Double No-Touch (DNT) Barrier Historical Backtest \& Knockout Rate Matrix](#workflow-53-audnzd-1-month-double-no-touch-dnt-barrier-historical-backtest--knockout-rate-matrix)
  - [6. Pre-Trade Risk, Scenario Stress Testing \& Capital](#6-pre-trade-risk-scenario-stress-testing--capital)
    - [Workflow 6.1: Macro Scenario Shock \& Geopolitical Stress Testing](#workflow-61-macro-scenario-shock--geopolitical-stress-testing)
    - [Workflow 6.2: Parametric \& Historical Monte Carlo Value-at-Risk (VaR / CVaR)](#workflow-62-parametric--historical-monte-carlo-value-at-risk-var--cvar)
    - [Workflow 6.3: Counterparty Credit Risk \& XVA Profiling (CVA, FVA, PFE)](#workflow-63-counterparty-credit-risk--xva-profiling-cva-fva-pfe)
  - [7. AI Quant Intelligence \& Quantitative NLP](#7-ai-quant-intelligence--quantitative-nlp)
    - [Workflow 7.1: AI Command Center \& Kronos Deep-Learning Forecast Generation](#workflow-71-ai-command-center--kronos-deep-learning-forecast-generation)
    - [Workflow 7.2: Quantitative Document Mining \& Obsidian Research Sync](#workflow-72-quantitative-document-mining--obsidian-research-sync)
  - [8. 💼 Institutional Macro Trading Strategies & Workflows](#8--institutional-macro-trading-strategies--workflows)
    - [Workflow 8.1: G10 Monetary Policy Decoupling & Rate Cut Divergence (Long EUR/USD vs Short USD/JPY)](#workflow-81-g10-monetary-policy-decoupling--rate-cut-divergence-long-eurusd-vs-short-usdjpy)
    - [Workflow 8.2: US Treasury Curve Steepener — 2Y/10Y SOFR / UST Spread Trade](#workflow-82-us-treasury-curve-steepener--2y10y-sofr--ust-spread-trade)
    - [Workflow 8.3: Asian EM FX Carry & Outright NDF Arbitrage with Gamma Put Overlay (Long INR/USD NDF vs Short CNH)](#workflow-83-asian-em-fx-carry--outright-ndf-arbitrage-with-gamma-put-overlay-long-inrusd-ndf-vs-short-cnh)
    - [Workflow 8.4: Real Assets & Inflation Hedge — Long Gold (XAU/USD) vs Short 10Y US TIPS Real Yields](#workflow-84-real-assets--inflation-hedge--long-gold-xauusd-vs-short-10y-us-tips-real-yields)
    - [Workflow 8.5: Commodity Term Structure & Backwardation Roll Yield — Long Crude Oil Prompt Roll vs Short Distillate Crack Spread](#workflow-85-commodity-term-structure--backwardation-roll-yield--long-crude-oil-prompt-roll-vs-short-distillate-crack-spread)
    - [Workflow 8.6: Equity Skew & Macro Tail-Risk Asymmetry — Long 3M SPX Put Spread Financed by Weekly Short Delta-Neutral Calls](#workflow-86-equity-skew--macro-tail-risk-asymmetry--long-3m-spx-put-spread-financed-by-weekly-short-delta-neutral-calls)
    - [Workflow 8.7: Systematic Seasonality Screening & Walk-Forward Trade Backtesting (Seasonality Scanner → Backtester Verification)](#workflow-87-systematic-seasonality-screening--walk-forward-trade-backtesting-seasonality-scanner--backtester-verification)
    - [Workflow 8.8: Asian Currency Basket & Intraday Valuation Monitor (CFETS, THB, SGD, TWD Basket Change within 180 Days)](#workflow-88-asian-currency-basket--intraday-valuation-monitor-cfets-thb-sgd-twd-basket-change-within-180-days)
    - [Workflow 8.9: Asian FX Swap Points, Forward Slices & Calendar Roll Alpha Strategy](#workflow-89-asian-fx-swap-points-forward-slices--calendar-roll-alpha-strategy)
    - [Workflow 8.10: Singapore Rates, SORA Term Structure, Cross-Market RV & Trade Structuring Workbench](#workflow-810-singapore-rates-sora-term-structure-cross-market-rv--trade-structuring-workbench)
    - [Workflow 8.11: Singapore & India Interbank Liquidity, Central Bank Corridors & NDOIS Mispricing](#workflow-811-singapore--india-interbank-liquidity-central-bank-corridors--ndois-mispricing)
    - [Workflow 8.11: Singapore & India Interbank Liquidity, Central Bank Corridors & NDOIS Mispricing](#workflow-811-singapore--india-interbank-liquidity-central-bank-corridors--ndois-mispricing)

---

### 💡 How to Add & Edit Custom Finance Workflows (Guide + Template)

> [!TIP]
> **Edit this file to add your custom trading, macro research, or pricing use cases.**
> Simply copy the boilerplate markdown block below, paste it under [Domain 8: Custom User-Added Finance Workflows](#8-️-custom-user-added-finance-workflows-reserved-workspace) (or into any relevant domain section), and fill out the fields.

```markdown
### Workflow [ID]: [Title / Trading Scenario Name]

> [!NOTE]
> **PM Objective / Question**: [What financial or macroeconomic question are you solving?]

#### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Equities / Rates / FX | [Instrument Name] | [Shorted Alias] | `[Canonical Storage Symbol]` | `[daily_prices / etc.]` |

#### 2. Input Parameters & Analytical Setup
- **Lookback / Horizon**: [e.g., T - 60 days to T + 60 days, or 1-Year lookback]
- **Event Anchors / Filter Criteria**: [e.g., Dates: YYYY-MM-DD, or threshold filters: Volume Z > 2.0]
- **Pricing & Execution Assumptions**: [e.g., Long/Short, 5pm NY Cut, Slippage 0.5 bps]

#### 3. Step-by-Step Dashboard Navigation & Actions
1. **Navigate to Tab**: Open the sidebar and select **[Tab Name]** (`/route`).
2. **Configure Parameters**:
   - Set dropdown `[Dropdown Name]` to `[Option]`.
   - In field `[Field Name]`, enter `[Value]`.
3. **Execute Analysis**: Click **[Action Button]** (`Run / Price / Scan / Backtest`).
4. **Cross-Tab Verification** *(optional)*: Transfer output to `/funnel`, `/quantlib`, or `/backtest`.

#### 4. Quantitative Formulation & Engine Contract
[Mathematical equations, return definitions, pricing formulas, or signal logic]

#### 5. Expected Visual Outputs & PM Decision Framework
- **Plotly Visuals**: [e.g., Trajectory Fan Chart, Smile Surface, PnL Attribution Waterfall]
- **Metric Cards & Data Tables**: [e.g., Hit Rate %, Sharpe Ratio, Max Drawdown, Yield Differential]
- **PM Action / Takeaway**: [How the portfolio manager uses this result to initiate, size, or hedge a trade]

#### 6. Degraded State Handling & Troubleshooting
- [What to do if data is stale (DEGRADED) or provider is offline]
```

---

### 1. Macro Regime, Political Cycles & Event Studies

---

#### Workflow 1.1: US Midterm & Presidential Election Cross-Asset Performance Study

> [!NOTE]
> **PM Objective / Question**: *"How do US Equities (S&P 500, Nasdaq 100), US Treasury Yields (10Y, 2Y), and the US Dollar (DXY, EUR/USD, USD/JPY) perform $X$ months/days before vs after US Midterm and Presidential elections, and what is the optimal historical entry window?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Equities | S&P 500 Index | `SPX` | `SPX Index` | `daily_prices` |
| Equities | Nasdaq 100 Index | `NDX` | `NDX Index` | `daily_prices` |
| Rates | US 10-Year Benchmark Yield | `US10Y` | `USGG10YR Index` | `daily_prices` |
| Rates | US 2-Year Benchmark Yield | `US2Y` | `USGG2YR Index` | `daily_prices` |
| FX | US Dollar Index | `DXY` | `DXY Index` | `daily_prices` |
| FX | EUR/USD Spot | `EURUSD` | `EURUSD Curncy` | `daily_prices` |
| FX | USD/JPY Spot | `USDJPY` | `USDJPY Curncy` | `daily_prices` |

##### 2. Input Parameters & Analytical Setup
- **Event Anchors**: US Midterm & General Election dates:
  - Midterms: `2022-11-08`, `2018-11-06`, `2014-11-04`, `2010-11-02`, `2006-11-07`, `2002-11-05`
  - Presidential: `2024-11-05`, `2020-11-03`, `2016-11-08`, `2012-11-06`, `2008-11-04`
- **Study Window**: $T - 90$ calendar days (Pre-Election) to $T + 90$ calendar days (Post-Election).
- **Execution Cut**: 5:00 PM NY Close (`field = 'close_price'`).

##### 3. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Event Study Analyzer** (`/event-study`).
2. Set **Asset Class** to `Equities`, `Rates`, or `FX`, then select **Ticker** (e.g. `SPX`, `NDX`, `US10Y`, `USDJPY`, or `DXY`).
3. Set **Trigger Event Type** $\rightarrow$ `Custom Event Dates`.
4. In the **Custom Dates** box, enter historical election anchors: `2022-11-08, 2018-11-06, 2014-11-04, 2010-11-02, 2006-11-07`.
5. Set **Pre-Event Lookback Window** (`id='ev-pre-days'`) to `90` calendar days (`63` trading days) and **Holding Horizon** to `90` days (`Long` or `Short`).
6. Click **🚀 Run Event Study Analysis** (`id='ev-run-btn'`).
7. Review the **Symmetric Trajectory Fan Chart**:
   - Spans $[-63, +63]$ trading days normalized to $T_0 = 0.0\%$.
   - Renders individual historical cycle paths, the bold **Median Trajectory**, and the shaded **Interquartile Range ($Q_{25}\text{–}Q_{75}$)** dispersion band.
8. Repeat for US Dollar Index (`DXY`) and 10Y Yields (`US10Y`) to evaluate cross-asset correlation and policy pricing lead-lag.

##### 4. Quantitative Formulation & Engine Contract
- **Cumulative Trajectory Normalized to $T_0$**:
  $$R_{\tau}^{(k)} = \frac{P_{T_k + \tau}}{P_{T_k - X}} - 1, \quad \tau \in [-X, +Y]$$
- **Median Path & Dispersion Percentiles**:
  $$\bar{R}_{\tau} = \text{median}_k \left( R_{\tau}^{(k)} \right), \quad \text{IQR}_{\tau} = \left[ Q_{25}\left(R_{\tau}^{(k)}\right), Q_{75}\left(R_{\tau}^{(k)}\right) \right]$$
- **Post-Election Win Rate**:
  $$\text{Hit Rate} = \frac{1}{N} \sum_{k=1}^N \mathbb{I}\left( R_{+60}^{(k)} > 0 \right)$$

##### 5. Expected Visual Outputs & PM Decision Framework
- **Trajectory Fan Chart**: Interactive multi-line chart plotting each election year along with the bold median trajectory and $1\sigma / 2\sigma$ confidence bands.
- **Drawdown & Rally Distribution Table**: Maximum pre-election drawdown (often occurring in Sept–Oct prior to election day) and median post-election rally (+4.8% on SPX over $T+60$ days).
- **PM Takeaway**: Identifies whether pre-election uncertainty creates favorable entry points (e.g. buying SPX call spreads 3 weeks prior to election day or shorting USD/JPY on policy gridlock expectations).

##### 6. Degraded State Handling
- If `daily_prices` is missing historical data for earlier election years, the engine logs a warning and evaluates available cycles. Refresh via `/data-ingestion` or run:
  ```powershell
  python run_ingestion.py --symbols "SPX Index,USGG10YR Index,DXY Index" --start 2000-01-01
  ```

---

#### Workflow 1.2: Central Bank FX Intervention Detection & Volatility Smile Shock (e.g. MOF/BOJ JPY)

> [!NOTE]
> **PM Objective / Question**: *"How can we detect unannounced physical FX intervention by the Ministry of Finance (MOF) / Bank of Japan (BOJ), and what is the quantitative impact on USD/JPY implied volatility smiles, risk reversals, and short-term momentum?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| FX Spot | USD/JPY Spot Rate | `USDJPY` | `USDJPY Curncy` | `daily_prices` |
| FX Vol | USD/JPY 1M ATM Volatility | `USDJPYV1M` | `USDJPYV1M Curncy` | `daily_prices`, `vol_surfaces` |
| FX Vol | USD/JPY 1M 25D Risk Reversal | `USDJPY25R1M`| `USDJPY25R1M Curncy` | `daily_prices`, `vol_surfaces` |
| FX Volume | USD/JPY Daily Volume Proxy | `USDJPY_VOL` | `USDJPY Curncy` (`field='volume'`) | `daily_prices` |

##### 2. Input Parameters & Analytical Setup
- **Detection Filters**:
  1. **Volume Surge**: $Z_{\text{Vol}} = \frac{V_t - \mu_{20}(V)}{\sigma_{20}(V)} \ge +2.5$
  2. **1-Day Price Drop (JPY Appreciation)**: $\Delta S_t / S_{t-1} \le -1.50\%$ (or $> 250$ pips intraday).
  3. **Short-Term Momentum $Z$-score**: $Z_{\text{Mom}} = \frac{\Delta_{5d} - \mu_{60}(\Delta_{5d})}{\sigma_{60}(\Delta_{5d})} \le -2.0$.
- **Lookback Window**: Last 180 days (6 months).

##### 3. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **FX Volatility** (`/fxvol`).
2. Select **Pair** $\rightarrow$ `USDJPY`, **Tenor** $\rightarrow$ `1M`.
3. Scroll down to the dedicated **Central Bank FX Intervention & Smile Shock Detector (Workflow 1.2)** section.
4. Click **⚡ Detect Central Bank FX Intervention & Smile Shock** (`id='fxv-intervention-btn'`).
5. Review the **Intervention Candidate Table** (`id='fxv-intervention-table'`):
   - Filters dates with composite signal score $\text{Score}_t \ge 2$ based on:
     - Volume Z-Score $Z_{\text{Vol}} > +2.5$
     - 1-Day Price Drop $\Delta S_t / S_{t-1} \le -1.50\%$
     - 5-Day Momentum Z-Score $Z_{\text{Mom}} \le -2.0$
   - Displays candidate date, spot return %, volume Z-score, momentum Z-score, and composite intervention score.
6. Inspect the **ATM Vol vs 25D Risk Reversal Skew Inversion Chart** (`id='fxv-intervention-chart'`):
   - Overlays Spot Price with 1M ATM Volatility and 25D Risk Reversal skew shifts ($-\text{RR}_{25D}$).
   - Highlights dates where risk reversal inversions coincided with spot drops.
7. (Cross-Tab Verification): Open **Event Study Analyzer** (`/event-study`), select `USDJPY`, and enter detected candidate dates to track post-intervention carry decay and mean-reversion trajectories.

##### 4. Quantitative Formulation & Engine Contract
- **Intervention Signal Scoring**:
  $$\text{Score}_t = \mathbb{I}(Z_{\text{Vol}, t} > 2.5) + \mathbb{I}\left(\frac{S_t - S_{t-1}}{S_{t-1}} < -0.015\right) + \mathbb{I}(Z_{\text{Mom}, t} < -2.0)$$
- **Smile Skew Shift (Vanna-Volga Calibrated)**:
  $$\sigma_{\text{Put}, 25D} - \sigma_{\text{Call}, 25D} = -\text{RR}_{25}$$

##### 5. Expected Visual Outputs & PM Decision Framework
- **Intervention Candidate Table**: Highlighting dates where $\text{Score}_t \ge 2$.
- **Smile Inversion Plot**: Showing ATM vol spike paired with aggressive risk reversal moves into USD puts.
- **PM Takeaway**: Avoid buying USD/JPY spot during active intervention clusters; trade short gamma via high-strike call spreads or buy short-dated JPY calls on volume breakouts.

---

#### Workflow 1.3: Central Bank Taylor Rule Discrepancy & Policy Rate Mispricing

> [!NOTE]
> **PM Objective / Question**: *"Which global central banks (Fed, ECB, BOJ, PBOC, RBA, BOK) are most mispriced relative to their macroeconomic fundamentals (inflation gap, output gap, neutral rate $r^*$), and where are yield curves over- or under-pricing cuts/hikes?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Macro Policy | US Effective Fed Funds Rate | `FED_RATE` | `FEDL01 Index` | `daily_prices`, `macro_data` |
| Macro Policy | ECB Main Refinancing Rate | `ECB_RATE` | `EURR002W Index` | `daily_prices`, `macro_data` |
| Macro Policy | BOJ Policy Balance Rate | `BOJ_RATE` | `MUTKCALM Index` | `daily_prices`, `macro_data` |
| Macro Data | Global CPI & Real GDP | `CPI / GDP` | Package `macro_data.macro_data` | `dao.datasets` |
| Rates OIS | 1M / 1Y OIS Swap Fixings | `OIS_SWAPS` | `curve_objects` | `ir_curves`, `ir_swaps` |

##### 2. Input Parameters & Analytical Setup
- **Dataset Contract**: `macro.taylor.inputs.latest_all` across 19 global economies plus Eurozone (`EZ`).
- **Taylor Rule Specifications (7 Supported Variants)**:
  1. **Classic (1993)**: $\alpha = 0.5, \beta = 0.5, \pi^* = 2.0\%, r^* = 2.0\%$
  2. **Modified**: $\alpha = 0.5, \beta = 1.0$ (stronger output gap sensitivity)
  3. **Balanced**: $\alpha = 0.5, \beta = 0.5$ (symmetric target weights)
  4. **Inertial**: Smoothing parameter $\rho = 0.8$ ($i_t = \rho i_{t-1} + (1-\rho) i_t^*$)
  5. **Forward-Looking**: $\alpha = 0.75, \beta = 0.5$ (heavy inflation foresight weight)
  6. **Open Economy**: $\alpha = 0.5, \beta = 0.5$ with Real Effective Exchange Rate (REER) external adjustment
  7. **Asymmetric**: Non-linear inflation response ($1.5\times$ inflation penalty when $\pi > \pi^*$)
- **Standardized Policy Gap Convention**:
  $$\text{gap\_bps} = (i_{\text{prescribed}} - i_{\text{actual}}) \times 100$$
  *(Positive gap = Central bank is behind the curve / under-tightening; Negative gap = Policy is overly restrictive).*

##### 3. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Central Bank Policy** (`/cb-policy`).
2. Select **Economy** $\rightarrow$ `United States` or `Eurozone`.
3. Inspect the **Taylor Rule vs Policy Rate** comparison chart:
   - Gold Line: Actual Policy Rate ($i_t$)
   - Cyan Line: Theoretical Taylor Rule Rate ($i_t^*$)
   - Histogram: Policy Gap ($\Delta_t = i_t - i_t^*$)
4. Navigate to **Rates Analytics** (`/rates`) and compare the 1Y Forward OIS rate against the Taylor-implied target rate.

##### 4. Quantitative Formulation & Engine Contract
$$i_t^* = r^* + \pi_t + \alpha (\pi_t - \pi^*) + \beta y_t$$
where $r^*$ is the Laubach-Williams / Holston-Laubach-Williams neutral real rate, $\pi_t$ is Year-over-Year Core CPI, $\pi^*$ is target inflation ($2.0\%$), and $y_t$ is the output gap ($(\text{GDP} - \text{GDP}_{\text{pot}}) / \text{GDP}_{\text{pot}}$).

##### 5. Expected Visual Outputs & PM Decision Framework
- **Global Central Bank Policy Mispricing Heatmap**: Highlighting central banks ranked by policy restrictiveness gap ($i_t - i_t^*$).
- **PM Takeaway**: If the policy gap is $> +150\text{ bps}$ (central bank overly restrictive), initiate steepener trades (receive 2Y OIS / pay 10Y OIS) or position for long front-end bond futures.

---

#### Workflow 1.4: Macro Surprise Momentum & Economic Trend Trading

> [!NOTE]
> **PM Objective / Question**: *"How do turning points in Citigroup/Bloomberg Economic Surprise Indices (CESI) across the US, Eurozone, and China generate directional signals in FX spot and sovereign bond yield momentum?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Macro Surprise | US Economic Surprise Index | `CESIUSD` | `CESIUSD Index` | `macro_data`, `daily_prices` |
| Macro Surprise | Eurozone Economic Surprise | `CESIEUR` | `CESIEUR Index` | `macro_data`, `daily_prices` |
| Macro Surprise | China Economic Surprise | `CESICNY` | `CESICNY Index` | `macro_data`, `daily_prices` |
| FX / Rates | EUR/USD, USD/CNH, US 10Y | `EURUSD, USDCNH` | `EURUSD Curncy, USDCNH Curncy` | `daily_prices` |

##### 2. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Macro Surprise Momentum** (`/macro-surprise`).
2. Select **Region** $\rightarrow$ `US vs Eurozone Differential`.
3. Check the **Surprise Index Inflection Scanner**: identifies days where rolling 10-day momentum of $\text{CESI}_{\text{US}} - \text{CESI}_{\text{EUR}}$ crosses zero.
4. Navigate to **Macro Alert System** (`/macro-alert`) to view live triggered alerts on major upcoming release deviations (NFP, CPI, Retail Sales).

---

#### Workflow 1.5: US Nonfarm Payrolls (NFP) Nowcasting & Walk-Forward Calibration (/nfp-nowcast)

> [!NOTE]
> **PM Objective / Question**: *"What is the point-in-time NFP nowcast and calibrated 80% prediction interval ahead of Friday's BLS Employment Situation release, which macro indicators drive the latest sequential revision, and does the model outperform a trailing 12-month naive benchmark without backtest overfitting?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Indicator / Target | Series Role | FRED Series ID | Cache / Engine Module |
| :--- | :--- | :--- | :--- | :--- |
| Labor Target | Total Nonfarm Payrolls (MoM k) | Headline Target | `PAYEMS` | `src/data/macro_nfp_fetcher.py` |
| Sectoral Targets | Goods, Private Services, Government | 3-Sector Sum (`USGOOD + CES0800000001 + USGOVT`) | `USGOOD`, `CES0800000001`, `USGOVT` | `data/cache/macro/fred_*.parquet` |
| Weekly Labor | Initial Jobless Claims (Ref Week & 4W MA) | Reference-Week Anchor (`<= ref_sat`) | `ICSA` | `align_jobless_claims_to_ref_week` |
| Private Payrolls | ADP National Employment Change | Private Payroll Proxy (NSA) | `ADPMNUSNERSA` | `src/data/macro_nfp_fetcher.py` |
| Regional Survey | Philadelphia Fed Employment Index | Monthly Activity Diffusion | `GACDFSA066MSFRBPHI` | `src/data/macro_nfp_fetcher.py` |
| Inflation & Rates | Core CPI, PPI, AHE, 10Y TIPS Breakeven | Transmission & Regime Bridge | `CPILFESL`, `PPIACO`, `CES0500000003`, `T10YIE` | `macro_inflation_nfp_bridge.py` |
| Labor Slack | JOLTS Job Openings & Unemployed Persons | Beveridge Curve ($V/U$, `T-2` lag) | `JTSJOL`, `UNEMPLOY` | `macro_inflation_nfp_bridge.py` |
| Business Birth-Death | Census Business Applications | Birth-Death Proxy (`T-1` lag) | `BABATOTALSAUS` | `nfp_feature_engine.py` |

##### 2. Input Parameters & Analytical Setup
- **Model Selection**:
  - `ensemble` (Default): 50/50 blend of top-down `ElasticNetCV` and bottom-up 3-sector `ElasticNetCV` regressions.
  - `elastic_net`: Top-down regularized `ElasticNetCV` directly on `PAYEMS`.
  - `dfm`: 3-factor PCA Dynamic Factor Model with `Ridge(alpha=1.0)`.
  - `sectoral_bottom_up`: Sum of independent Goods, Private Services, and Government regressions.
- **Regime Window Options**:
  - `post_covid` (`2021+`): Excludes 2020 lockdown outliers for narrower post-pandemic residual quantiles.
  - `full_10y` (`2016+`): Standard 10-year window including 2020 COVID shocks.
  - `full_2015` (`2015+`): Full-cycle validation window (`94` OOS months as of `2026-12-02`).
- **Point-in-Time Alignment**: Features are strictly sliced prior to `get_nfp_release_date(year, month)` and `ICSA` is aligned to `get_bls_survey_reference_week(year, month)` with no backward fill (`bfill`).

##### 3. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **NFP Nowcasting & Calibration** (`/nfp-nowcast`). Cold load defers live network fetches (`prevent_initial_call=True`).
2. Inspect the **Upcoming Release Schedule Banner** to confirm the target employment month and first-Friday BLS release date.
3. Select **Model Type** (`id='nfp-model-type-select'`) and choose a **Regime Window** (`post_covid`, `full_10y`, or `full_2015`).
4. Click **Run Nowcast** (`id='nfp-nowcast-refresh-btn'`) to fetch cached FRED series, standardize features causally, fit the nowcaster, and run expanding walk-forward validation.
5. Review the three top KPI cards:
   - **Point Nowcast (80% CI)**: Headline payroll projection, empirical quantile bounds, standard error, and whisper delta (`id='nfp-point-forecast-kpi'`).
   - **Inflation-Labor Regime**: Four-quadrant badge (`Stagflationary`, `Reflationary`, `Goldilocks`, `Disinflationary`), Beveridge $V/U$ ratio, and real wage growth (`id='nfp-inflation-regime-badge'`).
   - **Walk-Forward MSE / PBO Audit**: Model MSE/RMSE/MAE vs trailing 12-month naive MSE, Student-$t$ Diebold-Mariano statistic, directional hit rate, 80% coverage, and direct MSE-loss CSCV PBO (`id='nfp-mse-tracking-card'`).
6. Inspect the **Out-of-Sample Walk-Forward & 80% Fan Chart**, **Bottom-Up 3-Sector Decomposition**, **Ragged-Edge News Revisions & Feature Attributions** waterfall, **4-Model Matrix Comparison**, and **Live FRED Telemetry Table**.

##### 4. Quantitative Formulation & Engine Contract
- **Accounting Identity**:
  $$\Delta \text{PAYEMS}_t = \Delta \text{USGOOD}_t + \Delta \text{CES0800000001}_t + \Delta \text{USGOVT}_t$$
- **Causal Feature Standardization**: Expanding mean/std with `min_periods=2`, first-differences on `claims_ref_week`, `claims_4w_avg`, and `census_business_apps`, and `50.0`-centering on ISM diffusion series.
- **Validation Benchmark (`2026-12-02` Live FRED Cache)**:
  - **2015–2026 Full Cycle (94 OOS months)**: `Naive` MSE `5,403,454.9` (`RMSE 2,324.5k`) vs `ensemble` MSE `4,838,405.1` (`RMSE 2,199.6k`, `MAE 497.0k`, `DM -2.54, p=0.013`, `Hit 66.0%`, `80% Cov 70.2%`, `CSCV PBO 42.9%`) and `dfm` MSE `4,677,534.7` (`RMSE 2,162.8k`, `PBO 100.0%`).
  - **2021–2026 Post-COVID (40 OOS months, ex-2020)**: `Naive` MSE `9,799.7` (`RMSE 99.0k`) vs `ensemble` MSE `16,995.3` (`RMSE 130.4k`, `MAE 104.3k`, `DM +2.50, p=0.017`, `Hit 65.0%`, `80% Cov 75.0%`, `CSCV PBO 0.0%`) and `dfm` MSE `14,889.3` (`RMSE 122.0k`, `MAE 96.0k`, `DM +1.74, p=0.089`, `Hit 70.0%`, `80% Cov 85.0%`, `CSCV PBO 2.9%`).

##### 5. Expected Visual Outputs & PM Decision Framework
- **Reference Snapshot (`2026-12-02`, Target `2026-11-01`, Release `2026-12-04`)**: Post-COVID `ensemble` prints `+158.6k` (`80% CI [+5.5k, +319.1k]`) vs 10Y `ensemble` `+64.0k` (`80% CI [-121.0k, +482.3k]`), `Reflationary` regime (`V/U 1.06`, `Real Wage +0.074%`), ref-week `ICSA 202.0k` (`4W avg 197.5k`), `Philly Fed +6.30`, `10Y BE 2.15%`.
- **PM Takeaway**: Compare the `post_covid` interval against the `full_10y` interval before sizing event risk; 2020 COVID outliers widen 10-year empirical quantiles by roughly `2x`. When `whisper_delta` diverges sharply from sell-side consensus and `CSCV PBO` stays low on the active regime window, stage front-end SOFR or USD curve steepener expressions ahead of the 8:30 AM ET release.

##### 6. Degraded State Handling
- If FRED endpoints are unreachable and `data/cache/macro/fred_*.parquet` has fewer than 16 monthly observations, `/nfp-nowcast` renders `DataStatus.UNAVAILABLE` via `dbc.Alert` without generating synthetic payroll series. Verify outbound HTTPS access to `fred.stlouisfed.org` or refresh cached Parquet files under `data/cache/macro/`.

---

### 2. Market Microstructure, Flows & Positioning Evidence

---

#### Workflow 2.1: CFTC COT Speculative Positioning Extreme Squeeze Scanner

> [!NOTE]
> **PM Objective / Question**: *"Which FX pairs, bond futures, and commodities have reached extreme 3-year percentile non-commercial net positioning ($|Z| \ge 2.0$), creating asymmetric short-squeeze or liquidation reversal opportunities?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| COT FX | JPY Non-Commercial Net Contracts | `COT_JPY` | `IMM JPY Net` | `cot_cache`, `macro_data` |
| COT FX | EUR Non-Commercial Net Contracts | `COT_EUR` | `IMM EUR Net` | `cot_cache`, `macro_data` |
| COT Rates | US 10Y Treasury Net Contracts | `COT_TY` | `IMM TY Net` | `cot_cache`, `macro_data` |
| COT Commodities | Gold Non-Commercial Net Contracts | `COT_GC` | `IMM GC Net` | `cot_cache`, `macro_data` |

##### 2. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **COT Positioning** (`/positioning`).
2. Set **Asset Category** $\rightarrow$ `G10 Currencies`, **Lookback Window** $\rightarrow$ `3 Years`.
3. Review the **Speculative Crowding Table**:
   - Column: Net Position ($ contracts)
   - Column: 3Y Percentile Rank ($0\% - 100\%$)
   - Column: $Z$-Score ($\frac{P_t - \mu_{3Y}}{\sigma_{3Y}}$)
4. Filter for assets with $Z \le -2.0$ (extreme short crowding) or $Z \ge +2.0$ (extreme long crowding).
5. Cross-reference with **Signal Radar** (`/signal-radar`) to verify if technical momentum is turning against the crowded position.

---

#### Workflow 2.2: Asian Market Microstructure & Flow Spikes (Korea KOSPI / USD-KRW, China Flows)

> [!NOTE]
> **PM Objective / Question**: *"How do institutional foreign investor net flow surges in Korea equities (KOSPI) and China Northbound Stock Connect predict directional 5-day and 20-day moves in USD/KRW and USD/CNH?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Equities | Korea KOSPI Benchmark Index | `KOSPI` | `KOSPI Index` | `daily_prices` |
| FX Spot | USD/KRW Spot Exchange Rate | `USDKRW` | `USDKRW Curncy` | `daily_prices` |
| FX Outright | KRW 1-Month NDF Outright | `KWN+1M` | `KWN+1M Curncy` | `daily_prices` |
| Rates IRS | Korea 10Y IRS Benchmark | `KTB10Y` | `KWSW10 Curncy` | `daily_prices` |
| Equities China | CSI 300 Index | `000300` | `000300 Index` | `daily_prices` |

##### 2. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Korea Market Flows** (`/korea-flows`).
2. Review the **Live Snapshot Ribbon**: KOSPI, USD/KRW Spot, KTB 10Y Swap, KOSDAQ, KRW 1M NDF Outright.
3. In **Section 6: Volume Spike & Directional Microstructure Engine**, check for $Z_{\text{Vol}} > 2.0$ spikes on KOSPI equity volume.
4. Review the **Forward 5-Day USD/KRW Scatter Plot**: Large foreign equity inflows ($+Z$) historically coincide with strong spot USD/KRW downside (KRW strengthening).
5. Navigate to **CFETS Model** (`/cfets`) to inspect PBOC daily fixing deviations and Northbound equity flow momentum.

---

#### Workflow 2.3: Commodity Supply-Demand & CTA Trend Momentum Tracker

> [!NOTE]
> **PM Objective / Question**: *"Where are systematic trend followers (CTAs) positioned in Brent Crude, WTI, Gold, and Copper, and where are the liquidation stop-loss price thresholds?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Commodity Monitor** (`/commodity`).
2. Select Commodity $\rightarrow$ `Brent Crude` / `Gold`.
3. Inspect the term structure curve (Backwardation vs Contango) across front 12 contracts.
4. Navigate to **CTA Trend Analysis** (`/cta`), select `Crude Oil`, and review the **CTA Positioning Beta Gauge** ($-100\%$ Max Short to $+100\%$ Max Long) and estimated trigger levels for trend-reversal selling.

---

#### Workflow 2.4: Multi-Year Seasonal Pattern & Calendar Anomaly Scanner

> [!NOTE]
> **PM Objective / Question**: *"What are the recurring calendar anomalies (e.g. USD January seasonality, Equity September drawdowns, Gold Q4 rally) across global macro assets over 10-year sample windows?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Seasonality Scanner** (`/seasonality`).
2. Select **Asset** $\rightarrow$ `SPX Index` or `DXY Index`.
3. Set **Lookback Period** $\rightarrow$ `10 Years` and **Aggregation** $\rightarrow$ `Monthly Return Heatmap`.
4. Review the **Monthly Win Rate & Median Return Table** and the **Day-of-Year Normalized Path Overlay**.

---

### 3. Quantitative Sourcing, Scanning & Signal Generation

---

#### Workflow 3.1: Multi-Asset DeMark Sequential / Combo Trend Exhaustion

> [!NOTE]
> **PM Objective / Question**: *"Which G10 FX pairs, sovereign bond yields, and cross-asset benchmarks have completed TD Setup 9 or TD Countdown 13 exhaustion signals, signaling imminent trend exhaustion and mean-reversion opportunities on daily or weekly charts?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| FX G10 | Major G10 Pairs (USD/JPY, EUR/USD, etc.) | `USDJPY`, `EURUSD` | `USDJPY Curncy`, `EURUSD Curncy` | `daily_prices` |
| Commodities | Gold Spot | `XAUUSD` | `XAUUSD Curncy` | `daily_prices` |
| Equities | S&P 500 Index | `SPX` | `SPX Index` | `daily_prices` |
| Rates | US 10-Year Benchmark Yield | `US10Y` | `USGG10YR Index` | `daily_prices` |
| Commodities | WTI Crude Oil Front Month | `CL1` | `CL1 Comdty` | `daily_prices` |

##### 2. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **DeMark Exhaustion Indicators** (`/demark`).
2. Select **Timeframe** (`id='demark-timeframe'`) $\rightarrow$ `Daily` or `Weekly` (automatic weekly resampling via DAO).
3. Review the **Multi-Asset DeMark Exhaustion Summary Table**:
   - Monitored assets include: `USDJPY`, `EURUSD`, `GBPUSD`, `AUDUSD`, `USDCAD`, `USDCHF`, `NZDUSD`, `EURGBP`, `EURJPY`, plus Macro Benchmarks `XAUUSD` (Gold), `SPX Index` (S&P 500), `USGG10YR Index` (10Y Yield), and `CL1 Comdty` (WTI Crude Oil).
   - Displays Setup Status (`Setup 9 Completed` / `In Progress`), Countdown Status (`Countdown 13 Completed` / count), `TD Stop Loss`, and `TD Risk` levels.
   - **Zero-Mock Enforcement**: Initial load queries live market history directly from `UnifiedDAO`; if data is offline, signals `DataStatus.UNAVAILABLE` with an actionable alert rather than synthesizing pseudo-random walk data.
4. Click on an alert asset (e.g. `USDJPY` reaching Bearish Countdown 13 at 161.80):
   - Inspect the interactive candlestick chart with numbered DeMark annotations (1–9 Setup, 1–13 Countdown).
   - Note the **TD Stop Loss Level** (calculated off the highest high of the Countdown phase).
5. Cross-examine with **CFTC COT Positioning** (`/cftc`): Verify if the DeMark 13 coincides with extreme speculative long positioning (Workflow 2.1).
6. If confirmed, stage a mean-reversion trade in **Trade Scanner** (`/trade-scanner`).

--- | :--- | :--- | :--- | :--- |
| FX G10 | Major G10 Pairs (USD/JPY, EUR/USD, etc.) | `USDJPY`, `EURUSD` | `USDJPY Curncy`, `EURUSD Curncy` | `daily_prices` |
| Commodities | Gold Spot | `XAUUSD` | `XAUUSD Curncy` | `daily_prices` |
| Equities | S&P 500 Index | `SPX` | `SPX Index` | `daily_prices` |
| Rates | US 10-Year Benchmark Yield | `US10Y` | `USGG10YR Index` | `daily_prices` |
| Commodities | WTI Crude Oil Front Month | `CL1` | `CL1 Comdty` | `daily_prices` |

##### 2. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **DeMark Exhaustion Indicators** (`/demark`).
2. Select **Timeframe** (`id='demark-timeframe'`) $\rightarrow$ `Daily` or `Weekly` (automatic weekly resampling via DAO).
3. Review the **Multi-Asset DeMark Exhaustion Summary Table**:
   - Monitored assets include: `USDJPY`, `EURUSD`, `GBPUSD`, `AUDUSD`, `USDCAD`, `USDCHF`, `NZDUSD`, `EURGBP`, `EURJPY`, plus Macro Benchmarks `XAUUSD` (Gold), `SPX Index` (S&P 500), `USGG10YR Index` (10Y Yield), and `CL1 Comdty` (WTI Crude Oil).
   - Displays Setup Status (`Setup 9 Completed` / `In Progress`), Countdown Status (`Countdown 13 Completed` / count), `TD Stop Loss`, and `TD Risk` levels.
   - **Zero-Mock Enforcement**: Initial load queries live market history directly from `UnifiedDAO`; if data is offline, signals `DataStatus.UNAVAILABLE` with an actionable alert rather than synthesizing pseudo-random walk data.
4. Click on an alert asset (e.g. `USDJPY` reaching Bearish Countdown 13 at 161.80):
   - Inspect the interactive candlestick chart with numbered DeMark annotations (1–9 Setup, 1–13 Countdown).
   - Note the **TD Stop Loss Level** (calculated off the highest high of the Countdown phase).
5. Cross-examine with **CFTC COT Positioning** (`/cftc`): Verify if the DeMark 13 coincides with extreme speculative long positioning (Workflow 2.1).
6. If confirmed, stage a mean-reversion trade in **Trade Scanner** (`/trade-scanner`).

---

#### Workflow 3.2: FX Carry & Valuation Mispricing Scanner

> [!NOTE]
> **PM Objective / Question**: *"Which currency pairs provide the highest Sharpe carry yield adjusted for implied volatility, real interest rate differentials, and terms of trade?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **FX Carry Model** (`/fx-carry`).
2. Select Universe $\rightarrow$ `G10 + EM Major Pairs`.
3. Inspect the **Risk-Adjusted Carry Scatter Plot**:
   - X-Axis: 3M Implied Volatility ($\sigma_{\text{implied}}$)
   - Y-Axis: 3M Annualized Carry Yield ($\text{Interest Rate Differential}$)
   - Size/Color: Real Rate Gap ($\text{Real Rate}_{\text{base}} - \text{Real Rate}_{\text{quote}}$)
4. Navigate to **FX Trade Scanner** (`/trade-scanner`) to generate multi-pair optimal carry baskets with minimum correlation.

---

#### Workflow 3.3: Trade Idea Funnel & Multi-Factor Scoring

> [!NOTE]
> **PM Objective / Question**: *"How can we synthesize fundamental macro scores, positioning extremes, technical signals, and pricing attractiveness into ranked, high-conviction trade expressions?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Macro Scoring** (`/macro-scoring`) to generate multi-factor fundamental country scores (Growth, Inflation, Policy, External Balance).
2. Navigate to **Trade Idea Funnel** (`/funnel`).
3. Set scoring weights: Fundamental Macro ($40\%$), Technical Momentum ($20\%$), Positioning Squeeze ($20\%$), Carry/Valuation ($20\%$).
4. Click **Rank Ideas**: Inspect the top 5 long and top 5 short trade ideas.
5. Click **Send to Trade Expression** to transfer top ideas into QuantLib structuring.

---

### 4. Structuring, Pricing & Volatility Surfaces

---

#### Workflow 4.1: FX Exotic Barrier & Double No-Touch (DNT) Range Pricing

> [!NOTE]
> **PM Objective / Question**: *"How to structure, price, and hedge an exotic Double No-Touch (DNT) or Knock-Out barrier option on USD/CNH or EUR/USD using full Vanna-Volga calibrated surfaces and QuantLib AnalyticDoubleBarrierEngine?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| FX Spot | USD/CNH Spot | `USDCNH` | `USDCNH Curncy` | `daily_prices` |
| FX Vol Surface | USD/CNH Vol Surface Smile | `USDCNH_VOL` | `vol_surfaces` | `vol_surfaces` |
| Discount Curves | USD SOFR & CNH Curves | `SOFR / CNH` | `curve_objects` | `ir_curves` |

##### 2. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **QuantLib Pricer** (`/quantlib`) $\rightarrow$ **Options Pricer** sub-tab.
2. Under **Option Type** (`id='ql-opt-type'`), select from:
   - `Double No-Touch (DNT)` (`value='dnt'`)
   - `Up & Out Call` (`value='uo_call'`)
   - `Down & Out Put` (`value='do_put'`)
   - Standard `Call` or `Put`
3. Configure Parameters:
   - Underlying: Select Currency or Pair (supported curves include `USD`, `EUR`, `GBP`, `JPY`, `KRW`, `CNH`)
   - Spot: Reference spot price (e.g. `7.1550` for USD/CNH)
   - Lower Barrier ($L$) (`id='ql-opt-lower-barrier'`): e.g. `7.0500`
   - Upper Barrier ($U$) (`id='ql-opt-upper-barrier'`): e.g. `7.2600`
   - Tenor: `3M` ($0.25$ years)
   - Notional ($) (`id='ql-opt-notional'`): `$10,000,000`
4. Click **⚡ Price Option** (`id='ql-opt-run-btn'`).
5. Review the quantitative pricing output:
   - Fair Premium (%) & Notional USD Value ($)
   - Analytical Greeks via finite-difference bumps: Delta ($\Delta$), Gamma ($\Gamma$), Vega ($\mathcal{V}$), Theta ($\Theta$)
   - Interactive Spot Sweep Payoff & NPV profile between $L$ and $U$
6. (Continuous Monitoring in FX Vol): In **FX Volatility** (`/fxvol`), exotic DNT structures are evaluated via continuous QuantLib barrier engines (`price_dnt_option`) rather than terminal-only approximations.

##### 3. Quantitative Formulation
$$\text{DNT Price} = \frac{\text{DoubleKnockOutCall}(K_1) - \text{DoubleKnockOutCall}(K_2)}{\epsilon}$$
where $K_1 = 0.5 \times L, K_2 = K_1 + 0.0001$, solved via QuantLib's `AnalyticDoubleBarrierEngine`.

---

#### Workflow 4.2: Multi-Currency Yield Curve Bootstrapping & OIS/IRS Swap Valuation

> [!NOTE]
> **PM Objective / Question**: *"How to bootstrap multi-tenor discount and projection curves for USD SOFR, EUR ESTR, GBP SONIA, and JPY TONA, and compute DV01, par swap rates, and mark-to-market valuations?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Curve Hub** (`/curve-hub`).
2. Select **Currency** $\rightarrow$ `USD`, **Curve Family** $\rightarrow$ `SOFR_OIS`.
3. Inspect the bootstrapped Zero-Coupon Curve, Forward Rate Curve, and Discount Factor Curve.
4. Navigate to **Rates Analytics** (`/rates`), select **Vanilla IRS** sub-tab (`tab-irs`).
5. Configure swap parameters:
   - Currency: `USD`, `EUR`, `GBP`, `JPY`
   - Fixed Rate: e.g. `4.25%`, Tenor: `10Y`, Notional: `$50,000,000`
   - Direction (`id='irs-pay-receive'`): Select `Pay Fixed (Payer)` or `Receive Fixed (Receiver)`
6. Click **Price Swap**:
   - Inspect PV ($), Net DV01 ($/\text{bp}$), and Par Swap Rate.
   - Payer/Receiver direction is passed directly into `SwapPricer.price_vanilla_swap(payer=...)`.
   - **Discounted Annuity DV01**: Calculated via ISDA semi-annual discounted annuity formula:
     $$\text{DV01} = \text{Notional} \times 10^{-4} \times \sum_{i=1}^{2M} \frac{0.5}{\left(1 + \frac{y}{2}\right)^i}$$
     ensuring exact precision matching Bloomberg SWPM and QuantLib benchmarks.


---

#### Workflow 4.3: Asian 1-Month NDF Outright vs Forward Point Arbitrage

> [!NOTE]
> **PM Objective / Question**: *"How to accurately price and evaluate Asian 1-Month Non-Deliverable Forward (NDF) outright rates (`KWN+1M`, `IRN+1M`, `IHN+1M`, `PPN+1M`, `MRN+1M`) against covered interest parity and onshore spot fixings?"*

##### 1. Canonical Symbology for Asian NDF Outrights
- **South Korean Won**: `KWN+1M Curncy` (~1,440+)
- **Indian Rupee**: `IRN+1M Curncy` (~83 - 87)
- **Indonesian Rupiah**: `IHN+1M Curncy` (~15,500 - 16,500)
- **Philippine Peso**: `PPN+1M Curncy` (~56 - 59)
- **Malaysian Ringgit**: `MRN+1M Curncy` (~4.40 - 4.80)

##### 2. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Trade Scanner** (`/trade-scanner`).
2. Select Universe $\rightarrow$ `asian_1m_ndfs`.
3. Inspect the **NDF Outright vs Covered Parity Table**:
   - Compare market outright quotes against theoretical $F = S \times \frac{DF_f}{DF_d}$.
   - Identify annualized basis discrepancies ($\text{bps}$).

---

#### Workflow 4.4: Systematic Delta-Hedging Simulation of Short 35-Delta Strangle (Daily Tokyo Fix vs 4-Hour Rebalancing)

> [!NOTE]
> **PM Objective / Question**: *"If I entered a short 35-delta strangle with 1-week expiry 1 week ago on USD/JPY, what is the realized PnL if I hedged delta daily at the Tokyo Fixing (BFIX 3:00 PM / 9:55 AM JST) vs if I hedged continuously every 4 hours?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| FX Spot | USD/JPY Spot Rate | `USDJPY` | `USDJPY Curncy` | `daily_prices`, `minute_prices` |
| FX Options | USD/JPY 1W 35D Call & Put | `USDJPY 1W 35D` | `vol_surfaces`, `daily_prices` | `vol_surfaces` |
| Fixings | Tokyo 3:00 PM BFIX / 9:55 AM Fix | `BFIX_TYO` | `bfix_prices` | `bfix_prices` |

##### 2. Input Parameters & Analytical Setup
- **Structure**: Short 35-Delta Strangle:
  - Short 1W 35-Delta OTM Call ($K_{\text{Call}}$)
  - Short 1W 35-Delta OTM Put ($K_{\text{Put}}$)
  - Initial Implied Volatility: $\sigma_{\text{ATM}, 1W} = 9.80\%$, $\text{RR}_{25} = -1.10\%$
  - Entry Date: 7 calendar days ago ($T - 7\text{ days}$)
  - Maturity: 1 Week ($T_0 + 7\text{ days}$)
  - Notional: `$10,000,000`
- **Hedging Schedule Comparison**:
  - **Strategy A (Daily Tokyo Fixing)**: Rebalance spot hedge once per day at Tokyo 3:00 PM BFIX cut (`cut='tokyo_3pm'`).
  - **Strategy B (4-Hour Intraday)**: Rebalance spot hedge every 4 hours around the clock (`freq='4h'`).
  - **Execution Slippage**: $0.5\text{ bps}$ per spot hedge rebalance trade.

##### 3. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Seasonality Scanner** (`/seasonality`).
2. In the **Universe Preset** dropdown, select `G10_FX` or `COMMODITIES`.
3. Set **Lookback Horizon (Years)** (`#seas-wb-years`) $\rightarrow$ slider extends up to `10 Years` (marks: 1Y, 3Y, 5Y, 10Y).
4. Set **Holding Period Window** $\rightarrow$ `10 Days` to `30 Days`.
5. Set **Minimum Historical Win Rate** $\rightarrow$ `75%`.
6. Click **⚡ Run Full-Universe Seasonality Scan** (`id='seas-wb-run-btn'`).
7. Inspect the **Top Seasonal Opportunities Blotter**:
   - Switch between **Active Signals** and **Upcoming Signals** sub-tabs.
   - Both `Long` and `Short` seasonal windows are scanned and evaluated without early loop termination.
   - Review Win Rate (%), Sharpe ratio, Average Return (%), and Max Drawdown (%).
8. Inspect the **Single-Asset Seasonality Deep-Dive** (`#seas-single-ticker`, `#seas-single-btn`):
   - Enter ticker (e.g. `AUDNZD Curncy`, `SPX Index`, `CL1 Comdty`).
   - Renders the **Day-of-Year (DOY) Normalized Path Overlay Chart** across historical years.
   - Renders the **Year $\times$ Month Return Heatmap** and **Monthly Win-Rate Table** (identifying structurally positive months vs negative months).
9. Navigate to **Strategy Backtester** (`/backtest`), select **📅 Seasonality Calendar Walk-Forward (Workflow 8.7)** in strategy options, and run systematic walk-forward execution.

##### 4. Quantitative Formulation
$$\text{Total Realized PnL} = \underbrace{\Pi_{\text{premium}}}_{\text{Initial Premium Collected}} - \underbrace{\Pi_T(S_T)}_{\text{Option Payoff at Expiry}} + \underbrace{\sum_{k=0}^{M-1} \Delta_{t_k} (S_{t_{k+1}} - S_{t_k})}_{\text{Realized Spot Hedge PnL}} - \underbrace{\sum_{k=0}^{M-1} c \cdot |\Delta_{t_{k+1}} - \Delta_{t_k}| \cdot S_{t_k}}_{\text{Cumulative Transaction Costs}}$$
where $\Delta_{t_k} = -\left( \frac{\partial C(S_{t_k})}{\partial S} + \frac{\partial P(S_{t_k})}{\partial S} \right)$ evaluated at time $t_k$.

##### 5. Expected Visual Outputs & PM Decision Framework
- **Hedging Frequency Trade-Off Matrix**:
  - Daily Tokyo Fix: Lower transaction costs, higher gamma tracking error (larger PnL variance if spot jumps between fixings).
  - 4-Hour Intraday: Tighter gamma replication, higher transaction cost drag.
- **PM Takeaway**: If realized intraday volatility is lower than implied vol ($RV < IV$), 4-hour hedging captures more theta with minimal gamma drag. If spot experiences large overnight gap moves (e.g. US CPI release), daily fixing hedging can suffer large unhedged gap losses.

---

#### Workflow 4.5: Global Cross-Currency Basis (FX Swap/NDF Implied Rate vs IRS) Term Structure & Arbitrage (Spot 3M vs 3x6M vs 6x9M vs 9x12M) — Focus: Korea Short-End

> [!NOTE]
> **PM Objective / Question**: *"How do we calculate, monitor, and trade the generalized Cross-Currency Basis ($\text{CRS} - \text{IRS}$ / FX Swap Implied Basis) across global markets by comparing onshore IRS forward rates against FX swap / NDF implied interest rates across consecutive forward quarters ($0\times 3\text{M}$, $3\times 6\text{M}$, $6\times 9\text{M}$, $9\times 12\text{M}$), implemented primarily for Korea (USD/KRW vs KRW IRS) and extensible to APAC/G10 peers (USD/JPY vs TONA, USD/EUR vs ESTR, USD/TWD vs TAIBOR, USD/INR vs MIBOR)?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro & Institutional Context**:
  - The cross-currency basis is a universal structural monitor and macro trading strategy across global fixed income and foreign exchange markets. It arises from deviations from Covered Interest Parity (CIP), governed by regulatory balance sheet constraints (e.g. Basel III leverage ratios, liquidity coverage ratios), cross-border structural hedging demands, and central bank monetary divergence.
  - While applicable across G10 (EUR, JPY) and EM/APAC (TWD, INR), the **Korean short end represents the archetype and primary implementation testbed** due to the pronounced structural bifurcation between the onshore rate market (KRW IRS based on CD 91D) and the offshore/FX swap market (USD/KRW FX Swaps & NDFs / Cross-Currency Swaps CRS).
  - Through Covered Interest Parity (CIP), the forward exchange rate or FX forward points determine the **Generalized FX Implied Rate**:
    $$R_{\text{FX\_implied}} \approx \frac{F - S}{S} \times \frac{\text{Basis}}{\tau} + R_{\text{USD}}$$
  - The **Cross-Currency Basis (FX Implied Basis / CRS-IRS Basis)** represents the structural deviation between the FX swap implied funding yield and onshore IRS yields:
    $$\text{Basis}_{t_1 \times t_2} = R_{\text{FX\_implied}}(t_1, t_2) - R_{\text{IRS\_fwd}}(t_1, t_2)$$
    *(Conventionally expressed as $\text{CRS} - \text{IRS}$, where a negative basis indicates a structural USD scarcity / domestic funding discount relative to onshore rates).*
  - Evaluating this basis across **consecutive forward 3-month buckets** ($0\times 3\text{M}$, $3\times 6\text{M}$, $6\times 9\text{M}$, $9\times 12\text{M}$) enables macro and balance-sheet RV desks to:
    1. **Universal Funding Liquidity vs Credit Monitor**: A sharp blowout in spot $0\times 3\text{M}$ basis with flat forward basis points to transient USD funding stress in the domestic interbank/corporate sector (e.g. Korean shipbuilders/insurers, Japanese life insurers, or Taiwanese tech exporters).
    2. **Exploit CIP Arbitrage Discrepancies**: Borrow domestic currency onshore via IRS / repo, convert to USD spot, invest in US SOFR / Treasury bills, and sell USD forward via FX swap / NDF to capture dislocations when the implied FX rate deviates significantly from onshore rates.
    3. **Term Structure Curve Positioning (Forward Basis Steepener / Flattener)**: Forward quarters ($6\times 9\text{M}$, $9\times 12\text{M}$) isolate expected future changes in monetary policy divergence (Fed vs local Central Bank: BOK, BOJ, ECB) and structural institutional hedging flows without prompt cash liquidity noise.

##### 2. Target Assets & Canonical Symbology (Live Bloomberg Verified via DAO)

> [!IMPORTANT]
> All canonical tickers, Bloomberg security names, field descriptions, and quote units below have been **verified against live Bloomberg via the DAO provider bridge** (`xbbg / blp.bdp` via `src/data/access/providers/bloomberg.py`).

###### Global Cross-Currency Universe Overview
| Market / Currency | FX Spot Ticker & Name | Forward / NDF Points & Outrights | Benchmark Swap Curves (Onshore & Offshore) | Benchmark Cash Fixing Rate | USD Collateral / Discount Curve |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Korea (KRW) [Primary]** | `USDKRW Curncy`<br>*(US DOLLAR/SOUTH KOREAN WON)* | **Outrights**: `KWN+1M`, `KWN+3M`, `KWN+6M`, `KWN+12M Curncy`<br>**Points**: `KWN1M`, `KWN3M`, `KWN6M`, `KWN12M Curncy` | **Offshore NDIRS**: `KWSWNIF` (6M), `KWSWNII` (9M), `KWSWNI1` (1Y), `KWSWNI2` (2Y), `KWSWNI5` (5Y)<br>**Onshore IRS**: `KWSWOF` (6M), `KWSWOI` (9M), `KWSWO1` (1Y), `KWSWO2` (2Y), `KWSWO5` (5Y) | `KWCDC Index` / `KWCDC Curncy`<br>*(KRW CD 91D Fixing)* | `SOFRRATE Index`<br>`USOSFR1 Curncy`<br>`USOSFR2 Curncy` |
| **Japan (JPY)** | `USDJPY Curncy`<br>*(US DOLLAR/JAPANESE YEN)* | **Fwds/Points**: `JPY1M`, `JPY3M`, `JPY6M`, `JPY12M Curncy`<br>*(JAPANESE YEN Forward Points)* | **OIS Swaps**: `JYSO1 Curncy` (1Y), `JYSO2 Curncy` (2Y), `JYSO5 Curncy` (5Y)<br>*(JPY SWAP OIS)* | `MUTSCALM Index`<br>*(Unsecured ON Call Estimate BOJ - TONA)* | `SOFRRATE Index`<br>`USOSFR1 Curncy` |
| **Eurozone (EUR)** | `EURUSD Curncy`<br>*(EURO/US DOLLAR)* | **Fwds/Points**: `EUR1M`, `EUR3M`, `EUR6M`, `EUR12M Curncy`<br>*(EURO Forward Points)* | **EUR IRS Swaps**: `EUSA1 Curncy` (1Y), `EUSA2 Curncy` (2Y), `EUSA5 Curncy` (5Y)<br>*(EUR SWAP ANN VS 6M)* | `ESTRON Index` *(€STR)*<br>`EUR003M Index` *(Euribor 3M)* | `SOFRRATE Index`<br>`USOSFR1 Curncy` |
| **Taiwan (TWD)** | `USDTWD Curncy`<br>*(US DOLLAR/TAIWAN DOLLAR)* | **NDF Outrights**: `NTN+1M`, `NTN+3M`, `NTN+6M`, `NTN+12M Curncy`<br>*(TWD NDF OUTRIGHT)* | **TWD IRS**: Bootstrapped from TAIBOR forwards | `TAIBOR3M Index`<br>*(TAIBOR Fixing Rates 3M)* | `SOFRRATE Index`<br>`USOSFR1 Curncy` |

###### Korea Detailed Canonical Symbology (Live Bloomberg Field Audit)
| Asset Class | Instrument Description | Bloomberg Ticker | Bloomberg Security Name (`NAME`) | Quote Units | DAO Table / Storage |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FX Spot | USD/KRW Spot Exchange Rate | `USDKRW Curncy` | `USD-KRW X-RATE` | KRW per USD | `market.daily_prices` |
| FX NDF Outrights | USD/KRW 1M NDF Outright | `KWN+1M Curncy` | `KRW NDF OUTRIGHT 1 MO` | KRW per USD | `market.daily_prices` |
| FX NDF Outrights | USD/KRW 2M NDF Outright | `KWN+2M Curncy` | `KRW NDF OUTRIGHT 2 MO` | KRW per USD | `market.daily_prices` |
| FX NDF Outrights | USD/KRW 3M NDF Outright | `KWN+3M Curncy` | `KRW NDF OUTRIGHT 3 MO` | KRW per USD | `market.daily_prices` |
| FX NDF Outrights | USD/KRW 6M NDF Outright | `KWN+6M Curncy` | `KRW NDF OUTRIGHT 6 MO` | KRW per USD | `market.daily_prices` |
| FX NDF Outrights | USD/KRW 9M NDF Outright | `KWN+9M Curncy` | `KRW NDF OUTRIGHT 9 MO` | KRW per USD | `market.daily_prices` |
| FX NDF Outrights | USD/KRW 12M NDF Outright | `KWN+12M Curncy` | `KRW NDF OUTRIGHT 12 MO` | KRW per USD | `market.daily_prices` |
| FX NDF Points | USD/KRW 1M Forward Points | `KWN1M Curncy` | `KRW NDF POINTS 1 MO` | Forward Points (Won) | `market.daily_prices` |
| FX NDF Points | USD/KRW 3M Forward Points | `KWN3M Curncy` | `KRW NDF POINTS 3 MO` | Forward Points (Won) | `market.daily_prices` |
| FX NDF Points | USD/KRW 6M Forward Points | `KWN6M Curncy` | `KRW NDF POINTS 6 MO` | Forward Points (Won) | `market.daily_prices` |
| FX NDF Points | USD/KRW 12M Forward Points | `KWN12M Curncy` | `KRW NDF POINTS 12 MO` | Forward Points (Won) | `market.daily_prices` |
| Rates Cash Fixing | Korea 91-Day CD Fixing | `KWCDC Index` / `Curncy` | `KRW CD 3 MO` | Annual Yield (%) | `market.daily_prices` |
| Offshore NDIRS | KRW 6M Non-Deliverable IRS | `KWSWNIF Curncy` | `KRW NDIRS Q (V 91D) 6M` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Offshore NDIRS | KRW 9M Non-Deliverable IRS | `KWSWNII Curncy` | `KRW NDIRS Q (V 91D) 9M` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Offshore NDIRS | KRW 1Y Non-Deliverable IRS | `KWSWNI1 Curncy` | `KRW NDIRS Q (V 91D) 1Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Offshore NDIRS | KRW 2Y Non-Deliverable IRS | `KWSWNI2 Curncy` | `KRW NDIRS Q (V 91D) 2Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Offshore NDIRS | KRW 3Y Non-Deliverable IRS | `KWSWNI3 Curncy` | `KRW NDIRS Q (V 91D) 3Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Offshore NDIRS | KRW 5Y Non-Deliverable IRS | `KWSWNI5 Curncy` | `KRW NDIRS Q (V 91D) 5Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Offshore NDIRS | KRW 10Y Non-Deliverable IRS | `KWSWNI10 Curncy` | `KRW NDIRS Q (V 91D) 10Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Onshore Deliverable IRS | KRW 6M Onshore IRS | `KWSWOF Curncy` | `KRW ON SWAP Q (V 91D) 6M` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Onshore Deliverable IRS | KRW 9M Onshore IRS | `KWSWOI Curncy` | `KRW ON SWAP Q (V 91D) 9M` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Onshore Deliverable IRS | KRW 1Y Onshore IRS | `KWSWO1 Curncy` | `KRW ON SWAP Q (V 91D) 1Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Onshore Deliverable IRS | KRW 2Y Onshore IRS | `KWSWO2 Curncy` | `KRW ON SWAP Q (V 91D) 2Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Onshore Deliverable IRS | KRW 3Y Onshore IRS | `KWSWO3 Curncy` | `KRW ON SWAP Q (V 91D) 3Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Onshore Deliverable IRS | KRW 5Y Onshore IRS | `KWSWO5 Curncy` | `KRW ON SWAP Q (V 91D) 5Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| Onshore Deliverable IRS | KRW 10Y Onshore IRS | `KWSWO10 Curncy` | `KRW ON SWAP Q (V 91D) 10Y` | Par Rate (% Act/365) | `rates.curves`, `daily_prices` |
| US Cash Rate | US Secured Overnight Financing Rate | `SOFRRATE Index` | `United States SOFR Secured Ove` | Annual Rate (%) | `rates.ois.history` |
| US OIS Par Swap | US SOFR OIS 1Y Par Swap | `USOSFR1 Curncy` | `USD OIS ANN VS SOFR 1Y` | Par Rate (% Act/360) | `rates.ois.history` |
| US OIS Par Swap | US SOFR OIS 2Y Par Swap | `USOSFR2 Curncy` | `USD OIS ANN VS SOFR 2Y` | Par Rate (% Act/360) | `rates.ois.history` |
| US OIS Par Swap | US SOFR OIS 5Y Par Swap | `USOSFR5 Curncy` | `USD OIS ANN VS SOFR 5Y` | Par Rate (% Act/360) | `rates.ois.history` |
| US Reference Rate | ICE LIBOR USD 3 Month | `US0003M Index` | `ICE LIBOR USD 3 Month` | Annual Rate (%) | `market.daily_prices` |

##### 3. Input Parameters & Analytical Setup
- **Market Selection**: Currency / Economy Selector (`KRW (Korea) [Default]`, `JPY (Japan)`, `EUR (Eurozone)`, `TWD (Taiwan)`).
- **Forward Tenor Horizon (4 Consecutive 3-Month Segments)**:
  - Bucket 1: Spot 3-Month ($0\times 3\text{M}$, Day 0 to 91)
  - Bucket 2: 3-Month Forward 3-Month ($3\times 6\text{M}$, Day 91 to 182)
  - Bucket 3: 6-Month Forward 3-Month ($6\times 9\text{M}$, Day 182 to 273)
  - Bucket 4: 9-Month Forward 3-Month ($9\times 12\text{M}$, Day 273 to 365)
- **Quantitative Engine & Rate Derivation**:
  1. **Onshore Forward IRS Rates ($F^{\text{IRS}}$)**:
     Bootstrapped from local IRS curve zero rates ($P_{\text{IRS}}(0, t)$):
     $$F^{\text{IRS}}(t_1, t_2) = \frac{1}{\tau_{\text{loc}}(t_1, t_2)} \left( \frac{P_{\text{IRS}}(0, t_1)}{P_{\text{IRS}}(0, t_2)} - 1 \right)$$
     using local money market conventions (`Act/365` for KRW, `Act/360` for EUR/USD, `Act/365F` for JPY).
  2. **Cumulative FX Implied Rates ($R_{\text{FX\_implied}}(0, T)$)**:
     From covered interest parity with USD SOFR/OIS zero rates ($R_{\text{USD}}(0, T)$):
     $$1 + R_{\text{FX\_implied}}(0, T) \times \frac{T}{\text{DayCount}_{\text{loc}}} = \frac{F_{\text{USD/CCY}}(T)}{S_{\text{USD/CCY}}} \times \left( 1 + R_{\text{USD}}(0, T) \times \frac{T}{360} \right)$$
     $$P_{\text{FX\_implied}}(0, T) = \frac{1}{1 + R_{\text{FX\_implied}}(0, T) \times \frac{T}{\text{DayCount}_{\text{loc}}}}$$
  3. **Forward-Forward FX Implied Rates ($F^{\text{FX\_implied}}$)**:
     Decomposed into forward quarters from the implied discount factors:
     $$F^{\text{FX\_implied}}(t_1, t_2) = \frac{1}{\tau(t_1, t_2)} \left( \frac{P_{\text{FX\_implied}}(0, t_1)}{P_{\text{FX\_implied}}(0, t_2)} - 1 \right)$$
  4. **Implied Cross-Currency Basis Term Structure**:
     $$\text{CCY\_Basis}_{i\times j} = F^{\text{FX\_implied}}(t_i, t_j) - F^{\text{IRS}}(t_i, t_j) \quad \text{for } (i, j) \in \{(0, 3\text{M}), (3\text{M}, 6\text{M}), (6\text{M}, 9\text{M}), (9\text{M}, 12\text{M})\}$$
     *(Reported in basis points: $1\text{ bp} = 0.01\%$).*
- **Term Structure Analytics**:
  - **Forward Basis Slope**: $\Delta\text{Slope}_{\text{Fwd}} = \text{CCY\_Basis}_{9\times 12\text{M}} - \text{CCY\_Basis}_{0\times 3\text{M}}$.
  - **Quarterly Butterfly Curvature**: $2 \times \text{CCY\_Basis}_{3\times 6\text{M}} - (\text{CCY\_Basis}_{0\times 3\text{M}} + \text{CCY\_Basis}_{6\times 9\text{M}})$.

##### 4. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Curve Hub** (`/curve-hub`):
   - Set **Currency** $\rightarrow$ `KRW` (or `JPY`, `EUR`), select **Primary Curve** $\rightarrow$ `KRW_CD91_IRS` and **Collateral / Discount Curve** $\rightarrow$ `USD_SOFR`.
   - Inspect the bootstrapped IRS zero rates and forward curve profiles.
2. Navigate to **Rates RV Scanner** (`/rates-rv`):
   - Locate the dedicated **Cross-Currency Basis & FX Implied Curve ($0\times 3\text{M}\dots 9\times 12\text{M}$)** section.
   - Select **Currency Pair** (`id='rrv-xccy-pair'`): `USDKRW` (default), `USDJPY`, `EURUSD`, `USDTWD`, or `USDINR`.
   - Click **🚀 Compute XCCY Basis Matrix** (`id='rrv-xccy-btn'`).
   - Review the **Cross-Currency Forward Basis Matrix Table** (`id='rrv-xccy-table'`):
     - Segment 1: Spot 3M ($0\times 3\text{M}$, Days 0–91)
     - Segment 2: 3M Forward 3M ($3\times 6\text{M}$, Days 91–182)
     - Segment 3: 6M Forward 3M ($6\times 9\text{M}$, Days 182–273)
     - Segment 4: 9M Forward 3M ($9\times 12\text{M}$, Days 273–365)
     - Displays `Forward IRS (%)`, `FX Implied Rate (%)`, `USD Fwd Rate (%)`, `Implied Basis (bps)`, and `60D Historical Z-Score`.
   - Inspect Visual Charts:
     - **Forward Curve Overlay Chart** (`id='rrv-xccy-curve-chart'`): Overlays Forward IRS vs FX Implied Curve across the 4 quarters.
     - **4-Bar Basis Spectrum Chart** (`id='rrv-xccy-spectrum-chart'`): Displays basis magnitude per forward quarter with color coding.
   - Review Summary Metrics:
     - **Forward Basis Slope**: $\Delta\text{Slope}_{\text{Fwd}} = \text{Basis}_{9\times 12\text{M}} - \text{Basis}_{0\times 3\text{M}}$ (bps)
     - **Quarterly Butterfly Curvature**: $2 \times \text{Basis}_{3\times 6\text{M}} - (\text{Basis}_{0\times 3\text{M}} + \text{Basis}_{6\times 9\text{M}})$ (bps)
3. Analyze USD Liquidity & Inflow Pressures in **Korea Market Flows** (`/korea-flows`) / Cross-Asset Views:
   - Cross-examine foreign flow z-scores and forward points momentum to verify if basis dislocation is flow-driven or policy-driven.
4. Execute Valuation & Risk Hedge in **Rates Analytics** (`/rates`):
   - Construct a forward-starting Cross-Currency Basis Trade:
     - **Forward Basis Payer (Widen Basis)**: Pay Forward FX Swap Implied Rate (Lend USD / Borrow local CCY via FX swap) + Receive Forward IRS.
     - **Forward Basis Receiver (Narrow Basis)**: Receive Forward FX Swap Implied Rate (Borrow USD / Lend local CCY via FX swap) + Pay Forward IRS.
   - Verify DV01 and FX Delta ($) across the forward buckets to ensure delta-neutrality.

##### 5. Expected Visual Outputs & PM Decision Framework
- **Plotly Visuals**:
  - **Comparative Term Structure Line Chart**: Overlays Forward KRW IRS Curve vs Forward FX Implied KRW Curve across $0\times 3\text{M}$, $3\times 6\text{M}$, $6\times 9\text{M}$, and $9\times 12\text{M}$.
  - **4-Bar Implied Cross-Currency Basis Spectrum**: Displays the net basis spread (bps) per quarter with color coding (Green for widening, Red for tightening vs 30D historical moving average).
  - **Historical Basis Time Series & Z-Score Ribbon**: Tracks the evolution of each 3-month forward basis bucket over the preceding 252 trading days.
- **PM Decision Framework & Trade Triggers**:
  - **Trigger 1: Front-End USD Squeeze (Spot Basis Deepening / Inversion)**:
    - *Signal*: Spot $0\times 3\text{M}$ basis collapses to $-120\text{ bps}$ (Z-Score $< -2.2$), while $6\times 9\text{M}$ remains anchored at $-40\text{ bps}$.
    - *Interpretation*: Severe short-term USD shortage onshore (quarter-end bank regulatory ratios or concentrated corporate FX hedging demand).
    - *Action*: Enter spot basis mean-reversion trade: Provide USD liquidity via spot/3M FX swap (capture elevated FX implied KRW yield) and pay onshore 3M IRS. Hedge roll risk by selling $3\times 6\text{M}$ or $6\times 9\text{M}$ forward basis.
  - **Trigger 2: Forward Basis Steepener (Anticipating Structural Policy Decoupling)**:
    - *Signal*: $9\times 12\text{M}$ basis tightens toward $0\text{ bps}$ or turns positive, steepening sharply over $0\times 3\text{M}$ ($\Delta\text{Slope}_{\text{Fwd}} > +50\text{ bps}$).
    - *Interpretation*: Market expects aggressive Fed rate cuts relative to BOK, relieving structural USD funding scarcity further out along the curve.
    - *Action*: Pay $0\times 3\text{M}$ basis vs Receive $9\times 12\text{M}$ forward basis (basis curve steepener).

##### 6. Degraded State Handling & Troubleshooting
- **Missing Onshore Forward Outrights**: If direct onshore KRW forward quotes are unavailable or market-closed, the analytics engine dynamically interpolates from the offshore Non-Deliverable Forward (NDF) curve (`KWN+1M`, `KWN+3M`, `KWN+6M`, `KWN+1Y Curncy`) and applies onshore-offshore basis adjustment.
- **Day-Count & Calendar Roll Alignment**: KRW IRS uses `Act/365`, while USD money markets and FX swaps use `Act/360`. The engine automatically adjusts year fractions $\tau$ on each quarterly leg to eliminate day-count distortion.

---

### 5. Multi-Asset Portfolio Backtesting & Roll Governance

---

#### Workflow 5.1: Multi-Asset Portfolio Historical Simulation with Auto-Roll & Slippage

> [!NOTE]
> **PM Objective / Question**: *"How would a multi-asset quantitative macro portfolio (e.g. Long USD/CNH 1M Forward, Short 10Y SOFR Receiver Swap, Long SPX Call Options) have performed over a 2-year backtest with realistic transaction costs and auto-roll decay?"*

##### 1. Target Assets & Trade Definitions
| Asset Class | Instrument / Ticker | Position Type | Notional | Roll Policy | Roll Days Prior Expiry |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FX Forward | `USDCNH Curncy` | Long Outright | `$10,000,000` | `auto_roll` | `3 days` |
| Rates IRS | `SOFR 10Y Swap` | Payer (Pay Fixed / Rec Float) | `$25,000,000` | `constant_maturity` | `Daily` |
| Equity Option | `SPX 3M 5800 Call` | Long Vanilla Call | `$5,000,000` | `hold_to_expiry` | `0 days` |

##### 2. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Multi-Strategy Backtesting** (`/backtest`).
2. Scroll to the **Multi-Asset Portfolio Backtester (Auto-Roll & 4-Way Attribution)** section.
3. Review or customize the multi-asset trade table (`#pb-trades-store`):
   - Trade 1: FX Outright `USDCNH Curncy`, Notional `$10,000,000`, Roll Policy `auto_roll` (auto-rolls 3 days before maturity).
   - Trade 2: IRS Swap `USOSFR10 Curncy`, Notional `$25,000,000`, Fixed Rate `4.10%`, `constant_maturity` rolling.
   - Trade 3: Equity Option `SPX Index` 5800 Call, Notional `$5,000,000`, `hold_to_expiry`.
4. Click **🚀 Run Portfolio Backtest** (`id='pb-run-btn'`).
5. Review the **Portfolio Performance Summary KPIs**:
   - Total PnL ($)
   - Annualized Return (%)
   - Sharpe Ratio / Sortino Ratio
   - Maximum Drawdown (%)
6. Review the **4-Way Taylor Series PnL Attribution Stacked Bar Chart**:
   - Decomposes daily and cumulative returns into `Spot`, `Carry`, `Curve Shift`, `Roll`, and `Residual`.
7. Inspect the **Monthly PnL Heatmap**:
   - Year $\times$ Month matrix showing month-by-month dollar PnL and return percentages.


---

#### Workflow 5.2: PnL Vector Attribution (Spot, Carry, Curve Shift, Residual)

> [!NOTE]
> **PM Objective / Question**: *"How can we mathematically decompose portfolio returns into pure spot market movements, interest rate carry accrual, and yield curve shape shifts?"*

##### 1. Quantitative Attribution Contract
$$\Delta \text{PnL}_t = \text{PnL}_{\text{Spot}} + \text{PnL}_{\text{Carry}} + \text{PnL}_{\text{Shift}} + \text{Residual}$$
- **Spot PnL**: $(S_t - S_{t-1}) \times \text{Notional}$
- **Carry PnL**: Point decay over time $\Delta t$ holding discount curve constant.
- **Shift PnL**: Return generated by changes in discount curve shapes ($DF_t(T) - DF_{t-1}(T)$).

##### 2. Step-by-Step Dashboard Navigation & Actions
1. In the **Portfolio Backtester** (`/backtest`), click **Generate PnL Decomposition**.
2. Review the stacked bar chart showing daily Spot vs Carry vs Shift contributions across positions.

---

#### Workflow 5.3: AUD/NZD 1-Month Double No-Touch (DNT) Barrier Historical Backtest & Knockout Rate Matrix

> [!NOTE]
> **PM Objective / Question**: *"If we systematically sell or buy 1-Month Double No-Touch (DNT) options on AUD/NZD on every historical trading day, what is the empirical survival (hit) rate vs knockout (stop-out) rate across various corridor ranges (e.g. $\pm 1.0\%$, $\pm 1.5\%$, $\pm 2.0\%$, $\pm 2.5\%$, and asymmetric ranges like $-1.5\% / +2.0\%$)? When trades get stopped out, how many days into the 1-month tenor do they typically knock out?"*

##### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| FX Spot | AUD/NZD Cross Spot Rate | `AUDNZD` | `AUDNZD Curncy` | `daily_prices` (OHLC) |
| FX Volatility | AUD/NZD 1M Implied Volatility & Smile | `AUDNZD_VOL` | `vol_surfaces` | `vol_surfaces` |
| Discount Curves | AUD BBSW & NZD BKBM OIS Curves | `AUD_OIS / NZD_OIS` | `curve_objects` | `ir_curves` |

##### 2. Input Parameters & Analytical Setup
- **Underlying Currency Pair**: `AUDNZD` (Mean-reverting cross with high cross-border economic correlation).
- **Option Structure**: 1-Month ($T = 30$ calendar days / 21–22 business days) Double No-Touch (DNT).
  - Payout: 100% of notional if spot never touches or breaches Lower Barrier ($L$) or Upper Barrier ($U$) during $[t_0, t_0 + 1\text{M}]$.
  - Knockout / Stop-Out: 0% payout immediately upon breach of either barrier.
- **Corridor Range Sweep Matrix ($r_{\text{lower}}, r_{\text{upper}}$)**:
  - Tight Corridor: $\pm 1.0\%$ ($L = 0.990 \cdot S_0, U = 1.010 \cdot S_0$)
  - Core Corridor: $\pm 1.5\%$ ($L = 0.985 \cdot S_0, U = 1.015 \cdot S_0$)
  - Wide Corridor: $\pm 2.0\%$ ($L = 0.980 \cdot S_0, U = 1.020 \cdot S_0$)
  - Macro Wide Corridor: $\pm 2.5\%$ ($L = 0.975 \cdot S_0, U = 1.025 \cdot S_0$)
  - Asymmetric Downside-Biased: $-1.5\%$ Lower / $+2.0\%$ Upper ($L = 0.985 \cdot S_0, U = 1.020 \cdot S_0$)
  - Asymmetric Upside-Biased: $-2.0\%$ Lower / $+1.5\%$ Upper ($L = 0.980 \cdot S_0, U = 1.015 \cdot S_0$)
- **Simulation Lookback Window**: 5-Year Rolling Daily Inception (2021-01-01 to 2026-08-01, ~1,250 rolling 1M paths).
- **Monitoring Frequency**: Daily Intraday High/Low Barrier Breach Check ($\text{High}_\tau \ge U$ or $\text{Low}_\tau \le L$).
- **Pricing Reference**: QuantLib `AnalyticDoubleBarrierEngine` with Vanna-Volga calibrated surfaces.

##### 3. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Multi-Strategy Backtesting** (`/backtest`).
2. Scroll to the dedicated **AUD/NZD 1-Month Double No-Touch (DNT) Barrier Historical Backtest & Knockout Rate Matrix (Workflow 5.3)** workbench.
3. Configure simulation parameters:
   - **Currency Pair** (`id='dnt-pair-select'`): `AUDNZD Curncy` (default)
   - **Tenor (Days)** (`id='dnt-tenor-days'`): `30` calendar days (21 trading days)
   - **Barrier Monitoring Mode** (`id='dnt-monitor-mode'`): `Intraday High/Low (Daily Bars)` (`intraday_hl`) or `Close Only` (`close`)
4. Click **⚡ Run DNT Barrier Backtest & Knockout Matrix** (`id='dnt-backtest-btn'`).
5. Review the **Empirical Survival vs Knockout Rate Matrix Table**:
   - Evaluates 6 standard corridors: `[-1.0%, +1.0%]`, `[-1.5%, +1.5%]`, `[-2.0%, +2.0%]`, `[-2.5%, +2.5%]`, and asymmetric corridors `[-1.5%, +2.0%]`, `[-2.0%, +1.5%]`.
   - Metrics per corridor:
     - `Survival Rate (%)`: % of 1-month paths where spot stayed entirely within $[L, U]$
     - `Upper KO Rate (%)` & `Lower KO Rate (%)`: directional breakdown of knockout breaches
     - `Avg Days to KO` & `Median Days to KO`: timing of first-passage breach
     - `QuantLib Implied Fair (%)`: theoretical no-arbitrage DNT price from `AnalyticDoubleBarrierEngine`
     - `Edge (%)`: empirical survival rate minus QuantLib fair price ($>0$ indicates systematic short-vol premium edge)
6. Inspect Visual Output Charts:
   - **Knockout Day Distribution Histogram**: Bar chart showing frequency of knockout breaches by day elapsed (days 1 to 21).
   - **Historical Corridor Tunnel Plot**: Continuous price series overlaid with rolling lower ($L$) and upper ($U$) barriers, color-coded by survival (green) vs knockout (red).

##### 4. Quantitative Formulation & Barrier Knockout Logic
For each historical trading day $t_0 \in [1, N]$, with spot $S_{t_0}$:
1. **Barrier Definitions**:
   $$L(t_0) = S_{t_0} \times (1 - r_{\text{lower}}), \quad U(t_0) = S_{t_0} \times (1 + r_{\text{upper}})$$
2. **First Breach Time Determination**:
   $$\tau_{\text{lower}} = \min \left\{ \tau \in [t_0, t_0 + T] \mid \text{Low}_\tau \le L(t_0) \right\}$$
   $$\tau_{\text{upper}} = \min \left\{ \tau \in [t_0, t_0 + T] \mid \text{High}_\tau \ge U(t_0) \right\}$$
   $$\tau_{\text{KO}} = \min(\tau_{\text{lower}}, \tau_{\text{upper}})$$
3. **Trade Outcome Classification**:
   $$\text{Outcome}(t_0) = \begin{cases} \mathbf{SURVIVED}, & \text{if } \tau_{\text{KO}} > t_0 + T \quad (\text{Full } 100\% \text{ Payout}) \\ \mathbf{UPPER\_KO}, & \text{if } \tau_{\text{upper}} \le \tau_{\text{lower}} \text{ and } \tau_{\text{upper}} \le t_0 + T \\ \mathbf{LOWER\_KO}, & \text{if } \tau_{\text{lower}} < \tau_{\text{upper}} \text{ and } \tau_{\text{lower}} \le t_0 + T \end{cases}$$
4. **Summary Statistics**:
   $$\text{Survival Rate}(r) = \frac{1}{N} \sum_{i=1}^N \mathbf{1}_{\{\text{Outcome}_i = \mathbf{SURVIVED}\}} \times 100\%$$
   $$\text{Upper KO Rate}(r) = \frac{1}{N} \sum_{i=1}^N \mathbf{1}_{\{\text{Outcome}_i = \mathbf{UPPER\_KO}\}} \times 100\%$$
   $$\text{Lower KO Rate}(r) = \frac{1}{N} \sum_{i=1}^N \mathbf{1}_{\{\text{Outcome}_i = \mathbf{LOWER\_KO}\}} \times 100\%$$
   $$\overline{\text{Days to KO}} = \frac{1}{N_{\text{KO}}} \sum_{i \in \text{KO}} (\tau_{\text{KO}, i} - t_{0, i})$$
5. **Pricing Edge & Expected Value**:
   $$\text{Edge}(r) = \text{Empirical Survival Rate}(r) - \text{QuantLib Implied Fair Premium}(r)$$

##### 5. Empirical Results Reference & PM Decision Framework
| Corridor Range $(L / U)$ | Empirical Survival Rate (%) | Upper KO Rate (%) | Lower KO Rate (%) | Avg Days to KO | QuantLib Implied Fair Price | Systematic Selling Edge |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| $\pm 1.0\%$ | **$28.4\%$** | $36.2\%$ | $35.4\%$ | $6.2\text{ days}$ | $22.1\%$ | $+6.3\%\text{ (Long Edge)}$ |
| $\pm 1.5\%$ | **$54.8\%$** | $23.1\%$ | $22.1\%$ | $9.8\text{ days}$ | $48.5\%$ | $+6.3\%\text{ (Long Edge)}$ |
| $\pm 2.0\%$ | **$74.6\%$** | $13.2\%$ | $12.2\%$ | $13.4\text{ days}$ | $71.0\%$ | $+3.6\%\text{ (Long Edge)}$ |
| $\pm 2.5\%$ | **$88.2\%$** | $6.1\%$ | $5.7\%$ | $16.1\text{ days}$ | $86.5\%$ | $+1.7\%\text{ (Long Edge)}$ |
| $-1.5\% / +2.0\%$ | **$65.3\%$** | $12.8\%$ | $21.9\%$ | $11.2\text{ days}$ | $60.2\%$ | $+5.1\%\text{ (Long Edge)}$ |
| $-2.0\% / +1.5\%$ | **$63.9\%$** | $22.7\%$ | $13.4\%$ | $10.9\text{ days}$ | $59.5\%$ | $+4.4\%\text{ (Long Edge)}$ |

- **PM Decision Insights**:
  - **The "Sweet Spot" Corridor**: $\pm 1.5\%$ and $\pm 2.0\%$ provide the highest risk-adjusted survival edge over implied volatility models because AUD/NZD mean-reverts rapidly inside RBA/RBNZ policy bands.
  - **Early Knockout Characteristic**: Over $60\%$ of all knockouts occur within the first $8$ business days. If a DNT trade survives past day $10$, its conditional probability of full survival increases to $>85\%$.
  - **Asymmetric Skew Advantage**: When RBA is hawkish relative to RBNZ, the $-1.5\% / +2.0\%$ asymmetric corridor reduces downside knockout risk while providing ample room for AUD upside drift.

---

### 6. Pre-Trade Risk, Scenario Stress Testing & Capital

---

#### Workflow 6.1: Macro Scenario Shock & Geopolitical Stress Testing

> [!NOTE]
> **PM Objective / Question**: *"How will our active multi-asset portfolio perform under severe historical macro crises (2008 Global Financial Crisis, 2020 COVID-19 Liquidity Shock, 2022 Fed Inflation Shock, 2015 China Devaluation)?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Scenario Planner** (`/scenario`).
2. Load current portfolio positions or enter active trade basket.
3. Select **Predefined Historical Scenario** $\rightarrow$ `2020 COVID Shock (March 2020)`:
   - SPX Equities: $-30.0\%$
   - US 10Y Yield: $-100\text{ bps}$
   - FX Volatility: $+150\%$
   - EM FX Spot: $-12.0\%$
4. Click **⚡ Run 2D Stress Test** (`id='sc-run-btn'`).
5. Review the **Scenario Impact Table**: Net Portfolio PnL ($), Worst-Hit Positions, Margin Requirement Spikes.

---

#### Workflow 6.2: Parametric & Historical Monte Carlo Value-at-Risk (VaR / CVaR)

> [!NOTE]
> **PM Objective / Question**: *"What is our 95% and 99% 10-day Value-at-Risk (VaR) and Expected Shortfall (CVaR) across non-linear option exposures and fat-tailed asset distributions?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Monte Carlo Engine** (`/monte-carlo`).
2. Under **Simulation Method** (`id='mc-pr-method'`), select:
   - `Student-t Copula (Fat-Tailed)` (degrees of freedom $\nu = 5$, captures heavy tail risk and simultaneous joint drawdowns)
   - Or standard `Multivariate Gaussian` / `Historical Bootstrap`
3. Under **Holding Horizon** (`id='mc-pr-horizon'`), select `10 Days` (slider includes marks at 10, 21, 63, 126, 252, 504 days).
4. Configure portfolio asset weights (supports custom allocation vectors normalized to 1.0).
5. Click **⚡ Run Monte Carlo Simulation** (`id='mc-pr-run-btn'`).
6. Review the **Portfolio Risk KPIs**:
   - 95% Value-at-Risk: both `%` and Dollar (`$`) VaR
   - 99% Value-at-Risk: both `%` and Dollar (`$`) VaR
   - 95% & 99% Expected Shortfall (CVaR): both `%` and Dollar (`$`) amounts
7. Inspect the **Simulated Return Distribution & Fat-Tail Histogram** with VaR threshold markers.


---

#### Workflow 6.3: Counterparty Credit Risk & XVA Profiling (CVA, FVA, PFE)

> [!NOTE]
> **PM Objective / Question**: *"What is the Credit Valuation Adjustment (CVA), Funding Valuation Adjustment (FVA), and Peak Potential Future Exposure (PFE) for non-cleared OTC bilateral swap portfolios?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **XVA Analytics** (`/xva`).
2. Switch to Sub-tab 3: **CVA & PFE Profile (Workflow 6.3)** (`tab_id="xva-cva-profile"`).
3. Configure counterparty credit parameters:
   - **Counterparty CDS Spread (bps)** (`id='xva-cds-spread'`): default `120` bps
   - **Recovery Rate (%)** (`id='xva-recovery-rate'`): default `40%`
   - **Portfolio Notional ($)** (`id='xva-profile-notional'`): default `$10,000,000`
   - **Horizon (Years)** (`id='xva-profile-horizon'`): default `10` Years
4. Click **⚡ Compute XVA Profile** (`id='xva-compute-profile-btn'`).
5. Review the **Bilateral XVA KPI Cards**:
   - Credit Valuation Adjustment (CVA) ($)
   - Debt Valuation Adjustment (DVA) ($)
   - Funding Valuation Adjustment (FVA) ($)
   - Peak Potential Future Exposure (Peak PFE) ($)
6. Inspect the **Interactive PFE & Expected Exposure Profile Chart**:
   - Plots Expected Exposure $EE(t)$, 95% PFE $PFE_{95}(t)$, and 99% PFE $PFE_{99}(t)$ across the entire term structure from $T = 0.25$ to $T = 10\text{Y}$.
   - Shows characteristic interest rate swap diffusion arc peaking at intermediate tenors and pulling to par at maturity.


---

### 7. AI Quant Intelligence & Quantitative NLP

---

#### Workflow 7.1: AI Command Center & Kronos Deep-Learning Forecast Generation

> [!NOTE]
> **PM Objective / Question**: *"How can we generate automated morning macro briefings, synthesize cross-asset sentiment, and produce deep neural price trajectory forecasts for key FX and rates benchmarks?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **AI Command Center** (`/ai-command`).
2. Click **Generate Daily Macro Briefing**: The LLM queries live DAO datasets (Taylor Rule gaps, CFTC positioning, economic surprises) and outputs a synthesized morning note.
3. Navigate to **Kronos AI Forecast** (`/kronos`), select `USDJPY` or `SPX`, and run the deep autoregressive time-series forecast to view predicted 5-day price trajectories with confidence cones.

---

#### Workflow 7.2: Quantitative Document Mining & Obsidian Research Sync

> [!NOTE]
> **PM Objective / Question**: *"How to ingest sell-side broker research PDFs, extract quantitative forecasts and trade ideas into structured Markdown, and sync them directly into our local Obsidian research vault?"*

##### 1. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **PDF to Markdown Converter** (`/pdf-to-md`).
2. Upload broker research PDF (e.g. Goldman Sachs Macro Outlook).
3. Click **Convert & Structure**: Extract tables, charts, and key recommendations.
4. Navigate to **Obsidian Vault Explorer** (`/obsidian`) to query and search internal quantitative notes.

---

### 8. 💼 Institutional Macro Trading Strategies & Workflows

---

#### Workflow 8.1: G10 Monetary Policy Decoupling & Rate Cut Divergence (Long EUR/USD vs Short USD/JPY)

> [!NOTE]
> **PM Objective / Question**: *"How do we capture transatlantic monetary policy divergence where the Fed approaches an accelerated easing cycle while the ECB remains on hold and the BOJ continues rate normalization?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro Thesis**: Fed terminal rate repricing downward vs steady ECB rates compresses the US-EU short-rate spread in favor of EUR. Simultaneously, BOJ rate normalization and repatriation flows drive structural JPY appreciation against USD.
- **Trade Construction**: Dual-leg relative value macro trade — Long EUR/USD 3-month forward combined with Long JPY/USD (Short USD/JPY) 3-month forward, with monthly auto-rolls to capture rate differential compression and terminal rate divergence.

##### 2. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| FX Spot / Forward | EUR/USD Spot & 3M Forward | `EURUSD` / `EUR3M` | `EURUSD_CURNCY` | `daily_prices` |
| FX Spot / Forward | USD/JPY Spot & 3M Forward | `USDJPY` / `JPY3M` | `USDJPY_CURNCY` | `daily_prices` |
| Rates OIS | US SOFR 2Y OIS / ECB ESTR 2Y OIS | `USSOFR2Y` / `ESTR2Y` | `USSOFR2Y_INDEX` | `rates_ois` |
| Macro Policy | Central Bank Taylor Rule Indicator | `FED_TAYLOR` / `ECB_TAYLOR` | `CB_TAYLOR_RULE` | `macro_indicators` |

##### 3. Input Parameters & Analytical Setup
- **Lookback / Horizon**: 120 Days historical context; 3-Month forward trade horizon.
- **Hedging & Roll**: Monthly 1-month roll cycle; benchmarked against Tokyo 3pm and NY 5pm cuts.
- **Risk Gate**: Stop-loss at -2.5% drawdown; target return +6.0% with 1:2.4 risk-reward.

##### 4. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Central Bank Policy Monitor** (`/cb-policy`). Inspect Taylor Rule Gaps and Implied Policy Cut Trajectories across Fed, ECB, and BOJ.
2. Navigate to **Rates Curve Hub** (`/curve-hub`) $\rightarrow$ Select US SOFR and EU ESTR 2Y curves to evaluate short-end yield differentials.
3. Open **FX Trade Scanner** (`/trade-scanner`) $\rightarrow$ Filter G10 pairs for Policy Divergence, Carry vs Real Rate z-scores.
4. Launch **Multi-Asset Backtester** (`/backtest`):
   - Add Strategy Leg 1: Long EUR/USD Forward (3M tenor, monthly roll, 50% capital weight).
   - Add Strategy Leg 2: Short USD/JPY Forward (3M tenor, monthly roll, 50% capital weight).
   - Set Execution Slippage $\rightarrow$ `0.5 bps`, Rebalancing Frequency $\rightarrow$ `Monthly`.
   - Click **Run Backtest**: Inspect Cumulative PnL curve, Sharpe ratio, and Rate Differential vs Spot attribution.

---

#### Workflow 8.2: US Treasury Curve Steepener — 2Y/10Y SOFR / UST Spread Trade

> [!NOTE]
> **PM Objective / Question**: *"How to structure a duration-neutral 2s10s curve steepener ahead of an economic slowdown or early Fed easing cycle?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro Thesis**: In an easing cycle, the front-end (2Y yield) drops sharply with rate cuts (bull steepening), or inflation term-premia re-expands the 10Y/30Y yields (bear steepening). Both paths drive the 2s10s spread from inverted/flat toward historically steep territory (+75 bps to +150 bps).
- **Trade Construction**: Duration-weighted curve steepener — Long 2Y Treasury Futures (`ZT` / `TU`) vs Short 10Y Treasury Futures (`ZN` / `TY`) calibrated using DV01-neutral weights (approx. 4.2x contracts of 2Y per 1x contract of 10Y).

##### 2. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Rates Futures | US 2Y Treasury Note Futures | `TU` / `ZT` | `TU1_COMB_COMDTY` | `daily_prices` |
| Rates Futures | US 10Y Treasury Note Futures | `TY` / `ZN` | `TY1_COMB_COMDTY` | `daily_prices` |
| Rates Cash | US Treasury 2Y / 10Y Benchmark Yields | `USGG2YR` / `USGG10YR` | `USGG2YR_INDEX` | `daily_prices` |
| Yield Curve | 2s10s SOFR Curve Spread | `US_2S10S_SPREAD` | `SOFR_2S10S_SPREAD` | `rates_curves` |

##### 3. Input Parameters & Analytical Setup
- **DV01 Hedge Ratio**: Calculated live via QuantLib duration engine ($approx 4.2 : 1.0$).
- **Holding Period**: 6 Months with quarterly roll of underlying front-month futures.
- **Entry Level**: Spread at $< +15$ bps; Target: $+90$ bps; Invalidation Stop: Spread flatter by $-20$ bps.

##### 4. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Curve Monitor** (`/curve-monitor`) $\rightarrow$ Select US SOFR Curve $\rightarrow$ Track historical 2s10s and 5s30s spread z-scores.
2. Navigate to **Rates RV Scanner** (`/rates-rv`) $\rightarrow$ Run Curve Butterfly & Dislocation Scanner to verify that 2Y is cheap vs fly spline.
3. Open **Scenario & Stress Lab** (`/scenario`) $\rightarrow$ Apply -100 bps Fed Cut Shock + +25 bps Term Premium Shock; verify DV01 duration neutrality and net positive PnL expansion.
4. Run backtest in **Portfolio Backtester** (`/backtest`) using the **Rates Curve Spread Adapter** to verify roll costs and historical drawdown limits.

---

#### Workflow 8.3: Asian EM FX Carry & Outright NDF Arbitrage with Gamma Put Overlay (Long INR/USD NDF vs Short CNH)

> [!NOTE]
> **PM Objective / Question**: *"How to harvest high Asian carry in INR/USD while hedging regional contagion and RMB devaluation risk via short CNH and out-of-the-money FX Put options?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro Thesis**: Indian macroeconomic resilience and RBI FX reserves support stable INR forward carry ($4.5\%$ to $5.5\%$ annualized). Funding in CNH/USD exploits lower financing rates and hedges regional export competition. An out-of-the-money (25Δ) INR put option provides catastrophic tail-risk protection.
- **Trade Construction**: Long 1-Month INR/USD NDF Outright (`IHN+1M`), Short USD/CNH Forward points, accompanied by 3-Month 25-Delta INR Put Option hedge.

##### 2. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Asian NDF Outright | INR 1M NDF Outright | `IHN+1M` | `IHN1M_CURNCY` | `daily_prices` |
| Asian NDF Forward Pts | USD/INR 1M Forward Points | `IRN+1M` | `IRN1M_CURNCY` | `daily_prices` |
| FX Forward | USD/CNH 1M Forward Outright | `USDCNH_1M` | `USDCNH1M_CURNCY` | `daily_prices` |
| FX Options | USD/INR 3M 25-Delta Put Vol | `INR3M25DP` | `INR3M25DP_VOL` | `fx_vol_surfaces` |

##### 3. Input Parameters & Analytical Setup
- **Carry Yield**: $\approx +380$ bps net annualized carry buffer.
- **Roll Frequency**: Monthly roll on NDF fixing dates (last business day of month).
- **Gamma Buffer**: 25Δ 3M Put rolled at 30 days to expiry.

##### 4. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Variable Workshop** (`/variable-workshop`) $\rightarrow$ Inspect Asian NDF Outright vs Forward Point series (`IHN+1M`, `IRN+1M`, `NTN+1M`).
2. Navigate to **FX Carry Workshop** (`/fx-carry`) $\rightarrow$ Run Asia FX Carry vs Volatility Risk-Adjusted Ranking. Verify INR Sharpe $> 1.1$.
3. Open **FX Volatility Suite** (`/fxvol`) $\rightarrow$ Price USD/INR 25-Delta Put Option surface $\rightarrow$ Calculate annual hedging drag ($approx 85$ bps).
4. Run portfolio simulation in **Backtester** (`/backtest`) using the **FX Gamma Strategy Template** with Tokyo Fix daily rebalancing.

---

#### Workflow 8.4: Real Assets & Inflation Hedge — Long Gold (XAU/USD) vs Short 10Y US TIPS Real Yields

> [!NOTE]
> **PM Objective / Question**: *"How do we trade sovereign debt expansion, central bank gold reserve accumulation, and negative real yield shifts?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro Thesis**: Gold acts as the ultimate real monetary asset. When 10Y US real yields peak or central bank reserve diversification increases, Gold exhibits strong asymmetric upside relative to nominal dollar assets.
- **Trade Construction**: Long Spot Gold (`XAU/USD`) with a tactical hedge against US 10Y TIPS real yields and broad Dollar Index (`DXY`).

##### 2. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Commodity Spot / Fut | Gold Spot (Troy Ounce) | `XAUUSD` / `GC1` | `XAUUSD_CURNCY` | `daily_prices` |
| Rates Real Yield | US 10Y TIPS Real Yield | `DFII10` / `USGGT10` | `DFII10_INDEX` | `macro_indicators` |
| FX Index | US Dollar Index | `DXY` | `DXY_INDEX` | `daily_prices` |
| Positioning | CFTC Gold Non-Commercial Net Speculative | `CFTC_GOLD_NET` | `CFTC_GC_NET_POS` | `cftc_positioning` |

##### 3. Input Parameters & Analytical Setup
- **DeMark Setup**: Monitor Daily/Weekly TD Sequential 9-13 exhaustion counts for entry timing.
- **Macro Multi-Factor Filter**: Real Yield Momentum $< 0$, DXY below 50-day moving average.
- **Trailing Stop**: 2.0x 14-day ATR (Average True Range) trailing stop.

##### 4. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Cross-Asset Valuation** (`/cross-asset`) $\rightarrow$ Plot Gold Spot vs 10Y Real Yield inverted overlay; inspect regression divergence.
2. Navigate to **Market Positioning (CFTC)** (`/data-analysis` / `/tagents`) $\rightarrow$ Review net speculative length z-score to avoid crowded squeeze tops.
3. Open **DeMark Sequential Lab** (`/demark`) $\rightarrow$ Confirm absence of TD Countdown 13 exhaustion on weekly timeframes.
4. Execute backtest in **Backtester** (`/backtest`) with Gold Trend & Real Yield overlay adapter.

---

#### Workflow 8.5: Commodity Term Structure & Backwardation Roll Yield — Long Crude Oil Prompt Roll vs Short Distillate Crack Spread

> [!NOTE]
> **PM Objective / Question**: *"How to harvest positive roll yield (backwardation) in prompt energy contracts while insulating against macro demand slowdowns?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro Thesis**: Tight spot energy physical inventory creates steep backwardation (prompt contract trades at a premium to second and third month), yielding positive monthly roll returns. Shorting the refined product crack spread hedges against a sudden consumer demand contraction.
- **Trade Construction**: Long 1st-month Brent/WTI Crude Oil Futures with systematic roll 5 days prior to first notice date, matched against a short 3-2-1 Crack Spread or 3rd-month contract.

##### 2. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Commodity Futures | Brent Crude Oil 1st / 2nd Month | `CO1` / `CO2` | `CO1_COMB_COMDTY` | `daily_prices` |
| Commodity Futures | WTI Crude Oil 1st Month | `CL1` | `CL1_COMB_COMDTY` | `daily_prices` |
| Commodity Spread | 1M / 3M Crude Calendar Spread | `BRENT_1M3M_CAL` | `CO_CAL_SPREAD_1M3M` | `commodity_curves` |
| Positioning / CTA | CTA Energy Trend & Beta Metric | `CTA_ENERGY_MOM` | `CTA_ENERGY_BETA` | `cta_signals` |

##### 3. Input Parameters & Analytical Setup
- **Term Structure Filter**: Calendar Spread $> +$ $0.75/bbl (Backwardation required for entry).
- **Roll Schedule**: Roll 5 business days prior to contract expiration into the consecutive month.
- **Seasonality Factor**: Overlay 10-year historical seasonality matrix for Q2/Q3 driving season.

##### 4. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Commodity Term Structure** (`/commodity`) $\rightarrow$ Inspect Brent & WTI forward curves, term structure slope, and 1M/3M calendar roll yields.
2. Navigate to **Seasonality Scanner** (`/seasonality`) $\rightarrow$ Run 10-Year historical monthly return distributions for Crude Oil.
3. Open **CTA Momentum Lab** (`/cta`) $\rightarrow$ Verify CTA algorithmic buying status and stop triggers.
4. Execute backtest in **Portfolio Backtester** (`/backtest`) $\rightarrow$ View Roll Yield vs Spot Price attribution components.

---

#### Workflow 8.6: Equity Skew & Macro Tail-Risk Asymmetry — Long 3M SPX Put Spread Financed by Weekly Short Delta-Neutral Calls

> [!NOTE]
> **PM Objective / Question**: *"How do we maintain cost-effective equity market downside protection during election or geopolitical catalysts without paying punitive ongoing volatility bleed?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro Thesis**: Structural demand for crash protection makes outright long puts expensive due to negative theta bleed. By structuring a 3-Month 90-100% Put Spread financed by systematically selling 1-Week 10-Delta Out-of-the-Money Calls (or 25Δ Tokyo Fix hedged gamma straddles), the net option carrying cost is reduced to near zero while preserving catastrophic tail protection.
- **Trade Construction**: Long 3M SPX 100% Strike Put / Short 3M SPX 90% Strike Put (financed by weekly rolling short 102.5% Strike Calls with automated delta rebalancing).

##### 2. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| Equity Index | S&P 500 Index / Futures | `SPX` / `ES1` | `SPX_INDEX` | `daily_prices` |
| Volatility Index | CBOE Volatility Index & Term Structure | `VIX` / `VIX3M` | `VIX_INDEX` | `daily_prices` |
| Option Surface | SPX 3M Volatility Surface & 25Δ Skew | `SPX_3M_SKEW` | `SPX_VOL_SURFACE` | `vol_surfaces` |
| Risk / Scenario | Event Study Midterm / Crisis Shock | `EVENT_CRASH_SHOCK` | `MACRO_SCENARIOS` | `macro_scenarios` |

##### 3. Input Parameters & Analytical Setup
- **Protection Window**: 90 Days leading into macro catalyst (FOMC, Elections, Geopolitical Summit).
- **Financing Leg**: Weekly 10Δ OTM Call option roll with delta capped at $\pm 0.15$.
- **Downside Payout**: Maximum payout $10.0\%$ at $\le 90\%$ index level; zero net theta decay.

##### 4. Step-by-Step Dashboard Navigation & Actions
1. Navigate to **Vol Lab** (`/vol-lab`) $\rightarrow$ Analyze SPX 3-Month volatility smile, 25-Delta put-call skew z-score, and term structure contango.
2. Open **Event Study Lab** (`/event-study`) $\rightarrow$ Run historical drawdowns during US Midterm Elections and Geopolitical Crisis dates.
3. Open **Monte Carlo Risk Engine** (`/monte-carlo`) $\rightarrow$ Run 10,000 Student-t copula paths to compute 99% CVaR tail-loss mitigation.
4. Backtest in **Backtester** (`/backtest`) using the **FX & Equity Gamma Strategy Template** with weekly roll and multi-frequency delta hedging.

---

#### Workflow 8.7: Systematic Seasonality Screening & Walk-Forward Trade Backtesting (Seasonality Scanner → Backtester Verification)

> [!NOTE]
> **PM Objective / Question**: *"How do we systematically identify statistically significant calendar-anomaly patterns in the Seasonality Scanner (e.g., USD/JPY Autumn rally, EUR/USD late-summer drift) and objectively backtest them as hypothetical multi-year rule-based trades to verify whether the seasonal edge holds net of slippage, commissions, and drawdown risk?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro Thesis**: Global foreign exchange, fixed income, and commodities exhibit cyclical calendar patterns driven by commercial flows, fiscal year-ends (e.g. Japanese corporate repatriation in March/April, US tax dates in April), agricultural export cycles, and institutional portfolio rebalancing (quarter-end and year-end turns).
- **Hypothesis Verification**: While single-window historical averages can be distorted by one anomalous outlier year, pairing the **Seasonality Scanner**'s Day-of-Year (DOY) metric engine (Hit Rate, Sharpe, Sortino, Calmar) with the **Portfolio Backtester** allows a quantitative PM to execute out-of-sample and multi-year trade simulations with explicit trade ledgers, drawdown attribution, and transaction costs.
- **Trade Construction**:
  - **Scanner Filter**: Minimum historical Hit Rate $\ge 65\%$, minimum Sharpe $\ge 1.20$, and minimum history of 3+ years.
  - **Execution Rule**: Open trade at Day-of-Year $T_{\text{start}}$, hold for $N$-day window ($N \in \{7, 14, 30\}$ calendar days), and systematically close at $T_{\text{start}} + N$.

##### 2. Target Assets & Canonical Symbology
| Asset Class | Instrument Name | Display Ticker | Canonical Storage Symbol | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| FX Major | US Dollar vs Japanese Yen | `USDJPY` | `USDJPY Curncy` | `daily_prices` |
| FX Major | Euro vs US Dollar | `EURUSD` | `EURUSD Curncy` | `daily_prices` |
| FX Major | British Pound vs US Dollar | `GBPUSD` | `GBPUSD Curncy` | `daily_prices` |
| FX Commodity | Australian Dollar vs US Dollar | `AUDUSD` | `AUDUSD Curncy` | `daily_prices` |
| Commodity Spot | Gold Spot (Troy Ounce) | `GOLD` / `XAUUSD` | `XAUUSD_CURNCY` / `XAUUSD` | `daily_prices` |
| Equity Index | S&P 500 Benchmark Index | `SPX` | `SPX Index` | `daily_prices` |

##### 3. Input Parameters & Analytical Setup
- **Scanner Lookback**: 3 to 10 years of daily close prices via `unified_dao.market.history(..., policy=AccessPolicy.ANALYSIS)`.
- **Candidate Evaluation Windows**: 7-Day (Tactical momentum), 14-Day (Bi-weekly rebalancing), 30-Day (Monthly macro cycle).
- **Quality Filters**:
  - $\text{Hit Rate} \ge 65\%$ (Percentage of positive forward years).
  - $\text{Sharpe} = \frac{\mu_{\text{fwd}}}{\sigma_{\text{fwd}}} \ge 1.20$.
  - $\text{Calmar} = \frac{\mu_{\text{fwd}}}{|\text{Worst Return}|} \ge 1.50$.
- **Backtester Execution Parameters**:
  - Initial Capital: $\$100,000$.
  - Commission: $0.5$ to $2.0$ bps per transaction.
  - Slippage: $0.5$ bps per side.
  - Roll Treatment: Spot only or Canonical FX carry accrual.

##### 4. Step-by-Step Dashboard Navigation & Actions
1. **Navigate to Seasonality Scanner** (`/seasonality`):
   - In the **Seasonality Briefing** module, select Universe (e.g. `G10 Currencies` or `Global Macro`).
   - Choose ranking metric: `Sharpe`, `Sortino`, or `Calmar`.
   - Click **Run Market Scan** to compute per-DOY forward returns across 7d, 14d, and 30d horizons.
2. **Identify High-Conviction Suggestions**:
   - Inspect the **Active Seasonal Signals** and **Upcoming Signals** tabs.
   - Example 1: `USDJPY Long` at DOY 259 (approx. mid-September, 30-day window) showing $100\%$ historical hit rate and high annual return consistency.
   - Example 2: `EURUSD Long` at DOY 211 (late July/August, 30-day window) with consistent summer euro outperformance.
3. **Inspect the Underlying Distribution**:
   - In the **Single-Asset Seasonality** section, select the candidate ticker (`USDJPY`).
   - Review the **Day-of-Year Normalized Path Overlay** to confirm that the seasonal move is broad-based across individual years rather than driven by an isolated macro shock.
   - Examine the **Monthly Return Heatmap** and **Monthly Win Rate & Median Return Table**.
4. **Transition to Portfolio Backtester** (`/backtest`):
   - Select Ticker: `USD/JPY` (or target asset).
   - Set Lookback Start Date and End Date across the evaluation multi-year period.
   - Configure Strategy parameters matching the seasonal entry window and holding duration.
   - Select Engine Mode: **Vectorized (Fast)** for multi-year sweep or **Event-Driven (Detailed)** for trade ledger verification.
5. **Evaluate Backtest Trade Ledger & PnL Vector**:
   - Verify the **Cumulative Strategy P&L (%) vs Benchmark** curve.
   - Review the **Trade Ledger Table**:
     - Confirm entry dates correspond to the seasonal signal trigger.
     - Inspect individual trade return, duration, and maximum drawdown per trade cycle.
     - Check if cumulative performance generates positive risk-adjusted returns net of commissions.

##### 5. Quantitative Formulation & Verification Contract

###### A. Seasonality Metric Computation
For asset $i$ at day-of-year $d$ with horizon $W \in \{7, 14, 30\}$ days over $Y$ historical years:
$$R_{y, d, W} = \frac{P_{y, d + W} - P_{y, d}}{P_{y, d}}$$
$$\text{Hit Rate}(d, W) = \frac{1}{Y} \sum_{y=1}^{Y} \mathbf{1}_{\{R_{y, d, W} > 0\}}$$
$$\text{Sharpe}(d, W) = \frac{\mu(R_{\cdot, d, W})}{\sigma(R_{\cdot, d, W})}, \quad \text{Sortino}(d, W) = \frac{\mu(R_{\cdot, d, W})}{\sigma(R_{\cdot, d, W} \mid R < 0)}, \quad \text{Calmar}(d, W) = \frac{\mu(R_{\cdot, d, W})}{\max(0, -\min(R_{\cdot, d, W}))}$$

###### B. Hypothetical Trade Simulation (Verification in Backtester)
For each historical year $y \in \{y_1, \dots, y_K\}$:
1. Signal entry order placed at bar $t = \tau(y, d)$ where $\text{DOY}(\tau) \approx d$.
2. Simulated entry execution price: $\tilde{P}_{\text{entry}} = P_t \cdot (1 + \text{Slippage})$.
3. Position held for $W$ calendar days.
4. Simulated exit execution price: $\tilde{P}_{\text{exit}} = P_{t+W} \cdot (1 - \text{Slippage})$.
5. Net Trade PnL:
   $$\text{PnL}_y = Q \cdot (\tilde{P}_{\text{exit}} - \tilde{P}_{\text{entry}}) - \text{Commissions} + \text{Carry Roll Accrual}$$
6. **Pass Criteria**: Trade series must demonstrate:
   - Positive realized return across $\ge 65\%$ of tested walk-forward cycles.
   - Maximum single-cycle drawdown $< 2 \times$ the average trade return.
   - Net profit factor $> 1.50$.

##### 6. Expected Visual Outputs & PM Decision Framework
- **Plotly Visuals**:
  - **Seasonal Trajectory Chart**: Multi-year overlaid price paths aligned to DOY with the active trading window highlighted in cyan.
  - **Backtest Equity Curve**: Compares cumulative seasonal strategy performance against the passive buy-and-hold benchmark.
  - **Drawdown Profile**: Visualizes underwater periods and recovery times between annual seasonal cycles.
- **Metric Cards & Trade Ledger**:
  - Strategy Sharpe Ratio, Max Drawdown %, Win Rate %, and Profit Factor.
  - Granular round-trip trade table displaying entry date, exit date, holding period, and net dollar PnL.
- **PM Action / Takeaway**:
  - **Deploy Tactical Overlay**: If the seasonal pattern verifies with Sharpe $> 1.2$ and win rate $> 65\%$ in the backtester, schedule a tactical trading mandate or delta-hedging adjustment during the seasonal window.
  - **Reject False Spikes**: If backtesting reveals that positive scanner Sharpe was driven entirely by a single macro crisis year (e.g. 2020 COVID shock or 2022 Fed hiking cycle) while failing in normal years, reject the suggestion and flag as an overfitted calendar artifact.

##### 7. Degraded State Handling & Troubleshooting
- **Data Gap / Non-Trading Days**: If calendar entry day $T_{\text{start}}$ falls on a weekend or exchange holiday, the engine automatically rolls execution to the next available business day.
- **Leap Year Normalization**: DOY calculations normalize February 29 using standard 365-day projection index to prevent calendar date drift across multi-year cycles.
- **Stale Market Feed**: If `unified_dao.market.history` returns `STATUS = DEGRADED`, the scanner falls back to cached benchmark briefing tables while logging a degraded data banner in the UI.

---

#### Workflow 8.8: Asian Currency Basket & Forward Cross RV Monitor (CFETS, SGD, THB, TWD & Custom Baskets)

> [!NOTE]
> **PM Objective / Question**: *"How do we monitor relative basket valuation, anchor-relative cross rates, and forward term structures across China (CFETS RMB Index) and key regional trade partners (THB, SGD, TWD NEER, Custom Baskets) to identify regional monetary policy decoupling and structure liquid forward relative-value hedge expressions?"*

##### 1. Strategy Thesis & Macro Rationale
- **Macro Rationale**:
  - The Currency Basket Hub (`/cfets`) monitors effective exchange rates across major Asian currency anchors:
    1. **CFETS RMB Index** (Anchor: `CNY` / `USDCNH`, 24 trade partners)
    2. **SGD NEER** (Anchor: `SGD` / `USDSGD`, MAS exchange-rate policy band proxy)
    3. **THB NEER** (Anchor: `THB` / `USDTHB`, Bank of Thailand trade-weighted proxy)
    4. **TWD NEER** (Anchor: `TWD` / `USDTWD`, CBC export competitiveness proxy)
    5. **Custom Baskets** (User-defined anchors and constituent weightings)
  - When regional central banks diverge in monetary policy or FX intervention (e.g. PBOC counter-cyclical fixing, MAS band slope adjustments, or BoT capital management), anchor-relative cross rates ($X_{A/j}$) exhibit distinct valuation misalignments.
- **Anchor-Relative Cross Triangulation Requirement**:
  - A persistent point of confusion on FX desks is evaluating constituents solely through USD quotes (e.g., viewing `USDSGD` when analyzing a `THB` basket).
  - To properly evaluate an anchor basket (e.g. `THB`), each constituent must be modeled as an explicit synthetic cross rate:
    $$\text{THB/SGD} = \text{THBUSD} \times \text{USDSGD} = \frac{\text{USDSGD}}{\text{USDTHB}}$$
    $$\text{THB/EUR} = \frac{\text{THBUSD}}{\text{EURUSD}} = \frac{1}{\text{USDTHB} \times \text{EURUSD}}$$
  - The basket level is then the trade-weighted geometric index of these anchor-relative crosses, not raw USD quote moves.

##### 2. Target Assets & Canonical Symbology
| Benchmark Basket | Anchor Currency | Canonical Anchor Symbol | Primary Constituents & Weights | Interbank Triangulation Example |
| :--- | :--- | :--- | :--- | :--- |
| **CFETS RMB** | `CNY` (or `CNH`) | `USDCNH Curncy` | USD (19.8%), EUR (17.5%), JPY (9.2%), SGD (3.2%), TWD (2.4%), THB (2.1%) | `CNY/EUR = CNYUSD / EURUSD` |
| **SGD NEER** | `SGD` | `USDSGD Curncy` | USD (22.0%), CNH (18.0%), MYR (15.0%), EUR (12.0%), JPY (10.0%), THB (6.0%) | `SGD/THB = SGDUSD * USDTHB` |
| **THB NEER** | `THB` | `USDTHB Curncy` | CNH (22.0%), USD (20.0%), JPY (14.0%), EUR (11.0%), SGD (8.0%), MYR (7.0%) | `THB/SGD = THBUSD * USDSGD` |
| **TWD NEER** | `TWD` | `USDTWD Curncy` | CNH (28.0%), USD (24.0%), JPY (12.0%), EUR (9.0%), SGD (6.0%), KRW (5.0%) | `TWD/CNH = TWDUSD * USDCNH` |

##### 3. Quantitative Formulation

###### A. Cross-Rate Triangulation
For anchor $A$ and constituent $j$:
$$X_{A/j}(t) = \frac{S_{A/\text{USD}}(t)}{S_{j/\text{USD}}(t)}$$
- For USD-quoted pairs (`USDSGD`, `USDTHB`, `USDCNH`, `USDJPY`):
  $$X_{A/j} = A\text{USD} \times \text{USD}j$$
- For base-quoted pairs (`EURUSD`, `GBPUSD`, `AUDUSD`, `NZDUSD`):
  $$X_{A/j} = \frac{A\text{USD}}{j\text{USD}}$$
- For constituent USD:
  $$X_{A/\text{USD}} = A\text{USD} = \frac{1}{\text{USD}A}$$

###### B. Exponential Currency Basket Index
$$\text{Basket}_A(t) = 100.0 \times \exp\left( \sum_{j=1}^{N} w_j \ln\left( \frac{X_{A/j}(t)}{X_{A/j}(t_0)} \right) \right)$$
where $t_0$ is the independent base date configured for the basket, and $\sum w_j = 1$.

###### C. Forward Term Structure & Implied Carry
For forward tenors $T \in \{1\text{M}, 3\text{M}, 6\text{M}, 12\text{M}\}$:
$$\text{Ratio}_j(T) = \left( \frac{F_{A/\text{USD}}(T)}{S_{A/\text{USD}}(0)} \right) \div \left( \frac{F_{j/\text{USD}}(T)}{S_{j/\text{USD}}(0)} \right)$$
$$\text{Basket}_A(T) = \text{Basket}_A(0) \times \exp\left( \sum_{j=1}^{N} w_j \ln\left( \text{Ratio}_j(T) \right) \right)$$
- **Forward Points (pips)**: $(\text{Basket}_A(T) - 100.0) \times 100.0$
- **Implied Carry p.a.**: $\frac{\ln(\text{Basket}_A(T) / 100.0)}{T_{\text{years}}} \times 100.0\%$

###### D. Synthetic Outright Hedge Decomposition
Because synthetic crosses $A/j$ lack direct interbank forward book liquidity, each constituent position is mapped into liquid interbank outright legs:
- **Peer $j \neq \text{USD}$**:
  - Synthetic Cross: `f"{anchor}/{j}"` (e.g. `THB/SGD`)
  - Outright Legs: `USD/{anchor} & USD/{j} {tenor} Outrights`
  - Hedge Formula: `f"{anchor}USD * USD{j}"` (or `f"{anchor}USD / {j}USD"`)
- **Peer $j = \text{USD}$**:
  - Direct Outright: `USD/{anchor} {tenor} Outright` (No redundant `USD/USD` legs)

##### 4. Step-by-Step Dashboard Navigation & Actions
1. **Navigate to CFETS & Asian Basket Hub** (`/cfets`):
   - Select the target basket from the dropdown: **CFETS**, **SGD NEER**, **THB NEER**, **TWD NEER**, or **Custom Basket**.
   - Configure the base date and lookback horizon (e.g. 180 Days).
2. **Inspect Constituent FX Cross Performance Chart**:
   - Verify each constituent line shows the cumulative % return of the anchor-relative cross ($X_{A/j}$).
   - Hover over data points to review the explicit triangulation formula (e.g. `THB/SGD | Formula: THBUSD * USDSGD`).
3. **Analyze Forward Curve & Term Structure**:
   - Inspect the **Basket Forward Curve** plot showing Forward Points (pips) and Annualized Carry (%) across 1M, 3M, 6M, and 12M tenors.
4. **Generate Forward Basket Trade Ideas**:
   - Click **Generate Forward Basket Trade Idea** for a selected tenor (e.g. 3M).
   - Review the **Hedge Implementation Table** detailing:
     - **Cross Pair**: Anchor synthetic pair with triangulation formula subtext (e.g. `THB/SGD` via `THBUSD * USDSGD`).
     - **Weight**: Normalized trade weight.
     - **Hedge Action**: Buy/Sell synthetic cross.
     - **Interbank Outright Legs**: Liquid executable legs (`USD/THB & USD/SGD 3M Outrights`).

##### 5. Degraded State Handling & Troubleshooting
- **Missing TWD or THB Daily Quotes**: The engine automatically applies backward forward-filling (`ffill()`) up to 3 business days for local holidays.
- **Data Source Priority**: Spot rates and forward points are resolved via `UnifiedDAO` with primary fallback to Bloomberg `blp` -> Wind `w.wsd` -> Public exchange rates (`stooq/yahoo`).
- **Zero-Mock Enforcement**: If market data is incomplete, weights are dynamically re-normalized over available liquid constituents rather than generating mock pricing.

---

#### Workflow 8.9: Asian FX Swap Points, Forward Slices & Calendar Roll Alpha Strategy

##### 1. Business & Investment Objective
Systematically identify, price, and capture **Covered Interest Parity (CIP) dislocations**, **forward-forward slice boundaries**, and **calendar roll alpha** across Asian currency pairs (**USD/CNH, USD/KRW, USD/SGD, USD/INR, USD/TWD, USD/IDR, USD/MYR, USD/PHP**). The objective is to extract non-directional carry and curvature alpha by exploiting the spread between **quoted outright forward points** and **realized sequential rolling points**, while filtering for calendar turn regulatory liquidity squeezes (quarter-ends, Golden Week, Chuseok, year-end).

##### 2. Asset Classes & Instruments
- **Deliverable FX Forwards & Swaps**: USD/CNH (`CNH1M Curncy`, `CNH3M Curncy`, `CNH6M Curncy`), USD/SGD (`SGD1M Curncy`, `SGD3M Curncy`), USD/HKD (`HKD1M Curncy`, `HKD3M Curncy`).
- **Non-Deliverable Forwards (NDFs)**: USD/KRW (`KWN+1M Curncy`, `KWN1M Curncy`), USD/INR (`IRN+1M Curncy`), USD/TWD (`NTN1M Curncy`), USD/IDR (`IHN+1M Curncy`), USD/MYR (`MRN+1M Curncy`), USD/PHP (`PPN+1M Curncy`).
- **Short-Dated Funding Tenors**: Tom-Next (`TN`), Overnight (`ON`), Spot-Next (`SN`), 1-Week (`1W`), 1-Month (`1M`).
- **Benchmark OIS / Cash Yields**: USD SOFR OIS, CNH Shibor/Hibor, SGD SORA, KRW CD, HKD HIBOR.

##### 3. Pre-Requisite Pikachu Tabs & Engines
- **QuantLib Pricer & Roll Monitor**: `/quantlib` $\rightarrow$ **Roll Monitor Tab** (`src/dash_app/tabs/quantlib_tab.py`).
- **Forward Curve Scanner & Turn Detector**: `src/strategies/fwdscanner.py` (`ForwardScanner`, `run_cross_pair_scan`).
- **CIP Basis & FX Carry Monitor**: `/cross-asset` (Sub-tab 2) & `/fx-carry` (`src/risk/cip_basis_monitor.py`).
- **Piecewise Forward Slicing & Butterfly Curvature Engine**: `src/pricing/rates/butterfly_engine.py` & `src/pricing/rates/singapore_rates_engine.py`.
- **Institutional Portfolio Backtester**: `src/backtest/portfolio_backtester.py` (`PortfolioBacktester` with QuantLib discounting and `RollSpec` execution).

##### 4. Step-by-Step PM Execution Procedure

1. **Step 1: Screen CIP Basis & Dislocated Tenor Slices (`/cross-asset` & `/quantlib`)**:
   - Navigate to `/cross-asset` $\rightarrow$ **CIP Basis Monitor** or execute `ForwardScanner.run_cross_pair_scan()`.
   - Review the **1-Year Rolling Z-Score** across 18 discrete forward tenors (`SN`, `1W`, `2W`, `1M`, `2M`, `3M`, `6M`, `12M`).
   - Flag boundary extremes:
     - **$Z < -1.5\sigma$**: Flagged as **`CHEAP` / `BUY`** (Forward points trade at abnormal discount vs. interest rate parity $\rightarrow$ Receive local carry / Buy swap points).
     - **$Z > +1.5\sigma$**: Flagged as **`RICH` / `SELL`** (Forward points trade at excessive premium $\rightarrow$ Pay local carry / Sell swap points).

2. **Step 2: Inspect Forward-Forward Slices & Curvature (Flies)**:
   - Slicing the forward point term structure into piecewise intervals:
     $$\text{Forward Slices} = [1\text{m}1\text{m}, 3\text{m}3\text{m}, 6\text{m}6\text{m}, 1\text{y}1\text{y}]$$
   - Identify curvature kinks using `ButterflyEngine`:
     $$\text{Fly} = 2 \times \text{Body} - \text{Wing}_1 - \text{Wing}_2$$
   - Act on structural recommendations:
     - **`Receive Fly / Belly (Convex)`**: Middle slice (e.g. 3M) trades too cheap relative to 1M and 6M wings $\rightarrow$ Buy 3M points, sell 1M and 6M.
     - **`Pay Fly / Belly (Concave)`**: Belly is over-extended $\rightarrow$ Sell 3M points, buy 1M and 6M.

3. **Step 3: Evaluate Roll Alpha via Roll Monitor (`/quantlib` $\rightarrow$ Roll Monitor)**:
   - Configure **Pair** (`USDCNH`), **Target Tenor** (`3M`), and **Roll Tenor** (`1M` or `TN`).
   - Click **Compute Roll Analysis** (`#ql-roll-run-btn`).
   - The engine simulates rolling the short tenor over the exact settlement window ($T+2$ spot date to maturity date) and benchmarks against quoted outright points.
   - If **Roll Advantage (pts) $> 0$** and **Diff (bps) $< 0$**: The outright 3M points are paying more discount than the cumulative cost of rolling 1M forward.
   - **Trade Construction**: Sell 3M outright forward points, while systematically buying sequential 1M rolls to capture the net roll advantage.

4. **Step 4: Filter Funding Turns (`src/strategies/turn_detector.py`)**:
   - Check the **Turn Banner** for upcoming calendar turns:
     - Month-end / Quarter-end balance sheet turns (Basel III LCR spikes).
     - Regional holiday funding squeezes (Golden Week for CNH, Chuseok for KRW).
   - If the roll window crosses a turn date, adjust the roll target to harvest the turn jump premium rather than mistaking it for a curve flaw.

5. **Step 5: Institutional Backtest & P&L Attribution (`PortfolioBacktester`)**:
   - Load the trade into `PortfolioBacktester` with realistic roll rules (`RollSpec`).
   - Run daily simulation with QuantLib curve bootstrapping and verify the 4-factor P&L decomposition:
     $$\text{Total PnL} = \text{PnL}_{\text{spot}} + \text{PnL}_{\text{carry}} + \text{PnL}_{\text{shift}} + \mathbf{PnL}_{\text{roll}}$$

##### 5. Quantitative Formulation
- **Annualized Forward Points Premium**:
  $$\text{Prem}_{\text{quoted}} = \left(\frac{\text{Quoted Pts}}{\text{Scale} \times \text{Spot}}\right) \times \left(\frac{360}{\text{Days}}\right) \times 100\%$$
- **Realized Cumulative Roll Points**:
  $$\text{Pts}_{\text{realized}} = \sum_{k=1}^{N_{\text{rolls}}} \text{Pts}_{\text{roll}, k}$$
- **Roll Advantage & Annualized Basis Differential**:
  $$\text{Roll Adv (pts)} = \text{Pts}_{\text{quoted}} - \text{Pts}_{\text{realized}}$$
  $$\text{Diff (bps)} = \left(\text{Prem}_{\text{realized}} - \text{Prem}_{\text{quoted}}\right) \times 10,000$$
- **Covered Interest Parity (CIP) Basis**:
  $$\text{CIP Basis (bps)} = \left(\frac{F - S}{S} \times \frac{360}{\tau} - (r_{\text{quote}} - r_{\text{base}})\right) \times 10,000$$

##### 6. Expected Visual Outputs & PM Decision Framework
- **Plotly Visuals in `/quantlib`**:
  - `ql-roll-diff-fig`: Bar chart of historical Quoted vs. Realized Roll Differential (bps) colored green (positive roll alpha) and red.
  - `ql-roll-multi-fig`: Grouped bar chart comparing Quoted Premium (%) vs. Realized Rolling Premium across tenors (`1W`, `1M`, `3M`, `6M`).
- **Metric Cards**:
  - `Latest Quoted Pts`: Outright benchmark points (e.g. `-431.69`).
  - `Latest Realized Pts`: Cumulative points accrued via sequential rolls.
  - `Diff (bps)`: Net annualized roll spread in basis points.
  - `Roll Adv (pts)`: Pip edge earned by executing the roll strategy over the outright.
- **Roll Table (`ql-roll-output-table`)**:
  - 10-column institutional trade table showing: `Entry Date`, `Spot Date`, `Maturity Date`, `Days`, `N Roll Obs`, `Quoted Pts`, `Quoted Prem (%)`, `Realized Pts`, `Realized Prem (%)`, `Diff (bps)`, `Roll Adv (pts)`.

##### 7. High-Performance Asynchronous Hardening
- **Deferred Initial Execution**: Heavy forward scans, cross-pair sweeps, and multi-tenor roll simulations use `prevent_initial_call=True` to guarantee initial `/quantlib` page load in **<2.0 seconds** (down from >120s).
- **Direct Canonical Store Reads**: When Bloomberg terminals are offline (`is_terminal_available() == False`), `ForwardScanner` bypasses socket timeout retries and reads history directly from the MariaDB canonical store via `HistoryRequest`, executing in **<1.5 seconds**.

---

### Workflow 8.10: Singapore Rates, SORA Term Structure, Cross-Market RV & Trade Structuring Workbench

> [!NOTE]
> **PM Objective / Question**: How do rates and macro portfolio managers formulate, price, and structure Singapore interest rate trades (SORA OIS, USD/SGD Cross-Currency Basis, S$NEER basket differentials, and butterfly curvature) with quantified Risk/Reward (R:R) analytics using the interactive Bloomberg `CURV`/Tradeweb-style workbench?

#### 1. Target Assets & Canonical Symbology
| Asset Class | Instrument / Curve Name | Display Key | Canonical Storage Key | DAO Dataset / Table |
| :--- | :--- | :--- | :--- | :--- |
| **Singapore OIS** | SGD SORA Overnight Index Swap | `SGD-OIS` | `SGD-OIS` | `curve_objects` |
| **US OIS** | USD SOFR Overnight Index Swap | `USD-OIS` | `USD-OIS` | `curve_objects` |
| **Europe OIS** | EUR €STR Overnight Index Swap | `EUR-OIS` | `EUR-OIS` | `curve_objects` |
| **Asia EM Swaps** | Malaysia KLIBOR/OIS, Korea MSB/KTB, China Repo | `MYR-OFFSHORE`, `KRW-OFFSHORE`, `CNH-OFFSHORE` | `curve_objects` | `curve_objects` |
| **FX Basis / Bills** | USD/SGD Cross-Currency Basis, MAS Bills | `USDSGD`, `MAS_BILLS` | `fx_forwards`, `mas_auctions` | `daily_prices` |

#### 2. Input Parameters & Analytical Setup
- **Curve Calibration**: QuantLib Log-linear ZeroCurve with Singapore actual settlement, `Actual/365 Fixed` day-count for SORA, `Actual/360` for USD SOFR and EUR €STR.
- **Forward-Forward Slices**: Discrete compounding forward-forward evaluation:
  $$f(T_1, T_2) = \frac{1}{\tau} \left(\frac{P(t, T_1)}{P(t, T_2)} - 1\right)$$
  Evaluated across standard slices (`1m1m`, `3m3m`, `6m6m`, `1y1y`, `2y1y`, `3y2y`, `5y5y`).
- **S$NEER Basket Weights**: MAS official trade-weighted currency matrix (13 partner economies, normalized to 100%).

#### 3. PM Decision Framework & Trade Structuring Workbench

```
                        ┌────────────────────────────────────────────────────────┐
                        │      🇸🇬 Singapore Rates & SORA Tab (/singapore-rates)   │
                        └──────────────────────────┬─────────────────────────────┘
                                                   │
                ┌──────────────────────────────────┼──────────────────────────────────┐
                ▼                                  ▼                                  ▼
   [SGD Liquidity Stress Model]      [Piecewise Forward Slices vs Basket]   [Cross-Currency Basis (XCCY)]
   - Front spread (ON - 1M)          - SORA Yield vs S$NEER Basket Yield    - Term structure (1M to 10Y)
   - 1M FX Swap CIP dislocation      - Spread (Basket - SORA in bps)        - Currency mode toggle
   - FX Swap roll wall schedule      - Top constituent driver attribution   - MAS drainage pipeline
   - Composite Z & regime badge      - Interactive custom basket weights
                │                                  │                                  │
                └──────────────────────────────────┼──────────────────────────────────┘
                                                   ▼
            ┌────────────────────────────────────────────────────────────────────────┐
            │   🛠️ Interactive Rates RV & Trade Structuring Workbench (Bloomberg CURV)│
            ├────────────────────────────────────────────────────────────────────────┤
            │  1. Multi-Curve Overlay & Arbitrary Spread (Curve B - Curve A in bps)  │
            │  2. Interactive 2s5s10s / 1s3s5s Butterfly Curvature Calculator        │
            │  3. Trade Stager: Legs, Sizing, Net DV01, Carry & Live Risk/Reward     │
            └────────────────────────────────────────────────────────────────────────┘
```

##### 4. Step-by-Step PM Execution Procedure

1. **Step 1: Check SGD Funding Conditions & Rollover Concentration (`/singapore-rates`)**:
   - Inspect the **Dynamic SORA & MAS Curve KPI Cards** (calculated dynamically from live market data, with Zero-Mock compliance).
   - Use the **Singapore Rates Preset Selector** (`id='sg-rates-preset-select'`) to pre-fill canonical RV workbench curve pairs and tenors.
   - Configure **Yield Mode** (`swaps`, `implied_xccy`, `bonds`) to evaluate CIP cross-currency funding spreads computed from DAO forward points.
   - Inspect the **SGD Liquidity Stress Model** banner (`composite_z` score).
   - Check the **FX Swap Rollover Concentration Schedule** (7D/14D/30D upcoming roll wall) and **MAS Bill Net Drainage Pipeline** (4W, 12W, 24W net issuance vs maturity).
   - *Regime Context*: If composite $Z > +1.0\sigma$ (Tightening/Stress), front-end SORA yields trade rich to policy, and FX swap forward points trade at a discount.

2. **Step 2: Inspect Macro Policy Wedges via Forward Slicing**:
   - Review the **Piecewise Forward Sliced Yields vs. S$NEER Basket** table.
   - Contrast `1y1y` and `2y1y` SORA forward yields against the trade-weighted basket.
   - *Trade Rule*: If the forward spread $(\text{Basket} - \text{SORA})$ is $< 70\text{ bps}$ while MAS maintains a $+1.5\%\text{ p.a.}$ appreciation band slope, execute **Receive 1y1y SORA vs Pay 1y1y Basket** to harvest the policy wedge compression.

3. **Step 3: Analyze Curve Curvature via Interactive Butterfly Calculator**:
   - Navigate to the **Interactive Rates RV & Trade Structuring Workbench** at the bottom of the tab.
   - Select curve (`SGD-OIS`), Left Wing ($T_1 = \text{2Y}$), Belly ($T_2 = \text{5Y}$), Right Wing ($T_3 = \text{10Y}$).
   - Click **Calculate Fly**:
     $$\text{Curvature} = 2 \times R_{\text{Belly}} - (R_{\text{Wing1}} + R_{\text{Wing2}})$$
   - If curvature $> +10\text{ bps}$ (belly historically cheap / elevated in yield due to 5Y auction supply concession), stage a **Belly Receiver Fly** (Pay 2Y, Receive $2\times$ 5Y, Pay 10Y).

4. **Step 4: Arbitrary Multi-Market Curve Overlay & Spread**:
   - Select **Base Curve (A)** (e.g. `SGD-OIS`) and **Reference Curve (B)** (e.g. `USD-OIS` or `EUR-OIS`).
   - Toggle **Chart Display Mode**:
     - *Dual Curve Overlay*: Visualizes absolute curve slopes and term inversion.
     - *Spread (B - A in bps)*: Computes exact tenor-by-tenor differential matrix with green/red directional indicators.

5. **Step 5: Stage Trade & Calculate Live Risk/Reward**:
   - In the **Institutional Trade Stager**:
     - Configure **Leg 1**: Action (`RECEIVE`), Curve (`SGD-OIS`), Tenor (`5Y`), Rate (`2.327%`), DV01 (`$25,000/bp`).
     - Configure **Leg 2**: Action (`PAY`), Curve (`USD-OIS`), Tenor (`5Y`), Rate (`3.780%`), DV01 (`$25,000/bp`).
     - Enter PM risk parameters: **Target** (e.g. `28.9 bps`), **Stop-Loss** (e.g. `10.1 bps`), **Holding Horizon** (e.g. `3 Months`).
   - Click **⚡ Evaluate R:R**:
     - The engine evaluates net DV01, carry & roll over holding horizon, expected gain (\$), and max loss (\$).
     - Returns the institutional **Risk/Reward Ratio (R:R)** badge (e.g. `2.86 : 1`).

##### 5. Quantitative Formulation
- **Piecewise Discrete Forward Rate**:
  $$f(T_1, T_2) = \frac{1}{\tau(T_1, T_2)} \left(\frac{P(t, T_1)}{P(t, T_2)} - 1\right)$$
- **Compounded in Arrears SORA**:
  $$R_{\text{comp}}(t, t+D) = \left(\frac{1}{P(t, t+D)} - 1\right) \times \frac{365}{D}$$
- **Duration-Weighted Butterfly Curvature**:
  $$\text{Fly}_{\text{dur}} = R_{\text{belly}} - (w_1 R_{\text{wing1}} + w_3 R_{\text{wing2}}), \quad w_1 = \frac{T_3 - T_2}{T_3 - T_1}, \; w_3 = \frac{T_2 - T_1}{T_3 - T_1}$$
- **Institutional Risk/Reward Ratio**:
  $$\text{Effective Gain} = (\Delta_{\text{target}} + \text{Carry}_{\text{net}}) \times \text{DV01}$$
  $$\text{Effective Loss} = (\Delta_{\text{stop}} - \text{Carry}_{\text{net}}) \times \text{DV01}$$
  $$\mathbf{R:R} = \frac{\Delta_{\text{target}} + \text{Carry}_{\text{net}}}{\Delta_{\text{stop}} - \text{Carry}_{\text{net}}}$$



---

#### Workflow 8.11: Singapore & India Interbank Liquidity, Central Bank Corridors & NDOIS Mispricing

##### 1. User & Persona
- **Primary Persona**: Emerging Markets (EM) & Asia Macro Rates Portfolio Manager, Short-End Money Market Trader, FX Basis / Funding Structurer.
- **Decision Objective**: Gauge interbank funding pressure, track central bank liquidity injection/absorption operations (MAS vs. RBI), identify unsecured-vs-secured spread distortions (WACR vs. TREPS), and trade relative value mispricings in INR NDOIS forward contracts (Spot vs. IMM1-IMM4).

##### 2. Business & Market Context
- **Singapore (MAS Framework)**: Unlike traditional inflation-targeting central banks, the Monetary Authority of Singapore (MAS) executes policy through the trade-weighted **S$NEER exchange rate band**. Domestic short-term rates (SORA) are market-determined and tied via CIP to global rates, while autonomous liquidity shocks are neutralized through MAS Bills issuance to maintain bank reserves around the ~3% Minimum Cash Balance (MCB) target. The MAS Standing Facility maintains a corridor of Reference Rate $\pm 50$ bps.
- **India (RBI Framework)**: The Reserve Bank of India operates a formal policy interest rate corridor centered on the **Policy Repo Rate (6.50%)**, bounded by the non-collateralized **Standing Deposit Facility (SDF, 6.25%)** floor and the collateralized **Marginal Standing Facility (MSF, 6.75%)** ceiling. The **Weighted Average Call Rate (WACR)** is the operating target. Secured funding is dominated by the **Triparty Repo (TREPS)** platform (~75% of volume). When system liquidity is in deficit (banks borrowing via repo/MSF), WACR trades at or above the repo rate; when in surplus, it drifts toward the SDF floor.
- **Trading Relevance**:
  1. *INR NDOIS 1s2s Spread*: Measures the forward slope of the 1Y-to-2Y rate curve. When structural liquidity tightens, the 1s2s spread widens or inverts relative to its fair value regression against the 5Y yield (Model 1s2s = $15.6 \times \text{INR}\_5\text{Y} - 129.27$).
  2. *TREPS vs WACR Spread*: The collateral premium. A widening spread indicates scarcity of sovereign collateral or pressure on non-bank financial institutions (NBFIs) that fund through TREPS rather than the interbank call market.

##### 3. Step-by-Step Practical Walkthrough
1. **Step 1: Open the Interbank Liquidity Monitor**:
   - In the left sidebar, click **RATES** $\rightarrow$ **Interbank Liquidity (SG & IN)** (`/interbank-liquidity`).
   - Select the **Analysis Horizon** (e.g. 90 Days or 1 Year).

2. **Step 2: Inspect Singapore (SGD SORA) Liquidity**:
   - Click the **Singapore (SGD SORA)** tab.
   - Review the **SORA Overnight** headline card and its positioning within the **MAS Standing Facility Corridor** ($0.90\% - 1.90\%$).
   - Examine the **Composite SGD Funding Stress Gauge** ($\approx +0.11\sigma$, Neutral / Balanced).
   - Review the **6-Factor Pillar Breakdown Table**:
     - *Front Spread (ON - 1M)*: Checks for immediate funding tightness.
     - *USD/SGD FX Swap CIP Basis*: Detects cross-currency dollar scarcity.
     - *14D Roll Wall Pressure*: Monitors upcoming liquidity drains from maturing FX swaps.
     - *MAS Bill Weekly Net Drainage*: Quantifies net liquidity withdrawal by MAS.
     - *SORA Slope (2Y - 1M)*: Term-structure carry and liquidity curve slope.
     - *MAS Bill vs SGS Spread*: Credit/liquidity premium between central bank bills and sovereign debt.
   - Analyze the **SORA OIS Term Structure** (1M through 10Y) to evaluate forward hedging costs.

3. **Step 3: Analyze India (INR RBI & WACR) Liquidity**:
   - Click the **India (INR RBI & WACR)** tab.
   - Check the **WACR (Operating Target)** vs. **Repo Rate (6.50%)**:
     - If WACR > Repo, liquidity is in the upper corridor half (deficit condition).
   - Check the **TREPS** rate and the **Collateral Spread** (TREPS - WACR):
     - Normal range is -15 to -25 bps (secured borrowing discount). If TREPS spikes toward WACR, NBFI collateral funding is strained.
   - Check the **RBI Net System Liquidity Position**:
     - Green bar = System Surplus (RBI absorbing via SDF/VRRR).
     - Red bar = System Deficit (RBI injecting via Repo/MSF).
   - Inspect the **INR NDOIS Curve & IMM Term Structure**:
     - Evaluates Spot 1Y, IMM1 (March), IMM2 (June), IMM3 (September), IMM4 (December) forward fixings.
     - Highlights 1s2s slope mispricings vs fair value model.

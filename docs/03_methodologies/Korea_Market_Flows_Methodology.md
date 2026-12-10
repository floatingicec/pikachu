# Korea Market Capital Flows: Stock & Flow Methodology

## 1. Executive Summary

This document establishes the quantitative methodology for tracking Korea capital market flows on the Pikachu Quant Analytics Platform. Capital flow dynamics in South Korea are driven by distinct participant classes operating across cash equities, bonds, derivatives, retail credit, outbound overseas investments, and the offshore ETF/swap hedging channel.

To provide macro portfolio managers with actionable signal generation, data is organized using a **Participant × Stock (Level) vs. Flow (Change)** framework.

---

## 2. Conceptual Framework: Participant × Stock & Flow Matrix

| Participant | 📊 STOCK (Position / Level) | 📈 FLOW (Change / Activity) | Primary Source | Release Timing (KST) |


## 2.1 Live Market Snapshot Series & Canonical Symbology

The dashboard snapshot header tracks 5 macro and cross-asset gauges:

| Metric Name | Canonical Identifier | Asset Class | Expected Range | Description |
|---|---|---|---|---|
| **KOSPI Index** | `KOSPI Index` | Equity | 6,500 ? 7,200 | Seoul Composite Stock Price Index |
| **USDKRW** | `USDKRW Curncy` | FX Spot | 1,350 ? 1,450 | USD/KRW Onshore Foreign Exchange Spot Rate |
| **KTB 10Y** | `KWSW10 Curncy` | Rates / IRS | 3.20% ? 3.80% | Korea 10-Year Interest Rate Swap Benchmark Yield |
| **KOSDAQ** | `KOSDAQ Index` | Equity | 800 ? 950 | KOSDAQ Small-Cap & Technology Index |
| **KRW NDF 1M** | `KWN+1M Curncy` | FX Forward | 1,380 ? 1,480 | USD/KRW 1-Month Offshore Non-Deliverable Forward Outright Rate |

*Storage Invariant*: Swap rates and curve benchmarks stored under `field = 'OHLC'` or `field = 'close_price'` in MariaDB `daily_prices` are sliced and pivoted dynamically by `QueryCoordinator._canonical_slice` and `_public_history` without requiring synthetic transformation.

| **Foreign → Korea Equity** | Foreign ownership % of KOSPI/KOSDAQ market cap | Daily net foreign equity buying by investor type | KRX (`pykrx`) | Same-day ~15:45–18:00 |
| **Foreign → Korea Bonds** | Outstanding foreign KTB/KGB holdings | Daily net foreign bond buying | KRX, FSS | Same-day / Monthly |
| **Foreign Derivatives** | KOSPI 200 futures open interest (OI) by investor | Net futures/options buying, Put/Call ratio | KRX (`pykrx`) | Same-day ~18:00 |
| **Short Selling** | Outstanding short interest, stock lending balance | Daily short selling volume & % of turnover | KRX (`pykrx`) | Same-day |
| **Domestic Retail** | Margin/credit loan balance (신용거래 융자 잔고), Customer deposits (고객예탁금), CMA balance | $\Delta$ margin balance, $\Delta$ deposits, retail net buying | KOFIA (FreeSIS / BOK) | T+1 morning |
| **Domestic Institutional** | Fund AUM by type (Equity, Bond, MMF, Hybrid) | Fund net subscriptions / redemptions | KOFIA (FreeSIS) | T+1 morning |
| **Korea → Overseas (Outbound)** | Total overseas securities custody by country and asset class | Monthly settlement flows, top 50 tickers held/traded | SEIBRO (data.go.kr) | T+1 morning |
| **Lock-Up Expiry** | Scheduled lock-up release shares/notional | Forward lock-up expiry calendar (30/60/90 days) | SEIBRO (data.go.kr) | Published schedule |
| **Offshore ETF / Swap Channel** | Offshore Korea ETF AUM $\rightarrow$ Implied Swap Notional | ETF creation/redemption $\rightarrow$ Dealer rebalance flow | Bloomberg / Wind | Live / Same-day close |
| **Macro Balance of Payments** | FX Reserves, Net IIP Position | BoP capital & financial account portfolio investment | Bank of Korea (ECOS) | Monthly (~6 week lag) |
| **NPS Institutional** | NPS net quarterly/monthly allocation into overseas vs domestic assets | Structural portfolio rebalancing flows | NPS Reports | Monthly (~1 month lag) |
| **Domestic Liquidity** | Call rate (1d), CD (91d), RP rate levels | Rate spreads ($\text{CD} - \text{BOK Base}$), liquidity changes | Bank of Korea (ECOS) | Daily |

---

## 3. Data Channels & Quantitative Formulas

### A. Foreign Cash & Derivatives Flow Channel (KRX)
- **Foreign Ownership Ratio**:
  $$\text{Foreign Share \%} = \frac{\text{Foreign Equity Holdings (Shares)}}{\text{Total Outstanding Shares}}$$
- **Program Trading Net Purchasing**:
  Separates Arbitrage (차익 — index futures vs. cash basket) from Non-Arbitrage (비차익 — directional execution by quantitative funds).

### B. Domestic Retail Leverage & Margin Dynamics (KOFIA / BOK ECOS)
- **Margin Balance Change ($\Delta \text{Margin}$)**:
  $$\Delta \text{Margin}_{t} = \text{Credit Loan Balance}_{t} - \text{Credit Loan Balance}_{t-1}$$
- **Retail Stress Indicator (미수금 Spikes)**:
  Unpaid margin call receivables (미수금) spike when retail positions undergo forced liquidation during market sell-offs.

### C. Offshore Korea ETF & Dealer Swap Hedging Channel
Offshore leveraged ETFs tracking South Korean equity indices (e.g., Direxion Korea Bull 3X `KORU`, NEXT NOTES KOSPI 2X `2033.T`, Huatai-PB KRX Semi `513310.SH`) utilize total return swaps (TRS) or futures to maintain targeted leverage multipliers.

1. **Implied Swap Notional**:
   $$\text{Notional}_{\text{Swap}} = \sum_{i} \Big(\text{AUM}_{i} \times |L_{i}|\Big)$$
   where $L_{i}$ is the leverage multiplier of ETF $i$ (e.g., $L = 3$ for KORU, $L = 2$ for 2033.T).

2. **Estimated Daily Dealer Rebalancing Flow**:
   When index prices move or ETF creation/redemption occurs, dealers holding the opposite swap leg must rebalance cash equity/futures positions at market close:
   $$\text{Dealer Flow}_{t} = \sum_{i} \left[ \text{AUM}_{i, t-1} \times L_{i}(L_{i} - 1) \times R_{\text{KOSPI}, t} + \text{Net Creation}_{i, t} \times L_{i} \right]$$
   where $R_{\text{KOSPI}, t}$ is the daily return of the underlying index.

---

## 4. Release Timing & Staleness Management

| Data Source | Frequency | Typical Availability (KST) | Freshness Badge |
|---|---|---|---|
| **Bloomberg / Wind** | Live / Same-day | Real-time / 17:00 | 🟢 Live / Same-day |
| **KRX (`pykrx`)** | Daily | 18:00 | 🟢 Same-day |
| **KOFIA (FreeSIS)** | Daily | T+1 09:00 | 🟡 T-1 |
| **SEIBRO (data.go.kr)** | Daily | T+1 09:00 | 🟡 T-1 |
| **Bank of Korea (ECOS)** | Monthly / Quarterly | Mid-month (~6 week lag) | 🔵 Monthly |

# China Trade & Capital Flows: 3-Bucket Currency Decomposition Methodology

## 1. Executive Summary

This document details the quantitative methodology for analyzing China's trade balance, exporter FX conversion behavior, cross-border capital flows, and USD/CNH liquidity dynamics. 

Conventional models that evaluate exporter conversion ratios purely via `Bank FX Settlement / Customs Exports` suffer severe structural distortion due to the rapid growth of **Cross-Border RMB Settlement (跨境人民币结算)**, which now accounts for >30% of China's trade. To address this, our platform implements the **3-Bucket Currency Decomposition Methodology** (established by PBOC research, CF40, and CICC Macro).

---

## 2. The 3-Bucket Currency Decomposition Model

Total trade receipts from Chinese export proceeds are decomposed into three non-overlapping channels:

$$\text{Total Export Proceeds} = \text{Direct RMB Receipts} + \text{FX Converted to RMB} + \text{FX Retained}$$

```
                          ┌── 1. Direct RMB Receipts (跨境人民币收款) ── [Bypasses FX Market]
                          │
Total Trade Receipts ─────┼── 2. FX Receipts Converted (银行代客结汇) ─── [Sells USD/EUR → Buys RMB]
                          │
                          └── 3. FX Receipts Retained (外汇留存/存款) ──── [Holds USD Deposits]
```

### Bucket Definitions & Data Mapping:

1. **Direct RMB Receipts (代客货物贸易人民币收入)**:
   - Export proceeds received directly in RMB/CNH.
   - **Source**: SAFE Cross-Border Receipts & Payments (`M0000131` in Wind / `CHXBRMBR Index` in Bloomberg).
   - **FX Market Impact**: No onshore FX conversion occurs. However, if the buyer converted FX to CNH offshore (Hong Kong / Singapore clearing banks), it puts appreciation pressure on **USDCNH** offshore. If funded via **PBOC Currency Swaps** or **Chinese Bank Trade Loans**, it represents RMB credit creation.

2. **FX Receipts Converted (银行代客货物贸易结汇)**:
   - Export proceeds received in FX (USD/EUR/JPY) and explicitly converted to RMB via domestic commercial banks.
   - **Source**: SAFE Bank FX Settlement & Sales (`M0000123` in Wind / `CHFXSETB Index` in Bloomberg).
   - **FX Market Impact**: Pushes **USDCNY** down (onshore RMB appreciation).

3. **FX Receipts Retained (外汇留存)**:
   - Export proceeds received in FX but retained as corporate foreign currency deposits onshore or held in offshore corporate accounts.
   - **Formula**:
     $$\text{FX Retained}_{t} = \text{SAFE FX Receipts for Goods}_{t} - \text{SAFE FX Settlement for Goods}_{t}$$

---

## 3. Key Quantitative Conversion Ratios

### Gauge 1: Pure FX Conversion Propensity (Conditional on Holding FX)
$$\text{Conversion Ratio}_{\text{FX}} = \frac{\text{SAFE Goods FX Settlement}}{\text{SAFE Goods FX Receipts}}$$
- **Baseline Range**: Historical average **55% – 70%**.
- **Trading Interpretation**: Below 55% indicates strong exporter bullishness on USD / reluctance to convert; above 65% signals active USD selling.

### Gauge 2: RMB Settlement Invoicing Share
$$\text{Share}_{\text{RMB}} = \frac{\text{SAFE Goods RMB Receipts}}{\text{SAFE Goods Total Receipts (RMB + FX)}}$$
- **Trading Interpretation**: Tracks structural de-dollarization and trade currency switching.

### Gauge 3: Comprehensive RMB Realization Rate
$$\text{Realization}_{\text{Total}} = \frac{\text{SAFE Goods FX Settlement} + \text{SAFE Goods RMB Receipts}}{\text{Total Trade Receipts (or GACC Exports)}}$$
- **Trading Interpretation**: The primary metric measuring the percentage of total export proceeds ultimately converted to or received in RMB.

### Gauge 4: Cumulative Unconverted Corporate USD Hoard ($B)
$$\text{USD Hoard}_{\text{Cumulative}} = \sum_{t} \Big( \text{GACC Exports}_{t} - \text{SAFE Goods FX Settlement}_{t} \Big)$$
- **Trading Interpretation**: Quantifies the latent USD selling pressure. When this pool accumulates to historic highs, narrowing interest rate differentials ($\text{USD}_{\text{Onshore}} - \text{SOFR}$) or spot CNH breakouts trigger forced corporate conversions (**结汇潮**), accelerating CNH appreciation.

---

## 4. Multi-Tier Failover Pipeline Architecture

To guarantee data availability across local and cloud environments, data fetching strictly routes through a 4-tier provider failover chain before populating the `ChinaFlowsDAO`:

1. **Tier 1 — Wind EDB**: Primary high-frequency EDB codes (`M0000123`, `M0000130`, `M0000131`, `S0000001`, `M0000008`).
2. **Tier 2 — Bloomberg API**: Standard tickers (`CHFXSETB Index`, `CHXBFXRC Index`, `CHTRBAL Index`, `CNFXPOS Index`).
3. **Tier 3 — AkShare**: Open-source public scrapers (`ak.macro_china_trade_co()`, `ak.macro_china_fx_reserves()`).
4. **Tier 4 — Crawl4AI**: LLM-powered dynamic web parser using Gemini for parsing SAFE / PBOC HTML press releases.

# China Trade & Capital Flows — Design Specification

## Overview

The **China Trade & Capital Flows** module provides a quantitative dashboard tab and unified data engine for monitoring China's trade balance, exporter foreign exchange conversion dynamics, PBOC/SAFE balance of payments, and onshore/offshore USD/CNH liquidity.

It integrates the **3-Bucket Currency Decomposition Model** to eliminate distortions caused by cross-border RMB trade settlement, and strictly enforces the project's **Unified DAO Architecture** (`ChinaFlowsDAO`).

---

## 1. Unified DAO Architecture (`ChinaFlowsDAO`)

All UI components and analytical pipelines interface with the system through the abstract `ChinaFlowsDAO` interface defined in `src/core/dao.py`. The DAO manages caching in DuckDB (`data/db/china_flows.duckdb`) and coordinates failover across 4 data providers.

### Component Structure:

```
src/
├── core/
│   └── dao.py                   # Adds ChinaFlowsDAO abstract class & ConcreteDuckDBChinaFlowsDAO
├── data/
│   └── china_flows/
│       ├── __init__.py          # Public API
│       ├── models.py            # Dataclasses (FlowDataPoint, CurrencyBucketDecomposition)
│       ├── cache.py             # DuckDB caching layer & staleness monitor
│       ├── wind_fetcher.py      # Tier 1: Wind EDB series fetcher
│       ├── bbg_fetcher.py       # Tier 2: Bloomberg API wrapper
│       ├── akshare_fetcher.py   # Tier 3: AkShare open-source fetcher
│       └── crawl4ai_fetcher.py  # Tier 4: Crawl4AI LLM dynamic web parser with Gemini
└── dashboard/
    └── china_flows_tab.py       # Streamlit View calling ChinaFlowsDAO
```

---

## 2. Quantitative Indicators & Data Plan

| Category | Indicator / Formula | Data Source (Tier 1 → Tier 4) | Frequency |
|---|---|---|---|
| **Exporter FX Conversion** | Narrow Ratio: $\frac{\text{Bank FX Settlement}}{\text{Foreign Currency Receipts}}$ | SAFE / Wind `M0000123` / BBG `CHFXSETB` | Monthly |
| **RMB Trade Invoicing** | RMB Share: $\frac{\text{RMB Receipts}}{\text{Total Trade Receipts}}$ | SAFE / Wind `M0000131` / BBG `CHXBRMBR` | Monthly |
| **Comprehensive Realization** | Realization Rate: $\frac{\text{Bank FX Settlement} + \text{RMB Receipts}}{\text{Total Receipts}}$ | Derived by `ChinaFlowsDAO` | Monthly |
| **Corporate USD Hoard** | Cumulative $\sum (\text{GACC Exports} - \text{SAFE FX Settlement})$ | GACC + SAFE / Wind / BBG | Monthly |
| **Customs Trade (GACC)** | Exports, Imports, Trade Surplus (USD & CNH), Destinations, Sectors | GACC / Wind `S0000001` / AkShare | Monthly |
| **PBOC / SAFE Liquidity** | PBOC FX Purchase Position (外汇占款), SAFE FX Reserves, HK CNH Pool | PBOC / SAFE / HKMA / Wind / BBG | Monthly |
| **Balance of Payments** | BoP Current Account, Capital/Financial Account, FDI net flows | SAFE / Wind / BBG / Crawl4AI | Quarterly |
| **Funding & Spreads** | Onshore USD Deposit Rate vs SOFR spread | PBOC / Federal Reserve / BBG / Wind | Daily |

---

## 3. Provider Failover Engine (4-Tier Chain)

When `ChinaFlowsDAO.refresh_stale_series()` is invoked, each fetcher attempts provider execution in sequence:

1. **Tier 1 (Wind EDB)**: High-speed local WindPy session.
2. **Tier 2 (Bloomberg)**: Local blp session.
3. **Tier 3 (AkShare)**: Native Python web scrapers.
4. **Tier 4 (Crawl4AI)**: Async Playwright + Gemini LLM parser for direct HTML page extraction from SAFE/PBOC websites.

Data is stored in `china_flows.duckdb` with `as_of_timestamp` and `source` metadata.

---

## 4. Streamlit Dashboard Layout (`china_flows_tab.py`)

Single Mega-Tab with 6 collapsible sections:
- **① Executive Snapshot**: Headline USDCNH, CNH NDF, Monthly Surplus, Net Settlement, FX Reserves.
- **② Exporter FX Conversion & Bank Settlement (SAFE)**: 3-Bucket Currency Stack, Narrow vs Comprehensive Conversion chart, USD Hoard pool.
- **③ Customs Trade Breakdown (GACC)**: Surplus, Export/Import YoY growth, Destination treemap (US, EU, ASEAN), Sector breakdown.
- **④ PBOC & SAFE FX Liquidity**: PBOC FX Purchase Position line chart, FX Reserves & Gold stacked area, HK CNH Deposit Pool.
- **⑤ Balance of Payments (BoP)**: Quarterly Current Account vs Capital Account bars, Net FDI line chart.
- **⑥ USDCNH Liquidity & Signal Overlay**: Onshore USD rate vs SOFR spread chart, USD Hoard vs USDCNH spot level overlay.

---

## 5. Verification & Testing Plan

1. **DAO Unit Tests**: Test `ChinaFlowsDAO` implementation with mocked data providers.
2. **Failover Integration Test**: Simulate Wind/BBG offline states and verify automatic fallback to AkShare and Crawl4AI.
3. **Dashboard Load Test**: Confirm `render_china_flows_tab()` loads cleanly in Streamlit with freshness badges.

# Pikachu: Economics Dashboard Tab Plan
**New Tab 13: 🌍 Economics Dashboard**

---

## Overview

Port Fincept's economics data layer into a dedicated Pikachu tab. Covers global macro indicators from 6 free/open sources — no Bloomberg required. Directly useful for macro PM scenario building, CFETS model inputs, and cross-country rate analysis.

---

## Source Assessment

### ✅ Port These (Working, High Value)

| Source | File | Lines | API Key | Key Data |
|--------|------|-------|---------|----------|
| **FRED** | [`fred_data.py`](u:/Fincept/fincept-qt/scripts/fred_data.py) | 354 | 🔑 Free (stlouisfed.org) | 800K+ series: GDP, CPI, PCE, NFP, M2, SOFR, Fed Funds, yield curve |
| **World Bank** | [`worldbank_data.py`](u:/Fincept/fincept-qt/scripts/worldbank_data.py) | 688 | ❌ None | GDP, inflation, unemployment, current account, debt/GDP — 200 countries |
| **IMF** | [`imf_data.py`](u:/Fincept/fincept-qt/scripts/imf_data.py) | 633 | ❌ None | BOP, IFS exchange rates, WEO forecasts, government finance |
| **OECD** | [`oecd_data.py`](u:/Fincept/fincept-qt/scripts/oecd_data.py) | 1247 | ❌ None | CLI, leading indicators, inflation expectations, G10 comparisons |
| **ECB** | [`ecb_data.py`](u:/Fincept/fincept-qt/scripts/ecb_data.py) | 364 | ❌ None | EUR yield curve (AAA/all), ECB FX reference rates, Eurozone BOP |
| **AKShare China** | [`akshare_economics_china.py`](u:/Fincept/fincept-qt/scripts/akshare_economics_china.py) | 518 | ❌ None | GDP, CPI, PMI, M2, LPR, SHIBOR, FX reserves, trade balance |

### ❌ Skip (Broken/Fragile)

| Source | File | Reason |
|--------|------|--------|
| AKShare Global | [`akshare_economics_global.py`](u:/Fincept/fincept-qt/scripts/akshare_economics_global.py) | Explicitly deprecated — all 45 endpoints non-functional |
| Economic Calendar | [`economic_calendar.py`](u:/Fincept/fincept-qt/scripts/economic_calendar.py) | Selenium scraper of Forex Factory — too fragile, requires Chrome driver |

---

## Adaptation Required

All 6 source files use a CLI JSON-stdout protocol for Qt/C++ integration. Need to:
1. Strip `sys.argv` / `print(json.dumps(...))` / `sys.exit()` wrappers
2. Expose clean Python functions returning `pd.DataFrame`
3. Normalize to Pikachu schema: `datetime` index, numeric columns
4. Add `@st.cache_data(ttl=3600)` decorators for Streamlit performance
5. ECB uses `asyncio`/`aiohttp` — wrap with `asyncio.run()` for sync Streamlit calls

---

## New Files Structure

```
u:/PythonN/economics/
    __init__.py
    fred_loader.py          # from fred_data.py — strip CLI, add cache
    worldbank_loader.py     # from worldbank_data.py — strip CLI, add cache
    imf_loader.py           # from imf_data.py — strip CLI, add cache
    oecd_loader.py          # from oecd_data.py — strip CLI, add cache
    ecb_loader.py           # from ecb_data.py — strip CLI, wrap async
    china_loader.py         # from akshare_economics_china.py — strip CLI
```

---

## Tab Design: 🌍 Economics Dashboard (Tab 13)

### Sub-tabs

```
🇺🇸 FRED  |  🌍 World Bank  |  💰 IMF  |  📊 OECD  |  🇪🇺 ECB  |  🇨🇳 China Macro
```

---

### Sub-tab 1: 🇺🇸 FRED

**Curated series for macro PMs** (pre-loaded quick access):

| Category | Series ID | Description |
|----------|-----------|-------------|
| **Rates** | FEDFUNDS | Fed Funds Rate |
| | DGS2, DGS10, DGS30 | 2Y/10Y/30Y Treasury yields |
| | T10Y2Y | 10Y-2Y spread (recession indicator) |
| | SOFR | SOFR overnight rate |
| **Inflation** | CPIAUCSL | CPI All Items |
| | CPILFESL | Core CPI (ex food/energy) |
| | PCEPI, PCEPILFE | PCE / Core PCE (Fed target) |
| **Growth** | GDP, GDPC1 | Nominal / Real GDP |
| | PAYEMS | Nonfarm Payrolls |
| | UNRATE | Unemployment Rate |
| **Money** | M2SL | M2 Money Supply |
| | WALCL | Fed Balance Sheet |
| | DEXUSEU, DEXJPUS, DEXCHUS | USD/EUR, USD/JPY, USD/CNY |

**UI:**
```
[Quick Series: Fed Funds ▼]  OR  [Custom Series ID: ___________]
[Start Date]  [End Date]  [Frequency: Monthly ▼]  [Transform: None ▼]

[▶ Fetch]

Chart: line chart with recession shading (USREC series overlay)
Table: last 24 observations
[📥 Export CSV]  [➕ Add to Universe]  [🔮 Push to Scenario]
```

---

### Sub-tab 2: 🌍 World Bank

**Country comparison dashboard:**

```
[Indicator: GDP Growth ▼]  [Countries: China, USA, Japan, Germany, India ▼]
[Year Range: 2000 → 2024]

[▶ Fetch]

Chart: multi-line or bar chart by country
Table: pivot (countries × years)
[📥 Export]
```

**Pre-built indicator groups:**
- **Growth:** GDP growth, GDP per capita, GNI
- **Inflation:** CPI, GDP deflator
- **External:** Current account % GDP, FX reserves, trade balance
- **Debt:** Government debt % GDP, external debt
- **Commodities (Pink Sheet):** Brent, WTI, Gold, Copper, Wheat, Corn

---

### Sub-tab 3: 💰 IMF

**Balance of Payments + IFS:**

```
[Database: BOP ▼]  [Indicator: Current Account ▼]  [Country: China ▼]
[Frequency: Annual ▼]  [Start: 2010]

[▶ Fetch]

Chart + Table
```

**Key databases:**
- **BOP** — Balance of Payments (current account, capital flows, FDI)
- **IFS** — International Financial Statistics (exchange rates, reserves, money)
- **WEO** — World Economic Outlook (GDP forecasts, inflation forecasts)
- **GFSR** — Global Financial Stability (credit, leverage, risk)

---

### Sub-tab 4: 📊 OECD

**Leading indicators + G10 comparisons:**

```
[Dataset: CLI ▼]  [Countries: G7 ▼]  [Frequency: Monthly ▼]

[▶ Fetch]

Chart: CLI amplitude-adjusted (leading indicator of turning points)
Table: latest values + 3M change
```

**Key datasets:**
- **CLI** — Composite Leading Indicators (turning point signals)
- **UNEMP** — Harmonized unemployment rates
- **CPI** — Harmonized CPI (cross-country comparable)
- **MEI** — Main Economic Indicators
- **OECD_IRTS** — Interest rates

---

### Sub-tab 5: 🇪🇺 ECB

**EUR yield curve + FX reference rates:**

```
[Data Type: Yield Curve ▼]

--- Yield Curve ---
[Rating: AAA ▼]  [Type: Spot Rate ▼]

[▶ Fetch]

Chart: EUR yield curve (3M → 30Y)
Table: full maturity ladder

--- FX Reference Rates ---
[▶ Fetch Daily Rates]
Table: EUR/USD, EUR/JPY, EUR/GBP, EUR/CNY, EUR/SGD, EUR/HKD...

--- Balance of Payments ---
[Country: US ▼]  [Frequency: Monthly ▼]
```

**Direct integration with Pikachu QuantLib tab:**
- ECB yield curve → feed into EUR IR curve builder (Tab 5)
- Button: "📐 Send to QuantLib" → pre-fills EUR curve data

---

### Sub-tab 6: 🇨🇳 China Macro

**AKShare China economics — 54 fast endpoints:**

```
[Category: Monetary Policy ▼]  [▶ Fetch]

Chart + Table
```

**Pre-grouped categories:**

| Category | Endpoints | Key Indicators |
|----------|-----------|----------------|
| **GDP & Growth** | gdp, gdp_yearly | Quarterly GDP, YoY growth |
| **Inflation** | cpi, ppi | CPI, PPI monthly |
| **PMI** | pmi, non_man_pmi, cx_pmi_yearly | Manufacturing + Services PMI |
| **Monetary Policy** | shibor_all, lpr, reserve_requirement_ratio, money_supply | SHIBOR, LPR, RRR, M1/M2 |
| **Trade** | hgjck (customs) | Exports/Imports YoY |
| **FX & Reserves** | fx_reserves_yearly, fx_gold, rmb | FX reserves, gold, CNY fixing |
| **Real Estate** | real_estate, new_house_price | Property investment, prices |
| **Labor** | urban_unemployment | Urban unemployment rate |
| **HK Data** | hk_cpi, hk_rate_of_unemployment, hk_trade_diff_ratio | HK macro indicators |

**Direct integration with Pikachu CFETS tab (Tab 8):**
- LPR, SHIBOR, M2 → feed into CFETS model inputs
- Button: "🇨🇳 Send to CFETS" → pre-fills CFETS model parameters

---

## Cross-Tab Integration Points

```
Economics Tab (13)
    ├── FRED series → Variable Workshop (Tab 3) "Add to Universe"
    ├── FRED series → Scenario Planner (Tab 6) "Push as shock asset"
    ├── ECB yield curve → QuantLib Pricer (Tab 5) "Send to EUR curve"
    ├── China Macro → CFETS Model (Tab 8) "Send to CFETS inputs"
    └── Any series → Signal Radar (Tab 10) "Add to universe for signals"
```

---

## Dependencies

```bash
# All already available or trivially installable:
pip install requests pandas  # already installed
pip install aiohttp          # for ECB async — new dep
pip install akshare          # for China macro — new dep (also needed for Phase 4)
# FRED: free API key from https://fred.stlouisfed.org/docs/api/api_key.html
# Add to cfg_base.py: FRED_API_KEY = "..."
```

---

## Implementation Todo

- [ ] Create `u:/PythonN/economics/` directory + `__init__.py`
- [ ] Port `fred_loader.py` — strip CLI, add `@st.cache_data`, curated series dict
- [ ] Port `worldbank_loader.py` — strip CLI, add country/indicator helpers
- [ ] Port `imf_loader.py` — strip CLI, add database/indicator helpers
- [ ] Port `oecd_loader.py` — strip CLI, add dataset helpers
- [ ] Port `ecb_loader.py` — strip CLI, wrap `asyncio.run()` for sync calls
- [ ] Port `china_loader.py` — strip CLI, group 54 fast endpoints by category
- [ ] Add `FRED_API_KEY` to `cfg_base.py`
- [ ] Write `render_economics_tab()` in `pikachu.py` with 6 sub-tabs
- [ ] Add "Send to QuantLib" button in ECB sub-tab
- [ ] Add "Send to CFETS" button in China Macro sub-tab
- [ ] Add "Add to Universe" button in FRED sub-tab
- [ ] Add Tab 13 to main navigation in `pikachu.py`
- [ ] Test each source with 3 representative queries

---

## Revised Priority Order

Given your interest in the economics tab, insert it as **Phase 2.5** (after Vision Quant, before AI Quant Lab):

```
Phase 1: Vision Quant (Tab 11)          ← chart pattern scorer
Phase 2: Economics Dashboard (Tab 13)   ← NEW — FRED/WB/IMF/OECD/ECB/China
Phase 3: AI Quant Lab (Signal Radar ML) ← qlib ML models
Phase 4: Multi-LLM Personas             ← Buffett/Soros/etc + Alpha Arena
Phase 5: Free Data Connectors (Tab 12)  ← yfinance + akshare market data
```

Note: Phase 5 (yfinance + akshare market data) and Phase 2 (AKShare China economics) share the `akshare` dependency — install once, use in both.

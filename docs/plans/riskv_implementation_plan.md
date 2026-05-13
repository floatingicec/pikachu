# RiskV: Pre-Trade Analytics Tab Implementation Plan

**Created:** April 25, 2026
**Updated:** April 25, 2026 (after Pricer V4 analysis)
**Status:** Implementation Started
**Inspired by:** RiskVal RVFI + RVPortfolio, Aurel BGC, Bloomberg

---

## 1. Overview

**RiskV** is a new tab (Tab 11) in the Pikachu Dashboard for pre-trade analytics, providing cross-asset relative value analysis, carry calculations, bucket risk, scenario what-if, and signal ensemble capabilities.

### Key Design Decisions
| Item | Decision |
|------|----------|
| **New Tab** | RiskV (Tab 11, after Signal Radar) |
| **Database** | Dual: MariaDB (persistent) + DuckDB (file-based, daily sync) |
| **DB Name** | `riskv` in MariaDB, `riskv.duckdb` file |
| **Data Sync** | Daily batch from MariaDB to DuckDB |
| **Curve Construction** | **QuantLib** (NOT Bloomberg XLL) |
| **Bloomberg Role** | Source of raw rates only (deposits, swaps, forwards) |
| **Reference Data** | Statics table (503 curves) + curve index → Bloomberg curve ID |

---

## 2. RiskV Architecture

```
Bloomberg API (raw rates for tickers)
         ↓
   Raw Rate Data (deposits, swaps, forwards)
         ↓
   QuantLib IRCurve.build()  ← ir_curves.py
         ↓
   Curve Object (zero rates, discount factors, forwards)
         ↓
   ┌─────────────────────────────────────────────┐
   │  RiskV Analytics Engine  (rv_analyzer.py)   │
   │  ├── Curve Spreads (2s10s, 5s30s, butterfly)│
   │  ├── Forward Rates (par, zero, forward)      │
   │  ├── Carry-to-Risk                          │
   │  ├── Forward Parity Deviation               │
   │  └── Z-Score (rolling 252-day)              │
   └─────────────────────────────────────────────┘
         ↓
   MariaDB (persist) + DuckDB (fast query)
         ↓
   RiskV Tab UI (5 sub-tabs)
```

---

## 3. Data Flow: Pricer V4 vs RiskV

### Pricer V4 (Excel + Bloomberg XLL)
```
Bloomberg API
    ↓
_xll.BCurve(CurveIndex=490)  ← Returns 31 instruments for USD.SOFR curve
    ↓
_xll.BCurveStrip()  ← Strips instruments from Bloomberg
    ↓
Excel Formula Layer  ← Forward rates, spreads, carry
```

### RiskV (Python + QuantLib + Bloomberg API)
```
Bloomberg API (get raw rates for known tickers)
    ↓
QuantLib IRCurve.build()  ← Build from rates
    ↓
ir_curves.py CurveSet  ← Curve object with zero rates, forwards
    ↓
rv_analyzer.py  ← Spreads, carry, z-scores
```

---

## 4. Curve Construction Reference (from Pricer V4)

### USD.SOFR Curve Instruments (as of 2023-12-22)
| Tenor | Type | Bloomberg Ticker | Rate |
|-------|------|-----------------|------|
| 1D | CASH | SRFXON3 Index | 1.70077 |
| 1W | SWAP | SFSNT1Z BGNL Curn | 1.67958 |
| 2W | SWAP | SFSNT2Z BGNL Curn | 1.67779 |
| 1M | SWAP | SFSNTA BGNL Curnc | 1.66223 |
| 2M | SWAP | SFSNTB BGNL Curnc | 1.67396 |
| 3M | SWAP | SFSNTC BGNL Curnc | 1.67333 |
| ... | ... | ... | ... |
| 2Y | SWAP | SFSNT2 BGNL Curnc | 1.12194 |
| 3Y | SWAP | SFSNT3 BGNL Curnc | 1.02232 |
| 5Y | SWAP | SFSNT5 BGNL Curnc | 1.00727 |
| 10Y | SWAP | SFSNT10 BGNL Curnc | ... |
| 30Y | SWAP | SFSNT30 BGNL Curnc | ... |

### Key Curves (from Pricer V4 Statics)
| Curve ID | Curve Name | Index | Currency | SubType |
|----------|------------|-------|----------|---------|
| 490 | USD.SOFR | 490 | USD | OIS |
| 234 | CHF.OIS | 234 | CHF | OIS |
| 159 | AUD.OIS | 159 | AUD | OIS |
| 141 | GBP.OIS | 141 | GBP | OIS |
| 133 | EUR.OIS | 133 | EUR | OIS |
| 145 | HKD.OIS | 145 | HKD | OIS |
| 42 | USD.OIS | 42 | USD | OIS |
| 228 | CNY.OIS | 228 | CNY | OIS |
| 195 | JPY.OIS | 195 | JPY | OIS |
| 527 | SGD.SORA | 527 | SGD | OIS |

### OIS Curves Available (23 total)
AUD.OIS, CAD.OIS, CHF.OIS, CNY.OIS, COP.OIS, DKK.OIS, EUR.OIS, GBP.OIS, HKD.OIS, IDR.OIS, INR.OIS, JPY.OIS, MYR.OIS, NZD.OIS, PLN.OIS, RUB.OIS, SEK.OIS, SGD.SORA, THB.OIS, USD.OIS, USD.SOFR

### 3M Curves Available (41 total)
AED.3m, ARS.3m, AUD.3m, BGN.3m, CAD.3m, CHF.3m, CNY.3m, EUR.3m, GBP.3m, HKD.3m, JPY.3m, KRW.3m, NZD.3m, SGD.3m, USD.3m, ZAR.3m, etc.

---

## 5. Bloomberg Ticker Mapping (ir_curves.py existing)

Current `_get_currency_config()` in ir_curves.py:

| Currency | Deposit Tickers | Swap Tickers |
|----------|----------------|--------------|
| **USD** | USD0001W, USD0001M, USD0003M... | USDSRI1Y, USDSRI2Y... |
| **HKD** | HKDRONDF, HKD1WDF, HKD3MDF... | HKD1YS, HKD2YS... |
| **CNH** | CNHRDON, CNH1WDF, CNH3MDF... | CNH1YS, CNH2YS... |
| **EUR** | EUR001W, EUR003M... | EURIBOR1Y, EURIBOR2Y... |
| **SGD** | SGD1M, SGD3M... | SGD1YS, SGD2YS... |

### Gap: Statics (503 curves) vs ir_curves config (5 currencies)
- ir_curves.py has hardcoded tickers for 5 currencies
- Pricer V4 Statics has 503 curves with Bloomberg curve indices
- **Need to build a curve registry mapping curve_id → Bloomberg tickers**

---

## 6. Sub-Tab Specifications

### Sub-Tab 1: RV Monitor (Relative Value)

**Features:**
- Curve spreads: 2s10s, 5s30s steepener/flattener, butterfly (2s5s10s)
- Cross-asset basis: bonds vs swaps
- FX carry spread: USD/CNH, USD/HKD vs SOFR
- Z-Score monitor: current spread vs historical ±2σ

**Implementation:**
- Use `ir_curves.py`: `IRCurve.get_forward_rate_tenor()`, `get_interest_rate_differential()`
- Use `ir_curves.py`: `CurveSet`, `build_all_curves()`
- **Bloomberg API** to fetch raw rates for tickers

**Outputs:**
- Spread table with live/current/historical z-score
- Heatmap of all spread pairs
- Alert notifications for extreme readings (±2σ)

---

### Sub-Tab 2: Carry Analyzer

**Features:**
- Forward parity deviations: USD/CNH, USD/HKD, USD/JPY, USD/SGD
- Carry-to-risk ratio: annualized carry ÷ volatility
- Rollover cost projection
- Financing matrix by asset class

**Reuses:**
- `fwdscanner.py`: `ForwardScanner.run_analysis()` - carry spread, z-score
- `ir_curves.py`: `get_fx_forward_points()`

**Formulas:**
```
Forward Parity Deviation = (F - S) / S × 10000 (bps)
Carry-to-Risk = (Annualized Carry) / (20-day Vol)
Rollover Cost = (Next Contract Price - Current Spot) × Days to Expiry
```

---

### Sub-Tab 3: Bucket Risk Dashboard

**Features:**
- DV01 by tenor bucket: 0-2Y, 2-5Y, 5-10Y, 10Y+
- Duration & Convexity by position
- Factor Risk Attribution: Rates, FX, Credit, Equity, Vol
- Greeks aggregation: Delta, Gamma, Vega, Theta

**Reuses:**
- `s_data_analysis.py`: `var_historical()`, `var_parametric()`, `var_cornish_fisher()`
- `s_data_analysis.py`: `cvar()`, `expected_shortfall_es()`
- `ir_curves.py`: `CurveSet` for IR calculations

---

### Sub-Tab 4: Scenario What-If Engine

**Features:**
- Shock scenarios: +100bps rates, +5% FX, +200bps credit spreads
- Correlation stress: what if correlations → 1.0
- Historical scenarios: 2008 GFC, COVID March 2020, 2022 rates shock
- Custom scenarios via sliders

**Reuses:**
- `scenario_engine.py`: `ScenarioShock`, `TradeIdea`, `ScenarioResult`
- `scenario_pricer.py`: `price_trade()`
- `scenario_optimizer.py`: `rank_trades()`

---

### Sub-Tab 5: Signal Ensemble

**Features:**
- Ensemble score: weighted combination of 7 strategies
- Confidence weighting by regime
- Live price tracking for signal exit alerts
- Risk-adjusted position sizing

**Reuses:**
- `signal_engine.py`: `SignalEngine.run_all_strategies()`
- `signal_db.py`: `save_signal()`, `get_active_signals()`, `get_equity_curve()`
- `signal_planner.py`: `signals_to_trade_ideas()`

---

## 7. Database Schema

### 7.1 MariaDB: `riskv` Database

| Table | Purpose |
|-------|---------|
| `market_day_count_conventions` | Day count conventions by market/instrument |
| `benchmark_rates` | Benchmark rates (SOFR, EURIBOR, HIBOR, etc.) + Bloomberg tickers |
| `ir_deposits` | Raw deposit rates by ccy/tenor |
| `ir_swaps` | Raw swap rates by ccy/tenor |
| `ir_curves` | Computed zero rates, discount factors |
| `curve_registry` | **NEW: 503 curves from Pricer V4 Statics** |
| `fx_forwards` | FX forward points by pair/tenor |
| `fx_carry_analysis` | Carry z-scores, basis analysis |
| `scenarios` | Scenario definitions |
| `scenario_shocks` | Shock instruments/values per scenario |
| `trade_ideas` | Trade candidates |
| `scenario_results` | P&L per trade × scenario |
| `trade_scenario_summary` | Expected P&L, Sharpe per trade |
| `risk_metrics` | VaR/CVaR time-series |
| `vol_surfaces` | ATM/RR/BF volatility surfaces |

### 7.2 DuckDB: `riskv.duckdb` (File-based)

Mirrors the analytical tables from MariaDB for fast in-process queries.

**Sync Strategy:** Daily batch sync from MariaDB to DuckDB.

---

## 8. Day Count Conventions (Market Standards)

| Market | Money Market | IR Swaps | Govt Bonds |
|--------|-------------|----------|------------|
| **USD** | Actual/360 | Actual/360 (Semiannual) | Actual/Actual |
| **EUR** | Actual/360 | Actual/360 (Annual) | 30E/360 |
| **GBP** | Actual/365F | Actual/365F (Semiannual) | Actual/Actual |
| **JPY** | Actual/365F | Actual/365F (Semiannual) | Actual/365F |
| **HKD** | Actual/365F | Actual/365F (Semiannual) | Actual/365F |
| **CNH** | Actual/360 | Actual/365F | Actual/365F |
| **SGD** | Actual/365F | Actual/365F (Semiannual) | Actual/Actual |
| **AUD** | Actual/365F | Actual/365F (Semiannual) | Actual/Actual |
| **CHF** | Actual/360 | Actual/360 (Annual) | 30/360 |

---

## 9. Curve Construction: QuantLib Method

### Step 1: Get raw rates from Bloomberg API
```python
# Example: USD.SOFR curve
bloomberg.get_rates([
    'SRFXON3 Index',   # Overnight
    'SFSNT1Z BGNL Curn', 'SFSNT2Z BGNL Curn',  # 1W, 2W
    'SFSNTA BGNL Curnc', ..., 'SFSNT30 BGNL Curnc'  # 1M to 30Y
])
```

### Step 2: Build QuantLib IRCurve
```python
from ir_curves import IRCurve, Currency

# Using ir_curves.py existing method
curve = IRCurve(
    ccy=Currency.USD,
    market_data=rate_data,  # from Bloomberg
    config=currency_config  # from _get_currency_config()
)
curve.build()
```

### Step 3: Extract analytics
```python
# Spread calculations
spread_2s10s = curve.get_zero_rate_tenor('10Y') - curve.get_zero_rate_tenor('2Y')
forward_5y = curve.get_forward_rate_tenor('5Y', '10Y')  # 5y forward 5y

# Discount factors
df_10y = curve.get_discount_factor(date(2034, 12, 22))
```

---

## 10. Implementation Phases

### Phase 1: Core Infrastructure ✅
- [x] Create riskv database schema in MariaDB
- [x] Extend s_data_load.py with DuckDB support
- [x] Create riskv_db.py for database initialization
- [x] Pre-populate market_day_count_conventions and benchmark_rates
- [x] Implement daily sync function MariaDB → DuckDB

### Phase 2: Curve Construction (NEW - Pricer V4 Discovery)
- [ ] **Build curve_registry table** from Pricer V4 Statics (503 curves)
- [ ] **Update ir_curves.py** to use Bloomberg API for raw rates
- [ ] **Verify QuantLib curve building** matches Pricer V4 outputs
- [ ] **Implement historical curve** (T-22, T-252) for z-score

### Phase 3: RV Monitor + Carry Analyzer
- [ ] Create rv_analyzer.py for RV analytics
- [ ] Implement Curve Spread calculations
- [ ] Implement Carry-to-Risk calculations
- [ ] Build RV Monitor UI (sub-tab 1)
- [ ] Build Carry Analyzer UI (sub-tab 2)

### Phase 4: Bucket Risk + Scenario What-If
- [ ] Build Bucket Risk Dashboard UI (sub-tab 3)
- [ ] Wire scenario_engine.py to RiskV
- [ ] Build Scenario What-If Engine UI (sub-tab 4)

### Phase 5: Signal Ensemble
- [ ] Build Signal Ensemble UI (sub-tab 5)
- [ ] Integrate signal_engine.py
- [ ] Full RiskV tab integration in pikachu.py

---

## 11. File Inventory

### New/Modified Files
| File | Status | Purpose |
|------|--------|---------|
| `riskv_db.py` | ✅ Done | Database initialization and seed data |
| `rv_analyzer.py` | ✅ Done | RV analytics engine |
| `pikachu.py` | ✅ Done | RiskV tab (Tab 11) |
| `s_data_load.py` | ✅ Done | DuckDB support |
| `ir_curves.py` | ⚠️ Gap | Needs Bloomberg API integration |
| `curve_registry.py` | 🔴 New | 503 curves from Pricer V4 Statics |

### Reused Files
| File | Usage |
|------|-------|
| `ir_curves.py` | Curve building, forward rates |
| `fwdscanner.py` | Carry analysis, forward points |
| `s_data_analysis.py` | VaR, CVaR, stress tests |
| `scenario_engine.py` | Scenario shocks, trade ideas |
| `scenario_pricer.py` | P&L calculation |
| `scenario_optimizer.py` | Trade ranking |
| `signal_engine.py` | 7 strategies |
| `signal_db.py` | Signal persistence |
| `signal_planner.py` | Signal → Trade conversion |

---

## 12. Code Reuse Map

| RiskV Feature | Source | Key Functions |
|---------------|--------|---------------|
| Curve Spreads | ir_curves.py | `get_forward_rate_tenor()`, `get_interest_rate_differential()` |
| Forward Points | ir_curves.py | `get_fx_forward_points()` |
| Carry Z-Score | fwdscanner.py | `ForwardScanner.run_analysis()` |
| VaR | s_data_analysis.py | `var_historical()`, `var_parametric()`, `var_cornish_fisher()` |
| CVaR | s_data_analysis.py | `cvar()`, `expected_shortfall_es()` |
| Stress Test | s_data_analysis.py | `stress_test()` |
| Scenario Pricing | scenario_pricer.py | `price_trade()` |
| Trade Ranking | scenario_optimizer.py | `rank_trades()` |
| Signal Generation | signal_engine.py | `SignalEngine.run_all_strategies()` |
| Signal → Trade | signal_planner.py | `signals_to_trade_ideas()` |

---

## 13. Key Learnings from Pricer V4

### Critical Insights

1. **Bloomberg XLL is Excel-only**: `_xll.BCurveStrip()`, `_xll.BCurveFwd()` are NOT available in Python

2. **Curve Construction IS QuantLib-based**: The Excel is just wrapping QuantLib calculations. The Pricer fetches raw rates via Bloomberg, then uses QuantLib for curve math.

3. **Bloomberg provides raw rates, not curves**: Bloomberg API gives you the tickers and their rates. You must build the curve in QuantLib yourself.

4. **Statics table is the curve registry**: 503 curves with Bloomberg curve indices. The curve index maps to Bloomberg's BCOM (Bloomberg Curve) data.

5. **Curve tickers from ir_curves.py are correct**: The `USDSRI*`, `EURIBOR*` tickers in `_get_currency_config()` are the actual swap tickers used.

### Data Flow to Replicate
```
Bloomberg API (TICKERS → RATES)
    ↓
ir_curves.py (_get_currency_config → tickers)
    ↓
QuantLib IRCurve.build()
    ↓
curve.get_zero_rate_tenor(), curve.get_forward_rate_tenor()
    ↓
rv_analyzer.py (spreads, carry, z-scores)
```

---

## 14. Decisions Log

| Date | Question | Decision |
|------|----------|----------|
| Apr 25, 2026 | Tab placement | Tab 11 (after Signal Radar) |
| Apr 25, 2026 | Database | Dual: MariaDB + DuckDB |
| Apr 25, 2026 | DuckDB persistence | File-based (riskv.duckdb) |
| Apr 25, 2026 | Sync frequency | Daily batch |
| Apr 25, 2026 | Data layer | Extend s_data_load.py |
| Apr 25, 2026 | Implementation order | MariaDB-only first (Option A) |
| Apr 25, 2026 | Curve construction | **QuantLib** (not Bloomberg XLL) |
| Apr 25, 2026 | Bloomberg role | Raw rate provider only |
| Apr 25, 2026 | Curve reference | Pricer V4 Statics (503 curves) |
| Apr 25, 2026 | ir_curves.py ticker mapping | ✅ Already correct for USD, EUR, HKD, CNH, SGD |

---

## 15. Next Steps

1. **Build curve_registry** from Pricer V4 Statics (503 curves with Bloomberg curve IDs)
2. **Verify Bloomberg API** can fetch the tickers in ir_curves.py config
3. **Test QuantLib curve building** against Pricer V4 outputs
4. **Populate ir_curves table** with historical data
5. **Build RV Monitor sub-tab** with actual curve data

---

*End of RiskV Implementation Plan*
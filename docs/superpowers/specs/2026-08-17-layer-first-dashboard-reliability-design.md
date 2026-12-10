# 🏛️ Design Specification: Layer-First Root-Cause Dashboard Reliability & Zero-Regression Architecture

## 1. Executive Overview & Problem Statement
The institutional Pikachu quantitative analytics and trading platform contains 48 interactive Dash tabs across 11 domain groups.
Recent end-to-end audits revealed core failure points:
1. **Stale & Hardcoded Mock Data in Rates Analytics (`/rates`)**:
   - `tab-rolldown` and `tab-butterflies` rely on hardcoded static curve dictionaries (`multi_curves = {"USD": {"1M": 5.35...}}`).
   - `tab-em-factor` generates synthetic series via `np.random.seed(101)`.
   - `tab-irs` has a hardcoded static DV01 table and crashes with *"Swap pricing is blocked by unavailable unified DAO inputs"* due to a rigid 10-day lookback window in `SwapPricer.get_par_rate`.
2. **FX Static Carry & Vol-Carry Timing Noise**:
   - `vol_analyzer.py` calculated carry from empty forward point tables, falling back to 1-day absolute spot price change (`s.pct_change().abs() * 10000`), yielding false carry readings (e.g. 34.48 bps on USD/KRW).
   - In outright terms ($F - S$), close-vs-close snapshot fixing time mismatch between NDF outrights and spot injected spurious noise into rolling carry series.
3. **Cross-Tab Regression Vulnerability**:
   - Shared calculation engines in `src/pricing/`, `src/risk/`, `src/data/`, and `src/backtest/` power multiple dashboard tabs.
   - Ad-hoc local patches to individual tabs have historically broken other dependent tabs due to signature mutations, missing keys, or unhandled exceptions.

This specification defines the **Layer-First (Bottom-Up) Root-Cause Architecture** to permanently fix data sourcing, eliminate hardcoded mock data, preserve strict backward-compatible engine contracts, and ensure zero regressions across the entire platform.

---

## 2. Architecture: The 3-Tier Layered Foundation

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ TIER 3: UI PRESENTATION LAYER (48 Tabs in src/dash_app/tabs/ across 11 Groups)         │
│ - Zero hardcoded mock curves or np.random generators                                   │
│ - Defensive Dash error boundaries (graceful degradation notices)                       │
│ - Direct binding to Tier 2 calculation engines                                         │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │ (Strict typed DTOs & DataFrame schemas)
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ TIER 2: PRICING, RISK & BACKTEST ENGINES (src/pricing/, src/risk/, src/backtest/)      │
│ - ir_curves.py: Bootstrapped zero & par curves for USD, EUR, GBP, JPY, KRW, INR, SGD   │
│ - swap_pricer.py: Par rate resolution with multi-ticker alias fallback chain           │
│ - vol_analyzer.py: Points-Only Forward Roll (P_t), FVA surface, Vol-Carry & Z-scores   │
│ - backtest engines: Multi-asset strategy execution & portfolio analytics               │
│ - Non-Breaking Signature Contracts: Guaranteed backward-compatible outputs             │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │ (Unified DAO query interface)
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ TIER 1: UNIFIED DATA ACCESS BOUNDARY (src/data/dao.py & Database Stores)               │
│ - daily_prices, ir_curves, macro_data, bfix_prices, datasets                           │
│ - Multi-symbol isolation: Partial availability never crashes full batch                │
│ - Resilient date queries: Last-valid historical observation fallback                    │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Detailed Component Specifications

### 3.1 Tier 1 & 2: Resilient Curve & Swap Pricing Engine (`src/pricing/`)
#### 1. Multi-Ticker Alias Fallback Chain
In `src/pricing/swap_pricer.py` and `src/pricing/ir_curves.py`:
- For USD: `USOSFR{T} Curncy` $\to$ `USSO{T} Curncy` $\to$ `USGG{T}YR Index` $\to$ `ir_curves` SOFR zero rate.
- For EUR: `EUSA{T} Curncy` $\to$ `EESWE{T} Curncy` $\to$ `GECU{T}Y Index` $\to$ `ir_curves` ESTR zero rate.
- For GBP: `BPSWS{T} Curncy` $\to$ `BP00{T} Curncy` $\to$ `UKBR{T}Y Index` $\to$ `ir_curves` SONIA zero rate.
- For INR: `INSO{T} Curncy` $\to$ `GINB{T}YR Index` $\to$ `daily_prices` MIBOR/OIS fixings.
- For KRW: `KWN+{T} Curncy` $\to$ `GVSK{T}YR Index` $\to$ `daily_prices` KTB yields.
- For SGD: `SDRSW{T} Curncy` $\to$ `MAS_SORA` $\to$ `daily_prices`.

#### 2. Query Lookback Resiliency
- Eliminate rigid `today - 10 days` query windows.
- Query the most recent available non-null price in `daily_prices` / `ir_curves` up to current date.
- If data is older than 5 business days, return `QualityStatus.DEGRADED` but still provide the latest valid pricing rather than throwing a blocking exception.

#### 3. Single-Source Multi-Currency Curve Provider
- Create `_fetch_live_rates_curves(currencies=["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP"])` in `src/pricing/ir_curves.py`.
- Computes tenors `["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "30Y"]` for each currency from live data.
- Shared across `/rates`, `/rates-rv`, `/curve-hub`, `/backtest`, and `/quantlib`.

---

### 3.2 Tier 2: FX Vol-Carry & Points-Only Forward Roll Engine (`src/risk/vol_analyzer.py`)
#### 1. Points-Only Forward Roll ($P_t$) Extraction
- Query pure **Forward Swap Points** directly from canonical market tickers:
  - `KWN{T}M Curncy` (KRW points, scale = `1.0`)
  - `IRN{T}M Curncy` (INR paise points, scale = `0.01`)
  - `CNH{T}M Curncy` / `CCN{T}M Curncy` (CNH pips, scale = `0.0001`)
  - `NTN{T}M Curncy` (TWD points, scale = `1.0`)
  - `IHN{T}M Curncy` (IDR points, scale = `1.0`)
  - `PPN{T}M Curncy` (PHP points, scale = `1.0`)
  - `MRN{T}M Curncy` (MYR pips, scale = `0.0001`)
  - `EUR{T}M Curncy`, `JPY{T}M Curncy`, `GBP{T}M Curncy`, `AUD{T}M Curncy`, `CAD{T}M Curncy`, `CHF{T}M Curncy` for G10
- Avoids close-vs-close snapshot fixing time mismatch between spot and outright forward rates.

#### 2. Multi-Tier Carry Hierarchy
$$\text{Static Carry}_T (\text{bps}) = \begin{cases} \frac{P_t}{S_t} \times 10,000 & \text{if pure points } P_t \text{ available} \\ \frac{F_t - S_t}{S_t} \times 10,000 & \text{if outright forward } F_t \text{ available} \\ (r_{\text{base}} - r_{\text{quote}}) \times \frac{T}{12} \times 10,000 & \text{rate parity fallback} \end{cases}$$

#### 3. Vol-Carry Ratios and Rolling Z-Scores
- Annualized / Tenor Carry normalized by realized volatility:
  $$\text{Vol-Carry Ratio} = \frac{\text{Static Carry (bps)} / 100.0}{\sigma_{\text{realized}}}$$
- Rolling 60-day Z-scores computed without synthetic spot drift contamination.

---

### 3.3 Tier 3: Rates Analytics UI Overhaul (`src/dash_app/tabs/rates_tab.py`)
1. **Vanilla IRS (`tab-irs`)**:
   - Call upgraded `SwapPricer.price_vanilla_swap` with fallback resolution.
   - Replace static hardcoded DV01 table with a live DV01 ladder dynamically computed from the active curve.
2. **Carry & Rolldown (`tab-rolldown`)**:
   - Replace hardcoded `multi_curves` static dictionary with live curve dictionary from `_fetch_live_rates_curves()`.
   - Compute real rolldown efficiency ratios ($(\text{Forward} - \text{Spot}) / \sigma_{\text{yield}}$).
3. **EM Rates Factor Model (`tab-em-factor`)**:
   - Remove `np.random.seed(101)` fake random generation.
   - Ingest live historical series from DAO:
     - Target: `INSO5 Curncy` / `GINB5YR Index`
     - US Benchmark: `USOSFR5 Curncy` / `USGG5YR Index`
     - Secondary Factor: 3M/6M Fixing Spread / Basis
   - Fit actual OLS regression model and display live $R^2$, beta, residual Z-score, and DV01 hedge ratios.
4. **Butterfly Curvature (`tab-butterflies`)**:
   - Replace hardcoded `multi_curves` with `_fetch_live_rates_curves()`.
   - Compute live 2s5s10s, 1s3s5s, 5s7s10s spot fly, 3M forward fly, and 1Y Z-scores.
5. **Swaptions, Inflation & Bond RV (`tab-swaptions`, `tab-inflation`, `tab-bond`)**:
   - Connect to live swaption normal vol cube interpolation, TIPS breakevens (`USGGBE10 Index`), and ASW bond analytics.

---

## 4. The Anti-Regression Shield & Verification Protocol

### 4.1 Strict Invariant Rules
1. **Non-Breaking Signatures**: Every function in `src/pricing/`, `src/risk/`, `src/data/`, and `src/backtest/` must preserve its input parameter names and return structures. Any new capabilities must use optional keyword arguments with safe defaults (`new_arg=None`).
2. **DataFrame Column Invariance**: Any DataFrame returned by a shared engine must retain its existing column names so downstream consumers do not experience `KeyError`.
3. **No Uncaught Exceptions in Callbacks**: All UI callbacks must wrap engine calls with try-except blocks that render graceful `dbc.Alert` warning banners rather than unhandled Dash frontend error modals.

### 4.2 Multi-Consumer Dependency Check Matrix
Whenever a shared module is modified, the following dependent tabs MUST be verified in the browser:

| Modified Shared Module | Mandatory Dependent Consumer Tabs to Verify |
| :--- | :--- |
| `src/pricing/ir_curves.py` | `/rates`, `/rates-rv`, `/curve-hub`, `/backtest` |
| `src/pricing/swap_pricer.py` | `/rates`, `/backtest`, `/trade-expression`, `/xva` |
| `src/risk/vol_analyzer.py` | `/fxvol`, `/vol-lab`, `/trade-scanner`, `/quantlib` |
| `src/data/dao.py` | `/database`, `/equity`, `/fxvol`, `/rates`, `/cross-asset` |
| `src/backtest/` engines | `/backtest`, `/portfolio`, `/risk-attribution` |

---

## 5. Pass / Fail Acceptance Criteria
1. ✅ **Zero Mock Data**: No hardcoded `multi_curves` dictionaries or `np.random` generators remain in `rates_tab.py`.
2. ✅ **100% Live Rates Calculations**:
   - `Price Swap` in `/rates` returns par rate, NPV ($), and DV01 within $< 500\text{ms}$.
   - Rolldown Heatmap renders live multi-currency rolldown/vol ratios.
   - EM Factor Model fits real historical time series with live Z-score metrics.
   - Butterfly Curvature table populates with real spot/forward fly values.
3. ✅ **Noise-Free FX Carry & Vol-Carry**:
   - USD/KRW static carry correctly evaluates to ~$-5.4\text{ bps}$ via pure forward points.
   - All Asian NDF and G10 FX carry metrics calculate without spot timing jitter.
4. ✅ **Zero Cross-Tab Regressions**: All 48 tabs across 11 domain groups load cleanly with HTTP 200 and zero callback errors.
5. ✅ **Zero Console Errors**: Clean browser console without uncaught JavaScript exceptions or red Dash error modals.

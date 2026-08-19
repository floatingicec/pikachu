# ⚡ GOAL FOR CODEX: Layer-First Root-Cause Dashboard Reliability & Zero-Regression Rates Overhaul

## 🎯 Executive Objective
You are acting as the **Principal Quantitative Systems Engineer & Lead Rates Architect**.
Your goal is to execute a **Layer-First (Bottom-Up) Root-Cause Overhaul** of the Pikachu quantitative platform (`http://localhost:8050/`).

You must eliminate all **stale data, hardcoded dummy yield curves (`multi_curves`), fake random numbers (`np.random`), and DAO query timeouts/crashes** across **Rates Analytics (`/rates`)**, while enforcing **strict non-breaking signature contracts** so that no dependent tabs (`/rates-rv`, `/curve-hub`, `/backtest`, `/quantlib`, `/fxvol`) experience regressions.

---

## 🛑 Iron Rules of Execution (Zero Cross-Tab Regressions)

1. **Layer-First (Bottom-Up) Fix Sequence**:
   - **Step 1**: Fix the shared data access and curve calculation foundation (`src/pricing/ir_curves.py`, `src/pricing/swap_pricer.py`).
   - **Step 2**: Connect the UI presentation layer (`src/dash_app/tabs/rates_tab.py`) to the upgraded live foundation.
   - **Step 3**: Execute multi-consumer regression verification across all dependent tabs.
2. **Strict Non-Breaking Signature Contracts**:
   - NEVER rename parameters, change return types (e.g. tuple $\to$ dict), or remove existing dictionary keys / DataFrame columns in shared modules (`src/pricing/`, `src/data/`, `src/dashboard/engines/`).
   - Add new arguments with safe defaults (`func(a, b, new_param=None)`).
3. **No Uncaught Exceptions in UI Callbacks**:
   - All Dash callbacks must catch calculation exceptions gracefully and render informative `dbc.Alert(..., color="warning")` banners instead of unhandled Dash frontend error modals (`dash-fe-error`).
4. **Zero Mock Data Policy**:
   - Strictly eradicate all hardcoded static curve dictionaries and synthetic `np.random` generators.

---

## 🛠️ Step-by-Step Implementation Instructions

### Phase 1: Shared Foundation Upgrade (`src/pricing/`)

#### 1. Resilient Par Rate & Curve Lookup (`src/pricing/swap_pricer.py`)
- Locate `SwapPricer.get_par_rate(maturity_years, currency)`.
- **Remove** the rigid `today - 10 days` query window that causes `RuntimeError` on database date lags.
- Implement a **multi-ticker alias fallback chain**:
  - `USD`: `USOSFR{T} Curncy` $\to$ `USSO{T} Curncy` $\to$ `USGG{T}YR Index` $\to$ `ir_curves` SOFR zero/par rate.
  - `EUR`: `EUSA{T} Curncy` $\to$ `EESWE{T} Curncy` $\to$ `GECU{T}Y Index` $\to$ `ir_curves` ESTR zero/par rate.
  - `GBP`: `BPSWS{T} Curncy` $\to$ `BP00{T} Curncy` $\to$ `UKBR{T}Y Index` $\to$ `ir_curves` SONIA zero/par rate.
  - `INR`: `INSO{T} Curncy` $\to$ `GINB{T}YR Index` $\to$ `daily_prices` benchmark fixings.
  - `KRW`: `KWN+{T} Curncy` $\to$ `GVSK{T}YR Index` $\to$ `daily_prices` KTB yields.
- Query the most recent valid historical observation in `daily_prices` / `ir_curves` up to current date.

#### 2. Single-Source Multi-Currency Curve Provider (`src/pricing/ir_curves.py`)
- Implement `_fetch_live_rates_curves(currencies=["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP"])`.
- Dynamically extract and bootstrap par/zero curves across standard tenors (`["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "30Y"]`) from live DAO data (`daily_prices` and `ir_curves`).
- Ensure graceful per-currency isolation: if one currency has missing tenors, interpolate from surrounding points or benchmark yields without failing the entire multi-curve dictionary.

---

### Phase 2: Rates Analytics UI Overhaul (`src/dash_app/tabs/rates_tab.py`)

#### 1. Vanilla IRS Sub-Tab (`tab-irs`)
- In `price_vanilla_swap` callback:
  - Wire to the upgraded `SwapPricer.price_vanilla_swap`.
  - Handle default parameter inputs cleanly without `None` errors.
- Replace the hardcoded static `dv01_data` table with a **Live DV01 Ladder Table** dynamically computed from the active curve tenors.

#### 2. Carry & Rolldown Sub-Tab (`tab-rolldown`)
- **Delete** the hardcoded static dictionary `multi_curves = {"USD": {"1M": 5.35...}}` (lines 99–105).
- Call `_fetch_live_rates_curves()` to obtain live market curves.
- Pass live curves to `rolldown_engine.rank_cross_market_opportunities()` and render the real Rolldown/Vol efficiency heatmap and ranked opportunities table.

#### 3. EM Rates Factor Model Sub-Tab (`tab-em-factor`)
- **Delete** the fake `np.random.seed(101)` synthetic data generation (lines 173–179).
- Query real historical daily time series from DAO (`src.data.dao.market.history`):
  - Target Series: `INSO5 Curncy` (or `GINB5YR Index`)
  - US Rate Series: `USOSFR5 Curncy` (or `USGG5YR Index`)
  - Secondary Factor: 3M/6M MIBOR/Fixing Spread or USD/INR NDF Basis
- Run `em_factor_engine.fit_factor_model()` on actual market data and display real Actual vs Fair Value charts, $R^2$, and live Z-score KPI cards.

#### 4. Butterfly Curvature Sub-Tab (`tab-butterflies`)
- **Delete** the hardcoded static dictionary `multi_curves = {"USD": {"1Y": 5.30...}}` (lines 222–228).
- Wire directly to `_fetch_live_rates_curves()` to compute live 2s5s10s, 1s3s5s, and 5s7s10s spot fly, 3M forward fly, 1Y historical Z-scores, and trade recommendations.

#### 5. Swaptions, Inflation & Bond RV Sub-Tabs
- Verify `price_swaption` uses bilinear vol grid interpolation with fallback to historical curve shift volatility.
- Verify `price_zcis` queries US Breakeven series (`USGGBE10 Index`) and renders live zero-coupon inflation swap pricing.
- Verify `calc_asw` computes live Asset Swap Spreads.

---

### Phase 3: Server Restart & Multi-Consumer Regression Verification

1. **Restart Dashboard Server**:
   - Terminate existing listeners on port 8050.
   - Launch server:
     ```powershell
     python -u pikachu_dash.py
     ```
   - Verify HTTP `200 OK` on `http://127.0.0.1:8050/`.

2. **Mandatory Multi-Tab Regression Verification**:
   - Navigate to and verify **Rates Analytics (`/rates`)**: Click `Price Swap`, inspect Rolldown Heatmap, EM Factor Model, and Butterfly table.
   - Navigate to and verify **Rates RV Scanner (`/rates-rv`)**: Click `Scan Forward Spreads`. Confirm 0 errors.
   - Navigate to and verify **Curve Hub (`/curve-hub`)**: Select `USD SOFR` $\to$ `Build Curve`. Confirm zero curve and discount factors render.
   - Navigate to and verify **Strategy Backtester (`/backtest`)**: Run portfolio backtest containing rates swaps. Confirm clean PnL execution.
   - Navigate to and verify **FX Volatility (`/fxvol`)**: Verify Asian NDFs and G10 smiles render without regressions.

---

## 🏆 Acceptance & Pass Criteria
- ✅ **Zero Mock Data**: 0 hardcoded `multi_curves` dictionaries and 0 `np.random` generators in `rates_tab.py`.
- ✅ **100% Live Rates Calculations**: `Price Swap`, Rolldown Heatmap, EM Factor Model, and Butterfly Curvature all render real market data.
- ✅ **Zero Cross-Tab Regressions**: All 5 dependent tabs (`/rates-rv`, `/curve-hub`, `/backtest`, `/quantlib`, `/fxvol`) pass with HTTP 200 and zero callback errors.
- ✅ **Zero Console / UI Exceptions**: No red `dash-fe-error` modals or uncaught backend exceptions in server logs.

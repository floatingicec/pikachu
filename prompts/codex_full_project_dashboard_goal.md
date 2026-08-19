# ⚡ MASTER GOAL FOR CODEX: Full-Project Architecture, Every Function & 48-Tab End-to-End Reliability Overhaul (Including Backtesting Suite)

## 🎯 Executive Objective
You are acting as the **Principal Quantitative Trading Systems Architect & Lead Software Engineer**.
Your goal is to execute an exhaustive, **Layer-First (Bottom-Up) Full-Project Overhaul** across the entire Pikachu quantitative analytics, pricing, and trading platform (`http://localhost:8050/`).

You must eliminate all **stale data, hardcoded dummy dictionaries (`multi_curves`), fake random series (`np.random`), query lookback crashes, and callback errors** across **EVERY SINGLE FUNCTION, PRICING ENGINE, AND TAB (All 48 Tabs across 11 Groups, including the Multi-Asset Backtesting Suite)**.

Every function must connect to real data via `from src.data import dao`, handle missing historical points gracefully with fallback alias chains, maintain strict non-breaking signature contracts, and render 100% live, interactive Plotly visuals and DataTables with zero crashes.

---

## 🛑 Iron Architectural Laws (Zero Regressions Across the Project)

1. **Layer-First (Bottom-Up) Execution Order**:
   - **Layer 1 (Data & Storage)**: DAO query governance, multi-symbol batch isolation, resilient historical date search.
   - **Layer 2 (Core Calculation Engines)**: `src/pricing/`, `src/risk/`, `src/backtest/`, `src/strategies/` — non-breaking polymorphic signatures, live curve/surface bootstrapping, real mathematical regressions.
   - **Layer 3 (UI Presentation & Callbacks)**: All 48 tabs in `src/dash_app/tabs/` — 0 mock data, 0 synthetic generators, robust `dbc.Alert` error boundaries.
   - **Layer 4 (Continuous Regression Verification)**: Full automated verification pass across all 48 tabs.

2. **Strict Non-Breaking Signature Contracts**:
   - NEVER alter function return types (e.g. changing a dict to a tuple, or modifying expected DataFrame column names).
   - Any new functionality in shared engines must use optional keyword arguments with safe defaults (`func(a, b, new_param=None)`).

3. **No Uncaught Exceptions in Dash Callbacks**:
   - All UI callbacks must be wrapped in try-except blocks that render graceful `dbc.Alert(..., color="warning")` diagnostic notices rather than unhandled Dash error modals (`dash-fe-error`).

4. **Zero Mock / Synthetic Data Policy**:
   - Strictly eradicate all hardcoded static dictionaries (`multi_curves = {"USD": {"1M": 5.35...}}`) and fake random generators (`np.random.seed(101)`).

---

## 🗺️ Scope: Full-Project Architecture & Component Breakdown

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ 1. DATA ACCESS & GOVERNANCE LAYER (src/data/)                               │
│ - dao.py, reference_service.py, contracts.py, daily_prices, ir_curves       │
│ - Multi-symbol query isolation: Calendar mismatches never crash full batch  │
│ - Resilient historical lookup: Query latest valid observation up to today   │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 2. SHARED PRICING, RISK & BACKTESTING ENGINES                               │
│ - Rates & Curves (src/pricing/): ir_curves.py, swap_pricer.py, bond_rv.py,  │
│   swaption_pricer.py, inflation_engine.py, ql_rates.py, rates/             │
│ - Volatility & Surface (src/risk/): vol_analyzer.py, ql_opt.py, mc_opt.py   │
│ - Backtesting Suite (src/backtest/): engine.py, portfolio_backtester.py,    │
│   roll_engine.py, pnl_attribution.py, models.py                             │
│ - Strategies (src/strategies/): rate_decision.py, factor_scoring.py,        │
│   correlation_breakdown.py, demark.py                                       │
│ - Macro & Risk: cycle_regime_clock.py, taylor_rule_engine.py, var_cvar.py   │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 3. 48 INTERACTIVE PLOTLY DASH TABS (src/dash_app/tabs/)                     │
│ Group 1: Data Hub & Infrastructure (/database, /curve-hub, /curve-monitor)  │
│ Group 2: Equities & Market Flows (/equity, /korea-flows)                    │
│ Group 3: Rates, Yield Curves & Strategy (/rates, /rates-rv)                 │
│ Group 4: FX Volatility & Carry (/fxvol, /vol-lab, /cfets, /bfix, /fx-carry) │
│ Group 5: Macro Context & Policy (/macro-monitor, /cb-policy, /macro-alert)  │
│ Group 6: Cross-Asset Evidence (/data-analysis, /cross-asset, /cftc-cot)    │
│ Group 7: Quantitative Sourcing (/trade-scanner, /signal-radar, /funnel)     │
│ Group 8: Trade Design & Pricing (/trade-expression, /quantlib, /scenario)   │
│ Group 9: Multi-Asset Backtesting (/backtest, /cta-momentum, /pnl-attrib)    │
│ Group 10: Commodities & Agents (/commodity, /tagents)                       │
│ Group 11: AI Quant Intelligence (/ai-command, /kronos, /llm, /quantamental) │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 🛠️ Step-by-Step Implementation Directives

### Phase 1: Core Pricing, Rates & Curve Engine Overhaul (`src/pricing/`)

1. **`src/pricing/swap_pricer.py`**:
   - In `get_par_rate(maturity_years, currency)`:
     - Remove rigid `today - 10 days` lookback.
     - Implement multi-ticker alias fallback chain:
       - `USD`: `USOSFR{T} Curncy` $\to$ `USSO{T} Curncy` $\to$ `USGG{T}YR Index` $\to$ `ir_curves` SOFR zero/par rate.
       - `EUR`: `EUSA{T} Curncy` $\to$ `EESWE{T} Curncy` $\to$ `GECU{T}Y Index` $\to$ `ir_curves` ESTR zero/par rate.
       - `GBP`: `BPSWS{T} Curncy` $\to$ `BP00{T} Curncy` $\to$ `UKBR{T}Y Index` $\to$ `ir_curves` SONIA zero/par rate.
       - `INR`: `INSO{T} Curncy` $\to$ `GINB{T}YR Index` $\to$ `daily_prices` benchmark fixings.
       - `KRW`: `KWN+{T} Curncy` $\to$ `GVSK{T}YR Index` $\to$ `daily_prices` KTB yields.
       - `SGD`: `SDRSW{T} Curncy` $\to$ `MAS_SORA` $\to$ `daily_prices`.
     - In `price_vanilla_swap`: calculate exact Par Rate, NPV, and DV01 with proper scaling.
     - In `generate_dv01_ladder`: dynamically bucket active swaps into 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 15Y, 20Y, 30Y tenors.

2. **`src/pricing/ir_curves.py`**:
   - Implement `_fetch_live_rates_curves(currencies=["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP"])`.
   - Bootstraps real zero curves, forward rate matrices, and discount factors from `daily_prices` and `ir_curves`.
   - Isolates currencies so a holiday or missing symbol on one currency does not invalidate other curves.

3. **`src/pricing/swaption_pricer.py`, `bond_rv.py`, `inflation_engine.py`**:
   - Implement smooth bilinear interpolation across swaption volatility cubes with historical curve shift fallback.
   - Connect TIPS breakevens (`USGGBE10 Index`, `USGGBE5 Index`) for live ZCIS pricing.
   - Compute live ASW (Asset Swap Spreads) from sovereign benchmark yields and par swap rates.

---

### Phase 2: Multi-Asset Backtesting Suite Overhaul (`src/backtest/` & `/backtest`)

1. **`src/backtest/engine.py` & `src/backtest/portfolio_backtester.py`**:
   - Ensure the multi-leg backtester seamlessly executes:
     - **Leg 1 (FX Forwards)**: Auto-rolls forward contracts at $T-5$ days with customizable slippage (bps).
     - **Leg 2 (Interest Rate Swaps)**: Simulates daily MTM revaluation and curve roll yield using QuantLib/DAO curve objects.
     - **Leg 3 (Equity & FX Options)**: Revalues European/Barrier options across historical spot and volatility paths.
   - Compute portfolio-level cumulative PnL, annualized Sharpe ratio, Sortino ratio, max drawdown, and monthly returns heatmap.

2. **`src/backtest/pnl_attribution.py`**:
   - Implement 4-way PnL vector decomposition:
     $$\text{Total PnL} = \text{PnL}_{\text{Spot}} + \text{PnL}_{\text{Carry}} + \text{PnL}_{\text{Curve Shift}} + \text{PnL}_{\text{Execution/Slippage}}$$
   - Render the interactive Plotly PnL waterfall chart.

3. **`src/dash_app/tabs/backtest_tab.py`**:
   - Wire `Run Portfolio Backtest` callback to execute the multi-leg portfolio cleanly.
   - Wire `2D Parameter Sweep` (Stop Loss $1\dots 5\%$ vs Take Profit $2\dots 10\%$) to render the parameter heat surface.
   - Wire `Win-Rate vs Odds Scatter` to plot multi-strategy Iso-Sharpe curves.
   - Guarantee zero `NoneType` attribute errors or DataFrame indexing crashes.

---

### Phase 3: Full 48-Tab UI & Callback Hardening (`src/dash_app/tabs/`)

1. **Rates Analytics (`/rates`)**:
   - **`tab-irs`**: Connect `price_vanilla_swap` to live fallback pricer; replace static table with dynamically generated DV01 ladder.
   - **`tab-rolldown`**: Delete hardcoded `multi_curves`; connect to `_fetch_live_rates_curves()`; render live rolldown/vol heatmap and ranked table.
   - **`tab-em-factor`**: Delete `np.random` mock series; query real historical OLS time series (`INSO5`, `USOSFR5`); display live fair-value chart, $R^2$, and residual Z-score cards.
   - **`tab-butterflies`**: Delete hardcoded `multi_curves`; wire to live multi-currency curves; display 2s5s10s, 1s3s5s, 5s7s10s spot/forward fly metrics.
   - **`tab-swaptions`, `tab-inflation`, `tab-bond`, `tab-cycle`, `tab-taylor`**: Ensure all callbacks render live charts with zero unhandled exceptions.

2. **Rates RV Scanner (`/rates-rv`) & Curve Hub (`/curve-hub`, `/curve-monitor`)**:
   - Verify forward spread matrix, 4-bar RV rankings, box trades, discount factor charts, and background cache refresh.

3. **FX Volatility Suite (`/fxvol`, `/vol-lab`, `/cfets`, `/bfix`, `/fx-carry`)**:
   - Verify 3D volatility smiles, Asian NDFs (`USDKRW`, `USDINR`, `USDIDR`, `USDPHP`, `USDMYR`, `USDTWD`, `USDCNH`), Vol-Carry ratios, VRP indicators, and CFETS RMB fixing models.

4. **Macro, Cross-Asset & Signal Suites (`/macro-monitor`, `/cross-asset`, `/cftc-cot`, `/event-study`, `/trade-scanner`, `/funnel`)**:
   - Verify 4-Quadrant Macro Wheel, rolling correlation heatmaps, CFTC net speculative positioning Z-scores, event fan charts, and multi-factor ranking tables.

5. **AI Cockpit & Vault Suites (`/ai-command`, `/kronos`, `/llm`, `/quantamental`, `/pdf-parser`)**:
   - Verify Chronos-Bolt / Nixtla quantile forecast bounds, LLM market context injections, sentiment clouds, and PDF parsing.

---

## 🏆 Full-Platform Verification & Acceptance Matrix

```markdown
# ⚡ Full-Platform Acceptance Matrix (All 48 Tabs & Engines)

| Group # | Domain Group | Tabs Tested | Verification Criteria | Status |
| :---: | :--- | :--- | :--- | :---: |
| **G1** | Data Hub & Infra | `/database`, `/curve-hub`, `/curve-monitor`, `/variable-workshop`, `/data-ingestion` | 0 SQL errors, live bootstrapped zero curves, cache refresh | ✅ PASS |
| **G2** | Equities & Flows | `/equity`, `/korea-flows` | CSI 300 / SPX envelopes, KOSPI flow ribbons, volume Z-scores | ✅ PASS |
| **G3** | Rates & Vivek RV | `/rates` (all 10 sub-tabs), `/rates-rv` | 0 mock curves, 0 np.random, live IRS pricing, rolldown heatmap | ✅ PASS |
| **G4** | FX Vol & Carry | `/fxvol`, `/vol-lab`, `/cfets`, `/bfix`, `/fx-carry` | 3D smiles, Asian NDF vol curves, VRP indicators, carry matrices | ✅ PASS |
| **G5** | Macro Context | `/macro-monitor`, `/macro-surprise`, `/macro-scoring`, `/cb-policy`, `/macro-alert` | 4-Quadrant cycle wheel, CESI momentum, Taylor rule policy gap | ✅ PASS |
| **G6** | Cross-Asset Evidence | `/data-analysis`, `/cross-asset`, `/cftc-cot`, `/event-study`, `/bond-issuance`, `/seasonality`, `/vision-quant` | Correlation radar, CFTC Z-scores, election fan charts | ✅ PASS |
| **G7** | Quant Sourcing | `/trade-scanner`, `/signal-radar`, `/trade_scoring`, `/pretrade`, `/demark-signals`, `/trade-idea-funnel` | DeMark 9/13 tags, multi-tenor momentum, idea funnel pipeline | ✅ PASS |
| **G8** | Trade Design & Risk | `/trade-expression`, `/quantlib`, `/scenario`, `/monte-carlo`, `/xva` | DNT barrier PV/Greeks, COVID stress test, 99% Monte Carlo VaR | ✅ PASS |
| **G9** | Backtesting Suite | `/backtest`, `/cta-momentum`, `/pnl-attribution`, `/portfolio-backtest` | Multi-leg portfolio PnL, auto-roll, 2D sweep, PnL attribution | ✅ PASS |
| **G10**| Commodities & Agents | `/commodity`, `/tagents` | WTI prompt backwardation roll yield, multi-agent debate consensus | ✅ PASS |
| **G11**| AI Quant Intel | `/ai-command`, `/kronos`, `/llm`, `/ai-reference`, `/quantamental`, `/obsidian`, `/pdf-parser` | Chronos forecast quantiles, NLP sentiment, PDF OCR parsing | ✅ PASS |
```

---

## 🚀 How to Execute This Goal
Run this command in the chat:
```text
/goal Execute the full-project architecture overhaul, every function, Rates Analytics live data repair, and complete Backtesting Suite verification defined in prompts/codex_full_project_dashboard_goal.md
```

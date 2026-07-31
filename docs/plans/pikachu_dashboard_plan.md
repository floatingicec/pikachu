# Pikachu Dashboard: The Macro Hedge Fund PM Terminal

## Overview
**Pikachu (pikachu.py)** is the single, unified Streamlit dashboard and quantitative finance toolkit for Macro Hedge Fund PMs. It is the **only** entry point — all legacy standalone apps have been archived.

---

## 1. Core Architecture & Scope

*   **Framework:** Streamlit — pikachu.py is the main View layer, utilizing an MVC architecture backed by `src/dashboard/engines/`.
*   **Canonical Entry Point:** `src/dashboard/pikachu.py` is the **canonical copy**. To prevent version mismatch and ensure structural integrity, the root-level `pikachu.py` has been reconciled and is kept identical to `src/dashboard/pikachu.py`. Both run with the same dark-mode terminal layout, MVC engines, and tab integrations.
*   **Engine Architecture (May 2026):** Heavy quantitative and presentation logic is fully abstracted into modular Engine controllers (e.g. `RatesCurveEngine`, `FXPointsEngine`, `OptionPricingEngine`, `BondPricingEngine`).
*   **Data Layer:**
    *   Bloomberg: blp library (via api_bloomberg.py) — routes through blp.BlpQuery()
    *   Native bql module: **NOT installed** — bq = None. Falls back to blp.
    *   MariaDB: s_sql.py + s_data_load.py — fully operational. Background pre-computation (`precompute_dashboard.py`) handles heavy loads like Seasonality scanning.
*   **Variable Class:** c_vari.py remains the production data class. financial_data.py is a cleaner ERV-pattern draft but **not yet wired** to s_data_load.

---

## 2. Tab Architecture (Full Code Review — May 2026)

### 🗄️ DATA HUB
| Tab | Status | Notes |
|-----|--------|-------|
| **Database Viewer** | ✅ Live | MariaDB browser with pagination, on-demand loading |
| **Worksheets** | ✅ Live | Bloomberg + DB dual source, c_ws integrated |
| **Variable & Universe Workshop** | ✅ Live | 3-stage: Universe Manager → Chart Explorer → Transform & Save |

### 📈 EQUITIES & REGIONAL FLOWS
| Tab | Status | Notes |
|-----|--------|-------|
| **Equities Monitor** | ✅ Live | Equity indices, sector performance, custom universe tracking |
| **Korea Flows** | ✅ Live | Stock & flow framework across KRX, KOFIA, SEIBRO, ETF swap channel, BOK ECOS |

### 💱 FX
| Tab | Status | Notes |
|-----|--------|-------|
| **FX Volatility** | ✅ Live | Vol Monitor, Curve Structure, Vol-Carry, Correlation, Vanilla Options Scanner |
| **Cross-Asset Corr** | ✅ Live | Cross-pair correlation matrix and rolling Z-scores |
| **CFETS Model** | ✅ Live | Market Status + Basket Calculator + Parity Predictions + Sensitivity & CCF |

### 📐 ANALYSIS
| Tab | Status | Notes |
|-----|--------|-------|
| **QuantLib Pricer** | ✅ Live | IR Curves + FX Forward Scanner + Options Pricer + Cross-Pair Scanner + Roll Monitor |
| **Data Analysis** | ✅ Live | VAR, Bubble Detection, Momentum, Stress Test |
| **Economics** | ✅ Live | Key economic prints |
| **Macro Monitor Board** | ✅ Live | Fed Funds implied curve, US/EU inflation, Business Cycle phase tracking |
| **Monte Carlo** | ✅ Live | Price Paths, Portfolio Risk, Options Pricer, FX Forward MC |

### 🔮 PLANNING
| Tab | Status | Notes |
|-----|--------|-------|
| **Scenario Planner** | ✅ Live | Scenario Builder + Trade Ideas + Results + IR Curves |
| **Bond Issuance Monitor**| ✅ Live | CSV/Excel upload → SQL cache; seasonality charts |
| **Signal Radar** | ✅ Live | 7 quant strategies → signal DB → push to Scenario Planner |
| **RiskV Pre-Trade** | ✅ Live | Yield Curve PCA, Cointegration (Half-life), spread monitoring |
| **CFTC COT Positioning** | ✅ Live | Positioning Z-scores, squeeze risk, gamma proxy |
| **Event Playbook** | ✅ Live | Macro event reactions, beat/miss bucketing, fan charts |

### 🤖 AI
| Tab | Status | Notes |
|-----|--------|-------|
| **LLM Assistant** | ✅ Live | Chat + tool execution + DB query integration |
| **Obsidian** | ✅ Live | News vault, tagging, LLM summarization |

---

## 3. Variable Workshop — Stage Details

### Stage 1 — Universe Manager ✅
*   Pre-seeded universes: G10 FX, Asia Equities, US Rates, Commodities, Custom
*   CRUD UI: create, rename, delete universes; add/remove tickers
*   Persistence: u:/PythonN/json/universes.json
*   Quick Snapshot table: last price + 1d change % per ticker (SQL-first, BBG fallback)
*   Diagnostics expander: DB connectivity, sample data gen, all transforms (Z-Score, RSI, Momentum, Drawdown)

### Stage 2 — Chart Explorer ✅
*   Select universe → multiselect tickers → Plotly multi-line chart
*   Controls: lookback (1M/3M/1Y/3Y/Max), normalize to 100, log scale
*   Supports custom variables from Stage 3

### Stage 3 — Transform & Save ✅
*   16 transforms: Z-Score, Pct Change, Log Returns, Momentum, Rolling Sharpe, Drawdown, RSI, MA Crossover Signal, Mean Reversion Signal, Percentile Rank, Cumulative Return, Min-Max Normalization, Log Transform, Standardize, Winsorize, Forward Returns
*   Dual chart: raw + transformed preview
*   Save as named Custom Variable → u:/PythonN/json/custom_variables.json
*   Optionally add to universe as [custom] <name> pseudo-ticker

---

## 4. Backend Engine Architecture (NEW - May 2026)

To prevent `pikachu.py` from becoming a monolithic bottleneck, heavy logic is now abstracted into a strict MVC pattern using `src/dashboard/engines/`.

### The QuantLib Builder Pattern (`BaseQuantLibEngine`)
*   **Stateful Validation:** Engines implement `add_data()`, `get_missing_data()`, and `is_ready()` lifecycle.
*   **Strict Pricing:** If an engine attempts to price without all required parameters (e.g. `volatility`), it explicitly raises an `EngineNotReadyError` with the missing fields, preventing silent failures.

### Active Engines:
1.  **`RatesCurveEngine`**: Wraps QuantLib logic to bootstrap deposits and swaps into Zero Curves and Discount Factors. Outputs Plotly charts natively.
2.  **`FXPointsEngine`**: Drives the FX Forward Scanner and Roll Monitor. Computes carry spreads, multi-tenor Yield Curve charts, and Composite Signals.
3.  **`RelativeValueEngine`**: Powers Pair Trading (Statistical Arbitrage). Computes Cointegration (ADF), OLS Hedge Ratios, Mean-Reversion Half-Life, and Spread Z-Scores.
4.  **`OptionPricingEngine`**: Wraps `BlackScholesMertonProcess` and European Analytics. Requires spot, strike, vol, rates. Outputs Theoretical NPV, Greeks (Delta, Gamma, Vega, Theta, Rho), and Payoff Charts.
5.  **`BondPricingEngine`**: Prices Fixed-Rate bonds (`ql.FixedRateBond`). Computes Clean/Dirty Price, Accrued Interest, Macaulay Duration, Convexity, and Cashflow schedules.

---

## 4. QuantLib Tab — Full Detail

### IR Curves ✅
*   Currency: USD, HKD, CNH, EUR, SGD
*   Bootstrap: deposits + swaps → zero rates + discount factors
*   Interpolation: log-linear (recommended), linear, cubic
*   Data sources: Sample Data or Bloomberg Live
*   Display: zero curve chart, forward rate matrix

### FX Forward Scanner ✅ (Enhanced May 2026)
*   **Pairs**: USDCNH, EURUSD, GBPUSD, USDJPY, USDSGD, USDKRW, USDHKD, AUDUSD, NZDUSD, USDEUR
*   **Base/Quote currency parsing**: Automatic per-pair (e.g. EURUSD → base=EUR/ESTR, quote=USD/SOFR)
*   **Per-currency curve mapping**: SOFR for USD, ESTR for EUR, SONIA for GBP, TONA for JPY, HIBOR for HKD, SORA for SGD
*   **Forward ticker table**: FWD_TICKER_PREFIX dict handles pair-specific conventions (EURUSD→EUR1M Curncy, USDCNH→CNH1M Curncy)
*   **Implied yield** = base_curve zero rate + forward premium (annualized)
*   **Carry spread**, **Z-Score (1Y history)**, **Basis Z-Score**
*   **Forward Momentum (1M/3M)** — rate of change of forward premium
*   **Carry-to-Risk ratio** — carry / annualized vol of forward premium, clamped to ±3 in signal
*   **Roll-Down P&L (bps)** — 1M carry + roll-down along the curve
*   **Composite Signal Score (-10 to +10)** — multi-factor: Z-score + Basis Z + Carry-to-Risk + Roll-Down + Momentum → BUY/SELL/WATCH/NEUTRAL labels
*   **Curve Trade Signals** — slope (12M-1M) Z-score → FLATTENER/STEEPENER signal with color banner
*   **Scenario Shocks** — spot shock (%) + base rate shock (bps) sliders, recalculates carry/implied yields
*   **Cross-Pair Scanner (sub-tab)** — runs scanner across multiple pairs simultaneously; unified summary table with best carry, best carry-to-risk, cheap/rich tenors, curve signals per pair; bar chart

### Options Pricer ✅
*   Vanilla: price + full Greeks (delta, gamma, theta, vega)
*   Vol Surface (BBG): ATM + 25d RR + 25d BF from Bloomberg
*   Implied Volatility solver

### Roll Monitor (new May 2026 sub-tab)
*   Time-series comparison of **quoted forward pts vs realized by rolling short-dated tenors** (TN/ON/SN/1W)
*   **Spot-date-aligned periods**: forward period = [spot_date, spot_date + tenor_days) where spot = T+2
*   **TN start-date logic**: each TN quote covers [next_bday(quote_date), next_bday(next_bday(quote_date)))
*   **Calendar-correct summation**: Friday TN correctly covers 3 calendar days (Fri→Mon); no duplicate start dates
*   Columns: Entry Date, Spot Date, Maturity Date, N Roll Obs, Quoted Pts, Realized Pts, Diff (bps), Roll Adv (pts)
*   Completed-periods filter (excludes forward periods still in the future)
*   Time-series bar chart of Diff(bps) with green/red coloring; 20-period rolling MA overlay
*   Summary stats: avg Diff, % of time rolling was cheaper

---

## 5. Scenario Planner — Full Detail

*   **Scenario Builder:** named scenarios with probability, 4 shock assets (USD_CNH, US10Y_bps, SPX, XAU)
*   **Trade Ideas:** instrument, direction (long/short), notional, sensitivity
*   **Results:** ranked trades by Scenario Sharpe; heatmap trades × scenarios; Sharpe bar chart
*   **IR Curves:** build_all_curves() for HKD/USD/CNH/EUR/SGD; zero rate curves; IR differentials vs USD; carry trade matrix heatmap

---

## 6. LLM Assistant — Full Detail

*   MiniMax API (OpenAI-compatible) with streaming
*   Tool execution: list_tables, load_series <ticker> <days>, query_db <sql>
*   System prompt: Macro Finance Analyst persona with Bloomberg/MariaDB access
*   Settings: API key, base URL, model, temperature, max tokens
*   Quick actions: Show DB Tables, Load CNH 365d, Show Universe Tickers
*   **Obsidian News Vault (sub-tab):** article fetch (BeautifulSoup), save to JSONL, tag/filter/search, LLM summarization

---

## 7. CFETS Model — Full Detail

*   **Market Status:** session hours, 3-component model overview
*   **Basket Calculator:** CFETS weightings input, basket change calculation, contribution bar chart
*   **Parity Predictions:** 3-component model. Uses consistent bps formulas: `Market (bps) = (Close-Prev)×a×10000`, `Basket (bps) = (CFETS_stable-Prev)×b×β`, and back-calculates `CCF (bps) = Target - Predicted` (Implied residual approach).
*   **Sensitivity & CCF:** rolling window regression (beta/CCF/R²), shock sensitivity analysis. CCF is extracted properly as the regression intercept (in bps) without hardcoded forward lambdas.

---

## 8. Bond Issuance Monitor — Full Detail (Tab 9)

### Data Flow
*   **Upload:** CSV or Excel file exported from Bloomberg BQL (file uploader in UI)
*   **Parse:** `_parse_file()` maps Bloomberg column names → standard schema (id, security_des, issue_dt, maturity, amt_issued, crncy, cntry_of_risk)
*   **Cache:** Parsed data written to `bond_issuance` table in `daily_data` DB (MariaDB). Subsequent loads read from SQL cache via "Load from SQL" button.

### Filters
*   **Currency:** multiselect from available currencies in data
*   **Country of Risk:** multiselect from APAC country list
*   **Maturity Bucket:** 0-1Y / 1-3Y / 3-5Y / 5-7Y / 7-10Y / 10Y+ (computed from maturity − issue_dt)
*   **Amount Range:** min/max USD mn
*   **Issue Date Range:** from/to date pickers

### Seasonality Charts
1. **Heatmap (YoY × Month):** Year × Month pivot heatmap of total issuance (USD mn)
2. **YoY Bar (by Month):** Single-month selector → bar chart showing issuance per year for that month
3. **Monthly Trend:** All-years aggregated monthly totals line chart; current year vs prior year overlay

### Summary Stats
*   Total issuance (USD bn), bond count, avg per bond, currency count
*   Top 5 countries by volume, top 5 currencies by volume

---

## 9. Monte Carlo Tab — ✅ Complete

| Sub-tab | Status | Notes |
|---------|--------|-------|
| Price Paths | ✅ Wired | GBM with jumps, fan chart + sample paths + stats |
| Portfolio Risk | ✅ Wired | mc_portfolio_risk.run_portfolio_simulation(); SQL-first price data, random-walk fallback; VaR/CVaR/Sharpe/Sortino/MaxDD metrics + 3 plotly figs |
| Options Pricer | ✅ Wired | mc_options_pricer.run_options_simulation() + run_exotic_options_simulation(); European & barrier exotic; price/Greeks/payoff/paths charts |
| FX Forward MC | ✅ Wired | mc_fx_forward.run_fx_forward_simulation(); 5 pairs, tenor multiselect, forward dist/carry/paths/vol-sensitivity charts |

---

## 10. Signal Radar — Quant Signal Framework (Tab 10)

### Files
| File | Purpose |
|------|---------|
| `signal_engine.py` | `Signal` dataclass, 8 strategy classes, `SignalEngine` master class, `generate_signals()` |
| `rates_fx_signals.py` | `RatesFXSignalModel` — Multi-factor IRS & FX composite scores |
| `signal_db.py` | `quant_signals` MariaDB DB; `signals`, `signal_outcomes`, `signal_performance` tables; CRUD functions |
| `signal_planner.py` | `signals_to_trade_ideas()` bridge to Scenario Planner; `ASSET_CLASS_MAP` |

### 8 Strategies
1. **Momentum** — 20/60/120-day price momentum, long top quartile, short bottom quartile
2. **MultiTimeframeMomentum** — 6-horizon continuous MACD crossover model with Cross-Sectional Z-Score ranking
3. **ZScore** — Cross-sectional Z-Score of returns, mean-reversion signal
4. **RSI** — RSI(14) below 40 = long, above 60 = short
5. **Carry** — Long high-yield, short low-yield; Z-scored carry spread
6. **VolRegime** — Volatility regime switching (low-vol long, high-vol defensive)
7. **Correlation** — Low-correlation assets for portfolio hedge signals
8. **Seasonality** — Calendar-based (month-end effect, Q4 USD weakness, etc.)

### Signal Radar Sub-tabs
1. **📊 Signal Generator** — Select universes, min confidence, run all strategies, save to DB
2. **📡 Signal Monitor** — Active signals table, close signal form (exit price/reason)
3. **📈 Performance** — Strategy performance metrics, cumulative P&L equity curve (bps)
4. **🔮 → Scenario Planner** — Push active signals as trade ideas to Scenario Planner
5. **📡 IRS & FX Signals** — Multi-factor composite digest (Momentum, Value, Carry, Macro) for Asian Rates and FX

### Signal Dataclass Fields
`symbol`, `strategy`, `direction` (long/short), `entry_date`, `entry_price`, `confidence`, `signal_strength`, `metadata` (universe, params, edge_type, notes)

### Database Schema
- **signals:** signal_id, symbol, strategy, direction, entry_date, entry_price, status, confidence, signal_strength, metadata JSON, created_at
- **signal_outcomes:** outcome_id, signal_id FK, exit_date, exit_price, pnl_bps, return_pct, exit_reason
- **signal_performance:** perf_id, strategy, start_date, end_date, total_signals, win_rate, avg_pnl_bps, sharpe, metadata

---

## 11. Other Tabs

### 📊 FX Volatility (May 2026)
*   **Vol Monitor**: implied vs historical vol with lagged implied line (30d shift), shifted diff comparison
*   **Curve Structure**: forward vol curve across tenors, FVA forward vols, steepness Z-scores
*   **Vol-Carry**: static carry vs vol carry ratio, Z-scored
*   **Correlation**: pairwise FX correlation matrix
*   **Bug fixes**: `z_period` → `period` parameter, Bloomberg ticker column alignment for partial returns

### 🎲 Monte Carlo
*   **Price Paths**: GBM with jumps (Merton/Jump diffusion), fan chart, sample paths, summary stats
*   **Portfolio Risk**: multi-asset portfolio simulation, VaR/CVaR/Sharpe/Sortino/MaxDD, allocation charts
*   **Options Pricer**: European & exotic (barrier) Monte Carlo pricing, Greeks, payoff distribution
*   **FX Forward MC**: 5 pairs, tenor multiselect, forward distribution, carry analysis, vol sensitivity

---

## 12. Known Infrastructure State

### Bloomberg API
*   blp library: installed at site-packages/blp/blp.py
*   Native bql: **NOT installed** — falls back to blp
*   **Persistent session:** ✅ `get_bql_query()` in api_bloomberg.py returns a persistent BlpQuery singleton
*   **BDH fix (May 2026):** Filter missing tickers from BDH column selection instead of crashing with KeyError

### Data Pipeline
*   `s_sql.py`: ✅ update_bbgd() and update_bbgm() working
*   `s_data_load.py`: ✅ Date handling fixed; DuckDB support added
*   `s_data_prep.py`: Data transformation and preparation utilities (41 KB) — normalisation, reshaping, feature engineering for dashboard inputs
*   `s_data_analysis.py`: Full quantitative analysis suite (70 KB) — VaR, CVaR, Cornish-Fisher, stress tests, bubble detection, momentum, covariance
*   `s_data_plot.py`: Plotly charting helpers (13.5 KB) — reusable chart builders for all dashboard tabs
*   `s_data_hub.py`: Data Hub tab backend (11 KB) — coordinates SQL/BBG data sourcing for the Data Hub tab UI
*   `c_vari.py`: ✅ Production-grade data class, talib integrated, SQL+Bloomberg fallback
*   `financial_data.py`: ERV-architecture class — repositories now use s_data_load backend (May 2026)

### Macro Data Layer
*   `macro_data_fetcher.py` (31 KB): Bloomberg batch fetch for macro indicators — scheduled pulls for all Macro Monitor tickers
*   `macro_storage.py` (20 KB): Persistence layer for macro series — MariaDB write/read for economics dashboard
*   `pboc.py` (6.5 KB): PBOC-specific data fetching — MLF, LPR, and reserve ratio tickers; used by CFETS Model tab

### QuantLib
*   Installed in antig conda env (not b1)
*   Run: `conda run -n antig streamlit run U:/PythonN/pikachu.py`

---

## 13. Advanced Pre-Trade Analytics (May 2026)

### 🧩 Yield Curve PCA & Cointegration (rv_analyzer.py)
*   **PCA on Yield Curves:** `compute_yield_curve_pca()` — Decomposes historical zero-rate changes into PC1 (Level), PC2 (Slope), PC3 (Curvature) using sklearn. Supports USD, HKD, CNH, EUR. Configurable lookback. Returns factor loadings, explained variance, and PC time series.
*   **Cointegration Engine:** `compute_pair_cointegration()` — Engle-Granger cointegration test on any two carry spreads. Computes hedge ratio (OLS beta), spread Z-score, and **Half-Life of Mean Reversion** via Ornstein-Uhlenbeck process regression.
*   **Dependencies:** `sklearn.decomposition.PCA`, `statsmodels.tsa.stattools.coint`, `statsmodels.api.OLS`
*   **UI:** New "🧩 PCA & Cointegration" sub-tab in RiskV section (pikachu.py)

### 📡 CFTC COT Positioning Engine (positioning_engine.py) — NEW
*   **COT Data:** Weekly CFTC Commitment of Traders data for 8 G10 currencies (EUR, JPY, GBP, AUD, CAD, CHF, NZD, MXN) + 4 commodities (Gold, Silver, Crude Oil, Copper)
*   **Crowded Trade Detection:** 52-week and 3-year rolling Z-scores of non-commercial net positioning. Flags EXTREME LONG/SHORT (|Z| > 2.0), CROWDED (|Z| > 1.5), NEUTRAL
*   **Dealer Gamma Proxy:** `get_gamma_exposure()` — Estimates GEX using `OI × Spot² × ATM_Vol × √T`. Z-scored to flag pin risk (price pinning near large strike clusters)
*   **Positioning Heatmap:** Cross-asset summary table with net contracts, % OI, Z-scores, WoW change, squeeze risk
*   **Bloomberg Tickers:** IMM0xx NCNG/NCGS/TOTI Index series, futures OI (EC1/JY1/etc.)

### 📅 Event Playbook (event_playbook.py) — NEW
*   **Event Catalog:** 14 major macro events pre-mapped (US CPI, Core CPI, NFP, ISM, Retail Sales, FOMC; CN CPI, PMI, PBOC MLF; EU CPI, ECB; JP CPI, BOJ)
*   **Release Detection:** Identifies historical release dates from Bloomberg time series changes
*   **Beat/Miss/In-Line Bucketing:** Classifies each release based on actual vs consensus surprise
*   **Conditional Return Analysis:** For any target asset, computes T-5 to T+10 returns around each release, bucketed by Beat/Miss. Calculates win rates and average returns per horizon.
*   **Fan Chart Data:** `get_reaction_chart_data()` returns individual event paths + average paths for Beat/Miss overlays
*   **Recommendation Engine:** Auto-generates positioning recommendation based on historical win rates (>65% threshold)
*   **Default Assets:** 10 cross-asset reaction targets (USDCNH, EURUSD, USDJPY, GBPUSD, AUDUSD, US 10Y, US 2Y, SPX, Gold, DXY)

---

## 14. Key Files

| File | Path | Purpose | Size |
|------|------|---------|------|
| `pikachu.py` | `src/dashboard/` | Main Streamlit dashboard (canonical) | 277 KB |
| `fwdscanner.py` | `src/strategies/` | FX Forward Scanner + Roll Monitor | 32 KB |
| `vol_analyzer.py` | `src/risk/` | FX volatility analytics engine | 19 KB |
| `rv_analyzer.py` | `src/risk/` | RV analytics + PCA + Cointegration | 22 KB |
| `positioning_engine.py` | `src/risk/` | CFTC COT positioning + gamma proxy | 22 KB |
| `event_playbook.py` | `src/strategies/` | Macro event reaction analysis | 26 KB |
| `api_bloomberg.py` | `src/core/` | Bloomberg API wrapper (bdp/bdh/bulkref) | 12 KB |
| `ql_rates.py` | `src/pricing/` | QuantLib OIS curve builder utilities | 6.7 KB |
| `ir_curves.py` | `src/pricing/` | IRCurve/CurveSet framework | 46 KB |
| `s_data_analysis.py` | `src/data/` | Full quant analysis suite | 70 KB |
| `s_data_prep.py` | `src/data/` | Data transformation / feature engineering | 41 KB |
| `signal_engine.py` | `src/strategies/` | 8 signal strategies + SignalEngine | 37 KB |
| `macro_framework.py` | `src/strategies/` | 9-angle country scoring system | 22 KB |
| `financial_data.py` | `src/strategies/` | ERV-pattern data class | 28 KB |
| `c_vari.py` | `src/pricing/` | Production data class | 30 KB |
| `xva_engine.py` | `src/risk/` | SA-CCR + FVA analytics | 14 KB |
| `demark.py` | `src/pricing/` | DeMark indicators library | 25 KB |
| `bfix_engine.py` | `src/pricing/` | BFIX fixing model engine | 17 KB |
| `macro_data_fetcher.py` | `src/data/` | Bloomberg macro batch fetcher | 31 KB |

---

## 15. Infrastructure & Supporting Modules (Full Inventory)

### 🤖 LLM Infrastructure (`src/core/`)
| File | Purpose |
|------|---------|
| `llm_agent.py` | LLM agent orchestration — tool dispatch, conversation state, streaming |
| `llm_providers.py` | Multi-provider abstraction — MiniMax, OpenAI, Anthropic, Groq, DeepSeek, Ollama |
| `llm_tools.py` | Tool implementations — list_tables, load_series, query_db, BBG lookups |
| `oauth2.py` | OAuth2 flow for Gmail/Google API integration |
| `api_gmail.py` | Gmail API wrapper — send/receive for alert notifications |
| `gmail.py` | Gmail helper utilities |
| `cfg_base.py` | Base configuration — DB connection strings, API endpoints, env vars |
| `timedate.py` | Date/time utilities (business day calculation helpers) |

### 📐 Data Utilities (`src/data/`)
| File | Purpose |
|------|---------|
| `s_data_prep.py` | Data preparation pipeline — normalisation, resampling, feature engineering |
| `s_data_plot.py` | Plotly chart builder utilities — reusable charting helpers across all tabs |
| `s_data_hub.py` | Data Hub tab backend — coordinates SQL/BBG dual-source data for hub UI |
| `macro_data_fetcher.py` | Bloomberg macro batch fetcher — scheduled pulls for macro series |
| `macro_storage.py` | Macro persistence layer — MariaDB write/read for all economic indicators |
| `pboc.py` | PBOC data module — MLF, LPR, reserve ratio tickers for CFETS tab |
| `Multi_dm.py` | Multi-dimensional macro data handler — cross-country data alignment |
| `bbg_classifier.py` | Bloomberg ticker classifier — determines asset class, currency, sector |

### 📊 BFIX Fixing Model (`src/pricing/bfix_engine.py`)
*   **Engine:** BFIX Winter 2026 model ported from Excel (Apr 2026)
*   **BASKET_WEIGHTS:** 22-currency CFETS basket with official weightings
*   **update_bfix_db():** Fetches F043 (16:30 prev) + F193 (07:30 curr) from Bloomberg → `CFETS.bfix_prices` MariaDB table. NDF fallback for holiday gaps (KRW, MYR, PHP, IDR, INR)
*   **compute_cfets_parity():** 3-component model in bps — Market Factor + Basket Factor + Implied CCF residual
*   **fit_cfets_sensitivity():** Rolling OLS regression (21-day window) — extracts beta, R², and CCF as regression intercept
*   **detect_regime_changes():** CUSUM test on fixing changes to identify structural breaks
*   **Status:** Engine complete; integration into CFETS Model tab complete

### 📈 DeMark Technical Indicators (`src/pricing/demark.py`)
*   **td_setup():** 9-bar setup phase — bullish (positive) / bearish (negative) counts
*   **td_sequential():** Full TD Sequential indicator
*   **td_cd():** TD Countdown (13-bar) following a completed setup
*   **td_trendline():** Dynamic support/resistance trendlines from swing pivots
*   **td_breakout():** N-bar breakout detection (buy/sell arrays)
*   **td_stochastic():** Demark's %K/%D stochastic variant
*   **td_support_resistance():** Clustered pivot-based S/R levels
*   **find_divergence():** Bullish/bearish divergence between price and any indicator
*   **get_signal_summary():** Single-call composite signal dict for any OHLC series
*   **Status:** Standalone library — available for Signal Radar integration (not yet wired)

### 💱 FX Macro Carry Model (`src/pricing/fx_carry_*.py`)
| File | Purpose |
|------|---------|
| `fx_carry_tickers.py` | Bloomberg tickers for 6 macro differentials per FX pair |
| `fx_carry_data.py` | Bloomberg data fetcher for carry model inputs |
| `fx_carry_model.py` | OLS regression — 6 macro differentials (swap, CPI, RGDP, M1 velocity, M1 growth, debt) with 1-3 month lags → FX level forecast + contribution bar chart |
*   **ForecastResult dataclass:** pair, level, pct_diff, R², coefficients, per-variable contributions
*   **Status:** Standalone model — not yet wired to a dashboard tab

### ⚖️ XVA Engine (`src/risk/xva_engine.py`)
*   **SA-CCR (Basel III):** `calc_saccr_trade()` — Standardised Approach for Counterparty Credit Risk for FX forwards/swaps. Computes RC, AddOn_FX, PFE multiplier, EAD = α×(RC+PFE), capital charge = EAD×RW×8%
*   **FVA:** `calc_fva_trade()` — Funding Valuation Adjustment using simplified EPE approach. Computes FVA cost, carry P&L, all-in P&L, breakeven carry (bps)
*   **Portfolio aggregation:** `calc_saccr_portfolio()` / `calc_fva_portfolio()` — aggregate across trade books
*   **Streamlit-ready:** `trades_from_dicts()` / `saccr_results_to_dicts()` / `fva_results_to_dicts()` for st.data_editor integration
*   **Default example trades:** 3 FX forwards (EURUSD/Deutsche Bank, USDJPY/MUFG, USDCNH/ICBC)
*   **Status:** Engine complete — no dashboard tab yet; candidate for a new **XVA/Counterparty Risk** sub-tab in RiskV

### 🌏 Macro Scoring Framework (`src/strategies/macro_framework.py` + `macro_scoring.py` + `macro_tickers.py` + `macro_runner.py`)
| File | Purpose |
|------|---------|
| `macro_framework.py` | **9-angle country scoring system** — BOP (25%), Inflation (15%), Growth (15%), Financial Condition (15%), Monetary Policy (10%), Fiscal (5%), Terms of Trade (5%), Capital Flows (5%), Political Risk (5%). Covers 13 Asia + 7 G7 countries. `MacroFramework.compute_all_scores()` → Z-score normalised 0-100 per angle → weighted composite score + sentiment |
| `macro_scoring.py` | Angle-level scoring calculations and cross-country ranking |
| `macro_tickers.py` | Bloomberg ticker registry for all macro indicators per country/angle |
| `macro_runner.py` | Orchestration — runs full macro update cycle: fetch → score → store |
*   **Status:** Framework built; feeding the Macro Monitor Board tab (partially). Full 9-angle UI not yet exposed

### 🏦 CBBC & Warrant Structured Products (`src/strategies/`)
| File | Purpose |
|------|---------|
| `CBBC.py` | HKEX CBBC full list downloader → HSI-filtered CBBC barrier chart (Hedge ratio per call level) |
| `CBBC_plt1.py` | CBBC chart plotting utilities |
| `CBBC_sql.py` | CBBC data persistence to MariaDB |
| `Warrant_sql.py` | Warrant data persistence to MariaDB |
*   **Status:** Legacy standalone scripts — not wired to any dashboard tab. Candidate for a future **Structured Products** tab

### 🔄 Backtesting Package (`backtest/` — root level)
*   **Location:** `U:/PythonN/backtest/` (separate from `src/`)
*   **Full event-driven framework:** 8 modules, ~130 KB total

| File | Purpose |
|------|---------|
| `engine.py` | `BacktestEngine` (event-driven) + `VectorizedBacktestEngine` (fast pandas-based) + `run_backtest()` convenience function |
| `strategy.py` | `Strategy` ABC + `Signal`/`SignalType` dataclasses + `create_strategy()` factory |
| `portfolio.py` | `Portfolio` class — cash, positions, P&L, commission, slippage, order execution |
| `data.py` | `BacktestData` + `DataIterator` — multi-asset OHLCV data container |
| `metrics.py` | `PerformanceMetrics` (total/annualized return, Sharpe, Sortino, win rate) + `RiskMetrics` (VaR, CVaR, max DD, beta) |
| `optimization.py` | Parameter grid search + walk-forward optimization |
| `visualization.py` | Plotly equity curves, drawdown charts, trade distribution charts |
| `example_usage.py` | Full demonstration of engine usage |
*   **Status:** Standalone, production-quality framework — **not yet wired to any dashboard tab**. Candidate for a future **🔄 Strategy Backtester** tab in PLANNING group

### 🛠️ Strategies Support (`src/strategies/`)
| File | Purpose |
|------|---------|
| `China_routine.py` | PBOC/China data routine — scheduled fetch for CNH/PBOC metrics |
| `routine.py` | General daily routine orchestration wrapper |
| `macro_bt.py` | Quick macro backtest runner using macro scores as signals |
| `momentum_backtest.py` | Momentum strategy backtest (standalone, uses backtest/ package) |
| `_patch_pikachu.py` | Hotfix / monkey-patch script for pikachu.py — temporary patches |

### 🔧 Backtest (`src/backtest/` inside src)
*   `c_ws.py` (18 KB) — Worksheets backend module: Bloomberg + DB dual-source data loading for the **Worksheets** tab; `c_ws` is referenced in the tab architecture
*   `hsi_morning_momentum.py` (20 KB) — HSI morning momentum strategy and signals
*   `backtest1.py` / `backtrade1.py` / `gptbt.py` — experimental backtest scripts

### 🔧 Scripts (`scripts/`)
| File | Purpose |
|------|---------|
| `migrate_db_v2.py` | MariaDB schema migration script (v2) |
| `run_db_migrate_cross.py` | Cross-database migration runner |
| `run_update_bbgm.py` | Trigger Bloomberg monthly data update (bbgm) |
| `force_bind.py` | Bloomberg session force-bind utility |
| `probe_nas.py` | NAS connectivity probe |
| `morning.bat` | Morning startup script (bat) |
| `qldate.py` / `quantlib_try.py` / `trial1.py` | QuantLib exploration / test scripts |

---

## 16. Recent Bug Fixes & Stability Enhancements (May 2026)

To resolve technical debt and ensure dashboard stability for live PM usage, a series of bug fixes and core enhancements were implemented:

### 1. NumPy 2.0 Compatibility Patches
*   **Problem:** NumPy 2.0 removed `np.NaN`, causing runtime failures in Bloomberg `pdblp` library and options scanner.
*   **Resolution:** Implemented dynamic monkeypatching (`np.NaN = np.nan`) at the entry points of `pikachu.py` and `src/core/api_bloomberg.py` to maintain backwards compatibility.

### 2. Scenario Planner Results Verification
*   **Problem:** Crashes occurred in the Results tab during dataframe rendering due to pandas namedtuple column renaming clashes.
*   **Resolution:** Modified column projection logic in `pikachu.py` to safely reference pandas row tuple values by position and name without renaming collisions.

### 3. RiskV Interface Stability
*   **Problem:** Duplicate Streamlit widget IDs caused app crashes when navigating between RiskV sub-tabs.
*   **Resolution:** Assigned unique widget keys (e.g. `riskv_bucket_lookback`, `riskv_monitor_lookback`) to all lookback sliders across the RiskV monitor tabs.

### 4. Strategy Backtester SQL Integration
*   **Problem:** Missing package path qualifications in `backtest/data.py` prevented proper loading of data engine modules when launched from different working directories.
*   **Resolution:** Upgraded imports in `backtest/data.py` to use fully qualified imports (`from src.data.s_data_load import s_data_load`) with local-import fallbacks.

### 5. Funding Monitor Performance Caching
*   **Problem:** Repeated Bloomberg BDP queries for Tom/TN settlement dates (`SETTLE_DT`) caused severe UI latency during user interactions.
*   **Resolution:** Designed an on-disk settlement date caching layer (`settle_cache.json` in user home directory) in `fwdscanner.py` that records BDP outputs and stores lookup failures, bypassing redundant Bloomberg network queries.

---

## 17. Remaining Roadmap

### Short-term
1. ✅ **Monte Carlo wiring** — Done: mc_portfolio_risk.py, mc_options_pricer.py, mc_fx_forward.py all wired into Monte Carlo tab (Apr 2026)
2. ✅ **BQL session singleton** — Done: `get_bql_query()` in api_bloomberg.py
3. ✅ **Forward Scanner enhancements (May 2026)** — Composite signal, carry-to-risk, roll-down, momentum, curve signals, scenario shocks, cross-pair scan, per-currency curve mapping
4. ✅ **Roll Monitor (May 2026)** — TN start-date aligned, spot-date period, calendar-correct summation
5. ✅ **Advanced RV (May 2026)** — PCA on yield curves, Engle-Granger cointegration, half-life calculation
6. ✅ **CFTC COT Positioning (May 2026)** — G10 FX + commodity positioning, crowded trade Z-scores, dealer gamma proxy
7. ✅ **Event Playbook (May 2026)** — 14 macro events, beat/miss bucketing, conditional return analysis, fan charts
8. ✅ **IRS & FX Signal Digest (May 2026)** — Multi-factor composite model integrated into Signal Radar
9. ✅ **MTF Momentum & Cross-Sectional (May 2026)** — Upgraded Signal Engine with 6-horizon continuous MACD and group aggregations
10. ✅ **Vanilla Options Scanner (May 2026)** — OTM Call/Put pricing matrices, percentiles, and halfway decay
11. ✅ **Macro Monitor Board (May 2026)** — Fed Funds implied policy curve, inflation tables, Business Cycle trackers
12. ✅ **Dashboard Architecture Refactoring (May 2026)** — Extracted heavy logic into MVC `src/dashboard/engines/` (`RatesCurveEngine`, `FXPointsEngine`, `RelativeValueEngine`, `OptionPricingEngine`, `BondPricingEngine`).
13. ✅ **Pre-computation Engine (May 2026)** — Wired heavy scanners (Seasonality) into `precompute_dashboard.py` background hooks to improve UI load speeds.
14. ✅ **UI/UX Beautification (May 2026)** — Replaced standard light-mode layouts with a premium dark-mode Bloomberg-terminal aesthetic, glassmorphic metric cards, custom active-tab pill selectors, gradient hero headers, custom scrollbars, and neon green/coral delta badges.

### Medium-term
15. ✅ **Wire Positioning & Playbook to pikachu.py UI** — Done: added to sidebar and created `pikachu_pretrade_tabs.py` (May 2026)
16. ✅ **LLM Assistant context injection** — Done: added `gather_llm_context()` for dynamic tab/data tracking (May 2026)
17. ✅ **financial_data.py migration** — Done: repositories now use `s_data_load` backend (May 2026)
18. ✅ **Parallel data loading** — Done: dashboard uses parallel loaders via `VariableContainer` (May 2026)
19. ✅ **Yield buckets for Bond Issuance** — Done: added yield field and bucketing filters (May 2026)
20. ✅ **System Hardening & SQL Safety** — Done: Enforced parameterized queries and table allowlists (`_validate_table`) to prevent SQL injection across data modules (May 2026)
21. ✅ **Code Optimization (iterrows elimination)** — Done: Replaced slow `.iterrows()` with `np.select` vectorization, bulk SQL inserts (`executemany`), and comprehensions in `s_data_analysis`, `macro_storage`, and `pikachu` (May 2026)
22. ✅ **Structural Integrity & Lazy Imports** — Done: Replaced fragile `exec(open())` patterns in `routine.py` with safe `importlib` execution (May 2026)
23. ✅ **Core API Stability** — Done: Fixed mutable default arguments in `api_bloomberg.py` and improved connection caching (May 2026)
24. ✅ **Backtest Walk-Forward Validation** — Done: Added `walk_forward_validate` to backtesting framework for rolling OOS evaluation (May 2026)
25. **Wire bfix_engine.py to CFETS tab** — integrate BFIX prediction panel into existing CFETS Model tab
26. **Wire demark.py to Signal Radar** — add DeMark Sequential/Countdown as a 9th strategy option
27. **Wire fx_carry_model.py** — expose FX Macro Carry regression forecast as a new sub-tab in FX Volatility or QuantLib tab
28. **Wire xva_engine.py** — add XVA/Counterparty Risk sub-tab to RiskV Pre-Trade tab
29. ✅ **Reconcile pikachu.py duplication (May 2026)** — Overwrote root-level `pikachu.py` with `src/dashboard/pikachu.py` to keep them identical.
30. **9-angle Macro Scoring tab** — expose `macro_framework.py` full country scorecard as a new PLANNING tab

### Long-term
31. ✅ **Backtest tab (May 2026)** — Integrated the `backtest/` package as a dashboard tab (Strategy Backtester).
32. **Power user macros** — Save and replay tab configurations
33. **PDF report export** — Generate branded macro PM one-pagers
34. ✅ **Signal Radar enhancements** — Done: implemented ensemble strategies (Positioning + Playbook) (May 2026)
35. **Trade Structuring Optimizer** — Given a view, rank expression structures (spot/fwd/options) by reward-to-risk and capital efficiency

---

## 18. Top-Tier Hedge Fund PM Dashboard Features (NEW)

To transition this system into a world-class terminal for a multi-asset hedge fund portfolio manager, the following core modules are recommended to be added to the roadmap:

### 1. Portfolio Risk & Attribution Blotter (Live Risk)
*   **Marginal VaR & Contribution**: Decompose current active portfolio risk by asset class, geography, and specific risk factors (inflation, curve slope, FX spot).
*   **Greeks Attribution**: Aggregate multi-asset option portfolios to display net Delta, Gamma, Vega, and Theta exposures.
*   **Limit Alerts**: Visual warnings and auto-generated alerts (email/slack via Gmail API) if VaR, leverage, or concentration exceed pre-set thresholds.

### 2. Liquidity & Microstructure Monitor
*   **Bid-Ask Spread Analytics**: Monitor real-time and historical spread widening/tightening across major FX pairs and interest rate swaps.
*   **Market Depth & Order Flow**: Estimate order book liquidity and compute transaction cost analysis (TCA) to determine optimal execution size.

### 3. Macro Regime Switching & Stress Engine
*   **Regime Classification**: Markov regime-switching models to classify current market environments (e.g., Stagflationary, Growth Shock, Low-Vol Carry).
*   **Historical Stress Shocks**: Apply historical macroeconomic shocks (2008 GFC, 2013 Taper Tantrum, 2020 COVID) directly to the active portfolio.

### 4. Central Bank Sentiment Tracker (NLP/LLM)
*   **Hawk-Dove Indexing**: Automatically scrape and score FOMC minutes, ECB press releases, and BOJ speeches using LLM assistants to assign a quantitative hawk/dove score (-10 to +10).
*   **Policy Path Heatmaps**: Visualizes market-implied rate hike paths vs. central bank member dot plots.

### 5. Trade Expression Optimizer
*   **Vol-implied Structuring**: Given a macro view (e.g., long USDCNH), automatically rank trade structures (Cash Spot vs. Outright Fwd vs. Vanilla Option vs. Risk Reversal) based on cost, probability of success, and margin efficiency.


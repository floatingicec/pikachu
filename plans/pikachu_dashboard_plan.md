# Pikachu Dashboard: The Macro Hedge Fund PM Terminal

## Overview
**Pikachu (pikachu.py)** is the single, unified Streamlit dashboard and quantitative finance toolkit for Macro Hedge Fund PMs. It is the **only** entry point — all legacy standalone apps have been archived.

---

## 1. Core Architecture & Scope

*   **Framework:** Streamlit — pikachu.py is the sole app (**~5000 lines**, May 2026).
*   **Data Layer:**
    *   Bloomberg: blp library (via api_bloomberg.py) — routes through blp.BlpQuery()
    *   Native bql module: **NOT installed** — bq = None. Falls back to blp.
    *   MariaDB: s_sql.py + s_data_load.py — fully operational.
*   **Variable Class:** c_vari.py remains the production data class. financial_data.py is a cleaner ERV-pattern draft but **not yet wired** to s_data_load.

---

## 2. Tab Status (Full Code Review — May 2026)

| Tab | Name | Status | Notes |
|-----|------|--------|-------|
| 1 | 🗄️ Database Viewer | ✅ Live | MariaDB browser with pagination, on-demand loading |
| 2 | 📋 Worksheets | ✅ Live | Bloomberg + DB dual source, c_ws integrated |
| 3 | 🔧 Variable Workshop | ✅ Live | 3-stage: Universe Manager → Chart Explorer → Transform & Save |
| 4 | 📊 Data Analysis | ✅ Live | VAR, Bubble Detection, Momentum, Stress Test |
| 5 | 📐 QuantLib Pricer | ✅ Live (Enhanced May 2026) | IR Curves + FX Forward Scanner + Options Pricer + Cross-Pair Scanner + Roll Monitor |
| 6 | 🔮 Scenario Planner | ✅ Live | Scenario Builder + Trade Ideas + Results + IR Curves (merged) |
| 7 | 🤖 LLM Assistant | ✅ Live | Chat + tool execution + Obsidian News Vault |
| 8 | 🇨🇳 CFETS Model | ✅ Live | Market Status + Basket Calculator + Parity Predictions + Sensitivity & CCF |
| 9 | 📅 Bond Issuance Monitor | ✅ Live | CSV/Excel upload → SQL cache; filters by currency/country/tenor/amount/date; 3 seasonality charts |
| 10 | 🎯 Signal Radar | ✅ Live | 7 quant strategies → signal DB → push to Scenario Planner |
| — | 📊 FX Volatility | ✅ Live | Vol Monitor, Curve Structure, Vol-Carry, Correlation |
| — | 🤖 LLM Assistant | ✅ Live | Multi-provider LLM chat + tool execution + Obsidian News Vault |
| — | 📓 Obsidian | ✅ Live | News vault, tagging, LLM summarization |
| — | 🎲 Monte Carlo | ✅ Live | Price Paths, Portfolio Risk, Options Pricer, FX Forward MC |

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
| `signal_engine.py` | `Signal` dataclass, 7 strategy classes, `SignalEngine` master class, `generate_signals()` |
| `signal_db.py` | `quant_signals` MariaDB DB; `signals`, `signal_outcomes`, `signal_performance` tables; CRUD functions |
| `signal_planner.py` | `signals_to_trade_ideas()` bridge to Scenario Planner; `ASSET_CLASS_MAP` |

### 7 Strategies
1. **Momentum** — 20/60/120-day price momentum, long top quartile, short bottom quartile
2. **ZScore** — Cross-sectional Z-Score of returns, mean-reversion signal
3. **RSI** — RSI(14) below 40 = long, above 60 = short
4. **Carry** — Long high-yield, short low-yield; Z-scored carry spread
5. **VolRegime** — Volatility regime switching (low-vol long, high-vol defensive)
6. **Correlation** — Low-correlation assets for portfolio hedge signals
7. **Seasonality** — Calendar-based (month-end effect, Q4 USD weakness, etc.)

### Signal Radar Sub-tabs
1. **📊 Signal Generator** — Select universes, min confidence, run all 7 strategies, save to DB
2. **📡 Signal Monitor** — Active signals table, close signal form (exit price/reason)
3. **📈 Performance** — Strategy performance metrics, cumulative P&L equity curve (bps)
4. **🔮 → Scenario Planner** — Push active signals as trade ideas to Scenario Planner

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
*   s_sql.py: ✅ update_bbgd() and update_bbgm() working
*   s_data_load.py: ✅ Date handling fixed
*   c_vari.py: ✅ Production-grade, talib integrated, SQL+Bloomberg fallback
*   financial_data.py: Draft ERV-architecture class — superior design but requires wiring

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

| File | Purpose | Lines |
|------|---------|-------|
| `pikachu.py` | Main Streamlit dashboard | ~5450 |
| `fwdscanner.py` | FX Forward Scanner + Roll Monitor | ~630 |
| `vol_analyzer.py` | FX volatility analytics engine | ~480 |
| `rv_analyzer.py` | RV analytics + PCA + Cointegration | ~580 |
| `positioning_engine.py` | CFTC COT positioning + gamma proxy | ~550 |
| `event_playbook.py` | Macro event reaction analysis | ~640 |
| `api_bloomberg.py` | Bloomberg API wrapper (bdp/bdh/bulkref) | ~300 |
| `ql_rates.py` | QuantLib OIS curve builder utilities | — |
| `ir_curves.py` | IRCurve/CurveSet framework | — |

---

## 15. Remaining Roadmap

### Short-term
1. ✅ **Monte Carlo wiring** — Done: mc_portfolio_risk.py, mc_options_pricer.py, mc_fx_forward.py all wired into Monte Carlo tab (Apr 2026)
2. ✅ **BQL session singleton** — Done: `get_bql_query()` in api_bloomberg.py
3. ✅ **Forward Scanner enhancements (May 2026)** — Composite signal, carry-to-risk, roll-down, momentum, curve signals, scenario shocks, cross-pair scan, per-currency curve mapping
4. ✅ **Roll Monitor (May 2026)** — TN start-date aligned, spot-date period, calendar-correct summation
5. ✅ **Advanced RV (May 2026)** — PCA on yield curves, Engle-Granger cointegration, half-life calculation
6. ✅ **CFTC COT Positioning (May 2026)** — G10 FX + commodity positioning, crowded trade Z-scores, dealer gamma proxy
7. ✅ **Event Playbook (May 2026)** — 14 macro events, beat/miss bucketing, conditional return analysis, fan charts

### Medium-term
8. ✅ **Wire Positioning & Playbook to pikachu.py UI** — Done: added to sidebar and created `pikachu_pretrade_tabs.py` (May 2026)
9. ✅ **LLM Assistant context injection** — Done: added `gather_llm_context()` for dynamic tab/data tracking (May 2026)
10. ✅ **financial_data.py migration** — Done: repositories now use `s_data_load` backend (May 2026)
11. ✅ **Parallel data loading** — Done: dashboard uses parallel loaders via `VariableContainer` (May 2026)
12. ✅ **Yield buckets for Bond Issuance** — Done: added yield field and bucketing filters (May 2026)

### Long-term
13. **Power user macros** — Save and replay tab configurations
14. **PDF report export** — Generate branded macro PM one-pagers
15. ✅ **Signal Radar enhancements** — Done: implemented ensemble strategies (Positioning + Playbook) (May 2026)
16. **Trade Structuring Optimizer** — Given a view, rank expression structures (spot/fwd/options) by reward-to-risk and capital efficiency

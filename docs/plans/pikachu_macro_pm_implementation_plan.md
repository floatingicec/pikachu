# Pikachu Macro PM Terminal: Implementation & Improvement Plan

**Date:** June 2026
**Author:** Auto-generated gap analysis
**Objective:** Transform Pikachu from a quantitative analysis dashboard into a complete, production-grade macro hedge fund PM terminal covering FX, Rates, Equities, Commodities, and Volatilities.

---

## Executive Summary

Pikachu is architecturally mature (MVC engines, dual DB, 23 tabs, 12 signal strategies) with deep FX and macro coverage. However, it has critical gaps that prevent a PM from using it as a primary terminal:

| Area | Current Grade | Target Grade | Key Gaps |
|------|:---:|:---:|------|
| **FX** | B+ | A | FX carry model unwired, no trade expression optimizer |
| **Rates** | C | A- | No swap pricing, no swaptions, no inflation breakevens |
| **Equities** | D | B+ | No dedicated equity analytics at all |
| **Commodities** | D | B+ | No curve analysis, no spreads, no supply/demand |
| **Volatility** | C+ | A- | No vol surface fitting, no exotic QL pricing, no cross-asset vol |
| **Portfolio/Risk** | D | A | No live blotter, no P&L tracking, no position limits |
| **Macro** | A- | A | Missing regime switching and CB NLP |
| **Regional Flows (Korea)** | A | A | Completed: KRX, KOFIA, SEIBRO, ETF Swap channel, BOK ECOS |
| **Infrastructure** | B | A- | 5 broken render imports, `main()` undefined |

**Plan Structure:** 7 Phases over ~14 weeks, ordered by PM impact.

---

## Phase 0 — Critical Bug Fixes & Wiring (Week 1)

> Fix broken infrastructure and wire completed-but-orphaned engines before building anything new.

### 0.1 Fix Broken Render Imports

| Item | File | Issue | Fix |
|------|------|-------|-----|
| `render_llm_assistant_tab` | `pikachu.py:969` | Called in `_render_section()` but never defined/imported | Create `llm_tab.py` or inline, then import |
| `render_obsidian_tab` | `pikachu.py:973` | Same — called but missing | Create `obsidian_tab.py` or inline, then import |
| `render_bond_issuance_tab` | `pikachu.py:977` | Same — called but missing | Create `bond_issuance_tab.py` or inline, then import |
| `render_signal_radar_tab` | `pikachu.py:979` | Same — called but missing | Create `signal_radar_tab.py` or inline, then import |
| `render_cfets_tab` | `pikachu.py:957` | Same — called but missing | Create `cfets_tab.py` or inline, then import |

**Status:** 📋 PENDING
**Effort:** 1 day
**Files:** `src/dashboard/pikachu.py`, 5 new `*_tab.py` files or inline functions

### 0.2 Fix `main()` Undefined

| Item | File | Issue | Fix |
|------|------|-------|-----|
| `main()` not defined | `pikachu.py:1855-1856` | `if __name__ == "__main__": main()` crashes on direct execution | Define `main()` that wraps the module-level sidebar/section logic |

**Status:** 📋 PENDING
**Effort:** 30 minutes

### 0.3 Wire Orphaned Engines to Dashboard

These engines are **100% complete** in code but have no UI. Each needs a Streamlit tab or sub-tab.

| Engine | Source File | Lines | Wire To | New Tab/Sub-tab |
|--------|-----------|-------|---------|-----------------|
| **XVA / SA-CCR** | `src/risk/xva_engine.py` | 380 | RiskV Pre-Trade | New sub-tab "Counterparty Risk" |
| **BFIX Fixing** | `src/pricing/bfix_engine.py` | ~400 | CFETS Model tab | New sub-tab "BFIX Prediction" |
| **FX Carry Model** | `src/pricing/fx_carry_model.py` | ~300 | FX group or QuantLib | New sub-tab "Macro Carry Model" |
| **DeMark Indicators** | `src/pricing/demark.py` | ~600 | Signal Radar | 9th strategy in `signal_engine.py` registry |
| **CBBC / Warrants** | `src/strategies/CBBC*.py` | ~500 | New tab | "Structured Products" under PLANNING |

**Status:** 📋 PENDING
**Effort:** 3 days
**Priority:** HIGH — this is free value; the code exists, it just needs UI.

### 0.4 Bubble Detection Stub

| Item | File | Issue | Fix |
|------|------|-------|-----|
| Bubble Detection | `pikachu.py:437-439` | Shows `st.info("migrated to src/strategies/implementations")` — no actual analysis runs | Wire to `src/strategies/implementations/` or inline the LPPL/log-periodic model |

**Status:** 📋 PENDING
**Effort:** 0.5 day

---

## Phase 1 — Portfolio & Book Management (Weeks 2-4)

> The single most critical gap. A PM cannot use a terminal that doesn't know their positions.

### 1.1 Database Schema Extension

**New tables** in `pikachu_v2_schema.sql`:

```sql
-- Core portfolio tables
CREATE TABLE portfolios (
    portfolio_id    INT AUTO_INCREMENT PRIMARY KEY,
    portfolio_name  VARCHAR(100) NOT NULL UNIQUE,
    base_currency   VARCHAR(3) DEFAULT 'USD',
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE positions (
    position_id     INT AUTO_INCREMENT PRIMARY KEY,
    portfolio_id    INT NOT NULL,
    symbol          VARCHAR(50) NOT NULL,
    asset_class     ENUM('FX','RATES','EQUITY','COMMODITY','VOL','CREDIT') NOT NULL,
    direction       ENUM('LONG','SHORT') NOT NULL,
    notional        DECIMAL(18,2) NOT NULL,
    entry_price     DECIMAL(18,8) NOT NULL,
    entry_date      DATE NOT NULL,
    current_price   DECIMAL(18,8),
    unrealized_pnl  DECIMAL(18,2),
    realized_pnl    DECIMAL(18,2) DEFAULT 0,
    status          ENUM('OPEN','CLOSED','PARTIAL') DEFAULT 'OPEN',
    -- Risk fields
    dv01            DECIMAL(18,4),
    delta           DECIMAL(18,8),
    gamma           DECIMAL(18,8),
    vega            DECIMAL(18,4),
    theta           DECIMAL(18,4),
    -- Meta
    strategy_tag    VARCHAR(100),
    notes           TEXT,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(portfolio_id),
    INDEX idx_positions_symbol (symbol),
    INDEX idx_positions_status (status)
);

CREATE TABLE pnl_daily (
    pnl_id          INT AUTO_INCREMENT PRIMARY KEY,
    portfolio_id    INT NOT NULL,
    trade_date      DATE NOT NULL,
    total_pnl       DECIMAL(18,2),
    fx_pnl          DECIMAL(18,2) DEFAULT 0,
    rates_pnl       DECIMAL(18,2) DEFAULT 0,
    equity_pnl      DECIMAL(18,2) DEFAULT 0,
    commodity_pnl   DECIMAL(18,2) DEFAULT 0,
    vol_pnl         DECIMAL(18,2) DEFAULT 0,
    carry_pnl       DECIMAL(18,2) DEFAULT 0,
    roll_pnl        DECIMAL(18,2) DEFAULT 0,
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(portfolio_id),
    UNIQUE INDEX idx_pnl_daily (portfolio_id, trade_date)
);

CREATE TABLE trade_journal (
    journal_id      INT AUTO_INCREMENT PRIMARY KEY,
    position_id     INT,
    trade_date      DATE NOT NULL,
    symbol          VARCHAR(50) NOT NULL,
    direction       ENUM('LONG','SHORT') NOT NULL,
    rationale       TEXT,
    thesis_tags     JSON,
    outcome         ENUM('WIN','LOSS','OPEN') DEFAULT 'OPEN',
    lessons         TEXT,
    FOREIGN KEY (position_id) REFERENCES positions(position_id)
);

CREATE TABLE position_limits (
    limit_id        INT AUTO_INCREMENT PRIMARY KEY,
    portfolio_id    INT NOT NULL,
    limit_type      ENUM('VAR','NOTIONAL','CONCENTRATION','LEVERAGE','LOSS') NOT NULL,
    limit_value     DECIMAL(18,4) NOT NULL,
    current_value   DECIMAL(18,4),
    breach_action   ENUM('WARN','BLOCK','ALERT') DEFAULT 'WARN',
    FOREIGN KEY (portfolio_id) REFERENCES portfolios(portfolio_id)
);
```

**Status:** 📋 PENDING
**Effort:** 1 day

### 1.2 Portfolio Engine (`src/dashboard/engines/portfolio_engine.py`)

| Function | Purpose |
|----------|---------|
| `get_positions(portfolio_id, status='OPEN')` | Load all open positions with current marks |
| `mark_to_market(positions)` | Fetch latest prices via Bloomberg/DB, compute unrealized P&L |
| `add_position(portfolio_id, symbol, direction, notional, entry_price)` | Insert new position |
| `close_position(position_id, exit_price, exit_date)` | Mark closed, compute realized P&L |
| `compute_portfolio_greeks(positions)` | Aggregate Delta, Gamma, Vega, Theta across all option positions |
| `compute_marginal_var(positions, confidence=0.95)` | Each position's contribution to total portfolio VaR |
| `compute_pnl_attribution(portfolio_id, date_range)` | Decompose daily P&L by asset class, by factor (spot, carry, roll, vol) |
| `check_limits(portfolio_id)` | Compare current risk metrics against `position_limits` table, return breaches |
| `compute_concentration(positions)` | Herfindahl index by asset class, geography, single-name |
| `generate_daily_pnl_record(portfolio_id)` | End-of-day snapshot into `pnl_daily` |

**Status:** 📋 PENDING
**Effort:** 4 days
**Dependencies:** Existing `mc_portfolio_risk.py` (VaR/CVaR), `xva_engine.py` (SA-CCR), Bloomberg API

### 1.3 Dashboard Tab: Portfolio Blotter (`src/dashboard/portfolio_tab.py`)

**Sub-tabs:**

| Sub-tab | Content |
|---------|---------|
| **Blotter** | `st.data_editor` of open positions (editable notional/notes), live P&L column, color-coded direction, Mark-to-Market button |
| **P&L Dashboard** | Daily/MTD/YTD equity curve (Plotly area chart), P&L by asset class stacked bar, P&L attribution waterfall |
| **Risk Monitor** | Marginal VaR contribution table + pie chart, portfolio Greeks summary cards (net delta/gamma/vega/theta), limit utilization gauges |
| **Trade Journal** | Form to log new trades (rationale, thesis tags), historical journal with outcome tagging, win/loss statistics |

**Status:** 📋 PENDING
**Effort:** 4 days
**Navigation:** Add to sidebar under new **PORTFOLIO** section header (position before DATA HUB)

### 1.4 Alert Engine (`src/core/alert_engine.py`)

| Function | Purpose |
|----------|---------|
| `check_and_alert(portfolio_id)` | Run limit checks, Z-score breach scans, signal fires |
| `send_email_alert(subject, body)` | Use existing `api_gmail.py` to deliver alerts |
| `format_breach_report(breaches)` | HTML-formatted breach summary for email |

**Status:** 📋 PENDING
**Effort:** 1 day
**Dependencies:** Existing `src/core/api_gmail.py`, `src/core/oauth2.py`

---

## Phase 2 — Rates Product Expansion (Weeks 4-6)

> Rates is the highest-value asset class for a macro PM. Current coverage stops at curves.

### 2.1 IRS / Swap Pricer (`src/pricing/swap_pricer.py`)

| Function | Purpose | Implementation |
|----------|---------|----------------|
| `price_vanilla_irs(fixed_rate, float_index, notional, tenor, currency)` | Price plain vanilla IRS | QuantLib `VanillaSwap` + `DiscountingSwapEngine` |
| `compute_dv01_ladder(swap, tenors)` | DV01 by tenor bucket (1Y, 2Y, 5Y, 10Y, 30Y) | Bump-and-reprice on each curve node |
| `compute_pv01(swap)` | 1bp parallel shift P&L | `swap.NPV()` delta |
| `price_basis_swap(spread, pay_index, rec_index, notional, tenor)` | XCCY basis swap pricing | QuantLib `CrossCurrencyBasisSwap` |
| `compute_swap_carry_rolldown(swap, horizon_days)` | Carry + roll-down P&L for holding period | Forward curve projection |

**Status:** 📋 PENDING
**Effort:** 4 days
**Dependencies:** Existing `RatesCurveEngine`, `ir_curves.py`, QuantLib

### 2.2 Swaption Pricer (`src/pricing/swaption_pricer.py`)

| Function | Purpose |
|----------|---------|
| `price_swaption(option_tenor, swap_tenor, strike, vol, vol_type)` | European swaption via QuantLib `Swaption` |
| `compute_swaption_greeks(swaption)` | Delta, Gamma, Vega (normal + lognormal), Theta |
| `build_vol_cube(currency, tenors, strikes)` | 3D swaption vol cube from Bloomberg VCUB |
| `render_vol_cube_chart(cube_data)` | Plotly 3D surface chart |

**Status:** 📋 PENDING
**Effort:** 3 days

### 2.3 Inflation Breakeven Analyzer (`src/pricing/inflation_engine.py`)

| Function | Purpose |
|----------|---------|
| `compute_breakeven(nominal_yield, real_yield)` | BEI = nominal - real (TIPS vs Treasury) |
| `fetch_breakeven_curve(currency)` | Bloomberg BDH for US/EU/UK breakeven tickers |
| `breakeven_zscore(lookback)` | Rolling Z-score of breakeven levels |
| `inflation_swap_pricer(fixed_rate, notional, tenor)` | Zero-coupon inflation swap pricing |

**Status:** 📋 PENDING
**Effort:** 2 days
**BBG Tickers:** USGGBE02/05/10/30, DEGGBE02/05/10, UKGGBE02/05/10

### 2.4 Rate Decision Probability Calculator (`src/strategies/rate_decision.py`)

| Function | Purpose |
|----------|---------|
| `compute_meeting_probabilities(currency, n_meetings)` | CME FedWatch-style implied probabilities from OIS/FF futures |
| `parse_fomc_dots(dot_data)` | Visualize FOMC dot plot vs market pricing |
| `compute_policy_divergence(currencies)` | Cross-central-bank rate differential projections |
| `render_policy_path_chart(probabilities)` | Heatmap: meeting dates (x) vs rate levels (y) vs probability (color) |

**BBG Sources:** FF1-FF12 (Fed Funds futures), ER1-ER12 (Euribor), 0#SONIAF: (SONIA), 0#TOISAF: (TONA)

**Status:** 📋 PENDING
**Effort:** 3 days

### 2.5 Government Bond RV (`src/pricing/bond_rv.py`)

| Function | Purpose |
|----------|---------|
| `compute_asw_spread(bond, swap_curve)` | Asset swap spread |
| `compute_z_spread(bond, spot_curve)` | Z-spread over spot curve |
| `cheapest_to_deliver(basket, futures_price)` | CTD bond identification for futures delivery |
| `compute_repo_implied(bond, futures)` | Implied repo rate from cash-futures basis |

**Status:** 📋 PENDING
**Effort:** 3 days

### 2.6 Dashboard Tab: Rates Workbench (`src/dashboard/rates_tab.py`)

**Sub-tabs:**

| Sub-tab | Content |
|---------|---------|
| **Swap Pricer** | Interactive IRS pricer, DV01 ladder table, carry & roll-down metrics |
| **Swaption Lab** | Swaption pricer with vol cube surface chart |
| **Inflation** | Breakeven curves, BEI Z-scores, inflation swap pricing |
| **Rate Decisions** | Meeting probability heatmap, FOMC dots, policy divergence chart |
| **Bond RV** | ASW/Z-spread table, CTD analysis, repo implied rates |

**Navigation:** Add "Rates Workbench" to sidebar under existing **ANALYSIS** section or new **RATES** header.

**Status:** 📋 PENDING
**Effort:** 3 days (UI wiring after engines built)

---

## Phase 3 — Commodity Analytics (Weeks 6-8)

> COT positioning is the only commodity-specific tool today. A PM trading commodities needs curve structure, spreads, and supply/demand.

### 3.1 Futures Curve Engine (`src/pricing/futures_curve.py`)

| Function | Purpose |
|----------|---------|
| `fetch_futures_strip(commodity, n_contracts)` | Bloomberg BDH for CL1-CL12, CO1-CO12, GC1-GC12, etc. |
| `compute_contango_backwardation(strip)` | Slope of futures curve, annualized roll yield |
| `compute_calendar_spread(front, back)` | Front-back spread level, Z-score, seasonal pattern |
| `compute_roll_yield(strip, tenor)` | Expected P&L from rolling a futures position |
| `compute_convenience_yield(spot, futures, rate, storage)` | Implied convenience yield from cost-of-carry model |
| `render_term_structure_chart(strip)` | Plotly curve chart with contango/backwardation coloring |

**Status:** 📋 PENDING
**Effort:** 3 days
**BBG Tickers:** CL1-CL12, CO1-CO12, GC1-GC12, SI1-SI12, HG1-HG12, W 1-W 12, S 1-S 12, C 1-C 12

### 3.2 Commodity Spread Engine (`src/pricing/commodity_spreads.py`)

| Function | Purpose |
|----------|---------|
| `compute_crack_spread(crude, gasoline, heating_oil)` | 3:2:1 crack spread (refinery margin proxy) |
| `compute_crush_spread(soybeans, soymeal, soyoil)` | Soybean crush margin |
| `compute_spark_spread(natgas, power)` | Gas-to-power conversion margin |
| `compute_gold_silver_ratio()` | Au/Ag ratio with historical percentile |
| `compute_brent_wti_spread()` | Quality/location spread with Z-score |
| `compute_spread_seasonality(spread_series, name)` | Monthly seasonal patterns for any spread |

**Status:** 📋 PENDING
**Effort:** 2 days

### 3.3 Supply/Demand Monitor (`src/data/commodity_fundamentals.py`)

| Function | Purpose | Data Source |
|----------|---------|------------|
| `fetch_doe_inventory()` | US crude/gasoline/distillate inventories | Bloomberg (DOE TOTL, DOE MOTR, DOE DIST) |
| `fetch_lme_inventory(metal)` | LME warehouse stocks (Cu, Al, Zn, Ni) | Bloomberg (LMAHDS, LMCADS) |
| `fetch_opec_production()` | OPEC member output estimates | Bloomberg (OPCRTOTL) |
| `compute_inventory_zscore(inventory, lookback)` | Z-score of inventories vs seasonal norm |
| `compute_supply_demand_balance(production, consumption, inventory)` | Implied balance surplus/deficit |

**Status:** 📋 PENDING
**Effort:** 3 days

### 3.4 Precious Metals Framework (`src/pricing/precious_metals.py`)

| Function | Purpose |
|----------|---------|
| `gold_real_rate_regression(lookback)` | Gold vs US 10Y real yield OLS regression + residual |
| `gold_dxy_regression(lookback)` | Gold vs DXY regression + divergence signal |
| `gold_silver_ratio_signal()` | Au/Ag ratio Z-score, percentile rank, mean-reversion signal |
| `gold_etf_flow_momentum()` | GLD/IAU holdings change as positioning proxy |

**Status:** 📋 PENDING
**Effort:** 2 days

### 3.5 Dashboard Tab: Commodity Workbench (`src/dashboard/commodity_tab.py`)

**Sub-tabs:**

| Sub-tab | Content |
|---------|---------|
| **Term Structure** | Futures curve chart, contango/backwardation indicator, roll yield table |
| **Spreads** | Crack, crush, spark, Brent-WTI, Au/Ag — all with Z-scores and seasonality |
| **Inventory** | DOE/LME inventory charts, Z-score vs 5Y seasonal, surplus/deficit |
| **Precious Metals** | Gold vs real rates regression, DXY model, Au/Ag ratio, ETF flows |

**Navigation:** Add "Commodity Workbench" under new **COMMODITIES** section header in sidebar.

**Status:** 📋 PENDING
**Effort:** 3 days (UI)

---

## Phase 4 — Equity Analytics (Weeks 8-10)

> Equities are the weakest asset class. Even a rates/FX-focused PM needs basic index analytics for cross-asset context.

### 4.1 Equity Index Decomposition (`src/strategies/equity_decomposition.py`)

| Function | Purpose |
|----------|---------|
| `fetch_sector_weights(index)` | GICS sector weights for SPX, SXXP, NKY, HSI, SHSZ300 |
| `compute_sector_contribution(index, sectors, period)` | Attribution of index return to each sector |
| `compute_factor_exposures(index, factors)` | Value, Momentum, Quality, Size factor betas (rolling OLS) |
| `sector_momentum_rank(sectors)` | Cross-sector momentum ranking with Z-scores |
| `compute_sector_rotation_signal(sectors)` | Relative strength rotation signal |

**BBG Functions:** `BDS("SPX Index", "INDX_MWEIGHT_HIST")` for sector weights

**Status:** 📋 PENDING
**Effort:** 3 days

### 4.2 Equity Vol Surface (`src/risk/equity_vol_surface.py`)

| Function | Purpose |
|----------|---------|
| `fetch_equity_vol_surface(index, strikes, tenors)` | BBG OVML-style vol surface for SPX/HSI/NKY |
| `compute_skew_metrics(surface)` | 25Δ put skew, put/call skew ratio, skew Z-score |
| `compute_vol_term_structure(index)` | 1M/3M/6M/12M IV term structure |
| `compute_vrp(implied_vol, realized_vol)` | Variance Risk Premium |
| `render_3d_vol_surface(surface)` | Plotly 3D mesh surface chart (strike x tenor x vol) |

**Status:** 📋 PENDING
**Effort:** 3 days

### 4.3 ETF Flow Monitor (`src/data/etf_flows.py`)

| Function | Purpose |
|----------|---------|
| `fetch_etf_flows(tickers)` | Bloomberg fund flow data for major ETFs (SPY, QQQ, EEM, FXI, GLD, TLT, HYG, LQD) |
| `compute_flow_momentum(flows, window)` | Rolling flow Z-score as a sentiment/positioning proxy |
| `compute_flow_vs_price_divergence(flows, prices)` | Flag divergence between flows and price action |

**Status:** 📋 PENDING
**Effort:** 2 days

### 4.4 EM Equity Screen (`src/strategies/em_equity_screen.py`)

| Function | Purpose |
|----------|---------|
| `screen_em_etfs(macro_scores, price_momentum, valuation)` | Combine existing `macro_framework.py` scores with price momentum + valuation to rank EM country ETFs |
| `compute_em_beta_to_dxy(country_etfs)` | Each EM ETF's beta to DXY (USD strength sensitivity) |

**Status:** 📋 PENDING
**Effort:** 1 day
**Dependencies:** Existing `macro_framework.py` (20 countries scored)

### 4.5 Dashboard Tab: Equity Workbench (`src/dashboard/equity_tab.py`)

**Sub-tabs:**

| Sub-tab | Content |
|---------|---------|
| **Index Decomposition** | Sector contribution waterfall, factor exposure radar chart, sector rotation heatmap |
| **Vol Surface** | 3D surface chart, skew metrics, term structure, VRP time series |
| **Flows** | ETF flow charts with momentum, flow-price divergence alerts |
| **EM Screen** | Country ETF ranking table with macro score, momentum, valuation, DXY beta |

**Navigation:** Add "Equity Workbench" under new **EQUITIES** section header in sidebar.

**Status:** 📋 PENDING
**Effort:** 3 days (UI)

---

## Phase 5 — Volatility & Options Depth (Weeks 10-12)

> FX vol coverage is strong. What's missing is surface fitting, multi-leg structures, cross-asset vol, and exotic pricing.

### 5.1 Vol Surface Fitting (`src/risk/vol_surface_fitting.py`)

| Function | Purpose |
|----------|---------|
| `fit_sabr(market_vols, strikes, forward, expiry)` | Calibrate SABR model (alpha, beta, rho, nu) to market quotes |
| `fit_svi(market_vols, strikes, forward)` | Stochastic Volatility Inspired parametrization |
| `interpolate_vol(model, strike, tenor)` | Interpolate vol for any strike/tenor from fitted model |
| `compute_local_vol(sabr_params, spot, strikes, tenors)` | Dupire local volatility surface from SABR |
| `render_fitted_vs_market(model, market)` | Plotly overlay: market quotes vs fitted curve + residuals |

**Status:** 📋 PENDING
**Effort:** 4 days
**Dependencies:** QuantLib SABR calibration, existing `vol_analyzer.py` data

### 5.2 Multi-Leg Strategy Builder (`src/pricing/option_strategy_builder.py`)

| Function | Purpose |
|----------|---------|
| `build_strategy(legs)` | Combine N option legs (call/put, buy/sell, strike, vol, notional) |
| `compute_net_premium(strategy)` | Total premium paid/received |
| `compute_strategy_greeks(strategy)` | Net Delta, Gamma, Vega, Theta across all legs |
| `compute_breakevens(strategy)` | Upside and downside breakeven levels |
| `render_payoff_diagram(strategy, spot_range)` | Plotly payoff at expiry + pre-expiry P&L curves |
| **Preset Strategies:** | Risk Reversal, Straddle, Strangle, Butterfly, Seagull, Collar, Calendar Spread |

**Status:** 📋 PENDING
**Effort:** 3 days
**Dependencies:** Existing `OptionPricingEngine`

### 5.3 Variance / Vol Swap Pricer (`src/pricing/variance_swap.py`)

| Function | Purpose |
|----------|---------|
| `compute_fair_var_strike(vol_surface)` | Fair variance swap strike from vol surface integral |
| `compute_var_swap_mtm(strike, realized_var, notional, days_elapsed, total_days)` | Mark-to-market of an existing var swap |
| `compute_vol_swap_convexity(fair_var_strike)` | Vol swap vs var swap convexity adjustment |

**Status:** 📋 PENDING
**Effort:** 2 days

### 5.4 Cross-Asset Vol Comparison (`src/risk/cross_asset_vol.py`)

| Function | Purpose |
|----------|---------|
| `normalize_vol_across_assets(fx_vols, equity_vols, rates_vols, commodity_vols)` | Percentile-rank each asset's current vol vs its own history |
| `compute_vol_of_vol(vol_series, window)` | Vol-of-vol for regime detection |
| `compute_vol_correlation_matrix(vol_series_dict)` | Cross-asset vol correlation (do vols move together?) |
| `detect_vol_regime(composite_vol, thresholds)` | Markov-switching: Low / Normal / Crisis classification |

**Status:** 📋 PENDING
**Effort:** 2 days

### 5.5 Skew Analytics  (extend existing `src/risk/vol_analyzer.py`)

| Function | Purpose |
|----------|---------|
| `compute_skew_richness(rr_25d, historical_rr)` | Is current skew rich or cheap vs history? |
| `compute_skew_adjusted_carry(carry_bps, rr_25d)` | Carry after adjusting for skew cost |
| `render_rr_timeseries(pair, tenors)` | 25Δ RR time series with Z-score bands |
| `render_bf_timeseries(pair, tenors)` | 25Δ BF (wings richness) time series |

**Status:** 📋 PENDING
**Effort:** 1 day

### 5.6 Dashboard Tab: Vol Lab (`src/dashboard/vol_lab_tab.py`)

**Sub-tabs:**

| Sub-tab | Content |
|---------|---------|
| **Surface Fitting** | SABR/SVI calibration panel, fitted vs market chart, residuals, parameter display |
| **Strategy Builder** | Multi-leg option strategy constructor with live payoff diagram, Greeks, breakevens |
| **Var/Vol Swaps** | Fair strike calculator, MTM tracker, convexity analysis |
| **Cross-Asset Vol** | Normalized vol comparison table, vol-of-vol chart, regime indicator |
| **Skew** | RR/BF time series, skew richness scoring, skew-adjusted carry table |

**Navigation:** Rename existing "FX Volatility" to "Vol Lab" and expand scope to cross-asset. Or keep FX Vol and add a new "Vol Lab" tab.

**Status:** 📋 PENDING
**Effort:** 3 days (UI)

---

## Phase 6 — Macro Regime & Central Bank Intelligence (Weeks 12-13)

> Macro coverage is already strong (A-). These additions push it to institutional grade.

### 6.1 Markov Regime-Switching Model (`src/strategies/regime_model.py`)

| Function | Purpose |
|----------|---------|
| `fit_regime_model(returns, n_regimes=3)` | Hamilton Markov-switching model via `statsmodels.tsa.regime_switching.markov_regression` |
| `get_current_regime(model)` | Current smoothed-probability regime assignment |
| `get_transition_matrix(model)` | Regime transition probabilities |
| `classify_regime(regime_id, features)` | Label regimes: Goldilocks / Stagflation / Risk-Off / Reflation based on feature means |
| `get_regime_conditional_returns(regime_history, asset_returns)` | Average asset class returns per regime |
| `render_regime_chart(regime_history, prices)` | Price chart with regime-colored background bands |

**Status:** 📋 PENDING
**Effort:** 3 days
**Dependencies:** `statsmodels` (already installed)

### 6.2 Central Bank NLP Tracker (`src/strategies/central_bank_nlp.py`)

| Function | Purpose |
|----------|---------|
| `score_statement_hawkdove(text, central_bank)` | LLM-scored hawk/dove index (-10 to +10) using existing LLM infrastructure |
| `fetch_fomc_minutes(date)` | Scrape or load FOMC minutes text |
| `fetch_ecb_presser(date)` | Scrape ECB press conference Q&A |
| `build_hawkdove_timeseries(central_bank, lookback)` | Historical hawk/dove scores over time |
| `compute_policy_surprise(hawkdove_score, market_pricing)` | Divergence between CB rhetoric and market expectations |
| `render_hawkdove_chart(scores)` | Time series with color gradient (hawk=red, dove=blue) |

**Status:** 📋 PENDING
**Effort:** 3 days
**Dependencies:** Existing `llm_agent.py`, `llm_providers.py`, `api_gmail.py` (for web scraping)

### 6.3 Global Financial Conditions Index (`src/strategies/fci_model.py`)

| Function | Purpose |
|----------|---------|
| `compute_fci(components)` | Composite FCI from: credit spreads (HY/IG), equity vol (VIX), FX vol (CVIX), funding (TED/LIBOR-OIS), rates level |
| `compute_fci_by_region(region)` | Regional FCI: US, Europe, China, EM composite |
| `compute_fci_impulse(fci, growth)` | FCI change as leading indicator of growth (lag analysis) |

**BBG Tickers:** VIX, CVIX, CDX HY, CDX IG, ITRX Xover, TED spread, LIBOR-OIS

**Status:** 📋 PENDING
**Effort:** 2 days

### 6.4 Wire into Existing Tabs

| Engine | Wire To |
|--------|---------|
| Regime model | Macro Monitor tab → new "Regime" sub-tab |
| CB NLP tracker | LLM Assistant tab → new "Central Bank" sub-tab, or standalone |
| Global FCI | Macro Monitor tab → new "FCI" sub-tab |

**Status:** 📋 PENDING
**Effort:** 1 day

---

## Phase 7 — Trade Structuring & Workflow (Weeks 13-14)

> Tying everything together with decision-support tools.

### 7.1 Trade Expression Optimizer (`src/strategies/trade_expression.py`)

| Function | Purpose |
|----------|---------|
| `rank_expressions(view, magnitude_bps, horizon_days)` | Given a macro view (e.g. "long USDCNH +200bps in 3M"), rank: Spot, Fwd, Vanilla Option, Risk Reversal, Seagull by: cost, probability, max loss, Sharpe, capital efficiency |
| `compute_option_cost_ratio(premium, expected_move)` | Premium / expected payoff ratio |
| `compute_margin_efficiency(structure)` | ISDA SIMM initial margin estimate vs expected P&L |
| `compute_breakeven_move(structure)` | Spot move needed to break even after carry/theta/premium |
| `render_expression_comparison(ranked)` | Side-by-side comparison table + radar chart |

**Status:** 📋 PENDING
**Effort:** 3 days
**Dependencies:** `OptionPricingEngine`, `FXPointsEngine`, `option_strategy_builder.py` (Phase 5)

### 7.2 Auto Morning Brief (`src/core/morning_brief.py`)

| Function | Purpose |
|----------|---------|
| `generate_morning_brief()` | LLM-generated overnight summary: key moves (USD, rates, equities, commodities), events today, positioning changes, signal alerts |
| `gather_overnight_context()` | Pull overnight price changes, Z-score alerts, new signal fires, limit breaches |
| `format_brief_html(brief)` | HTML-formatted morning email |
| `send_morning_brief(email)` | Schedule via `api_gmail.py` |

**Status:** 📋 PENDING
**Effort:** 2 days
**Dependencies:** Existing `llm_agent.py`, `api_gmail.py`, `alert_engine.py` (Phase 1)

### 7.3 PDF Report Generator (`src/core/report_generator.py`)

| Function | Purpose |
|----------|---------|
| `generate_weekly_report(portfolio_id)` | One-click macro PM weekly summary: P&L, risk, positioning, key trades, outlook |
| `generate_trade_idea_report(trade_idea)` | Structured trade pitch: thesis, expression, risk/reward, historical analogues |
| `export_to_pdf(report_data, template)` | Render using `reportlab` or `weasyprint` with branded template |

**Status:** 📋 PENDING
**Effort:** 3 days

### 7.4 Power User Macros (`src/dashboard/macro_configs.py`)

| Function | Purpose |
|----------|---------|
| `save_view_config(name, section, filters, settings)` | Persist current tab state (selections, lookbacks, tickers) to JSON |
| `load_view_config(name)` | Restore a saved view |
| `list_saved_configs()` | List all saved configs ("My Morning View", "Asia Open", "Risk Checkup") |

**Status:** 📋 PENDING
**Effort:** 1 day
**Persistence:** `u:/PythonN/json/saved_views.json`

---

## Implementation Timeline

```
WEEK  1  2  3  4  5  6  7  8  9  10 11 12 13 14
      ┌──┐
  P0  │██│ Bug fixes + wire orphaned engines
      └──┘
         ┌────────┐
  P1     │████████│ Portfolio & Book Management
         └────────┘
               ┌────────┐
  P2           │████████│ Rates Product Expansion
               └────────┘
                     ┌────────┐
  P3                 │████████│ Commodity Analytics
                     └────────┘
                           ┌────────┐
  P4                       │████████│ Equity Analytics
                           └────────┘
                                 ┌────────┐
  P5                             │████████│ Vol & Options Depth
                                 └────────┘
                                       ┌────┐
  P6                                   │████│ Macro Regime & CB Intel
                                       └────┘
                                           ┌────┐
  P7                                       │████│ Trade Structuring & Workflow
                                           └────┘
```

---

## Effort Summary

| Phase | Description | New Files | Est. Effort | Priority |
|:-----:|-------------|:---------:|:-----------:|:--------:|
| **P0** | Bug fixes + wire orphaned engines | 5-7 | 5 days | CRITICAL |
| **P1** | Portfolio & Book Management | 4 | 10 days | CRITICAL |
| **P2** | Rates Product Expansion | 6 | 18 days | HIGH |
| **P3** | Commodity Analytics | 5 | 13 days | HIGH |
| **P4** | Equity Analytics | 5 | 12 days | MEDIUM |
| **P5** | Vol & Options Depth | 6 | 15 days | HIGH |
| **P6** | Macro Regime & CB Intelligence | 4 | 9 days | MEDIUM |
| **P7** | Trade Structuring & Workflow | 4 | 9 days | MEDIUM |
| **TOTAL** | | **~40 files** | **~91 days** | |

---

## New Sidebar Navigation (Post-Implementation)

```
💼 PORTFOLIO                    ← NEW SECTION
  ├── 💼 Portfolio Blotter       (P1)
  │
🗄️ DATA HUB
  ├── 🗄️ Database Viewer
  ├── 📋 Worksheets
  └── 🔧 Variable & Universe Workshop
  │
💱 FX
  ├── 📊 FX Volatility
  ├── 📊 Cross-Asset Corr
  └── 🇨🇳 CFETS Model            (+ BFIX sub-tab, P0)
  │
📈 RATES                        ← NEW SECTION
  ├── 📈 Rates Workbench         (P2)
  │
📐 ANALYSIS
  ├── 📐 QuantLib Pricer
  ├── 📊 Data Analysis
  ├── 🌍 Economics
  ├── 🌐 Macro Monitor           (+ Regime + FCI sub-tabs, P6)
  ├── 🎲 Monte Carlo
  ├── 📸 Vision Quant
  └── 🔬 Vol Lab                 (P5)
  │
🛢️ COMMODITIES                  ← NEW SECTION
  ├── 🛢️ Commodity Workbench     (P3)
  │
📊 EQUITIES                     ← NEW SECTION
  ├── 📊 Equity Workbench        (P4)
  │
🔮 PLANNING
  ├── 🔮 Scenario Planner
  ├── 📅 Bond Issuance
  ├── 🎯 Signal Radar            (+ DeMark strategy, P0)
  ├── 📈 RiskV                   (+ XVA sub-tab, P0)
  ├── 📡 COT Positioning
  ├── 📅 Event Playbook
  ├── 🎯 Seasonality Scanner
  ├── 🌎 Macro Scoring
  ├── 🔄 Strategy Backtester
  └── 🎯 Trade Expression        (P7)
  │
🤖 AI
  ├── 🤖 LLM Assistant           (+ CB NLP sub-tab, P6)
  ├── 🤖 Kronos AI Forecast
  └── 📓 Obsidian
```

---

## File Inventory: New Files to Create

### Phase 0
| File | Type | Purpose |
|------|------|---------|
| `src/dashboard/llm_tab.py` | View | LLM Assistant tab (extract from inline or create) |
| `src/dashboard/obsidian_tab.py` | View | Obsidian News tab (extract from inline or create) |
| `src/dashboard/bond_issuance_tab.py` | View | Bond Issuance tab (extract from inline or create) |
| `src/dashboard/signal_radar_tab.py` | View | Signal Radar tab (extract from inline or create) |
| `src/dashboard/cfets_tab.py` | View | CFETS Model tab (extract from inline or create) |

### Phase 1
| File | Type | Purpose |
|------|------|---------|
| `src/dashboard/engines/portfolio_engine.py` | Engine | Portfolio management core logic |
| `src/dashboard/portfolio_tab.py` | View | Portfolio blotter UI |
| `src/core/alert_engine.py` | Service | Alert checking and email delivery |

### Phase 2
| File | Type | Purpose |
|------|------|---------|
| `src/pricing/swap_pricer.py` | Engine | IRS/basis swap pricing |
| `src/pricing/swaption_pricer.py` | Engine | Swaption pricing + vol cube |
| `src/pricing/inflation_engine.py` | Engine | Breakeven/inflation swaps |
| `src/pricing/bond_rv.py` | Engine | ASW, Z-spread, CTD, repo |
| `src/strategies/rate_decision.py` | Strategy | Meeting probability calculator |
| `src/dashboard/rates_tab.py` | View | Rates Workbench UI |

### Phase 3
| File | Type | Purpose |
|------|------|---------|
| `src/pricing/futures_curve.py` | Engine | Futures term structure |
| `src/pricing/commodity_spreads.py` | Engine | Crack/crush/spark spreads |
| `src/pricing/precious_metals.py` | Engine | Gold models |
| `src/data/commodity_fundamentals.py` | Data | DOE/LME/OPEC inventory |
| `src/dashboard/commodity_tab.py` | View | Commodity Workbench UI |

### Phase 4
| File | Type | Purpose |
|------|------|---------|
| `src/strategies/equity_decomposition.py` | Strategy | Sector decomposition + factor model |
| `src/risk/equity_vol_surface.py` | Risk | Equity vol surface + skew |
| `src/data/etf_flows.py` | Data | ETF flow monitor |
| `src/strategies/em_equity_screen.py` | Strategy | EM country ETF screen |
| `src/dashboard/equity_tab.py` | View | Equity Workbench UI |

### Phase 5
| File | Type | Purpose |
|------|------|---------|
| `src/risk/vol_surface_fitting.py` | Risk | SABR/SVI calibration |
| `src/pricing/option_strategy_builder.py` | Engine | Multi-leg payoff builder |
| `src/pricing/variance_swap.py` | Engine | Var/vol swap pricing |
| `src/risk/cross_asset_vol.py` | Risk | Cross-asset vol comparison |
| `src/dashboard/vol_lab_tab.py` | View | Vol Lab UI |

### Phase 6
| File | Type | Purpose |
|------|------|---------|
| `src/strategies/regime_model.py` | Strategy | Markov regime-switching |
| `src/strategies/central_bank_nlp.py` | Strategy | CB hawk/dove NLP scorer |
| `src/strategies/fci_model.py` | Strategy | Global financial conditions index |

### Phase 7
| File | Type | Purpose |
|------|------|---------|
| `src/strategies/trade_expression.py` | Strategy | Trade expression optimizer |
| `src/core/morning_brief.py` | Service | Auto morning brief generator |
| `src/core/report_generator.py` | Service | PDF report export |
| `src/dashboard/macro_configs.py` | View | Save/load view configurations |

---

## Dependencies to Install

| Package | Phase | Purpose | Install |
|---------|:-----:|---------|---------|
| `reportlab` or `weasyprint` | P7 | PDF report generation | `conda install -n antig reportlab` |
| `statsmodels` | P6 | Markov regime-switching (likely already installed) | Verify: `python -c "from statsmodels.tsa.regime_switching import markov_regression"` |
| QuantLib SABR | P5 | Vol surface fitting (likely already installed) | Verify: `python -c "import QuantLib; print(QuantLib.SabrSmileSection)"` |
| `faiss-cpu` | Optional | Vision Quant similarity search | `pip install faiss-cpu` |

---

## Success Criteria

| Metric | Current | Target (Post-P7) |
|--------|:-------:|:-----------------:|
| Sidebar tabs | 23 | 28 |
| Asset classes with dedicated analytics | 2 (FX, Macro) | 6 (FX, Rates, Equities, Commodities, Vol, Macro) |
| Portfolio tracking | None | Full blotter + P&L + limits |
| Broken render imports | 5 | 0 |
| Orphaned engines (built but unwired) | 5 | 0 |
| Signal strategies | 12 | 13 (+ DeMark) |
| Option types priced | European only | European + exotic + multi-leg strategies + swaptions + var swaps |
| Automated workflow | None | Morning brief + alerts + PDF reports |

---

## Risk Register

| Risk | Impact | Mitigation |
|------|--------|------------|
| Bloomberg dependency for new tickers | Cannot populate new tabs without BBG terminal | Build with sample/synthetic data first; add yfinance/AKShare fallbacks (Phase 4 of enhancements_plan) |
| QuantLib complexity for swaptions/SABR | Development time overrun | Start with simplified models, upgrade to QuantLib later |
| Scope creep | 14-week plan becomes 6-month project | Strict phase gating — do not start P(n+1) until P(n) is merged and tested |
| Data quality for new asset classes | Bad data → bad analytics | Validate each data source with known benchmark values before building UI |
| Performance regression | More tabs = slower dashboard load | Continue `precompute_dashboard.py` pattern; lazy imports for all new tabs |

---

*This plan supersedes the feature wishlist in `pikachu_dashboard_plan.md` §18 and the remaining roadmap items §17.25-17.35.*

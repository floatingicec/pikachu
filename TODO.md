# Project TODO List

## Core Engine & Architecture
- [ ] **Mock Data Mode**: Implement a USE_MOCK_DATA=True boot flag that injects generated pandas DataFrames to the UI, enabling instant UI testing without complex DB setup.

## Strategy & Backtesting
- [x] **Upgrade Backtesting Engine to QuantLib Standards**
  - *Context*: Replaced rough algebraic trade valuation approximations (PV01, linear forward interpolation) with exact QuantLib bootstrapping across FX, Swaps, Futures, and Options in src/backtest/portfolio_backtester.py.
- [x] **Consolidate Backtesting Framework**: Merged root `backtest/` into `src/backtest/` namespace to establish a single unified package structure, updating all dashboard tabs, adapters, and unit tests.
- [x] **Transaction Costs & Slippage Modeling**: Added bid-ask spread (`bid_ask_spread_bps`) and execution slippage (`slippage_bps`) to `PortfolioBacktester` for FX Outrights and Swaps.
- [x] **Amendable Roll Assumptions**: Extended `PortfolioBacktester` to support configurable `roll_policy` (`hold_to_expiry`, `auto_roll`, `constant_maturity`), custom roll triggers (`roll_days_before_expiry`), roll friction (`roll_cost_bps`), and interpolation methods (`linear`, `flat`, `cubic`).
- [ ] Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.

## Completed Milestones
- [x] **Backtest Architecture Consolidation & Roll Engine**: Unified all backtest engines into `src/backtest/` and implemented amendable roll assumptions & transaction cost models in `PortfolioBacktester`.
- [x] **Unified Data Access Object (DAO)**: Removed raw SQL queries and hardcoded DB driver injections from UI components. Established single access entry from src.data import dao with typed access policies, snapshot context, and structured data-quality alerts.
- [x] **Configuration Management**: Migrated credentials and path settings to AppSettings using pydantic-settings (src/core/settings.py).
- [x] **OMS Abstraction**: Refactored _initiate_trade() workflows to use an abstract execution interface (src/core/oms.py / TradeInitiationRequest) routing through dao.trading.initiate_trade.
- [x] **Korea Capital Market Flows Engine & Dashboard**: Built single-tab dashboard (korea_flows_tab.py) and modular data engine (src/data/korea_flows/) tracking participant positions and flow dynamics.

---

## 🏛️ Institutional Dashboard Enhancements Roadmap (from `V:\nicetohave` Gap Analysis)

### 1. FX Realized vs. Implied Volatility Cones
- **Target File**: `src/dash_app/tabs/fxvol_tab.py` & `src/pricing/vol_analyzer.py`
- **Importance & Usefulness**:
  - Crucial for FX options relative-value and strike/tenor selection. Allows traders to immediately identify whether current implied volatility across tenors (1W, 1M, 3M, 6M, 1Y) is historically cheap (e.g. < 10th percentile: buy options/straddles/DNTs) or expensive (> 90th percentile: sell volatility/call spreads).
- **Current Gap**:
  - `fxvol_tab.py` has 3D smile surfaces and current term structure lines, but lacks historical percentile distribution bands (Min, 10th, 25th, Median, 75th, 90th, Max) comparing realized volatility distributions against implied curves.
- **Implementation Plan**:
  - *Backend*: Query 3-5 years of historical spot and implied vol quotes via `dao.market.history`. Calculate rolling realized vol windows (7d, 30d, 90d, 180d, 365d) and compute historical quantile bands.
  - *Frontend*: Add an interactive Plotly Volatility Cone chart in `fxvol_tab.py` overlaying current market implied vol against shaded historical percentile bands.

---

### 2. Multi-Horizon Systematic Momentum Scorecard
- **Target File**: `src/dash_app/tabs/signal_radar_tab.py` & `src/strategies/momentum.py`
- **Importance & Usefulness**:
  - Multi-timeframe trend consistency (1W, 1M, 3M, 6M, 12M) is the bedrock of quantitative macro trend-following (CTA/TSM). Filtering by trend stability prevents false breakouts and whipsaws across FX, Rates, Equities, and Commodities.
- **Current Gap**:
  - `signal_radar_tab.py` computes basic moving average crossovers for individual assets, but lacks a cross-asset standardized z-score matrix with multi-horizon composite ranking.
- **Implementation Plan**:
  - *Backend*: Implement Time-Series Momentum (TSM) standardized scoring engine ($z_t = \frac{P_t - P_{t-k}}{\sigma_k \sqrt{k}}$ for $k \in \{5, 21, 63, 126, 252\}$ days) with trend $t$-stat and sign consistency metrics.
  - *Frontend*: Build an interactive cross-asset heatmap table in `signal_radar_tab.py` colored by z-score intensity (green = bullish, red = bearish) with composite score ranking.

---

### 3. 4-Quadrant Macro Business Cycle Wheel
- **Target File**: `src/dash_app/tabs/macro_monitor_tab.py` & `src/dashboard/engines/macro_engine.py`
- **Importance & Usefulness**:
  - Classical Bridgewater / BNP MarFA macro framework mapping the economy into 4 regimes: **Goldilocks** (Growth ↑, Inflation ↓), **Reflation** (Growth ↑, Inflation ↑), **Stagflation** (Growth ↓, Inflation ↑), and **Deflation** (Growth ↓, Inflation ↓). Provides clear tactical asset allocation tilts.
- **Current Gap**:
  - `macro_scoring_tab.py` calculates a single linear composite score, but does not project the macro state into a 2D Growth vs. Inflation phase plane or track historical transition trajectories.
- **Implementation Plan**:
  - *Backend*: Compute normalized 3M/6M momentum of Growth indicators (PMI, Nonfarm Payrolls, GDP Nowcasts) on X-axis and Inflation indicators (Core CPI, PPI, Breakevens) on Y-axis.
  - *Frontend*: Add a 2D Scatter Quadrant plot in `macro_monitor_tab.py` with historical path trails and asset class over/underweight recommendation cards.

---

### 4. Rolling Macro Factor Beta Engine
- **Target File**: `src/dash_app/tabs/cross_asset_tab.py` & `src/risk/factor_risk.py`
- **Importance & Usefulness**:
  - Deconstructs asset return drivers in real time (e.g. Is USD/CNH moving due to broad Dollar strength, US 10Y Yield spikes, Oil prices, or China-specific risk?). Essential for factor risk attribution and macro hedging.
- **Current Gap**:
  - `cross_asset_tab.py` only computes static pairwise correlation matrices. It does not perform rolling multivariate OLS regressions or output dynamic factor betas and $R^2$.
- **Implementation Plan**:
  - *Backend*: Implement rolling multivariate OLS regression: $R_i(t) = \alpha + \beta_{\text{DXY}} R_{\text{DXY}} + \beta_{\text{US10Y}} \Delta Y_{\text{10Y}} + \beta_{\text{Oil}} R_{\text{Oil}} + \beta_{\text{VIX}} \Delta \text{VIX} + \epsilon$ over 30d, 60d, and 90d rolling windows.
  - *Frontend*: Add rolling factor beta line charts and percentage variance explained ($R^2$) stacked bar charts in `cross_asset_tab.py`.

---

### 5. Intraday Session & Timezone Decomposition
- **Target File**: `src/dash_app/tabs/fx_carry_tab.py` & `src/pricing/intra_plot.py`
- **Importance & Usefulness**:
  - Currencies and rates trade 24 hours. Identifying whether price moves happen during Asian (Tokyo/HK), European (London), or US (New York) hours reveals whether flows originate from Asian sovereign reserves, London interbank fixing, or US macro data releases.
- **Current Gap**:
  - Dashboard exclusively consumes daily closing prices and does not measure intraday session price ranges or cumulative session returns.
- **Implementation Plan**:
  - *Backend*: Query hourly/intraday bars and segment returns into 3 trading sessions: Asia (00:00–08:00 UTC), Europe (08:00–13:00 UTC), and US (13:00–21:00 UTC).
  - *Frontend*: Add cumulative session return breakdown charts and average session range bar charts in `fx_carry_tab.py`.

---

### 6. PBoC & Central Bank Liquidity Operations Tracker
- **Target File**: `src/dash_app/tabs/cfets_tab.py` & `src/dash_app/tabs/cb_policy_tab.py`
- **Importance & Usefulness**:
  - PBoC liquidity injections (OMO, MLF, RRR cuts) directly impact RMB forward points and CNH swap spreads. In G10, the gap between market-implied OIS rate paths and FOMC Dot Plot projections creates high-conviction rates RV opportunities.
- **Current Gap**:
  - `cfets_tab.py` tracks RMB currency baskets but lacks net liquidity injection charts. `cb_policy_tab.py` lists dates but lacks the interactive Dot Plot vs. Market Forward curve overlay.
- **Implementation Plan**:
  - *Backend*: Ingest daily PBoC OMO reverse repos, MLF maturities, and FOMC median dot projections.
  - *Frontend*: Add a Net Liquidity Injection/Drain bar chart in `cfets_tab.py` and an FOMC Dots vs. SOFR OIS Forward comparison curve in `cb_policy_tab.py`.

---

### 7. LPPLS Bubble & Crash Turning Point Detector
- **Target File**: `src/dash_app/tabs/commodity_tab.py` & `src/pricing/models/lppls.py`
- **Importance & Usefulness**:
  - The Log-Periodic Power Law Singularity (LPPLS) model (from BNP Paribas / Didier Sornette research in `V:\nicetohave`) detects super-exponential price acceleration and log-periodic oscillations prior to market blow-off tops and crashes in Gold, Oil, and Equities.
- **Current Gap**:
  - No bubble detection or non-linear turning point models exist in the platform.
- **Implementation Plan**:
  - *Backend*: Implement LPPLS non-linear least squares calibration: $p(t) = A + B(t_c - t)^m \left[ 1 + C \cos(\omega \ln(t_c - t) + \phi) \right]$ to compute the Bubble Confidence Indicator and estimated critical crash date $t_c$.
  - *Frontend*: Add an LPPLS Bubble Risk Gauge and Crash Probability timeline card in `commodity_tab.py`.

---

### 8. Win-Rate vs. Risk-Reward Odds Scatter
- **Target File**: `src/dash_app/tabs/backtest_tab.py` & `src/backtest/visualization.py`
- **Importance & Usefulness**:
  - Institutional visualization (from CICC quant research) for comparing multiple trading strategies or grid search optimizations. Plots Win Rate (%) on X-axis vs. Payoff Ratio (Win/Loss Odds) on Y-axis with Iso-Sharpe contour curves.
- **Current Gap**:
  - `backtest_tab.py` evaluates single backtest runs in isolation, but lacks a comparative multi-strategy scatter matrix.
- **Implementation Plan**:
  - *Backend*: Aggregate $(\text{Win Rate}, \text{Payoff Ratio}, \text{Sharpe Ratio}, \text{Trade Count})$ across all saved backtests and parameter optimization sweeps.
  - *Frontend*: Add an interactive Plotly scatter plot in `backtest_tab.py` with Iso-Sharpe curves and hover tooltip strategy summaries.

---

## Maintenance
- [ ] Address lingering global test failures in broader tests/risk and tests/dashboard suites (approx. 21 broken tests unrelated to FX/Rates quantitative engines).

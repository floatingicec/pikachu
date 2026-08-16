# BQNT Institutional Workbench Migration Design

**Date**: 2026-08-16  
**Status**: Proposed  
**Author**: Antigravity  
**Target Systems**: `src/dashboard/`, `src/strategies/`, `src/dashboard/engines/`

---

## 1. Overview & Motivation

Analysis of the legacy Bloomberg Quant (`V:\BQNT`) workbench identified essential macro trading capabilities previously used in terminal workflows. This specification defines the architecture, quantitative models, UI components, and test plans to bring the 4 highest-priority tools into Pikachu:

1. **Multi-Factor Trade Scoring & Cross-Sectional Ranking Engine** (`bqnt_TRADE SCORING.JPG`)
2. **Multi-Tenor Momentum Crossover Signal Matrix & Screener** (`bqnt_momentumxover.JPG`)
3. **Global Rates Forward Spread & Relative Value Matrix** (`BQNT_MKT_MON_RATESMON.JPG`)
4. **Correlation Breakdown & Statistical Dislocation Radar** (`BQNT_CORR_BREAK.JPG`)

The remaining tools (Custom Expression Formula Backtester, Diffusion/Hurst Spectrum, and 24-Tile Macro Spark Grid) have been recorded in [TODO.md](file:///U:/PythonN/TODO.md) for subsequent implementation.

```mermaid
graph TD
    subgraph Data Layer
        DAO[Unified DAO & Market Data Hub]
        GovHistory[dao.market.history]
        GovCurves[dao.curves / QuantLib Bootstrapper]
    end

    subgraph Quantitative Engines
        TSE[TradeScoringEngine<br/>Momentum + Carry + Carry/Vol + Value + Beta]
        MCE[MomentumCrossoverEngine<br/>7-Tenor Spread Matrix 10d..524d]
        RFE[RatesForwardRVEngine<br/>1y, 1y1y..5y5y & Forward Spreads]
        CBE[CorrelationBreakdownEngine<br/>Fast vs Slow Z-Score & SUM Anomaly]
    end

    subgraph Dashboard UI
        TabScoring[Trade Scoring Tab<br/>PLANNING: IDEA SOURCING]
        TabSignal[Signal Radar Tab<br/>Multi-Tenor Momentum Matrix]
        TabRates[Rates RV Scanner Tab<br/>Global Forward RV Matrix & 4-Bar Rankings]
        TabCross[Cross-Asset Tab<br/>Correlation Breakdown Radar]
        Funnel[Trade Idea Funnel]
    end

    DAO --> TSE
    DAO --> MCE
    GovCurves --> RFE
    DAO --> CBE

    TSE --> TabScoring
    MCE --> TabSignal
    RFE --> TabRates
    CBE --> TabCross

    TabScoring --> Funnel
    TabRates --> Funnel
```

---

## 2. Module Specifications

### 2.1 Module 1: Multi-Factor Trade Scoring & Ranking Engine

#### Backend Engine: `src/strategies/trade_scoring_engine.py`
* **Purpose**: Computes multi-factor alpha scores for a target asset relative to a customizable peer universe.
* **Factors**:
  1. **Momentum**:
     - Time-Series: Fast vs Slow moving average spreads ($P_{\text{MA5}} - P_{\text{MA20}}$, $P_{\text{MA10}} - P_{\text{MA40}}$) normalized by price standard deviation.
     - Cross-Sectional: Cross-sectional z-score of momentum across all peers.
  2. **Carry / Roll Yield**:
     - Normalized 1M and 12M roll yield: $\text{Carry}_{\text{roll}} = \frac{P_{\text{spot}} - P_{\text{fwd}}}{P_{\text{spot}}} \times \frac{365}{T}$.
     - Carry z-score against 60-day historical carry distribution.
  3. **Carry / Volatility**:
     - Sharpe of Carry: $\frac{\text{Annualized Carry}}{\sigma_{\text{realized}}}$ (rolling 66D price volatility).
  4. **Valuation (Value)**:
     - Multi-year valuation z-score: $Z_{\text{val}} = -\frac{P_t - \mu_{P, 1Y\dots5Y}}{\sigma_{P, 1Y\dots5Y}}$ (lower price = higher value rank).
  5. **Beta & Correlation**:
     - OLS slope $\beta$ and correlation coefficient $R$ against global macro anchors (`SPX Index`, `USGG10YR Index`).
* **Composite Scoring Formula**:
  $$S_{\text{composite}} = w_{\text{mom}} Z_{\text{mom,ts}} + w_{\text{mom,xs}} Z_{\text{mom,xs}} + w_{\text{carry}} Z_{\text{carry}} + w_{\text{carry,xs}} Z_{\text{carry,xs}} + w_{\text{cvol}} Z_{\text{cvol}} + w_{\text{val}} Z_{\text{val}} + w_{\text{val,xs}} Z_{\text{val,xs}}$$

#### UI Component: `src/dashboard/trade_scoring_tab.py`
* **Navigation Placement**: `PLANNING: IDEA SOURCING` -> `("🎯 Trade Scoring", "trade_scoring")`
* **Interactive Features**:
  - Universe selector: Preset universes (Asia Equities: `HSI`, `NKY`, `XU1`, `KOSPI2`; G10 FX: `EURUSD`, `USDJPY`, `GBPUSD`, `AUDUSD`; Rates: `US10Y`, `DE10Y`, `JGB10Y`, `KR10Y`; Commodities: `Brent`, `Gold`, `Copper`, `Iron Ore`) + Custom Ticker input.
  - Interactive factor weight sliders with dynamic real-time leaderboard update.
  - Color-coded breakdown table showing exact sub-factor metrics for each candidate.
  - Direct "Send to Trade Idea Funnel" button.

---

### 2.2 Module 2: Multi-Tenor Momentum Crossover Signal Matrix

#### Backend Engine: `src/dashboard/engines/momentum_crossover_engine.py`
* **Purpose**: Robust CTA/Macro trend estimation across 7 standard horizons without single-lookback curve fitting.
* **Tenors**:
  $$K \in \{10, 20, 40, 80, 160, 262, 524\} \text{ days}$$
* **Pairwise Crossover Spreads**:
  $$\Delta \text{MA}_{10/20} = \frac{\text{MA}_{10} - \text{MA}_{20}}{\sigma_{20}}, \quad \Delta \text{MA}_{20/40} = \frac{\text{MA}_{20} - \text{MA}_{40}}{\sigma_{40}}, \quad \dots, \quad \Delta \text{MA}_{262/524} = \frac{\text{MA}_{262} - \text{MA}_{524}}{\sigma_{524}}$$
* **Standardized Aggregate Metrics**:
  - **Spread Z-Score**: $Z_{i,j} = \frac{\Delta \text{MA}_{i,j} - \mu_{\Delta}}{\sigma_{\Delta}}$ over rolling lookback (default 262D).
  - **Aggregate Signal**: $\text{Agg Signal} = \sum_{pair} Z_{i,j}$.
  - **Agg Signal Z-Score**: Time-series standardized aggregate trend strength.
  - **Cross-Sectional Z-Score**: Relative trend standing across the selected asset universe.

#### UI Component: `src/dashboard/signal_radar_tab.py` Enhancement
* **New Sub-Tab**: `🌊 Multi-Tenor Momentum Matrix`
* **Features**:
  - Cross-asset heatmap table with green/red gradient intensity for each tenor pair (`10/20` to `262/524`).
  - Summary metrics: Current Price, Agg Signal, Agg Z-Score, Cross-Sectional Rank.
  - Click-to-drilldown line chart showing historical moving average ribbons and aggregate signal time-series.

---

### 2.3 Module 3: Global Rates Forward RV & Spread Matrix

#### Backend Engine: `src/dashboard/engines/rates_rv_scanner_engine.py` Enhancement
* **Currencies Covered**: `USD`, `EUR`, `GBP`, `AUD`, `NZD`, `SGD`, `HKD`, `KRW`, `CNH`.
* **Forward Swap Tenors**:
  - Outright: `1Y`, `2Y`, `5Y`, `10Y`, `30Y`.
  - Forwards: `1Y1Y`, `2Y1Y`, `3Y2Y`, `5Y5Y`.
  - Forward-Forward Spreads & Slopes:
    $$\text{Slope}_{\text{1y1y-1y}} = F_{\text{1y1y}} - S_{\text{1y}}, \quad \text{Slope}_{\text{2y1y-1y1y}} = F_{\text{2y1y}} - F_{\text{1y1y}}, \quad \text{Slope}_{\text{5y5y-3y2y}} = F_{\text{5y5y}} - F_{\text{3y2y}}$$
    $$\text{Curve}_{\text{2y-1y}} = S_{\text{2y}} - S_{\text{1y}}, \quad \text{Curve}_{\text{5y-2y}} = S_{\text{5y}} - S_{\text{2y}}, \quad \text{Curve}_{\text{10y-5y}} = S_{\text{10y}} - S_{\text{5y}}, \quad \text{Curve}_{\text{30y-10y}} = S_{\text{30y}} - S_{\text{10y}}$$

#### UI Component: `src/dashboard/rates_rv_scanner_tab.py` Enhancement
* **4-Panel Cross-Currency Comparison Visualizations**:
  1. *Price Level Bar Chart* (current yield/swap rate in bps)
  2. *Net Change Bar Chart* (1Y or 3M net change)
  3. *Z-Score Bar Chart* (dislocation vs historical mean)
  4. *Realized Volatility Bar Chart* (rate volatility across currencies)
* **Interactive Cross-Currency Matrix Grid**:
  - Columns: `1Y`, `1Y1Y`, `2Y1Y`, `3Y2Y`, `5Y5Y`, `1Y1Y-1Y`, `2Y1Y-1Y1Y`, `3Y2Y-2Y1Y`, `5Y5Y-3Y2Y`, `2Y-1Y`, `5Y-2Y`, `10Y-5Y`, `30Y-10Y`.
  - Toggle between **Last Price (Level)** and **Net Change (Bps)**.
  - Row / Column transposition toggle.

---

### 2.4 Module 4: Correlation Breakdown & Statistical Dislocation Radar

#### Backend Engine: `src/strategies/correlation_breakdown.py`
* **Fast Window ($N_{\text{fast}}$)**: Default 5 days.
* **Slow Window ($N_{\text{slow}}$)**: Default 260 days (or 500 days).
* **Pairwise Correlation Z-Score**:
  $$Z_{\rho}(A, B) = \frac{\rho_{\text{fast}}(A, B) - \mu_{\rho, \text{slow}}(A, B)}{\sigma_{\rho, \text{slow}}(A, B)}$$
* **Asset `SUM` Anomaly Score**:
  $$\text{Anomaly Score}_i = \sum_{j \neq i} |Z_{\rho}(i, j)|$$
  Identifies the specific asset whose correlations against the rest of the market have broken down most severely.

#### UI Component: `src/dashboard/cross_asset_tab.py` Enhancement
* **New Section**: `⚡ Correlation Breakdown Radar`
* **Features**:
  - Interactive Correlation Z-Score Matrix Heatmap with `SUM` anomaly ranking column.
  - Severe dislocation indicator badge ($|Z_{\rho}| \ge 2.0$).
  - Historical rolling correlation vs long-term mean band chart on click.

---

## 3. Implementation Plan & File Touchpoints

| Module | New / Modified Files | Responsibility |
| :--- | :--- | :--- |
| **Trade Scoring** | `src/strategies/trade_scoring_engine.py` `[NEW]`<br/>`src/dashboard/trade_scoring_tab.py` `[NEW]`<br/>`src/dashboard/pikachu.py` `[MODIFY]` | Full multi-factor trade scoring backend and dedicated UI tab in Pikachu navigation. |
| **Momentum Matrix** | `src/dashboard/engines/momentum_crossover_engine.py` `[NEW]`<br/>`src/dashboard/signal_radar_tab.py` `[MODIFY]` | 7-tenor moving average spread calculation and interactive heatmap in Signal Radar. |
| **Rates Forward RV** | `src/dashboard/engines/rates_rv_scanner_engine.py` `[MODIFY]`<br/>`src/dashboard/rates_rv_scanner_tab.py` `[MODIFY]` | Cross-currency forward swap matrix calculation and 4-panel ranking bar charts. |
| **Correlation Breakdown** | `src/strategies/correlation_breakdown.py` `[NEW]`<br/>`src/dashboard/cross_asset_tab.py` `[MODIFY]` | Fast vs slow correlation z-scores and `SUM` dislocation radar. |
| **Test Suite** | `tests/test_trade_scoring.py` `[NEW]`<br/>`tests/test_momentum_crossover.py` `[NEW]`<br/>`tests/test_correlation_breakdown.py` `[NEW]`<br/>`tests/test_rates_forward_rv.py` `[NEW]` | Comprehensive unit test suite verifying mathematical correctness and edge cases. |

---

## 4. Verification & Testing Strategy

1. **Unit Tests (`pytest tests/`)**:
   - `test_trade_scoring.py`: Verify factor score normalization, weighting mathematics, cross-sectional ranking consistency, and handling of missing peer data.
   - `test_momentum_crossover.py`: Verify tenor spread computations, z-score calculations, and aggregate score consistency across synthetic test series.
   - `test_correlation_breakdown.py`: Verify fast vs slow correlation calculation, z-score matrix symmetry, and `SUM` anomaly score aggregation.
   - `test_rates_forward_rv.py`: Verify forward swap rate bootstrapping, forward-forward spread calculation, and matrix formatting.
2. **Dashboard UI Verification**:
   - Verify `src/dashboard/pikachu.py` navigation registers `trade_scoring` under `PLANNING: IDEA SOURCING`.
   - Verify all 4 tabs render cleanly without runtime exceptions or missing asset errors.
   - Verify responsive layout and theme compatibility in both Dark and Light modes.

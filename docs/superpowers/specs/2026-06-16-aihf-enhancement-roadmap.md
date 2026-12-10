# AIHF Macro Panel — Pikachu Enhancement Roadmap

## Overview
Consolidated feedback from the full AIHF macro panel (Dalio, Druckenmiller, Marks, Taleb, Burry, Buffett, Cathie Wood, Technicals, Valuation, Risk Manager) across all 33 dashboard tabs. ~30 enhancements organized into 3 tiers.

## Architecture Principle
All enhancements must work with SQL data only (Bloomberg is offline). If Bloomberg data is required, build with graceful fallback.

---

## Phase 1 — High-Priority Analytics (SQL-only, modular additions)

### 1.1 Macro Surprise: Half-Life Decay + Coherence %
**Files:** `src/risk/macro_surprise_monitor.py`, `src/dashboard/macro_surprise_tab.py`
- Add 60-day exponential half-life decay to z-score computation
- Add cross-pillar coherence % (fraction of 4 pillars agreeing on sign)
- Display coherence as confidence qualifier next to composite gauge

### 1.2 Cross-Asset: Risk-On/Risk-Off Regime Detection
**Files:** `src/risk/regime_detector.py` (new), `src/dashboard/cross_asset_tab.py`
- PCA on FX, rates, equities, commodities from daily_prices
- Classify into Risk-On / Risk-Off / Divergent regimes
- Display regime label + history chart in Cross-Asset tab

### 1.3 FX Volatility: Vol-Carry Correlation Heatmap
**Files:** `src/risk/vol_carry_analyzer.py` (new), `src/dashboard/fxvol_tab.py`
- Pairwise rolling correlation between vol changes and carry changes
- Heatmap visualization + alert when correlation crosses ±0.5
- Uses existing fx_carry_analysis and daily_prices data

### 1.4 Signal Radar: Confidence Decay Formula
**Files:** `src/dashboard/signal_radar_tab.py`
- Scale signal confidence by: z-score × vol regime multiplier × (1 - avg cross-correlation)
- Vol regime multiplier = current VIX percentile / neutral VIX (17.5)
- Color-code signals by adjusted confidence

### 1.5 Strategy Backtester: Walk-Forward Optimization
**Files:** `scr/backtest/engine.py`, `src/dashboard/backtest_tab.py`
- Add train/validate/test walk-forward split (60/20/20 rolling)
- Report OOS Sharpe as primary metric
- Keep in-sample Sharpe as secondary reference

---

## Phase 2 — Build Tab Foundations

### 2.1 FX Carry Model Dashboard
**Files:** `src/dashboard/fx_carry_tab.py`, `src/risk/fx_carry_model.py` (enhance)
- Actual carry (bps), vol-adjusted carry ratio, z-scores
- Carry decomposition (swap/CPI/growth contribution)
- Carry trade drawdown monitor (top-3/bottom-3 basket P&L)

### 2.2 CFETS Basket Tracker
**Files:** `src/dashboard/cfets_tab.py`, `src/risk/cfets_tracker.py` (new)
- RMB index against CFETS trade-weighted basket
- Contribution breakdown by currency
- PBOC fix divergence signal

### 2.3 DeMark TD Sequential
**Files:** `src/dashboard/demark_tab.py`, `src/risk/demark_sequential.py` (new)
- TD Sequential (Setup → Countdown → Reversal) from daily_prices
- TD Combo overlay
- Multi-ticker screener for Countdown 9/13

---

## Phase 3 — Risk & Tail Analytics

### 3.1 RiskV: Tail Risk Screener
**Files:** `src/dashboard/xva_tab.py` (enhance), `src/risk/tail_risk_screener.py` (new)
- OTM implied skew from vol surfaces
- Risk reversal costs
- Max-3σ scenario P&L

### 3.2 Scenario Planner: Tail Presets
**Files:** `src/dashboard/scenario_tab.py`
- 4 pre-loaded tail scenarios: China Hard Landing, USD Liquidity Crisis, Stagflation, Black Swan
- Auto-populate shocks with one click

### 3.3 Monte Carlo: Jump-Diffusion
**Files:** `src/dashboard/monte_carlo_tab.py`, `src/pricing/mc_price_paths.py`
- Calibrate jump intensity from event gap frequencies
- Add jump-diffusion as selectable path generator

---

## Files Summary

### New Files
- `src/risk/regime_detector.py` — PCA-based risk-on/off regime classifier
- `src/risk/vol_carry_analyzer.py` — vol-carry correlation heatmap
- `src/risk/fx_carry_model.py` — multi-factor carry analytics
- `src/risk/cfets_tracker.py` — CFETS basket + PBOC fix tracker
- `src/risk/demark_sequential.py` — TD Sequential/Combo calculators
- `src/risk/tail_risk_screener.py` — tail risk & convexity metrics

### Modified Files
- `src/risk/macro_surprise_monitor.py` — half-life decay + coherence
- `src/dashboard/macro_surprise_tab.py` — coherence display
- `src/dashboard/cross_asset_tab.py` — regime detection sub-tab
- `src/dashboard/fxvol_tab.py` — vol-carry correlation sub-tab
- `src/dashboard/signal_radar_tab.py` — confidence decay formula
- `src/backtest/engine.py` — walk-forward optimization
- `src/dashboard/backtest_tab.py` — OOS Sharpe display
- `src/dashboard/scenario_tab.py` — tail scenario presets
- `src/pricing/mc_price_paths.py` — jump-diffusion support
- `src/dashboard/monte_carlo_tab.py` — jump calibration UI
- `src/dashboard/fx_carry_tab.py` — full carry dashboard
- `src/dashboard/cfets_tab.py` — CFETS tracker UI
- `src/dashboard/demark_tab.py` — TD Sequential UI

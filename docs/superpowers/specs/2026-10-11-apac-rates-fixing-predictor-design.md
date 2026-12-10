# Design Spec: APAC Rates Fixing Predictor (HKD HIBOR, SGD SORA, THB THOR)

**Date:** 2026-10-11  
**Status:** Approved  
**Target Module:** `src/pricing/rates/fixing_predictor/`  
**UI Integration:** `src/dash_app/tabs/rates_tab.py` (Route: `/rates`, Tab ID: `tab-fixing-predictor`)  

---

## 1. Overview & Objectives

Predicting overnight and short-term benchmark fixings in Asia-Pacific markets—specifically **Hong Kong HIBOR (Overnight & 1M)**, **Singapore SORA (Overnight)**, and **Thailand THOR (Overnight Repo)**—requires handling both institutional fixing mechanics and real-time intraday market developments:
1. **Hong Kong HIBOR:** Trimmed mean (middle 14 of 20 bank quotes) published at 11:15 AM HKT.
2. **Singapore SORA:** Transaction-based Volume-Weighted Average Rate (VWAP) of unsecured interbank SGD cash transactions (8:00 AM – 6:15 PM SGT), published at 9:00 AM SGT on T+1.
3. **Thailand THOR:** Transaction-based VWAP of private repo transactions (7:00 AM – 3:30 PM ICT), published at 4:30 PM ICT.

This system provides:
- **Intraday real-time fixing forecasts** prior to the official publication cutoff.
- **Decomposition of fixing drivers** into Macro/Policy Anchor, FX Covered Interest Parity (CIP) basis, Central Bank liquidity imbalance, and Calendar/Turn effects.
- **Dynamic Bayesian convergence tracking** as morning trades/quotes accumulate.
- **Full DAO integration** with Bloomberg `xbbg` and public central bank API fallbacks.
- **An interactive dashboard view** in the existing Dash Rates Suite (`/rates`).

---

## 2. Institutional Mechanics & Data Schema

### 2.1 Benchmark Definitions & Tick Data Sources

| Currency & Benchmark | Mechanism | Publication Time | Underlying Drivers & Primary DAO / Bloomberg Tickers |
| :--- | :--- | :--- | :--- |
| **HKD HIBOR** (Overnight & 1M) | Trimmed Mean (14/20 panel quotes) | 11:15 AM HKT | `HIH01D Index`, `HIHD01M Index`, `HKABBAL Index` (Aggregate Balance), `USDHKD Curncy`, `SOFRRAT Index` |
| **SGD SORA** (Overnight) | Transaction VWAP (Unsecured Interbank) | 09:00 AM SGT (T+1) | `SORAINDX Index`, `USDSGD Curncy`, MAS SGD Standing Facility usage, SGS T-Bill settlements |
| **THB THOR** (Overnight Repo) | Transaction VWAP (Private Repo $\ge 100\text{M}$ THB) | 04:30 PM ICT | `THOR Index`, BOT 1D Repo Policy Rate, `USDTHB Curncy`, BOT morning bilateral repo operations |

---

## 3. Architecture & Module Design

```
src/pricing/rates/fixing_predictor/
├── __init__.py
├── dao_market_data.py          # Unified market data adapter (DAO/xbbg + Mock/Public API fallback)
├── microstructure_features.py   # Feature engineering (CIP basis, calendar turns, liquidity metrics)
├── anchors.py                  # Econometric policy anchor baseline (VECM / ARDL / Policy Corridor)
├── models/
│   ├── __init__.py
│   ├── base.py                 # Abstract base predictor
│   ├── hybrid_lightgbm.py      # Two-stage Econometric + LightGBM residual model
│   └── bayesian_kalman.py      # Real-time intraday VWAP convergence filter
├── backtester.py               # Historical walk-forward out-of-sample backtest engine
└── cli.py                      # Interactive CLI tool for rates fixing predictions & evaluations
```

### 3.1 Two-Stage Hybrid Model Formulation

1. **Stage 1 (Macro Anchor):**
   $$\text{Anchor}_t = \alpha \cdot \text{PolicyRate}_t + \beta \cdot \text{US\_SOFR}_{t-1} + \gamma \cdot \text{Fixing}_{t-1} + \delta \cdot \text{CIP\_Yield}_t$$
2. **Stage 2 (Microstructure Residual):**
   $$\widehat{\Delta \text{Fixing}}_t = f_{\text{GBDT}}(\mathbf{X}_t)$$
   where $\mathbf{X}_t$ includes:
   - Proximity to exchange rate boundaries (USD/HKD vs. 7.75/7.85 band).
   - Central bank aggregate balance delta ($\Delta \text{AggregateBalance}$).
   - Turn-of-month (TOM), Quarter-end, and Tax season dummy indicators.
   - Intraday FX swap points change.
3. **Stage 3 (Intraday Bayesian Update):**
   $$\widehat{\text{Rate}}(t) = (1 - w(t)) \cdot (\text{Anchor}_t + \widehat{\Delta \text{Fixing}}_t) + w(t) \cdot \text{VWAP}_{\text{observed}}(t)$$
   where $w(t)$ monotonically increases as observed trading volume approaches the publication cutoff.

---

## 4. UI Dashboard Integration

Integrated into [`src/dash_app/tabs/rates_tab.py`](file:///u:/PythonN/src/dash_app/tabs/rates_tab.py):
- **Tab Header:** `dbc.Tab(label="APAC Fixing Predictor (HIBOR / SORA / THOR)", tab_id="tab-fixing-predictor")`
- **Widgets:**
  1. **Currency/Rate Selector Dropdown** with Live Fixing Estimate Banner & 95% Confidence Intervals.
  2. **Waterfall Driver Attribution Chart:** Visualizing Anchor, CIP Basis, Liquidity Balance, and Calendar Turn contributions.
  3. **Intraday Convergence Curve:** Showing real-time tick VWAP vs. model prediction evolving throughout the trading morning.
  4. **Walk-Forward Performance Metrics Table:** RMSE (bps), MAE (bps), and Directional Hit Rate.

---

## 5. Testing & Verification Plan

1. **Unit Tests (`tests/pricing/test_fixing_predictor.py`):**
   - Verify feature engineering: CIP calculation, month-end/quarter-end calendar flags.
   - Verify Stage 1 & Stage 2 model inference and bounded predictions.
   - Verify Bayesian filter monotonic convergence to realized VWAP as weight $w(t) \rightarrow 1.0$.
2. **DAO Fallback Resiliency:**
   - Confirm transparent fallback to synthetic / mock data when Bloomberg `xbbg` session is unavailable.
3. **Tab Callback Verification:**
   - Render `render_rates_content("tab-fixing-predictor")` and confirm zero missing Dash component callbacks or layout errors.

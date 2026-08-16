# System Design Specification: Amazon Chronos-Bolt & Nixtla StatsForecast Engines

**Date**: 2026-08-15  
**Topic**: High-Performance AI Time-Series & Statistical Forecasting Engines  
**Status**: APPROVED DESIGN  

---

## 1. Overview & Objectives

This specification defines the integration of two high-performance time-series engines into the Pikachu platform:
1. **Amazon Chronos-Bolt Engine (`src/dashboard/engines/chronos_bolt_engine.py`)**: An ultra-fast, zero-shot transformer foundation model running ~250x faster than standard Chronos, generating probabilistic price paths and confidence cones ($10\%, 25\%, 50\%, 75\%, 90\%$) for FX spot, equity indices, and sovereign bond yields in the **AI Forecast Tab** (`/kronos`).
2. **Nixtla StatsForecast Engine (`src/pricing/stats_forecast_engine.py`)**: A C/Numba-accelerated classical statistical forecasting engine (AutoARIMA, AutoETS, AutoTheta, GARCH, SeasonalNaive) providing fast, zero-GPU baseline forecasting with confidence intervals.
3. **Data Infrastructure Backlog Update (`TODO.md`)**: Add **OpenBB & AkShare Governed Public Data Fallback** to `TODO.md` to eliminate external terminal lock-in when Bloomberg/Wind feeds are offline.

---

## 2. Architecture & File Layout

```
u:\PythonN\
├── TODO.md                                     # Add OpenBB/AkShare Public Data Fallback
├── requirements/
│   └── ai_agentic.txt                          # Add chronos-forecasting, statsforecast
├── src/
│   ├── dashboard/
│   │   ├── engines/
│   │   │   └── chronos_bolt_engine.py          # NEW: Chronos-Bolt predictor with quantile cones
│   │   └── kronos_tab.py                       # Streamlit UI update with Chronos-Bolt
│   ├── dash_app/
│   │   └── tabs/
│   │       └── kronos_tab.py                   # Plotly Dash UI update with Chronos-Bolt
│   └── pricing/
│       └── stats_forecast_engine.py            # NEW: Nixtla StatsForecast wrapper with fallback
└── tests/
    ├── dashboard/
    │   └── test_chronos_bolt_engine.py         # Unit tests for Chronos-Bolt engine
    └── pricing/
        └── test_stats_forecast_engine.py       # Unit tests for Nixtla StatsForecast engine
```

---

## 3. Detailed Component Design

### 3.1 Amazon Chronos-Bolt Engine (`src/dashboard/engines/chronos_bolt_engine.py`)

- **Model Sizes**:
  - `amazon/chronos-bolt-tiny` (9M params — ultra-fast for UI)
  - `amazon/chronos-bolt-mini` (20M params)
  - `amazon/chronos-bolt-small` (46M params)
  - `amazon/chronos-bolt-base` (205M params)
- **Quantile Outputs**: Computes $q_{10}, q_{25}, q_{50} (\text{median}), q_{75}, q_{90}$ forecast paths.
- **Graceful Fallback**: If `chronos` is unavailable, falls back to a deterministic geometric Brownian motion / drift projection engine so interactive Dash callbacks never crash.

### 3.2 Nixtla StatsForecast Engine (`src/pricing/stats_forecast_engine.py`)

- **Algorithms**: AutoARIMA, AutoETS, AutoTheta, SeasonalNaive.
- **Intervals**: Calculates $80\%$ and $95\%$ prediction bounds.
- **Vectorized Multi-Series**: Can forecast 100+ tickers in parallel across asset classes in milliseconds.

### 3.3 UI Integration in `/kronos`

- Add an **Engine Selector**:
  - `Chronos-Bolt Tiny (Amazon AI - Ultra Fast)`
  - `Chronos-Bolt Small (Amazon AI - Balanced)`
  - `Chronos-Bolt Base (Amazon AI - High Precision)`
  - `Nixtla AutoARIMA / AutoETS (Statistical SOTA)`
  - `Kronos K-Lines (Deep Pattern Recognition)`
- Display shaded quantile fan charts ($10\%-90\%$ and $25\%-75\%$).

---

## 4. Verification Plan

1. **Unit Tests**:
   - `test_chronos_bolt_engine`: Verify initialization, dataframe formatting, quantile forecast generation, and mock execution.
   - `test_stats_forecast_engine`: Verify AutoARIMA/AutoETS execution, prediction intervals, and fallback handling.
2. **Dashboard UI Verification**:
   - Verify Dash `/kronos` tab dispatches callbacks and renders the forecast fan chart with zero console errors.

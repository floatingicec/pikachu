# 📊 Comprehensive Direct DOM Bug & Vulnerability Diagnostic Report: `/backtest`

**Audit Execution Timestamp:** `2026-08-17 10:32:10`  
**Environment:** Dash Framework at `http://localhost:8050/backtest` via Playwright Headless Chromium  
**Health Score:** `26.9%` (7/26 Checks Passed)  

---

## 🎯 Executive Health Summary

| Metric | Value | Status |
| :--- | :--- | :--- |
| **Total DOM Checks Executed** | `26` | 🏁 Completed |
| **Checks Passed** | `7` | ✅ Green |
| **Checks Failed / Anomalies** | `19` | ❌ Action Required |
| **Platform Stability Rating** | `26.9%` | 🔴 CRITICAL |

---

## 🚨 Defect & Vulnerability Inventory

| ID | Journey | Test Name | Error Type | Severity | Independent Root Cause | Symptom |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `BT-001` | Journey 1: FX Gamma | **Baseline USDKRW 1W Tokyo Fix** | `BLANK_PLOT` | **HIGH** | `NO` | No active Plotly chart rendered in results viewport |
| `BT-002` | Journey 1: FX Gamma | **Tenor Variation: 1M** | `BLANK_PLOT` | **HIGH** | `NO` | Plotly chart failed on tenor 1M |
| `BT-003` | Journey 1: FX Gamma | **Tenor Variation: 3M** | `BLANK_PLOT` | **HIGH** | `NO` | Plotly chart failed on tenor 3M |
| `BT-004` | Journey 1: FX Gamma | **Tenor Variation: 1Y** | `BLANK_PLOT` | **HIGH** | `NO` | Plotly chart failed on tenor 1Y |
| `BT-005` | Journey 1: FX Gamma | **Hedging Frequency: Daily at London Fix** | `BLANK_PLOT` | **HIGH** | `NO` | Plotly chart failed on hedging freq Daily at London Fix |
| `BT-006` | Journey 1: FX Gamma | **Hedging Frequency: Daily at NY Close** | `BLANK_PLOT` | **HIGH** | `NO` | Plotly chart failed on hedging freq Daily at NY Close |
| `BT-007` | Journey 1: FX Gamma | **Hedging Frequency: 4-Hourly Intraday** | `BLANK_PLOT` | **HIGH** | `NO` | Plotly chart failed on hedging freq 4-Hourly Intraday |
| `BT-008` | Journey 1: FX Gamma | **Hedging Frequency: No Delta Hedge** | `BLANK_PLOT` | **HIGH** | `NO` | Plotly chart failed on hedging freq No Delta Hedge |
| `BT-009` | Journey 1: FX Gamma | **Direction: Long Straddle** | `ACTION_EXECUTION_EXCEPTION` | **HIGH** | `YES` | Locator.click: Timeout 3000ms exceeded.
Call log:
  - waiting for locator("label:has-text('Long Straddle')")
 |
| `BT-010` | Journey 2: Cross-Asset | **Template: G10 Policy Decoupling** | `STRATEGY_EXECUTION_FAILURE` | **HIGH** | `NO` | Error alert on G10 Policy Decoupling: Backtest execution failed: Canonical second-leg history is unavailable for USDTWD Curncy |
| `BT-011` | Journey 2: Cross-Asset | **Template: US Treasury Curve Steepener** | `STRATEGY_EXECUTION_FAILURE` | **HIGH** | `NO` | Error alert on US Treasury Curve Steepener: Backtest execution failed: 'NoneType' object has no attribute 'lower' |
| `BT-012` | Journey 2: Cross-Asset | **Template: Asian EM FX Carry** | `BLANK_PLOT` | **HIGH** | `NO` | Plotly chart not rendered for Asian EM FX Carry |
| `BT-013` | Journey 2: Cross-Asset | **Template: Real Assets** | `STRATEGY_EXECUTION_FAILURE` | **HIGH** | `NO` | Error alert on Real Assets: Backtest execution failed: 'NoneType' object has no attribute 'lower' |
| `BT-014` | Journey 2: Cross-Asset | **Template: Commodity Backwardation** | `STRATEGY_EXECUTION_FAILURE` | **HIGH** | `NO` | Error alert on Commodity Backwardation: Backtest execution failed: 'high_price' |
| `BT-015` | Journey 2: Cross-Asset | **Template: Equity Tail-Risk & Vol Skew** | `STRATEGY_EXECUTION_FAILURE` | **HIGH** | `NO` | Error alert on Equity Tail-Risk & Vol Skew: Backtest execution failed: 'NoneType' object has no attribute 'lower' |
| `BT-017` | Journey 2: Cross-Asset | **Template: Asian Microstructure SMA** | `STRATEGY_EXECUTION_FAILURE` | **HIGH** | `NO` | Error alert on Asian Microstructure SMA: Backtest execution failed: 'NoneType' object has no attribute 'lower' |
| `BT-019` | Journey 3: Quick Freq Matrix | **Compare All 7 Hedging Frequencies** | `MISSING_COMPARATIVE_CHARTS` | **HIGH** | `NO` | Expected 2 comparative charts (Cumulative Returns & Drawdowns), found 0 |
| `BT-020` | Journey 4: Custom Basket | **Add 3 Custom Strategies & Run Comparison** | `INCOMPLETE_SCORECARD` | **HIGH** | `NO` | Comparative Scorecard table expected 3 rows, found: [] |
| `BT-022` | Journey 5: Mode Comparison | **Event-Driven Mode Execution** | `EMPTY_TRADE_LEDGER` | **HIGH** | `NO` | Event-driven mode failed to produce Trade Execution Ledger rows |

---

## 🔍 Deep-Dive Root Cause & DOM Diagnostic Analysis

### ❌ Defect `BT-001`: Baseline USDKRW 1W Tokyo Fix (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** No active Plotly chart rendered in results viewport
- **Latency:** `3691ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-002`: Tenor Variation: 1M (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** Plotly chart failed on tenor 1M
- **Latency:** `4593ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-003`: Tenor Variation: 3M (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** Plotly chart failed on tenor 3M
- **Latency:** `4581ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-004`: Tenor Variation: 1Y (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** Plotly chart failed on tenor 1Y
- **Latency:** `4614ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-005`: Hedging Frequency: Daily at London Fix (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** Plotly chart failed on hedging freq Daily at London Fix
- **Latency:** `4606ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-006`: Hedging Frequency: Daily at NY Close (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** Plotly chart failed on hedging freq Daily at NY Close
- **Latency:** `4619ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-007`: Hedging Frequency: 4-Hourly Intraday (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** Plotly chart failed on hedging freq 4-Hourly Intraday
- **Latency:** `4605ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-008`: Hedging Frequency: No Delta Hedge (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** Plotly chart failed on hedging freq No Delta Hedge
- **Latency:** `4564ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-009`: Direction: Long Straddle (Journey 1: FX Gamma)
- **Severity:** `HIGH`
- **Error Type:** `ACTION_EXECUTION_EXCEPTION`
- **Symptom:** Locator.click: Timeout 3000ms exceeded.
Call log:
  - waiting for locator("label:has-text('Long Straddle')")

- **Latency:** `3037ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
Traceback (most recent call last):
  File "U:\PythonN\scripts\audit_backtest_dom.py", line 156, in run_test_step
    action_fn()
  File "U:\PythonN\scripts\audit_backtest_dom.py", line 261, in j1_dir_act
    page.locator("label:has-text('Long Straddle')").click(timeout=3000)
  File "C:\Users\carso\anaconda3\envs\antig\lib\site-packages\playwright\sync_api\_generated.py", line 17422, in click
    self._sync(
  File "C:\Users\carso\anaconda3\envs\antig\lib\site-packages\playwright\_impl\_sync_base.py", line 115, in _sync
    return task.result()
  File "C:\Users\carso\anaconda3\envs\antig\lib\site-packages\playwright\_impl\_locator.py", line 163, in click
    return await self._frame._click(self._selector, strict=True, **params)
  File "C:\Users\carso\anaconda3\envs\antig\lib\site-packages\playwright\_impl\_frame.py", line 569, in _click
    await self._channel.send("click", self._timeout, locals_to_params(locals()))
  File "C:\Users\carso\anaconda3\envs\antig\lib\site-packages\playwright\_impl\_connection.py", line 69, in send
    return await self._connection.wrap_api_call(
  File "C:\Users\carso\anaconda3\envs\antig\lib\site-packages\playwright\_impl\_connection.py", line 559, in wrap_api_call
    raise rewrite_error(error, f"{parsed_st['apiName']}: {error}") from None
playwright._impl._errors.TimeoutError: Locator.click: Timeout 3000ms exceeded.
Call log:
  - waiting for locator("label:has-text('Long Straddle')")


127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-010`: Template: G10 Policy Decoupling (Journey 2: Cross-Asset)
- **Severity:** `HIGH`
- **Error Type:** `STRATEGY_EXECUTION_FAILURE`
- **Symptom:** Error alert on G10 Policy Decoupling: Backtest execution failed: Canonical second-leg history is unavailable for USDTWD Curncy
- **Latency:** `3148ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: Canonical second-leg history is unavailable for USDTWD Curncy", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-011`: Template: US Treasury Curve Steepener (Journey 2: Cross-Asset)
- **Severity:** `HIGH`
- **Error Type:** `STRATEGY_EXECUTION_FAILURE`
- **Symptom:** Error alert on US Treasury Curve Steepener: Backtest execution failed: 'NoneType' object has no attribute 'lower'
- **Latency:** `3063ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-012`: Template: Asian EM FX Carry (Journey 2: Cross-Asset)
- **Severity:** `HIGH`
- **Error Type:** `BLANK_PLOT`
- **Symptom:** Plotly chart not rendered for Asian EM FX Carry
- **Latency:** `3120ms`
- **DOM Alerts Present:** `[]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-013`: Template: Real Assets (Journey 2: Cross-Asset)
- **Severity:** `HIGH`
- **Error Type:** `STRATEGY_EXECUTION_FAILURE`
- **Symptom:** Error alert on Real Assets: Backtest execution failed: 'NoneType' object has no attribute 'lower'
- **Latency:** `3105ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-014`: Template: Commodity Backwardation (Journey 2: Cross-Asset)
- **Severity:** `HIGH`
- **Error Type:** `STRATEGY_EXECUTION_FAILURE`
- **Symptom:** Error alert on Commodity Backwardation: Backtest execution failed: 'high_price'
- **Latency:** `3133ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'high_price'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-015`: Template: Equity Tail-Risk & Vol Skew (Journey 2: Cross-Asset)
- **Severity:** `HIGH`
- **Error Type:** `STRATEGY_EXECUTION_FAILURE`
- **Symptom:** Error alert on Equity Tail-Risk & Vol Skew: Backtest execution failed: 'NoneType' object has no attribute 'lower'
- **Latency:** `3095ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-017`: Template: Asian Microstructure SMA (Journey 2: Cross-Asset)
- **Severity:** `HIGH`
- **Error Type:** `STRATEGY_EXECUTION_FAILURE`
- **Symptom:** Error alert on Asian Microstructure SMA: Backtest execution failed: 'NoneType' object has no attribute 'lower'
- **Latency:** `3074ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-019`: Compare All 7 Hedging Frequencies (Journey 3: Quick Freq Matrix)
- **Severity:** `HIGH`
- **Error Type:** `MISSING_COMPARATIVE_CHARTS`
- **Symptom:** Expected 2 comparative charts (Cumulative Returns & Drawdowns), found 0
- **Latency:** `4136ms`
- **DOM Alerts Present:** `[{"text": "Comparison execution failed for all queued strategies.", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-020`: Add 3 Custom Strategies & Run Comparison (Journey 4: Custom Basket)
- **Severity:** `HIGH`
- **Error Type:** `INCOMPLETE_SCORECARD`
- **Symptom:** Comparative Scorecard table expected 3 rows, found: []
- **Latency:** `8484ms`
- **DOM Alerts Present:** `[{"text": "Comparison execution failed for all queued strategies.", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```

### ❌ Defect `BT-022`: Event-Driven Mode Execution (Journey 5: Mode Comparison)
- **Severity:** `HIGH`
- **Error Type:** `EMPTY_TRADE_LEDGER`
- **Symptom:** Event-driven mode failed to produce Trade Execution Ledger rows
- **Latency:** `1615ms`
- **DOM Alerts Present:** `[{"text": "Backtest execution failed: 'NoneType' object has no attribute 'lower'", "class": "fade alert alert-danger show"}]`
- **Frontend Modal Count:** `0`

**Backend Stack Trace excerpt:**
```text
127.0.0.1 - - [15/Aug/2026 21:42:26] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:27] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:30] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:31] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:42:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:43:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:44:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:45:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:46:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:47:46] "GET /ai-command HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:48:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:49:39] "POST /_dash-update-component HTTP/1.1" 200 -
127.0.0.1 - - [15/Aug/2026 21:50:39] "POST /_dash-update-component HTTP/1.1" 200 -
```


---

## 🛠️ Prioritized Remediation Roadmap (For Subsequent TDD Pass)

1. **Eliminate Uncaught Exception Modals**: Wrap callback logic in defensive error boundaries returning `dbc.Alert(..., color='warning')` on edge inputs (e.g. inverted dates, zero capital).
2. **Ensure Trade Ledger Consistency**: Guarantee all strategies in Event-Driven mode generate valid round-trip trade fill tables.
3. **Multi-Strategy Comparative Alignment**: Verify all comparative basket traces align properly on shared datetime indices.

*(Report generated automatically via Playwright Direct DOM Browser Automation)*
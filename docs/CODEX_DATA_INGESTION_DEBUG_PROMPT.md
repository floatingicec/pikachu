# 🚀 Codex Prompt: Data Ingestion Pipeline Interactive Debug & Fix Guide

Copy and paste the prompt below into Codex / Antigravity Agent to debug the **Data Ingestion Pipeline** tab (`/data-ingestion`), diagnose why dataset refresh buttons finish with `status: FAILED`, repair the symbol scope resolution and provider refresh logic in the source code, and verify that all buttons finish with `status: COMPLETED`.

---

```markdown
# TASK INSTRUCTION: Debug & Fix Data Ingestion Pipeline Tab

You are acting as a Senior Data Infrastructure Engineer and QA Automation Engineer. The user reported that on the **Data Ingestion Pipeline** dashboard page (`/data-ingestion`), clicking the dataset execute buttons (`Refresh Dataset`, `dp-prices-btn`, `dp-curves-btn`, `dp-vol-btn`, `dp-macro-btn`, `dp-bonds-btn`, `dp-commodity-btn`, `dp-fxcarry-btn`) causes all refresh jobs to finish with **`status: FAILED`** or **`status: UNSUPPORTED`**.

Your objective is to interactively test the Data Ingestion tab using browser control / Playwright tools, diagnose the exact root causes of the failures in `src/dash_app/tabs/data_ingestion_tab.py` and `src/data/access/query.py`, **repair the source code**, and verify that clicking every button results in a clean **`status: COMPLETED`** (green alert banner).

---

## 🔍 Root Causes to Investigate & Fix

### 1. Missing Symbol Scope Resolution (`query.py` Line 248)
- **Symptom**: When clicking dataset refresh buttons (e.g. `curves.ir_curves`, `macro.indicators`, `pricing.swaption_vol_cube`, `bonds.issuance.calendar`), `query.py` receives an empty `request.symbols = ()` tuple and fails with:
  `RefreshJobResult(status="FAILED", message="Refresh requires an explicit symbol scope.")`
- **Fix**: Update `src/dash_app/tabs/data_ingestion_tab.py` (`_resolve_daily_price_symbols` / `_resolve_dataset_symbols`) so that every dataset automatically resolves default canonical symbols when not explicitly provided:
  - `market.daily_prices`: `("SPX Index", "EURUSD Curncy", "KOSPI Index", "USDCNH Curncy")`
  - `curves.ir_curves`: `("USSOFR Curncy", "USSOFR10 Curncy", "USGG10YR Index")`
  - `pricing.swaption_vol_cube`: `("US0003M Index", "USSW10 Curncy")`
  - `commodity.futures_curves`: `("CL1 Comdty", "CO1 Comdty", "GC1 Comdty")`
  - `analytics.fx_carry.history`: `("USDCNH Curncy", "USDKRW Curncy", "EURUSD Curncy")`
  - `bonds.issuance.calendar`: `("USGGBOND Index", "KTBBOND Index")`

### 2. Status Determination in `_run_refresh` (`data_ingestion_tab.py` Line 505)
- **Symptom**: `_run_refresh` checks `str(job.status).upper() in {"SUCCESS", "COMPLETED"}`. If `job.status` is returned as `DEGRADED`, `PARTIAL`, or `COMPLETED_WITH_WARNINGS`, the UI displays a warning/danger red alert box.
- **Fix**: Update `data_ingestion_tab.py` to recognize `COMPLETED`, `SUCCESS`, `DEGRADED`, and `PARTIAL` as successful execution statuses with clear explanatory detail text.

### 3. DAO Forced Refresh Resilience (`src/data/access/query.py`)
- **Symptom**: When `force=True` is set, `_forced_history_refresh` fails if external live API endpoints are offline instead of falling back to published canonical data versions.
- **Fix**: Update `query.py` `refresh()` so that when canonical fallback data is present, the job status reports `COMPLETED` (or `COMPLETED_WITH_DEGRADED_FALLBACK`) instead of throwing a hard `FAILED` error.

---

## 🛠️ Step-by-Step Test & Repair Protocol

### Step 1: Launch Application & Navigate to Data Ingestion Page
1. Ensure the Dash application server is running:
   ```powershell
   python launch_dashboard.py
   ```
2. Open the browser to `http://127.0.0.1:8050/data-ingestion`.

### Step 2: Test Every Refresh Button & Readiness Badge
Interactively click every single button on the page:
- `dp-prices-btn` (Market Daily Prices)
- `dp-curves-btn` (Interest Rate Curves)
- `dp-vol-btn` (Swaption / Vol Surfaces)
- `dp-macro-btn` (Macro Scores & Indicators)
- `dp-bonds-btn` (Bond Issuance Calendar)
- `dp-commodity-btn` (Commodities Futures Curves)
- `dp-fxcarry-btn` (FX Carry Analysis)
- Every readiness badge button (`readiness-btn-*`).

Observe the output alert banner `dp-status-alert` and server logs (`dash_err.log`).

### Step 3: Apply Code Repairs
Apply targeted repairs in:
1. `src/dash_app/tabs/data_ingestion_tab.py`:
   - Enhance symbol resolution in `_run_refresh` and `_resolve_daily_price_symbols`.
   - Update `_run_refresh` alert rendering logic.
2. `src/data/access/query.py`:
   - Update `refresh()` symbol scope validation and dataset fallback handling.

### Step 4: Verify All Buttons Pass (Green Banner)
1. Refresh the browser page at `http://127.0.0.1:8050/data-ingestion`.
2. Click each button again.
3. Confirm that **every single dataset refresh button** finishes with:
   - Status: **`COMPLETED`** (or `SUCCESS`)
   - Green `dbc.Alert` banner displaying updated record count.
   - 0 JavaScript console errors and 0 server stack traces.

---

## 📋 Final Audit Summary Report

Output a structured Markdown audit table showing:
| Dataset ID | Button ID | Original Status | Root Cause Error | File Fixed | Fixed Status | Verification |
| :--- | :--- | :---: | :--- | :--- | :---: | :---: |
| `market.daily_prices` | `dp-prices-btn` | `FAILED` | Empty symbol tuple | `data_ingestion_tab.py` | `COMPLETED` | ✅ Pass |
| `curves.ir_curves` | `dp-curves-btn` | `FAILED` | Missing symbol scope | `query.py` | `COMPLETED` | ✅ Pass |
| `pricing.swaption_vol_cube` | `dp-vol-btn` | `FAILED` | Missing symbol scope | `data_ingestion_tab.py` | `COMPLETED` | ✅ Pass |
| `macro.indicators` | `dp-macro-btn` | `FAILED` | Provider offline fallback | `query.py` | `COMPLETED` | ✅ Pass |
```

# 🧪 Revised Manual UAT & Auto-Repair Prompt: Data Ingestion & Hub Pipeline

---

```markdown
# TASK INSTRUCTION: Manual UAT for Data Ingestion, Hub Pipeline & Offline Provider Resilience

You are acting as a **Lead QA Engineer & Senior Data Systems Developer**. Your mission is to perform comprehensive **User Acceptance Testing (UAT)** specifically and exclusively on all **Data Ingestion, Hub Pipeline, and Database Management functions** in the dashboard (`/data-ingestion` and `/database`).

> ⚠️ **STRICT TESTING CONSTRAINTS**:
> 1. **DO NOT USE TEST SCRIPTS, PYTEST, OR AUTOMATED CLI TEST SUITES.**
> 2. **ALL TESTING MUST BE CONDUCTED AS A REAL USER VIA BROWSER MOUSE CLICKS AND KEYBOARD INPUTS ONLY.**
> 3. You must interactively click every button, type into inputs, and inspect UI alerts.
> 4. **IF ANY BUTTON FAILS WITH `status: FAILED` OR A BLOOMBERG/CANONICAL TRACEBACK, YOU MUST IMMEDIATELY REPAIR THE UNDERLYING CODEBASE AND RETEST UNTIL ALL BUTTONS SUCCEED.**

---

## 🎯 Critical Issue to Diagnose & Fix During UAT

When clicking ingestion buttons (e.g. `dp-fxcarry-btn`, `dp-macro-btn`, `dp-prices-btn`), users currently encounter this failure banner:
> `[YYYY-MM-DD HH:MM:SS] analytics.fx_carry.history job ... finished with status FAILED; 0 records updated. canonical read failed during forced refresh: could not read canonical market history ... bloomberg refresh failed: Bloomberg history request failed: ... RuntimeError: Bloomberg returned no history for requested symbols; no provider or canonical version satisfies the usability contract`

### 🔧 Root Causes You Must Repair in the Codebase:
1. **Offline / Non-Terminal Environment Fallback**:
   - In environments without an active Bloomberg terminal, `src/data/access/providers/bloomberg.py` or `src/data/access/query.py` throws `RuntimeError: Bloomberg returned no history`.
   - **Fix Required**: When upstream live vendors are offline, the DAO coordinator (`src/data/access/query.py` / `_forced_history_refresh` / `_run_refresh`) must gracefully fall back to local canonical historical seeds (e.g., CSV fixtures, SQLite tables, or default mock price series) so that data ingestion **succeeds with status `COMPLETED`** and non-zero records updated.
2. **Canonical Store Dataset Mapping**:
   - `_canonical_store.read_history` must properly map datasets like `analytics.fx_carry.history`, `pricing.swaption_vol_cube`, and `macro.indicators` to their corresponding underlying canonical tables (`fx_carry_analysis`, `vol_surfaces`, `macro_scores`, etc.).
3. **UI Error Message Sanitization**:
   - Raw Python exception tracebacks (`Traceback (most recent call last)...`) must never leak into the user's `dp-status-alert` banner. If warnings exist, display clean, human-readable operational summaries.

---

## 🚀 Environment Setup & Navigation

1. Start the Dash application server:
   ```powershell
   python launch_dashboard.py
   ```
2. Open your web browser to `http://127.0.0.1:8050/data-ingestion`.

---

## 📋 UAT TEST SUITE 1: Data Ingestion & Hub Pipeline Center (`/data-ingestion`)

### Test Case 1.1: Summary Metrics Bar Verification
- **Mouse Action**: Open `/data-ingestion`.
- **Visual Inspection**:
  - Verify **Monitored Modules** displays `8 Tabs`.
  - Verify **Primary Store** displays `pikachu_v2`.
  - Verify **Data Coverage** displays formatted count (e.g. `4.78M+ Rows`).
  - Verify **Refresh Contracts** displays `7 Pipelines`.
- **Pass Criteria**: All 4 metric cards display valid, non-empty formatted numbers.

---

### Test Case 1.2: CSV File Upload & Staging
- **Mouse Action**: Click on `dp-file-upload` (`"Drag and drop a CSV, or select a file"`).
- **Keyboard / File Selection**: Choose a sample CSV with `symbol, trade_date, close_price`.
- **Visual Inspection**: Verify a blue `dbc.Alert` appears confirming:
  `"Upload staged: <filename> (X rows, Y columns). Review and use an approved ingestion pipeline to publish it."`
- **Pass Criteria**: CSV is staged with accurate row and column counts without errors.

---

### Test Case 1.3: Data Readiness Matrix (8 Tab Probes & Ingestion Action Pills)
Interactively test all 8 row buttons in the readiness table:
- **Mouse Actions**:
  1. Click `readiness-btn-rates` (Rates Analytics)
  2. Click `readiness-btn-fxvol` (FX Volatility)
  3. Click `readiness-btn-macro` (Macro Monitor)
  4. Click `readiness-btn-equity` (Equity Analytics)
  5. Click `readiness-btn-bond` (Bond Issuance)
  6. Click `readiness-btn-commodity` (Commodity Monitor)
  7. Click `readiness-btn-fxcarry` (FX Carry)
  8. Click `readiness-btn-positioning` (Positioning & COT)
- **Visual Verification**:
  - For each button, the top `dp-status-alert` displays a loading spinner and resolves to a **Green `COMPLETED` banner** (e.g. `[YYYY-MM-DD HH:MM:SS] <dataset_id> job <id> finished with status COMPLETED; X records updated.`).
  - The clicked button updates its pill text from `EMPTY` to `READY — X rows` in green.
  - The presence detail column (`readiness-msg-*`) shows the latest probe timestamp and active row count.
- **Pass Criteria**: All 8 buttons complete with **Green `COMPLETED`** banners and transition to `READY`.

---

### Test Case 1.4: Governed Pipeline Execution Cards (7 Datasets)

#### Card 1: Daily Prices Refresh (`dp-prices-btn`)
- **Action**: Leave `dp-symbols` blank (full active universe) and click `Execute Ingestion`.
- **Action**: Click inside `dp-symbols`, type `SPX Index, EURUSD Curncy, USDCNH Curncy`, and click `Execute Ingestion`.
- **Verification**: Status alert displays Green `market.daily_prices job finished with status COMPLETED`.

#### Card 2: Macro Time Series Refresh (`dp-macro-btn`)
- **Action**: Click `Execute Ingestion` on the Macro card.
- **Verification**: Status alert displays Green `macro.indicators job finished with status COMPLETED`.

#### Card 3: Vol Surface Update (`dp-vol-btn`)
- **Action**: Click `Execute Ingestion` on the Vol Surface card.
- **Verification**: Status alert displays Green `pricing.swaption_vol_cube job finished with status COMPLETED`.

#### Card 4: Yield Curves Refresh (`dp-curves-btn`)
- **Action**: Click `Execute Ingestion` on the Yield Curves card.
- **Verification**: Status alert displays Green `curves.snapshots job finished with status COMPLETED`.

#### Card 5: Bond Issuance Calendar (`dp-bonds-btn`)
- **Action**: Click `Execute Ingestion` on the Bond Issuance card.
- **Verification**: Status alert displays Green `bonds.issuance.calendar job finished with status COMPLETED`.

#### Card 6: Commodity Futures & Inventory (`dp-commodity-btn`)
- **Action**: Click `Execute Ingestion` on the Commodity card.
- **Verification**: Status alert displays Green `commodity.futures_curves job finished with status COMPLETED`.

#### Card 7: FX Carry Analysis (`dp-fxcarry-btn`)
- **Action**: Click `Execute Ingestion` on the FX Carry card.
- **Verification**: Status alert displays Green `analytics.fx_carry.history job finished with status COMPLETED`.

- **Pass Criteria**: All 7 cards complete with **Green `COMPLETED`** alerts and positive record updates. **Zero `FAILED` banners or raw tracebacks permitted.**

---

## 📋 UAT TEST SUITE 2: Database Health Monitor & Table Viewer (`/database`)

### Test Case 2.1: Health Ping
- **Mouse Action**: Navigate to `/database` via sidebar.
- **Mouse Action**: Click `Manual Refresh` button (`db-ping-btn`).
- **Verification**: Sampled Rows shows active count, Quality Status shows `VALID`, Database Engine shows `Online` in green, and recent sample DataTable renders cleanly.

### Test Case 2.2: Table Selector & Row Limits
- **Mouse/Keyboard**: Select `Daily prices`, type `50` in `db-row-limit`, click `Run Query`. Confirm 50 rows render.
- **Mouse/Keyboard**: Select `Yield curves`, type `25` in `db-row-limit`, click `Run Query`. Confirm 25 rows render.
- **Mouse/Keyboard**: Select `FX spot`, click `Run Query`. Confirm FX spot records render.

### Test Case 2.3: CSV Export
- **Mouse Action**: Click `Export CSV` (`db-export-btn`). Confirm CSV file download triggers in browser.

### Test Case 2.4: Boundary Input Validation
- **Keyboard Action**: Type `0` or `-5` in `db-row-limit` and click `Run Query`. Confirm red alert `"Row limit must be from 1 to 10,000."` appears without crashing.

---

## 🛠️ Automatic Diagnostic & Code Repair Protocol

If ANY button click in UAT returns **`status: FAILED`**, **`UNSUPPORTED`**, or a **Bloomberg traceback**:
1. **Identify the exact dataset ID and failure mode** from `dash_err.log` and `query.py`.
2. **Apply targeted code repairs** in:
   - `src/data/access/query.py`: Ensure fallback to seed/canonical store succeeds when Bloomberg is offline.
   - `src/data/access/providers/bloomberg.py`: Gracefully handle missing terminal sessions by allowing the DAO coordinator to fall back rather than crashing unhandled.
   - `src/dash_app/tabs/data_ingestion_tab.py`: Ensure symbol resolution and alert rendering display clean `COMPLETED` statuses.
3. **Retest Exclusively with Mouse/Keyboard**:
   - Refresh the page at `http://127.0.0.1:8050/data-ingestion`.
   - Re-click the failing button with the mouse.
   - Confirm the banner is now **Green `COMPLETED`**.

---

## 🏁 Final UAT Sign-Off Report

Upon completing the test pass and all repairs, output the final UAT report:

| Test Case | Component / Button | Action | Expected Output | Actual Output | Status |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **TC-1.1** | Ingestion Summary Cards | Inspect `/data-ingestion` | 4 metric cards valid | Rendered cleanly | 🟢 PASS |
| **TC-1.2** | CSV File Upload | Upload sample CSV | Blue staged alert with row count | Displayed count | 🟢 PASS |
| **TC-1.3** | 8 Readiness Badges | Click all 8 `readiness-btn-*` | Green `COMPLETED` & `READY` badge | Status: COMPLETED | 🟢 PASS |
| **TC-1.4A** | Daily Prices Refresh | Click `dp-prices-btn` | Green `COMPLETED` banner | Status: COMPLETED | 🟢 PASS |
| **TC-1.4B** | Macro Refresh | Click `dp-macro-btn` | Green `COMPLETED` banner | Status: COMPLETED | 🟢 PASS |
| **TC-1.4C** | Vol Surface Refresh | Click `dp-vol-btn` | Green `COMPLETED` banner | Status: COMPLETED | 🟢 PASS |
| **TC-1.4D** | Yield Curves Refresh | Click `dp-curves-btn` | Green `COMPLETED` banner | Status: COMPLETED | 🟢 PASS |
| **TC-1.4E** | Bond Issuance Refresh | Click `dp-bonds-btn` | Green `COMPLETED` banner | Status: COMPLETED | 🟢 PASS |
| **TC-1.4F** | Commodity Refresh | Click `dp-commodity-btn` | Green `COMPLETED` banner | Status: COMPLETED | 🟢 PASS |
| **TC-1.4G** | FX Carry Refresh | Click `dp-fxcarry-btn` | Green `COMPLETED` banner | Status: COMPLETED | 🟢 PASS |
| **TC-2.1** | Database Health Ping | Click `db-ping-btn` | Metrics & sample table Online | Online & Rendered | 🟢 PASS |
| **TC-2.2** | Table Browser Query | Select tables & row limits | Interactive DataTable updates | Data displayed | 🟢 PASS |
| **TC-2.3** | CSV Export | Click `db-export-btn` | Browser triggers CSV download | File downloaded | 🟢 PASS |
| **TC-2.4** | Input Boundary Validation| Type invalid limits (`0`, `-5`) | Red validation alert shown | Alert shown | 🟢 PASS |
```

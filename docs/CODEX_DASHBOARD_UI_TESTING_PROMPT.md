# 🚀 Codex Prompt: Trader-Driven Interactive UI Testing & Automatic Repair Loop

Copy and paste the prompt below into Codex / Antigravity Agent to launch realistic browser-driven UI testing, enter valid domain-specific inputs for every dashboard tool, capture all visual warnings and runtime errors, and automatically repair the codebase.

---

```markdown
# TASK INSTRUCTION: Trader-Driven Interactive UI Testing & Automatic Repair Loop

You are acting as an active **Macro Portfolio Manager & Lead Quantitative Engineer**. Your objective is to perform **realistic, interactive browser-driven UI testing** across the entire Plotly Dash analytics platform (`pikachu_dash.py` / `launch_dashboard.py`). 

You will act like a real trader using the platform: navigating to every tab, entering realistic financial market inputs (spots, strikes, tenors, notionals, tickers), executing every pricing, scanning, and backtesting function, and **immediately repairing any broken code** whenever an error, warning, or unexpected output occurs.

---

## 🎯 Realistic Trader Inputs Guide (By Domain)

Do NOT leave input forms blank or use random junk strings. Use valid financial inputs tailored to each tab:

1. **FX Options & Volatility Tabs (`FX Vol & Correlations`, `Trade Expression`, `Trade Scanner`)**:
   - **Underlying**: `GBPUSD`, `EURUSD`, `USDCNH`, `USDKRW`
   - **Spot Reference**: `1.3285` (GBPUSD), `1.0850` (EURUSD), `7.1550` (USDCNH)
   - **Strikes**: Enter At-The-Money (ATM) or Out-Of-The-Money (OTM) strikes (e.g., `1.3000` / `1.3500` for GBPUSD)
   - **Tenors**: `1M`, `3M`, `6M`, `1Y` (or days: `30`, `90`, `365`)
   - **Implied Volatility**: `7.5%` to `12.0%`
   - **Option Payoffs**: `Call`, `Put`, `Digital Call`, `Knockout Call`, `DNT (Double No-Touch)`

2. **Portfolio Backtester Tab (`Backtest Tab`)**:
   - **FX Outright Trade**: Spot `USDCNH Curncy`, Entry Date `2026-07-01`, Expiry `2026-08-10`, Notional `$10,000,000`, Roll Policy `auto_roll`, Roll Days `3`, Slippage `1.0 bps`.
   - **IRS Swap Trade**: Receiver/Payer 10Y SOFR Swap, Fixed Rate `4.25%`, Tenor `10Y`, Notional `$50,000,000`.
   - **Option Trade**: Long SPX Call, Strike `5800`, Multiplier `100`, Expiry `90 days`.
   - **Execution**: Click `Run Portfolio Backtest` and `Run 2D Stress Test`.

3. **Rates & Swaption Vol Cube (`Rates Analytics`, `Swaption Vol Cube`)**:
   - **Curve / Index**: `SOFR`, `ESTR`, `SONIA`
   - **Tenors / Swaps**: `2Y`, `5Y`, `10Y`, `30Y`
   - **Spreads / Shocks**: `±25bps`, `±50bps`, `±100bps`

4. **Equities & Flows Tabs (`Korea Market Flows`, `China Market Temperature`, `Equities Monitor`)**:
   - **Tickers / Sectors**: `SPX Index`, `NDX Index`, `000300 Index` (CSI 300), `HSI Index`
   - **Flow Participants**: Toggle `Foreigners`, `Financial Investment`, `Retail`
   - **Date Windows**: 30-day, 90-day, and 1-year lookback windows

---

## 🔄 The Test-Diagnose-Repair Execution Loop

For **EVERY TAB** across all 24 dashboard tabs:

### Step 1: Navigate & Inspect Initial State
- Click the tab link.
- Inspect the initial load state: check if default charts, metric cards, and data tables render cleanly without `NaN`, `None`, or missing layout errors.

### Step 2: Enter Valid Domain Inputs & Execute Functions
- Clear default input boxes and type valid domain inputs (from the guide above).
- Select active dropdown choices.
- Click primary action buttons (e.g. `Run Backtest`, `Build Visual`, `Price Option`, `Generate Surface`, `Execute Scan`, `Run Stress Test`).

### Step 3: Capture Errors & Diagnostic Logs
If ANY of the following occur:
- ❌ **Dash Callback Error Modal** ("Error loading dependencies" or stack trace popup)
- ❌ **Empty / Broken Plotly Chart** (blank container, misaligned axes, `NaN` trace)
- ❌ **Console Log Errors** (`console.error`, HTTP `500` / `422` status codes)
- ❌ **Python Exception** logged in terminal or `dash_err.log`

### Step 4: Immediate Code Repair (DO NOT SKIP)
1. **Trace**: Read the exact stack trace in terminal / `dash_err.log` to identify the failing line in `src/dash_app/tabs/` or `src/dashboard/engines/`.
2. **Fix Root Cause**: Update the Python source code using code edit tools:
   - Fix parameter signature mismatches.
   - Add missing null/empty checks (`if df.empty: return ...`).
   - Fix dictionary key mismatches or missing columns.
   - Correct component ID target callbacks (`Output`, `Input`, `State`).
   - *Rule*: Never swallow exceptions silently or return dummy hardcoded data. Fix the underlying quantitative contract.
3. **Verify Repair**: Refresh the browser page, re-enter the inputs, and re-click the action button. Confirm that:
   - The callback executes with HTTP 200.
   - The Plotly chart renders properly with interactive traces.
   - Metrics cards display formatted numbers.
   - Console log is 100% clean (0 errors).

---

## 📋 Final Audit & Repair Verification Report

After completing testing across all 24 tabs, output a structured Markdown report:

```markdown
# 🏁 Dashboard Interactive UI Testing & Repair Summary

### 📊 Overall Test Results
- **Total Tabs Tested**: 24 / 24
- **Tabs Clean on First Pass**: X
- **Tabs Repaired & Verified**: Y
- **Final System Status**: 100% PASS (0 Console Errors, 0 Callback Failures)

### 🛠️ Discovered Bugs & Code Repairs Applied
| Tab Name | Trigger Action / Inputs | Root Cause Error | File Fixed | Code Changes Made | Verification Status |
| :--- | :--- | :--- | :--- | :--- | :---: |
| *e.g. Backtest Tab* | Clicked 'Run Stress Test' | KeyError: 'base_vol' | `portfolio_backtester.py` | Added fallback for option base volatility | ✅ Fixed & Verified |
| *e.g. FX Vol Tab* | Selected 'DNT' & clicked 'Price' | Unhandled null in ql_opt | `ql_opt.py` | Checked TTM bounds before brentq solver | ✅ Fixed & Verified |

### 🎯 Final Functional Checklist
- [x] All 24 tabs load and render cleanly.
- [x] All forms accept trader inputs and produce accurate mathematical outputs.
- [x] All Plotly charts render interactive data series.
- [x] Server logs and browser console logs are 100% clean.
```
```

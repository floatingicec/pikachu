# Pikachu Dashboard Institutional Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Remediate all 152 Council-identified defects across the 51 dashboard routes of the Pikachu platform (`http://127.0.0.1:8050/`), upgrading the application from an academic prototype to an institutional-grade trading workstation meeting Gates G1–G7.

**Architecture:** Execute a phased 3-tier remediation: (1) WSGI buffer streaming fix, dynamic on-demand callback tab rendering, and in-memory memoization to achieve sub-2.5s route SLA; (2) Quantitative pricing engine enhancements including duration-weighted rates RV flies, FX skew decomposition, and FRTB 99% Expected Shortfall; (3) Systematic alpha factor residualization, backtest slippage models, and Bridgewater All-Weather macro regime mapping.

**Tech Stack:** Python 3.13, Dash / Plotly, Dash Mantine Components (DMC), Waitress WSGI, QuantLib, NumPy / SciPy, Playwright Chromium automation.

## Global Constraints
- **Preserve Server Stability:** Zero unhandled server crashes; do not kill or restart the running Waitress WSGI server unless testing code changes that require hot-reload.
- **Latency SLA:** Every modified route must mount its active DOM layout within $\le 2,500\text{ ms}$ and execute reactive callbacks within $\le 2,000\text{ ms}$.
- **Numerical Sanity:** 0 NaNs or unrendered None strings in visible tables/KPI cards; 0 negative implied variances; monotonic discount factors.
- **TDD Rigor:** Every task must implement or run a covering test verifying mathematical accuracy or UI response before marking complete.

---

### Task 1: WSGI Response Buffer Streaming Fix

**Files:**
- Modify: `src/dash_app/tabs/ai_command_center_tab.py`
- Modify: `src/dash_app/tabs/llm_tab.py`
- Test: `tests/test_wsgi_streaming.py`

**Interfaces:**
- Consumes: Waitress WSGI task buffer stream
- Produces: Sanitized UTF-8 string/bytes generator output preventing `TypeError: can't concat tuple to bytes`

- [x] **Step 1: Write the failing unit test for streaming chunk serialization**

```python
# tests/test_wsgi_streaming.py
import pytest
import json

def sanitize_stream_chunk(chunk):
    # Function to test
    from src.dash_app.tabs.ai_command_center_tab import sanitize_chunk
    return sanitize_chunk(chunk)

def test_sanitize_tuple_chunk():
    chunk = ("text", 123)
    res = sanitize_stream_chunk(chunk)
    assert isinstance(res, (str, bytes))
    assert not isinstance(res, tuple)

def test_sanitize_string_chunk():
    chunk = "Hello trader"
    res = sanitize_stream_chunk(chunk)
    assert res == "Hello trader"
```

- [x] **Step 2: Run test to verify failure**

Run: `pytest tests/test_wsgi_streaming.py -v`

- [x] **Step 3: Implement streaming chunk sanitizer in `ai_command_center_tab.py` and `llm_tab.py`**

Ensure all streaming callbacks format component data as JSON or strings before writing to the channel.

- [x] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_wsgi_streaming.py -v`

---

### Task 2: Dynamic On-Demand Callback Rendering for Rates & FX Vol

**Files:**
- Modify: `src/dash_app/tabs/rates_tab.py`
- Modify: `src/dash_app/tabs/fxvol_tab.py`
- Test: `tests/test_tab_latency.py`

**Interfaces:**
- Consumes: Mantine `dmc.Tabs(id="...", value=...)` selection events
- Produces: Dynamic on-demand child layout rendering reducing initial DOM paint time $<2,000\text{ ms}$

- [x] **Step 1: Write latency verification test script**

```python
# tests/test_tab_latency.py
import time
from playwright.sync_api import sync_playwright

def test_rates_and_fxvol_latency():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        for route in ["/rates", "/fxvol"]:
            t0 = time.time()
            page.goto(f"http://127.0.0.1:8050{route}")
            page.wait_for_selector(".mantine-Tabs-root", timeout=5000)
            elapsed = (time.time() - t0) * 1000
            assert elapsed <= 2500, f"{route} load took {elapsed}ms > 2500ms SLA"
        browser.close()
```

- [x] **Step 2: Refactor `rates_tab.py` to dynamic callback rendering**

Move eager tab instantiations (`Vanilla IRS`, `Swaptions`, etc.) inside a dispatcher dictionary called by an active tab callback with `dcc.Loading`.

- [x] **Step 3: Refactor `fxvol_tab.py` to dynamic callback rendering**

Move eager tab instantiations (`Vol Monitor`, `RV Monitors`, etc.) inside dynamic dispatcher callbacks.

- [x] **Step 4: Run test to verify initial settlement time is $\le 2,500\text{ ms}$**

---

### Task 3: Dynamic On-Demand Rendering & Nested Sub-Tab Clickability for Equity, Commodity & Pre-Trade

**Files:**
- Modify: `src/dash_app/tabs/equity_tab.py`
- Modify: `src/dash_app/tabs/commodity_tab.py`
- Modify: `src/dash_app/tabs/pikachu_pretrade_tabs.py`
- Modify: `src/dash_app/tabs/quantlib_tab.py`

**Interfaces:**
- Consumes: Nested tab selectors
- Produces: Unconditionally mounted Mantine panels with `forceRender=True` and dynamic loading

- [x] **Step 1: Refactor `equity_tab.py` and `commodity_tab.py` to dynamic callback rendering**
- [x] **Step 2: Add `keepMounted=True` / `forceRender=True` on nested tab panels in `quantlib_tab.py` and `pikachu_pretrade_tabs.py`**
- [x] **Step 3: Verify sub-tab clickability with Playwright without timeouts**

---

### Task 4: Rates RV Duration-Weighted & Regression-Neutral Butterfly Spreads

**Files:**
- Modify: `src/dash_app/tabs/rates_rv_scanner_tab.py`
- Test: `tests/test_rates_rv_neutrality.py`

**Interfaces:**
- Consumes: 2Y, 5Y, 10Y curve tenors and swap rates
- Produces: Duration-weighted hedge ratios ($w_1, w_2, w_3$), 3M net roll-down carry, and net repo drag

- [x] **Step 1: Write test for Duration-Weighted Butterfly spread**

```python
# tests/test_rates_rv_neutrality.py
def test_duration_weighted_fly():
    from src.dash_app.tabs.rates_rv_scanner_tab import calculate_duration_weighted_fly
    # 2Y DV01 ~ 1.95, 5Y DV01 ~ 4.50, 10Y DV01 ~ 8.20
    # Fly weights: w1 = 4.50/1.95 = 2.308, w2 = -1.0, w3 = 4.50/8.20 = 0.549 (scaled)
    weights = calculate_duration_weighted_fly(dv01_2y=1.95, dv01_5y=4.50, dv01_10y=8.20)
    assert abs(weights["w1"] * 1.95 + weights["w2"] * 4.50 + weights["w3"] * 8.20) < 1e-4
```

- [x] **Step 2: Implement duration weighting and 3M roll-down carry in `rates_rv_scanner_tab.py`**
- [x] **Step 3: Update RV scanner UI table columns to display `Duration Weights`, `3M Roll-Down (bps)`, and `Net Repo Drag`**
- [x] **Step 4: Verify test passes and scanner reports duration-neutral fly spread**

---

### Task 5: FX Volatility Skew Decomposition (25D RR & 25D BF) & Arbitrage Bounds

**Files:**
- Modify: `src/dash_app/tabs/fxvol_tab.py`
- Modify: `src/dash_app/tabs/vol_lab_tab.py`
- Test: `tests/test_fx_skew.py`

**Interfaces:**
- Consumes: Calibrated Black-Scholes / SABR implied vol quotes
- Produces: $25\Delta\text{ Risk Reversal}$ and $25\Delta\text{ Butterfly}$ traces with Breeden-Litzenberger density checks

- [x] **Step 1: Write test for 25D RR and 25D BF calculation**

```python
# tests/test_fx_skew.py
def test_fx_skew_decomposition():
    from src.dash_app.tabs.fxvol_tab import decompose_fx_smile
    atm = 9.20
    call_25d = 9.80
    put_25d = 10.40
    skew = decompose_fx_smile(atm, call_25d, put_25d)
    assert skew["rr_25d"] == pytest.approx(-0.60, abs=1e-2)
    assert skew["bf_25d"] == pytest.approx(0.90, abs=1e-2)
```

- [x] **Step 2: Add 25D RR and 25D BF decomposition traces to `/fxvol` Vol Monitor**
- [x] **Step 3: Add density non-negativity constraint in SABR calibration on `/vol-lab`**
- [x] **Step 4: Verify test passes and charts render decomposed skew**

---

### Task 6: FRTB 99% Expected Shortfall (CVaR) & Risk Parity ERC Engine

**Files:**
- Modify: `src/dash_app/tabs/portfolio_tab.py`
- Modify: `src/dash_app/tabs/monte_carlo_tab.py`
- Test: `tests/test_frtb_cvar.py`

**Interfaces:**
- Consumes: Portfolio asset returns and covariance matrix
- Produces: 99% Expected Shortfall (CVaR) and Equal Risk Contribution (ERC) portfolio weights

- [x] **Step 1: Write test verifying 99% CVaR is greater than 95% Gaussian VaR**
- [x] **Step 2: Implement 99% Expected Shortfall calculation using Student-t innovations in `monte_carlo_tab.py`**
- [x] **Step 3: Implement cyclical Equal Risk Contribution (ERC) optimizer in `portfolio_tab.py`**
- [x] **Step 4: Verify test passes and KPI cards display 99% CVaR**

---

### Task 7: Fundamental Equity Barra Factor Residualization & Borrow Economics

**Files:**
- Modify: `src/dash_app/tabs/equity_tab.py`
- Modify: `src/dash_app/tabs/korea_flows_tab.py`
- Test: `tests/test_equity_residualization.py`

**Interfaces:**
- Consumes: Single-stock returns and market/style factors
- Produces: Residual idiosyncratic alpha, short interest days-to-cover, and borrow fee tiers

- [x] **Step 1: Implement OLS residualization against market beta in `equity_tab.py`**
- [x] **Step 2: Add Short Interest Days-to-Cover and Borrow Fee Tier indicators to equity header**
- [x] **Step 3: Add Fast Money vs. Passive Index Tracker segmentation in `korea_flows_tab.py`**
- [x] **Step 4: Verify test passes and equity monitor displays idiosyncratic alpha**

---

### Task 8: Backtest Slippage Matrices, Turnover Metrics & DeMark Setup Perfection

**Files:**
- Modify: `src/dash_app/tabs/backtest_tab.py`
- Modify: `src/dash_app/tabs/demark_tab.py`
- Test: `tests/test_backtest_slippage.py`

**Interfaces:**
- Consumes: Strategy execution signals
- Produces: Slippage-adjusted Sharpe, turnover rate, and TD Setup perfected reversal points

- [x] **Step 1: Add mandatory 2-5 bps execution slippage and 150 bps short borrow drag to backtest engine**
- [x] **Step 2: Add Annualized Turnover Rate and Max AUM Capacity metrics to backtest KPI summary**
- [x] **Step 3: Add TD Setup perfection rule (bar 8/9 high/low check) in `demark_tab.py`**
- [x] **Step 4: Verify test passes and backtester reflects realistic slippage decay**

---

### Task 9: Bridgewater 4-Quadrant Macro Machine & TIPS Real Yield Decomposition

**Files:**
- Modify: `src/dash_app/tabs/macro_monitor_tab.py`
- Modify: `src/dash_app/tabs/macro_surprise_tab.py`
- Test: `tests/test_macro_quadrants.py`

**Interfaces:**
- Consumes: GDP growth, inflation, TIPS yields, and macro surprises
- Produces: 4-Quadrant Growth/Inflation regime mapping, 10Y real yield split, and hard-data weighted surprise index

- [x] **Step 1: Implement 4-Quadrant (Rising/Falling Growth x Rising/Falling Inflation) classification in `macro_monitor_tab.py`**
- [x] **Step 2: Split 10Y Treasury yield into 10Y TIPS Real Yield + 10Y Breakeven Inflation**
- [x] **Step 3: Apply $3\times$ weighting to Tier-1 hard data in `macro_surprise_tab.py`**
- [x] **Step 4: Verify test passes and macro scorecard reflects 4-quadrant balance**

---

### Task 10: Repeat 51-Route Council Verification & Final Adjudication Sign-Off

**Files:**
- Run: `scratch/run_full_council_verification.py`
- Deliverable: `c:\PythonN\post_repair_audit_report.json`

**Interfaces:**
- Consumes: Live `http://127.0.0.1:8050/` endpoints
- Produces: Clean institutional audit report with all gates passing

- [x] **Step 1: Execute full automated Playwright verification across all 51 routes**
- [x] **Step 2: Confirm 0 WSGI streaming crashes in `dash_err.log`**
- [x] **Step 3: Confirm mean settlement latency $\le 2,500\text{ ms}$**
- [x] **Step 4: Confirm duration-neutral flies, FX skew, 99% CVaR, and backtest slippage pass Council benchmarks**
- [x] **Step 5: Sign off on final institutional capital allocation approval**

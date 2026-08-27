# Equity Index Tracker, Return Attribution & Market Breadth Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an institutional-grade Equity Index Tracker & Attribution Suite starting with Hang Seng Index (HSI) and extensible to KOSPI 200 & FTSE China A50, featuring Time A $\to$ Time B point attribution, sector/tag rollups, market breadth divergence detection, volume surge heavyweight flagging, and pre-market "what-if" scenario simulation.

**Architecture:** A decoupled, test-driven architecture:
1. **Governed Index Registry (`config/indices/`)**: Structured JSON definitions for index constituents, HSICS/GICS sectors, and custom tags (`Tech`, `Old Economy`, `SOE`, `Private`).
2. **Quantitative Engine (`src/pricing/equity_index_tracker.py`)**: Pure mathematical engine calculating point attribution ($\Delta I_i = w_i \cdot r_i \cdot I_A$), market breadth (A/D ratio, % above 50D MA, divergence detection), volume surge Z-scores ($Z_V \ge 2.0\sigma$), concentration metrics ($N_{\text{eff}}$, Index Masking), and "what-if" sensitivities.
3. **Interactive UI (`src/dash_app/tabs/equity_tab.py`)**: New sub-tab within Global Equities Analytics featuring a control toolbar, KPI/alert ribbon, 4 visual Plotly figures (Waterfall, Sector Treemap, Cumulative Breadth overlay, What-If Simulator), and a sortable Constituent DataTable.

**Tech Stack:** Python 3.12, Dash, Dash Bootstrap Components (`dbc`), Plotly (`go`, `px`), Pandas, NumPy, Unified DAO (`from src.data import dao`).

## Global Constraints
- Maximum function length: 50 lines.
- Type hints on all public functions.
- Immutable patterns: copy DataFrames, don't mutate in place.
- All market data loaded through `from src.data import dao` or governed registry fixtures.
- Dash callbacks must never throw unhandled exceptions (`.dash-fe-error`); wrap with `dbc.Alert(..., color="warning")`.
- All Plotly figures must pass JSON serialization validation (`json.dumps(fig.to_plotly_json())`).

---

### Task 1: Governed Index Registry Configurations

**Files:**
- Create: `config/indices/hsi.json`
- Create: `config/indices/kospi200.json`
- Create: `config/indices/ftse_a50.json`
- Test: `tests/pricing/test_equity_index_registry.py`

**Interfaces:**
- Produces: JSON files containing `index_code`, `index_name`, `base_level`, `constituents` (with `symbol`, `name`, `sector`, `category_tags`, `weight_pct`).

- [ ] **Step 1: Write the failing registry validation test**

```python
# tests/pricing/test_equity_index_registry.py
import json
from pathlib import Path
import pytest

def test_hsi_registry_schema():
    path = Path("config/indices/hsi.json")
    assert path.is_file(), "config/indices/hsi.json must exist"
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["index_code"] == "HSI"
    assert data["index_name"] == "Hang Seng Index"
    assert len(data["constituents"]) >= 50
    total_weight = sum(c["weight_pct"] for c in data["constituents"])
    assert 99.0 <= total_weight <= 101.0, f"Total weight {total_weight} must sum to ~100%"
    for c in data["constituents"]:
        assert "symbol" in c and "name" in c and "sector" in c and "weight_pct" in c
        assert "category_tags" in c and isinstance(c["category_tags"], list)

def test_kospi200_and_a50_registries_exist():
    for code in ("kospi200", "ftse_a50"):
        path = Path(f"config/indices/{code}.json")
        assert path.is_file(), f"config/indices/{code}.json must exist"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/pricing/test_equity_index_registry.py -v`  
Expected: FAIL with `FileNotFoundError: config/indices/hsi.json must exist`.

- [ ] **Step 3: Create index registry JSON files**

Create `config/indices/hsi.json` containing the official ~82 Hang Seng Index constituents across 12 HSICS sectors (Financials, Tech, Consumer, Energy, Healthcare, Properties, etc.) with accurate weightings (Tencent ~8.0%, Alibaba ~8.0%, HSBC ~8.0%, Meituan ~6.5%, AIA ~6.0%, CCB ~4.5%, etc.) and custom tags (`Tech`, `Old Economy`, `SOE`, `Private`, `Large Cap`).  
Create `config/indices/kospi200.json` (Samsung Electronics, SK Hynix, LG Energy Solution, Hyundai Motor, etc.).  
Create `config/indices/ftse_a50.json` (Kweichow Moutai, CATL, Ping An Insurance, BYD, etc.).

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/pricing/test_equity_index_registry.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add config/indices/ tests/pricing/test_equity_index_registry.py
git commit -m "feat(equity): add governed index registry configurations for HSI, KOSPI 200, and A50"
```

---

### Task 2: Core Attribution & Market Breadth Engine

**Files:**
- Create: `src/pricing/equity_index_tracker.py`
- Test: `tests/pricing/test_equity_index_tracker.py`

**Interfaces:**
- Produces:
  * `load_index_registry(index_code: str) -> dict`
  * `compute_index_attribution(index_code: str, start_date: str, end_date: str, price_df: pd.DataFrame, index_start_level: float = 20000.0) -> dict`
  * `compute_market_breadth(price_df: pd.DataFrame) -> dict`
  * `detect_volume_surges(volume_df: pd.DataFrame, weights_map: dict, point_contribs: dict) -> list[dict]`
  * `compute_index_concentration(weights_map: dict, point_contribs: dict, advancers: int, decliners: int, net_index_points: float) -> dict`
  * `simulate_what_if_impact(current_index_level: float, constituent_shocks: dict[str, float], weights_map: dict[str, float]) -> float`

- [ ] **Step 1: Write the failing unit tests for attribution and breadth**

```python
# tests/pricing/test_equity_index_tracker.py
import pytest
import pandas as pd
import numpy as np
from src.pricing.equity_index_tracker import (
    load_index_registry,
    compute_index_attribution,
    compute_market_breadth,
    detect_volume_surges,
    compute_index_concentration,
    simulate_what_if_impact,
)

def test_load_index_registry():
    reg = load_index_registry("HSI")
    assert reg["index_code"] == "HSI"
    assert len(reg["constituents"]) > 0

def test_compute_index_attribution_math():
    dates = pd.date_range("2026-01-01", periods=5, freq="B")
    reg = load_index_registry("HSI")
    syms = [c["symbol"] for c in reg["constituents"][:5]]
    # Mock prices: all stocks up 10%
    data = {s: [100.0, 102.0, 105.0, 108.0, 110.0] for s in syms}
    price_df = pd.DataFrame(data, index=dates)
    
    res = compute_index_attribution("HSI", "2026-01-01", "2026-01-07", price_df, index_start_level=20000.0)
    assert "constituent_table" in res
    assert "sector_summary" in res
    assert "total_index_return_pct" in res
    assert "total_index_points_delta" in res
    assert len(res["constituent_table"]) == len(syms)
    # Check that sum of point contributions is close to total
    sum_pts = sum(row["point_contribution"] for row in res["constituent_table"])
    assert pytest.approx(sum_pts, rel=1e-3) == res["total_index_points_delta"]

def test_compute_market_breadth_and_divergence():
    dates = pd.date_range("2025-01-01", periods=60, freq="B")
    # 10 stocks: 8 declining, 2 surging
    data = {}
    for i in range(8):
        data[f"SYM_{i}"] = np.linspace(150.0, 100.0, 60)
    for i in range(8, 10):
        data[f"SYM_{i}"] = np.linspace(100.0, 300.0, 60)
    price_df = pd.DataFrame(data, index=dates)
    
    breadth = compute_market_breadth(price_df)
    assert breadth["advancers"] == 2
    assert breadth["decliners"] == 8
    assert breadth["ad_ratio"] == 0.25
    assert "pct_above_50d_ma" in breadth
    assert "ad_line" in breadth

def test_detect_volume_surges():
    dates = pd.date_range("2026-01-01", periods=25, freq="B")
    vol_data = {
        "700 HK Equity": [1_000_000] * 24 + [5_000_000],  # 5x volume spike on day 25
        "9988 HK Equity": [1_000_000] * 25,
    }
    vol_df = pd.DataFrame(vol_data, index=dates)
    weights = {"700 HK Equity": 8.0, "9988 HK Equity": 8.0}
    contribs = {"700 HK Equity": 50.0, "9988 HK Equity": 5.0}
    surges = detect_volume_surges(vol_df, weights, contribs)
    assert len(surges) == 1
    assert surges[0]["symbol"] == "700 HK Equity"
    assert surges[0]["z_score"] >= 2.0
    assert surges[0]["is_surge"] is True

def test_simulate_what_if_impact():
    weights = {"700 HK Equity": 8.0, "9988 HK Equity": 8.0}
    # Tencent +5%, Alibaba -2% on index 20,000
    # +5% * 8% = +0.40% -> +80 pts; -2% * 8% = -0.16% -> -32 pts; Net = +48 pts
    shocks = {"700 HK Equity": 5.0, "9988 HK Equity": -2.0}
    delta_pts = simulate_what_if_impact(20000.0, shocks, weights)
    assert pytest.approx(delta_pts, abs=0.1) == 48.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/pricing/test_equity_index_tracker.py -v`  
Expected: FAIL with `ModuleNotFoundError: No module named 'src.pricing.equity_index_tracker'`.

- [ ] **Step 3: Implement `src/pricing/equity_index_tracker.py`**

Implement all mathematical functions:
- `load_index_registry` with caching and JSON reading.
- `compute_index_attribution` with exact constituent return, point delta $\Delta I_i = w_i \cdot r_i \cdot I_A$, percentage contribution, and sector/tag group aggregation.
- `compute_market_breadth` with Advancers, Decliners, A/D Ratio, % above 20D/50D/200D MA, Cumulative A/D Line, and Bearish/Bullish divergence detection.
- `detect_volume_surges` with rolling 20-day mean, standard deviation, Z-score $Z_V = \frac{V_B - \mu}{\sigma}$, and heavyweights filtering ($w_i \ge 1.5\%$ or $|\Delta I_i| \ge 15\text{ pts}$).
- `compute_index_concentration` with $N_{\text{eff}} = 1/\sum w_i^2$, Top 5/10 weight, and Index Masking alert.
- `simulate_what_if_impact` with point sensitivity calculation.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/pricing/test_equity_index_tracker.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pricing/equity_index_tracker.py tests/pricing/test_equity_index_tracker.py
git commit -m "feat(pricing): implement equity index attribution, breadth, volume surge, and what-if engine"
```

---

### Task 3: Interactive Dashboard UI & Visual Analytics Suite

**Files:**
- Modify: `src/dash_app/tabs/equity_tab.py`
- Test: `tests/dashboard/test_equity_index_tracker_ui.py`

**Interfaces:**
- Modifies `src/dash_app/tabs/equity_tab.py`:
  * Adds `dbc.Tab(label="Index Tracker & Attribution", tab_id="equity-index-tracker-tab", ...)`
  * Adds layout helper `_create_index_tracker_layout()`
  * Adds callback `@callback(...) def update_equity_index_tracker(...)`
  * Adds callback `@callback(...) def update_what_if_simulator(...)`

- [ ] **Step 1: Write UI integration and figure serialization tests**

```python
# tests/dashboard/test_equity_index_tracker_ui.py
import json
import pytest
from src.dash_app.tabs.equity_tab import (
    _create_index_tracker_layout,
    update_equity_index_tracker,
    update_what_if_simulator,
)

def test_index_tracker_layout_creation():
    layout = _create_index_tracker_layout()
    assert layout is not None

def test_update_equity_index_tracker_callback():
    # Test callback execution with default HSI selection
    res = update_equity_index_tracker("HSI", None, None, None, None, 1)
    assert res is not None
    # res contains alert/kpis, waterfall fig, treemap fig, breadth fig, data table
    kpi_div, waterfall_fig, treemap_fig, breadth_fig, table_data = res
    assert kpi_div is not None
    # Verify Plotly figure JSON serialization
    json.dumps(waterfall_fig)
    json.dumps(treemap_fig)
    json.dumps(breadth_fig)
    assert isinstance(table_data, list)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/dashboard/test_equity_index_tracker_ui.py -v`  
Expected: FAIL with `ImportError: cannot import name '_create_index_tracker_layout'`.

- [ ] **Step 3: Update `src/dash_app/tabs/equity_tab.py`**

Integrate:
1. `Index Tracker & Attribution` sub-tab layout:
   - Control Toolbar: Index dropdown (`HSI`, `KOSPI 200`, `FTSE China A50`), Date Range Picker, Quick preset buttons (`1D`, `5D`, `1M`, `3M`, `YTD`), Sector & Tag multi-selectors, Calculate button.
   - KPI Ribbon: Index points delta, A/D ratio, % Above 50D MA, Active Volume Surge Alerts, Index Masking & Divergence Badges.
   - 4 Visual Cards:
     * Card 1: Top Movers Waterfall Chart (`go.Waterfall` with green/red bars).
     * Card 2: Sector Breakdown Treemap (`px.treemap` / `go.Treemap`) & Bar Chart.
     * Card 3: Cumulative Advance-Decline vs Index Overlay (`go.Scatter` secondary y-axis).
     * Card 4: Interactive "What-If" Sensitivity Simulator with sliders for top 5 constituents.
   - DataTable: Sortable, filterable Constituent Intelligence DataTable with badges for Volume Surge (🔥), Sector, Tags, Southbound Flow, and Short Ratio.
2. Callbacks with defensive try-except boundaries returning `dbc.Alert(..., color="warning")` on errors.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/dashboard/test_equity_index_tracker_ui.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/tabs/equity_tab.py tests/dashboard/test_equity_index_tracker_ui.py
git commit -m "feat(dash): add Index Tracker & Attribution sub-tab to Equities tab with interactive charts and datatable"
```

---

### Task 4: End-to-End Dual-Verification (Backend Suite + Live Playwright DOM Test)

**Files:**
- Create: `tests/e2e/test_equity_index_tracker_playwright.py`
- Test: Full test suite execution

**Interfaces:**
- Validates live browser DOM rendering on `http://localhost:8050/`.

- [x] **Step 1: Write Playwright human-like mouse/keyboard UI verification script**

```python
# tests/e2e/test_equity_index_tracker_playwright.py
import pytest
from playwright.sync_api import Page, expect

def test_equity_index_tracker_live_ui(page: Page):
    # Navigate to Dashboard
    page.goto("http://localhost:8050/", timeout=60000)
    page.wait_for_load_state("networkidle")
    
    # 1. Click Equities Main Tab
    eq_tab = page.locator("#tab-equity")
    if eq_tab.is_visible():
        eq_tab.click()
    else:
        page.locator("a:has-text('Global Equities Analytics')").click()
    
    # 2. Click Index Tracker Sub-Tab
    page.locator("#equity-index-tracker-tab").click()
    page.wait_for_timeout(1000)
    
    # 3. Assert 0 Dash error modals
    assert page.locator(".dash-fe-error").count() == 0
    
    # 4. Click Calculate Attribution button
    calc_btn = page.locator("#eq-index-calc-btn")
    assert calc_btn.is_visible()
    calc_btn.click()
    page.wait_for_timeout(2000)
    
    # 5. Assert Plotly charts rendered and visible
    expect(page.locator("#eq-waterfall-chart .js-plotly-plot")).to_be_visible()
    expect(page.locator("#eq-sector-treemap .js-plotly-plot")).to_be_visible()
    expect(page.locator("#eq-breadth-chart .js-plotly-plot")).to_be_visible()
    
    # 6. Assert Constituent DataTable contains rows
    expect(page.locator("#eq-constituent-table td").first).to_be_visible()
    
    # 7. Final check for 0 error modals
    assert page.locator(".dash-fe-error").count() == 0
```

- [x] **Step 2: Run all backend tests and live UI test**

Run:
```bash
pytest tests/pricing/test_equity_index_registry.py tests/pricing/test_equity_index_tracker.py tests/dashboard/test_equity_index_tracker_ui.py -v
```
Expected: All tests PASS.

- [x] **Step 3: Commit**

```bash
git add tests/e2e/test_equity_index_tracker_playwright.py
git commit -m "test(e2e): add Playwright live DOM verification for Equity Index Tracker"
```

---

## 🎯 Plan Summary & Execution Options

Plan complete and saved to `docs/superpowers/plans/2026-08-28-equity-index-tracker-plan.md`.

Two execution options:
1. **Subagent-Driven (recommended)** - I dispatch a fresh subagent per task, review between tasks, fast iteration using `superpowers:subagent-driven-development`.
2. **Inline Execution** - Execute tasks in this session using `superpowers:executing-plans`, batch execution with checkpoints.

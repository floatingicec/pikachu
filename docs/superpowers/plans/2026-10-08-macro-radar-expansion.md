# Macro Monitor 8-Card Dislocation Radar Expansion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expand the Top Macro Dislocation & Relative Valuation Radar on `/macro-monitor` from 6 to 8 cards in a symmetrical 2x4 grid, adding US 10Y Breakeven Inflation, the Copper/Gold Ratio, and a Market-Implied Global Manufacturing PMI Nowcast with strict zero-NaN guarantees.

**Architecture:** Extend `MacroMonitorEngine.compute_cross_asset_dislocations()` to ingest `USGGBE10 Index`, `HG1 Comdty`, and `XAU Curncy`, calculating 120-day rolling z-scores and deriving a real-time Global Manufacturing PMI diffusion index (`50.0 + 3.2 * z_growth`). Update `macro_monitor_tab.py` to render 8 cards with responsive `md=3` column sizing, backed by dual backend and live Playwright DOM verification.

**Tech Stack:** Python 3.12, Dash, Dash Bootstrap Components (`dbc`), Plotly, MariaDB (`pymysql`), Pytest, Playwright.

## Global Constraints

- **Iron Law 1 (Dual-Verification)**: Both backend unit tests (`pytest`) and live browser UI DOM verification (`Playwright`) must pass.
- **Iron Law 5 (Zero Mock Data)**: All metrics must compute from live data via `unified_dao.market.history()`.
- **Iron Law 6 (Defensive Error Boundaries)**: Never leave unhandled exceptions or strings containing `"nan"`.
- **Zero NaN Leakage**: `z_score` must be finite and non-NaN; `current_val` must never contain the token `"nan"`.
- **Grid Layout**: Exactly 2 rows of 4 cards on desktop (`md=3`), responsive wrapping on mobile (`xs=12, sm=6`).

---

### Task 1: Strengthen Unit Test Contract for 8 Indicators

**Files:**
- Modify: `tests/analytics/test_macro_dislocation_radar.py`

**Interfaces:**
- Consumes: `MacroMonitorEngine.compute_cross_asset_dislocations()`
- Produces: Failing test verifying 8 total cards and theme coverage for Inflation, Growth, and PMI.

- [ ] **Step 1: Write the updated test enforcing 8 cards and all required themes**

```python
import math
import numpy as np
import pytest
from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine


def test_top_macro_dislocations():
    dislocations = MacroMonitorEngine.compute_cross_asset_dislocations()
    assert isinstance(dislocations, list)
    assert len(dislocations) == 8, f"Expected exactly 8 dislocation cards, got {len(dislocations)}"

    themes_found = set()
    assets_found = set()
    for d in dislocations:
        assert "theme" in d
        assert "asset" in d
        assert "current_val" in d
        assert "z_score" in d
        assert "direction" in d
        assert "status" in d
        assert "catalyst" in d

        # Guarantee zero NaN leakage in z_score and displayed value string
        assert not math.isnan(d["z_score"]), f"z_score is NaN for {d['asset']}"
        assert not np.isnan(d["z_score"]), f"z_score is NaN for {d['asset']}"
        assert "nan" not in str(d["current_val"]).lower(), f"current_val contains nan for {d['asset']}: {d['current_val']}"
        themes_found.add(d["theme"])
        assets_found.add(d["asset"])

        # Specific indicator scale assertions
        if d["asset"] == "Global Manufacturing PMI":
            val = float(d["current_val"])
            assert 35.0 <= val <= 65.0, f"PMI value {val} out of expected diffusion bounds [35, 65]"
        elif d["asset"] == "US 10Y Breakeven":
            assert "%" in d["current_val"], f"Breakeven missing % unit: {d['current_val']}"
        elif d["asset"] == "US 2s10s Spread":
            assert "bps" in d["current_val"], f"2s10s missing bps unit: {d['current_val']}"

    # Ensure all 8 macro and satellite themes are present
    expected_themes = {
        "Rates Curve",
        "Inflation",
        "Global PMI",
        "Growth Proxy",
        "Credit Spread",
        "Macro FX",
        "Equity Volatility",
        "Asian Basket",
    }
    assert expected_themes.issubset(themes_found), f"Missing themes: {expected_themes - themes_found}"
```

- [ ] **Step 2: Run test to verify it fails (TDD Red)**

Run: `pytest tests/analytics/test_macro_dislocation_radar.py -v`  
Expected: FAIL with `AssertionError: Expected exactly 8 dislocation cards, got 6`

- [ ] **Step 3: Commit failing test**

```bash
git add tests/analytics/test_macro_dislocation_radar.py
git commit -m "test: update test_macro_dislocation_radar to assert 8 indicators"
```

---

### Task 2: Implement 10Y Breakeven, Copper/Gold, and Global PMI Nowcast in Engine

**Files:**
- Modify: `src/analytics/engines/macro_monitor_engine.py:90-250`

**Interfaces:**
- Consumes: `unified_dao.market.history()` for `['USGG2YR Index', 'USGG10YR Index', 'HYG US Equity', 'SPX Index', 'DXY Curncy', 'VIX Index', 'HG1 Comdty', 'XAU Curncy', 'USGGBE10 Index']`
- Produces: `compute_cross_asset_dislocations() -> list[dict]` returning 8 valid dislocation objects.

- [ ] **Step 1: Implement the 3 new indicators in `compute_cross_asset_dislocations`**

In `src/analytics/engines/macro_monitor_engine.py`:
1. Add `'HG1 Comdty'`, `'XAU Curncy'`, `'USGGBE10 Index'` to `symbols`.
2. Implement **US 10Y Breakeven Inflation**:
   - Extract `prices['USGGBE10 Index'].dropna()`.
   - Calculate rolling 120-day mean, std, and z-score.
   - Format value as `{curr_be:.2f}%`.
   - Map status: `"Inflation Unanchoring Risk"` if $z \ge 1.5$ else (`"Deflationary Drag"` if $z \le -1.5$ else (`"Elevated Pricing Pressures"` if $z \ge 0.8$ else (`"Sub-Target Softening"` if $z \le -0.8$ else `"Well-Anchored"`))).
3. Implement **Copper / Gold Ratio (Growth Proxy)**:
   - Extract `hg = prices['HG1 Comdty'].dropna()`, `xau = prices['XAU Curncy'].dropna()`.
   - Forward-fill and align: `cg = (pd.DataFrame({'hg': hg, 'xau': xau}).ffill().dropna()['hg'] / ... ) * 1000.0`.
   - Calculate rolling 120-day mean, std, and z-score.
   - Format value as `{curr_cg:.2f}`.
   - Map status: `"Reflation Momentum"` if $z \ge 1.5$ else (`"Growth Contraction Alert"` if $z \le -1.5$ else (`"Cyclical Expansion"` if $z \ge 0.8$ else (`"Defensive Rotation"` if $z \le -0.8$ else `"Balanced Growth"`))).
4. Implement **Market-Implied Global Manufacturing PMI Nowcast**:
   - Calculate growth momentum composite $z_{\text{growth}}$ from Copper/Gold z-score, SPX 63d momentum, and Credit OAS momentum:
     $$z_{\text{growth}} = 0.5 \times z_{\text{cg}} + 0.3 \times z_{\text{spx}} + 0.2 \times z_{\text{credit}}$$
   - Derive diffusion index:
     $$\text{PMI Nowcast} = \min(65.0, \max(35.0, 50.0 + 3.2 \times z_{\text{growth}}))$$
   - Format value as `{curr_pmi:.1f}`.
   - Map status: `"Accelerating Expansion"` if $\text{PMI} \ge 53.0$ else (`"Industrial Recession Alert"` if $\text{PMI} \le 47.0$ else (`"Moderate Expansion"` if $\text{PMI} \ge 50.0$ else `"Mild Contraction"`)).
5. Append all 8 items, sanitize against NaNs, and preserve order (Fundamentals first, then Asian Baskets).

- [ ] **Step 2: Run test to verify it passes (TDD Green)**

Run: `pytest tests/analytics/test_macro_dislocation_radar.py -v`  
Expected: PASS with 100% success (8 items, all assertions met).

- [ ] **Step 3: Commit engine changes**

```bash
git add src/analytics/engines/macro_monitor_engine.py
git commit -m "feat: add 10Y breakeven, copper/gold, and global PMI nowcast to macro engine"
```

---

### Task 3: Update Macro Monitor UI Tab Layout

**Files:**
- Modify: `src/dash_app/tabs/macro_monitor_tab.py:320-355`

**Interfaces:**
- Consumes: `MacroMonitorEngine.compute_cross_asset_dislocations()` returning 8 items.
- Produces: Dash layout containing 8 cards inside `dbc.Row(..., className="g-2 mb-4")` with `md=3`.

- [ ] **Step 1: Update card loop in `macro_monitor_tab.py` to render 8 cards**

```python
        # Build Cross-Asset Dislocation Radar Cards
        try:
            dislocations = MacroMonitorEngine.compute_cross_asset_dislocations()
        except Exception:
            dislocations = []
        dislocation_cards = []
        for d in dislocations[:8]:
            z = d.get("z_score", 0.0)
            if z is None or (isinstance(z, float) and np.isnan(z)):
                continue
            curr_val = d.get("current_val", "")
            if "nan" in str(curr_val).lower():
                continue
            badge_color = "danger" if abs(z) >= 1.5 else ("warning" if abs(z) >= 0.8 else "info")
            dislocation_cards.append(
                dbc.Col([
                    dbc.Card(dbc.CardBody([
                        dbc.Badge(d.get("theme", "Macro"), color="secondary", className="text-uppercase mb-1"),
                        html.H6(d.get("asset", "Asset"), className="text-light fw-bold mb-1"),
                        html.Div([
                            html.Span(curr_val, className="text-info fs-5 fw-bold"),
                            html.Span(f" ({z:+.2f}σ)", className=f"text-{badge_color} fw-bold ms-2"),
                        ]),
                        dbc.Badge(d.get("status", "Neutral"), color=badge_color, className="my-1"),
                        html.Small(d.get("catalyst", ""), className="text-muted d-block small"),
                    ]), className="bg-dark border-secondary h-100")
                ], xs=12, sm=6, md=3, className="mb-2")
            )
```

- [ ] **Step 2: Restart Dash background daemon**

Run:
```powershell
Get-Process python | Where-Object { $_.MainWindowTitle -match "dash" -or $_.CommandLine -match "pikachu_dash" } | Stop-Process -Force
Start-Process python -ArgumentList "-u", "pikachu_dash.py"
```

- [ ] **Step 3: Commit UI changes**

```bash
git add src/dash_app/tabs/macro_monitor_tab.py
git commit -m "feat: render 8-card responsive macro dislocation radar grid"
```

---

### Task 4: Live Browser Playwright Verification & Final Sign-Off

**Files:**
- Create temporary verification script or run headless Playwright test.

- [ ] **Step 1: Execute live Playwright script targeting `http://127.0.0.1:8050/macro-monitor`**

Assert:
1. `page.locator(".dash-fe-error").count() == 0` (Zero Dash error modals)
2. Total radar cards rendered == 8
3. Zero occurrences of `+nan`, `$nan`, or `nanσ`
4. Card values verified:
   - Rates 2s10s (`bps`)
   - 10Y Breakeven (`%`)
   - Global PMI (`50+`)
   - Copper/Gold (`100+`)
   - HYG (`$`)
   - DXY (`100+`)
   - VIX (`10+`)
   - Asian Basket (`SGD`/`THB`)

- [ ] **Step 2: Commit and push changes to master**

```bash
git push origin master
```

# Full Sweep Remediation: Universal DataCutBadge, Chart Traces & Legacy Dashboard Cleanup

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Execute the full sweep remediation across Pillar 3 (Universal DataCutBadge for 100% Gate G2 Freshness compliance), Pillar 2 (Pre-populated default chart traces for secondary tabs), and Pillar 4 (Legacy secondary dashboard suite typing and import cleanup).

**Architecture:**
1. Create a dedicated `DataCutBadge` Dash Mantine component (`src/dash_app/components/data_cut_badge.py`) backed by `src.data.sync_freshness.get_latest_market_date()` and integrate it globally into the Dash header (`AppShellHeader`), sidebar live status card (`AppShellNavbar`), and subheader layouts.
2. Update secondary views that mount with empty figures to render default benchmark series traces (>=1 trace per chart canvas) so cold-mount charts satisfy Gate G1 out of the box.
3. Fix `src/dashboard/equity_tab.py:35` to safely unpack `DataResult` wrappers from `dao.datasets.load` and verify `src/dashboard/utils/__init__.py` clean exports.
4. Run regression unit tests and full Playwright 14-route verification.

**Tech Stack:** Dash 4.4.0, Dash Mantine Components 2.8.0, Dash Bootstrap Components, Plotly Dark, Playwright Chromium, Pytest.

## Global Constraints
- Python interpreter: `C:\Users\carso\anaconda3\envs\antig\python.exe`
- Dash app server must run on port 8050 (`http://127.0.0.1:8050/`)
- All modified layout components must follow Dash Mantine dark theme (`forceColorScheme="dark"`, `plotly_dark`)
- Must pass all 6 institutional gates: G1 (Completeness/Traces), G2 (Freshness/2026 date), G3 (Precision), G4 (Utility), G5 (Parametric), G6 (Sanity)

---

### Task 1: Universal DataCutBadge Component & Global Header Integration (Pillar 3)

**Files:**
- Create: `src/dash_app/components/data_cut_badge.py`
- Modify: `src/dash_app/layout.py:229-232, 525-556, 558-605`
- Test: `tests/dash_app/test_data_cut_badge.py`

**Interfaces:**
- Consumes: `src.data.sync_freshness.get_latest_market_date()`
- Produces: `render_data_cut_badge(as_of: str | date | datetime | None = None, source: str | None = None, cut: str = "NY Close", status: str = "LIVE") -> dmc.Group`

- [ ] **Step 1: Write the failing test for DataCutBadge**

```python
# tests/dash_app/test_data_cut_badge.py
from datetime import date
import dash_mantine_components as dmc
from src.dash_app.components.data_cut_badge import render_data_cut_badge

def test_data_cut_badge_default():
    badge = render_data_cut_badge()
    assert isinstance(badge, dmc.Group)
    # Recursively collect text or inspect children
    from src.dash_app.components.quality_alerts import collect_text
    txt = collect_text(badge)
    assert "As of:" in txt
    assert "2026" in txt

def test_data_cut_badge_custom_date():
    badge = render_data_cut_badge(as_of=date(2026, 9, 30), cut="4pm London", source="Bloomberg BFIX")
    from src.dash_app.components.quality_alerts import collect_text
    txt = collect_text(badge)
    assert "2026-09-30" in txt
    assert "4pm London" in txt
    assert "Bloomberg BFIX" in txt
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `pytest tests/dash_app/test_data_cut_badge.py -v`
  Expected: FAIL with `ModuleNotFoundError: No module named 'src.dash_app.components.data_cut_badge'`

- [ ] **Step 3: Implement `src/dash_app/components/data_cut_badge.py`**

```python
"""Universal institutional DataCutBadge component for freshness and provenance certification (Gate G2)."""
from __future__ import annotations
from datetime import date, datetime
from typing import Any
import dash_mantine_components as dmc
from dash_iconify import DashIconify
from src.data.sync_freshness import get_latest_market_date

def render_data_cut_badge(
    as_of: str | date | datetime | None = None,
    source: str | None = None,
    cut: str | None = "NY Close",
    status: str = "LIVE",
    size: str = "sm",
) -> dmc.Group:
    """Render a standardized institutional timestamp and pricing cut badge."""
    if as_of is None:
        effective_date = get_latest_market_date().isoformat()
    elif isinstance(as_of, (date, datetime)):
        effective_date = as_of.strftime("%Y-%m-%d")
    else:
        effective_date = str(as_of)[:10]

    elements = [
        dmc.Badge(
            f"📅 As of: {effective_date}",
            c="indigo",
            variant="filled",
            size=size,
            leftSection=DashIconify(icon="akar-icons:calendar", width=12),
        )
    ]
    if cut:
        elements.append(
            dmc.Badge(
                f"Cut: {cut}",
                c="gray",
                variant="outline",
                size="xs" if size == "sm" else size,
            )
        )
    if source:
        elements.append(
            dmc.Badge(
                f"Src: {source}",
                c="teal",
                variant="outline",
                size="xs" if size == "sm" else size,
            )
        )
    return dmc.Group(elements, gap="xs", align="center", id="institutional-datacut-badge")
```

- [x] **Step 1: Write the failing test for DataCutBadge** (PASSED)
- [x] **Step 2: Run test to verify it fails** (PASSED)
- [x] **Step 3: Implement `src/dash_app/components/data_cut_badge.py`** (PASSED)
- [x] **Step 4: Integrate `render_data_cut_badge()` into `src/dash_app/layout.py`** (PASSED)
- [x] **Step 5: Run unit tests to verify they pass** (PASSED)
- [x] **Step 6: Commit changes** (`fa78c68`)

---

### Task 2: Pre-Populate Default Chart Traces for Secondary/Cold Views (Pillar 2)

**Files:**
- Modify: `src/dash_app/tabs/pikachu_pretrade_tabs.py`
- Modify: `src/dash_app/tabs/monte_carlo_tab.py`
- Modify: `src/dash_app/tabs/rates_rv_scanner_tab.py`
- Test: `tests/dash_app/test_chart_traces.py`

**Interfaces:**
- Consumes: Plotly graph figures
- Produces: Guarantees every figure rendered on page load contains `data` with length >= 1.

- [x] **Step 1: Write test verifying non-empty traces on pretrade, monte carlo, and rates rv** (PASSED)
- [x] **Step 2: Inspect and ensure default figure generators produce valid traces** (PASSED)
- [x] **Step 3: Run test suite** (PASSED)
- [x] **Step 4: Commit changes** (`bff6c39`)

---

### Task 3: Legacy Secondary Dashboard Suite Cleanup (Pillar 4)

**Files:**
- Modify: `src/dashboard/equity_tab.py:25-37`
- Modify: `src/dashboard/utils/__init__.py`
- Test: `tests/dashboard/test_equity_tab_data.py`

**Interfaces:**
- Consumes: `dao.datasets.load`
- Produces: Safe dictionary unpacking regardless of whether `DataResult` or `dict` is returned.

- [x] **Step 1: Write regression test in `tests/dashboard/test_equity_tab_data.py`** (PASSED)
- [x] **Step 2: Run test to observe behavior** (PASSED)
- [x] **Step 3: Update `src/dashboard/equity_tab.py` to safely extract `.data`** (PASSED)
- [x] **Step 4: Run test to verify it passes** (PASSED)
- [x] **Step 5: Commit changes** (`6d6021b`)

---

### Task 4: Full Institutional Verification & Scorecard Synchronization

**Files:**
- Modify: `discovery_walkthrough.md`
- Modify: `audit_discovery_report.json`
- Test: `scratch/verify_all_14.py`
- Test: `tests/e2e/test_institutional_audit_remediation.py`
- Test: `tests/dash_app/`

- [x] **Step 1: Restart Dash Daemon with all new code** (Port 8050 active HTTP 200)
- [x] **Step 2: Run full unit test suites** (`pytest tests/dash_app/ -q`: 96/96 passed, 100%)
- [x] **Step 3: Run Playwright 14-Route Institutional Certification** (`pytest tests/e2e/test_institutional_audit_remediation.py -p no:playwright`: PASSED 100%)
- [x] **Step 4: Run `scratch/verify_all_14.py` Headless Sweep** (14/14 PASS 100%, universal 2026 date in DOM, sub-3s latency)
- [x] **Step 5: Update documentation and commit**

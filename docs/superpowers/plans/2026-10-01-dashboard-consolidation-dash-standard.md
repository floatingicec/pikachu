# Dashboard Architecture Consolidation (Dash Standard) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Decommission the legacy Streamlit dashboard and standardize on Plotly Dash (`src/dash_app`) as the sole analytics dashboard platform, relocating quantitative calculation engines to `src/analytics/`, UI formatting to `src/dash_app/utils/`, and completely removing `src/dashboard/`.

**Architecture:** Three-tier platform architecture: (1) Domain Analytics Layer (`src/analytics/`) containing pure calculation/pricing engines and curve caching; (2) Presentation Layer (`src/dash_app/`) containing Dash tabs, layouts, components, and UI styling utilities; (3) CLI management layer (`pika.ps1`) managing the Dash Waitress WSGI daemon on port 8050.

**Tech Stack:** Python 3.12+, Plotly Dash, Dash Bootstrap Components, Waitress WSGI, Pandas, NumPy, SQLAlchemy, Pytest.

## Global Constraints
- **Zero Streamlit Dependency:** No active runtime module in `src/` may import `streamlit`.
- **Zero Code Duplication:** No duplicate tab views or calculation logic between UI and analytics.
- **Backwards Compatibility across Non-UI Packages:** Quantitative strategies (`src/strategies/`) and risk systems (`src/risk/`) must continue functioning with updated imports from `src/analytics/`.
- **All 56 Dash routes in `src/dash_app/router.py` must pass verification.**

---

### Task 1: Scaffold `src/analytics/` & Extract Shared Utility Functions

**Files:**
- Create: `src/analytics/__init__.py`
- Create: `src/analytics/curves/__init__.py`
- Create: `src/analytics/curves/tenor_utils.py`
- Modify: `src/core/agentic_workflow.py`
- Test: `tests/analytics/test_tenor_utils.py`

**Interfaces:**
- Produces: `_tenor_sort_key(tenor: str) -> float`, `_tenor_to_years(tenor: str) -> float` in `src/analytics/curves/tenor_utils.py`
- Produces: `ai_tool_catalog()`, `ai_committee_presets()` in `src/core/agentic_workflow.py`

- [ ] **Step 1: Write the unit test for `tenor_utils`**

```python
# tests/analytics/test_tenor_utils.py
import pytest
from src.analytics.curves.tenor_utils import _tenor_to_years, _tenor_sort_key


def test_tenor_to_years_standard():
    assert _tenor_to_years("1Y") == 1.0
    assert _tenor_to_years("6M") == 0.5
    assert _tenor_to_years("3M") == 0.25
    assert _tenor_to_years("2Y") == 2.0
    assert _tenor_to_years("10Y") == 10.0


def test_tenor_to_years_short_end():
    assert _tenor_to_years("O/N") == pytest.approx(1 / 365.0)
    assert _tenor_to_years("1W") == pytest.approx(7 / 365.0)


def test_tenor_sort_key():
    tenors = ["10Y", "1M", "3M", "1Y", "2Y", "O/N"]
    sorted_tenors = sorted(tenors, key=_tenor_sort_key)
    assert sorted_tenors == ["O/N", "1M", "3M", "1Y", "2Y", "10Y"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/analytics/test_tenor_utils.py -v`  
Expected: FAIL with `ModuleNotFoundError: No module named 'src.analytics'`

- [ ] **Step 3: Create `src/analytics/curves/tenor_utils.py` and `src/analytics/__init__.py`**

```python
# src/analytics/curves/tenor_utils.py
import re

__all__ = ["_tenor_sort_key", "_tenor_to_years"]


def _tenor_sort_key(tenor: str) -> float:
    """Sort tenor labels in true chronological order using absolute year fractions."""
    return _tenor_to_years(tenor)


def _tenor_to_years(tenor: str) -> float:
    """Convert tenor label to numerical years for proportional X-axis plotting."""
    tenor = tenor.strip().upper()
    if tenor in ['O/N', 'ON', 'O/NIGHT']:
        return 1 / 365.0
    if tenor in ['T/N', 'TN']:
        return 2 / 365.0
    if tenor in ['S/N', 'SN']:
        return 3 / 365.0
    if tenor in ['1W', 'SW']:
        return 7 / 365.0

    match = re.match(r'^(\d+)\s*([A-Z]+)$', tenor)
    if match:
        val = float(match.group(1))
        unit = match.group(2)
        if unit in ['D', 'DAY', 'DAYS']:
            return val / 365.0
        if unit in ['W', 'WK', 'WEEKS']:
            return (val * 7) / 365.0
        if unit in ['M', 'MO', 'MTH', 'MONTHS']:
            return val / 12.0
        if unit in ['Y', 'YR', 'YEARS']:
            return val

    try:
        return float(tenor)
    except ValueError:
        return 999.0
```

Also ensure `src/analytics/__init__.py` and `src/analytics/curves/__init__.py` exist.

- [ ] **Step 4: Extract `ai_tool_catalog` and `ai_committee_presets` to `src/core/agentic_workflow.py`**

Add `ai_tool_catalog()` and `ai_committee_presets()` functions to `src/core/agentic_workflow.py` so they are decoupled from the UI.

- [ ] **Step 5: Run tests and commit**

Run: `pytest tests/analytics/test_tenor_utils.py -v`  
Expected: PASS  
Commit:
```bash
git add src/analytics/ tests/analytics/ src/core/agentic_workflow.py
git commit -m "feat(analytics): scaffold analytics package and extract tenor/agentic helpers"
```

---

### Task 2: Migrate Computational Engines & Analytics Modules to `src/analytics/`

**Files:**
- Move directory: `src/dashboard/engines/` -> `src/analytics/engines/`
- Move files:
  - `src/dashboard/curve_cache_manager.py` -> `src/analytics/curves/curve_cache_manager.py`
  - `src/dashboard/curve_hub_*_adapter.py` -> `src/analytics/curves/`
  - `src/dashboard/curve_hub_models.py` -> `src/analytics/curves/`
  - `src/dashboard/dao_views.py` -> `src/analytics/dao_views.py`
  - `src/dashboard/fxvol_correlation.py` -> `src/analytics/fxvol_correlation.py`
  - `src/dashboard/fxvol_helpers.py` -> `src/analytics/fxvol_helpers.py`
  - `src/dashboard/macro_configs.py` -> `src/analytics/macro_configs.py`
- Modify: `src/analytics/engines/trade_idea_funnel_engine.py` (replace import of `load_latest_carry` with direct DAO call `dao.datasets.load("analytics.fx_carry.latest").require_usable()`)
- Test: `tests/analytics/test_engines_import.py`

- [ ] **Step 1: Write test importing core engines from `src.analytics`**

```python
# tests/analytics/test_engines_import.py
def test_import_core_analytics_engines():
    from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
    from src.analytics.engines.bond_pricing_engine import BondPricingEngine
    from src.analytics.engines.cfets_engine import CFETSEngine
    from src.analytics.engines.relative_value_engine import RelativeValueEngine
    from src.analytics.curves.curve_cache_manager import load_registry
    from src.analytics.dao_views import close_history

    assert TradeIdeaFunnelEngine is not None
    assert BondPricingEngine is not None
    assert CFETSEngine is not None
    assert RelativeValueEngine is not None
    assert callable(load_registry)
    assert callable(close_history)
```

- [ ] **Step 2: Relocate engine and curve files to `src/analytics/`**

Move all 26 engines and associated calculation helpers into `src/analytics/engines/` and `src/analytics/curves/`.  
Update internal cross-references within `src/analytics/engines/` (e.g. from `from src.dashboard.dao_views` to `from src.analytics.dao_views`, and `from src.dashboard.curve_cache_manager` to `from src.analytics.curves.curve_cache_manager`).

- [ ] **Step 3: Update `trade_idea_funnel_engine.py` carry loader**

In `src/analytics/engines/trade_idea_funnel_engine.py`, replace:
```python
from src.dashboard.trade_scanner_tab import load_latest_carry
```
with direct DAO dataset query:
```python
def load_latest_carry():
    from src.data import dao
    return dao.datasets.load("analytics.fx_carry.latest").require_usable()
```

- [ ] **Step 4: Run test to verify passes**

Run: `pytest tests/analytics/test_engines_import.py -v`  
Expected: PASS  

- [ ] **Step 5: Commit**

```bash
git add src/analytics/ tests/analytics/
git commit -m "refactor(analytics): migrate calculation engines and curve managers to src/analytics"
```

---

### Task 3: Migrate Presentation Utilities & Components to `src/dash_app/`

**Files:**
- Create: `src/dash_app/utils/__init__.py`
- Relocate: `src/dashboard/utils/*` -> `src/dash_app/utils/`
- Relocate: `src/dashboard/theme_manager.py` -> `src/dash_app/utils/theme_manager.py`
- Relocate: `src/dashboard/widgets/regime_badge.py` -> `src/dash_app/components/regime_badge.py`
- Relocate: `src/dashboard/curve_hub_renderers.py` -> `src/dash_app/components/curve_hub_renderers.py`
- Test: `tests/dash_app/test_utils_import.py`

- [ ] **Step 1: Write test verifying `src.dash_app.utils` imports**

```python
# tests/dash_app/test_utils_import.py
import pandas as pd
from src.dash_app.utils import apply_plotly_theme, sanitize_display_df
from src.dash_app.components.regime_badge import render_regime_badge


def test_utils_functions():
    df = pd.DataFrame([{"a": 1, "b": 2}])
    clean = sanitize_display_df(df)
    assert not clean.empty
    assert callable(apply_plotly_theme)
    assert callable(render_regime_badge)
```

- [ ] **Step 2: Move utils and components into `src/dash_app/`**

Copy `src/dashboard/utils/` to `src/dash_app/utils/`, and move `regime_badge.py` and `curve_hub_renderers.py` to `src/dash_app/components/`.  
Ensure `sanitize_display_df` and `apply_plotly_theme` are exported cleanly from `src/dash_app/utils/__init__.py`.

- [ ] **Step 3: Run test to verify passes**

Run: `pytest tests/dash_app/test_utils_import.py -v`  
Expected: PASS  

- [ ] **Step 4: Commit**

```bash
git add src/dash_app/utils/ src/dash_app/components/ tests/dash_app/test_utils_import.py
git commit -m "feat(dash): relocate presentation utilities and visual components into src/dash_app"
```

---

### Task 4: Rewrite Imports Across `src/dash_app/tabs/`, `src/strategies/`, `src/risk/`, and `src/data/`

**Files:**
- Modify: All files in `src/dash_app/tabs/*.py` referencing `src.dashboard`
- Modify: `src/strategies/implementations/kronos_signal.py`
- Modify: `src/risk/fx_analytics_engine.py`, `src/risk/rates_rv_engine.py`
- Modify: `src/data/etf_flows.py`
- Test: `tests/dash_app/test_all_routes.py`

- [ ] **Step 1: Rewrite all import statements across `src/dash_app/tabs/`**

Run an automated replacement across `src/dash_app/tabs/*.py`:
- `from src.dashboard.engines` -> `from src.analytics.engines`
- `from src.dashboard.curve_cache_manager` -> `from src.analytics.curves.curve_cache_manager`
- `from src.dashboard.dao_views` -> `from src.analytics.dao_views`
- `from src.dashboard.fxvol_correlation` -> `from src.analytics.fxvol_correlation`
- `from src.dashboard.utils` -> `from src.dash_app.utils`
- `from src.dashboard.widgets.regime_badge` -> `from src.dash_app.components.regime_badge`
- `from src.dashboard.curve_browser_tab import _tenor_sort_key, _tenor_to_years` -> `from src.analytics.curves.tenor_utils import _tenor_sort_key, _tenor_to_years`
- `from src.dashboard.ai_command_center_tab import (...)` -> `from src.core.agentic_workflow import (...)`

- [ ] **Step 2: Rewrite non-UI imports in `src/strategies/`, `src/risk/`, `src/data/`**

- `src/strategies/implementations/kronos_signal.py`: `from src.analytics.engines.kronos_engine import KronosEngine`
- `src/risk/rates_rv_engine.py`: `from src.analytics.curves.curve_cache_manager import get_curve_history`, `from src.analytics.engines.rates_rv_engine import ...`
- `src/risk/fx_analytics_engine.py`: `from src.analytics.fxvol_correlation import compute_implied_correlation`
- `src/data/etf_flows.py`: `from src.dash_app.utils import get_engine`

- [ ] **Step 3: Run full Dash route test suite**

Run: `pytest tests/dash_app/test_all_routes.py -q`  
Expected: **All 56 routes pass 100%.**

- [ ] **Step 4: Commit**

```bash
git add src/dash_app/ src/strategies/ src/risk/ src/data/
git commit -m "refactor: update all imports to src.analytics and src.dash_app.utils"
```

---

### Task 5: Simplify `pika.ps1` CLI to Plotly Dash Standard

**Files:**
- Modify: `pika.ps1`
- Test: Manual CLI commands (`pika status`, `pika --help`, `pika streamlit`)

- [ ] **Step 1: Update `pika.ps1` to remove Streamlit runner and port 8503**

- Set Dash as the sole managed service.
- If `pika streamlit` or `pika both` is passed, display:
  `[RETIRED] Streamlit has been decommissioned in favor of Plotly Dash. Unified dashboard is active on http://localhost:8050.`
- Remove Streamlit process tracking and log paths.

- [ ] **Step 2: Test `pika.ps1` behavior**

Run: `powershell -File .\pika.ps1 status`  
Expected: Shows Dash UI status on port 8050.  
Run: `powershell -File .\pika.ps1 streamlit`  
Expected: Outputs retirement notice cleanly.

- [ ] **Step 3: Commit**

```bash
git add pika.ps1
git commit -m "refactor(cli): simplify pika.ps1 to standard Plotly Dash service"
```

---

### Task 6: Decommission `src/dashboard/` & Final Verification

**Files:**
- Delete: `launch_dashboard.py`
- Delete: `run_streamlit.py`
- Delete directory: `src/dashboard/` (entire legacy folder)
- Test: Static verification (`Select-String`) and all test suites

- [ ] **Step 1: Delete legacy Streamlit files and folder**

Remove `launch_dashboard.py`, `run_streamlit.py`, and the entire `src/dashboard/` directory.

- [ ] **Step 2: Verify zero lingering references in `src/` and `tests/`**

Run:
```powershell
Get-ChildItem -Recurse -Filter "*.py" src, tests | Select-String "from src.dashboard|import src.dashboard"
```
Expected: **Zero matches.**

- [ ] **Step 3: Run comprehensive test suites**

Run:
```bash
pytest tests/dash_app/test_all_routes.py -v
pytest tests/analytics/ -v
pytest tests/data/dao/test_admin.py -v
```
Expected: 100% pass across all suites.

- [ ] **Step 4: Restart Dash server and verify live UI**

Run: `powershell -File .\pika.ps1 restart dash`  
Verify: `python -c "import urllib.request; assert urllib.request.urlopen('http://localhost:8050/database').status == 200; print('Dash live!')"`

- [ ] **Step 5: Final Commit**

```bash
git add -A
git commit -m "chore: remove decommissioned src/dashboard and legacy Streamlit entry points"
```

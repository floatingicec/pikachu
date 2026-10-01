# Task 4 Brief: Rewrite Imports Across Platform

## Objective
Rewrite all remaining references to `src.dashboard` in `src/dash_app/tabs/*.py`, `src/strategies/`, `src/risk/`, and `src/data/` to point to their new canonical locations in `src.analytics` and `src.dash_app.utils`. Verify that all 56 Plotly Dash routes continue to render with 100% test pass.

## Global Constraints
- **Zero Streamlit Imports in Runtime Modules**: No active Dash tabs or non-UI domain modules may import Streamlit.
- **Zero Broken Routes**: Every single route in `src/dash_app/router.py` must render with HTTP 200 / valid component tree.
- **Complete Elimination in Target Directories**: After Task 4, there must be 0 references to `src.dashboard` in `src/dash_app/tabs/`, `src/strategies/`, `src/risk/`, and `src/data/`.

## Import Rewriting Rules

1. **In `src/dash_app/tabs/*.py`:**
   - `from src.dashboard.engines` -> `from src.analytics.engines`
   - `from src.dashboard.curve_cache_manager` -> `from src.analytics.curves.curve_cache_manager`
   - `from src.dashboard.dao_views` -> `from src.analytics.dao_views`
   - `from src.dashboard.fxvol_correlation` -> `from src.analytics.fxvol_correlation`
   - `from src.dashboard.curve_browser_tab import _tenor_sort_key, _tenor_to_years` -> `from src.analytics.curves.tenor_utils import _tenor_sort_key, _tenor_to_years`
   - `from src.dashboard.ai_command_center_tab import (...)` -> `from src.core.agentic_workflow import (...)`
   - `from src.dashboard.utils` -> `from src.dash_app.utils`
   - `from src.dashboard.widgets.regime_badge` -> `from src.dash_app.components.regime_badge`
   - `from src.dashboard.curve_hub_renderers` -> `from src.dash_app.components.curve_hub_renderers`

2. **In non-UI modules:**
   - `src/strategies/implementations/kronos_signal.py`:
     - Replace: `from src.dashboard.engines.kronos_engine import KronosEngine`
     - With: `from src.analytics.engines.kronos_engine import KronosEngine`
   - `src/risk/fx_analytics_engine.py`:
     - Replace: `from src.dashboard.fxvol_correlation import compute_implied_correlation`
     - With: `from src.analytics.fxvol_correlation import compute_implied_correlation`
   - `src/risk/rates_rv_engine.py`:
     - Replace: `from src.dashboard.curve_cache_manager import get_curve_history`
     - With: `from src.analytics.curves.curve_cache_manager import get_curve_history`
     - Replace: `from src.dashboard.engines.rates_rv_engine import ...`
     - With: `from src.analytics.engines.rates_rv_engine import ...`
   - `src/data/etf_flows.py`:
     - Replace: `from src.dashboard.utils import get_engine`
     - With: `from src.dash_app.utils import get_engine`

## Verification
- Run full route test suite:
  `pytest tests/dash_app/test_all_routes.py -q`
  Expect: **All 56 routes pass 100%**.
- Verify 0 references in target directories:
  `Get-ChildItem -Path "src/dash_app/tabs", "src/strategies", "src/risk", "src/data" -Recurse -Filter "*.py" | Select-String -Pattern "src\.dashboard"`
  Expect: **0 matches**.
- Commit: `refactor: update all imports to src.analytics and src.dash_app.utils`

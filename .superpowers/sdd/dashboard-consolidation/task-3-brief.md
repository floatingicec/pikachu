# Task 3 Brief: Migrate Presentation Utilities & Components to `src/dash_app/`

## Objective
Migrate all UI presentation utilities and visual widgets from `src/dashboard/` into `src/dash_app/`, establishing a pure Plotly Dash presentation tier completely decoupled from Streamlit.

## Global Constraints
- **Zero Streamlit Dependency**: No file in `src/dash_app/utils/` or `src/dash_app/components/` may import `streamlit`.
- **Zero References to `src.dashboard`**: All internal imports within `src/dash_app/utils/` and `src/dash_app/components/` must reference `src.analytics.*` or `src.dash_app.*`.
- **Clean Interface**: `apply_plotly_theme`, `sanitize_display_df`, `sanitize_metric_value`, and `get_engine` must be cleanly exported from `src.dash_app.utils`.

## Required Actions

1. **Write failing unit test `tests/dash_app/test_utils_import.py`:**
   ```python
   from pathlib import Path
   import pandas as pd
   from src.dash_app.utils import apply_plotly_theme, sanitize_display_df, sanitize_metric_value, get_engine
   from src.dash_app.utils.theme_manager import THEMES, get_theme_names, build_theme_css
   from src.dash_app.components.regime_badge import render_regime_badge
   from src.dash_app.components.curve_hub_renderers import build_snapshot_chart, normalized_snapshot_meta

   def test_utils_functions():
       df = pd.DataFrame([{"a": 1.23456, "b": None}])
       clean = sanitize_display_df(df, decimal_places=2)
       assert not clean.empty
       assert callable(apply_plotly_theme)
       assert callable(get_engine)
       assert sanitize_metric_value(12.345, is_bps=True) == "+12.35 bp"
       assert callable(render_regime_badge)
       assert callable(build_snapshot_chart)

   def test_theme_manager():
       assert "Pikachu Dark" in THEMES
       assert len(get_theme_names()) >= 4
       css = build_theme_css("Pikachu Dark")
       assert "<style>" in css

   def test_zero_streamlit_in_dash_utils_and_components():
       for folder in ["utils", "components"]:
           target_dir = Path(__file__).resolve().parents[2] / "src" / "dash_app" / folder
           for py_file in target_dir.rglob("*.py"):
               content = py_file.read_text(encoding="utf-8", errors="ignore")
               for line_no, line in enumerate(content.splitlines(), start=1):
                   assert "import streamlit" not in line and "from streamlit" not in line, (
                       f"{py_file.name}:{line_no} contains streamlit: {line.strip()}"
                   )
   ```

2. **Create `src/dash_app/utils/` package:**
   - Create `src/dash_app/utils/cache.py` using standard Python `functools.lru_cache` (no `streamlit` imports).
   - Create `src/dash_app/utils/__init__.py` copying functionality from `src/dashboard/utils/__init__.py`:
     - Decouple all database fetching, table browsing, formatting, and theme helpers.
     - Decouple variable workshop helpers: point to `from src.analytics.engines.variable_workshop_engine import VariableWorkshopEngine`.
     - Remove `MockStreamlit` and all `import streamlit` statements.
     - Replace `@st.cache_data` with `@lru_cache`.
   - Relocate `src/dashboard/theme_manager.py` -> `src/dash_app/utils/theme_manager.py`.

3. **Migrate visual components to `src/dash_app/components/`:**
   - Create `src/dash_app/components/regime_badge.py`:
     - Adapt `render_regime_badge()` to return Dash `html.Div` (using `dash.html`) with inline styling matching dark terminal theme, or `None` if data is empty.
     - Use `functools.lru_cache` instead of `@st.cache_data`.
   - Create `src/dash_app/components/curve_hub_renderers.py`:
     - Provide `build_snapshot_chart(snapshot: HubSnapshot) -> go.Figure`, `normalized_snapshot_meta`, `build_snapshot_frame`, and optional Dash component renderers.
     - Point import `from src.analytics.curves.curve_hub_models import HubSnapshot, build_snapshot_frame`.
     - Zero `streamlit` imports.

4. **Verify and Commit:**
   - Run: `pytest tests/dash_app/test_utils_import.py -v` (expect 100% pass).
   - Verify existing Dash test suite passes: `pytest tests/dash_app/test_restart_modal.py -v`.
   - Commit: `feat(dash): relocate presentation utilities and visual components into src/dash_app`.

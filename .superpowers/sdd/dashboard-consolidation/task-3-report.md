# Task 3 Report: Migrate Presentation Utilities & Components to `src/dash_app/`

## Executive Summary
In Task 3, presentation utilities and visual components were decoupled from Streamlit and migrated into `src/dash_app/utils/` and `src/dash_app/components/`. All dependencies on `streamlit` and `src.dashboard` have been eliminated from the new modules, establishing a pure Dash presentation tier.

## Deliverables & Modules

1. **`tests/dash_app/test_utils_import.py`**
   - Tests `apply_plotly_theme`, `sanitize_display_df`, `sanitize_metric_value`, and `get_engine`.
   - Tests theme dictionary integrity, count, and CSS generation for `THEMES`.
   - Validates that zero files across `src/dash_app/utils/` and `src/dash_app/components/` contain `import streamlit` or `from streamlit`.

2. **`src/dash_app/utils/cache.py`**
   - Pure Python in-memory cache and `@functools.lru_cache` decorators (`cached_data`, `cached_resource`, `CacheManager`).
   - Zero Streamlit imports.

3. **`src/dash_app/utils/theme_manager.py`**
   - Relocated theme definitions (`Pikachu Dark`, `Bloomberg`, `Onyx`, `Dawn`) and CSS generation helpers.
   - Cleaned of any Streamlit references.

4. **`src/dash_app/utils/__init__.py`**
   - Decoupled database fetching (`get_engine`, `get_databases`, `get_tables`, `get_table_data`, `load_data_from_db`).
   - Replaced Streamlit caching decorators with `@functools.lru_cache`.
   - Decoupled formatting helpers (`sanitize_metric_value`, `sanitize_display_df`).
   - Applied Plotly dark theme styling (`apply_plotly_theme`).
   - Decoupled Variable Workshop helpers to import from `src.analytics.engines.variable_workshop_engine`.
   - Economic calendar annotations (`add_event_labels`) retained without Streamlit dependencies.

5. **`src/dash_app/components/regime_badge.py`**
   - Pure Dash implementation returning a Dash `html.Div` styled with dark terminal theme badge, or `None` if data is empty.
   - Uses `functools.lru_cache` instead of `@st.cache_data`.

6. **`src/dash_app/components/curve_hub_renderers.py`**
   - Imports `HubSnapshot, build_snapshot_frame` directly from `src.analytics.curves.curve_hub_models`.
   - Provides `build_snapshot_chart`, `render_snapshot_chart`, `render_snapshot_meta`, `render_snapshot_table`, and `normalized_snapshot_meta`.
   - Uses Dash/Plotly primitives (`go.Figure`, `dcc.Graph`, `html.Div`, `dash_table.DataTable`) with zero Streamlit imports.

## Verification
- **TDD Test Suite:** `tests/dash_app/test_utils_import.py`
  - Result: 3 passed in 2.89s (100% pass)
- **Regression Test Suite:** `tests/dash_app/test_restart_modal.py`
  - Result: 5 passed in 18.66s (100% pass)
- **Zero Streamlit Assertion:** Verified across all `.py` files in `src/dash_app/utils/` and `src/dash_app/components/`.

## Commit
- Commit Hash: `2eedd2a`
- Message: `feat(dash): relocate presentation utilities and visual components into src/dash_app`

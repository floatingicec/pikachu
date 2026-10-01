# Task 2 Report: Migrate Computational Engines & Analytics Modules to `src/analytics/`

**Status:** Completed & Remediated  
**Branch:** `refactor/dashboard-consolidation-dash-standard`  
**Initial Commit:** `f6441fa` (`feat(analytics): populate src/analytics with engines, curves, dao_views and correlation helpers`)  
**Remediation Commit:** `c1b6f6d` (`fix(analytics): purge all streamlit dependencies, ui renderers, and decorators from src/analytics`)  

---

## 1. Summary of Changes

1. **Unit & Architecture Tests Added:**
   - Created `tests/analytics/test_engines_import.py` verifying:
     - Core analytics engine imports: `TradeIdeaFunnelEngine`, `BondPricingEngine`, `CFETSEngine`, `RelativeValueEngine`, `load_registry`, `close_history`.
     - Curves & helpers imports: `CommodityCurveHubAdapter`, `FxForwardsCurveHubAdapter`, `RatesCurveHubAdapter`, `HubRecord`, `HubSnapshot`, `compute_corr_matrix`, `MacroConfigs`.
     - Architecture Boundary Assertion (`test_zero_src_dashboard_imports_in_analytics`): recursively scans every `.py` file under `src/analytics/` to enforce zero occurrences of `src.dashboard`.
     - Zero Streamlit Assertion (`test_zero_streamlit_imports_in_analytics`): AST and text scan enforcing zero imports of `streamlit` in `src/analytics/`.

2. **Engine Migration (`src/analytics/engines/`):**
   - Populated all 30 quantitative engine modules from `src/dashboard/engines/` into `src/analytics/engines/`:
     - `base_ql_engine.py`, `bond_pricing_engine.py`, `cfets_engine.py`, `chronos_bolt_engine.py`, `curve_browser_engine.py`, `data_analysis_engine.py`, `demark_engine.py`, `equity_engine.py`, `fx_carry_engine.py`, `fx_points_engine.py`, `fx_scanner_engine.py`, `fxvol_engine.py`, `idea_engine.py`, `kronos_engine.py`, `macro_monitor_engine.py`, `macro_surprise_engine.py`, `momentum_crossover_engine.py`, `option_pricing_engine.py`, `pdf_to_markdown_engine.py`, `portfolio_engine.py`, `quantlib_dash_engine.py`, `rates_curve_engine.py`, `rates_forward_rv_engine.py`, `rates_rv_engine.py`, `rates_rv_scanner_engine.py`, `relative_value_engine.py`, `roll_monitor_engine.py`, `trade_expression_engine.py`, `trade_idea_funnel_engine.py`, `variable_workshop_engine.py`.
   - Updated `src/analytics/engines/__init__.py` engine registry dictionary mapping to fully qualified names under `src.analytics.engines.*`.
   - Cleaned up docstrings in `fxvol_engine.py` and `fx_points_engine.py` removing legacy frontend mentions.

3. **Curves & Adapters Migration (`src/analytics/curves/`):**
   - Migrated curve cache management and pure data adapter modules:
     - `curve_cache_manager.py`: Removed all `streamlit` imports; decoupled `refresh_curve_keys` and `purge_curve_cache` from Streamlit session state.
     - `curve_hub_commodity_adapter.py`: Stripped UI rendering methods (`render_view`, `render_refresh`) and removed Streamlit dependency.
     - `curve_hub_fx_forwards_adapter.py`: Stripped UI rendering methods (`render_view`, `render_refresh`) and removed Streamlit dependency.
     - `curve_hub_rates_adapter.py`: Stripped UI rendering methods (`render_view`, `render_members`, `render_refresh`, `render_status`, `_render_missing_bloomberg_fetch`, `_render_meta_strip`) and removed Streamlit/Plotly dependencies.
     - `curve_hub_models.py`: Immutable domain dataclasses.
     - Removed `curve_hub_renderers.py` from `src/analytics/` (deferred to presentation layer in Task 3).

4. **Analytics Modules Migration (`src/analytics/`):**
   - `dao_views.py`: removed Streamlit caching dependency (`src.dashboard.utils.cache`) using standard `functools.lru_cache`.
   - `fxvol_correlation.py`: removed `@st.cache_data` and Streamlit imports.
   - Removed `fxvol_helpers.py` from `src/analytics/` (Streamlit widget helper).
   - `macro_configs.py`: migrated macro view JSON storage configs.

5. **Trade Idea Funnel Decoupling:**
   - Modified `src/analytics/engines/trade_idea_funnel_engine.py`: replaced import of `load_latest_carry` from `src.dashboard.trade_scanner_tab` with direct DAO call `dao.datasets.load("analytics.fx_carry.latest").require_usable()`.

---

## 2. Test & Verification Results

- **Unit Tests:**
  ```bash
  pytest tests/analytics/ -v
  ```
  Result:
  - `tests/analytics/test_engines_import.py::test_import_core_analytics_engines` PASSED
  - `tests/analytics/test_engines_import.py::test_import_curves_and_analytics_helpers` PASSED
  - `tests/analytics/test_engines_import.py::test_zero_src_dashboard_imports_in_analytics` PASSED
  - `tests/analytics/test_engines_import.py::test_zero_streamlit_imports_in_analytics` PASSED
  - `tests/analytics/test_tenor_utils.py::test_tenor_to_years_standard` PASSED
  - `tests/analytics/test_tenor_utils.py::test_tenor_to_years_short_end` PASSED
  - `tests/analytics/test_tenor_utils.py::test_tenor_sort_key` PASSED
  - **7 passed in 4.33s**

- **Comprehensive Import Verification:**
  - All 30 engine files in `src/analytics/engines/*.py`: OK.
  - All curve modules in `src/analytics/curves/*.py`: OK.
  - All analytical modules in `src/analytics/*.py`: OK.

- **Architectural Boundary Checks:**
  - Grep across `src/analytics/`: **0 references** to `src.dashboard`.
  - Grep across `src/analytics/`: **0 references** to `streamlit`.

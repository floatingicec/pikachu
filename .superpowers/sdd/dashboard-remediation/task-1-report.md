# Task 1 Report: DAO Diagnostic & Macro Data Integration

## Objective
Remediate `src/dash_app/tabs/macro_surprise_tab.py` to use `src.data.dao` for fetching macro inputs, specifically `dao.macro.taylor.inputs.latest_all()`, add guard clauses for null/empty returns, and handle unavailable data with a clear `DataWarning` status instead of rendering broken charts.

## Changes Implemented

1. **Extended DAO Facade (`src/data/access/facade.py`):**
   - Added `_MacroNamespace`, `_TaylorNamespace`, and `_TaylorInputsNamespace` to `UnifiedDAO`.
   - Exposed `dao.macro.taylor.inputs.latest_all(region=...)` and `dao.macro.taylor.inputs.history(country_code=..., start_date=...)` backed by governed canonical dataset queries (`macro.taylor.inputs.latest_all` and `macro.taylor.inputs.history`).
   - Maintained full compatibility with existing DAO architecture and lazy component resolution.

2. **Updated Macro Surprise Tab (`src/dash_app/tabs/macro_surprise_tab.py`):**
   - Integrated `fetch_macro_surprise_inputs()` utilizing `dao.macro.taylor.inputs.latest_all()`.
   - Replaced hardcoded/synthetic fallback mock DataFrames with strict guard clauses and DataWarning checks.
   - Used `render_quality_alerts()` and custom alert indicators to notify the user if data is degraded or unavailable.
   - If macro input data or composite results are unavailable/null/empty, rendered a clean `_empty_details_fig()` message and descriptive alerts instead of broken visualizations.
   - Added comprehensive type hints across all callback and helper functions.

3. **Added Unit & Regression Tests (`tests/dash_app/test_macro_surprise_tab.py`):**
   - Verified `dao.macro.taylor.inputs.latest_all` existence, namespace structure, and return types.
   - Verified callback behavior on `DataStatus.UNAVAILABLE` with `DataWarning`, confirming error alerts and clean fallback figures are rendered without crashing.
   - Verified callback behavior on empty DataFrames.
   - Verified callback behavior with valid data.

## Verification
- Ran `pytest tests/dash_app/test_macro_surprise_tab.py` -> 4 passed.
- Ran `pytest tests/risk/test_macro_surprise_data_access.py` -> 3 passed.
- Ran `pytest tests/data/dao/test_dataset_repository.py -k taylor` -> 2 passed.
- Zero raw SQL executed directly from the Dash UI layer.

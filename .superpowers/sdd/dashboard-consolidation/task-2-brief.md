# Task 2 Brief: Migrate Computational Engines & Analytics Modules to `src/analytics/`

## Objective
Populate `src/analytics/engines/` and `src/analytics/curves/` with all 26 quantitative engines, curve cache managers, curve adapters, DAO query views, and correlation helpers. Ensure all internal cross-references within `src/analytics/` point to `src.analytics.*`, and verify clean importability with tests.

## Files to Touch
- Create / Populate: `src/analytics/engines/` (all 26 engine files from `src/dashboard/engines/`)
- Create / Populate: `src/analytics/curves/`
  - `src/analytics/curves/curve_cache_manager.py` (from `src/dashboard/curve_cache_manager.py`)
  - `src/analytics/curves/curve_hub_*_adapter.py` (rates, commodity, fx_forwards)
  - `src/analytics/curves/curve_hub_models.py`
- Create / Populate in `src/analytics/`:
  - `src/analytics/dao_views.py` (from `src/dashboard/dao_views.py`)
  - `src/analytics/fxvol_correlation.py` (from `src/dashboard/fxvol_correlation.py`)
  - `src/analytics/fxvol_helpers.py` (from `src/dashboard/fxvol_helpers.py`)
  - `src/analytics/macro_configs.py` (from `src/dashboard/macro_configs.py`)
- Modify: `src/analytics/engines/trade_idea_funnel_engine.py` (replace import of `load_latest_carry` with direct DAO query)
- Test: `tests/analytics/test_engines_import.py`

## Migration Instructions
1. Write the test `tests/analytics/test_engines_import.py`:
```python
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

2. Copy all files from `src/dashboard/engines/*.py` to `src/analytics/engines/`. (Ensure `src/analytics/engines/__init__.py` exists).
3. Copy curve cache manager and adapters from `src/dashboard/` to `src/analytics/curves/`:
   - `curve_cache_manager.py`
   - `curve_hub_commodity_adapter.py`
   - `curve_hub_fx_forwards_adapter.py`
   - `curve_hub_rates_adapter.py`
   - `curve_hub_models.py`
4. Copy analytical modules to `src/analytics/`:
   - `dao_views.py`
   - `fxvol_correlation.py`
   - `fxvol_helpers.py`
   - `macro_configs.py`
5. In all files inside `src/analytics/engines/` and `src/analytics/curves/`, update internal import paths:
   - `from src.dashboard.engines` -> `from src.analytics.engines`
   - `from src.dashboard.dao_views` -> `from src.analytics.dao_views`
   - `from src.dashboard.curve_cache_manager` -> `from src.analytics.curves.curve_cache_manager`
   - `from src.dashboard.curve_browser_tab import _tenor_sort_key, _tenor_to_years` -> `from src.analytics.curves.tenor_utils import _tenor_sort_key, _tenor_to_years`
6. In `src/analytics/engines/trade_idea_funnel_engine.py`:
   Replace:
   ```python
   from src.dashboard.trade_scanner_tab import load_latest_carry
   ```
   with:
   ```python
   def load_latest_carry():
       from src.data import dao
       return dao.datasets.load("analytics.fx_carry.latest").require_usable()
   ```
7. Verify zero references to `src.dashboard` exist within any file under `src/analytics/`.
8. Run `pytest tests/analytics/ -v` to ensure all tests pass.
9. Commit:
   ```bash
   git add src/analytics/ tests/analytics/
   git commit -m "feat(analytics): populate src/analytics with engines, curves, dao_views and correlation helpers"
   ```
10. Write report to `.superpowers/sdd/dashboard-consolidation/task-2-report.md`.

# Task 4 Report: Rewrite Imports Across Platform

## Summary
Updated imports across all 30 Plotly Dash tabs (`src/dash_app/tabs/*.py`), quantitative models (`src/strategies/`), risk engines (`src/risk/`), backtesters (`src/backtest/`), and core data access modules to consume engines from `src.analytics.*`, presentation utilities from `src.dash_app.utils.*`, and visual components from `src.dash_app.components.*`.

Zero references to `src.dashboard` remain in `src/` outside of the decommission target `src/dashboard/`.

## Key Changes
1. **Plotly Dash Tabs (`src/dash_app/tabs/`)**:
   - `cfets_tab.py`, `commodity_tab.py`, `cta_analysis_tab.py`, `curve_browser_tab.py`, `curve_hub_tab.py`, `demark_tab.py`, `equity_tab.py`, `fx_carry_tab.py`, `fxvol_tab.py`, `korea_flows_tab.py`, `kronos_tab.py`, `macro_monitor_tab.py`, `monte_carlo_tab.py`, `portfolio_tab.py`, `quantamental_tab.py`, `quantlib_tab.py`, `rates_rv_scanner_tab.py`, `rates_tab.py`, `scenario_tab.py`, `seasonality_tab.py`, `signal_radar_tab.py`, `trade_expression_tab.py`, `trade_idea_funnel_tab.py`, `trade_scanner_tab.py`, `trade_scoring_tab.py`, `variable_workshop_tab.py`, `vision_quant_tab.py`, `vol_lab_tab.py`, `xva_tab.py`, `ai_command_center_tab.py`, `cross_asset_tab.py`:
     - Rewrote engine imports: `from src.dashboard.engines.*` -> `from src.analytics.engines.*`
     - Rewrote curve imports: `from src.dashboard.curve_*` -> `from src.analytics.curves.*`
     - Rewrote presentation utils: `from src.dashboard.utils` -> `from src.dash_app.utils`
     - Rewrote visual widgets: `from src.dashboard.widgets.regime_badge` -> `from src.dash_app.components.regime_badge`
     - Rewrote curve hub renderers: `from src.dashboard.curve_hub_renderers` -> `from src.dash_app.components.curve_hub_renderers`
     - Rewrote workflow schemas: `from src.dashboard.agentic_workflow` -> `from src.core.agentic_workflow`
2. **Quantitative & Risk Libraries**:
   - `src/strategies/implementations/kronos_signal.py`: updated engine imports to `src.analytics.engines`
   - `src/risk/fx_analytics_engine.py`: updated correlation helpers to `src.analytics.fxvol_correlation`
   - `src/risk/rates_rv_engine.py`: updated to `src.analytics.engines.rates_rv_engine`
   - `src/data/etf_flows.py`: updated to `src.analytics.engines.portfolio_engine`
   - `src/core/trade_ideas_db.py`: updated to `src.analytics.engines.rates_rv_engine`
   - `src/backtest/rates_rv_backtester.py`: updated to `src.analytics.engines.rates_rv_engine`
3. **Test Suite Modernization**:
   - `tests/test_cache_manager.py`: updated to `src.dash_app.utils.cache`
   - `tests/test_cfets_engine.py`: updated to `src.analytics.engines.cfets_engine`
   - `tests/test_cross_asset_analytics.py`: updated to `src.analytics.engines.relative_value_engine`
   - `tests/test_fx_scanner_engine.py`: updated to `src.analytics.engines.fx_scanner_engine`
   - `tests/test_macro_monitor_cycle_maps.py`: updated to `src.analytics.engines.macro_monitor_engine`
   - `tests/test_rates_rv_engine.py`: updated to `src.analytics.engines.rates_rv_engine`
   - `tests/test_rates_rv_precision.py`: updated to `src.analytics.engines.rates_rv_engine`
   - `tests/risk/test_rates_rv_engine.py`: updated to `src.analytics.engines.rates_rv_engine`
   - `tests/strategies/test_rates_curve_rv.py`: updated to `src.analytics.engines.relative_value_engine`
   - `tests/core/test_all_imports.py`: verified all 9 critical modules load cleanly without Streamlit or legacy dashboard imports.

## Verification
- `pytest tests/dash_app/test_all_routes.py`: 56 passed (100% of Dash routes render without errors).
- `pytest tests/analytics/`: 7 passed (100% of analytic engine unit tests pass).
- `pytest tests/dash_app/test_utils_import.py tests/dash_app/test_restart_modal.py`: 8 passed.
- `pytest tests/core/test_all_imports.py`: 9 passed.
- Global verification: 0 references to `src.dashboard` exist in `src/` outside `src/dashboard/`.

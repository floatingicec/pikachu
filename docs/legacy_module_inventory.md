# Legacy module inventory

This inventory records modules referenced by legacy tests or callers that are
not implemented in the current unified-DAO codebase. It is intentionally
separate from the active Dash module map: entries here must not be restored
without an explicit migration design and regression coverage.

| Legacy module | Current status | Current replacement or notes |
|---|---|---|
| `src/risk/cross_asset_fx_rates.py` | Not implemented as a standalone module | FX MarFA, FX analytics, and cross-asset views are split across `src/risk/fx_analytics_engine.py`, `src/dash_app/tabs/cross_asset_tab.py`, and `src/risk/cross_asset_vol.py`. Its obsolete test `tests/risk/test_cross_asset_fx_rates.py` was removed. |
| `src/backtest/tearsheet_engine.py` | Not implemented as a standalone module | Reporting and metrics are distributed across `src/backtest/portfolio_backtester.py`, `src/backtest/event_study_engine.py`, and dashboard engines. Its obsolete test `tests/backtest/test_tearsheet_engine.py` was removed. |
| `src/data/s_data_load.py` | Removed | Market and dataset reads use the unified DAO in `src/data/access/` and `src/data/__init__.py`. Obsolete tests `tests/data/test_refactoring_worker1.py` and `tests/test_sql_parameterization_audit.py` were removed. |
| `src/data/data_loader.py` | Removed | Consumers should use typed DAO namespaces such as `dao.market`, `dao.datasets`, and `dao.trading`. Obsolete tests `tests/data/test_data_integrity.py` and `tests/strategies/test_equity.py` were removed. |
| `src/core/api_bloomberg.py` | Removed from the active boundary | Provider access is governed through the data-access provider layer; active Dash paths do not import the legacy wrapper. Obsolete tests `tests/core/test_api_bloomberg.py`, `tests/core/test_bbg.py`, `tests/core/test_bbg2.py`, and `tests/test_non_blocking_callbacks.py` were removed. |
| `src/strategies/signal_db.py` | Removed | Signal persistence is routed through the unified trading DAO. Obsolete test `tests/test_refactoring_worker2.py` was removed. |
| `src/core/portfolio_agent_runner.py` | Not implemented | Portfolio workflow code is distributed across the current agent/workflow modules. Obsolete test `tests/core/test_portfolio_agent_workflow.py` was removed. |
| `src/data/cache_manager.py` | Removed | Cache and snapshot behavior is implemented under `src/data/access/storage/`. Obsolete test `tests/data/dao/test_legacy_market_characterization.py` was removed. |
| `src/risk/lstm_range_predictor.py` runtime dependency `torch` | Optional dependency unavailable in the workspace | The module exists; its test now skips explicitly when PyTorch is not installed. |

## Maintenance rule

When a legacy import is found, update this file with the module, the
discoverable replacement, and the migration decision. Do not add a compatibility
shim that silently revives direct SQL, provider, synthetic-data, or private-cache
paths. If a compatibility API is required, document its owner and add focused
tests before restoring it.

The following obsolete Streamlit/curve smoke scripts were removed because they
were import-time probes for the pre-refactor curve browser rather than tests
of the active Dash callbacks: `tests/dashboard/test_fxvol_harness.py`,
`tests/data/test_curve_records.py`, `tests/data/test_dash_filter2.py`,
`tests/data/test_load_curve_keys.py`, `tests/data/test_region_data.py`,
`tests/data/test_regions.py`, `tests/data/test_regions2.py`, and
`tests/data/test_serialize.py`.

The obsolete `tests/pricing/test_fx_carry_data.py` was also removed because it
targets `_normalise_bdh_columns`, a helper removed when FX carry input loading
was moved to the unified DAO.

The entire `archive/` directory was purged during the post-refactor cleanup.
It contained the obsolete top-level dashboard apps (`DBapp.py`, `FX_vol.py`,
`Jason_gmailc1.py`, `Vol_carry.py`, `Vol_curve_structure.py`, `Vol_heatmap.py`,
`Z_score.py`, `app_unified.py.bak`, `fast_dashboard.py`, `fx_carry_app.py`,
`set_style.py`) and the subdirectories `133python/`, `ipynb/`,
`jason_private_save/`, `legacy_classes/`, and `loose_clutter/`. None of these
were imported by the active codebase.

The obsolete `tests/dashboard/test_mantine.py` and
`tests/test_extract_curve_registry.py` were removed because they target old
Mantine component APIs and helper functions no longer exposed by the current
curve-registry script.

The `.ipynb_checkpoints/` folder was also purged; it contained only stale Jupyter
notebook checkpoints and was not referenced by the active codebase.

Stale `__pycache__` artifacts left behind by the previously-removed obsolete
tests were also purged (47 files total).

Obsolete Playwright end-to-end scripts `scripts/test_all_pikachu_tabs.py` and
`scripts/uat_playwright_test.py` were also removed; they targeted the old Streamlit
dashboard in `src/dashboard/pikachu.py` rather than the current Dash app.


Additionally, 22 obsolete scratchpads and crawl scripts in tests/ (including tests/dashboard/test_all_mantine.py, test_mantine_routes.py, test_mantine_routes2.py, test_callback.py, test_callback2.py, test_cfets.py, test_cfets3.py, test_cfets4.py, test_cfets_none.py, test_fxvol.py, test_rates.py, test_rates_router.py, test_macro.py, test_macro_layout.py, test_ui.py, test_ui_1.py, test_ui_2.py, test_ui_3.py, tests/core/test_format.py, test_format2.py, tests/pricing/test_dnt.py, test_dnt2.py, and tests/pricing/test_dnt_mock.py) were removed. These files were either empty, executed side-effects/assertions on import, or required a running Dash server to execute, which disrupted standard test discovery and running.

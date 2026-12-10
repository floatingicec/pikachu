# Macro Framework P0 Remediation & Timestamp-Aware Lead-Lag Engine — Implementation Plan

> **For agentic workers:** Follow strict TDD (`test-driven-development`: write failing test -> watch fail -> implement minimal code -> verify pass) and `verification-before-completion`. Keep every new/refactored function `<= 50` lines (AST-checked).

**Goal:** Remediate all P0/P1 defects in the Pikachu Macro Framework (code, tests, and live `pikachu_v2` `macro_data`/`macro_scores`), and build a modular, timestamp-aware Lead-Lag Discovery Engine (`src/analytics/lead_lag/`) wired as `tab-lead-lag` inside `/macro-monitor`.

**Architecture:** Phase 1 repairs existing macro scoring, runner persistence, UI fail-closed contracts, look-ahead guards, and MariaDB macro tables. Phase 2 adds a decoupled `src/analytics/lead_lag/` package (`registry`, `adapters`, `statistics`, `validation`, `engine`) plus a thin `dash-ag-grid` + Plotly view (`src/dash_app/components/lead_lag_view.py`) wired into `src/dash_app/tabs/macro_monitor_tab.py` via 5 additive lines.

**Tech Stack:** Python `3.10.20` (`C:\Users\carso\anaconda3\envs\antig\python.exe`), pandas, numpy, scipy, statsmodels (`adfuller`, `kpss`, `grangercausalitytests`, `OLS` HAC, `VECM`, `coint_johansen`), scikit-learn, SQLAlchemy (MariaDB `pikachu_v2`), DuckDB `1.5.2`, Dash + `dash-bootstrap-components` + `dash-ag-grid` `v32.3.4` + Plotly.

## Global Constraints
- Runtime: ALWAYS `C:\Users\carso\anaconda3\envs\antig\python.exe` (NEVER `.venv312` on DuckDB files).
- Function length: Every new or refactored function `<= 50` lines (AST-verified).
- Zero mock data: Fail closed with `DataStatus.UNAVAILABLE` / empty DataFrames; never return silent hardcoded scores, prices, or benchmark curves.
- Legacy tables: `legacyDt: 0` in all new UI (`dag.AgGrid` only, zero `dash_table.DataTable`).
- Port `8050`: NEVER restart Waitress or run `taskkill /IM python.exe`.
- Git: NEVER run `git checkout`, `git reset`, `git commit`, or `git push` on unrelated dirty files.
- SMB safety: NEVER run recursive `Get-ChildItem -Recurse` on `U:\PythonN`.
- Forbidden files: NEVER touch `src/core/agentic_workflow.py`, `src/dash_app/tabs/ai_command_center_tab.py`, or any `src/rag/*` files.
- Dual-workspace parity: SHA-256 sync every created/modified file between `U:\PythonN` and `C:\PythonN`.
- `fx_forwards`: NEVER ingest or use `fx_forwards` (synthetic constant cross-pair ratios).

---

## Parallel Execution Ownership

- **Track A (`Macro P0 Remediator` — Tasks 1–4):** Phase 1 code & macro unit tests. Does NOT touch `macro_monitor_tab.py`, `src/analytics/lead_lag/*`, or live MariaDB rows.
- **Track B (`LeadLag Package Builder` — Tasks 5–7):** Phase 2 `src/analytics/lead_lag/*`, `src/dash_app/components/lead_lag_view.py`, and lead-lag tests. Does NOT touch `macro_monitor_tab.py` or any DB rows.
- **Track C (Coordinator — Tasks 8–9):** Wires `tab-lead-lag` into `macro_monitor_tab.py`, runs transactional live MariaDB backup + `macro_data` migration + `macro_scores` refresh, runs full combined verification + live empirical smoke test across all 6 preset universes, and SHA-256 syncs all touched files `U:\PythonN` <-> `C:\PythonN`.

---

### Task 1: Reconcile `macro_framework.py` & `macro_scoring.py` + Repair `macro_runner.py` Persistence
**Files:**
- Modify: `src/strategies/macro_framework.py` (port `C:\PythonN` `01:17` fixes + fix confidence divisor + weighted `overall_sentiment` + 19-country docstring + `__main__`)
- Modify: `src/strategies/macro_scoring.py` (port `C:\PythonN` `01:17` fixes + weighted `overall_sentiment` + polarity docstring note)
- Modify: `src/strategies/macro_runner.py` (implement parameterized MariaDB `init_macro_tables`, `save_macro_data`, `save_macro_scores`, `save_all`, `load_macro_data_sql`, `load_macro_data_duckdb` alias, `init_all_schemas` alias via injectable `engine` or `get_pooled_engine("pikachu_v2")`)
- Test: `tests/analytics/test_macro_p0_remediation.py` (TDD failing tests written first!)

- [ ] Write failing tests verifying: `MacroMetric` accepts/sets `indicator_code`; single observation confidence `< 1.0`; `compute_metric_score` emits `'bearish'` for `< 40` and `50.0/'neutral'` for `directionality=None`; cross-country peer scoring ranks countries properly independent of row order; `overall_sentiment` reflects weighted `composite_score`; `GoldmanFCIModel` uses `history_stats`, treats `+fx_appreciation` as tightening, keeps `0.0` real rate; `MacroRunner.save()` / `load_cached_data()` persist & reload on an in-memory SQLite test engine without `NameError`.
- [ ] Run pytest to confirm RED.
- [ ] Apply minimal clean implementation to `macro_framework.py`, `macro_scoring.py`, `macro_runner.py`.
- [ ] Re-run pytest to confirm GREEN.

### Task 2: Eliminate Fake Fallbacks & Year-2286 Memo in `macro_scoring_tab.py` & `regional_regime_detector.py`
**Files:**
- Modify: `src/dash_app/tabs/macro_scoring_tab.py` (`_REGIONAL_REGIMES_MEMO` reset to `{"data": None, "timestamp": 0.0}`; remove `_DEFAULT_REGIMES_BENCHMARK` & silent hardcoded `base_scores`/`rot_df`/`style_df`/`ideas`; return honest `DataStatus.UNAVAILABLE` alerts and empty tables/figures)
- Modify: `src/risk/regional_regime_detector.py` (deterministic PCA eigenvector sign anchoring; remove hardcoded `IDEA-CN-003`)
- Test: `tests/analytics/test_macro_p0_remediation.py`

- [ ] Write failing tests verifying `_REGIONAL_REGIMES_MEMO["timestamp"] == 0.0`, `render_tab_content("tab-leaderboard", None)` returns an alert (no fake `US=75`/`IN=82`), `update_leaderboard(["G7"], None)` returns empty chart/table (no fake rows), `RegionalRegimeDetector.compute_region_regime` sign-anchors PC1 positively to equity proxy, `generate_pm_trade_ideas` never emits static `IDEA-CN-003` (`6.7299`).
- [ ] Run pytest to confirm RED -> implement -> confirm GREEN.

### Task 3: Fix Look-Ahead Leakage, Proxies, Calendar Bug & Fetcher Mappings
**Files:**
- Modify: `src/analytics/engines/macro_monitor_engine.py` (remove hardcoded dislocation/regime/FCI/TIPS fallbacks; remove `(100 - HYG).clip(0.1, 20)` OAS fabrication; replace `.ffill().bfill()` with `.ffill()`; keep historical US `Policy Cycle` time series instead of broadcasting scalar FF slope; rename `"Global Manufacturing PMI"` -> `"Market-Implied Growth Proxy (PMI-eq.)"`; load `USGGBE10 Index` in `get_regime_probabilities` when present)
- Modify: `src/risk/cycle_regime_clock.py` (make `CYCLE_CONTRACTION` reachable on inverted bull-steepening `s2s10 < 0`, `slope_chg > 0.05`, `y2_chg <= 0`)
- Modify: `src/strategies/cross_fx_vecm.py` (causal trailing-window cointegration gate in `generate_signal` when `require_cointegration=True`, no future leakage under `+999.0` future shock)
- Modify: `src/data/macro_data_fetcher.py` (expand `WB_COUNTRY_CODES` & `IMF_COUNTRY_CODES` to all 19 `COUNTRY_INFO` codes; map `RES_M` -> `FI.RES.TOTL.MO`, `RES_EX_GOLD` -> `FI.RES.XGLD.CD`)
- Modify: `src/data/access/datasets.py` (default `start_date` to `date(2000, 1, 1)` for `macro.indicators.history` when omitted)
- Modify: `scripts/populate_ir_fx.py:546` (`M0001228` -> `CN_PPI_RM_YOY`, `'Industrial Purchasing Price (PPIRM YoY%)'`, attach `observation_date`/`release_date`/`available_at`)
- Modify: `scripts/print_current_regime_nodeps.py:117-120` (replace `CN_CPI_EX_FOOD_YOY` with `CN_CORE_CPI_YOY` / `CN_PPI_RM_YOY`)
- Test: `tests/analytics/test_macro_p0_remediation.py`

- [ ] Write failing tests for each bug above (including `+999.0` future-shock invariance on `build_cycle_map` and `CrossFXCointegration.generate_signal`).
- [ ] Run pytest to confirm RED -> implement -> confirm GREEN.

### Task 4: Repair Collection Error & 9 Drifted Macro Unit Tests
**Files:**
- Modify: `tests/dashboard/test_macro_alert_tab.py` (remove obsolete Streamlit dependency; align with Dash `macro_alert_tab.py` contract; add thin `render_radar_chart` helper if appropriate or test actual layout/helper)
- Modify: `tests/dashboard/test_macro_scoring_availability.py`, `tests/dashboard/test_macro_scoring_tab.py`, `tests/dashboard/test_macro_cycle_map.py`, `tests/dashboard/test_macro_monitor_dao.py`, `tests/risk/test_macro_alert_logic.py`
- Run all 19 existing macro test files + `tests/analytics/test_macro_p0_remediation.py` -> confirm `0` errors, `0` failures.

### Task 5: Build `src/analytics/lead_lag/{registry,adapters}.py`
**Files:**
- Create: `src/analytics/lead_lag/__init__.py`
- Create: `src/analytics/lead_lag/registry.py` (`SeriesSpec`, `AlignmentInfo`, `SERIES_CATALOG`, `PRESET_UNIVERSES`, `bfix_cut_utc_hour`, `classify_pair_alignment`, `get_series_spec`, `list_series_options`)
- Create: `src/analytics/lead_lag/adapters.py` (`load_series`, `load_pair_panel`, `load_universe_panel` supporting `daily_prices` with `field` dedup & BFIX cuts, `ir_curves`, `cot_data` `+3d` Friday release shift, `china_property`, `china_fiscal`, `macro_data` `release_date` PIT alignment, `korea_flows.duckdb` read-only snapshot; hard rejection of `fx_forwards`; `as_of` cutoff)
- Test: `tests/analytics/test_lead_lag_adapters_and_ui.py`

- [ ] Write failing tests for `classify_pair_alignment` (`SPX -> NKY` = `NON_SYNCHRONOUS_TZ` `tradable_min_lag=2`; matched BFIX `T110` FX = `SYNCHRONOUS` `tradable_min_lag=1`; `LF98OAS` = `STALE_MATRIX_INDEX`; `COT` = `PIT_LAGGED`), `fx_forwards` rejection (`ValueError`), `daily_prices` field-priority dedup, and `+999_999.0` future-shock PIT invariance on `load_series(..., as_of=...)`.
- [ ] Run pytest RED -> implement -> verify GREEN.

### Task 6: Build `src/analytics/lead_lag/{statistics,validation,engine}.py`
**Files:**
- Create: `src/analytics/lead_lag/statistics.py` (`make_stationary`, `compute_ccf` with Bartlett & HAC SE, `compute_bidirectional_granger` with AIC/BIC & Toda-Yamamoto check, `compute_local_projections` Jordà IRF with HAC 95% CI, `compute_vecm_price_discovery` Gonzalo-Granger & Hasbrouck bounds, `compute_rolling_lead_lag`)
- Create: `src/analytics/lead_lag/validation.py` (`benjamini_hochberg_fdr`, `expanding_oos_lag_test` with Clark-West HAC vs AR(1), `block_bootstrap_ccf_ci`, `purged_kfold_lag_r2`, `regime_conditional_lead_lag`, `lag_neighborhood_plateau`, `classify_verdict`)
- Create: `src/analytics/lead_lag/engine.py` (`LeadLagEngine` with bounded `600s` TTL cache using `time.time()`, `analyze_pair`, `screen_universe`, `DataStatus` handling)
- Test: `tests/analytics/test_lead_lag_engine.py`

- [ ] Write failing tests on synthetic known-lag `VAR(1)` (`X_{t-2} -> Y_t` recovery, reverse non-significant, IRF peak at `h=2`, positive OOS `R^2`, `CONFIRMED_LEAD`), white-noise null (`NO_SIGNAL`), cointegrated leader-follower price discovery (Gonzalo-Granger share `> 0.7` on true leader), BH-FDR monotonicity, `purged_kfold_lag_r2` leakage guard, and `LeadLagEngine` TZ-gap verdict (`TZ_GAP_ONLY`).
- [ ] Run pytest RED -> implement -> verify GREEN.

### Task 7: Build `src/dash_app/components/lead_lag_view.py`
**Files:**
- Create: `src/dash_app/components/lead_lag_view.py` (`render_lead_lag_tab`, callbacks for `#ll-run-btn` / `#ll-preset` / `#ll-screener-grid` row selection, `dag.AgGrid` leaderboard `legacyDt: 0`, 3 Plotly charts: CCF bars with HAC bands & TZ-gap shading, Jordà IRF with 95% CI, Rolling 252D stability; VECM + 5-method summary cards; fail-closed `DataStatus.UNAVAILABLE` banner)
- Test: `tests/analytics/test_lead_lag_adapters_and_ui.py` (layout inspection, zero `DataTable`, callback execution with injected mock engine, AST `<= 50` lines across all new files)

- [ ] Write failing UI/AST tests -> run RED -> implement -> verify GREEN.

### Task 8: Wire `tab-lead-lag` into `macro_monitor_tab.py` + Live MariaDB Cleanup & Refresh (Coordinator)
**Files:**
- Modify: `src/dash_app/tabs/macro_monitor_tab.py` (minimal additive wiring: import `render_lead_lag_tab`, add `dbc.Tab(label="Lead-Lag Discovery", tab_id="tab-lead-lag")`, route `active_tab == "tab-lead-lag"`)
- Live MariaDB `pikachu_v2`:
  1. Export backup parquets `scratch/backup_macro_data_20261207.parquet` and `scratch/backup_macro_scores_20261207.parquet`.
  2. Transactionally add `observation_date`, `release_date`, `available_at` to `macro_data`, backfill using `resolve_publication_lag_days`, delete `54` verified duplicate `CN_CPI_EX_FOOD_YOY` rows, re-tag `5` `2026-06..2026-10` rows to `CN_PPI_RM_YOY`, verify all `60` NBS `CN_CORE_CPI_YOY` rows intact.
  3. Refresh `macro_scores` (`report_date = 2026-12-07`) via repaired `MacroScoringEngine` + `MacroRunner.save()` using real fetched data (preserving prior `2026-05-26` / `2026-06-20` snapshots).

### Task 9: Final Verification, Live Smoke Test & Dual-Workspace Sync (Coordinator)
- [ ] Run full combined macro + lead-lag pytest suites (`U:\PythonN`, `antig` Python) -> confirm `0` errors, `0` failures.
- [ ] Run AST `<= 50`-line check on all new/created modules.
- [ ] Run live read-only smoke test of `LeadLagEngine.screen_universe` across all 6 preset universes on live `pikachu_v2` & `korea_flows.duckdb`.
- [ ] Sync all modified/created files `U:\PythonN` <-> `C:\PythonN` and confirm `100%` SHA-256 `MATCH`.
- [ ] Deliver concise completion report summarizing code fixes, DB migration counts, `macro_scores` refresh results, live lead-lag findings, and open items (e.g. optional Waitress restart).

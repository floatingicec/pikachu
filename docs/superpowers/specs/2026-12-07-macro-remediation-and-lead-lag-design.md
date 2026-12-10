# Design Spec: Macro Framework P0 Remediation & Timestamp-Aware Lead-Lag Engine

- **Date:** `2026-12-07`
- **Status:** Approved by user (`go ahead` at `2026-12-07 10:47 HKT`)
- **Source Audit:** `macro_framework_and_lead_lag_audit.md` (conversation `f4b5e69d`)
- **Workspaces:** `U:\PythonN` (live Waitress source) synced byte-for-byte with `C:\PythonN` (local mirror)
- **Runtime:** `C:\Users\carso\anaconda3\envs\antig\python.exe` (Python `3.10.20`, DuckDB `1.5.2`, `dash-ag-grid` `v32.3.4`)

---

## 1. Goals & Non-Goals

### Goals
1. **Eliminate all P0/P1 defects in the Macro Framework** so UI panels never render silent fake/hardcoded numbers, scoring computes genuine cross-country directional peer z-scores with reachable `bullish`/`neutral`/`bearish` sentiment, look-ahead leakage is eliminated, `MacroRunner` persists cleanly to MariaDB `pikachu_v2`, and all macro unit tests pass.
2. **Clean and refresh live `pikachu_v2` macro tables safely** (backup first, transactional migration):
   - Add `observation_date`, `release_date`, `available_at` columns to `macro_data`.
   - Fix mislabeled WIND `M0001228` (`CN_CPI_EX_FOOD_YOY` -> `CN_PPI_RM_YOY`, `54/54` exact duplicates removed, `5` extra `2026-06..2026-10` rows re-tagged to `CN_PPI_RM_YOY`; NBS `CN_CORE_CPI_YOY` preserved).
   - Refresh `macro_scores` using repaired `MacroScoringEngine` on real available market & official macro inputs (no fabricated scores).
3. **Build a modular, timestamp-aware Lead-Lag Discovery Engine (`src/analytics/lead_lag/`)** wired as a new subtab `Lead-Lag Discovery` (`tab-lead-lag`) inside `/macro-monitor` (`src/dash_app/tabs/macro_monitor_tab.py`), strictly respecting:
   - Close-clock synchronization (including Bloomberg BFIX intraday cuts `T090`..`L160`) and explicit flagging of non-synchronous timezone gaps vs tradable lags (`lag >= 2`).
   - Publication lag (`available_at`) alignment for CFTC COT, China macro/property/fiscal, and Korea PIT flows (`korea_flows.duckdb`).
   - Hard rejection of synthetic `fx_forwards`.
   - Multi-method econometrics (CCF with Bartlett + HAC bands, bidirectional VAR/Toda-Yamamoto Granger causality, Jordà Local Projections IRF, VECM Gonzalo-Granger & Hasbrouck price discovery, rolling 252D stability) validated under our 5 canonical robustness methods (BH-FDR, expanding walk-forward OOS `R^2` & Clark-West HAC vs AR(1), stationary block bootstrap CI, purged/embargoed k-fold check, VIX regime split, lag-window plateau).

### Non-Goals
- Do **not** restart the live Waitress server on port `8050` or run `taskkill /IM python.exe`.
- Do **not** touch `src/core/agentic_workflow.py`, `src/dash_app/tabs/ai_command_center_tab.py`, or any active RAG/Morgan Stanley files.
- Do **not** commit or push unrelated dirty working-tree files across `U:\PythonN` or attempt destructive git commands.
- Do **not** synthesize mock macro observations for missing countries/angles.

---

## 2. Phase 1 — P0 Macro Framework Remediation

### 2.1 Dual-Workspace Reconciliation (`U:` <-> `C:`)
- `src/strategies/macro_framework.py`: Start from `C:\PythonN`'s `2026-12-07 01:17` version (has `indicator_code=` in `MacroMetric` and per-indicator directional z-scores). Fix:
  - Confidence formula: `min(1.0, len(indicator_scores) / max(self.config.min_indicators_per_angle, 3))` (instead of dividing by `min_confidence = 0.5`, which gave `1.0` for `n=1`).
  - `overall_sentiment` computed from the **weighted** `composite_score` (consistent with `composite_score` thresholds `>= 60` bullish, `< 40` bearish, else neutral).
  - Country docstring updated to `19` economies (`13` Asia incl. `JP`, `6` other G7).
  - Fix `__main__` demo block so array lengths and uppercase angle keys (`CA`, `CPI`, ...) are valid.
- `src/strategies/macro_scoring.py`: Start from `C:\PythonN`'s `2026-12-07 01:17` version (`_classify_sentiment`, `directionality=None -> 50.0`, cross-country peer panel with `date_col` sort, `GoldmanFCIModel.history_stats` & FX tightening sign, `RATE_3M` dedup, zero real-rate `is not None`). Also ensure:
  - `_compute_composite` derives `overall_sentiment` from **weighted** `composite_score` (matching `macro_framework.py`).
  - `GoldmanFCIModel` docstring clearly notes polarity (`> 50` = easing, vs `MacroMonitorEngine.get_fci_data()` where `> 0` = tighter).
- Sync `U:\PythonN`'s newer `src/risk/regime_transition_detector.py` (HMM), `src/risk/regional_regime_detector.py`, and `src/strategies/cross_fx_vecm.py` to `C:\PythonN` after applying targeted fixes below.

### 2.2 Zero-Mock UI & Runner Persistence
- `src/dash_app/tabs/macro_scoring_tab.py`:
  - Reset `_REGIONAL_REGIMES_MEMO = {"data": None, "timestamp": 0.0}`.
  - Remove hardcoded `_DEFAULT_REGIMES_BENCHMARK` fallback injection inside `_get_cached_regional_regimes()`, returning structured `status="UNAVAILABLE"` dicts / empty DataFrames when live detector calls fail or have insufficient data.
  - Remove silent hardcoded `base_scores` (`US=75, IN=82, ...`) in `render_tab_content` and `update_leaderboard`. When `data` is `None`/empty, render an explicit `dbc.Alert` (`DataStatus.UNAVAILABLE`) and empty figure/table.
  - Keep subtitle accurate (`19 global economies (Asia + G7)`).
- `src/risk/regional_regime_detector.py`:
  - Add deterministic PCA eigenvector sign anchoring (`SPX Index` for USA/Korea, `510300 CH Equity` for China, fallback majority-sum sign) so `pc1_score` never arbitrarily flips sign.
  - Remove hardcoded `IDEA-CN-003` (`Short 3M USDCNH Call RKO Strike 6.7299 / Barrier 6.8780`).
- `src/strategies/macro_runner.py`:
  - Replace undefined `save_all`, `load_macro_data_duckdb`, `init_all_schemas` with real parameterized MariaDB `pikachu_v2` functions backed by `get_pooled_engine("pikachu_v2")` (`init_macro_tables`, `save_macro_data`, `save_macro_scores`, `load_macro_data_sql`), populating `observation_date`, `release_date`, `available_at` on `macro_data` and both descriptive (`bop_score..political_score`) and abbreviated (`ca_score..wgi_score`) columns on `macro_scores`. Keep backward-compatible aliases (`save_all`, `load_macro_data_duckdb` deprecated alias -> SQL, `init_all_schemas`) or update callers cleanly.

### 2.3 Look-Ahead, Proxy & Logic Fixes
- `src/analytics/engines/macro_monitor_engine.py`:
  - Remove hardcoded fake fallbacks in `compute_cross_asset_dislocations` (return `[]`), `get_regime_probabilities` (return empty `DataFrame`), `get_fci_data` (return empty `DataFrame`), and `get_real_yield_decomposition_history` (return empty `DataFrame` with `df.attrs['data_status'] = 'UNAVAILABLE'`).
  - Remove fabricated `LF98OAS Index = (100.0 - HYG).clip(0.1, 20.0)` conversion in `_load_close_history` parquet fallback (`get_fci_data` already falls back directly to `HYG US Equity` with `credit_sign = -0.25`).
  - `build_cycle_map`: replace `.ffill().bfill()` on `regime_df` with causal `.ffill()` only. For US `Policy Cycle`, keep the historical FCI rates contribution series (`-(Short_Rates_Contrib + Long_Rates_Contrib)`) instead of broadcasting today's single scalar Fed Funds slope across all history; report live FF curve slope in `Key Evidence` and `Direction`.
  - `compute_cross_asset_dislocations`: rename synthetic `"Global Manufacturing PMI"` asset label to `"Market-Implied Growth Proxy (PMI-eq.)"` so it is never mistaken for an official PMI survey.
  - `get_regime_probabilities`: load `USGGBE10 Index` alongside core symbols when available for real Fisher breakeven decomposition (`real_yield = nominal - breakeven`); only use the rate/equity proxy if `USGGBE10 Index` is unavailable, tagging `result.attrs["inflation_source"]`.
- `src/risk/cycle_regime_clock.py`:
  - Accept optional `slope_chg: float = 0.0` and `y2_chg: float = 0.0` in `classify_cycle_phase` (defaulting to `0.0` for backward compatibility). When `regime == INVERTED` (i.e. `s2s10 < 0`) and `slope_chg > 0.05` and `y2_chg <= 0.0`, return `CYCLE_CONTRACTION` ("steepening from inversion, yields falling"). Wire `latest['s2s10'] - prev['s2s10']` and `latest['y2'] - prev['y2']` from `get_current_regime`.
- `src/strategies/cross_fx_vecm.py`:
  - When `require_cointegration=True` in `generate_signal`, evaluate Engle-Granger cointegration (`coint`) and OU half-life **causally on the trailing window `[i - window : i]`** (using step cadence or per-bar rolling check with zero access to rows `>= i`), storing a boolean Series in `signal["is_cointegrated"]`.
- `src/data/macro_data_fetcher.py`:
  - Expand `WB_COUNTRY_CODES` and `IMF_COUNTRY_CODES` to all `19` countries in `COUNTRY_INFO`.
  - Remap World Bank `FI.RES.XGLD.CD` from `RES_M` (*months of imports*) to `RES_EX_GOLD` (and map `RES_M` to exact WDI `FI.RES.TOTL.MO` = total reserves in months of imports).
- `src/data/access/datasets.py`:
  - Make `start_date` optional in `macro.indicators.history` (default `date(2000, 1, 1)` when omitted) so callers passing only `{"country_code": "CN"}` do not fail with `ValueError`.
- `scripts/populate_ir_fx.py`:
  - Line `546`: fix `'M0001228': ('CN_PPI_RM_YOY', 'Industrial Purchasing Price (PPIRM YoY%)')` and attach `observation_date`, `release_date`, `available_at`.
- `scripts/print_current_regime_nodeps.py`:
  - Replace stale `CN_CPI_EX_FOOD_YOY` reference with `CN_CORE_CPI_YOY` and `CN_PPI_RM_YOY`.
- **Macro Unit Tests:**
  - Fix `tests/dashboard/test_macro_alert_tab.py` collection error (`render_radar_chart` renamed/removed -> restore helper or align test with current `macro_alert_tab.py` API).
  - Reconcile all `9` drifted assertions across `test_macro_scoring_availability.py`, `test_macro_scoring_tab.py`, `test_macro_cycle_map.py`, `test_macro_monitor_dao.py`, and `test_macro_alert_logic.py`.
  - Add dedicated regression tests for every P0/P1 fix above (`test_macro_p0_remediation.py`).

### 2.4 Live MariaDB (`pikachu_v2`) Cleanup & Refresh
1. Export full read-only snapshot backups of `macro_data` and `macro_scores` to conversation artifact `scratch/` before any DDL/DML.
2. Transactional migration on `macro_data`:
   - `ALTER TABLE macro_data ADD COLUMN IF NOT EXISTS observation_date DATE NULL, ADD COLUMN IF NOT EXISTS release_date DATE NULL, ADD COLUMN IF NOT EXISTS available_at DATETIME NULL`.
   - Backfill `observation_date = report_date`, `release_date = DATE_ADD(report_date, INTERVAL lag DAY)`, `available_at = CAST(release_date AS DATETIME)` using `resolve_publication_lag_days(source, indicator_code)`.
   - Verify exact equality count (`54/54`) on overlapping `CN_CPI_EX_FOOD_YOY` vs `CN_PPI_RM_YOY` rows; delete the `54` duplicate `CN_CPI_EX_FOOD_YOY` rows; update the `5` non-overlapping `2026-06..2026-10` `CN_CPI_EX_FOOD_YOY` (`WIND`) rows to `indicator_code = 'CN_PPI_RM_YOY'`, `metric_name = 'Industrial Purchasing Price (PPIRM YoY%)'`. Preserve all `60` NBS `CN_CORE_CPI_YOY` rows untouched.
3. Refresh `macro_scores` for `2026-12-07` using repaired `MacroScoringEngine` on real fetched World Bank / live `daily_prices` FCI market metrics (plus Bloomberg if reachable on `127.0.0.1:8194`), storing honest `overall_sentiment` (`bullish`/`neutral`/`bearish`) and non-fabricated angle scores (`50.0` neutral only where directionality is `None` or unpopulated, never faked). Do **not** delete the historical `2026-05-26` / `2026-06-20` rows (append new snapshot rows for `2026-12-07` so `macro.scores.latest_all` surfaces the fresh row via `ROW_NUMBER()`).

---

## 3. Phase 2 — Timestamp-Aware `LeadLagEngine` & `/macro-monitor` UI

### 3.1 Package Layout (`src/analytics/lead_lag/`)
Every public and helper function strictly `<= 50` lines (AST-verified).

1. **`src/analytics/lead_lag/registry.py`**
   - `SeriesSpec` dataclass: `series_id`, `label`, `source` (`daily_prices` | `ir_curves` | `cot_data` | `china_property` | `china_fiscal` | `macro_data` | `korea_flows`), `db_key`, `frequency` (`D` | `W` | `M`), `transform` (`logret` | `diff` | `level_diff`), `close_clock_utc` (float hour in UTC, e.g. Tokyo `15:00 JST = 6.0`, Seoul `15:30 KST = 6.5`, HK `16:00 HKT = 8.0`, Europe `17:30 CET = 16.5`, COMEX `13:00 EST = 18.0`, UST `15:00 EST = 20.0`, NY Equity `16:00 EST = 21.0`, NY FX `17:00 EST = 22.0`, BFIX cuts computed dynamically via Tokyo `UTC+9` / London `UTC+0`), `pub_lag_days` (int, e.g. `3` for CFTC COT Tuesday->Friday release, `15-45` for macro), `is_matrix_priced` (bool, e.g. `LF98OAS Index`), `category`.
   - `classify_pair_alignment(spec_x, spec_y, *, bfix_cut=None) -> AlignmentInfo`:
     - Returns `status`: `"SYNCHRONOUS"`, `"NON_SYNCHRONOUS_TZ"`, `"STALE_MATRIX_INDEX"`, or `"PIT_LAGGED"`.
     - If both series are daily and `spec_x.close_clock_utc > spec_y.close_clock_utc + 0.5` (leader closes AFTER follower on calendar date `T`), sets `lag1_is_tz_gap = True` and `tradable_min_lag = 2` with explicit human-readable warning (e.g., `"SPX closes ~15h after NKY; lag-1 mixes overnight gap"`).
     - When `bfix_cut` is matched (`T090`..`L160`) on both FX legs, both share the exact same cut clock -> `"SYNCHRONOUS"`, `tradable_min_lag = 1`.
   - Preset universes (`PRESET_UNIVERSES`):
     - `cross_asset_daily` — Equities, Rates, Breakevens, Credit, FX, Commodities
     - `bfix_fx_sync` — Synchronized intraday BFIX FX (`USDCNH`, `USDJPY`, `EURUSD`, `AUDUSD`, `USDKRW`, `USDTHB`, `USDSGD` at matched `T090`/`T110`/`L160` cut)
     - `rates_credit` — US 2Y/10Y, 2s10s slope, Breakevens, `LF98OAS`, `HYG`, `TLT`, `MOVE`, `VIX`
     - `cot_weekly` — CFTC COT weekly positioning (`net_pct_oi` aligned to Friday `report_date + 3d`) vs G10 FX & yields
     - `china_macro_property` — `macro_data` (PIT `release_date`), `china_property_data`, `china_fiscal_data` vs `SHCOMP`, `HSI`, `COPPER`, `USDCNH`, `AUDUSD`
     - `korea_pit_flows` — `korea_flows.duckdb` daily T+1 KRX flows & monthly PIT BoP/exports vs `USDKRW`, `KOSPI`

2. **`src/analytics/lead_lag/adapters.py`**
   - Read-only loaders accepting optional injected `engine` / `duckdb_path` (for fast deterministic unit tests!).
   - `daily_prices` deduplicates by `field` priority (`close_price > OHLC > value`). Explicitly rejects any ticker/table referencing `fx_forwards`.
   - Applies PIT shifting (`index = release_date` or `report_date + pub_lag_days`) strictly **before** resampling/joining so no future print can ever leak backward (`as_of` cutoff supported everywhere!).
   - `korea_flows.duckdb` opened read-only via temporary snapshot copy if locked, returning empty Series with `DataStatus.UNAVAILABLE` if unavailable.
   - Resampling aligns weekly to `W-FRI` and monthly to `ME` using strictly causal `.last()` (zero `.bfill()`, zero forward-filling before computing daily returns).

3. **`src/analytics/lead_lag/statistics.py`**
   - `make_stationary(series, transform) -> StationaryResult`: applies `logret` / `diff` / `level_diff`, runs ADF (`autolag="AIC"`) and KPSS (`regression="c"`), flags non-stationarity cleanly.
   - `compute_ccf(x, y, max_lag=10) -> pd.DataFrame`: computes `corr(x_{t-k}, y_t)` for `k in -max_lag..+max_lag` with Bartlett SE (`1/sqrt(n)`) and Newey-West HAC SE/t-stat/p-value per lag.
   - `compute_bidirectional_granger(x, y, max_lag=5) -> dict`: runs AIC/BIC lag selection and `grangercausalitytests` for both `X -> Y` and `Y -> X` (lag 1, optimal AIC lag, and `max_lag`), returning F-stat, p-value, and Toda-Yamamoto augmented check (`d_max=1` extra lag on levels when input is I(1)).
   - `compute_local_projections(x, y, max_horizon=10, control_lags=2) -> pd.DataFrame`: Jordà (2005) horizon regressions `sum_{j=1..h} y_{t+j}` on `x_t` controlling for lags of `y` and `x`, with Newey-West HAC (`maxlags=h`) 95% confidence bands.
   - `compute_vecm_price_discovery(px_x, px_y) -> dict`: reuses `CrossFXCointegration.analyze_pair` / Johansen VECM `alpha = [alpha_x, alpha_y]` to compute **Gonzalo-Granger Permanent-Transitory component shares** `(|alpha_y| / (|alpha_x| + |alpha_y|), |alpha_x| / (|alpha_x| + |alpha_y|))` and **Hasbrouck Information Share bounds** when cointegrated.
   - `compute_rolling_lead_lag(x, y, lag=1, window=252, step=5) -> pd.DataFrame`: trailing causal lagged correlation, OLS beta, and HAC t-stat over time.

4. **`src/analytics/lead_lag/validation.py`**
   - `benjamini_hochberg_fdr(pvals) -> list[float]`: monotonic step-up BH-FDR `q`-values preserving `NaN`s.
   - `expanding_oos_lag_test(x, y, min_lag, max_lag, min_train=252, refit_step=5) -> dict`: strictly causal expanding-window OLS vs AR(1) benchmark -> OOS `R^2`, RMSE skill, Clark-West (2007) HAC t-stat & one-sided p-value.
   - `block_bootstrap_ccf_ci(x, y, lag, n_boot=300, block_size=10, seed=42) -> tuple[float, float]`: circular block bootstrap 95% CI for lagged correlation.
   - `purged_kfold_lag_r2(x, y, min_lag, max_lag, n_splits=5, purge=5, embargo=5) -> float`: mean OOS `R^2` across purged & embargoed k-fold splits.
   - `regime_conditional_lead_lag(x, y, vix_levels, lag) -> dict`: splits sample into high-vol (`>= 75th` pct trailing causal VIX) vs normal/low-vol regimes.
   - `lag_neighborhood_plateau(ccf_df, best_lag, se_col="hac_se") -> float`: fraction of neighboring lags `[best_lag-1, best_lag, best_lag+1]` (same sign, `|t| >= 1.5`) in `[0, 1]`.
   - `classify_verdict(pair_result) -> str`: `"CONFIRMED_LEAD"`, `"TZ_GAP_ONLY"`, `"REVERSE_LEAD"`, `"STALE_INDEX_LAG"`, `"WEAK_UNCONFIRMED"`, or `"NO_SIGNAL"`.

5. **`src/analytics/lead_lag/engine.py`**
   - `LeadLagEngine` class (`list_series`, `preset_universes`, `analyze_pair`, `screen_universe`) with bounded in-memory TTL cache (`600s`, real `time.time()`), `as_of` PIT parameter, fail-closed `DataStatus` (`VALID`/`DEGRADED`/`UNAVAILABLE`), and structured warnings.

### 3.2 Dashboard UI (`src/dash_app/components/lead_lag_view.py` + `macro_monitor_tab.py`)
- Wired into `src/dash_app/tabs/macro_monitor_tab.py` as `dbc.Tab(label="Lead-Lag Discovery", tab_id="tab-lead-lag")`.
- Uses **`dash-ag-grid`** (`dag.AgGrid`, `legacyDt: 0`) for the screener leaderboard, styled consistently with existing dark theme (`ag-theme-alpine-dark`).
- Controls:
  - Preset Universe dropdown (`#ll-preset`)
  - Frequency (`Daily` / `Weekly` / `Monthly`, `#ll-freq`)
  - BFIX Cut (`EOD` / `T090` / `T110` / `T133` / `L080` / `L160`, `#ll-bfix-cut`)
  - Max Lag slider (`#ll-max-lag`, `3..20`) & Lookback (`1Y`/`3Y`/`5Y`/`Max`, `#ll-lookback`)
  - Switch: *"Strictly Synchronous / Tradable Lags Only"* (`#ll-sync-only`, default `True`)
  - Custom `Leader (X)` (`#ll-x-series`) & `Follower (Y)` (`#ll-y-series`) dropdowns + `Run Screener` / `Inspect Pair` button (`#ll-run-btn`)
- Visual outputs:
  - Status & alignment alert banner (`#ll-status-banner`)
  - KPI strip (Pairs Screened, Confirmed Leads, TZ-Gap Artifacts Flagged, Reverse Leads)
  - AG Grid Screener Leaderboard (`#ll-screener-grid`)
  - 3 Plotly charts for selected pair (`#ll-ccf-chart`, `#ll-irf-chart`, `#ll-rolling-chart`) + VECM price-discovery & 5-method validation card.

---

## 4. Verification & Acceptance Criteria
1. All P0/P1 regressions proven via pytest (`tests/analytics/test_macro_p0_remediation.py` + all `19` existing macro test files passing with `0` collection errors and `0` failures).
2. Live MariaDB `pikachu_v2` verification:
   - Backup parquets created in artifact `scratch/`.
   - `macro_data` has `observation_date`, `release_date`, `available_at` columns populated; `0` `CN_CPI_EX_FOOD_YOY` duplicate rows remaining; `CN_PPI_RM_YOY` extended through `2026-10-31`; all `60` NBS `CN_CORE_CPI_YOY` rows intact.
   - `macro_scores` contains fresh `2026-12-07` snapshot with truthful `overall_sentiment` (`bullish`/`neutral`/`bearish` reachable).
3. `LeadLagEngine` tests pass (`tests/analytics/test_lead_lag_engine.py`, `tests/analytics/test_lead_lag_adapters_and_ui.py`):
   - Recovers known synthetic `VAR(1)` (`X_{t-2} -> Y_t`) lag, direction, IRF peak, and positive OOS `R^2`.
   - Correctly flags `SPX -> NKY` as `NON_SYNCHRONOUS_TZ` (`tradable_min_lag=2`) and matched BFIX `T110` FX pairs as `SYNCHRONOUS` (`tradable_min_lag=1`).
   - Bit-for-bit PIT leakage invariance under `+999_999.0` future shocks beyond `as_of`.
   - Rejects `fx_forwards`.
   - All new functions in `src/analytics/lead_lag/*.py` and `src/dash_app/components/lead_lag_view.py` strictly `<= 50` lines via AST.
   - `legacyDt: 0` (uses `dag.AgGrid`, zero `dash_table.DataTable`).
4. Live read-only smoke test across all preset universes on `pikachu_v2` & `korea_flows.duckdb`.
5. `100%` SHA-256 byte-sync across `U:\PythonN` <-> `C:\PythonN` on all created/edited files.

# Four-Pillar Quant Research Wishlist — Master Implementation Plan

> **For agentic workers:** Execute pillar-by-pillar (each pillar is an independently testable, shippable increment). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver all four pillars of the quant research wishlist—(1) Multi-Asset Factor & Carry Basket Lab (FX, Rates, Equities, Commodities, Credit/Cross-Asset), (2) Unified Global Macro Lead-Lag & Signal Factory, (3) Multi-Dealer CTA Positioning & Reversal Flags, and (4) Information Capture (RAG + Bloomberg Commentary + Google Trends)—wired cleanly into the Unified DAO and Plotly Dash platform.

**Architecture:** Build four decoupled analytical engines + collectors on top of the existing Unified DAO (`daily_prices`, `macro_data`, `cot_data`, DuckDB `research_rag.duckdb` & `korea_flows.duckdb`) and live Bloomberg Desktop API (`//blp/refdata`, `//blp/bqlsvc`), exposing each through the existing Dash tabs (`fx_carry_tab.py`, `lead_lag_view.py`, `cta_analysis_tab.py`, `research_rag_tab.py`) with strict point-in-time (PIT) alignment and Zero-Mock fail-closed semantics.

**Tech Stack:** Python 3.13 (`base` / `antig`), MariaDB (`pikachu_v2`), DuckDB, `blpapi` (`127.0.0.1:8194`), `pandas` / `numpy` / `scipy` / `statsmodels` / `scikit-learn`, Plotly Dash (`apply_plotly_theme`, `create_ag_grid`, `allow_nan=False`), `pytest`.

## Global Constraints

- **Zero-Mock Policy**: Never fabricate Terms of Trade, rate differentials, dealer CTA estimates, Google Trends, or Bloomberg commentary. Missing sources fail closed (`DataStatus.UNAVAILABLE` / explicit UI warning).
- **Live Server & Infra Safety**: Never kill, restart, or launch Waitress `:8050` (`pika restart` is user-triggered only). Never scan or mutate `U:\` / `V:\`. Never touch `src/pricing/rates/fixing_predictor/`. Never delete live DB rows or run `git push`.
- **UI Performance**: Cold `layout()` for every modified Dash tab must remain `< 20 ms`, auto-load on open with sensible defaults, and serialize strictly with `PlotlyJSONEncoder(..., allow_nan=False)`.
- **Live Data Findings (Verified `2026-12-14`)**:
  - **18 Citi Terms of Trade (`CTOT* Index`)** tickers are live on Bloomberg through `2026-12-11` (`CTOTUSD`, `CTOTEUR`, `CTOTGBP`, `CTOTJPY`, `CTOTAUD`, `CTOTNZD`, `CTOTCAD`, `CTOTCHF`, `CTOTNOK`, `CTOTSEK`, `CTOTCNY`, `CTOTKRW`, `CTOTINR`, `CTOTMXN`, `CTOTBRL`, `CTOTZAR`, `CTOTSGD`, `CTOTTWD`).
  - **Bloomberg `//blp/refdata` & `//blp/bqlsvc`** are open; **`//blp/news`** is not exposed by Desktop API—so Bloomberg Commentary capture uses watch-folder/inbox ingestion (`BNW`/`MLIV`/`NI`/`RES` PDF/TXT/EML exports), direct UI paste/upload, and `//blp/bqlsvc` market snapshots.
  - Live storage already holds **`2,820` `daily_prices` symbols**, **`139` `macro_data` country×indicator series**, **`30` FRED parquets** (`data/cache/macro/`), and `korea_flows.duckdb`. `research_rag.duckdb` currently has **`0` chunks**.

---

## File Structure Map

| Pillar | New Files | Modified Files | Test Suite |
|---|---|---|---|
| **1. Multi-Asset Factor & Carry Basket Lab** | `src/data/fx_tot_loader.py`<br>`src/data/factor_panel_adapters.py`<br>`src/analytics/engines/factor_basket_lab.py`<br>`src/dash_app/components/factor_basket_lab_view.py` | `src/dash_app/tabs/fx_carry_tab.py`<br>`src/dash_app/tabs/cross_asset_tab.py` | `tests/unit/test_factor_basket_lab.py` |
| **2. Global Macro Lead-Lag** | `src/analytics/lead_lag/macro_panel.py`<br>`src/analytics/lead_lag/signal_factory.py` | `src/dash_app/components/lead_lag_view.py` | `tests/unit/test_macro_lead_lag_signal_factory.py` |
| **3. Multi-Dealer CTA & Reversals** | `src/risk/cta_multi_dealer_engine.py` | `src/dash_app/tabs/cta_analysis_tab.py` | `tests/unit/test_cta_multi_dealer_reversals.py` |
| **4. Information Capture (RAG)** | `src/rag/ingestion/collectors/__init__.py`<br>`src/rag/ingestion/collectors/bloomberg_commentary.py`<br>`src/rag/ingestion/collectors/google_trends_collector.py`<br>`scripts/ingest_rag_corpus.py` | `src/rag/retrieval/vector_store.py`<br>`src/rag/retrieval/hybrid_search.py`<br>`src/dash_app/tabs/research_rag_tab.py`<br>`src/dash_app/tabs/cta_analysis_tab.py` | `tests/unit/test_rag_information_capture.py` |

---

## Pillar 1 — Multi-Asset Factor & Carry Basket Lab (Any Asset Class: FX, Rates, Equities, Commodities, Credit)

### Task 1.1: Live Citi Terms of Trade (ToT) Loader & Pluggable Asset-Class Panel Adapters
**Files:**
- Create: `src/data/fx_tot_loader.py`
- Create: `src/data/factor_panel_adapters.py`
- Test: `tests/unit/test_factor_basket_lab.py`

**Interfaces:**
- Produces:
  - `CTOT_UNIVERSE: dict[str, str]` (18 currencies → `CTOT<CCY> Index`), `ingest_citi_tot_history()`, `load_tot_panel()`, `load_relative_tot_panel()`
  - `AssetFactorPanel` dataclass (`asset_class`, `assets`, `total_ret`, `price_ret`, `carry_ret`, `vol_21d`, `signals: dict[str, pd.DataFrame]`, `metadata`, `as_of`, `data_status`)
  - `build_asset_factor_panel(asset_class: str, *, lookback_days: int = 1260, diff_horizon_days: int = 21, custom_symbols: Optional[Sequence[str]] = None, data_access=unified_dao) -> AssetFactorPanel` supporting `FX`, `Rates`, `Equities`, `Commodities`, and `Credit / Cross-Asset` (plus custom symbol baskets).

- [ ] **Step 1**: Write failing unit tests in `tests/unit/test_factor_basket_lab.py` verifying FX ToT sign convention, identical `AssetFactorPanel` schema across all 5 asset classes, and zero-mock fail-closed behavior.
- [ ] **Step 2**: Implement `src/data/fx_tot_loader.py` + run one-time live Bloomberg `bdh` ingestion (`5Y` daily history for all 18 `CTOT* Index` series + any missing G10/EM FX spot/3M swap points), then implement `src/data/factor_panel_adapters.py`.
- [ ] **Step 3**: Verify `pytest tests/unit/test_factor_basket_lab.py -k "tot or adapter" -v` passes with live DB coverage.

### Task 1.2: Universal Cross-Sectional Factor Basket Engine (`factor_basket_lab.py`)
**Files:**
- Create: `src/analytics/engines/factor_basket_lab.py`
- Test: `tests/unit/test_factor_basket_lab.py`

**Interfaces:**
- Consumes: `AssetFactorPanel` (any asset class), `MacroMonitorEngine.get_cycle_map_data()`, `daily_prices` (`VIX Index`, `DXY Curncy`, `USGG2YR Index`)
- Produces:
  - `FactorBasketLab.run_ranked_basket(panel, signal_name, *, top_n=3, bottom_n=3, rebal_freq="W", sizing="equal", target_vol=0.10, tc_bps=2.0) -> StrategyResult`
  - `FactorBasketLab.sweep_top_bottom_grid(panel, signal_name, *, n_range=(1,2,3,4,5), m_range=(1,2,3,4,5), rebal_freq="W", sizing="equal", tc_bps=2.0) -> pd.DataFrame`
  - `FactorBasketLab.compare_aggregation_and_sizing(panel, signal_names, *, best_n=3, best_m=3, rebal_freq="W") -> dict[str, Any]`
  - `FactorBasketLab.run_pnl_cycle_diagnostics(strategy_results, panel) -> dict[str, Any]`

- [ ] **Step 1**: Write failing tests covering strict `t-1` lag, exact `(n, m)` weight sums, asset-class agnosticism across FX/Rates/Equities/Commodities/Credit, inverse-vol & target-vol sizing invariants, price+carry return identity, and regime-cycle attribution.
- [ ] **Step 2**: Implement `src/analytics/engines/factor_basket_lab.py`.
- [ ] **Step 3**: Verify `pytest tests/unit/test_factor_basket_lab.py -v` passes (`0` failures).

### Task 1.3: Reusable Multi-Asset Factor Basket Lab UI (`factor_basket_lab_view.py` in `fx_carry_tab.py` & `cross_asset_tab.py`)
**Files:**
- Create: `src/dash_app/components/factor_basket_lab_view.py`
- Modify: `src/dash_app/tabs/fx_carry_tab.py`
- Modify: `src/dash_app/tabs/cross_asset_tab.py`
- Test: `tests/unit/test_factor_basket_lab.py`

- [ ] **Step 1**: Add UI rendering & multi-asset-class switching tests (`allow_nan=False`) to `tests/unit/test_factor_basket_lab.py`.
- [ ] **Step 2**: Implement `src/dash_app/components/factor_basket_lab_view.py` and mount in `fx_carry_tab.py` (default `FX`) and `cross_asset_tab.py` (default `Cross-Asset` + asset-class switcher), keeping cold `layout() < 20 ms`.
- [ ] **Step 3**: Run `pytest tests/unit/test_factor_basket_lab.py tests/unit/test_macro_policy_autoload.py -q` and `python verify_issues_eliminated.py` (`8/8`, `60/60` tabs).

---

## Pillar 2 — Global Macro Lead-Lag Unified Panel & Signal Factory

### Task 2.1: Unified All-Indicator PIT Macro Panel (`macro_panel.py`)
**Files:**
- Create: `src/analytics/lead_lag/macro_panel.py`
- Test: `tests/unit/test_macro_lead_lag_signal_factory.py`

**Interfaces:**
- Produces:
  - `UnifiedMacroPanel.discover_catalog(...) -> dict[str, SeriesSpec]`
  - `UnifiedMacroPanel.build_wide_panel(series_ids=None, freq="W", start=None, end=None, min_obs=36) -> tuple[pd.DataFrame, pd.DataFrame]`

- [ ] **Step 1**: Write failing tests verifying multi-source discovery (`daily_prices`, `macro_data`, FRED cache, `korea_flows.duckdb`, `CTOT`), strict PIT release-lag shifting, and zero NaN/Inf contamination.
- [ ] **Step 2**: Implement `src/analytics/lead_lag/macro_panel.py`.
- [ ] **Step 3**: Verify `pytest tests/unit/test_macro_lead_lag_signal_factory.py -k panel -v` passes.

### Task 2.2: Systematic `All → Target` Lead-Lag Screener & Signal Factory (`signal_factory.py`)
**Files:**
- Create: `src/analytics/lead_lag/signal_factory.py`
- Test: `tests/unit/test_macro_lead_lag_signal_factory.py`

**Interfaces:**
- Consumes: `UnifiedMacroPanel`, `src.analytics.lead_lag.statistics`, `src.analytics.lead_lag.validation`
- Produces:
  - `screen_all_indicators_for_target(target_id, panel, meta, *, freq="W", max_lag=8, top_k_deep_validate=25) -> pd.DataFrame`
  - `LeadLagSignalBuilder.build_composite_signal(target_id, leaders_df, panel, *, method="ic_weighted", min_train=52) -> dict[str, Any]`

- [ ] **Step 1**: Write failing tests with a synthetic planted leader (`X` leads `Y` by 2 periods + 10 decoy series) verifying FDR recovery and positive OOS Sharpe with zero lookahead.
- [ ] **Step 2**: Implement `src/analytics/lead_lag/signal_factory.py`.
- [ ] **Step 3**: Verify `pytest tests/unit/test_macro_lead_lag_signal_factory.py -v` passes.

### Task 2.3: Lead-Lag Signal Factory UI (`lead_lag_view.py`)
**Files:**
- Modify: `src/dash_app/components/lead_lag_view.py`
- Test: `tests/unit/test_macro_lead_lag_signal_factory.py`

- [ ] **Step 1**: Add UI test asserting the Systematic All-Macro Screener & Signal Factory renders cleanly (`allow_nan=False`).
- [ ] **Step 2**: Wire the new mode into `src/dash_app/components/lead_lag_view.py` (preserving existing 6 presets).
- [ ] **Step 3**: Run `pytest tests/unit/test_macro_lead_lag_signal_factory.py tests/unit/test_macro_policy_autoload.py -q` and `python verify_issues_eliminated.py`.

---

## Pillar 3 — Multi-Dealer CTA Positioning & Reversal Flags

### Task 3.1: Multi-Dealer CTA Consensus & Reversal Flag Engine (`cta_multi_dealer_engine.py`)
**Files:**
- Create: `src/risk/cta_multi_dealer_engine.py`
- Test: `tests/unit/test_cta_multi_dealer_reversals.py`

**Interfaces:**
- Consumes: `src.risk.cta_momentum_engine`, DAO `daily_prices` & `cot_data`, optional Pillar 4 `SidecarStore`
- Produces:
  - `compute_barclays_breakout_signals(prices: pd.Series) -> dict[str, float]`
  - `compute_bofa_tsmom_signals(prices: pd.Series) -> dict[str, float]`
  - `load_cot_crowding_map(symbols: Sequence[str]) -> dict[str, dict[str, float]]`
  - `load_rag_dealer_cta_overrides() -> dict[str, list[dict]]`
  - `get_multi_dealer_cta_consensus(target_vol: float = 0.15, force_refresh: bool = False) -> dict[str, Any]`

- [ ] **Step 1**: Write failing tests covering Barclays Donchian/SMA flip-trigger math, BofA TSMOM bounds, multi-model consensus/dispersion, high-reversal-risk flagging, and fail-closed COT/RAG handling.
- [ ] **Step 2**: Implement `src/risk/cta_multi_dealer_engine.py`.
- [ ] **Step 3**: Verify `pytest tests/unit/test_cta_multi_dealer_reversals.py -v` passes.

### Task 3.2: Multi-Dealer Consensus & Reversal Radar UI (`cta_analysis_tab.py`)
**Files:**
- Modify: `src/dash_app/tabs/cta_analysis_tab.py`
- Test: `tests/unit/test_cta_multi_dealer_reversals.py`

- [ ] **Step 1**: Add UI tests for Reversal KPI strip, Multi-Dealer Comparison chart (`cta-multi-dealer-graph`), Reversal Risk vs. Flip-Trigger Radar (`cta-reversal-radar-graph`), and Reversal Flag table (`allow_nan=False`).
- [ ] **Step 2**: Integrate into `src/dash_app/tabs/cta_analysis_tab.py` while keeping `test_cta_ubs_spec.py` green.
- [ ] **Step 3**: Run `pytest tests/unit/test_cta_multi_dealer_reversals.py tests/unit/test_cta_ubs_spec.py tests/test_p2c_pretrade_cta_seasonality_scanner_macro.py -q` and `python verify_issues_eliminated.py`.

---

## Pillar 4 — Information Capture (RAG + Bloomberg Commentary + Google Trends)

### Task 4.1: Bloomberg Commentary & Multi-Format Inbox Collector
**Files:**
- Create: `src/rag/ingestion/collectors/__init__.py`
- Create: `src/rag/ingestion/collectors/bloomberg_commentary.py`
- Test: `tests/unit/test_rag_information_capture.py`

- [ ] **Step 1**: Write failing tests for idempotent `.pdf`/`.txt`/`.md`/`.eml` ingestion, SHA-256 dedup, entity/asset tagging, and structured Barclays/GS/BofA CTA positioning extraction.
- [ ] **Step 2**: Implement `src/rag/ingestion/collectors/bloomberg_commentary.py`.
- [ ] **Step 3**: Verify `pytest tests/unit/test_rag_information_capture.py -k bloomberg -v` passes.

### Task 4.2: Google Trends Collector (Time Series + RAG Narratives)
**Files:**
- Create: `src/rag/ingestion/collectors/google_trends_collector.py`
- Test: `tests/unit/test_rag_information_capture.py`

- [ ] **Step 1**: Write failing tests for CSV import + Parquet LKG cache, search-interest surge z-scores, dual export (Lead-Lag DataFrame + RAG chunks), and fail-closed 429 handling.
- [ ] **Step 2**: Implement `src/rag/ingestion/collectors/google_trends_collector.py`.
- [ ] **Step 3**: Verify `pytest tests/unit/test_rag_information_capture.py -k trends -v` passes.

### Task 4.3: Dense Embeddings Upgrade, Corpus Seeding & Cross-Workflow Wiring
**Files:**
- Modify: `src/rag/retrieval/vector_store.py`, `src/rag/retrieval/hybrid_search.py`, `src/dash_app/tabs/research_rag_tab.py`, `src/dash_app/tabs/cta_analysis_tab.py`
- Create: `scripts/ingest_rag_corpus.py`
- Test: `tests/unit/test_rag_information_capture.py`

- [ ] **Step 1**: Write failing tests for DuckDB `embedding` migration, 3-way RRF retrieval, corpus seeding (`> 0` chunks), and Information Capture Hub UI rendering (`allow_nan=False`).
- [ ] **Step 2**: Implement embedding migration, 3-way RRF, corpus seeder CLI, and UI integrations.
- [ ] **Step 3**: Run full verification gate (`pytest` across all 4 new suites + `python verify_issues_eliminated.py` `8/8`, `60/60` tabs).

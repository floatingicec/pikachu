# Pikachu Backtesting Framework Unification & Hardening Design Spec

**Date**: 2026-12-24  
**Branch**: `backtest-unification-v3` (branched from `master` commit `2580ded1`)  
**Source Audit**: [backtesting_framework_audit.md](file:///C:/Users/carso/.gemini/antigravity/brain/0289deee-74b6-45e0-a7b8-f16d98177f75/backtesting_framework_audit.md)  
**Status**: Approved by user

---

## 1. Purpose & Scope

Stabilize, harden, and unify Pikachu's backtesting stack (`src/backtest/`, 30 modules / 21,357 LOC + Dash UI/strategy adapters) across **three checkpoint-gated phases** while preserving Pikachu's institutional differentiation in OTC FX Volatility & Exotic Derivatives and maintaining backward-compatible public APIs:

1. **Phase 1 — P0 Stabilization**: Eliminate all 11 P0 crashes, global Point-in-Time (PIT) bypasses, silent optimizer/math corruption, broken UI/handoff contracts, Zero-Mock violations, and broken `src/tests/conftest.py` collection.
2. **Phase 2 — Core Quant, PIT & Metrics Hardening**: Eliminate raw SQL PIT bypasses, surface legacy `available_at IS NULL` warnings in `DataResult`/`RunManifest`/UI, fix remaining P1 lookahead & execution realism bugs, unify all 4 metric calculators onto one canonical kernel, and upgrade statistical validation (Ulcer Index, Newey-West HAC Sharpe SE, full CPCV path distribution, WF warmup bars).
3. **Phase 3 — 3-Layer Convergence & 2-Tier Unification**: Converge all derivatives/rates/barrier backtesters onto Pikachu's Layer 1–3 pricing kernel (`src/pricing/common/`), wrap QuantLib global state in a thread-safe `RLock` context manager, consolidate the 6 siloed engines behind thin backward-compatible facades into **2 clean tiers**, retire `FXOptionStraddleAdapter` on `/backtest`, delegate the DNT sub-tab through Layer 2 FX/Exotics, attach immutable `BacktestRunManifest` provenance, and replace raw `pickle` caches with versioned Parquet + JSON.

---

## 2. Global Constraints (Immutable Across All Phases)

- **Strict Zero-Mock Policy**: Never fabricate prices, implied volatilities (e.g., `1.15 * rv`, `0.001`, `0.08`, `10.0`), synthetic `±20 bps` intraday OHLC bars, artificial `0.94` Sharpe haircuts, or mock histograms (`[5, 10, 15]`). Missing data must fail closed (`NaN` -> skip bar or return explicit `DataStatus.UNAVAILABLE`).
- **Strict JSON Serialization**: All Dash UI components, figures, and stores must serialize with `json.dumps(..., cls=PlotlyJSONEncoder, allow_nan=False)`.
- **Runtime & Safety**:
  - Target Python: `C:\Users\carso\anaconda3\envs\antig\python.exe` (Python 3.10.20).
  - Never modify or touch `src/pricing/rates/fixing_predictor/`.
  - Never kill or restart the live Waitress server on `:8050`.
  - Never spawn concurrent Python processes that import `WindPy`; execute pytest and Python verification commands strictly sequentially.
- **Backward Compatibility**: All public entrypoints (`run_backtest`, `BacktestEngine`, `VectorizedBacktestEngine`, `run_fx_vol_backtest`, `run_fx_vol_portfolio_backtest`, `run_fx_vol_2d_sweep`, `PortfolioBacktester`, `RatesRVBacktester`, `DNTBarrierBacktester`, `run_strategy_matrix`, `EventStudyEngine`) remain importable and callable via thin facades during and after Phase 3.

---

## 3. Target Architecture

### 3.1 Two-Tier Engine Model Over a Shared Spine

Instead of rewriting into an unrelated external framework (losing Pikachu's OTC FX Vol/Exotics moat), the 6 current engines converge onto **two tiers** sharing **one cross-cutting spine**:

1. **Shared Cross-Cutting Spine (`src/backtest/core/` + `src/pricing/common/`)**:
   - **PIT Data Feed**: Enforces `AccessPolicy.BACKTEST` + `knowledge_cutoff` via fixed Python 3.10 `StrEnum` (`src/data/access/types.py`) and `UnifiedDAO` (`src/data/access/query.py`). Eliminates all 3 raw SQL bypasses in `src/data/fx_vol_surface_loader.py`.
   - **Thread-Safe Pricing Kernel**: Consumes Layer 1–3 `MarketEnvironment`, `PricerProtocol`, `ValuationResult`, and `compute_greek_pnl_attribution` from `src/pricing/common/`. Wraps QuantLib global `evaluationDate` and `IndexManager` mutations in `with ql_eval_context(val_date):` protected by a module-level `threading.RLock()`.
   - **Canonical Cost & Metrics Kernel**: Single `CostModel` (bid-ask/VV spread, Almgren-Chriss/slippage, BFIX T/N carry, funding/borrow) and single `PerformanceReport` / `PerformanceMetrics` calculator replacing the 4 diverging Sharpe/Sortino/Calmar calculators (`metrics.py`, `validation.py`, `fx_vol_backtest_engine.py`, `matrix/metrics_adapter.py`).
   - **Reproducibility & Safe Caching**: Every backtest result attaches a JSON-serializable `BacktestRunManifest` (`config_hash`, `snapshot_id`, `knowledge_cutoff`, `git_sha`, `seed`, `pit_warnings`). All persistent caches (`matrix/orchestrator.py`, `event_study_engine.py`) use versioned Parquet + JSON metadata keyed by `(config_hash, dao_max_publish_ts, schema_version)` instead of raw `pickle`.
2. **Tier 1 — Fast Vectorized Research Engine**:
   - `VectorizedBacktestEngine`, Strategy Matrix (`src/backtest/matrix/*`), `VectorizedSweepEngine`, and `FXVolSweep`.
   - Parity-locked against Tier 2 by automated tests asserting `abs(ret_event - ret_vec) < 1e-6` on golden fixtures.
3. **Tier 2 — Institutional Multi-Asset & Derivatives Event Engine**:
   - Unified `Trigger -> Action -> PortfolioState` execution loop (`gs-quant` / LEAN pattern): periodic rolls, Whalley-Wilmott delta-band hedges (preserved under central currency netting), Brownian-bridge barrier knockouts, stop-loss/take-profit, and `LIMIT`/`STOP` fills.
   - Hosts `BacktestEngine` (multi-symbol continuous `target_position`, 1-bar causal lag, configurable leverage/margin policy), `FXVolPortfolioEngine` (33 FX structures + currency delta netting), `PortfolioBacktester` (currency-matched OIS & cross-FX USD conversion), and `DNTBarrierBacktester` (delegating to Layer 2 FX/Exotics pricing with historical IV + time-series carry).

### 3.2 UI & Workflow Contract Alignment
- **`/backtest` Tab**: Keeps its existing layout and sub-tab UX. Retires `FXOptionStraddleAdapter` (`iv = 1.15 * rv`), setting the default strategy to a real spot/macro strategy (`momentum`), removes double slippage + `0.94` Sharpe haircut + hardcoded `[5, 10, 15]` KO histogram, and delegates the DNT sub-tab to the Layer 2 FX/Exotics engine.
- **Strategy Matrix Panel**: Aligns `smx-signal-name` dropdown values 1:1 with `SUPPORTED_SIGNALS` (`tsmom`, `mean_reversion`, `vrp`, `carry_z`, `skew_z`, `fly_z`) and wires `background=True` + working cancel button in Phase 3.
- **`TradeTicket` Handoffs**: Maps digital structures to `"European Digital Call"` / `"European Digital Put"` (accepted by `fx_vol_backtest_engine.py`) and maps `/backtest` strategies exclusively to valid `strategy_options` values (`momentum`, `mean_reversion`, `vol_risk`, `sma_crossover`, etc.).

---

## 4. PIT Governance & Missing-Data Policy

1. **Enum & Gate Fix**: `StrEnum.__str__` returns `str(self.value)` on Python 3.10; `query.py` checks `request.policy == AccessPolicy.BACKTEST` directly.
2. **Legacy `available_at IS NULL` Quarantine**: Historical rows in MariaDB lacking `available_at` (currently 26,672 rows in `daily_prices`) remain readable via `trade_date <= knowledge_cutoff_date` fallback **only when**:
   - `mariadb.py` attaches an explicit `DataWarning(code="PIT_FALLBACK_NULL_AVAILABLE_AT", severity="warning", details={"null_row_count": ...})` to `DataResult.warnings`.
   - Every backtest result propagates those warnings into `BacktestRunManifest.pit_warnings`.
   - All backtest UIs display a visible amber PIT warning badge when unverified fallback rows are present.
   - An explicit `require_verified_pit: bool = False` option lets audited runs fail closed on any `NULL available_at` row.
3. **Missing Implied Vol & Market Data**: Strictly fail-closed — mask leading/missing vol bars as `NaN` and skip cohort entries on missing bars (never fill with `0.001`, `0.08`, or `10.0`).

---

## 5. Canonical Quant Conventions

| Convention | Canonical Rule (Both Tiers) |
| :--- | :--- |
| **Execution Lag** | **1-bar causal lag**: signal computed at bar `t` close executes on bar `t+1` (earning `t -> t+1` return in vectorized and matched 1-bar fill in event engine; parity `< 1e-6`). |
| **Sharpe Ratio** | Arithmetic annualized: `mean(excess_ret) / std(ret, ddof=1) * sqrt(periods_per_year)` (matching PSR/DSR/QuantStats). |
| **Sortino Ratio** | Full-sample downside deviation: `sqrt(mean(min(ret - mar, 0)^2))` (never negative-subset `std`). |
| **Calmar Ratio** | Signed `annualized_return / abs(max_drawdown)` (preserves negative sign when annualized return is negative). |
| **Total Return <= -100%** | Clamped cleanly to `-1.0` annualized return (never complex/NaN). |
| **Drawdown Duration** | Exact consecutive bars strictly below prior peak (no `+1` peak-bar inflation). |
| **100% Win-Rate Profit Factor** | Explicit `float("inf")` in numeric stats (formatted `"∞"` in UI JSON, never `0.0` or `1.0`). |
| **Additional Validation Metrics** | Ulcer Index, Newey-West HAC Sharpe SE (for overlapping cohorts / event studies), full CPCV path distribution, and explicit indicator warmup bars on every OOS walk-forward fold. |
| **Rates Matrix Carry & Rolldown** | Yield-equivalent carry = `(y - f) * dt * 100 / D` (where modified duration `D = T / (1 + y / 100)`). Both yield-move and carry+rolldown use identical DV01 weights (`(1.0, 1.0)` on DV01-neutral slopes; `(w1, w2)` with `w1 + w2 = 1` on butterflies). Zero phantom rolldown on a constant linear curve. |
| **FX Vol & Exotics** | BFIX T/N forward points already incorporate weekend 3-day spot roll (do not multiply by `dt_days = 3` on Mondays). Zero-cost structure stop-loss/TP denominator scales by `max(entry_prem_abs, vega_risk_or_notional_floor)` instead of `1e-6 * notional`. Option expiries use QuantLib JointCalendar `resolve_fx_option_expiry`. Central currency delta netting preserves Whalley-Wilmott band calculation via `suppress_spot_tc=True` without zeroing `spot_tc_bps`. |
| **Leverage & Margin** | Configurable `max_gross_leverage` (default `10.0x` FX/Rates, `1.0x` cash Equities) with margin breach warnings and exact partial-close / short-flip position accounting. |

---

## 6. Phased Delivery & Verification Gates

- **Phase 1 — P0 Stabilization** (*Detailed Plan*: `docs/superpowers/plans/2026-12-24-backtest-phase1-p0-stabilization.md`):
  - Fixes P0-1 through P0-11 + P2-6 (`src/tests/conftest.py`).
  - **Exit Gate**: `test_strategy_matrix_runs_fast_with_valid_rows_and_filters` passes live; Python 3.10 `AccessPolicy.BACKTEST` fail-closed test passes; `run_backtest()` parameter + date-slice tests pass; Rates Matrix flat-curve test produces `0.0 bps` phantom rolldown; offline unit + slippage suites (`122/122+`) pass; `test_idea_generation_workflow.py` passes. **Checkpoint pause for user review.**
- **Phase 2 — Core Quant, PIT & Metrics Hardening** (*Plan authored after Phase 1 sign-off*):
  - Fixes P1-1 through P1-5 (raw SQL removal in `fx_vol_surface_loader.py`, `available_at IS NULL` warning propagation + UI badge, remaining lookahead fixes, 1-bar event/vectorized parity, weekend BFIX T/N, zero-cost stop-loss, JointCalendar expiries, `PortfolioBacktester` cross-FX & TC, `Portfolio` margin/partial-close/limit orders, unified `PerformanceMetrics` + Ulcer/HAC SE/CPCV/WF warmup).
  - **Exit Gate**: Event-vs-Vectorized parity (`< 1e-6`), zero-lookahead shift assertions, weekend T/N & zero-cost stop-loss tests, strict `allow_nan=False` UI JSON checks. **Checkpoint pause for user review.**
- **Phase 3 — 3-Layer Convergence & 2-Tier Unification** (*Plan authored after Phase 2 sign-off*):
  - Fixes P2-1 through P2-5 (thread-safe `ql_eval_context`, Layer 1–3 `src/pricing/common/` convergence across option/rates/barrier backtesters, `FXOptionStraddleAdapter` retirement + DNT delegation to Layer 2, `BacktestRunManifest`, Parquet+JSON caches replacing `pickle`, Strategy Matrix background cancel).
  - **Exit Gate**: Full backtest regression + multi-thread QuantLib concurrency test + strict UI smoke tests. **Final review & merge decision.**

# APAC Rates Fixing Predictor Optimization & Anti-Overfitting Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate look-ahead leakage, financial-math bugs, and Zero-Mock violations in `src/pricing/rates/fixing_predictor/`, ingest deep canonical + public central bank history, and systematically optimize HKD HIBOR (`ON`/`1M`), SGD SORA (`ON`), and THB THOR (`ON`) fixing forecasts and confidence intervals using Pikachu's five canonical validation pillars plus formal multiple-testing and econometric inference gates.

**Architecture:** Rebuilds the 3-stage pipeline around strictly point-in-time (PIT) canonical data (`UnifiedDAO` + keyless HKMA/MAS/FRED + env-keyed BOT backfillers). Stage 1 replaces static ad-hoc weights with causal exponentially-weighted Error-Correction / Ridge anchors using exact discrete CIP (`FXForwardPricer.pip_scale`, `ACT/365` vs `ACT/360`). Stage 2 competes regularized linear, robust Huber, ElasticNet, monotone-constrained LightGBM, quantile LightGBM, and causal Bates-Granger inverse-MSE stacks on strictly lagged microstructure, LERS corridor, and APAC turn/CB-meeting features (`turn_detector.py` / `turn_predictor.py`). Stage 3 replaces synthetic target-leaking trade tapes and fixed `8.5 bps` Gaussian bands with exact residual-volume VWAP updating and online Adaptive Conformal Inference (ACI). Optimization is governed by nested `PurgedWalkForwardCV` (`expanding`, `rolling`, disjoint `kfold`), Politis-Romano stationary block bootstrapping, Multiple Randomized Backtests, causal 3-state HMM / APAC regime & friction stress testing, Moore-neighbor parameter plateau analysis, CSCV PBO, Deflated Sharpe Ratio, Newey-West HAC Diebold-Mariano (HLN), Clark-West nested tests, and Kupiec/Christoffersen interval coverage tests—persisting promoted configs to versioned JSON and exposing an async tearsheet in `/rates` (`tab-fixing-predictor`).

**Tech Stack:** Python 3.10.20 (`C:\Users\carso\anaconda3\envs\antig\python.exe`), NumPy, Pandas, SciPy 1.15.2, Scikit-Learn 1.7.2, LightGBM 4.6.0, Statsmodels 0.14.6, Pydantic v2, Click 8.4.1, Plotly Dash 4.4.0, PyTest.

**Methodology Grounding:**
- Internal canonical standards: `docs/03_methodologies/Backtest_Robustness_Methodology.md`, `CLAUDE.md`, `src/backtest/validation.py`, `src/backtest/optimization.py`, `src/backtest/nfp_validation_engine.py`, `src/backtest/matrix/signal_regime.py`.
- Academic references: Lopez de Prado (2018) *AFML* Ch. 7 (Purged & Embargoed CV); Bailey & Lopez de Prado (2014) PSR/DSR; Bailey et al. (2017) CSCV PBO; Politis & Romano (1992, 1994) Circular/Stationary Block Bootstrap; Diebold & Mariano (1995) + Harvey, Leybourne & Newbold (1997); Clark & West (2007) nested MSPE test; Hansen (2005) SPA / Hansen, Lunde & Nason (2011) MCS; Gibbs & Candès (2021) Adaptive Conformal Inference (ACI); Kupiec (1995) & Christoffersen (1998) interval coverage tests; Bates & Granger (1969) forecast combination.

---

## Baseline Audit: Verified Defects in Current Implementation

All defects below were confirmed via direct code and MariaDB/SQLite canonical inspection on `2026-12-07`:

| Severity | Location | Verified Defect | Impact |
| :--- | :--- | :--- | :--- |
| **CRITICAL** | `backtester.py:76-77` | `train_window_days=120` is accepted and ignored; calls `train_models(start_date, end_date)` on the entire evaluation range before looping over the same dates | 100% in-sample overfitting reported as "walk-forward OOS" |
| **CRITICAL** | `predictor.py:100-102` | `X["lagged_spread"] = df["spread"]` where `spread = fixing_t - policy_rate_t` (`dao.py:191, 252`); `realized_vol_5d/20d` also include contemporaneous day `t` | Direct target leakage into feature matrix `X_t` |
| **CRITICAL** | `dao.py:401-403`, `backtester.py:113` | `_load_recorded_trades()` reads `self._fixing_level_cache[(b, trade_date)]` (future fixing) and generates synthetic morning prints centered on `actual_fix + N(0, 4 bps)` | Future-target leakage into Stage 3 VWAP for SORA & THOR |
| **CRITICAL** | `stage1_anchor.py:38` | Hardcodes `pip_factor = 10000.0` for all pairs when `abs(fwd_points) < 5000`, ignoring `FXForwardPricer.pip_scale("USDTHB") == 100.0` | **100× scaling error** on USD/THB forward points |
| **CRITICAL** | `dao.py:144-203`, `dao_market_data.py:288-373` | Production paths fall back to `np.random.RandomState`, `rng.normal`, `np.sin`, and static constants; `_fetch_internal_dao_observation` & `_fetch_public_api_observation` are empty stubs | Violates `CLAUDE.md` Strict Zero-Mock Policy |
| **HIGH** | `dao.py:62-63`, `dao_market_data.py:30-31, 38-39` | `THOR_ON` maps `fixing` and `policy` to `"THB1M Index"` (should be `TTHORON Index` / `THRP1DAY Index`); `dao_market_data.py` maps `SGD_SORA` to `"MASB3M Index"` instead of `"SIBCSORA Index"`; `HIBOR_ON` maps `fwd_on` to `"HKD1M Curncy"` instead of `"HKDON Curncy"` | Wrong benchmark instruments fetched on Bloomberg |
| **HIGH** | `dao.py:73-75` | `HKMA_API_BASE` points to monthly bulletin instead of daily interbank liquidity API; `MAS_API_BASE` missing `resource_id`; `BOT_API_BASE` uses deprecated `apigw1.bot.or.th` | Public API fallback broken/obsolete |
| **HIGH** | `dao.py:227-230, 255` | `_fetch_bbg_history` never fetches `liq_balance` and hardcodes `liquidity_metric = 45.0` | Dead liquidity feature on live Bloomberg pulls |
| **HIGH** | `stage1_anchor.py:28, 40` | Hardcodes day count `360` (HKD/SGD/THB are `ACT/365`, USD is `ACT/360`); forces `tenor_days == 1` to `30` | Corrupts ON/TN CIP implied rates and turn pricing |
| **HIGH** | `predictor.py:70`, `backtester.py:84` | `shift(1).bfill()` leaks row 0's own fixing into `prior_fixing` | First-bar leakage |
| **HIGH** | `predictor.py:94`, `backtester.py:102` | `delta_fwd_points` hardcoded to `0.0` in training and backtest | Dead feature |
| **HIGH** | `git ls-files` | Only `__init__.py`, `dao_market_data.py`, `stage2_residual.py` are tracked in `master`; 8 other modules (`types.py`, `dao.py`, `stage1_anchor.py`, `stage3_bayesian.py`, `predictor.py`, `backtester.py`, `cli.py`, `dashboard.py`) and `tests/pricing/rates/fixing_predictor/` are untracked | Clean git checkout fails on import |
| **MEDIUM** | `dao.py:156, 323`, `predictor.py:99` | `(d + 1d).month != d.month` misses weekend month-ends; `30 - day` produces `-1` on 31-day months; ignores APAC holiday turns; MAS reserve day uses `dayofyear % 14` | Misaligned turn and reserve-cycle signals |
| **MEDIUM** | `stage3_bayesian.py:59, 141-145` | Hardcoded `base_uncertainty_bps = 8.5` with symmetric Gaussian quantiles | Uncalibrated CIs on fat-tailed asymmetric rate squeezes |
| **MEDIUM** | `backtester.py:129-140, 173` | Zero transaction costs/bid-ask friction; trades vs stale `prior_fix`; `np.std(..., ddof=0)` | Overstated Sharpe and PnL |
| **MEDIUM** | `rates_tab.py`, `dashboard.py` | Not wired into `/rates` (`tab-fixing-predictor`); standalone `dashboard.py` plots flat `center_val` fan with arbitrary `linspace(1.2, 0.4)` decay and runs synchronous backtest per click | UI spec incomplete and misleading |

### Current Canonical DB Coverage Snapshot (`2026-12-07`)

- **Already populated with multi-year depth in `daily_prices`:**
  - FX spot: `USDHKD Curncy` (`1,266` rows, `2023-06-26..2026-12-04`), `USDSGD Curncy` (`4,536` rows, `2015-01-01..2026-12-04`), `USDTHB Curncy` (`4,266` rows, `2015-01-05..2026-12-04`).
  - HKD short forwards: `HKDON Curncy` (`1,275` rows, `2021-12-01..2026-12-04`), `HKDTN Curncy` (`1,306` rows), `HKDSN` (`261` rows), `HKD1M` (`173` rows).
  - Curve rates: `HIHD03M Index` (`2,518` rows), `HDSW2/5/10` (`4,100+` rows), `SDSOA2/5/10` (`2,403+` rows), `THBOS2/5/10` (`1,398+` rows), `USOSFR2/5/10` (`2,007+` rows).
  - `curve_objects`: `HKD-OIS` (`1,334` dates), `HKD-1m` (`1,302` dates), `SGD-OIS` (`1,687` dates, incl. `1M`), `THB-OIS-Onsh` (`1,482` dates, incl. `1W`/`1M`), `USD-OIS` (`8,022` dates, incl. `1W`/`1M`).
- **Missing or short in `daily_prices` (must backfill in Task 2):**
  - `HIHDO/N Index` (`0` rows) & HKMA Aggregate Balance (`0` rows) -> **HKMA keyless Open API** fills daily multi-year history immediately.
  - `HIHD01M Index` (`53` rows, `2026-09-21..2026-12-04`) -> **HKMA keyless Open API** (`hibor_fixing_1m`) + Bloomberg `bdh`.
  - `SIBCSORA Index` (`0` rows) -> **MAS eServices API** (`resource_id=9a0bf149-308c-4bd2-832d-76c8e6cb47ed`) + Bloomberg `bdh`.
  - `TTHORON Index` (`0` rows) & `THRP1DAY Index` (`0` rows) -> **BOT API** (`gateway.api.bot.or.th`, requires `BOT_API_KEY`) + Bloomberg `bdh` (with explicit `DataStatus.DEGRADED` warning if only `THB-OIS-Onsh` `1W` proxy is present, never silently equated to spot THOR without opt-in flag).
  - `SOFRRATE Index` (`60` rows, `2026-09-08..2026-12-03`) -> **FRED public CSV** (`SOFR`, `EFFR`) + Bloomberg `bdh`.
  - `SGDON`/`SGDTN`/`THBON`/`THBTN` Curncy (`0` rows) -> Bloomberg `bdh` backfill; when absent, fall back to `SGD1M`/`THB1M` with explicit `forward_tenor_days=30` and degraded coverage tag.

---

## Global Constraints

- **Strict Zero-Mock Policy (`CLAUDE.md`):** Zero `np.random.normal`, `RandomState`, `np.sin`, or hardcoded dummy series inside `src/pricing/rates/fixing_predictor/`. Insufficient canonical/cached history MUST return `DataStatus.UNAVAILABLE` (with explicit `missing` fields and actionable `DataWarning`). Deterministic test fixtures belong strictly inside `tests/`.
- **Point-In-Time Integrity:** Every feature row `X_t` for benchmark fixing `y_t` must strictly respect local cutoff times and cross-timezone publication lags (`AccessPolicy.BACKTEST` for backtests/optimization, `AccessPolicy.ANALYSIS` for live forecasts).
- **Exact Market Conventions:** Always resolve forward pip divisor via `FXForwardPricer.pip_scale(pair)` (`100.0` for `USDTHB`, `10000.0` for `USDHKD`/`USDSGD`). Use `ACT/365` for HKD/SGD/THB and `ACT/360` for USD SOFR.
- **No Pickle Serialization:** Persist calibrated parameters, fold diagnostics, and gate statuses strictly as human-readable JSON (`config/fixing_predictor_params.json`) and Parquet (`data/cache/rates_fixing/`).
- **Code Standards:** Max function length **50 lines**; project-relative paths via `PROJECT_ROOT` / `pathlib.Path`; `import logging; logger = logging.getLogger(__name__)` (no `print(..., file=sys.stderr)` or `logging.basicConfig`); strict zero-division guards; secrets via `os.getenv` only (`BOT_API_KEY`).
- **UI & Server Safety:** Isolated client state via `dcc.Store(storage_type="session")`, `prevent_initial_call=True` on optimization callbacks, heavy jobs via `TaskManager` worker process. NEVER run `pika restart`, `taskkill /IM python.exe`, or start a local server on port `8050`.
- **Single Python Runtime:** Run all pytest commands with `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest ...`.
- **No Recursive SMB Scans:** Use `git grep` or exact paths; never `Get-ChildItem -Recurse` on `u:\PythonN`.

## Review Focus

1. **Leakage invariance test (mandatory):** Shuffling or injecting a `+500 bps` shock into future rows `df.iloc[t+1:]` (and today's `fixing[t]`) MUST leave feature row `X_t`, anchor `anchor_t`, and walk-forward prediction `y_hat_t` **bit-for-bit identical** (within `1e-12`).
2. **Overlapping-horizon purging:** `HIBOR_1M` embeds a 30-calendar-day forward expectation; verify `purge_gap >= 22` business days is enforced in `PurgedWalkForwardCV` (`expanding`, `rolling`, and `kfold`), while overnight benchmarks (`HIBOR_ON`, `SORA_ON`, `THOR_ON`) enforce `purge_gap >= 2` (plus optional volatility-window purge override).
3. **Multiple-testing accounting:** `deflated_sharpe_ratio` `n_trials` MUST equal the **total** number of candidate `(model_family, hyperparameters)` configurations evaluated across the grid, never `1` or only the fold winners.
4. **Disjoint k-fold safety:** In `mode="kfold"`, features (`diff`, `shift`, `rolling`) are computed strictly causally on the full chronologically ordered series BEFORE removing `[test_start - purge_gap, test_end + embargo_n]`, and training-only transforms (scalers, anchor fits, conformal quantiles) fit strictly on `train_idx`.
5. **THB pip scale & exact CIP:** Verify `USDTHB` with `-20.0` pips (`-0.20` THB) produces realistic annualized implied yield, not `100×` compressed.

---

## Target File Map

```text
src/pricing/rates/fixing_predictor/
├── __init__.py                 # Public exports (consolidated, tracked in git)
├── types.py                    # Domain enums, BenchmarkSpec, MarketObservation, DataStatus-aware Result/Optimization schemas
├── public_feeds.py             # Keyless HKMA / MAS / FRED CSV & env-keyed BOT API fetchers + Parquet cache
├── dao.py                      # Canonical UnifiedDAO + curve_objects + Parquet cache + governed Bloomberg bdh adapter (Zero-Mock)
├── dao_market_data.py          # Thin backward-compatible adapter delegating to UnifiedFixingDAO (Zero-Mock, deprecated warning)
├── features.py                 # Strictly causal PIT alignment, lag shifts, exact discrete CIP, APAC turns, LERS/MAS liquidity transforms
├── stage1_anchor.py            # Fixed-prior, rolling/EWLS-Ridge ECM, and RLS time-varying state-space anchor models + B0-B3 baselines
├── stage2_residual.py          # Competing residual models (RidgeCV, Huber, ElasticNet, Monotone LGBM, Quantile LGBM, Bates-Granger stack)
├── stage3_bayesian.py          # Residual-volume VWAP convergence + online Adaptive Conformal Inference (ACI) interval calibrator
├── predictor.py                # Composite RealTimeFixingPredictor (uses calibrated JSON params when present)
├── statistics.py               # HAC Diebold-Mariano (HLN), Clark-West, MSE/Pinball CSCV PBO, SPA/MCS bootstrap, Kupiec, Christoffersen, Winkler
├── backtester.py               # Purged Walk-Forward (expanding/rolling) & Purged k-Fold backtester with net-of-cost PnL
├── optimizer.py                # Nested walk-forward hyperparameter optimizer, 1D/2D parameter sensitivity + Moore plateau score, promotion gate
├── robustness.py               # Block bootstrap (PnL + paired loss diff), Multiple Randomized Backtests, HMM/APAC regime & friction/cutoff stress
├── artifact_store.py           # Versioned JSON serializer/validator for config/fixing_predictor_params.json + HTML5 tearsheet export
├── cli.py                      # Click CLI: live, backfill, backtest, optimize, validate, stress, export-tearsheet
└── dashboard.py                # Thin wrapper referencing fixing_predictor_view (removes standalone fake fan chart)

src/dash_app/
├── components/fixing_predictor_view.py   # Modular Dash UI builders for /rates tab-fixing-predictor + async TaskManager hooks
└── tabs/rates_tab.py                     # Register dbc.Tab("APAC Fixing Predictor", tab_id="tab-fixing-predictor")

config/
└── fixing_predictor_params.json          # Promoted per-benchmark parameters + audit metadata (generated by optimizer)

tests/pricing/rates/fixing_predictor/
├── conftest.py                           # Deterministic synthetic rates fixtures (strictly confined to tests/)
├── test_fixing_predictor_contracts.py    # Task 1: types, git tracking, Zero-Mock contracts
├── test_public_feeds_and_dao.py          # Task 2: HKMA/MAS/FRED/BOT parsing, Parquet cache, UnifiedDAO, UNAVAILABLE guard
├── test_pit_features_and_cip.py          # Task 3: THB 100x pip scale, ACT/365 vs 360, future-shock leakage invariance, APAC turns
├── test_stage1_stage2_models.py          # Task 4: ECM/RLS anchors, baselines B0-B3, 6 Stage 2 candidates, Bates-Granger blend
├── test_stage3_conformal.py              # Task 5: exact residual-volume VWAP, no target leakage, ACI empirical coverage convergence
├── test_purged_backtester.py             # Task 6: expanding/rolling/kfold purging (22d for HIBOR_1M), leakage invariance, cost-netted PnL
├── test_optimizer_and_stats.py           # Task 7: HAC DM/HLN, Clark-West, MSE CSCV PBO, SPA, Kupiec/Christoffersen, nested WF, plateau score
├── test_robustness_suite.py              # Task 8: stationary bootstrap, Multiple Randomized Backtests, HMM/turn stress, JSON gate promotion
└── test_cli_and_rates_ui.py              # Task 9: Click CLI commands & /rates tab-fixing-predictor layout/callbacks
```

---

## Optimization Methodology Matrix (Pillar-to-Implementation Map)

| Validation Pillar | Repo Primitive Reused | Fixing-Predictor Extension | Pass / Promotion Gate |
| :--- | :--- | :--- | :--- |
| **1. Resampling & Bootstrapping** | `bootstrap_performance_ci` (`src/backtest/validation.py:1493`) | Paired stationary block bootstrap on daily loss diffs ($d_t = e_{\text{model},t}^2 - e_{\text{RW},t}^2$ and $|e_{\text{model},t}| - |e_{\text{RW},t}|$) with auto $b = \lfloor T^{1/3} \rceil$ (`stationary`, `circular_block`, `iid`) | 95% CI upper bound of $\Delta\text{RMSE} < 0$; $P(\text{Sharpe}_{\text{boot}} \le 0) < 0.05$ for trading overlay |
| **2. Purged & Embargoed CV / WF** | `PurgedWalkForwardCV` (`src/backtest/validation.py:46`) | Nested outer/inner WF (`expanding`, `rolling`) + disjoint `kfold`; `purge_gap=2` (ON) / `22` (`HIBOR_1M`), `embargo_pct=0.02`; parameter stability ratio | OOS RMSE $<$ RW (`B0`) & AR(1) (`B3`); IS-to-OOS skill retention $\ge 0.50$; stability $\ge 0.40$ |
| **3. Multiple Randomized Backtests** | Spec in `Backtest_Robustness_Methodology.md` §3 | $M=50\text{--}200$ seeded draws sampling contiguous windows ($L_m \ge 126$ bdays) & benchmark subsets $U_m$, reporting median/IQR/P5/P95 & exclusion counts | $\ge 70\%$ of draws beat RW RMSE; explicit zero-imputation exclusion tally |
| **4. Historical Scenario & Stress** | `compute_causal_hmm_regimes` (`src/backtest/matrix/signal_regime.py:359`) | Causal 3-state HMM (`Low`/`Normal`/`Crisis`) + turn days (ME/QE/YE/LNY/Songkran) + CB decision days + HKD CU bands (`<7.76` / `>7.84`, AggBal `<60bn`) + cost sweep (`0x..5x`) + cutoff latency sweep | Turn-day MAE $<$ RW turn-day MAE; break-even friction $\ge 1.5\times$ baseline bid-ask |
| **5. Parameter Sensitivity (Plateau)** | `build_perturbation_grid`, `compute_plateau_score` (`src/backtest/validation.py:1534, 1569`) | 2D Moore-neighbor heatmaps for both **RMSE Skill** ($1 - \text{RMSE}/\text{RMSE}_{\text{RW}}$) and net Sharpe over `±20%, ±40%` neighborhoods | `plateau_score >= 0.50` (`ROBUST_PLATEAU`); warn on `< 0.25` (`OVERFIT_SPIKE`) |
| **6. Multiple-Testing & Econometrics** | `probabilistic_sharpe_ratio`, `deflated_sharpe_ratio`, `probability_of_backtest_overfitting` (`src/backtest/validation.py`) + `_compute_pbo_from_trials` (`nfp_validation_engine.py:81`) | Exact MSE & Pinball loss CSCV PBO across all $N_{\text{trials}}$; Newey-West HAC DM (HLN small-sample); Clark-West nested test; block-bootstrap Hansen SPA / MCS; Kupiec POF & Christoffersen tests; Winkler score | `CSCV PBO < 0.25`; `DSR >= 0.95` (trading overlay); `CW p < 0.05`; `90% CI coverage` in `[84%, 96%]` & Kupiec $p > 0.05$ |

---

## Phase A — Contracts, Real PIT Data & Math Remediation

### Task 1: Git Tracking Consolidation & DataStatus-Aware Domain Contracts

**Files:**
- Modify: `src/pricing/rates/fixing_predictor/types.py`
- Modify: `src/pricing/rates/fixing_predictor/__init__.py`
- Track in git: `src/pricing/rates/fixing_predictor/{types,dao,stage1_anchor,stage3_bayesian,predictor,backtester,cli,dashboard}.py`
- Create: `tests/pricing/rates/fixing_predictor/conftest.py`
- Create: `tests/pricing/rates/fixing_predictor/test_fixing_predictor_contracts.py`

**Interfaces:**
- Consumes: `src.data.access.types.DataStatus`
- Produces:
  - `BenchmarkSpec` extended with `fx_pair: str`, `base_day_count: int = 360`, `quote_day_count: int = 365`, `default_purge_gap: int` (`2` for ON, `22` for `HIBOR_1M`), `publication_lag_days: int` (`0` for HIBOR/THOR, `1` for SORA), `default_spread_cost_bps: float`.
  - `PredictionResult` extended with `data_status: DataStatus = DataStatus.VALID`, `data_source: DataSourceType`, `warnings: List[str] = Field(default_factory=list)`, `ci_80_lower: Optional[float] = None`, `ci_80_upper: Optional[float] = None`, `model_version: str = "uncalibrated"`.
  - `GateStatus(str, Enum)`: `PASS`, `CAUTION`, `FAIL`, `UNAVAILABLE`.
  - `PromotionDecision(BaseModel)`: `benchmark_id`, `approved: bool`, `overall_status: GateStatus`, `gates: Dict[str, Dict[str, Any]]`, `reasons: List[str]`.
  - Shared `tests/pricing/rates/fixing_predictor/conftest.py` providing deterministic `make_rates_panel(benchmark_id, n_days=400, seed=7)` strictly for unit tests (never imported by `src/`).

- [ ] **Step 1: Write the failing contract test & shared test fixture**

```python
# tests/pricing/rates/fixing_predictor/conftest.py
from __future__ import annotations
import numpy as np
import pandas as pd
import pytest
from src.pricing.rates.fixing_predictor.types import BenchmarkId


def make_rates_panel(
    benchmark_id: BenchmarkId = BenchmarkId.HIBOR_ON,
    n_days: int = 420,
    seed: int = 7,
) -> pd.DataFrame:
    """Deterministic rates panel fixture confined strictly to tests."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-02", periods=n_days, name="date")
    cfg = {
        BenchmarkId.HIBOR_ON: (4.75, 7.80, -18.0, 48.0, 10000.0, 1, 0.045),
        BenchmarkId.HIBOR_1M: (4.75, 7.80, -110.0, 48.0, 10000.0, 30, 0.030),
        BenchmarkId.SORA_ON: (3.40, 1.33, -14.0, 20.0, 10000.0, 1, 0.035),
        BenchmarkId.THOR_ON: (2.25, 34.50, -0.25, 110.0, 100.0, 1, 0.020),
    }[benchmark_id]
    pol0, spot0, fwd0, liq0, _, tenor, sig = cfg
    steps = np.where(np.arange(n_days) > n_days // 2, -0.50, 0.0)
    policy = pol0 + steps
    sofr = 4.85 + steps + rng.normal(0.0, 0.015, n_days)
    spot = spot0 + np.cumsum(rng.normal(0.0, spot0 * 0.0004, n_days))
    if benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
        spot = np.clip(spot, 7.752, 7.848)
    fwd_pts = fwd0 + rng.normal(0.0, abs(fwd0) * 0.08, n_days)
    liq = np.clip(liq0 + np.cumsum(rng.normal(0.0, 0.6, n_days)), 12.0, 200.0)
    is_me = idx.is_month_end.astype(float)
    is_qe = idx.is_quarter_end.astype(float)
    fixing = np.empty(n_days, dtype=float)
    fixing[0] = policy[0] - 0.15
    for t in range(1, n_days):
        liq_push = 0.08 * max(0.0, (45.0 - liq[t - 1]) / 10.0)
        turn = 0.18 * is_qe[t] + 0.06 * is_me[t]
        eq = 0.70 * policy[t - 1] + 0.30 * sofr[t - 1] - 0.15
        fixing[t] = 0.78 * fixing[t - 1] + 0.22 * eq + liq_push + turn + rng.normal(0.0, sig)
    return pd.DataFrame(
        {
            "fixing": fixing,
            "policy_rate": policy,
            "us_sofr": sofr,
            "spot_fx": spot,
            "fwd_points": fwd_pts,
            "fwd_tenor_days": float(tenor),
            "liquidity_metric": liq,
            "ois_1m": fixing + 0.04 + rng.normal(0.0, 0.01, n_days),
            "ois_3m": fixing + 0.08 + rng.normal(0.0, 0.01, n_days),
        },
        index=idx,
    )
```

```python
# tests/pricing/rates/fixing_predictor/test_fixing_predictor_contracts.py
from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.types import (
    BENCHMARK_SPECS,
    BenchmarkId,
    GateStatus,
    PromotionDecision,
)


def test_benchmark_specs_carry_exact_conventions():
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_ON].default_purge_gap == 2
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_1M].default_purge_gap == 22
    assert BENCHMARK_SPECS[BenchmarkId.SORA_ON].publication_lag_days == 1
    assert BENCHMARK_SPECS[BenchmarkId.THOR_ON].fx_pair == "USDTHB"
    for spec in BENCHMARK_SPECS.values():
        assert spec.base_day_count == 360
        assert spec.quote_day_count == 365


def test_promotion_decision_schema():
    dec = PromotionDecision(
        benchmark_id=BenchmarkId.SORA_ON,
        approved=False,
        overall_status=GateStatus.FAIL,
        gates={"pbo": {"value": 0.62, "status": "FAIL"}},
        reasons=["CSCV PBO >= 0.25"],
    )
    assert not dec.approved
    assert dec.overall_status == GateStatus.FAIL
    assert DataStatus.UNAVAILABLE.value == "UNAVAILABLE"
```

- [ ] **Step 2: Run test to verify it fails**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_fixing_predictor_contracts.py -v`
Expected: FAIL (`ImportError: cannot import name 'GateStatus'` / missing attributes on `BenchmarkSpec`).

- [ ] **Step 3: Update `types.py` and `__init__.py` (keep all existing exports intact)**
Add `fx_pair`, `base_day_count`, `quote_day_count`, `default_purge_gap`, `publication_lag_days`, `default_spread_cost_bps` to `BenchmarkSpec` (`HIBOR_ON`: `USDHKD`, purge `2`, lag `0`, cost `0.75` bps; `HIBOR_1M`: `USDHKD`, purge `22`, lag `0`, cost `0.50` bps; `SORA_ON`: `USDSGD`, purge `2`, lag `1`, cost `0.50` bps; `THOR_ON`: `USDTHB`, purge `2`, lag `0`, cost `1.00` bps). Add `GateStatus`, `PromotionDecision`, and `DataStatus`-aware fields to `PredictionResult` (`DataSourceType.FRED_CSV`, `DataSourceType.PARQUET_CACHE`).

- [ ] **Step 4: Run test to verify pass**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_fixing_predictor_contracts.py -v`
Expected: PASS.

- [ ] **Step 5: Stage all previously untracked fixing_predictor files + commit**
```powershell
git add src/pricing/rates/fixing_predictor/ tests/pricing/rates/fixing_predictor/conftest.py tests/pricing/rates/fixing_predictor/test_fixing_predictor_contracts.py
git commit -m "chore(rates): track fixing_predictor modules and add DataStatus/PIT spec contracts"
```

---

### Task 2: Real Multi-Source Public Feeds, Parquet Cache & Zero-Mock Canonical DAO

**Files:**
- Create: `src/pricing/rates/fixing_predictor/public_feeds.py`
- Modify: `src/pricing/rates/fixing_predictor/dao.py`
- Modify: `src/pricing/rates/fixing_predictor/dao_market_data.py`
- Modify: `tests/pricing/test_fixing_predictor_data.py`
- Create: `tests/pricing/rates/fixing_predictor/test_public_feeds_and_dao.py`

**Interfaces:**
- Consumes: `src.data.dao.canonical_connection`, `src.data.unified_dao`, `src.data.access.types.{AccessPolicy, DataResult, DataStatus, DataWarning}`, `src.core.api_bloomberg`
- Produces:
  - `fetch_hkma_daily_liquidity(start_date: date, end_date: date, timeout: float = 15.0) -> pd.DataFrame` (endpoint `https://api.hkma.gov.hk/public/market-data-and-statistics/daily-monetary-statistics/daily-figures-interbank-liquidity`, parses `hibor_overnight`, `hibor_fixing_1m`, `closing_balance` [converted HK$ mn → HK$ bn], `opening_balance`, `disc_win_base_rate`, `cu_weakside`, `cu_strongside`).
  - `fetch_mas_sora_history(start_date: date, end_date: date, timeout: float = 15.0) -> pd.DataFrame` (endpoint `https://eservices.mas.gov.sg/api/action/datastore/search.json?resource_id=9a0bf149-308c-4bd2-832d-76c8e6cb47ed`, paginated, parses `sora`, `comp_sora_1m`, `comp_sora_3m`, `mas_bill_4w` if present).
  - `fetch_fred_rate_csv(series_id: str, start_date: date, end_date: date, timeout: float = 15.0) -> pd.DataFrame` (keyless `https://fred.stlouisfed.org/graph/fredgraph.csv?id=SOFR` / `EFFR`).
  - `fetch_bot_thor_history(start_date: date, end_date: date, api_key: Optional[str] = None, timeout: float = 15.0) -> pd.DataFrame` (`https://gateway.api.bot.or.th/Stat-InterbankTransactionRate/v2/INTRBNK_TXN_RATE` + `/PolicyRate/v3/policy_rate` using `Authorization: os.getenv("BOT_API_KEY")`; raises/returns empty gracefully when key absent).
  - `UnifiedFixingDAO.load_historical_panel(benchmark_id: BenchmarkId, start_date: date, end_date: date, *, policy: AccessPolicy = AccessPolicy.BACKTEST, allow_curve_proxy: bool = False) -> DataResult[pd.DataFrame]` — resolution hierarchy:
    1. Canonical SQL `daily_prices` (+ `curve_objects` for `ois_1w`/`ois_1m`/`ois_3m` tenors only).
    2. Local Parquet cache (`PROJECT_ROOT / "data" / "cache" / "rates_fixing" / f"{benchmark_id.value.lower()}.parquet"`).
    3. Live governed Bloomberg `bdh` (only when `policy != AccessPolicy.BACKTEST` or during explicit `backfill()`).
    4. If core `fixing` series is still absent/too short (`< 10` rows): return `DataResult(data=None, status=DataStatus.UNAVAILABLE, missing=(...), warnings=(...))` — **NEVER generate synthetic random series**.
  - Corrected `BBG_TICKER_MAP`:
    - `HIBOR_ON`: `fixing="HIHDO/N Index"`, `policy="HKBASE Index"`, `sofr="SOFRRATE Index"`, `spot="USDHKD Curncy"`, `fwd_on="HKDON Curncy"`, `fwd_tn="HKDTN Curncy"`, `fwd_1m="HKD1M Curncy"`.
    - `HIBOR_1M`: `fixing="HIHD01M Index"`, same anchors + `fwd_1m="HKD1M Curncy"`.
    - `SORA_ON`: `fixing="SIBCSORA Index"`, `policy="MASB4W Index"`, `sofr="SOFRRATE Index"`, `spot="USDSGD Curncy"`, `fwd_on="SGDON Curncy"`, `fwd_tn="SGDTN Curncy"`, `fwd_1m="SGD1M Curncy"`.
    - `THOR_ON`: `fixing="TTHORON Index"`, `policy="THRP1DAY Index"`, `sofr="SOFRRATE Index"`, `spot="USDTHB Curncy"`, `fwd_on="THBON Curncy"`, `fwd_tn="THBTN Curncy"`, `fwd_1m="THB1M Curncy"`.
  - `UnifiedFixingDAO.get_intraday_trades(...)` returns `[]` unless genuine recorded trade tape exists in local storage — **deletes** `_fixing_level_cache` target-leaking generator completely.
  - `FixingMarketDataAdapter` (`dao_market_data.py`): delegates to `UnifiedFixingDAO`, returns `DataStatus.UNAVAILABLE` metadata when offline (removes `np.random` / `np.sin` synthetic generation in production code).

- [ ] **Step 1: Write failing tests for parsers, ticker map, and Zero-Mock `UNAVAILABLE` behavior**

```python
# tests/pricing/rates/fixing_predictor/test_public_feeds_and_dao.py
import datetime
from unittest.mock import patch
from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.rates.fixing_predictor.dao import BBG_TICKER_MAP, UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.public_feeds import parse_hkma_records, parse_mas_records
from src.pricing.rates.fixing_predictor.types import BenchmarkId


def test_corrected_bloomberg_tickers():
    assert BBG_TICKER_MAP[BenchmarkId.THOR_ON]["fixing"] == "TTHORON Index"
    assert BBG_TICKER_MAP[BenchmarkId.THOR_ON]["policy"] == "THRP1DAY Index"
    assert BBG_TICKER_MAP[BenchmarkId.SORA_ON]["fixing"] == "SIBCSORA Index"
    assert BBG_TICKER_MAP[BenchmarkId.HIBOR_ON]["fwd_on"] == "HKDON Curncy"


def test_parse_hkma_records_scales_balance_to_billions():
    raw = [{
        "end_of_date": "2026-10-02",
        "hibor_overnight": "3.45",
        "hibor_fixing_1m": "3.80",
        "closing_balance": "44800",
        "opening_balance": "45100",
        "disc_win_base_rate": "4.75",
    }]
    df = parse_hkma_records(raw)
    assert abs(df.loc["2026-10-02", "liquidity_metric"] - 44.8) < 1e-6
    assert abs(df.loc["2026-10-02", "hibor_overnight"] - 3.45) < 1e-6


def test_parse_mas_records_extracts_sora():
    raw = [{"end_of_day": "2026-10-02", "sora": "3.1245", "comp_sora_1m": "3.1800"}]
    df = parse_mas_records(raw)
    assert abs(df.loc["2026-10-02", "fixing"] - 3.1245) < 1e-6


def test_dao_returns_unavailable_never_synthetic_when_empty(tmp_path):
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
        res = dao_obj.load_historical_panel(
            BenchmarkId.THOR_ON,
            datetime.date(2025, 1, 1),
            datetime.date(2025, 6, 1),
            policy=AccessPolicy.BACKTEST,
        )
    assert res.status == DataStatus.UNAVAILABLE
    assert res.data is None
    assert len(res.warnings) >= 1


def test_intraday_trades_never_leak_cached_fixing(tmp_path):
    dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
    trades = dao_obj.get_intraday_trades(BenchmarkId.SORA_ON, datetime.date(2026, 10, 2))
    assert trades == []
```

- [ ] **Step 2: Run test to verify it fails**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_public_feeds_and_dao.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `public_feeds.py`, refactor `dao.py` and `dao_market_data.py`**
Every function strictly `<= 50` lines; wrap outbound HTTP calls with explicit timeout, `User-Agent`, circuit-breaker logging, and retry-free failure returning empty DataFrame + warning. Cache fetched series to Parquet with `date32` index normalization (`datetime.date` pushdown). Keep backward-compatible `get_historical_fixings()` delegating to `load_historical_panel()` (returning empty DataFrame on `UNAVAILABLE`, logging `logger.warning`, never random numbers).

- [ ] **Step 4: Run tests (and update `test_fixing_predictor_data.py` to inject canonical fixtures instead of expecting `np.random` mocks)**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_public_feeds_and_dao.py tests/pricing/test_fixing_predictor_data.py -v`
Expected: PASS.

- [ ] **Step 5: Run real historical backfill (non-fatal if offline) & verify row counts**
Check `python -m src.pricing.rates.fixing_predictor.cli backfill` once wired (or quick read-only probe of HKMA/MAS/FRED during implementation) to populate `data/cache/rates_fixing/*.parquet` for genuine multi-year optimization (`2020-01-01` to present).

- [ ] **Step 6: Commit**
```powershell
git add src/pricing/rates/fixing_predictor/public_feeds.py src/pricing/rates/fixing_predictor/dao.py src/pricing/rates/fixing_predictor/dao_market_data.py tests/pricing/rates/fixing_predictor/test_public_feeds_and_dao.py tests/pricing/test_fixing_predictor_data.py
git commit -m "feat(rates): add Zero-Mock canonical DAO and HKMA/MAS/FRED/BOT public feed backfillers"
```

---

### Task 3: Exact Discrete CIP Math & Strictly Causal PIT Feature Pipeline

**Files:**
- Create: `src/pricing/rates/fixing_predictor/features.py`
- Modify: `src/pricing/rates/fixing_predictor/stage1_anchor.py` (update `compute_cip_implied_rate`)
- Create: `tests/pricing/rates/fixing_predictor/test_pit_features_and_cip.py`

**Interfaces:**
- Consumes: `FXForwardPricer.pip_scale` (`src/pricing/fx_forward_pricer.py`), `get_turns_in_interval`, `get_cb_dates_for_pair`, `last_joint_business_day_of_month` (`src/strategies/turn_detector.py`), `_default_prior_bps` (`src/pricing/turn_predictor.py`).
- Produces:
  - `compute_cip_implied_rate(spot_fx, forward_points, tenor_days, us_rate, *, pair="USDHKD", base_day_count=360, quote_day_count=365) -> Optional[float]`:
    $$r_{\text{dom}} = \frac{\text{quote\_dc}}{\Delta t} \left[\frac{S + \text{pts}/\text{pip\_scale}(\text{pair})}{S}\left(1 + \frac{r_{\text{USD}}}{100}\frac{\Delta t}{\text{base\_dc}}\right) - 1\right] \times 100$$
    Preserves `tenor_days == 1` (never coerces to `30`).
  - `build_pit_feature_matrix(df: pd.DataFrame, benchmark_id: BenchmarkId, *, intraday_mode: bool = False) -> Tuple[pd.DataFrame, pd.Series, pd.Series]`:
    Returns `(X_pit, y_fixing, prior_fixing)` with warmup row `0` dropped (NO `.bfill()`!).
    - **PIT lag rules (`intraday_mode=False`, pre-fix morning mode):**
      - `prior_fixing` = `fixing.shift(1)` (for `SORA_ON` before 09:00 SGT cutoff, optional `sora_pre_9am=True` shifts by `2`).
      - `policy_rate_pit` = `policy_rate.shift(1)`.
      - `us_sofr_pit` = `us_sofr.shift(1)` (prior evening HKT release for `T-1` US business day).
      - `spot_fx_pit` = `spot_fx.shift(1)`, `fwd_points_pit` = `fwd_points.shift(1)`.
      - `delta_fwd_points` = `fwd_points.shift(1) - fwd_points.shift(2)` (genuine lagged momentum, never `0.0`!).
      - `liquidity_metric_pit` = `liquidity_metric.shift(1)` (HKMA opening balance for day `T` when available; else prior closing balance `T-1`).
      - `lagged_spread` = `fixing.shift(1) - policy_rate.shift(1)` (STRICTLY lagged — fixes direct target leakage!).
      - `lagged_spread_2d` = `fixing.shift(2) - policy_rate.shift(2)`, `delta_fixing_1d` = `fixing.shift(1) - fixing.shift(2)`.
      - `realized_vol_5d`, `realized_vol_20d`, `realized_vol_60d` = trailing `std(ddof=1)` on **`fixing.diff().shift(1)`** (and spread `.shift(1)`).
      - `cip_implied_pit`, `cip_basis_pit` = `prior_fixing - cip_implied_pit`.
      - `curve_slope_1m_on` = `ois_1m.shift(1) - prior_fixing` (captures front-end CB hike/cut pricing!).
      - **Calendar & APAC Turn features (known deterministically in advance for day `T` — zero leakage!):**
        - `is_month_end_bday` (via `last_joint_business_day_of_month`), `is_month_end_t_minus_1`, `is_post_month_end_reset` (`T+1` mean-reversion!).
        - `is_quarter_end_bday`, `is_year_end_bday`, `is_holiday_turn`, `turn_prior_bps` (from `turn_detector.get_turns_in_interval` + `turn_predictor._default_prior_bps`).
        - `days_to_cb_meeting`, `is_cb_decision_day` (from `get_cb_dates_for_pair`).
        - `bdays_to_month_end` (exact business days remaining, `>= 0`, never `-1`).
        - `day_of_week_sin`, `day_of_week_cos`.
      - **Benchmark-specific structural nonlinear features:**
        - **HKD LERS:** `cu_band_pos = (spot_pit - 7.75) / 0.10`, `cu_weak_hinge = max(0, spot_pit - 7.835)`, `cu_strong_hinge = max(0, 7.765 - spot_pit)`, `inv_log_agg_bal = 1.0 / log(max(liq_pit, 2.0))`, `agg_bal_chg_5d = liq_pit - liq.shift(6)`.
        - **SGD MAS:** exact alternate-Wednesday reserve maintenance period (`2024-01-10` reference anchor, day `1..10`), `is_reserve_end_window` (days 9–10), `is_mas_bill_settlement` (Thursday), `net_liquidity_drain_pit` (`shift(1)`).
        - **THB BOT:** `corridor_spread_lag = prior_fixing - policy_rate_pit`, `repo_vol_z20` (causal 20d z-score of `shift(1)` liquidity).

- [ ] **Step 1: Write failing tests (including mandatory future-shock leakage invariance test!)**

```python
# tests/pricing/rates/fixing_predictor/test_pit_features_and_cip.py
import numpy as np
import pytest
from src.pricing.rates.fixing_predictor.features import build_pit_feature_matrix
from src.pricing.rates.fixing_predictor.stage1_anchor import compute_cip_implied_rate
from src.pricing.rates.fixing_predictor.types import BenchmarkId
from tests.pricing.rates.fixing_predictor.conftest import make_rates_panel


def test_cip_thb_uses_pip_scale_100_not_10000():
    # USDTHB spot=34.50, -5.0 pips (-0.05 THB) on 30d with US SOFR 4.50%
    r = compute_cip_implied_rate(
        spot_fx=34.50, forward_points=-5.0, tenor_days=30, us_rate=4.50,
        pair="USDTHB", base_day_count=360, quote_day_count=365,
    )
    expected = (365.0 / 30.0) * (((34.50 - 0.05) / 34.50) * (1.0 + 0.045 * 30.0 / 360.0) - 1.0) * 100.0
    assert r is not None and abs(r - expected) < 1e-6
    assert r < 3.0  # Old 10000 divisor gave ~4.54%!


def test_cip_preserves_overnight_tenor_one_day():
    r_1d = compute_cip_implied_rate(
        spot_fx=7.80, forward_points=-1.0, tenor_days=1, us_rate=4.50,
        pair="USDHKD", base_day_count=360, quote_day_count=365,
    )
    r_30d = compute_cip_implied_rate(
        spot_fx=7.80, forward_points=-1.0, tenor_days=30, us_rate=4.50,
        pair="USDHKD", base_day_count=360, quote_day_count=365,
    )
    assert r_1d is not None and r_30d is not None
    assert abs(r_1d - r_30d) > 0.25


@pytest.mark.parametrize("bm", list(BenchmarkId))
def test_pit_features_invariant_to_contemporaneous_and_future_shocks(bm):
    df = make_rates_panel(bm, n_days=160, seed=11)
    X_clean, _, _ = build_pit_feature_matrix(df, bm)
    probe_idx = X_clean.index[80]

    df_shocked = df.copy()
    df_shocked.loc[probe_idx:, "fixing"] += 5.0
    df_shocked.loc[probe_idx:, "policy_rate"] += 2.0
    df_shocked.loc[probe_idx:, "us_sofr"] += 3.0
    df_shocked.loc[probe_idx:, "fwd_points"] -= 50.0
    df_shocked.loc[probe_idx:, "liquidity_metric"] *= 0.2

    X_shocked, _, _ = build_pit_feature_matrix(df_shocked, bm)
    np.testing.assert_allclose(
        X_clean.loc[probe_idx].to_numpy(dtype=float),
        X_shocked.loc[probe_idx].to_numpy(dtype=float),
        rtol=0.0, atol=1e-12, equal_nan=True,
    )
```

- [ ] **Step 2: Run test to verify it fails**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_pit_features_and_cip.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `features.py` and exact `compute_cip_implied_rate` in `stage1_anchor.py`**
Preserve backward compatibility for existing positional calls (`convention_day_count` alias mapped to `quote_day_count` if explicitly passed, `pair` defaulting to `"USDHKD"`). Ensure `delta_fwd_points` has non-zero variance whenever `fwd_points` moves and `bdays_to_month_end >= 0` everywhere.

- [ ] **Step 4: Run tests to verify pass**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_pit_features_and_cip.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**
```powershell
git add src/pricing/rates/fixing_predictor/features.py src/pricing/rates/fixing_predictor/stage1_anchor.py tests/pricing/rates/fixing_predictor/test_pit_features_and_cip.py
git commit -m "fix(rates): enforce exact discrete CIP with THB pip scaling and strictly causal PIT features"
```

---

## Phase B — Stage 1/2/3 Model Architecture & Conformal Calibration

### Task 4: Adaptive Econometric Stage 1 Anchors, Naive Baselines & Multi-Family Stage 2 Models

**Files:**
- Modify: `src/pricing/rates/fixing_predictor/stage1_anchor.py`
- Modify: `src/pricing/rates/fixing_predictor/stage2_residual.py`
- Create: `tests/pricing/rates/fixing_predictor/test_stage1_stage2_models.py`

**Interfaces:**
- Consumes: `X_pit` from `features.py`
- Produces:
  - **Stage 1 Anchors (`stage1_anchor.py`):**
    - `EconometricAnchorModel` extended with `mode: Literal["fixed_prior", "ewls_ecm", "rls_tvp"]`, `halflife_days: float = 120.0`, `ridge_alpha: float = 10.0`, `.fit(X_train, y_train)`, `.predict_batch(X) -> np.ndarray`.
    - `ewls_ecm` estimates $\Delta r_t = c + \lambda_1 (r_{t-1} - r_{\text{pol},t-1}) + \lambda_2 (r_{t-1} - r_{\text{CIP},t-1}) + \lambda_3 (r_{t-1} - r_{\text{SOFR},t-1}) + \phi \Delta r_{t-1}$ with exponential decay weights $w_i = 0.5^{(T - 1 - i)/h}$ and ridge penalty shrinking toward `fixed_prior`.
    - `rls_tvp` implements Recursive Least Squares with forgetting factor $\beta = 0.5^{1/h}$ for fast regime adaptation across hiking/cutting cycles.
    - `compute_benchmark_baselines(X_pit: pd.DataFrame, y_train: pd.Series, X_train: pd.DataFrame) -> Dict[str, np.ndarray]`: produces `B0_RW` (`prior_fixing`), `B1_POLICY` (`policy_rate_pit`), `B2_CIP` (`cip_implied_pit`), `B3_AR1` (causal OLS AR(1) on `fixing`).
  - **Stage 2 Candidate Registry (`stage2_residual.py`):**
    - `CANDIDATE_FAMILIES = ("zero", "ridge_ecm", "huber", "elastic_net", "lgbm_monotonic", "lgbm_quantile", "stacking_blend")`
    - `MicrostructureResidualPredictor(benchmark_id, model_family="lgbm_monotonic", recency_halflife=None, **hyperparams)`
    - Causal median imputation + `StandardScaler` fit strictly inside `.fit(X_train, y_train)` (for linear families).
    - `lgbm_monotonic` enforces economic monotone constraints (`liquidity_metric_pit: -1`, `inv_log_agg_bal: +1`, `is_quarter_end_bday: +1`, `is_year_end_bday: +1`, `net_liquidity_drain_pit: +1`, `mas_bill_issuance_pressure: +1`, `cu_weak_hinge: +1`) plus strong small-sample regularization (`max_depth in {2,3,4}`, `min_child_samples in {10,20,40}`, `reg_lambda in {1.0,5.0,20.0}`, `subsample=0.8`, `colsample_bytree=0.8`, `objective in {"regression", "huber"}`).
    - `lgbm_quantile` fits `alpha in (0.05, 0.10, 0.50, 0.90, 0.95)` with non-crossing isotonic sort (`np.sort` across quantiles per row) providing direct asymmetric tail forecasts for CQR in Task 5.
    - `stacking_blend` computes **strictly causal** Bates-Granger inverse-MSE convex weights via inner walk-forward OOS residuals over `("ridge_ecm", "huber", "lgbm_monotonic")`, clipped and normalized to $\sum w_k = 1, w_k \ge 0$.
    - Target residual winsorization at causal MAD (`±5.0 × MAD`, floor `50 bps`) optional flag `winsorize_mad` so a single outlier day does not blow up linear slopes (evaluated on **raw unclipped** actuals!).

- [ ] **Step 1: Write failing tests for Stage 1 modes, baselines, and all 7 Stage 2 families**

```python
# tests/pricing/rates/fixing_predictor/test_stage1_stage2_models.py
import numpy as np
import pytest
from src.pricing.rates.fixing_predictor.features import build_pit_feature_matrix
from src.pricing.rates.fixing_predictor.stage1_anchor import (
    EconometricAnchorModel,
    compute_benchmark_baselines,
)
from src.pricing.rates.fixing_predictor.stage2_residual import (
    CANDIDATE_FAMILIES,
    MicrostructureResidualPredictor,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId
from tests.pricing.rates.fixing_predictor.conftest import make_rates_panel


@pytest.mark.parametrize("mode", ["fixed_prior", "ewls_ecm", "rls_tvp"])
def test_stage1_anchor_modes_produce_finite_oos_forecasts(mode):
    df = make_rates_panel(BenchmarkId.HIBOR_ON, n_days=260, seed=3)
    X, y, _ = build_pit_feature_matrix(df, BenchmarkId.HIBOR_ON)
    anc = EconometricAnchorModel(BenchmarkId.HIBOR_ON, mode=mode, halflife_days=90.0)
    anc.fit(X.iloc[:180], y.iloc[:180])
    preds = anc.predict_batch(X.iloc[180:])
    assert preds.shape == (len(X) - 180,)
    assert np.all(np.isfinite(preds))
    assert np.mean(np.abs(preds - y.iloc[180:].to_numpy())) < 0.25


@pytest.mark.parametrize("family", CANDIDATE_FAMILIES)
def test_stage2_candidate_families_fit_and_predict(family):
    df = make_rates_panel(BenchmarkId.SORA_ON, n_days=260, seed=5)
    X, y, prior = build_pit_feature_matrix(df, BenchmarkId.SORA_ON)
    res_y = y - prior
    model = MicrostructureResidualPredictor(
        BenchmarkId.SORA_ON, model_family=family, n_estimators=25, max_depth=3,
    )
    model.fit(X.iloc[:180], res_y.iloc[:180])
    preds = model.predict_batch(X.iloc[180:])
    assert preds.shape == (len(X) - 180,)
    assert np.all(np.isfinite(preds))
    if family == "lgbm_quantile":
        qs = model.predict_quantiles(X.iloc[180:])
        assert np.all(qs[0.05] <= qs[0.50]) and np.all(qs[0.50] <= qs[0.95])


def test_baselines_include_b0_through_b3():
    df = make_rates_panel(BenchmarkId.THOR_ON, n_days=200, seed=9)
    X, y, _ = build_pit_feature_matrix(df, BenchmarkId.THOR_ON)
    b = compute_benchmark_baselines(X.iloc[140:], y.iloc[:140], X.iloc[:140])
    assert set(b.keys()) == {"B0_RW", "B1_POLICY", "B2_CIP", "B3_AR1"}
```

- [ ] **Step 2: Run test to verify failure**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_stage1_stage2_models.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement Stage 1 anchor learners and Stage 2 candidate families**
Keep every function `<= 50` lines; maintain backward compatibility for `predict_observation(obs)` and `calculate_anchor(obs)`.

- [ ] **Step 4: Run tests to verify pass**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_stage1_stage2_models.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**
```powershell
git add src/pricing/rates/fixing_predictor/stage1_anchor.py src/pricing/rates/fixing_predictor/stage2_residual.py tests/pricing/rates/fixing_predictor/test_stage1_stage2_models.py
git commit -m "feat(rates): add EWLS-ECM/RLS Stage 1 anchors and multi-family Stage 2 residual competitors"
```

---

### Task 5: Stage 3 Exact Residual-Volume VWAP Convergence & Adaptive Conformal Inference (ACI)

**Files:**
- Modify: `src/pricing/rates/fixing_predictor/stage3_bayesian.py`
- Modify: `src/pricing/rates/fixing_predictor/predictor.py`
- Create: `tests/pricing/rates/fixing_predictor/test_stage3_conformal.py`

**Interfaces:**
- Produces:
  - `AdaptiveConformalCalibrator` (`stage3_bayesian.py`):
    - Implements Gibbs & Candès (2021) online ACI over normalized nonconformity scores $s_t = |y_t - \hat{y}_t| / \hat{\sigma}_t$ (and signed/CQR scores `[q_lo - y_t, y_t - q_hi]` when quantile predictions are supplied) for target coverages `0.80`, `0.90`, `0.99`.
    - Parameterized by `window: int = 120`, `gamma: float = 0.02` (step size adapting $\alpha_{t+1} = \text{clip}(\alpha_t + \gamma (\alpha - \text{err}_t), 0.002, 0.50)$), and `turn_scale_mult: float` (estimated causally from trailing turn-day vs non-turn residual MAD ratio).
    - Strictly causal `.predict_intervals(point_pred, local_scale, *, is_turn=False, quantiles=None)` + `.update(actual, point_pred, local_scale, *, is_turn=False)`.
  - `BayesianIntradayFilter`:
    - Exact residual-volume VWAP updating when real `trades` exist:
      $$\hat{V}_{\text{tot}} = \max\left(V_{\text{obs}}, \frac{V_{\text{obs}}}{g(\tau)^\kappa + \epsilon} \text{ blended with } V_{\text{hist\_avg}}\right), \quad w(t) = \frac{V_{\text{obs}}}{\hat{V}_{\text{tot}}}$$
      where $g(\tau) \in (0, 1]$ is the intraday diurnal volume completion curve (zero-safe when `trades=[]`, returning `w=0.0`, `vwap_observed=None`).
    - Supports optional `intraday_fx_update_bps` for `HIBOR_ON`/`HIBOR_1M` morning panel quote adjustment without pretending a transaction tape exists.
  - `RealTimeFixingPredictor` updated to build PIT features via `features.py`, support loading promoted JSON config from `config/fixing_predictor_params.json`, and attach `DataStatus` + warnings on every `PredictionResult`.

- [ ] **Step 1: Write failing tests for residual-volume VWAP and ACI coverage convergence**

```python
# tests/pricing/rates/fixing_predictor/test_stage3_conformal.py
import numpy as np
from src.pricing.rates.fixing_predictor.stage3_bayesian import AdaptiveConformalCalibrator


def test_aci_achieves_calibrated_coverage_on_heavy_tailed_residuals():
    rng = np.random.default_rng(42)
    # Student-t(df=3) asymmetric shocks mimicking rate fixing squeezes
    shocks = rng.standard_t(df=3, size=350) * 0.03
    shocks[::21] += 0.14  # month-end upside jumps
    cal = AdaptiveConformalCalibrator(levels=(0.80, 0.90, 0.99), window=90, gamma=0.03)
    hits_90 = []
    for t, eps in enumerate(shocks):
        is_turn = (t % 21 == 0)
        bands = cal.predict_intervals(3.50, local_scale=0.03, is_turn=is_turn)
        if t >= 60:
            lo, hi = bands[0.90]
            hits_90.append(1.0 if lo <= 3.50 + eps <= hi else 0.0)
            assert bands[0.99][0] <= bands[0.90][0] <= bands[0.80][0]
            assert bands[0.80][1] <= bands[0.90][1] <= bands[0.99][1]
        cal.update(actual=3.50 + eps, point_pred=3.50, local_scale=0.03, is_turn=is_turn)
    cov = float(np.mean(hits_90))
    assert 0.84 <= cov <= 0.96, f"Expected ~0.90 coverage, got {cov:.3f}"
```

- [ ] **Step 2: Run test to verify failure**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_stage3_conformal.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `AdaptiveConformalCalibrator`, exact residual-volume VWAP, and update `predictor.py`**
Guard all scale denominators with `max(scale, 1e-4)` (`0.01 bps` floor). Preserve backward-compatible defaults on `BayesianIntradayFilter.update_forecast`.

- [ ] **Step 4: Run tests to verify pass**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_stage3_conformal.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**
```powershell
git add src/pricing/rates/fixing_predictor/stage3_bayesian.py src/pricing/rates/fixing_predictor/predictor.py tests/pricing/rates/fixing_predictor/test_stage3_conformal.py
git commit -m "feat(rates): add Adaptive Conformal Inference calibration and residual-volume VWAP filter"
```

---

## Phase C — Walk-Forward Optimization, Anti-Overfitting Suite & UI/CLI

### Task 6: Leakage-Free Purged Walk-Forward & Disjoint k-Fold Backtest Engine

**Files:**
- Modify: `src/pricing/rates/fixing_predictor/backtester.py`
- Create: `tests/pricing/rates/fixing_predictor/test_purged_backtester.py`

**Interfaces:**
- Consumes: `PurgedWalkForwardCV` (`src/backtest/validation.py:46`), `build_pit_feature_matrix`, `EconometricAnchorModel`, `MicrostructureResidualPredictor`, `AdaptiveConformalCalibrator`, `compute_benchmark_baselines`.
- Produces:
  - `BacktestConfig(BaseModel)`: `cv_mode: Literal["expanding", "rolling", "kfold"] = "expanding"`, `n_splits: int = 5`, `train_window: Optional[int] = None`, `purge_gap: Optional[int] = None` (defaults to `BENCHMARK_SPECS[b].default_purge_gap`), `embargo_pct: float = 0.02`, `anchor_mode: str = "ewls_ecm"`, `anchor_halflife: float = 120.0`, `anchor_alpha: float = 10.0`, `model_family: str = "lgbm_monotonic"`, `model_params: Dict[str, Any] = {}`, `aci_gamma: float = 0.02`, `trade_threshold_bps: float = 1.5`, `cost_bps: Optional[float] = None` (defaults to `spec.default_spread_cost_bps`), `trade_benchmark: Literal["prior_fixing", "cip_implied"] = "prior_fixing"`, `refit_every_bars: Optional[int] = None` (optional bar-by-bar / monthly causal step mode alongside fold-based CV).
  - `BacktestSummaryMetrics` extended with `data_status: DataStatus`, `cv_mode`, `purge_gap`, `embargo_pct`, `rmse_rw_bps`, `rmse_skill_vs_rw` ($1 - \text{RMSE}/\text{RMSE}_{\text{RW}}$), `mae_rw_bps`, `pinball_90_bps`, `winkler_90_bps`, `coverage_80_pct`, `gross_pnl_bps`, `net_pnl_bps`, `cost_bps_per_trade`, `n_trades`, `turnover_pct`, `sharpe_ratio` (`ddof=1`), `quarter_end_mae_bps`, `fold_metrics: List[Dict[str, Any]]`.
  - `FixingBacktester.run_backtest_on_frame(df: pd.DataFrame, benchmark_id: BenchmarkId, config: BacktestConfig) -> Tuple[BacktestSummaryMetrics, pd.DataFrame]` — evaluates on supplied real frame without touching network/DB (enables unit tests, nested CV, and randomized window slicing cleanly).
  - `FixingBacktester.run_backtest(benchmark_id, start_date, end_date, config=None)` — loads via `UnifiedFixingDAO.load_historical_panel(..., policy=AccessPolicy.BACKTEST)`; if `UNAVAILABLE` or rows `< min_required`, returns explicit `DataStatus.UNAVAILABLE` summary + empty DataFrame (never raises fake mock data).
  - Details `res_df` includes: `fold`, `actual_fixing`, `prior_fixing`, `predicted_fixing`, `anchor_rate`, `ml_residual`, `b0_rw`, `b1_policy`, `b2_cip`, `b3_ar1`, `error_bps`, `rw_error_bps`, `abs_error_bps`, `ci_80_lower/upper`, `ci_90_lower/upper`, `ci_99_lower/upper`, `in_80_ci`, `in_90_ci`, `in_99_ci`, `hit_direction`, `signal_bps`, `position` (`-1/0/+1`), `gross_pnl_bps`, `cost_paid_bps`, `net_pnl_bps`, `is_month_end`, `is_quarter_end`, `is_cb_decision_day`.

- [ ] **Step 1: Write failing tests for purged fold separation, 22d `HIBOR_1M` purge, cost-netted PnL, and future-shock invariance**

```python
# tests/pricing/rates/fixing_predictor/test_purged_backtester.py
import numpy as np
import pytest
from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.backtester import BacktestConfig, FixingBacktester
from src.pricing.rates.fixing_predictor.types import BenchmarkId
from tests.pricing.rates.fixing_predictor.conftest import make_rates_panel


@pytest.mark.parametrize("cv_mode", ["expanding", "rolling", "kfold"])
def test_backtester_supports_all_purged_cv_modes(cv_mode):
    df = make_rates_panel(BenchmarkId.HIBOR_ON, n_days=320, seed=14)
    cfg = BacktestConfig(
        cv_mode=cv_mode, n_splits=4, train_window=100,
        model_family="ridge_ecm", cost_bps=0.75,
    )
    summary, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)
    assert summary.data_status == DataStatus.VALID
    assert summary.purge_gap == 2
    assert summary.net_pnl_bps <= summary.gross_pnl_bps + 1e-9
    assert len(detail) > 100


def test_hibor_1m_enforces_22_day_purge_gap_and_zero_future_leakage():
    df = make_rates_panel(BenchmarkId.HIBOR_1M, n_days=360, seed=21)
    cfg = BacktestConfig(cv_mode="expanding", n_splits=4, model_family="ridge_ecm")
    bt = FixingBacktester()
    s1, d1 = bt.run_backtest_on_frame(df, BenchmarkId.HIBOR_1M, cfg)
    assert s1.purge_gap == 22

    # Perturb the final fold's data; earlier folds' OOS predictions must be identical
    cutoff_date = d1[d1["fold"] == 4].index[0]
    df_pert = df.copy()
    df_pert.loc[cutoff_date:, "fixing"] += 4.5
    _, d2 = bt.run_backtest_on_frame(df_pert, BenchmarkId.HIBOR_1M, cfg)
    early_mask = d1["fold"] < 4
    np.testing.assert_allclose(
        d1.loc[early_mask, "predicted_fixing"].to_numpy(),
        d2.loc[early_mask, "predicted_fixing"].to_numpy(),
        rtol=0.0, atol=1e-12,
    )
```

- [ ] **Step 2: Run test to verify failure**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_purged_backtester.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement refactored `backtester.py`**
For each fold `(train_idx, test_idx)` from `PurgedWalkForwardCV(n_splits, purge_gap, embargo_pct, mode)`: assert `set(train_idx).isdisjoint(test_idx)` and minimum gap; fit Stage 1 anchor and Stage 2 residual model strictly on `train_idx`; calibrate initial ACI residual buffer on trailing inner-train residuals (updating causally on `test_idx` in `expanding`/`rolling` modes); compute cost-netted PnL (`cost_bps` charged whenever `position != 0` on daily overnight fix bets).

- [ ] **Step 4: Run tests to verify pass**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_purged_backtester.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**
```powershell
git add src/pricing/rates/fixing_predictor/backtester.py tests/pricing/rates/fixing_predictor/test_purged_backtester.py
git commit -m "feat(rates): replace in-sample backtester with purged walk-forward and k-fold engine"
```

---

### Task 7: Econometric Inference, Nested Walk-Forward Optimizer & Parameter Plateau Analysis

**Files:**
- Create: `src/pricing/rates/fixing_predictor/statistics.py`
- Create: `src/pricing/rates/fixing_predictor/optimizer.py`
- Create: `tests/pricing/rates/fixing_predictor/test_optimizer_and_stats.py`

**Interfaces:**
- Consumes: `probabilistic_sharpe_ratio`, `deflated_sharpe_ratio`, `probability_of_backtest_overfitting`, `build_perturbation_grid`, `compute_plateau_score`, `PurgedWalkForwardCV` (`src/backtest/validation.py`), `_compute_param_stability` pattern (`src/backtest/optimization.py`).
- Produces:
  - **`statistics.py`:**
    - `diebold_mariano_hac(e_model, e_bench, *, horizon=1, power=2, hln_adjust=True) -> Dict[str, float]`: Bartlett kernel Newey-West long-run variance with lag `max(horizon - 1, 0)` + Harvey-Leybourne-Newbold (1997) finite-sample factor $\sqrt{(T + 1 - 2h + h(h-1)/T) / T}$ + Student-$t_{T-1}$ two-sided and one-sided (`model < bench`) $p$-values.
    - `clark_west_test(actual, pred_nested, pred_bench, *, horizon=1) -> Dict[str, float]`: MSPE-adjusted statistic $f_t = (y_t - \hat{y}_{0,t})^2 - [(y_t - \hat{y}_{1,t})^2 - (\hat{y}_{0,t} - \hat{y}_{1,t})^2]$ with HAC variance for nested models (`stage1+2` vs `stage1`, `AR(1)` vs `RW`).
    - `cscv_loss_pbo(loss_matrix: np.ndarray, *, n_subsamples: int = 16, max_combinations: int = 12870) -> Dict[str, Any]`: Bailey et al. (2017) CSCV PBO directly on `(T, N_trials)` squared-error or pinball loss matrix (lower loss = better rank!), returning `pbo`, `logits`, `degradation_slope`, `n_trials`, `gate_status` (`<0.25 PASS`, `0.25-0.50 CAUTION`, `>=0.50 FAIL`).
    - `hansen_spa_bootstrap(loss_matrix, bench_loss, *, n_bootstrap=500, block_size=None, seed=42) -> Dict[str, float]`: stationary block-bootstrap Superior Predictive Ability max-$t$ test controlling data snooping across the whole candidate grid!
    - `kupiec_pof_test(hits_in_band: np.ndarray, nominal_coverage: float) -> Dict[str, float]` (`LR_pof` $\sim \chi^2_1$, $p$-value, empirical coverage).
    - `christoffersen_independence_test(hits_in_band: np.ndarray, nominal_coverage: float) -> Dict[str, float]` (`LR_ind` $\sim \chi^2_1$, `LR_cc = LR_pof + LR_ind` $\sim \chi^2_2$, clustering check so misses don't bunch at quarter-ends!).
    - `winkler_interval_score(actual, lower, upper, alpha: float) -> float` & `pinball_loss(actual, q_pred, q: float) -> float`.
  - **`optimizer.py`:**
    - `DEFAULT_SEARCH_GRID`: compact, theoretically grounded candidate grid (~18–36 configs per benchmark to avoid combinatorial blow-up and keep `n_trials` honest):
      - `anchor_mode in ("fixed_prior", "ewls_ecm", "rls_tvp")`, `anchor_halflife in (60.0, 120.0, 252.0)`
      - `model_family in ("zero", "ridge_ecm", "huber", "elastic_net", "lgbm_monotonic", "stacking_blend")`
      - `lgbm` regularized combos: `max_depth in (2, 3)`, `min_child_samples in (15, 30)`, `reg_lambda in (2.0, 10.0)`, `learning_rate=0.04`, `n_estimators=60`
      - `trade_threshold_bps in (0.75, 1.5, 2.5, 4.0)` (tuned **only** on inner fold for trading overlay, decoupled from RMSE forecast selection!).
    - `run_nested_walk_forward_optimization(df, benchmark_id, *, outer_splits=5, inner_splits=3, cv_mode="expanding", train_window=None, objective="rmse", candidate_configs=None, seed=42) -> NestedWFResult`:
      - Outer folds use `PurgedWalkForwardCV` (`purge_gap = spec.default_purge_gap`).
      - Inside each outer `train_idx`, evaluates **every** candidate config using inner `PurgedWalkForwardCV(n_splits=inner_splits, purge_gap=spec.default_purge_gap)`.
      - Records full `(T_oos, N_trials)` OOS squared-error loss matrix AND net-PnL matrix across all candidates so `cscv_loss_pbo`, `probability_of_backtest_overfitting`, `hansen_spa_bootstrap`, and `deflated_sharpe_ratio(..., n_trials=N_trials)` penalize the **exact** number of trials searched!
      - Stitches strictly uncontaminated outer-fold winner forecasts into one continuous OOS audit tape; computes IS-to-OOS skill retention ratio and `param_stability` (`n_changes`, `stability_ratio`, `unique_param_sets`, `most_common_params`).
    - `run_parameter_sensitivity_2d(df, benchmark_id, base_config, param_x, param_y, *, x_vals=None, y_vals=None) -> Dict[str, Any]`:
      - Defaults to `build_perturbation_grid` (`±20%, ±40%`) around `base_config`.
      - Calls `compute_plateau_score` on **both** the `rmse_skill_matrix` (`1 - RMSE/RMSE_RW`) and the `net_sharpe_matrix`, returning heatmap matrices + plateau statuses + spike warning flags.

- [ ] **Step 1: Write failing tests for statistical tests, nested WF, and 2D plateau score**

```python
# tests/pricing/rates/fixing_predictor/test_optimizer_and_stats.py
import numpy as np
from src.pricing.rates.fixing_predictor.backtester import BacktestConfig
from src.pricing.rates.fixing_predictor.optimizer import (
    run_nested_walk_forward_optimization,
    run_parameter_sensitivity_2d,
)
from src.pricing.rates.fixing_predictor.statistics import (
    christoffersen_independence_test,
    clark_west_test,
    cscv_loss_pbo,
    diebold_mariano_hac,
    hansen_spa_bootstrap,
    kupiec_pof_test,
    winkler_interval_score,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId
from tests.pricing.rates.fixing_predictor.conftest import make_rates_panel


def test_dm_hac_and_clark_west_detect_superior_forecast():
    rng = np.random.default_rng(1)
    y = rng.normal(0.0, 1.0, 250)
    pred_bench = np.zeros_like(y)
    pred_good = 0.45 * y + rng.normal(0.0, 0.25, 250)
    dm = diebold_mariano_hac(y - pred_good, y - pred_bench, horizon=1)
    cw = clark_west_test(y, pred_good, pred_bench, horizon=1)
    assert dm["dm_stat"] < -2.0 and dm["p_value_one_sided"] < 0.025
    assert cw["cw_stat"] > 2.0 and cw["p_value_one_sided"] < 0.025


def test_cscv_loss_pbo_and_spa_on_pure_noise_trials():
    rng = np.random.default_rng(99)
    # 12 noise trials with identical true expected loss -> PBO should be high (~0.5), SPA non-sig
    loss_mat = rng.chisquare(df=1, size=(160, 12))
    pbo_res = cscv_loss_pbo(loss_mat, n_subsamples=8)
    assert 0.0 <= pbo_res["pbo"] <= 1.0 and pbo_res["n_trials"] == 12
    spa = hansen_spa_bootstrap(loss_mat, bench_loss=np.ones(160), n_bootstrap=200, seed=99)
    assert spa["p_value"] > 0.05


def test_kupiec_and_christoffersen_and_winkler():
    hits = np.array([1] * 90 + [0] * 10, dtype=int)  # clustered misses!
    kup = kupiec_pof_test(hits, nominal_coverage=0.90)
    chr_res = christoffersen_independence_test(hits, nominal_coverage=0.90)
    assert kup["p_value"] > 0.50       # unconditional 90% matches
    assert chr_res["p_value_ind"] < 0.01  # catches clustered violations!
    ws = winkler_interval_score(np.array([1.0, 2.0]), np.array([0.5, 0.5]), np.array([1.5, 1.5]), alpha=0.10)
    assert ws > 1.0


def test_nested_wf_and_sensitivity_smoke():
    df = make_rates_panel(BenchmarkId.HIBOR_ON, n_days=340, seed=7)
    grid = [
        BacktestConfig(anchor_mode="fixed_prior", model_family="zero"),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=60.0, model_family="ridge_ecm"),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="huber"),
        BacktestConfig(anchor_mode="ewls_ecm", anchor_halflife=120.0, model_family="lgbm_monotonic",
                       model_params={"n_estimators": 20, "max_depth": 2, "min_child_samples": 15}),
    ]
    res = run_nested_walk_forward_optimization(
        df, BenchmarkId.HIBOR_ON, outer_splits=3, inner_splits=2, candidate_configs=grid,
    )
    assert res.n_trials == 4
    assert res.dsr["n_trials"] == 4
    assert 0.0 <= res.loss_pbo["pbo"] <= 1.0
    assert 0.0 <= res.param_stability["stability_ratio"] <= 1.0

    sens = run_parameter_sensitivity_2d(
        df, BenchmarkId.HIBOR_ON, grid[1],
        param_x="anchor_halflife", param_y="anchor_alpha",
        x_vals=[60.0, 120.0, 180.0], y_vals=[1.0, 10.0, 50.0],
    )
    assert sens["skill_matrix"].shape == (3, 3)
    assert "plateau_status" in sens["skill_plateau"]
```

- [ ] **Step 2: Run test to verify failure**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_optimizer_and_stats.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `statistics.py` and `optimizer.py`**
Reuse `src.backtest.validation` directly for PSR, DSR, Sharpe-CSCV PBO, `build_perturbation_grid`, and `compute_plateau_score`. Ensure `n_trials` is never silently reset to `1`. Keep every function `<= 50` lines.

- [ ] **Step 4: Run tests to verify pass**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_optimizer_and_stats.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**
```powershell
git add src/pricing/rates/fixing_predictor/statistics.py src/pricing/rates/fixing_predictor/optimizer.py tests/pricing/rates/fixing_predictor/test_optimizer_and_stats.py
git commit -m "feat(rates): add HAC DM/CW/SPA/CSCV statistics, nested walk-forward optimizer, and plateau sensitivity"
```

---

### Task 8: Block Bootstrap, Multiple Randomized Backtests, Stress Testing & Versioned JSON Promotion

**Files:**
- Create: `src/pricing/rates/fixing_predictor/robustness.py`
- Create: `src/pricing/rates/fixing_predictor/artifact_store.py`
- Create: `tests/pricing/rates/fixing_predictor/test_robustness_suite.py`

**Interfaces:**
- Consumes: `bootstrap_performance_ci` (`src/backtest/validation.py:1493`), `compute_causal_hmm_regimes` (`src/backtest/matrix/signal_regime.py:359`), `export_html_tearsheet` patterns (`src/backtest/validation.py`), `BacktestConfig`, `FixingBacktester`, `PromotionDecision`.
- Produces:
  - **`robustness.py`:**
    - `run_paired_loss_bootstrap(e_model, e_bench, *, method="stationary", n_bootstrap=1000, block_size=None, confidence=0.95, seed=42) -> Dict[str, Any]`: stationary / circular-block / IID bootstrap CIs for `rmse_model`, `rmse_diff = rmse_model - rmse_bench`, `mae_diff`, `skill_vs_bench`, and `prob_worse_than_bench` (returns `data_status="UNAVAILABLE"` if `< 20` obs).
    - `run_pnl_bootstrap(daily_net_pnl_bps, *, method="stationary", n_bootstrap=1000, seed=42) -> Dict[str, Any]`: scales bps to decimal return units and delegates directly to `bootstrap_performance_ci`.
    - `run_multiple_randomized_backtests(panels: Dict[BenchmarkId, pd.DataFrame], configs: Dict[BenchmarkId, BacktestConfig], *, n_draws=60, min_window_days=126, max_window_days=252, seed=42) -> Dict[str, Any]`: implements Pillar 3 from `Backtest_Robustness_Methodology.md` §3 — deterministic seeded draws of contiguous chronological windows + random benchmark subsets, strict zero-imputation exclusion tally, returning median/IQR/P5/P95/worst slice and `pct_beats_rw` / `pct_positive_sharpe`.
    - `run_regime_and_scenario_stress(detail_df: pd.DataFrame, raw_df: pd.DataFrame, benchmark_id: BenchmarkId) -> Dict[str, Any]`:
      - Causal 3-state Gaussian HMM slicing (`Low`, `Normal`, `Crisis`) via `compute_causal_hmm_regimes`.
      - Calendar/turn slicing (`Normal`, `Month-End`, `Quarter-End`, `Year-End`, `Post-ME Reset`, `CB Decision Day`, `Holiday Turn`).
      - HKD LERS corridor slicing (`Strong < 7.765`, `Interior`, `Weak > 7.835`; `AggBal < 60bn` vs `>= 60bn`).
      - Named macro regime windows (2020–2021 ZIRP, 2022–2023 Hiking Shock, 2023–2024 Terminal Plateau, 2024–2026 Cutting Cycle) when covered by dataset dates.
    - `run_friction_stress_sweep(detail_df: pd.DataFrame, base_cost_bps: float, multipliers=(0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0)) -> Dict[str, Any]`: computes net PnL, net Sharpe, DSR, and exact linear-interpolated **break-even cost (bps)** where net Sharpe crosses `0.0`.
    - `evaluate_promotion_gates(wf_res, sens_res, loss_boot, stress_res, *, min_obs=120) -> PromotionDecision`: enforces:
      - `sample_size`: `n_obs >= min_obs`
      - `rmse_skill`: `rmse_skill_vs_rw > 0.0` (`PASS`), else `FAIL`
      - `clark_west`: `p_value_one_sided < 0.05` (`PASS`), `< 0.10` (`CAUTION`), else `FAIL`
      - `cscv_loss_pbo`: `< 0.25` (`PASS`), `0.25..0.50` (`CAUTION`), `>= 0.50` (`FAIL`)
      - `plateau_stability`: `>= 0.50` (`PASS`), `0.25..0.50` (`CAUTION`), `< 0.25` (`FAIL`)
      - `ci90_coverage`: `84% <= cov <= 96%` and Kupiec $p > 0.05$ (`PASS`)
      - `trading_dsr`: informational / trading-overlay gate `>= 0.95` (`PASS`), `0.50..0.95` (`CAUTION`), `< 0.50` (`FAIL`)
      - `randomized_wf`: `pct_beats_rw >= 0.70` (`PASS`)
  - **`artifact_store.py`:**
    - `save_calibrated_params(benchmark_id, config, decision, metrics_snapshot, path=DEFAULT_PARAMS_PATH)` — atomic JSON write (`.tmp` → `os.replace`) including `schema_version`, `updated_utc`, `git_sha`, `data_range`, `promoted: bool`. Never overwrites a previously promoted `PASS` entry with a `FAIL` entry unless `force=True`!
    - `load_calibrated_params(benchmark_id, path=DEFAULT_PARAMS_PATH) -> Optional[Dict[str, Any]]`.
    - `export_fixing_html_tearsheet(report_bundle, output_path) -> Path`: standalone offline HTML5 audit report with gate badges, KPI summary, regime matrix, friction table, and SVG error/equity charts.

- [ ] **Step 1: Write failing tests for all Pillar 1/3/4/promotion-gate & atomic JSON store functions**

```python
# tests/pricing/rates/fixing_predictor/test_robustness_suite.py
from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.artifact_store import (
    load_calibrated_params,
    save_calibrated_params,
)
from src.pricing.rates.fixing_predictor.backtester import BacktestConfig, FixingBacktester
from src.pricing.rates.fixing_predictor.robustness import (
    run_friction_stress_sweep,
    run_multiple_randomized_backtests,
    run_paired_loss_bootstrap,
    run_regime_and_scenario_stress,
)
from src.pricing.rates.fixing_predictor.types import BenchmarkId, GateStatus, PromotionDecision
from tests.pricing.rates.fixing_predictor.conftest import make_rates_panel


def test_paired_loss_bootstrap_unavailable_below_20():
    res = run_paired_loss_bootstrap([0.01] * 10, [0.02] * 10)
    assert res["data_status"] == DataStatus.UNAVAILABLE.value


def test_multiple_randomized_backtests_reproducible_and_tracks_exclusions():
    panels = {
        BenchmarkId.HIBOR_ON: make_rates_panel(BenchmarkId.HIBOR_ON, n_days=300, seed=1),
        BenchmarkId.SORA_ON: make_rates_panel(BenchmarkId.SORA_ON, n_days=40, seed=2),  # too short
    }
    cfgs = {b: BacktestConfig(model_family="ridge_ecm", n_splits=3) for b in panels}
    r1 = run_multiple_randomized_backtests(panels, cfgs, n_draws=12, min_window_days=140, seed=42)
    r2 = run_multiple_randomized_backtests(panels, cfgs, n_draws=12, min_window_days=140, seed=42)
    assert r1["median_rmse_skill"] == r2["median_rmse_skill"]
    assert r1["excluded_benchmarks"] == ["SORA_ON"]


def test_regime_and_friction_stress_sweep():
    df = make_rates_panel(BenchmarkId.HIBOR_ON, n_days=300, seed=17)
    cfg = BacktestConfig(model_family="ridge_ecm", n_splits=4, cost_bps=0.5)
    _, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)
    stress = run_regime_and_scenario_stress(detail, df, BenchmarkId.HIBOR_ON)
    assert "hmm_regimes" in stress and "calendar_subgroups" in stress
    fric = run_friction_stress_sweep(detail, base_cost_bps=0.5)
    assert len(fric["sweep"]) == 7
    assert fric["sweep"][-1]["net_pnl_bps"] <= fric["sweep"][0]["net_pnl_bps"] + 1e-9


def test_artifact_store_protects_promoted_config_from_failed_overwrite(tmp_path):
    p = tmp_path / "fixing_params.json"
    cfg_good = BacktestConfig(model_family="ridge_ecm", anchor_halflife=90.0)
    dec_pass = PromotionDecision(
        benchmark_id=BenchmarkId.HIBOR_ON, approved=True,
        overall_status=GateStatus.PASS, gates={}, reasons=[],
    )
    save_calibrated_params(BenchmarkId.HIBOR_ON, cfg_good, dec_pass, {"rmse_bps": 4.1}, path=p)

    cfg_bad = BacktestConfig(model_family="zero", anchor_halflife=30.0)
    dec_fail = PromotionDecision(
        benchmark_id=BenchmarkId.HIBOR_ON, approved=False,
        overall_status=GateStatus.FAIL, gates={}, reasons=["PBO fail"],
    )
    save_calibrated_params(BenchmarkId.HIBOR_ON, cfg_bad, dec_fail, {"rmse_bps": 9.9}, path=p)
    loaded = load_calibrated_params(BenchmarkId.HIBOR_ON, path=p)
    assert loaded is not None and loaded["config"]["model_family"] == "ridge_ecm"
```

- [ ] **Step 2: Run test to verify failure**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_robustness_suite.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `robustness.py` and `artifact_store.py`**
Every function `<= 50` lines; pure JSON (zero `pickle`); escape HTML text via `html.escape`.

- [ ] **Step 4: Run tests to verify pass**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_robustness_suite.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**
```powershell
git add src/pricing/rates/fixing_predictor/robustness.py src/pricing/rates/fixing_predictor/artifact_store.py tests/pricing/rates/fixing_predictor/test_robustness_suite.py
git commit -m "feat(rates): add block bootstrap, randomized backtests, HMM/friction stress suite, and JSON artifact store"
```

---

### Task 9: CLI Extension & Async `/rates` UI Sub-Tab (`tab-fixing-predictor`)

**Files:**
- Modify: `src/pricing/rates/fixing_predictor/cli.py`
- Create: `src/dash_app/components/fixing_predictor_view.py`
- Modify: `src/dash_app/tabs/rates_tab.py` (register `dbc.Tab(label="APAC Fixing Predictor", tab_id="tab-fixing-predictor")`)
- Modify: `src/pricing/rates/fixing_predictor/dashboard.py` (delegate rendering to `fixing_predictor_view.py`, remove fake flat fan chart)
- Create: `tests/pricing/rates/fixing_predictor/test_cli_and_rates_ui.py`

**Interfaces:**
- Consumes: `UnifiedFixingDAO`, `RealTimeFixingPredictor`, `FixingBacktester`, `run_nested_walk_forward_optimization`, `run_parameter_sensitivity_2d`, `robustness.*`, `artifact_store.*`, `src.dash_app.app.app`, `TaskManager` (if running async optimization jobs).
- Produces:
  - **CLI (`python -m src.pricing.rates.fixing_predictor.cli`):**
    - `backfill --benchmark ALL --start 2020-01-01` (pulls HKMA/MAS/FRED/BOT + Bloomberg if available into `data/cache/rates_fixing/`).
    - `live --benchmark ALL [--json-out]` (prints `DataStatus` badge + point forecast + conformal 80%/90%/99% CIs + waterfall components).
    - `backtest --benchmark HIBOR_ON --cv-mode expanding --splits 5 --cost-bps 0.75`.
    - `optimize --benchmark ALL --cv-mode expanding --promote` (runs nested WF + CSCV PBO + DSR + DM/CW + SPA + sensitivity plateau + bootstrap + randomized slices; writes `config/fixing_predictor_params.json` only if promotion gates pass).
    - `stress --benchmark HIBOR_ON` (HMM regimes + APAC turn subgroups + friction break-even table).
    - `export-tearsheet --benchmark HIBOR_ON --out outputs/fixing_hibor_on_tearsheet.html`.
  - **Dash UI (`/rates` → `tab-fixing-predictor`):**
    - Benchmark selector (`HIBOR_ON`, `HIBOR_1M`, `SORA_ON`, `THOR_ON`), CV mode selector (`expanding` / `rolling` / `kfold`), date range & cost multiplier controls, explicit `DataStatus` freshness/provenance badge (warning alert on `UNAVAILABLE`/`DEGRADED`).
    - Sub-panels (client-scoped `dcc.Store(id="fp-results-store", storage_type="session")`, `prevent_initial_call=True` on Run Optimization button):
      1. **Live Forecast & ACI Interval Card** + **Microstructure Waterfall Attribution Chart** (`Prior → Policy/ECM → CIP Basis → Liquidity → Turn/CB → Stage 2 ML → VWAP Update`).
      2. **Walk-Forward OOS Chart** (`Actual` vs `Predicted` vs `Random Walk B0` + shaded Conformal 90% band + fold boundary vertical lines + cumulative net-of-cost PnL).
      3. **Anti-Overfitting Gate Badges** (`DM/HLN`, `Clark-West`, `Hansen SPA`, `CSCV Loss PBO`, `DSR`, `Kupiec/Christoffersen`, `Plateau Score`, `Randomized WF %`).
      4. **2D Parameter Sensitivity Heatmap** (RMSE Skill & Net Sharpe with peak/Moore-neighbor annotation) + **Block Bootstrap Distribution Histogram**.
      5. **Regime & Friction Stress Tables** (HMM `Low`/`Normal`/`Crisis`, APAC turns, HKD LERS corridor, cost multiplier `0x–5x` curve & break-even bps) + **Export HTML5 Tearsheet** button.

- [ ] **Step 1: Write failing tests for CLI subcommands and `/rates` `tab-fixing-predictor` layout**

```python
# tests/pricing/rates/fixing_predictor/test_cli_and_rates_ui.py
from click.testing import CliRunner
from src.pricing.rates.fixing_predictor.cli import cli
from src.dash_app.tabs.rates_tab import layout as rates_layout, render_rates_content


def test_cli_registers_optimization_subcommands():
    runner = CliRunner()
    res = runner.invoke(cli, ["--help"])
    assert res.exit_code == 0
    for cmd in ("live", "backfill", "backtest", "optimize", "stress", "export-tearsheet"):
        assert cmd in res.output


def test_rates_tab_includes_fixing_predictor_subtab():
    root = rates_layout()
    assert "tab-fixing-predictor" in str(root)
    content = render_rates_content("tab-fixing-predictor")
    text = str(content)
    assert "fp-benchmark-select" in text
    assert "fp-results-store" in text
    assert "fp-run-opt-btn" in text
```

- [ ] **Step 2: Run test to verify failure**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/test_cli_and_rates_ui.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `cli.py`, `src/dash_app/components/fixing_predictor_view.py`, wire `rates_tab.py` and `dashboard.py`**
Follow existing `rates_tab.py` dark-theme conventions and keep every builder function `<= 50` lines. Ensure `render_rates_content("tab-fixing-predictor")` returns fast (<50ms) with zero synchronous optimization on tab switch.

- [ ] **Step 4: Run full fixing-predictor test suite & verify**
Run: `& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m pytest tests/pricing/rates/fixing_predictor/ tests/pricing/test_fixing_predictor_data.py -v`
Expected: 100% PASS, zero warnings about synthetic fallback or leakage.

- [ ] **Step 5: Run end-to-end live backfill + optimization benchmark run (record empirical OOS numbers before committing promoted JSON)**
```powershell
& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m src.pricing.rates.fixing_predictor.cli backfill --benchmark ALL --start 2020-01-01
& "C:\Users\carso\anaconda3\envs\antig\python.exe" -m src.pricing.rates.fixing_predictor.cli optimize --benchmark ALL --cv-mode expanding --promote
```
Record per-benchmark OOS RMSE (bps), MAE (bps), RMSE Skill vs RW, Clark-West $p$-value, CSCV Loss PBO, Plateau Score, 90% ACI coverage, and promotion verdict (`PASS`/`CAUTION`/`FAIL`). Do NOT force-promote any benchmark whose data is `UNAVAILABLE` or whose gates `FAIL`.

- [ ] **Step 6: Commit**
```powershell
git add src/pricing/rates/fixing_predictor/cli.py src/pricing/rates/fixing_predictor/dashboard.py src/dash_app/components/fixing_predictor_view.py src/dash_app/tabs/rates_tab.py tests/pricing/rates/fixing_predictor/test_cli_and_rates_ui.py
git commit -m "feat(rates,ui): add fixing predictor optimization CLI and /rates tab-fixing-predictor"
```

---

## Plan Self-Review Checklist

- **Spec & Methodology Coverage:** Covers all 5 validation pillars from `docs/03_methodologies/Backtest_Robustness_Methodology.md` (1: Resampling/Bootstrap in Task 8; 2: Purged/Embargoed Walk-Forward & k-Fold in Tasks 6–7; 3: Multiple Randomized Backtests in Task 8; 4: Historical Scenario/HMM/Friction Stress in Task 8; 5: Parameter Sensitivity & Moore Plateau in Task 7) plus Pillar 6 (PSR/DSR/CSCV PBO) and forecasting-specific tests (HAC DM/HLN, Clark-West, Hansen SPA, Kupiec, Christoffersen, Winkler, ACI).
- **Root-Cause Defect Coverage:** Every critical/high/medium defect in the baseline audit (in-sample `train_models`, unshifted `lagged_spread`, target-leaking `_load_recorded_trades`, 100× THB pip scaling, ACT/365 vs ACT/360, `tenor_days=1` coercion, wrong THOR/SORA tickers, obsolete HKMA/MAS/BOT endpoints, Zero-Mock violations, dead `delta_fwd_points`, untracked git files, unwired `/rates` UI) maps directly to a concrete task with a reproducing test.
- **Zero-Placeholder Check:** No `TBD`/`TODO` stubs; exact file paths, verified repo helper signatures, exact Python runtime, and runnable test blocks included in every task.
- **Type Consistency:** `BenchmarkId`, `BacktestConfig`, `BacktestSummaryMetrics`, `GateStatus`, `PromotionDecision`, `DataStatus`, and `DataResult` names and fields match across Tasks 1–9.

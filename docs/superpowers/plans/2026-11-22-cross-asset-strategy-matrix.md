# Cross-Asset Multi-Horizon Strategy Backtest Matrix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an institutional, engine-first Cross-Asset Multi-Horizon Strategy Backtest Matrix (`1W / 2W / 1M / 3M`) covering FX Spot/Carry/Momentum, Fixed- and Floating-Strike FX Options across moneyness (Unhedged & Daily Delta-Hedged + DNT), and Duration-Neutral/50-50 Rates Slopes & Flies, then mount one shared Dash UI panel at both `/strategy-matrix` and a sub-tab inside `/backtest`.

**Architecture:** Phase 1 builds a decoupled, zero-Dash Python package `src/backtest/matrix/` with single-batch `UnifiedDAO` loading, a vectorized Garman-Kohlhagen pricer parity-tested against `src/pricing/ql_opt.py`, causal signal/HMM regime tagging, three independent asset-class runners, and a disk-cached orchestrator producing one unified risk-normalized + native-unit comparison table. Phase 2 adds an idempotent Bloomberg real-data backfill script and mounts one reusable Dash component (`src/dash_app/components/strategy_matrix_panel.py`) on `/strategy-matrix` and `/backtest`.

**Tech Stack:** Python 3.10+, NumPy, SciPy, Pandas, QuantLib (parity verification + DNT), UnifiedDAO (`src.data.unified_dao`), Plotly Dash / DBC / DiskcacheManager, Pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-22-cross-asset-strategy-matrix-design.md`

## Global Constraints

- **DAO-First:** All market data access must go through `src.data.unified_dao` (zero raw SQL or hardcoded local CSV reads in application code).
- **Strict Zero-Mock Policy:** Missing series or insufficient history (`< max(20, H)` rows) must emit `data_status = "UNAVAILABLE"` with an actionable message; never generate synthetic random walks, sine waves, or hardcoded price dictionaries.
- **Fixed-Strike Default:** FX options default to `strike_mode = "fixed"` (absolute strike $K$ locked at inception $t_0$, held fixed through expiry $t_0 + H$); `strike_mode = "floating"` re-centers strikes every `roll_days` $\in \{1, 5, 10, 21\}$ at live MTM minus closing/opening TC.
- **Native + Risk-Normalized Metrics:** Every table row carries explicit native desk units (`%`, `% notional`, `bps`) alongside 10%-target-vol annualized metrics (`Ann. Return`, `Sharpe`, `Sortino`, `Calmar`, `Max DD`, `DSR`).
- **Code Standards:** Max function length ≤ 50 lines; project-relative paths via `pathlib.Path`; stdlib `logging.getLogger(__name__)`; TDD with reproducing tests for every module; never restart Waitress via `taskkill` or `pika restart`.
- **Zero-Lookahead:** All entry signals and HMM regime tags at $t_0$ must strictly use observations at timestamps $\le t_0$.

## Review Focus

- **Calendar-variance inversion (`w_1M < w_1W`):** When raw historical 1W vol spikes above 1M vol, 2W total-variance interpolation must clamp $w_{2W} \ge w_{1W}$ and record provenance without raising a `math domain error` (pinned in Task 1).
- **Near-expiry / extreme-spot GK edge cases ($\tau \le 10^{-8}$ or deep OTM wings):** Vectorized GK pricer and strike solver must return exact intrinsic payoff, finite binary delta (`0`/`±1`), and never emit `NaN`/`Inf` (pinned in Task 2).
- **Zero-loss or single-trade signal slices:** Strict signal filters producing 0 losses or $<3$ trades must return JSON-safe metrics (`payoff_ratio = None`, `sharpe = 0.0`, `dsr = 0.0`) with zero `NaN`/`Inf` (pinned in Task 3).
- **Floating roll window $\ge$ holding horizon (`roll_days >= H`):** Passing `roll_days=21` on a `1W (5d)` horizon must collapse cleanly to fixed-strike hold-to-expiry without looping or double-charging TC (pinned in Task 5).
- **Dual UI mount isolation (`/strategy-matrix` vs `/backtest`):** Mounting the shared `smx-*` panel inside `/backtest` must preserve all existing `/backtest` component IDs (`bt-symbol`, `pb-trades-store`, `dnt-backtest-btn`) and cause zero duplicate callback registrations (pinned in Task 9).

---

### Task 1: Core Contracts & UnifiedDAO Data Loader

**Files:**
- Create: `src/backtest/matrix/types.py`
- Create: `src/backtest/matrix/data_loader.py`
- Test: `tests/backtest/matrix/test_data_loader.py`

**Interfaces:**
- Consumes: `src.data.unified_dao`, `src.data.access.types.AccessPolicy`, `src.pricing.fx_forward_pricer.FXForwardPricer.pip_scale`
- Produces:
  - `HORIZON_SPECS: dict[str, tuple[int, float]]` (`"1W": (5, 7/365)`, `"2W": (10, 14/365)`, `"1M": (21, 30/365)`, `"3M": (63, 91/365)`)
  - Dataclasses in `types.py`: `MatrixConfig`, `StrategyWindowRow`, `StrategyDetail`, `MatrixRunResult`, `FXPairDataset`, `RatesCurveDataset`, `MatrixMarketBundle`
  - `load_matrix_market_bundle(config: MatrixConfig, *, dao_client=unified_dao) -> MatrixMarketBundle`
  - `interpolate_2w_vol(vol_1w: pd.Series, vol_1m: pd.Series) -> tuple[pd.Series, pd.Series]` (returns `(vol_2w, was_clamped)`)

- [ ] **Step 1: Write failing tests in `tests/backtest/matrix/test_data_loader.py`**

```python
import datetime as dt
import numpy as np
import pandas as pd
import pytest

from src.backtest.matrix.types import HORIZON_SPECS, MatrixConfig
from src.backtest.matrix.data_loader import (
    interpolate_2w_vol,
    load_matrix_market_bundle,
    resolve_fx_vol_aliases,
)


def test_horizon_specs_match_spec():
    assert HORIZON_SPECS["1W"][0] == 5
    assert HORIZON_SPECS["2W"][0] == 10
    assert HORIZON_SPECS["1M"][0] == 21
    assert HORIZON_SPECS["3M"][0] == 63


def test_interpolate_2w_vol_handles_normal_and_inverted_variance():
    idx = pd.bdate_range("2025-01-01", periods=3)
    v1w = pd.Series([8.0, 25.0, 10.0], index=idx)  # day 2: inverted w_1M < w_1W
    v1m = pd.Series([10.0, 8.0, 10.0], index=idx)
    v2w, clamped = interpolate_2w_vol(v1w, v1m)
    assert np.all(np.isfinite(v2w))
    assert 8.0 < v2w.iloc[0] < 10.0
    assert bool(clamped.iloc[1]) is True
    assert v2w.iloc[1] > 0.0
    assert np.isclose(v2w.iloc[2], 10.0, atol=1e-6)


def test_missing_series_emits_unavailable_without_mocking():
    class _EmptyMarket:
        def history(self, **kwargs):
            return type("R", (), {"data": pd.DataFrame(), "status": "UNAVAILABLE"})()
    class _EmptyRef:
        def instruments(self):
            return type("R", (), {"data": pd.DataFrame({"symbol": []})})()
    class _StubDAO:
        market = _EmptyMarket()
        reference = _EmptyRef()
        datasets = type("D", (), {"load": staticmethod(lambda *a, **k: type("R", (), {"data": pd.DataFrame()})())})()

    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 1),
        end_date=dt.date(2025, 6, 30),
        fx_pairs=["EURUSD"],
        rates_curves=["USD_SOFR"],
    )
    bundle = load_matrix_market_bundle(cfg, dao_client=_StubDAO())
    assert bundle.fx["EURUSD"].data_status == "UNAVAILABLE"
    assert bundle.rates["USD_SOFR"].data_status == "UNAVAILABLE"
    assert len(bundle.warnings) >= 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backtest/matrix/test_data_loader.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.backtest.matrix'`

- [ ] **Step 3: Implement `src/backtest/matrix/types.py` and `src/backtest/matrix/data_loader.py`**

Implement:
- `types.py`: `HORIZON_SPECS`, default universes (`DEFAULT_FX_PAIRS = ("EURUSD", "USDJPY", "GBPUSD", "USDCNH", "USDKRW")`, `DEFAULT_RATES_CURVES = ("USD_SOFR", "USD_UST", "EUR_ESTR", "SGD_SORA")`), `MatrixConfig` with defaults matching the spec (`strike_mode="fixed"`, `floating_roll_days=5`, `moneyness_mode="delta"`, `hedge_mode="both"`, `fly_weight_mode="duration_neutral"`, `entry_mode="unconditional"`, `sampling_mode="non_overlapping"`, `target_vol=0.10`, `spot_tc_bps=2.0`, `em_spot_tc_bps=5.0`, `option_tc_vol_pts=0.15`, `rates_tc_bps=0.5`), plus `StrategyWindowRow`, `StrategyDetail`, `MatrixRunResult`, `FXPairDataset`, `RatesCurveDataset`, `MatrixMarketBundle`.
- `data_loader.py`:
  - `resolve_fx_vol_aliases(pair: str, available_symbols: set[str]) -> dict[str, str]` mapping each `(tenor, quote_type)` (`1W/2W/1M/3M` × `ATM/25R/25B/10R/10B`) to the canonical ticker present in `reference.instruments()` (checking both `EURUSDV1W Curncy` and `EURV1W Curncy` style aliases).
  - `interpolate_2w_vol(vol_1w, vol_1m)` using total variance $w(T) = (\sigma/100)^2 T$ linearly interpolated between $T_{1W}=7/365$ and $T_{1M}=30/365$ at $T_{2W}=14/365$, clamping $w_{2W} = \max(w_{2W}, w_{1W})$ on calendar inversions.
  - `load_matrix_market_bundle(config, dao_client=unified_dao)`: checks `dao_client.reference.instruments()` first so only existing DB symbols are batch-queried (never triggering 15s Wind/Bloomberg timeouts on absent tickers), loads FX spot, forward points (computing implied $r_d - r_f$ via `FXForwardPricer.pip_scale`), vol smiles, USD OIS anchor (`USOSFR1 Curncy` / `USGG3M Index`), and rates curves (`USD_SOFR`, `USD_UST`, `USD_BEI`, `EUR_ESTR`, `SGD_SORA`, `JPY_TONA`, `GBP_SONIA`, `AUD_SWAP`). Tags `data_provenance` (`"Full 5-Pt Smile"`, `"3-Pt Smile"`, `"ATM+25R"`, `"ATM Only"`, `"+ 2W Var-Interp"`) and sets `data_status = "UNAVAILABLE"` when required series are missing.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backtest/matrix/test_data_loader.py -v`
Expected: PASS (all 3 tests pass)

- [ ] **Step 5: Commit**

```bash
git add src/backtest/matrix/types.py src/backtest/matrix/data_loader.py tests/backtest/matrix/test_data_loader.py
git commit -m "feat(matrix): add core contracts and UnifiedDAO market data loader"
```

---

### Task 2: Vectorized Garman-Kohlhagen Pricer & Smile Calibration

**Files:**
- Create: `src/backtest/matrix/gk_pricer.py`
- Test: `tests/backtest/matrix/test_gk_pricer.py`

**Interfaces:**
- Consumes: `scipy.stats.norm`, `numpy`; parity-checked in tests against `src.pricing.ql_opt.FXOptionPricer.solve_strike_for_delta` and QuantLib `AnalyticEuropeanEngine`
- Produces:
  - `gk_price_and_greeks(spot, strike, tau, rd, rf, vol, is_call) -> dict[str, np.ndarray]` returning `{"price", "delta", "gamma", "vega", "theta"}` (vectorized arrays or scalars; `price` in quote currency per 1 base unit; `delta` is spot delta $e^{-r_f \tau}\Phi(\pm d_1)$)
  - `malz_smile_vol(delta_call, atm_vol, rr25, bf25, rr10=None, bf10=None) -> np.ndarray` (decimal vol floored at `0.005`)
  - `solve_strike_from_delta(spot, tau, rd, rf, atm_vol, rr25, bf25, target_abs_delta, is_call, rr10=None, bf10=None) -> np.ndarray`
  - `reprice_fixed_strike_mtm(spot, fixed_strike, tau, rd, rf, atm_vol, rr25, bf25, is_call, rr10=None, bf10=None) -> dict[str, np.ndarray]` (2-iteration fixed-point mapping fixed $K \to \Delta \to \sigma_{\text{smile}}$)

- [ ] **Step 1: Write failing parity and edge-case tests in `tests/backtest/matrix/test_gk_pricer.py`**

```python
import datetime as dt
import numpy as np
import QuantLib as ql
import pytest

from src.pricing.ql_opt import FXOptionPricer
from src.backtest.matrix.gk_pricer import (
    gk_price_and_greeks,
    malz_smile_vol,
    reprice_fixed_strike_mtm,
    solve_strike_from_delta,
)


def test_gk_pricer_matches_quantlib_within_1e6():
    val_date = dt.date(2025, 6, 2)
    expiry = dt.date(2025, 7, 2)  # 30 days
    tau = 30.0 / 365.0
    spot, rd, rf, vol = 1.0850, 0.045, 0.025, 0.085
    for is_call, opt_type in [(True, "call"), (False, "put")]:
        k_ql = FXOptionPricer.solve_strike_for_delta(
            spot, expiry, val_date, rd, rf, vol, 0.25 if is_call else -0.25,
            option_type=opt_type, delta_type="spot",
        )
        k_vec = float(solve_strike_from_delta(spot, tau, rd, rf, vol, 0.0, 0.0, 0.25, is_call))
        assert abs(k_vec - k_ql) / spot < 1e-5
        res = gk_price_and_greeks(spot, k_vec, tau, rd, rf, vol, is_call)
        assert abs(abs(float(res["delta"])) - 0.25) < 1e-6


def test_gk_pricer_near_expiry_and_extreme_spot_stays_finite():
    res_exp = gk_price_and_greeks(
        spot=np.array([1.10, 0.90]),
        strike=np.array([1.05, 1.05]),
        tau=np.array([0.0, 1e-10]),
        rd=0.04, rf=0.02, vol=0.10, is_call=True,
    )
    assert np.allclose(res_exp["price"], [0.05, 0.0], atol=1e-9)
    assert np.allclose(res_exp["delta"], [1.0, 0.0], atol=1e-6)
    assert all(np.all(np.isfinite(v)) for v in res_exp.values())


def test_reprice_fixed_strike_mtm_tracks_smile_without_changing_strike():
    out = reprice_fixed_strike_mtm(
        spot=1.12, fixed_strike=1.10, tau=15.0 / 365.0,
        rd=0.04, rf=0.02, atm_vol=0.09, rr25=-0.012, bf25=0.004, is_call=True,
    )
    assert float(out["price"]) > 0.02
    assert 0.5 < float(out["delta"]) < 1.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backtest/matrix/test_gk_pricer.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `src/backtest/matrix/gk_pricer.py`**

Keep every function ≤ 50 lines:
- `gk_price_and_greeks`: vectorized standard Garman-Kohlhagen formulas with safe guard for `tau <= 1e-8` (returns intrinsic `max(±(S - K), 0)`, binary delta, zero gamma/vega/theta).
- `malz_smile_vol`: quadratic-delta Malz formula $\sigma(\Delta_c) = \sigma_{\text{ATM}} + 2\text{RR}_{25}(\Delta_c - 0.5) + 16\text{BF}_{25}(\Delta_c - 0.5)^2$; when `rr10` and `bf10` are finite, blend 10D wing curvature smoothly via 5-point cubic spline across `[0.10, 0.25, 0.50, 0.75, 0.90]`, floored at `0.005`.
- `solve_strike_from_delta`: closed-form inversion of spot delta $d_1 = \Phi^{-1}(e^{r_f \tau}\Delta_c)$ using smile vol evaluated at the target call delta ($\Delta_c = \Delta_{\text{target}}$ for call, $\Delta_c = 1 - \Delta_{\text{target}}$ for put; DNS ATM uses $K = F e^{\frac{1}{2}\sigma^2 \tau}$ when `target_abs_delta == 0.50`), returning exact strike $K = S \exp((r_d - r_f + \frac{1}{2}\sigma^2)\tau - \sigma\sqrt{\tau} d_1)$.
- `reprice_fixed_strike_mtm`: runs 2 fixed-point updates mapping fixed $K \to \Delta_c(S, K, \tau, \sigma) \to \sigma_{\text{smile}}(\Delta_c)$ and returns `gk_price_and_greeks` at that smile vol.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backtest/matrix/test_gk_pricer.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/backtest/matrix/gk_pricer.py tests/backtest/matrix/test_gk_pricer.py
git commit -m "feat(matrix): add vectorized Garman-Kohlhagen pricer and smile calibration"
```

---

### Task 3: Zero-Lookahead Signals, Causal HMM Vol Regime & Unified Metrics Adapter

**Files:**
- Create: `src/backtest/matrix/signal_regime.py`
- Create: `src/backtest/matrix/metrics_adapter.py`
- Test: `tests/backtest/matrix/test_signal_and_metrics.py`

**Interfaces:**
- Consumes: `src.risk.cross_asset_vol.fit_gaussian_hmm`, `src.backtest.validation.deflated_sharpe_ratio`, `src.backtest.matrix.types`
- Produces:
  - `compute_causal_signal(series_map: dict[str, pd.Series], signal_name: str, window: int = 20) -> pd.Series` (supported `signal_name`: `"tsmom"`, `"mean_reversion"`, `"vrp"`, `"carry_z"`, `"skew_z"`, `"fly_z"`)
  - `compute_causal_hmm_regimes(vol_series: pd.Series, min_history: int = 60, refit_step: int = 21) -> pd.Series` returning `"Low" | "Normal" | "Crisis"` strictly using data $\le t$
  - `build_strategy_window_row(identity: dict, daily_native_pnl: pd.Series, trades_df: pd.DataFrame, *, target_vol: float = 0.10, n_trials: int = 1, native_unit: str, data_provenance: str) -> tuple[StrategyWindowRow, StrategyDetail]`
  - `slice_detail_by_regime(detail: StrategyDetail, row: StrategyWindowRow, regime: str) -> StrategyWindowRow`

- [ ] **Step 1: Write failing tests in `tests/backtest/matrix/test_signal_and_metrics.py`**

```python
import numpy as np
import pandas as pd

from src.backtest.matrix.signal_regime import compute_causal_hmm_regimes, compute_causal_signal
from src.backtest.matrix.metrics_adapter import build_strategy_window_row


def test_causal_signal_and_hmm_have_zero_lookahead():
    idx = pd.bdate_range("2024-01-01", periods=140)
    rng = np.random.default_rng(7)
    spot = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0, 0.005, len(idx)))), index=idx)
    vol = pd.Series(8.0 + np.abs(rng.normal(0, 2.0, len(idx))), index=idx)

    sig_a = compute_causal_signal({"spot": spot, "iv": vol}, "vrp")
    reg_a = compute_causal_hmm_regimes(vol, min_history=60, refit_step=20)

    # Mutate future values after index 100
    spot_b, vol_b = spot.copy(), vol.copy()
    spot_b.iloc[101:] *= 2.5
    vol_b.iloc[101:] = 45.0
    sig_b = compute_causal_signal({"spot": spot_b, "iv": vol_b}, "vrp")
    reg_b = compute_causal_hmm_regimes(vol_b, min_history=60, refit_step=20)

    pd.testing.assert_series_equal(sig_a.iloc[:101], sig_b.iloc[:101])
    pd.testing.assert_series_equal(reg_a.iloc[:101], reg_b.iloc[:101])


def test_metrics_adapter_handles_zero_loss_and_single_trade_without_nan():
    idx = pd.bdate_range("2025-01-01", periods=10)
    daily = pd.Series([0.0] * 9 + [0.015], index=idx)
    trades = pd.DataFrame([{
        "entry_date": idx[0], "expiry_date": idx[-1], "entry_spot": 1.1, "expiry_spot": 1.12,
        "locked_strikes": "ATM 1.10", "entry_vol": 0.08, "entry_regime": "Normal",
        "gross_pnl": 0.016, "carry_theta_pnl": 0.002, "hedge_pnl": 0.0, "tc_cost": 0.001, "net_pnl": 0.015,
    }])
    identity = dict(
        row_id="test_1", asset_class="FX Spot", instrument="EURUSD", strategy="Long Spot+Carry",
        direction="Long", moneyness="Spot", strike_mode="N/A", hedge_mode="Unhedged",
        window="2W", entry_mode="unconditional", sampling_mode="non_overlapping",
    )
    row, _ = build_strategy_window_row(identity, daily, trades, n_trials=20, native_unit="%", data_provenance="DAO Spot")
    assert row.payoff_ratio is None
    assert np.isfinite(row.sharpe) and np.isfinite(row.dsr) and np.isfinite(row.max_dd_pct)
    assert row.hit_rate_pct == 100.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backtest/matrix/test_signal_and_metrics.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `src/backtest/matrix/signal_regime.py` and `src/backtest/matrix/metrics_adapter.py`**

- `signal_regime.py`:
  - `compute_causal_signal`: strictly backward-looking rolling windows (no `.shift(-k)` or full-sample mean/std).
  - `compute_causal_hmm_regimes`: refits `fit_gaussian_hmm(vol_series.iloc[:t+1], n_states=3)` every `refit_step` days on expanding prefix `[:t+1]` and classifies subsequent days up to the next refit using the fitted emission means/variances (nearest-posterior causal filter — strictly zero future leakage!). Warm-up prefix before `min_history` gets `"Normal"`.
- `metrics_adapter.py`:
  - Scales daily native return series to `target_vol = 0.10` (guarding `ann_vol < 1e-12` → scale `0.0`).
  - Computes `Sharpe`, `Sortino`, `Calmar`, `Max DD (%)`, `DSR` (calling `deflated_sharpe_ratio(daily_native_pnl, n_trials=n_trials)`), `Hit Rate (%)`, `Payoff Ratio` (`avg_win / abs(avg_loss)` or `None` if zero losses), and `Carry/Theta Share (%)`.
  - `slice_detail_by_regime`: filters `detail.trades_df` to `entry_regime == regime` and masks daily equity returns to those trade dates to produce regime-conditioned KPIs instantaneously.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backtest/matrix/test_signal_and_metrics.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/backtest/matrix/signal_regime.py src/backtest/matrix/metrics_adapter.py tests/backtest/matrix/test_signal_and_metrics.py
git commit -m "feat(matrix): add causal signal/HMM regime filter and risk-normalized metrics adapter"
```

---

### Task 4: FX Spot & Carry Multi-Horizon Runner

**Files:**
- Create: `src/backtest/matrix/fx_spot_runner.py`
- Test: `tests/backtest/matrix/test_fx_spot_runner.py`

**Interfaces:**
- Consumes: `types.py`, `signal_regime.py`, `metrics_adapter.py`
- Produces:
  - `run_fx_spot_matrix(pair_ds: FXPairDataset, config: MatrixConfig, n_trials: int = 1) -> tuple[list[StrategyWindowRow], dict[str, StrategyDetail]]`

- [ ] **Step 1: Write failing tests in `tests/backtest/matrix/test_fx_spot_runner.py`**

```python
import datetime as dt
import numpy as np
import pandas as pd

from src.backtest.matrix.types import FXPairDataset, MatrixConfig
from src.backtest.matrix.fx_spot_runner import run_fx_spot_matrix


def test_fx_spot_runner_computes_exact_spot_plus_carry_less_tc():
    idx = pd.bdate_range("2025-01-01", periods=40)
    # Deterministic +1% per 5 business days with +5% annualized carry diff
    spot = pd.Series(1.0 * (1.01 ** (np.arange(40) / 5.0)), index=idx)
    carry = pd.Series(0.05, index=idx)  # rf - rd = +5% ann
    ds = FXPairDataset(pair="EURUSD", spot=spot, carry_diff=carry, rd=pd.Series(0.02, index=idx),
                       rf=pd.Series(0.07, index=idx), vols={}, data_status="VALID", data_provenance="DAO Spot")
    cfg = MatrixConfig(start_date=idx[0].date(), end_date=idx[-1].date(), fx_pairs=["EURUSD"],
                       windows=["1W"], spot_tc_bps=2.0)
    rows, details = run_fx_spot_matrix(ds, cfg)
    long_row = next(r for r in rows if r.strategy == "Long Spot+Carry" and r.window == "1W")
    assert long_row.native_unit == "%"
    assert long_row.native_mean_trade_pnl > 1.0  # >1% spot + ~0.10% carry - 0.02% TC
    assert long_row.hit_rate_pct == 100.0
    assert long_row.row_id in details
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backtest/matrix/test_fx_spot_runner.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `src/backtest/matrix/fx_spot_runner.py`**

Evaluate 5 strategies per `(pair, window)`:
1. `Long Spot+Carry` (`pos = +1`)
2. `Short Spot+Carry` (`pos = -1`)
3. `TSMOM` (`sign` of trailing 20D/60D return at entry $t_0$)
4. `Mean Reversion` (`-sign` of 20D Z-score when $|Z| \ge 1.0$, else `0`)
5. `Carry Direction` (`sign(carry_diff)` at entry $t_0$)
Support both `non_overlapping` (step $H$) and `overlapping` (daily cohort weighted $1/H$), honoring `config.entry_mode` (`unconditional` vs `signal`) and EM vs G10 spot TC (`spot_tc_bps` vs `em_spot_tc_bps`). Emit `UNAVAILABLE` rows if `pair_ds.data_status != "VALID"`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backtest/matrix/test_fx_spot_runner.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/backtest/matrix/fx_spot_runner.py tests/backtest/matrix/test_fx_spot_runner.py
git commit -m "feat(matrix): implement FX spot and carry multi-horizon runner"
```

---

### Task 5: FX Options Runner (Fixed Strike, Floating Strike Roll, Delta-Hedged & DNT)

**Files:**
- Create: `src/backtest/matrix/fx_option_runner.py`
- Test: `tests/backtest/matrix/test_fx_option_runner.py`

**Interfaces:**
- Consumes: `types.py`, `gk_pricer.py`, `signal_regime.py`, `metrics_adapter.py`, `src.backtest.dnt_barrier_backtester.DNTBarrierBacktester`
- Produces:
  - `run_fx_option_matrix(pair_ds: FXPairDataset, config: MatrixConfig, n_trials: int = 1) -> tuple[list[StrategyWindowRow], dict[str, StrategyDetail]]`
  - `simulate_option_cohort(...)` (core fixed-strike & floating-strike path simulator)

- [ ] **Step 1: Write failing tests in `tests/backtest/matrix/test_fx_option_runner.py`**

```python
import numpy as np
import pandas as pd

from src.backtest.matrix.types import FXPairDataset, MatrixConfig
from src.backtest.matrix.fx_option_runner import run_fx_option_matrix


def _make_pair_ds(spot_vals, vol_val=10.0):
    idx = pd.bdate_range("2025-01-02", periods=len(spot_vals))
    spot = pd.Series(spot_vals, index=idx)
    atm = pd.Series(vol_val, index=idx)
    rr = pd.Series(-0.5, index=idx)
    bf = pd.Series(0.3, index=idx)
    vols = {
        "1W": {"ATM": atm, "25R": rr, "25B": bf},
        "1M": {"ATM": atm, "25R": rr, "25B": bf},
    }
    return FXPairDataset(
        pair="EURUSD", spot=spot, carry_diff=pd.Series(0.0, index=idx),
        rd=pd.Series(0.03, index=idx), rf=pd.Series(0.03, index=idx),
        vols=vols, data_status="VALID", data_provenance="Full 3-Pt Smile",
    )


def test_fixed_strike_strangle_locks_strike_and_settles_exact_intrinsic():
    # Spot stays flat at 1.1000 for 25 days -> short 25D strangle expires worthless, keeps full premium - TC
    ds = _make_pair_ds([1.1000] * 25, vol_val=10.0)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(), end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"], windows=["1M"], strike_mode="fixed",
        moneyness_mode="delta", hedge_mode="unhedged", option_tc_vol_pts=0.0, include_dnt=False,
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    short_strangle = next(r for r in rows if r.strategy == "25D Strangle" and r.direction == "Short")
    ledger = details[short_strangle.row_id].trades_df
    assert len(ledger) == 1
    assert ledger["net_pnl"].iloc[0] > 0.0
    assert ledger["expiry_spot"].iloc[0] == 1.1000
    assert "P:" in ledger["locked_strikes"].iloc[0] and "C:" in ledger["locked_strikes"].iloc[0]


def test_floating_strike_rolls_and_collapses_when_roll_days_ge_horizon():
    # Spot trends steadily from 1.10 -> 1.16 over 25 days
    ds = _make_pair_ds(np.linspace(1.10, 1.16, 25), vol_val=10.0)
    cfg_float = MatrixConfig(
        start_date=ds.spot.index[0].date(), end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"], windows=["1M"], strike_mode="floating", floating_roll_days=5,
        hedge_mode="unhedged", option_tc_vol_pts=0.15, include_dnt=False,
    )
    rows_f, details_f = run_fx_option_matrix(ds, cfg_float)
    r_f = next(r for r in rows_f if r.strategy == "ATM Straddle" and r.direction == "Short")
    assert r_f.strike_mode == "Float-5D"
    assert len(details_f[r_f.row_id].trades_df) >= 4  # rolled every 5 days across 21d

    # Edge case: roll_days=21 on 1W (5d) horizon must collapse cleanly to Fixed
    cfg_collapse = MatrixConfig(
        start_date=ds.spot.index[0].date(), end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"], windows=["1W"], strike_mode="floating", floating_roll_days=21,
        hedge_mode="unhedged", include_dnt=False,
    )
    rows_c, _ = run_fx_option_matrix(ds, cfg_collapse)
    r_c = next(r for r in rows_c if r.strategy == "ATM Straddle" and r.direction == "Short")
    assert r_c.strike_mode == "Fixed"


def test_daily_delta_hedged_short_straddle_profits_when_realized_vol_is_zero():
    ds = _make_pair_ds([1.1000] * 25, vol_val=12.0)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(), end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"], windows=["1M"], strike_mode="fixed",
        hedge_mode="delta_hedged", option_tc_vol_pts=0.0, spot_tc_bps=0.0, include_dnt=False,
    )
    rows, _ = run_fx_option_matrix(ds, cfg)
    r = next(r for r in rows if r.strategy == "ATM Straddle" and r.direction == "Short" and r.hedge_mode == "Delta-Hedged")
    assert r.native_mean_trade_pnl > 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backtest/matrix/test_fx_option_runner.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `src/backtest/matrix/fx_option_runner.py`**

Implement clean, modular helpers (each ≤ 50 lines):
- Structure builders for **Delta-Anchored** (`ATM Straddle`, `25D Strangle`, `10D Strangle`, optional `35D/15D Strangle`, `25D Risk Reversal`, `25D Butterfly`, `50D/25D Call Spread`, `50D/25D Put Spread`, `ATM/25D/10D Call & Put`) and **Fixed % OTM** (`ATM`, `±1%`, `±2%`, `±3%`) — both Long & Short sides.
- `simulate_option_cohort`:
  - **Fixed Strike (default):** lock strikes $K_i$ at $t_0$; step daily through $t_0 + 1 \dots t_0 + H - 1$ calling `reprice_fixed_strike_mtm` with unchanged $K_i$ and shrinking $\tau_t$; settle at exact intrinsic payoff on $t_0 + H$.
  - **Floating Strike (`roll_days < H`):** close all legs at live MTM every `roll_days` (paying closing TC) and open fresh constant-maturity-$H$ legs re-centered to current spot & smile (paying opening TC); if `roll_days >= H`, collapse cleanly to `strike_mode = "Fixed"`.
  - **Daily Delta-Hedging:** accumulate $-\Delta_{t-1}^{\text{net}} \cdot (S_t - S_{t-1})/S_{t_0} + \text{hedge\_carry}_t - |\Delta_t - \Delta_{t-1}|\cdot \text{spot\_tc}$ alongside daily option MTM.
- **DNT Corridor Wrapper (`include_dnt=True`):** evaluate `±1.0%, ±1.5%, ±2.0%, ±2.5%` corridors per window using `DNTBarrierBacktester` empirical survival vs analytical Pelsser fair price (both Long & Short DNT) and emit rows into the same `StrategyWindowRow` schema (`native_unit="% notional"`).

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backtest/matrix/test_fx_option_runner.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/backtest/matrix/fx_option_runner.py tests/backtest/matrix/test_fx_option_runner.py
git commit -m "feat(matrix): implement fixed/floating strike FX option and DNT runner"
```

---

### Task 6: Rates Slope & Curvature/Butterfly Multi-Horizon Runner

**Files:**
- Create: `src/backtest/matrix/rates_fly_runner.py`
- Test: `tests/backtest/matrix/test_rates_fly_runner.py`

**Interfaces:**
- Consumes: `types.py`, `signal_regime.py`, `metrics_adapter.py`, `src.pricing.rates.butterfly_engine.ButterflyEngine`
- Produces:
  - `run_rates_fly_matrix(curve_ds: RatesCurveDataset, config: MatrixConfig, n_trials: int = 1) -> tuple[list[StrategyWindowRow], dict[str, StrategyDetail]]`

- [ ] **Step 1: Write failing tests in `tests/backtest/matrix/test_rates_fly_runner.py`**

```python
import numpy as np
import pandas as pd

from src.backtest.matrix.types import MatrixConfig, RatesCurveDataset
from src.backtest.matrix.rates_fly_runner import run_rates_fly_matrix


def test_rates_fly_runner_duration_neutral_vs_equal_50_50_and_carry_roll():
    idx = pd.bdate_range("2025-01-02", periods=50)
    # Upward-sloping static curve (2Y=3.5%, 5Y=4.2%, 10Y=4.6%) -> Receive 5Y belly earns positive carry+roll
    pillars = pd.DataFrame({
        "2Y": np.full(50, 3.50),
        "5Y": np.full(50, 4.20),
        "10Y": np.full(50, 4.60),
    }, index=idx)
    ds = RatesCurveDataset(curve_name="USD_SOFR", pillars=pillars, funding_rate=pd.Series(3.25, index=idx),
                           data_status="VALID", data_provenance="DAO USOSFR")

    cfg_dn = MatrixConfig(start_date=idx[0].date(), end_date=idx[-1].date(),
                          rates_curves=["USD_SOFR"], windows=["1M"], fly_weight_mode="duration_neutral", rates_tc_bps=0.0)
    cfg_eq = MatrixConfig(start_date=idx[0].date(), end_date=idx[-1].date(),
                          rates_curves=["USD_SOFR"], windows=["1M"], fly_weight_mode="equal_50_50", rates_tc_bps=0.0)

    rows_dn, _ = run_rates_fly_matrix(ds, cfg_dn)
    rows_eq, _ = run_rates_fly_matrix(ds, cfg_eq)
    rec_dn = next(r for r in rows_dn if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")
    rec_eq = next(r for r in rows_eq if r.strategy == "2s5s10s Fly" and r.direction == "Receive Belly")

    assert rec_dn.native_unit == "bps"
    assert rec_dn.native_mean_trade_pnl > 0.0  # positive rolldown on concave upward curve
    assert rec_dn.hedge_mode == "DV01-Neutral"
    assert rec_eq.hedge_mode == "Equal 50/50"
    assert rec_dn.native_mean_trade_pnl != rec_eq.native_mean_trade_pnl
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backtest/matrix/test_rates_fly_runner.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `src/backtest/matrix/rates_fly_runner.py`**

Implement:
- Slopes (`2s10s`, `5s30s`, `2s5s` — Steepener & Flattener) and Flies (`2s5s10s`, `2s10s30s`, `5s10s30s`, `1s2s5s`, `3s5s7s` — Receive Belly & Pay Belly), automatically selecting every structure whose pillars exist in `curve_ds.pillars`.
- `duration_neutral` mode uses `ButterflyEngine.compute_duration_weights` on entry yields to compute $(w_1, w_2)$; `equal_50_50` uses $(0.5, 0.5)$.
- Compute daily spot fly MTM change in bps plus linear-interpolated curve rolldown + net funding carry over each step, deducting `rates_tc_bps` per entry. Support both `non_overlapping` and `overlapping` sampling and `entry_mode` (`unconditional` vs `fly_z` signal).

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/backtest/matrix/test_rates_fly_runner.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/backtest/matrix/rates_fly_runner.py tests/backtest/matrix/test_rates_fly_runner.py
git commit -m "feat(matrix): implement duration-neutral and 50/50 rates slope and fly runner"
```

---

### Task 7: Matrix Orchestrator, Horizontal Pivot, Disk Cache & Public Engine API

**Files:**
- Create: `src/backtest/matrix/orchestrator.py`
- Create: `src/backtest/matrix/__init__.py`
- Test: `tests/backtest/matrix/test_orchestrator.py`

**Interfaces:**
- Consumes: all Task 1–6 modules
- Produces:
  - `run_strategy_matrix(config: MatrixConfig, *, dao_client=unified_dao, use_cache: bool = False) -> MatrixRunResult`
  - `build_horizon_pivot(summary_df: pd.DataFrame, metric: str = "sharpe") -> pd.DataFrame` (rows = strategy identity, columns = `1W | 2W | 1M | 3M`)
  - `filter_result_by_regime(result: MatrixRunResult, regime: str) -> pd.DataFrame`
  - `save_matrix_snapshot(result: MatrixRunResult, cache_key: str) -> Path` / `load_matrix_snapshot(cache_key: str) -> MatrixRunResult | None` (writes to `.dash_background_cache/matrix/` with temp-dir fallback on SMB errors)

- [ ] **Step 1: Write failing integration tests in `tests/backtest/matrix/test_orchestrator.py`**

```python
import datetime as dt
import pandas as pd

from src.backtest.matrix import MatrixConfig, build_horizon_pivot, run_strategy_matrix


def test_orchestrator_end_to_end_on_live_dao_starter_subset():
    cfg = MatrixConfig(
        start_date=dt.date(2025, 1, 1),
        end_date=dt.date(2026, 6, 30),
        fx_pairs=["EURUSD"],
        rates_curves=["USD_SOFR"],
        windows=["1W", "2W", "1M", "3M"],
        hedge_mode="both",
        include_dnt=True,
    )
    res = run_strategy_matrix(cfg)
    df = res.summary_df
    assert not df.empty
    assert set(df["asset_class"].unique()) >= {"FX Spot", "FX Options", "Rates"}
    assert set(df["window"].unique()) == {"1W", "2W", "1M", "3M"}
    assert set(df["native_unit"].unique()) >= {"%", "% notional", "bps"}
    # DSR must use total trial count > 1
    assert df["dsr"].notna().all()
    pivot = build_horizon_pivot(df, metric="sharpe")
    assert all(w in pivot.columns for w in ["1W", "2W", "1M", "3M"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backtest/matrix/test_orchestrator.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement `src/backtest/matrix/orchestrator.py` and `src/backtest/matrix/__init__.py`**

- Load `MatrixMarketBundle` once via `load_matrix_market_bundle`.
- Run `fx_spot_runner`, `fx_option_runner`, and `rates_fly_runner` across selected pairs/curves, then recompute cross-matrix `DSR` passing `n_trials = max(1, len(valid_rows))` so multi-window/strike data mining is honestly penalized.
- Implement `build_horizon_pivot`, `filter_result_by_regime`, and JSON/Parquet snapshot caching (`save_matrix_snapshot` / `load_matrix_snapshot`).
- Export public API from `src/backtest/matrix/__init__.py`.

- [ ] **Step 4: Run full Phase 1 engine test suite to verify everything passes**

Run: `pytest tests/backtest/matrix/ -v`
Expected: PASS (all engine unit + live DAO integration tests pass; zero `NaN`s in scoreboard)

- [ ] **Step 5: Commit**

```bash
git add src/backtest/matrix/orchestrator.py src/backtest/matrix/__init__.py tests/backtest/matrix/test_orchestrator.py
git commit -m "feat(matrix): add cross-asset matrix orchestrator, horizon pivot, and snapshot cache"
```

---

### Task 8: Idempotent Real-Data Bloomberg Backfill Script

**Files:**
- Create: `scripts/backfill_matrix_market_data.py`
- Test: `tests/backtest/matrix/test_backfill_script.py`

**Interfaces:**
- Consumes: `src.data.unified_dao`, `src.data.access.types.AccessPolicy`
- Produces:
  - `BACKFILL_TARGETS: dict[str, list[str]]` (`fx_2w_vols`, `fx_smile_wings`, `rates_curves`)
  - `plan_backfill_windows(available_ranges: dict[str, tuple[date, date]], target_start: date, target_end: date) -> list[tuple[str, date, date]]`
  - `run_backfill(dry_run: bool = False, target_start: date = date(2021, 1, 1)) -> dict[str, Any]`

- [ ] **Step 1: Write failing tests in `tests/backtest/matrix/test_backfill_script.py`**

```python
import datetime as dt
from scripts.backfill_matrix_market_data import BACKFILL_TARGETS, plan_backfill_windows


def test_plan_backfill_windows_skips_complete_series_and_targets_gaps():
    start, end = dt.date(2021, 1, 1), dt.date(2026, 11, 20)
    existing = {
        "EURUSDV2W Curncy": (dt.date(2015, 1, 1), dt.date(2026, 11, 20)),
        "JYSOA2 Curncy": (dt.date(2011, 6, 21), dt.date(2026, 6, 19)),
        "USDJPYV2W Curncy": None,
    }
    plan = plan_backfill_windows(existing, start, end)
    syms = {s for s, _, _ in plan}
    assert "EURUSDV2W Curncy" not in syms
    assert "JYSOA2 Curncy" in syms
    assert "USDJPYV2W Curncy" in syms
    assert any("V2W" in s for s in BACKFILL_TARGETS["fx_2w_vols"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/backtest/matrix/test_backfill_script.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `scripts/backfill_matrix_market_data.py` and execute live backfill**

Implement idempotent backfill using `unified_dao.market.history(..., policy=AccessPolicy.INGEST)` (or `AccessPolicy.REFRESH` via existing Bloomberg provider) only on computed missing date ranges; fail gracefully if port `8194` is offline. After tests pass, run `python scripts/backfill_matrix_market_data.py` once to backfill real Bloomberg data into MariaDB and log exact rows ingested.

- [ ] **Step 4: Verify test + backfill run**

Run: `pytest tests/backtest/matrix/test_backfill_script.py -v` and `python scripts/backfill_matrix_market_data.py`
Expected: PASS and real DB coverage summary logged (zero synthetic rows)

- [ ] **Step 5: Commit**

```bash
git add scripts/backfill_matrix_market_data.py tests/backtest/matrix/test_backfill_script.py
git commit -m "feat(matrix): add idempotent Bloomberg real-data backfill script for vol smiles and curves"
```

---

### Task 9: Shared Dash UI Panel, `/strategy-matrix` Route, `/backtest` Sub-Tab & Playwright UAT

**Files:**
- Create: `src/dash_app/components/strategy_matrix_panel.py`
- Create: `src/dash_app/tabs/strategy_matrix_tab.py`
- Modify: `src/dash_app/router.py` (register `"/strategy-matrix": "strategy_matrix_tab"`)
- Modify: `src/dash_app/layout.py` (add `"Strategy Matrix (1W–3M)"` sidebar link + metadata)
- Modify: `src/dash_app/tabs/backtest_tab.py` (wrap existing layout in `dbc.Tabs`: Tab 1 = existing Single/Portfolio/DNT Backtest untouched with all existing IDs; Tab 2 = `Cross-Asset Matrix (1W–3M)` rendering `render_strategy_matrix_panel()`)
- Test: `tests/dashboard/test_strategy_matrix_ui_unit.py`
- Test: `tests/e2e/test_strategy_matrix_ui.py`

**Interfaces:**
- Consumes: `src.backtest.matrix` (`run_strategy_matrix`, `MatrixConfig`, `build_horizon_pivot`, `filter_result_by_regime`, `load_matrix_snapshot`, `save_matrix_snapshot`), `src.backtest.validation.export_html_tearsheet`, `src.dash_app.app` (`app`, `background_callback_manager`)
- Produces:
  - `render_strategy_matrix_panel() -> html.Div` (all IDs prefixed `smx-*`)
  - `layout() -> html.Div` in `src/dash_app/tabs/strategy_matrix_tab.py`

- [ ] **Step 1: Write failing unit test in `tests/dashboard/test_strategy_matrix_ui_unit.py`**

```python
from src.dash_app.router import TAB_MAP
from src.dash_app.tabs import backtest_tab, strategy_matrix_tab


def _collect_ids(node, out=None):
    out = out if out is not None else set()
    if hasattr(node, "id") and node.id is not None:
        out.add(str(node.id))
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            _collect_ids(c, out)
    elif children is not None:
        _collect_ids(children, out)
    return out


def test_router_registers_strategy_matrix_and_backtest_preserves_existing_ids():
    assert TAB_MAP.get("/strategy-matrix") == "strategy_matrix_tab"
    smx_ids = _collect_ids(strategy_matrix_tab.layout())
    assert "smx-run-btn" in smx_ids
    assert "smx-strike-mode" in smx_ids
    assert "smx-floating-roll-days" in smx_ids
    assert "smx-results-table" in smx_ids

    bt_layout = backtest_tab.layout() if callable(backtest_tab.layout) else backtest_tab.layout
    bt_ids = _collect_ids(bt_layout)
    # Existing /backtest IDs must remain completely intact
    for existing_id in ("bt-symbol", "pb-trades-store", "dnt-backtest-btn", "bt-main-tabs"):
        assert existing_id in bt_ids
```

- [ ] **Step 2: Run unit test to verify it fails**

Run: `pytest tests/dashboard/test_strategy_matrix_ui_unit.py -v`
Expected: FAIL with `AssertionError` / `ImportError`

- [ ] **Step 3: Implement shared panel, standalone route, `/backtest` sub-tab, and warm starter snapshot**

Implement:
- `src/dash_app/components/strategy_matrix_panel.py`:
  - Top control card (`smx-start`, `smx-end`, `smx-asset-classes`, `smx-fx-pairs`, `smx-rates-curves`, `smx-windows`, `smx-strike-mode` [`fixed` default / `floating`], `smx-floating-roll-days` [`1/5/10/21`, disabled when `fixed`], `smx-moneyness-mode`, `smx-hedge-mode`, `smx-fly-weights`, `smx-entry-mode`, `smx-signal-name`, `smx-sampling-mode`, `smx-run-btn`, `smx-cancel-btn`).
  - Instant client/cache filter bar (`smx-view-mode` [`Unified Table` / `1W–3M Pivot Heatmap`], `smx-regime-filter` [`All / Low / Normal / Crisis`], `smx-filter-asset`, `smx-filter-window`, `smx-filter-hedge`).
  - Main output: `dash_table.DataTable(id="smx-results-table", row_selectable="single", sort_action="native", filter_action="native")` or Plotly heatmap (`smx-pivot-chart`).
  - Row-click drill-down (`smx-drilldown-container`): Equity & Drawdown curve (Native vs 10%-Vol), HMM Regime breakdown bar chart, `1W vs 2W vs 1M vs 3M` horizon bar chart, Trade Ledger table, plus CSV & HTML5 tearsheet download (`export_html_tearsheet`).
  - Background execution using `@app.callback(..., background=True, manager=background_callback_manager, running=..., cancel=...)` + starter snapshot auto-hydration from `.dash_background_cache/matrix/default_snapshot.json` so cold start is instant (<0.5s).
- `src/dash_app/tabs/strategy_matrix_tab.py`, `router.py`, `layout.py`, and `backtest_tab.py` (tab 1 = existing layout unchanged; tab 2 = lazy-rendered `render_strategy_matrix_panel()` so `smx-*` IDs are never mounted twice simultaneously).
- Warm the starter snapshot once via `run_strategy_matrix(MatrixConfig(), use_cache=True)`.

- [ ] **Step 4: Run unit tests + Playwright E2E UAT (`tests/e2e/test_strategy_matrix_ui.py`)**

Run:
- `pytest tests/dashboard/test_strategy_matrix_ui_unit.py tests/dashboard/test_backtest_portfolio_and_dnt.py tests/backtest/matrix/ -v`
- `pytest tests/e2e/test_strategy_matrix_ui.py -v` (verifying cold-start table + charts on `/strategy-matrix` and `/backtest` tab 2, toggling Fixed vs Floating strike roll window, toggling Regime slice & Horizontal Pivot, clicking a row to inspect equity curve + trade ledger, 0 console errors / 0 NaNs).

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/components/strategy_matrix_panel.py src/dash_app/tabs/strategy_matrix_tab.py src/dash_app/router.py src/dash_app/layout.py src/dash_app/tabs/backtest_tab.py tests/dashboard/test_strategy_matrix_ui_unit.py tests/e2e/test_strategy_matrix_ui.py
git commit -m "feat(ui): mount shared Cross-Asset Strategy Matrix panel at /strategy-matrix and /backtest"
```

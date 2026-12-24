# Backtesting Framework Phase 1 (P0 Stabilization) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate all 11 P0 critical defects plus the broken `src/tests/conftest.py` collection bug across Pikachu's backtesting stack on branch `backtest-unification-v3`, restoring Python 3.10 PIT enforcement, fixing the live Strategy Matrix 2W vol / DNT `OverflowError` crash, repairing optimizer dispatch and Rates Matrix carry/rolldown math, and purging Zero-Mock violations.

**Architecture:** Apply surgical, strictly test-driven fixes in place across the existing DAO PIT gate, Strategy Matrix runners, DNT analytical solver, core `BacktestEngine`/`VectorizedBacktestEngine`, macro adapters, FX Vol Sweep/Portfolio engines, and Dash UI contracts — keeping every existing public API backward-compatible for Phase 2 and Phase 3 convergence.

**Tech Stack:** Python 3.10.20 (`C:\Users\carso\anaconda3\envs\antig\python.exe`), NumPy, Pandas, SciPy, QuantLib, Plotly Dash, Pytest, MariaDB UnifiedDAO.

## Global Constraints

- **Strict Zero-Mock Policy**: Never fabricate prices, implied volatilities (`0.001`, `0.08`, `10.0`, `1.15 * rv`), synthetic `±20 bps` intraday OHLC bars, artificial `0.94` Sharpe haircuts, or mock histograms (`[5, 10, 15]`). Missing data must fail closed (`NaN` -> skip bar or `DataStatus.UNAVAILABLE`).
- **Strict JSON Serialization**: All Dash UI components, figures, and stores must serialize cleanly with `json.dumps(..., cls=PlotlyJSONEncoder, allow_nan=False)`.
- **Runtime & Safety**: Target Python `C:\Users\carso\anaconda3\envs\antig\python.exe` (3.10.20). Never touch `src/pricing/rates/fixing_predictor/`. Never kill or restart the live Waitress `:8050` server. Run pytest/Python commands strictly sequentially (no concurrent WindPy imports).
- **Backward Compatibility**: All existing public entrypoints (`run_backtest`, `BacktestEngine`, `VectorizedBacktestEngine`, `run_fx_vol_backtest`, `run_fx_vol_portfolio_backtest`, `run_fx_vol_2d_sweep`, `DNTBarrierBacktester`, `run_strategy_matrix`) remain importable and callable.

---

### Task 1: Fix Python 3.10 `StrEnum` Global PIT Bypass (`P0-1`)

**Files:**
- Modify: `src/data/access/types.py:5-11`
- Modify: `src/data/access/query.py:152-160,1350-1358`
- Test: `tests/unit/test_backtest_phase1_p0.py`

**Interfaces:**
- Consumes: `AccessPolicy`, `DataStatus`, `HistoryRequest`, `QueryService`
- Produces: `str(AccessPolicy.BACKTEST) == "BACKTEST"` on Python 3.10+, and direct enum comparison `request.policy == AccessPolicy.BACKTEST` in `QueryService.history` and `_snapshot_history`.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_backtest_phase1_p0.py` with:
```python
# -*- coding: utf-8 -*-
"""Phase 1 (P0 Stabilization) regression tests for Pikachu backtesting."""
from __future__ import annotations

from datetime import date
import math
import numpy as np
import pandas as pd
import pytest

from src.data.access.types import AccessPolicy, DataStatus


def test_p0_1_strenum_str_and_backtest_policy_fail_closed():
    assert str(AccessPolicy.BACKTEST) == "BACKTEST"
    assert str(DataStatus.VALID) == "VALID"

    from src.data.access.query import QueryService
    from src.data.access.requests import HistoryRequest
    from src.data.access.contracts import default_registry

    class _DummyStore:
        def read_history(self, req):
            raise AssertionError("Should never reach canonical live store without snapshot/cutoff")

    qs = QueryService(
        registry=default_registry(),
        canonical_store=_DummyStore(),
        providers={},
    )
    req = HistoryRequest(
        symbols=("EURUSD Curncy",),
        start=date(2026, 1, 1),
        end=date(2026, 2, 1),
        fields=("close_price",),
        policy=AccessPolicy.BACKTEST,
        snapshot_id=None,
        knowledge_cutoff=None,
    )
    res = qs.history(req)
    assert res.status == DataStatus.UNAVAILABLE
    assert any(w.code == "BACKTEST_SNAPSHOT_REQUIRED" for w in res.warnings)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py::test_p0_1_strenum_str_and_backtest_policy_fail_closed -v`
Expected: FAIL (`AssertionError: assert 'AccessPolicy.BACKTEST' == 'BACKTEST'`).

- [ ] **Step 3: Write minimal implementation**

In `src/data/access/types.py:5-11`:
```python
try:
    from enum import StrEnum
except ImportError:
    from enum import Enum

    class StrEnum(str, Enum):
        def __str__(self) -> str:
            return str(self.value)
```

In `src/data/access/query.py:153-158` and `query.py:1353`:
```python
        if (
            request.policy == AccessPolicy.BACKTEST
            or str(request.policy) == "BACKTEST"
            or request.snapshot_id is not None
            or request.knowledge_cutoff is not None
        ):
            return self._snapshot_history(request, contract)
```
and:
```python
            if (request.policy == AccessPolicy.BACKTEST or str(request.policy) == "BACKTEST") and request.knowledge_cutoff is None:
```

- [ ] **Step 4: Run test to verify it passes**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py::test_p0_1_strenum_str_and_backtest_policy_fail_closed -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/data/access/types.py src/data/access/query.py tests/unit/test_backtest_phase1_p0.py
git commit -m "fix(dao): restore Python 3.10 StrEnum __str__ and AccessPolicy.BACKTEST PIT gate (P0-1)"
```

---

### Task 2: Fix 2W FX Vol `0.001` Poisoning, Synthetic `±20 bps` OHLC, and DNT `OverflowError` (`P0-2`, `P0-7`)

**Files:**
- Modify: `src/backtest/dnt_barrier_backtester.py:60-120`
- Modify: `src/pricing/vanna_volga_exotics.py:101-130`
- Modify: `src/backtest/matrix/fx_option_runner.py:504-510,740-875`
- Test: `tests/unit/test_backtest_phase1_p0.py`

**Interfaces:**
- Consumes: `scipy.special.log_ndtr`, `scipy.special.ndtr`
- Produces: Overflow-free `_analytical_dnt_probability` across all `(vol, r, q, tenor)` regimes including `vol=0.001`; fail-closed NaN-preserving `_align_opt_array(..., default=np.nan)` in `fx_option_runner.py`; zero synthetic `±20 bps` OHLC fabrication.

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_backtest_phase1_p0.py`:
```python
def test_p0_2_dnt_analytical_and_ql_handle_low_vol_without_overflow():
    from src.backtest.dnt_barrier_backtester import (
        _analytical_dnt_probability,
        compute_ql_dnt_fair_value,
    )
    from src.pricing.vanna_volga_exotics import bs_dnt_probability

    # Exact live parameters that crashed Strategy Matrix with OverflowError
    p_ana = _analytical_dnt_probability(
        spot=144.88,
        lower_barrier=142.7068,
        upper_barrier=147.0532,
        vol=0.001,
        tenor_years=14.0 / 365.0,
        r=-0.0121789,
        q=0.046385,
        discounted=True,
    )
    p_ql = compute_ql_dnt_fair_value(
        spot=144.88,
        lower_barrier=142.7068,
        upper_barrier=147.0532,
        vol=0.001,
        tenor_years=14.0 / 365.0,
        r=-0.0121789,
        q=0.046385,
    )
    p_vv = bs_dnt_probability(144.88, 142.7068, 147.0532, 14.0 / 365.0, -0.0121789, 0.046385, 0.001)
    assert math.isfinite(p_ana) and 0.0 <= p_ana <= 1.05
    assert math.isfinite(p_ql) and 0.0 <= p_ql <= 1.05
    assert math.isfinite(p_vv) and 0.0 <= p_vv <= 1.0


def test_p0_2_align_opt_array_preserves_leading_nan_and_no_synthetic_ohlc():
    from src.backtest.matrix.fx_option_runner import _align_opt_array, run_fx_option_matrix
    from src.backtest.matrix.types import FXPairDataset, MatrixConfig

    idx = pd.bdate_range("2026-01-01", periods=40)
    sparse_atm = pd.Series([9.5], index=[idx[-1]])
    arr = _align_opt_array(sparse_atm, idx, scale=0.01, default=np.nan)
    assert np.isnan(arr[:-1]).all()
    assert arr[-1] == pytest.approx(0.095)

    spot = pd.Series(np.linspace(145.0, 146.0, len(idx)), index=idx)
    pair_ds = FXPairDataset(
        pair="USDJPY",
        spot=spot,
        high=None,
        low=None,
        rd=pd.Series(0.005, index=idx),
        rf=pd.Series(0.045, index=idx),
        vols={"2W": {"ATM": sparse_atm}},
        data_status="VALID",
    )
    cfg = MatrixConfig(pairs=("USDJPY",), windows=("2W",), include_dnt=True)
    rows, _ = run_fx_option_matrix(pair_ds, cfg)
    assert rows and all(r.data_status == "UNAVAILABLE" for r in rows)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py -k "p0_2" -v`
Expected: FAIL (`OverflowError` on `p_ana`/`p_ql` and `0.001` fill on `arr[:-1]`).

- [ ] **Step 3: Write minimal implementation**

1. In `src/backtest/dnt_barrier_backtester.py:60-120`, add `_dnt_method_of_images_prob` using `scipy.special.log_ndtr` / `ndtr` with log-space overflow guards, route `_analytical_dnt_probability` to it whenever `(s2T / (H * H)) <= 0.5 or abs(alpha) * H > 25.0`, and guard both tails (`-700.0 < e < 700.0`) in the Fourier branch.
2. In `src/pricing/vanna_volga_exotics.py:101-130`, add upper exponent safety clamps (`if tot > 700.0: return 1.0`, `if log_scale > 700.0: return 1.0`) inside `_scaled_norm_diff`.
3. In `src/backtest/matrix/fx_option_runner.py`:
   - Update `_align_opt_array`: if `ser is None or ser.dropna().empty`, return `np.full(len(idx), default, dtype=float)` (without scaling `default`!). Otherwise align with `ffill()`, apply `scale`, and only fill remaining NaNs with `default` if `not math.isnan(default)`.
   - Call `atm_arr = _align_opt_array(w_vols.get("ATM"), spot.index, scale=0.01, default=np.nan)`.
   - Filter `t0_all` (and `dnt_t0_all`) to valid bars where `np.isfinite(atm_arr[t0]) & (atm_arr[t0] > 1e-4)` AND `np.isfinite(atm_arr[t0 + slice_len])` (and for DNT, `np.isfinite(atm_arr[t0]) & (atm_arr[t0] > 1e-4)`). If `len(t0_all) == 0`, emit clean unavailable artifacts via `_emit_unavailable_window(...)` and return.
   - Replace synthetic `spot * 1.002` / `spot * 0.998` at `fx_option_runner.py:866-867` with exact `spot` close (`pair_ds.high.reindex(spot.index).fillna(spot)` when OHLC is missing — zero fabricated offsets).

- [ ] **Step 4: Run tests to verify they pass**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py -k "p0_2" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/backtest/dnt_barrier_backtester.py src/pricing/vanna_volga_exotics.py src/backtest/matrix/fx_option_runner.py tests/unit/test_backtest_phase1_p0.py
git commit -m "fix(backtest): stabilize DNT solver, mask missing 2W ATM vol, remove synthetic OHLC (P0-2)"
```

---

### Task 3: Fix `run_backtest()` Dropped `strategy_params`, Date Slicing, and `open_interest` Column Shadow (`P0-3`, `P0-4`, `P0-11`)

**Files:**
- Modify: `src/backtest/engine.py:210-235,585-650,742-800`
- Modify: `src/backtest/data.py:390-405`
- Test: `tests/unit/test_backtest_phase1_p0.py`

**Interfaces:**
- Consumes: `create_strategy(strategy, parameters)`
- Produces: `run_backtest(..., strategy_params=..., start_date=..., end_date=..., symbols=...)` honoring parameters and date slicing identically in both `mode="event"` and `mode="vectorized"`; `BacktestData._standardize_columns` preserving `open_interest`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_backtest_phase1_p0.py`:
```python
def test_p0_3_4_11_run_backtest_params_dates_and_open_interest():
    from src.backtest.data import BacktestData
    from src.backtest.engine import run_backtest

    idx = pd.bdate_range("2024-01-01", periods=120)
    t = np.arange(len(idx), dtype=float)
    close = 100.0 + 4.0 * np.sin(t / 5.0) + 0.05 * t
    raw = pd.DataFrame(
        {"open": close, "high": close + 1.0, "low": close - 1.0, "close": close, "open_interest": 1000.0},
        index=idx,
    )
    bd = BacktestData()
    bd.load_from_dataframe("TEST", raw)
    std_df = bd.get_symbol_data("TEST")
    assert "open_interest" in std_df.columns
    assert list(std_df.columns).count("open_price") == 1

    r_fast_vec = run_backtest(bd, "sma", strategy_params={"fast_period": 5, "slow_period": 15}, mode="vectorized", verbose=False)
    r_slow_vec = run_backtest(bd, "sma", strategy_params={"fast_period": 20, "slow_period": 50}, mode="vectorized", verbose=False)
    assert r_fast_vec.parameters["fast_period"] == 5
    assert r_slow_vec.parameters["fast_period"] == 20
    assert r_fast_vec.performance_metrics.total_return != r_slow_vec.performance_metrics.total_return

    r_ev = run_backtest(
        bd, "sma", strategy_params={"fast_period": 5, "slow_period": 15},
        start_date=idx[30], end_date=idx[70], mode="event", verbose=False,
    )
    r_vec = run_backtest(
        bd, "sma", strategy_params={"fast_period": 5, "slow_period": 15},
        start_date=idx[30], end_date=idx[70], mode="vectorized", verbose=False,
    )
    assert len(r_ev.equity_curve) == 41
    assert len(r_vec.equity_curve) == 41
    assert r_ev.parameters["fast_period"] == 5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py::test_p0_3_4_11_run_backtest_params_dates_and_open_interest -v`
Expected: FAIL (`open_interest` missing, `parameters == {}`, `len(equity_curve) == 120`, `TypeError` on vectorized `start_date`).

- [ ] **Step 3: Write minimal implementation**

1. In `src/backtest/data.py:390-405`, check `'open_int' in col_lower or 'interest' in col_lower` **before** `'open' in col_lower`.
2. In `src/backtest/engine.py`:
   - In `BacktestEngine.run()`: slice `data_iter._dates` cleanly to `[d for d in data_iter._dates if (start_date is None or d >= pd.Timestamp(start_date)) and (end_date is None or d <= pd.Timestamp(end_date))]` (and build a sliced `BacktestData` view for `self.strategy.set_data(...)` / `DataIterator` while preserving warmup or slicing outputs to `[start_date, end_date]`). Wait: generate signals on full data (or sliced view) and execute/iterate strictly over `[start_date, end_date]` so `len(equity_curve) == 41` and indicators aren't starved!
   - In `VectorizedBacktestEngine.__init__`: accept `parameters: Dict[str, Any] = None` and pass `create_strategy(strategy, parameters)` when `isinstance(strategy, str)`.
   - In `VectorizedBacktestEngine.run(...)`: accept `symbol: str = None, start_date: datetime = None, end_date: datetime = None, symbols: List[str] = None, verbose: bool = True`, validate date bounds, generate signals on full `df`, then slice `df`, `target_positions`, `base_returns`, `custom_turnover` to `[start_date, end_date]` before computing `pnl_vector` and metrics.
   - In `run_backtest(...)`: forward `parameters=strategy_params` to both `VectorizedBacktestEngine` and `BacktestEngine` (and if `isinstance(strategy, Strategy)` and `strategy_params`, update `strategy.parameters.update(strategy_params)`).

- [ ] **Step 4: Run test to verify it passes**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py::test_p0_3_4_11_run_backtest_params_dates_and_open_interest -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/backtest/engine.py src/backtest/data.py tests/unit/test_backtest_phase1_p0.py
git commit -m "fix(backtest): forward strategy_params in run_backtest, enforce date slicing, fix open_interest shadow (P0-3, P0-4, P0-11)"
```

---

### Task 4: Fix Rates Strategy Matrix Carry/Rolldown Math, `.bfill()`, and `.fillna(10.0)` HMM Poison (`P0-5`, `P0-7`)

**Files:**
- Modify: `src/backtest/matrix/rates_fly_runner.py:96-135,235-305,390-455,610-618`
- Modify: `src/backtest/matrix/fx_spot_runner.py:74-86`
- Test: `tests/unit/test_backtest_phase1_p0.py`

**Interfaces:**
- Produces: Duration-scaled yield-bps carry `(y - f) * dt_yrs * 100.0 / D` where `D = t_mat / max(0.001, 1.0 + y / 100.0)`; consistent DV01 weights (`(1.0, 1.0)` on DV01-neutral slopes, `(d1/d2, 1.0)` on equal-notional slopes for BOTH yield move and carry+rolldown); zero `.bfill()` on funding; zero `.fillna(10.0)` vol poison.

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_backtest_phase1_p0.py`:
```python
def test_p0_5_rates_matrix_zero_phantom_rolldown_and_duration_scaled_carry():
    from src.backtest.matrix.rates_fly_runner import (
        _calc_pillar_rolldown_carry,
        _calc_slope_cohort_trade,
        _extract_funding_series,
        _simulate_rates_structure,
    )
    from src.backtest.matrix.types import MatrixConfig, RatesCurveDataset

    # Linear constant curve y(T) = 3.0 + 0.1 * T, funding = 3.0%
    idx = pd.bdate_range("2025-01-01", periods=60)
    pillars = {
        "2Y": pd.Series(3.2, index=idx),
        "5Y": pd.Series(3.5, index=idx),
        "10Y": pd.Series(4.0, index=idx),
    }
    # Funding starts only on bar 20 -> must NOT bfill into bars 0..19
    fund_raw = pd.Series([np.nan] * 20 + [3.0] * 40, index=idx)
    ds = RatesCurveDataset(currency="USD", pillars=pillars, funding_rate=fund_raw, data_status="VALID")
    fund_aligned = _extract_funding_series(ds, idx)
    assert fund_aligned.iloc[0] == 0.0  # No backward leak of future 3.0% rate

    # Carry must be divided by modified duration D (not raw price carry)
    rd10, c10 = _calc_pillar_rolldown_carry(4.0, 10.0, 21.0 / 252.0, [0.0, 2.0, 5.0, 10.0], [3.0, 3.2, 3.5, 4.0], 3.0)
    d10 = 10.0 / 1.04
    assert c10 == pytest.approx((4.0 - 3.0) * (21.0 / 252.0) * 100.0 / d10, rel=1e-4)

    # Constant linear curve 2s10s DV01-neutral steepener -> rolldown cancels identically (0.0 bps), only tiny net yield-carry diff remains (~0.0 bps since (y-f)/D ~ constant)
    fund_const = pd.Series(3.0, index=idx)
    rec, _w1, cr = _calc_slope_cohort_trade(
        0, 21, 21, pillars["2Y"], pillars["10Y"], fund_const, pillars,
        ("2Y", "10Y"), "duration_neutral", "Steepener", tc_bps=0.0,
    )
    assert abs(cr) < 0.25, f"Expected near-zero carry+roll on linear curve, got {cr:.2f} bps"
    assert abs(rec["gross_pnl"]) < 0.25

    cfg = MatrixConfig(windows=("1M",), fly_weight_mode="duration_neutral", rates_tc_bps=0.0)
    reg = pd.Series("Normal", index=idx)
    _daily, trades_df = _simulate_rates_structure(
        False, ("2Y", "10Y"), "Steepener", 21, pillars, fund_const, reg, cfg, None
    )
    assert not trades_df.empty
    assert abs(float(trades_df["gross_pnl"].iloc[0])) < 0.25
```

- [ ] **Step 2: Run test to verify it fails**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py::test_p0_5_rates_matrix_zero_phantom_rolldown_and_duration_scaled_carry -v`
Expected: FAIL (`fund_aligned.iloc[0] == 3.0`, `c10 == 8.333`, `cr == +24.48 bps`).

- [ ] **Step 3: Write minimal implementation**

In `src/backtest/matrix/rates_fly_runner.py`:
- `_extract_funding_series`: remove `.bfill()` -> `.reindex(idx).ffill().fillna(0.0)`.
- `_calc_pillar_rolldown_carry` AND `_rolldown_carry_batch`: compute `mod_dur = max(0.05, t_mat / max(0.001, 1.0 + y_val / 100.0))` and `carry_bps = ((y_val - fund_rate) * dt_yrs * 100.0) / mod_dur`.
- `_calc_slope_cohort_trade` AND `_simulate_rates_structure` (slope branch):
  - Under `duration_neutral`, DV01 weights are `dv01_w1 = 1.0` (1 DV01 leg 1 vs 1 DV01 leg 2), so BOTH `ym_steep = ((y2_1 - y2_0) - dv01_w1 * (y1_1 - y1_0)) * 100.0` and `carry_roll = -(rd_2 - dv01_w1 * rd_1) - (c_2 - dv01_w1 * c_1)` use identical `dv01_w1 = 1.0`.
  - Under `equal_50_50` (equal notional normalized to leg 2 DV01), `dv01_w1 = d1 / d2`, applied consistently to BOTH `ym_steep` (and `ym_mat`) AND `carry_roll`.
- Line 613 (`body_vol`): replace `.fillna(10.0)` with `.ffill()` (causal; `compute_causal_hmm_regimes` handles leading NaNs cleanly without a 200x `10.0` poison spike).
- In `src/backtest/matrix/fx_spot_runner.py:78,82`: replace `.fillna(10.0)` with `.ffill()` (leaving leading warmups NaN rather than injecting hardcoded `10.0`).

- [ ] **Step 4: Run test to verify it passes**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py::test_p0_5_rates_matrix_zero_phantom_rolldown_and_duration_scaled_carry -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/backtest/matrix/rates_fly_runner.py src/backtest/matrix/fx_spot_runner.py tests/unit/test_backtest_phase1_p0.py
git commit -m "fix(matrix): fix rates carry duration scaling, DV01 slope rolldown weights, bfill & fillna(10.0) poison (P0-5, P0-7)"
```

---

### Task 5: Fix Strategy Matrix Dropdown, `TradeTicket` Prefills, and `/backtest` Double Slippage / Mock KO Chart (`P0-6`, `P0-7`, `P0-10`)

**Files:**
- Modify: `src/dash_app/components/strategy_matrix_panel.py:104`
- Modify: `src/core/trade_ticket.py:212-255`
- Modify: `src/dash_app/tabs/backtest_tab.py:595-605,1705-1715,1830-1850,2205-2220`
- Test: `tests/unit/test_backtest_phase1_p0.py`

**Interfaces:**
- Produces: 100% valid `smx-signal-name` options matching `SUPPORTED_SIGNALS`; `TradeTicket.to_fx_vol_backtest_prefill()` producing valid `SUPPORTED_STRUCTURES` names and `to_strategy_backtest_prefill()` producing valid `backtest_tab.strategy_options` values; single-counted slippage with no artificial `0.94` Sharpe multiplier and zero hardcoded `[5, 10, 15]` KO histogram.

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_backtest_phase1_p0.py`:
```python
def test_p0_6_10_strategy_matrix_dropdown_and_trade_ticket_contracts():
    from src.backtest.matrix.signal_regime import SUPPORTED_SIGNALS
    from src.dash_app.components.strategy_matrix_panel import _build_controls_row3
    from src.core.trade_ticket import TradeTicket
    from src.backtest.fx_vol_backtest_engine import SUPPORTED_STRUCTURES
    from src.dash_app.tabs.backtest_tab import strategy_options

    row3 = _build_controls_row3()
    # Extract smx-signal-name dropdown options
    stack = [row3]
    sig_opts = None
    while stack:
        node = stack.pop()
        if getattr(node, "id", None) == "smx-signal-name":
            sig_opts = [o["value"] for o in node.options]
            break
        ch = getattr(node, "children", None)
        if isinstance(ch, (list, tuple)):
            stack.extend(ch)
        elif ch is not None and not isinstance(ch, (str, bytes)):
            stack.append(ch)
    assert sig_opts and set(sig_opts).issubset(set(SUPPORTED_SIGNALS))

    tk_dig = TradeTicket(symbol="EURUSD", direction="LONG", instrument_type="digital", option_spec={"side": "CALL", "tenor": "1M"})
    pf_vol = tk_dig.to_fx_vol_backtest_prefill()
    assert pf_vol["structure"] in SUPPORTED_STRUCTURES

    valid_bt_strats = {o["value"] for o in strategy_options}
    for strat_label in ("FX Carry", "Trend Momentum", "Rates RV Mean Rev", "Seasonality"):
        tk = TradeTicket(symbol="USDJPY", direction="LONG", strategy=strat_label)
        pf_bt = tk.to_strategy_backtest_prefill()
        assert pf_bt["strategy"] in valid_bt_strats, f"Invalid /backtest strategy {pf_bt['strategy']!r}"


def test_p0_7_backtest_tab_no_artificial_094_haircut_or_mock_ko_hist():
    from src.dash_app.tabs.backtest_tab import compute_slippage_adjusted_pnl

    idx = pd.bdate_range("2025-01-01", periods=60)
    # Zero turnover, positive returns -> slippage_cost == 0, borrow == 0 -> net_sharpe == gross_sharpe
    pnl_df = pd.DataFrame({
        "position": np.ones(60),
        "mark": 100.0 * np.cumprod(1.0 + np.full(60, 0.001)),
        "daily_total_pnl": np.full(60, 100.0),
        "returns": np.full(60, 0.001) + np.sin(np.arange(60)) * 0.0002,
    }, index=idx)
    out = compute_slippage_adjusted_pnl(pnl_df, slippage_bps=0.0, borrow_rate_bps=0.0, initial_capital=100_000.0)
    assert out["net_sharpe"] == pytest.approx(out["gross_sharpe"], rel=1e-9)

    src_text = open("src/dash_app/tabs/backtest_tab.py", encoding="utf-8").read()
    assert "* 0.94" not in src_text
    assert "[5, 10, 15]" not in src_text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py -k "p0_6_10 or p0_7" -v`
Expected: FAIL on `sig_opts`, `Digital Call`, `fx_carry_momentum`, `* 0.94`, and `[5, 10, 15]`.

- [ ] **Step 3: Write minimal implementation**

1. In `src/dash_app/components/strategy_matrix_panel.py:104`: update `c_sn` options to:
   `[{"label": "TSMOM", "value": "tsmom"}, {"label": "Carry Z", "value": "carry_z"}, {"label": "Mean-Rev Z", "value": "mean_reversion"}, {"label": "VRP", "value": "vrp"}, {"label": "25D Skew Z", "value": "skew_z"}, {"label": "25D / Rates Fly Z", "value": "fly_z"}]`.
2. In `src/core/trade_ticket.py`:
   - `struct_map["digital"]`: `"European Digital Call"` / `"European Digital Put"`; `struct_map["dnt"]`: `"Double No-Touch (DNT)"` (verify exact name in `SUPPORTED_STRUCTURES` before editing!).
   - `to_strategy_backtest_prefill`: map carry -> `"vol_risk"`, seasonality -> `"momentum"`, mean-rev/rv -> `"mean_reversion"`, trend/mom/cta -> `"momentum"`, opt/straddle -> `"fx_opt_straddle"`, fallback -> `"momentum"`. (Also verify `test_idea_generation_workflow.py` expectations and update if it asserted old broken strings!)
3. In `src/dash_app/tabs/backtest_tab.py`:
   - Remove the fabricated `net_sharpe = gross_sharpe * 0.94` lines (`L601` and `L1841`).
   - Stop double-charging slippage: pass `slippage=0.0` into `run_backtest` for the gross equity curve OR pass `slippage_bps=0.0` into `compute_slippage_adjusted_pnl` when `run_backtest` already deducted `2.5 bps` (better: compute true gross vs net cleanly by running `run_backtest(..., slippage=0.0)` and letting `compute_slippage_adjusted_pnl(..., slippage_bps=2.5)` report both true Gross Sharpe and Net Sharpe without double-counting, OR passing `already_deducted_slippage=True` — wait: check `src/tests/test_backtest_slippage.py` first so all 11 slippage tests continue to pass!).
   - Replace hardcoded `[5, 10, 15]` at `L2211` with an empty list `[]` + clean annotation `"No knockouts observed across sample"` when no knockouts occurred.

- [ ] **Step 4: Run tests to verify they pass**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py -k "p0_6_10 or p0_7" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/dash_app/components/strategy_matrix_panel.py src/core/trade_ticket.py src/dash_app/tabs/backtest_tab.py tests/unit/test_backtest_phase1_p0.py
git commit -m "fix(ui,ticket): align Matrix signals, TradeTicket prefills, remove 0.94 Sharpe haircut & mock KO chart (P0-6, P0-7, P0-10)"
```

---

### Task 6: Fix Macro Adapters, `FXVolSweep` `val_cut`, `FXVolPortfolioEngine` WW Band, and `src/tests/conftest.py` (`P0-8`, `P0-9`, `P2-6`)

**Files:**
- Modify: `src/strategies/backtest_adapters.py:55-190`
- Modify: `src/backtest/fx_vol_sweep.py:265-282`
- Modify: `src/backtest/fx_vol_backtest_engine.py:1645-1735,1855-2040`
- Modify: `src/backtest/fx_vol_portfolio_engine.py:740-760,845-865,980-1105`
- Modify: `src/tests/conftest.py:1-6`
- Test: `tests/unit/test_backtest_phase1_p0.py`

**Interfaces:**
- Produces: Continuous `signals['target_position']` on all 4 macro adapters (and no unquoted `NameError` in `KRWFlowAdapter`); active `val_cut` bundle reload in `FXVolSweep`; `suppress_spot_tc: bool = False` kwarg on `_open_cohort` and `_step_cohort` preserving true Whalley-Wilmott band width under `use_portfolio_net_hedging=True` plus pro-rata netted spot TC attribution in `leg_attribution_df`; working `pytest src/tests/test_backtest_slippage.py` without `--noconftest`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_backtest_phase1_p0.py`:
```python
def test_p0_8_macro_adapters_emit_target_position_and_no_nameerror():
    from src.strategies.backtest_adapters import CrossFXVECMAdapter
    from src.backtest.data import BacktestData

    idx = pd.bdate_range("2025-01-01", periods=120)
    t = np.arange(120, dtype=float)
    s1 = pd.Series(1.10 + 0.02 * np.sin(t / 7.0), index=idx)
    s2 = pd.Series(1.25 + 0.02 * np.sin(t / 7.0) + 0.01 * np.cos(t / 3.0), index=idx)
    bd = BacktestData()
    bd.load_from_dataframe("EURUSD Curncy", pd.DataFrame({"close_price": s1}, index=idx))
    bd.load_from_dataframe("GBPUSD Curncy", pd.DataFrame({"close_price": s2}, index=idx))

    adapter = CrossFXVECMAdapter({"window": 30, "z_threshold": 0.5, "symbol": "EURUSD Curncy", "leg2": "GBPUSD Curncy", "bt_data": bd})
    sig_df = adapter.generate_signals(bd.get_symbol_data("EURUSD Curncy"))
    assert "target_position" in sig_df.columns

    src_text = open("src/strategies/backtest_adapters.py", encoding="utf-8").read()
    assert "df[close_price]" not in src_text
    assert "df_sig[target_position]" not in src_text


def test_p0_9_fx_vol_sweep_val_cut_and_ww_band_under_netting():
    from src.backtest.fx_vol_backtest_engine import _step_cohort
    import inspect

    sig = inspect.signature(_step_cohort)
    assert "suppress_spot_tc" in sig.parameters

    sweep_src = open("src/backtest/fx_vol_sweep.py", encoding="utf-8").read()
    assert 'if bundle is None and ("val_cut" in updates)' not in sweep_src
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py -k "p0_8 or p0_9" -v`
Expected: FAIL (`target_position` missing, `df[close_price]` present, `suppress_spot_tc` absent, dead `if bundle is None` present).

- [ ] **Step 3: Write minimal implementation**

1. In `src/strategies/backtest_adapters.py`:
   - Remove the unquoted `df[close_price]` / `df_sig[target_position]` fallback block (fail closed cleanly with `RuntimeError` if `krw_model.generate_flow_signal` fails, complying with Zero-Mock Policy!).
   - Attach `signals['target_position'] = pos` in all 4 adapters (`KRWFlowAdapter`, `VRPAdapter`, `GlobalRatesPCAAdapter`, `CrossFXVECMAdapter`) so flips `+1 -> -1` and partial trims work accurately in `VectorizedBacktestEngine` and `BacktestEngine`.
2. In `src/backtest/fx_vol_sweep.py:272`: replace `if bundle is None and ("val_cut" in updates)...` with `if ("val_cut" in updates) and str(updates["val_cut"]).upper() != str(getattr(base_config, "val_cut", "BGN")).upper(): res = run_fx_vol_backtest(cfg, bundle=None)`.
3. In `src/backtest/fx_vol_backtest_engine.py`: add `suppress_spot_tc: bool = False` kwarg to `_open_cohort` and `_step_cohort` so `compute_whalley_wilmott_band` always uses the real `config.spot_tc_bps`, while only skipping `open_tc_q` / `tc_q` spot-hedge charge when `suppress_spot_tc=True`.
4. In `src/backtest/fx_vol_portfolio_engine.py`: pass `rt.config` untouched with `suppress_spot_tc=use_net_hedge` into `_step_cohort` and `_open_cohort`, and allocate netted spot TC pro-rata by standalone turnover into `rt.total_tc_usd` so `leg_attribution_df` reconciles cleanly with portfolio TC.
5. In `src/tests/conftest.py`: add repo root to `sys.path` before `from tests.conftest import ...` so `pytest src/tests/test_backtest_slippage.py` collects cleanly without `--noconftest`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py src/tests/test_backtest_slippage.py -v`
Expected: PASS (0 failures, no `--noconftest` needed).

- [ ] **Step 5: Commit**

```bash
git add src/strategies/backtest_adapters.py src/backtest/fx_vol_sweep.py src/backtest/fx_vol_backtest_engine.py src/backtest/fx_vol_portfolio_engine.py src/tests/conftest.py tests/unit/test_backtest_phase1_p0.py
git commit -m "fix(backtest): fix macro adapters, FXVolSweep val_cut, WW band under netting & src/tests conftest (P0-8, P0-9, P2-6)"
```

---

### Task 7: Phase 1 Verification Gate (Sequential Full Regression)

- [ ] **Step 1: Run full Phase 1 offline unit + slippage + workflow suite**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/unit/test_backtest_phase1_p0.py tests/backtest/ tests/dash_app/test_backtest_robustness_ui.py tests/unit/test_fx_vol_backtest_engine.py tests/unit/test_fx_vol_exact_realization.py tests/unit/test_fx_vol_v2_phase1.py tests/unit/test_fx_vol_v2_phase2.py tests/unit/test_fx_vol_v2_phase3_ui.py tests/unit/test_idea_generation_workflow.py src/tests/test_backtest_slippage.py -v`
Expected: All passed, 0 failed.

- [ ] **Step 2: Run live Strategy Matrix verification gate**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/test_p2a_home_cfets_matrix_funnel_mc.py::test_strategy_matrix_runs_fast_with_valid_rows_and_filters -v`
Expected: PASS (previously failed with `OverflowError` at `dnt_barrier_backtester.py:104`).

- [ ] **Step 3: Pause at Phase 1 Checkpoint**
Present full Phase 1 diff summary, commit list, and live verification evidence to user before authoring and executing Phase 2.

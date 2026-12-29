# Forward RV Grid & Real Realised-Vol Rolldown Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port the Vrate `Sheet3` cross-market forward dashboard into Pikachu as a live "Forward RV Grid" (Level, Fwd−Spot roll, Z, horizon RV, Roll/RV for outrights, spreads and flies), and stop the existing Carry & Rolldown tab from using the hard-coded per-currency vol constants.

**Architecture:** A new pure-function module, `src/pricing/rates/forward_rv_grid.py`, takes date×tenor par-curve histories from the DAO. From each daily curve it builds spot and forward-start versions of each instrument, then computes the workbook metrics. `RolldownMatrixEngine` reuses the same helper for per-tenor realised vol and time-series z. When there is no history it returns NaN with an "Insufficient history" label, never a constant. `rates_tab.py` loads histories once through `CurvePCAEngine.fetch_curve_history(..., allow_ingest=False)` (DB-only, so no Bloomberg quota is used), passes them to both views, and renders the grid inside the existing **Carry & Rolldown (Vrate)** sub-tab.

**Tech Stack:** Python 3.10 (`antig` env), pandas, numpy, Plotly Dash 4.4, dash-bootstrap-components, project `create_ag_grid`, pytest.

## Global Constraints

- Python: `C:\Users\carso\anaconda3\envs\antig\python.exe`; shell is Windows PowerShell 5.1 (use `;`, not `&&`).
- Work on branch `feat/forward-rv-grid`. Merge to `master` only after tests and browser UAT pass. Never push without user approval.
- Strict zero-mock in production code: no invented vols, levels or fallback constants. Missing data → NaN + explicit status.
- Every new function, and every existing function whose body is rewritten, stays ≤ 50 lines. Small wiring edits inside pre-existing oversized functions (e.g. the `render_rates_content` callback in `rates_tab.py`) are allowed but must add no more than 10 net lines to that function.
- Stage files explicitly by path. Never `git add -A` / `git commit -a`. Never touch these concurrently-modified files: `src/core/llm_providers.py`, `src/core/copilot_graph.py`, `src/core/llm_tools.py`, `src/data/access/facade.py`, `src/data/access/providers/*`, `src/rag/**`, `src/data/korea_flows/**`, `src/dash_app/tabs/korea_flows_views.py`, `src/dash_app/components/rag_harvester_view.py`, `config/.env.example`, `config/harvester_rules.yaml`, `src/gateway/`, `tests/gateway/`.
- Do not change the existing rolldown/carry *definitions* in `RolldownMatrixEngine`. Only replace its vol source, z-score and recommendation gating. The workbook-faithful definition (Roll = Fwd − Spot) lives in the new grid.
- Units: rates in the DAO are in percent. All internal grid maths is in basis points (`×100`). Outright levels are displayed in `%` and spreads/flies in `bp`.
- Window = 63 obs (workbook 3m). Horizon RV = std(daily Δfwd, ddof=1, last 63) × √(horizon_months × 21).
- Dash server is verified only through the browser subagent, never by curl/HTTP probes.

---

## File Structure

| File | Responsibility |
|---|---|
| Create `src/pricing/rates/forward_rv_grid.py` | Pure maths: interpolate curve history, build forward-start series, instrument combos, metrics, grid DataFrame |
| Create `tests/pricing/test_forward_rv_grid.py` | Unit tests for the module (synthetic deterministic curves) |
| Modify `src/pricing/rates/curve_pca_engine.py:103-160` | Add `allow_ingest: bool = True` passthrough to `fetch_curve_history` (default unchanged) |
| Modify `src/pricing/rates/rolldown_matrix.py` | Remove `default_vol_bps`; add `hist_curve_df`; per-tenor real RV and z; NaN-safe ranking |
| Create `tests/pricing/test_rolldown_matrix_realised_vol.py` | Regression tests proving no constant vols and correct RV wiring |
| Modify `src/dash_app/tabs/rates_tab.py` (imports ~L34-36, cached fns ~L204-210, rolldown branch ~L903-973) | Cached DB-only histories, pass to rolldown engine, render Forward RV Grid |

---

### Task 1: Forward RV Grid maths module

**Files:**
- Create: `src/pricing/rates/forward_rv_grid.py`
- Test: `tests/pricing/test_forward_rv_grid.py`

**Interfaces:**
- Consumes: `TENOR_TO_YEARS: dict[str, float]` from `src/pricing/rates/live_curve_loader.py`.
- Produces:
  - `GRID_HISTORY_TENORS: tuple[str, ...]`, `DEFAULT_WINDOW: int = 63`, `TRADING_DAYS_PER_MONTH: int = 21`, `STATUS_VALID = "VALID"`, `STATUS_INSUFFICIENT = "INSUFFICIENT_HISTORY"`, `INSTRUMENTS: dict`, `GRID_COLUMNS: list[str]`
  - `spot_rate_series(curve_hist: pd.DataFrame, years: float) -> pd.Series` (%)
  - `forward_rate_series(curve_hist: pd.DataFrame, start_years: float, tenor_years: float) -> pd.Series` (%)
  - `instrument_series_bp(curve_hist: pd.DataFrame, weights: Mapping[str, float], start_years: float) -> pd.Series` (bp)
  - `compute_forward_rv_metrics(spot_bp: pd.Series, fwd_bp: pd.Series, window: int = 63, horizon_days: int = 63) -> dict` with keys `status, n_obs, spot_bp, fwd_bp, roll_bp, z_score, rv_bp, roll_to_rv, as_of`
  - `tenor_forward_rv(curve_hist: pd.DataFrame, tenor: str, horizon_months: int = 3, window: int = 63) -> dict` (same keys)
  - `build_forward_rv_grid(curve_histories: Mapping[str, pd.DataFrame], horizon_months: int = 3, window: int = 63) -> pd.DataFrame` with columns `GRID_COLUMNS`

- [ ] **Step 1: Create branch**

```powershell
cd c:\PythonN; git checkout master; git checkout -b feat/forward-rv-grid
```

- [ ] **Step 2: Write the failing tests**

Create `tests/pricing/test_forward_rv_grid.py`:

```python
# -*- coding: utf-8 -*-
"""Unit tests for the Forward RV Grid (Vrate Sheet3 port)."""
import math

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.forward_rv_grid import (
    GRID_COLUMNS,
    GRID_HISTORY_TENORS,
    STATUS_INSUFFICIENT,
    STATUS_VALID,
    build_forward_rv_grid,
    compute_forward_rv_metrics,
    forward_rate_series,
    instrument_series_bp,
    spot_rate_series,
    tenor_forward_rv,
)
from src.pricing.rates.live_curve_loader import TENOR_TO_YEARS


def _linear_hist(n_rows: int, tenors=GRID_HISTORY_TENORS, seed: int = 7) -> pd.DataFrame:
    """Curve r(y) = 2 + 0.1*y (%) plus a common random-walk level shift per day."""
    rng = np.random.default_rng(seed)
    shift = np.cumsum(rng.normal(0.0, 0.03, n_rows))
    idx = pd.bdate_range("2026-01-01", periods=n_rows)
    data = {t: 2.0 + 0.1 * TENOR_TO_YEARS[t] + shift for t in tenors}
    return pd.DataFrame(data, index=idx)


def _static_hist(level_fn, n_rows: int = 3) -> pd.DataFrame:
    """Constant-in-time curve with r(tenor) = level_fn(years) (%)."""
    idx = pd.bdate_range("2026-01-01", periods=n_rows)
    row = [level_fn(TENOR_TO_YEARS[t]) for t in GRID_HISTORY_TENORS]
    return pd.DataFrame([row] * n_rows, index=idx, columns=list(GRID_HISTORY_TENORS))


def test_spot_interpolation_on_numeric_years():
    hist = _linear_hist(5)
    s = spot_rate_series(hist, 4.0)  # between 3Y and 5Y pillars
    expected = 2.0 + 0.1 * 4.0 + (hist["1Y"] - 2.1)
    assert np.allclose(s.to_numpy(), expected.to_numpy())


def test_forward_rate_matches_closed_form():
    hist = _static_hist(lambda y: 2.0 + 0.1 * y)
    f = forward_rate_series(hist, 0.25, 1.0)
    # R(0.25)=2.025, R(1.25)=2.125 -> F = (2.125*1.25 - 2.025*0.25)/1 = 2.15
    assert f.iloc[-1] == pytest.approx(2.15, abs=1e-9)


def test_flat_curve_forward_equals_spot():
    hist = _static_hist(lambda y: 3.0)
    assert forward_rate_series(hist, 0.25, 5.0).iloc[-1] == pytest.approx(3.0)


def test_fly_weights_in_bp():
    hist = _static_hist(lambda y: 2.0 + 0.1 * y)
    fly = instrument_series_bp(hist, {"5Y": 2.0, "2Y": -1.0, "10Y": -1.0}, 0.0)
    # 2*2.5 - 2.2 - 3.0 = -0.2% = -20bp
    assert fly.iloc[-1] == pytest.approx(-20.0, abs=1e-9)


def test_metrics_match_independent_numpy():
    idx = pd.bdate_range("2026-01-01", periods=80)
    spot = pd.Series(100.0, index=idx)
    steps = np.where(np.arange(80) % 2 == 0, 1.0, -0.5)
    fwd = pd.Series(110.0 + np.cumsum(steps), index=idx)
    m = compute_forward_rv_metrics(spot, fwd, window=63, horizon_days=63)
    tail = fwd.iloc[-63:]
    exp_z = (fwd.iloc[-1] - tail.mean()) / tail.std(ddof=1)
    exp_rv = fwd.diff().iloc[-63:].std(ddof=1) * math.sqrt(63)
    assert m["status"] == STATUS_VALID
    assert m["n_obs"] == 80
    assert m["roll_bp"] == pytest.approx(fwd.iloc[-1] - 100.0)
    assert m["z_score"] == pytest.approx(exp_z)
    assert m["rv_bp"] == pytest.approx(exp_rv)
    assert m["roll_to_rv"] == pytest.approx((fwd.iloc[-1] - 100.0) / exp_rv)


def test_insufficient_history_returns_nan_not_constants():
    hist = _linear_hist(30)
    m = tenor_forward_rv(hist, "5Y", horizon_months=3, window=63)
    assert m["status"] == STATUS_INSUFFICIENT
    assert m["n_obs"] == 30
    for key in ("rv_bp", "z_score", "roll_to_rv", "roll_bp"):
        assert math.isnan(m[key])


def test_grid_skips_missing_pillars_and_formats_units():
    full = _linear_hist(90)
    partial = _linear_hist(90, tenors=("3M", "6M", "1Y", "2Y", "3Y", "5Y"), seed=11)
    grid = build_forward_rv_grid({"usd": full, "INR": partial}, horizon_months=6)
    assert list(grid.columns) == GRID_COLUMNS
    inr = grid[grid["Currency"] == "INR"]
    assert set(inr["Instrument"]) == {"1Y", "2Y", "5Y", "1s2s", "2s5s"}
    usd = grid[grid["Currency"] == "USD"].set_index("Instrument")
    assert len(usd) == 8
    assert usd.loc["5Y", "Unit"] == "%" and usd.loc["2s5s", "Unit"] == "bp"
    assert usd.loc["5Y", "Spot Level"] == pytest.approx(full["5Y"].iloc[-1], abs=1e-3)
    assert usd.loc["2s5s", "Roll / Qtr (bp)"] == pytest.approx(usd.loc["2s5s", "Roll Fwd-Spot (bp)"] / 2.0, abs=0.08)
    assert (usd["Status"] == STATUS_VALID).all()
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/pricing/test_forward_rv_grid.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.pricing.rates.forward_rv_grid'`

- [ ] **Step 4: Write the implementation**

Create `src/pricing/rates/forward_rv_grid.py`:

```python
# -*- coding: utf-8 -*-
"""
Forward RV Grid — live port of the Vrate ``Sheet3`` cross-market dashboard.

For each currency and instrument (outright 1Y/2Y/5Y/10Y, spreads 1s2s/2s5s/5s10s,
fly 2s5s10s) it compares the spot instrument with its forward-start version:
  * Roll = Fwd − Spot (bp)  (breakeven move over the horizon)
  * Z-score of the forward over ``window`` observations (time-series)
  * Horizon realised vol = std(daily Δfwd) × √(horizon days)
  * Roll / RV

Strictly zero-mock: instruments lacking pillars are skipped; instruments lacking
history return status INSUFFICIENT_HISTORY with NaN metrics.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping

import numpy as np
import pandas as pd

from src.pricing.rates.live_curve_loader import TENOR_TO_YEARS

TRADING_DAYS_PER_MONTH = 21
DEFAULT_WINDOW = 63
GRID_HISTORY_TENORS = ("3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y")
STATUS_VALID = "VALID"
STATUS_INSUFFICIENT = "INSUFFICIENT_HISTORY"

INSTRUMENTS: Dict[str, Dict[str, Any]] = {
    "1Y": {"type": "Outright", "weights": {"1Y": 1.0}},
    "2Y": {"type": "Outright", "weights": {"2Y": 1.0}},
    "5Y": {"type": "Outright", "weights": {"5Y": 1.0}},
    "10Y": {"type": "Outright", "weights": {"10Y": 1.0}},
    "1s2s": {"type": "Spread", "weights": {"2Y": 1.0, "1Y": -1.0}},
    "2s5s": {"type": "Spread", "weights": {"5Y": 1.0, "2Y": -1.0}},
    "5s10s": {"type": "Spread", "weights": {"10Y": 1.0, "5Y": -1.0}},
    "2s5s10s": {"type": "Fly", "weights": {"5Y": 2.0, "2Y": -1.0, "10Y": -1.0}},
}

GRID_COLUMNS = [
    "Currency", "Instrument", "Type", "Unit", "Spot Level", "Fwd Level",
    "Roll Fwd-Spot (bp)", "Roll / Qtr (bp)", "Z-Score (Fwd)", "RV Horizon (bp)",
    "Roll / RV", "Obs", "As Of", "Status",
]


def _pillars(curve_hist: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    cols = sorted((c for c in curve_hist.columns if c in TENOR_TO_YEARS), key=lambda c: TENOR_TO_YEARS[c])
    return np.array([TENOR_TO_YEARS[c] for c in cols], dtype=float), cols


def spot_rate_series(curve_hist: pd.DataFrame, years: float) -> pd.Series:
    """Interpolate each row of a date×tenor (%) history linearly in numeric years (flat beyond ends)."""
    pillar_years, cols = _pillars(curve_hist)
    if len(cols) < 2:
        return pd.Series(dtype=float)
    mat = curve_hist[cols].to_numpy(dtype=float)
    vals = np.array([np.interp(float(years), pillar_years, row) for row in mat])
    return pd.Series(vals, index=curve_hist.index, dtype=float)


def forward_rate_series(curve_hist: pd.DataFrame, start_years: float, tenor_years: float) -> pd.Series:
    """Forward-start rate (%): F = (R(s+T)·(s+T) − R(s)·s) / T (same convention as RolldownMatrixEngine)."""
    if start_years <= 0:
        return spot_rate_series(curve_hist, tenor_years)
    end_years = start_years + tenor_years
    r_start = spot_rate_series(curve_hist, start_years)
    r_end = spot_rate_series(curve_hist, end_years)
    return (r_end * end_years - r_start * start_years) / tenor_years


def instrument_series_bp(curve_hist: pd.DataFrame, weights: Mapping[str, float], start_years: float) -> pd.Series:
    """Weighted combination of (forward-start) tenor rates, in basis points."""
    total = pd.Series(0.0, index=curve_hist.index)
    for tenor, weight in weights.items():
        leg = forward_rate_series(curve_hist, start_years, TENOR_TO_YEARS[tenor])
        total = total + leg * 100.0 * float(weight)
    return total


def _nan_metrics(status: str, n_obs: int) -> dict:
    nan = float("nan")
    return {"status": status, "n_obs": int(n_obs), "spot_bp": nan, "fwd_bp": nan, "roll_bp": nan,
            "z_score": nan, "rv_bp": nan, "roll_to_rv": nan, "as_of": None}


def compute_forward_rv_metrics(spot_bp: pd.Series, fwd_bp: pd.Series, window: int = DEFAULT_WINDOW,
                               horizon_days: int = DEFAULT_WINDOW) -> dict:
    """Workbook metrics on aligned spot/forward bp series; NaN + INSUFFICIENT_HISTORY when too short."""
    aligned = pd.concat({"spot": spot_bp, "fwd": fwd_bp}, axis=1).dropna()
    n_obs = len(aligned)
    if n_obs < window + 1:
        return _nan_metrics(STATUS_INSUFFICIENT, n_obs)
    fwd, tail = aligned["fwd"], aligned["fwd"].iloc[-window:]
    fwd_last, spot_last = float(fwd.iloc[-1]), float(aligned["spot"].iloc[-1])
    sd = float(tail.std(ddof=1))
    z_score = (fwd_last - float(tail.mean())) / sd if sd > 1e-9 else float("nan")
    rv_bp = float(fwd.diff().iloc[-window:].std(ddof=1)) * math.sqrt(horizon_days)
    roll_bp = fwd_last - spot_last
    return {
        "status": STATUS_VALID, "n_obs": n_obs, "spot_bp": spot_last, "fwd_bp": fwd_last,
        "roll_bp": roll_bp, "z_score": z_score, "rv_bp": rv_bp,
        "roll_to_rv": roll_bp / rv_bp if rv_bp > 1e-9 else float("nan"),
        "as_of": aligned.index[-1],
    }


def _instrument_metrics(curve_hist: pd.DataFrame, weights: Mapping[str, float],
                        horizon_months: int, window: int) -> dict:
    spot = instrument_series_bp(curve_hist, weights, 0.0)
    fwd = instrument_series_bp(curve_hist, weights, horizon_months / 12.0)
    return compute_forward_rv_metrics(spot, fwd, window, horizon_months * TRADING_DAYS_PER_MONTH)


def tenor_forward_rv(curve_hist: pd.DataFrame, tenor: str, horizon_months: int = 3,
                     window: int = DEFAULT_WINDOW) -> dict:
    """Metrics for a single outright tenor (used by RolldownMatrixEngine for real per-tenor RV)."""
    if curve_hist is None or curve_hist.empty or tenor not in curve_hist.columns:
        return _nan_metrics(STATUS_INSUFFICIENT, 0)
    return _instrument_metrics(curve_hist, {tenor: 1.0}, horizon_months, window)


def _round(value: Any, digits: int) -> Any:
    return round(float(value), digits) if value is not None and np.isfinite(value) else None


def _grid_row(ccy: str, name: str, spec: Mapping[str, Any], m: dict, horizon_months: int) -> dict:
    outright = spec["type"] == "Outright"
    scale, digits = (0.01, 3) if outright else (1.0, 1)
    return {
        "Currency": ccy, "Instrument": name, "Type": spec["type"], "Unit": "%" if outright else "bp",
        "Spot Level": _round(m["spot_bp"] * scale, digits), "Fwd Level": _round(m["fwd_bp"] * scale, digits),
        "Roll Fwd-Spot (bp)": _round(m["roll_bp"], 1),
        "Roll / Qtr (bp)": _round(m["roll_bp"] / (horizon_months / 3.0), 1),
        "Z-Score (Fwd)": _round(m["z_score"], 2), "RV Horizon (bp)": _round(m["rv_bp"], 1),
        "Roll / RV": _round(m["roll_to_rv"], 2), "Obs": m["n_obs"],
        "As Of": str(m["as_of"])[:10] if m["as_of"] is not None else "", "Status": m["status"],
    }


def build_forward_rv_grid(curve_histories: Mapping[str, pd.DataFrame], horizon_months: int = 3,
                          window: int = DEFAULT_WINDOW) -> pd.DataFrame:
    """One row per (currency, instrument) whose pillars all exist in that currency's history."""
    rows = []
    for ccy, hist in curve_histories.items():
        if hist is None or hist.empty:
            continue
        for name, spec in INSTRUMENTS.items():
            if not all(t in hist.columns for t in spec["weights"]):
                continue
            metrics = _instrument_metrics(hist, spec["weights"], horizon_months, window)
            rows.append(_grid_row(str(ccy).upper(), name, spec, metrics, horizon_months))
    return pd.DataFrame(rows, columns=GRID_COLUMNS)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/pricing/test_forward_rv_grid.py -q`
Expected: `7 passed`

- [ ] **Step 6: Commit**

```powershell
git add src/pricing/rates/forward_rv_grid.py tests/pricing/test_forward_rv_grid.py
git commit -m "feat(rates): add Forward RV Grid engine (Vrate Sheet3 port: roll, z, horizon RV, roll/RV)"
```

---

### Task 2: Real realised vol in RolldownMatrixEngine (remove constants)

**Files:**
- Modify: `src/pricing/rates/rolldown_matrix.py` (whole `compute_rolldown_and_efficiency` + `rank_cross_market_opportunities`)
- Test: `tests/pricing/test_rolldown_matrix_realised_vol.py`
- Regression: `tests/test_p1a_quant_pricing_remediation.py` (must still pass)

**Interfaces:**
- Consumes: `tenor_forward_rv`, `TRADING_DAYS_PER_MONTH` from Task 1.
- Produces:
  - `RolldownMatrixEngine.compute_rolldown_and_efficiency(currency, spot_curve, hist_yield_series=None, forward_horizon="3M", hist_curve_df: Optional[pd.DataFrame] = None) -> List[RolldownOpportunity]`. `realized_vol_bps` is now **horizon** RV in bp (NaN if no history), and `z_score` is the **time-series** z of the forward (NaN if not available).
  - `RolldownMatrixEngine.rank_cross_market_opportunities(curves_dict, forward_horizon="3M", curve_histories: Optional[Dict[str, pd.DataFrame]] = None) -> pd.DataFrame`. Same columns as before, `"n/a"` for NaN, NaN ratios sorted last.

- [ ] **Step 1: Write the failing tests**

Create `tests/pricing/test_rolldown_matrix_realised_vol.py`:

```python
# -*- coding: utf-8 -*-
"""RolldownMatrixEngine must use real per-tenor realised vol, never hard-coded constants."""
import math

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.forward_rv_grid import GRID_HISTORY_TENORS, tenor_forward_rv
from src.pricing.rates.live_curve_loader import TENOR_TO_YEARS
from src.pricing.rates.rolldown_matrix import RolldownMatrixEngine

SPOT = {"3M": 4.0, "6M": 4.1, "1Y": 4.2, "2Y": 4.0, "3Y": 3.9, "5Y": 3.95, "7Y": 4.05, "10Y": 4.2}


def _hist(n_rows: int = 90) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2026-01-01", periods=n_rows)
    data = {}
    for i, t in enumerate(GRID_HISTORY_TENORS):
        vol = 0.02 + 0.01 * i  # different vol per tenor
        data[t] = SPOT[t] + np.cumsum(rng.normal(0.0, vol, n_rows))
    return pd.DataFrame(data, index=idx)


def test_no_history_gives_nan_vol_and_insufficient_label():
    opps = RolldownMatrixEngine().compute_rolldown_and_efficiency("USD", SPOT, forward_horizon="3M")
    assert opps
    for o in opps:
        assert math.isnan(o.realized_vol_bps)
        assert math.isnan(o.efficiency_ratio)
        assert "Insufficient history" in o.recommendation
        assert o.realized_vol_bps not in (65.0, 55.0, 45.0, 70.0, 50.0, 40.0)


def test_history_drives_per_tenor_vol_and_z():
    hist = _hist()
    opps = {o.tenor: o for o in RolldownMatrixEngine().compute_rolldown_and_efficiency(
        "USD", SPOT, forward_horizon="3M", hist_curve_df=hist)}
    expected = tenor_forward_rv(hist, "5Y", horizon_months=3)
    assert opps["5Y"].realized_vol_bps == pytest.approx(expected["rv_bp"])
    assert opps["5Y"].z_score == pytest.approx(expected["z_score"])
    assert opps["2Y"].realized_vol_bps != pytest.approx(opps["10Y"].realized_vol_bps)
    ratio = opps["5Y"].total_carry_roll_bps / opps["5Y"].realized_vol_bps
    assert opps["5Y"].efficiency_ratio == pytest.approx(ratio)


def test_rank_handles_nan_and_sorts_valid_first():
    hist = _hist()
    df = RolldownMatrixEngine().rank_cross_market_opportunities(
        {"USD": SPOT, "EUR": SPOT}, forward_horizon="3M", curve_histories={"USD": hist})
    assert "n/a" in set(df["Rolldown / Vol Ratio"])
    first_na = df["Rolldown / Vol Ratio"].tolist().index("n/a")
    assert set(df.iloc[:first_na]["Currency"]) == {"USD"}
    assert set(df.iloc[first_na:]["Currency"]) == {"EUR"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/pricing/test_rolldown_matrix_realised_vol.py -q`
Expected: FAIL. `test_no_history...` fails because vol is `65.0`, and the other two fail with `TypeError: unexpected keyword argument 'hist_curve_df'` / `'curve_histories'`.

- [ ] **Step 3: Implement**

In `src/pricing/rates/rolldown_matrix.py`, add an import after `import pandas as pd`:

```python
from src.pricing.rates.forward_rv_grid import TRADING_DAYS_PER_MONTH, tenor_forward_rv
```

Replace the whole `compute_rolldown_and_efficiency` method and the whole `rank_cross_market_opportunities` method with:

```python
    @staticmethod
    def _tenor_vol_and_z(tenor: str, h_months: int, hist_curve_df: Optional[pd.DataFrame],
                         hist_yield_series: Optional[pd.Series]) -> Tuple[float, float]:
        """Horizon realised vol (bp) and time-series z from real history; (nan, nan) when absent."""
        if hist_curve_df is not None and not hist_curve_df.empty and tenor in hist_curve_df.columns:
            m = tenor_forward_rv(hist_curve_df, tenor, horizon_months=h_months)
            return float(m["rv_bp"]), float(m["z_score"])
        if hist_yield_series is not None and len(hist_yield_series) > 20:
            daily_bp = hist_yield_series.diff().dropna() * 100.0
            return float(daily_bp.std() * np.sqrt(h_months * TRADING_DAYS_PER_MONTH)), float("nan")
        return float("nan"), float("nan")

    @staticmethod
    def _recommend(ratio: float, total_bps: float) -> str:
        if not np.isfinite(ratio):
            return "Insufficient history (no realised vol)"
        if ratio >= 0.5 and total_bps > 0:
            return "Strong Receive (Roll+Carry / RV ≥ 0.5)"
        if ratio <= -0.5 and total_bps < 0:
            return "Strong Pay (Roll+Carry / RV ≤ -0.5)"
        return "Neutral / Relative Value"

    def compute_rolldown_and_efficiency(
        self,
        currency: str,
        spot_curve: Dict[str, float],
        hist_yield_series: Optional[pd.Series] = None,
        forward_horizon: str = "3M",
        hist_curve_df: Optional[pd.DataFrame] = None,
    ) -> List[RolldownOpportunity]:
        """Rolldown + carry per tenor, scaled by real horizon realised vol (never a constant)."""
        h_months = {"3M": 3, "6M": 6, "9M": 9, "1Y": 12, "2Y": 24}.get(forward_horizon, 3)
        h_years = h_months / 12.0
        tenors_map = {"1Y": 12, "2Y": 24, "3Y": 36, "5Y": 60, "7Y": 84, "10Y": 120}
        results = []
        for t_label, t_m in tenors_map.items():
            t_years = t_m / 12.0
            spot_y = self._interpolate_spot_rate(spot_curve, t_years)
            rem_years = max(0.25, t_years - h_years)
            rolldown_bps = (spot_y - self._interpolate_spot_rate(spot_curve, rem_years)) * 100.0
            short_y = self._interpolate_spot_rate(spot_curve, h_years)
            carry_bps = (spot_y - short_y) * (h_years / rem_years) * 100.0
            total = rolldown_bps + carry_bps
            rv_bps, z_score = self._tenor_vol_and_z(t_label, h_months, hist_curve_df, hist_yield_series)
            ratio = total / rv_bps if np.isfinite(rv_bps) and rv_bps > 1e-9 else float("nan")
            results.append(RolldownOpportunity(
                currency=currency.upper(), tenor=t_label, forward_horizon=forward_horizon,
                spot_yield=spot_y, forward_yield=self.compute_forward_rate(spot_curve, h_months, t_m),
                rolldown_bps=rolldown_bps, carry_bps=carry_bps, total_carry_roll_bps=total,
                realized_vol_bps=rv_bps, efficiency_ratio=ratio, z_score=z_score,
                recommendation=self._recommend(ratio, total),
            ))
        return results

    @staticmethod
    def _fmt(value: float, spec: str) -> str:
        return format(value, spec) if np.isfinite(value) else "n/a"

    def rank_cross_market_opportunities(
        self,
        curves_dict: Dict[str, Dict[str, float]],
        forward_horizon: str = "3M",
        curve_histories: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> pd.DataFrame:
        """Aggregate and rank carry & rolldown opportunities; rows without real vol sort last."""
        histories = curve_histories or {}
        rows = []
        for ccy, curve in curves_dict.items():
            for o in self.compute_rolldown_and_efficiency(
                ccy, curve, forward_horizon=forward_horizon, hist_curve_df=histories.get(ccy)
            ):
                rows.append({
                    "Currency": o.currency, "Tenor": o.tenor, "Horizon": o.forward_horizon,
                    "Spot Yield (%)": f"{o.spot_yield:.3f}%", "Fwd Yield (%)": f"{o.forward_yield:.3f}%",
                    "Rolldown (bps)": f"{o.rolldown_bps:+.1f}", "Carry (bps)": f"{o.carry_bps:+.1f}",
                    "Total Roll+Carry (bps)": f"{o.total_carry_roll_bps:+.1f}",
                    "Realized Vol (bps)": self._fmt(o.realized_vol_bps, ".1f"),
                    "Rolldown / Vol Ratio": self._fmt(o.efficiency_ratio, "+.2f"),
                    "Z-Score": self._fmt(o.z_score, "+.2f"),
                    "Action": o.recommendation,
                })
        df = pd.DataFrame(rows)
        if not df.empty:
            key = pd.to_numeric(df["Rolldown / Vol Ratio"], errors="coerce")
            df = df.assign(_k=key).sort_values("_k", ascending=False, na_position="last").drop(columns="_k")
        return df
```

Also update the class docstring line `Computes forward yield curves, roll down, carry, realized volatility,` to add: `Realised vol comes only from supplied DAO history (horizon-scaled, per tenor); absent history yields NaN.`

- [ ] **Step 4: Run new tests + legacy regression**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/pricing/test_rolldown_matrix_realised_vol.py tests/pricing/test_forward_rv_grid.py "tests/test_p1a_quant_pricing_remediation.py" -q`
Expected: all pass (3 + 7 + existing p1a tests).

- [ ] **Step 5: Commit**

```powershell
git add src/pricing/rates/rolldown_matrix.py tests/pricing/test_rolldown_matrix_realised_vol.py
git commit -m "fix(rates): rolldown/vol uses real per-tenor horizon RV from DAO history; remove hard-coded vol constants"
```

---

### Task 3: DB-only history loader + Forward RV Grid in the Rates tab

**Files:**
- Modify: `src/pricing/rates/curve_pca_engine.py:103-130` (add `allow_ingest` passthrough)
- Modify: `src/dash_app/tabs/rates_tab.py` (imports near L34-36; new cached function after `cached_curve_pca` ~L210; new renderer function; rolldown branch ~L903-973)
- Test: `tests/pricing/test_forward_rv_grid.py` (append one rendering test)

**Interfaces:**
- Consumes: `build_forward_rv_grid`, `GRID_HISTORY_TENORS` (Task 1); `rank_cross_market_opportunities(..., curve_histories=)` and `compute_rolldown_and_efficiency(..., hist_curve_df=)` (Task 2).
- Produces:
  - `CurvePCAEngine.fetch_curve_history(currency, lookback_days=365, tenors=PCA_DEFAULT_TENORS, min_obs=30, allow_ingest: bool = True) -> pd.DataFrame`
  - `rates_tab.cached_forward_rv_histories(lookback_days: int = 400) -> dict[str, pd.DataFrame]`
  - `rates_tab._render_forward_rv_grid(histories: dict[str, pd.DataFrame]) -> html.Div`

- [ ] **Step 1: Write the failing rendering test**

Append to `tests/pricing/test_forward_rv_grid.py`:

```python
def test_rates_tab_renders_forward_rv_grid_from_histories():
    from src.dash_app.tabs import rates_tab

    div = rates_tab._render_forward_rv_grid({"USD": _linear_hist(90)})
    text = str(div)
    assert "Forward RV Grid" in text
    assert "rates-forward-rv-grid" in text
    empty = str(rates_tab._render_forward_rv_grid({}))
    assert "INSUFFICIENT" in empty or "No canonical curve history" in empty
```

- [ ] **Step 2: Run to verify it fails**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/pricing/test_forward_rv_grid.py::test_rates_tab_renders_forward_rv_grid_from_histories -q`
Expected: FAIL with `AttributeError: module 'src.dash_app.tabs.rates_tab' has no attribute '_render_forward_rv_grid'`

- [ ] **Step 3: Add `allow_ingest` passthrough in `curve_pca_engine.py`**

Change the signature of `fetch_curve_history` to:

```python
    def fetch_curve_history(
        self,
        currency: str,
        lookback_days: int = 365,
        tenors: Sequence[str] = PCA_DEFAULT_TENORS,
        min_obs: int = 30,
        allow_ingest: bool = True,
    ) -> pd.DataFrame:
```

and in its `load_live_history(...)` call add the keyword argument `allow_ingest=allow_ingest,` after `fields=("close_price",),`. Nothing else changes, and the default keeps the PCA tab's behaviour identical.

- [ ] **Step 4: Wire into `rates_tab.py`**

4a. Add an import next to `from src.pricing.rates.butterfly_engine import ButterflyEngine`:

```python
from src.pricing.rates.forward_rv_grid import GRID_HISTORY_TENORS, build_forward_rv_grid
```

4b. Add after `cached_curve_pca(...)`:

```python
@cache.memoize(timeout=300)
def cached_forward_rv_histories(lookback_days: int = 400):
    """DB-only daily par-curve histories (date×tenor, %) for Forward RV Grid & rolldown RV."""
    histories = {}
    for ccy in _RATES_DEFAULT_CCYS:
        hist = curve_pca_engine.fetch_curve_history(
            ccy, lookback_days=lookback_days, tenors=GRID_HISTORY_TENORS, min_obs=30, allow_ingest=False,
        )
        if hist is not None and not hist.empty:
            histories[ccy] = hist
    return histories
```

4c. Add the renderer near the other module-level helpers (before `layout()`):

```python
def _render_forward_rv_grid(histories):
    """Vrate Sheet3 port: per-currency Level / Fwd−Spot roll / Z / 3M RV / Roll÷RV grid."""
    from src.dash_app.components.ag_grid import create_ag_grid
    grid = build_forward_rv_grid(histories or {}, horizon_months=3)
    if grid.empty:
        return dbc.Alert("DataStatus.INSUFFICIENT: No canonical curve history available for the "
                         "Forward RV Grid. Run curve ingestion from the Data Ingestion tab.", color="warning")
    valid = grid[grid["Status"] == "VALID"]
    pivot = valid.pivot_table(index="Currency", columns="Instrument", values="Roll / RV", aggfunc="last")
    pivot = pivot.reindex(columns=[c for c in grid["Instrument"].unique() if c in pivot.columns])
    fig = go.Figure(go.Heatmap(
        z=pivot.to_numpy(), x=list(pivot.columns), y=list(pivot.index), colorscale="RdYlGn", zmid=0,
        text=[[("" if pd.isna(v) else f"{v:+.2f}") for v in row] for row in pivot.to_numpy()],
        texttemplate="%{text}", colorbar=dict(title="Roll / RV"),
    ))
    fig.update_layout(title="3M Forward Roll ÷ 3M Realised Vol (Fwd − Spot, DAO history)",
                      template="plotly_dark", plot_bgcolor="rgba(0,0,0,0)",
                      paper_bgcolor="rgba(0,0,0,0)", height=360)
    return html.Div([
        html.H5("Forward RV Grid (Vrate Sheet3 · 3M forward)", className="mt-4"),
        html.P("Roll = 3M-forward minus spot (bp). Z = forward vs its last 63 obs. RV = std of daily "
               "forward changes × √63. Outright levels in %, spreads/flies in bp. Rows with < 64 obs "
               "show INSUFFICIENT_HISTORY.", className="small text-muted"),
        dcc.Graph(figure=fig),
        create_ag_grid(grid, id="rates-forward-rv-grid", title="Forward RV Grid", height=420,
                       page_size=20, floating_filter=True, quick_filter=True,
                       csv_filename="rates_forward_rv_grid.csv", status_cols=("Status",)),
    ])
```

4d. In the rolldown branch (`elif active_tab in ["tab-rolldown", "tab-7", 7]:`), right after `live_curves = cached_fetch_live_rates_curves()`, add:

```python
        rv_histories = cached_forward_rv_histories()
```

Change `rank_df = rolldown_engine.rank_cross_market_opportunities(live_curves, forward_horizon="3M")` to:

```python
        rank_df = rolldown_engine.rank_cross_market_opportunities(
            live_curves, forward_horizon="3M", curve_histories=rv_histories
        )
```

Change the heatmap loop body so it passes history and keeps NaN as a blank cell:

```python
            opps = rolldown_engine.compute_rolldown_and_efficiency(
                ccy, live_curves[ccy], forward_horizon="3M", hist_curve_df=rv_histories.get(ccy)
            )
            opp_map = {o.tenor: o.efficiency_ratio for o in opps}
            for t in tenors:
                val = opp_map.get(t, float("nan"))
                row_vals.append(round(val, 2) if pd.notna(val) else None)
```

Change the heatmap `text=` argument to `text=[[("" if val is None else f"{val:+.2f}") for val in row] for row in z_matrix],`. Then append `_render_forward_rv_grid(rv_histories)` as the last child of the returned `html.Div([...])` (after `table_rolldown`).

- [ ] **Step 5: Run tests**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/pricing/test_forward_rv_grid.py tests/pricing/test_rolldown_matrix_realised_vol.py "tests/test_p1a_quant_pricing_remediation.py" -q`
Expected: all pass.

- [ ] **Step 6: Timing and AST check against the live DB**

Write `C:\Users\carso\.gemini\antigravity\brain\0289deee-74b6-45e0-a7b8-f16d98177f75\scratch\check_fwd_grid_live.py`:

```python
import ast, sys, time
sys.path.insert(0, r"c:\PythonN")
from src.pricing.rates.curve_pca_engine import CurvePCAEngine
from src.pricing.rates.forward_rv_grid import GRID_HISTORY_TENORS, build_forward_rv_grid

t0 = time.time()
eng = CurvePCAEngine()
hist = {c: eng.fetch_curve_history(c, 400, GRID_HISTORY_TENORS, 30, allow_ingest=False)
        for c in ["USD", "EUR", "SGD", "KRW", "INR", "JPY", "GBP", "CNH", "HKD", "THB"]}
hist = {k: v for k, v in hist.items() if not v.empty}
grid = build_forward_rv_grid(hist)
print(f"load+grid {time.time()-t0:.1f}s ccys={list(hist)} rows={len(grid)}")
print(grid.groupby("Status").size().to_dict())
print(grid[grid.Currency.isin(["USD", "SGD"])].to_string())
for f in [r"c:\PythonN\src\pricing\rates\forward_rv_grid.py", r"c:\PythonN\src\pricing\rates\rolldown_matrix.py"]:
    tree = ast.parse(open(f, encoding="utf-8").read())
    over = [(n.name, n.end_lineno - n.lineno + 1) for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.end_lineno - n.lineno + 1 > 50]
    print(f, "funcs>50:", over)
```

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe C:\Users\carso\.gemini\antigravity\brain\0289deee-74b6-45e0-a7b8-f16d98177f75\scratch\check_fwd_grid_live.py`
Expected: no `Bloomberg ... BDH` lines, `funcs>50: []` for both files, VALID rows for USD/EUR/GBP/SGD/KRW/JPY/CNH/HKD, INR rows `INSUFFICIENT_HISTORY` (≈50 obs today), and load+grid well under 15 s. If it takes over 15 s, stop and report. Do not add caching hacks; the follow-up would be a materialized view.

- [ ] **Step 7: Commit**

```powershell
git add src/pricing/rates/curve_pca_engine.py src/dash_app/tabs/rates_tab.py tests/pricing/test_forward_rv_grid.py
git commit -m "feat(rates): Forward RV Grid + real-vol rolldown in Carry & Rolldown tab (DB-only histories)"
```

---

### Task 4: Live UAT, merge

**Files:** none (verification only)

- [ ] **Step 1: Start Dash daemon**

Run (IsDaemon=true): `C:\Users\carso\anaconda3\envs\antig\python.exe c:\PythonN\pikachu_dash.py`

- [ ] **Step 2: Browser UAT (browser subagent, Model "flash")**

Brief: open `http://127.0.0.1:8050/rates` and click sub-tab **"Carry & Rolldown (Vrate)"**. Report:
- console errors and HTTP 4xx/5xx (both expected 0);
- the `Realized Vol (bps)` column has different values across tenors of the same currency and contains none of the old constants 65.0/55.0/45.0/70.0/50.0/40.0 repeated per currency (or shows `n/a` where history is missing);
- the "Forward RV Grid" heading, heatmap and the `rates-forward-rv-grid` table are present;
- USD row count and the Status values seen;
- a screenshot.
Verify the screenshot path via `BROWSER_HOST_FACTS` before citing it.

- [ ] **Step 3: Regression subset**

Run: `C:\Users\carso\anaconda3\envs\antig\python.exe -m pytest tests/pricing tests/test_p1a_quant_pricing_remediation.py -q`
Expected: no new failures compared with `master` (if anything fails, run the same command on `master` to compare).

- [ ] **Step 4: Merge (after user sign-off on UAT)**

```powershell
git checkout master; git merge --ff-only feat/forward-rv-grid; git log -n 4 --oneline
```

Do not push until the user approves.

---

## Out of scope (follow-ups noted in rates_workbook_lessons.md)

- Horizon selector (6M/1Y) in the UI. The engine already supports `horizon_months`, and `Roll / Qtr` normalises it.
- Cross-market beta spread module (SORA − β·SOFR with rolling carry-adjusted P&L).
- Multi-window (63/126/252) fair-value regression and IMM forward-strip residuals.
- Retiring the orphan `src/analytics/engines/rates_forward_rv_engine.py`.
- Materialized view for the grid if live load time becomes an issue.

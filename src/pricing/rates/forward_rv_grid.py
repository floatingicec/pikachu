# -*- coding: utf-8 -*-
"""
Forward RV Grid — live port of the Vrate ``Sheet3`` cross-market dashboard.

For each currency and instrument (outright 1Y/2Y/5Y/10Y, spreads 1s2s/2s5s/5s10s,
fly 2s5s10s) it compares the spot instrument with its forward-start version:
  * Roll = Fwd − Spot (bp)  (breakeven move over the horizon)
  * Z-score of the forward over ``window`` observations (time-series)
  * Horizon realised vol = std(daily Δfwd) × √(horizon days)
  * Roll / RV

Curve convention: each row uses only its finite pillars. Spot rates are linearly
interpolated inside the finite pillar range, held flat below the first finite pillar,
and linearly extrapolated beyond the last finite pillar using the slope of the last
two finite pillars. The forward formula F = (R(s+T)·(s+T) − R(s)·s) / T is a linear
zero-rate approximation applied to par rates (screening-grade).

Strictly zero-mock: instruments lacking pillars are skipped; instruments lacking
history return status INSUFFICIENT_HISTORY with NaN metrics. Currencies lagging
the freshest row by more than ``STALE_LAG_BDAYS`` business days are flagged STALE.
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
LONG_END_TENORS = ("20Y", "30Y")
STATUS_VALID = "VALID"
STATUS_STALE = "STALE"
STATUS_INSUFFICIENT = "INSUFFICIENT_HISTORY"
STALE_LAG_BDAYS = 5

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
    "Roll / RV", "Obs", "As Of", "Lag (bd)", "Status",
]


def _validate_horizon_months(horizon_months: int) -> None:
    if isinstance(horizon_months, bool) or not isinstance(horizon_months, (int, np.integer)) or horizon_months <= 0:
        raise ValueError("horizon_months must be a positive integer")


def _pillars(curve_hist: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    cols = sorted((c for c in curve_hist.columns if c in TENOR_TO_YEARS), key=lambda c: TENOR_TO_YEARS[c])
    return np.array([TENOR_TO_YEARS[c] for c in cols], dtype=float), cols


def _interp_extrap_row(target: float, pillar_years: np.ndarray, row: np.ndarray) -> float:
    """Linearly interpolate finite pillars; flat below first, last-segment slope beyond last."""
    mask = np.isfinite(row)
    if int(mask.sum()) < 2:
        return float("nan")
    px, py = pillar_years[mask], row[mask]
    if target <= px[0]:
        return float(py[0])
    if target > px[-1]:
        dx = px[-1] - px[-2]
        return float(py[-1]) if dx <= 0 else float(py[-1] + (py[-1] - py[-2]) / dx * (target - px[-1]))
    return float(np.interp(target, px, py))


def spot_rate_series(curve_hist: pd.DataFrame, years: float) -> pd.Series:
    """Interpolate each row (%) linearly in numeric years (flat short end, last-slope long end)."""
    pillar_years, cols = _pillars(curve_hist)
    if len(cols) < 2:
        return pd.Series(dtype=float)
    mat = curve_hist[cols].to_numpy(dtype=float)
    target = float(years)
    vals = [_interp_extrap_row(target, pillar_years, row) for row in mat]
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
    aligned = pd.concat({"spot": spot_bp, "fwd": fwd_bp}, axis=1).dropna().sort_index()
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
    _validate_horizon_months(horizon_months)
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
        "As Of": str(m["as_of"])[:10] if m["as_of"] is not None else "",
        "Lag (bd)": None, "Status": m["status"],
    }


def _apply_staleness(df: pd.DataFrame) -> pd.DataFrame:
    """Populate business-day lag vs freshest row and downgrade lagging VALID rows to STALE."""
    if df.empty:
        return df
    dates = [np.datetime64(s, "D") if s else None for s in df["As Of"]]
    valid_dates = [d for d in dates if d is not None]
    if not valid_dates:
        return df
    latest = max(valid_dates)
    lags = [int(np.busday_count(d, latest)) if d is not None else None for d in dates]
    df["Lag (bd)"] = pd.Series(lags, index=df.index, dtype=object)
    stale_mask = [s == STATUS_VALID and lag is not None and lag > STALE_LAG_BDAYS
                  for s, lag in zip(df["Status"], lags)]
    df.loc[stale_mask, "Status"] = STATUS_STALE
    return df


def build_forward_rv_grid(curve_histories: Mapping[str, pd.DataFrame], horizon_months: int = 3,
                          window: int = DEFAULT_WINDOW) -> pd.DataFrame:
    """One row per (currency, instrument) whose pillars all exist in that currency's history."""
    _validate_horizon_months(horizon_months)
    rows = []
    for ccy, hist in curve_histories.items():
        if hist is None or hist.empty:
            continue
        for name, spec in INSTRUMENTS.items():
            if not all(t in hist.columns for t in spec["weights"]):
                continue
            metrics = _instrument_metrics(hist, spec["weights"], horizon_months, window)
            rows.append(_grid_row(str(ccy).upper(), name, spec, metrics, horizon_months))
    return _apply_staleness(pd.DataFrame(rows, columns=GRID_COLUMNS))

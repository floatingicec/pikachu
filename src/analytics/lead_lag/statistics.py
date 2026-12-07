# -*- coding: utf-8 -*-
"""Econometric lead-lag tests: stationarity, CCF+HAC, Granger/TY, Jordà LP, VECM, rolling."""
from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass
from typing import Any, Optional

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.tsa.api import VAR
from statsmodels.tsa.stattools import adfuller, grangercausalitytests, kpss
from statsmodels.tsa.vector_ar.vecm import VECM

from src.strategies.cross_fx_vecm import CrossFXCointegration

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StationaryResult:
    """Result of stationarity transformation with ADF and KPSS diagnostics."""

    series: pd.Series
    transform: str
    adf_pvalue: float
    kpss_pvalue: float
    is_stationary: bool


def _newey_west_lag(n_obs: int) -> int:
    """Automatic Newey-West bandwidth (floor(4 * (n/100)^(2/9)))."""
    return max(1, int(np.floor(4.0 * (max(n_obs, 1) / 100.0) ** (2.0 / 9.0))))


def make_stationary(series: pd.Series, transform: str) -> StationaryResult:
    """Transform ``series`` (`logret` | `diff` | `level_diff` | `none`) and run ADF/KPSS."""
    clean = pd.to_numeric(series, errors="coerce").dropna().sort_index()
    mode = str(transform or "diff").strip().lower()
    if mode == "logret":
        pos = clean[clean > 0.0]
        out = np.log(pos).diff().dropna()
    elif mode in ("diff", "level_diff"):
        out = clean.diff().dropna()
    elif mode in ("none", "level"):
        out = clean
    else:
        raise ValueError(f"Unsupported stationarity transform: {transform!r}")

    adf_p, kpss_p = float("nan"), float("nan")
    if len(out) >= 20 and float(out.std(ddof=0)) > 1e-12:
        arr = out.to_numpy(dtype=float)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                adf_p = float(adfuller(arr, autolag="AIC")[1])
            except Exception:
                adf_p = float("nan")
            try:
                kpss_p = float(kpss(arr, regression="c", nlags="auto")[1])
            except Exception:
                kpss_p = float("nan")
    is_stat = bool(np.isfinite(adf_p) and adf_p < 0.05 and (not np.isfinite(kpss_p) or kpss_p >= 0.05))
    return StationaryResult(out.rename(series.name), mode, adf_p, kpss_p, is_stat)


def _ccf_row(df: pd.DataFrame, lag: int) -> dict[str, Any]:
    """Compute correlation, Bartlett SE/z, and Newey-West HAC SE/t/p at single lag."""
    sub = pd.DataFrame({"xk": df["x"].shift(lag), "y": df["y"]}).dropna()
    n = len(sub)
    nan_row = {
        "lag": int(lag), "corr": float("nan"), "bartlett_se": float("nan"),
        "bartlett_z": float("nan"), "hac_se": float("nan"), "hac_t": float("nan"),
        "hac_p": float("nan"), "n_obs": int(n),
    }
    if n < 12:
        return nan_row
    xv = sub["xk"].to_numpy(dtype=float)
    yv = sub["y"].to_numpy(dtype=float)
    sx, sy = float(np.std(xv, ddof=0)), float(np.std(yv, ddof=0))
    if sx <= 1e-12 or sy <= 1e-12:
        return nan_row
    zx, zy = (xv - np.mean(xv)) / sx, (yv - np.mean(yv)) / sy
    corr = float(np.clip(np.mean(zx * zy), -1.0, 1.0))
    b_se = float(1.0 / np.sqrt(n))
    fit = sm.OLS(zy, sm.add_constant(zx)).fit(cov_type="HAC", cov_kwds={"maxlags": _newey_west_lag(n)})
    return {
        "lag": int(lag), "corr": corr, "bartlett_se": b_se, "bartlett_z": float(corr / b_se),
        "hac_se": float(fit.bse[1]), "hac_t": float(fit.tvalues[1]), "hac_p": float(fit.pvalues[1]),
        "n_obs": int(n),
    }


def compute_ccf(x: pd.Series, y: pd.Series, max_lag: int = 10) -> pd.DataFrame:
    """Compute cross-correlation ``corr(x_{t-k}, y_t)`` for ``k in -max_lag..+max_lag``.

    Positive ``lag > 0`` means ``X`` leads ``Y``.
    """
    cols = ["lag", "corr", "bartlett_se", "bartlett_z", "hac_se", "hac_t", "hac_p", "n_obs"]
    df = pd.concat([pd.to_numeric(x, errors="coerce").rename("x"), pd.to_numeric(y, errors="coerce").rename("y")], axis=1, join="inner").dropna()
    if df.empty or max_lag < 1:
        return pd.DataFrame(columns=cols)
    rows = [_ccf_row(df, k) for k in range(-int(max_lag), int(max_lag) + 1)]
    return pd.DataFrame(rows, columns=cols)


def _select_var_lags(df: pd.DataFrame, max_lag: int) -> tuple[int, int]:
    """Select VAR AIC and BIC lag order within ``[1, max_lag]``."""
    cap = min(int(max_lag), max(1, (len(df) - 10) // 4))
    if cap < 1 or len(df) < 20:
        return 1, 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            sel = VAR(df.to_numpy(dtype=float)).select_order(maxlags=cap)
        aic = int(sel.aic) if (sel.aic is not None and int(sel.aic) >= 1) else 1
        bic = int(sel.bic) if (sel.bic is not None and int(sel.bic) >= 1) else 1
        return min(aic, cap), min(bic, cap)
    except Exception:
        return 1, 1


def _granger_direction(df: pd.DataFrame, target_col: str, cause_col: str, aic_lag: int, max_lag: int) -> dict[str, Any]:
    """Run SSR F-test Granger causality for ``cause_col -> target_col``."""
    empty = {
        "lag1_f": float("nan"), "lag1_p": float("nan"), "aic_lag": int(aic_lag),
        "aic_f": float("nan"), "aic_p": float("nan"), "max_f": float("nan"),
        "max_p": float("nan"), "min_p": float("nan"),
    }
    cap = min(int(max_lag), max(1, (len(df) - 8) // 3))
    if len(df) < cap * 3 + 8:
        return empty
    arr = df[[target_col, cause_col]].to_numpy(dtype=float)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = grangercausalitytests(arr, maxlag=cap, verbose=False)
    except Exception as exc:
        logger.debug("Granger test skipped (%s->%s): %s", cause_col, target_col, exc)
        return empty
    a_key = min(max(1, aic_lag), cap)
    f1, p1 = res[1][0]["ssr_ftest"][0], res[1][0]["ssr_ftest"][1]
    fa, pa = res[a_key][0]["ssr_ftest"][0], res[a_key][0]["ssr_ftest"][1]
    fm, pm = res[cap][0]["ssr_ftest"][0], res[cap][0]["ssr_ftest"][1]
    p_all = [float(res[k][0]["ssr_ftest"][1]) for k in range(1, cap + 1)]
    return {
        "lag1_f": float(f1), "lag1_p": float(p1), "aic_lag": int(a_key),
        "aic_f": float(fa), "aic_p": float(pa), "max_f": float(fm),
        "max_p": float(pm), "min_p": float(min(p_all)),
    }


def _toda_yamamoto_dir(target: pd.Series, cause: pd.Series, p_lag: int) -> float:
    """Compute Toda-Yamamoto (d_max=1) Wald p-value testing ``cause_{t-1..t-p} == 0``."""
    aug = int(p_lag) + 1
    cols: dict[str, pd.Series] = {"y": target}
    for k in range(1, aug + 1):
        cols[f"yl{k}"] = target.shift(k)
        cols[f"xl{k}"] = cause.shift(k)
    mat = pd.DataFrame(cols).dropna()
    if len(mat) < 2 * aug + 10:
        return float("nan")
    exog = sm.add_constant(mat.drop(columns=["y"]).to_numpy(dtype=float))
    try:
        fit = sm.OLS(mat["y"].to_numpy(dtype=float), exog).fit()
        x_cols = [i + 1 for i, c in enumerate(mat.drop(columns=["y"]).columns) if c.startswith("xl") and int(c[2:]) <= p_lag]
        rmat = np.zeros((len(x_cols), exog.shape[1]), dtype=float)
        for r_i, c_i in enumerate(x_cols):
            rmat[r_i, c_i] = 1.0
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return float(fit.wald_test(rmat, scalar=True).pvalue)
    except Exception:
        return float("nan")


def compute_bidirectional_granger(
    x: pd.Series,
    y: pd.Series,
    max_lag: int = 5,
    level_x: Optional[pd.Series] = None,
    level_y: Optional[pd.Series] = None,
) -> dict[str, Any]:
    """Run bidirectional VAR Granger causality and optional Toda-Yamamoto level Wald check."""
    df = pd.concat([pd.to_numeric(x, errors="coerce").rename("x"), pd.to_numeric(y, errors="coerce").rename("y")], axis=1, join="inner").dropna()
    aic_lag, bic_lag = _select_var_lags(df, max_lag)
    xy = _granger_direction(df, "y", "x", aic_lag, max_lag)
    yx = _granger_direction(df, "x", "y", aic_lag, max_lag)
    ty: Optional[dict[str, Any]] = None
    if level_x is not None and level_y is not None:
        lv = pd.concat([pd.to_numeric(level_x, errors="coerce").rename("lx"), pd.to_numeric(level_y, errors="coerce").rename("ly")], axis=1, join="inner").dropna()
        p_ty = max(1, min(int(aic_lag), int(max_lag)))
        ty = {
            "p_lag": p_ty,
            "x_to_y_wald_p": _toda_yamamoto_dir(lv["ly"], lv["lx"], p_ty),
            "y_to_x_wald_p": _toda_yamamoto_dir(lv["lx"], lv["ly"], p_ty),
        }
    return {"aic_lag": aic_lag, "bic_lag": bic_lag, "x_to_y": xy, "y_to_x": yx, "toda_yamamoto": ty}


def _lp_horizon_row(y: pd.Series, xs: pd.Series, h: int, p: int) -> dict[str, Any]:
    """Estimate single-horizon Jordà cumulative local projection with HAC(h) SE."""
    cum_y = sum(y.shift(-j) for j in range(1, h + 1))
    cols: dict[str, pd.Series] = {"dep": cum_y, "shock": xs}
    for k in range(1, p + 1):
        cols[f"yl{k}"] = y.shift(k)
        cols[f"xl{k}"] = xs.shift(k)
    mat = pd.DataFrame(cols).dropna()
    n = len(mat)
    if n < 2 * p + 12:
        return {"horizon": h, "beta": float("nan"), "se": float("nan"), "ci_low": float("nan"), "ci_high": float("nan"), "t_stat": float("nan"), "p_val": float("nan"), "n_obs": n}
    exog = sm.add_constant(mat.drop(columns=["dep"]).to_numpy(dtype=float))
    fit = sm.OLS(mat["dep"].to_numpy(dtype=float), exog).fit(cov_type="HAC", cov_kwds={"maxlags": max(1, h)})
    beta, se = float(fit.params[1]), float(fit.bse[1])
    return {
        "horizon": int(h), "beta": beta, "se": se,
        "ci_low": float(beta - 1.959964 * se), "ci_high": float(beta + 1.959964 * se),
        "t_stat": float(fit.tvalues[1]), "p_val": float(fit.pvalues[1]), "n_obs": int(n),
    }


def compute_local_projections(x: pd.Series, y: pd.Series, max_horizon: int = 10, control_lags: int = 2) -> pd.DataFrame:
    """Compute Jordà (2005) cumulative impulse response to a 1-sigma shock in ``x``."""
    cols = ["horizon", "beta", "se", "ci_low", "ci_high", "t_stat", "p_val", "n_obs"]
    df = pd.concat([pd.to_numeric(x, errors="coerce").rename("x"), pd.to_numeric(y, errors="coerce").rename("y")], axis=1, join="inner").dropna()
    if len(df) < 20 or max_horizon < 1:
        return pd.DataFrame(columns=cols)
    sx = float(df["x"].std(ddof=0))
    if sx <= 1e-12:
        return pd.DataFrame(columns=cols)
    xs = (df["x"] - float(df["x"].mean())) / sx
    rows = [_lp_horizon_row(df["y"], xs, h, max(0, int(control_lags))) for h in range(1, int(max_horizon) + 1)]
    return pd.DataFrame(rows, columns=cols)


def _hasbrouck_midpoint(pair_arr: np.ndarray, alpha_x: float, alpha_y: float) -> tuple[float, float]:
    """Compute Hasbrouck (1995) Information Share midpoints over both Cholesky orderings."""
    try:
        fit = VECM(pair_arr, k_ar_diff=1, coint_rank=1, deterministic="ci").fit()
        omega = np.asarray(fit.sigma_u, dtype=float)
        psi = np.array([alpha_y, -alpha_x], dtype=float)
        total_var = float(psi @ omega @ psi)
        if not np.isfinite(total_var) or total_var <= 1e-18:
            return float("nan"), float("nan")
        f1 = np.linalg.cholesky(omega)
        is_x_1 = float((psi @ f1)[0] ** 2 / total_var)
        perm = np.array([1, 0])
        omega_p = omega[np.ix_(perm, perm)]
        psi_p = psi[perm]
        f2 = np.linalg.cholesky(omega_p)
        is_x_2 = float((psi_p @ f2)[1] ** 2 / total_var)
        mid_x = float(np.clip(0.5 * (is_x_1 + is_x_2), 0.0, 1.0))
        return mid_x, float(1.0 - mid_x)
    except Exception:
        return float("nan"), float("nan")


def compute_vecm_price_discovery(px_x: pd.Series, px_y: pd.Series) -> dict[str, Any]:
    """Compute cointegration diagnostics, Gonzalo-Granger shares, and Hasbrouck midpoints."""
    pair = pd.concat([pd.to_numeric(px_x, errors="coerce").rename("x"), pd.to_numeric(px_y, errors="coerce").rename("y")], axis=1, join="inner").dropna()
    diag = CrossFXCointegration().analyze_pair(pair, leg1="x", leg2="y")
    alpha = diag.get("vecm_alpha")
    ax, ay = (float(alpha[0]), float(alpha[1])) if (alpha and len(alpha) >= 2) else (float("nan"), float("nan"))
    gg_x, gg_y, hb_x, hb_y = float("nan"), float("nan"), float("nan"), float("nan")
    if np.isfinite(ax) and np.isfinite(ay) and (abs(ax) + abs(ay)) > 1e-12:
        denom = abs(ax) + abs(ay)
        gg_x = float(abs(ay) / denom)
        gg_y = float(abs(ax) / denom)
        hb_x, hb_y = _hasbrouck_midpoint(pair.to_numpy(dtype=float), ax, ay)
    return {
        "observations": int(diag.get("observations", len(pair))),
        "cointegrated": bool(diag.get("is_cointegrated") or diag.get("johansen_cointegrated")),
        "eg_pvalue": float(diag.get("eg_pvalue", 1.0)),
        "johansen_cointegrated": bool(diag.get("johansen_cointegrated", False)),
        "half_life": float(diag.get("half_life", float("inf"))),
        "alpha_x": ax,
        "alpha_y": ay,
        "gg_share_x": gg_x,
        "gg_share_y": gg_y,
        "hasbrouck_mid_x": hb_x,
        "hasbrouck_mid_y": hb_y,
    }


def compute_rolling_lead_lag(x: pd.Series, y: pd.Series, lag: int = 1, window: int = 252, step: int = 5) -> pd.DataFrame:
    """Compute trailing causal lagged correlation, OLS beta, and HAC t-stat."""
    cols = ["date", "corr", "beta", "hac_t"]
    sub = pd.DataFrame({"xk": pd.to_numeric(x, errors="coerce").shift(int(lag)), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    win = max(15, int(window))
    stride = max(1, int(step))
    if len(sub) < win:
        return pd.DataFrame(columns=cols)
    rows: list[dict[str, Any]] = []
    nw_lag = _newey_west_lag(win)
    for end in range(win, len(sub) + 1, stride):
        chunk = sub.iloc[end - win : end]
        xv = chunk["xk"].to_numpy(dtype=float)
        yv = chunk["y"].to_numpy(dtype=float)
        sx, sy = float(np.std(xv, ddof=0)), float(np.std(yv, ddof=0))
        if sx <= 1e-12 or sy <= 1e-12:
            continue
        corr = float(np.corrcoef(xv, yv)[0, 1])
        fit = sm.OLS(yv, sm.add_constant(xv)).fit(cov_type="HAC", cov_kwds={"maxlags": nw_lag})
        rows.append({"date": chunk.index[-1], "corr": corr, "beta": float(fit.params[1]), "hac_t": float(fit.tvalues[1])})
    return pd.DataFrame(rows, columns=cols)

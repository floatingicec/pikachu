# -*- coding: utf-8 -*-
"""5-methodology anti-overfitting validation and verdict classification for LeadLagEngine."""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats


def _is_fin(val: Any) -> bool:
    """Return True iff ``val`` is a finite real scalar."""
    if val is None or isinstance(val, bool):
        return False
    try:
        return bool(math.isfinite(float(val)))
    except (TypeError, ValueError):
        return False


def benjamini_hochberg_fdr(pvals: Sequence[float]) -> list[float]:
    """Compute monotonic Benjamini-Hochberg FDR q-values while preserving NaNs."""
    out = [float("nan")] * len(pvals)
    valid = [(i, float(np.clip(float(p), 0.0, 1.0))) for i, p in enumerate(pvals) if _is_fin(p)]
    m = len(valid)
    if m == 0:
        return out
    valid.sort(key=lambda pair: pair[1])
    raw = np.array([p * m / (rank + 1) for rank, (_, p) in enumerate(valid)], dtype=float)
    monotone = np.minimum.accumulate(raw[::-1])[::-1]
    monotone = np.clip(monotone, 0.0, 1.0)
    for (orig_idx, _), q_val in zip(valid, monotone):
        out[orig_idx] = float(q_val)
    return out


def _build_lag_matrix(x: pd.Series, y: pd.Series, min_lag: int, max_lag: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Construct aligned ``(y_vec, x_restricted_ar1, x_unrestricted)`` arrays."""
    lo, hi = max(1, int(min_lag)), max(int(min_lag), int(max_lag))
    xs = pd.to_numeric(x, errors="coerce")
    ys = pd.to_numeric(y, errors="coerce")
    cols: dict[str, pd.Series] = {"y": ys, "yl1": ys.shift(1)}
    for k in range(lo, hi + 1):
        cols[f"xl{k}"] = xs.shift(k)
    df = pd.DataFrame(cols).dropna()
    if df.empty:
        empty = np.empty((0, 0), dtype=float)
        return np.empty(0, dtype=float), empty, empty
    yv = df["y"].to_numpy(dtype=float)
    ones = np.ones((len(df), 1), dtype=float)
    xr = np.column_stack([ones, df["yl1"].to_numpy(dtype=float)])
    x_lags = df[[f"xl{k}" for k in range(lo, hi + 1)]].to_numpy(dtype=float)
    xu = np.column_stack([xr, x_lags])
    return yv, xr, xu


def _clark_west_hac(e_r: np.ndarray, e_u: np.ndarray, yhat_r: np.ndarray, yhat_u: np.ndarray, max_lag: int) -> tuple[float, float]:
    """Compute Clark-West (2007) MSPE-adjusted HAC t-stat and one-sided p-value."""
    f_t = (e_r ** 2) - ((e_u ** 2) - ((yhat_r - yhat_u) ** 2))
    n = len(f_t)
    if n < 10 or float(np.std(f_t, ddof=0)) <= 1e-15:
        return float("nan"), float("nan")
    fit = sm.OLS(f_t, np.ones((n, 1), dtype=float)).fit(cov_type="HAC", cov_kwds={"maxlags": max(1, int(max_lag))})
    t_val = float(fit.tvalues[0])
    p_val = float(stats.t.sf(t_val, df=max(1, n - 1)))
    return t_val, p_val


def expanding_oos_lag_test(
    x: pd.Series,
    y: pd.Series,
    min_lag: int = 1,
    max_lag: int = 1,
    min_train: int = 252,
    refit_step: int = 5,
) -> dict[str, Any]:
    """Strictly causal expanding-window OLS vs AR(1) benchmark with Clark-West HAC test."""
    empty = {"n_oos": 0, "oos_r2": float("nan"), "rmse_skill": float("nan"), "cw_t": float("nan"), "cw_p": float("nan")}
    yv, xr, xu = _build_lag_matrix(x, y, min_lag, max_lag)
    n = len(yv)
    m_tr = max(xu.shape[1] + 5 if xu.ndim == 2 and xu.size else 10, int(min_train))
    if n <= m_tr + 5:
        return empty
    stride = max(1, int(refit_step))
    n_oos = n - m_tr
    yhat_r = np.empty(n_oos, dtype=float)
    yhat_u = np.empty(n_oos, dtype=float)
    br, bu = np.zeros(xr.shape[1]), np.zeros(xu.shape[1])
    for i, t in enumerate(range(m_tr, n)):
        if i % stride == 0:
            br = np.linalg.lstsq(xr[:t], yv[:t], rcond=None)[0]
            bu = np.linalg.lstsq(xu[:t], yv[:t], rcond=None)[0]
        yhat_r[i] = float(xr[t] @ br)
        yhat_u[i] = float(xu[t] @ bu)
    actual = yv[m_tr:]
    e_r, e_u = actual - yhat_r, actual - yhat_u
    sse_r, sse_u = float(np.sum(e_r ** 2)), float(np.sum(e_u ** 2))
    if sse_r <= 1e-18:
        return empty
    cw_t, cw_p = _clark_west_hac(e_r, e_u, yhat_r, yhat_u, max_lag)
    return {
        "n_oos": int(n_oos),
        "oos_r2": float(1.0 - sse_u / sse_r),
        "rmse_skill": float(1.0 - np.sqrt(sse_u / n_oos) / np.sqrt(sse_r / n_oos)),
        "cw_t": cw_t,
        "cw_p": cw_p,
    }


def block_bootstrap_ccf_ci(
    x: pd.Series,
    y: pd.Series,
    lag: int = 1,
    n_boot: int = 300,
    block_size: int = 10,
    seed: int = 42,
) -> tuple[float, float]:
    """Circular block bootstrap 95% confidence interval for ``corr(x_{t-lag}, y_t)``."""
    sub = pd.DataFrame({"xk": pd.to_numeric(x, errors="coerce").shift(int(lag)), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    n = len(sub)
    if n < 15 or n_boot < 10:
        return float("nan"), float("nan")
    xv = sub["xk"].to_numpy(dtype=float)
    yv = sub["y"].to_numpy(dtype=float)
    blk = max(1, min(int(block_size), max(1, n // 3)))
    n_blocks = int(math.ceil(n / blk))
    rng = np.random.default_rng(int(seed))
    offsets = np.arange(blk)
    boots: list[float] = []
    for _ in range(int(n_boot)):
        starts = rng.integers(0, n, size=n_blocks)
        idx = ((starts[:, None] + offsets[None, :]) % n).ravel()[:n]
        xb, yb = xv[idx], yv[idx]
        sxb, syb = float(np.std(xb, ddof=0)), float(np.std(yb, ddof=0))
        if sxb > 1e-12 and syb > 1e-12:
            boots.append(float(np.mean(((xb - xb.mean()) / sxb) * ((yb - yb.mean()) / syb))))
    if len(boots) < 10:
        return float("nan"), float("nan")
    return float(np.quantile(boots, 0.025)), float(np.quantile(boots, 0.975))


def purged_kfold_lag_r2(
    x: pd.Series,
    y: pd.Series,
    min_lag: int = 1,
    max_lag: int = 1,
    n_splits: int = 5,
    purge: int = 5,
    embargo: int = 5,
) -> float:
    """Mean OOS R^2 vs AR(1) across contiguous purged and embargoed k-fold splits."""
    yv, xr, xu = _build_lag_matrix(x, y, min_lag, max_lag)
    n = len(yv)
    k = max(2, int(n_splits))
    if n < k * 8:
        return float("nan")
    edges = np.linspace(0, n, k + 1, dtype=int)
    scores: list[float] = []
    for i in range(k):
        ts, te = int(edges[i]), int(edges[i + 1])
        mask = np.ones(n, dtype=bool)
        mask[max(0, ts - int(purge)) : min(n, te + int(embargo))] = False
        if int(mask.sum()) < xu.shape[1] + 8 or (te - ts) < 3:
            continue
        br = np.linalg.lstsq(xr[mask], yv[mask], rcond=None)[0]
        bu = np.linalg.lstsq(xu[mask], yv[mask], rcond=None)[0]
        sse_r = float(np.sum((yv[ts:te] - xr[ts:te] @ br) ** 2))
        sse_u = float(np.sum((yv[ts:te] - xu[ts:te] @ bu) ** 2))
        if sse_r > 1e-18:
            scores.append(1.0 - sse_u / sse_r)
    return float(np.mean(scores)) if scores else float("nan")


def regime_conditional_lead_lag(
    x: pd.Series,
    y: pd.Series,
    vix_series: pd.Series | None,
    lag: int = 1,
) -> dict[str, Any]:
    """Compare lagged correlation across trailing causal 75th-pct VIX high/low-vol regimes."""
    empty = {"high_vol_corr": float("nan"), "high_vol_n": 0, "low_vol_corr": float("nan"), "low_vol_n": 0, "corr_gap": float("nan")}
    if vix_series is None or vix_series.empty:
        return empty
    v_lag = pd.to_numeric(vix_series, errors="coerce").shift(1)
    thresh = v_lag.rolling(252, min_periods=20).quantile(0.75)
    df = pd.DataFrame({
        "xk": pd.to_numeric(x, errors="coerce").shift(int(lag)),
        "y": pd.to_numeric(y, errors="coerce"),
        "v": v_lag,
        "th": thresh,
    }).dropna()
    if len(df) < 25:
        return empty
    hi = df[df["v"] >= df["th"]]
    lo = df[df["v"] < df["th"]]
    c_hi = float(hi["xk"].corr(hi["y"])) if len(hi) >= 10 else float("nan")
    c_lo = float(lo["xk"].corr(lo["y"])) if len(lo) >= 10 else float("nan")
    gap = float(c_hi - c_lo) if (_is_fin(c_hi) and _is_fin(c_lo)) else float("nan")
    return {"high_vol_corr": c_hi, "high_vol_n": int(len(hi)), "low_vol_corr": c_lo, "low_vol_n": int(len(lo)), "corr_gap": gap}


def lag_neighborhood_plateau(ccf_df: pd.DataFrame, best_lag: int, t_thresh: float = 1.5) -> float:
    """Fraction in ``[0, 1]`` of same-sign positive lags in ``best_lag ± 1`` with ``|hac_t| >= t_thresh``."""
    if ccf_df is None or ccf_df.empty or int(best_lag) <= 0:
        return 0.0
    pos = ccf_df[ccf_df["lag"] >= 1].set_index("lag")
    if int(best_lag) not in pos.index:
        return 0.0
    best_corr = float(pos.loc[int(best_lag), "corr"])
    if not _is_fin(best_corr) or best_corr == 0.0:
        return 0.0
    sign = 1.0 if best_corr > 0.0 else -1.0
    cands = [k for k in (int(best_lag) - 1, int(best_lag), int(best_lag) + 1) if k >= 1 and k in pos.index]
    if not cands:
        return 0.0
    hits = sum(
        1 for k in cands
        if _is_fin(pos.loc[k, "corr"]) and _is_fin(pos.loc[k, "hac_t"])
        and (float(pos.loc[k, "corr"]) * sign > 0.0) and abs(float(pos.loc[k, "hac_t"])) >= float(t_thresh)
    )
    return float(hits / len(cands))


def _sidak_adjust(pval: float, n_tests: int) -> float:
    """Adjust minimum p-value across ``n_tests`` searched lags via Šidák correction."""
    k = max(1, int(n_tests))
    p = float(np.clip(float(pval), 0.0, 1.0))
    return float(1.0 - (1.0 - p) ** k)


def classify_verdict(summary_row: Mapping[str, Any]) -> str:
    """Classify a pair summary row into one of 7 deterministic lead-lag verdicts."""
    n_obs = int(summary_row.get("n_obs") or 0)
    status = str(summary_row.get("data_status") or "").upper()
    p_tr = summary_row.get("best_tradable_p")
    if n_obs < 25 or "UNAVAILABLE" in status or not _is_fin(p_tr):
        return "INSUFFICIENT_DATA"

    align = str(summary_row.get("alignment_status") or "SYNCHRONOUS")
    n_lags = int(summary_row.get("n_tradable_lags") or 1)
    p_adj = _sidak_adjust(float(p_tr), n_lags)
    q_fdr = summary_row.get("q_fdr")
    fwd_sig = p_adj < 0.05 and (not _is_fin(q_fdr) or float(q_fdr) < 0.10)
    g_xy, g_yx = summary_row.get("granger_xy_p"), summary_row.get("granger_yx_p")
    granger_fwd = _is_fin(g_xy) and float(g_xy) < 0.05 and align not in ("NON_SYNCHRONOUS_TZ", "STALE_MATRIX_INDEX")
    granger_rev = _is_fin(g_yx) and float(g_yx) < 0.05
    oos_r2, cw_p = summary_row.get("oos_r2"), summary_row.get("cw_p")
    purged_r2 = summary_row.get("purged_r2")
    oos_ok = _is_fin(oos_r2) and float(oos_r2) > 0.0 and _is_fin(cw_p) and float(cw_p) < 0.05
    pk_ok = (not _is_fin(purged_r2)) or float(purged_r2) > 0.0
    blo, bhi = summary_row.get("boot_low"), summary_row.get("boot_high")
    boot_ok = _is_fin(blo) and _is_fin(bhi) and (float(blo) * float(bhi) > 0.0)
    l1_t, l1_p = summary_row.get("lag1_hac_t"), summary_row.get("lag1_p")
    lag1_sig = _is_fin(l1_t) and abs(float(l1_t)) >= 2.0 and _is_fin(l1_p) and float(l1_p) < 0.05

    if fwd_sig and oos_ok and pk_ok and boot_ok:
        return "CONFIRMED_LEAD"
    if align == "NON_SYNCHRONOUS_TZ" and lag1_sig and not fwd_sig:
        return "TZ_GAP_ONLY"
    if align == "STALE_MATRIX_INDEX" and lag1_sig and not fwd_sig:
        return "STALE_INDEX_LAG"
    rev_p = summary_row.get("best_rev_p")
    rev_adj = _sidak_adjust(float(rev_p), int(summary_row.get("n_rev_lags") or 1)) if _is_fin(rev_p) else float("nan")
    rev_t = float(summary_row.get("best_rev_abs_t") or 0.0)
    tr_t = abs(float(summary_row.get("best_tradable_t") or 0.0))
    if not fwd_sig and ((_is_fin(rev_adj) and rev_adj < 0.05 and rev_t > tr_t) or granger_rev):
        return "REVERSE_LEAD"
    if fwd_sig or granger_fwd:
        return "WEAK_UNCONFIRMED"
    return "NO_SIGNAL"

# -*- coding: utf-8 -*-
"""Systematic All-Macro -> Target Lead-Lag Screener & Causal Signal Factory (Pillar 2).

Combines:
- Stage A: Pure NumPy vectorized cross-correlation screening across 200-500+
  PIT-aligned indicators in ``UnifiedMacroPanel`` with Šidák lag adjustment and
  Benjamini-Hochberg FDR across the full screened universe.
- Stage B: Deep econometric validation (Newey-West HAC CCF, bidirectional VAR
  Granger causality, strictly causal expanding-window OOS R^2 & Clark-West test,
  circular block bootstrap 95% CI, rolling sign stability, and canonical verdict
  classification via ``classify_verdict``).
- ``LeadLagSignalBuilder``: Strictly causal expanding-window composite signal
  construction (``ic_weighted`` | ``equal`` | ``ridge_oos``) with zero lookahead.
"""

from __future__ import annotations

import math
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd
from scipy import stats

from src.analytics.lead_lag.registry import (
    SERIES_CATALOG,
    SeriesSpec,
    classify_pair_alignment,
)
from src.analytics.lead_lag.statistics import (
    compute_bidirectional_granger,
    compute_ccf,
)
from src.analytics.lead_lag.validation import (
    benjamini_hochberg_fdr,
    block_bootstrap_ccf_ci,
    classify_verdict,
    expanding_oos_lag_test,
)
from src.data.access.types import DataStatus

_VERDICT_RANK: dict[str, int] = {
    "CONFIRMED_LEAD": 0,
    "WEAK_UNCONFIRMED": 1,
    "REVERSE_LEAD": 2,
    "TZ_GAP_ONLY": 3,
    "STALE_INDEX_LAG": 4,
    "NO_SIGNAL": 5,
    "INSUFFICIENT_DATA": 6,
}

LEADER_COLUMNS: list[str] = [
    "series_id",
    "label",
    "category",
    "source",
    "target_id",
    "optimal_lag",
    "tradable_min_lag",
    "corr",
    "hac_t",
    "hac_p",
    "p_adj",
    "q_fdr",
    "granger_xy_p",
    "granger_yx_p",
    "oos_r2",
    "cw_p",
    "sign_stability",
    "n_obs",
    "verdict",
    "screened_count",
]


def _is_fin(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return bool(math.isfinite(float(val)))
    except (TypeError, ValueError):
        return False


def _safe_float(val: Any, default: float = 0.0) -> float:
    return float(val) if _is_fin(val) else float(default)


def _infer_periods_per_year(index: pd.Index, freq_hint: Optional[str] = None) -> float:
    if freq_hint:
        f = str(freq_hint).upper().strip()
        if f.startswith("D"):
            return 252.0
        if f.startswith("M"):
            return 12.0
        if f.startswith("W"):
            return 52.0
    if len(index) >= 3:
        try:
            dts = pd.to_datetime(index)
            med_days = float(np.median(np.diff(dts).astype("timedelta64[D]").astype(float)))
            if med_days <= 2.5:
                return 252.0
            if med_days <= 12.0:
                return 52.0
            return 12.0
        except Exception:
            pass
    return 52.0


def _spec_from_meta(series_id: str, meta_row: Optional[dict[str, Any]]) -> SeriesSpec:
    if series_id in SERIES_CATALOG:
        return SERIES_CATALOG[series_id]
    row = meta_row or {}
    return SeriesSpec(
        series_id=series_id,
        label=str(row.get("label") or series_id),
        source=str(row.get("source") or "daily_prices"),
        db_key=str(row.get("db_key") or series_id),
        category=str(row.get("category") or "Other"),
        frequency=str(row.get("frequency") or "W"),
        transform=str(row.get("transform") or "diff"),
        close_clock_utc=row.get("close_clock_utc") if pd.notna(row.get("close_clock_utc")) else None,
        pub_lag_days=int(row.get("pub_lag_days") or 0),
        is_matrix_priced=bool(row.get("is_matrix_priced") or False),
        bfix_prefix=row.get("bfix_prefix") if pd.notna(row.get("bfix_prefix")) else None,
    )


def _rolling_sign_stability(
    x: pd.Series,
    y: pd.Series,
    lag: int,
    overall_corr: float,
    window: int,
) -> float:
    """Fraction in [0, 1] of rolling windows where corr(x_{t-lag}, y_t) keeps overall sign."""
    if not _is_fin(overall_corr) or overall_corr == 0.0 or lag < 1:
        return 0.0
    sub = pd.concat(
        [pd.to_numeric(x, errors="coerce").shift(int(lag)).rename("xk"), pd.to_numeric(y, errors="coerce").rename("y")],
        axis=1,
    ).dropna()
    n = len(sub)
    if n < 16:
        return 0.0
    w = max(12, min(int(window), max(12, n // 2)))
    roll = sub["xk"].rolling(w, min_periods=max(10, w // 2)).corr(sub["y"]).dropna()
    if roll.empty:
        return 0.0
    sign = 1.0 if overall_corr > 0.0 else -1.0
    return float((roll * sign > 0.0).mean())


def _stage_a_vectorized_screen(
    y: np.ndarray,
    X: np.ndarray,
    cand_ids: list[str],
    min_lags: np.ndarray,
    max_lag: int,
    min_pair_obs: int = 24,
) -> list[dict[str, Any]]:
    """Pure NumPy vectorized lag-k Pearson correlation & Student-t p-value screen across all M indicators."""
    n_t, n_m = X.shape
    best_abs_t = np.full(n_m, -1.0, dtype=float)
    best_lag = np.ones(n_m, dtype=int)
    best_corr = np.full(n_m, np.nan, dtype=float)
    best_p = np.full(n_m, np.nan, dtype=float)
    best_n = np.zeros(n_m, dtype=int)
    n_searched = np.zeros(n_m, dtype=int)

    for k in range(1, int(max_lag) + 1):
        if n_t - k < min_pair_obs:
            break
        xk = X[:-k]
        yk = y[k:, None]
        valid = np.isfinite(xk) & np.isfinite(yk)
        cnt = valid.sum(axis=0)
        eligible = (cnt >= min_pair_obs) & (k >= min_lags)
        if not np.any(eligible):
            continue

        safe_cnt = np.maximum(cnt, 1).astype(float)
        x_safe = np.where(valid, xk, 0.0)
        y_safe = np.where(valid, yk, 0.0)
        x_mu = x_safe.sum(axis=0) / safe_cnt
        y_mu = y_safe.sum(axis=0) / safe_cnt
        xd = np.where(valid, xk - x_mu[None, :], 0.0)
        yd = np.where(valid, yk - y_mu[None, :], 0.0)
        num = (xd * yd).sum(axis=0)
        den = np.sqrt((xd * xd).sum(axis=0) * (yd * yd).sum(axis=0))

        good = eligible & (den > 1e-12)
        if not np.any(good):
            continue
        r = np.zeros(n_m, dtype=float)
        r[good] = np.clip(num[good] / den[good], -0.999999, 0.999999)
        df = np.maximum(cnt - 2, 1).astype(float)
        t_val = np.zeros(n_m, dtype=float)
        t_val[good] = r[good] * np.sqrt(df[good] / np.maximum(1.0 - r[good] * r[good], 1e-12))
        abs_t = np.abs(t_val)
        p_val = np.ones(n_m, dtype=float)
        p_val[good] = 2.0 * stats.t.sf(abs_t[good], df=df[good])

        n_searched[good] += 1
        better = good & (abs_t > best_abs_t)
        best_abs_t[better] = abs_t[better]
        best_lag[better] = k
        best_corr[better] = r[better]
        best_p[better] = p_val[better]
        best_n[better] = cnt[better]

    rows: list[dict[str, Any]] = []
    for j, sid in enumerate(cand_ids):
        if best_abs_t[j] < 0.0 or not _is_fin(best_p[j]):
            continue
        n_tr = max(1, int(n_searched[j]))
        p_clip = float(np.clip(best_p[j], 0.0, 1.0))
        p_adj = float(1.0 - (1.0 - p_clip) ** n_tr)
        rows.append({
            "series_id": sid,
            "fast_lag": int(best_lag[j]),
            "fast_corr": float(best_corr[j]),
            "fast_t": float(np.sign(best_corr[j]) * best_abs_t[j]),
            "fast_p": p_clip,
            "fast_p_adj": p_adj,
            "n_tradable_lags": n_tr,
            "tradable_min_lag": int(min_lags[j]),
            "n_obs": int(best_n[j]),
        })
    return rows


def screen_all_indicators_for_target(
    target_id: str,
    panel: pd.DataFrame,
    meta: Optional[pd.DataFrame] = None,
    *,
    freq: str = "W",
    max_lag: int = 8,
    top_k_deep_validate: int = 25,
    exclude_same_family: bool = False,
) -> pd.DataFrame:
    """Two-stage All -> Target systematic lead-lag screener with BH-FDR & deep validation.

    Stage A: Fast vectorized lag-correlation screen across all indicators in ``panel``.
    Stage B: Deep econometric validation (Newey-West HAC CCF, bidirectional Granger,
             expanding OOS R^2 + Clark-West test, block bootstrap 95% CI, rolling sign
             stability, universe-wide BH-FDR, and canonical ``classify_verdict``) on the
             top ``top_k_deep_validate`` candidates.
    """
    if panel is None or panel.empty or target_id not in panel.columns:
        return pd.DataFrame(columns=LEADER_COLUMNS)

    eff_freq = str(freq or "W").upper().strip()
    meta_map: dict[str, dict[str, Any]] = {}
    if isinstance(meta, pd.DataFrame) and not meta.empty and "series_id" in meta.columns:
        for rec in meta.to_dict(orient="records"):
            meta_map[str(rec["series_id"])] = rec

    target_spec = _spec_from_meta(target_id, meta_map.get(target_id))
    target_cat = target_spec.category

    cand_ids: list[str] = []
    align_map: dict[str, Any] = {}
    min_lags_list: list[int] = []

    for col in panel.columns:
        if col == target_id:
            continue
        spec_x = _spec_from_meta(str(col), meta_map.get(str(col)))
        if exclude_same_family and target_cat and spec_x.category == target_cat:
            continue
        if eff_freq == "D":
            align = classify_pair_alignment(spec_x, target_spec)
            t_min_lag = max(1, int(align.tradable_min_lag))
        else:
            align = None
            t_min_lag = 1
        cand_ids.append(str(col))
        align_map[str(col)] = align
        min_lags_list.append(t_min_lag)

    if not cand_ids:
        return pd.DataFrame(columns=LEADER_COLUMNS)

    y_series = pd.to_numeric(panel[target_id], errors="coerce")
    y_arr = y_series.to_numpy(dtype=float)
    X_arr = panel[cand_ids].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    min_lags_arr = np.array(min_lags_list, dtype=int)

    min_pair_obs = 18 if eff_freq == "M" else 24
    stage_a_rows = _stage_a_vectorized_screen(
        y_arr, X_arr, cand_ids, min_lags_arr, max_lag=int(max_lag), min_pair_obs=min_pair_obs
    )
    if not stage_a_rows:
        return pd.DataFrame(columns=LEADER_COLUMNS)

    n_screened = len(stage_a_rows)
    stage_a_rows.sort(key=lambda r: (r["fast_p_adj"], -abs(r["fast_t"])))

    top_k = max(1, min(int(top_k_deep_validate), n_screened))
    top_candidates = stage_a_rows[:top_k]
    rest_p_adj = [r["fast_p_adj"] for r in stage_a_rows[top_k:]]

    # Stage B: Deep validation on top_k candidates
    deep_rows: list[dict[str, Any]] = []
    deep_p_adj_vec: list[float] = []

    for cand in top_candidates:
        sid = cand["series_id"]
        x_series = pd.to_numeric(panel[sid], errors="coerce")
        spec_x = _spec_from_meta(sid, meta_map.get(sid))
        t_min_lag = cand["tradable_min_lag"]
        align = align_map.get(sid)
        align_status = align.status if align is not None else "SYNCHRONOUS"

        ccf_df = compute_ccf(x_series, y_series, max_lag=int(max_lag))
        pos_sub = ccf_df.loc[ccf_df["lag"] >= t_min_lag].dropna(subset=["corr"])
        rev_sub = ccf_df.loc[ccf_df["lag"] <= -1].dropna(subset=["corr"])

        if pos_sub.empty:
            continue

        key_col = "hac_t" if pos_sub["hac_t"].notna().any() else "corr"
        best_pos = pos_sub.loc[pos_sub[key_col].abs().idxmax()]
        opt_lag = int(best_pos["lag"])
        corr_val = float(best_pos["corr"])
        hac_t = float(best_pos["hac_t"]) if _is_fin(best_pos["hac_t"]) else cand["fast_t"]
        hac_p = float(best_pos["hac_p"]) if _is_fin(best_pos["hac_p"]) else cand["fast_p"]
        n_obs = int(best_pos["n_obs"])
        n_tr_lags = max(1, int(pos_sub["hac_p"].notna().sum()))
        p_adj = float(1.0 - (1.0 - float(np.clip(hac_p, 0.0, 1.0))) ** n_tr_lags)

        if not rev_sub.empty:
            r_key = "hac_t" if rev_sub["hac_t"].notna().any() else "corr"
            best_rev = rev_sub.loc[rev_sub[r_key].abs().idxmax()]
            rev_abs_t = abs(float(best_rev["hac_t"])) if _is_fin(best_rev["hac_t"]) else float("nan")
            rev_p = float(best_rev["hac_p"]) if _is_fin(best_rev["hac_p"]) else float("nan")
            n_rev_lags = max(1, int(rev_sub["hac_p"].notna().sum()))
        else:
            rev_abs_t, rev_p, n_rev_lags = float("nan"), float("nan"), 1

        l1_df = ccf_df[ccf_df["lag"] == 1]
        l1_t = float(l1_df["hac_t"].iloc[0]) if not l1_df.empty else float("nan")
        l1_p = float(l1_df["hac_p"].iloc[0]) if not l1_df.empty else float("nan")

        # Bidirectional VAR Granger causality
        g_lag = max(1, min(int(max_lag), 4))
        granger = compute_bidirectional_granger(x_series, y_series, max_lag=g_lag)
        g_xy_p = float(granger["x_to_y"]["min_p"])
        g_yx_p = float(granger["y_to_x"]["min_p"])

        # Expanding OOS R^2 & Clark-West HAC test at optimal tradable lag
        if eff_freq == "M":
            min_tr_oos, refit_step, blk, roll_w = max(12, min(24, n_obs // 2)), 1, 3, 24
        elif eff_freq == "W":
            min_tr_oos, refit_step, blk, roll_w = max(20, min(52, n_obs // 2)), 2, 4, 52
        else:
            min_tr_oos, refit_step, blk, roll_w = max(30, min(126, n_obs // 2)), 5, 8, 126

        oos = expanding_oos_lag_test(
            x_series,
            y_series,
            min_lag=opt_lag,
            max_lag=opt_lag,
            min_train=min_tr_oos,
            refit_step=refit_step,
        )
        boot_lo, boot_hi = block_bootstrap_ccf_ci(
            x_series, y_series, lag=opt_lag, n_boot=150, block_size=blk, seed=42
        )
        sign_stab = _rolling_sign_stability(x_series, y_series, opt_lag, corr_val, window=roll_w)

        row_dict: dict[str, Any] = {
            "series_id": sid,
            "label": spec_x.label,
            "category": spec_x.category,
            "source": spec_x.source,
            "target_id": target_id,
            "optimal_lag": opt_lag,
            "tradable_min_lag": t_min_lag,
            "corr": round(corr_val, 4),
            "hac_t": round(hac_t, 3),
            "hac_p": float(hac_p),
            "p_adj": float(p_adj),
            "q_fdr": float("nan"),
            "granger_xy_p": g_xy_p,
            "granger_yx_p": g_yx_p,
            "oos_r2": float(oos["oos_r2"]),
            "cw_p": float(oos["cw_p"]),
            "sign_stability": round(sign_stab, 3),
            "n_obs": n_obs,
            "verdict": "NO_SIGNAL",
            "screened_count": n_screened,
            # Internal fields required by canonical classify_verdict
            "_data_status": DataStatus.VALID.value,
            "_alignment_status": align_status,
            "_n_tradable_lags": n_tr_lags,
            "_n_rev_lags": n_rev_lags,
            "_best_rev_abs_t": rev_abs_t,
            "_best_rev_p": rev_p,
            "_lag1_hac_t": l1_t,
            "_lag1_p": l1_p,
            "_boot_low": boot_lo,
            "_boot_high": boot_hi,
        }
        deep_rows.append(row_dict)
        deep_p_adj_vec.append(p_adj)

    if not deep_rows:
        return pd.DataFrame(columns=LEADER_COLUMNS)

    # Universe-wide BH-FDR across ALL M screened indicators (no selection-bias leakage)
    full_p_vec = deep_p_adj_vec + rest_p_adj
    full_q_vec = benjamini_hochberg_fdr(full_p_vec)
    for idx_r, row_dict in enumerate(deep_rows):
        q_val = full_q_vec[idx_r]
        row_dict["q_fdr"] = float(q_val) if _is_fin(q_val) else float("nan")
        verdict_input = {
            "n_obs": row_dict["n_obs"],
            "data_status": row_dict["_data_status"],
            "alignment_status": row_dict["_alignment_status"],
            "n_tradable_lags": row_dict["_n_tradable_lags"],
            "n_rev_lags": row_dict["_n_rev_lags"],
            "best_tradable_p": row_dict["hac_p"],
            "best_tradable_t": row_dict["hac_t"],
            "q_fdr": row_dict["q_fdr"],
            "granger_xy_p": row_dict["granger_xy_p"],
            "granger_yx_p": row_dict["granger_yx_p"],
            "oos_r2": row_dict["oos_r2"],
            "cw_p": row_dict["cw_p"],
            "purged_r2": float("nan"),
            "boot_low": row_dict["_boot_low"],
            "boot_high": row_dict["_boot_high"],
            "lag1_hac_t": row_dict["_lag1_hac_t"],
            "lag1_p": row_dict["_lag1_p"],
            "best_rev_abs_t": row_dict["_best_rev_abs_t"],
            "best_rev_p": row_dict["_best_rev_p"],
        }
        row_dict["verdict"] = classify_verdict(verdict_input)

    deep_rows.sort(
        key=lambda r: (
            _VERDICT_RANK.get(r["verdict"], 99),
            r["q_fdr"] if _is_fin(r["q_fdr"]) else 1.0,
            -abs(r["hac_t"]) if _is_fin(r["hac_t"]) else 0.0,
        )
    )
    out_df = pd.DataFrame([{k: r[k] for k in LEADER_COLUMNS} for r in deep_rows], columns=LEADER_COLUMNS)
    return out_df.reset_index(drop=True)


class LeadLagSignalBuilder:
    """Strictly causal expanding-window composite lead-lag signal builder & OOS backtester."""

    @staticmethod
    def _empty_result(target_id: str, method: str) -> dict[str, Any]:
        empty_s = pd.Series(dtype=float)
        return {
            "target_id": target_id,
            "method": method,
            "signal_series": empty_s,
            "position_series": empty_s,
            "backtest_daily_ret": empty_s,
            "backtest_cum_ret": empty_s,
            "drawdown": empty_s,
            "metrics": {
                "sharpe": 0.0,
                "cagr_pct": 0.0,
                "max_dd_pct": 0.0,
                "hit_rate_pct": 0.0,
                "ic_oos": 0.0,
                "n_leaders": 0,
                "n_oos_obs": 0,
                "used_verdicts": [],
            },
            "active_leaders_df": pd.DataFrame(
                columns=[
                    "series_id", "label", "category", "optimal_lag", "sign",
                    "weight", "latest_z", "contribution", "verdict", "q_fdr", "oos_r2",
                ]
            ),
            "current_signal": 0.0,
            "current_direction": "NEUTRAL",
            "data_status": DataStatus.UNAVAILABLE,
        }

    @classmethod
    def build_composite_signal(
        cls,
        target_id: str,
        leaders_df: pd.DataFrame,
        panel: pd.DataFrame,
        *,
        method: str = "ic_weighted",
        top_n_leaders: int = 8,
        min_train: int = 52,
        allow_weak_fallback: bool = True,
        tc_bps: float = 2.0,
    ) -> dict[str, Any]:
        """Build a strictly out-of-sample expanding-window composite lead-lag signal.

        Standardizes every selected indicator using ONLY historical data strictly
        preceding each target observation (zero lookahead) and combines them via
        ``ic_weighted`` (expanding OOS IC), ``equal``, or ``ridge_oos``.
        """
        m_key = str(method or "ic_weighted").lower().strip()
        if m_key in ("equal_z", "equal_zscore", "equal_weight"):
            m_key = "equal"
        elif m_key in ("ridge", "ridge_regression"):
            m_key = "ridge_oos"
        elif m_key not in ("ic_weighted", "equal", "ridge_oos"):
            m_key = "ic_weighted"

        if (
            panel is None
            or panel.empty
            or target_id not in panel.columns
            or leaders_df is None
            or leaders_df.empty
        ):
            return cls._empty_result(target_id, m_key)

        usable = leaders_df.copy()
        usable = usable[
            usable["series_id"].isin(panel.columns)
            & pd.to_numeric(usable["optimal_lag"], errors="coerce").ge(1)
            & pd.to_numeric(usable["corr"], errors="coerce").notna()
            & (pd.to_numeric(usable["corr"], errors="coerce").abs() > 1e-6)
        ]
        if usable.empty:
            return cls._empty_result(target_id, m_key)

        confirmed = usable[usable["verdict"] == "CONFIRMED_LEAD"]
        used_fallback = False
        if not confirmed.empty:
            selected = confirmed.head(max(1, int(top_n_leaders))).copy()
        elif allow_weak_fallback:
            weak = usable[usable["verdict"].isin(["CONFIRMED_LEAD", "WEAK_UNCONFIRMED"])]
            if not weak.empty:
                selected = weak.head(max(1, int(top_n_leaders))).copy()
                used_fallback = True
            else:
                # Fallback to non-reverse statistical leaders with |hac_t| >= 1.5
                stat_cands = usable[
                    (~usable["verdict"].isin(["REVERSE_LEAD", "INSUFFICIENT_DATA"]))
                    & (pd.to_numeric(usable["hac_t"], errors="coerce").abs() >= 1.5)
                ]
                if stat_cands.empty:
                    return cls._empty_result(target_id, m_key)
                selected = stat_cands.head(max(1, int(top_n_leaders))).copy()
                used_fallback = True
        else:
            return cls._empty_result(target_id, m_key)

        y = pd.to_numeric(panel[target_id], errors="coerce").dropna()
        if len(y) < 30:
            return cls._empty_result(target_id, m_key)

        idx = y.index
        n_t = len(idx)
        eff_train = max(16, min(int(min_train), max(16, n_t // 3)))
        if n_t <= eff_train + 5:
            return cls._empty_result(target_id, m_key)

        min_std_p = max(10, min(20, eff_train // 2))
        n_l = len(selected)
        z_bt = np.full((n_t, n_l), np.nan, dtype=float)
        live_z_vec = np.full(n_l, np.nan, dtype=float)
        signs: list[float] = []
        leader_meta: list[dict[str, Any]] = []

        for j, (_, row) in enumerate(selected.iterrows()):
            sid = str(row["series_id"])
            lag_k = int(row["optimal_lag"])
            sign_j = 1.0 if float(row["corr"]) > 0.0 else -1.0
            signs.append(sign_j)
            leader_meta.append(row.to_dict())

            raw_x = pd.to_numeric(panel[sid], errors="coerce").reindex(idx)
            # Backtest feature predicting y_t: strictly x_{t - k} (known at t - k <= t - 1)
            x_lag = raw_x.shift(lag_k)
            exp_mu = x_lag.expanding(min_periods=min_std_p).mean()
            exp_sd = x_lag.expanding(min_periods=min_std_p).std(ddof=1).replace(0.0, np.nan)
            z_j = ((x_lag - exp_mu) / exp_sd).clip(-3.0, 3.0)
            z_bt[:, j] = (sign_j * z_j).to_numpy(dtype=float)

            # Live forward feature predicting y_{t_now + 1}: x_{t_now + 1 - k} standardized with history <= t_now
            x_live_series = raw_x.shift(max(0, lag_k - 1))
            live_val = x_live_series.iloc[-1]
            mu_now = raw_x.expanding(min_periods=min_std_p).mean().iloc[-1]
            sd_now = raw_x.expanding(min_periods=min_std_p).std(ddof=1).iloc[-1]
            if _is_fin(live_val) and _is_fin(mu_now) and _is_fin(sd_now) and float(sd_now) > 1e-12:
                live_z_vec[j] = float(np.clip(sign_j * (float(live_val) - float(mu_now)) / float(sd_now), -3.0, 3.0))

        y_arr = y.to_numpy(dtype=float)
        sig_arr = np.full(n_t, np.nan, dtype=float)
        last_weights = np.full(n_l, 1.0 / float(n_l), dtype=float)
        ridge_alpha = 5.0
        cached_ridge_w = np.full(n_l, 1.0 / float(n_l), dtype=float)

        for t in range(eff_train, n_t):
            z_row = z_bt[t]
            valid_now = np.isfinite(z_row)
            if not np.any(valid_now):
                continue

            if m_key == "equal":
                w_t = np.where(valid_now, 1.0, 0.0)
            elif m_key == "ic_weighted":
                # Strictly causal expanding IC using ONLY y[:t] and z_bt[:t]
                z_tr = z_bt[:t]
                y_tr = y_arr[:t, None]
                mask = np.isfinite(z_tr) & np.isfinite(y_tr)
                cnt = mask.sum(axis=0)
                safe_c = np.maximum(cnt, 1).astype(float)
                zm = np.where(mask, z_tr, 0.0).sum(axis=0) / safe_c
                ym = np.where(mask, y_tr, 0.0).sum(axis=0) / safe_c
                zd = np.where(mask, z_tr - zm[None, :], 0.0)
                yd = np.where(mask, y_tr - ym[None, :], 0.0)
                den = np.sqrt((zd * zd).sum(axis=0) * (yd * yd).sum(axis=0))
                ic = np.where((cnt >= 12) & (den > 1e-12), (zd * yd).sum(axis=0) / np.maximum(den, 1e-12), 0.0)
                w_raw = np.maximum(ic, 0.0) + 0.05
                w_t = np.where(valid_now, w_raw, 0.0)
            else:
                # Strictly causal Ridge regression refit every 4 steps on [:t]
                if (t - eff_train) % 4 == 0:
                    z_tr = np.where(np.isfinite(z_bt[:t]), z_bt[:t], 0.0)
                    y_tr = y_arr[:t]
                    y_sd = float(np.std(y_tr, ddof=1))
                    y_norm = (y_tr - float(np.mean(y_tr))) / y_sd if y_sd > 1e-12 else y_tr
                    gram = (z_tr.T @ z_tr) + ridge_alpha * np.eye(n_l, dtype=float)
                    rhs = z_tr.T @ y_norm
                    try:
                        beta = np.linalg.solve(gram, rhs)
                        # Enforce non-negative sign-aligned weights (signs already applied to z_bt)
                        w_raw = np.maximum(beta, 0.0)
                        if float(np.sum(w_raw)) <= 1e-12:
                            w_raw = np.ones(n_l, dtype=float)
                        cached_ridge_w = w_raw
                    except np.linalg.LinAlgError:
                        cached_ridge_w = np.ones(n_l, dtype=float)
                w_t = np.where(valid_now, cached_ridge_w, 0.0)

            w_sum = float(np.sum(w_t))
            if w_sum <= 1e-12:
                continue
            w_norm = w_t / w_sum
            sig_arr[t] = float(np.clip(np.sum(np.where(valid_now, w_norm * z_row, 0.0)), -3.0, 3.0))
            last_weights = w_norm

        sig_series = pd.Series(sig_arr, index=idx, name=f"{target_id}_lead_lag_signal", dtype=float).dropna()
        if len(sig_series) < 5:
            return cls._empty_result(target_id, m_key)

        pos_series = pd.Series(np.tanh(sig_series.to_numpy(dtype=float)), index=sig_series.index, name=f"{target_id}_pos", dtype=float)
        y_oos = y.reindex(sig_series.index)
        turnover = pos_series.diff().abs().fillna(pos_series.iloc[0] if not pos_series.empty else 0.0).abs()
        tc_rate = float(tc_bps) / 10000.0
        bt_ret = (pos_series * y_oos - turnover * tc_rate).replace([np.inf, -np.inf], np.nan).dropna()

        ann_factor = _infer_periods_per_year(bt_ret.index)
        cum_ret = (1.0 + bt_ret.clip(-0.95, 5.0)).cumprod() - 1.0
        eq = 1.0 + cum_ret
        peak = eq.cummax()
        dd = (eq / peak.replace(0.0, np.nan)) - 1.0

        r_np = bt_ret.to_numpy(dtype=float)
        mu_r = float(np.mean(r_np))
        sd_r = float(np.std(r_np, ddof=1)) if len(r_np) > 1 else 0.0
        sharpe = float((mu_r / sd_r) * np.sqrt(ann_factor)) if sd_r > 1e-12 else 0.0
        years = max(float(len(r_np)) / ann_factor, 1.0 / ann_factor)
        final_eq = float(eq.iloc[-1]) if not eq.empty else 1.0
        cagr_pct = ((final_eq ** (1.0 / years) - 1.0) * 100.0) if final_eq > 0.0 else -100.0
        max_dd_pct = float(dd.min() * 100.0) if not dd.empty else 0.0
        hit_rate_pct = float(np.mean(r_np > 0.0) * 100.0)
        ic_oos = float(sig_series.corr(y_oos)) if len(sig_series) >= 5 else 0.0

        # Compute live forward signal & per-leader contributions
        valid_live = np.isfinite(live_z_vec)
        if np.any(valid_live):
            lw = np.where(valid_live, last_weights, 0.0)
            lw_sum = float(np.sum(lw))
            lw = (lw / lw_sum) if lw_sum > 1e-12 else np.where(valid_live, 1.0 / float(np.sum(valid_live)), 0.0)
            contribs = np.where(valid_live, lw * live_z_vec, 0.0)
            curr_sig = float(np.clip(np.sum(contribs), -3.0, 3.0))
        else:
            lw = last_weights
            contribs = np.zeros(n_l, dtype=float)
            curr_sig = float(sig_series.iloc[-1])

        curr_dir = "BULLISH" if curr_sig >= 0.25 else ("BEARISH" if curr_sig <= -0.25 else "NEUTRAL")

        active_rows: list[dict[str, Any]] = []
        for j, meta_r in enumerate(leader_meta):
            active_rows.append({
                "series_id": str(meta_r["series_id"]),
                "label": str(meta_r.get("label") or meta_r["series_id"]),
                "category": str(meta_r.get("category") or "Other"),
                "optimal_lag": int(meta_r["optimal_lag"]),
                "sign": int(signs[j]),
                "weight": round(_safe_float(lw[j]), 4),
                "latest_z": round(_safe_float(live_z_vec[j]), 3),
                "contribution": round(_safe_float(contribs[j]), 4),
                "verdict": str(meta_r.get("verdict") or ""),
                "q_fdr": round(_safe_float(meta_r.get("q_fdr"), 1.0), 4),
                "oos_r2": round(_safe_float(meta_r.get("oos_r2"), 0.0), 4),
            })
        active_leaders_df = pd.DataFrame(active_rows).sort_values("weight", ascending=False).reset_index(drop=True)
        used_verdicts = sorted({str(r["verdict"]) for r in active_rows if r.get("verdict")})

        return {
            "target_id": target_id,
            "method": m_key,
            "signal_series": sig_series,
            "position_series": pos_series,
            "backtest_daily_ret": bt_ret,
            "backtest_cum_ret": cum_ret,
            "drawdown": dd,
            "metrics": {
                "sharpe": round(_safe_float(sharpe), 4),
                "cagr_pct": round(_safe_float(cagr_pct), 2),
                "max_dd_pct": round(_safe_float(max_dd_pct), 2),
                "hit_rate_pct": round(_safe_float(hit_rate_pct), 2),
                "ic_oos": round(_safe_float(ic_oos), 4),
                "n_leaders": int(len(active_leaders_df)),
                "n_oos_obs": int(len(bt_ret)),
                "used_verdicts": used_verdicts,
            },
            "active_leaders_df": active_leaders_df,
            "current_signal": round(_safe_float(curr_sig), 3),
            "current_direction": curr_dir,
            "data_status": DataStatus.DEGRADED if used_fallback else DataStatus.VALID,
        }


__all__ = [
    "LEADER_COLUMNS",
    "LeadLagSignalBuilder",
    "screen_all_indicators_for_target",
]

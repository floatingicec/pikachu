"""Fold-local causal cross-market lead-lag screener (Granger/VECM + BH-FDR).

Operates strictly on the (X_train, y_train) passed in; no information outside
the training slice is touched, so it is safe to call once per CV fold.
"""

from __future__ import annotations

import warnings
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from src.analytics.lead_lag.statistics import (
    compute_bidirectional_granger,
    compute_vecm_price_discovery,
    make_stationary,
)
from src.analytics.lead_lag.validation import benjamini_hochberg_fdr

CROSS_MARKET_CANDIDATE_COLS = (
    "us_sofr_pit",
    "us_effr_sofr_spread_pit",
    "fed_on_rrp_chg_5d",
    "us_tga_chg_20d",
    "cnh_cnrr007_pit",
    "cnh_cnrr007_chg_1d",
    "usd_ois_1m_sofr_slope",
    "ois_3m_1m_slope",
    "cip_basis_pit",
    "delta_fwd_points",
    "delta_ois_1m_pit",
    "delta_ois_3m_pit",
    "hkma_opening_bal_shock",
    "agg_bal_chg_5d",
)
VECM_LEVEL_COLS = ("us_sofr_pit", "cnh_cnrr007_pit", "cip_implied_pit")
_MIN_STD = 1e-10


class LeadLagScreenResult(BaseModel):
    selected_columns: List[str] = Field(default_factory=list)
    rejected_columns: List[str] = Field(default_factory=list)
    candidates: List[Dict[str, Any]] = Field(default_factory=list)
    n_screened: int = 0
    fdr_alpha: float = 0.10


def _stationary_candidate(series: pd.Series) -> pd.Series:
    """Return the candidate as-is if stationary, else its first difference."""
    clean = series.replace([np.inf, -np.inf], np.nan).dropna()
    if len(clean) < 20 or float(clean.std(ddof=0)) <= _MIN_STD:
        return clean
    if make_stationary(clean, "none").is_stationary:
        return clean
    return clean.diff().dropna()


def _target_diff(X: pd.DataFrame, y: pd.Series) -> pd.Series:
    """Target change series: y - prior_fixing when available, else y.diff()."""
    yv = pd.to_numeric(y, errors="coerce")
    if "prior_fixing" in X.columns:
        out = yv - pd.to_numeric(X["prior_fixing"], errors="coerce")
    else:
        out = yv.diff()
    return out.replace([np.inf, -np.inf], np.nan)


def _base_record(col: str) -> Dict[str, Any]:
    return {
        "column": col, "granger_p": float("nan"), "fdr_q": float("nan"),
        "vecm_p": float("nan"), "selected": False, "n_obs": 0, "reason": "",
    }


def _screen_one(col: str, X: pd.DataFrame, y_diff: pd.Series, max_lag: int, min_obs: int) -> Dict[str, Any]:
    """Granger x->y p-value for one candidate, or a rejected record with reason."""
    rec = _base_record(col)
    if col not in X.columns:
        rec["reason"] = "column_missing"
        return rec
    x_s = _stationary_candidate(pd.to_numeric(X[col], errors="coerce"))
    both = pd.concat([x_s.rename("x"), y_diff.rename("y")], axis=1, join="inner").dropna()
    rec["n_obs"] = int(len(both))
    if len(both) < min_obs:
        rec["reason"] = "too_few_obs"
    elif float(both["x"].std(ddof=0)) <= _MIN_STD or float(both["y"].std(ddof=0)) <= _MIN_STD:
        rec["reason"] = "degenerate_variance"
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=FutureWarning)
            res = compute_bidirectional_granger(both["x"], both["y"], max_lag=max_lag)
        p = float(res["x_to_y"]["aic_p"])
        if np.isfinite(p):
            rec["granger_p"] = p
        else:
            rec["reason"] = "granger_failed"
    return rec


def _vecm_check(col: str, X: pd.DataFrame, y: pd.Series, min_obs: int) -> Dict[str, float]:
    """Cointegration p and error-correction speed of target vs level candidate."""
    out = {"p": float("nan"), "alpha_y": float("nan")}
    if col not in VECM_LEVEL_COLS or col not in X.columns:
        return out
    lv = pd.concat([pd.to_numeric(X[col], errors="coerce").rename("x"), pd.to_numeric(y, errors="coerce").rename("y")], axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    if len(lv) < min_obs or float(lv["x"].std(ddof=0)) <= _MIN_STD or float(lv["y"].std(ddof=0)) <= _MIN_STD:
        return out
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = compute_vecm_price_discovery(lv["x"], lv["y"])
    except Exception:
        return out
    out["p"], out["alpha_y"] = float(res["eg_pvalue"]), float(res["alpha_y"])
    return out


def screen_cross_market_leaders(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    candidate_cols: Optional[Sequence[str]] = None,
    *,
    max_lag: int = 3,
    fdr_alpha: float = 0.10,
    min_obs: int = 40,
) -> LeadLagScreenResult:
    """Select cross-market leaders by Granger + BH-FDR (or VECM error correction), train-only."""
    cols = list(candidate_cols) if candidate_cols is not None else list(CROSS_MARKET_CANDIDATE_COLS)
    y_diff = _target_diff(X_train, y_train)
    recs = [_screen_one(c, X_train, y_diff, max_lag, min_obs) for c in cols]
    qs = benjamini_hochberg_fdr([r["granger_p"] for r in recs])
    for rec, q in zip(recs, qs):
        rec["fdr_q"] = float(q)
        vecm = _vecm_check(rec["column"], X_train, y_train, min_obs)
        rec["vecm_p"] = vecm["p"]
        granger_ok = np.isfinite(q) and q <= fdr_alpha
        vecm_ok = np.isfinite(vecm["p"]) and vecm["p"] <= 0.05 and np.isfinite(vecm["alpha_y"]) and vecm["alpha_y"] < 0.0
        rec["selected"] = bool(granger_ok or vecm_ok)
        if not rec["selected"] and not rec["reason"]:
            rec["reason"] = "not_significant"
    sel = [r["column"] for r in recs if r["selected"]]
    return LeadLagScreenResult(
        selected_columns=sel,
        rejected_columns=[c for c in cols if c not in sel],
        candidates=recs,
        n_screened=int(sum(np.isfinite(r["granger_p"]) for r in recs)),
        fdr_alpha=float(fdr_alpha),
    )


def _median_or_none(vals: List[float]) -> Optional[float]:
    finite = [v for v in vals if np.isfinite(v)]
    return float(np.median(finite)) if finite else None


def summarize_fold_lead_lag_stability(
    fold_screens: Sequence[LeadLagScreenResult], *, survival_threshold: float = 0.60,
) -> Dict[str, Any]:
    """Aggregate per-leader selection survival across folds."""
    n_folds = len(fold_screens)
    names = sorted({c["column"] for s in fold_screens for c in s.candidates})
    leaders: Dict[str, Dict[str, Any]] = {}
    for name in names:
        recs = [c for s in fold_screens for c in s.candidates if c["column"] == name]
        n_sel = sum(1 for s in fold_screens if name in s.selected_columns)
        rate = float(n_sel / n_folds) if n_folds else 0.0
        leaders[name] = {
            "n_selected": int(n_sel),
            "survival_rate": rate,
            "median_granger_p": _median_or_none([r["granger_p"] for r in recs]),
            "median_fdr_q": _median_or_none([r["fdr_q"] for r in recs]),
            "survives_threshold": bool(n_sel > 0 and rate >= survival_threshold),
        }
    return {
        "n_folds": n_folds,
        "survival_threshold": float(survival_threshold),
        "surviving_leaders": [k for k, v in leaders.items() if v["survives_threshold"]],
        "leaders": leaders,
    }

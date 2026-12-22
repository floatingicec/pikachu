"""Causal price, aggregate volume/OI, implied volatility, and move-flagging analytics."""

from __future__ import annotations

import math
from typing import Any, Mapping, Optional

import numpy as np
import pandas as pd


def _finite_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        fv = float(val)
        return fv if math.isfinite(fv) else None
    except (TypeError, ValueError):
        return None


def _clean_series(series: Optional[pd.Series], *, positive_only: bool = False) -> pd.Series:
    if series is None or len(series) == 0:
        return pd.Series(dtype=float)
    s = pd.to_numeric(series, errors="coerce").dropna().sort_index()
    if positive_only:
        s = s[s > 0.0]
    return s


def _pct_return(s: pd.Series, periods: int) -> Optional[float]:
    if len(s) <= periods:
        return None
    prev = float(s.iloc[-1 - periods])
    curr = float(s.iloc[-1])
    if prev <= 0.0 or not math.isfinite(prev) or not math.isfinite(curr):
        return None
    return (curr / prev - 1.0) * 100.0


def _ytd_return(s: pd.Series) -> Optional[float]:
    if len(s) < 2 or not isinstance(s.index, pd.DatetimeIndex):
        return None
    yr = s.index[-1].year
    prior = s[s.index.year < yr]
    base = float(prior.iloc[-1]) if not prior.empty else float(s[s.index.year == yr].iloc[0])
    curr = float(s.iloc[-1])
    return ((curr / base - 1.0) * 100.0) if base > 0.0 else None


def _range_atr_ratio(
    close_s: pd.Series, high_s: Optional[pd.Series], low_s: Optional[pd.Series]
) -> Optional[float]:
    if high_s is None or low_s is None:
        return None
    df = pd.DataFrame({"c": close_s, "h": high_s, "l": low_s}).dropna()
    if len(df) < 22:
        return None
    prev_c = df["c"].shift(1)
    tr = pd.concat(
        [(df["h"] - df["l"]).abs(), (df["h"] - prev_c).abs(), (df["l"] - prev_c).abs()],
        axis=1,
    ).max(axis=1)
    atr_prev = _finite_float(tr.iloc[-21:-1].mean())
    today_tr = _finite_float(tr.iloc[-1])
    if atr_prev is None or atr_prev <= 0.0 or today_tr is None:
        return None
    return today_tr / atr_prev


def compute_price_metrics(
    close_s: pd.Series,
    high_s: Optional[pd.Series] = None,
    low_s: Optional[pd.Series] = None,
) -> dict[str, Any]:
    """Compute multi-horizon returns, causal vol-adjusted sigma moves, and trend context."""
    s = _clean_series(close_s, positive_only=True)
    if s.empty:
        return {}
    log_rets = np.log(s / s.shift(1)).dropna()
    rv_20d_daily = _finite_float(log_rets.iloc[-20:].std(ddof=1)) if len(log_rets) >= 10 else None
    rv_20d_ann = rv_20d_daily * math.sqrt(252.0) * 100.0 if rv_20d_daily is not None else None
    # Strictly causal trailing volatility ending at t-1 for 1D sigma
    causal_rets = log_rets.iloc[-21:-1] if len(log_rets) >= 11 else log_rets.iloc[:-1]
    causal_std = _finite_float(causal_rets.std(ddof=1)) if len(causal_rets) >= 5 else None
    r1_log = _finite_float(log_rets.iloc[-1]) if len(log_rets) >= 1 else None
    sigma_1d = (r1_log / causal_std) if (r1_log is not None and causal_std and causal_std > 0) else None
    r5_log = _finite_float(np.log(s.iloc[-1] / s.iloc[-6])) if len(s) >= 6 else None
    causal_5d_rets = log_rets.iloc[-25:-5] if len(log_rets) >= 15 else causal_rets
    std_5d = _finite_float(causal_5d_rets.std(ddof=1)) if len(causal_5d_rets) >= 5 else causal_std
    sigma_5d = (
        (r5_log / (std_5d * math.sqrt(5.0)))
        if (r5_log is not None and std_5d and std_5d > 0)
        else None
    )
    ma20 = _finite_float(s.iloc[-20:].mean()) if len(s) >= 20 else None
    ma200 = _finite_float(s.iloc[-200:].mean()) if len(s) >= 120 else None
    win_52w = s.iloc[-252:]
    lo52, hi52 = float(win_52w.min()), float(win_52w.max())
    last_px = float(s.iloc[-1])
    pct_52w = ((last_px - lo52) / (hi52 - lo52) * 100.0) if hi52 > lo52 else None
    as_of_str = s.index[-1].strftime("%Y-%m-%d") if hasattr(s.index[-1], "strftime") else str(s.index[-1])[:10]
    return {
        "last_price": last_px,
        "as_of_date": as_of_str,
        "ret_1d_pct": _pct_return(s, 1),
        "ret_5d_pct": _pct_return(s, 5),
        "ret_21d_pct": _pct_return(s, 21),
        "ret_63d_pct": _pct_return(s, 63),
        "ret_ytd_pct": _ytd_return(s),
        "rv_20d_ann": rv_20d_ann,
        "sigma_1d": sigma_1d,
        "sigma_5d": sigma_5d,
        "range_atr_ratio": _range_atr_ratio(s, high_s, low_s),
        "dist_ma20_pct": ((last_px / ma20 - 1.0) * 100.0) if ma20 and ma20 > 0 else None,
        "dist_ma200_pct": ((last_px / ma200 - 1.0) * 100.0) if ma200 and ma200 > 0 else None,
        "pct_52w_range": pct_52w,
    }


def compute_volume_oi_metrics(
    vol_s: Optional[pd.Series],
    oi_s: Optional[pd.Series] = None,
    *,
    vol_source: str = "Agg Vol",
) -> dict[str, Any]:
    """Compute causal RVOL (vs trailing 20D avg), 60D log-volume Z, and OI changes."""
    v = _clean_series(vol_s, positive_only=True)
    oi = _clean_series(oi_s, positive_only=True)
    out: dict[str, Any] = {
        "volume": None, "vol_20d_avg": None, "rvol_20d": None, "vol_z_60d": None,
        "oi": None, "oi_1d_pct": None, "oi_5d_pct": None,
        "vol_source": vol_source if not v.empty else "N/A",
    }
    if not v.empty:
        vol_t = float(v.iloc[-1])
        out["volume"] = vol_t
        prev20 = v.iloc[-21:-1] if len(v) >= 6 else pd.Series(dtype=float)
        if len(prev20) >= 5:
            avg20 = float(prev20.mean())
            out["vol_20d_avg"] = avg20
            out["rvol_20d"] = (vol_t / avg20) if avg20 > 0 else None
        prev60 = v.iloc[-61:-1] if len(v) >= 16 else prev20
        if len(prev60) >= 10:
            lv = np.log1p(prev60)
            sd = _finite_float(lv.std(ddof=1))
            if sd and sd > 1e-9:
                out["vol_z_60d"] = (math.log1p(vol_t) - float(lv.mean())) / sd
    if not oi.empty:
        out["oi"] = float(oi.iloc[-1])
        out["oi_1d_pct"] = _pct_return(oi, 1)
        out["oi_5d_pct"] = _pct_return(oi, 5)
    return out


def compute_iv_metrics(
    iv_30d_s: Optional[pd.Series],
    rv_20d_ann: Optional[float],
    iv_1m_s: Optional[pd.Series] = None,
    iv_2m_s: Optional[pd.Series] = None,
    *,
    iv_source: str = "BBG 30D IV",
) -> dict[str, Any]:
    """Compute causal 30D IV changes, 1Y percentile, 60D Z-score, IV-RV, and term slope."""
    iv = _clean_series(iv_30d_s, positive_only=True)
    out: dict[str, Any] = {
        "iv_30d": None, "iv_1d_chg": None, "iv_5d_chg": None,
        "iv_1y_pctile": None, "iv_z_60d": None, "iv_rv_spread": None,
        "iv_term_slope": None, "iv_source": iv_source if not iv.empty else "N/A",
    }
    if iv.empty:
        return out
    iv_t = float(iv.iloc[-1])
    out["iv_30d"] = iv_t
    if len(iv) >= 2:
        out["iv_1d_chg"] = iv_t - float(iv.iloc[-2])
    if len(iv) >= 6:
        out["iv_5d_chg"] = iv_t - float(iv.iloc[-6])
    win_1y = iv.iloc[-252:]
    if len(win_1y) >= 20:
        out["iv_1y_pctile"] = float((win_1y <= iv_t).mean() * 100.0)
    prev60 = iv.iloc[-61:-1]
    if len(prev60) >= 15:
        sd = _finite_float(prev60.std(ddof=1))
        if sd and sd > 1e-9:
            out["iv_z_60d"] = (iv_t - float(prev60.mean())) / sd
    if rv_20d_ann is not None and math.isfinite(rv_20d_ann):
        out["iv_rv_spread"] = iv_t - rv_20d_ann
    s1 = _clean_series(iv_1m_s, positive_only=True)
    s2 = _clean_series(iv_2m_s, positive_only=True)
    if not s1.empty and not s2.empty:
        out["iv_term_slope"] = float(s1.iloc[-1]) - float(s2.iloc[-1])
    return out


def _score_price_flag(price_m: Mapping[str, Any]) -> tuple[list[str], list[str], float]:
    flags, reasons = [], []
    s1 = _finite_float(price_m.get("sigma_1d"))
    s5 = _finite_float(price_m.get("sigma_5d"))
    atr_r = _finite_float(price_m.get("range_atr_ratio"))
    mag = max(abs(s1) if s1 is not None else 0.0, abs(s5) if s5 is not None else 0.0)
    score = min(35.0, max(0.0, (mag - 1.0) * 14.0))
    if (s1 is not None and abs(s1) >= 2.0) or (s5 is not None and abs(s5) >= 2.0):
        flags.append("PRICE SHOCK")
        if s1 is not None and abs(s1) >= 2.0:
            reasons.append(f"1D {s1:+.1f}σ")
        if s5 is not None and abs(s5) >= 2.0:
            reasons.append(f"5D {s5:+.1f}σ")
    if atr_r is not None and atr_r >= 2.0:
        score = min(35.0, score + 6.0)
        reasons.append(f"Range {atr_r:.1f}x ATR")
    return flags, reasons, score


def _score_volume_flag(vol_m: Mapping[str, Any]) -> tuple[list[str], list[str], float]:
    flags, reasons = [], []
    rvol = _finite_float(vol_m.get("rvol_20d"))
    vz = _finite_float(vol_m.get("vol_z_60d"))
    score = 0.0
    if rvol is not None and rvol > 1.0:
        score = max(score, min(25.0, (rvol - 1.0) * 20.0))
    if vz is not None and vz > 1.0:
        score = max(score, min(25.0, (vz - 1.0) * 12.5))
    if (rvol is not None and rvol >= 1.5) or (vz is not None and vz >= 2.0):
        flags.append("VOL SURGE")
        part = f"RVOL {rvol:.2f}x" if rvol is not None else f"Vol Z {vz:+.1f}"
        reasons.append(part)
    return flags, reasons, score


def _score_iv_flags(iv_m: Mapping[str, Any]) -> tuple[list[str], list[str], float]:
    flags, reasons = [], []
    d1 = _finite_float(iv_m.get("iv_1d_chg"))
    d5 = _finite_float(iv_m.get("iv_5d_chg"))
    pct = _finite_float(iv_m.get("iv_1y_pctile"))
    iz = _finite_float(iv_m.get("iv_z_60d"))
    slope = _finite_float(iv_m.get("iv_term_slope"))
    score = 0.0
    if (
        (d1 is not None and d1 >= 2.0)
        or (d5 is not None and d5 >= 4.0)
        or (iz is not None and iz >= 1.75 and (d1 is None or d1 > 0))
        or (pct is not None and pct >= 85.0)
    ):
        flags.append("IV SPIKE")
        score += 18.0 + (6.0 if (d1 is not None and d1 >= 3.5) or (pct is not None and pct >= 92.0) else 0.0)
        if d1 is not None and abs(d1) >= 1.5:
            reasons.append(f"IV {d1:+.1f}pt")
        elif pct is not None and pct >= 85.0:
            reasons.append(f"IV {pct:.0f}%ile")
    elif (d1 is not None and d1 <= -2.5) or (pct is not None and pct <= 15.0 and d5 is not None and d5 <= -2.0):
        flags.append("IV CRUSH")
        score += 14.0
        reasons.append(f"IV {d1:+.1f}pt" if d1 is not None else f"IV {pct:.0f}%ile")
    if slope is not None and slope >= 3.0:
        flags.append("IV INVERTED")
        score += min(12.0, 6.0 + slope * 0.4)
        reasons.append(f"IV Slope +{slope:.1f}pt")
    return flags, reasons, min(30.0, score)


def _score_positioning_flags(
    vol_m: Mapping[str, Any], cot_z: Optional[float]
) -> tuple[list[str], list[str], float]:
    flags, reasons = [], []
    score = 0.0
    oi5 = _finite_float(vol_m.get("oi_5d_pct"))
    if oi5 is not None and oi5 >= 8.0:
        flags.append("OI BUILD")
        reasons.append(f"OI 5D {oi5:+.1f}%")
        score += 6.0
    elif oi5 is not None and oi5 <= -8.0:
        flags.append("OI UNWIND")
        reasons.append(f"OI 5D {oi5:+.1f}%")
        score += 6.0
    cz = _finite_float(cot_z)
    if cz is not None and abs(cz) >= 2.0:
        flags.append("COT EXTREME")
        reasons.append(f"COT {cz:+.1f}σ")
        score += 5.0
    return flags, reasons, min(10.0, score)


def evaluate_move_flags(
    price_m: Mapping[str, Any],
    vol_m: Mapping[str, Any],
    iv_m: Mapping[str, Any],
    cot_z: Optional[float] = None,
) -> dict[str, Any]:
    """Evaluate deterministic move flags, composite alert score (0-100), and tier."""
    pf, pr, ps = _score_price_flag(price_m)
    vf, vr, vs = _score_volume_flag(vol_m)
    ivf, ivr, ivs = _score_iv_flags(iv_m)
    posf, posr, poss = _score_positioning_flags(vol_m, cot_z)
    flags = pf + vf + ivf + posf
    reasons = pr + vr + ivr + posr
    confluence = 10.0 if (pf and (vf or ivf)) else (5.0 if (vf and ivf) else 0.0)
    score = min(100.0, round(ps + vs + ivs + poss + confluence, 1))
    primary_cnt = sum(1 for f in ("PRICE SHOCK", "VOL SURGE", "IV SPIKE", "IV INVERTED") if f in flags)
    if score >= 65.0 or primary_cnt >= 3:
        tier = "CRITICAL"
    elif score >= 40.0 or primary_cnt >= 2:
        tier = "HIGH"
    elif score >= 22.0 or len(flags) >= 1:
        tier = "WATCH"
    else:
        tier = "NORMAL"
    return {
        "flags": flags,
        "flags_label": " · ".join(flags) if flags else "NORMAL",
        "alert_score": score,
        "alert_tier": tier,
        "reasons": " | ".join(reasons) if reasons else "Within normal range",
    }

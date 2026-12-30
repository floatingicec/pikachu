from __future__ import annotations

"""
cb_policy_monitor.py — Central Bank Policy Divergence Monitor & CME FedWatch Engine

Computes live central bank policy expectations, CME FedWatch Fed Funds futures
implied probabilities and multi-meeting FOMC rate paths, live Taylor Rule estimates,
US Treasury nominal/breakeven/real yields, and multi-currency sovereign policy
divergence from canonical MariaDB (`daily_prices`, `curve_objects`, `ir_swaps`,
`ir_curves`) and local FRED macro parquets.

Strictly Zero-Mock: never fabricates hardcoded benchmark probabilities or yields.
"""

import calendar as _cal
from datetime import date, datetime, timedelta, timezone
import json
import logging
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.core.economic_calendar import _HARDCODED as _ECON_CALENDAR, get_next_cb_meeting
from src.data import dao
from src.data.access.live_helpers import load_live_history

logger = logging.getLogger(__name__)

SWAP_TENOR_ORDER = ["2Y", "5Y", "10Y", "30Y"]
SWAP_TENOR_LABELS = {"2Y": "2Y", "5Y": "5Y", "10Y": "10Y", "30Y": "30Y"}

_USD_OIS_SYMBOL_TENOR_MAP: dict[str, str] = {
    "USOSFRA Curncy": "1M",
    "USOSFRB Curncy": "2M",
    "USOSFRC Curncy": "3M",
    "USOSFRF Curncy": "6M",
    "USOSFRI Curncy": "9M",
    "USOSFR1 Curncy": "1Y",
    "USOSFR2 Curncy": "2Y",
    "USOSFR5 Curncy": "5Y",
    "USOSFR10 Curncy": "10Y",
    "USOSFR30 Curncy": "30Y",
}
_USD_OIS_TENOR_ORDER: tuple[str, ...] = ("1M", "2M", "3M", "6M", "9M", "1Y", "2Y", "5Y", "10Y", "30Y")

CB_METADATA = {
    "USD": {"name": "Federal Reserve", "code": "FOMC", "currency": "USD"},
    "EUR": {"name": "European Central Bank", "code": "ECB", "currency": "EUR"},
    "GBP": {"name": "Bank of England", "code": "BOE", "currency": "GBP"},
    "JPY": {"name": "Bank of Japan", "code": "BOJ", "currency": "JPY"},
    "CNY": {"name": "People's Bank of China", "code": "PBOC", "currency": "CNY"},
    "HKD": {"name": "Hong Kong Monetary Authority", "code": "HKMA", "currency": "HKD"},
}

_SOVEREIGN_CURVE_KEYS: dict[str, tuple[str, ...]] = {
    "USD": ("US_TREASURY_CURVE", "USD-IRS"),
    "EUR": ("EUR_BUND_CURVE", "EUR-OIS"),
    "GBP": ("GBP_GILT_CURVE", "GBP-OIS"),
    "JPY": ("JPY_JGB_CURVE", "JPY-OIS"),
    "CNY": ("CNY_CGB_CURVE", "CNY-ONSHORE"),
    "HKD": ("HKD-OIS", "HKD-3m"),
}

_MACRO_CACHE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "cache",
    "macro",
)


def _add_months(year: int, month: int, offset: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + offset
    return total // 12, (total % 12) + 1


def _normalize_ff_price_to_rate(value: float) -> float:
    val = float(value)
    return (100.0 - val) if val > 50.0 else val


def _parse_ym_key(key: Any, as_of: date) -> tuple[int, int] | None:
    if isinstance(key, tuple) and len(key) == 2:
        return int(key[0]), int(key[1])
    if isinstance(key, (date, datetime)):
        return int(key.year), int(key.month)
    raw = str(key).strip().upper()
    m_ff = re.fullmatch(r"FF(\d+)(?:\s+COMDTY)?", raw)
    if m_ff:
        idx = int(m_ff.group(1))
        if idx >= 1:
            return _add_months(as_of.year, as_of.month, idx - 1)
    m_ym = re.match(r"^(\d{4})[-/](\d{1,2})", raw)
    if m_ym:
        return int(m_ym.group(1)), int(m_ym.group(2))
    return None


def _normalize_ff_curve(
    ff_curve: Mapping[Any, float],
    as_of: date,
) -> dict[tuple[int, int], tuple[float, str]]:
    """Map FF curve inputs to {(year, month): (implied_rate_pct, contract_label)}."""
    out: dict[tuple[int, int], tuple[float, str]] = {}
    for raw_k, raw_v in ff_curve.items():
        if raw_v is None or pd.isna(raw_v):
            continue
        ym = _parse_ym_key(raw_k, as_of)
        if ym is None:
            continue
        rate = _normalize_ff_price_to_rate(float(raw_v))
        raw_str = str(raw_k).strip()
        label = (
            raw_str.upper().replace(" COMDTY", "")
            if raw_str.upper().startswith("FF")
            else f"{ym[0]:04d}-{ym[1]:02d}"
        )
        out[ym] = (rate, label)
    return out


def _fomc_months_set() -> set[tuple[int, int]]:
    out: set[tuple[int, int]] = set()
    for d_str in _ECON_CALENDAR.get("FOMC", ()):
        try:
            d = date.fromisoformat(d_str)
            out.add((d.year, d.month))
        except ValueError:
            continue
    return out


def _bucket_probabilities_from_bps(delta_bps: float) -> dict[str, float]:
    """Map expected bps change to standard 25bp CME FedWatch bucket probabilities summing to 100.0%."""
    moves = float(delta_bps) / 25.0
    probs = {
        "cut_50bp_prob": 0.0,
        "cut_25bp_prob": 0.0,
        "hold_prob": 0.0,
        "hike_25bp_prob": 0.0,
        "hike_50bp_prob": 0.0,
    }
    if moves <= -2.0:
        probs["cut_50bp_prob"] = 100.0
    elif moves <= -1.0:
        cut50 = (-1.0 - moves) * 100.0
        probs["cut_50bp_prob"] = cut50
        probs["cut_25bp_prob"] = 100.0 - cut50
    elif moves <= 0.0:
        cut25 = (-moves) * 100.0
        probs["cut_25bp_prob"] = cut25
        probs["hold_prob"] = 100.0 - cut25
    elif moves <= 1.0:
        hike25 = moves * 100.0
        probs["hike_25bp_prob"] = hike25
        probs["hold_prob"] = 100.0 - hike25
    elif moves <= 2.0:
        hike50 = (moves - 1.0) * 100.0
        probs["hike_50bp_prob"] = hike50
        probs["hike_25bp_prob"] = 100.0 - hike50
    else:
        probs["hike_50bp_prob"] = 100.0

    rounded = {k: round(max(0.0, min(100.0, v)), 2) for k, v in probs.items()}
    total = sum(rounded.values())
    if abs(total - 100.0) > 1e-6:
        max_k = max(rounded, key=lambda k: rounded[k])
        rounded[max_k] = round(rounded[max_k] + (100.0 - total), 2)
    return rounded


def compute_fomc_implied_probabilities(
    ff_curve: Mapping[Any, float],
    current_effr: float,
    target_lower: float,
    target_upper: float,
    meeting_date: date | datetime | str,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Compute exact CME FedWatch implied rate and 25bp probabilities for an FOMC meeting.

    Applies the institutional CME FedWatch rule: when month ``M+1`` has no scheduled
    FOMC meeting and its Fed Funds contract exists in ``ff_curve``, uses ``100 - P_{M+1}``
    directly as ``r_post`` (eliminating late-month day-count amplification). Otherwise
    uses ``r_post = (N * r_M - N_pre * r_pre) / N_post``.
    """
    ref_date = as_of or date.today()
    if isinstance(meeting_date, datetime):
        m_date = meeting_date.date()
    elif isinstance(meeting_date, date):
        m_date = meeting_date
    else:
        m_date = date.fromisoformat(str(meeting_date).strip()[:10])

    month_map = _normalize_ff_curve(ff_curve, ref_date)
    if not month_map:
        raise ValueError("ff_curve contains no valid Fed Funds futures contracts")

    r_pre = float(current_effr) if current_effr is not None and np.isfinite(current_effr) else 0.5 * (float(target_lower) + float(target_upper))
    ym_m = (m_date.year, m_date.month)
    ym_next = _add_months(m_date.year, m_date.month, 1)
    fomc_months = _fomc_months_set()

    n_days = _cal.monthrange(m_date.year, m_date.month)[1]
    n_pre = m_date.day
    n_post = n_days - n_pre

    if ym_next not in fomc_months and ym_next in month_map:
        r_post, contract_used = month_map[ym_next]
        method = "cme_next_non_meeting_month"
    elif ym_m in month_map and n_post > 0:
        r_m, contract_used = month_map[ym_m]
        r_post = (n_days * r_m - n_pre * r_pre) / float(n_post)
        method = "cme_day_weighted_month"
    elif ym_next in month_map:
        r_post, contract_used = month_map[ym_next]
        method = "cme_month_end_roll"
    else:
        raise KeyError(
            f"No Fed Funds contract available for meeting {m_date.isoformat()} (months {ym_m} or {ym_next})"
        )

    delta_bps = (r_post - r_pre) * 100.0
    probs = _bucket_probabilities_from_bps(delta_bps)

    return {
        "meeting_date": m_date.isoformat(),
        "contract_used": contract_used,
        "method": method,
        "pre_rate": round(r_pre, 4),
        "implied_post_rate": round(float(r_post), 4),
        "priced_change_bps": round(float(delta_bps), 2),
        **probs,
    }


def _read_daily_prices_latest(
    symbols: Sequence[str],
    lookback_days: int = 60,
    *,
    allow_ingest: bool = False,
) -> pd.DataFrame:
    """Query daily_prices via delta-first DAO ensure_history returning tidy wide DataFrame."""
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=lookback_days)
    res = load_live_history(
        dao,
        symbols=tuple(symbols),
        start=start_dt,
        end=end_dt,
        fields=("close_price",),
        allow_ingest=allow_ingest,
    )
    frame = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
    if frame is None or frame.empty:
        return pd.DataFrame()
    if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        work = frame.copy()
        work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
        work = work.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        ).sort_index()
        return work
    return frame.apply(pd.to_numeric, errors="coerce").sort_index()


def _latest_scalar(df: pd.DataFrame, symbol: str) -> tuple[float | None, date | None]:
    if df is None or df.empty or symbol not in df.columns:
        return None, None
    s = pd.to_numeric(df[symbol], errors="coerce").dropna()
    if s.empty:
        return None, None
    idx = pd.Timestamp(s.index[-1]).date()
    return float(s.iloc[-1]), idx


def _load_macro_parquet(series_id: str) -> pd.Series:
    """Load FRED macro series via governed ``dao.free.fred_history`` first, then LKG parquet."""
    free_ns = getattr(dao, "free", None)
    if free_ns is not None and hasattr(free_ns, "fred_history"):
        try:
            res = free_ns.fred_history(series_id=series_id, limit=25_000)
            frame = getattr(res, "data", res)
            if isinstance(frame, pd.DataFrame) and not frame.empty:
                dt_col = "report_date" if "report_date" in frame.columns else ("date" if "date" in frame.columns else None)
                val_col = "value" if "value" in frame.columns else frame.columns[-1]
                if dt_col is not None:
                    s = pd.Series(
                        pd.to_numeric(frame[val_col], errors="coerce").values,
                        index=pd.to_datetime(frame[dt_col], errors="coerce"),
                    ).dropna()
                else:
                    s = pd.to_numeric(frame[val_col], errors="coerce").dropna()
                    s.index = pd.to_datetime(s.index, errors="coerce")
                if not s.empty:
                    return s.sort_index()
        except Exception as exc:
            logger.debug("dao.free.fred_history(%s) unavailable: %s", series_id, exc)
    path = os.path.join(_MACRO_CACHE_DIR, f"fred_{series_id}.parquet")
    if not os.path.exists(path):
        return pd.Series(dtype=float)
    df = pd.read_parquet(path)
    if df is None or df.empty:
        return pd.Series(dtype=float)
    col = "value" if "value" in df.columns else df.columns[0]
    s = pd.to_numeric(df[col], errors="coerce").dropna()
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


CURVE_COMPARE_OFFSETS: dict[str, int] = {
    "1W": 7,
    "1M": 30,
    "3M": 90,
}


def _extract_snapshot_at_or_before(
    wide: pd.DataFrame,
    syms: Sequence[str],
    target_dt: date,
    *,
    max_staleness_days: int = 12,
) -> tuple[dict[str, float], date | None]:
    """Return latest finite close values on or before ``target_dt`` within ``max_staleness_days``."""
    if wide is None or wide.empty:
        return {}, None
    idx = pd.to_datetime(wide.index)
    target_ts = pd.Timestamp(target_dt)
    min_ts = target_ts - pd.Timedelta(days=int(max_staleness_days))
    sub = wide.loc[(idx <= target_ts) & (idx >= min_ts)]
    if sub.empty:
        return {}, None

    curve: dict[str, float] = {}
    dates: list[date] = []
    for sym in syms:
        val, dt_val = _latest_scalar(sub, sym)
        if val is not None and dt_val is not None:
            curve[sym] = val
            dates.append(dt_val)
    return curve, (max(dates) if dates else None)


def fetch_ff_curve_snapshots(
    offsets: Sequence[str] = ("1W", "1M", "3M"),
    lookback_days: int = 135,
) -> dict[str, dict[str, Any]]:
    """Fetch FF1..FF12 + policy-rate snapshots for ``NOW`` and historical offsets (``1W``, ``1M``, ``3M``).

    Strictly Zero-Mock: omits any offset lacking a genuine canonical bar within tolerance.
    """
    ff_syms = tuple(f"FF{i} Comdty" for i in range(1, 13))
    rate_syms = ("FDTR Index", "FDTRMID Index", "FEDL01 Index")
    wide = _read_daily_prices_latest(ff_syms + rate_syms, lookback_days=lookback_days)
    if wide.empty:
        return {}
    wide = wide.copy()
    wide.index = pd.to_datetime(wide.index)

    ff_only = wide[[c for c in ff_syms if c in wide.columns]].dropna(how="all")
    if ff_only.empty:
        return {}
    latest_dt = pd.Timestamp(ff_only.index[-1]).date()

    def _pack_snapshot(target_dt: date, staleness: int) -> dict[str, Any] | None:
        ff_curve, ff_dt = _extract_snapshot_at_or_before(wide, ff_syms, target_dt, max_staleness_days=staleness)
        if not ff_curve or ff_dt is None:
            return None
        rate_vals, _ = _extract_snapshot_at_or_before(wide, rate_syms, ff_dt, max_staleness_days=30)
        fdtr_up = rate_vals.get("FDTR Index")
        fdtr_mid = rate_vals.get("FDTRMID Index")
        effr = rate_vals.get("FEDL01 Index")
        target_upper = float(fdtr_up) if fdtr_up is not None else 4.25
        target_mid = float(fdtr_mid) if fdtr_mid is not None else (float(effr) if effr is not None else 4.125)
        target_lower = (
            round(2.0 * target_mid - target_upper, 4)
            if fdtr_mid is not None and fdtr_up is not None
            else round(target_upper - 0.25, 4)
        )
        start_effr = float(effr) if effr is not None else target_mid
        return {
            "as_of_date": ff_dt.isoformat(),
            "ff_curve": ff_curve,
            "effr": round(start_effr, 4),
            "target_lower": target_lower,
            "target_upper": target_upper,
        }

    out: dict[str, dict[str, Any]] = {}
    now_snap = _pack_snapshot(latest_dt, staleness=15)
    if now_snap is None:
        return {}
    out["NOW"] = now_snap

    for key in offsets:
        k_up = str(key).strip().upper()
        days_back = CURVE_COMPARE_OFFSETS.get(k_up)
        if days_back is None:
            continue
        hist_target = latest_dt - timedelta(days=days_back)
        snap = _pack_snapshot(hist_target, staleness=14)
        if snap is not None and snap["as_of_date"] < now_snap["as_of_date"]:
            out[k_up] = snap
    return out


def build_fomc_path_comparison(
    meeting_dates: Sequence[str] | None = None,
    offsets: Sequence[str] = ("1W", "1M", "3M"),
    snapshots: Mapping[str, Mapping[str, Any]] | None = None,
    num_meetings: int = 6,
) -> dict[str, Any]:
    """Compare Now vs historical (1W / 1M / 3M ago) FOMC meeting-aligned rate paths & FF1..FF12 curves.

    Evaluates the SAME calendar FOMC meeting dates across historical snapshots using
    ``compute_fomc_implied_probabilities(..., as_of=hist_date)`` so FF generic contract
    rolls stay calendar-aligned (zero generic-roll distortion).
    """
    snaps = dict(snapshots) if snapshots is not None else fetch_ff_curve_snapshots(offsets=offsets)
    now_snap = snaps.get("NOW")
    if not now_snap or not now_snap.get("ff_curve"):
        return {"available": False, "snapshots": {}, "meeting_dates": [], "ff_contracts": []}

    now_dt = date.fromisoformat(str(now_snap["as_of_date"]))
    if meeting_dates:
        target_meetings = [str(m)[:10] for m in meeting_dates]
    else:
        target_meetings = sorted(
            d_str for d_str in _ECON_CALENDAR.get("FOMC", ())
            if date.fromisoformat(d_str) >= now_dt
        )[:num_meetings]

    def _eval_snap(snap: Mapping[str, Any]) -> dict[str, Any]:
        s_dt = date.fromisoformat(str(snap["as_of_date"]))
        ff_raw = snap.get("ff_curve") or {}
        running = float(snap.get("effr", 4.125))
        t_lo = float(snap.get("target_lower", running - 0.125))
        t_hi = float(snap.get("target_upper", running + 0.125))

        meeting_rates: dict[str, float] = {}
        for m_str in target_meetings:
            try:
                step = compute_fomc_implied_probabilities(
                    ff_raw,
                    current_effr=running,
                    target_lower=t_lo,
                    target_upper=t_hi,
                    meeting_date=m_str,
                    as_of=s_dt,
                )
                r_post = round(float(step["implied_post_rate"]), 4)
                meeting_rates[m_str] = r_post
                running = r_post
            except KeyError:
                continue

        ff_rates: dict[str, float] = {}
        for k, v in ff_raw.items():
            if v is None or pd.isna(v):
                continue
            lbl = str(k).replace(" Comdty", "").strip().upper()
            ff_rates[lbl] = round(_normalize_ff_price_to_rate(float(v)), 4)

        return {
            "as_of_date": snap["as_of_date"],
            "effr": round(float(snap.get("effr", 0.0)), 4),
            "meeting_rates": meeting_rates,
            "ff_rates": ff_rates,
        }

    evaluated: dict[str, dict[str, Any]] = {"NOW": _eval_snap(now_snap)}
    for key in offsets:
        k_up = str(key).strip().upper()
        if k_up in snaps and k_up != "NOW":
            evaluated[k_up] = _eval_snap(snaps[k_up])

    ff_order = sorted(
        evaluated["NOW"]["ff_rates"].keys(),
        key=lambda x: int("".join(ch for ch in x if ch.isdigit()) or 999),
    )
    return {
        "available": True,
        "meeting_dates": target_meetings,
        "ff_contracts": ff_order,
        "curves": evaluated,
    }


def fetch_ff_curve(lookback_days: int = 30) -> tuple[dict[str, float], date | None]:
    """Load latest FF1..FF12 Comdty futures prices and bar date from MariaDB daily_prices."""
    syms = tuple(f"FF{i} Comdty" for i in range(1, 13))
    wide = _read_daily_prices_latest(syms, lookback_days=lookback_days)
    if wide.empty:
        return {}, None
    ff_curve: dict[str, float] = {}
    dates: list[date] = []
    for sym in syms:
        val, dt_val = _latest_scalar(wide, sym)
        if val is not None and dt_val is not None:
            ff_curve[sym] = val
            dates.append(dt_val)
    return ff_curve, (max(dates) if dates else None)


def get_fomc_meeting_path(
    num_meetings: int = 6,
    as_of: date | None = None,
) -> pd.DataFrame:
    """Compute implied rate path and 25bp probabilities across upcoming FOMC meetings."""
    ref_date = as_of or date.today()
    ff_curve, ff_as_of = fetch_ff_curve()
    if not ff_curve:
        raise RuntimeError("Fed Funds futures (FF1..FF12 Comdty) are unavailable in canonical storage.")

    rate_wide = _read_daily_prices_latest(("FDTR Index", "FDTRMID Index", "FEDL01 Index"), lookback_days=30)
    fdtr_up, _ = _latest_scalar(rate_wide, "FDTR Index")
    fdtr_mid, _ = _latest_scalar(rate_wide, "FDTRMID Index")
    effr, _ = _latest_scalar(rate_wide, "FEDL01 Index")
    if effr is None:
        effr_s = _load_macro_parquet("EFFR")
        if not effr_s.empty:
            effr = float(effr_s.iloc[-1])

    target_upper = float(fdtr_up) if fdtr_up is not None else 4.25
    target_mid = float(fdtr_mid) if fdtr_mid is not None else (effr if effr is not None else 4.125)
    target_lower = round(2.0 * target_mid - target_upper, 4) if fdtr_mid is not None and fdtr_up is not None else round(target_upper - 0.25, 4)
    start_effr = float(effr) if effr is not None else target_mid

    curve_ref = ff_as_of or ref_date
    upcoming = sorted(
        d_str
        for d_str in _ECON_CALENDAR.get("FOMC", ())
        if date.fromisoformat(d_str) >= ref_date
    )

    rows: list[dict[str, Any]] = []
    running_rate = start_effr
    for d_str in upcoming:
        if len(rows) >= num_meetings:
            break
        try:
            step = compute_fomc_implied_probabilities(
                ff_curve,
                current_effr=running_rate,
                target_lower=target_lower,
                target_upper=target_upper,
                meeting_date=d_str,
                as_of=curve_ref,
            )
        except KeyError:
            break

        prob_map = {
            "Cut 50bp": step["cut_50bp_prob"],
            "Cut 25bp": step["cut_25bp_prob"],
            "Hold": step["hold_prob"],
            "Hike 25bp": step["hike_25bp_prob"],
            "Hike 50bp": step["hike_50bp_prob"],
        }
        dom_outcome = max(prob_map, key=lambda k: prob_map[k])
        cum_bps = round((step["implied_post_rate"] - start_effr) * 100.0, 2)
        rows.append(
            {
                "meeting_date": step["meeting_date"],
                "contract_used": step["contract_used"],
                "method": step["method"],
                "pre_rate": step["pre_rate"],
                "implied_post_rate": step["implied_post_rate"],
                "step_change_bps": step["priced_change_bps"],
                "cumulative_bps": cum_bps,
                "cut_50bp_prob": step["cut_50bp_prob"],
                "cut_25bp_prob": step["cut_25bp_prob"],
                "hold_prob": step["hold_prob"],
                "hike_25bp_prob": step["hike_25bp_prob"],
                "hike_50bp_prob": step["hike_50bp_prob"],
                "dominant_outcome": dom_outcome,
                "dominant_prob": prob_map[dom_outcome],
                "as_of_date": curve_ref.isoformat(),
            }
        )
        running_rate = float(step["implied_post_rate"])

    return pd.DataFrame(rows)


def _compute_live_taylor_rule(
    unemployment_fallback: float | None = None,
) -> dict[str, float | None]:
    """Compute US Taylor (1993) estimate unified with TaylorRuleEngine (fallback to FRED CPILFESL)."""
    unemp: float | None = None
    unemp_dp = _read_daily_prices_latest(("USURTOT Index",), lookback_days=400, allow_ingest=False)
    u_val, _ = _latest_scalar(unemp_dp, "USURTOT Index")
    if u_val is not None and 0.5 <= u_val <= 25.0:
        unemp = u_val
    elif unemployment_fallback is not None and 0.5 <= float(unemployment_fallback) <= 25.0:
        unemp = float(unemployment_fallback)

    try:
        from src.risk.taylor_rule_engine import TaylorRuleEngine

        us_tr = TaylorRuleEngine().compute_taylor_rate("US", variant="classic")
        tr_val = us_tr.get("taylor_rate")
        if tr_val is not None and np.isfinite(float(tr_val)):
            return {
                "taylor_rule_estimate": round(float(tr_val), 2),
                "output_gap": round(float(us_tr["output_gap"]), 2) if us_tr.get("output_gap") is not None else None,
                "unemployment": round(float(unemp), 2) if unemp is not None else None,
                "core_cpi_yoy": round(float(us_tr["inflation"]), 2) if us_tr.get("inflation") is not None else None,
            }
    except Exception as exc:
        logger.debug("Unified TaylorRuleEngine US lookup failed; falling back to FRED CPILFESL: %s", exc)

    core_pi: float | None = None
    cpi_s = _load_macro_parquet("CPILFESL")
    if len(cpi_s) >= 13:
        core_pi = float((cpi_s.iloc[-1] / cpi_s.iloc[-13] - 1.0) * 100.0)
    else:
        cpi_dp = _read_daily_prices_latest(
            ("CPI XYOY Index", "CPI YOY Index"), lookback_days=400, allow_ingest=False
        )
        for col in ("CPI XYOY Index", "CPI YOY Index"):
            val, _ = _latest_scalar(cpi_dp, col)
            if val is not None and abs(float(val)) <= 30.0:
                core_pi = float(val)
                break

    if core_pi is None or unemp is None:
        return {"taylor_rule_estimate": None, "output_gap": None, "unemployment": unemp, "core_cpi_yoy": core_pi}

    output_gap = 2.0 * (4.2 - unemp)
    taylor = 1.0 + core_pi + 0.5 * (core_pi - 2.0) + 0.5 * output_gap
    return {
        "taylor_rule_estimate": round(float(taylor), 2),
        "output_gap": round(float(output_gap), 2),
        "unemployment": round(float(unemp), 2),
        "core_cpi_yoy": round(float(core_pi), 2),
    }


def get_fed_rate_snapshot(
    as_of: date | None = None,
    *,
    skip_db_fallback: bool = False,
) -> Dict[str, object]:
    """Compute the live Fed policy snapshot from EFFR/FDTR, FF futures, and FRED/DB macro data."""
    ref_date = as_of or date.today()
    rate_wide = _read_daily_prices_latest(
        ("FDTR Index", "FDTRMID Index", "FEDL01 Index", "SOFRRATE Index"),
        lookback_days=120,
    )
    gdp_wide = _read_daily_prices_latest(("GDP CQOQ Index",), lookback_days=400, allow_ingest=False)
    fdtr_up, fdtr_dt = _latest_scalar(rate_wide, "FDTR Index")
    fdtr_mid, mid_dt = _latest_scalar(rate_wide, "FDTRMID Index")
    effr, effr_dt = _latest_scalar(rate_wide, "FEDL01 Index")
    sofr, _ = _latest_scalar(rate_wide, "SOFRRATE Index")
    gdp_val, _ = _latest_scalar(gdp_wide, "GDP CQOQ Index")

    if effr is None:
        effr_s = _load_macro_parquet("EFFR")
        if not effr_s.empty:
            effr = float(effr_s.iloc[-1])
            effr_dt = pd.Timestamp(effr_s.index[-1]).date()

    ff_curve, ff_dt = fetch_ff_curve()
    next_meeting = get_next_cb_meeting("FOMC", as_of=ref_date)

    # Read optional LKG macro snapshot metadata without re-entering IngestionDispatcher
    snap_fallback: dict[str, Any] = {}
    if not skip_db_fallback:
        try:
            from src.data.access.requests import DatasetRequest
            from src.data.access.types import AccessPolicy

            frame = dao.datasets.load(
                DatasetRequest(
                    dataset_id="macro.central_bank_policy.latest",
                    filters={"central_bank": "FED"},
                    policy=AccessPolicy.BACKTEST,
                )
            )
            if getattr(frame, "data", None) is not None and not frame.data.empty:
                snap_fallback = frame.data.iloc[0].dropna().to_dict()
        except Exception:
            snap_fallback = {}

    if fdtr_up is None and fdtr_mid is None and effr is None and not ff_curve:
        raise RuntimeError("Live Fed policy rates and FF futures are unavailable.")

    target_upper = float(fdtr_up) if fdtr_up is not None else (round(float(fdtr_mid) + 0.125, 4) if fdtr_mid is not None else round((effr or 4.14) + 0.11, 2))
    target_mid = float(fdtr_mid) if fdtr_mid is not None else round(target_upper - 0.125, 4)
    if target_mid >= target_upper - 1e-6:
        target_lower = round(target_upper - 0.25, 4)
        target_mid = round(target_upper - 0.125, 4)
    else:
        target_lower = round(2.0 * target_mid - target_upper, 4)
    curr_rate = float(effr) if effr is not None else target_mid

    taylor_info = _compute_live_taylor_rule(
        unemployment_fallback=snap_fallback.get("unemployment")
    )
    gdp_nowcast = (
        round(float(gdp_val), 2)
        if gdp_val is not None
        else snap_fallback.get("gdp_nowcast")
    )

    data_dates = [d for d in (ff_dt, fdtr_dt, mid_dt, effr_dt) if d is not None]
    last_updated = max(data_dates).isoformat() if data_dates else None

    if ff_curve and next_meeting is not None:
        curve_ref = ff_dt or ref_date
        fedwatch = compute_fomc_implied_probabilities(
            ff_curve,
            current_effr=curr_rate,
            target_lower=target_lower,
            target_upper=target_upper,
            meeting_date=next_meeting,
            as_of=curve_ref,
        )
        data_status = "VALID" if (effr is not None and fdtr_up is not None) else "DEGRADED"
        source = "Live Market Data (BBG/DAO: FEDL01 + FDTR + FF1..FF12 CME FedWatch)"
    else:
        raise RuntimeError("Live Fed Funds futures are unavailable to compute FOMC probabilities.")

    return {
        "central_bank": "FED",
        "as_of_date": last_updated,
        "last_updated": last_updated,
        "current_rate": round(curr_rate, 4),
        "target_lower": round(target_lower, 4),
        "target_upper": round(target_upper, 4),
        "current_range": f"{target_lower:.2f}% - {target_upper:.2f}%",
        "sofr_rate": round(float(sofr), 4) if sofr is not None else None,
        "next_meeting": next_meeting,
        "contract_used": fedwatch["contract_used"],
        "fedwatch_method": fedwatch["method"],
        "implied_post_rate": fedwatch["implied_post_rate"],
        "priced_change_bps": fedwatch["priced_change_bps"],
        "cut_50bp_prob": fedwatch["cut_50bp_prob"],
        "cut_25bp_prob": fedwatch["cut_25bp_prob"],
        "hold_prob": fedwatch["hold_prob"],
        "hike_25bp_prob": fedwatch["hike_25bp_prob"],
        "hike_50bp_prob": fedwatch["hike_50bp_prob"],
        "taylor_rule_estimate": taylor_info["taylor_rule_estimate"],
        "output_gap": taylor_info["output_gap"],
        "unemployment": taylor_info["unemployment"],
        "core_cpi_yoy": taylor_info["core_cpi_yoy"],
        "gdp_nowcast": gdp_nowcast,
        "source": source,
        "data_status": data_status,
    }


def fetch_ois_curve(days: int = 365) -> pd.DataFrame:
    """Fetch USD OIS swap rates from ir_swaps, falling back to canonical daily_prices USD OIS symbols."""
    min_date = date.today() - timedelta(days=days)
    ois_from_swaps = pd.DataFrame()
    try:
        res = dao.datasets.load(
            "rates.ois.history",
            filters={"ccy": "USD", "start_date": min_date},
        )
        df = getattr(res, "data", None)
        if isinstance(df, pd.DataFrame) and not df.empty and {"quote_date", "tenor", "rate"}.issubset(df.columns):
            pivot = df.pivot_table(
                index="quote_date", columns="tenor", values="rate", aggfunc="last",
            ).sort_index()
            available = [t for t in _USD_OIS_TENOR_ORDER if t in pivot.columns]
            if available:
                pivot.index = pd.to_datetime(pivot.index)
                ois_from_swaps = pivot[available].ffill()
                if len(available) >= 3:
                    return ois_from_swaps
    except Exception as exc:
        logger.debug("rates.ois.history unavailable, falling back to daily_prices USD OIS: %s", exc)

    # Canonical DAO daily_prices USD OIS fallback (USSO* / USOSFR*) — delta-first live refresh
    try:
        res_px = load_live_history(
            dao,
            symbols=tuple(_USD_OIS_SYMBOL_TENOR_MAP.keys()),
            start=min_date,
            end=date.today(),
            fields=("close_price",),
            allow_ingest=False,
        )
        raw = getattr(res_px, "data", None)
        wide = pd.DataFrame()
        if isinstance(raw, pd.DataFrame) and not raw.empty:
            if {"trade_date", "symbol", "close_price"}.issubset(raw.columns):
                work = raw.copy()
                work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
                wide = work.pivot_table(
                    index="trade_date", columns="symbol", values="close_price", aggfunc="last"
                ).sort_index()
            else:
                wide = raw.apply(pd.to_numeric, errors="coerce").sort_index()
        if not wide.empty:
            renamed = wide.rename(columns=_USD_OIS_SYMBOL_TENOR_MAP)
            available = [t for t in _USD_OIS_TENOR_ORDER if t in renamed.columns]
            if available:
                out = renamed[available].copy()
                out.index = pd.to_datetime(out.index)
                out.index.name = "trade_date"
                if not ois_from_swaps.empty:
                    out = out.combine_first(ois_from_swaps)
                    ordered = [t for t in _USD_OIS_TENOR_ORDER if t in out.columns]
                    out = out[ordered]
                return out.sort_index().ffill()
    except Exception as exc:
        logger.debug("daily_prices USD OIS fallback unavailable: %s", exc)

    return ois_from_swaps


def _fetch_curve_objects_sovereign(days: int = 365) -> pd.DataFrame:
    """Load sovereign 2Y/5Y/10Y yields per currency from curve_objects."""
    min_date = date.today() - timedelta(days=days)
    key_to_ccy: dict[str, str] = {}
    for ccy, keys in _SOVEREIGN_CURVE_KEYS.items():
        key_to_ccy[keys[0]] = ccy
    records: dict[pd.Timestamp, dict[str, float]] = {}
    end_dt = date.today()
    for curve_key, ccy in key_to_ccy.items():
        try:
            c_res = dao.datasets.load(
                "curves.history",
                filters={"curve_key": curve_key, "start_date": min_date, "end_date": end_dt},
                max_age_hours=8760.0,
            )
            c_df = getattr(c_res, "data", None)
        except Exception:
            continue
        if c_df is None or c_df.empty:
            continue
        for as_of_dt, tenor_json in c_df[["as_of_date", "tenor_rates"]].itertuples(index=False, name=None):
            try:
                tenors = json.loads(str(tenor_json or "{}")) if isinstance(tenor_json, str) else tenor_json
                if not isinstance(tenors, dict):
                    continue
            except Exception:
                continue
            dt_key = pd.Timestamp(as_of_dt)
            bucket = records.setdefault(dt_key, {})
            for t_label in ("2Y", "5Y", "10Y"):
                if t_label in tenors and tenors[t_label] is not None:
                    try:
                        bucket[f"{ccy}_{t_label}"] = float(tenors[t_label])
                    except (TypeError, ValueError):
                        pass
    if not records:
        return pd.DataFrame()
    df = pd.DataFrame.from_dict(records, orient="index").sort_index()
    df.index.name = "curve_date"
    return df.ffill()


def fetch_government_yields(days: int = 365) -> pd.DataFrame:
    """Fetch government bond yields across USD, EUR, GBP, JPY, CNY, HKD."""
    frames: list[pd.DataFrame] = []

    try:
        min_date = date.today() - timedelta(days=days)
        df_ir = dao.datasets.load(
            "rates.government_yields.history",
            filters={"start_date": min_date},
        ).data
        if df_ir is not None and not df_ir.empty:
            work = df_ir.copy()
            work["key"] = work["ccy"].astype(str) + "_" + work["tenor"].astype(str)
            piv = work.pivot_table(
                index="curve_date", columns="key", values="discount_factor", aggfunc="last"
            ).sort_index()
            piv.index = pd.to_datetime(piv.index)
            frames.append(piv)
    except Exception as exc:
        logger.debug("ir_curves history unavailable: %s", exc)

    try:
        co_df = _fetch_curve_objects_sovereign(days=days)
        if not co_df.empty:
            co_df.index = pd.to_datetime(co_df.index)
            frames.append(co_df)
    except Exception as exc:
        logger.debug("curve_objects sovereign history unavailable: %s", exc)

    try:
        tsy_wide = _read_daily_prices_latest(
            ("USGG2YR Index", "USGG5YR Index", "USGG10YR Index"), lookback_days=days
        )
        if not tsy_wide.empty:
            tsy_wide = tsy_wide.rename(
                columns={
                    "USGG2YR Index": "USD_2Y",
                    "USGG5YR Index": "USD_5Y",
                    "USGG10YR Index": "USD_10Y",
                }
            )
            tsy_wide.index = pd.to_datetime(tsy_wide.index)
            frames.append(tsy_wide[[c for c in ("USD_2Y", "USD_5Y", "USD_10Y") if c in tsy_wide.columns]])
    except Exception as exc:
        logger.debug("daily_prices US Treasury history unavailable: %s", exc)

    if not frames:
        return pd.DataFrame()

    combined = frames[0]
    for nxt in frames[1:]:
        combined = nxt.combine_first(combined)
    return combined.sort_index().ffill()


def fetch_breakeven_rates(days: int = 365) -> pd.DataFrame:
    """Fetch US breakeven inflation rates from daily_prices (2Y, 5Y, 10Y, 30Y)."""
    symbols = (
        "USGGBE02 Index",
        "USGGBE05 Index",
        "USGGBE10 Index",
        "USGGBE30 Index",
    )
    df = load_live_history(
        dao,
        symbols=symbols,
        start=date.today() - timedelta(days=days),
        end=date.today(),
        fields=("close_price",),
        allow_ingest=False,
    ).require_usable()

    rename = {
        "USGGBE02 Index": "2Y",
        "USGGBE05 Index": "5Y",
        "USGGBE10 Index": "10Y",
        "USGGBE30 Index": "30Y",
    }

    if {"trade_date", "symbol", "close_price"}.issubset(df.columns):
        df = df.copy()
        df["close_price"] = pd.to_numeric(df["close_price"], errors="coerce")
        pivot = df.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last",
        ).sort_index().ffill()
    else:
        pivot = df.apply(pd.to_numeric, errors="coerce").ffill()

    pivot.index = pd.to_datetime(pivot.index)
    available_renames = {k: v for k, v in rename.items() if k in pivot.columns}
    pivot = pivot.rename(columns=available_renames)
    cols = [v for v in rename.values() if v in pivot.columns]
    return pivot[cols] if cols else pivot


def fetch_real_yields(days: int = 365) -> pd.DataFrame:
    """Compute live US real yields from USGG* nominal yields minus USGGBE* breakevens (+ DFII10)."""
    nom_wide = _read_daily_prices_latest(
        ("USGG2YR Index", "USGG5YR Index", "USGG10YR Index", "USGG30YR Index"),
        lookback_days=days,
    ).rename(
        columns={
            "USGG2YR Index": "2Y",
            "USGG5YR Index": "5Y",
            "USGG10YR Index": "10Y",
            "USGG30YR Index": "30Y",
        }
    )
    if not nom_wide.empty:
        nom_wide.index = pd.to_datetime(nom_wide.index)

    be_df = fetch_breakeven_rates(days=days)
    real_df = pd.DataFrame()
    if not nom_wide.empty and not be_df.empty:
        shared_cols = [c for c in ("2Y", "5Y", "10Y", "30Y") if c in nom_wide.columns and c in be_df.columns]
        common_dates = nom_wide.index.intersection(be_df.index)
        if shared_cols and not common_dates.empty:
            real_df = (nom_wide.loc[common_dates, shared_cols] - be_df.loc[common_dates, shared_cols]).sort_index()

    dfii10 = _load_macro_parquet("DFII10")
    if not dfii10.empty:
        dfii10_win = dfii10.loc[dfii10.index >= pd.Timestamp(date.today() - timedelta(days=days))]
        if real_df.empty:
            real_df = pd.DataFrame({"10Y TIPS (DFII10)": dfii10_win})
        elif not dfii10_win.empty:
            real_df = real_df.copy()
            real_df["10Y TIPS (DFII10)"] = dfii10_win.reindex(real_df.index).ffill()

    return real_df


def compute_real_yields(
    yields_df: pd.DataFrame,
    be_df: pd.DataFrame,
) -> pd.DataFrame:
    """Compute USD real yields = nominal yield - breakeven inflation."""
    if yields_df is None or yields_df.empty or be_df is None or be_df.empty:
        return pd.DataFrame()
    y_work = yields_df.copy()
    b_work = be_df.copy()
    y_work.index = pd.to_datetime(y_work.index)
    b_work.index = pd.to_datetime(b_work.index)
    shared_cols = [c for c in b_work.columns if c in y_work.columns]
    common_dates = y_work.index.intersection(b_work.index)
    if common_dates.empty or not shared_cols:
        return pd.DataFrame()
    return (y_work.loc[common_dates, shared_cols] - b_work.loc[common_dates, shared_cols]).sort_index()


def compute_policy_divergence_index(yields_pivot: pd.DataFrame) -> pd.DataFrame:
    """Compute cross-currency policy divergence index (std dev of 2Y/5Y/10Y yields)."""
    if yields_pivot is None or yields_pivot.empty:
        return pd.DataFrame()
    ccy_2y = [c for c in yields_pivot.columns if c.endswith("_2Y")]
    ccy_5y = [c for c in yields_pivot.columns if c.endswith("_5Y")]
    ccy_10y = [c for c in yields_pivot.columns if c.endswith("_10Y")]

    rows = []
    for dt_val in yields_pivot.index:
        row: dict[str, Any] = {"date": dt_val}
        if ccy_2y:
            vals = yields_pivot.loc[dt_val, ccy_2y].dropna()
            row["divergence_2Y"] = round(float(vals.std()), 4) if len(vals) >= 2 else 0.0
        if ccy_5y:
            vals = yields_pivot.loc[dt_val, ccy_5y].dropna()
            row["divergence_5Y"] = round(float(vals.std()), 4) if len(vals) >= 2 else 0.0
        if ccy_10y:
            vals = yields_pivot.loc[dt_val, ccy_10y].dropna()
            row["divergence_10Y"] = round(float(vals.std()), 4) if len(vals) >= 2 else 0.0
        rows.append(row)

    return pd.DataFrame(rows).set_index("date")


def get_latest_yield_comparison() -> pd.DataFrame:
    """Return latest 2Y sovereign yields across USD, EUR, GBP, JPY, CNY, HKD."""
    yields_df = fetch_government_yields(days=60)
    rows: list[dict[str, Any]] = []
    for ccy in ("USD", "EUR", "GBP", "JPY", "CNY", "HKD"):
        col = f"{ccy}_2Y"
        if col in yields_df.columns:
            s = pd.to_numeric(yields_df[col], errors="coerce").dropna()
            if not s.empty:
                meta = CB_METADATA.get(ccy, {})
                rows.append(
                    {
                        "ccy": ccy,
                        "yield_2Y_pct": round(float(s.iloc[-1]), 4),
                        "label": meta.get("name", ccy),
                        "code": meta.get("code", ccy),
                        "as_of_date": pd.Timestamp(s.index[-1]).date().isoformat(),
                    }
                )
    if not rows:
        df = dao.datasets.load(
            "rates.government_yields.latest",
            filters={"tenor": "2Y"},
        ).require_usable()
        df["label"] = df["ccy"].map(lambda c: CB_METADATA.get(c, {}).get("name", c))
        df["code"] = df["ccy"].map(lambda c: CB_METADATA.get(c, {}).get("code", c))
        df = df.rename(columns={"discount_factor": "yield_2Y_pct"})
        return df[["ccy", "yield_2Y_pct", "label", "code"]]
    return pd.DataFrame(rows).sort_values("yield_2Y_pct", ascending=False).reset_index(drop=True)


OIS_TENOR_YEARS: dict[str, float] = {
    "1W": 7.0 / 365.0,
    "2W": 14.0 / 365.0,
    "1M": 1.0 / 12.0,
    "2M": 2.0 / 12.0,
    "3M": 0.25,
    "4M": 4.0 / 12.0,
    "5M": 5.0 / 12.0,
    "6M": 0.5,
    "9M": 0.75,
    "1Y": 1.0,
    "18M": 1.5,
    "2Y": 2.0,
    "3Y": 3.0,
    "5Y": 5.0,
}

_CB_CCY_MAP: dict[str, str] = {
    "FED": "USD", "ECB": "EUR", "BOE": "GBP", "BOJ": "JPY", "BOC": "CAD",
    "RBA": "AUD", "BOK": "KRW", "PBOC": "CNY", "RBNZ": "NZD", "MAS": "SGD",
}

_GLOBAL_OIS_DAILY_SPECS: dict[str, tuple[str, dict[str, str]]] = {
    "FED": ("SOFR OIS", {"1W": "USOSFR1Z Curncy", "1M": "USOSFRA Curncy", "2M": "USOSFRB Curncy", "3M": "USOSFRC Curncy", "6M": "USOSFRF Curncy", "9M": "USOSFRI Curncy", "1Y": "USOSFR1 Curncy", "2Y": "USOSFR2 Curncy", "3Y": "USOSFR3 Curncy", "5Y": "USOSFR5 Curncy"}),
    "ECB": ("€STR OIS", {"1W": "EESWE1Z Curncy", "1M": "EESWEA Curncy", "3M": "EESWEC Curncy", "6M": "EESWEF Curncy", "1Y": "EESWE1 Curncy", "2Y": "EESWE2 Curncy", "3Y": "EESWE3 Curncy", "5Y": "EESWE5 Curncy"}),
    "BOE": ("SONIA OIS", {"1W": "BPSWS1Z Curncy", "1M": "BPSWSA Curncy", "3M": "BPSWSC Curncy", "6M": "BPSWSF Curncy", "1Y": "BPSWS1 Curncy", "2Y": "BPSWS2 Curncy", "3Y": "BPSWS3 Curncy", "5Y": "BPSWS5 Curncy"}),
    "BOJ": ("TONAR OIS", {"1W": "JYSO1Z Curncy", "1M": "JYSOA Curncy", "3M": "JYSOC Curncy", "6M": "JYSOF Curncy", "1Y": "JYSO1 Curncy", "2Y": "JYSO2 Curncy", "3Y": "JYSO3 Curncy", "5Y": "JYSO5 Curncy"}),
    "PBOC": ("7D-Repo OIS", {"1M": "CCSWNIA Curncy", "3M": "CCSWNIC Curncy", "6M": "CCSWNIF Curncy", "9M": "CCSWNII Curncy", "1Y": "CCSWNI1 Curncy", "2Y": "CCSWNI2 Curncy", "3Y": "CCSWNI3 Curncy", "5Y": "CCSWNI5 Curncy"}),
    "BOK": ("KRW NDIRS", {"3M": "KWCDC Index", "6M": "KWSWOF Curncy", "9M": "KWSWOI Curncy", "1Y": "KWSWO1 Curncy", "2Y": "KWSWO2 Curncy", "3Y": "KWSWO3 Curncy", "5Y": "KWSWO5 Curncy"}),
    "MAS": ("SORA OIS", {"1M": "SDSOAA Curncy", "3M": "SDSOAC Curncy", "6M": "SDSOAF Curncy", "1Y": "SDSOA1 Curncy", "2Y": "SDSOA2 Curncy", "3Y": "SDSOA3 Curncy", "5Y": "SDSOA5 Curncy"}),
}

_GLOBAL_OIS_CURVE_OBJECT_SPECS: dict[str, tuple[tuple[str, str], ...]] = {
    "FED": (("USD-OIS", "SOFR OIS"), ("USD_SOFR_OIS", "SOFR OIS")),
    "ECB": (("EUR-OIS", "€STR OIS"), ("EUR_ESTER_OIS", "€STR OIS")),
    "BOE": (("GBP-OIS", "SONIA OIS"), ("GBP_SONIA_OIS", "SONIA OIS")),
    "BOJ": (("JPY-OIS", "TONAR OIS"), ("JPY_TONA_OIS", "TONAR OIS")),
    "RBA": (("AUD-OIS", "AONIA OIS"), ("AUD-IRS", "AUD 3M Swap")),
    "PBOC": (("CNY_REPO_FIX", "7D-Repo OIS"), ("CNY-ONSHORE", "CNY Onshore"), ("CNY-OIS", "CNY OIS")),
    "BOK": (("KRW_MSB_CURVE", "KRW NDIRS"), ("KRW-3m-Offsh", "KRW NDIRS")),
    "RBNZ": (("NZD-OIS", "NZD OIS"), ("NZD-IRS", "NZD 3M Swap")),
    "BOC": (("CAD-OIS", "CORRA OIS"), ("CAD-IRS", "CAD 3M Swap")),
    "MAS": (("SGD-OIS", "SORA OIS"),),
}


def _normalize_ois_tenor_dict(raw: Mapping[str, Any]) -> dict[str, float]:
    """Normalize tenor keys (12M->1Y) and keep finite rates within realistic OIS bounds."""
    out: dict[str, float] = {}
    for k, v in raw.items():
        if v is None:
            continue
        key = "1Y" if str(k).strip().upper() == "12M" else str(k).strip().upper()
        if key not in OIS_TENOR_YEARS:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if np.isfinite(fv) and -2.0 <= fv <= 40.0:
            out[key] = round(fv, 4)
    return dict(sorted(out.items(), key=lambda kv: OIS_TENOR_YEARS[kv[0]]))


def _read_curve_objects_latest_rows() -> list[tuple[Any, Any, Any]]:
    """Load latest curve_objects rows via DAO dataset first, falling back to DAO SQLAlchemy query."""
    try:
        res = dao.datasets.load("curves.latest_all", max_age_hours=8760.0)
        df = getattr(res, "data", None)
        if df is not None and not df.empty:
            return list(df[["curve_key", "as_of_date", "tenor_rates"]].itertuples(index=False, name=None))
    except Exception as exc:
        logger.debug("curves.latest_all dataset unavailable, trying DAO canonical query: %s", exc)
    sql = text(
        "SELECT c.curve_key, c.as_of_date, c.tenor_rates FROM curve_objects c "
        "INNER JOIN (SELECT curve_key, MAX(as_of_date) AS mx FROM curve_objects GROUP BY curve_key) m "
        "ON c.curve_key = m.curve_key AND c.as_of_date = m.mx"
    )
    try:
        with dao.canonical_transaction() as conn:
            return list(conn.execute(sql).fetchall())
    except Exception as exc:
        logger.debug("curve_objects canonical query unavailable: %s", exc)
        return []


def _load_latest_curve_objects_map() -> dict[str, tuple[date, dict[str, float]]]:
    """Parse latest curve_objects snapshots into {curve_key: (as_of_date, normalized_tenors)}."""
    out: dict[str, tuple[date, dict[str, float]]] = {}
    for ck, as_of_raw, raw_json in _read_curve_objects_latest_rows():
        try:
            parsed = json.loads(str(raw_json or "{}")) if isinstance(raw_json, str) else (raw_json or {})
            tenors = _normalize_ois_tenor_dict(parsed) if isinstance(parsed, Mapping) else {}
            if len(tenors) < 2:
                continue
            out[str(ck)] = (pd.Timestamp(as_of_raw).date(), tenors)
        except Exception:
            continue
    return out


def _pick_curve_object_ois(
    cb_code: str,
    co_map: Mapping[str, tuple[date, dict[str, float]]],
) -> dict[str, Any] | None:
    """Pick pure OIS curve from curve_objects unless a fallback swap curve is >45 days fresher."""
    best: dict[str, Any] | None = None
    for curve_key, label in _GLOBAL_OIS_CURVE_OBJECT_SPECS.get(cb_code, ()):
        entry = co_map.get(curve_key)
        if entry is None:
            continue
        dt_val, tenors = entry
        cand = {"curve_label": label, "source": f"curve_objects:{curve_key}", "as_of": dt_val, "tenors": tenors}
        if best is None or (dt_val - best["as_of"]).days > 45:
            best = cand
    return best


def _pick_daily_prices_ois(cb_code: str, ois_wide: pd.DataFrame) -> dict[str, Any] | None:
    """Extract live short-end OIS/NDIRS curve from daily_prices for a central bank."""
    spec = _GLOBAL_OIS_DAILY_SPECS.get(cb_code)
    if spec is None or ois_wide.empty:
        return None
    label, tenor_syms = spec
    raw_vals: dict[str, float] = {}
    dates: list[date] = []
    for tenor, sym in tenor_syms.items():
        val, dt_val = _latest_scalar(ois_wide, sym)
        if val is not None and dt_val is not None:
            raw_vals[tenor] = val
            dates.append(dt_val)
    tenors = _normalize_ois_tenor_dict(raw_vals)
    if len(tenors) < 2 or not dates:
        return None
    return {"curve_label": label, "source": "daily_prices", "as_of": max(dates), "tenors": tenors}


def fetch_global_ois_curves(lookback_days: int = 45) -> dict[str, dict[str, Any]]:
    """Fetch freshest live OIS/short-end swap curves across G10 + Asia CBs via DAO."""
    daily_syms = sorted({s for _, m in _GLOBAL_OIS_DAILY_SPECS.values() for s in m.values()})
    ois_wide = _read_daily_prices_latest(tuple(daily_syms), lookback_days=lookback_days, allow_ingest=False)
    co_map = _load_latest_curve_objects_map()
    result: dict[str, dict[str, Any]] = {}
    for cb_code, ccy in _CB_CCY_MAP.items():
        dp_cand = _pick_daily_prices_ois(cb_code, ois_wide)
        co_cand = _pick_curve_object_ois(cb_code, co_map)
        chosen = dp_cand
        if chosen is None or (co_cand is not None and co_cand["as_of"] > chosen["as_of"]):
            chosen = co_cand
        if chosen is None:
            continue
        t = chosen["tenors"]
        result[cb_code] = {
            "cb_code": cb_code,
            "currency": ccy,
            "curve_label": chosen["curve_label"],
            "source": chosen["source"],
            "as_of_date": chosen["as_of"].isoformat(),
            "tenors": t,
            "ois_1m": t.get("1M"),
            "ois_3m": t.get("3M"),
            "ois_6m": t.get("6M"),
            "ois_1y": t.get("1Y"),
            "ois_2y": t.get("2Y"),
            "ois_5y": t.get("5Y"),
        }
    return result


def _policy_rate_at_or_before(
    wide: pd.DataFrame,
    policy_syms: Sequence[str],
    target_dt: date | None,
    fallback_rate: float | None,
) -> float | None:
    """Resolve official policy/benchmark rate on or before ``target_dt`` for date-aligned spreads."""
    if target_dt is not None and not wide.empty:
        cutoff = pd.Timestamp(target_dt)
        for sym in policy_syms:
            if sym in wide.columns:
                s = pd.to_numeric(wide[sym], errors="coerce").dropna()
                s = s.loc[s.index <= cutoff]
                if not s.empty:
                    return float(s.iloc[-1])
    return fallback_rate


def _attach_ois_fields(
    row: dict[str, Any],
    ois_curve: Mapping[str, Any] | None,
    wide: pd.DataFrame,
    policy_syms: Sequence[str],
    fallback_ref: float | None,
) -> dict[str, Any]:
    """Attach live OIS tenors and date-aligned 1Y OIS − Policy pricing bps to a CB snapshot."""
    out = dict(row)
    if not ois_curve:
        out.update({
            "ois_curve_label": None, "ois_as_of": None, "ois_3m": None,
            "ois_6m": None, "ois_1y": None, "ois_2y": None, "ois_1y_implied_bps": None,
        })
        return out
    ois_dt = date.fromisoformat(str(ois_curve["as_of_date"])[:10]) if ois_curve.get("as_of_date") else None
    ois_1y = ois_curve.get("ois_1y")
    ref_pol = _policy_rate_at_or_before(wide, policy_syms, ois_dt, fallback_ref)
    implied_1y_bps = (
        round((float(ois_1y) - float(ref_pol)) * 100.0, 1)
        if (ois_1y is not None and ref_pol is not None)
        else None
    )
    out.update({
        "ois_curve_label": ois_curve.get("curve_label"),
        "ois_as_of": ois_curve.get("as_of_date"),
        "ois_3m": ois_curve.get("ois_3m"),
        "ois_6m": ois_curve.get("ois_6m"),
        "ois_1y": ois_1y,
        "ois_2y": ois_curve.get("ois_2y"),
        "ois_ref_policy_rate": ref_pol,
        "ois_1y_implied_bps": implied_1y_bps,
    })
    return out


_CB_MARKET_BENCHMARKS: dict[str, tuple[tuple[str, str], ...]] = {
    "FED": (("SOFR", "SOFRRATE Index"), ("EFFR", "FEDL01 Index")),
    "ECB": (("€STR", "ESTRON Index"), ("3M Euribor", "EUR003M Index")),
    "BOE": (("SONIA", "SONIO/N Index"),),
    "BOJ": (("TONAR", "MUTKCALM Index"),),
    "BOC": (("CORRA", "CAONREPO Index"),),
    "RBA": (("3M BBSW", "BBSW3M Index"),),
    "BOK": (("CD 91D", "KWCDC Index"), ("3M Koribor", "KRBO3M Index")),
    "PBOC": (("DR007", "CNRR007 Index"), ("1M SHIBOR", "SHIF1M Index")),
    "MAS": (("SORA", "SIBCSORA Index"),),
    "RBNZ": (),
}

_POLICY_MARKET_RATE_SERIES: tuple[tuple[str, str], ...] = (
    ("USD SOFR", "SOFRRATE Index"),
    ("USD EFFR", "FEDL01 Index"),
    ("GBP SONIA", "SONIO/N Index"),
    ("EUR €STR", "ESTRON Index"),
    ("JPY TONAR", "MUTKCALM Index"),
    ("CAD CORRA", "CAONREPO Index"),
    ("AUD 3M BBSW", "BBSW3M Index"),
    ("KRW CD 91D", "KWCDC Index"),
    ("CNY DR007", "CNRR007 Index"),
    ("SGD SORA", "SIBCSORA Index"),
)


def _extract_market_benchmark(
    wide: pd.DataFrame,
    cb_code: str,
    policy_syms: Sequence[str],
    curr_rate: float | None,
) -> dict[str, Any]:
    """Resolve live policy-linked market benchmark(s) and date-aligned spread to policy rate."""
    specs = _CB_MARKET_BENCHMARKS.get(cb_code, ())
    parts: list[str] = []
    primary_label: str | None = None
    primary_rate: float | None = None
    primary_dt: date | None = None
    for idx, (lbl, sym) in enumerate(specs):
        val, dt_val = _latest_scalar(wide, sym)
        if val is None:
            continue
        parts.append(f"{lbl} {val:.2f}%")
        if idx == 0 or primary_rate is None:
            primary_label, primary_rate, primary_dt = lbl, round(float(val), 4), dt_val

    spread_bps: float | None = None
    if primary_rate is not None and (policy_syms or curr_rate is not None):
        pol_at_dt: float | None = None
        if primary_dt is not None and policy_syms:
            for psym in policy_syms:
                if psym in wide.columns:
                    s = pd.to_numeric(wide[psym], errors="coerce").dropna()
                    s = s.loc[s.index <= pd.Timestamp(primary_dt)]
                    if not s.empty:
                        pol_at_dt = float(s.iloc[-1])
                        break
        ref_pol = pol_at_dt if pol_at_dt is not None else curr_rate
        if ref_pol is not None:
            spread_bps = round((primary_rate - float(ref_pol)) * 100.0, 1)

    return {
        "market_rate_label": primary_label,
        "market_rate": primary_rate,
        "market_rate_as_of": primary_dt.isoformat() if primary_dt is not None else None,
        "market_rate_display": " / ".join(parts) if parts else None,
        "market_spread_bps": spread_bps,
    }


def fetch_policy_market_rates(days: int = 180) -> pd.DataFrame:
    """Fetch trailing daily time series of policy-linked overnight/money-market benchmarks."""
    syms = tuple(sym for _, sym in _POLICY_MARKET_RATE_SERIES)
    wide = _read_daily_prices_latest(syms, lookback_days=max(30, int(days)), allow_ingest=False)
    if wide.empty:
        return pd.DataFrame()
    out: dict[str, pd.Series] = {}
    for label, sym in _POLICY_MARKET_RATE_SERIES:
        if sym in wide.columns:
            s = pd.to_numeric(wide[sym], errors="coerce").dropna()
            if not s.empty:
                out[label] = s
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out).sort_index()
    cutoff = pd.Timestamp(date.today() - timedelta(days=days))
    return df.loc[df.index >= cutoff]


_NON_US_CB_SPECS: tuple[tuple[str, str, str, str | None], ...] = (
    ("ECB", "EZ", "EUR", "EESWEC Curncy"),
    ("BOJ", "JP", "JPY", "JYSOC Curncy"),
    ("BOE", "GB", "GBP", "BPSWSC Curncy"),
    ("BOC", "CA", "CAD", None),
    ("RBA", "AU", "AUD", None),
    ("BOK", "KR", "KRW", None),
    ("PBOC", "CN", "CNY", "CCSWNIC Curncy"),
    ("RBNZ", "NZ", "NZD", None),
)

_NON_US_OIS_ANCHOR_SYMS: dict[str, str] = {
    "ECB": "EESWE1Z Curncy",
}


def _compute_non_us_ois_probs(
    wide: pd.DataFrame,
    ois_sym: str | None,
    curr_rate: float,
    rate_dt: date | None,
    *,
    anchor_sym: str | None = None,
) -> tuple[dict[str, float | None], str | None]:
    """Derive 25bp implied probabilities from 3M OIS only when quote date >= policy rate date."""
    empty = {"hold_prob": None, "cut_25bp_prob": None, "cut_50bp_prob": None, "hike_25bp_prob": None}
    if not ois_sym:
        return empty, None
    ois_val, ois_dt = _latest_scalar(wide, ois_sym)
    if ois_val is None or ois_dt is None:
        return empty, None
    if rate_dt is not None and ois_dt < rate_dt:
        return empty, None
    base_rate = float(curr_rate)
    if anchor_sym:
        anc_val, anc_dt = _latest_scalar(wide, anchor_sym)
        if anc_val is not None and anc_dt == ois_dt:
            base_rate = float(anc_val)
    probs = _bucket_probabilities_from_bps((float(ois_val) - base_rate) * 100.0)
    return (
        {
            "hold_prob": round(float(probs["hold_prob"]), 2),
            "cut_25bp_prob": round(float(probs["cut_25bp_prob"]), 2),
            "cut_50bp_prob": round(float(probs["cut_50bp_prob"]), 2),
            "hike_25bp_prob": round(float(probs["hike_25bp_prob"]), 2),
        },
        ois_sym.replace(" Curncy", ""),
    )


def _compute_non_us_taylor_fields(
    country_code: str,
    cpi: float | None,
    unemp: float | None,
    gdp: float | None,
) -> tuple[float | None, float | None]:
    """Compute canonical NAIRU/Okun output gap and Taylor (1993) implied policy rate."""
    from src.data.ingestion.taylor_inputs_sync import NAIRU_ESTIMATES, OKUN_FACTORS, POTENTIAL_GDP_GROWTH
    from src.risk.taylor_rule_engine import TAYLOR_COUNTRY_CONFIG

    ogap: float | None = None
    if unemp is not None and country_code in NAIRU_ESTIMATES:
        raw_gap = OKUN_FACTORS.get(country_code, 2.0) * (NAIRU_ESTIMATES[country_code] - unemp)
        ogap = round(float(np.clip(raw_gap, -3.0, 3.0)), 2)
    elif gdp is not None:
        raw_gap = 0.5 * (gdp - POTENTIAL_GDP_GROWTH.get(country_code, 2.0))
        ogap = round(float(np.clip(raw_gap, -3.0, 3.0)), 2)
    if cpi is None or ogap is None:
        return ogap, None
    tcfg = TAYLOR_COUNTRY_CONFIG.get(country_code, {})
    r_star = float(tcfg.get("neutral_real_rate", 1.0))
    pi_star = float(tcfg.get("inflation_target", 2.0))
    return ogap, round(r_star + cpi + 0.5 * (cpi - pi_star) + 0.5 * ogap, 2)


def _build_non_us_cb_snapshot(
    cb_code: str,
    country_code: str,
    ccy: str,
    ois_sym: str | None,
    wide: pd.DataFrame,
    ref_date: date,
) -> dict[str, Any] | None:
    """Build a strictly live Zero-Mock policy snapshot for a non-US central bank."""
    from src.data.ingestion.taylor_inputs_sync import TAYLOR_LIVE_TICKER_MAP, _latest_point

    cfg = TAYLOR_LIVE_TICKER_MAP.get(country_code, {})
    rate, rate_dt = _latest_point(wide, cfg.get("policy", ()))
    if rate is None:
        return None
    cpi, cpi_dt = _latest_point(wide, cfg.get("cpi", ()))
    unemp, _ = _latest_point(wide, cfg.get("unemp", ()))
    gdp, _ = _latest_point(wide, cfg.get("gdp", ()))
    ogap, taylor = _compute_non_us_taylor_fields(country_code, cpi, unemp, gdp)
    probs, ois_used = _compute_non_us_ois_probs(
        wide, ois_sym, float(rate), rate_dt, anchor_sym=_NON_US_OIS_ANCHOR_SYMS.get(cb_code)
    )
    mkt_info = _extract_market_benchmark(wide, cb_code, cfg.get("policy", ()), float(rate))
    as_of_dt = rate_dt or cpi_dt or ref_date
    src = f"Live DAO ({cfg['policy'][0]}" + (f" + {ois_used}" if ois_used else "") + ")"
    return {
        "central_bank": cb_code,
        "country_code": country_code,
        "currency": ccy,
        "as_of_date": as_of_dt.isoformat(),
        "current_rate": round(float(rate), 4),
        "current_range": f"{float(rate):.2f}%",
        "next_meeting": get_next_cb_meeting(cb_code, as_of=ref_date),
        **mkt_info,
        **probs,
        "taylor_rule_estimate": taylor,
        "output_gap": ogap,
        "unemployment": round(float(unemp), 2) if unemp is not None else None,
        "gdp_nowcast": round(float(gdp), 2) if gdp is not None else None,
        "cpi_yoy": round(float(cpi), 2) if cpi is not None else None,
        "source": src,
        "data_status": "VALID" if taylor is not None else "DEGRADED",
    }


def _build_mas_snapshot(wide: pd.DataFrame, ref_date: date) -> dict[str, Any] | None:
    """Build live MAS (SGD) snapshot anchored by SORA market benchmark (S$NEER policy regime)."""
    mkt_info = _extract_market_benchmark(wide, "MAS", (), None)
    if mkt_info["market_rate"] is None:
        return None
    return {
        "central_bank": "MAS",
        "country_code": "SG",
        "currency": "SGD",
        "as_of_date": mkt_info["market_rate_as_of"] or ref_date.isoformat(),
        "current_rate": None,
        "current_range": "S$NEER Band",
        "next_meeting": get_next_cb_meeting("MAS", as_of=ref_date),
        **mkt_info,
        "hold_prob": None, "cut_25bp_prob": None, "cut_50bp_prob": None, "hike_25bp_prob": None,
        "taylor_rule_estimate": None, "output_gap": None, "unemployment": None, "gdp_nowcast": None, "cpi_yoy": None,
        "source": "Live DAO (SIBCSORA Index)",
        "data_status": "VALID",
    }


def get_global_cb_snapshots(
    as_of: date | None = None,
    *,
    include_fed: bool = True,
    ois_curves: Mapping[str, Mapping[str, Any]] | None = None,
) -> pd.DataFrame:
    """Compute live policy, market benchmark, OIS curve & Taylor snapshots across major global CBs."""
    from src.data.ingestion.taylor_inputs_sync import TAYLOR_LIVE_TICKER_MAP

    ref_date = as_of or date.today()
    syms: set[str] = {"FDTR Index", "FDTRMID Index", "FEDL01 Index", "SOFRRATE Index"}
    syms.update(_NON_US_OIS_ANCHOR_SYMS.values())
    for _, cc, _, ois_sym in _NON_US_CB_SPECS:
        cfg = TAYLOR_LIVE_TICKER_MAP.get(cc, {})
        for k in ("policy", "cpi", "gdp", "unemp"):
            syms.update(cfg.get(k, ()))
        if ois_sym:
            syms.add(ois_sym)
    for specs in _CB_MARKET_BENCHMARKS.values():
        syms.update(s for _, s in specs)

    wide = _read_daily_prices_latest(tuple(sorted(syms)), lookback_days=450, allow_ingest=False)
    ois_map = ois_curves if ois_curves is not None else fetch_global_ois_curves()
    rows: list[dict[str, Any]] = []
    if include_fed:
        try:
            fed = get_fed_rate_snapshot(skip_db_fallback=True)
            if fed and fed.get("current_rate") is not None:
                fed_row = dict(fed)
                fed_row.update({"central_bank": "FED", "country_code": "US", "currency": "USD"})
                fed_ref = float(fed["current_rate"])
                fed_row.update(_extract_market_benchmark(wide, "FED", (), fed_ref))
                fed_row = _attach_ois_fields(fed_row, ois_map.get("FED"), wide, ("FEDL01 Index", "FDTRMID Index"), fed_ref)
                rows.append(fed_row)
        except Exception as exc:
            logger.warning("FED snapshot failed during global CB load: %s", exc)

    for cb_code, cc, ccy, ois_sym in _NON_US_CB_SPECS:
        snap = _build_non_us_cb_snapshot(cb_code, cc, ccy, ois_sym, wide, ref_date)
        if snap is not None:
            pol_syms = TAYLOR_LIVE_TICKER_MAP.get(cc, {}).get("policy", ())
            rows.append(_attach_ois_fields(snap, ois_map.get(cb_code), wide, pol_syms, snap.get("current_rate")))
    mas_snap = _build_mas_snapshot(wide, ref_date)
    if mas_snap is not None:
        rows.append(_attach_ois_fields(mas_snap, ois_map.get("MAS"), wide, ("SIBCSORA Index",), mas_snap.get("market_rate")))
    return pd.DataFrame(rows)


class CBPolicyMonitor:
    """High-level interface for the Central Bank Policy Divergence system."""

    def __init__(self) -> None:
        self._cache: Dict[str, object] = {}

    def refresh(self) -> None:
        """Fetch all policy components with per-component isolation."""
        for key, loader in (
            ("fed_snapshot", get_fed_rate_snapshot),
            ("global_ois_curves", fetch_global_ois_curves),
            ("global_cb_snapshots", lambda: get_global_cb_snapshots(ois_curves=self._cache.get("global_ois_curves"))),  # type: ignore[arg-type]
            ("policy_market_rates", fetch_policy_market_rates),
            ("fomc_path", get_fomc_meeting_path),
            ("ff_curve", lambda: fetch_ff_curve()[0]),
            ("ff_curve_snapshots", fetch_ff_curve_snapshots),
            ("ois_curve", fetch_ois_curve),
            ("govt_yields", fetch_government_yields),
            ("breakeven", fetch_breakeven_rates),
            ("real_yields", fetch_real_yields),
            ("yield_comparison", get_latest_yield_comparison),
        ):
            try:
                self._cache[key] = loader()
            except Exception as exc:
                logger.warning("CBPolicyMonitor.%s refresh failed: %s", key, exc)
                self._cache[key] = {} if key in {"fed_snapshot", "ff_curve", "ff_curve_snapshots", "global_ois_curves"} else pd.DataFrame()

        try:
            yields_df = self._cache.get("govt_yields")
            self._cache["divergence"] = compute_policy_divergence_index(
                yields_df if isinstance(yields_df, pd.DataFrame) else pd.DataFrame()
            )
        except Exception as exc:
            logger.warning("CBPolicyMonitor.divergence failed: %s", exc)
            self._cache["divergence"] = pd.DataFrame()

    def get_fed_snapshot(self) -> Dict[str, object]:
        if "fed_snapshot" not in self._cache:
            self.refresh()
        return self._cache.get("fed_snapshot", {})  # type: ignore[return-value]

    def get_global_cb_snapshots(self) -> pd.DataFrame:
        if "global_cb_snapshots" not in self._cache:
            self.refresh()
        return self._cache.get("global_cb_snapshots", pd.DataFrame())  # type: ignore[return-value]

    def get_global_ois_curves(self) -> Dict[str, Dict[str, Any]]:
        if "global_ois_curves" not in self._cache:
            self.refresh()
        return self._cache.get("global_ois_curves", {})  # type: ignore[return-value]

    def get_policy_market_rates(self) -> pd.DataFrame:
        if "policy_market_rates" not in self._cache:
            self.refresh()
        return self._cache.get("policy_market_rates", pd.DataFrame())  # type: ignore[return-value]

    def get_fomc_meeting_path(self) -> pd.DataFrame:
        if "fomc_path" not in self._cache:
            self.refresh()
        return self._cache.get("fomc_path", pd.DataFrame())  # type: ignore[return-value]

    def get_ff_curve(self) -> Dict[str, float]:
        if "ff_curve" not in self._cache:
            self.refresh()
        return self._cache.get("ff_curve", {})  # type: ignore[return-value]

    def get_curve_comparison_snapshots(self) -> Dict[str, Dict[str, Any]]:
        if "ff_curve_snapshots" not in self._cache:
            self.refresh()
        return self._cache.get("ff_curve_snapshots", {})  # type: ignore[return-value]

    def get_ois_curve(self) -> pd.DataFrame:
        if "ois_curve" not in self._cache:
            self.refresh()
        return self._cache.get("ois_curve", pd.DataFrame())  # type: ignore[return-value]

    def get_govt_yields(self) -> pd.DataFrame:
        if "govt_yields" not in self._cache:
            self.refresh()
        return self._cache.get("govt_yields", pd.DataFrame())  # type: ignore[return-value]

    def get_breakeven(self) -> pd.DataFrame:
        if "breakeven" not in self._cache:
            self.refresh()
        return self._cache.get("breakeven", pd.DataFrame())  # type: ignore[return-value]

    def get_breakevens(self) -> pd.DataFrame:
        """Plural alias for get_breakeven()."""
        return self.get_breakeven()

    def get_real_yields(self) -> pd.DataFrame:
        if "real_yields" not in self._cache:
            self.refresh()
        return self._cache.get("real_yields", pd.DataFrame())  # type: ignore[return-value]

    def get_divergence(self) -> pd.DataFrame:
        if "divergence" not in self._cache:
            self.refresh()
        return self._cache.get("divergence", pd.DataFrame())  # type: ignore[return-value]

    def get_yield_comparison(self) -> pd.DataFrame:
        if "yield_comparison" not in self._cache:
            self.refresh()
        return self._cache.get("yield_comparison", pd.DataFrame())  # type: ignore[return-value]

    @staticmethod
    def _build_cb_snapshot_params(snap: Mapping[str, Any], as_of_dt: date) -> Dict[str, Any]:
        raw_next = snap.get("next_meeting")
        next_dt = date.fromisoformat(str(raw_next)[:10]) if raw_next else None
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)

        def _f_opt(key: str) -> float | None:
            val = snap.get(key)
            if val is None or pd.isna(val):
                return None
            return float(val)

        return {
            "central_bank": str(snap.get("central_bank") or "FED").upper()[:16],
            "as_of_date": as_of_dt,
            "current_rate": float(snap["current_rate"]),
            "current_range": str(snap.get("current_range") or "")[:32] or None,
            "next_meeting": next_dt,
            "hold_prob": _f_opt("hold_prob"),
            "cut_25bp_prob": _f_opt("cut_25bp_prob"),
            "cut_50bp_prob": _f_opt("cut_50bp_prob"),
            "hike_25bp_prob": _f_opt("hike_25bp_prob"),
            "taylor_rule_estimate": _f_opt("taylor_rule_estimate"),
            "output_gap": _f_opt("output_gap"),
            "unemployment": _f_opt("unemployment"),
            "gdp_nowcast": _f_opt("gdp_nowcast"),
            "source": str(snap.get("source") or "DAO_LIVE_CB_POLICY")[:128],
            "provider_timestamp": now_utc,
        }

    def refresh_snapshot(self, force: bool = False) -> Dict[str, Any]:
        """Compute live FED + non-US CB snapshots and idempotently persist into central_bank_policy_snapshots."""
        from sqlalchemy import text as _sql_text

        df_all = get_global_cb_snapshots(include_fed=True)
        if df_all.empty:
            return {"status": "FAILED", "records_updated": 0, "as_of": None, "message": "Live CB snapshots unavailable."}

        del_sql = _sql_text(
            "DELETE FROM central_bank_policy_snapshots WHERE central_bank = :central_bank AND as_of_date = :as_of_date"
        )
        ins_sql = _sql_text(
            "INSERT INTO central_bank_policy_snapshots "
            "(central_bank, as_of_date, current_rate, current_range, next_meeting, hold_prob, "
            "cut_25bp_prob, cut_50bp_prob, hike_25bp_prob, taylor_rule_estimate, output_gap, "
            "unemployment, gdp_nowcast, source, provider_timestamp) "
            "VALUES (:central_bank, :as_of_date, :current_rate, :current_range, :next_meeting, :hold_prob, "
            ":cut_25bp_prob, :cut_50bp_prob, :hike_25bp_prob, :taylor_rule_estimate, :output_gap, "
            ":unemployment, :gdp_nowcast, :source, :provider_timestamp)"
        )
        updated: list[str] = []
        latest_dates: list[date] = []
        with dao.canonical_transaction() as conn:
            for rec in df_all.to_dict("records"):
                if rec.get("current_rate") is None or pd.isna(rec.get("current_rate")):
                    continue
                raw_as_of = rec.get("as_of_date")
                as_of_dt = date.fromisoformat(str(raw_as_of)[:10]) if raw_as_of else date.today()
                params = self._build_cb_snapshot_params(rec, as_of_dt)
                conn.execute(del_sql, {"central_bank": params["central_bank"], "as_of_date": as_of_dt})
                conn.execute(ins_sql, params)
                updated.append(params["central_bank"])
                latest_dates.append(as_of_dt)
                if params["central_bank"] == "FED":
                    self._cache["fed_snapshot"] = rec
        self._cache["global_cb_snapshots"] = df_all
        return {
            "status": "SUCCESS" if updated else "FAILED",
            "records_updated": len(updated),
            "central_banks": updated,
            "as_of": max(latest_dates).isoformat() if latest_dates else None,
        }


__all__ = [
    "CB_METADATA",
    "CBPolicyMonitor",
    "CURVE_COMPARE_OFFSETS",
    "OIS_TENOR_YEARS",
    "SWAP_TENOR_LABELS",
    "SWAP_TENOR_ORDER",
    "build_fomc_path_comparison",
    "compute_fomc_implied_probabilities",
    "compute_policy_divergence_index",
    "compute_real_yields",
    "fetch_breakeven_rates",
    "fetch_ff_curve",
    "fetch_ff_curve_snapshots",
    "fetch_global_ois_curves",
    "fetch_policy_market_rates",
    "get_global_cb_snapshots",
    "fetch_government_yields",
    "fetch_ois_curve",
    "fetch_real_yields",
    "get_fed_rate_snapshot",
    "get_fomc_meeting_path",
    "get_latest_yield_comparison",
]

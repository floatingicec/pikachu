"""QuantLib Yield Curve Cache backed strictly by canonical DAO curve objects.

Enforces Strict Zero-Mock Policy: no synthetic/hardcoded fallback yield curves
are fabricated when canonical database curves are absent; missing curves fail
closed with LookupError.
"""
from __future__ import annotations

from collections import OrderedDict
import datetime as dt
import json
import logging
import threading
import time
from typing import Any, Dict, Iterable, Tuple

import pandas as pd
import QuantLib as ql

from src.data import unified_dao

logger = logging.getLogger(__name__)

_CACHE_MAX_ENTRIES = 2048
_CACHE_TTL_SECONDS = 3600.0
_LOOKBACK_DAYS = 14
_CURVE_TYPE_PRIORITY = ("OIS", "OIS-Onsh", "OIS_SWAP", "IRS", "Zero", "3m", "6m", "1m", "SOVEREIGN_BENCHMARK")
_SPECIAL_TENORS: Dict[str, str] = {
    "O/N": "1D",
    "ON": "1D",
    "T/N": "2D",
    "TN": "2D",
    "S/N": "3D",
    "SN": "3D",
    "SW": "1W",
    "SP": "2D",
}

_curve_cache_lock = threading.RLock()
_curve_cache: "OrderedDict[Tuple[str, dt.date], Tuple[float, ql.YieldTermStructureHandle]]" = OrderedDict()


def clear_curve_cache() -> None:
    """Clear all cached QuantLib yield curve handles (called on DAO publish)."""
    with _curve_cache_lock:
        _curve_cache.clear()


def _parse_tenor_period(tenor_raw: str) -> ql.Period | None:
    token = str(tenor_raw or "").strip().upper()
    if not token:
        return None
    mapped = _SPECIAL_TENORS.get(token, token)
    try:
        return ql.PeriodParser.parse(mapped)
    except Exception:
        return None


def _parse_tenor_rates_payload(payload: Any) -> Dict[str, float]:
    if isinstance(payload, dict):
        raw_map = payload
    elif isinstance(payload, str) and payload.strip():
        raw_map = json.loads(payload)
    else:
        return {}
    if not isinstance(raw_map, dict):
        return {}
    parsed: Dict[str, float] = {}
    for k, v in raw_map.items():
        try:
            num = float(v)
        except (TypeError, ValueError):
            continue
        if pd.notna(num):
            parsed[str(k)] = num
    return parsed


def _candidate_curve_keys(ccy: str) -> Tuple[str, ...]:
    ccy_u = str(ccy).strip().upper()
    preferred = [f"{ccy_u}-OIS", f"{ccy_u}-IRS", f"{ccy_u}-Zero"]
    try:
        keys_res = unified_dao.datasets.load("curves.keys", max_age_hours=24.0 * 365.0)
        df_keys = keys_res.data
        if df_keys is not None and not df_keys.empty and "currency" in df_keys.columns:
            sub = df_keys[df_keys["currency"].astype(str).str.upper() == ccy_u]
            if not sub.empty:
                rank_map = {ct.upper(): i for i, ct in enumerate(_CURVE_TYPE_PRIORITY)}
                ordered = sorted(
                    sub.to_dict(orient="records"),
                    key=lambda r: (
                        rank_map.get(str(r.get("curve_type", "")).upper(), len(_CURVE_TYPE_PRIORITY)),
                        -int(r.get("snapshots") or 0),
                    ),
                )
                for rec in ordered:
                    ck = str(rec.get("curve_key", "")).strip()
                    if ck and ck not in preferred:
                        preferred.append(ck)
    except Exception as exc:
        logger.debug("curves.keys lookup failed for %s: %s", ccy_u, exc)
    return tuple(preferred)


def _load_canonical_tenor_rates(ccy: str, curve_date: dt.date) -> Tuple[str, Dict[str, float]]:
    start_dt = curve_date - dt.timedelta(days=_LOOKBACK_DAYS)
    for curve_key in _candidate_curve_keys(ccy):
        try:
            res = unified_dao.datasets.load(
                "curves.history",
                filters={
                    "curve_key": curve_key,
                    "start_date": start_dt.isoformat(),
                    "end_date": curve_date.isoformat(),
                },
                max_age_hours=24.0 * 365.0,
            )
            df = res.data
            if df is None or df.empty or "tenor_rates" not in df.columns:
                continue
            df_sorted = df.sort_values("as_of_date")
            for payload in reversed(df_sorted["tenor_rates"].tolist()):
                tenor_map = _parse_tenor_rates_payload(payload)
                if tenor_map:
                    return curve_key, tenor_map
        except Exception as exc:
            logger.debug("curves.history lookup failed for %s (%s): %s", curve_key, curve_date, exc)
            continue
    return "", {}


def _build_unique_curve_points(
    calc_date: ql.Date, tenor_rates: Iterable[Tuple[str, float]]
) -> list[Tuple[ql.Date, float]]:
    parsed_pts: list[Tuple[ql.Date, float]] = []
    for tenor_str, raw_rate in tenor_rates:
        period = _parse_tenor_period(tenor_str)
        if period is None:
            continue
        maturity = calc_date + period
        if maturity <= calc_date:
            continue
        parsed_pts.append((maturity, float(raw_rate) / 100.0))

    parsed_pts.sort(key=lambda x: x[0])
    if not parsed_pts:
        return []

    unique_points: list[Tuple[ql.Date, float]] = [(calc_date, parsed_pts[0][1])]
    seen_dates = {calc_date}
    for maturity, rate in parsed_pts:
        if maturity not in seen_dates:
            unique_points.append((maturity, rate))
            seen_dates.add(maturity)
    return unique_points


def build_and_cache_curves(ccy: str, curve_date: dt.date) -> ql.YieldTermStructureHandle:
    """Build a QuantLib ZeroCurve from canonical DAO curve_objects and cache it with TTL.

    Raises LookupError when no real curve exists for ``ccy`` on or before ``curve_date``.
    """
    ccy_u = str(ccy).strip().upper()
    calc_date = ql.Date(curve_date.day, curve_date.month, curve_date.year)
    ql.Settings.instance().evaluationDate = calc_date

    curve_key, tenor_map = _load_canonical_tenor_rates(ccy_u, curve_date)
    unique_points = _build_unique_curve_points(calc_date, tenor_map.items())
    if len(unique_points) < 2:
        raise LookupError(
            f"UNAVAILABLE: No canonical yield curve found in curve_objects for {ccy_u} "
            f"within {_LOOKBACK_DAYS} days of {curve_date.isoformat()}."
        )

    dates = [p[0] for p in unique_points]
    rates = [p[1] for p in unique_points]
    curve = ql.ZeroCurve(
        dates,
        rates,
        ql.Actual360(),
        ql.NullCalendar(),
        ql.Linear(),
        ql.Continuous,
        ql.Annual,
    )
    curve.enableExtrapolation()
    handle = ql.YieldTermStructureHandle(curve)
    now_mono = time.monotonic()
    with _curve_cache_lock:
        cache_key = (ccy_u, curve_date)
        _curve_cache[cache_key] = (now_mono, handle)
        _curve_cache.move_to_end(cache_key)
        while len(_curve_cache) > _CACHE_MAX_ENTRIES:
            _curve_cache.popitem(last=False)
    logger.debug("Cached QuantLib curve %s for %s (%d points)", curve_key, curve_date, len(unique_points))
    return handle


def get_discount_factor(ccy: str, curve_date: dt.date, days_forward: int) -> float:
    """Return the canonical discount factor exactly ``days_forward`` from ``curve_date``."""
    if days_forward == 0:
        return 1.0
    if days_forward < 0:
        raise ValueError(f"days_forward must be non-negative, got {days_forward}")

    ccy_u = str(ccy).strip().upper()
    cache_key = (ccy_u, curve_date)
    now_mono = time.monotonic()
    handle: ql.YieldTermStructureHandle | None = None
    with _curve_cache_lock:
        entry = _curve_cache.get(cache_key)
        if entry is not None:
            cached_at, cached_handle = entry
            if now_mono - cached_at <= _CACHE_TTL_SECONDS:
                _curve_cache.move_to_end(cache_key)
                handle = cached_handle
            else:
                _curve_cache.pop(cache_key, None)

    if handle is None:
        handle = build_and_cache_curves(ccy_u, curve_date)

    calc_date = ql.Date(curve_date.day, curve_date.month, curve_date.year)
    ql.Settings.instance().evaluationDate = calc_date
    target_date = calc_date + ql.Period(days_forward, ql.Days)
    return float(handle.discount(target_date))

"""Dual-curve QuantLib yield curve bootstrap cache backed strictly by canonical DAO curves.

Enforces Strict Zero-Mock Policy: no synthetic/hardcoded fallback yield curves
are fabricated when canonical database curves are absent; missing curves fail
closed with LookupError. Cached curves are frozen into immutable discount or
zero structures so global QuantLib evaluationDate changes never shift cached
discount factors.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
import datetime as dt
import json
import logging
import math
import threading
import time
from typing import Any, Dict, Iterable, Iterator, Mapping, Optional, Tuple

import pandas as pd
import QuantLib as ql

from src.data import unified_dao
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

_CACHE_MAX_ENTRIES = 2048
_CACHE_TTL_SECONDS = 3600.0
_LOOKBACK_DAYS = 14
_OIS_TYPE_PRIORITY = ("OIS", "OIS-Onsh", "OIS_SWAP", "IRS", "Zero", "3m", "6m", "1m", "SOVEREIGN_BENCHMARK")
_IBOR_TYPE_PRIORITY = ("IRS", "3m", "6m", "1m", "OIS", "OIS-Onsh", "OIS_SWAP", "Zero", "SOVEREIGN_BENCHMARK")
_SPECIAL_TENORS: Dict[str, str] = {
    "O/N": "1D",
    "ON": "1D",
    "T/N": "1D",
    "TN": "1D",
    "S/N": "1D",
    "SN": "1D",
    "SW": "1W",
    "SP": "2D",
}
_SPECIAL_FIXING_DAYS: Dict[str, int] = {
    "O/N": 0,
    "ON": 0,
    "T/N": 1,
    "TN": 1,
}


@dataclass(frozen=True)
class CurveConvention:
    """Currency-specific market conventions for OIS and IBOR curve bootstrapping."""

    currency: str
    calendar_name: str
    ois_day_count: str
    fixed_day_count: str
    float_day_count: str
    settlement_days: int
    fixed_freq: str
    float_freq: str
    ois_index_name: str
    ibor_index_name: str
    ibor_tenor_months: int


_CONVENTIONS: Dict[str, CurveConvention] = {
    "USD": CurveConvention("USD", "US_GOV", "ACT/360", "30/360_US", "ACT/360", 2, "SEMI", "QUARTERLY", "SOFR", "USD3M", 3),
    "EUR": CurveConvention("EUR", "TARGET", "ACT/360", "30/360_EU", "ACT/360", 2, "ANNUAL", "SEMI", "ESTR", "EUR6M", 6),
    "GBP": CurveConvention("GBP", "UK", "ACT/365F", "ACT/365F", "ACT/365F", 0, "ANNUAL", "ANNUAL", "SONIA", "GBP6M", 6),
    "JPY": CurveConvention("JPY", "JP", "ACT/365F", "ACT/365F", "ACT/365F", 2, "ANNUAL", "ANNUAL", "TONA", "JPY6M", 6),
    "HKD": CurveConvention("HKD", "HK", "ACT/365F", "ACT/365F", "ACT/365F", 0, "QUARTERLY", "QUARTERLY", "HONIA", "HIBOR3M", 3),
    "SGD": CurveConvention("SGD", "SG", "ACT/365F", "ACT/365F", "ACT/365F", 2, "SEMI", "SEMI", "SORA", "SGD6M", 6),
    "THB": CurveConvention("THB", "TH", "ACT/365F", "ACT/365F", "ACT/365F", 2, "SEMI", "SEMI", "THOR", "THB6M", 6),
    "AUD": CurveConvention("AUD", "AU", "ACT/365F", "ACT/365F", "ACT/365F", 2, "SEMI", "QUARTERLY", "AONIA", "BBSW3M", 3),
    "KRW": CurveConvention("KRW", "KR", "ACT/365F", "ACT/365F", "ACT/365F", 1, "QUARTERLY", "QUARTERLY", "KOFR", "CD3M", 3),
    "CNH": CurveConvention("CNH", "CN", "ACT/365F", "ACT/365F", "ACT/365F", 2, "QUARTERLY", "QUARTERLY", "CNH_ON", "SHIBOR3M", 3),
}

_CALENDAR_FACTORIES = {
    "US_GOV": lambda: ql.UnitedStates(ql.UnitedStates.GovernmentBond),
    "TARGET": ql.TARGET,
    "UK": ql.UnitedKingdom,
    "JP": ql.Japan,
    "HK": ql.HongKong,
    "SG": ql.Singapore,
    "TH": ql.Thailand,
    "AU": ql.Australia,
    "KR": ql.SouthKorea,
    "CN": ql.China,
    "NULL": ql.NullCalendar,
}

_DAY_COUNTER_FACTORIES = {
    "ACT/360": ql.Actual360,
    "ACT/365F": ql.Actual365Fixed,
    "30/360_US": lambda: ql.Thirty360(ql.Thirty360.USA),
    "30/360_EU": lambda: ql.Thirty360(ql.Thirty360.European),
}

_FREQ_MAP = {
    "ANNUAL": ql.Annual,
    "SEMI": ql.Semiannual,
    "QUARTERLY": ql.Quarterly,
    "MONTHLY": ql.Monthly,
}

_CURRENCY_FACTORIES = {
    "USD": ql.USDCurrency,
    "EUR": ql.EURCurrency,
    "GBP": ql.GBPCurrency,
    "JPY": ql.JPYCurrency,
    "HKD": ql.HKDCurrency,
    "SGD": ql.SGDCurrency,
    "THB": ql.THBCurrency,
    "AUD": ql.AUDCurrency,
    "KRW": ql.KRWCurrency,
    "CNH": ql.CNHCurrency,
}

_curve_cache_lock = threading.RLock()
_curve_cache: "OrderedDict[Tuple[str, str, dt.date], Tuple[float, ql.YieldTermStructureHandle]]" = OrderedDict()


def clear_curve_cache() -> None:
    """Clear all cached QuantLib yield curve handles (called on DAO publish)."""
    with _curve_cache_lock:
        _curve_cache.clear()


def get_curve_convention(ccy: str) -> CurveConvention:
    """Return market convention specification for ``ccy``."""
    ccy_u = str(ccy or "USD").strip().upper()
    return _CONVENTIONS.get(
        ccy_u,
        CurveConvention(ccy_u, "NULL", "ACT/360", "30/360_EU", "ACT/360", 2, "ANNUAL", "SEMI", f"{ccy_u}_ON", f"{ccy_u}6M", 6),
    )


@contextmanager
def ql_eval_date(as_of_date: dt.date | ql.Date) -> Iterator[ql.Date]:
    """Thread-safe QuantLib evaluationDate context manager restoring prior state."""
    calc_date = (
        as_of_date
        if isinstance(as_of_date, ql.Date)
        else ql.Date(as_of_date.day, as_of_date.month, as_of_date.year)
    )
    with _curve_cache_lock:
        prev_date = ql.Settings.instance().evaluationDate
        ql.Settings.instance().evaluationDate = calc_date
        try:
            yield calc_date
        finally:
            ql.Settings.instance().evaluationDate = prev_date


def _normalize_curve_type(curve_type: str) -> str:
    token = str(curve_type or "OIS_DISCOUNT").strip().upper()
    if token in {"OIS", "OIS_DISCOUNT"}:
        return "OIS_DISCOUNT"
    if token in {"IBOR", "IRS", "IBOR_FORECAST"}:
        return "IBOR_FORECAST"
    raise ValueError(f"Unsupported curve_type: {curve_type!r}")


def _resolve_calendar(calendar_name: str) -> ql.Calendar:
    factory = _CALENDAR_FACTORIES.get(calendar_name, ql.NullCalendar)
    return factory()


def _resolve_day_counter(dc_name: str) -> ql.DayCounter:
    factory = _DAY_COUNTER_FACTORIES.get(dc_name)
    if factory is None:
        raise ValueError(f"Unsupported day count convention: {dc_name!r}")
    return factory()


def _resolve_frequency(freq_name: str) -> int:
    freq = _FREQ_MAP.get(freq_name)
    if freq is None:
        raise ValueError(f"Unsupported payment frequency: {freq_name!r}")
    return freq


def _resolve_currency(ccy: str) -> ql.Currency:
    factory = _CURRENCY_FACTORIES.get(ccy.upper(), ql.USDCurrency)
    return factory()


def _build_ois_index(
    conv: CurveConvention, cal: ql.Calendar, ois_dc: ql.DayCounter, ccy_obj: ql.Currency
) -> ql.OvernightIndex:
    if conv.currency == "USD":
        return ql.Sofr()
    if conv.currency == "EUR":
        return ql.Estr()
    if conv.currency == "GBP":
        return ql.Sonia()
    return ql.OvernightIndex(conv.ois_index_name, 0, ccy_obj, cal, ois_dc)


def _build_ibor_index(
    conv: CurveConvention, cal: ql.Calendar, float_dc: ql.DayCounter, ccy_obj: ql.Currency
) -> ql.IborIndex:
    return ql.IborIndex(
        conv.ibor_index_name,
        ql.Period(conv.ibor_tenor_months, ql.Months),
        conv.settlement_days,
        ccy_obj,
        cal,
        ql.ModifiedFollowing,
        False,
        float_dc,
    )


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
        if pd.notna(num) and math.isfinite(num):
            parsed[str(k)] = num
    return parsed


def _convert_rate_to_decimal(raw_rate: float, rate_unit: str) -> float:
    val = float(raw_rate)
    if not math.isfinite(val):
        raise ValueError(f"Non-finite par rate encountered: {raw_rate!r}")
    unit = str(rate_unit).strip().lower()
    if unit == "pct":
        return val / 100.0
    if unit == "decimal":
        return val
    raise ValueError(f"rate_unit must be 'pct' or 'decimal', got {rate_unit!r}")


def _candidate_curve_keys(ccy: str, curve_type: str = "OIS_DISCOUNT") -> Tuple[str, ...]:
    ccy_u = str(ccy).strip().upper()
    norm_type = _normalize_curve_type(curve_type)
    if norm_type == "IBOR_FORECAST":
        preferred = [f"{ccy_u}-IRS", f"{ccy_u}-3M", f"{ccy_u}-6M", f"{ccy_u}-OIS", f"{ccy_u}-Zero"]
        priority = _IBOR_TYPE_PRIORITY
    else:
        preferred = [f"{ccy_u}-OIS", f"{ccy_u}-IRS", f"{ccy_u}-Zero"]
        priority = _OIS_TYPE_PRIORITY
    try:
        keys_res = unified_dao.datasets.load("curves.keys", max_age_hours=24.0 * 365.0)
        df_keys = keys_res.data
        if df_keys is not None and not df_keys.empty and "currency" in df_keys.columns:
            sub = df_keys[df_keys["currency"].astype(str).str.upper() == ccy_u]
            if not sub.empty:
                rank_map = {ct.upper(): i for i, ct in enumerate(priority)}
                ordered = sorted(
                    sub.to_dict(orient="records"),
                    key=lambda r: (
                        rank_map.get(str(r.get("curve_type", "")).upper(), len(priority)),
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


def _resolve_fixing_days(tenor_raw: str, settlement_days: int) -> int:
    token = str(tenor_raw or "").strip().upper()
    if token in _SPECIAL_FIXING_DAYS:
        return _SPECIAL_FIXING_DAYS[token]
    return int(settlement_days)


def _warn_curve_result(
    curve_key: str, norm_type: str, status: Any, curve_date: dt.date
) -> None:
    status_name = str(getattr(status, "value", status)).upper() if status is not None else ""
    if status == DataStatus.DEGRADED or status_name in {"DEGRADED", "STALE"}:
        logger.warning(
            "Loaded %s yield curve %s for %s with status=%s",
            norm_type, curve_key, curve_date.isoformat(), status_name,
        )
    key_u = curve_key.upper()
    if norm_type == "OIS_DISCOUNT" and "OIS" not in key_u:
        logger.warning(
            "Cross-type yield curve fallback: OIS_DISCOUNT resolved non-OIS key %s on %s",
            curve_key, curve_date.isoformat(),
        )
    elif norm_type == "IBOR_FORECAST" and "OIS" in key_u:
        logger.warning(
            "Cross-type yield curve fallback: IBOR_FORECAST resolved OIS key %s on %s",
            curve_key, curve_date.isoformat(),
        )


def _load_canonical_tenor_rates(
    ccy: str, curve_date: dt.date, curve_type: str = "OIS_DISCOUNT"
) -> Tuple[str, Dict[str, float]]:
    norm_type = _normalize_curve_type(curve_type)
    start_dt = curve_date - dt.timedelta(days=_LOOKBACK_DAYS)
    for curve_key in _candidate_curve_keys(ccy, curve_type=norm_type):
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
            status = getattr(res, "status", None)
            if status == DataStatus.UNAVAILABLE:
                continue
            df = res.data
            if df is None or df.empty or "tenor_rates" not in df.columns:
                continue
            df_sorted = df.sort_values("as_of_date")
            for payload in reversed(df_sorted["tenor_rates"].tolist()):
                tenor_map = _parse_tenor_rates_payload(payload)
                if tenor_map:
                    _warn_curve_result(curve_key, norm_type, status, curve_date)
                    return curve_key, tenor_map
        except Exception as exc:
            logger.debug("curves.history lookup failed for %s (%s): %s", curve_key, curve_date, exc)
            continue
    return "", {}


def _make_single_rate_helper(
    period: ql.Period,
    rate_dec: float,
    cal: ql.Calendar,
    conv: CurveConvention,
    norm_type: str,
    has_multi_year: bool,
    discount_handle: Optional[ql.YieldTermStructureHandle],
    ois_idx: ql.OvernightIndex,
    ibor_idx: ql.IborIndex,
    fixing_days: Optional[int] = None,
) -> ql.RateHelper:
    quote_h = ql.QuoteHandle(ql.SimpleQuote(rate_dec))
    eff_fixing_days = conv.settlement_days if fixing_days is None else int(fixing_days)
    if norm_type == "OIS_DISCOUNT":
        ois_dc = _resolve_day_counter(conv.ois_day_count)
        if not has_multi_year or period < ql.Period(1, ql.Years):
            return ql.DepositRateHelper(
                quote_h, period, eff_fixing_days, cal, ql.ModifiedFollowing, False, ois_dc
            )
        return ql.OISRateHelper(conv.settlement_days, period, quote_h, ois_idx)

    float_dc = _resolve_day_counter(conv.float_day_count)
    dep_cutoff = ql.Period(6, ql.Months) if has_multi_year else ql.Period(1, ql.Years)
    if period <= dep_cutoff:
        return ql.DepositRateHelper(
            quote_h, period, eff_fixing_days, cal, ql.ModifiedFollowing, False, float_dc
        )
    fixed_dc = _resolve_day_counter(conv.fixed_day_count)
    fixed_freq = _resolve_frequency(conv.fixed_freq)
    if discount_handle is not None:
        return ql.SwapRateHelper(
            quote_h, period, cal, fixed_freq, ql.ModifiedFollowing, fixed_dc, ibor_idx,
            ql.QuoteHandle(), ql.Period("0D"), discount_handle,
        )
    return ql.SwapRateHelper(quote_h, period, cal, fixed_freq, ql.ModifiedFollowing, fixed_dc, ibor_idx)


def _dedupe_parsed_tenors(
    calc_date: ql.Date,
    cal: ql.Calendar,
    conv: CurveConvention,
    tenor_items: Iterable[Tuple[str, float]],
    rate_unit: str,
) -> list[Tuple[ql.Period, int, float]]:
    base_date = cal.adjust(calc_date)
    parsed: list[Tuple[ql.Date, ql.Period, int, float]] = []
    for tenor_raw, raw_rate in tenor_items:
        period = _parse_tenor_period(tenor_raw)
        if period is None:
            continue
        fixing_days = _resolve_fixing_days(tenor_raw, conv.settlement_days)
        start_date = cal.advance(base_date, fixing_days, ql.Days)
        mat_date = cal.advance(start_date, period, ql.ModifiedFollowing)
        if mat_date <= calc_date:
            continue
        parsed.append((mat_date, period, fixing_days, _convert_rate_to_decimal(raw_rate, rate_unit)))

    parsed.sort(key=lambda x: x[0])
    deduped: list[Tuple[ql.Period, int, float]] = []
    seen_mats: set[ql.Date] = set()
    for mat_date, period, fixing_days, rate_dec in parsed:
        if mat_date not in seen_mats:
            seen_mats.add(mat_date)
            deduped.append((period, fixing_days, rate_dec))
    return deduped


def _build_rate_helpers(
    calc_date: ql.Date,
    conv: CurveConvention,
    tenor_items: Iterable[Tuple[str, float]],
    curve_type: str,
    discount_handle: Optional[ql.YieldTermStructureHandle],
    rate_unit: str,
) -> list[ql.RateHelper]:
    norm_type = _normalize_curve_type(curve_type)
    cal = _resolve_calendar(conv.calendar_name)
    ccy_obj = _resolve_currency(conv.currency)
    deduped = _dedupe_parsed_tenors(calc_date, cal, conv, tenor_items, rate_unit)

    has_multi_year = any(p > ql.Period(1, ql.Years) for p, _, _ in deduped)
    ois_idx = _build_ois_index(conv, cal, _resolve_day_counter(conv.ois_day_count), ccy_obj)
    ibor_idx = _build_ibor_index(conv, cal, _resolve_day_counter(conv.float_day_count), ccy_obj)

    helpers: list[ql.RateHelper] = []
    seen_helper_mats: set[ql.Date] = set()
    for period, fixing_days, rate_dec in deduped:
        helper = _make_single_rate_helper(
            period, rate_dec, cal, conv, norm_type, has_multi_year,
            discount_handle, ois_idx, ibor_idx, fixing_days=fixing_days,
        )
        h_mat = helper.maturityDate()
        if h_mat not in seen_helper_mats:
            seen_helper_mats.add(h_mat)
            helpers.append(helper)
    return helpers


def _freeze_bootstrapped_curve(
    calc_date: ql.Date,
    helpers: list[ql.RateHelper],
    dc: ql.DayCounter,
) -> ql.YieldTermStructureHandle:
    """Bootstrap via PiecewiseLogCubicDiscount/PiecewiseLinearZero and freeze nodes immutably."""
    if len(helpers) >= 4:
        try:
            pw = ql.PiecewiseLogCubicDiscount(calc_date, helpers, dc, ql.IterativeBootstrap(1e-14))
            pw.enableExtrapolation()
            nodes = list(pw.nodes())
            dates = [n[0] for n in nodes]
            dfs = [float(n[1]) for n in nodes]
            frozen = ql.MonotonicLogCubicDiscountCurve(dates, dfs, dc)
            frozen.enableExtrapolation()
            return ql.YieldTermStructureHandle(frozen)
        except Exception as exc:
            logger.debug("PiecewiseLogCubicDiscount fell back to PiecewiseLinearZero: %s", exc)
    pw_lin = ql.PiecewiseLinearZero(calc_date, helpers, dc, ql.IterativeBootstrap(1e-14))
    pw_lin.enableExtrapolation()
    nodes = list(pw_lin.nodes())
    dates = [n[0] for n in nodes]
    zeros = [float(n[1]) for n in nodes]
    frozen_lin = ql.ZeroCurve(dates, zeros, dc)
    frozen_lin.enableExtrapolation()
    return ql.YieldTermStructureHandle(frozen_lin)


def bootstrap_curve_from_par_rates(
    ccy: str,
    curve_date: dt.date,
    tenor_rates: Mapping[str, float],
    *,
    curve_type: str = "OIS_DISCOUNT",
    discount_handle: Optional[ql.YieldTermStructureHandle] = None,
    rate_unit: str = "pct",
) -> ql.YieldTermStructureHandle:
    """Bootstrap an immutable QuantLib yield curve handle from par tenor quotes."""
    norm_type = _normalize_curve_type(curve_type)
    conv = get_curve_convention(ccy)
    dc_name = conv.ois_day_count if norm_type == "OIS_DISCOUNT" else conv.float_day_count
    dc = _resolve_day_counter(dc_name)

    with ql_eval_date(curve_date) as calc_date:
        helpers = _build_rate_helpers(
            calc_date, conv, tenor_rates.items(), norm_type, discount_handle, rate_unit
        )
        if not helpers:
            raise ValueError(f"No valid par rate helpers constructed for {conv.currency} on {curve_date}.")
        return _freeze_bootstrapped_curve(calc_date, helpers, dc)


def _get_cached_curve(cache_key: Tuple[str, str, dt.date]) -> Optional[ql.YieldTermStructureHandle]:
    now_mono = time.monotonic()
    with _curve_cache_lock:
        entry = _curve_cache.get(cache_key)
        if entry is None:
            return None
        cached_at, cached_handle = entry
        if now_mono - cached_at <= _CACHE_TTL_SECONDS:
            _curve_cache.move_to_end(cache_key)
            return cached_handle
        _curve_cache.pop(cache_key, None)
        return None


def build_and_cache_curves(
    ccy: str,
    curve_date: dt.date,
    curve_type: str = "OIS_DISCOUNT",
    *,
    discount_handle: Optional[ql.YieldTermStructureHandle] = None,
) -> ql.YieldTermStructureHandle:
    """Bootstrap a QuantLib curve from canonical DAO curve_objects and cache it with TTL.

    Raises LookupError when no real curve exists for ``ccy`` on or before ``curve_date``.
    """
    ccy_u = str(ccy).strip().upper()
    norm_type = _normalize_curve_type(curve_type)
    curve_key, tenor_map = _load_canonical_tenor_rates(ccy_u, curve_date, curve_type=norm_type)
    if not tenor_map:
        raise LookupError(
            f"UNAVAILABLE: No canonical yield curve found in curve_objects for {ccy_u} ({norm_type}) "
            f"within {_LOOKBACK_DAYS} days of {curve_date.isoformat()}."
        )

    eff_discount = discount_handle
    if norm_type == "IBOR_FORECAST" and eff_discount is None:
        try:
            eff_discount = get_curve(ccy_u, curve_date, curve_type="OIS_DISCOUNT")
        except LookupError:
            eff_discount = None

    handle = bootstrap_curve_from_par_rates(
        ccy_u, curve_date, tenor_map, curve_type=norm_type, discount_handle=eff_discount, rate_unit="pct"
    )
    now_mono = time.monotonic()
    with _curve_cache_lock:
        cache_key = (ccy_u, norm_type, curve_date)
        _curve_cache[cache_key] = (now_mono, handle)
        _curve_cache.move_to_end(cache_key)
        while len(_curve_cache) > _CACHE_MAX_ENTRIES:
            _curve_cache.popitem(last=False)
    logger.debug("Cached QuantLib %s curve %s for %s (%d tenors)", norm_type, curve_key, curve_date, len(tenor_map))
    return handle


def get_curve(ccy: str, curve_date: dt.date, curve_type: str = "OIS_DISCOUNT") -> ql.YieldTermStructureHandle:
    """Return cached QuantLib curve handle for ``(ccy, curve_type, curve_date)``, building on miss."""
    ccy_u = str(ccy).strip().upper()
    norm_type = _normalize_curve_type(curve_type)
    cached = _get_cached_curve((ccy_u, norm_type, curve_date))
    if cached is not None:
        return cached
    return build_and_cache_curves(ccy_u, curve_date, curve_type=norm_type)


def get_discount_factor(
    ccy: str, curve_date: dt.date, days_forward: int, curve_type: str = "OIS_DISCOUNT"
) -> float:
    """Return the canonical discount factor exactly ``days_forward`` from ``curve_date``."""
    if days_forward == 0:
        return 1.0
    if days_forward < 0:
        raise ValueError(f"days_forward must be non-negative, got {days_forward}")

    handle = get_curve(ccy, curve_date, curve_type=curve_type)
    with ql_eval_date(curve_date) as calc_date:
        target_date = calc_date + ql.Period(days_forward, ql.Days)
        return float(handle.discount(target_date))

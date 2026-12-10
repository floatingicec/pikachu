"""Causal FX Variance Calendar — Weekend/Holiday Weighting & Macro Event Variance Carving.

Implements an institutional FX volatility time-clock that:
1. Downweights weekend days (default ``weekend_weight=0.25``) and currency-pair bank
   holidays via QuantLib ``JointCalendar(cal_base, cal_quote)``.
2. Carves discrete macro-event variance (FOMC, NFP, CPI, ECB, BOJ, etc.) from
   ``src.core.economic_calendar.get_events(..., try_bloomberg=False)`` using either
   explicit per-event variances or a strictly causal trailing excess-variance estimator
   truncated at ``as_of_date``.
3. Strictly conserves total forward variance over ``(as_of_date, expiry_date]``:

       sum_{d in (t, T]} Delta_W_d == sigma_impl^2 * ((T - t).days / 365.0)

   to floating-point machine precision (~1e-16), guaranteeing zero variance leakage or
   double counting across weekends, holidays, and macro events.

Zero-Mock & Fail-Closed Contract:
- Never calls live Bloomberg (always ``try_bloomberg=False``).
- Never fabricates historical event variances when insufficient causal observations exist.
- Fails closed with ``ValueError`` on invalid dates, non-positive vols, or out-of-range
  weights.
"""

from __future__ import annotations

import datetime as dt
import functools
import logging
import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence, Union

import numpy as np
import pandas as pd
import QuantLib as ql

from src.core.economic_calendar import EconEvent, get_events

logger = logging.getLogger(__name__)

DAYS_PER_YEAR: float = 365.0
DEFAULT_WEEKEND_WEIGHT: float = 0.25

DateLike = Union[dt.date, dt.datetime, pd.Timestamp, str]

# Currency -> QuantLib calendar constructor name / variant
_CURRENCY_QL_CALENDAR_SPEC: dict[str, tuple[str, Optional[str]]] = {
    "USD": ("UnitedStates", "FederalReserve"),
    "EUR": ("TARGET", None),
    "GBP": ("UnitedKingdom", None),
    "JPY": ("Japan", None),
    "CAD": ("Canada", None),
    "AUD": ("Australia", None),
    "NZD": ("NewZealand", None),
    "CHF": ("Switzerland", None),
    "CNH": ("China", None),
    "CNY": ("China", None),
    "SGD": ("Singapore", None),
    "HKD": ("HongKong", None),
    "THB": ("Thailand", None),
    "KRW": ("SouthKorea", None),
    "INR": ("India", None),
    "IDR": ("Indonesia", None),
    "MXN": ("Mexico", None),
    "BRL": ("Brazil", None),
    "ZAR": ("SouthAfrica", None),
    "TRY": ("Turkey", None),
    "SEK": ("Sweden", None),
    "NOK": ("Norway", None),
    "PLN": ("Poland", None),
    "CZK": ("CzechRepublic", None),
    "HUF": ("Hungary", None),
    "ILS": ("Israel", None),
    "TWD": ("Taiwan", None),
    "XAU": ("UnitedKingdom", None),
    "XAG": ("UnitedKingdom", None),
}

# Currency -> default economic_calendar event types affecting FX variance
_CURRENCY_EVENT_TYPES: dict[str, tuple[str, ...]] = {
    "USD": ("FOMC", "NFP", "CPI", "PCE"),
    "EUR": ("ECB",),
    "JPY": ("BOJ",),
    "GBP": ("BOE",),
    "AUD": ("RBA",),
    "NZD": ("RBNZ",),
    "CAD": ("BOC",),
    "CNH": ("PBOC", "CN_DATA", "CN_PMI"),
    "CNY": ("PBOC", "CN_DATA", "CN_PMI"),
    "KRW": ("BOK",),
    "SGD": ("MAS",),
    "INR": ("RBI",),
    "THB": ("BOT",),
    "IDR": ("BI",),
    "MYR": ("BNM",),
    "PHP": ("BSP",),
    "MXN": ("BANXICO",),
    "BRL": ("BCB",),
    "ZAR": ("SARB",),
    "TRY": ("CBRT",),
}


def _to_date(value: DateLike) -> dt.date:
    """Normalize date-like inputs (date, datetime, Timestamp, ISO str) to ``datetime.date``."""
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            raise ValueError("Date cannot be NaT")
        return value.date()
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        s = value.strip()
        if not s:
            raise ValueError("Date string cannot be empty")
        return dt.date.fromisoformat(s[:10])
    raise TypeError(f"Unsupported date-like type: {type(value)!r}")


def parse_fx_pair(pair: str) -> tuple[str, str]:
    """Parse an FX pair identifier (e.g. 'EURUSD', 'USD/JPY', 'AUDNZD Curncy') into (base, quote)."""
    if not pair or not isinstance(pair, str):
        raise ValueError(f"Invalid FX pair: {pair!r}")
    token = pair.strip().upper().split()[0]
    cleaned = "".join(ch for ch in token if ch.isalpha())
    if len(cleaned) < 6:
        raise ValueError(f"Cannot parse 6-letter FX pair from {pair!r}")
    return cleaned[:3], cleaned[3:6]


@functools.lru_cache(maxsize=64)
def get_currency_calendar(currency: str) -> ql.Calendar:
    """Return the QuantLib holiday calendar for a 3-letter ISO currency code."""
    ccy = str(currency or "").strip().upper()
    spec = _CURRENCY_QL_CALENDAR_SPEC.get(ccy)
    if spec is None:
        return ql.WeekendsOnly()
    cls_name, market_attr = spec
    cal_cls = getattr(ql, cls_name, None)
    if cal_cls is None:
        return ql.WeekendsOnly()
    try:
        if market_attr is not None:
            market_enum = getattr(cal_cls, market_attr, None)
            if market_enum is not None:
                return cal_cls(market_enum)
        return cal_cls()
    except Exception as exc:  # pragma: no cover - defensive across QL builds
        logger.debug("QuantLib calendar fallback for %s (%s): %s", ccy, cls_name, exc)
        return ql.WeekendsOnly()


@functools.lru_cache(maxsize=128)
def get_pair_calendar(pair: str) -> ql.Calendar:
    """Return QuantLib ``JointCalendar(cal_base, cal_quote)`` for an FX currency pair."""
    base, quote = parse_fx_pair(pair)
    cal_base = get_currency_calendar(base)
    cal_quote = get_currency_calendar(quote)
    if base == quote:
        return cal_base
    return ql.JointCalendar(cal_base, cal_quote, ql.JoinHolidays)


def get_pair_event_types(pair: str) -> tuple[str, ...]:
    """Return the default macro event types relevant to ``pair``."""
    base, quote = parse_fx_pair(pair)
    seen: set[str] = set()
    ordered: list[str] = []
    for ccy in (base, quote):
        for etype in _CURRENCY_EVENT_TYPES.get(ccy, ()):
            if etype not in seen:
                seen.add(etype)
                ordered.append(etype)
    return tuple(ordered)


def _is_pair_holiday(cal: ql.Calendar, d: dt.date) -> bool:
    """Return True if ``d`` is a non-weekend bank holiday on ``cal``."""
    if d.weekday() >= 5:
        return False
    return bool(cal.isHoliday(ql.Date(d.day, d.month, d.year)))


def _validate_weight(name: str, value: float) -> float:
    w = float(value)
    if not math.isfinite(w) or w < 0.0 or w > 1.0:
        raise ValueError(f"{name} must be finite and in [0.0, 1.0], got {value!r}")
    return w


@dataclass(frozen=True)
class DailyVariancePoint:
    """Single day entry in a conserved forward variance schedule."""

    date: dt.date
    day_type: str  # "business" | "weekend" | "holiday"
    calendar_weight: float
    base_variance: float
    event_variance: float
    total_variance: float
    events: tuple[str, ...] = ()


@dataclass(frozen=True)
class VarianceSchedule:
    """Forward variance schedule over ``(as_of_date, expiry_date]`` conserving total variance."""

    pair: str
    as_of_date: dt.date
    expiry_date: dt.date
    implied_vol: float
    calendar_days: int
    tau_calendar: float
    total_variance: float
    effective_days: float
    base_daily_variance: float
    total_base_variance: float
    total_event_variance: float
    weekend_weight: float
    holiday_weight: float
    event_var_capped: bool
    days: tuple[DailyVariancePoint, ...] = field(default_factory=tuple)

    @property
    def sum_daily_variance(self) -> float:
        """Exact sum of daily total variances across ``(as_of_date, expiry_date]``."""
        return float(math.fsum(p.total_variance for p in self.days))

    @property
    def conservation_error(self) -> float:
        """Absolute conservation residual ``|sum(Delta_W_d) - sigma_impl^2 * T_cal|``."""
        return abs(self.sum_daily_variance - self.total_variance)

    @property
    def base_annualized_vol(self) -> float:
        """Ex-event base annualized volatility ``sqrt(total_base_variance / tau_calendar)``."""
        if self.tau_calendar <= 0.0 or self.total_base_variance <= 0.0:
            return 0.0
        return math.sqrt(self.total_base_variance / self.tau_calendar)

    @property
    def event_vol_contribution(self) -> float:
        """Annualized volatility equivalent of carved event variance."""
        if self.tau_calendar <= 0.0 or self.total_event_variance <= 0.0:
            return 0.0
        return math.sqrt(self.total_event_variance / self.tau_calendar)

    def remaining_variance(self, eval_date: DateLike) -> float:
        """Remaining forward variance over ``(eval_date, expiry_date]``."""
        d_eval = _to_date(eval_date)
        if d_eval >= self.expiry_date:
            return 0.0
        if d_eval <= self.as_of_date:
            return self.total_variance
        return float(math.fsum(p.total_variance for p in self.days if p.date > d_eval))

    def step_variance(self, start_date: DateLike, end_date: DateLike) -> float:
        """Conserved variance accrued strictly over ``(start_date, end_date]``."""
        d0 = _to_date(start_date)
        d1 = _to_date(end_date)
        if d1 <= d0:
            return 0.0
        return float(math.fsum(p.total_variance for p in self.days if d0 < p.date <= d1))

    def effective_days_between(self, start_date: DateLike, end_date: DateLike) -> float:
        """Sum of calendar weights over ``(start_date, end_date]``."""
        d0 = _to_date(start_date)
        d1 = _to_date(end_date)
        if d1 <= d0:
            return 0.0
        return float(math.fsum(p.calendar_weight for p in self.days if d0 < p.date <= d1))

    def remaining_tau_and_sigma(self, eval_date: DateLike) -> dict[str, float]:
        """Return remaining calendar tau, variance-weighted tau, and effective vol at ``eval_date``.

        Identity preserved at every date ``eval_date < expiry_date``:
            ``sigma_effective ** 2 * tau_calendar == implied_vol ** 2 * tau_effective == remaining_variance``
        """
        d_eval = _to_date(eval_date)
        if d_eval >= self.expiry_date:
            return {
                "tau_calendar": 0.0,
                "tau_effective": 0.0,
                "sigma_effective": 0.0,
                "remaining_variance": 0.0,
                "remaining_effective_days": 0.0,
                "variance_fraction_remaining": 0.0,
            }
        if d_eval < self.as_of_date:
            raise ValueError(
                f"eval_date ({d_eval}) cannot precede schedule as_of_date ({self.as_of_date})"
            )
        rem_cal_days = (self.expiry_date - d_eval).days
        tau_cal = float(rem_cal_days) / DAYS_PER_YEAR
        rem_var = self.remaining_variance(d_eval)
        rem_eff_days = float(math.fsum(p.calendar_weight for p in self.days if p.date > d_eval))
        sigma_eff = math.sqrt(rem_var / tau_cal) if (tau_cal > 0.0 and rem_var > 0.0) else 0.0
        tau_eff = rem_var / (self.implied_vol ** 2) if self.implied_vol > 0.0 else 0.0
        frac = rem_var / self.total_variance if self.total_variance > 0.0 else 0.0
        return {
            "tau_calendar": tau_cal,
            "tau_effective": tau_eff,
            "sigma_effective": sigma_eff,
            "remaining_variance": rem_var,
            "remaining_effective_days": rem_eff_days,
            "variance_fraction_remaining": frac,
        }

    def to_dataframe(self) -> pd.DataFrame:
        """Convert daily schedule points to a tidy DataFrame indexed by date."""
        rows = [
            {
                "date": p.date,
                "day_type": p.day_type,
                "calendar_weight": p.calendar_weight,
                "base_variance": p.base_variance,
                "event_variance": p.event_variance,
                "total_variance": p.total_variance,
                "events": ",".join(p.events),
            }
            for p in self.days
        ]
        if not rows:
            return pd.DataFrame(
                columns=[
                    "date", "day_type", "calendar_weight", "base_variance",
                    "event_variance", "total_variance", "events",
                ]
            )
        return pd.DataFrame(rows)


def _normalize_spot_series(spot_history: pd.Series) -> pd.Series:
    """Normalize a spot history Series to sorted, unique, tz-naive daily timestamps."""
    if not isinstance(spot_history, pd.Series):
        raise TypeError(f"spot_history must be a pandas Series, got {type(spot_history)!r}")
    if spot_history.empty:
        return pd.Series(dtype=float)
    s = pd.to_numeric(spot_history, errors="coerce").dropna()
    s = s[s > 0.0]
    if s.empty:
        return pd.Series(dtype=float)
    idx = pd.to_datetime(s.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    s = pd.Series(s.to_numpy(dtype=float), index=idx.normalize(), name=s.name)
    s = s.sort_index()
    s = s[~s.index.duplicated(keep="last")]
    return s


def estimate_causal_event_variances(
    spot_history: pd.Series,
    as_of_date: DateLike,
    *,
    pair: str = "EURUSD",
    event_types: Optional[Sequence[str]] = None,
    lookback_days: Optional[int] = 730,
    min_event_obs: int = 3,
    custom_events: Optional[Sequence[Mapping[str, Any]]] = None,
) -> dict[str, float]:
    """Strictly causal estimator of excess per-event single-day variance ``sigma_e^2``.

    Truncates ``spot_history`` strictly to ``index <= as_of_date`` BEFORE computing log
    returns or baseline variance, guaranteeing bitwise zero look-ahead bias: any change
    to ``spot_history`` strictly after ``as_of_date`` has zero effect on the result.

    For each event type ``e`` with at least ``min_event_obs`` realized observations in the
    causal window:
        ``sigma_e^2 = max(0.0, mean(r_event^2) - mean(r_non_event^2))``

    Returns a dict ``{event_type: excess_variance}`` (non-negative squared log-return).
    Event types with fewer than ``min_event_obs`` causal observations are omitted (zero
    fabrication).
    """
    d_as_of = _to_date(as_of_date)
    ts_as_of = pd.Timestamp(d_as_of)

    clean_spot = _normalize_spot_series(spot_history)
    # STRICT CAUSAL TRUNCATION: drop everything strictly after as_of_date FIRST.
    causal_spot = clean_spot.loc[clean_spot.index <= ts_as_of]
    if lookback_days is not None:
        if lookback_days <= 0:
            raise ValueError(f"lookback_days must be positive, got {lookback_days}")
        ts_start = ts_as_of - pd.Timedelta(days=int(lookback_days))
        causal_spot = causal_spot.loc[causal_spot.index >= ts_start]

    if len(causal_spot) < 5:
        return {}

    log_ret = np.log(causal_spot / causal_spot.shift(1)).dropna()
    if log_ret.empty:
        return {}

    sq_ret = (log_ret ** 2)
    ret_dates = set(d.date() for d in sq_ret.index)

    selected_types = (
        tuple(str(t).upper() for t in event_types)
        if event_types is not None
        else get_pair_event_types(pair)
    )
    if not selected_types and not custom_events:
        return {}

    hist_start = sq_ret.index[0].date()
    econ_events: list[EconEvent] = []
    if selected_types:
        econ_events = get_events(
            start=hist_start,
            end=d_as_of,
            types=list(selected_types),
            try_bloomberg=False,
        )

    event_dates_by_type: dict[str, set[dt.date]] = {}
    all_event_dates: set[dt.date] = set()
    for ev in econ_events:
        ev_d = ev.dt.date()
        if hist_start <= ev_d <= d_as_of and ev_d in ret_dates:
            event_dates_by_type.setdefault(ev.event_type, set()).add(ev_d)
            all_event_dates.add(ev_d)

    if custom_events:
        for item in custom_events:
            if not item or "date" not in item:
                continue
            ev_d = _to_date(item["date"])
            if hist_start <= ev_d <= d_as_of and ev_d in ret_dates:
                etype = str(item.get("event_type") or item.get("type") or "CUSTOM").upper()
                event_dates_by_type.setdefault(etype, set()).add(ev_d)
                all_event_dates.add(ev_d)

    non_event_mask = np.array([d.date() not in all_event_dates for d in sq_ret.index], dtype=bool)
    if non_event_mask.any():
        baseline_var = float(sq_ret.iloc[non_event_mask].mean())
    else:
        baseline_var = float(sq_ret.mean())

    result: dict[str, float] = {}
    min_obs = max(1, int(min_event_obs))
    for etype, dates in sorted(event_dates_by_type.items()):
        if len(dates) < min_obs:
            continue
        ev_ts = [pd.Timestamp(d) for d in sorted(dates)]
        ev_mean_sq = float(sq_ret.loc[ev_ts].mean())
        excess = max(0.0, ev_mean_sq - baseline_var)
        if math.isfinite(excess):
            result[etype] = excess

    return result


def build_forward_variance_schedule(
    pair: str,
    as_of_date: DateLike,
    expiry_date: DateLike,
    implied_vol: float,
    *,
    weekend_weight: float = DEFAULT_WEEKEND_WEIGHT,
    holiday_weight: Optional[float] = None,
    event_var_map: Optional[Mapping[str, float]] = None,
    event_types: Optional[Sequence[str]] = None,
    include_events: bool = True,
    spot_history: Optional[pd.Series] = None,
    lookback_days: Optional[int] = 730,
    min_event_obs: int = 3,
    custom_events: Optional[Sequence[Mapping[str, Any]]] = None,
) -> VarianceSchedule:
    """Build a strictly conserved daily forward variance schedule over ``(as_of_date, expiry_date]``.

    Parameters
    ----------
    pair : str
        FX currency pair (e.g. ``"EURUSD"``, ``"USDJPY"``, ``"AUDNZD"``).
    as_of_date : DateLike
        Valuation date ``t`` (exclusive start of remaining forward variance).
    expiry_date : DateLike
        Option expiry date ``T`` (inclusive end of remaining forward variance).
    implied_vol : float
        Annualized market implied volatility (decimal, e.g. ``0.08`` for 8% vol).
    weekend_weight : float, default 0.25
        Daily variance weight for Saturdays and Sundays in ``[0.0, 1.0]``.
    holiday_weight : float, optional
        Daily variance weight for non-weekend currency-pair bank holidays (defaults to
        ``weekend_weight``).
    event_var_map : Mapping[str, float], optional
        Explicit incremental single-day variance ``sigma_e^2`` per macro event type.
        If omitted and ``spot_history`` is provided, estimated strictly causally via
        :func:`estimate_causal_event_variances`.
    event_types : Sequence[str], optional
        Macro event types to consider; defaults to :func:`get_pair_event_types`.
    include_events : bool, default True
        Whether to carve macro-event variances from the economic calendar.
    spot_history : pd.Series, optional
        Historical spot series for causal event-variance estimation when ``event_var_map``
        is not explicitly supplied.
    custom_events : Sequence[Mapping[str, Any]], optional
        Optional extra scheduled events in ``(as_of_date, expiry_date]``. Each item may
        include ``{"date": ..., "event_type": ..., "variance": float}`` (or ``"vol": float``).

    Returns
    -------
    VarianceSchedule
        Immutable schedule satisfying ``sum(Delta_W_d) == implied_vol**2 * ((T - t).days / 365.0)``.
    """
    d_start = _to_date(as_of_date)
    d_end = _to_date(expiry_date)
    cal_days = (d_end - d_start).days
    if cal_days <= 0:
        raise ValueError(
            f"expiry_date ({d_end}) must be strictly after as_of_date ({d_start})"
        )

    sigma_impl = float(implied_vol)
    if not math.isfinite(sigma_impl) or sigma_impl <= 0.0:
        raise ValueError(f"implied_vol must be finite and positive, got {implied_vol!r}")

    w_wknd = _validate_weight("weekend_weight", weekend_weight)
    w_hol = _validate_weight(
        "holiday_weight", w_wknd if holiday_weight is None else holiday_weight
    )

    pair_cal = get_pair_calendar(pair)
    base_ccy, quote_ccy = parse_fx_pair(pair)
    norm_pair = f"{base_ccy}{quote_ccy}"

    tau_cal = float(cal_days) / DAYS_PER_YEAR
    total_var = (sigma_impl ** 2) * tau_cal

    # Resolve causal event variance map (explicit takes precedence; else causal history)
    resolved_event_map: dict[str, float] = {}
    if include_events:
        if event_var_map is not None:
            for k, v in event_var_map.items():
                vf = float(v)
                if not math.isfinite(vf) or vf < 0.0:
                    raise ValueError(
                        f"Event variance for {k!r} must be finite and >= 0, got {v!r}"
                    )
                resolved_event_map[str(k).upper()] = vf
        elif spot_history is not None:
            resolved_event_map = estimate_causal_event_variances(
                spot_history,
                d_start,
                pair=norm_pair,
                event_types=event_types,
                lookback_days=lookback_days,
                min_event_obs=min_event_obs,
                custom_events=custom_events,
            )

    # Collect scheduled events in (as_of_date, expiry_date]
    day_events: dict[dt.date, list[tuple[str, float]]] = {}
    if include_events:
        selected_types = (
            tuple(str(t).upper() for t in event_types)
            if event_types is not None
            else (
                tuple(sorted(resolved_event_map.keys()))
                if event_var_map is not None and len(resolved_event_map) > 0
                else get_pair_event_types(norm_pair)
            )
        )
        if selected_types and resolved_event_map:
            window_start = d_start + dt.timedelta(days=1)
            econ_events = get_events(
                start=window_start,
                end=d_end,
                types=list(selected_types),
                try_bloomberg=False,
            )
            for ev in econ_events:
                ev_d = ev.dt.date()
                if d_start < ev_d <= d_end:
                    ev_var = resolved_event_map.get(ev.event_type, 0.0)
                    if ev_var > 0.0:
                        day_events.setdefault(ev_d, []).append((ev.event_type, ev_var))

        if custom_events:
            for item in custom_events:
                if not item or "date" not in item:
                    continue
                ev_d = _to_date(item["date"])
                if not (d_start < ev_d <= d_end):
                    continue
                etype = str(item.get("event_type") or item.get("type") or "CUSTOM").upper()
                if "variance" in item and item["variance"] is not None:
                    ev_var = float(item["variance"])
                elif "vol" in item and item["vol"] is not None:
                    v_val = float(item["vol"])
                    if not math.isfinite(v_val) or v_val < 0.0:
                        raise ValueError(f"Custom event vol must be >= 0, got {item['vol']!r}")
                    ev_var = v_val ** 2
                else:
                    ev_var = resolved_event_map.get(etype, 0.0)
                if not math.isfinite(ev_var) or ev_var < 0.0:
                    raise ValueError(f"Custom event variance must be >= 0, got {ev_var!r}")
                if ev_var > 0.0:
                    day_events.setdefault(ev_d, []).append((etype, ev_var))

    # Build day list and raw weights
    raw_days: list[tuple[dt.date, str, float, tuple[str, ...], float]] = []
    for offset in range(1, cal_days + 1):
        d_cur = d_start + dt.timedelta(days=offset)
        if d_cur.weekday() >= 5:
            dtype = "weekend"
            w_d = w_wknd
        elif _is_pair_holiday(pair_cal, d_cur):
            dtype = "holiday"
            w_d = w_hol
        else:
            dtype = "business"
            w_d = 1.0
        ev_list = day_events.get(d_cur, [])
        ev_names = tuple(name for name, _ in ev_list)
        ev_var_sum = float(math.fsum(v for _, v in ev_list))
        raw_days.append((d_cur, dtype, w_d, ev_names, ev_var_sum))

    eff_days = float(math.fsum(item[2] for item in raw_days))
    raw_ev_total = float(math.fsum(item[4] for item in raw_days))

    # Proportional cap if raw event variance exceeds total market variance (keeps base >= 0)
    event_var_capped = False
    ev_scale = 1.0
    if raw_ev_total > total_var and raw_ev_total > 0.0:
        ev_scale = total_var / raw_ev_total
        event_var_capped = True

    scaled_ev_total = raw_ev_total * ev_scale
    rem_base_total = max(0.0, total_var - scaled_ev_total)

    if eff_days > 0.0:
        base_daily_var = rem_base_total / eff_days
        use_uniform_fallback = False
    elif raw_ev_total > 0.0:
        # Pure zero-weight window with events: allocate all total variance to events
        ev_scale = total_var / raw_ev_total
        scaled_ev_total = total_var
        rem_base_total = 0.0
        base_daily_var = 0.0
        event_var_capped = True
        use_uniform_fallback = False
    else:
        # Pure zero-weight window (e.g. weekend-only expiry with weekend_weight=0) and no events:
        # conserve total market variance uniformly across calendar days.
        logger.debug(
            "Zero effective days for %s (%s -> %s); conserving total variance uniformly",
            norm_pair, d_start, d_end,
        )
        base_daily_var = total_var / float(cal_days)
        use_uniform_fallback = True

    points: list[DailyVariancePoint] = []
    for d_cur, dtype, w_d, ev_names, ev_var_raw in raw_days:
        w_eff = 1.0 if use_uniform_fallback else w_d
        b_var = w_eff * base_daily_var
        e_var = ev_var_raw * ev_scale
        points.append(
            DailyVariancePoint(
                date=d_cur,
                day_type=dtype,
                calendar_weight=w_d,
                base_variance=b_var,
                event_variance=e_var,
                total_variance=b_var + e_var,
                events=ev_names,
            )
        )

    return VarianceSchedule(
        pair=norm_pair,
        as_of_date=d_start,
        expiry_date=d_end,
        implied_vol=sigma_impl,
        calendar_days=cal_days,
        tau_calendar=tau_cal,
        total_variance=total_var,
        effective_days=eff_days,
        base_daily_variance=base_daily_var,
        total_base_variance=rem_base_total,
        total_event_variance=scaled_ev_total,
        weekend_weight=w_wknd,
        holiday_weight=w_hol,
        event_var_capped=event_var_capped,
        days=tuple(points),
    )


def effective_tau_and_sigma(
    pair: str,
    as_of_date: DateLike,
    expiry_date: DateLike,
    implied_vol: float,
    *,
    eval_date: Optional[DateLike] = None,
    weekend_weight: float = DEFAULT_WEEKEND_WEIGHT,
    holiday_weight: Optional[float] = None,
    event_var_map: Optional[Mapping[str, float]] = None,
    event_types: Optional[Sequence[str]] = None,
    include_events: bool = True,
    spot_history: Optional[pd.Series] = None,
    custom_events: Optional[Sequence[Mapping[str, Any]]] = None,
) -> dict[str, Any]:
    """Compute effective remaining ``(tau_calendar, tau_effective, sigma_effective)`` on ``eval_date``.

    When ``eval_date`` is omitted or equals ``as_of_date``, returns full-window schedule
    metrics (where ``sigma_effective == implied_vol`` and ``tau_effective == tau_calendar``
    by exact total variance conservation). When ``eval_date > as_of_date`` (e.g. rolling
    from Friday close to Monday close under constant forward variance), ``tau_effective``
    and ``sigma_effective`` reflect exact weekend/holiday downweighting and event decay.
    """
    schedule = build_forward_variance_schedule(
        pair=pair,
        as_of_date=as_of_date,
        expiry_date=expiry_date,
        implied_vol=implied_vol,
        weekend_weight=weekend_weight,
        holiday_weight=holiday_weight,
        event_var_map=event_var_map,
        event_types=event_types,
        include_events=include_events,
        spot_history=spot_history,
        custom_events=custom_events,
    )
    target_date = schedule.as_of_date if eval_date is None else _to_date(eval_date)
    rem = schedule.remaining_tau_and_sigma(target_date)
    rem["base_annualized_vol"] = schedule.base_annualized_vol
    rem["event_vol_contribution"] = schedule.event_vol_contribution
    rem["conservation_error"] = schedule.conservation_error
    rem["schedule"] = schedule
    return rem


def compute_event_carved_sigma(
    pair: str,
    as_of_date: DateLike,
    expiry_date: DateLike,
    implied_vol: float,
    *,
    weekend_weight: float = DEFAULT_WEEKEND_WEIGHT,
    holiday_weight: Optional[float] = None,
    event_var_map: Optional[Mapping[str, float]] = None,
    event_types: Optional[Sequence[str]] = None,
    spot_history: Optional[pd.Series] = None,
    custom_events: Optional[Sequence[Mapping[str, Any]]] = None,
) -> dict[str, Any]:
    """Decompose market implied volatility into conserved base diffusion vol + macro event variance."""
    schedule = build_forward_variance_schedule(
        pair=pair,
        as_of_date=as_of_date,
        expiry_date=expiry_date,
        implied_vol=implied_vol,
        weekend_weight=weekend_weight,
        holiday_weight=holiday_weight,
        event_var_map=event_var_map,
        event_types=event_types,
        include_events=True,
        spot_history=spot_history,
        custom_events=custom_events,
    )
    events_in_window = [
        (p.date, p.events, p.event_variance)
        for p in schedule.days
        if p.event_variance > 0.0
    ]
    return {
        "pair": schedule.pair,
        "as_of_date": schedule.as_of_date,
        "expiry_date": schedule.expiry_date,
        "implied_vol": schedule.implied_vol,
        "base_annualized_vol": schedule.base_annualized_vol,
        "base_daily_variance": schedule.base_daily_variance,
        "total_variance": schedule.total_variance,
        "base_variance": schedule.total_base_variance,
        "event_variance": schedule.total_event_variance,
        "event_vol_contribution": schedule.event_vol_contribution,
        "effective_days": schedule.effective_days,
        "calendar_days": schedule.calendar_days,
        "event_var_capped": schedule.event_var_capped,
        "conservation_error": schedule.conservation_error,
        "events_in_window": events_in_window,
        "schedule": schedule,
    }


__all__ = [
    "DAYS_PER_YEAR",
    "DEFAULT_WEEKEND_WEIGHT",
    "DailyVariancePoint",
    "VarianceSchedule",
    "build_forward_variance_schedule",
    "compute_event_carved_sigma",
    "effective_tau_and_sigma",
    "estimate_causal_event_variances",
    "get_currency_calendar",
    "get_pair_calendar",
    "get_pair_event_types",
    "parse_fx_pair",
]

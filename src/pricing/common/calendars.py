# -*- coding: utf-8 -*-
"""Layer 1 Calendars: QuantLib Dual-Currency JointCalendar & Institutional FX Value Dates.

Upgrades weekday-only T+2 logic with real holiday calendars across both currencies
plus USD settlement-lag and End-of-Month (EOM) conventions (Reiswich & Wystup 2010).
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, Optional, Tuple

try:
    import QuantLib as ql
except ImportError:  # pragma: no cover
    ql = None  # type: ignore[assignment]

_T1_SPOT_PAIRS: frozenset[str] = frozenset({"USDCAD", "USDTRY", "USDRUB", "USDPHP"})


def _to_ql_date(d: dt.date) -> "ql.Date":
    return ql.Date(d.day, d.month, d.year)


def _from_ql_date(qd: "ql.Date") -> dt.date:
    return dt.date(qd.year(), qd.month(), qd.dayOfMonth())


def get_currency_calendar(ccy: str) -> "ql.Calendar":
    """Return the canonical QuantLib holiday calendar for a 3-letter ISO currency."""
    if ql is None:
        raise RuntimeError("QuantLib is required for institutional currency calendars")
    c = str(ccy or "USD").strip().upper()[:3]
    if c == "USD":
        return ql.UnitedStates(ql.UnitedStates.FederalReserve)
    if c == "EUR":
        return ql.TARGET()
    if c in {"GBP", "XAU", "XAG"}:
        return ql.UnitedKingdom(ql.UnitedKingdom.Exchange)
    if c == "JPY":
        return ql.Japan()
    if c == "SGD":
        return ql.Singapore()
    if c in {"CNY", "CNH"}:
        return ql.China(ql.China.IB)
    if c == "AUD":
        return ql.Australia()
    if c == "NZD":
        return ql.NewZealand()
    if c == "CHF":
        return ql.Switzerland()
    if c == "CAD":
        return ql.Canada()
    if c == "HKD":
        return ql.HongKong()
    if c == "KRW":
        return ql.SouthKorea()
    if c == "TWD":
        return ql.Taiwan()
    if c == "INR":
        return ql.India()
    if c == "THB":
        return ql.Thailand()
    if c == "IDR":
        return ql.Indonesia()
    if c == "MXN":
        return ql.Mexico()
    if c == "BRL":
        return ql.Brazil()
    if c == "ZAR":
        return ql.SouthAfrica()
    return ql.WeekendsOnly()


def split_fx_pair(pair: str) -> Tuple[str, str]:
    """Normalize a pair string ('EURUSD Curncy', 'USD/JPY') into ``(base, quote)``."""
    clean = str(pair or "EURUSD").replace(" Curncy", "").replace("/", "").replace("-", "").strip().upper()
    if len(clean) < 6:
        raise ValueError(f"Invalid FX pair symbol: {pair!r}")
    return clean[:3], clean[3:6]


def get_fx_joint_calendar(pair: str) -> "ql.Calendar":
    """Return QuantLib JointCalendar across base, quote, and USD settlement holidays."""
    base, quote = split_fx_pair(pair)
    cals = [get_currency_calendar(base), get_currency_calendar(quote)]
    if "USD" not in {base, quote}:
        cals.append(get_currency_calendar("USD"))
    if len(cals) == 2:
        return ql.JointCalendar(cals[0], cals[1])
    return ql.JointCalendar(cals[0], cals[1], cals[2])


def fx_value_dates(
    pair: str,
    tenor_months: int,
    val_date: Optional[dt.date] = None,
    *,
    use_eom: bool = True,
) -> Dict[str, object]:
    """Compute institutional FX Spot, Expiry, and Delivery dates via QuantLib JointCalendar.

    Conventions:
      - Spot date = ``val_date`` + spot_lag business days (``T+1`` for USDCAD/USDTRY/USDRUB/USDPHP,
        ``T+2`` otherwise) on Joint(base, quote) with USD settlement check.
      - Delivery date = Spot date + ``tenor_months`` Modified Following (with End-of-Month rule
        when Spot is the last business day of the month and ``use_eom=True``).
      - Expiry date = Delivery date - spot_lag business days on the JointCalendar.
      - ``tau_exp = (expiry_date - val_date).days / 365.0`` (volatility accrual)
      - ``tau_deliv = (delivery_date - spot_date).days / 365.0`` (forward/discounting accrual)
    """
    base, quote = split_fx_pair(pair)
    p6 = f"{base}{quote}"
    vd = val_date or dt.date.today()
    if isinstance(vd, dt.datetime):
        vd = vd.date()

    spot_lag = 1 if p6 in _T1_SPOT_PAIRS else 2

    if ql is not None:
        jcal = get_fx_joint_calendar(p6)
        ql_val = _to_ql_date(vd)
        ql_spot = jcal.advance(ql_val, spot_lag, ql.Days, ql.Following)
        is_eom = bool(use_eom and jcal.isEndOfMonth(ql_spot))
        ql_deliv = jcal.advance(
            ql_spot,
            int(tenor_months),
            ql.Months,
            ql.ModifiedFollowing,
            is_eom,
        )
        ql_exp = jcal.advance(ql_deliv, -spot_lag, ql.Days, ql.Preceding)
        if ql_exp <= ql_val:
            ql_exp = jcal.advance(ql_val, 1, ql.Days, ql.Following)
        spot_d = _from_ql_date(ql_spot)
        deliv_d = _from_ql_date(ql_deliv)
        exp_d = _from_ql_date(ql_exp)
        cal_name = f"Joint({base},{quote}" + (",USD)" if "USD" not in {base, quote} else ")")
    else:
        # Pure-Python weekday fallback if QuantLib is unavailable
        from src.pricing.fx_sabr_slv_pricer import fx_option_dates

        fb = fx_option_dates(p6, tenor_months, vd)
        return {**fb, "calendar_name": "WeekendsOnlyFallback", "spot_lag": spot_lag}

    tau_exp = max((exp_d - vd).days / 365.0, 1.0 / 365.0)
    tau_deliv = max((deliv_d - spot_d).days / 365.0, 1.0 / 365.0)
    return {
        "pair": p6,
        "val_date": vd,
        "spot_date": spot_d,
        "expiry_date": exp_d,
        "delivery_date": deliv_d,
        "tau_exp": float(tau_exp),
        "tau_deliv": float(tau_deliv),
        "spot_lag": spot_lag,
        "calendar_name": cal_name,
    }

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any, Dict, List, Tuple

import QuantLib as ql

from src.analytics.engines.base_ql_engine import BaseQuantLibEngine
from src.analytics.engines.swap_pricing_engine import (
    _FREQ_MAP,
    _build_ibor_index,
    _get_ibor_index_name,
    _populate_past_fixings,
    _preserve_index_history,
    _resolve_calendar,
    _resolve_day_counter,
    _to_py_date,
    normalize_rate,
)
from src.backtest.ql_curve_cache import CurveConvention, get_curve_convention, ql_eval_date

logger = logging.getLogger(__name__)


def _advance_years(calendar: ql.Calendar, start: ql.Date, years: float) -> ql.Date:
    """Advance ``start`` by ``years`` using exact months when integer-monthly."""
    if years <= 0.0 or not math.isfinite(years):
        raise ValueError(f"Years duration must be positive and finite, got {years!r}")
    months_exact = years * 12.0
    rounded_months = round(months_exact)
    if rounded_months >= 1 and abs(months_exact - rounded_months) < 1e-6:
        return calendar.advance(start, int(rounded_months), ql.Months, ql.ModifiedFollowing)
    days = max(1, int(round(years * 365.25)))
    return calendar.adjust(start + ql.Period(days, ql.Days), ql.ModifiedFollowing)


def _build_flat_curve_handle(
    calc_date: ql.Date, rate_dec: float, conv: CurveConvention
) -> ql.YieldTermStructureHandle:
    """Construct a flat QuantLib curve matching ``conv`` fixed-leg compounding."""
    curve = ql.FlatForward(
        calc_date,
        float(rate_dec),
        _resolve_day_counter(conv.fixed_day_count),
        ql.Compounded,
        _FREQ_MAP[conv.fixed_freq],
    )
    curve.enableExtrapolation()
    return ql.YieldTermStructureHandle(curve)


def _calibrate_flat_curve_handle(
    conv: CurveConvention,
    calc_date: ql.Date,
    expiry_years: float,
    tenor_years: float,
    fwd_dec: float,
) -> ql.YieldTermStructureHandle:
    """Calibrate a flat zero rate so the underlying swap's fairRate matches ``fwd_dec``."""
    def _eval_err(rate: float) -> Tuple[ql.YieldTermStructureHandle, float]:
        handle = _build_flat_curve_handle(calc_date, rate, conv)
        swap, _ = _build_underlying_swap(
            conv, calc_date, 1.0, fwd_dec, expiry_years, tenor_years, True, handle, fwd_dec
        )
        swap.setPricingEngine(ql.DiscountingSwapEngine(handle))
        return handle, float(swap.fairRate()) - fwd_dec

    r0 = fwd_dec
    h0, f0 = _eval_err(r0)
    if abs(f0) <= 1e-12:
        return h0
    r1 = r0 - f0
    best_h, best_err = h0, abs(f0)
    for _ in range(6):
        h1, f1 = _eval_err(r1)
        if abs(f1) < best_err:
            best_h, best_err = h1, abs(f1)
        if abs(f1) <= 1e-12:
            return h1
        denom = f1 - f0
        if abs(denom) < 1e-15:
            break
        r_next = r1 - f1 * (r1 - r0) / denom
        if not math.isfinite(r_next):
            break
        r0, f0, r1 = r1, f1, r_next
    return best_h


def _build_underlying_swap(
    conv: CurveConvention,
    calc_date: ql.Date,
    notional: float,
    strike_dec: float,
    expiry_years: float,
    tenor_years: float,
    payer: bool,
    fc_curve: ql.YieldTermStructureHandle,
    fwd_dec: float,
) -> Tuple[ql.VanillaSwap, ql.Date]:
    """Build currency-conventional underlying VanillaSwap and exercise date."""
    calendar = _resolve_calendar(conv.calendar_name)
    exercise_date = _advance_years(calendar, calc_date, expiry_years)
    settle_date = calendar.advance(exercise_date, conv.settlement_days, ql.Days)
    mat_date = _advance_years(calendar, settle_date, tenor_years)

    fixed_sched = ql.Schedule(
        settle_date, mat_date, ql.Period(_FREQ_MAP[conv.fixed_freq]), calendar,
        ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False,
    )
    float_sched = ql.Schedule(
        settle_date, mat_date, ql.Period(_FREQ_MAP[conv.float_freq]), calendar,
        ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False,
    )
    ibor_idx = _build_ibor_index(conv, fc_curve)
    _populate_past_fixings(ibor_idx, float_sched, calc_date, fc_curve, fwd_dec)
    side = ql.VanillaSwap.Payer if payer else ql.VanillaSwap.Receiver
    swap = ql.VanillaSwap(
        side, notional, fixed_sched, strike_dec, _resolve_day_counter(conv.fixed_day_count),
        float_sched, ibor_idx, 0.0, _resolve_day_counter(conv.float_day_count),
    )
    return swap, exercise_date


def _make_bachelier_engine(
    disc_curve: ql.YieldTermStructureHandle,
    calc_date: ql.Date,
    calendar: ql.Calendar,
    vol_dec: float,
    day_counter: ql.DayCounter,
) -> ql.BachelierSwaptionEngine:
    """Create a QuantLib BachelierSwaptionEngine with constant normal vol."""
    vol_handle = ql.SwaptionVolatilityStructureHandle(
        ql.ConstantSwaptionVolatility(
            calc_date, calendar, ql.ModifiedFollowing, float(vol_dec), day_counter, ql.Normal
        )
    )
    return ql.BachelierSwaptionEngine(disc_curve, vol_handle)


def _compute_vega_per_1bp(
    swaption: ql.Swaption,
    disc_curve: ql.YieldTermStructureHandle,
    calc_date: ql.Date,
    calendar: ql.Calendar,
    vol_dec: float,
    day_counter: ql.DayCounter,
    base_npv: float,
) -> float:
    """Return swaption vega strictly per 1 bp of normal vol (1 bp = 0.0001)."""
    try:
        # QuantLib 1.41 returns dV/d(sigma_dec); divide by 10,000 for per-1bp normal vol.
        return float(swaption.vega()) / 10000.0
    except Exception:
        bump = 0.0001
        swaption.setPricingEngine(
            _make_bachelier_engine(disc_curve, calc_date, calendar, vol_dec + bump, day_counter)
        )
        npv_up = float(swaption.NPV())
        if vol_dec > bump:
            swaption.setPricingEngine(
                _make_bachelier_engine(disc_curve, calc_date, calendar, vol_dec - bump, day_counter)
            )
            npv_dn = float(swaption.NPV())
            return (npv_up - npv_dn) / 2.0
        return npv_up - base_npv


class SwaptionPricingEngine(BaseQuantLibEngine):
    """Institutional QuantLib European Swaption engine using the Bachelier model."""

    @property
    def required_fields(self) -> List[str]:
        return [
            "notional",
            "strike",
            "fwd_rate",
            "expiry_years",
            "tenor_years",
            "vol_bps",
        ]

    def _build_spec(self) -> Dict[str, Any]:
        rate_unit = str(self.get_data("rate_unit", "decimal") or "decimal")
        currency = str(self.get_data("currency", "USD")).strip().upper()
        conv = get_curve_convention(currency)
        vol_bps = float(self.get_data("vol_bps"))
        if vol_bps <= 0.0 or not math.isfinite(vol_bps):
            raise ValueError(f"vol_bps must be positive and finite, got {vol_bps!r}")
        return {
            "currency": currency,
            "conv": conv,
            "notional": float(self.get_data("notional")),
            "strike_dec": normalize_rate(self.get_data("strike"), rate_unit),
            "fwd_dec": normalize_rate(self.get_data("fwd_rate"), rate_unit),
            "expiry_years": float(self.get_data("expiry_years")),
            "tenor_years": float(self.get_data("tenor_years")),
            "vol_bps": vol_bps,
            "vol_dec": vol_bps / 10000.0,
            "payer": bool(self.get_data("payer", True)),
            "val_date": _to_py_date(self.get_data("valuation_date", None)),
            "idx_names": (_get_ibor_index_name(conv),),
        }

    def _resolve_curves(
        self,
        calc_date: ql.Date,
        fwd_dec: float,
        conv: CurveConvention,
        expiry_years: float,
        tenor_years: float,
    ) -> Tuple[ql.YieldTermStructureHandle, ql.YieldTermStructureHandle, bool]:
        ext_disc = self.get_data("discount_curve_handle", None)
        ext_fc = self.get_data("forecast_curve_handle", None)
        if ext_disc is not None and not isinstance(ext_disc, ql.YieldTermStructureHandle):
            raise TypeError(
                f"discount_curve_handle must be a ql.YieldTermStructureHandle, got {type(ext_disc).__name__}"
            )
        if ext_fc is not None and not isinstance(ext_fc, ql.YieldTermStructureHandle):
            raise TypeError(
                f"forecast_curve_handle must be a ql.YieldTermStructureHandle, got {type(ext_fc).__name__}"
            )
        if ext_disc is None and ext_fc is None:
            flat = _calibrate_flat_curve_handle(conv, calc_date, expiry_years, tenor_years, fwd_dec)
            return flat, flat, False
        flat = (
            None
            if (ext_disc is not None and ext_fc is not None)
            else _build_flat_curve_handle(calc_date, fwd_dec, conv)
        )
        disc_curve = ext_disc if ext_disc is not None else flat
        fc_curve = ext_fc if ext_fc is not None else flat
        return disc_curve, fc_curve, (disc_curve != fc_curve)

    def price(self) -> Dict[str, Any]:
        self._validate_ready()
        spec = self._build_spec()
        conv = spec["conv"]
        calendar = _resolve_calendar(conv.calendar_name)
        day_counter = ql.Actual365Fixed()

        with ql_eval_date(spec["val_date"]) as calc_date:
            with _preserve_index_history(spec["idx_names"]):
                disc_curve, fc_curve, is_dual = self._resolve_curves(
                    calc_date, spec["fwd_dec"], conv, spec["expiry_years"], spec["tenor_years"]
                )
                swap, exercise_date = _build_underlying_swap(
                    conv, calc_date, spec["notional"], spec["strike_dec"],
                    spec["expiry_years"], spec["tenor_years"], spec["payer"],
                    fc_curve, spec["fwd_dec"],
                )
                swaption = ql.Swaption(swap, ql.EuropeanExercise(exercise_date))
                swaption.setPricingEngine(
                    _make_bachelier_engine(disc_curve, calc_date, calendar, spec["vol_dec"], day_counter)
                )
                premium = float(swaption.NPV())
                annuity = float(swaption.annuity())
                vega = _compute_vega_per_1bp(
                    swaption, disc_curve, calc_date, calendar, spec["vol_dec"], day_counter, premium
                )

        return {
            "type": "Payer" if spec["payer"] else "Receiver",
            "currency": spec["currency"],
            "strike": spec["strike_dec"],
            "fwd_rate": spec["fwd_dec"],
            "expiry": f"{spec['expiry_years']}Y",
            "tenor": f"{spec['tenor_years']}Y",
            "vol_bps": spec["vol_bps"],
            "premium": premium,
            "vega": vega,
            "vega_unit": "per_1bp_normal_vol",
            "annuity": annuity,
            "is_dual_curve": is_dual,
            "engine": "QuantLib.BachelierSwaptionEngine",
            "status": "Live",
        }

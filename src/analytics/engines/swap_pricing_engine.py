from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import logging
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple, Union

import pandas as pd
import QuantLib as ql

from src.analytics.engines.base_ql_engine import BaseQuantLibEngine
from src.backtest.ql_curve_cache import (
    CurveConvention,
    bootstrap_curve_from_par_rates,
    get_curve_convention,
    ql_eval_date,
)

logger = logging.getLogger(__name__)

_KRD_PILLARS: Tuple[int, ...] = (1, 2, 3, 5, 7, 10, 20, 30)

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


def normalize_rate(rate: float, rate_unit: str = "decimal") -> float:
    """Convert an explicit decimal or percentage rate into decimal form."""
    unit = "decimal" if rate_unit is None else str(rate_unit).strip().lower()
    val = float(rate)
    if unit == "decimal":
        return val
    if unit in ("pct", "percent", "percentage"):
        return val / 100.0
    raise ValueError(
        f"Unsupported rate_unit '{rate_unit}'. Expected 'decimal' or 'pct'."
    )


def _to_py_date(
    d: Union[str, dt.date, dt.datetime, pd.Timestamp, ql.Date, None],
) -> dt.date:
    if d is None:
        return dt.date.today()
    if isinstance(d, ql.Date):
        return dt.date(int(d.year()), int(d.month()), int(d.dayOfMonth()))
    if isinstance(d, str):
        return pd.to_datetime(d).date()
    if hasattr(d, "to_pydatetime"):
        return d.to_pydatetime().date()
    if isinstance(d, dt.datetime):
        return d.date()
    return d


def _resolve_swap_type(currency: str, raw_swap_type: Optional[str]) -> str:
    if raw_swap_type is not None and str(raw_swap_type).strip():
        token = str(raw_swap_type).strip().lower()
        if token in ("ois", "overnight"):
            return "ois"
        if token in ("ibor", "irs"):
            return "ibor"
        raise ValueError(
            f"Unsupported swap_type '{raw_swap_type}'. Expected 'ois' or 'ibor'."
        )
    return "ibor" if currency == "EUR" else "ois"


def _resolve_calendar(name: str) -> ql.Calendar:
    return _CALENDAR_FACTORIES.get(name, ql.NullCalendar)()


def _resolve_day_counter(name: str) -> ql.DayCounter:
    factory = _DAY_COUNTER_FACTORIES.get(name)
    if factory is None:
        raise ValueError(f"Unsupported day count convention: {name!r}")
    return factory()


def _resolve_currency(ccy: str) -> ql.Currency:
    return _CURRENCY_FACTORIES.get(ccy.upper(), ql.USDCurrency)()


def _build_ois_index(
    conv: CurveConvention, forecast_curve: ql.YieldTermStructureHandle
) -> ql.OvernightIndex:
    if conv.currency == "USD":
        return ql.Sofr(forecast_curve)
    if conv.currency == "EUR":
        return ql.Estr(forecast_curve)
    if conv.currency == "GBP":
        return ql.Sonia(forecast_curve)
    return ql.OvernightIndex(
        conv.ois_index_name,
        0,
        _resolve_currency(conv.currency),
        _resolve_calendar(conv.calendar_name),
        _resolve_day_counter(conv.ois_day_count),
        forecast_curve,
    )


_INDEX_STUB_CACHE: Dict[str, ql.Index] = {}


def _get_ibor_index_name(conv: CurveConvention) -> str:
    if conv.currency == "EUR" and conv.ibor_tenor_months == 6:
        idx = ql.Euribor6M()
    else:
        idx = ql.IborIndex(
            conv.ibor_index_name,
            ql.Period(conv.ibor_tenor_months, ql.Months),
            conv.settlement_days,
            _resolve_currency(conv.currency),
            _resolve_calendar(conv.calendar_name),
            ql.ModifiedFollowing,
            False,
            _resolve_day_counter(conv.float_day_count),
        )
    name = idx.name()
    _INDEX_STUB_CACHE[name] = idx
    return name


@contextmanager
def _preserve_index_history(index_names: Iterable[str]) -> Iterator[None]:
    """Snapshot and restore QuantLib global IndexManager histories on exit."""
    im = ql.IndexManager.instance()
    names = list(dict.fromkeys(index_names))
    if hasattr(im, "hasHistory"):
        snapshots: Dict[str, Optional[Tuple[List[ql.Date], List[float]]]] = {}
        for name in names:
            if im.hasHistory(name):
                hist = im.getHistory(name)
                snapshots[name] = (list(hist.dates()), list(hist.values()))
            else:
                snapshots[name] = None
        try:
            yield
        finally:
            for name, snap in snapshots.items():
                im.clearHistory(name)
                if snap is not None and snap[0]:
                    im.setHistory(name, ql.RealTimeSeries(snap[0], snap[1]))
        return

    # QuantLib >= 1.43 removed IndexManager.hasHistory/getHistory/clearHistory/setHistory.
    idx_snapshots: List[Tuple[ql.Index, Optional[Tuple[List[ql.Date], List[float]]]]] = []
    for name in names:
        idx = _INDEX_STUB_CACHE.get(name)
        if idx is None:
            continue
        ts = idx.timeSeries()
        dates = list(ts.dates())
        vals = list(ts.values())
        idx_snapshots.append((idx, (dates, vals) if dates else None))
    try:
        yield
    finally:
        for idx, snap in idx_snapshots:
            idx.clearFixings()
            if snap is not None and snap[0]:
                idx.addFixings(snap[0], snap[1], True)


def _build_ibor_index(
    conv: CurveConvention, forecast_curve: ql.YieldTermStructureHandle
) -> ql.IborIndex:
    if conv.currency == "EUR" and conv.ibor_tenor_months == 6:
        return ql.Euribor6M(forecast_curve)
    return ql.IborIndex(
        conv.ibor_index_name,
        ql.Period(conv.ibor_tenor_months, ql.Months),
        conv.settlement_days,
        _resolve_currency(conv.currency),
        _resolve_calendar(conv.calendar_name),
        ql.ModifiedFollowing,
        False,
        _resolve_day_counter(conv.float_day_count),
        forecast_curve,
    )


def _populate_past_fixings(
    ibor_index: ql.IborIndex,
    float_schedule: ql.Schedule,
    calc_date: ql.Date,
    forecast_curve: ql.YieldTermStructureHandle,
    fallback_rate: Optional[float],
) -> None:
    ref_date = forecast_curve.referenceDate()
    for dt_node in list(float_schedule)[:-1]:
        fix_d = ibor_index.fixingDate(dt_node)
        if fix_d <= calc_date and ibor_index.isValidFixingDate(fix_d):
            if fallback_rate is not None:
                fix_val = float(fallback_rate)
            else:
                q_start = fix_d if fix_d >= ref_date else ref_date
                q_end = ibor_index.maturityDate(q_start)
                fix_val = float(
                    forecast_curve.forwardRate(
                        q_start, q_end, ibor_index.dayCounter(), ql.Simple
                    ).rate()
                )
            ibor_index.addFixing(fix_d, fix_val, True)


def _build_ois_swap(
    conv: CurveConvention,
    notional: float,
    fixed_rate: float,
    maturity_years: int,
    payer: bool,
    spread: float,
    discount_curve: ql.YieldTermStructureHandle,
    forecast_curve: ql.YieldTermStructureHandle,
) -> ql.OvernightIndexedSwap:
    ois_idx = _build_ois_index(conv, forecast_curve)
    side = (
        ql.OvernightIndexedSwap.Payer
        if payer
        else ql.OvernightIndexedSwap.Receiver
    )
    return ql.MakeOIS(
        ql.Period(maturity_years, ql.Years),
        ois_idx,
        fixed_rate,
        ql.Period("0D"),
        nominal=notional,
        settlementDays=conv.settlement_days,
        swapType=side,
        discountingTermStructure=discount_curve,
        overnightLegSpread=spread,
    )


def _build_ibor_swap(
    conv: CurveConvention,
    calc_date: ql.Date,
    notional: float,
    fixed_rate: float,
    maturity_years: int,
    payer: bool,
    spread: float,
    discount_curve: ql.YieldTermStructureHandle,
    forecast_curve: ql.YieldTermStructureHandle,
    forecast_rate: Optional[float],
) -> ql.VanillaSwap:
    cal = _resolve_calendar(conv.calendar_name)
    start = cal.advance(cal.adjust(calc_date, ql.Following), conv.settlement_days, ql.Days)
    end = cal.advance(start, maturity_years, ql.Years)
    fixed_sched = ql.Schedule(
        start, end, ql.Period(_FREQ_MAP[conv.fixed_freq]), cal,
        ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False,
    )
    float_sched = ql.Schedule(
        start, end, ql.Period(_FREQ_MAP[conv.float_freq]), cal,
        ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False,
    )
    ibor_idx = _build_ibor_index(conv, forecast_curve)
    _populate_past_fixings(ibor_idx, float_sched, calc_date, forecast_curve, forecast_rate)
    side = ql.VanillaSwap.Payer if payer else ql.VanillaSwap.Receiver
    swap = ql.VanillaSwap(
        side, notional, fixed_sched, fixed_rate, _resolve_day_counter(conv.fixed_day_count),
        float_sched, ibor_idx, spread, _resolve_day_counter(conv.float_day_count),
    )
    swap.setPricingEngine(ql.DiscountingSwapEngine(discount_curve))
    return swap


def _build_swap_instrument(
    conv: CurveConvention,
    swap_type: str,
    calc_date: ql.Date,
    notional: float,
    fixed_rate: float,
    maturity_years: int,
    payer: bool,
    spread: float,
    discount_curve: ql.YieldTermStructureHandle,
    forecast_curve: ql.YieldTermStructureHandle,
    forecast_rate: Optional[float],
) -> ql.FixedVsFloatingSwap:
    if swap_type == "ois":
        return _build_ois_swap(
            conv, notional, fixed_rate, maturity_years, payer, spread,
            discount_curve, forecast_curve,
        )
    return _build_ibor_swap(
        conv, calc_date, notional, fixed_rate, maturity_years, payer, spread,
        discount_curve, forecast_curve, forecast_rate,
    )


def _normalize_par_curve(
    raw_curve: Optional[Mapping[str, float]], rate_unit: str
) -> Optional[Dict[str, float]]:
    if raw_curve is None:
        return None
    return {str(k): normalize_rate(v, rate_unit) for k, v in raw_curve.items()}


def _extract_par_curve_from_handle(
    conv: CurveConvention,
    swap_type: str,
    calc_date: ql.Date,
    curve_handle: ql.YieldTermStructureHandle,
) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for pillar in _KRD_PILLARS:
        probe = _build_swap_instrument(
            conv, swap_type, calc_date, 1.0, 0.0, pillar, True, 0.0,
            curve_handle, curve_handle, None,
        )
        out[f"{pillar}Y"] = float(probe.fairRate())
    return out


class SwapPricingEngine(BaseQuantLibEngine):
    """Institutional QuantLib OIS/IBOR pricing engine with exact convexity and KRD."""

    @property
    def required_fields(self) -> List[str]:
        return ["notional", "fixed_rate", "maturity_years", "discount_rate"]

    def get_missing_data(self) -> List[str]:
        missing = super().get_missing_data()
        if "discount_rate" in missing and (
            self.get_data("discount_curve_handle") is not None
            or self.get_data("par_curve") is not None
        ):
            missing = [f for f in missing if f != "discount_rate"]
        return missing

    def _build_discount_curve(
        self,
        conv: CurveConvention,
        disc_curve_type: str,
        val_date: dt.date,
        par_curve: Optional[Dict[str, float]],
        disc_rate: Optional[float],
    ) -> ql.YieldTermStructureHandle:
        ext_disc = self.get_data("discount_curve_handle", None)
        if isinstance(ext_disc, ql.YieldTermStructureHandle):
            return ext_disc
        if par_curve:
            return bootstrap_curve_from_par_rates(
                conv.currency, val_date, par_curve, curve_type=disc_curve_type, rate_unit="decimal"
            )
        flat_par = {f"{p}Y": float(disc_rate) for p in _KRD_PILLARS}
        return bootstrap_curve_from_par_rates(
            conv.currency, val_date, flat_par, curve_type=disc_curve_type, rate_unit="decimal"
        )

    def _resolve_curves(
        self,
        conv: CurveConvention,
        swap_type: str,
        val_date: dt.date,
        rate_unit: str,
    ) -> Tuple[
        ql.YieldTermStructureHandle,
        ql.YieldTermStructureHandle,
        Optional[Dict[str, float]],
        Optional[float],
        Optional[float],
        bool,
    ]:
        par_curve = _normalize_par_curve(self.get_data("par_curve", None), rate_unit)
        disc_raw = self.get_data("discount_rate", None)
        disc_rate = normalize_rate(disc_raw, rate_unit) if disc_raw is not None else None
        fc_raw = self.get_data("forecast_rate", None)
        fc_rate = (
            normalize_rate(fc_raw, rate_unit)
            if fc_raw is not None
            else (None if par_curve else disc_rate)
        )
        ext_fc = self.get_data("forecast_curve_handle", None)
        has_dual_rates = fc_rate is not None and disc_rate is not None and fc_rate != disc_rate
        disc_curve_type = (
            "OIS_DISCOUNT"
            if (swap_type == "ois" or has_dual_rates or isinstance(ext_fc, ql.YieldTermStructureHandle))
            else "IBOR_FORECAST"
        )
        disc_curve = self._build_discount_curve(conv, disc_curve_type, val_date, par_curve, disc_rate)
        if isinstance(ext_fc, ql.YieldTermStructureHandle):
            return disc_curve, ext_fc, par_curve, disc_rate, fc_rate, (ext_fc != disc_curve)
        if has_dual_rates:
            fc_par = {f"{p}Y": float(fc_rate) for p in _KRD_PILLARS}
            fc_curve = bootstrap_curve_from_par_rates(
                conv.currency, val_date, fc_par,
                curve_type="IBOR_FORECAST" if swap_type == "ibor" else "OIS_DISCOUNT",
                discount_handle=disc_curve, rate_unit="decimal",
            )
            return disc_curve, fc_curve, par_curve, disc_rate, fc_rate, True
        return disc_curve, disc_curve, par_curve, disc_rate, fc_rate, False

    def _resolve_krd_base_par(
        self,
        conv: CurveConvention,
        swap_type: str,
        calc_date: ql.Date,
        par_curve: Optional[Dict[str, float]],
        disc_rate: Optional[float],
        fc_rate: Optional[float],
        disc_curve: ql.YieldTermStructureHandle,
        fc_curve: ql.YieldTermStructureHandle,
        is_dual_curve: bool,
    ) -> Dict[str, float]:
        if par_curve:
            return dict(par_curve)
        if is_dual_curve:
            if fc_rate is not None:
                return {f"{p}Y": float(fc_rate) for p in _KRD_PILLARS}
            return _extract_par_curve_from_handle(conv, swap_type, calc_date, fc_curve)
        if disc_rate is not None:
            return {f"{p}Y": float(disc_rate) for p in _KRD_PILLARS}
        return _extract_par_curve_from_handle(conv, swap_type, calc_date, disc_curve)

    @staticmethod
    def _bootstrap_eval_npv(
        spec: Dict[str, Any],
        par_map: Dict[str, float],
        curve_type: str,
        disc_handle: Optional[ql.YieldTermStructureHandle],
        disc_curve: ql.YieldTermStructureHandle,
        is_dual_curve: bool,
    ) -> float:
        conv = spec["conv"]
        curve = bootstrap_curve_from_par_rates(
            conv.currency, spec["val_date"], par_map, curve_type=curve_type,
            discount_handle=disc_handle, rate_unit="decimal",
        )
        with _preserve_index_history(spec["idx_names"]):
            sw = _build_swap_instrument(
                conv, spec["swap_type"], spec["calc_date"], spec["notional"],
                spec["fixed_rate"], spec["maturity_years"], spec["payer"], spec["spread"],
                disc_curve if is_dual_curve else curve, curve, None,
            )
            return float(sw.NPV())

    def _compute_pillar_krd(
        self,
        spec: Dict[str, Any],
        par_curve: Optional[Dict[str, float]],
        disc_rate: Optional[float],
        fc_rate: Optional[float],
        disc_curve: ql.YieldTermStructureHandle,
        fc_curve: ql.YieldTermStructureHandle,
        is_dual_curve: bool,
    ) -> Dict[str, float]:
        conv, swap_type = spec["conv"], spec["swap_type"]
        curve_type = "OIS_DISCOUNT" if swap_type == "ois" else "IBOR_FORECAST"
        disc_handle = disc_curve if (is_dual_curve and swap_type == "ibor") else None
        base_par = self._resolve_krd_base_par(
            conv, swap_type, spec["calc_date"], par_curve, disc_rate, fc_rate,
            disc_curve, fc_curve, is_dual_curve,
        )
        npv_base = self._bootstrap_eval_npv(
            spec, base_par, curve_type, disc_handle, disc_curve, is_dual_curve
        )
        sign = 1.0 if spec["payer"] else -1.0
        krd: Dict[str, float] = {}
        for p in _KRD_PILLARS:
            key = f"{p}Y"
            if key not in base_par:
                krd[key] = 0.0
                continue
            bumped = dict(base_par)
            bumped[key] = float(bumped[key]) + 0.0001
            npv_up = self._bootstrap_eval_npv(
                spec, bumped, curve_type, disc_handle, disc_curve, is_dual_curve
            )
            krd[key] = (npv_up - npv_base) * sign
        return krd

    def _build_swap_spec(self) -> Dict[str, Any]:
        rate_unit = str(self.get_data("rate_unit", "decimal") or "decimal")
        currency = str(self.get_data("currency", "USD")).strip().upper()
        swap_type = _resolve_swap_type(currency, self.get_data("swap_type", None))
        conv = get_curve_convention(currency)
        idx_names = (_get_ibor_index_name(conv),) if swap_type == "ibor" else ()
        return {
            "rate_unit": rate_unit,
            "currency": currency,
            "swap_type": swap_type,
            "conv": conv,
            "notional": float(self.get_data("notional")),
            "fixed_rate": normalize_rate(self.get_data("fixed_rate"), rate_unit),
            "maturity_years": int(self.get_data("maturity_years")),
            "payer": bool(self.get_data("payer", True)),
            "spread": float(self.get_data("floating_spread", 0.0)),
            "val_date": _to_py_date(self.get_data("valuation_date", None)),
            "idx_names": idx_names,
        }

    def price(self) -> Dict[str, Any]:
        self._validate_ready()
        spec = self._build_swap_spec()
        conv, swap_type = spec["conv"], spec["swap_type"]
        with ql_eval_date(spec["val_date"]) as calc_date:
            spec["calc_date"] = calc_date
            disc_curve, fc_curve, par_curve, disc_rate, fc_rate, is_dual = self._resolve_curves(
                conv, swap_type, spec["val_date"], spec["rate_unit"]
            )
            with _preserve_index_history(spec["idx_names"]):
                swap = _build_swap_instrument(
                    conv, swap_type, calc_date, spec["notional"], spec["fixed_rate"],
                    spec["maturity_years"], spec["payer"], spec["spread"],
                    disc_curve, fc_curve, fc_rate,
                )
                npv, fair_rate = float(swap.NPV()), float(swap.fairRate())
                fixed_bps, floating_bps = float(swap.fixedLegBPS()), float(swap.floatingLegBPS())
                fair_spread = float(swap.fairSpread())
            dv01 = abs(fixed_bps)
            bucket_dv01 = self._compute_pillar_krd(
                spec, par_curve, disc_rate, fc_rate, disc_curve, fc_curve, is_dual
            )

        return {
            "currency": spec["currency"],
            "maturity": f"{spec['maturity_years']}Y",
            "notional": spec["notional"],
            "fixed_rate": spec["fixed_rate"],
            "par_rate": fair_rate,
            "npv": npv,
            "dv01": dv01,
            "fixed_leg_bps": fixed_bps,
            "floating_leg_bps": floating_bps,
            "fair_spread": fair_spread,
            "bucket_dv01": bucket_dv01,
            "is_dual_curve": is_dual,
            "swap_type": swap_type,
            "engine": "QuantLib.DiscountingSwapEngine",
            "status": "Live",
        }

# -*- coding: utf-8 -*-
"""Layer 2 Rates Pricer Adapter (implements ``PricerProtocol``).

Values spot-starting Interest Rate Swaps (IRS / OIS) directly off the full
multi-tenor canonical curve inside Layer 1 ``MarketEnvironment`` using QuantLib
and Layer 1 ``get_currency_calendar(ccy)``, computing exact USD PV, DV01, and
Convexity via in-memory ``env.bump(rates_bp=...)``.
"""
from __future__ import annotations

import math
from typing import Dict, FrozenSet, List, Optional, Tuple

import QuantLib as ql

from src.data.access.types import DataStatus
from src.pricing.common.calendars import get_currency_calendar
from src.pricing.common.contracts import (
    BaseInstrument,
    InterestRateSwapInstrument,
    ValuationResult,
)
from src.pricing.common.market_env import MarketEnvironment, _parse_tenor_years
from src.pricing.common.ql_context import ql_eval_context


class RatesPricerAdapter:
    """Thin Layer 2 adapter pricing IRS/OIS off full multi-tenor ``MarketEnvironment`` curves."""

    asset_class: str = "rates"
    supported_kinds: FrozenSet[str] = frozenset({"irs"})

    @staticmethod
    def _build_zero_curve(
        curve_tenors: Dict[str, float],
        val_date: ql.Date,
        cal: ql.Calendar,
        dc: ql.DayCounter,
    ) -> Optional[ql.YieldTermStructureHandle]:
        pts: List[Tuple[float, float]] = []
        for t_str, val in curve_tenors.items():
            ty = _parse_tenor_years(t_str)
            if ty is not None and val is not None and math.isfinite(float(val)):
                pts.append((ty, float(val) / 100.0))
        if not pts:
            return None
        pts.sort(key=lambda x: x[0])

        dates: List[ql.Date] = [val_date]
        rates: List[float] = [pts[0][1]]
        for ty, r_dec in pts:
            days = max(1, int(round(ty * 365.0)))
            d = val_date + ql.Period(days, ql.Days)
            if d > dates[-1]:
                dates.append(d)
                rates.append(r_dec)

        if len(dates) == 1:
            curve: ql.YieldTermStructure = ql.FlatForward(val_date, rates[0], dc)
        else:
            curve = ql.ZeroCurve(dates, rates, dc, cal)
            curve.enableExtrapolation()
        return ql.YieldTermStructureHandle(curve)

    def _raw_swap_pv(
        self,
        instrument: InterestRateSwapInstrument,
        env: MarketEnvironment,
        fixed_rate_override: Optional[float] = None,
    ) -> Tuple[Optional[float], Optional[float], Optional[float], Dict[str, object]]:
        ccy = str(instrument.currency or "USD").strip().upper()[:3]
        lookup_key = instrument.curve_key or ccy
        resolved_key = env.resolve_curve_key(lookup_key)
        if resolved_key is None:
            return None, None, None, {"reason": f"Missing curve for {lookup_key} in MarketEnvironment"}

        curve_tenors = env.curves.get(resolved_key) or {}
        if not curve_tenors:
            return None, None, None, {"reason": f"Empty curve {resolved_key} in MarketEnvironment"}

        fx_to_usd = env.get_fx_rate_to_usd(ccy)
        if fx_to_usd is None:
            return None, None, None, {"reason": f"Missing FX conversion to USD for {ccy}"}

        raw_val_d = ql.Date(env.as_of_date.day, env.as_of_date.month, env.as_of_date.year)
        cal = get_currency_calendar(ccy)
        val_d = cal.adjust(raw_val_d, ql.Following)
        dc_curve = ql.Actual365Fixed() if ccy in {"SGD", "GBP", "AUD", "NZD", "HKD", "MYR", "INR"} else ql.Actual360()

        with ql_eval_context(val_d):
            handle = self._build_zero_curve(curve_tenors, val_d, cal, dc_curve)
            if handle is None:
                return None, None, None, {"reason": f"Unable to build QuantLib curve for {resolved_key}"}

            # Standard T+2 spot-starting IRS/OIS (avoids missing historical fixing on valuation date)
            start_date = cal.advance(val_d, 2, ql.Days, ql.Following)
            mat_date = cal.advance(start_date, int(instrument.maturity_years), ql.Years, ql.ModifiedFollowing)

            fixed_freq = ql.Semiannual if ccy in {"USD", "JPY", "SGD", "AUD", "GBP"} else ql.Annual
            float_freq = ql.Semiannual if ccy in {"SGD", "EUR", "JPY"} else ql.Quarterly
            fixed_dc = ql.Actual365Fixed() if ccy in {"SGD", "GBP", "AUD"} else ql.Thirty360(ql.Thirty360.BondBasis)
            float_dc = dc_curve

            fixed_sched = ql.Schedule(
                start_date,
                mat_date,
                ql.Period(fixed_freq),
                cal,
                ql.ModifiedFollowing,
                ql.ModifiedFollowing,
                ql.DateGeneration.Forward,
                False,
            )
            float_sched = ql.Schedule(
                start_date,
                mat_date,
                ql.Period(float_freq),
                cal,
                ql.ModifiedFollowing,
                ql.ModifiedFollowing,
                ql.DateGeneration.Forward,
                False,
            )

            ibor_index = ql.IborIndex(
                f"{ccy}_RFR",
                ql.Period(float_freq),
                2,
                ql.Currency(),
                cal,
                ql.ModifiedFollowing,
                False,
                float_dc,
                handle,
            )

            # Evaluate fair rate first if fixed_rate not explicitly supplied
            probe_fixed = (
                float(fixed_rate_override)
                if fixed_rate_override is not None
                else (float(instrument.fixed_rate) if instrument.fixed_rate is not None else 0.02)
            )
            swap_type = ql.VanillaSwap.Payer if instrument.payer else ql.VanillaSwap.Receiver
            swap = ql.VanillaSwap(
                swap_type,
                float(instrument.notional),
                fixed_sched,
                probe_fixed,
                fixed_dc,
                float_sched,
                ibor_index,
                0.0,
                float_dc,
            )
            swap.setPricingEngine(ql.DiscountingSwapEngine(handle))
            fair_rate = float(swap.fairRate())

            fixed_r = (
                float(fixed_rate_override)
                if fixed_rate_override is not None
                else (float(instrument.fixed_rate) if instrument.fixed_rate is not None else fair_rate)
            )
            if abs(fixed_r - probe_fixed) > 1e-12:
                swap = ql.VanillaSwap(
                    swap_type,
                    float(instrument.notional),
                    fixed_sched,
                    fixed_r,
                    fixed_dc,
                    float_sched,
                    ibor_index,
                    0.0,
                    float_dc,
                )
                swap.setPricingEngine(ql.DiscountingSwapEngine(handle))

            pv_ccy = float(swap.NPV())
        if not math.isfinite(pv_ccy):
            return None, None, None, {"reason": f"Non-finite swap NPV returned for {instrument.instrument_id}"}

        return pv_ccy, pv_ccy * fx_to_usd, fixed_r, {
            "curve_key": resolved_key,
            "fair_rate_pct": round(fair_rate * 100.0, 4),
            "fixed_rate_pct": round(fixed_r * 100.0, 4),
            "payer": bool(instrument.payer),
        }

    def price(self, instrument: BaseInstrument, env: MarketEnvironment) -> ValuationResult:
        if not isinstance(instrument, InterestRateSwapInstrument):
            return ValuationResult.unavailable(
                instrument,
                reason=f"Unsupported Rates instrument kind: {instrument.instrument_kind}",
                as_of_date=env.as_of_date,
                model_name="QuantLib Multi-Tenor IRS/OIS Engine",
            )

        ccy = str(instrument.currency or "USD").strip().upper()[:3]
        pv_ccy, pv_usd, fixed_r, diag = self._raw_swap_pv(instrument, env)
        if pv_ccy is None or pv_usd is None or fixed_r is None:
            return ValuationResult.unavailable(
                instrument,
                reason=str(diag.get("reason", "Rates valuation unavailable")),
                ccy=ccy,
                as_of_date=env.as_of_date,
                model_name="QuantLib Multi-Tenor IRS/OIS Engine",
            )

        # Exact bump-and-revalue DV01 (USD per +1 bp) & Convexity with fixed_r locked
        ckey = str(diag["curve_key"])
        _, pv_up, _, _ = self._raw_swap_pv(instrument, env.bump(rates_bp={ckey: +1.0}), fixed_rate_override=fixed_r)
        _, pv_dn, _, _ = self._raw_swap_pv(instrument, env.bump(rates_bp={ckey: -1.0}), fixed_rate_override=fixed_r)

        greeks: Dict[str, float] = {}
        if pv_up is not None and pv_dn is not None:
            greeks["dv01"] = (pv_up - pv_dn) / 2.0
            greeks["convexity_bp2"] = pv_up - 2.0 * pv_usd + pv_dn

        return ValuationResult(
            instrument_id=instrument.instrument_id,
            asset_class=self.asset_class,
            instrument_kind=instrument.instrument_kind,
            pv=float(pv_ccy),
            ccy=ccy,
            pv_usd=float(pv_usd),
            greeks=greeks,
            status=DataStatus.VALID,
            as_of_date=env.as_of_date,
            model_name="QuantLib Multi-Tenor IRS/OIS Engine",
            diagnostics=diag,
        )

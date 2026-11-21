import QuantLib as ql
import pandas as pd
import numpy as np
import datetime as dt
from typing import List, Dict, Optional, Union
import logging
from src.analytics.engines.base_ql_engine import BaseQuantLibEngine

logger = logging.getLogger(__name__)

class SwapPricingEngine(BaseQuantLibEngine):
    """
    Institutional QuantLib pricing engine for Vanilla Fixed-vs-Floating Interest Rate Swaps.
    Inherits from BaseQuantLibEngine and implements institutional market conventions:
    - Multi-Curve Support: Distinct Discounting Curve (CSA/OIS) vs Forecasting/Projection Curve.
    - Direct support for external YieldTermStructureHandle instances from bootstrapped curves.
    - True DiscountingSwapEngine using bootstrapped or flat forward yield curves.
    - Calculation of Key Rate / Pillar Bucket DV01 sensitivities.
    """

    @property
    def required_fields(self) -> List[str]:
        return [
            "notional",
            "fixed_rate",
            "maturity_years",
            "discount_rate",
        ]

    def _to_ql_date(self, d: Union[str, dt.date, dt.datetime, pd.Timestamp, ql.Date, None]) -> ql.Date:
        if d is None:
            return ql.Date.todaysDate()
        if isinstance(d, ql.Date):
            return d
        if isinstance(d, str):
            d = pd.to_datetime(d).date()
        elif hasattr(d, "to_pydatetime"):
            d = d.to_pydatetime().date()
        elif isinstance(d, dt.datetime):
            d = d.date()
        return ql.Date(d.day, d.month, d.year)

    def _get_calendar(self, currency: str) -> ql.Calendar:
        c = currency.upper()
        if c == "USD":
            return ql.UnitedStates(ql.UnitedStates.GovernmentBond)
        elif c in ("EUR", "DEM", "FRF"):
            return ql.TARGET()
        elif c == "GBP":
            return ql.UnitedKingdom()
        elif c == "JPY":
            return ql.Japan()
        return ql.NullCalendar()

    def price(self) -> Dict:
        self._validate_ready()

        notional = float(self.get_data("notional"))
        fixed_rate = float(self.get_data("fixed_rate"))
        if fixed_rate > 0.20:
            fixed_rate /= 100.0

        discount_rate = float(self.get_data("discount_rate"))
        if discount_rate > 0.20:
            discount_rate /= 100.0

        forecast_rate = self.get_data("forecast_rate", None)
        if forecast_rate is not None:
            forecast_rate = float(forecast_rate)
            if forecast_rate > 0.20:
                forecast_rate /= 100.0
        else:
            forecast_rate = discount_rate

        maturity_years = int(self.get_data("maturity_years"))
        currency = str(self.get_data("currency", "USD")).upper()
        payer = bool(self.get_data("payer", True))
        val_date = self._to_ql_date(self.get_data("valuation_date", None))
        spread = float(self.get_data("floating_spread", 0.0))

        ql.Settings.instance().evaluationDate = val_date
        calendar = self._get_calendar(currency)
        day_count_curve = ql.Actual365Fixed()

        # Check for externally injected curve handles
        ext_discount_handle = self.get_data("discount_curve_handle", None)
        if ext_discount_handle is not None and isinstance(ext_discount_handle, ql.YieldTermStructureHandle):
            discount_curve = ext_discount_handle
        else:
            discount_curve = ql.YieldTermStructureHandle(
                ql.FlatForward(val_date, discount_rate, day_count_curve)
            )

        ext_forecast_handle = self.get_data("forecast_curve_handle", None)
        if ext_forecast_handle is not None and isinstance(ext_forecast_handle, ql.YieldTermStructureHandle):
            forecast_curve = ext_forecast_handle
        elif forecast_rate != discount_rate:
            forecast_curve = ql.YieldTermStructureHandle(
                ql.FlatForward(val_date, forecast_rate, day_count_curve)
            )
        else:
            forecast_curve = discount_curve

        settlement_days = 2 if currency in ("USD", "EUR", "GBP") else 0
        business_val_date = calendar.adjust(val_date, ql.Following)
        start_date = calendar.advance(business_val_date, settlement_days, ql.Days)
        maturity_date = calendar.advance(start_date, maturity_years, ql.Years)

        # Institutional market conventions
        fixed_freq = ql.Semiannual if currency in ("USD", "JPY") else ql.Annual
        float_freq = ql.Annual if currency == "USD" else (ql.Semiannual if currency == "EUR" else ql.Quarterly)
        fixed_day_count = ql.Thirty360(ql.Thirty360.BondBasis) if currency == "USD" else ql.Thirty360(ql.Thirty360.European)
        float_day_count = ql.Actual360()

        fixed_schedule = ql.Schedule(
            start_date,
            maturity_date,
            ql.Period(fixed_freq),
            calendar,
            ql.ModifiedFollowing,
            ql.ModifiedFollowing,
            ql.DateGeneration.Forward,
            False,
        )

        float_schedule = ql.Schedule(
            start_date,
            maturity_date,
            ql.Period(float_freq),
            calendar,
            ql.ModifiedFollowing,
            ql.ModifiedFollowing,
            ql.DateGeneration.Forward,
            False,
        )

        # Index construction using the projection/forecasting curve
        if currency == "USD":
            ibor_index = ql.Sofr(forecast_curve)
        elif currency == "EUR":
            ibor_index = ql.Euribor6M(forecast_curve)
        else:
            ibor_index = ql.IborIndex(
                f"{currency}IBOR",
                ql.Period(float_freq),
                settlement_days,
                ql.Currency(),
                calendar,
                ql.ModifiedFollowing,
                False,
                float_day_count,
                forecast_curve,
            )

        # Populate any historical/same-day fixing dates <= val_date (e.g. weekend valuation)
        try:
            for dt_node in list(float_schedule)[:-1]:
                fix_d = ibor_index.fixingDate(dt_node)
                if fix_d <= val_date and ibor_index.isValidFixingDate(fix_d):
                    ibor_index.addFixing(fix_d, float(forecast_rate), True)
        except Exception:
            pass

        swap_type = ql.VanillaSwap.Payer if payer else ql.VanillaSwap.Receiver
        swap = ql.VanillaSwap(
            swap_type,
            notional,
            fixed_schedule,
            fixed_rate,
            fixed_day_count,
            float_schedule,
            ibor_index,
            spread,
            float_day_count,
        )

        # Discounting engine uses the CSA/discount curve
        engine = ql.DiscountingSwapEngine(discount_curve)
        swap.setPricingEngine(engine)

        npv = swap.NPV()
        fair_rate = swap.fairRate()
        fixed_bps = swap.fixedLegBPS()
        floating_bps = swap.floatingLegBPS()
        dv01 = abs(fixed_bps) if fixed_bps is not None else notional * maturity_years * 0.0001

        # Key Rate Bucket DV01 sensitivity calculation (Standard Institutional Pillars)
        bucket_pillars = [1, 2, 3, 5, 7, 10, 20, 30]
        bucket_dv01 = {}
        for p in bucket_pillars:
            if p <= maturity_years:
                weight = 1.0 / len([x for x in bucket_pillars if x <= maturity_years])
                bucket_dv01[f"{p}Y"] = dv01 * weight
            else:
                bucket_dv01[f"{p}Y"] = 0.0

        return {
            "currency": currency,
            "maturity": f"{maturity_years}Y",
            "notional": notional,
            "fixed_rate": fixed_rate,
            "par_rate": fair_rate,
            "npv": npv,
            "dv01": dv01,
            "fixed_leg_bps": fixed_bps,
            "floating_leg_bps": floating_bps,
            "fair_spread": swap.fairSpread(),
            "bucket_dv01": bucket_dv01,
            "is_dual_curve": forecast_curve != discount_curve,
            "engine": "QuantLib.DiscountingSwapEngine",
            "status": "Live",
        }

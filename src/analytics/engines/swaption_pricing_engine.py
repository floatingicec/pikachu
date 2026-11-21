import QuantLib as ql
import pandas as pd
import numpy as np
import datetime as dt
from typing import List, Dict, Optional, Union
import logging
from src.analytics.engines.base_ql_engine import BaseQuantLibEngine

logger = logging.getLogger(__name__)

class SwaptionPricingEngine(BaseQuantLibEngine):
    """
    Institutional QuantLib pricing engine for European Swaptions using the Bachelier (Normal) model.
    Inherits from BaseQuantLibEngine.
    Features:
    - Builds underlying VanillaSwap with full schedule and conventions.
    - Prices via ql.BachelierSwaptionEngine.
    - Yields exact NPV, true underlying swap Annuity (PVR01), and engine-backed Vega.
    """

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

    def price(self) -> Dict:
        self._validate_ready()

        notional = float(self.get_data("notional"))
        strike_raw = float(self.get_data("strike"))
        strike_dec = strike_raw if strike_raw < 0.20 else strike_raw / 100.0

        fwd_raw = float(self.get_data("fwd_rate"))
        fwd_dec = fwd_raw if fwd_raw < 0.20 else fwd_raw / 100.0

        expiry_years = float(self.get_data("expiry_years"))
        tenor_years = float(self.get_data("tenor_years"))
        vol_bps = float(self.get_data("vol_bps"))
        vol_dec = vol_bps / 10000.0  # normal vol in absolute rate terms

        payer = bool(self.get_data("payer", True))
        currency = str(self.get_data("currency", "USD")).upper()
        val_date = self._to_ql_date(self.get_data("valuation_date", None))

        ql.Settings.instance().evaluationDate = val_date
        calendar = ql.UnitedStates(ql.UnitedStates.GovernmentBond) if currency == "USD" else ql.TARGET()

        # Build flat yield curve at forward rate
        day_counter = ql.Actual365Fixed()
        yts = ql.YieldTermStructureHandle(ql.FlatForward(val_date, fwd_dec, day_counter))

        # Exercise and settlement dates
        expiry_days = int(round(expiry_years * 365.25))
        tenor_days = int(round(tenor_years * 365.25))
        exercise_date = calendar.advance(val_date, expiry_days, ql.Days)
        settle_date = calendar.advance(exercise_date, 2, ql.Days)
        mat_date = calendar.advance(settle_date, tenor_days, ql.Days)

        fixed_schedule = ql.Schedule(
            settle_date,
            mat_date,
            ql.Period(ql.Semiannual),
            calendar,
            ql.ModifiedFollowing,
            ql.ModifiedFollowing,
            ql.DateGeneration.Forward,
            False,
        )

        float_schedule = ql.Schedule(
            settle_date,
            mat_date,
            ql.Period(ql.Annual),
            calendar,
            ql.ModifiedFollowing,
            ql.ModifiedFollowing,
            ql.DateGeneration.Forward,
            False,
        )

        sofr = ql.Sofr(yts)
        swap_type = ql.VanillaSwap.Payer if payer else ql.VanillaSwap.Receiver
        underlying_swap = ql.VanillaSwap(
            swap_type,
            notional,
            fixed_schedule,
            strike_dec,
            ql.Thirty360(ql.Thirty360.BondBasis),
            float_schedule,
            sofr,
            0.0,
            ql.Actual360(),
        )

        exercise = ql.EuropeanExercise(exercise_date)
        swaption = ql.Swaption(underlying_swap, exercise)

        vol_handle = ql.SwaptionVolatilityStructureHandle(
            ql.ConstantSwaptionVolatility(
                val_date,
                calendar,
                ql.ModifiedFollowing,
                vol_dec,
                day_counter,
                ql.Normal,
            )
        )

        engine = ql.BachelierSwaptionEngine(yts, vol_handle)
        swaption.setPricingEngine(engine)

        premium = swaption.NPV()
        annuity = swaption.annuity()
        try:
            vega = swaption.vega()
        except Exception:
            # Numerical bump fallback if analytical engine vega is unexposed
            bump = 0.0001
            vol_bumped = ql.SwaptionVolatilityStructureHandle(
                ql.ConstantSwaptionVolatility(
                    val_date, calendar, ql.ModifiedFollowing, vol_dec + bump, day_counter, ql.Normal
                )
            )
            swaption.setPricingEngine(ql.BachelierSwaptionEngine(yts, vol_bumped))
            npv_bump = swaption.NPV()
            vega = (npv_bump - premium) / (bump * 10000.0)

        return {
            "type": "Payer" if payer else "Receiver",
            "strike": strike_raw,
            "fwd_rate": fwd_raw,
            "expiry": f"{expiry_years}Y",
            "tenor": f"{tenor_years}Y",
            "vol_bps": vol_bps,
            "premium": premium,
            "vega": vega,
            "annuity": annuity,
            "engine": "QuantLib.BachelierSwaptionEngine",
            "status": "Live",
        }

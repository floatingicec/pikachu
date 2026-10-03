"""
Singapore Rates & SORA Term Structure Quantitative Engine.
Calculates piecewise forward-forward sliced yields, S$NEER basket yields,
Cross-Currency Basis (XCCY), and multi-factor SGD liquidity metrics.
"""

from __future__ import annotations
import json
import logging
import datetime
from datetime import date
from typing import Dict, Tuple, Optional, Any, List
import numpy as np
import pandas as pd
import QuantLib as ql
from sqlalchemy import text

from src.data import dao

logger = logging.getLogger(__name__)

# Standard Tenor to QuantLib Period Mapping
TENOR_PERIOD_MAP: Dict[str, ql.Period] = {
    "ON": ql.Period(1, ql.Days),
    "1W": ql.Period(1, ql.Weeks),
    "2W": ql.Period(2, ql.Weeks),
    "1M": ql.Period(1, ql.Months),
    "2M": ql.Period(2, ql.Months),
    "3M": ql.Period(3, ql.Months),
    "6M": ql.Period(6, ql.Months),
    "9M": ql.Period(9, ql.Months),
    "12M": ql.Period(1, ql.Years),
    "1Y": ql.Period(1, ql.Years),
    "18M": ql.Period(18, ql.Months),
    "2Y": ql.Period(2, ql.Years),
    "3Y": ql.Period(3, ql.Years),
    "4Y": ql.Period(4, ql.Years),
    "5Y": ql.Period(5, ql.Years),
    "7Y": ql.Period(7, ql.Years),
    "10Y": ql.Period(10, ql.Years),
    "12Y": ql.Period(12, ql.Years),
    "15Y": ql.Period(15, ql.Years),
    "20Y": ql.Period(20, ql.Years),
    "25Y": ql.Period(25, ql.Years),
    "30Y": ql.Period(30, ql.Years),
}

TENOR_ORDER = ["ON", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y", "12M", "18M", "2Y", "3Y", "4Y", "5Y", "7Y", "10Y", "12Y", "15Y", "20Y", "25Y", "30Y"]

def _tenor_rank(tenor: str) -> int:
    t_clean = tenor.strip().upper()
    if t_clean in TENOR_PERIOD_MAP:
        p = TENOR_PERIOD_MAP[t_clean]
        units = p.units()
        if units == ql.Days:
            return p.length()
        elif units == ql.Weeks:
            return p.length() * 7
        elif units == ql.Months:
            return p.length() * 30
        elif units == ql.Years:
            return p.length() * 365
    return 99999

class SingaporeRatesEngine:
    """Quantitative analytics engine for Singapore interest rates and S$NEER basket."""

    @classmethod
    def get_latest_sora_curve(cls, as_of_date: Optional[date] = None) -> Tuple[date, Dict[str, float]]:
        """Fetch latest SORA OIS curve from curve_objects in MariaDB."""
        comps = dao._get_components()
        engine = comps.query._canonical_store.engine
        
        q = "SELECT as_of_date, tenor_rates FROM curve_objects WHERE curve_key = 'SGD-OIS'"
        params: Dict[str, Any] = {}
        if as_of_date:
            q += " AND as_of_date <= :as_of"
            params["as_of"] = as_of_date
        q += " ORDER BY as_of_date DESC LIMIT 1"

        with engine.connect() as conn:
            res = conn.execute(text(q), params).fetchone()
            if not res:
                raise ValueError(f"No SGD-OIS curve snapshot found in database as of {as_of_date}")
            actual_date = res[0]
            rates_json = res[1]
            tenors = json.loads(rates_json) if isinstance(rates_json, str) else rates_json
            # Cast all values to float (rates stored in percent e.g. 2.052)
            parsed_tenors = {k.strip().upper(): float(v) for k, v in tenors.items()}
            return actual_date, parsed_tenors

    @classmethod
    def build_quantlib_curve(
        cls,
        tenor_rates: Dict[str, float],
        as_of_date: date,
        day_counter: Optional[ql.DayCounter] = None,
        calendar: Optional[ql.Calendar] = None,
    ) -> ql.YieldTermStructureHandle:
        """Construct QuantLib ZeroCurve with log-linear discount factor interpolation."""
        dc = day_counter or ql.Actual365Fixed()
        cal = calendar or ql.Singapore()
        
        ql_date = ql.Date(as_of_date.day, as_of_date.month, as_of_date.year)
        ql.Settings.instance().evaluationDate = ql_date
        
        # Sort tenors by maturity
        sorted_items = sorted(tenor_rates.items(), key=lambda x: _tenor_rank(x[0]))
        
        curve_dates = [ql_date]
        zero_rates = [0.0]
        
        for tenor_str, rate_val in sorted_items:
            t_upper = tenor_str.upper()
            if t_upper in TENOR_PERIOD_MAP:
                period = TENOR_PERIOD_MAP[t_upper]
                mat_date = cal.advance(ql_date, period)
                if mat_date > curve_dates[-1]:
                    curve_dates.append(mat_date)
                    zero_rates.append(rate_val / 100.0)  # Convert % to decimal
        
        if len(curve_dates) < 2:
            raise ValueError("Insufficient tenor points to construct zero curve")
            
        zero_rates[0] = zero_rates[1]  # Anchor spot date
        
        curve = ql.ZeroCurve(
            curve_dates,
            zero_rates,
            dc,
            cal,
            ql.Linear(),
            ql.Continuous,
            ql.Annual
        )
        curve.enableExtrapolation()
        return ql.YieldTermStructureHandle(curve)

    @classmethod
    def compute_forward_slice(
        cls,
        curve: ql.YieldTermStructure,
        start_tenor: str,
        end_tenor: str,
        as_of_date: date,
        day_counter: Optional[ql.DayCounter] = None,
        calendar: Optional[ql.Calendar] = None,
    ) -> float:
        """Calculate annualized forward-forward rate f(T1, T2) using QuantLib."""
        rank1 = _tenor_rank(start_tenor)
        rank2 = _tenor_rank(end_tenor)
        if rank1 >= rank2:
            raise ValueError(f"Start tenor must precede end tenor: {start_tenor} vs {end_tenor}")

        dc = day_counter or ql.Actual365Fixed()
        cal = calendar or ql.Singapore()
        ql_date = ql.Date(as_of_date.day, as_of_date.month, as_of_date.year)

        p1 = TENOR_PERIOD_MAP[start_tenor.upper()]
        p2 = TENOR_PERIOD_MAP[end_tenor.upper()]
        
        d1 = cal.advance(ql_date, p1)
        d2 = cal.advance(ql_date, p2)
        
        df1 = curve.discount(d1)
        df2 = curve.discount(d2)
        
        if df1 <= 0.0 or df2 <= 0.0:
            raise ValueError(f"Non-positive discount factor encountered: df1={df1}, df2={df2}")
            
        tau = dc.yearFraction(d1, d2)
        if tau <= 0.0:
            raise ValueError("Zero or negative day count fraction between dates")
            
        # Annualized discrete compounded forward rate
        fwd_rate = (df1 / df2 - 1.0) / tau
        return float(fwd_rate)

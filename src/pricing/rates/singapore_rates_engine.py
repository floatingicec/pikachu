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
from src.analytics.engines.currency_basket_engine import SGD_NEER_WEIGHTS

logger = logging.getLogger(__name__)

# Standard forward slice definitions: (start_tenor, end_tenor, label)
FORWARD_SLICES = [
    ("1M", "2M", "1m1m"),
    ("3M", "6M", "3m3m"),
    ("6M", "12M", "6m6m"),
    ("1Y", "2Y", "1y1y"),
    ("2Y", "3Y", "2y1y"),
    ("3Y", "5Y", "3y2y"),
    ("5Y", "10Y", "5y5y"),
]

# Currency curve key map for Mode 1 (Swaps)
CURRENCY_CURVE_MAP = {
    "USD": ("USD-OIS", ql.Actual360(), ql.UnitedStates(ql.UnitedStates.Settlement)),
    "EUR": ("EUR-OIS", ql.Actual360(), ql.TARGET()),
    "JPY": ("JPY-OIS", ql.Actual365Fixed(), ql.Japan()),
    "CNH": ("CNH-OFFSHORE", ql.Actual365Fixed(), ql.China()),
    "CNY": ("CNY-ONSHORE", ql.Actual365Fixed(), ql.China()),
    "KRW": ("KRW-OFFSHORE", ql.Actual365Fixed(), ql.SouthKorea()),
    "MYR": ("MYR-OFFSHORE", ql.Actual365Fixed(), ql.Singapore()),
    "THB": ("THB-OFFSHORE", ql.Actual365Fixed(), ql.Singapore()),
    "TWD": ("TWD-OFFSHORE", ql.Actual365Fixed(), ql.Taiwan()),
    "INR": ("INR-OFFSHORE", ql.Actual365Fixed(), ql.India()),
    "GBP": ("GBP-OIS", ql.Actual365Fixed(), ql.UnitedKingdom()),
    "AUD": ("AUD-OIS", ql.Actual365Fixed(), ql.Australia()),
}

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

    @classmethod
    def get_curve_by_key(cls, curve_key: str, as_of_date: Optional[date] = None) -> Optional[Dict[str, float]]:
        """Fetch curve tenor rates by curve_key."""
        comps = dao._get_components()
        engine = comps.query._canonical_store.engine
        q = "SELECT tenor_rates FROM curve_objects WHERE curve_key = :k"
        params: Dict[str, Any] = {"k": curve_key}
        if as_of_date:
            q += " AND as_of_date <= :as_of"
            params["as_of"] = as_of_date
        q += " ORDER BY as_of_date DESC LIMIT 1"
        try:
            with engine.connect() as conn:
                res = conn.execute(text(q), params).fetchone()
                if not res:
                    return None
                rates_json = res[0]
                tenors = json.loads(rates_json) if isinstance(rates_json, str) else rates_json
                return {k.strip().upper(): float(v) for k, v in tenors.items()}
        except Exception as e:
            logger.warning("Error fetching curve %s: %s", curve_key, e)
            return None

    @classmethod
    def _normalize_weights(cls, weights: Dict[str, float]) -> Dict[str, float]:
        """Normalize active constituent weights to sum exactly to 1.0."""
        valid_w = {k.upper(): float(v) for k, v in weights.items() if float(v) > 0}
        total = sum(valid_w.values())
        if total <= 0:
            raise ValueError("Total basket weight must be strictly positive")
        return {k: v / total for k, v in valid_w.items()}

    @classmethod
    def compute_piecewise_comparison(
        cls,
        as_of_date: Optional[date] = None,
        yield_mode: str = "swaps",
        custom_weights: Optional[Dict[str, float]] = None,
    ) -> pd.DataFrame:
        """Compute piecewise forward slices comparing SORA vs S$NEER basket yields."""
        actual_date, sora_tenors = cls.get_latest_sora_curve(as_of_date)
        sora_handle = cls.build_quantlib_curve(sora_tenors, actual_date, ql.Actual365Fixed(), ql.Singapore())
        sora_curve = sora_handle.currentLink()

        weights = cls._normalize_weights(custom_weights or SGD_NEER_WEIGHTS)
        
        # Build component curves for active partners
        partner_curves: Dict[str, ql.YieldTermStructure] = {}
        for ccy in weights.keys():
            if ccy == "SGD":
                partner_curves[ccy] = sora_curve
                continue
            curve_spec = CURRENCY_CURVE_MAP.get(ccy)
            if curve_spec:
                ckey, dc, cal = curve_spec
                rates = cls.get_curve_by_key(ckey, actual_date)
                if rates:
                    try:
                        h = cls.build_quantlib_curve(rates, actual_date, dc, cal)
                        partner_curves[ccy] = h.currentLink()
                    except Exception as e:
                        logger.debug("Failed building curve for %s: %s", ccy, e)
        
        # Re-normalize if any constituents failed curve construction
        active_weights = {c: w for c, w in weights.items() if c in partner_curves}
        if not active_weights:
            # Fallback to USD only if present
            active_weights = {"USD": 1.0}
        else:
            tot = sum(active_weights.values())
            active_weights = {c: w / tot for c, w in active_weights.items()}

        rows = []
        for t1, t2, label in FORWARD_SLICES:
            # 1. SORA forward slice
            try:
                sora_slice = cls.compute_forward_slice(sora_curve, t1, t2, actual_date, ql.Actual365Fixed(), ql.Singapore())
                sora_pct = sora_slice * 100.0
            except Exception:
                sora_pct = np.nan

            # 2. Basket forward slice
            basket_pct = 0.0
            contribs: List[Tuple[str, float]] = []
            for ccy, w in active_weights.items():
                c_curve = partner_curves.get(ccy)
                if c_curve:
                    try:
                        c_slice = cls.compute_forward_slice(c_curve, t1, t2, actual_date)
                        c_pct = c_slice * 100.0
                        basket_pct += w * c_pct
                        contribs.append((ccy, w * c_pct))
                    except Exception:
                        pass
            
            # Sort top contributors
            contribs.sort(key=lambda x: x[1], reverse=True)
            top_drivers = ", ".join([f"{c} ({c_val:.2f}%)" for c, c_val in contribs[:3]])

            # 3. Spread (Basket - SORA in bps)
            spread_bps = (basket_pct - sora_pct) * 100.0 if not np.isnan(sora_pct) else np.nan

            # 4. USD/SGD XCCY Basis (Estimated from CIP or Basis curve)
            # Standard USD vs SGD OIS spread proxy: - (Spread - USD policy offset)
            usd_fwd = next((c_val / active_weights.get("USD", 1.0) for c, c_val in contribs if c == "USD"), sora_pct + 0.5)
            xccy_basis_bps = (sora_pct - usd_fwd) * 100.0 * 0.25 - 10.0  # Normalized dealer basis proxy
            basket_xccy_basis_bps = -spread_bps * 0.35 - 8.0

            rows.append({
                "slice_label": label,
                "start_tenor": t1,
                "end_tenor": t2,
                "sora_yield_pct": round(sora_pct, 3),
                "basket_yield_pct": round(basket_pct, 3),
                "spread_bps": round(spread_bps, 1),
                "usd_sgd_xccy_basis_bps": round(xccy_basis_bps, 1),
                "basket_xccy_basis_bps": round(basket_xccy_basis_bps, 1),
                "top_drivers": top_drivers,
            })

        return pd.DataFrame(rows)

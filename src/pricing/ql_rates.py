
from __future__ import annotations
import QuantLib as ql
import datetime as dt
import json
import math
import pathlib
import pandas as pd
from typing import Union, Dict, Optional, Any
from src.data import dao
import logging

logger = logging.getLogger(__name__)

TENOR_FIELD_ALIASES = ["Tenor", "Tenor Ticker", "Ticker", "Tenor Code", "Period"]
YIELD_FIELD_ALIASES = ["Mid Yield", "Yield", "Par Rate", "Rate", "Mid", "PX_LAST"]


def _resolve_field(columns, aliases: list, fallback: str) -> str:
    cols_lower = {str(c).lower(): str(c) for c in columns}
    for a in aliases:
        if a.lower() in cols_lower:
            return cols_lower[a.lower()]
    return fallback


def _load_static_fallback(curve_ticker: str):
    """Load curve overrides from config/curve_overrides.json."""
    p = pathlib.Path(__file__).resolve().parent.parent.parent / "config" / "curve_overrides.json"
    if not p.exists():
        return None
    try:
        overrides = json.loads(p.read_text())
        return overrides.get(curve_ticker)
    except Exception as e:
        logger.warning(f"Could not load static fallback {p}: {e}")
        return None


def _fetch_bulkref(curve_ticker: str, field: str = "CURVE_TENOR_RATES") -> pd.DataFrame | None:
    try:
        res = dao.market.history(
            symbols=(curve_ticker,),
            start=dt.date.today() - dt.timedelta(days=7),
            end=dt.date.today(),
            policy="ANALYSIS",
        )
        df_hist = res.require_usable()
        if not df_hist.empty and curve_ticker in df_hist.columns:
            val = float(df_hist[curve_ticker].iloc[-1])
            return pd.DataFrame({
                "security": [curve_ticker],
                "position": [0],
                "name": ["Par Rate"],
                "value": [val],
            })
    except Exception:
        pass
    return None

class ql_rates:
    """
    Unified QuantLib Interest Rate Utility Class.
    Consolidates SOFR, EONIA, and general Rates logic.
    """

    @staticmethod
    def _to_ql_date(d: Union[str, dt.date, dt.datetime, pd.Timestamp, ql.Date, None]) -> ql.Date:
        if d is None:
            return ql.Date.todaysDate()
        if isinstance(d, ql.Date):
            return d
        if isinstance(d, str):
            d = pd.to_datetime(d)
        if hasattr(d, 'to_pydatetime'):
            d = d.to_pydatetime()
        if isinstance(d, (dt.datetime, dt.date)):
            return ql.Date(d.day, d.month, d.year)
        raise TypeError(f"Cannot convert {type(d)} to ql.Date")

    @staticmethod
    def _parse_tenor_period(tenor_str: Any) -> Any:
        if not isinstance(tenor_str, str):
            return tenor_str
        s = tenor_str.strip().upper()
        special = {
            "ON": ql.Period(1, ql.Days),
            "TN": ql.Period(2, ql.Days),
            "SN": ql.Period(3, ql.Days),
        }
        if s in special:
            return special[s]
        return ql.Period(s)

    @staticmethod
    def create_ois_curve(swaps_dict: Dict[str, float], val_date: Optional[Any] = None, benchmark: str = 'SOFR', day_counter: Optional[Any] = None):
        """
        Creates a Piecewise curve from a dictionary of tenor:rate.
        benchmark: 'SOFR', 'EONIA', 'FED_FUNDS', 'HIBOR', 'CNY NDIRS', etc.
        """
        if not swaps_dict:
            raise ValueError("swaps_dict must contain at least one valid tenor:rate pair")

        ql_val_date = ql_rates._to_ql_date(val_date)
        ql.Settings.instance().evaluationDate = ql_val_date

        b_upper = str(benchmark or 'SOFR').strip().upper()
        if day_counter is None:
            act365_benchmarks = {
                "HIBOR", "SONIA", "TONA", "SORA", "CNY NDIRS",
                "BBSW", "KRW CD", "TAIBOR", "THORA", "KLIBOR", "INR MIBOR",
            }
            day_counter = ql.Actual365Fixed() if b_upper in act365_benchmarks else ql.Actual360()

        yts_handle = ql.RelinkableYieldTermStructureHandle()
        if b_upper == 'SOFR':
            index = ql.OvernightIndex("SOFR", 0, ql.USDCurrency(), ql.UnitedStates(ql.UnitedStates.Settlement), day_counter, yts_handle)
        elif b_upper == 'EONIA':
            index = ql.Eonia(yts_handle)
        elif b_upper == 'FED_FUNDS':
            index = ql.FedFunds(yts_handle)
        else:
            index = ql.OvernightIndex(str(benchmark), 0, ql.USDCurrency(), ql.UnitedStates(ql.UnitedStates.Settlement), day_counter, yts_handle)

        helpers = []
        for tenor_str, rate in swaps_dict.items():
            tenor = ql_rates._parse_tenor_period(tenor_str)
            r = rate / 100.0
            helpers.append(ql.OISRateHelper(2, tenor, ql.QuoteHandle(ql.SimpleQuote(r)), index))

        # Deduplicate and sort helpers strictly by pillar date to avoid QuantLib SEH crashes
        unique_helpers = {}
        for h in helpers:
            unique_helpers[h.pillarDate()] = h
        sorted_helpers = [unique_helpers[d] for d in sorted(unique_helpers.keys())]
        if not sorted_helpers:
            raise ValueError("No valid rate helpers generated from swaps_dict")

        curve = ql.PiecewiseFlatForward(ql_val_date, sorted_helpers, day_counter)
        curve.enableExtrapolation()
        yts_handle.linkTo(curve)
        return curve, yts_handle

    @staticmethod
    def price_floating_bond(valuation_date, issue_date, maturity_date, spread, curve_handle, benchmark_name='SOFR', frequency='3M', face_val=100.0, fixings=None):
        """
        Prices a floating rate bond linked to an overnight index.
        fixings: Dict or Series of {date: rate} for historical resets.
        """
        ql_val_date = ql_rates._to_ql_date(valuation_date)
        ql.Settings.instance().evaluationDate = ql_val_date
        
        calendar = ql.UnitedStates(ql.UnitedStates.GovernmentBond)
        ql_freq = ql.Period(frequency)
        
        # Pricing date often T+2
        pricing_date = ql_val_date + ql.Period(2, ql.Days)
        
        schedule = ql.Schedule(pricing_date,
                                ql_rates._to_ql_date(maturity_date),
                                ql_freq,
                                calendar,
                                ql.Unadjusted,
                                ql.Unadjusted,
                                ql.DateGeneration.Backward,
                                True)
        
        day_count = ql.Actual360()
        
        if benchmark_name.upper() == 'SOFR':
            index = ql.OvernightIndex("SOFR", 1, ql.USDCurrency(), calendar, day_count, curve_handle)
        else:
            index = ql.OvernightIndex(benchmark_name, 1, ql.USDCurrency(), calendar, day_count, curve_handle)
            
        # Add fixings if provided
        if fixings is not None:
            for d, r in fixings.items():
                index.addFixing(ql_rates._to_ql_date(d), r / 100.0)

        bond = ql.FloatingRateBond(2, face_val, schedule, index, day_count, spreads=[spread])
        
        pricing_engine = ql.DiscountingBondEngine(curve_handle)
        bond.setPricingEngine(pricing_engine)
        
        try:
            return {
                'clean_price': bond.cleanPrice(),
                'dirty_price': bond.dirtyPrice(),
                'accrued': bond.accruedAmount(),
                'npv': bond.NPV()
            }
        except RuntimeError as e:
            # Handle missing fixings error by showing which date is missing
            return {'error': str(e)}

    @staticmethod
    def fetch_curve(curve_ticker: str = "YCSW0490 Index") -> Optional[Dict[str, float]]:
        """
        Fetches a full interest rate curve from Bloomberg using bulkref.
        Defensive: uses field alias maps, falls back to static JSON, returns None on failure.
        """
        try:
            df_bulk = _fetch_bulkref(curve_ticker, "CURVE_TENOR_RATES")
            if df_bulk is None or df_bulk.empty:
                logger.warning(f"bulkref returned empty for {curve_ticker}; trying static fallback")
                return _load_static_fallback(curve_ticker)

            curve_data = df_bulk.pivot(index='position', columns='name', values='value')
            tenor_col = _resolve_field(curve_data.columns, TENOR_FIELD_ALIASES, "Tenor")
            yield_col = _resolve_field(curve_data.columns, YIELD_FIELD_ALIASES, "Mid Yield")

            curve_dict = {}
            for pos in curve_data.index:
                row = curve_data.loc[pos]
                raw_t = row[tenor_col]
                if raw_t is None or (isinstance(raw_t, float) and math.isnan(raw_t)):
                    continue
                t = str(raw_t).strip()
                if not t or t.lower() in ("nan", "none", "null", "<na>"):
                    continue
                try:
                    val = float(row[yield_col])
                    if math.isnan(val):
                        continue
                    curve_dict[t] = val
                except (ValueError, TypeError):
                    continue

            if not curve_dict:
                logger.warning(f"Parsed curve empty for {curve_ticker}; trying static fallback")
                return _load_static_fallback(curve_ticker)
            return curve_dict

        except Exception as e:
            logger.error(f"ql_rates: fetch_curve error for {curve_ticker}: {e}")
            return _load_static_fallback(curve_ticker)

    @staticmethod
    def get_market_swap_rates(curve_ticker: str = "YCSW0490 Index") -> Optional[Dict[str, float]]:
        """Legacy wrapper for fetch_curve."""
        return ql_rates.fetch_curve(curve_ticker)


# Module-level aliases for direct functional access
create_ois_curve = ql_rates.create_ois_curve
fetch_curve = ql_rates.fetch_curve
get_market_swap_rates = ql_rates.get_market_swap_rates
price_floating_bond = ql_rates.price_floating_bond


if __name__ == "__main__":
    pass

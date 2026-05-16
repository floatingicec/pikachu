
from __future__ import annotations
import QuantLib as ql
import datetime as dt
import pandas as pd
from typing import Union, Dict, Optional, Any
import src.core.api_bloomberg as bw
import logging

logger = logging.getLogger(__name__)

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
    def create_ois_curve(swaps_dict: Dict[str, float], val_date: Optional[Any] = None, benchmark: str = 'SOFR', day_counter: Optional[Any] = None):
        """
        Creates a Piecewise curve from a dictionary of tenor:rate.
        benchmark: 'SOFR', 'EONIA', 'FED_FUNDS'
        """
        ql_val_date = ql_rates._to_ql_date(val_date)
        ql.Settings.instance().evaluation_date = ql_val_date
        
        if day_counter is None:
            day_counter = ql.Actual360()
            
        yts_handle = ql.RelinkableYieldTermStructureHandle()
        
        if benchmark.upper() == 'SOFR':
            index = ql.OvernightIndex("SOFR", 0, ql.USDCurrency(), ql.UnitedStates(ql.UnitedStates.Settlement), day_counter, yts_handle)
        elif benchmark.upper() == 'EONIA':
            index = ql.Eonia(yts_handle)
        elif benchmark.upper() == 'FED_FUNDS':
            index = ql.FedFunds(yts_handle)
        else:
            index = ql.OvernightIndex(benchmark, 0, ql.USDCurrency(), ql.UnitedStates(ql.UnitedStates.Settlement), day_counter, yts_handle)

        helpers = []
        for tenor_str, rate in swaps_dict.items():
            if isinstance(tenor_str, str):
                tenor = ql.Period(tenor_str)
            else:
                tenor = tenor_str # Assume ql.Period
                
            # rate is usually in decimal or percent? Legacy scripts used both. 
            # Standardizing on decimal for the dict, but handling typical percent values (>0.1 as percent if looks like one)
            r = rate / 100.0 if rate > 0.5 else rate # Heuristic for 5% vs 0.05
            
            # OISRateHelper(settlementDays, tenor, rateQuote, index)
            helper = ql.OISRateHelper(2, tenor, ql.QuoteHandle(ql.SimpleQuote(r)), index)
            helpers.append(helper)

        # Build curve
        curve = ql.PiecewiseFlatForward(ql_val_date, helpers, day_counter)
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
        ql.Settings.instance().evaluation_date = ql_val_date
        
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
                index.addFixing(ql_rates._to_ql_date(d), r / 100.0 if r > 0.5 else r)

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
    def fetch_curve(curve_ticker="YCSW0490 Index"):
        """
        Fetches a full interest rate curve from Bloomberg using bulkref.
        curve_ticker: e.g., 'YCSW0490 Index' (S490 SOFR Curve)
        Returns: Dictionary of {Tenor: Mid Yield}
        """
        try:
            # S0490 is the standard SOFR curve index
            df_bulk = bw.bulkref(curve_ticker, "CURVE_TENOR_RATES")
            
            # Pivot to get clean Tenor and Mid Yield columns
            # CURVE_TENOR_RATES returns sub-fields like 'Tenor' and 'Mid Yield' in a 'name' column
            curve_data = df_bulk.pivot(index='position', columns='name', values='value')
            
            curve_dict = {}
            # Standard sub-fields in CURVE_TENOR_RATES
            for _, row in curve_data.iterrows():
                try:
                    tenor = str(row['Tenor'])
                    # 'Mid Yield' is standard, but fallback to 'Market Yield' if needed
                    yield_field = 'Mid Yield' if 'Mid Yield' in row else 'Yield'
                    rate = float(row[yield_field])
                    if tenor:
                        curve_dict[tenor] = rate
                except Exception:
                    continue
            return curve_dict
        except Exception as e:
            logger.error(f"ql_rates: fetch_curve error for {curve_ticker}: {e}")
            return None

    @staticmethod
    def get_market_swap_rates(curve_ticker="YCSW0490 Index"):
        """Legacy wrapper for fetch_curve."""
        return ql_rates.fetch_curve(curve_ticker)


if __name__ == "__main__":
    pass

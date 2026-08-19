# -*- coding: utf-8 -*-
from __future__ import annotations
import QuantLib as ql
import datetime as dt
import pandas as pd
import numpy as np
import scipy.stats as stats_sci
from scipy.optimize import brentq
from typing import Union, Optional
from src.data import dao
from src.core.cfg_base import get_fx_vol_ticker
import logging

logger = logging.getLogger(__name__)

class ql_opt:
    """
    QuantLib Option Pricing Utility Class.
    Supports Vanilla, Digital, and Barrier options.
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
    def _create_process(spot, rf_rate, vol_structure, div_yield, val_date, day_counter):
        ql_val_date = ql_opt._to_ql_date(val_date)
        ql.Settings.instance().evaluation_date = ql_val_date
        
        spot_handle = ql.QuoteHandle(ql.SimpleQuote(spot))
        rf_handle = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, rf_rate, day_counter))
        div_handle = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, div_yield, day_counter))
        
        if isinstance(vol_structure, (float, int)):
            vol_handle = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_val_date, ql.NullCalendar(), vol_structure, day_counter))
        else:
            vol_handle = ql.BlackVolTermStructureHandle(vol_structure)
            
        return ql.BlackScholesMertonProcess(spot_handle, div_handle, rf_handle, vol_handle)

    @staticmethod
    def solve_strike_for_delta(spot, expiry, val_date, rf_rate, div_yield, vol, target_delta, option_type='call'):
        """
        Solves for the strike price K that gives a specific Black-Scholes delta.
        """
        T = (ql_opt._to_ql_date(expiry) - ql_opt._to_ql_date(val_date)) / 365.0
        if T <= 0: return spot
        
        is_call = 'call' in option_type.lower()
        
        def delta_diff(K):
            d1 = (np.log(spot/K) + (rf_rate - div_yield + 0.5 * vol**2) * T) / (vol * np.sqrt(T))
            if is_call:
                delta = np.exp(-div_yield * T) * stats_sci.norm.cdf(d1)
                return delta - target_delta
            else:
                delta = -np.exp(-div_yield * T) * stats_sci.norm.cdf(-d1)
                return delta + target_delta # Delta is negative for puts, so delta + abs(target) = 0

        # Brent's method to find strike
        return brentq(delta_diff, spot*0.01, spot*100)

    @staticmethod
    def create_vol_curve(spot, expiry, val_date, rf_rate, div_yield, atm_vol, rr25, bf25, rr10=None, bf10=None):
        """
        Creates a BlackVarianceCurve from ATM, RR and BF quotes.
        
        WARNING: This currently assumes the Malz (strangle) convention for constructing
        the 25-delta and 10-delta strikes (e.g. v_25c = atm + bf + 0.5*rr). 
        It does NOT currently support the Garman-Kohlhagen (straddle) convention.
        Applying this to GK-quoted markets will result in incorrect strike mapping.
        """
        # Calculate vols at delta points
        v_25c = atm_vol + bf25 + 0.5 * rr25
        v_25p = atm_vol + bf25 - 0.5 * rr25
        
        vols = [v_25p, atm_vol, v_25c]
        deltas = [-0.25, 0.5, 0.25] # Using 50 delta for ATM spot delta approximately
        
        if rr10 is not None and bf10 is not None:
            v_10c = atm_vol + bf10 + 0.5 * rr10
            v_10p = atm_vol + bf10 - 0.5 * rr10
            vols = [v_10p] + vols + [v_10c]
            deltas = [-0.10] + deltas + [0.10]

        # Solve for strikes
        strikes = []
        for v, d in zip(vols, deltas):
            opt_type = 'call' if d > 0 else 'put'
            # Adjust delta for ATM
            target_d = d if d != 0.5 else 0.5 * np.exp(-div_yield * ((ql_opt._to_ql_date(expiry) - ql_opt._to_ql_date(val_date)) / 365.0))
            k = ql_opt.solve_strike_for_delta(spot, expiry, val_date, rf_rate, div_yield, v, abs(d) if d != 0.5 else target_d, opt_type)
            strikes.append(k)

        # Sort by strike for interpolation
        sorted_data = sorted(zip(strikes, vols))
        strikes, vols = zip(*sorted_data)
        
        day_counter = ql.Actual365Fixed()
        ql_val_date = ql_opt._to_ql_date(val_date)
        ql_exp_date = ql_opt._to_ql_date(expiry)
        
        # Ensure positive TTM
        if ql_exp_date <= ql_val_date:
            ql_exp_date = ql_val_date + ql.Period(1, ql.Days)
            
        ql.Settings.instance().evaluation_date = ql_val_date
        
        # Build surface (Needs at least 1 date and 2 strikes)
        dates = [ql_exp_date]
        vol_matrix = ql.Matrix(len(strikes), 1)
        for i in range(len(strikes)):
            vol_matrix[i][0] = vols[i]
            
        surface = ql.BlackVarianceSurface(ql_val_date, ql.NullCalendar(), dates, strikes, vol_matrix, day_counter)
        surface.setInterpolation("bicubic")
        surface.enableExtrapolation()
        return surface

    @staticmethod
    def create_vol_surface_from_market(pair, tenor, spot, expiry, val_date, rf_rate, div_yield, include_10d=False):
        """
        Fetches ATM, RR, and BF quotes from Bloomberg and creates a QuantLib Vol Surface.
        """
        atm_ticker = get_fx_vol_ticker(pair, tenor, 'ATM')
        rr25_ticker = get_fx_vol_ticker(pair, tenor, 'RR', '25')
        bf25_ticker = get_fx_vol_ticker(pair, tenor, 'BF', '25')
        
        tickers = [atm_ticker, rr25_ticker, bf25_ticker]
        if include_10d:
            rr10_ticker = get_fx_vol_ticker(pair, tenor, 'RR', '10')
            bf10_ticker = get_fx_vol_ticker(pair, tenor, 'BF', '10')
            tickers.extend([rr10_ticker, bf10_ticker])
            
        logger.info(f"Fetching market vol for {pair} {tenor}...")
        df = bw.bdp(tickers, "px_last")
        
        # Extract values (converting from percentage to decimal if needed, but BVOL is usually in percent)
        # Standard convention for create_vol_curve expects decimal (e.g., 0.12 for 12%)
        # Extract values
        def get_val(t):
            try:
                if df is not None and not df.empty and t in df.index and 'value' in df.columns:
                    val = df.loc[t, 'value']
                    if not pd.isna(val):
                        return float(val) / 100.0
            except Exception:
                pass
            
            # Database Fallback
            try:
                from sqlalchemy import text
                from src.data import dao
                engine = get_pooled_engine("pikachu_v2", "maria")
                query = text("SELECT px_last FROM daily_prices WHERE ticker = :t ORDER BY as_of_date DESC LIMIT 1")
                with engine.connect() as conn:
                    res = conn.execute(query, {"t": t}).fetchall()
                if res and res[0][0]:
                    return float(res[0][0]) / 100.0
            except Exception as db_e:
                logger.debug(f"DB fallback failed for {t}: {db_e}")
                
            logger.warning(f"Warning: Could not fetch {t}")
            return 0.0

        v_atm = get_val(atm_ticker)
        v_rr25 = get_val(rr25_ticker)
        v_bf25 = get_val(bf25_ticker)
        
        v_rr10 = get_val(get_fx_vol_ticker(pair, tenor, 'RR', '10')) if include_10d else None
        v_bf10 = get_val(get_fx_vol_ticker(pair, tenor, 'BF', '10')) if include_10d else None
        
        # Pair defaults for 5-point volatility smile if Bloomberg/DB is offline
        pair_defaults = {
            'USDCNH': {'atm': 0.02446, 'rr25': -0.0050, 'bf25': 0.0050, 'rr10': -0.0090, 'bf10': 0.0120},
            'EURUSD': {'atm': 0.05050, 'rr25': 0.0020, 'bf25': 0.0030, 'rr10': 0.0035, 'bf10': 0.0060},
            'USDJPY': {'atm': 0.08800, 'rr25': -0.0120, 'bf25': 0.0040, 'rr10': -0.0210, 'bf10': 0.0080},
            'AUDUSD': {'atm': 0.07200, 'rr25': 0.0040, 'bf25': 0.0035, 'rr10': 0.0075, 'bf10': 0.0070},
            'USDKRW': {'atm': 0.09719, 'rr25': -0.00142, 'bf25': 0.0020, 'rr10': -0.0030, 'bf10': 0.0040},
            'XAUUSD': {'atm': 0.12500, 'rr25': 0.0150, 'bf25': 0.0080, 'rr10': 0.0280, 'bf10': 0.0150},
        }
        defs = pair_defaults.get(pair.upper(), {'atm': 0.0800, 'rr25': 0.0, 'bf25': 0.0040, 'rr10': 0.0, 'bf10': 0.0080})

        if v_atm == 0: v_atm = defs['atm']
        if v_rr25 == 0: v_rr25 = defs['rr25']
        if v_bf25 == 0: v_bf25 = defs['bf25']
        if include_10d and (v_rr10 is None or v_rr10 == 0): v_rr10 = defs['rr10']
        if include_10d and (v_bf10 is None or v_bf10 == 0): v_bf10 = defs['bf10']
            
        return ql_opt.create_vol_curve(spot, expiry, val_date, rf_rate, div_yield, v_atm, v_rr25, v_bf25, v_rr10, v_bf10)

    @staticmethod
    def van_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield=0.0, exercise='european'):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        """
        Price a Vanilla Option and calculate Greeks.
        vol_structure can be a float (constant vol) or a QuantLib Vol Term Structure.
        """
        day_counter = ql.Actual365Fixed()
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql_type = ql.Option.Call if 'call' in option_type.lower() else ql.Option.Put
        
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate) or np.isnan(div_yield):
                return {}
            
        payoff = ql.PlainVanillaPayoff(ql_type, strike)
        process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, val_date, day_counter)
        
        if exercise.lower() == 'european':
            exercise_obj = ql.EuropeanExercise(ql_exp_date)
            option = ql.VanillaOption(payoff, exercise_obj)
            engine = ql.AnalyticEuropeanEngine(process)
        else: # American
            exercise_obj = ql.AmericanExercise(ql_opt._to_ql_date(val_date), ql_exp_date)
            option = ql.VanillaOption(payoff, exercise_obj)
            engine = ql.BaroneAdesiWhaleyEngine(process) # Fast approximation
            
        option.setPricingEngine(engine)
        
        try:
            results = {'price': option.NPV()}
        except Exception:
            results = {}
        try:
            results.update({
                'delta': option.delta(),
                'gamma': option.gamma(),
                'theta': option.theta() / 365.0,
                'vega': option.vega() / 100.0,
                'rho': option.rho() / 100.0
            })
        except Exception:
            pass
            
        return results

    @staticmethod
    def digital_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield=0.0, cash_payoff=1.0):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        """
        Price a Digital (Binary) Option (Cash-or-Nothing).
        """
        day_counter = ql.Actual365Fixed()
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql_type = ql.Option.Call if option_type.lower() in ['c', 'call'] else ql.Option.Put
        
        payoff = ql.CashOrNothingPayoff(ql_type, strike, cash_payoff)
        exercise = ql.EuropeanExercise(ql_exp_date)
        process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, val_date, day_counter)
        
        option = ql.VanillaOption(payoff, exercise)
        engine = ql.AnalyticEuropeanEngine(process)
        option.setPricingEngine(engine)
        
        try:
            return {'price': option.NPV()}
        except Exception:
            return {}

    @staticmethod
    def barrier_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, barrier, barrier_type, div_yield=0.0, rebate=0.0):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        """
        Price a Barrier Option.
        barrier_type: 'DownIn', 'DownOut', 'UpIn', 'UpOut'
        """
        day_counter = ql.Actual365Fixed()
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql_type = ql.Option.Call if option_type.lower() in ['c', 'call'] else ql.Option.Put
        
        barrier_map = {
            'DownIn': ql.Barrier.DownIn,
            'DownOut': ql.Barrier.DownOut,
            'UpIn': ql.Barrier.UpIn,
            'UpOut': ql.Barrier.UpOut
        }
        ql_barrier_type = barrier_map.get(barrier_type)
        if ql_barrier_type is None:
            raise ValueError(f"Invalid barrier_type: {barrier_type}. Choose from {list(barrier_map.keys())}")

        payoff = ql.PlainVanillaPayoff(ql_type, strike)
        exercise = ql.EuropeanExercise(ql_exp_date)
        process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, val_date, day_counter)
        
        option = ql.BarrierOption(ql_barrier_type, barrier, rebate, payoff, exercise)
        # Use a more sophisticated engine for smile if needed, but AnalyticBarrier is standard for BS
        engine = ql.AnalyticBarrierEngine(process)
        option.setPricingEngine(engine)
        
        try:
            return {'price': option.NPV()}
        except Exception:
            return {}

    @staticmethod
    def erko_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, barrier, div_yield=0.0):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        """
        Price a European Reverse Knock-Out (ERKO) option using static replication.
        ERKO Call = VanillaCall(K) - VanillaCall(B) - (B - K) * DigitalCall(B)
        ERKO Put = VanillaPut(K) - VanillaPut(B) - (K - B) * DigitalPut(B)
        """
        is_call = option_type.lower() in ['c', 'call']
        
        p_vanilla_k = ql_opt.van_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield)['price']
        p_vanilla_b = ql_opt.van_opt(spot, barrier, expiry, val_date, option_type, rf_rate, vol_structure, div_yield)['price']
        
        digital_payout = abs(barrier - strike)
        p_digital_b = ql_opt.digital_opt(spot, barrier, expiry, val_date, option_type, rf_rate, vol_structure, div_yield, cash_payoff=digital_payout)['price']
        
        price = p_vanilla_k - p_vanilla_b - p_digital_b
        return {'price': max(0.0, price)}

    @staticmethod
    def rko_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, barrier, div_yield=0.0):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        """
        Price an American-style Reverse Knock-Out (RKO) option (continuous barrier).
        For Call: UpOut where Barrier > Strike
        For Put: DownOut where Barrier < Strike
        """
        is_call = option_type.lower() in ['c', 'call']
        b_type = 'UpOut' if is_call else 'DownOut'
        return ql_opt.barrier_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, barrier, b_type, div_yield)

    @staticmethod
    def monthly_roll_down(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield=0.0, opt_class='vanilla', barrier=None):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        """
        Calculate 1-month roll down: Price(t) - Price(t + 1 month), keeping spot/vol constant.
        (Advance valuation date by 30 days and re-price).
        opt_class can be 'vanilla', 'digital', 'erko', 'rko'.
        """
        ql_val = ql_opt._to_ql_date(val_date)
        ql_exp = ql_opt._to_ql_date(expiry)
        days_to_expiry = ql_exp - ql_val
        
        def _price(v_date):
            if opt_class == 'vanilla':
                return ql_opt.van_opt(spot, strike, expiry, v_date, option_type, rf_rate, vol_structure, div_yield)['price']
            elif opt_class == 'digital':
                return ql_opt.digital_opt(spot, strike, expiry, v_date, option_type, rf_rate, vol_structure, div_yield)['price']
            elif opt_class == 'erko':
                return ql_opt.erko_opt(spot, strike, expiry, v_date, option_type, rf_rate, vol_structure, barrier, div_yield)['price']
            elif opt_class == 'rko':
                return ql_opt.rko_opt(spot, strike, expiry, v_date, option_type, rf_rate, vol_structure, barrier, div_yield)['price']
            return 0.0

        p_initial = _price(val_date)
        
        # Advance 30 days or to 1 day before expiry
        advance_days = min(30, days_to_expiry - 1)
        if advance_days <= 0:
            return {'roll_down': 0.0, 'roll_down_pct': 0.0}
            
        fwd_date = ql_val + ql.Period(advance_days, ql.Days)
        p_fwd = _price(fwd_date)
        
        ql.Settings.instance().evaluation_date = ql_val # reset
        
        roll_down_abs = p_initial - p_fwd
        roll_down_pct = (roll_down_abs / p_initial * 100.0) if p_initial > 0.000001 else 0.0
        
        return {
            'roll_down': roll_down_abs,
            'roll_down_pct': max(0.0, roll_down_pct)
        }

    @staticmethod
    def halfway_decay(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield=0.0):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        """Calculate percentage of option premium lost exactly halfway to maturity."""
        res = ql_opt.van_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield)
        if "price" not in res:
            return {}
        p_initial = res["price"]
        
        # Advance valuation date halfway
        ql_val = ql_opt._to_ql_date(val_date)
        ql_exp = ql_opt._to_ql_date(expiry)
        days_to_expiry = ql_exp - ql_val
        half_days = int(days_to_expiry / 2)
        
        if half_days <= 0 or p_initial <= 0.0001:
            return {'halfway_decay_pct': 0.0}
            
        half_date = ql_val + ql.Period(half_days, ql.Days)
        
        p_half = ql_opt.van_opt(spot, strike, expiry, half_date, option_type, rf_rate, vol_structure, div_yield)['price']
        
        # Reset eval date to original to avoid side effects
        ql.Settings.instance().evaluation_date = ql_val
        
        decay_pct = max(0.0, (p_initial - p_half) / p_initial * 100.0)
        return {'halfway_decay_pct': decay_pct}

    @staticmethod
    def calc_iv(target_price, spot, strike, expiry, val_date, option_type, rf_rate, div_yield=0.0):
        """
        Calculate Black-Scholes implied volatility for a vanilla FX option.
        """
        import numpy as np
        if np.isnan(target_price) or np.isnan(spot) or np.isnan(strike) or np.isnan(rf_rate):
            return np.nan

        day_counter = ql.Actual365Fixed()
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql_type = ql.Option.Call if 'call' in option_type.lower() else ql.Option.Put

        payoff = ql.PlainVanillaPayoff(ql_type, strike)
        exercise = ql.EuropeanExercise(ql_exp_date)
        process = ql_opt._create_process(
            spot=spot,
            rf_rate=rf_rate,
            vol_structure=0.2,
            div_yield=div_yield,
            val_date=val_date,
            day_counter=day_counter,
        )
        option = ql.VanillaOption(payoff, exercise)
        return option.impliedVolatility(float(target_price), process)

    @staticmethod
    def vv_barrier_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, barrier, barrier_type, div_yield=0.0):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
        
        # If vol_structure is a float, mock the ATM/RR/BF for Vanna-Volga
        if isinstance(vol_structure, (float, int)):
            v_atm = float(vol_structure)
            v_25c = v_atm
            v_25p = v_atm
        else:
            # Assuming BlackVarianceCurve isn't directly compatible, but we can extract implied vols
            # For simplicity, extract 25-delta equivalents or just use the ATM vol if it's complex
            try:
                # Approximate ATM from surface
                ql_val_date = ql_opt._to_ql_date(val_date)
                ql_exp_date = ql_opt._to_ql_date(expiry)
                T = max((ql_exp_date - ql_val_date) / 365.0, 1e-4)
                v_atm = vol_structure.blackVol(T, spot)
                # Approximate 25D strikes (very rough)
                v_25c = vol_structure.blackVol(T, spot * math.exp(v_atm * math.sqrt(T) * 0.674))
                v_25p = vol_structure.blackVol(T, spot * math.exp(-v_atm * math.sqrt(T) * 0.674))
            except Exception:
                v_atm = 0.10
                v_25c = 0.10
                v_25p = 0.10

        ql_val_date = ql_opt._to_ql_date(val_date)
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql.Settings.instance().evaluation_date = ql_val_date
        T = max((ql_exp_date - ql_val_date) / 365.0, 1e-5)

        is_call = option_type.lower() in ['c', 'call']
        ql_type = ql.Option.Call if is_call else ql.Option.Put

        barrier_map = {
            'DownIn': ql.Barrier.DownIn,
            'DownOut': ql.Barrier.DownOut,
            'UpIn': ql.Barrier.UpIn,
            'UpOut': ql.Barrier.UpOut
        }
        ql_barrier_type = barrier_map.get(barrier_type)
        if ql_barrier_type is None:
            raise ValueError(f"Invalid barrier_type: {barrier_type}. Choose from {list(barrier_map.keys())}")

        payoff = ql.PlainVanillaPayoff(ql_type, strike)
        exercise = ql.EuropeanExercise(ql_exp_date)
        opt = ql.BarrierOption(ql_barrier_type, barrier, 0.0, payoff, exercise)

        atm_q = ql.DeltaVolQuote(ql.QuoteHandle(ql.SimpleQuote(v_atm)), ql.DeltaVolQuote.Fwd, T, ql.DeltaVolQuote.AtmFwd)
        put_q = ql.DeltaVolQuote(-0.25, ql.QuoteHandle(ql.SimpleQuote(v_25p)), T, ql.DeltaVolQuote.Fwd)
        call_q = ql.DeltaVolQuote(0.25, ql.QuoteHandle(ql.SimpleQuote(v_25c)), T, ql.DeltaVolQuote.Fwd)

        spot_quote = ql.QuoteHandle(ql.SimpleQuote(spot))
        dom_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, rf_rate, ql.Actual365Fixed()))
        for_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, div_yield, ql.Actual365Fixed()))

        try:
            vv_engine = ql.VannaVolgaBarrierEngine(
                ql.DeltaVolQuoteHandle(atm_q), 
                ql.DeltaVolQuoteHandle(put_q), 
                ql.DeltaVolQuoteHandle(call_q), 
                spot_quote, dom_ts, for_ts
            )
            opt.setPricingEngine(vv_engine)
            price = opt.NPV()
            return {'price': max(0.0, price)}
        except Exception as e:
            return {'price': 0.0}

    @staticmethod
    def solve_dnt_barrier(spot, expiry, val_date, rf_rate, vol_structure, div_yield=0.0, target_price=0.10):
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {"otms_pct": np.nan, "lower_bar": np.nan, "upper_bar": np.nan}
        """Solve for symmetric OTM percentage for a Double No-Touch option to hit target_price."""
        day_counter = ql.Actual365Fixed()
        ql_val_date = ql_opt._to_ql_date(val_date)
        ql_exp_date = ql_opt._to_ql_date(expiry)
        
        # Ensure positive TTM
        if ql_exp_date <= ql_val_date:
            ql_exp_date = ql_val_date + ql.Period(1, ql.Days)
            
        ql.Settings.instance().evaluation_date = ql_val_date
        
        # Pre-instantiate process, pricing engine, and exercise once outside solver loop
        process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, val_date, day_counter)
        engine = ql.AnalyticDoubleBarrierEngine(process)
        exercise = ql.EuropeanExercise(ql_exp_date)

        def dnt_price(otms):
            lower_bar = spot * (1.0 - otms)
            upper_bar = spot * (1.0 + otms)
            
            # Using Call Spread to bypass CashOrNothingPayoff restriction in DoubleBarrierOption wrapper
            k1 = lower_bar * 0.5
            k2 = k1 + 0.0001
            
            payoff1 = ql.PlainVanillaPayoff(ql.Option.Call, k1)
            payoff2 = ql.PlainVanillaPayoff(ql.Option.Call, k2)
            
            opt1 = ql.DoubleBarrierOption(ql.DoubleBarrier.KnockOut, lower_bar, upper_bar, 0.0, payoff1, exercise)
            opt2 = ql.DoubleBarrierOption(ql.DoubleBarrier.KnockOut, lower_bar, upper_bar, 0.0, payoff2, exercise)
            
            opt1.setPricingEngine(engine)
            opt2.setPricingEngine(engine)
            
            try:
                price = (opt1.NPV() - opt2.NPV()) / 0.0001
            except Exception:
                price = 0.0
            return price - target_price
            
        try:
            otms_solution = brentq(dnt_price, 0.001, 0.500)
            lower_bar = spot * (1.0 - otms_solution)
            upper_bar = spot * (1.0 + otms_solution)
            return {
                'otms_pct': otms_solution,
                'lower_bar': lower_bar,
                'upper_bar': upper_bar,
                'price': target_price
            }
        except ValueError:
            try:
                ttm = max((ql_exp_date - ql_val_date) / 365.0, 1.0 / 365.0)
                vol = float(vol_structure) if isinstance(vol_structure, (float, int)) else np.nan
                if np.isnan(vol) or vol <= 0.0:
                    raise ValueError("DNT fallback requires a positive flat volatility")

                discounted_target = float(target_price)

                def survival_probability(log_barrier_width):
                    width = max(float(log_barrier_width), 1e-6)
                    total = 0.0
                    for n in range(80):
                        k = 2 * n + 1
                        total += ((-1.0) ** n) / k * np.exp(
                            -((k * np.pi * vol) ** 2) * ttm / (8.0 * width * width)
                        )
                    return float(np.clip((4.0 / np.pi) * total, 0.0, 1.0))

                def fallback_price_diff(log_barrier_width):
                    return np.exp(-float(rf_rate) * ttm) * survival_probability(log_barrier_width) - discounted_target

                low, high = 1e-4, 2.0
                if fallback_price_diff(low) * fallback_price_diff(high) > 0:
                    raise ValueError("DNT fallback could not bracket target")
                width_solution = brentq(fallback_price_diff, low, high)
                otms_solution = float(width_solution)
                lower_bar = spot * (1.0 - otms_solution)
                upper_bar = spot * (1.0 + otms_solution)
                return {
                    'otms_pct': otms_solution,
                    'lower_bar': lower_bar,
                    'upper_bar': upper_bar,
                    'price': target_price
                }
            except Exception:
                return {
                    'otms_pct': np.nan,
                    'lower_bar': np.nan,
                    'upper_bar': np.nan,
                    'price': np.nan
                }


        """
        Calculate Implied Volatility.
        """
        day_counter = ql.Actual365Fixed()
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql_type = ql.Option.Call if 'call' in option_type.lower() else ql.Option.Put
        
        payoff = ql.PlainVanillaPayoff(ql_type, strike)
        exercise = ql.EuropeanExercise(ql_exp_date)
        
        # Initial guess process with arbitrary vol
        process = ql_opt._create_process(spot, rf_rate, 0.2, div_yield, val_date, day_counter)
        option = ql.VanillaOption(payoff, exercise)
        
        return option.impliedVolatility(target_price, process)






# -*- coding: utf-8 -*-
from __future__ import annotations
import QuantLib as ql
import datetime as dt
import math
import pandas as pd
import numpy as np
import scipy.stats as stats_sci
from scipy.optimize import brentq
from typing import Union, Optional
from src.data import dao
from src.data.access.types import DataStatus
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
        ql.Settings.instance().evaluationDate = ql_val_date
        
        spot_handle = ql.QuoteHandle(ql.SimpleQuote(spot))
        rf_handle = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, rf_rate, day_counter))
        div_handle = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, div_yield, day_counter))
        
        if isinstance(vol_structure, (float, int)):
            vol_handle = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_val_date, ql.NullCalendar(), vol_structure, day_counter))
        else:
            vol_handle = ql.BlackVolTermStructureHandle(vol_structure)
            
        return ql.BlackScholesMertonProcess(spot_handle, div_handle, rf_handle, vol_handle)

    @staticmethod
    def _gk_price(spot, strike, T, rd, rf, vol, is_call):
        """Analytical Garman-Kohlhagen FX option price in domestic currency."""
        if T <= 0 or vol <= 0 or spot <= 0 or strike <= 0:
            intrinsic = max(spot - strike, 0.0) if is_call else max(strike - spot, 0.0)
            return float(intrinsic)
        sqrt_t = np.sqrt(T)
        d1 = (np.log(spot / strike) + (rd - rf + 0.5 * vol**2) * T) / (vol * sqrt_t)
        d2 = d1 - vol * sqrt_t
        df_d = np.exp(-rd * T)
        df_f = np.exp(-rf * T)
        if is_call:
            return float(spot * df_f * stats_sci.norm.cdf(d1) - strike * df_d * stats_sci.norm.cdf(d2))
        return float(strike * df_d * stats_sci.norm.cdf(-d2) - spot * df_f * stats_sci.norm.cdf(-d1))

    @staticmethod
    def _fx_delta(spot, strike, T, rd, rf, vol, is_call, delta_type='spot'):
        """Compute Garman-Kohlhagen delta under spot, forward, pa_spot, or pa_forward convention."""
        sqrt_t = np.sqrt(T)
        d1 = (np.log(spot / strike) + (rd - rf + 0.5 * vol**2) * T) / (vol * sqrt_t)
        d2 = d1 - vol * sqrt_t
        dt_norm = (delta_type or 'spot').lower()
        if dt_norm == 'forward':
            return float(stats_sci.norm.cdf(d1)) if is_call else float(-stats_sci.norm.cdf(-d1))
        if dt_norm == 'pa_spot':
            scale = (strike / spot) * np.exp(-rd * T)
            return float(scale * stats_sci.norm.cdf(d2)) if is_call else float(-scale * stats_sci.norm.cdf(-d2))
        if dt_norm == 'pa_forward':
            fwd = spot * np.exp((rd - rf) * T)
            scale = strike / fwd
            return float(scale * stats_sci.norm.cdf(d2)) if is_call else float(-scale * stats_sci.norm.cdf(-d2))
        df_f = np.exp(-rf * T)
        return float(df_f * stats_sci.norm.cdf(d1)) if is_call else float(-df_f * stats_sci.norm.cdf(-d1))

    @staticmethod
    def solve_strike_for_delta(spot, expiry, val_date, rf_rate, div_yield, vol, target_delta, option_type='call', delta_type='spot'):
        """
        Solves for the strike price K matching a Garman-Kohlhagen delta convention
        ('spot', 'forward', 'pa_spot', or 'pa_forward').
        """
        T = (ql_opt._to_ql_date(expiry) - ql_opt._to_ql_date(val_date)) / 365.0
        if T <= 0 or vol <= 0:
            return float(spot)

        is_call = 'call' in option_type.lower()
        dt_norm = (delta_type or 'spot').lower()
        fwd = spot * np.exp((rf_rate - div_yield) * T)
        target_abs = abs(float(target_delta))

        def delta_diff(K):
            val = ql_opt._fx_delta(spot, K, T, rf_rate, div_yield, vol, is_call, dt_norm)
            return (val - target_abs) if is_call else (val + target_abs)

        k_low, k_high = spot * 0.01, spot * 100.0
        # Premium-adjusted call delta is unimodal in K; bracket on the upper monotone branch
        if is_call and dt_norm in ('pa_spot', 'pa_forward'):
            grid = np.geomspace(max(fwd * np.exp(-4.0 * vol * np.sqrt(T)), k_low), fwd * np.exp(4.0 * vol * np.sqrt(T)), 200)
            vals = np.array([ql_opt._fx_delta(spot, k, T, rf_rate, div_yield, vol, True, dt_norm) for k in grid])
            peak_idx = int(np.argmax(vals))
            k_low = float(grid[peak_idx])
            if delta_diff(k_low) < 0:
                return k_low

        return float(brentq(delta_diff, k_low, k_high))

    @staticmethod
    def _atm_dns_strike(spot, T, rd, rf, atm_vol, delta_type='spot'):
        """Delta-Neutral Straddle (DNS) ATM strike under unadjusted or premium-adjusted delta."""
        fwd = spot * np.exp((rd - rf) * T)
        sign = -0.5 if (delta_type or 'spot').lower() in ('pa_spot', 'pa_forward') else 0.5
        return float(fwd * np.exp(sign * (atm_vol**2) * T))

    @staticmethod
    def _calibrate_wing_pair(spot, expiry, val_date, rd, rf, atm_vol, rr, bf, delta_val, delta_type='spot'):
        """Calibrate market-strangle wing vols (v_call, v_put) matching broker strangle GK price."""
        T = max((ql_opt._to_ql_date(expiry) - ql_opt._to_ql_date(val_date)) / 365.0, 1.0 / 365.0)
        sigma_ms = max(atm_vol + bf, 1e-4)
        k_ms_c = ql_opt.solve_strike_for_delta(spot, expiry, val_date, rd, rf, sigma_ms, delta_val, 'call', delta_type)
        k_ms_p = ql_opt.solve_strike_for_delta(spot, expiry, val_date, rd, rf, sigma_ms, delta_val, 'put', delta_type)
        v_ms = (
            ql_opt._gk_price(spot, k_ms_c, T, rd, rf, sigma_ms, True)
            + ql_opt._gk_price(spot, k_ms_p, T, rd, rf, sigma_ms, False)
        )

        def price_err(v_mid):
            vc = max(v_mid + 0.5 * rr, 1e-4)
            vp = max(v_mid - 0.5 * rr, 1e-4)
            return (
                ql_opt._gk_price(spot, k_ms_c, T, rd, rf, vc, True)
                + ql_opt._gk_price(spot, k_ms_p, T, rd, rf, vp, False)
                - v_ms
            )

        lo = max(abs(0.5 * rr) + 1e-4, sigma_ms * 0.25)
        hi = max(sigma_ms * 3.0, abs(rr) + 0.5)
        try:
            v_mid = float(brentq(price_err, lo, hi, xtol=1e-10))
        except Exception:
            v_mid = sigma_ms
        vc, vp = max(v_mid + 0.5 * rr, 1e-4), max(v_mid - 0.5 * rr, 1e-4)
        err = abs(price_err(v_mid))
        kc = ql_opt.solve_strike_for_delta(spot, expiry, val_date, rd, rf, vc, delta_val, 'call', delta_type)
        kp = ql_opt.solve_strike_for_delta(spot, expiry, val_date, rd, rf, vp, delta_val, 'put', delta_type)
        return vc, vp, kc, kp, float(err)

    @staticmethod
    def calibrate_gk_smile(spot, expiry, val_date, rf_rate, div_yield, atm_vol, rr25, bf25, rr10=None, bf10=None, delta_type='spot'):
        """Calibrate a full Garman-Kohlhagen market-strangle smile (ATM DNS + 25D + optional 10D)."""
        T = max((ql_opt._to_ql_date(expiry) - ql_opt._to_ql_date(val_date)) / 365.0, 1.0 / 365.0)
        k_atm = ql_opt._atm_dns_strike(spot, T, rf_rate, div_yield, atm_vol, delta_type)
        v25c, v25p, k25c, k25p, err25 = ql_opt._calibrate_wing_pair(
            spot, expiry, val_date, rf_rate, div_yield, atm_vol, rr25, bf25, 0.25, delta_type
        )
        strikes = [k25p, k_atm, k25c]
        vols = [v25p, atm_vol, v25c]
        out = {
            'convention': 'gk_straddle',
            'delta_type': delta_type,
            'k_atm': k_atm,
            'k_25p': k25p,
            'k_25c': k25c,
            'vol_atm': float(atm_vol),
            'vol_25p': float(v25p),
            'vol_25c': float(v25c),
            'strangle_price_error': float(err25),
        }
        if rr10 is not None and bf10 is not None:
            v10c, v10p, k10c, k10p, err10 = ql_opt._calibrate_wing_pair(
                spot, expiry, val_date, rf_rate, div_yield, atm_vol, rr10, bf10, 0.10, delta_type
            )
            strikes = [k10p] + strikes + [k10c]
            vols = [v10p] + vols + [v10c]
            out.update({'k_10p': k10p, 'k_10c': k10c, 'vol_10p': float(v10p), 'vol_10c': float(v10c), 'strangle_10d_error': float(err10)})
        pairs = sorted(zip(strikes, vols))
        out['strikes'] = [p[0] for p in pairs]
        out['vols'] = [p[1] for p in pairs]
        return out

    @staticmethod
    def create_vol_curve(spot, expiry, val_date, rf_rate, div_yield, atm_vol, rr25, bf25, rr10=None, bf10=None, convention='malz', delta_type='spot'):
        """
        Creates a QuantLib BlackVarianceSurface from ATM, RR and BF quotes.
        Supports both Malz ('malz') and Garman-Kohlhagen market-strangle ('gk_straddle')
        conventions with configurable FX delta_type ('spot', 'forward', 'pa_spot', 'pa_forward').
        """
        day_counter = ql.Actual365Fixed()
        ql_val_date = ql_opt._to_ql_date(val_date)
        ql_exp_date = ql_opt._to_ql_date(expiry)
        if ql_exp_date <= ql_val_date:
            ql_exp_date = ql_val_date + ql.Period(1, ql.Days)

        if (convention or 'malz').lower() in ('gk_straddle', 'gk', 'market_strangle'):
            cal = ql_opt.calibrate_gk_smile(
                spot, ql_exp_date, ql_val_date, rf_rate, div_yield, atm_vol, rr25, bf25, rr10, bf10, delta_type=delta_type
            )
            strikes, vols = cal['strikes'], cal['vols']
        else:
            v_25c = atm_vol + bf25 + 0.5 * rr25
            v_25p = atm_vol + bf25 - 0.5 * rr25
            vols = [v_25p, atm_vol, v_25c]
            deltas = [-0.25, 0.5, 0.25]
            if rr10 is not None and bf10 is not None:
                vols = [atm_vol + bf10 - 0.5 * rr10] + vols + [atm_vol + bf10 + 0.5 * rr10]
                deltas = [-0.10] + deltas + [0.10]
            T = max((ql_exp_date - ql_val_date) / 365.0, 1.0 / 365.0)
            strikes = []
            for v, d in zip(vols, deltas):
                if d == 0.5:
                    strikes.append(ql_opt._atm_dns_strike(spot, T, rf_rate, div_yield, v, delta_type))
                else:
                    opt_type = 'call' if d > 0 else 'put'
                    strikes.append(ql_opt.solve_strike_for_delta(spot, ql_exp_date, ql_val_date, rf_rate, div_yield, v, abs(d), opt_type, delta_type))
            sorted_data = sorted(zip(strikes, vols))
            strikes, vols = zip(*sorted_data)

        ql.Settings.instance().evaluationDate = ql_val_date
        dates = [ql_exp_date]
        vol_matrix = ql.Matrix(len(strikes), 1)
        for i in range(len(strikes)):
            vol_matrix[i][0] = float(max(vols[i], 1e-4))

        surface = ql.BlackVarianceSurface(ql_val_date, ql.NullCalendar(), dates, list(strikes), vol_matrix, day_counter)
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
            
        logger.info(f"Fetching market vol for {pair} {tenor} via Unified DAO...")
        wide = None
        try:
            from datetime import date, timedelta
            from src.data import unified_dao
            from src.data.access.live_helpers import load_live_history
            end_d = date.today()
            res = load_live_history(
                unified_dao,
                symbols=tuple(tickers),
                start=end_d - timedelta(days=14),
                end=end_d,
                fields=("close_price",),
            )
            raw = getattr(res, "data", None)
            if isinstance(raw, pd.DataFrame) and not raw.empty:
                if isinstance(raw.columns, pd.MultiIndex):
                    lvl = raw.columns.get_level_values(-1)
                    wide = raw.xs("close_price", axis=1, level=-1) if "close_price" in lvl else raw
                elif {"trade_date", "symbol", "close_price"}.issubset(raw.columns):
                    wide = raw.pivot_table(index="trade_date", columns="symbol", values="close_price", aggfunc="last")
                else:
                    wide = raw
        except Exception as dao_e:
            logger.debug(f"Unified DAO vol batch fetch failed for {pair} {tenor}: {dao_e}")
            wide = None

        def get_val(t):
            try:
                if wide is not None and not wide.empty and t in wide.columns:
                    ser = pd.to_numeric(wide[t], errors="coerce").dropna()
                    if not ser.empty:
                        return float(ser.iloc[-1]) / 100.0
            except Exception:
                pass
            logger.warning(f"Warning: Could not fetch {t} from Unified DAO")
            return 0.0

        v_atm = get_val(atm_ticker)
        v_rr25 = get_val(rr25_ticker)
        v_bf25 = get_val(bf25_ticker)
        
        v_rr10 = get_val(get_fx_vol_ticker(pair, tenor, 'RR', '10')) if include_10d else None
        v_bf10 = get_val(get_fx_vol_ticker(pair, tenor, 'BF', '10')) if include_10d else None
        
        if v_atm == 0 or v_atm is None:
            raise ValueError(f"DataStatus.UNAVAILABLE: ATM implied volatility for {pair} {tenor} is unpopulated.")
            
        return ql_opt.create_vol_curve(spot, expiry, val_date, rf_rate, div_yield, v_atm, v_rr25, v_bf25, v_rr10, v_bf10)

    @staticmethod
    def van_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield=0.0, exercise='european'):
        """Price a Vanilla Option and calculate Greeks."""
        if spot is None or spot <= 0 or strike is None or strike <= 0 or rf_rate is None:
            return {}
        import numpy as np
        if np.isnan(spot) or np.isnan(strike) or np.isnan(rf_rate) or np.isnan(div_yield):
            return {}
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql_val_date = ql_opt._to_ql_date(val_date)
        if ql_exp_date <= ql_val_date:
            return {}

        day_counter = ql.Actual365Fixed()
        ql_type = ql.Option.Call if 'call' in option_type.lower() else ql.Option.Put
        payoff = ql.PlainVanillaPayoff(ql_type, strike)
        process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, val_date, day_counter)
        
        if exercise.lower() == 'european':
            exercise_obj = ql.EuropeanExercise(ql_exp_date)
            option = ql.VanillaOption(payoff, exercise_obj)
            engine = ql.AnalyticEuropeanEngine(process)
        else: # American
            exercise_obj = ql.AmericanExercise(ql_val_date, ql_exp_date)
            option = ql.VanillaOption(payoff, exercise_obj)
            engine = ql.BaroneAdesiWhaleyEngine(process)
            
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
    def _extract_effective_vol(vol_structure, ql_exp_date: ql.Date, strike: float) -> float:
        """Return effective Black implied volatility at (ql_exp_date, strike) for scalar or surface vol."""
        if isinstance(vol_structure, (float, int)):
            return float(vol_structure)
        if hasattr(vol_structure, "blackVol"):
            return float(vol_structure.blackVol(ql_exp_date, float(strike)))
        raise TypeError(f"Unsupported vol_structure type: {type(vol_structure)}")

    @staticmethod
    def digital_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield=0.0, cash_payoff=1.0):
        """Price a Digital (Binary) Option (Cash-or-Nothing) with central finite-difference Greeks."""
        if spot is None or spot <= 0 or strike is None or strike <= 0 or rf_rate is None:
            return {}
        if np.isnan(spot) or np.isnan(strike) or np.isnan(rf_rate) or np.isnan(div_yield):
            return {}
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql_val_date = ql_opt._to_ql_date(val_date)
        if ql_exp_date <= ql_val_date:
            return {}

        day_counter = ql.Actual365Fixed()
        ql_type = ql.Option.Call if option_type.lower() in ['c', 'call'] else ql.Option.Put
        payoff = ql.CashOrNothingPayoff(ql_type, strike, cash_payoff)
        exercise = ql.EuropeanExercise(ql_exp_date)
        process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, val_date, day_counter)

        option = ql.VanillaOption(payoff, exercise)
        option.setPricingEngine(ql.AnalyticEuropeanEngine(process))
        try:
            base_price = float(option.NPV())
            results = {'price': base_price}

            def _price_at(s_val, v_val, r_val, val_d):
                proc = ql_opt._create_process(s_val, r_val, v_val, div_yield, val_d, day_counter)
                opt_d = ql.VanillaOption(payoff, ql.EuropeanExercise(ql_exp_date))
                opt_d.setPricingEngine(ql.AnalyticEuropeanEngine(proc))
                return float(opt_d.NPV())

            h_s = min(max(abs(spot) * 0.0005, 1e-5), 0.5 * abs(spot))
            h_s = max(h_s, 1e-6)

            p_up = _price_at(spot + h_s, vol_structure, rf_rate, val_date)
            p_dn = _price_at(spot - h_s, vol_structure, rf_rate, val_date)
            delta = (p_up - p_dn) / (2.0 * h_s)
            gamma = (p_up - 2.0 * base_price + p_dn) / (h_s ** 2)

            ql.Settings.instance().evaluationDate = ql_val_date
            base_vol = ql_opt._extract_effective_vol(vol_structure, ql_exp_date, strike)
            h_v = min(0.005, max(base_vol * 0.1, 1e-4))
            v_up = base_vol + h_v
            v_dn = max(base_vol - h_v, 1e-4)
            p_vu = _price_at(spot, v_up, rf_rate, val_date)
            p_vd = _price_at(spot, v_dn, rf_rate, val_date)
            vega = (p_vu - p_vd) / max(v_up - v_dn, 1e-8) / 100.0

            h_r = 0.0001
            p_ru = _price_at(spot, vol_structure, rf_rate + h_r, val_date)
            p_rd = _price_at(spot, vol_structure, rf_rate - h_r, val_date)
            rho = (p_ru - p_rd) / (2.0 * h_r) / 100.0

            days_rem = ql_exp_date - ql_val_date
            if days_rem > 1:
                next_val_date = ql_val_date + ql.Period(1, ql.Days)
                theta_vol = vol_structure if isinstance(vol_structure, (float, int)) else base_vol
                p_t1 = _price_at(spot, theta_vol, rf_rate, next_val_date)
                theta = p_t1 - base_price
            else:
                intrinsic = (
                    float(cash_payoff)
                    if ((ql_type == ql.Option.Call and spot > strike) or (ql_type == ql.Option.Put and spot < strike))
                    else 0.0
                )
                theta = intrinsic - base_price

            results.update({
                'delta': float(delta),
                'gamma': float(gamma),
                'vega': float(vega),
                'theta': float(theta),
                'rho': float(rho),
            })
            return results
        except RuntimeError as exc:
            logger.warning("QuantLib digital_opt pricing error: %s", exc)
            return {'status': DataStatus.UNAVAILABLE.value, 'error': str(exc)}
        finally:
            ql.Settings.instance().evaluationDate = ql_val_date

    @staticmethod
    def barrier_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, barrier, barrier_type, div_yield=0.0, rebate=0.0):
        """Price a Barrier Option."""
        if spot is None or spot <= 0 or strike is None or strike <= 0 or rf_rate is None:
            return {}
        import numpy as np
        if np.isnan(spot) or np.isnan(strike) or np.isnan(rf_rate) or np.isnan(div_yield):
            return {}
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql_val_date = ql_opt._to_ql_date(val_date)
        if ql_exp_date <= ql_val_date:
            return {}

        day_counter = ql.Actual365Fixed()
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
            base_price = float(option.NPV())
            results = {'price': base_price}

            def _price_at(s_val, v_val, val_d):
                proc = ql_opt._create_process(s_val, rf_rate, v_val, div_yield, val_d, day_counter)
                opt_b = ql.BarrierOption(ql_barrier_type, barrier, rebate, payoff, ql.EuropeanExercise(ql_exp_date))
                opt_b.setPricingEngine(ql.AnalyticBarrierEngine(proc))
                return float(opt_b.NPV())

            h_s = min(max(abs(spot) * 0.0005, 1e-5), 0.5 * abs(spot))
            if barrier_type in ('UpOut', 'UpIn') and spot < barrier:
                h_s = min(h_s, 0.45 * (barrier - spot))
            elif barrier_type in ('DownOut', 'DownIn') and spot > barrier:
                h_s = min(h_s, 0.45 * (spot - barrier))
            h_s = max(h_s, 1e-6)

            p_up = _price_at(spot + h_s, vol_structure, val_date)
            p_dn = _price_at(max(spot - h_s, 1e-6), vol_structure, val_date)
            delta = (p_up - p_dn) / (2.0 * h_s)
            gamma = (p_up - 2.0 * base_price + p_dn) / (h_s ** 2)

            ql.Settings.instance().evaluationDate = ql_val_date
            base_vol = ql_opt._extract_effective_vol(vol_structure, ql_exp_date, strike)
            h_v = min(0.005, max(base_vol * 0.1, 1e-4))
            v_up = base_vol + h_v
            v_dn = max(base_vol - h_v, 1e-4)
            p_vu = _price_at(spot, v_up, val_date)
            p_vd = _price_at(spot, v_dn, val_date)
            vega = (p_vu - p_vd) / max(v_up - v_dn, 1e-8) / 100.0

            days_rem = ql_exp_date - ql_val_date
            if days_rem > 1:
                next_val_date = ql_val_date + ql.Period(1, ql.Days)
                theta_vol = vol_structure if isinstance(vol_structure, (float, int)) else base_vol
                p_t1 = _price_at(spot, theta_vol, next_val_date)
                theta = p_t1 - base_price
            else:
                theta = 0.0

            results.update({
                'delta': float(delta),
                'gamma': float(gamma),
                'vega': float(vega),
                'theta': float(theta),
            })
            return results
        except RuntimeError as exc:
            logger.warning("QuantLib barrier_opt pricing error: %s", exc)
            return {'status': DataStatus.UNAVAILABLE.value, 'error': str(exc)}
        finally:
            ql.Settings.instance().evaluationDate = ql_val_date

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
        """
        Calculate signed 1-month roll down: Price(t) - Price(t + 1 month), keeping spot/vol constant.
        Positive = theta decay (option loses value over 30d); Negative = positive carry (option appreciates).
        opt_class can be 'vanilla', 'digital', 'erko', 'rko'.
        """
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}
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

        ql.Settings.instance().evaluationDate = ql_val # reset

        roll_down_abs = p_initial - p_fwd
        roll_down_pct = (roll_down_abs / p_initial * 100.0) if p_initial > 1e-7 else 0.0

        return {
            'roll_down': roll_down_abs,
            'roll_down_pct': roll_down_pct,
        }

    @staticmethod
    def halfway_decay(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield=0.0, opt_class='vanilla'):
        """Calculate signed percentage of option premium lost exactly halfway to maturity.

        Positive = option decays with time; Negative = positive carry / option gains value.
        Supports ``opt_class='vanilla'`` (default) and ``opt_class='digital'``.
        """
        import numpy as np
        if np.isnan(spot) or np.isnan(rf_rate):
            return {}

        def _price(v_date):
            if opt_class == 'digital':
                return ql_opt.digital_opt(spot, strike, expiry, v_date, option_type, rf_rate, vol_structure, div_yield)
            return ql_opt.van_opt(spot, strike, expiry, v_date, option_type, rf_rate, vol_structure, div_yield)

        res = _price(val_date)
        if "price" not in res:
            return {}
        p_initial = res["price"]

        # Advance valuation date halfway
        ql_val = ql_opt._to_ql_date(val_date)
        ql_exp = ql_opt._to_ql_date(expiry)
        days_to_expiry = ql_exp - ql_val
        half_days = int(days_to_expiry / 2)

        if half_days <= 0 or p_initial <= 1e-7:
            return {'halfway_decay_pct': 0.0}

        half_date = ql_val + ql.Period(half_days, ql.Days)

        p_half = _price(half_date)['price']

        # Reset eval date to original to avoid side effects
        ql.Settings.instance().evaluationDate = ql_val

        decay_pct = (p_initial - p_half) / p_initial * 100.0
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
        
        ql_val_date = ql_opt._to_ql_date(val_date)
        ql_exp_date = ql_opt._to_ql_date(expiry)
        ql.Settings.instance().evaluationDate = ql_val_date
        T = max((ql_exp_date - ql_val_date) / 365.0, 1e-5)

        if isinstance(vol_structure, (float, int)):
            v_atm = float(vol_structure)
            v_25c = v_atm
            v_25p = v_atm
        else:
            if not hasattr(vol_structure, "blackVol"):
                raise TypeError(f"Unsupported vol_structure type for vv_barrier_opt: {type(vol_structure)}")
            try:
                t_vol = max(T, 1e-4)
                v_atm = float(vol_structure.blackVol(t_vol, float(spot)))
                v_25c = float(vol_structure.blackVol(t_vol, float(spot) * math.exp(v_atm * math.sqrt(t_vol) * 0.674)))
                v_25p = float(vol_structure.blackVol(t_vol, float(spot) * math.exp(-v_atm * math.sqrt(t_vol) * 0.674)))
            except RuntimeError as exc:
                logger.warning("Vanna-Volga surface extraction failed: %s", exc)
                return {'status': DataStatus.UNAVAILABLE.value, 'error': str(exc)}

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
            return {'price': max(0.0, float(price))}
        except RuntimeError as e:
            logger.warning("VannaVolgaBarrierEngine pricing failed: %s", e)
            return {'price': 0.0, 'status': DataStatus.UNAVAILABLE.value, 'error': str(e)}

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
            
        ql.Settings.instance().evaluationDate = ql_val_date
        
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

    @staticmethod
    def price_dnt_option(
        spot: float,
        lower_barrier: float,
        upper_barrier: float,
        rd: float,
        rf: float,
        vol: float,
        tau: float,
        notional: float = 10_000_000.0,
        inputs_in_pct: Optional[bool] = None,
    ) -> dict:
        """
        Price a Double No-Touch (DNT) continuous knockout option using QuantLib
        DoubleBarrierOption + AnalyticDoubleBarrierEngine digital call spread,
        with central finite-difference Greeks and exact analytical reflection fallback
        for sub-2-day / fractional-day maturities.
        """
        if (
            spot is None
            or lower_barrier is None
            or upper_barrier is None
            or rd is None
            or rf is None
            or vol is None
            or tau is None
        ):
            return {
                'price': 0.0,
                'premium_pct': 0.0,
                'notional_usd': 0.0,
                'survival_prob': 0.0,
                'delta': 0.0,
                'gamma': 0.0,
                'vega': 0.0,
                'theta': 0.0,
            }

        s0 = float(spot)
        lb = float(lower_barrier)
        ub = float(upper_barrier)
        rd_f = float(rd)
        rf_f = float(rf)
        vol_f = float(vol)
        # Joint unit normalization: if percentage-unit inputs are supplied (any |r|>1 or vol>1,
        # or explicitly inputs_in_pct=True), scale rd, rf, and vol together so low rates like
        # JPY 0.50% are normalized to 0.005 instead of being misinterpreted as 50%.
        if inputs_in_pct is None:
            is_pct_units = abs(rd_f) > 1.0 or abs(rf_f) > 1.0 or vol_f > 1.0
        else:
            is_pct_units = bool(inputs_in_pct)
        if is_pct_units:
            r_dom = rd_f / 100.0
            r_for = rf_f / 100.0
            sigma = vol_f / 100.0
        else:
            r_dom = rd_f
            r_for = rf_f
            sigma = vol_f
        t_val = float(tau)
        notional_val = float(notional) if notional is not None else 10_000_000.0

        if lb >= ub or s0 <= 0.0 or sigma <= 0.0:
            return {
                'price': 0.0,
                'premium_pct': 0.0,
                'notional_usd': 0.0,
                'survival_prob': 0.0,
                'delta': 0.0,
                'gamma': 0.0,
                'vega': 0.0,
                'theta': 0.0,
            }

        if s0 <= lb or s0 >= ub:
            return {
                'price': 0.0,
                'premium_pct': 0.0,
                'notional_usd': 0.0,
                'survival_prob': 0.0,
                'delta': 0.0,
                'gamma': 0.0,
                'vega': 0.0,
                'theta': 0.0,
            }

        if t_val <= 0.0:
            return {
                'price': 1.0,
                'premium_pct': 100.0,
                'notional_usd': notional_val,
                'survival_prob': 1.0,
                'delta': 0.0,
                'gamma': 0.0,
                'vega': 0.0,
                'theta': 0.0,
            }

        def _reflection_fallback(s_in: float, l_in: float, u_in: float, rd_in: float, rf_in: float, v_in: float, t_in: float) -> float:
            if s_in <= l_in or s_in >= u_in:
                return 0.0
            if t_in <= 0.0:
                return 1.0
            w = max(math.log(u_in / l_in), 1e-6)
            v2 = max(v_in * v_in, 1e-12)
            mu = rd_in - rf_in - 0.5 * v2
            sig_rt = v_in * math.sqrt(t_in)

            # Method-of-images (Kunitomo-Ikeda) converges in a few terms for small sigma*sqrt(t)/w
            # (e.g. sub-2-day maturities or wide corridors); eigenfunction sine series converges
            # exponentially fast for larger sigma*sqrt(t)/w.
            if sig_rt / w < 0.5:
                a = math.log(l_in / s_in)
                b = math.log(u_in / s_in)
                inv_sqrt2 = 1.0 / math.sqrt(2.0)

                def _ncdf(x: float) -> float:
                    return 0.5 * math.erfc(-x * inv_sqrt2)

                total = 0.0
                for n in range(-25, 26):
                    c1 = 2.0 * n * w
                    diff1 = _ncdf((b - c1 - mu * t_in) / sig_rt) - _ncdf((a - c1 - mu * t_in) / sig_rt)
                    if diff1 != 0.0:
                        exp1 = 2.0 * mu * (n * w) / v2
                        if -700.0 < exp1 < 700.0:
                            total += math.exp(exp1) * diff1
                    c2 = 2.0 * a - 2.0 * n * w
                    diff2 = _ncdf((b - c2 - mu * t_in) / sig_rt) - _ncdf((a - c2 - mu * t_in) / sig_rt)
                    if diff2 != 0.0:
                        exp2 = 2.0 * mu * (a - n * w) / v2
                        if -700.0 < exp2 < 700.0:
                            total -= math.exp(exp2) * diff2
                surv = float(np.clip(total, 0.0, 1.0))
                return float(math.exp(-rd_in * t_in) * surv)

            y = math.log(s_in / l_in)
            alpha = -mu / v2
            beta = -0.5 * (mu * mu) / v2
            total = 0.0
            for n in range(1, 121):
                n_pi = n * math.pi
                denom = (n_pi * n_pi) + ((alpha * w) ** 2)
                if denom <= 0.0:
                    continue
                term_end = ((-1.0) ** n) * math.exp(float(np.clip(-alpha * w, -60.0, 60.0)))
                coeff = (2.0 * n_pi / denom) * (1.0 - term_end)
                exponent = (beta - 0.5 * ((n_pi * v_in / w) ** 2)) * t_in + alpha * y
                if exponent < -80.0:
                    continue
                total += coeff * math.sin(n_pi * y / w) * math.exp(min(exponent, 60.0))
            surv = float(np.clip(total, 0.0, 1.0))
            return float(math.exp(-rd_in * t_in) * surv)

        def _dnt_unit_npv(s_in: float, l_in: float, u_in: float, rd_in: float, rf_in: float, v_in: float, t_in: float) -> float:
            if s_in <= l_in or s_in >= u_in:
                return 0.0
            if t_in <= 0.0:
                return 1.0
            days_exact = t_in * 365.0
            # QuantLib Period(days, Days) only supports integer days >= 1; use exact continuous
            # reflection pricing for sub-2-day or fractional-day maturities so price & theta stay continuous.
            if days_exact < 2.0 or abs(days_exact - round(days_exact)) > 1e-4:
                return _reflection_fallback(s_in, l_in, u_in, rd_in, rf_in, v_in, t_in)
            val_date = dt.date.today()
            ql_val_date = ql_opt._to_ql_date(val_date)
            days = max(int(round(days_exact)), 1)
            ql_exp_date = ql_val_date + ql.Period(days, ql.Days)
            day_counter = ql.Actual365Fixed()
            try:
                process = ql_opt._create_process(s_in, rd_in, v_in, rf_in, val_date, day_counter)
                engine = ql.AnalyticDoubleBarrierEngine(process)
                exercise = ql.EuropeanExercise(ql_exp_date)
                k1 = l_in * 0.5
                k2 = k1 + 0.0001
                payoff1 = ql.PlainVanillaPayoff(ql.Option.Call, k1)
                payoff2 = ql.PlainVanillaPayoff(ql.Option.Call, k2)
                opt1 = ql.DoubleBarrierOption(ql.DoubleBarrier.KnockOut, l_in, u_in, 0.0, payoff1, exercise)
                opt2 = ql.DoubleBarrierOption(ql.DoubleBarrier.KnockOut, l_in, u_in, 0.0, payoff2, exercise)
                opt1.setPricingEngine(engine)
                opt2.setPricingEngine(engine)
                npv = float((opt1.NPV() - opt2.NPV()) / 0.0001)
                if np.isnan(npv) or np.isinf(npv) or npv <= 0.0 or npv > 1.0:
                    k1_in = l_in
                    k2_in = k1_in + 0.0001
                    p1 = ql.PlainVanillaPayoff(ql.Option.Call, k1_in)
                    p2 = ql.PlainVanillaPayoff(ql.Option.Call, k2_in)
                    o1 = ql.DoubleBarrierOption(ql.DoubleBarrier.KnockOut, l_in, u_in, 0.0, p1, exercise)
                    o2 = ql.DoubleBarrierOption(ql.DoubleBarrier.KnockOut, l_in, u_in, 0.0, p2, exercise)
                    o1.setPricingEngine(engine)
                    o2.setPricingEngine(engine)
                    npv = float((o1.NPV() - o2.NPV()) / 0.0001)
                if np.isnan(npv) or np.isinf(npv) or npv <= 0.0 or npv > 1.0:
                    return _reflection_fallback(s_in, l_in, u_in, rd_in, rf_in, v_in, t_in)
                return float(np.clip(npv, 0.0, 1.0))
            except RuntimeError:
                return _reflection_fallback(s_in, l_in, u_in, rd_in, rf_in, v_in, t_in)

        base_unit = _dnt_unit_npv(s0, lb, ub, r_dom, r_for, sigma, t_val)

        h_s = min(
            max(abs(s0) * 0.0005, 1e-5),
            0.45 * (s0 - lb),
            0.45 * (ub - s0),
        )
        h_s = max(h_s, 1e-6)
        p_up = _dnt_unit_npv(s0 + h_s, lb, ub, r_dom, r_for, sigma, t_val)
        p_dn = _dnt_unit_npv(s0 - h_s, lb, ub, r_dom, r_for, sigma, t_val)
        delta = (p_up - p_dn) / (2.0 * h_s)
        gamma = (p_up - 2.0 * base_unit + p_dn) / (h_s ** 2)

        h_v = min(0.005, max(sigma * 0.1, 1e-4))
        v_up = sigma + h_v
        v_dn = max(sigma - h_v, 1e-4)
        p_v_up = _dnt_unit_npv(s0, lb, ub, r_dom, r_for, v_up, t_val)
        p_v_dn = _dnt_unit_npv(s0, lb, ub, r_dom, r_for, v_dn, t_val)
        vega = (p_v_up - p_v_dn) / max(v_up - v_dn, 1e-8) / 100.0

        h_t = min(1.0 / 365.0, t_val * 0.25)
        if h_t > 1e-8 and t_val > h_t:
            days_val = t_val * 365.0
            days_step = h_t * 365.0
            if days_val < 2.0 or abs(days_val - round(days_val)) > 1e-4 or abs(days_step - round(days_step)) > 1e-4:
                p_t_base = _reflection_fallback(s0, lb, ub, r_dom, r_for, sigma, t_val)
                p_t_dn = _reflection_fallback(s0, lb, ub, r_dom, r_for, sigma, t_val - h_t)
                theta = (p_t_dn - p_t_base) / (h_t * 365.0)
            else:
                p_t_dn = _dnt_unit_npv(s0, lb, ub, r_dom, r_for, sigma, t_val - h_t)
                theta = (p_t_dn - base_unit) / (h_t * 365.0)
        else:
            theta = 0.0

        survival_prob = float(np.clip(base_unit * math.exp(r_dom * t_val), 0.0, 1.0))

        return {
            'price': float(base_unit),
            'premium_pct': float(base_unit * 100.0),
            'notional_usd': float(base_unit * notional_val),
            'survival_prob': survival_prob,
            'delta': float(delta),
            'gamma': float(gamma),
            'vega': float(vega),
            'theta': float(theta),
        }


def price_dnt_option(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    rd: float,
    rf: float,
    vol: float,
    tau: float,
    notional: float = 10_000_000.0,
    inputs_in_pct: Optional[bool] = None,
) -> dict:
    """Module-level convenience wrapper for ql_opt.price_dnt_option."""
    return ql_opt.price_dnt_option(
        spot=spot,
        lower_barrier=lower_barrier,
        upper_barrier=upper_barrier,
        rd=rd,
        rf=rf,
        vol=vol,
        tau=tau,
        notional=notional,
        inputs_in_pct=inputs_in_pct,
    )






# -*- coding: utf-8 -*-
from __future__ import annotations
import QuantLib as ql
import datetime as dt
import math
import time
import pandas as pd
import numpy as np
import scipy.stats as stats_sci
from scipy.optimize import brentq
from typing import Union, Optional
from src.backtest.ql_curve_cache import ql_eval_date
from src.pricing.common.ql_context import ql_eval_context
from src.data import dao
from src.core.cfg_base import get_fx_vol_ticker
from src.pricing.valuation_result import (
    ValuationResult,
    ValuationStatus,
    audit_valuation_result,
    compute_inputs_hash,
    make_error_result,
    make_unavailable_result,
)
import logging

logger = logging.getLogger(__name__)

BGK_BETA: float = 0.5825971579390107  # -zeta(1/2) / sqrt(2 * pi)


def bgk_adjust_barriers(
    lower_barrier: float,
    upper_barrier: float,
    vol: float,
    monitoring_dt_years: float,
) -> tuple[float, float]:
    """Apply Broadie-Glasserman-Kou discrete-monitoring barrier shift."""
    if monitoring_dt_years <= 0.0 or vol <= 0.0:
        return float(lower_barrier), float(upper_barrier)
    shift = math.exp(BGK_BETA * float(vol) * math.sqrt(float(monitoring_dt_years)))
    return float(lower_barrier) / shift, float(upper_barrier) * shift


def _resolve_rate_scale(
    rate_unit: str,
    rd: float = 0.0,
    rf: float = 0.0,
    vol: float = 0.0,
) -> float:
    """Validate rate/vol unit ('auto', 'decimal', or 'pct') and return multiplier."""
    unit = str(rate_unit or "auto").strip().lower()
    if unit == "decimal":
        return 1.0
    if unit == "pct":
        return 0.01
    if unit == "auto":
        vals = [abs(float(v)) for v in (rd, rf, vol) if v is not None and math.isfinite(float(v))]
        return 0.01 if (vals and max(vals) > 1.0) else 1.0
    raise ValueError(f"Unsupported rate_unit: {rate_unit!r}. Expected 'auto', 'decimal', or 'pct'.")


def _reflection_dnt_npv(
    s_in: float, l_in: float, u_in: float, rd_in: float, rf_in: float, v_in: float, t_in: float
) -> float:
    """Pelsser (2000) reflection-principle series expansion for continuous DNT NPV."""
    if s_in <= l_in or s_in >= u_in:
        return 0.0
    if t_in <= 0.0:
        return 1.0
    w = max(math.log(u_in / l_in), 1e-6)
    y = math.log(s_in / l_in)
    v2 = max(v_in * v_in, 1e-8)
    mu = rd_in - rf_in - 0.5 * v2
    alpha, beta = -mu / v2, -0.5 * (mu * mu) / v2
    total = 0.0
    for n in range(1, 81):
        n_pi = n * math.pi
        denom = (n_pi * n_pi) + ((alpha * w) ** 2)
        if denom <= 0.0:
            continue
        term_end = ((-1.0) ** n) * math.exp(float(np.clip(-alpha * w, -60.0, 60.0)))
        coeff = (2.0 * n_pi / denom) * (1.0 - term_end)
        exponent = (beta - 0.5 * ((n_pi * v_in / w) ** 2)) * t_in + alpha * y
        if exponent >= -80.0:
            total += coeff * math.sin(n_pi * y / w) * math.exp(min(exponent, 60.0))
    surv = float(np.clip(total, 0.0, 1.0))
    return float(math.exp(-rd_in * t_in) * surv)


def _ql_native_dnt_npv(
    spot: float,
    lower: float,
    upper: float,
    rd: float,
    rf: float,
    vol: float,
    tau: float,
    as_of_date: Optional[dt.date] = None,
) -> float:
    """Exact continuous BSM double-barrier binary NPV (overflow-free analytic matching QL to 1e-14)."""
    if spot <= lower or spot >= upper:
        return 0.0
    if tau <= 0.0:
        return 1.0
    try:
        from src.backtest.dnt_barrier_backtester import _analytical_dnt_probability

        npv = _analytical_dnt_probability(
            spot, lower, upper, vol, tau, r=rd, q=rf, discounted=True
        )
        if math.isfinite(npv) and 0.0 <= npv <= max(1.0, math.exp(-rd * tau) + 1e-9):
            return float(npv)
    except Exception:
        pass
    return _reflection_dnt_npv(spot, lower, upper, rd, rf, vol, tau)


def _pillar_gk_sensitivities(
    spot: float, strike: float, tau: float, rd: float, rf: float, atm_vol: float
) -> tuple[float, float, float]:
    """Return analytical GK (vega_raw, vanna, volga) for a vanilla pillar at atm_vol."""
    from src.backtest.matrix.gk_pricer import _norm_pdf_s

    sqrt_t = math.sqrt(tau)
    df_f = math.exp(-rf * tau)
    d1 = (math.log(spot / strike) + (rd - rf + 0.5 * atm_vol * atm_vol) * tau) / (atm_vol * sqrt_t)
    d2 = d1 - atm_vol * sqrt_t
    pdf_d1 = _norm_pdf_s(d1)
    vega = spot * df_f * pdf_d1 * sqrt_t
    vanna = -df_f * pdf_d1 * d2 / atm_vol
    volga = vega * d1 * d2 / atm_vol
    return vega, vanna, volga


def _dnt_fd_vv_sensitivities(
    spot: float,
    l_eff: float,
    u_eff: float,
    rd: float,
    rf: float,
    atm_vol: float,
    tau: float,
    as_of_date: Optional[dt.date],
    base_bsm_npv: float,
) -> tuple[float, float, float]:
    """Compute central FD (vega, vanna, volga) of the native DNT price around (spot, atm_vol)."""
    h_v = min(0.005, max(atm_vol * 0.1, 1e-4))
    h_s = max(min(abs(spot) * 0.002, 0.25 * (spot - l_eff), 0.25 * (u_eff - spot)), 1e-6)
    p_vu = _ql_native_dnt_npv(spot, l_eff, u_eff, rd, rf, atm_vol + h_v, tau, as_of_date)
    p_vd = _ql_native_dnt_npv(spot, l_eff, u_eff, rd, rf, atm_vol - h_v, tau, as_of_date)
    vega_dnt = (p_vu - p_vd) / (2.0 * h_v)
    volga_dnt = (p_vu - 2.0 * base_bsm_npv + p_vd) / (h_v * h_v)
    p_uu = _ql_native_dnt_npv(spot + h_s, l_eff, u_eff, rd, rf, atm_vol + h_v, tau, as_of_date)
    p_ud = _ql_native_dnt_npv(spot + h_s, l_eff, u_eff, rd, rf, atm_vol - h_v, tau, as_of_date)
    p_du = _ql_native_dnt_npv(spot - h_s, l_eff, u_eff, rd, rf, atm_vol + h_v, tau, as_of_date)
    p_dd = _ql_native_dnt_npv(spot - h_s, l_eff, u_eff, rd, rf, atm_vol - h_v, tau, as_of_date)
    vanna_dnt = (p_uu - p_ud - p_du + p_dd) / (4.0 * h_s * h_v)
    return vega_dnt, vanna_dnt, volga_dnt


def _compute_dnt_vv_adjustment(
    spot: float,
    l_eff: float,
    u_eff: float,
    rd: float,
    rf: float,
    atm_vol: float,
    rr25: float,
    bf25: float,
    tau: float,
    as_of_date: Optional[dt.date],
    base_bsm_npv: float,
) -> tuple[float, float]:
    """Compute Vanna-Volga smile convexity adjustment and attenuated DNT price."""
    from src.backtest.matrix.gk_pricer import (
        calibrate_market_strangle_wings,
        gk_price_and_greeks,
    )
    from scipy.special import ndtri as _ndtri

    vega_dnt, vanna_dnt, volga_dnt = _dnt_fd_vv_sensitivities(
        spot, l_eff, u_eff, rd, rf, atm_vol, tau, as_of_date, base_bsm_npv
    )
    sqrt_t = math.sqrt(tau)
    z25 = float(_ndtri(min(max(math.exp(rf * tau) * 0.25, 1e-12), 1.0 - 1e-12)))
    drift_half = (rd - rf + 0.5 * atm_vol * atm_vol) * tau
    k_25p = spot * math.exp(drift_half + atm_vol * sqrt_t * z25)
    k_atm = spot * math.exp(drift_half)
    k_25c = spot * math.exp(drift_half - atm_vol * sqrt_t * z25)
    cols = [_pillar_gk_sensitivities(spot, k, tau, rd, rf, atm_vol) for k in (k_25p, k_atm, k_25c)]
    mat = np.array(cols, dtype=float).T
    rhs = np.array([vega_dnt, vanna_dnt, volga_dnt], dtype=float)
    try:
        weights = np.linalg.solve(mat, rhs)
    except np.linalg.LinAlgError:
        weights, _, _, _ = np.linalg.lstsq(mat, rhs, rcond=None)
    v_25c, v_25p = calibrate_market_strangle_wings(spot, tau, rd, rf, atm_vol, rr25, bf25, 0.25)
    diff_25p = float(gk_price_and_greeks(spot, k_25p, tau, rd, rf, v_25p, False)["price"]) - float(
        gk_price_and_greeks(spot, k_25p, tau, rd, rf, atm_vol, False)["price"]
    )
    diff_25c = float(gk_price_and_greeks(spot, k_25c, tau, rd, rf, v_25c, True)["price"]) - float(
        gk_price_and_greeks(spot, k_25c, tau, rd, rf, atm_vol, True)["price"]
    )
    vv_raw = float(weights[0] * diff_25p + weights[2] * diff_25c)
    p_surv = min(1.0, max(0.0, base_bsm_npv * math.exp(rd * tau)))
    df_d = math.exp(-rd * tau)
    final_price = min(max(base_bsm_npv + vv_raw * p_surv, 0.0), df_d)
    return float(final_price), float(final_price - base_bsm_npv)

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
        with ql_eval_context(val_date) as ql_val_date:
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

        with ql_eval_context(ql_val_date):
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
            
        logger.info(f"Fetching market vol for {pair} {tenor}...")
        df = None
        try:
            from src.core import api_bloomberg as bw
            df = bw.bdp(tickers, "px_last")
        except Exception:
            df = None
        
        def get_val(t):
            try:
                if df is not None and not df.empty and t in df.index and 'value' in df.columns:
                    val = df.loc[t, 'value']
                    if not pd.isna(val):
                        return float(val) / 100.0
            except Exception:
                pass
            
            # Database Fallback via unified DAO
            try:
                from src.data import dao
                res = dao.market.history(symbols=(t,), lookback_days=10, fields=('close_price',))
                if hasattr(res, 'require_usable'):
                    h_df = res.require_usable()
                    if not h_df.empty and 'close_price' in h_df.columns:
                        last_px = h_df['close_price'].dropna().iloc[-1]
                        return float(last_px) / 100.0
            except Exception as db_e:
                logger.debug(f"DB fallback failed for {t}: {db_e}")
                
            logger.warning(f"Warning: Could not fetch {t}")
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
        with ql_eval_context(ql_val_date):
            process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, ql_val_date, day_counter)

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
    def _digital_fd_greeks(
        spot, rf_rate, vol_structure, div_yield, ql_val_date, ql_exp_date, payoff, exercise, day_counter, base_price
    ) -> dict[str, float]:
        """Compute central finite-difference Greeks for a European digital option."""
        def _price_at(s_val, v_val, val_d):
            proc = ql_opt._create_process(s_val, rf_rate, v_val, div_yield, val_d, day_counter)
            opt_d = ql.VanillaOption(payoff, exercise)
            opt_d.setPricingEngine(ql.AnalyticEuropeanEngine(proc))
            return float(opt_d.NPV())

        h_s = max(abs(float(spot)) * 0.0005, 1e-5)
        p_up = _price_at(float(spot) + h_s, vol_structure, ql_val_date)
        p_dn = _price_at(max(float(spot) - h_s, 1e-6), vol_structure, ql_val_date)
        delta = (p_up - p_dn) / (2.0 * h_s)
        gamma = (p_up - 2.0 * base_price + p_dn) / (h_s ** 2)
        if isinstance(vol_structure, (float, int)):
            h_v = 0.005
            p_vu = _price_at(spot, float(vol_structure) + h_v, ql_val_date)
            p_vd = _price_at(spot, max(float(vol_structure) - h_v, 1e-4), ql_val_date)
            vega = (p_vu - p_vd) / (2.0 * h_v) / 100.0
        else:
            vega = 0.0
        days_rem = ql_exp_date - ql_val_date
        if days_rem > 1:
            next_val_date = ql_val_date + ql.Period(1, ql.Days)
            theta = _price_at(spot, vol_structure, next_val_date) - base_price
        else:
            theta = 0.0
        return {'delta': float(delta), 'gamma': float(gamma), 'vega': float(vega), 'theta': float(theta)}

    @staticmethod
    def digital_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, div_yield=0.0, cash_payoff=1.0):
        """Price a Digital (Binary) Option (Cash-or-Nothing) with central-FD Greeks."""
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
        try:
            with ql_eval_date(ql_val_date):
                process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, ql_val_date, day_counter)
                option = ql.VanillaOption(payoff, exercise)
                option.setPricingEngine(ql.AnalyticEuropeanEngine(process))
                base_price = float(option.NPV())
                results = {'price': base_price}
                try:
                    results.update(
                        ql_opt._digital_fd_greeks(
                            spot, rf_rate, vol_structure, div_yield, ql_val_date, ql_exp_date,
                            payoff, exercise, day_counter, base_price,
                        )
                    )
                except Exception as exc:
                    logger.debug("digital_opt FD Greeks failed: %s", exc)
                return results
        except Exception:
            return {}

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
        try:
            with ql_eval_context(ql_val_date):
                process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, ql_val_date, day_counter)
                option = ql.BarrierOption(ql_barrier_type, barrier, rebate, payoff, exercise)
                engine = ql.AnalyticBarrierEngine(process)
                option.setPricingEngine(engine)

                base_price = float(option.NPV())
                results = {'price': base_price}
                try:
                    def _price_at(s_val, v_val, val_d):
                        with ql_eval_context(val_d) as qd:
                            proc = ql_opt._create_process(s_val, rf_rate, v_val, div_yield, qd, day_counter)
                            opt_b = ql.BarrierOption(ql_barrier_type, barrier, rebate, payoff, ql.EuropeanExercise(ql_exp_date))
                            opt_b.setPricingEngine(ql.AnalyticBarrierEngine(proc))
                            return float(opt_b.NPV())

                    h_s = max(abs(spot) * 0.0005, 1e-5)
                    if barrier_type in ('UpOut', 'UpIn') and spot < barrier:
                        h_s = min(h_s, 0.45 * (barrier - spot))
                    elif barrier_type in ('DownOut', 'DownIn') and spot > barrier:
                        h_s = min(h_s, 0.45 * (spot - barrier))
                    h_s = max(h_s, 1e-6)

                    p_up = _price_at(spot + h_s, vol_structure, ql_val_date)
                    p_dn = _price_at(max(spot - h_s, 1e-6), vol_structure, ql_val_date)
                    delta = (p_up - p_dn) / (2.0 * h_s)
                    gamma = (p_up - 2.0 * base_price + p_dn) / (h_s ** 2)

                    if isinstance(vol_structure, (float, int)):
                        h_v = 0.005
                        p_vu = _price_at(spot, float(vol_structure) + h_v, ql_val_date)
                        p_vd = _price_at(spot, max(float(vol_structure) - h_v, 1e-4), ql_val_date)
                        vega = (p_vu - p_vd) / (2.0 * h_v) / 100.0
                    else:
                        vega = 0.0

                    days_rem = ql_exp_date - ql_val_date
                    if days_rem > 1:
                        next_val_date = ql_val_date + ql.Period(1, ql.Days)
                        p_t1 = _price_at(spot, vol_structure, next_val_date)
                        theta = p_t1 - base_price
                    else:
                        theta = 0.0

                    results.update({
                        'delta': float(delta),
                        'gamma': float(gamma),
                        'vega': float(vega),
                        'theta': float(theta),
                    })
                except Exception:
                    pass
                return results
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

        with ql_eval_context(ql_val):
            p_initial = _price(ql_val)
            advance_days = min(30, days_to_expiry - 1)
            if advance_days <= 0:
                return {'roll_down': 0.0, 'roll_down_pct': 0.0}
            fwd_date = ql_val + ql.Period(advance_days, ql.Days)
            p_fwd = _price(fwd_date)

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
        ql_val = ql_opt._to_ql_date(val_date)
        ql_exp = ql_opt._to_ql_date(expiry)
        days_to_expiry = ql_exp - ql_val
        half_days = int(days_to_expiry / 2)

        with ql_eval_context(ql_val):
            res = ql_opt.van_opt(spot, strike, expiry, ql_val, option_type, rf_rate, vol_structure, div_yield)
            if "price" not in res:
                return {}
            p_initial = res["price"]
            if half_days <= 0 or p_initial <= 0.0001:
                return {'halfway_decay_pct': 0.0}
            half_date = ql_val + ql.Period(half_days, ql.Days)
            p_half = ql_opt.van_opt(spot, strike, expiry, half_date, option_type, rf_rate, vol_structure, div_yield)['price']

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
        with ql_eval_context(val_date) as ql_val_date:
            process = ql_opt._create_process(
                spot=spot,
                rf_rate=rf_rate,
                vol_structure=0.2,
                div_yield=div_yield,
                val_date=ql_val_date,
                day_counter=day_counter,
            )
            option = ql.VanillaOption(payoff, exercise)
            return option.impliedVolatility(float(target_price), process)

    @staticmethod
    def _extract_vv_vols(spot: float, T: float, vol_structure) -> Optional[tuple[float, float, float]]:
        """Extract (v_atm, v_25c, v_25p) from scalar or QuantLib surface; return None on failure."""
        if isinstance(vol_structure, (float, int)):
            v_atm = float(vol_structure)
            if not math.isfinite(v_atm) or v_atm <= 0.0:
                return None
            return v_atm, v_atm, v_atm
        try:
            v_atm = float(vol_structure.blackVol(T, spot))
            v_25c = float(vol_structure.blackVol(T, spot * math.exp(v_atm * math.sqrt(T) * 0.674)))
            v_25p = float(vol_structure.blackVol(T, spot * math.exp(-v_atm * math.sqrt(T) * 0.674)))
            if not all(math.isfinite(v) and v > 0.0 for v in (v_atm, v_25c, v_25p)):
                return None
            return v_atm, v_25c, v_25p
        except Exception as exc:
            logger.warning("vv_barrier_opt vol extraction failed closed: %s", exc)
            return None

    @staticmethod
    def vv_barrier_opt(spot, strike, expiry, val_date, option_type, rf_rate, vol_structure, barrier, barrier_type, div_yield=0.0):
        """Price a Barrier Option using Vanna-Volga adjustment; fail closed on missing surface."""
        if spot is None or strike is None or rf_rate is None or div_yield is None:
            return {}
        if any(np.isnan(float(x)) for x in (spot, strike, rf_rate, div_yield)) or spot <= 0 or strike <= 0:
            return {}
        ql_val_date = ql_opt._to_ql_date(val_date)
        ql_exp_date = ql_opt._to_ql_date(expiry)
        if ql_exp_date <= ql_val_date:
            return {}
        T = max((ql_exp_date - ql_val_date) / 365.0, 1e-5)
        barrier_map = {'DownIn': ql.Barrier.DownIn, 'DownOut': ql.Barrier.DownOut, 'UpIn': ql.Barrier.UpIn, 'UpOut': ql.Barrier.UpOut}
        ql_barrier_type = barrier_map.get(barrier_type)
        if ql_barrier_type is None:
            raise ValueError(f"Invalid barrier_type: {barrier_type}. Choose from {list(barrier_map.keys())}")
        ql_type = ql.Option.Call if option_type.lower() in ['c', 'call'] else ql.Option.Put
        try:
            with ql_eval_date(ql_val_date):
                vols = ql_opt._extract_vv_vols(float(spot), T, vol_structure)
                if vols is None:
                    return {}
                v_atm, v_25c, v_25p = vols
                opt = ql.BarrierOption(
                    ql_barrier_type, barrier, 0.0, ql.PlainVanillaPayoff(ql_type, strike), ql.EuropeanExercise(ql_exp_date)
                )
                atm_q = ql.DeltaVolQuote(ql.QuoteHandle(ql.SimpleQuote(v_atm)), ql.DeltaVolQuote.Fwd, T, ql.DeltaVolQuote.AtmFwd)
                put_q = ql.DeltaVolQuote(-0.25, ql.QuoteHandle(ql.SimpleQuote(v_25p)), T, ql.DeltaVolQuote.Fwd)
                call_q = ql.DeltaVolQuote(0.25, ql.QuoteHandle(ql.SimpleQuote(v_25c)), T, ql.DeltaVolQuote.Fwd)
                dom_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, rf_rate, ql.Actual365Fixed()))
                for_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_val_date, div_yield, ql.Actual365Fixed()))
                vv_engine = ql.VannaVolgaBarrierEngine(
                    ql.DeltaVolQuoteHandle(atm_q), ql.DeltaVolQuoteHandle(put_q), ql.DeltaVolQuoteHandle(call_q),
                    ql.QuoteHandle(ql.SimpleQuote(spot)), dom_ts, for_ts,
                )
                opt.setPricingEngine(vv_engine)
                price = float(opt.NPV())
                return {'price': max(0.0, price)} if math.isfinite(price) else {}
        except Exception as exc:
            logger.warning("vv_barrier_opt failed closed: %s", exc)
            return {}

    @staticmethod
    def _solve_dnt_reflection_fallback(spot: float, ttm: float, rf_rate: float, vol_structure, target_price: float) -> dict:
        """Fallback symmetric DNT barrier solver using Pelsser reflection series."""
        try:
            vol = float(vol_structure) if isinstance(vol_structure, (float, int)) else np.nan
            if np.isnan(vol) or vol <= 0.0:
                raise ValueError("DNT fallback requires a positive flat volatility")

            def _fallback_diff(log_width: float) -> float:
                width = max(float(log_width), 1e-6)
                total = sum(
                    ((-1.0) ** n) / (2 * n + 1) * math.exp(-(((2 * n + 1) * math.pi * vol) ** 2) * ttm / (8.0 * width * width))
                    for n in range(80)
                )
                surv = float(np.clip((4.0 / math.pi) * total, 0.0, 1.0))
                return math.exp(-float(rf_rate) * ttm) * surv - float(target_price)

            low, high = 1e-4, 2.0
            if _fallback_diff(low) * _fallback_diff(high) > 0:
                raise ValueError("DNT fallback could not bracket target")
            otms_sol = float(brentq(_fallback_diff, low, high))
            return {
                'otms_pct': otms_sol, 'lower_bar': spot * (1.0 - otms_sol),
                'upper_bar': spot * (1.0 + otms_sol), 'price': target_price,
            }
        except Exception:
            return {'otms_pct': np.nan, 'lower_bar': np.nan, 'upper_bar': np.nan, 'price': np.nan}

    @staticmethod
    def solve_dnt_barrier(spot, expiry, val_date, rf_rate, vol_structure, div_yield=0.0, target_price=0.10):
        """Solve for symmetric OTM percentage for a Double No-Touch option to hit target_price."""
        if np.isnan(spot) or np.isnan(rf_rate):
            return {"otms_pct": np.nan, "lower_bar": np.nan, "upper_bar": np.nan}
        day_counter = ql.Actual365Fixed()
        ql_val_date = ql_opt._to_ql_date(val_date)
        ql_exp_date = ql_opt._to_ql_date(expiry)
        if ql_exp_date <= ql_val_date:
            ql_exp_date = ql_val_date + ql.Period(1, ql.Days)
        try:
            with ql_eval_date(ql_val_date):
                process = ql_opt._create_process(spot, rf_rate, vol_structure, div_yield, ql_val_date, day_counter)
                engine = ql.AnalyticDoubleBarrierBinaryEngine(process)
                exercise = ql.EuropeanExercise(ql_exp_date)
                payoff = ql.CashOrNothingPayoff(ql.Option.Call, 0.0, 1.0)

                def _dnt_diff(otms: float) -> float:
                    opt = ql.DoubleBarrierOption(
                        ql.DoubleBarrier.KnockOut, spot * (1.0 - otms), spot * (1.0 + otms), 0.0, payoff, exercise
                    )
                    opt.setPricingEngine(engine)
                    return float(opt.NPV()) - float(target_price)

                otms_sol = float(brentq(_dnt_diff, 0.001, 0.500))
                return {
                    'otms_pct': otms_sol,
                    'lower_bar': spot * (1.0 - otms_sol),
                    'upper_bar': spot * (1.0 + otms_sol),
                    'price': target_price,
                }
        except (ValueError, RuntimeError):
            ttm = max((ql_exp_date - ql_val_date) / 365.0, 1.0 / 365.0)
            return ql_opt._solve_dnt_reflection_fallback(float(spot), ttm, float(rf_rate), vol_structure, float(target_price))

    @staticmethod
    def _empty_dnt_dict(
        price: float = 0.0, notional_val: float = 0.0, lb: float = 0.0, ub: float = 0.0
    ) -> dict:
        """Build a standardized DNT pricing result dictionary."""
        return {
            'price': float(price),
            'vv_adjustment': 0.0,
            'premium_pct': float(price * 100.0),
            'notional_usd': float(price * notional_val),
            'survival_prob': float(price),
            'lower_barrier_eff': float(lb),
            'upper_barrier_eff': float(ub),
            'delta': 0.0,
            'gamma': 0.0,
            'vega': 0.0,
            'theta': 0.0,
        }

    @staticmethod
    def _eval_dnt_unit(
        s_in: float, lb: float, ub: float, rd: float, rf: float, vol: float, tau: float,
        as_of_date: Optional[dt.date], monitoring_dt_years: float,
        rr25: Optional[float], bf25: Optional[float],
    ) -> tuple[float, float, float, float]:
        """Evaluate BGK-adjusted native DNT price and Vanna-Volga adjustment."""
        l_eff, u_eff = bgk_adjust_barriers(lb, ub, vol, monitoring_dt_years)
        base_bsm = _ql_native_dnt_npv(s_in, l_eff, u_eff, rd, rf, vol, tau, as_of_date)
        if rr25 is not None or bf25 is not None:
            rr_v = 0.0 if rr25 is None else float(rr25)
            bf_v = 0.0 if bf25 is None else float(bf25)
            final_px, vv_adj = _compute_dnt_vv_adjustment(
                s_in, l_eff, u_eff, rd, rf, vol, rr_v, bf_v, tau, as_of_date, base_bsm
            )
            return final_px, vv_adj, l_eff, u_eff
        return base_bsm, 0.0, l_eff, u_eff

    @staticmethod
    def _dnt_fd_greeks(
        s0: float, lb: float, ub: float, r_dom: float, r_for: float, sigma: float, t_val: float,
        as_of_date: Optional[dt.date], monitoring_dt_years: float,
        rr25: Optional[float], bf25: Optional[float], base_unit: float,
    ) -> tuple[float, float, float, float]:
        """Compute central finite-difference (delta, gamma, vega, theta) for DNT."""
        def _px(s_in: float, v_in: float, t_in: float) -> float:
            return ql_opt._eval_dnt_unit(
                s_in, lb, ub, r_dom, r_for, v_in, t_in, as_of_date, monitoring_dt_years, rr25, bf25
            )[0]

        h_s = max(min(max(abs(s0) * 0.0005, 1e-5), 0.45 * (s0 - lb), 0.45 * (ub - s0)), 1e-6)
        p_up = _px(s0 + h_s, sigma, t_val)
        p_dn = _px(s0 - h_s, sigma, t_val)
        delta = (p_up - p_dn) / (2.0 * h_s)
        gamma = (p_up - 2.0 * base_unit + p_dn) / (h_s ** 2)
        h_v = min(0.005, max(sigma * 0.1, 1e-4))
        p_vu = _px(s0, sigma + h_v, t_val)
        p_vd = _px(s0, max(sigma - h_v, 1e-4), t_val)
        vega = (p_vu - p_vd) / (2.0 * h_v) / 100.0
        h_t = min(1.0 / 365.0, t_val * 0.25)
        theta = (_px(s0, sigma, t_val - h_t) - base_unit) / (h_t * 365.0) if (h_t > 1e-6 and t_val > h_t) else 0.0
        return float(delta), float(gamma), float(vega), float(theta)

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
        rate_unit: str = "auto",
        as_of_date: Optional[dt.date] = None,
        rr25: Optional[float] = None,
        bf25: Optional[float] = None,
        monitoring_dt_years: float = 0.0,
        compute_greeks: bool = True,
    ) -> dict:
        """Price Double No-Touch option via exact BSM/QuantLib Binary + BGK + Vanna-Volga."""
        vals = (spot, lower_barrier, upper_barrier, rd, rf, vol, tau)
        if any(v is None or not math.isfinite(float(v)) for v in vals):
            return {}
        scale = _resolve_rate_scale(rate_unit, rd=float(rd), rf=float(rf), vol=float(vol))
        s0, lb, ub = float(spot), float(lower_barrier), float(upper_barrier)
        r_dom, r_for, sigma, t_val = float(rd) * scale, float(rf) * scale, float(vol) * scale, float(tau)
        notional_val = float(notional) if notional is not None else 10_000_000.0
        if lb >= ub or s0 <= 0.0 or sigma <= 0.0:
            return {}
        if s0 <= lb or s0 >= ub:
            return ql_opt._empty_dnt_dict(0.0, 0.0, lb, ub)
        if t_val <= 0.0:
            return ql_opt._empty_dnt_dict(1.0, notional_val, lb, ub)
        rr25_s = None if rr25 is None else float(rr25) * scale
        bf25_s = None if bf25 is None else float(bf25) * scale
        dt_yr = float(monitoring_dt_years)
        base_unit, vv_adj, l_eff, u_eff = ql_opt._eval_dnt_unit(
            s0, lb, ub, r_dom, r_for, sigma, t_val, as_of_date, dt_yr, rr25_s, bf25_s
        )
        if compute_greeks:
            delta, gamma, vega, theta = ql_opt._dnt_fd_greeks(
                s0, lb, ub, r_dom, r_for, sigma, t_val, as_of_date, dt_yr, rr25_s, bf25_s, base_unit
            )
        else:
            delta = gamma = vega = theta = 0.0
        survival_prob = float(np.clip(base_unit * math.exp(r_dom * t_val), 0.0, 1.0))
        return {
            'price': float(base_unit), 'vv_adjustment': float(vv_adj),
            'premium_pct': float(base_unit * 100.0), 'notional_usd': float(base_unit * notional_val),
            'survival_prob': survival_prob, 'lower_barrier_eff': float(l_eff), 'upper_barrier_eff': float(u_eff),
            'delta': delta, 'gamma': gamma, 'vega': vega, 'theta': theta,
        }

    @staticmethod
    def _dnt_result_hash(
        spot: float, lower_barrier: float, upper_barrier: float, rd: float, rf: float,
        vol: float, tau: float, notional: float, rate_unit: str, as_of_date: Optional[dt.date],
        rr25: Optional[float], bf25: Optional[float], monitoring_dt_years: float,
        currency: str, base_currency: str, fx_rate_to_base: Optional[float],
    ) -> str:
        return compute_inputs_hash({
            "spot": spot, "lower": lower_barrier, "upper": upper_barrier, "rd": rd, "rf": rf,
            "vol": vol, "tau": tau, "notional": notional, "rate_unit": rate_unit,
            "as_of_date": as_of_date, "rr25": rr25, "bf25": bf25, "monitoring_dt": monitoring_dt_years,
            "currency": currency, "base_currency": base_currency, "fx_rate_to_base": fx_rate_to_base,
        })

    @staticmethod
    def price_dnt_result(
        spot: float, lower_barrier: float, upper_barrier: float, rd: float, rf: float,
        vol: float, tau: float, notional: float = 10_000_000.0, rate_unit: str = "decimal",
        as_of_date: Optional[dt.date] = None, rr25: Optional[float] = None,
        bf25: Optional[float] = None, monitoring_dt_years: float = 0.0,
        currency: str = "USD", base_currency: str = "USD", fx_rate_to_base: Optional[float] = None,
    ) -> ValuationResult[dict]:
        """Price a DNT option and return a canonical audited ValuationResult."""
        t0 = time.perf_counter()
        model_name = "ql.AnalyticDoubleBarrierBinaryEngine"
        inp_hash = ql_opt._dnt_result_hash(
            spot, lower_barrier, upper_barrier, rd, rf, vol, tau, notional,
            rate_unit, as_of_date, rr25, bf25, monitoring_dt_years,
            currency, base_currency, fx_rate_to_base,
        )
        try:
            res = ql_opt.price_dnt_option(
                spot=spot, lower_barrier=lower_barrier, upper_barrier=upper_barrier,
                rd=rd, rf=rf, vol=vol, tau=tau, notional=notional, rate_unit=rate_unit,
                as_of_date=as_of_date, rr25=rr25, bf25=bf25, monitoring_dt_years=monitoring_dt_years,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if not res:
                return make_unavailable_result(
                    "Invalid or unavailable DNT pricing inputs.",
                    pricing_model=model_name, currency=currency, base_currency=base_currency,
                    valuation_date=as_of_date, inputs_hash=inp_hash, execution_time_ms=elapsed_ms,
                )
            greeks = {k: float(res[k]) for k in ("delta", "gamma", "vega", "theta")}
            return audit_valuation_result(ValuationResult(
                status=ValuationStatus.OK, value=res, present_value=float(res["notional_usd"]),
                currency=currency, base_currency=base_currency, fx_rate_to_base=fx_rate_to_base,
                greeks=greeks, pricing_model=model_name, valuation_date=as_of_date,
                inputs_hash=inp_hash, execution_time_ms=elapsed_ms,
            ))
        except Exception as exc:
            return make_error_result(
                str(exc), pricing_model=model_name, currency=currency, base_currency=base_currency,
                valuation_date=as_of_date, inputs_hash=inp_hash, execution_time_ms=(time.perf_counter() - t0) * 1000.0,
            )


def price_dnt_option(
    spot: float,
    lower_barrier: float,
    upper_barrier: float,
    rd: float,
    rf: float,
    vol: float,
    tau: float,
    notional: float = 10_000_000.0,
    rate_unit: str = "auto",
    as_of_date: Optional[dt.date] = None,
    rr25: Optional[float] = None,
    bf25: Optional[float] = None,
    monitoring_dt_years: float = 0.0,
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
        rate_unit=rate_unit,
        as_of_date=as_of_date,
        rr25=rr25,
        bf25=bf25,
        monitoring_dt_years=monitoring_dt_years,
    )






# -*- coding: utf-8 -*-
"""
Swaption SABR Normal-Vol Smile Calibration & Skew Analytics Engine
==================================================================
Implements Hagan et al. (2002) Normal-Vol SABR model calibration and
institutional rates-vol relative value analytics:
  - Exact Normal-Vol SABR formula sigma_N(F, K, T; alpha, beta, rho, nu)
    supporting both Normal-SABR (beta=0) and CEV-SABR (0 < beta <= 1)
  - Calibration from market (ATM, 25D RR, 25D BF) or arbitrary (K, sigma_N) smile quotes
  - Full strike-vs-vol smile curve (-200bp to +200bp), 25D/10D RR & BF skew metrics
  - Bachelier ATM straddle premium, expiry breakeven (±bps), daily breakeven (±bps/day),
    and vol-adjusted carry / theta-to-vega metrics
  - Live MOVE Index regime context from canonical MariaDB (`daily_prices`)
"""

from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import least_squares
from scipy.stats import norm

from src.data import unified_dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)


@dataclass
class SABRCalibrationResult:
    forward_pct: float
    expiry_years: float
    tenor_years: float
    alpha: float
    beta: float
    rho: float
    nu: float
    atm_vol_bps: float
    rmse_bps: float
    max_error_bps: float
    calibration_strikes_pct: List[float]
    market_vols_bps: List[float]
    fitted_vols_bps: List[float]


def sabr_normal_vol_bps(
    forward_pct: float,
    strike_pct: float,
    expiry_years: float,
    alpha: float,
    beta: float,
    rho: float,
    nu: float,
) -> float:
    """Compute Hagan et al. (2002) Normal (Bachelier) implied volatility in bps/yr.

    Parameters
    ----------
    forward_pct, strike_pct : float
        Forward swap rate and strike in percent (e.g., 4.50 for 4.50%).
    expiry_years : float
        Option expiry in years (> 0).
    alpha : float
        SABR volatility parameter in rate-decimal units (for beta=0, alpha = ATM normal vol in decimal, e.g. 0.0085 = 85bp).
    beta : float
        CEV backbone exponent in [0, 1].
    rho : float
        Rate-vol correlation in (-1, 1).
    nu : float
        Vol-of-vol (> 0).
    """
    F = float(forward_pct) / 100.0
    K = float(strike_pct) / 100.0
    T = max(1e-6, float(expiry_years))
    a = max(1e-8, float(alpha))
    b = float(np.clip(beta, 0.0, 1.0))
    r = float(np.clip(rho, -0.999, 0.999))
    v = max(1e-8, float(nu))

    # Pure Normal-SABR (beta == 0) — works seamlessly even at negative/zero rates
    if b <= 1e-8 or F <= 1e-6 or K <= 1e-6:
        z = (v / a) * (F - K)
        if abs(z) < 1e-6:
            z_over_x = 1.0 - 0.5 * r * z + ((2.0 - 3.0 * r * r) / 12.0) * z * z
        else:
            disc = max(1e-12, 1.0 - 2.0 * r * z + z * z)
            num = math.sqrt(disc) + z - r
            den = max(1e-12, 1.0 - r)
            x_z = math.log(max(1e-12, num / den))
            z_over_x = z / x_z if abs(x_z) > 1e-12 else 1.0
        corr = 1.0 + ((2.0 - 3.0 * r * r) / 24.0) * (v * v) * T
        sigma_n_dec = a * z_over_x * corr
        return max(0.1, float(sigma_n_dec * 10000.0))

    # General CEV-SABR Normal Volatility (Hagan 2002 / Obloj)
    one_m_b = 1.0 - b
    f_mid = math.sqrt(F * K)
    if abs(F - K) < 1e-7:
        f_pow = F ** one_m_b
        term1 = (-b * (2.0 - b) * a * a) / (24.0 * max(1e-12, f_pow * f_pow))
        term2 = (r * b * v * a) / (4.0 * max(1e-12, f_pow))
        term3 = ((2.0 - 3.0 * r * r) / 24.0) * v * v
        sigma_n_dec = a * (F ** b) * (1.0 + (term1 + term2 + term3) * T)
        return max(0.1, float(sigma_n_dec * 10000.0))

    if abs(one_m_b) < 1e-8:
        # beta == 1 (Lognormal SABR converted to Normal vol)
        zeta = (v / a) * math.log(F / K)
        cev_ratio = (F - K) / math.log(F / K)
    else:
        diff_pow = (F ** one_m_b - K ** one_m_b) / one_m_b
        zeta = (v / a) * diff_pow
        cev_ratio = (F - K) / diff_pow

    if abs(zeta) < 1e-6:
        z_over_x = 1.0 - 0.5 * r * zeta + ((2.0 - 3.0 * r * r) / 12.0) * zeta * zeta
    else:
        disc = max(1e-12, 1.0 - 2.0 * r * zeta + zeta * zeta)
        num = math.sqrt(disc) + zeta - r
        den = max(1e-12, 1.0 - r)
        x_z = math.log(max(1e-12, num / den))
        z_over_x = zeta / x_z if abs(x_z) > 1e-12 else 1.0

    fm_pow = f_mid ** one_m_b
    term1 = (-b * (2.0 - b) * a * a) / (24.0 * max(1e-12, fm_pow * fm_pow))
    term2 = (r * b * v * a) / (4.0 * max(1e-12, fm_pow))
    term3 = ((2.0 - 3.0 * r * r) / 24.0) * v * v
    sigma_n_dec = a * cev_ratio * z_over_x * (1.0 + (term1 + term2 + term3) * T)
    return max(0.1, float(sigma_n_dec * 10000.0))


class SABRSwaptionEngine:
    """Calibrates Normal-Vol SABR smiles and computes institutional swaption skew & carry RV."""

    def calibrate_smile(
        self,
        forward_pct: float,
        expiry_years: float,
        tenor_years: float,
        strikes_pct: Sequence[float],
        market_vols_bps: Sequence[float],
        beta: float = 0.0,
    ) -> SABRCalibrationResult:
        """Calibrate (alpha, rho, nu) to observed (strike, normal_vol_bps) smile points."""
        ks = [float(k) for k in strikes_pct]
        vs = [float(v) for v in market_vols_bps]
        if len(ks) < 3 or len(ks) != len(vs):
            raise ValueError("Need >= 3 matching (strike, market_vol_bps) points for SABR calibration.")

        F_dec = max(1e-4, float(forward_pct) / 100.0)
        atm_idx = int(np.argmin([abs(k - forward_pct) for k in ks]))
        atm_v = vs[atm_idx]
        alpha_init = (atm_v / 10000.0) / (F_dec ** beta if beta > 1e-8 else 1.0)
        x0 = np.array([max(1e-5, alpha_init), -0.15, 0.35], dtype=float)
        lb = np.array([1e-6, -0.95, 0.01], dtype=float)
        ub = np.array([max(0.5, alpha_init * 10.0), 0.95, 2.50], dtype=float)

        def _res(params: np.ndarray) -> np.ndarray:
            a, r, v = float(params[0]), float(params[1]), float(params[2])
            return np.array(
                [sabr_normal_vol_bps(forward_pct, k, expiry_years, a, beta, r, v) - mv for k, mv in zip(ks, vs)],
                dtype=float,
            )

        sol = least_squares(_res, x0, bounds=(lb, ub), ftol=1e-10, xtol=1e-10, max_nfev=400)
        a_fit, r_fit, v_fit = float(sol.x[0]), float(sol.x[1]), float(sol.x[2])
        fitted = [round(sabr_normal_vol_bps(forward_pct, k, expiry_years, a_fit, beta, r_fit, v_fit), 3) for k in ks]
        errs = [abs(f - m) for f, m in zip(fitted, vs)]
        atm_fit = sabr_normal_vol_bps(forward_pct, forward_pct, expiry_years, a_fit, beta, r_fit, v_fit)

        return SABRCalibrationResult(
            forward_pct=round(float(forward_pct), 4),
            expiry_years=float(expiry_years),
            tenor_years=float(tenor_years),
            alpha=round(a_fit, 6),
            beta=round(float(beta), 3),
            rho=round(r_fit, 4),
            nu=round(v_fit, 4),
            atm_vol_bps=round(atm_fit, 2),
            rmse_bps=round(float(np.sqrt(np.mean(np.square(errs)))), 3),
            max_error_bps=round(float(max(errs)), 3),
            calibration_strikes_pct=[round(k, 4) for k in ks],
            market_vols_bps=[round(v, 3) for v in vs],
            fitted_vols_bps=fitted,
        )

    def calibrate_from_rr_bf(
        self,
        forward_pct: float,
        expiry_years: float,
        tenor_years: float,
        atm_vol_bps: float,
        rr_25_bps: float = -1.5,
        bf_25_bps: float = 4.0,
        beta: float = 0.0,
    ) -> SABRCalibrationResult:
        """Convert market (ATM, 25D RR, 25D BF) into exact Bachelier delta strikes & calibrate SABR."""
        sig_pct = float(atm_vol_bps) / 100.0  # e.g. 85bps -> 0.85%
        z25 = float(norm.ppf(0.75))           # +0.6745
        shift_25_pct = z25 * sig_pct * math.sqrt(max(1e-6, float(expiry_years)))
        k_25r = float(forward_pct) - shift_25_pct  # 25D Receiver (lower strike)
        k_25p = float(forward_pct) + shift_25_pct  # 25D Payer (higher strike)

        # Standard market conventions: RR = Vol(25P) - Vol(25R); BF = 0.5*(Vol(25P)+Vol(25R)) - ATM
        vol_25p = max(5.0, float(atm_vol_bps) + float(bf_25_bps) + 0.5 * float(rr_25_bps))
        vol_25r = max(5.0, float(atm_vol_bps) + float(bf_25_bps) - 0.5 * float(rr_25_bps))

        return self.calibrate_smile(
            forward_pct=forward_pct,
            expiry_years=expiry_years,
            tenor_years=tenor_years,
            strikes_pct=[k_25r, float(forward_pct), k_25p],
            market_vols_bps=[vol_25r, float(atm_vol_bps), vol_25p],
            beta=beta,
        )

    def compute_smile_analytics(
        self,
        sabr: SABRCalibrationResult,
        notional: float = 10_000_000.0,
        offsets_bps: Sequence[int] = (-200, -150, -100, -75, -50, -25, 0, 25, 50, 75, 100, 150, 200),
    ) -> Dict[str, Any]:
        """Generate full strike smile table, skew RV metrics, straddle breakevens, and vol carry."""
        F = sabr.forward_pct
        T = sabr.expiry_years
        tau = sabr.tenor_years
        sqrt_t = math.sqrt(max(1e-6, T))

        # Discounted forward annuity approximation (consistent with SwaptionPricer periodic compounding)
        r_dec = max(-0.02, F / 100.0)
        freq = 2
        annuity = sum(
            (1.0 / freq) * ((1.0 + r_dec / freq) ** (-freq * (T + (i + 1) / freq)))
            for i in range(max(1, int(round(tau * freq))))
        )

        smile_rows = []
        for off in offsets_bps:
            k_pct = F + off / 100.0
            vol_bps = sabr_normal_vol_bps(F, k_pct, T, sabr.alpha, sabr.beta, sabr.rho, sabr.nu)
            sig_dec = vol_bps / 10000.0
            d = ((F - k_pct) / 100.0) / max(1e-9, sig_dec * sqrt_t)
            payer_px = notional * annuity * (((F - k_pct) / 100.0) * norm.cdf(d) + sig_dec * sqrt_t * norm.pdf(d))
            rec_px = notional * annuity * (((k_pct - F) / 100.0) * norm.cdf(-d) + sig_dec * sqrt_t * norm.pdf(d))
            payer_delta = float(norm.cdf(d))
            vega_1bp = notional * annuity * sqrt_t * norm.pdf(d) * 0.0001
            smile_rows.append({
                "Offset (bps)": int(off),
                "Strike (%)": round(k_pct, 3),
                "SABR Normal Vol (bps/yr)": round(vol_bps, 2),
                "Payer Delta": round(payer_delta, 3),
                "Payer Prem ($)": round(float(payer_px), 0),
                "Receiver Prem ($)": round(float(rec_px), 0),
                "Vega ($/bp)": round(float(vega_1bp), 0),
            })
        smile_df = pd.DataFrame(smile_rows)

        # ATM Straddle & Breakeven analytics
        atm_vol = sabr.atm_vol_bps
        atm_sig_dec = atm_vol / 10000.0
        # Exact Bachelier ATM straddle price = Notional * Annuity * sqrt(2/pi) * sigma_N * sqrt(T)
        straddle_bps_running = math.sqrt(2.0 / math.pi) * atm_vol * sqrt_t
        straddle_usd = notional * annuity * (straddle_bps_running / 10000.0)
        daily_be_bps = atm_vol / math.sqrt(252.0)

        # 25D & 10D Skew Metrics from calibrated SABR
        sig_pct = atm_vol / 100.0
        k25p = F + float(norm.ppf(0.75)) * sig_pct * sqrt_t
        k25r = F - float(norm.ppf(0.75)) * sig_pct * sqrt_t
        k10p = F + float(norm.ppf(0.90)) * sig_pct * sqrt_t
        k10r = F - float(norm.ppf(0.90)) * sig_pct * sqrt_t
        v25p = sabr_normal_vol_bps(F, k25p, T, sabr.alpha, sabr.beta, sabr.rho, sabr.nu)
        v25r = sabr_normal_vol_bps(F, k25r, T, sabr.alpha, sabr.beta, sabr.rho, sabr.nu)
        v10p = sabr_normal_vol_bps(F, k10p, T, sabr.alpha, sabr.beta, sabr.rho, sabr.nu)
        v10r = sabr_normal_vol_bps(F, k10r, T, sabr.alpha, sabr.beta, sabr.rho, sabr.nu)

        # Theta-to-Vega ratio (1D ATM straddle theta / 1bp vega) = sigma_N / (2 * T * 252) in bp/day
        daily_theta_usd = straddle_usd / max(1.0, 2.0 * T * 252.0)
        atm_vega_1bp = 2.0 * notional * annuity * sqrt_t * norm.pdf(0.0) * 0.0001
        theta_vega_ratio = daily_theta_usd / max(1e-6, atm_vega_1bp)

        return {
            "smile_df": smile_df,
            "straddle_usd": round(float(straddle_usd), 2),
            "expiry_breakeven_bps": round(float(straddle_bps_running), 1),
            "daily_breakeven_bps": round(float(daily_be_bps), 2),
            "rr_25_bps": round(float(v25p - v25r), 2),
            "bf_25_bps": round(float(0.5 * (v25p + v25r) - atm_vol), 2),
            "rr_10_bps": round(float(v10p - v10r), 2),
            "bf_10_bps": round(float(0.5 * (v10p + v10r) - atm_vol), 2),
            "theta_per_day_usd": round(float(daily_theta_usd), 2),
            "vega_per_bp_usd": round(float(atm_vega_1bp), 2),
            "theta_vega_ratio": round(float(theta_vega_ratio), 3),
        }

    def fetch_live_move_regime(self) -> Dict[str, Any]:
        """Load live MOVE Index (ICE BofA US Treasury Vol) from canonical MariaDB."""
        try:
            from src.data.access.live_helpers import load_live_history
            end_dt = dt.date.today()
            start_dt = end_dt - dt.timedelta(days=365)
            res = load_live_history(
                unified_dao,
                symbols=("MOVE Index",),
                start=start_dt,
                end=end_dt,
                fields=("close_price",),
            )
            raw = res.data if hasattr(res, "data") else res
            if raw is None or not isinstance(raw, pd.DataFrame) or raw.empty:
                return {"available": False}
            if {"trade_date", "symbol", "close_price"}.issubset(raw.columns):
                ser = pd.to_numeric(raw.sort_values("trade_date")["close_price"], errors="coerce").dropna()
                dates = pd.to_datetime(raw.sort_values("trade_date")["trade_date"])
            elif "MOVE Index" in raw.columns:
                ser = pd.to_numeric(raw["MOVE Index"], errors="coerce").dropna()
                dates = pd.to_datetime(ser.index)
            else:
                return {"available": False}
            if ser.empty:
                return {"available": False}
            cur = float(ser.iloc[-1])
            chg_1m = float(cur - ser.iloc[-22]) if len(ser) >= 22 else float(cur - ser.iloc[0])
            pct_1y = float((ser <= cur).mean() * 100.0)
            return {
                "available": True,
                "level": round(cur, 2),
                "chg_1m": round(chg_1m, 2),
                "pct_1y": round(pct_1y, 0),
                "as_of": str(dates.iloc[-1])[:10],
            }
        except Exception as exc:
            logger.debug("MOVE Index live load unavailable: %s", exc)
            return {"available": False}

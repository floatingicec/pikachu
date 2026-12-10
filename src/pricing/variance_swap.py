"""Variance Swap Pricing, Demeterfi Log-Contract Replication & MTM Utilities."""

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Optional

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)


def _black76_option_price(
    forward: float,
    strike: float,
    tau: float,
    vol: float,
    rate: float,
    is_call: bool,
) -> float:
    """Discounted Black-76 European option price for log-contract strip integration."""
    if tau <= 0.0 or vol <= 0.0 or forward <= 0.0 or strike <= 0.0:
        df = math.exp(-rate * max(tau, 0.0))
        return df * max((forward - strike) if is_call else (strike - forward), 0.0)
    sqrt_t = math.sqrt(tau)
    sig_rt = vol * sqrt_t
    d1 = (math.log(forward / strike) + 0.5 * vol * vol * tau) / sig_rt
    d2 = d1 - sig_rt
    df = math.exp(-rate * tau)
    if is_call:
        return float(df * (forward * norm.cdf(d1) - strike * norm.cdf(d2)))
    return float(df * (strike * norm.cdf(-d2) - forward * norm.cdf(-d1)))


def _demeterfi_strip_variance(
    vol_surface: pd.DataFrame,
    forward: Optional[float] = None,
    spot: Optional[float] = None,
    rate: float = 0.0,
    tau: float = 30.0 / 365.0,
) -> float:
    """Compute fair variance swap strike K_var via Demeterfi et al. (1999) / VIX strip formula:

        K_var = (2 * exp(r*T) / T) * sum_i (dK_i / K_i^2) * Q(K_i) - (1/T) * (F / K_0 - 1)^2

    Supports option DataFrames containing `strike` plus either:
      - `call_price` / `put_price` (or `otm_price` / `price`), OR
      - `iv` / `implied_vol` (or `vol`) in decimal (or % if median > 1.5).
    """
    if vol_surface is None or not isinstance(vol_surface, pd.DataFrame) or vol_surface.empty:
        raise ValueError(f"DataStatus.{DataStatus.UNAVAILABLE.value}: empty volatility surface")
    if tau <= 0.0:
        raise ValueError(f"tau must be positive, got {tau}")

    cols = {str(c).lower(): c for c in vol_surface.columns}
    strike_col = cols.get("strike") or cols.get("k")
    if strike_col is None:
        raise ValueError("vol_surface must include a 'strike' column for strip replication")

    df = vol_surface.copy()
    df["_k"] = pd.to_numeric(df[strike_col], errors="coerce")
    df = df.dropna(subset=["_k"])
    df = df[df["_k"] > 0.0].sort_values("_k").drop_duplicates("_k").reset_index(drop=True)
    if len(df) < 2:
        raise ValueError(f"DataStatus.{DataStatus.UNAVAILABLE.value}: need >= 2 valid strikes for strip integration")

    strikes = df["_k"].to_numpy(dtype=float)

    # Resolve forward F
    if forward is not None and forward > 0.0:
        fwd = float(forward)
    elif spot is not None and spot > 0.0:
        fwd = float(spot) * math.exp(float(rate) * float(tau))
    elif "forward" in cols and pd.to_numeric(df[cols["forward"]], errors="coerce").notna().any():
        fwd = float(pd.to_numeric(df[cols["forward"]], errors="coerce").dropna().iloc[0])
    elif "spot" in cols and pd.to_numeric(df[cols["spot"]], errors="coerce").notna().any():
        fwd = float(pd.to_numeric(df[cols["spot"]], errors="coerce").dropna().iloc[0]) * math.exp(rate * tau)
    else:
        fwd = float(np.median(strikes))

    # K_0 = largest strike <= F (fallback to smallest strike if F < min(K))
    le_mask = strikes <= fwd
    k0_idx = int(np.where(le_mask)[0][-1]) if le_mask.any() else 0
    k0 = float(strikes[k0_idx])

    call_col = cols.get("call_price") or cols.get("call")
    put_col = cols.get("put_price") or cols.get("put")
    otm_col = cols.get("otm_price") or cols.get("price") or cols.get("mid")
    iv_col = cols.get("iv") or cols.get("implied_vol") or cols.get("vol") or cols.get("sigma")

    q_prices = np.zeros(len(strikes), dtype=float)
    if call_col is not None and put_col is not None:
        calls = pd.to_numeric(df[call_col], errors="coerce").to_numpy(dtype=float)
        puts = pd.to_numeric(df[put_col], errors="coerce").to_numpy(dtype=float)
        for i, k in enumerate(strikes):
            if k < k0:
                q_prices[i] = puts[i]
            elif k > k0:
                q_prices[i] = calls[i]
            else:
                q_prices[i] = 0.5 * (puts[i] + calls[i])
    elif otm_col is not None:
        q_prices = pd.to_numeric(df[otm_col], errors="coerce").to_numpy(dtype=float)
    elif iv_col is not None:
        ivs = pd.to_numeric(df[iv_col], errors="coerce").to_numpy(dtype=float)
        if np.nanmedian(ivs) > 1.5:
            ivs = ivs / 100.0
        for i, (k, sig) in enumerate(zip(strikes, ivs)):
            if not math.isfinite(sig) or sig <= 0.0:
                q_prices[i] = np.nan
            elif k < k0:
                q_prices[i] = _black76_option_price(fwd, k, tau, sig, rate, is_call=False)
            elif k > k0:
                q_prices[i] = _black76_option_price(fwd, k, tau, sig, rate, is_call=True)
            else:
                c_px = _black76_option_price(fwd, k, tau, sig, rate, is_call=True)
                p_px = _black76_option_price(fwd, k, tau, sig, rate, is_call=False)
                q_prices[i] = 0.5 * (c_px + p_px)
    else:
        raise ValueError(
            "vol_surface must contain call_price/put_price, otm_price, or iv/implied_vol columns"
        )

    valid = np.isfinite(q_prices) & (q_prices >= 0.0)
    strikes = strikes[valid]
    q_prices = q_prices[valid]
    if len(strikes) < 2:
        raise ValueError(f"DataStatus.{DataStatus.UNAVAILABLE.value}: insufficient valid option quotes")

    # Trapezoidal strike spacings dK_i (CBOE VIX / Demeterfi discrete quadrature)
    dk = np.empty_like(strikes)
    dk[0] = strikes[1] - strikes[0]
    dk[-1] = strikes[-1] - strikes[-2]
    if len(strikes) > 2:
        dk[1:-1] = 0.5 * (strikes[2:] - strikes[:-2])

    integral = float(np.sum((dk / (strikes ** 2)) * q_prices))
    k_var = (2.0 * math.exp(rate * tau) / tau) * integral - (1.0 / tau) * ((fwd / k0) - 1.0) ** 2
    return float(max(0.0, k_var))


def compute_fair_var_strike(
    vol_surface: Optional[pd.DataFrame],
    ticker: str = "SPX Index",
    *,
    spot: Optional[float] = None,
    forward: Optional[float] = None,
    rate: float = 0.0,
    tau: float = 30.0 / 365.0,
) -> float:
    """Compute fair annualized variance swap strike K_var (decimal variance, e.g. 0.04 for 20% vol).

    1. When `vol_surface` is a populated strike strip DataFrame, applies Demeterfi et al. (1999)
       log-contract OTM option strip integration.
    2. Otherwise queries UnifiedDAO for live implied-vol index (`VIX Index` for SPX, else `ticker`).
    3. Fails closed with `ValueError("DataStatus.UNAVAILABLE: ...")` when neither source is available.
    """
    if vol_surface is not None and isinstance(vol_surface, pd.DataFrame) and not vol_surface.empty:
        return _demeterfi_strip_variance(
            vol_surface, forward=forward, spot=spot, rate=rate, tau=tau
        )

    try:
        from src.data import unified_dao
        from src.data.access.types import AccessPolicy

        iv_ticker = "VIX Index" if "SPX" in str(ticker).upper() else str(ticker)
        end_dt = dt.date.today()
        start_dt = end_dt - dt.timedelta(days=30)
        res = unified_dao.market.history(
            symbols=(iv_ticker,),
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
            policy=AccessPolicy.ANALYSIS,
        )
        df = res.data if getattr(res, "data", None) is not None else None
        if df is not None and not df.empty:
            col = iv_ticker if iv_ticker in df.columns else df.columns[0]
            ser = pd.to_numeric(df[col], errors="coerce").dropna()
            if not ser.empty:
                raw_iv = float(ser.iloc[-1])
                implied_vol = raw_iv / 100.0 if raw_iv > 1.5 else raw_iv
                if implied_vol > 0.0 and math.isfinite(implied_vol):
                    return float(implied_vol ** 2)
    except Exception as exc:
        logger.debug("DAO implied vol lookup failed for %s: %s", ticker, exc)

    raise ValueError(
        f"DataStatus.{DataStatus.UNAVAILABLE.value}: Unable to compute fair variance swap strike for {ticker}"
    )


def compute_var_swap_mtm(
    strike: float,
    realized_var: float,
    notional: float,
    days_elapsed: int,
    total_days: int,
    implied_var: Optional[float] = None,
    rate: float = 0.0,
) -> float:
    """Compute mark-to-market of a seasoned variance swap (long variance notional).

        MTM = notional * exp(-r * T_rem) * ((t/T) * realized_var + ((T-t)/T) * implied_var - strike)

    where strike, realized_var, and implied_var are in consistent annualized variance units.
    """
    if total_days <= 0:
        raise ValueError(f"total_days must be positive, got {total_days}")
    t_el = max(0, min(int(days_elapsed), int(total_days)))
    w_real = float(t_el) / float(total_days)
    w_imp = 1.0 - w_real

    if w_imp > 0.0:
        if implied_var is None or not math.isfinite(float(implied_var)):
            raise ValueError(
                f"DataStatus.{DataStatus.UNAVAILABLE.value}: implied_var is required for variance swap MTM prior to maturity"
            )
        expected_var = w_real * float(realized_var) + w_imp * float(implied_var)
    else:
        expected_var = float(realized_var)

    t_rem_years = float(total_days - t_el) / 252.0
    discount = math.exp(-float(rate) * t_rem_years)
    return float(notional) * discount * (expected_var - float(strike))


def compute_vol_swap_convexity(
    fair_var_strike: float,
    vol_of_vol: float = 0.0,
    tau: float = 1.0,
) -> float:
    """Compute Demeterfi / Brockhaus-Long convexity adjustment (sqrt(K_var) - K_vol >= 0).

    By Jensen's inequality E[sigma] <= sqrt(E[sigma^2]). For annualized variance strike K_var
    and lognormal/normal volatility-of-volatility `vol_of_vol` over horizon `tau`:
        convexity_adj = (vol_of_vol^2 * tau) / (8 * sqrt(K_var))
    bounded above by sqrt(K_var). Returns 0.0 when vol_of_vol == 0.
    """
    k_var = float(fair_var_strike)
    if k_var < 0.0 or not math.isfinite(k_var):
        raise ValueError(f"fair_var_strike must be non-negative and finite, got {fair_var_strike}")
    if k_var == 0.0 or vol_of_vol <= 0.0 or tau <= 0.0:
        return 0.0
    sqrt_k = math.sqrt(k_var)
    adj = (float(vol_of_vol) ** 2 * float(tau)) / (8.0 * sqrt_k)
    return float(min(sqrt_k, max(0.0, adj)))

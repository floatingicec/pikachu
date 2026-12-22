# -*- coding: utf-8 -*-
"""
FX Digital & ERKO Strike × Barrier Structuring Grid & Historical Performance Engine
===================================================================================
Computes institutional FX exotics structuring grids from canonical MariaDB spot
history, live ATM/25RR/25BF volatility smile quotes, and OIS/forward implied rates:

1. Digital Option Matrix (Strike × Tenor):
   - Smile-adjusted Garman-Kohlhagen cash-or-nothing digital premium (% of payout)
   - Max Payout Multiple (1 / Premium)
   - Risk-neutral implied hit probability (%)
   - Empirical historical rolling-window Win / Hit Rate (%), Edge (Win - Premium),
     and Realized ROI (%) over configurable 1Y / 3Y / 5Y canonical spot history.

2. ERKO (European Reverse Knock-Out) Matrix (Strike × Barrier):
   - Exact static replication: ERKO = Vanilla(K) - Vanilla(B) - |B - K| * Digital(B)
   - Premium (% of notional), Discount vs Vanilla (%), Max Payout (% of notional),
     and Max Payout Multiple (Max Payout / Premium)
   - Empirical historical Expiry Survival Rate (%), Sweet-Spot Hit Rate (K < S_T < B),
     Continuous Path Survival Rate (RKO reference), and Realized Historical ROI (%).

Strictly Zero-Mock: fails closed with explicit ValueError / DataStatus.UNAVAILABLE
when live spot or vol data is absent.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.data import dao
from src.data.access.types import AccessPolicy
from src.data.fx_vol_surface_loader import _fwd_candidates, get_fx_pip_scale
from src.pricing.fx_sabr_slv_pricer import (
    FXSABRSmile,
    calibrate_fx_sabr_smile,
    estimate_exotic_bid_ask,
    fx_option_dates,
    sabr_digital_price,
    sabr_erko_price,
    slv_one_touch_price,
    slv_rko_batch_for_barrier,
)
from src.pricing.options_scanner import (
    _pair_to_bf_ticker,
    _pair_to_rr_ticker,
)
from src.pricing.vanna_volga_exotics import vanna_volga_price_and_greeks
from src.risk.vol_analyzer import _pair_to_spot_ticker, _pair_to_vol_ticker

logger = logging.getLogger(__name__)

_INSTRUMENTS_CACHE: Dict[str, Any] = {"ts": 0.0, "syms": set()}
_INSTRUMENTS_TTL_SEC = 300.0

DIGITAL_TENORS_MONTHS: Tuple[int, ...] = (1, 2, 3, 6, 12)
TENOR_TRADING_DAYS: Dict[int, int] = {1: 21, 2: 42, 3: 63, 6: 126, 12: 252}
TENOR_LABELS: Dict[int, str] = {1: "1M", 2: "2M", 3: "3M", 6: "6M", 12: "1Y"}

DEFAULT_STRIKE_STEP_PCT: float = 0.5
DEFAULT_BARRIER_STEP_PCT: float = 0.5


def build_strike_barrier_ladders(
    strike_step_pct: float = DEFAULT_STRIKE_STEP_PCT,
    barrier_step_pct: float = DEFAULT_BARRIER_STEP_PCT,
    *,
    n_digital_strikes: int = 7,
    n_erko_strikes: int = 5,
    n_erko_barriers: int = 6,
) -> Tuple[Tuple[float, ...], Tuple[float, ...], Tuple[float, ...]]:
    """Build Digital strike, ERKO strike, and ERKO barrier OTM % ladders from independent step sizes."""
    try:
        s_step = float(strike_step_pct)
    except (TypeError, ValueError):
        s_step = DEFAULT_STRIKE_STEP_PCT
    try:
        b_step = float(barrier_step_pct)
    except (TypeError, ValueError):
        b_step = DEFAULT_BARRIER_STEP_PCT
    if not math.isfinite(s_step) or s_step <= 0.0:
        s_step = DEFAULT_STRIKE_STEP_PCT
    if not math.isfinite(b_step) or b_step <= 0.0:
        b_step = DEFAULT_BARRIER_STEP_PCT
    s_step = round(min(5.0, max(0.1, s_step)), 4)
    b_step = round(min(5.0, max(0.1, b_step)), 4)

    digital_pcts = tuple(round(i * s_step, 4) for i in range(int(n_digital_strikes)))
    erko_strike_pcts = tuple(round(i * s_step, 4) for i in range(int(n_erko_strikes)))
    b_start = max(round(2.0 * b_step, 4), 0.5)
    erko_barrier_pcts = tuple(round(b_start + i * b_step, 4) for i in range(int(n_erko_barriers)))
    return digital_pcts, erko_strike_pcts, erko_barrier_pcts


DEFAULT_DIGITAL_OTM_PCTS, DEFAULT_ERKO_STRIKE_OTM_PCTS, DEFAULT_ERKO_BARRIER_OTM_PCTS = build_strike_barrier_ladders(
    DEFAULT_STRIKE_STEP_PCT, DEFAULT_BARRIER_STEP_PCT
)
DEFAULT_TOUCH_BARRIER_PCTS: Tuple[float, ...] = (2.0, 3.0, 4.0, 5.0, 6.5, 8.0, 10.0)
DEFAULT_DNT_SIDE_PCTS: Tuple[float, ...] = (2.0, 3.0, 4.0, 5.0, 6.5, 8.0)


def _format_fx_level(pair: str, val: float) -> str:
    if not np.isfinite(val):
        return "N/A"
    if abs(val) >= 200.0:
        return f"{val:,.2f}"
    if abs(val) >= 20.0:
        return f"{val:.2f}"
    return f"{val:.4f}"


def _gk_d1_d2(spot: float, strike: float, T: float, rd: float, rf: float, vol: float) -> Tuple[float, float]:
    s = max(1e-12, float(spot))
    k = max(1e-12, float(strike))
    t = max(1.0 / 365.0, float(T))
    sig = max(1e-4, float(vol))
    sqrt_t = math.sqrt(t)
    d1 = (math.log(s / k) + (rd - rf + 0.5 * sig * sig) * t) / (sig * sqrt_t)
    d2 = d1 - sig * sqrt_t
    return d1, d2


def _gk_vanilla_price(spot: float, strike: float, T: float, rd: float, rf: float, vol: float, is_call: bool) -> float:
    d1, d2 = _gk_d1_d2(spot, strike, T, rd, rf, vol)
    df_d = math.exp(-rd * T)
    df_f = math.exp(-rf * T)
    if is_call:
        return max(0.0, spot * df_f * norm.cdf(d1) - strike * df_d * norm.cdf(d2))
    return max(0.0, strike * df_d * norm.cdf(-d2) - spot * df_f * norm.cdf(-d1))


def _gk_digital_price_and_prob(
    spot: float, strike: float, T: float, rd: float, rf: float, vol: float, is_call: bool
) -> Tuple[float, float]:
    """Cash-or-nothing digital paying 1 unit of domestic currency at expiry: (price, risk_neutral_prob)."""
    _, d2 = _gk_d1_d2(spot, strike, T, rd, rf, vol)
    prob = float(norm.cdf(d2) if is_call else norm.cdf(-d2))
    price = math.exp(-rd * T) * prob
    return max(0.0, price), prob


def _resolve_payout_role(pair: str, payout_ccy: str = "USD") -> Tuple[str, str]:
    """Resolve Digital payout convention -> (role: 'QUOTE'|'BASE', currency_code).

    Default ``payout_ccy='USD'`` mirrors UBS Neo T-Pricer standard:
      - EURUSD / GBPUSD / AUDUSD -> USD is QUOTE (domestic Cash-or-Nothing)
      - USDJPY / USDCNH / USDCHF -> USD is BASE  (foreign Asset-or-Nothing / Spot)
    """
    p = str(pair or "EURUSD").replace(" Curncy", "").strip().upper()
    base_c = p[:3] if len(p) >= 6 else "EUR"
    quote_c = p[3:6] if len(p) >= 6 else "USD"
    mode = str(payout_ccy or "USD").strip().upper()
    if mode in ("BASE", "FOR", "FOREIGN", base_c):
        return "BASE", base_c
    if mode in ("QUOTE", "DOM", "DOMESTIC", quote_c):
        return "QUOTE", quote_c
    # Default "USD": match whichever leg is USD (or QUOTE for non-USD crosses)
    if base_c == "USD":
        return "BASE", base_c
    return "QUOTE", quote_c


def _malz_smile_vol(
    spot: float,
    strike: float,
    T: float,
    rd: float,
    rf: float,
    atm_vol: float,
    rr25: float = 0.0,
    bf25: float = 0.0,
) -> float:
    """Smooth Malz (1997) delta-space FX volatility smile interpolation.

    In call-delta space (dc = 0.25 at 25D Call, dc = 0.75 at 25D Put) with
    RR25 = sigma(25C) - sigma(25P) and BF25 = 0.5*(sigma(25C)+sigma(25P)) - ATM:
      sigma(dc) = ATM - 2 * RR25 * (dc - 0.5) + 16 * BF25 * (dc - 0.5)^2
    """
    sig_atm = max(1e-4, float(atm_vol))
    if abs(rr25) < 1e-8 and abs(bf25) < 1e-8:
        return sig_atm
    d1, _ = _gk_d1_d2(spot, strike, T, rd, rf, sig_atm)
    delta_c = float(math.exp(-rf * T) * norm.cdf(d1))
    # Clamp delta_c to [0.05, 0.95] to prevent wild wing extrapolation
    dc = float(np.clip(delta_c, 0.05, 0.95))
    x = dc - 0.5
    vol = sig_atm - 2.0 * float(rr25) * x + 16.0 * float(bf25) * (x * x)
    return float(np.clip(vol, sig_atm * 0.45, sig_atm * 2.50))


def _price_digital_vv(
    spot: float,
    strike: float,
    T: float,
    rd: float,
    rf: float,
    atm_vol: float,
    is_call: bool,
    *,
    rr25: float = 0.0,
    bf25: float = 0.0,
    payout_role: str = "QUOTE",
) -> Dict[str, float]:
    """Castagna-Mercurio Vanna-Volga European Digital pricer (Quote or Base payout).

    - ``payout_role='QUOTE'`` (Domestic Cash-or-Nothing): pays 1 quote unit at expiry.
    - ``payout_role='BASE'``  (Foreign Base-ccy Digital): pays 1 base unit at expiry
      (equivalent to ``asset_or_nothing / spot`` in base-notional terms).
    """
    is_base = str(payout_role).upper() == "BASE"
    df_pay = math.exp(-rf * T) if is_base else math.exp(-rd * T)
    opt_kind = (
        ("asset_digital_call" if is_call else "asset_digital_put")
        if is_base
        else ("digital_call" if is_call else "digital_put")
    )
    vv_res = vanna_volga_price_and_greeks(
        opt_kind,
        spot,
        T,
        rd,
        rf,
        atm_vol,
        rr25=rr25,
        bf25=bf25,
        strike=strike,
        use_vv=True,
        compute_greeks=False,
    )
    scale = (1.0 / spot) if is_base else 1.0
    prem_vv = float(np.clip(vv_res["price"] * scale, 0.0, df_pay))
    prem_bs = float(np.clip(vv_res["price_bs"] * scale, 0.0, df_pay))
    rn_prob = float(np.clip(prem_vv / df_pay, 0.0, 1.0)) if df_pay > 1e-12 else 0.0
    vol_k = _malz_smile_vol(spot, strike, T, rd, rf, atm_vol, rr25, bf25)
    return {
        "prem_dec": prem_vv,
        "bs_prem_dec": prem_bs,
        "rn_prob": rn_prob,
        "vol_k": vol_k,
    }


def _price_erko_static(
    spot: float,
    strike: float,
    barrier: float,
    T: float,
    rd: float,
    rf: float,
    atm_vol: float,
    is_call: bool,
    rr25: float = 0.0,
    bf25: float = 0.0,
) -> Dict[str, float]:
    """Castagna-Mercurio Vanna-Volga static replication for European Reverse Knock-Out (ERKO)
    plus American Continuous RKO reference price:
      ERKO Call (K < B) = VV_VanCall(K) - VV_VanCall(B) - (B - K) * VV_DigCall_Dom(B)
      ERKO Put  (B < K) = VV_VanPut(K)  - VV_VanPut(B)  - (K - B) * VV_DigPut_Dom(B)
    All premiums returned in ``% of Base Notional`` (matching UBS Neo / OVML convention).
    """
    vol_k = _malz_smile_vol(spot, strike, T, rd, rf, atm_vol, rr25, bf25)
    vol_b = _malz_smile_vol(spot, barrier, T, rd, rf, atm_vol, rr25, bf25)

    opt_van = "call" if is_call else "put"
    opt_dig = "digital_call" if is_call else "digital_put"
    van_k = float(
        vanna_volga_price_and_greeks(
            opt_van, spot, T, rd, rf, atm_vol, rr25=rr25, bf25=bf25, strike=strike, use_vv=True, compute_greeks=False
        )["price"]
    )
    van_b = float(
        vanna_volga_price_and_greeks(
            opt_van, spot, T, rd, rf, atm_vol, rr25=rr25, bf25=bf25, strike=barrier, use_vv=True, compute_greeks=False
        )["price"]
    )
    dig_b_res = vanna_volga_price_and_greeks(
        opt_dig, spot, T, rd, rf, atm_vol, rr25=rr25, bf25=bf25, strike=barrier, use_vv=True, compute_greeks=False
    )
    df_d = math.exp(-rd * T)
    dig_b_unit = float(np.clip(dig_b_res["price"], 0.0, df_d))

    width = abs(barrier - strike)
    erko_abs = float(np.clip(van_k - van_b - width * dig_b_unit, 0.0, max(0.0, van_k)))
    erko_pct = (erko_abs / spot) * 100.0
    van_pct = (max(0.0, van_k) / spot) * 100.0
    max_payout_pct = (width / spot) * 100.0
    discount_vs_van_pct = ((1.0 - erko_pct / van_pct) * 100.0) if van_pct > 1e-8 else 0.0
    payout_mult = (max_payout_pct / erko_pct) if erko_pct > 1e-6 else 0.0

    # American Continuous RKO reference via survival-weighted Vanna-Volga
    rko_res = vanna_volga_price_and_greeks(
        "rko",
        spot,
        T,
        rd,
        rf,
        atm_vol,
        rr25=rr25,
        bf25=bf25,
        strike=strike,
        barrier=barrier,
        is_call=is_call,
        use_vv=True,
        compute_greeks=False,
    )
    rko_pct = (float(np.clip(rko_res["price"], 0.0, max(0.0, erko_abs))) / spot) * 100.0

    dig_k_res = vanna_volga_price_and_greeks(
        opt_dig, spot, T, rd, rf, atm_vol, rr25=rr25, bf25=bf25, strike=strike, use_vv=True, compute_greeks=False
    )
    prob_ko = float(np.clip(dig_b_unit / df_d, 0.0, 1.0)) if df_d > 1e-12 else 0.0
    prob_itm = float(np.clip(dig_k_res["price"] / df_d, 0.0, 1.0)) if df_d > 1e-12 else 0.0
    rn_sweet_prob = max(0.0, prob_itm - prob_ko)
    rn_surv_prob = max(0.0, 1.0 - prob_ko)

    return {
        "erko_pct": erko_pct,
        "rko_pct": rko_pct,
        "van_pct": van_pct,
        "discount_vs_van_pct": discount_vs_van_pct,
        "max_payout_pct": max_payout_pct,
        "payout_multiple": payout_mult,
        "vol_k_pct": vol_k * 100.0,
        "vol_b_pct": vol_b * 100.0,
        "rn_survival_pct": rn_surv_prob * 100.0,
        "rn_sweet_spot_pct": rn_sweet_prob * 100.0,
    }


def _pivot_history(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame()
    if {"trade_date", "symbol", "close_price"}.issubset(df.columns):
        work = df.copy()
        work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
        piv = work.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        ).sort_index()
        piv.index = pd.to_datetime(piv.index)
        return piv
    wide = df.apply(pd.to_numeric, errors="coerce").sort_index()
    wide.index = pd.to_datetime(wide.index)
    return wide


def _rolling_path_extremes(arr: np.ndarray, horizon: int) -> Tuple[np.ndarray, np.ndarray]:
    """Compute exact forward-window max and min over [t+1 .. t+horizon] for every start t."""
    n = len(arr)
    m = n - horizon
    if m <= 0:
        return np.array([]), np.array([])
    # Build sliding window view of shape (m, horizon) covering arr[t+1 : t+horizon+1]
    windows = np.lib.stride_tricks.sliding_window_view(arr[1:], window_shape=horizon)
    return np.max(windows, axis=1), np.min(windows, axis=1)


def compute_exotics_grids(
    pair: str,
    *,
    direction: str = "CALL",
    erko_tenor_months: int = 3,
    lookback_years: int = 3,
    payout_ccy: str = "USD",
    digital_otm_pcts: Optional[Sequence[float]] = None,
    erko_strike_otm_pcts: Optional[Sequence[float]] = None,
    erko_barrier_otm_pcts: Optional[Sequence[float]] = None,
    strike_step_pct: Optional[float] = None,
    barrier_step_pct: Optional[float] = None,
    data_access=None,
) -> Dict[str, Any]:
    """Compute complete Digital (Strike × Tenor) and ERKO (Strike × Barrier) grids
    with Castagna-Mercurio Vanna-Volga pricing AND empirical rolling-window historical performance.
    """
    _dig_def, _ek_def, _eb_def = build_strike_barrier_ladders(
        DEFAULT_STRIKE_STEP_PCT if strike_step_pct is None else strike_step_pct,
        DEFAULT_BARRIER_STEP_PCT if barrier_step_pct is None else barrier_step_pct,
    )
    if digital_otm_pcts is None:
        digital_otm_pcts = _dig_def
    if erko_strike_otm_pcts is None:
        erko_strike_otm_pcts = _ek_def
    if erko_barrier_otm_pcts is None:
        erko_barrier_otm_pcts = _eb_def
    _dao = data_access or dao
    pair_u = str(pair or "EURUSD").replace(" Curncy", "").strip().upper()
    is_call = str(direction or "CALL").upper().strip() in ("CALL", "C", "BUY", "UP")
    dir_label = "CALL" if is_call else "PUT"
    payout_role, payout_ccy_resolved = _resolve_payout_role(pair_u, payout_ccy)
    erko_t = int(erko_tenor_months or 3)
    if erko_t not in TENOR_TRADING_DAYS:
        erko_t = 3
    lb_yrs = int(np.clip(int(lookback_years or 3), 1, 10))

    val_date = dt.datetime.now()
    spot_sym = _pair_to_spot_ticker(pair_u)
    vol_syms = [_pair_to_vol_ticker(pair_u, t) for t in DIGITAL_TENORS_MONTHS]
    rr_syms = [_pair_to_rr_ticker(pair_u, t, 25) for t in DIGITAL_TENORS_MONTHS]
    bf_syms = [_pair_to_bf_ticker(pair_u, t, 25) for t in DIGITAL_TENORS_MONTHS]

    # 1. Fetch canonical spot history (lookback_years + 1Y buffer for 12M forward rolling windows)
    from src.data.access.live_helpers import load_live_history
    spot_start = val_date.date() - dt.timedelta(days=int((lb_yrs + 1) * 366))
    res_spot = load_live_history(
        _dao,
        symbols=(spot_sym,),
        start=spot_start,
        end=val_date.date(),
        fields=("close_price",),
    )
    spot_wide = _pivot_history(res_spot.data if hasattr(res_spot, "data") else res_spot)
    if spot_wide.empty or spot_sym not in spot_wide.columns:
        raise ValueError(f"DataStatus.UNAVAILABLE: Canonical spot history unavailable for {pair_u} ({spot_sym}).")
    spot_ser = pd.to_numeric(spot_wide[spot_sym], errors="coerce").dropna()
    spot_ser = spot_ser[spot_ser > 0]
    if len(spot_ser) < 60:
        raise ValueError(f"DataStatus.UNAVAILABLE: Insufficient spot history for {pair_u} ({len(spot_ser)} obs).")

    spot_now = float(spot_ser.iloc[-1])
    as_of_str = str(spot_ser.index[-1])[:10]

    # 2. Fetch latest ATM vols first (isolated batch) and existing RR/BF smile quotes separately
    def _fetch_wide_safe(syms: Sequence[str], days: int = 60) -> pd.DataFrame:
        uniq = tuple(dict.fromkeys(s for s in syms if s))
        if not uniq:
            return pd.DataFrame()
        try:
            r = load_live_history(
                _dao,
                symbols=uniq,
                start=val_date.date() - dt.timedelta(days=days),
                end=val_date.date(),
                fields=("close_price",),
            )
            return _pivot_history(r.data if hasattr(r, "data") else r)
        except Exception:
            return pd.DataFrame()

    avail_syms: set[str] = set()
    now_m = time.monotonic()
    if data_access is None and _INSTRUMENTS_CACHE["syms"] and (now_m - float(_INSTRUMENTS_CACHE["ts"])) < _INSTRUMENTS_TTL_SEC:
        avail_syms = set(_INSTRUMENTS_CACHE["syms"])
    else:
        try:
            inst_res = _dao.reference.instruments()
            inst_df = inst_res.data if hasattr(inst_res, "data") else inst_res
            if isinstance(inst_df, pd.DataFrame) and "symbol" in inst_df.columns:
                avail_syms = set(inst_df["symbol"].dropna().astype(str).tolist())
                if data_access is None and avail_syms:
                    _INSTRUMENTS_CACHE["syms"] = set(avail_syms)
                    _INSTRUMENTS_CACHE["ts"] = now_m
        except Exception:
            avail_syms = set()

    def _pick_existing(cands: Sequence[str]) -> Optional[str]:
        if not avail_syms:
            return cands[0] if cands else None
        for c in cands:
            if c in avail_syms:
                return c
        return None

    atm_sym_map: Dict[int, str] = {}
    rr_sym_map: Dict[int, str] = {}
    bf_sym_map: Dict[int, str] = {}
    rr10_sym_map: Dict[int, str] = {}
    bf10_sym_map: Dict[int, str] = {}
    fwd_pt_sym_map: Dict[int, str] = {}
    for t in DIGITAL_TENORS_MONTHS:
        t_lbl = TENOR_LABELS[t]
        atm_c = _pick_existing([_pair_to_vol_ticker(pair_u, t), f"{pair_u}V{t_lbl} CMPN Curncy"])
        if atm_c:
            atm_sym_map[t] = atm_c
        rr_c = _pick_existing([_pair_to_rr_ticker(pair_u, t, 25), f"{pair_u}25R{t_lbl} CMPN Curncy"])
        if rr_c:
            rr_sym_map[t] = rr_c
        bf_c = _pick_existing([_pair_to_bf_ticker(pair_u, t, 25), f"{pair_u}25B{t_lbl} CMPN Curncy"])
        if bf_c:
            bf_sym_map[t] = bf_c
        rr10_c = _pick_existing([_pair_to_rr_ticker(pair_u, t, 10), f"{pair_u}10R{t_lbl} CMPN Curncy"])
        if rr10_c:
            rr10_sym_map[t] = rr10_c
        bf10_c = _pick_existing([_pair_to_bf_ticker(pair_u, t, 10), f"{pair_u}10B{t_lbl} CMPN Curncy"])
        if bf10_c:
            bf10_sym_map[t] = bf10_c
        fwd_c = _pick_existing(list(_fwd_candidates(pair_u, f"{t}M")))
        if fwd_c:
            fwd_pt_sym_map[t] = fwd_c

    ois_sym_by_t = {
        1: "USOSFRA Curncy",
        2: "USOSFRB Curncy",
        3: "USOSFRC Curncy",
        6: "USOSFRF Curncy",
        12: "USOSFR1 Curncy",
    }
    valid_ois_syms = [s for s in ois_sym_by_t.values() if (not avail_syms or s in avail_syms)]
    # Single batched canonical query for ATM + 25RR/BF + 10RR/BF + USD OIS + FX Forward Points
    batch_syms = (
        list(atm_sym_map.values())
        + list(rr_sym_map.values())
        + list(bf_sym_map.values())
        + list(rr10_sym_map.values())
        + list(bf10_sym_map.values())
        + valid_ois_syms
        + list(fwd_pt_sym_map.values())
    )
    market_wide = _fetch_wide_safe(batch_syms, days=60)
    if market_wide.empty and atm_sym_map:
        market_wide = _fetch_wide_safe(list(atm_sym_map.values()), days=60)

    def _latest_quote(df_w: pd.DataFrame, sym: Optional[str]) -> Optional[float]:
        if not sym or df_w.empty or sym not in df_w.columns:
            return None
        s = pd.to_numeric(df_w[sym], errors="coerce").dropna()
        return float(s.iloc[-1]) if not s.empty else None

    # Resolve ATM vol + 25D/10D smile pillars per tenor
    raw_atms: Dict[int, float] = {}
    raw_rrs: Dict[int, float] = {}
    raw_bfs: Dict[int, float] = {}
    raw_rr10s: Dict[int, float] = {}
    raw_bf10s: Dict[int, float] = {}
    for t in DIGITAL_TENORS_MONTHS:
        v = _latest_quote(market_wide, atm_sym_map.get(t))
        if v is not None and 0.5 < v < 120.0:
            raw_atms[t] = v / 100.0
        rr = _latest_quote(market_wide, rr_sym_map.get(t))
        if rr is not None and abs(rr) < 40.0:
            raw_rrs[t] = rr / 100.0
        bf = _latest_quote(market_wide, bf_sym_map.get(t))
        if bf is not None and abs(bf) < 40.0:
            raw_bfs[t] = bf / 100.0
        rr10 = _latest_quote(market_wide, rr10_sym_map.get(t))
        if rr10 is not None and abs(rr10) < 60.0:
            raw_rr10s[t] = rr10 / 100.0
        bf10 = _latest_quote(market_wide, bf10_sym_map.get(t))
        if bf10 is not None and abs(bf10) < 60.0:
            raw_bf10s[t] = bf10 / 100.0

    if not raw_atms:
        raise ValueError(f"DataStatus.UNAVAILABLE: No canonical FX implied volatility quotes available for {pair_u}.")

    known_ts = sorted(raw_atms.keys())
    atm_by_tenor: Dict[int, float] = {}
    rr_by_tenor: Dict[int, float] = {}
    bf_by_tenor: Dict[int, float] = {}
    rr10_by_tenor: Dict[int, Optional[float]] = {}
    bf10_by_tenor: Dict[int, Optional[float]] = {}
    for t in DIGITAL_TENORS_MONTHS:
        if t in raw_atms:
            atm_by_tenor[t] = raw_atms[t]
        else:
            atm_by_tenor[t] = float(np.interp(t, known_ts, [raw_atms[k] for k in known_ts]))
        rr_by_tenor[t] = raw_rrs.get(t, 0.0)
        bf_by_tenor[t] = raw_bfs.get(t, 0.0)
        rr10_by_tenor[t] = raw_rr10s.get(t)
        bf10_by_tenor[t] = raw_bf10s.get(t)

    # 3. Fetch implied domestic & foreign rates strictly from canonical DB (zero Wind/BBG hang)
    # Priority 1: Fresh Bloomberg FX forward-point tickers (e.g., EUR3M/JPY3M/CNH3M Curncy)
    # Priority 2: fx_forwards.latest_all (supports both spot_rate and forward_points schemas)
    rates_pair: Dict[int, Dict[str, float]] = {}
    carry_source = "flat"
    try:
        usd_rates: Dict[int, float] = {}
        for t, o_sym in ois_sym_by_t.items():
            ov = _latest_quote(market_wide, o_sym)
            if ov is not None and -1.0 < ov < 25.0:
                usd_rates[t] = ov / 100.0
        default_usd = float(np.mean(list(usd_rates.values()))) if usd_rates else 0.0435
        for t in DIGITAL_TENORS_MONTHS:
            usd_rates.setdefault(t, default_usd)

        # Priority 1: Canonical Bloomberg forward-point tickers in market.daily_prices
        pip_scale = float(get_fx_pip_scale(pair_u))
        carry_by_t: Dict[int, float] = {}
        for t in DIGITAL_TENORS_MONTHS:
            f_pts = _latest_quote(market_wide, fwd_pt_sym_map.get(t))
            if f_pts is not None and np.isfinite(f_pts):
                fwd_v = spot_now + (f_pts / pip_scale)
                if fwd_v > 0 and abs(fwd_v / spot_now - 1.0) < 0.50:
                    carry_by_t[t] = math.log(fwd_v / spot_now) / (t / 12.0)

        if carry_by_t:
            carry_source = "bloomberg_fwd_pts"
        else:
            # Priority 2: fx_forwards.latest_all fallback
            fwd_df = None
            try:
                fwd_res = _dao.datasets.load("fx_forwards.latest_all")
                fwd_df = fwd_res.data if hasattr(fwd_res, "data") else fwd_res
            except Exception:
                fwd_df = None

            if isinstance(fwd_df, pd.DataFrame) and not fwd_df.empty:
                has_sp = {"pair", "tenor", "spot_rate", "forward_rate"}.issubset(fwd_df.columns)
                has_pt = {"pair", "tenor", "forward_points", "forward_rate"}.issubset(fwd_df.columns)
                if has_sp or has_pt:
                    sub_f = fwd_df[fwd_df["pair"].astype(str).str.upper() == pair_u]
                    t_map = {"1M": 1, "2M": 2, "3M": 3, "6M": 6, "12M": 12, "1Y": 12}
                    for _, fr in sub_f.iterrows():
                        tm = t_map.get(str(fr["tenor"]).strip().upper())
                        if not tm:
                            continue
                        fw_v = pd.to_numeric(fr["forward_rate"], errors="coerce")
                        sp_v = (
                            pd.to_numeric(fr["spot_rate"], errors="coerce")
                            if has_sp and pd.notna(fr.get("spot_rate"))
                            else (
                                fw_v - pd.to_numeric(fr["forward_points"], errors="coerce")
                                if has_pt and pd.notna(fr.get("forward_points")) and pd.notna(fw_v)
                                else np.nan
                            )
                        )
                        if pd.notna(sp_v) and pd.notna(fw_v) and float(sp_v) > 0 and float(fw_v) > 0:
                            carry_by_t[tm] = math.log(float(fw_v) / float(sp_v)) / (tm / 12.0)
                    if carry_by_t:
                        carry_source = "fx_forwards_table"

        known_c_ts = sorted(carry_by_t.keys())
        for t in DIGITAL_TENORS_MONTHS:
            u_r = usd_rates[t]
            if t in carry_by_t:
                carry = carry_by_t[t]
            elif known_c_ts:
                carry = float(np.interp(t, known_c_ts, [carry_by_t[k] for k in known_c_ts]))
            else:
                carry = 0.0
            if pair_u.endswith("USD"):
                rates_pair[t] = {"rf": u_r, "div": u_r - carry}
            else:
                rates_pair[t] = {"rf": u_r + carry, "div": u_r}
    except Exception:
        for t in DIGITAL_TENORS_MONTHS:
            rates_pair.setdefault(t, {"rf": 0.0435, "div": 0.0435})

    # Restrict historical window to requested lookback_years (+ max horizon buffer)
    cutoff_dt = spot_ser.index[-1] - pd.Timedelta(days=int(lb_yrs * 365))
    spot_arr_full = spot_ser.to_numpy(dtype=float)
    spot_dates_full = spot_ser.index

    # -------------------------------------------------------------------------
    # PART A: Digital Strike × Tenor Matrix
    # -------------------------------------------------------------------------
    sign = 1.0 if is_call else -1.0
    dig_rows: List[Dict[str, Any]] = []
    dig_strike_labels: List[str] = []
    dig_tenor_labels: List[str] = [TENOR_LABELS[t] for t in DIGITAL_TENORS_MONTHS]

    # Precompute forward terminal returns per tenor within lookback_years
    term_ratios_by_tenor: Dict[int, np.ndarray] = {}
    for t in DIGITAL_TENORS_MONTHS:
        h = TENOR_TRADING_DAYS[t]
        if len(spot_arr_full) > h + 10:
            # Start dates within lookback_years where expiry t+h is also observed
            valid_starts = spot_dates_full[:-h] >= cutoff_dt
            s0 = spot_arr_full[:-h][valid_starts]
            sT = spot_arr_full[h:][valid_starts]
            term_ratios_by_tenor[t] = sT / s0 if len(s0) >= 10 else (spot_arr_full[h:] / spot_arr_full[:-h])
        else:
            term_ratios_by_tenor[t] = np.array([], dtype=float)

    # Calibrate 5-pillar (10P/25P/ATM/25C/10C) or 3-pillar exact residual-spline SABR smile per tenor
    # using institutional FX option dates (Spot T+2, Modified-Following Expiry, Delivery = Expiry + T+2)
    dates_by_tenor: Dict[int, Dict[str, Any]] = {
        t: fx_option_dates(pair_u, t, val_date=val_date.date()) for t in DIGITAL_TENORS_MONTHS
    }
    sabr_by_tenor: Dict[int, FXSABRSmile] = {}
    sabr_by_tau: Dict[float, FXSABRSmile] = {}
    for t in DIGITAL_TENORS_MONTHS:
        T_yr = float(dates_by_tenor[t]["tau_exp"])
        rd = float(rates_pair[t]["rf"])
        rf = float(rates_pair[t]["div"])
        sm_t = calibrate_fx_sabr_smile(
            pair_u,
            spot_now,
            T_yr,
            rd,
            rf,
            atm_by_tenor[t],
            rr25=rr_by_tenor[t],
            bf25=bf_by_tenor[t],
            rr10=rr10_by_tenor[t],
            bf10=bf10_by_tenor[t],
        )
        sabr_by_tenor[t] = sm_t
        sabr_by_tau[T_yr] = sm_t

    for otm in digital_otm_pcts:
        otm_f = float(otm)
        k_mult = 1.0 + sign * (otm_f / 100.0)
        strike = spot_now * k_mult
        k_lbl = f"{_format_fx_level(pair_u, strike)} ({'ATM' if abs(otm_f) < 1e-6 else f'{otm_f:g}% OTM'})"
        dig_strike_labels.append(k_lbl)

        for t in DIGITAL_TENORS_MONTHS:
            dig_px = sabr_digital_price(
                sabr_by_tenor[t],
                strike,
                is_call,
                payout_role=payout_role,
            )
            vol_k = dig_px["vol_k"]
            prem_pct = dig_px["prem_dec"] * 100.0
            bs_prem_pct = dig_px["bs_prem_dec"] * 100.0
            rn_prob = dig_px["rn_prob"]
            payout_mult = (100.0 / prem_pct) if prem_pct > 0.05 else 0.0
            dig_ba = estimate_exotic_bid_ask(
                prem_pct,
                "DIGITAL",
                sabr_by_tenor[t],
                strike=strike,
                is_call=is_call,
                payout_role=payout_role,
            )

            ratios = term_ratios_by_tenor[t]
            n_win = int(len(ratios))
            if n_win >= 10:
                hits = (ratios >= k_mult) if is_call else (ratios <= k_mult)
                hist_win_pct = float(np.mean(hits) * 100.0)
                hist_edge_pct = hist_win_pct - prem_pct
                hist_roi_pct = ((hist_win_pct / prem_pct) - 1.0) * 100.0 if prem_pct > 0.1 else 0.0
            else:
                hist_win_pct = float("nan")
                hist_edge_pct = float("nan")
                hist_roi_pct = float("nan")

            dig_rows.append({
                "Strike_Label": k_lbl,
                "Strike": round(strike, 6),
                "OTM_%": round(otm_f, 2),
                "Tenor": TENOR_LABELS[t],
                "Tenor_M": t,
                "Vol_%": round(vol_k * 100.0, 2),
                "Premium_%": round(prem_pct, 2),
                "Bid_%": dig_ba["bid_pct"],
                "Ask_%": dig_ba["ask_pct"],
                "BS_Prem_%": round(bs_prem_pct, 2),
                "Max_Payout_x": round(payout_mult, 2),
                "Implied_Prob_%": round(rn_prob * 100.0, 1),
                "Hist_Win_%": round(hist_win_pct, 1) if np.isfinite(hist_win_pct) else None,
                "Edge_%": round(hist_edge_pct, 1) if np.isfinite(hist_edge_pct) else None,
                "Hist_ROI_%": round(hist_roi_pct, 1) if np.isfinite(hist_roi_pct) else None,
                "N_Windows": n_win,
            })

    digital_df = pd.DataFrame(dig_rows)

    # -------------------------------------------------------------------------
    # PART B: ERKO Strike × Barrier Matrix (5-Pt Spline-SABR BL + 65/35 Multi-Tenor TS-SLV RKO)
    # -------------------------------------------------------------------------
    erko_dates = dates_by_tenor[erko_t]
    T_erko = float(erko_dates["tau_exp"])
    h_erko = TENOR_TRADING_DAYS[erko_t]
    rd_e = float(rates_pair[erko_t]["rf"])
    rf_e = float(rates_pair[erko_t]["div"])
    atm_e = atm_by_tenor[erko_t]
    rr_e = rr_by_tenor[erko_t]
    bf_e = bf_by_tenor[erko_t]
    rr10_e = rr10_by_tenor[erko_t]
    bf10_e = bf10_by_tenor[erko_t]
    erko_smile = sabr_by_tenor[erko_t]

    # Precompute rolling terminal ratios + path max/min ratios for continuous RKO comparison
    if len(spot_arr_full) > h_erko + 10:
        valid_e = spot_dates_full[:-h_erko] >= cutoff_dt
        s0_e = spot_arr_full[:-h_erko]
        sT_e = spot_arr_full[h_erko:]
        pmax_e, pmin_e = _rolling_path_extremes(spot_arr_full, h_erko)
        if int(np.sum(valid_e)) >= 10:
            erko_term_ratios = sT_e[valid_e] / s0_e[valid_e]
            erko_max_ratios = pmax_e[valid_e] / s0_e[valid_e]
            erko_min_ratios = pmin_e[valid_e] / s0_e[valid_e]
        else:
            erko_term_ratios = sT_e / s0_e
            erko_max_ratios = pmax_e / s0_e
            erko_min_ratios = pmin_e / s0_e
    else:
        erko_term_ratios = np.array([], dtype=float)
        erko_max_ratios = np.array([], dtype=float)
        erko_min_ratios = np.array([], dtype=float)

    n_win_e = int(len(erko_term_ratios))
    erko_rows: List[Dict[str, Any]] = []
    erko_strike_labels: List[str] = []
    erko_barrier_labels: List[str] = []

    for b_otm in erko_barrier_otm_pcts:
        b_f = float(b_otm)
        b_lvl = spot_now * (1.0 + sign * (b_f / 100.0))
        erko_barrier_labels.append(f"{_format_fx_level(pair_u, b_lvl)} ({b_f:g}% KO)")

    # Batch-solve 65/35 Multi-Tenor TS-Dupire-LV / Unattenuated-VV continuous RKO once per unique barrier
    rko_slv_lookup: Dict[Tuple[float, float], float] = {}
    for b_otm in erko_barrier_otm_pcts:
        b_f = float(b_otm)
        barrier = spot_now * (1.0 + sign * (b_f / 100.0))
        valid_ks = [
            spot_now * (1.0 + sign * (float(k_otm) / 100.0))
            for k_otm in erko_strike_otm_pcts
            if b_f > float(k_otm) + 0.25
        ]
        if valid_ks:
            b_prices = slv_rko_batch_for_barrier(
                erko_smile,
                valid_ks,
                barrier,
                is_call,
                smiles_by_tenor=sabr_by_tau,
                val_date=erko_dates["val_date"],
                expiry_date=erko_dates["expiry_date"],
            )
            for k_val, r_px in b_prices.items():
                rko_slv_lookup[(round(k_val, 8), round(barrier, 8))] = r_px

    for k_otm in erko_strike_otm_pcts:
        k_f = float(k_otm)
        k_mult = 1.0 + sign * (k_f / 100.0)
        strike = spot_now * k_mult
        k_lbl = f"{_format_fx_level(pair_u, strike)} ({'ATM' if abs(k_f) < 1e-6 else f'{k_f:g}% K'})"
        erko_strike_labels.append(k_lbl)

        for b_idx, b_otm in enumerate(erko_barrier_otm_pcts):
            b_f = float(b_otm)
            b_lbl = erko_barrier_labels[b_idx]
            if b_f <= k_f + 0.25:
                # Invalid / degenerate barrier (KO must be strictly further OTM than Strike)
                continue
            b_mult = 1.0 + sign * (b_f / 100.0)
            barrier = spot_now * b_mult

            px = sabr_erko_price(erko_smile, strike, barrier, is_call)
            rko_pct_val = min(
                px["erko_pct"],
                rko_slv_lookup.get((round(strike, 8), round(barrier, 8)), 0.0),
            )
            erko_ba = estimate_exotic_bid_ask(
                px["erko_pct"], "ERKO", erko_smile, strike=strike, barrier=barrier, is_call=is_call
            )
            rko_ba = estimate_exotic_bid_ask(
                rko_pct_val, "RKO", erko_smile, strike=strike, barrier=barrier, is_call=is_call
            )

            if n_win_e >= 10:
                if is_call:
                    erko_survived = erko_term_ratios < b_mult
                    sweet_hit = (erko_term_ratios > k_mult) & (erko_term_ratios < b_mult)
                    payoffs_pct = np.where(sweet_hit, (erko_term_ratios - k_mult) * 100.0, 0.0)
                    rko_survived = erko_max_ratios < b_mult
                else:
                    erko_survived = erko_term_ratios > b_mult
                    sweet_hit = (erko_term_ratios < k_mult) & (erko_term_ratios > b_mult)
                    payoffs_pct = np.where(sweet_hit, (k_mult - erko_term_ratios) * 100.0, 0.0)
                    rko_survived = erko_min_ratios > b_mult

                erko_surv_pct = float(np.mean(erko_survived) * 100.0)
                rko_surv_pct = float(np.mean(rko_survived) * 100.0)
                sweet_hit_pct = float(np.mean(sweet_hit) * 100.0)
                avg_payoff_pct = float(np.mean(payoffs_pct))
                realized_mult = (avg_payoff_pct / px["erko_pct"]) if px["erko_pct"] > 1e-5 else 0.0
                hist_roi_pct = (realized_mult - 1.0) * 100.0 if px["erko_pct"] > 1e-5 else 0.0
            else:
                erko_surv_pct = rko_surv_pct = sweet_hit_pct = avg_payoff_pct = realized_mult = hist_roi_pct = float("nan")

            erko_rows.append({
                "Strike_Label": k_lbl,
                "Barrier_Label": b_lbl,
                "Strike": round(strike, 6),
                "Strike_OTM_%": round(k_f, 2),
                "Barrier": round(barrier, 6),
                "Barrier_OTM_%": round(b_f, 2),
                "Tenor": TENOR_LABELS[erko_t],
                "Premium_%": round(px["erko_pct"], 3),
                "Bid_%": round(erko_ba["bid_pct"], 3),
                "Ask_%": round(erko_ba["ask_pct"], 3),
                "RKO_Prem_%": round(rko_pct_val, 3),
                "RKO_Bid_%": round(rko_ba["bid_pct"], 3),
                "RKO_Ask_%": round(rko_ba["ask_pct"], 3),
                "Vanilla_%": round(px["van_pct"], 3),
                "Discount_%": round(px["discount_vs_van_pct"], 1),
                "Max_Payout_%": round(px["max_payout_pct"], 2),
                "Max_Payout_x": round(px["payout_multiple"], 2),
                "RN_Survival_%": round(px["rn_survival_pct"], 1),
                "Hist_Survival_%": round(erko_surv_pct, 1) if np.isfinite(erko_surv_pct) else None,
                "RKO_Path_Surv_%": round(rko_surv_pct, 1) if np.isfinite(rko_surv_pct) else None,
                "Sweet_Hit_%": round(sweet_hit_pct, 1) if np.isfinite(sweet_hit_pct) else None,
                "Avg_Payoff_%": round(avg_payoff_pct, 3) if np.isfinite(avg_payoff_pct) else None,
                "Hist_ROI_%": round(hist_roi_pct, 1) if np.isfinite(hist_roi_pct) else None,
                "N_Windows": n_win_e,
            })

    erko_df = pd.DataFrame(erko_rows)

    return {
        "pair": pair_u,
        "direction": dir_label,
        "spot": round(spot_now, 6),
        "spot_fmt": _format_fx_level(pair_u, spot_now),
        "as_of_date": as_of_str,
        "erko_tenor": TENOR_LABELS[erko_t],
        "erko_tenor_months": erko_t,
        "erko_expiry_date": str(erko_dates["expiry_date"]),
        "erko_delivery_date": str(erko_dates["delivery_date"]),
        "erko_atm_vol_pct": round(atm_e * 100.0, 2),
        "erko_rr25_pct": round(rr_e * 100.0, 2),
        "erko_bf25_pct": round(bf_e * 100.0, 2),
        "erko_rr10_pct": round(rr10_e * 100.0, 2) if rr10_e is not None else None,
        "erko_bf10_pct": round(bf10_e * 100.0, 2) if bf10_e is not None else None,
        "erko_num_pillars": int(erko_smile.num_pillars),
        "erko_sabr_fit_bp": round(erko_smile.fit_max_err_bp, 2),
        "erko_rd_pct": round(rd_e * 100.0, 2),
        "erko_rf_pct": round(rf_e * 100.0, 2),
        "erko_carry_pct": round((rd_e - rf_e) * 100.0, 2),
        "carry_source": carry_source,
        "pricing_model": f"{erko_smile.num_pillars}-Pt Spline-SABR / 65-35 TS-SLV",
        "digital_payout_ccy": payout_ccy_resolved,
        "digital_payout_role": payout_role,
        "lookback_years": lb_yrs,
        "spot_obs": int(len(spot_ser)),
        "digital_strike_labels": dig_strike_labels,
        "digital_tenor_labels": dig_tenor_labels,
        "digital_df": digital_df,
        "erko_strike_labels": erko_strike_labels,
        "erko_barrier_labels": erko_barrier_labels,
        "erko_df": erko_df,
        "strike_step_pct": float(DEFAULT_STRIKE_STEP_PCT if strike_step_pct is None else strike_step_pct),
        "barrier_step_pct": float(DEFAULT_BARRIER_STEP_PCT if barrier_step_pct is None else barrier_step_pct),
    }


def refresh_live_fx_smiles(pairs: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Pull fresh Bloomberg 5-pillar FX vol smiles, spots, forwards & SOFR OIS into MariaDB
    and invalidate the in-process instrument cache.
    """
    from scripts.sync_fx_vol_smile_bbg import DEFAULT_PAIRS, sync_fx_vol_smile

    target_pairs = list(pairs) if pairs else list(DEFAULT_PAIRS)
    n_rows = int(sync_fx_vol_smile(target_pairs))
    _INSTRUMENTS_CACHE["ts"] = 0.0
    _INSTRUMENTS_CACHE["syms"] = set()
    return {
        "rows_upserted": n_rows,
        "pairs_count": len(target_pairs),
        "timestamp": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _load_pair_smile_and_spot_context(
    pair: str,
    *,
    lookback_years: int = 3,
    data_access=None,
) -> Dict[str, Any]:
    """Load canonical spot history, 5-pillar smiles (1M..1Y), exact FX dates, and live forward carry."""
    _dao = data_access or dao
    pair_u = str(pair or "EURUSD").replace(" Curncy", "").strip().upper()
    lb_yrs = int(np.clip(int(lookback_years or 3), 1, 10))
    val_date = dt.datetime.now()
    spot_sym = _pair_to_spot_ticker(pair_u)

    from src.data.access.live_helpers import load_live_history
    spot_start = val_date.date() - dt.timedelta(days=int((lb_yrs + 1) * 366))
    res_spot = load_live_history(
        _dao,
        symbols=(spot_sym,),
        start=spot_start,
        end=val_date.date(),
        fields=("close_price",),
    )
    spot_wide = _pivot_history(res_spot.data if hasattr(res_spot, "data") else res_spot)
    if spot_wide.empty or spot_sym not in spot_wide.columns:
        raise ValueError(f"DataStatus.UNAVAILABLE: Canonical spot history unavailable for {pair_u} ({spot_sym}).")
    spot_ser = pd.to_numeric(spot_wide[spot_sym], errors="coerce").dropna()
    spot_ser = spot_ser[spot_ser > 0]
    if len(spot_ser) < 60:
        raise ValueError(f"DataStatus.UNAVAILABLE: Insufficient spot history for {pair_u} ({len(spot_ser)} obs).")

    spot_now = float(spot_ser.iloc[-1])
    as_of_str = str(spot_ser.index[-1])[:10]

    def _fetch_wide_safe(syms: Sequence[str], days: int = 60) -> pd.DataFrame:
        uniq = tuple(dict.fromkeys(s for s in syms if s))
        if not uniq:
            return pd.DataFrame()
        try:
            r = load_live_history(
                _dao,
                symbols=uniq,
                start=val_date.date() - dt.timedelta(days=days),
                end=val_date.date(),
                fields=("close_price",),
            )
            return _pivot_history(r.data if hasattr(r, "data") else r)
        except Exception:
            return pd.DataFrame()

    avail_syms: set[str] = set()
    now_m = time.monotonic()
    if data_access is None and _INSTRUMENTS_CACHE["syms"] and (now_m - float(_INSTRUMENTS_CACHE["ts"])) < _INSTRUMENTS_TTL_SEC:
        avail_syms = set(_INSTRUMENTS_CACHE["syms"])
    else:
        try:
            inst_res = _dao.reference.instruments()
            inst_df = inst_res.data if hasattr(inst_res, "data") else inst_res
            if isinstance(inst_df, pd.DataFrame) and "symbol" in inst_df.columns:
                avail_syms = set(inst_df["symbol"].dropna().astype(str).tolist())
                if data_access is None and avail_syms:
                    _INSTRUMENTS_CACHE["syms"] = set(avail_syms)
                    _INSTRUMENTS_CACHE["ts"] = now_m
        except Exception:
            avail_syms = set()

    def _pick_existing(cands: Sequence[str]) -> Optional[str]:
        if not avail_syms:
            return cands[0] if cands else None
        for c in cands:
            if c in avail_syms:
                return c
        return None

    atm_sym_map: Dict[int, str] = {}
    rr_sym_map: Dict[int, str] = {}
    bf_sym_map: Dict[int, str] = {}
    rr10_sym_map: Dict[int, str] = {}
    bf10_sym_map: Dict[int, str] = {}
    fwd_pt_sym_map: Dict[int, str] = {}
    for t in DIGITAL_TENORS_MONTHS:
        t_lbl = TENOR_LABELS[t]
        atm_c = _pick_existing([_pair_to_vol_ticker(pair_u, t), f"{pair_u}V{t_lbl} CMPN Curncy"])
        if atm_c:
            atm_sym_map[t] = atm_c
        rr_c = _pick_existing([_pair_to_rr_ticker(pair_u, t, 25), f"{pair_u}25R{t_lbl} CMPN Curncy"])
        if rr_c:
            rr_sym_map[t] = rr_c
        bf_c = _pick_existing([_pair_to_bf_ticker(pair_u, t, 25), f"{pair_u}25B{t_lbl} CMPN Curncy"])
        if bf_c:
            bf_sym_map[t] = bf_c
        rr10_c = _pick_existing([_pair_to_rr_ticker(pair_u, t, 10), f"{pair_u}10R{t_lbl} CMPN Curncy"])
        if rr10_c:
            rr10_sym_map[t] = rr10_c
        bf10_c = _pick_existing([_pair_to_bf_ticker(pair_u, t, 10), f"{pair_u}10B{t_lbl} CMPN Curncy"])
        if bf10_c:
            bf10_sym_map[t] = bf10_c
        fwd_c = _pick_existing(list(_fwd_candidates(pair_u, f"{t}M")))
        if fwd_c:
            fwd_pt_sym_map[t] = fwd_c

    ois_sym_by_t = {
        1: "USOSFRA Curncy",
        2: "USOSFRB Curncy",
        3: "USOSFRC Curncy",
        6: "USOSFRF Curncy",
        12: "USOSFR1 Curncy",
    }
    valid_ois_syms = [s for s in ois_sym_by_t.values() if (not avail_syms or s in avail_syms)]
    batch_syms = (
        list(atm_sym_map.values())
        + list(rr_sym_map.values())
        + list(bf_sym_map.values())
        + list(rr10_sym_map.values())
        + list(bf10_sym_map.values())
        + valid_ois_syms
        + list(fwd_pt_sym_map.values())
    )
    market_wide = _fetch_wide_safe(batch_syms, days=60)
    if market_wide.empty and atm_sym_map:
        market_wide = _fetch_wide_safe(list(atm_sym_map.values()), days=60)

    def _latest_quote(df_w: pd.DataFrame, sym: Optional[str]) -> Optional[float]:
        if not sym or df_w.empty or sym not in df_w.columns:
            return None
        s = pd.to_numeric(df_w[sym], errors="coerce").dropna()
        return float(s.iloc[-1]) if not s.empty else None

    raw_atms: Dict[int, float] = {}
    raw_rrs: Dict[int, float] = {}
    raw_bfs: Dict[int, float] = {}
    raw_rr10s: Dict[int, float] = {}
    raw_bf10s: Dict[int, float] = {}
    for t in DIGITAL_TENORS_MONTHS:
        v = _latest_quote(market_wide, atm_sym_map.get(t))
        if v is not None and 0.5 < v < 120.0:
            raw_atms[t] = v / 100.0
        rr = _latest_quote(market_wide, rr_sym_map.get(t))
        if rr is not None and abs(rr) < 40.0:
            raw_rrs[t] = rr / 100.0
        bf = _latest_quote(market_wide, bf_sym_map.get(t))
        if bf is not None and abs(bf) < 40.0:
            raw_bfs[t] = bf / 100.0
        rr10 = _latest_quote(market_wide, rr10_sym_map.get(t))
        if rr10 is not None and abs(rr10) < 60.0:
            raw_rr10s[t] = rr10 / 100.0
        bf10 = _latest_quote(market_wide, bf10_sym_map.get(t))
        if bf10 is not None and abs(bf10) < 60.0:
            raw_bf10s[t] = bf10 / 100.0

    if not raw_atms:
        raise ValueError(f"DataStatus.UNAVAILABLE: No canonical FX implied volatility quotes available for {pair_u}.")

    known_ts = sorted(raw_atms.keys())
    atm_by_tenor = {
        t: (raw_atms[t] if t in raw_atms else float(np.interp(t, known_ts, [raw_atms[k] for k in known_ts])))
        for t in DIGITAL_TENORS_MONTHS
    }
    rr_by_tenor = {t: raw_rrs.get(t, 0.0) for t in DIGITAL_TENORS_MONTHS}
    bf_by_tenor = {t: raw_bfs.get(t, 0.0) for t in DIGITAL_TENORS_MONTHS}
    rr10_by_tenor = {t: raw_rr10s.get(t) for t in DIGITAL_TENORS_MONTHS}
    bf10_by_tenor = {t: raw_bf10s.get(t) for t in DIGITAL_TENORS_MONTHS}

    usd_rates: Dict[int, float] = {}
    for t, o_sym in ois_sym_by_t.items():
        ov = _latest_quote(market_wide, o_sym)
        if ov is not None and -1.0 < ov < 25.0:
            usd_rates[t] = ov / 100.0
    default_usd = float(np.mean(list(usd_rates.values()))) if usd_rates else 0.0435
    for t in DIGITAL_TENORS_MONTHS:
        usd_rates.setdefault(t, default_usd)

    pip_scale = float(get_fx_pip_scale(pair_u))
    carry_by_t: Dict[int, float] = {}
    for t in DIGITAL_TENORS_MONTHS:
        f_pts = _latest_quote(market_wide, fwd_pt_sym_map.get(t))
        if f_pts is not None and np.isfinite(f_pts):
            fwd_v = spot_now + (f_pts / pip_scale)
            if fwd_v > 0 and abs(fwd_v / spot_now - 1.0) < 0.50:
                carry_by_t[t] = math.log(fwd_v / spot_now) / (t / 12.0)

    known_c_ts = sorted(carry_by_t.keys())
    rates_pair: Dict[int, Dict[str, float]] = {}
    for t in DIGITAL_TENORS_MONTHS:
        u_r = usd_rates[t]
        carry = (
            carry_by_t[t]
            if t in carry_by_t
            else (float(np.interp(t, known_c_ts, [carry_by_t[k] for k in known_c_ts])) if known_c_ts else 0.0)
        )
        if pair_u.endswith("USD"):
            rates_pair[t] = {"rf": u_r, "div": u_r - carry}
        else:
            rates_pair[t] = {"rf": u_r + carry, "div": u_r}

    dates_by_tenor = {t: fx_option_dates(pair_u, t, val_date=val_date.date()) for t in DIGITAL_TENORS_MONTHS}
    sabr_by_tenor: Dict[int, FXSABRSmile] = {}
    sabr_by_tau: Dict[float, FXSABRSmile] = {}
    for t in DIGITAL_TENORS_MONTHS:
        T_yr = float(dates_by_tenor[t]["tau_exp"])
        sm_t = calibrate_fx_sabr_smile(
            pair_u,
            spot_now,
            T_yr,
            float(rates_pair[t]["rf"]),
            float(rates_pair[t]["div"]),
            atm_by_tenor[t],
            rr25=rr_by_tenor[t],
            bf25=bf_by_tenor[t],
            rr10=rr10_by_tenor[t],
            bf10=bf10_by_tenor[t],
        )
        sabr_by_tenor[t] = sm_t
        sabr_by_tau[T_yr] = sm_t

    return {
        "pair": pair_u,
        "spot": spot_now,
        "spot_ser": spot_ser,
        "as_of_date": as_of_str,
        "val_date": val_date.date(),
        "lookback_years": lb_yrs,
        "dates_by_tenor": dates_by_tenor,
        "rates_pair": rates_pair,
        "sabr_by_tenor": sabr_by_tenor,
        "sabr_by_tau": sabr_by_tau,
        "atm_by_tenor": atm_by_tenor,
        "rr_by_tenor": rr_by_tenor,
        "bf_by_tenor": bf_by_tenor,
        "rr10_by_tenor": rr10_by_tenor,
        "bf10_by_tenor": bf10_by_tenor,
    }


def compute_touch_dnt_grids(
    pair: str,
    *,
    direction: str = "UP",
    dnt_tenor_months: int = 3,
    lookback_years: int = 3,
    payout_ccy: str = "BASE",
    touch_barrier_pcts: Sequence[float] = DEFAULT_TOUCH_BARRIER_PCTS,
    dnt_side_pcts: Sequence[float] = DEFAULT_DNT_SIDE_PCTS,
    data_access=None,
) -> Dict[str, Any]:
    """Compute One-Touch / No-Touch (Barrier × Tenor) and Double No-Touch (Lower × Upper Corridor)
    structuring & empirical path-survival grids using Multi-Tenor Dupire-SLV + Vanna-Volga.
    """
    ctx = _load_pair_smile_and_spot_context(pair, lookback_years=lookback_years, data_access=data_access)
    pair_u = ctx["pair"]
    spot_now = ctx["spot"]
    spot_ser = ctx["spot_ser"]
    lb_yrs = ctx["lookback_years"]
    is_upper = str(direction or "UP").upper().strip() in ("UP", "CALL", "ABOVE", "HIGH")
    dir_label = "UP" if is_upper else "DOWN"
    dnt_t = int(dnt_tenor_months or 3)
    if dnt_t not in TENOR_TRADING_DAYS:
        dnt_t = 3
    payout_role, payout_ccy_resolved = _resolve_payout_role(pair_u, payout_ccy)

    cutoff_dt = spot_ser.index[-1] - pd.Timedelta(days=int(lb_yrs * 365))
    spot_arr = spot_ser.to_numpy(dtype=float)
    spot_dates = spot_ser.index

    # Precompute rolling path max/min ratios for each tenor
    path_max_by_t: Dict[int, np.ndarray] = {}
    path_min_by_t: Dict[int, np.ndarray] = {}
    for t in DIGITAL_TENORS_MONTHS:
        h = TENOR_TRADING_DAYS[t]
        if len(spot_arr) > h + 10:
            pmax, pmin = _rolling_path_extremes(spot_arr, h)
            s0 = spot_arr[:-h]
            valid = spot_dates[:-h] >= cutoff_dt
            if int(np.sum(valid)) >= 10:
                path_max_by_t[t] = pmax[valid] / s0[valid]
                path_min_by_t[t] = pmin[valid] / s0[valid]
            else:
                path_max_by_t[t] = pmax / s0
                path_min_by_t[t] = pmin / s0
        else:
            path_max_by_t[t] = np.array([], dtype=float)
            path_min_by_t[t] = np.array([], dtype=float)

    # -------------------------------------------------------------------------
    # PART A: One-Touch / No-Touch (Barrier × Tenor) via Multi-Tenor Dupire-SLV
    # -------------------------------------------------------------------------
    sign = 1.0 if is_upper else -1.0
    touch_rows: List[Dict[str, Any]] = []
    touch_barrier_labels: List[str] = []
    tenor_labels = [TENOR_LABELS[t] for t in DIGITAL_TENORS_MONTHS]

    for b_otm in touch_barrier_pcts:
        b_f = float(b_otm)
        b_mult = 1.0 + sign * (b_f / 100.0)
        barrier = spot_now * b_mult
        b_lbl = f"{_format_fx_level(pair_u, barrier)} ({'+' if is_upper else '-'}{b_f:g}%)"
        touch_barrier_labels.append(b_lbl)

        for t in DIGITAL_TENORS_MONTHS:
            sm_t = ctx["sabr_by_tenor"][t]
            d_t = ctx["dates_by_tenor"][t]
            ot_res = slv_one_touch_price(
                sm_t,
                barrier,
                is_upper,
                payout_role=payout_role,
                slv_weight=0.50,
                smiles_by_tenor=ctx["sabr_by_tau"],
                val_date=d_t["val_date"],
                expiry_date=d_t["expiry_date"],
                nx=100,
                nt=44,
            )
            df_pay = math.exp(-(sm_t.rf if payout_role == "BASE" else sm_t.rd) * sm_t.tau) * 100.0
            ot_pct = float(ot_res["slv_pct"])
            nt_pct = max(0.0, df_pay - ot_pct)
            ot_mult = (100.0 / ot_pct) if ot_pct > 0.10 else 0.0
            nt_mult = (100.0 / nt_pct) if nt_pct > 0.10 else 0.0

            p_arr = path_max_by_t[t] if is_upper else path_min_by_t[t]
            n_w = int(len(p_arr))
            if n_w >= 10:
                touched = (p_arr >= b_mult) if is_upper else (p_arr <= b_mult)
                hist_touch = float(np.mean(touched) * 100.0)
                hist_nt = 100.0 - hist_touch
                ot_edge = hist_touch - ot_pct
                ot_roi = ((hist_touch / ot_pct) - 1.0) * 100.0 if ot_pct > 0.15 else 0.0
            else:
                hist_touch = hist_nt = ot_edge = ot_roi = float("nan")

            touch_rows.append({
                "Barrier_Label": b_lbl,
                "Barrier": round(barrier, 6),
                "OTM_%": round(b_f, 2),
                "Tenor": TENOR_LABELS[t],
                "Tenor_M": t,
                "OT_Prem_%": round(ot_pct, 2),
                "NT_Prem_%": round(nt_pct, 2),
                "OT_Payout_x": round(ot_mult, 2),
                "NT_Payout_x": round(nt_mult, 2),
                "Hist_Touch_%": round(hist_touch, 1) if np.isfinite(hist_touch) else None,
                "Hist_NT_Surv_%": round(hist_nt, 1) if np.isfinite(hist_nt) else None,
                "OT_Edge_%": round(ot_edge, 1) if np.isfinite(ot_edge) else None,
                "OT_ROI_%": round(ot_roi, 1) if np.isfinite(ot_roi) else None,
                "N_Windows": n_w,
            })

    touch_df = pd.DataFrame(touch_rows)

    # -------------------------------------------------------------------------
    # PART B: Double No-Touch (DNT) Corridor Matrix (Lower Down % × Upper Up %)
    # -------------------------------------------------------------------------
    sm_dnt = ctx["sabr_by_tenor"][dnt_t]
    dnt_max = path_max_by_t[dnt_t]
    dnt_min = path_min_by_t[dnt_t]
    n_w_dnt = int(len(dnt_max))

    dnt_lower_labels: List[str] = []
    dnt_upper_labels: List[str] = []
    for u_f in dnt_side_pcts:
        u_lvl = spot_now * (1.0 + float(u_f) / 100.0)
        dnt_upper_labels.append(f"{_format_fx_level(pair_u, u_lvl)} (+{float(u_f):g}%)")

    dnt_rows: List[Dict[str, Any]] = []
    for l_f in dnt_side_pcts:
        lf = float(l_f)
        l_mult = 1.0 - lf / 100.0
        l_bar = spot_now * l_mult
        l_lbl = f"{_format_fx_level(pair_u, l_bar)} (-{lf:g}%)"
        dnt_lower_labels.append(l_lbl)

        for u_idx, u_f in enumerate(dnt_side_pcts):
            uf = float(u_f)
            u_mult = 1.0 + uf / 100.0
            u_bar = spot_now * u_mult
            u_lbl = dnt_upper_labels[u_idx]

            # Price DNT via survival-weighted Vanna-Volga (flip pair when payout is Base ccy)
            if payout_role == "BASE":
                vv_dnt = vanna_volga_price_and_greeks(
                    "dnt",
                    1.0 / spot_now,
                    sm_dnt.tau,
                    sm_dnt.rf,
                    sm_dnt.rd,
                    sm_dnt.atm,
                    rr25=-sm_dnt.rr25,
                    bf25=sm_dnt.bf25,
                    lower_barrier=1.0 / u_bar,
                    upper_barrier=1.0 / l_bar,
                    premium_adjusted=sm_dnt.premium_adjusted,
                    compute_greeks=False,
                )
            else:
                vv_dnt = vanna_volga_price_and_greeks(
                    "dnt",
                    spot_now,
                    sm_dnt.tau,
                    sm_dnt.rd,
                    sm_dnt.rf,
                    sm_dnt.atm,
                    rr25=sm_dnt.rr25,
                    bf25=sm_dnt.bf25,
                    lower_barrier=l_bar,
                    upper_barrier=u_bar,
                    premium_adjusted=sm_dnt.premium_adjusted,
                    compute_greeks=False,
                )
            dnt_pct = float(np.clip(vv_dnt["price"] * 100.0, 0.0, 100.0))
            dnt_bs_pct = float(np.clip(vv_dnt["price_bs"] * 100.0, 0.0, 100.0))
            dnt_mult = (100.0 / dnt_pct) if dnt_pct > 0.15 else 0.0

            if n_w_dnt >= 10:
                survived = (dnt_max < u_mult) & (dnt_min > l_mult)
                hist_surv = float(np.mean(survived) * 100.0)
                edge = hist_surv - dnt_pct
                roi = ((hist_surv / dnt_pct) - 1.0) * 100.0 if dnt_pct > 0.2 else 0.0
            else:
                hist_surv = edge = roi = float("nan")

            dnt_rows.append({
                "Lower_Label": l_lbl,
                "Upper_Label": u_lbl,
                "Lower_Barrier": round(l_bar, 6),
                "Upper_Barrier": round(u_bar, 6),
                "Lower_OTM_%": round(lf, 2),
                "Upper_OTM_%": round(uf, 2),
                "Width_%": round(lf + uf, 2),
                "Tenor": TENOR_LABELS[dnt_t],
                "DNT_Prem_%": round(dnt_pct, 2),
                "DNT_BS_%": round(dnt_bs_pct, 2),
                "Max_Payout_x": round(dnt_mult, 2),
                "Hist_DNT_Surv_%": round(hist_surv, 1) if np.isfinite(hist_surv) else None,
                "Edge_%": round(edge, 1) if np.isfinite(edge) else None,
                "Hist_ROI_%": round(roi, 1) if np.isfinite(roi) else None,
                "N_Windows": n_w_dnt,
            })

    dnt_df = pd.DataFrame(dnt_rows)

    return {
        "pair": pair_u,
        "direction": dir_label,
        "spot": round(spot_now, 6),
        "spot_fmt": _format_fx_level(pair_u, spot_now),
        "as_of_date": ctx["as_of_date"],
        "dnt_tenor": TENOR_LABELS[dnt_t],
        "dnt_tenor_months": dnt_t,
        "atm_vol_pct": round(ctx["atm_by_tenor"][dnt_t] * 100.0, 2),
        "rr25_pct": round(ctx["rr_by_tenor"][dnt_t] * 100.0, 2),
        "bf25_pct": round(ctx["bf_by_tenor"][dnt_t] * 100.0, 2),
        "carry_pct": round((sm_dnt.rd - sm_dnt.rf) * 100.0, 2),
        "payout_ccy": payout_ccy_resolved,
        "payout_role": payout_role,
        "lookback_years": lb_yrs,
        "touch_barrier_labels": touch_barrier_labels,
        "touch_tenor_labels": tenor_labels,
        "touch_df": touch_df,
        "dnt_lower_labels": dnt_lower_labels,
        "dnt_upper_labels": dnt_upper_labels,
        "dnt_df": dnt_df,
    }


__all__ = [
    "DIGITAL_TENORS_MONTHS",
    "DEFAULT_STRIKE_STEP_PCT",
    "DEFAULT_BARRIER_STEP_PCT",
    "build_strike_barrier_ladders",
    "DEFAULT_DIGITAL_OTM_PCTS",
    "DEFAULT_ERKO_STRIKE_OTM_PCTS",
    "DEFAULT_ERKO_BARRIER_OTM_PCTS",
    "DEFAULT_TOUCH_BARRIER_PCTS",
    "DEFAULT_DNT_SIDE_PCTS",
    "refresh_live_fx_smiles",
    "compute_exotics_grids",
    "compute_touch_dnt_grids",
]

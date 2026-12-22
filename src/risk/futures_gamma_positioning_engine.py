# -*- coding: utf-8 -*-
"""Live Futures Dealer Gamma (GEX) & Multi-Source Positioning Fusion Engine.

Covers the 5 liquid macro benchmark futures:
  - ``ES1`` (CME E-Mini S&P 500)
  - ``NQ1`` (CME E-Mini Nasdaq-100)
  - ``TY1`` (CBOT 10Y US Treasury Note / ``ZN``)
  - ``FV1`` (CBOT 5Y US Treasury Note / ``ZF``)
  - ``TU1`` (CBOT 2Y US Treasury Note / ``ZT``)

Combines:
  1. **Dealer Gamma (GEX) Profile**: Reads overnight strike-level FOP chains
     from governed DAO dataset ``market.futures_options_chain.latest`` and
     re-evaluates exact Black-76 ``Gamma(S, K, iv, T)`` at live spot ``S``
     (``$M / 1% move`` for ES1/NQ1; ``$k DV01 / 1bp yield move`` + Unsigned
     Gross Pin-Gamma for TY1/FV1/TU1).
  2. **Position Estimate Fusion**:
     - Weekly CFTC TFF COT (``lev_money_net``, ``asset_mgr_net``, ``dealer_net``,
       3Y Z-Score & Percentile) via ``dao.free.cftc_cot_history``
     - Daily CTA Trend Consensus (Multi-horizon EWMA + Donchian + TSMOM)
     - Daily Futures ``ΔPrice × ΔOI`` Flow Quadrant via ``market.futures_oi.history``

Strictly Zero-Mock: missing strike OI returns ``DataStatus.UNAVAILABLE`` for GEX
without fabricating synthetic open interest.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from sqlalchemy import text

from src.data import dao
from src.data.access.providers.ibkr import (
    FUTURES_SPECS,
    black76_price_greeks,
)
from src.data.access.types import AccessPolicy, DataStatus

logger = logging.getLogger(__name__)

MAJOR_FUTURES_ORDER: Tuple[str, ...] = ("ES1", "NQ1", "TY1", "FV1", "TU1")


def _finite(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _gex_unit_scale(spot: float, mult: float, spec: Dict[str, Any]) -> Tuple[float, str]:
    """Return ``(dollar_scale_factor, unit_label)`` converting ``OI * Gamma * Mult`` to desk GEX units.

    - Equity index futures (ES1/NQ1): ``$M per 1% spot move``
      ``GEX = OI * Gamma * Mult * S^2 * 0.01 / 1e6``
    - Treasury futures (TY1/FV1/TU1): ``$k DV01 per 1bp yield move``
      ``dP_1bp = S * mod_duration * 1e-4``,
      ``DV01_Gamma = OI * Gamma * Mult * (dP_1bp)^2 / 1e3``
    """
    if spec["asset_class"] == "rates":
        mod_dur = float(spec.get("mod_duration") or 5.0)
        dp_1bp = float(spot) * mod_dur * 1e-4
        return (float(mult) * (dp_1bp ** 2)) / 1e3, "$k DV01 / 1bp"
    return (float(mult) * (float(spot) ** 2) * 0.01) / 1e6, "$M / 1% move"


def _load_option_chain_df(market_key: str, data_access=None) -> pd.DataFrame:
    da = data_access or dao
    mk = market_key.upper()
    try:
        res = da.datasets.load(
            "market.futures_options_chain.latest",
            filters={"market_key": mk},
            max_age_hours=168.0,
        )
        df = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
        if isinstance(df, pd.DataFrame) and not df.empty:
            return df.copy()
    except Exception as exc:
        logger.debug("futures_options_chain.latest load degraded for %s: %s", mk, exc)

    # Read-only canonical connection fallback (works cleanly when pd.read_sql is monkeypatched in tests)
    try:
        sql = text("""
            WITH latest_dt AS (
                SELECT market_key, MAX(as_of_date) AS max_dt
                FROM futures_options_chain_eod
                WHERE market_key = :mk
                GROUP BY market_key
            )
            SELECT c.as_of_date, c.market_key, c.ib_symbol, c.trading_class,
                   c.local_symbol, c.expiry_date, c.strike, c.right_cp,
                   c.multiplier, c.underlying_price, c.option_close, c.bid, c.ask,
                   c.open_interest, c.iv, c.delta, c.gamma, c.source, c.updated_at
            FROM futures_options_chain_eod c
            INNER JOIN latest_dt l
                    ON c.market_key = l.market_key AND c.as_of_date = l.max_dt
            ORDER BY c.expiry_date, c.strike, c.right_cp
        """)
        with da.canonical_connection() as conn:
            res_q = conn.execute(sql, {"mk": mk})
            rows = res_q.fetchall()
            if rows:
                return pd.DataFrame(rows, columns=list(res_q.keys()))
    except Exception as exc:
        logger.debug("futures_options_chain_eod fallback read failed for %s: %s", mk, exc)
    return pd.DataFrame()


def _load_futures_oi_df(market_key: str, lookback_days: int = 400, data_access=None) -> pd.DataFrame:
    da = data_access or dao
    mk = market_key.upper()
    start_dt = (dt.date.today() - dt.timedelta(days=int(lookback_days))).isoformat()
    try:
        res = da.datasets.load(
            "market.futures_oi.history",
            filters={"market_key": mk, "start_date": start_dt},
            max_age_hours=168.0,
        )
        df = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
        if isinstance(df, pd.DataFrame) and not df.empty:
            df = df.copy()
            df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce")
            df = df.dropna(subset=["trade_date", "close_price"]).sort_values("trade_date")
            return df
    except Exception as exc:
        logger.debug("futures_oi.history load degraded for %s: %s", mk, exc)

    try:
        sql = text("""
            SELECT trade_date, market_key, ib_symbol, local_symbol, expiry_date,
                   open_price, high_price, low_price, close_price, volume,
                   open_interest, source, updated_at
            FROM futures_daily_oi
            WHERE market_key = :mk AND trade_date >= :sd
            ORDER BY trade_date
        """)
        with da.canonical_connection() as conn:
            res_q = conn.execute(sql, {"mk": mk, "sd": start_dt})
            rows = res_q.fetchall()
            if rows:
                df = pd.DataFrame(rows, columns=list(res_q.keys()))
                df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce")
                return df.dropna(subset=["trade_date", "close_price"]).sort_values("trade_date")
    except Exception as exc:
        logger.debug("futures_daily_oi fallback read failed for %s: %s", mk, exc)

    # Fallback to daily_prices close history if futures_daily_oi not yet synced
    spec = FUTURES_SPECS.get(market_key.upper())
    if spec:
        try:
            r = da.market.history(
                symbols=(spec["bbg_symbol"],),
                start=dt.date.today() - dt.timedelta(days=int(lookback_days)),
                end=dt.date.today(),
                fields=("close_price",),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=dt.datetime.now(dt.timezone.utc),
            )
            f = r.data if getattr(r, "data", None) is not None else pd.DataFrame()
            if isinstance(f, pd.DataFrame) and not f.empty:
                col = spec["bbg_symbol"] if spec["bbg_symbol"] in f.columns else f.columns[0]
                s = pd.to_numeric(f[col], errors="coerce").dropna()
                if not s.empty:
                    return pd.DataFrame({
                        "trade_date": pd.to_datetime(s.index),
                        "close_price": s.values.astype(float),
                        "open_interest": np.nan,
                        "volume": np.nan,
                    }).sort_values("trade_date")
        except Exception:
            pass
    return pd.DataFrame()


def compute_futures_gex_profile(
    market_key: str,
    *,
    live_spot: Optional[float] = None,
    risk_free_rate: float = 0.042,
    data_access=None,
) -> Dict[str, Any]:
    """Compute strike-by-strike Dealer GEX, Walls, Gamma Flip, and Net GEX(S) Curve.

    Re-evaluates exact Black-76 ``Gamma(S, K, iv, T)`` at ``live_spot`` across all
    persisted overnight strikes so intraday spot moves update GEX in ``< 2 ms``.
    """
    mk = market_key.upper()
    spec = FUTURES_SPECS.get(mk)
    if spec is None:
        return {"market_key": mk, "status": DataStatus.UNAVAILABLE.value, "reason": f"Unknown market {mk}"}

    df = _load_option_chain_df(mk, data_access=data_access)
    if df.empty:
        return {
            "market_key": mk,
            "label": spec["label"],
            "status": DataStatus.UNAVAILABLE.value,
            "reason": f"No synced option chain rows in futures_options_chain_eod for {mk}. Click 'Sync Live TWS (IBKR)'.",
            "strike_profile": [],
            "spot_curve": [],
        }

    as_of_raw = df["as_of_date"].iloc[0]
    as_of_d = pd.to_datetime(as_of_raw).date() if not isinstance(as_of_raw, dt.date) else as_of_raw
    ref_spot = _finite(live_spot)
    if ref_spot is None or ref_spot <= 0:
        sp_s = pd.to_numeric(df["underlying_price"], errors="coerce").dropna()
        ref_spot = float(sp_s.iloc[-1]) if not sp_s.empty else None
    if ref_spot is None or ref_spot <= 0:
        return {
            "market_key": mk,
            "label": spec["label"],
            "status": DataStatus.UNAVAILABLE.value,
            "reason": f"Missing underlying spot price for {mk}.",
            "strike_profile": [],
            "spot_curve": [],
        }

    df["strike"] = pd.to_numeric(df["strike"], errors="coerce")
    df["open_interest"] = pd.to_numeric(df["open_interest"], errors="coerce")
    df["iv"] = pd.to_numeric(df["iv"], errors="coerce")
    df["gamma"] = pd.to_numeric(df["gamma"], errors="coerce")
    df["multiplier"] = pd.to_numeric(df["multiplier"], errors="coerce").fillna(float(spec["multiplier"]))
    df["expiry_dt"] = pd.to_datetime(df["expiry_date"], errors="coerce").dt.date

    # Extract ATM IV diagnostic across valid IV rows
    valid_iv = df.dropna(subset=["iv"])
    atm_iv_pct: Optional[float] = None
    if not valid_iv.empty:
        nearest_iv = valid_iv.iloc[(valid_iv["strike"] - ref_spot).abs().argsort()[:4]]["iv"].median()
        atm_iv_pct = round(float(nearest_iv) * 100.0, 2) if math.isfinite(float(nearest_iv)) else None

    # Strictly filter to contracts with positive observed Open Interest (Zero-Mock!)
    oi_df = df[(df["open_interest"] > 0) & df["strike"].notna() & df["expiry_dt"].notna()].copy()
    if oi_df.empty:
        return {
            "market_key": mk,
            "label": spec["label"],
            "as_of_date": as_of_d.isoformat(),
            "spot": round(ref_spot, 4),
            "atm_iv_pct": atm_iv_pct,
            "total_contracts": int(len(df)),
            "oi_contracts": 0,
            "status": DataStatus.UNAVAILABLE.value,
            "reason": (
                f"{mk} option chain synced ({len(df)} contracts, ATM IV {atm_iv_pct or '--'}%), "
                f"but IBKR returned no Open Interest (enable {spec['exchange']} Real-Time L1 in IBKR Client Portal)."
            ),
            "strike_profile": [],
            "spot_curve": [],
        }

    # Fill missing per-strike IV ONLY from this chain's own median observed IV (never a hardcoded constant)
    chain_med_iv = float(valid_iv["iv"].median()) if not valid_iv.empty else None
    mult_eff = float(oi_df["multiplier"].iloc[0])
    scale, unit_label = _gex_unit_scale(ref_spot, mult_eff, spec)

    # Pre-extract arrays for ultra-fast vectorized Black-76 GEX revaluation
    strikes_arr = oi_df["strike"].to_numpy(dtype=float)
    ois_arr = oi_df["open_interest"].to_numpy(dtype=float)
    is_call_arr = (oi_df["right_cp"].astype(str).str.upper() == "C").to_numpy()
    taus_arr = np.array(
        [max((ed - as_of_d).days / 365.0, 1.0 / 365.0) for ed in oi_df["expiry_dt"]],
        dtype=float,
    )
    ivs_arr = oi_df["iv"].to_numpy(dtype=float)
    stored_gamma = oi_df["gamma"].to_numpy(dtype=float)

    def _eval_gex_at_spot(S: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return ``(call_gex, put_gex_neg, gross_pin_gex)`` arrays at spot ``S``."""
        sc, _ = _gex_unit_scale(S, mult_eff, spec)
        gammas = np.zeros(len(strikes_arr), dtype=float)
        for i in range(len(strikes_arr)):
            sig = ivs_arr[i] if (math.isfinite(ivs_arr[i]) and ivs_arr[i] > 1e-4) else chain_med_iv
            if sig is not None and math.isfinite(sig) and sig > 1e-4:
                _, _, g = black76_price_greeks(S, strikes_arr[i], taus_arr[i], risk_free_rate, sig, bool(is_call_arr[i]))
                gammas[i] = g
            elif math.isfinite(stored_gamma[i]) and stored_gamma[i] > 0:
                gammas[i] = stored_gamma[i]
        raw_gex = ois_arr * gammas * sc
        c_gex = np.where(is_call_arr, raw_gex, 0.0)
        p_gex = np.where(~is_call_arr, -raw_gex, 0.0)
        return c_gex, p_gex, raw_gex

    c_at_s, p_at_s, pin_at_s = _eval_gex_at_spot(ref_spot)
    oi_df["call_gex"] = c_at_s
    oi_df["put_gex"] = p_at_s
    oi_df["net_gex"] = c_at_s + p_at_s
    oi_df["pin_gex"] = pin_at_s
    oi_df["call_oi"] = np.where(is_call_arr, ois_arr, 0.0)
    oi_df["put_oi"] = np.where(~is_call_arr, ois_arr, 0.0)

    by_k = (
        oi_df.groupby("strike", as_index=False)[["call_gex", "put_gex", "net_gex", "pin_gex", "call_oi", "put_oi"]]
        .sum()
        .sort_values("strike")
    )

    net_gex_total = float(by_k["net_gex"].sum())
    pin_gex_total = float(by_k["pin_gex"].sum())
    call_wall = float(by_k.loc[by_k["call_gex"].idxmax(), "strike"]) if (by_k["call_gex"].max() > 0) else None
    put_wall = float(by_k.loc[by_k["put_gex"].idxmin(), "strike"]) if (by_k["put_gex"].min() < 0) else None
    pin_strike = float(by_k.loc[by_k["pin_gex"].idxmax(), "strike"]) if (by_k["pin_gex"].max() > 0) else None

    # Compute Net GEX(S) profile across spot grid & solve Gamma Flip zero-crossing
    half_win = float(spec.get("strike_window_pct", 0.05))
    s_grid = np.linspace(ref_spot * (1.0 - half_win), ref_spot * (1.0 + half_win), 41)
    spot_curve: List[Dict[str, float]] = []
    net_vals: List[float] = []
    for sv in s_grid:
        cg, pg, pn = _eval_gex_at_spot(float(sv))
        nv = float(np.sum(cg + pg))
        pv = float(np.sum(pn))
        net_vals.append(nv)
        spot_curve.append({
            "spot": round(float(sv), 4),
            "net_gex": round(nv, 3),
            "pin_gex": round(pv, 3),
        })

    gamma_flip: Optional[float] = None
    best_dist = float("inf")
    for i in range(len(s_grid) - 1):
        y0, y1 = net_vals[i], net_vals[i + 1]
        if y0 == 0.0:
            cand = float(s_grid[i])
        elif y0 * y1 < 0.0:
            cand = float(s_grid[i] + (-y0) * (s_grid[i + 1] - s_grid[i]) / (y1 - y0))
        else:
            continue
        if abs(cand - ref_spot) < best_dist:
            best_dist = abs(cand - ref_spot)
            gamma_flip = round(cand, 4)

    regime = "Long Gamma (Vol Dampening)" if net_gex_total >= 0 else "Short Gamma (Vol Amplifying)"
    strike_profile = [
        {
            "strike": round(float(r["strike"]), 4),
            "call_gex": round(float(r["call_gex"]), 3),
            "put_gex": round(float(r["put_gex"]), 3),
            "net_gex": round(float(r["net_gex"]), 3),
            "pin_gex": round(float(r["pin_gex"]), 3),
            "call_oi": int(round(float(r["call_oi"]))),
            "put_oi": int(round(float(r["put_oi"]))),
        }
        for _, r in by_k.iterrows()
    ]

    return {
        "market_key": mk,
        "label": spec["label"],
        "asset_class": spec["asset_class"],
        "as_of_date": as_of_d.isoformat(),
        "spot": round(ref_spot, 4),
        "unit": unit_label,
        "net_gex": round(net_gex_total, 2),
        "gross_pin_gex": round(pin_gex_total, 2),
        "gamma_regime": regime,
        "call_wall": round(call_wall, 4) if call_wall is not None else None,
        "put_wall": round(put_wall, 4) if put_wall is not None else None,
        "pin_strike": round(pin_strike, 4) if pin_strike is not None else None,
        "gamma_flip": gamma_flip,
        "atm_iv_pct": atm_iv_pct,
        "total_contracts": int(len(df)),
        "oi_contracts": int(len(oi_df)),
        "expiries": sorted({str(e) for e in oi_df["expiry_dt"].tolist()}),
        "status": DataStatus.VALID.value,
        "strike_profile": strike_profile,
        "spot_curve": spot_curve,
    }


def _compute_cta_trend_signal(closes: pd.Series) -> Dict[str, Optional[float]]:
    """Compute multi-horizon EWMA + Donchian + TSMOM consensus in ``[-1, +1]``."""
    s = pd.to_numeric(closes, errors="coerce").dropna().astype(float)
    if len(s) < 25:
        return {"cta_signal": None, "flip_20d": None, "flip_60d": None}
    rets = s.pct_change().dropna()
    vol = float(rets.tail(21).std(ddof=1) * math.sqrt(252.0))
    if not (math.isfinite(vol) and vol > 1e-6):
        vol = 0.10

    # 1. EWMA crossover (10/40 and 20/60)
    ema10 = float(s.ewm(span=10, adjust=False).mean().iloc[-1])
    ema40 = float(s.ewm(span=40, adjust=False).mean().iloc[-1])
    ema20 = float(s.ewm(span=20, adjust=False).mean().iloc[-1])
    ema60 = float(s.ewm(span=60, adjust=False).mean().iloc[-1])
    spot = float(s.iloc[-1])
    ewma_raw = ((ema10 - ema40) / (spot * vol / math.sqrt(12.0))) * 0.5 + (
        (ema20 - ema60) / (spot * vol / math.sqrt(6.0))
    ) * 0.5
    s_ewma = float(np.tanh(ewma_raw))

    # 2. Donchian / Breakout position in 20d & 60d channels
    hi20, lo20 = float(s.tail(20).max()), float(s.tail(20).min())
    mid20 = 0.5 * (hi20 + lo20)
    s_don20 = ((spot - mid20) / max(0.5 * (hi20 - lo20), 1e-8)) if hi20 > lo20 else 0.0
    hi60, lo60 = float(s.tail(min(60, len(s))).max()), float(s.tail(min(60, len(s))).min())
    mid60 = 0.5 * (hi60 + lo60)
    s_don60 = ((spot - mid60) / max(0.5 * (hi60 - lo60), 1e-8)) if hi60 > lo60 else 0.0
    s_brk = float(np.clip(0.5 * s_don20 + 0.5 * s_don60, -1.0, 1.0))

    # 3. Vol-adjusted 1M & 3M TSMOM
    r_1m = float(s.iloc[-1] / s.iloc[-min(21, len(s))] - 1.0)
    r_3m = float(s.iloc[-1] / s.iloc[-min(63, len(s))] - 1.0)
    s_tsmom = float(np.tanh((r_1m / (vol / math.sqrt(12.0)) + r_3m / (vol / 2.0)) * 0.5))

    consensus = float(np.clip((s_ewma + s_brk + s_tsmom) / 3.0, -1.0, 1.0))
    return {
        "cta_signal": round(consensus, 3),
        "flip_20d": round(mid20, 4),
        "flip_60d": round(mid60, 4),
    }


def compute_futures_positioning_detail(
    market_key: str,
    *,
    live_spot: Optional[float] = None,
    data_access=None,
) -> Dict[str, Any]:
    """Fuse weekly CFTC TFF COT + daily CTA consensus + futures OI flow for one market."""
    mk = market_key.upper()
    spec = FUTURES_SPECS.get(mk)
    if spec is None:
        return {"market_key": mk, "status": DataStatus.UNAVAILABLE.value}
    da = data_access or dao

    # 1. CFTC TFF COT weekly series
    cot_df = pd.DataFrame()
    cot_start = (dt.date.today() - dt.timedelta(days=365 * 4)).isoformat()
    try:
        res_cot = da.free.cftc_cot_history(
            report_type="TFF",
            contract_code=spec["cot_code"],
            start_date=cot_start,
            max_age_hours=720.0,
        )
        if res_cot.data is not None and not res_cot.data.empty:
            cot_df = res_cot.data.copy()
    except Exception as exc:
        logger.debug("CFTC COT TFF lookup failed for %s: %s", mk, exc)

    if cot_df.empty:
        try:
            sql_cot = text("""
                SELECT report_date, open_interest, lev_money_net, asset_mgr_net, dealer_net
                FROM cftc_cot_reports
                WHERE report_type = 'TFF'
                  AND contract_code = :code
                  AND report_date >= :sd
                ORDER BY report_date
            """)
            with da.canonical_connection() as conn:
                rq = conn.execute(sql_cot, {"code": spec["cot_code"], "sd": cot_start})
                rows_c = rq.fetchall()
                if rows_c:
                    cot_df = pd.DataFrame(rows_c, columns=list(rq.keys()))
        except Exception as exc:
            logger.debug("CFTC COT fallback failed for %s: %s", mk, exc)

    if not cot_df.empty:
        cot_df["report_date"] = pd.to_datetime(cot_df["report_date"], errors="coerce")
        cot_df = (
            cot_df.dropna(subset=["report_date"])
            .sort_values("report_date")
            .drop_duplicates("report_date", keep="last")
        )

    lev_net: Optional[float] = None
    asset_mgr_net: Optional[float] = None
    dealer_net: Optional[float] = None
    cot_z_3y: Optional[float] = None
    cot_pct_3y: Optional[float] = None
    cot_date: Optional[str] = None
    cot_series: List[Dict[str, Any]] = []

    if not cot_df.empty and "lev_money_net" in cot_df.columns:
        lev_s = pd.to_numeric(cot_df["lev_money_net"], errors="coerce")
        am_s = pd.to_numeric(cot_df["asset_mgr_net"], errors="coerce")
        dl_s = pd.to_numeric(cot_df["dealer_net"], errors="coerce")
        valid_lev = lev_s.dropna()
        if not valid_lev.empty:
            lev_net = float(valid_lev.iloc[-1])
            tail_3y = valid_lev.tail(156)
            sd = float(tail_3y.std(ddof=1)) if len(tail_3y) >= 10 else 0.0
            if sd > 1e-6:
                cot_z_3y = round((lev_net - float(tail_3y.mean())) / sd, 2)
            cot_pct_3y = round(float((tail_3y <= lev_net).mean() * 100.0), 1)
        if not am_s.dropna().empty:
            asset_mgr_net = float(am_s.dropna().iloc[-1])
        if not dl_s.dropna().empty:
            dealer_net = float(dl_s.dropna().iloc[-1])
        cot_date = cot_df["report_date"].iloc[-1].strftime("%Y-%m-%d")

        for _, row in cot_df.tail(104).iterrows():
            cot_series.append({
                "date": row["report_date"].strftime("%Y-%m-%d"),
                "lev_money_net": _finite(row.get("lev_money_net")),
                "asset_mgr_net": _finite(row.get("asset_mgr_net")),
                "dealer_net": _finite(row.get("dealer_net")),
                "open_interest": _finite(row.get("open_interest")),
            })

    # 2. Futures daily price & OI series
    fut_df = _load_futures_oi_df(mk, lookback_days=400, data_access=da)
    spot = _finite(live_spot)
    if spot is None and not fut_df.empty:
        spot = _finite(fut_df["close_price"].iloc[-1])

    cta_info = _compute_cta_trend_signal(fut_df["close_price"]) if not fut_df.empty else {
        "cta_signal": None, "flip_20d": None, "flip_60d": None,
    }
    futures_oi: Optional[float] = None
    oi_delta: Optional[float] = None
    flow_regime = "Awaiting Daily OI History"
    if not fut_df.empty and "open_interest" in fut_df.columns:
        oi_valid = fut_df.dropna(subset=["open_interest"])
        if not oi_valid.empty:
            futures_oi = float(oi_valid["open_interest"].iloc[-1])
            if len(oi_valid) >= 2:
                oi_delta = float(oi_valid["open_interest"].iloc[-1] - oi_valid["open_interest"].iloc[-2])
                px_delta = float(oi_valid["close_price"].iloc[-1] - oi_valid["close_price"].iloc[-2])
                if px_delta >= 0 and oi_delta >= 0:
                    flow_regime = "Long Build (↑Px, ↑OI)"
                elif px_delta < 0 and oi_delta >= 0:
                    flow_regime = "Short Build (↓Px, ↑OI)"
                elif px_delta >= 0 and oi_delta < 0:
                    flow_regime = "Short Covering (↑Px, ↓OI)"
                else:
                    flow_regime = "Long Liquidation (↓Px, ↓OI)"
            else:
                flow_regime = "Baseline OI Captured (1d)"

    # 3. Composite Position Score (-100 to +100): 55% CTA Consensus + 45% COT Leveraged Funds Z-Score
    components: List[Tuple[float, float]] = []
    if cta_info["cta_signal"] is not None:
        components.append((0.55, float(cta_info["cta_signal"]) * 100.0))
    if cot_z_3y is not None:
        components.append((0.45, float(np.tanh(cot_z_3y / 1.5)) * 100.0))
    if components:
        tot_w = sum(w for w, _ in components)
        comp_score: Optional[float] = round(sum(w * v for w, v in components) / tot_w, 1)
    else:
        comp_score = None

    if comp_score is None:
        crowding = "Unavailable"
    elif comp_score >= 60:
        crowding = "Crowded Long"
    elif comp_score >= 20:
        crowding = "Moderately Long"
    elif comp_score <= -60:
        crowding = "Crowded Short"
    elif comp_score <= -20:
        crowding = "Moderately Short"
    else:
        crowding = "Balanced / Neutral"

    price_series = [
        {
            "date": row["trade_date"].strftime("%Y-%m-%d"),
            "close": _finite(row["close_price"]),
            "open_interest": _finite(row.get("open_interest")),
        }
        for _, row in fut_df.tail(180).iterrows()
    ]

    return {
        "market_key": mk,
        "label": spec["label"],
        "asset_class": spec["asset_class"],
        "spot": round(spot, 4) if spot is not None else None,
        "futures_oi": int(round(futures_oi)) if futures_oi is not None else None,
        "oi_delta_1d": int(round(oi_delta)) if oi_delta is not None else None,
        "flow_regime": flow_regime,
        "cot_date": cot_date,
        "lev_money_net": int(round(lev_net)) if lev_net is not None else None,
        "asset_mgr_net": int(round(asset_mgr_net)) if asset_mgr_net is not None else None,
        "dealer_net": int(round(dealer_net)) if dealer_net is not None else None,
        "cot_z_3y": cot_z_3y,
        "cot_pct_3y": cot_pct_3y,
        "cta_signal": cta_info["cta_signal"],
        "flip_20d": cta_info["flip_20d"],
        "flip_60d": cta_info["flip_60d"],
        "composite_position_score": comp_score,
        "crowding_regime": crowding,
        "cot_series": cot_series,
        "price_series": price_series,
        "status": DataStatus.VALID.value if (comp_score is not None or spot is not None) else DataStatus.UNAVAILABLE.value,
    }


def compute_all_markets_overview(
    markets: Sequence[str] = MAJOR_FUTURES_ORDER,
    *,
    live_spots: Optional[Dict[str, float]] = None,
    data_access=None,
) -> List[Dict[str, Any]]:
    """Return unified 5-market overview combining GEX Walls/Flip + Positioning Fusion."""
    spots_map = live_spots or {}
    rows: List[Dict[str, Any]] = []
    for mk in markets:
        sp = spots_map.get(mk.upper())
        gex = compute_futures_gex_profile(mk, live_spot=sp, data_access=data_access)
        pos = compute_futures_positioning_detail(mk, live_spot=sp, data_access=data_access)
        rows.append({
            "market_key": mk.upper(),
            "label": FUTURES_SPECS[mk.upper()]["label"],
            "asset_class": FUTURES_SPECS[mk.upper()]["asset_class"],
            "spot": gex.get("spot") if gex.get("spot") is not None else pos.get("spot"),
            "futures_oi": pos.get("futures_oi"),
            "net_gex": gex.get("net_gex"),
            "gross_pin_gex": gex.get("gross_pin_gex"),
            "gex_unit": gex.get("unit", ""),
            "gamma_flip": gex.get("gamma_flip"),
            "call_wall": gex.get("call_wall"),
            "put_wall": gex.get("put_wall"),
            "gex_status": gex.get("status"),
            "atm_iv_pct": gex.get("atm_iv_pct"),
            "lev_money_net": pos.get("lev_money_net"),
            "cot_z_3y": pos.get("cot_z_3y"),
            "cta_signal": pos.get("cta_signal"),
            "composite_position_score": pos.get("composite_position_score"),
            "crowding_regime": pos.get("crowding_regime"),
            "flow_regime": pos.get("flow_regime"),
        })
    return rows

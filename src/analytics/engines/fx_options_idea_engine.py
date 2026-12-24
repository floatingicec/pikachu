# -*- coding: utf-8 -*-
"""Unified Cross-Pair FX Options Trade-Idea Engine.

Consolidates all 5 institutional FX options playbooks into one ranked,
filterable, drill-down-ready Idea Board (zero Dash imports, Zero-Mock):
  1. ``VOL_VRP``        — Vol Cheap / Rich (VRP, Low-Vol Carry Sell, BE Beat Rate)
  2. ``SKEW_WINGS``     — Skew & Butterfly Dislocations (25RR / 25BF Z-Scores)
  3. ``EXOTICS_VALUE``  — Cross-Pair 25D / 15D Exotics (Digital, ERKO, RKO, OT, DNT — Long & Short)
  4. ``PAIR_CORR_RV``   — Pair Vol RV & FX Triangle Correlation RV (feeds Dual Digitals)
  5. ``EVENT_CATALYST`` — Tier-1 CB / Macro Catalyst Overlays & Event-Gamma Setups

Reuses ``FXVolSurfaceBundle`` objects across all 3 vol screens and runs fast
analytical SABR / Vanna-Volga pricing for cross-pair exotics (no heavy PDE in
the top-level scan) so 10-19 pairs finish in seconds.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import logging
import math
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.analytics.engines.fx_vol_screener_engine import (
    DEFAULT_FX_TRIANGLES,
    screen_fx_vol_mispricing,
    screen_pair_rv_vrp,
    screen_triangle_correlation_rv,
)
from src.core.trade_ticket import TradeTicket
from src.data.access.types import DataStatus
from src.data.fx_vol_surface_loader import (
    FXVolSurfaceBundle,
    TENOR_TO_YEARS,
    load_fx_vol_surface_history,
    normalize_fx_pair,
)
from src.pricing.fx_exotics_grid_engine import (
    TENOR_TRADING_DAYS,
    _compute_regime_mask,
    _list_catalysts_in_tenor,
    _rolling_path_extremes,
)
from src.pricing.fx_sabr_slv_pricer import (
    FXSABRSmile,
    calibrate_fx_sabr_smile,
    estimate_exotic_bid_ask,
    fx_option_dates,
    sabr_digital_price,
    sabr_erko_price,
    sabr_monthly_roll_down,
    sabr_strike_for_delta,
    vv_solve_dnt_corridor,
)
from src.pricing.vanna_volga_exotics import vanna_volga_price_and_greeks

logger = logging.getLogger(__name__)

PLAYBOOK_LABELS: Dict[str, str] = {
    "VOL_VRP": "Vol Cheap / Rich",
    "SKEW_WINGS": "Skew & Wings",
    "EXOTICS_VALUE": "Exotics Value (25D/15D)",
    "PAIR_CORR_RV": "Pair & Corr RV",
    "EVENT_CATALYST": "Event / Catalyst",
}

IDEA_COLUMNS: Tuple[str, ...] = (
    "idea_id",
    "score",
    "playbook",
    "playbook_label",
    "trade_side",
    "pair",
    "pair2",
    "direction_code",
    "direction_label",
    "structure",
    "tenor",
    "tenor_m",
    "strike_spec",
    "mid_pct",
    "bid_ask_str",
    "net_edge_pct",
    "roll_down_pct",
    "catalyst_tag",
    "catalyst_warning",
    "rationale",
    "drill_target",
    "drill_otm_pct",
    "drill_barrier_otm_pct",
    "ticket",
)

_TENOR_STR_TO_MONTHS: Dict[str, int] = {
    "1W": 1,
    "2W": 1,
    "1M": 1,
    "2M": 2,
    "3M": 3,
    "6M": 6,
    "12M": 12,
    "1Y": 12,
}


def format_pair_direction(pair: str, side: str, *, short: bool = False) -> str:
    """Return unambiguous FX option direction label.

    Examples:
        - ``("EURUSD", "CALL")`` -> ``"EUR Call / USD Put"`` (short: ``"EUR C / USD P"``)
        - ``("USDJPY", "CALL")`` -> ``"USD Call / JPY Put"`` (short: ``"USD C / JPY P"``)
        - ``("EURUSD", "PUT")``  -> ``"EUR Put / USD Call"`` (short: ``"EUR P / USD C"``)
    """
    p = normalize_fx_pair(pair)
    if len(p) < 6:
        return str(side or "").upper()
    base, quote = p[:3], p[3:6]
    s_u = str(side or "CALL").strip().upper()
    if s_u in ("BOTH", "STRADDLE", "STRANGLE", "DNT", "RANGE"):
        return f"{base}/{quote} Range" if s_u in ("DNT", "RANGE") else f"{base}/{quote} 2-Way"
    if s_u in ("RV", "PAIR", "CORR"):
        return f"{base}/{quote} RV"
    is_call = s_u in ("CALL", "C", "UP", "BUY", "ABOVE")
    if short:
        return f"{base} C / {quote} P" if is_call else f"{base} P / {quote} C"
    return f"{base} Call / {quote} Put" if is_call else f"{base} Put / {quote} Call"


def _f(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        fv = float(val)
        return fv if math.isfinite(fv) else None
    except (TypeError, ValueError):
        return None


def _r(val: Any, digits: int = 2) -> Optional[float]:
    fv = _f(val)
    return round(fv, digits) if fv is not None else None


def _build_catalyst_summary(
    pair: str,
    val_date: dt.date,
    expiry_date: dt.date,
    *,
    is_short_vol: bool,
    next_event: Optional[str] = None,
    days_to_event: Optional[float] = None,
    event_iv_pct: Optional[float] = None,
    atm_iv_pct: Optional[float] = None,
) -> Tuple[str, bool, float]:
    """Return ``(catalyst_tag, catalyst_warning, event_risk_score_0_100)``."""
    in_tenor = _list_catalysts_in_tenor(pair, val_date, expiry_date)
    risk = 0.0
    if in_tenor:
        risk += min(60.0, 20.0 * len(in_tenor))
    if days_to_event is not None and math.isfinite(days_to_event):
        if days_to_event <= 3:
            risk += 40.0
        elif days_to_event <= 7:
            risk += 28.0
        elif days_to_event <= 14:
            risk += 16.0
    if event_iv_pct is not None and atm_iv_pct is not None and atm_iv_pct > 0 and event_iv_pct > atm_iv_pct:
        risk += min(25.0, (event_iv_pct / atm_iv_pct - 1.0) * 35.0)
    risk = float(np.clip(risk, 0.0, 100.0))

    if is_short_vol and in_tenor:
        head = ", ".join(in_tenor[:2])
        extra = f" +{len(in_tenor) - 2}" if len(in_tenor) > 2 else ""
        return f"Straddles {head}{extra}", True, risk
    if next_event and days_to_event is not None and days_to_event <= 14:
        iv_txt = ""
        if event_iv_pct is not None and event_iv_pct > 0:
            iv_txt = f" · EvIV {event_iv_pct:.1f}%"
        elif atm_iv_pct is not None:
            iv_txt = " · Flat kink"
        return f"{next_event} ({int(days_to_event)}d){iv_txt}", False, risk
    if in_tenor:
        return ", ".join(in_tenor[:2]), False, risk
    return "Clean window", False, risk


def _make_ticket(
    *,
    pair: str,
    trade_side: str,
    inst_type: str,
    direction_code: str,
    structure: str,
    tenor: str,
    tenor_m: int,
    spot: Optional[float],
    strike_spec: str,
    mid_pct: Optional[float],
    net_edge_pct: Optional[float],
    score: float,
    rationale: str,
    drill_otm_pct: Optional[float] = None,
    drill_barrier_otm_pct: Optional[float] = None,
) -> Dict[str, Any]:
    tk_dir = "LONG" if direction_code in ("CALL", "UP") else ("SHORT" if direction_code in ("PUT", "DOWN") else trade_side)
    if tk_dir not in ("LONG", "SHORT"):
        tk_dir = "LONG"
    tk = TradeTicket(
        symbol=f"{pair} Curncy",
        asset_class="fx",
        instrument_type=inst_type,
        direction=tk_dir,
        notional=10_000_000.0,
        entry_level=spot,
        horizon_days=int(max(7, tenor_m * 30)),
        strategy=structure,
        conviction=float(np.clip(score, 10.0, 99.0)),
        source_tab="fxvol_options_idea_board",
        backtest_target="fx_vol",
        option_spec={
            "pair": pair,
            "side": direction_code,
            "structure": structure,
            "tenor": tenor,
            "strike_spec": strike_spec,
            "strike_otm_pct": drill_otm_pct,
            "barrier_otm_pct": drill_barrier_otm_pct,
            "model_premium_pct": mid_pct,
            "net_edge_pct": net_edge_pct,
        },
        signal_snapshot={"score": score, "net_edge_pct": net_edge_pct, "mid_pct": mid_pct},
        rationale=rationale,
    )
    return tk.to_dict()


def _select_col_series(df: Optional[pd.DataFrame], tenor_u: str) -> pd.Series:
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return pd.Series(dtype=float)
    cands = (tenor_u, "1Y") if tenor_u == "12M" else ((tenor_u, "12M") if tenor_u == "1Y" else (tenor_u,))
    for c in cands:
        if c in df.columns:
            return pd.to_numeric(df[c], errors="coerce").dropna()
    return pd.Series(dtype=float)


def _calibrate_bundle_smile(
    bundle: FXVolSurfaceBundle,
    tenor_u: str,
    tenor_m: int,
    val_date: dt.date,
    snap_entry: Optional[Dict[str, Any]] = None,
) -> Optional[FXSABRSmile]:
    pair_u = bundle.pair
    spot_s = pd.to_numeric(bundle.spot, errors="coerce").dropna()
    spot_s = spot_s[spot_s > 0]
    if spot_s.empty:
        return None
    spot_now = float(spot_s.iloc[-1])

    if snap_entry and _f(snap_entry.get("atm_pct")) is not None:
        tau = float(snap_entry.get("tau") or TENOR_TO_YEARS.get(tenor_u, 0.25))
        rd = float(snap_entry.get("rd") or 0.0)
        rf = float(snap_entry.get("rf") or 0.0)
        atm = float(snap_entry["atm_pct"]) / 100.0
        rr25 = float(snap_entry.get("rr25_pct") or 0.0) / 100.0
        bf25 = float(snap_entry.get("bf25_pct") or 0.0) / 100.0
        rr10_raw = _f(snap_entry.get("rr10_pct"))
        bf10_raw = _f(snap_entry.get("bf10_pct"))
        return calibrate_fx_sabr_smile(
            pair_u, spot_now, tau, rd, rf, atm,
            rr25=rr25, bf25=bf25,
            rr10=(rr10_raw / 100.0) if rr10_raw is not None else None,
            bf10=(bf10_raw / 100.0) if bf10_raw is not None else None,
        )

    atm_s = _select_col_series(bundle.atm, tenor_u)
    if atm_s.empty or float(atm_s.iloc[-1]) <= 0:
        return None
    atm = float(atm_s.iloc[-1])
    rr25_s = _select_col_series(bundle.rr25, tenor_u)
    bf25_s = _select_col_series(bundle.bf25, tenor_u)
    rr10_s = _select_col_series(bundle.rr10, tenor_u)
    bf10_s = _select_col_series(bundle.bf10, tenor_u)
    rd_s = pd.to_numeric(bundle.rd, errors="coerce").dropna()
    rf_s = pd.to_numeric(bundle.rf, errors="coerce").dropna()
    rd = float(rd_s.iloc[-1]) if not rd_s.empty else 0.04
    rf = float(rf_s.iloc[-1]) if not rf_s.empty else 0.04
    dates_t = fx_option_dates(pair_u, tenor_m, val_date=val_date)
    return calibrate_fx_sabr_smile(
        pair_u,
        spot_now,
        float(dates_t["tau_exp"]),
        rd,
        rf,
        atm,
        rr25=float(rr25_s.iloc[-1]) if not rr25_s.empty else 0.0,
        bf25=float(bf25_s.iloc[-1]) if not bf25_s.empty else 0.0,
        rr10=float(rr10_s.iloc[-1]) if not rr10_s.empty else None,
        bf10=float(bf10_s.iloc[-1]) if not bf10_s.empty else None,
    )


def _scan_pair_exotics_fast(
    bundle: FXVolSurfaceBundle,
    smile: FXSABRSmile,
    tenor_u: str,
    tenor_m: int,
    lookback_years: int,
    regime_filter: str,
    val_date: dt.date,
    expiry_date: dt.date,
    next_event: Optional[str],
    days_to_event: Optional[float],
    event_iv_pct: Optional[float],
) -> List[Dict[str, Any]]:
    """Fast analytical SABR / Vanna-Volga cross-pair scan across 25D & 15D structures (Long & Short)."""
    pair_u = bundle.pair
    spot_ser = pd.to_numeric(bundle.spot, errors="coerce").dropna()
    spot_ser = spot_ser[spot_ser > 0]
    h = TENOR_TRADING_DAYS.get(tenor_m, 63)
    if len(spot_ser) <= h + 25:
        return []

    if bundle.ohlc is not None and isinstance(bundle.ohlc, pd.DataFrame) and not bundle.ohlc.empty:
        h_col = next((c for c in ("high", "high_price") if c in bundle.ohlc.columns), None)
        l_col = next((c for c in ("low", "low_price") if c in bundle.ohlc.columns), None)
        h_ser = (
            np.maximum(pd.to_numeric(bundle.ohlc[h_col].reindex(spot_ser.index), errors="coerce").where(lambda s: s > 0).combine_first(spot_ser), spot_ser)
            if h_col
            else spot_ser
        )
        l_ser = (
            np.minimum(pd.to_numeric(bundle.ohlc[l_col].reindex(spot_ser.index), errors="coerce").where(lambda s: s > 0).combine_first(spot_ser), spot_ser)
            if l_col
            else spot_ser
        )
    else:
        h_ser = spot_ser
        l_ser = spot_ser

    cutoff_dt = spot_ser.index[-1] - pd.Timedelta(days=int(lookback_years * 365))
    valid = spot_ser.index[:-h] >= cutoff_dt
    valid, regime_summary = _compute_regime_mask(spot_ser, valid, regime_filter)
    c_arr = spot_ser.to_numpy(dtype=float)
    h_arr = h_ser.to_numpy(dtype=float)
    l_arr = l_ser.to_numpy(dtype=float)
    s0 = c_arr[:-h]
    sT = c_arr[h:]
    pmax, pmin = _rolling_path_extremes(h_arr, h, low_arr=l_arr)
    if int(np.sum(valid)) >= 12:
        term_r = sT[valid] / s0[valid]
        max_r = pmax[valid] / s0[valid]
        min_r = pmin[valid] / s0[valid]
    else:
        term_r = sT / s0
        max_r = pmax / s0
        min_r = pmin / s0
    n_win = int(len(term_r))
    if n_win < 12:
        return []

    s_now = smile.spot
    df_d = math.exp(-smile.rd * smile.tau)
    df_f = math.exp(-smile.rf * smile.tau)
    dig_role = "BASE" if pair_u.startswith("USD") else "QUOTE"
    df_dig = df_f if dig_role == "BASE" else df_d

    cat_long, warn_long, _ = _build_catalyst_summary(
        pair_u, val_date, expiry_date, is_short_vol=False,
        next_event=next_event, days_to_event=days_to_event, event_iv_pct=event_iv_pct, atm_iv_pct=smile.atm * 100.0,
    )
    cat_short, warn_short, _ = _build_catalyst_summary(
        pair_u, val_date, expiry_date, is_short_vol=True,
        next_event=next_event, days_to_event=days_to_event, event_iv_pct=event_iv_pct, atm_iv_pct=smile.atm * 100.0,
    )

    candidates: List[Dict[str, Any]] = []

    def _emit_exotic(
        *,
        trade_side: str,
        dir_code: str,
        structure: str,
        strike_spec: str,
        mid: float,
        bid: float,
        ask: float,
        net_edge: float,
        roll_pct: Optional[float],
        win_or_surv: float,
        drill_target: str,
        drill_otm: float,
        drill_bar_otm: Optional[float],
        is_short_vol: bool,
        extra_note: str,
        score_scale: float = 4.0,
        inst_type: str = "exotic",
    ) -> None:
        if not math.isfinite(net_edge) or net_edge <= 0.35:
            return
        cat_txt = cat_short if is_short_vol else cat_long
        cat_warn = warn_short if is_short_vol else warn_long
        # Slight penalty for short-vol / range trades crossing CB events; bonus for strong carry
        score = 35.0 + min(52.0, net_edge * score_scale)
        if roll_pct is not None and math.isfinite(roll_pct) and roll_pct < 0:
            score += min(8.0, abs(roll_pct) * 0.4)
        if cat_warn:
            score -= 8.0
        score = round(float(np.clip(score, 5.0, 98.0)), 1)
        side_word = "Buy" if trade_side == "LONG" else "Sell"
        dir_full = format_pair_direction(pair_u, dir_code, short=True)
        rat = f"{side_word} {structure} ({strike_spec}): Net edge {net_edge:+.2f}% vs {'Ask' if trade_side == 'LONG' else 'Bid'} | Hist {win_or_surv:.0f}% (N={n_win}, {regime_summary}){extra_note}"
        candidates.append({
            "idea_id": f"EXO_{pair_u}_{tenor_u}_{trade_side}_{dir_code}_{structure.replace(' ', '')}_{strike_spec.replace(' ', '')}",
            "score": score,
            "playbook": "EXOTICS_VALUE",
            "playbook_label": PLAYBOOK_LABELS["EXOTICS_VALUE"],
            "trade_side": trade_side,
            "pair": pair_u,
            "pair2": "",
            "direction_code": dir_code,
            "direction_label": dir_full,
            "structure": structure,
            "tenor": tenor_u,
            "tenor_m": tenor_m,
            "strike_spec": strike_spec,
            "mid_pct": round(mid, 2),
            "bid_ask_str": f"{bid:.2f} / {ask:.2f}%",
            "net_edge_pct": round(net_edge, 2),
            "roll_down_pct": _r(roll_pct, 1),
            "catalyst_tag": cat_txt,
            "catalyst_warning": bool(cat_warn),
            "rationale": rat,
            "drill_target": drill_target,
            "drill_otm_pct": round(drill_otm, 2),
            "drill_barrier_otm_pct": round(drill_bar_otm, 2) if drill_bar_otm is not None else None,
            "ticket": _make_ticket(
                pair=pair_u, trade_side=trade_side, inst_type=inst_type,
                direction_code=dir_code, structure=structure, tenor=tenor_u, tenor_m=tenor_m,
                spot=s_now, strike_spec=strike_spec, mid_pct=round(mid, 2), net_edge_pct=round(net_edge, 2),
                score=score, rationale=rat, drill_otm_pct=round(drill_otm, 2),
                drill_barrier_otm_pct=round(drill_bar_otm, 2) if drill_bar_otm is not None else None,
            ),
        })

    # 1. Digitals (25D & 15D, Call & Put) — Long AND Short
    for is_call in (True, False):
        d_code = "CALL" if is_call else "PUT"
        for dlt in (0.25, 0.15):
            k = sabr_strike_for_delta(smile, dlt, is_call)
            k_mult = k / s_now
            k_otm = abs(k_mult - 1.0) * 100.0
            dig_px = sabr_digital_price(smile, k, is_call, payout_role=dig_role)
            mid_p = dig_px["prem_dec"] * 100.0
            if mid_p < 1.5 or mid_p > 85.0:
                continue
            ba = estimate_exotic_bid_ask(mid_p, "DIGITAL", smile, strike=k, is_call=is_call, payout_role=dig_role)
            hits = (term_r >= k_mult) if is_call else (term_r <= k_mult)
            win_pct = float(np.mean(hits) * 100.0)
            pv_win = win_pct * df_dig
            l_edge = pv_win - float(ba["ask_pct"])
            s_edge = float(ba["bid_pct"]) - pv_win
            roll_d = sabr_monthly_roll_down(smile, k, is_call, "digital", payout_role=dig_role)
            spec = f"{int(dlt*100)}D ({k_otm:.1f}% OTM)"
            mult_s = f" | Max {100.0/mid_p:.1f}x"
            if l_edge > s_edge and l_edge > 2.0:
                _emit_exotic(
                    trade_side="LONG", dir_code=d_code, structure="Digital", strike_spec=spec,
                    mid=mid_p, bid=ba["bid_pct"], ask=ba["ask_pct"], net_edge=l_edge, roll_pct=roll_d,
                    win_or_surv=win_pct, drill_target="erko_dig", drill_otm=k_otm, drill_bar_otm=None,
                    is_short_vol=False, extra_note=mult_s, score_scale=3.2, inst_type="digital",
                )
            elif s_edge > 2.0:
                _emit_exotic(
                    trade_side="SHORT", dir_code=d_code, structure="Short Digital", strike_spec=spec,
                    mid=mid_p, bid=ba["bid_pct"], ask=ba["ask_pct"], net_edge=s_edge, roll_pct=(-roll_d if math.isfinite(roll_d) else None),
                    win_or_surv=win_pct, drill_target="erko_dig", drill_otm=k_otm, drill_bar_otm=None,
                    is_short_vol=True, extra_note=mult_s, score_scale=3.2, inst_type="digital",
                )

    # 2. ERKO & Fast-VV RKO (25D/10D and 25D/15D corridors) — Discount + Sweet-Spot Edge
    for is_call in (True, False):
        d_code = "CALL" if is_call else "PUT"
        for k_dlt, b_dlt in ((0.25, 0.10), (0.25, 0.15)):
            k = sabr_strike_for_delta(smile, k_dlt, is_call)
            b = sabr_strike_for_delta(smile, b_dlt, is_call)
            if (is_call and b <= k * 1.003) or ((not is_call) and b >= k * 0.997):
                continue
            k_mult = k / s_now
            b_mult = b / s_now
            k_otm = abs(k_mult - 1.0) * 100.0
            b_otm = abs(b_mult - 1.0) * 100.0
            erko_px = sabr_erko_price(smile, k, b, is_call)
            mid_e = float(erko_px["erko_pct"])
            if mid_e < 0.05:
                continue
            ba_e = estimate_exotic_bid_ask(mid_e, "ERKO", smile, strike=k, barrier=b, is_call=is_call)
            if is_call:
                sweet = (term_r > k_mult) & (term_r < b_mult)
                raw_pay = np.where(sweet, (term_r - k_mult) * 100.0, 0.0) * df_d
                rko_surv = max_r < b_mult
            else:
                sweet = (term_r < k_mult) & (term_r > b_mult)
                raw_pay = np.where(sweet, (k_mult - term_r) * 100.0, 0.0) * df_d
                rko_surv = min_r > b_mult
            avg_pay_e = float(np.mean(raw_pay))
            l_edge_e = avg_pay_e - float(ba_e["ask_pct"])
            s_edge_e = float(ba_e["bid_pct"]) - avg_pay_e
            roll_e = sabr_monthly_roll_down(smile, k, is_call, "erko", barrier=b)
            spec = f"{int(k_dlt*100)}D K / {int(b_dlt*100)}D KO"
            extra = f" | Disc -{erko_px['discount_vs_van_pct']:.0f}% vs Van | RKO Surv {np.mean(rko_surv)*100:.0f}%"
            if l_edge_e > 0.12:
                _emit_exotic(
                    trade_side="LONG", dir_code=d_code, structure="ERKO", strike_spec=spec,
                    mid=mid_e, bid=ba_e["bid_pct"], ask=ba_e["ask_pct"], net_edge=l_edge_e, roll_pct=roll_e,
                    win_or_surv=float(np.mean(sweet) * 100.0), drill_target="erko_dig",
                    drill_otm=k_otm, drill_bar_otm=b_otm, is_short_vol=True, extra_note=extra,
                    score_scale=55.0, inst_type="erko",
                )
            elif s_edge_e > 0.18:
                _emit_exotic(
                    trade_side="SHORT", dir_code=d_code, structure="Short ERKO", strike_spec=spec,
                    mid=mid_e, bid=ba_e["bid_pct"], ask=ba_e["ask_pct"], net_edge=s_edge_e,
                    roll_pct=(-roll_e if math.isfinite(roll_e) else None),
                    win_or_surv=float(np.mean(sweet) * 100.0), drill_target="erko_dig",
                    drill_otm=k_otm, drill_bar_otm=b_otm, is_short_vol=False, extra_note=extra,
                    score_scale=50.0, inst_type="erko",
                )

    # 3. 15D One-Touch / No-Touch (Up & Down) via fast VV
    for is_upper in (True, False):
        b = sabr_strike_for_delta(smile, 0.15, is_upper)
        b_mult = b / s_now
        b_otm = abs(b_mult - 1.0) * 100.0
        vv_ot = vanna_volga_price_and_greeks(
            "ot", 1.0 / s_now if dig_role == "BASE" else s_now, smile.tau,
            smile.rf if dig_role == "BASE" else smile.rd,
            smile.rd if dig_role == "BASE" else smile.rf,
            smile.atm, rr25=(-smile.rr25 if dig_role == "BASE" else smile.rr25), bf25=smile.bf25,
            barrier=(1.0 / b if dig_role == "BASE" else b),
            barrier_direction=("down" if is_upper else "up") if dig_role == "BASE" else ("up" if is_upper else "down"),
            compute_greeks=False,
        )
        mid_ot = float(np.clip(vv_ot["price"] * 100.0, 0.0, df_dig * 100.0))
        if mid_ot < 2.0 or mid_ot > 85.0:
            continue
        ba_ot = estimate_exotic_bid_ask(mid_ot, "OT", smile, strike=b, barrier=b, is_call=is_upper, payout_role=dig_role)
        touched = (max_r >= b_mult) if is_upper else (min_r <= b_mult)
        hist_ot = float(np.mean(touched) * 100.0)
        pv_ot = hist_ot * df_dig
        l_edge_ot = pv_ot - float(ba_ot["ask_pct"])
        s_edge_ot = float(ba_ot["bid_pct"]) - pv_ot
        d_code = "UP" if is_upper else "DOWN"
        spec = f"15D {'+' if is_upper else '-'}{b_otm:.1f}%"
        if l_edge_ot > s_edge_ot and l_edge_ot > 3.0:
            _emit_exotic(
                trade_side="LONG", dir_code=d_code, structure="One-Touch", strike_spec=spec,
                mid=mid_ot, bid=ba_ot["bid_pct"], ask=ba_ot["ask_pct"], net_edge=l_edge_ot, roll_pct=None,
                win_or_surv=hist_ot, drill_target="touch_dnt", drill_otm=b_otm, drill_bar_otm=b_otm,
                is_short_vol=False, extra_note=f" | OHLC touch {hist_ot:.0f}%", score_scale=2.8, inst_type="one_touch",
            )
        elif s_edge_ot > 3.0:
            nt_mid = max(0.0, df_dig * 100.0 - mid_ot)
            _emit_exotic(
                trade_side="SHORT", dir_code=d_code, structure="No-Touch (Sell OT)", strike_spec=spec,
                mid=nt_mid, bid=max(0.0, df_dig * 100.0 - ba_ot["ask_pct"]), ask=min(100.0, df_dig * 100.0 - ba_ot["bid_pct"]),
                net_edge=s_edge_ot, roll_pct=None, win_or_surv=100.0 - hist_ot,
                drill_target="touch_dnt", drill_otm=b_otm, drill_bar_otm=b_otm,
                is_short_vol=True, extra_note=f" | OHLC surv {100.0 - hist_ot:.0f}%", score_scale=2.8, inst_type="no_touch",
            )

    # 4. 10%-Cost Smile-Adjusted DNT Corridor — Long DNT vs Short DNT (DOT)
    dnt_sol = vv_solve_dnt_corridor(smile, target_price_dec=0.10, payout_role=dig_role)
    lo_m = dnt_sol["lower_bar"] / s_now
    hi_m = dnt_sol["upper_bar"] / s_now
    otms = dnt_sol["otms_pct"]
    survived_dnt = (max_r < hi_m) & (min_r > lo_m)
    hist_dnt = float(np.mean(survived_dnt) * 100.0)
    pv_dnt = hist_dnt * df_dig
    ba_dnt = estimate_exotic_bid_ask(10.0, "DNT", smile, strike=dnt_sol["lower_bar"], barrier=dnt_sol["upper_bar"], payout_role=dig_role)
    l_edge_dnt = pv_dnt - float(ba_dnt["ask_pct"])
    s_edge_dnt = float(ba_dnt["bid_pct"]) - pv_dnt
    spec_dnt = f"±{otms:.2f}% (10% cost)"
    if l_edge_dnt > 2.0:
        _emit_exotic(
            trade_side="LONG", dir_code="RANGE", structure="Long DNT (10x)", strike_spec=spec_dnt,
            mid=10.0, bid=ba_dnt["bid_pct"], ask=ba_dnt["ask_pct"], net_edge=l_edge_dnt, roll_pct=None,
            win_or_surv=hist_dnt, drill_target="touch_dnt", drill_otm=otms, drill_bar_otm=otms,
            is_short_vol=True, extra_note=f" | OHLC range surv {hist_dnt:.0f}%", score_scale=3.5, inst_type="dnt",
        )
    elif s_edge_dnt > 2.0:
        _emit_exotic(
            trade_side="SHORT", dir_code="RANGE", structure="Short DNT / DOT", strike_spec=spec_dnt,
            mid=90.0, bid=ba_dnt["bid_pct"], ask=ba_dnt["ask_pct"], net_edge=s_edge_dnt, roll_pct=None,
            win_or_surv=100.0 - hist_dnt, drill_target="touch_dnt", drill_otm=otms, drill_bar_otm=otms,
            is_short_vol=False, extra_note=f" | OHLC break {100.0 - hist_dnt:.0f}%", score_scale=3.5, inst_type="dot",
        )

    # Cap per-pair exotic clutter: keep top 3 Long and top 3 Short by score
    longs = sorted([c for c in candidates if c["trade_side"] == "LONG"], key=lambda x: x["score"], reverse=True)[:3]
    shorts = sorted([c for c in candidates if c["trade_side"] == "SHORT"], key=lambda x: x["score"], reverse=True)[:3]
    return longs + shorts


def build_fx_options_idea_board(
    pairs: Sequence[str],
    *,
    tenor: str = "3M",
    strike_mode: str = "delta_25",
    lookback_years: int = 3,
    regime_filter: str = "all",
    val_cut: str = "BGN",
    scanner_matrices: Optional[Dict[str, Any]] = None,
    bundles: Optional[Dict[str, FXVolSurfaceBundle]] = None,
    data_access=None,
) -> Dict[str, Any]:
    """Build unified ranked FX Options Trade-Idea Board across all 5 desk playbooks."""
    t0 = time.perf_counter()
    tenor_u = str(tenor or "3M").strip().upper()
    if tenor_u == "12M":
        tenor_u = "1Y"
    if tenor_u not in TENOR_TO_YEARS:
        tenor_u = "3M"
    tenor_m = _TENOR_STR_TO_MONTHS.get(tenor_u, 3)
    lb_yrs = int(np.clip(int(lookback_years or 3), 1, 10))
    mode = str(strike_mode or "delta_25").strip().lower()
    reg = str(regime_filter or "all").strip().lower()

    clean_pairs = [normalize_fx_pair(p) for p in pairs if p]
    clean_pairs = [p for p in dict.fromkeys(clean_pairs) if p]
    if not clean_pairs:
        return {
            "ideas_df": pd.DataFrame(columns=list(IDEA_COLUMNS)),
            "vol_screener_df": pd.DataFrame(),
            "pair_rv_df": pd.DataFrame(),
            "triangle_rv_df": pd.DataFrame(),
            "exotics_scan_df": pd.DataFrame(),
            "as_of_date": None,
            "status": DataStatus.UNAVAILABLE.value,
            "warnings": ["No FX pairs selected for Idea Board."],
            "regime_filter": reg,
            "strike_mode": mode,
            "elapsed_s": 0.0,
        }

    end_dt = dt.date.today()
    start_dt = end_dt - dt.timedelta(days=int(max(450, (lb_yrs + 1) * 366)))
    req_tenors = tuple(dict.fromkeys(("1W", "2W", "1M", "3M", "6M", "1Y", tenor_u)))

    # 1. Load FXVolSurfaceBundle ONCE per pair (in parallel for speed) and reuse across all 3 screens
    bmap: Dict[str, FXVolSurfaceBundle] = {normalize_fx_pair(k): v for k, v in (bundles or {}).items()}
    tri_pairs = [p for tri in DEFAULT_FX_TRIANGLES for p in tri]
    to_load = [p for p in dict.fromkeys(clean_pairs + tri_pairs) if p not in bmap]

    def _load_one(px: str) -> Tuple[str, FXVolSurfaceBundle]:
        return px, load_fx_vol_surface_history(
            pair=px,
            start_date=start_dt,
            end_date=end_dt,
            tenors=req_tenors,
            allow_ingest=False,
            val_cut=val_cut,
        )

    if to_load:
        if len(to_load) >= 4:
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="fx-vol-bundle") as ex:
                for px, b in ex.map(_load_one, to_load):
                    bmap[px] = b
        else:
            for px in to_load:
                _, b = _load_one(px)
                bmap[px] = b

    # 2. Run the 3 vol screener engines reusing bmap (zero redundant DB round-trips)
    single_res = screen_fx_vol_mispricing(
        pairs=clean_pairs, tenor=tenor_u, lookback_days=252, val_cut=val_cut, bundles=bmap
    )
    vol_df = single_res["df_screener"]
    warnings = list(single_res.get("warnings") or [])
    as_of_str = single_res.get("as_of_date")

    pair_rv_df = screen_pair_rv_vrp(
        pairs=clean_pairs, tenor=tenor_u, lookback_days=252, val_cut=val_cut, bundles=bmap
    )
    tri_rv_df = screen_triangle_correlation_rv(
        triangles=DEFAULT_FX_TRIANGLES, tenor=tenor_u, lookback_days=252, val_cut=val_cut, bundles=bmap
    )

    vol_by_pair = {str(r["pair"]): r.to_dict() for _, r in vol_df.iterrows()} if not vol_df.empty else {}
    snap_map = (scanner_matrices or {}).get("smiles_snapshot") or {}

    ideas: List[Dict[str, Any]] = []
    exotic_rows: List[Dict[str, Any]] = []

    # 3. Playbook 1 (VOL_VRP), Playbook 2 (SKEW_WINGS), Playbook 5 (EVENT_CATALYST)
    for pair_u in clean_pairs:
        vr = vol_by_pair.get(pair_u)
        if not vr or vr.get("data_status") == DataStatus.UNAVAILABLE.value:
            continue
        iv = _f(vr.get("iv_pct"))
        hv = _f(vr.get("hv21_pct"))
        vrp = _f(vr.get("vrp_pts"))
        pctile = _f(vr.get("iv_pctile_1y"))
        rr_z = _f(vr.get("rr25_zscore_1y"))
        bf_z = _f(vr.get("bf25_zscore_1y"))
        beat = _f(vr.get("be_beat_rate_pct"))
        next_ev = vr.get("next_event")
        d_ev = _f(vr.get("days_to_event"))
        ev_iv = _f(vr.get("event_implied_vol_pct"))
        spot_v = _f(vr.get("spot"))
        sig_lbl = str(vr.get("signal_label") or "NEUTRAL")
        sug_struct = str(vr.get("suggested_structure") or "")
        opp_score = _f(vr.get("opportunity_score")) or 0.0
        dates_t = fx_option_dates(pair_u, tenor_m, val_date=end_dt)

        # VOL_VRP
        if sig_lbl in ("CHEAP VOL", "RICH VOL") or (vrp is not None and abs(vrp) >= 1.5):
            is_short = (sig_lbl == "RICH VOL") or (sig_lbl == "NEUTRAL" and vrp is not None and vrp > 0)
            t_side = "SHORT" if is_short else "LONG"
            cat_txt, cat_warn, _ = _build_catalyst_summary(
                pair_u, dates_t["val_date"], dates_t["expiry_date"],
                is_short_vol=is_short, next_event=next_ev, days_to_event=d_ev, event_iv_pct=ev_iv, atm_iv_pct=iv,
            )
            sc = max(25.0, min(95.0, opp_score + (6.0 if sig_lbl != "NEUTRAL" else 0.0) - (8.0 if cat_warn else 0.0)))
            struct_use = sug_struct if sug_struct and sug_struct != "Wait / Monitor" else ("Short 25D Strangle" if is_short else "Long ATM Straddle")
            rat = f"IV {iv:.2f}% vs HV21 {hv:.2f}% (VRP {vrp:+.2f}v, {pctile:.0f}%tile)" if (iv is not None and hv is not None and vrp is not None and pctile is not None) else f"VRP {vrp}"
            if beat is not None:
                rat += f" | BE beat {beat:.0f}%"
            ideas.append({
                "idea_id": f"VRP_{pair_u}_{tenor_u}_{t_side}",
                "score": round(sc, 1),
                "playbook": "VOL_VRP",
                "playbook_label": PLAYBOOK_LABELS["VOL_VRP"],
                "trade_side": t_side,
                "pair": pair_u,
                "pair2": "",
                "direction_code": "RANGE" if "DNT" in struct_use else "BOTH",
                "direction_label": format_pair_direction(pair_u, "RANGE" if "DNT" in struct_use else "BOTH", short=True),
                "structure": struct_use,
                "tenor": tenor_u,
                "tenor_m": tenor_m,
                "strike_spec": "ATM / 25D",
                "mid_pct": _r(vr.get("straddle_be_pct"), 2),
                "bid_ask_str": f"IV {iv:.2f}%" if iv is not None else "N/A",
                "net_edge_pct": _r(vrp if is_short else (-vrp if vrp is not None else None), 2),
                "roll_down_pct": None,
                "catalyst_tag": cat_txt,
                "catalyst_warning": bool(cat_warn),
                "rationale": rat,
                "drill_target": "touch_dnt" if "DNT" in struct_use else "erko_dig",
                "drill_otm_pct": 2.5 if "Strangle" in struct_use or "DNT" in struct_use else 0.0,
                "drill_barrier_otm_pct": 2.5 if "DNT" in struct_use else None,
                "ticket": _make_ticket(
                    pair=pair_u, trade_side=t_side, inst_type="straddle" if "Straddle" in struct_use else "strangle",
                    direction_code="BOTH", structure=struct_use, tenor=tenor_u, tenor_m=tenor_m,
                    spot=spot_v, strike_spec="ATM / 25D", mid_pct=_r(vr.get("straddle_be_pct"), 2),
                    net_edge_pct=_r(abs(vrp) if vrp is not None else None, 2), score=sc, rationale=rat,
                ),
            })

        # SKEW_WINGS
        if rr_z is not None and abs(rr_z) >= 1.2:
            fade_calls = rr_z > 0
            d_code = "PUT" if fade_calls else "CALL"
            struct_rr = "Short 25D Risk Reversal" if fade_calls else "Long 25D Risk Reversal"
            cat_txt, cat_warn, _ = _build_catalyst_summary(
                pair_u, dates_t["val_date"], dates_t["expiry_date"],
                is_short_vol=False, next_event=next_ev, days_to_event=d_ev, event_iv_pct=ev_iv, atm_iv_pct=iv,
            )
            sc = round(float(np.clip(38.0 + abs(rr_z) * 16.0, 20.0, 92.0)), 1)
            rr_v = _f(vr.get("rr25_pct"))
            rat = f"25RR {rr_v:+.2f}% (1Y z={rr_z:+.2f}) — fade {'rich upside skew' if fade_calls else 'rich downside skew'}" if rr_v is not None else f"25RR z={rr_z:+.2f}"
            ideas.append({
                "idea_id": f"SKEW_RR_{pair_u}_{tenor_u}",
                "score": sc,
                "playbook": "SKEW_WINGS",
                "playbook_label": PLAYBOOK_LABELS["SKEW_WINGS"],
                "trade_side": "RV",
                "pair": pair_u,
                "pair2": "",
                "direction_code": d_code,
                "direction_label": format_pair_direction(pair_u, d_code, short=True),
                "structure": struct_rr,
                "tenor": tenor_u,
                "tenor_m": tenor_m,
                "strike_spec": "25D Call vs Put",
                "mid_pct": _r(rr_v, 2),
                "bid_ask_str": f"RR z={rr_z:+.2f}",
                "net_edge_pct": _r(abs(rr_z), 2),
                "roll_down_pct": None,
                "catalyst_tag": cat_txt,
                "catalyst_warning": False,
                "rationale": rat,
                "drill_target": "erko_dig",
                "drill_otm_pct": 1.5,
                "drill_barrier_otm_pct": None,
                "ticket": _make_ticket(
                    pair=pair_u, trade_side="RV", inst_type="risk_reversal",
                    direction_code=d_code, structure=struct_rr, tenor=tenor_u, tenor_m=tenor_m,
                    spot=spot_v, strike_spec="25D Call vs Put", mid_pct=_r(rr_v, 2),
                    net_edge_pct=_r(abs(rr_z), 2), score=sc, rationale=rat,
                ),
            })

        if bf_z is not None and abs(bf_z) >= 1.2:
            rich_wings = bf_z > 0
            struct_bf = "Long DNT / Short 25D Fly" if rich_wings else "Long 15D Strangle / One-Touch"
            cat_txt, cat_warn, _ = _build_catalyst_summary(
                pair_u, dates_t["val_date"], dates_t["expiry_date"],
                is_short_vol=rich_wings, next_event=next_ev, days_to_event=d_ev, event_iv_pct=ev_iv, atm_iv_pct=iv,
            )
            sc = round(float(np.clip(35.0 + abs(bf_z) * 15.0 - (6.0 if cat_warn else 0.0), 20.0, 90.0)), 1)
            bf_v = _f(vr.get("bf25_pct"))
            rat = f"25BF {bf_v:.2f}% (1Y z={bf_z:+.2f}) — {'wings rich vs ATM; monetize via DNT/ERKO' if rich_wings else 'wings cheap vs ATM; own convexity'}" if bf_v is not None else f"25BF z={bf_z:+.2f}"
            ideas.append({
                "idea_id": f"SKEW_BF_{pair_u}_{tenor_u}",
                "score": sc,
                "playbook": "SKEW_WINGS",
                "playbook_label": PLAYBOOK_LABELS["SKEW_WINGS"],
                "trade_side": "SHORT" if rich_wings else "LONG",
                "pair": pair_u,
                "pair2": "",
                "direction_code": "RANGE" if rich_wings else "BOTH",
                "direction_label": format_pair_direction(pair_u, "RANGE" if rich_wings else "BOTH", short=True),
                "structure": struct_bf,
                "tenor": tenor_u,
                "tenor_m": tenor_m,
                "strike_spec": "25D Wings vs ATM",
                "mid_pct": _r(bf_v, 2),
                "bid_ask_str": f"BF z={bf_z:+.2f}",
                "net_edge_pct": _r(abs(bf_z), 2),
                "roll_down_pct": None,
                "catalyst_tag": cat_txt,
                "catalyst_warning": bool(cat_warn),
                "rationale": rat,
                "drill_target": "touch_dnt",
                "drill_otm_pct": 3.0,
                "drill_barrier_otm_pct": 3.0,
                "ticket": _make_ticket(
                    pair=pair_u, trade_side="SHORT" if rich_wings else "LONG", inst_type="dnt" if rich_wings else "strangle",
                    direction_code="BOTH", structure=struct_bf, tenor=tenor_u, tenor_m=tenor_m,
                    spot=spot_v, strike_spec="25D Wings vs ATM", mid_pct=_r(bf_v, 2),
                    net_edge_pct=_r(abs(bf_z), 2), score=sc, rationale=rat,
                ),
            })

        # EVENT_CATALYST
        if (sig_lbl == "EVENT GAMMA") or (next_ev and d_ev is not None and d_ev <= 10.0):
            cat_txt, _, ev_risk = _build_catalyst_summary(
                pair_u, dates_t["val_date"], dates_t["expiry_date"],
                is_short_vol=False, next_event=next_ev, days_to_event=d_ev, event_iv_pct=ev_iv, atm_iv_pct=iv,
            )
            ev_ratio = (ev_iv / iv) if (ev_iv is not None and iv is not None and iv > 0 and ev_iv > 0) else 0.0
            is_cal = ev_ratio >= 1.35
            sc = round(float(np.clip(35.0 + ev_risk * 0.5 + (12.0 if sig_lbl == "EVENT GAMMA" else 0.0), 25.0, 95.0)), 1)
            st_ev = sug_struct if sig_lbl == "EVENT GAMMA" else ("Calendar Spread / Post-Event ERKO" if is_cal else "1W Event Straddle (Cheap Kink)")
            rat = f"{next_ev} in {int(d_ev)}d" + (f" | EvIV {ev_iv:.1f}% vs {tenor_u} IV {iv:.1f}%" if ev_iv and ev_iv > 0 and iv else f" | Flat 1W-{tenor_u} term structure")
            ideas.append({
                "idea_id": f"EVT_{pair_u}_{next_ev or 'CB'}_{tenor_u}",
                "score": sc,
                "playbook": "EVENT_CATALYST",
                "playbook_label": PLAYBOOK_LABELS["EVENT_CATALYST"],
                "trade_side": "RV" if is_cal else "LONG",
                "pair": pair_u,
                "pair2": "",
                "direction_code": "BOTH",
                "direction_label": format_pair_direction(pair_u, "BOTH", short=True),
                "structure": st_ev,
                "tenor": "1W" if (d_ev is not None and d_ev <= 7) else tenor_u,
                "tenor_m": 1,
                "strike_spec": "ATM Event Kink",
                "mid_pct": _r(ev_iv if (ev_iv and ev_iv > 0) else iv, 2),
                "bid_ask_str": f"T-{int(d_ev)}d" if d_ev is not None else "N/A",
                "net_edge_pct": _r((ev_iv - iv) if (ev_iv and ev_iv > 0 and iv) else None, 2),
                "roll_down_pct": None,
                "catalyst_tag": cat_txt,
                "catalyst_warning": False,
                "rationale": rat,
                "drill_target": "erko_dig",
                "drill_otm_pct": 0.0,
                "drill_barrier_otm_pct": None,
                "ticket": _make_ticket(
                    pair=pair_u, trade_side="RV" if is_cal else "LONG", inst_type="straddle",
                    direction_code="BOTH", structure=st_ev, tenor="1W", tenor_m=1,
                    spot=spot_v, strike_spec="ATM Event Kink", mid_pct=_r(ev_iv or iv, 2),
                    net_edge_pct=_r(ev_iv - iv if (ev_iv and ev_iv > 0 and iv) else None, 2),
                    score=sc, rationale=rat,
                ),
            })

        # 4. Playbook 3 (EXOTICS_VALUE): Fast 25D/15D cross-pair exotics scan
        bundle = bmap.get(pair_u)
        if bundle is not None:
            snap_p = (snap_map.get(pair_u) or {}).get(f"{tenor_m}m")
            smile_p = _calibrate_bundle_smile(bundle, tenor_u, tenor_m, end_dt, snap_entry=snap_p)
            if smile_p is not None:
                exo_cands = _scan_pair_exotics_fast(
                    bundle, smile_p, tenor_u, tenor_m, lb_yrs, reg,
                    dates_t["val_date"], dates_t["expiry_date"],
                    next_event=next_ev, days_to_event=d_ev, event_iv_pct=ev_iv,
                )
                ideas.extend(exo_cands)
                exotic_rows.extend(exo_cands)

    # 5. Playbook 4 (PAIR_CORR_RV): Pair Vol RV & FX Triangle Correlation RV
    if isinstance(pair_rv_df, pd.DataFrame) and not pair_rv_df.empty:
        for _, pr in pair_rv_df.head(6).iterrows():
            lp = str(pr.get("long_pair") or "")
            sp = str(pr.get("short_pair") or "")
            vrp_diff = _f(pr.get("vrp_spread_diff"))
            rv_sc = _f(pr.get("rv_score")) or 0.0
            if not lp or not sp or vrp_diff is None:
                continue
            be_d = _f(pr.get("be_beat_diff"))
            rat = f"Long {lp} ({_f(pr.get('long_iv')):.2f}%) / Short {sp} ({_f(pr.get('short_iv')):.2f}%) | VRP spread {vrp_diff:+.2f}v"
            if be_d is not None:
                rat += f" | BE beat Δ {be_d:+.1f}%"
            ideas.append({
                "idea_id": f"PRV_{lp}_{sp}_{tenor_u}",
                "score": round(float(np.clip(rv_sc, 20.0, 92.0)), 1),
                "playbook": "PAIR_CORR_RV",
                "playbook_label": PLAYBOOK_LABELS["PAIR_CORR_RV"],
                "trade_side": "RV",
                "pair": lp,
                "pair2": sp,
                "direction_code": "RV",
                "direction_label": f"L {lp} / S {sp}",
                "structure": f"Pair Vol RV ({lp}/{sp})",
                "tenor": tenor_u,
                "tenor_m": tenor_m,
                "strike_spec": "ATM Vega-Neutral",
                "mid_pct": _r(vrp_diff, 2),
                "bid_ask_str": f"VRP Δ {vrp_diff:+.2f}v",
                "net_edge_pct": _r(vrp_diff, 2),
                "roll_down_pct": None,
                "catalyst_tag": "Relative Value",
                "catalyst_warning": False,
                "rationale": rat,
                "drill_target": "dual_dig",
                "drill_otm_pct": 1.5,
                "drill_barrier_otm_pct": None,
                "ticket": _make_ticket(
                    pair=lp, trade_side="RV", inst_type="pair_vol_rv",
                    direction_code="RV", structure=f"Long {lp} / Short {sp} Vol", tenor=tenor_u, tenor_m=tenor_m,
                    spot=None, strike_spec="ATM Vega-Neutral", mid_pct=_r(vrp_diff, 2),
                    net_edge_pct=_r(vrp_diff, 2), score=rv_sc, rationale=rat,
                ),
            })

    if isinstance(tri_rv_df, pd.DataFrame) and not tri_rv_df.empty:
        usable_tri = tri_rv_df[tri_rv_df["corr_spread"].notna()] if "corr_spread" in tri_rv_df.columns else pd.DataFrame()
        for _, tr in usable_tri.iterrows():
            cs = _f(tr.get("corr_spread"))
            if cs is None or abs(cs) < 0.03:
                continue
            cross = str(tr.get("cross_pair") or "")
            l1 = str(tr.get("leg1_pair") or "")
            l2 = str(tr.get("leg2_pair") or "")
            imp_c = _f(tr.get("implied_corr"))
            rlz_c = _f(tr.get("realized_corr_21d"))
            sc = round(float(np.clip(35.0 + abs(cs) * 180.0, 25.0, 92.0)), 1)
            sig_t = str(tr.get("signal_label") or "CORR RV")
            st_t = "Dual Digital (Buy Corr)" if cs < 0 else "Short Dual Dig / Sell Corr"
            rat = f"{cross} triangle: Impl ρ={imp_c:+.2f} vs Rlz ρ={rlz_c:+.2f} (spread {cs:+.3f}) · {tr.get('suggested_legs', '')}"
            ideas.append({
                "idea_id": f"CORR_{cross}_{tenor_u}",
                "score": sc,
                "playbook": "PAIR_CORR_RV",
                "playbook_label": PLAYBOOK_LABELS["PAIR_CORR_RV"],
                "trade_side": "RV",
                "pair": l1,
                "pair2": l2,
                "direction_code": "RV",
                "direction_label": f"{cross} ρ ({l1}×{l2})",
                "structure": st_t,
                "tenor": tenor_u,
                "tenor_m": tenor_m,
                "strike_spec": f"Impl ρ={imp_c:+.2f}",
                "mid_pct": _r(imp_c, 2),
                "bid_ask_str": f"ρ Δ {cs:+.2f}",
                "net_edge_pct": _r(abs(cs) * 100.0, 1),
                "roll_down_pct": None,
                "catalyst_tag": sig_t,
                "catalyst_warning": False,
                "rationale": rat,
                "drill_target": "dual_dig",
                "drill_otm_pct": 1.5,
                "drill_barrier_otm_pct": None,
                "ticket": _make_ticket(
                    pair=l1, trade_side="RV", inst_type="dual_digital",
                    direction_code="RV", structure=st_t, tenor=tenor_u, tenor_m=tenor_m,
                    spot=None, strike_spec=f"Impl ρ={imp_c:+.2f}", mid_pct=_r(imp_c, 2),
                    net_edge_pct=_r(abs(cs) * 100.0, 1), score=sc, rationale=rat,
                ),
            })

    ideas_df = pd.DataFrame(ideas, columns=list(IDEA_COLUMNS)) if ideas else pd.DataFrame(columns=list(IDEA_COLUMNS))
    if not ideas_df.empty:
        ideas_df = ideas_df.sort_values("score", ascending=False, na_position="last").reset_index(drop=True)
    exotics_scan_df = pd.DataFrame(exotic_rows, columns=list(IDEA_COLUMNS)) if exotic_rows else pd.DataFrame(columns=list(IDEA_COLUMNS))
    elapsed_s = round(time.perf_counter() - t0, 2)

    return {
        "ideas_df": ideas_df,
        "vol_screener_df": vol_df,
        "pair_rv_df": pair_rv_df,
        "triangle_rv_df": tri_rv_df,
        "exotics_scan_df": exotics_scan_df,
        "as_of_date": as_of_str,
        "status": single_res.get("status", DataStatus.VALID.value),
        "warnings": list(dict.fromkeys(warnings)),
        "regime_filter": reg,
        "strike_mode": mode,
        "tenor": tenor_u,
        "elapsed_s": elapsed_s,
    }


__all__ = [
    "PLAYBOOK_LABELS",
    "IDEA_COLUMNS",
    "format_pair_direction",
    "build_fx_options_idea_board",
]

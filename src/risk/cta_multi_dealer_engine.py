"""Multi-Dealer CTA Positioning Consensus & Reversal Flag Engine (Pillar 3).

Combines four independent institutional CTA positioning estimators across the full
22-asset universe:
1. UBS Q-Series (Multi-Horizon Random-Walk Normalized EWMA Crossover)
2. Barclays / SocGen-Style Breakout & Multi-MA Trend (Donchian + SMA states + explicit flip triggers)
3. BofA / GS-Style Vol-Adjusted Time-Series Momentum (TSMOM)
4. CFTC COT Speculator Crowding (live MariaDB ``cot_data`` & ``cftc_cot_reports``) +
   optional Pillar 4 ``SidecarStore`` dealer research mentions (strictly Zero-Mock).

Synthesizes a cross-dealer ``Consensus Signal``, ``Model Dispersion``, nearest
opposing flip-trigger distance in ATR units, and a transparent 0-100 ``Reversal
Risk Score`` with deterministic ``Reversal Flag`` buckets.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.data import unified_dao
from src.data.access.types import DataStatus
from src.risk.cta_momentum_engine import (
    CTA_UNIVERSE,
    _duration_for_yield_symbol,
    _is_yield_symbol,
    fetch_cta_prices,
    get_cta_analytics_bundle,
)

logger = logging.getLogger(__name__)

CONSENSUS_COLUMNS: List[str] = [
    "Symbol",
    "Asset Class",
    "Price",
    "UBS Signal",
    "Barclays/Breakout Signal",
    "BofA/TSMOM Signal",
    "COT Z-Score",
    "RAG Dealer Count",
    "Consensus Signal",
    "Model Dispersion",
    "Flip Trigger (Fast)",
    "Flip Trigger (Med)",
    "Dist to Flip (%)",
    "Dist to Flip (ATR)",
    "Vol Delev Risk",
    "Reversal Risk Score",
    "Reversal Flag",
    "Reversal Drivers",
]

# Exact CFTC COT contract mappings with sign aligned to CTA symbol direction
# (e.g. long JPY CME futures = short USDJPY -> sign = -1.0; long UST futures = long bond -> sign = +1.0)
_COT_FX_MAP: Dict[str, tuple[str, float]] = {
    "EURUSD Curncy": ("EUR", 1.0),
    "GBPUSD Curncy": ("GBP", 1.0),
    "AUDUSD Curncy": ("AUD", 1.0),
    "USDJPY Curncy": ("JPY", -1.0),
    "USDCAD Curncy": ("CAD", -1.0),
}

_COT_CFTC_MAP: Dict[str, tuple[str, str, float]] = {
    # (contract_code, preferred_report_type, directional_sign)
    "SPX Index": ("13874A", "TFF", 1.0),
    "NDX Index": ("209742", "TFF", 1.0),
    "USGG2YR Index": ("042601", "TFF", 1.0),
    "USGG10YR Index": ("043602", "TFF", 1.0),
    "USGG30YR Index": ("020601", "TFF", 1.0),
    "CL1 Comdty": ("067651", "DISAGGREGATED", 1.0),
    "GC1 Comdty": ("088691", "DISAGGREGATED", 1.0),
    "SI1 Comdty": ("084691", "DISAGGREGATED", 1.0),
    "HG1 Comdty": ("085692", "DISAGGREGATED", 1.0),
}

_MULTI_DEALER_CACHE: Dict[float, Dict[str, Any]] = {}
_MULTI_DEALER_CACHE_TS: float = 0.0


def _to_directional_price(
    prices: pd.Series,
    *,
    is_yield: bool = False,
    symbol: str = "",
) -> pd.Series:
    """Convert raw price or yield series to directional return-consistent price series.

    For ``is_yield=True`` (Rates), rising yields map to falling synthetic bond prices
    so positive trend signals always represent Long Bond / Lower Yields.
    """
    raw = pd.to_numeric(prices, errors="coerce").dropna().astype(float)
    if raw.empty:
        return raw
    if bool(is_yield) or _is_yield_symbol(symbol):
        dur = _duration_for_yield_symbol(symbol)
        dy = raw.diff().fillna(0.0)
        bond = 100.0 * (1.0 - dur * dy / 100.0).clip(lower=0.5).cumprod()
        return pd.Series(bond.to_numpy(dtype=float), index=raw.index, dtype=float)
    return raw


def _compute_flip_distances(
    spot: float,
    fast_flip: float,
    med_flip: float,
    atr_20: float,
    *,
    trend_sign: float,
    is_yield: bool,
) -> tuple[float, float]:
    """Compute signed % distance and unsigned ATR distance to nearest opposing flip trigger.

    For price series (``is_yield=False``):
    - Long trend (``trend_sign >= 0``): opposing triggers sit BELOW spot (already breached -> 0.0 ATR).
    - Short trend (``trend_sign < 0``): opposing triggers sit ABOVE spot (already breached -> 0.0 ATR).
    For yield series (``is_yield=True``):
    - Long bond (``trend_sign >= 0``): opposing triggers sit ABOVE current yield (yield rise flips short).
    - Short bond (``trend_sign < 0``): opposing triggers sit BELOW current yield (yield fall flips long).
    """
    if not (np.isfinite(spot) and np.isfinite(atr_20) and atr_20 > 1e-12):
        return 0.0, float("nan")

    # Opposing direction in quoted units: +1 means higher quote triggers flip, -1 means lower quote triggers flip
    if is_yield:
        opposing_dir = 1.0 if trend_sign >= 0.0 else -1.0
    else:
        opposing_dir = -1.0 if trend_sign >= 0.0 else 1.0

    best_atr = float("inf")
    best_pct = 0.0
    for trig in (fast_flip, med_flip):
        if not np.isfinite(trig):
            continue
        signed_move = trig - spot
        # Distance along the opposing direction: <= 0 means already breached!
        opp_dist = signed_move * opposing_dir
        atr_dist = max(0.0, opp_dist / atr_20)
        denom = max(abs(spot), 0.1 if is_yield else 1e-8)
        pct_move = (signed_move / denom) * 100.0
        if atr_dist < best_atr:
            best_atr = atr_dist
            best_pct = pct_move

    if not np.isfinite(best_atr):
        return 0.0, float("nan")
    return round(float(best_pct), 2), round(float(best_atr), 2)


def compute_barclays_breakout_signals(
    prices: pd.Series,
    *,
    is_yield: bool = False,
    symbol: str = "",
) -> Dict[str, Any]:
    """Barclays / SocGen-style Donchian channel breakout + multi-MA trend model with explicit flip triggers.

    Returns dict with keys: ``signal``, ``donchian_signal``, ``ma_signal``,
    ``fast_flip``, ``med_flip``, ``atr_20``, ``dist_to_flip_pct``, ``dist_to_flip_atr``, ``spot``.
    """
    raw = pd.to_numeric(prices, errors="coerce").dropna().astype(float)
    empty = {
        "signal": float("nan"),
        "donchian_signal": float("nan"),
        "ma_signal": float("nan"),
        "fast_flip": float("nan"),
        "med_flip": float("nan"),
        "atr_20": float("nan"),
        "dist_to_flip_pct": float("nan"),
        "dist_to_flip_atr": float("nan"),
        "spot": float("nan"),
    }
    if len(raw) < 25:
        return empty

    use_yield = bool(is_yield) or _is_yield_symbol(symbol)
    work = _to_directional_price(raw, is_yield=use_yield, symbol=symbol)
    work_spot = float(work.iloc[-1])
    raw_spot = float(raw.iloc[-1])

    # 1. Multi-horizon Donchian channel breakout normalized to [-1, +1]
    donchian_scores: List[float] = []
    for h in (20, 60, 120, 250):
        if len(work) < max(15, h // 2):
            continue
        win = work.tail(min(len(work), h))
        hi, lo = float(win.max()), float(win.min())
        rng = hi - lo
        if rng > 1e-12:
            pos_h = float(np.clip(2.0 * (work_spot - lo) / rng - 1.0, -1.0, 1.0))
            donchian_scores.append(pos_h)
    donchian_sig = float(np.mean(donchian_scores)) if donchian_scores else 0.0

    # 2. Multi-MA discrete + smooth trend states (20/50/100/200d)
    work_atr = float(work.diff().abs().rolling(20, min_periods=10).mean().iloc[-1])
    work_atr = max(work_atr, abs(work_spot) * 1e-4, 1e-8)
    smas: Dict[int, float] = {}
    for w in (20, 50, 100, 200):
        if len(work) >= max(15, w // 2):
            smas[w] = float(work.tail(min(len(work), w)).mean())

    ma_components: List[float] = []
    for w, ma_val in smas.items():
        diff_z = (work_spot - ma_val) / (work_atr * np.sqrt(float(w) / 4.0))
        disc = 1.0 if work_spot >= ma_val else -1.0
        ma_components.append(0.5 * disc + 0.5 * float(np.tanh(diff_z)))
    if 20 in smas and 100 in smas:
        diff_z = (smas[20] - smas[100]) / (work_atr * 4.0)
        ma_components.append(0.5 * (1.0 if smas[20] >= smas[100] else -1.0) + 0.5 * float(np.tanh(diff_z)))
    if 50 in smas and 200 in smas:
        diff_z = (smas[50] - smas[200]) / (work_atr * 6.0)
        ma_components.append(0.5 * (1.0 if smas[50] >= smas[200] else -1.0) + 0.5 * float(np.tanh(diff_z)))

    ma_sig = float(np.clip(np.mean(ma_components), -1.0, 1.0)) if ma_components else 0.0
    combined_sig = float(np.clip(0.5 * donchian_sig + 0.5 * ma_sig, -1.0, 1.0))

    # 3. Explicit quoted Fast (20d/50d) and Medium (60d/100d) Flip Triggers + ATR(20)
    raw_atr20 = float(raw.diff().abs().rolling(20, min_periods=10).mean().iloc[-1])
    raw_atr20 = max(raw_atr20, abs(raw_spot) * 1e-4, 1e-8)

    w20 = raw.tail(min(len(raw), 20))
    w60 = raw.tail(min(len(raw), 60))
    w100 = raw.tail(min(len(raw), 100))
    fast_mid = 0.5 * (float(w20.max()) + float(w20.min()))
    fast_sma = float(w20.mean())
    fast_flip = 0.5 * (fast_mid + fast_sma)

    med_mid = 0.5 * (float(w60.max()) + float(w60.min()))
    med_sma = float(w100.mean()) if len(raw) >= 60 else float(w60.mean())
    med_flip = 0.5 * (med_mid + med_sma)

    dist_pct, dist_atr = _compute_flip_distances(
        raw_spot,
        fast_flip,
        med_flip,
        raw_atr20,
        trend_sign=combined_sig,
        is_yield=use_yield,
    )

    return {
        "signal": round(combined_sig, 4),
        "donchian_signal": round(donchian_sig, 4),
        "ma_signal": round(ma_sig, 4),
        "fast_flip": round(fast_flip, 4),
        "med_flip": round(med_flip, 4),
        "atr_20": round(raw_atr20, 6),
        "dist_to_flip_pct": dist_pct,
        "dist_to_flip_atr": dist_atr,
        "spot": round(raw_spot, 4),
    }


def compute_bofa_tsmom_signals(
    prices: pd.Series,
    *,
    is_yield: bool = False,
    symbol: str = "",
) -> Dict[str, Any]:
    """BofA / GS-style Moskowitz-Ooi-Pedersen multi-horizon vol-adjusted time-series momentum.

    Returns dict with keys: ``signal``, ``horizons`` (per-horizon bounded scores).
    """
    raw = pd.to_numeric(prices, errors="coerce").dropna().astype(float)
    if len(raw) < 25:
        return {"signal": float("nan"), "horizons": {}}

    use_yield = bool(is_yield) or _is_yield_symbol(symbol)
    work = _to_directional_price(raw, is_yield=use_yield, symbol=symbol)
    rets = work.pct_change(fill_method=None).dropna()
    if len(rets) < 15:
        return {"signal": float("nan"), "horizons": {}}

    daily_vol = float(rets.tail(min(len(rets), 63)).std(ddof=1))
    vol_floor_d = 0.04 / np.sqrt(252.0)
    eff_dvol = max(daily_vol if np.isfinite(daily_vol) else vol_floor_d, vol_floor_d)

    horizon_scores: Dict[str, float] = {}
    last_p = float(work.iloc[-1])
    for h in (21, 63, 126, 252):
        if len(work) <= h:
            continue
        p0 = float(work.iloc[-1 - h])
        if p0 <= 1e-12:
            continue
        ret_h = (last_p / p0) - 1.0
        z_h = ret_h / (eff_dvol * np.sqrt(float(h)))
        horizon_scores[f"{h}d"] = round(float(np.tanh(z_h / 1.5)), 4)

    if not horizon_scores:
        return {"signal": float("nan"), "horizons": {}}
    combined = float(np.clip(np.mean(list(horizon_scores.values())), -1.0, 1.0))
    return {"signal": round(combined, 4), "horizons": horizon_scores}


def load_cot_crowding_map(
    symbols: Sequence[str],
    *,
    data_access: Any = unified_dao,
) -> Dict[str, Optional[Dict[str, Any]]]:
    """Load live trailing-3Y CFTC COT net-speculator Z-scores & percentiles from MariaDB.

    Strictly Zero-Mock: returns ``None`` for unmapped symbols or when COT tables are unavailable.
    """
    out: Dict[str, Optional[Dict[str, Any]]] = {str(s): None for s in symbols}
    if data_access is None or not hasattr(data_access, "canonical_connection"):
        return out

    fx_needed = {s: _COT_FX_MAP[s] for s in symbols if s in _COT_FX_MAP}
    cftc_needed = {s: _COT_CFTC_MAP[s] for s in symbols if s in _COT_CFTC_MAP}

    try:
        with data_access.canonical_connection() as conn:
            # 1. FX COT from cot_data
            if fx_needed:
                ccys = sorted({v[0] for v in fx_needed.values()})
                ph = ", ".join(f":c_{i}" for i in range(len(ccys)))
                params = {f"c_{i}": c for i, c in enumerate(ccys)}
                sql = (
                    f"SELECT ccy, report_date, net_pct_oi, zscore_3y FROM cot_data "
                    f"WHERE ccy IN ({ph}) ORDER BY ccy, report_date ASC"
                )
                rows = conn.execute(text(sql), params).fetchall()
                by_ccy: Dict[str, List[tuple[Any, float, Any]]] = {}
                for ccy, rdt, npct, z3 in rows:
                    if npct is not None:
                        by_ccy.setdefault(str(ccy), []).append((rdt, float(npct), z3))

                for sym, (ccy, sign) in fx_needed.items():
                    pts = by_ccy.get(ccy, [])
                    if len(pts) < 20:
                        continue
                    # Deduplicate weekly/daily repeats to trailing ~3Y (780d / 156w)
                    s_vals = pd.Series(
                        [p[1] for p in pts],
                        index=pd.to_datetime([p[0] for p in pts]),
                        dtype=float,
                    ).resample("W-TUE").last().dropna().tail(156)
                    if len(s_vals) < 12:
                        continue
                    sd = float(s_vals.std(ddof=1))
                    latest_v = float(s_vals.iloc[-1])
                    z_raw = (latest_v - float(s_vals.mean())) / sd if sd > 1e-12 else 0.0
                    z_dir = float(np.clip(sign * z_raw, -4.0, 4.0))
                    pct_rank = float((s_vals <= latest_v).mean() * 100.0) if sign > 0 else float((s_vals >= latest_v).mean() * 100.0)
                    out[sym] = {
                        "z_score": round(z_dir, 2),
                        "percentile": round(pct_rank, 1),
                        "net_pct_oi": round(sign * latest_v, 2),
                        "report_date": str(s_vals.index[-1])[:10],
                        "source": f"cot_data:{ccy}",
                    }

            # 2. Equities, Rates, Commodities COT from cftc_cot_reports
            if cftc_needed:
                codes = sorted({v[0] for v in cftc_needed.values()})
                ph = ", ".join(f":k_{i}" for i in range(len(codes)))
                params = {f"k_{i}": c for i, c in enumerate(codes)}
                sql = (
                    "SELECT contract_code, report_type, report_date, open_interest, "
                    "noncomm_net, lev_money_net, managed_money_net "
                    f"FROM cftc_cot_reports WHERE contract_code IN ({ph}) "
                    "ORDER BY contract_code, report_date ASC"
                )
                rows = conn.execute(text(sql), params).fetchall()
                grouped: Dict[tuple[str, str], List[tuple[Any, float]]] = {}
                for code, rtype, rdt, oi, nc, lm, mm in rows:
                    if oi is None or float(oi) <= 0.0:
                        continue
                    net_val = mm if rtype == "DISAGGREGATED" else (lm if rtype == "TFF" else nc)
                    if net_val is None:
                        net_val = nc
                    if net_val is None:
                        continue
                    grouped.setdefault((str(code), str(rtype)), []).append((rdt, (float(net_val) / float(oi)) * 100.0))

                for sym, (code, pref_rt, sign) in cftc_needed.items():
                    pts = grouped.get((code, pref_rt)) or grouped.get((code, "LEGACY")) or []
                    if len(pts) < 20:
                        continue
                    s_vals = pd.Series(
                        [p[1] for p in pts],
                        index=pd.to_datetime([p[0] for p in pts]),
                        dtype=float,
                    )
                    s_vals = s_vals[~s_vals.index.duplicated(keep="last")].sort_index().tail(156)
                    if len(s_vals) < 12:
                        continue
                    sd = float(s_vals.std(ddof=1))
                    latest_v = float(s_vals.iloc[-1])
                    z_raw = (latest_v - float(s_vals.mean())) / sd if sd > 1e-12 else 0.0
                    z_dir = float(np.clip(sign * z_raw, -4.0, 4.0))
                    pct_rank = float((s_vals <= latest_v).mean() * 100.0) if sign > 0 else float((s_vals >= latest_v).mean() * 100.0)
                    out[sym] = {
                        "z_score": round(z_dir, 2),
                        "percentile": round(pct_rank, 1),
                        "net_pct_oi": round(sign * latest_v, 2),
                        "report_date": str(s_vals.index[-1])[:10],
                        "source": f"cftc:{code}:{pref_rt}",
                    }
    except Exception as exc:
        logger.debug("Optional CFTC COT crowding load skipped: %s", exc)
    return out


def load_rag_dealer_cta_overrides(
    processed_root: Optional[Path] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Load real extracted dealer CTA mentions from Pillar 4 SidecarStore (Zero-Mock: {} when empty)."""
    root = processed_root or Path("data/processed")
    if not root.exists():
        return {}

    mentions_by_sym: Dict[str, List[Dict[str, Any]]] = {}
    try:
        from src.rag.synthesis.sidecar_store import SidecarStore

        store = SidecarStore(processed_root=root)
        docs = store.list_documents()
    except Exception:
        return {}

    for doc_meta in docs:
        sc_path = doc_meta.get("sidecar_path")
        if not sc_path:
            continue
        try:
            with open(sc_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception:
            continue

        ext = payload.get("extraction", {}) if isinstance(payload, dict) else {}
        mentions = payload.get("dealer_cta_mentions") or (ext.get("dealer_cta_mentions") if isinstance(ext, dict) else None)
        if not isinstance(mentions, list):
            continue
        dealer_name = str(doc_meta.get("source") or "Dealer Research")
        pub_date = str(doc_meta.get("publication_date") or "")
        for item in mentions:
            if not isinstance(item, dict):
                continue
            sym = str(item.get("symbol") or "").strip()
            if not sym:
                continue
            mentions_by_sym.setdefault(sym, []).append({
                "dealer": str(item.get("dealer") or dealer_name),
                "signal": item.get("signal"),
                "stance": str(item.get("stance") or ""),
                "flip_level": item.get("flip_level"),
                "publication_date": pub_date,
                "doc_name": str(doc_meta.get("doc_name") or ""),
            })
    return mentions_by_sym


def score_reversal_risk(
    *,
    consensus_sig: float,
    dist_to_flip_atr: float,
    model_dispersion: float,
    flow_vol: float,
    realized_vol: float,
    exp_vol_t2w: float,
    cot_z: Optional[float] = None,
) -> tuple[float, str, str, str]:
    """Compute transparent 0-100 Reversal Risk Score, Flag, Vol Delev Risk level, and Drivers."""
    abs_c = abs(float(consensus_sig)) if np.isfinite(consensus_sig) else 0.0
    sign_c = 1.0 if consensus_sig >= 0.0 else -1.0
    drivers: List[str] = []

    # 1. Crowded Consensus Extremity (0-30 pts)
    crowd_pts = 30.0 * float(np.clip((abs_c - 0.25) / 0.55, 0.0, 1.0))
    if abs_c >= 0.65:
        side_lbl = "Long" if sign_c > 0 else "Short"
        drivers.append(f"Crowded {side_lbl} ({consensus_sig:+.2f})")

    # 2. Proximity to Nearest Opposing Flip Trigger (0-30 pts; requires active trend |c| >= 0.20)
    if np.isfinite(dist_to_flip_atr) and abs_c >= 0.20:
        prox_pts = 30.0 * float(np.clip((2.5 - dist_to_flip_atr) / 2.0, 0.0, 1.0))
        if dist_to_flip_atr <= 1.25:
            drivers.append(f"Near Flip ({dist_to_flip_atr:.2f} ATR)")
    else:
        prox_pts = 0.0

    # 3. Cross-Dealer Model Dispersion / Fast-vs-Slow Divergence (0-20 pts)
    disp = float(model_dispersion) if np.isfinite(model_dispersion) else 0.0
    disp_pts = 20.0 * float(np.clip(disp / 0.40, 0.0, 1.0))
    if disp >= 0.22:
        drivers.append(f"Model Divergence ({disp:.2f})")

    # 4. Vol-Spike Forced De-Leveraging (0-15 pts)
    opp_vol_flow = (-sign_c * float(flow_vol)) if np.isfinite(flow_vol) else 0.0
    vol_ratio = (
        float(exp_vol_t2w) / max(float(realized_vol), 0.01)
        if (np.isfinite(exp_vol_t2w) and np.isfinite(realized_vol))
        else 1.0
    )
    vol_flow_comp = float(np.clip(opp_vol_flow / 0.12, 0.0, 1.0))
    vol_exp_comp = float(np.clip((vol_ratio - 1.02) / 0.22, 0.0, 1.0))
    vol_pts = 15.0 * (0.60 * vol_flow_comp + 0.40 * vol_exp_comp) if abs_c >= 0.15 else 0.0
    if vol_pts >= 8.0:
        vol_delev_risk = "HIGH"
        drivers.append(f"Vol De-lev ({flow_vol:+.2f})")
    elif vol_pts >= 3.5:
        vol_delev_risk = "MODERATE"
    else:
        vol_delev_risk = "LOW"

    # 5. Live CFTC COT Crowding Confirmation (0-15 pts)
    cot_pts = 0.0
    if cot_z is not None and np.isfinite(cot_z):
        aligned_cot = float(cot_z) * sign_c
        if aligned_cot >= 1.0 and abs_c >= 0.20:
            cot_pts = 15.0 * float(np.clip((aligned_cot - 1.0) / 1.25, 0.0, 1.0))
            if aligned_cot >= 1.5:
                drivers.append(f"COT Extreme ({cot_z:+.1f}σ)")

    total_score = round(float(np.clip(crowd_pts + prox_pts + disp_pts + vol_pts + cot_pts, 0.0, 100.0)), 1)
    if total_score >= 70.0:
        flag = "HIGH REVERSAL RISK"
    elif total_score >= 50.0:
        flag = "ELEVATED"
    elif total_score >= 30.0:
        flag = "WATCH"
    else:
        flag = "LOW"

    driver_str = "; ".join(drivers) if drivers else "Trend intact / low crowding"
    return total_score, flag, vol_delev_risk, driver_str


def get_multi_dealer_cta_consensus(
    target_vol: float = 0.15,
    force_refresh: bool = False,
    *,
    data_access: Any = unified_dao,
    processed_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Compute Multi-Dealer CTA Positioning Consensus & Reversal Flags across all 22 assets."""
    global _MULTI_DEALER_CACHE, _MULTI_DEALER_CACHE_TS
    now = time.time()
    cache_key = round(float(target_vol or 0.15), 4)
    if (
        not force_refresh
        and data_access is unified_dao
        and processed_root is None
        and cache_key in _MULTI_DEALER_CACHE
        and (now - _MULTI_DEALER_CACHE_TS) < 600.0
    ):
        cached = _MULTI_DEALER_CACHE[cache_key]
        out_c = dict(cached)
        out_c["consensus_df"] = cached["consensus_df"].copy()
        return out_c

    bundle = get_cta_analytics_bundle(target_vol=target_vol, force_refresh=force_refresh)
    pos_df = bundle.get("positioning", pd.DataFrame())
    if pos_df is None or pos_df.empty:
        return {
            "consensus_df": pd.DataFrame(columns=CONSENSUS_COLUMNS),
            "n_high_risk": 0,
            "n_elevated": 0,
            "tightest_flip_symbol": None,
            "tightest_flip_atr": None,
            "highest_dispersion_symbol": None,
            "highest_dispersion_val": None,
            "cot_mapped_count": 0,
            "rag_dealer_reports_count": 0,
            "as_of": "",
            "data_status": DataStatus.UNAVAILABLE,
        }

    all_symbols = pos_df["Symbol"].tolist()
    price_df = fetch_cta_prices(all_symbols, lookback_days=450)
    cot_map = load_cot_crowding_map(all_symbols, data_access=data_access)
    rag_map = load_rag_dealer_cta_overrides(processed_root=processed_root)

    rows: List[Dict[str, Any]] = []
    for _, p_row in pos_df.iterrows():
        sym = str(p_row["Symbol"])
        ac = str(p_row["Asset Class"])
        ubs_sig = float(p_row["Signal(t)"]) if pd.notna(p_row["Signal(t)"]) else 0.0
        spot = float(p_row["Price"]) if pd.notna(p_row["Price"]) else float("nan")
        rv = float(p_row["Realized Vol"]) if pd.notna(p_row["Realized Vol"]) else float("nan")
        exp_v = float(p_row["Exp Vol(t+2w)"]) if pd.notna(p_row["Exp Vol(t+2w)"]) else float("nan")
        flow_vol = float(p_row["Flow: Vol Chg"]) if pd.notna(p_row["Flow: Vol Chg"]) else 0.0

        sym_px_df = price_df[price_df["symbol"] == sym].sort_values("trade_date") if not price_df.empty else pd.DataFrame()
        px_s = sym_px_df["close_price"] if not sym_px_df.empty else pd.Series(dtype=float)
        is_yld = _is_yield_symbol(sym)

        b_res = compute_barclays_breakout_signals(px_s, is_yield=is_yld, symbol=sym)
        bofa_res = compute_bofa_tsmom_signals(px_s, is_yield=is_yld, symbol=sym)

        barclays_sig = b_res["signal"]
        bofa_sig = bofa_res["signal"]
        cot_info = cot_map.get(sym)
        cot_z = float(cot_info["z_score"]) if (cot_info and cot_info.get("z_score") is not None) else None

        rag_mentions = rag_map.get(sym, [])
        rag_cnt = len(rag_mentions)
        rag_sigs = [float(m["signal"]) for m in rag_mentions if m.get("signal") is not None and np.isfinite(float(m["signal"]))]

        active_sigs = [s for s in (ubs_sig, barclays_sig, bofa_sig) if np.isfinite(s)]
        if rag_sigs:
            rag_avg = float(np.clip(np.mean(rag_sigs), -1.0, 1.0))
            consensus = float(np.clip(0.85 * np.mean(active_sigs) + 0.15 * rag_avg, -1.0, 1.0))
            disp_pool = active_sigs + [rag_avg]
        else:
            consensus = float(np.clip(np.mean(active_sigs), -1.0, 1.0)) if active_sigs else 0.0
            disp_pool = active_sigs
        dispersion = float(np.std(disp_pool, ddof=0)) if len(disp_pool) >= 2 else 0.0

        # Evaluate opposing flip distance against the consensus trend direction
        dist_pct, dist_atr = _compute_flip_distances(
            b_res["spot"] if np.isfinite(b_res["spot"]) else spot,
            b_res["fast_flip"],
            b_res["med_flip"],
            b_res["atr_20"],
            trend_sign=consensus,
            is_yield=is_yld,
        )

        risk_score, flag, vol_delev_risk, drivers = score_reversal_risk(
            consensus_sig=consensus,
            dist_to_flip_atr=dist_atr,
            model_dispersion=dispersion,
            flow_vol=flow_vol,
            realized_vol=rv,
            exp_vol_t2w=exp_v,
            cot_z=cot_z,
        )

        rows.append({
            "Symbol": sym,
            "Asset Class": ac,
            "Price": round(spot, 4) if np.isfinite(spot) else None,
            "UBS Signal": round(ubs_sig, 4),
            "Barclays/Breakout Signal": round(barclays_sig, 4) if np.isfinite(barclays_sig) else None,
            "BofA/TSMOM Signal": round(bofa_sig, 4) if np.isfinite(bofa_sig) else None,
            "COT Z-Score": cot_z,
            "RAG Dealer Count": int(rag_cnt),
            "Consensus Signal": round(consensus, 4),
            "Model Dispersion": round(dispersion, 4),
            "Flip Trigger (Fast)": b_res["fast_flip"] if np.isfinite(b_res["fast_flip"]) else None,
            "Flip Trigger (Med)": b_res["med_flip"] if np.isfinite(b_res["med_flip"]) else None,
            "Dist to Flip (%)": dist_pct if np.isfinite(dist_pct) else None,
            "Dist to Flip (ATR)": dist_atr if np.isfinite(dist_atr) else None,
            "Vol Delev Risk": vol_delev_risk,
            "Reversal Risk Score": risk_score,
            "Reversal Flag": flag,
            "Reversal Drivers": drivers,
        })

    cons_df = pd.DataFrame(rows, columns=CONSENSUS_COLUMNS)
    cons_df = cons_df.sort_values(["Reversal Risk Score", "Model Dispersion"], ascending=[False, False]).reset_index(drop=True)

    n_high = int((cons_df["Reversal Flag"] == "HIGH REVERSAL RISK").sum())
    n_elev = int((cons_df["Reversal Flag"] == "ELEVATED").sum())

    valid_atr = cons_df.dropna(subset=["Dist to Flip (ATR)"])
    if not valid_atr.empty:
        t_row = valid_atr.loc[valid_atr["Dist to Flip (ATR)"].idxmin()]
        tight_sym, tight_atr = str(t_row["Symbol"]), float(t_row["Dist to Flip (ATR)"])
    else:
        tight_sym, tight_atr = None, None

    if not cons_df.empty:
        d_row = cons_df.loc[cons_df["Model Dispersion"].idxmax()]
        disp_sym, disp_val = str(d_row["Symbol"]), float(d_row["Model Dispersion"])
    else:
        disp_sym, disp_val = None, None

    cot_cnt = int(cons_df["COT Z-Score"].notna().sum())
    rag_total = int(sum(len(v) for v in rag_map.values()))
    as_of = str(pos_df["As-Of"].max()) if "As-Of" in pos_df.columns and not pos_df.empty else ""

    result = {
        "consensus_df": cons_df,
        "n_high_risk": n_high,
        "n_elevated": n_elev,
        "tightest_flip_symbol": tight_sym,
        "tightest_flip_atr": tight_atr,
        "highest_dispersion_symbol": disp_sym,
        "highest_dispersion_val": disp_val,
        "cot_mapped_count": cot_cnt,
        "rag_dealer_reports_count": rag_total,
        "as_of": as_of,
        "data_status": DataStatus.VALID,
    }
    if data_access is unified_dao and processed_root is None:
        _MULTI_DEALER_CACHE[cache_key] = {**result, "consensus_df": cons_df.copy()}
        _MULTI_DEALER_CACHE_TS = now
    return result


__all__ = [
    "CONSENSUS_COLUMNS",
    "compute_barclays_breakout_signals",
    "compute_bofa_tsmom_signals",
    "get_multi_dealer_cta_consensus",
    "load_cot_crowding_map",
    "load_rag_dealer_cta_overrides",
    "score_reversal_risk",
]

"""
Generic Currency Basket Manager & Forward Pricing Resolver.
Handles persistence of user-defined baskets and resolves spot and forward
outright prices (1W, 1M, 3M, 6M, 12M) directly from Unified DAO.
"""

from __future__ import annotations
import os
import json
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple
import pandas as pd
import numpy as np

from src.data import unified_dao
from src.data.access import AccessPolicy
from src.pricing.bfix_engine import BASKET_WEIGHTS
from src.pricing.fx_forward_pricer import FXForwardPricer
from src.analytics.engines.currency_basket_engine import (
    SGD_NEER_WEIGHTS,
    THB_NEER_WEIGHTS,
    TWD_NEER_WEIGHTS,
    BASE_CCY,
)

# Canonical Bloomberg forward swap-points ticker prefixes in daily_prices
# Values are quoted in true market pips (divided by FXForwardPricer.pip_scale(pair))
BLOOMBERG_FWD_PTS_PREFIX: Dict[str, str] = {
    "EUR": "EUR", "GBP": "GBP", "AUD": "AUD", "NZD": "NZD",
    "CAD": "CAD", "CHF": "CHF", "JPY": "JPY", "SGD": "SGD",
    "CNH": "CNH", "CNY": "CNH", "NOK": "NOK", "SEK": "SEK",
    "HKD": "HKD", "KRW": "KWN", "MYR": "MRN", "INR": "IRN",
    "IDR": "IHN", "PHP": "PPN", "TWD": "NTN",
}
FWD_TENORS: Tuple[str, ...] = ("1W", "1M", "3M", "6M", "12M")

DEFAULT_STORAGE_PATH = Path("config/data/custom_baskets.json")

DEFAULT_BENCHMARK_BASKETS = {
    "CFETS": {
        "name": "🇨🇳 CFETS RMB Index (2026 Bloomberg CIX)",
        "anchor_ccy": "CNY",
        "base_value": 100.0,
        "weights": dict(BASKET_WEIGHTS),
    },
    "SGD": {
        "name": "🇸🇬 Singapore Dollar (S$NEER)",
        "anchor_ccy": "SGD",
        "base_value": 100.0,
        "weights": dict(SGD_NEER_WEIGHTS),
    },
    "THB": {
        "name": "🇹🇭 Thai Baht (BOT NEER)",
        "anchor_ccy": "THB",
        "base_value": 100.0,
        "weights": dict(THB_NEER_WEIGHTS),
    },
    "TWD": {
        "name": "🇹🇼 Taiwan Dollar (CBC NEER)",
        "anchor_ccy": "TWD",
        "base_value": 100.0,
        "weights": dict(TWD_NEER_WEIGHTS),
    },
}


def load_custom_baskets(filepath: Optional[Path] = None) -> Dict[str, Any]:
    """Load user-defined and benchmark baskets from storage."""
    target_path = Path(filepath or DEFAULT_STORAGE_PATH)
    if not target_path.exists():
        # Initialize with benchmark defaults
        save_custom_baskets(DEFAULT_BENCHMARK_BASKETS, filepath=target_path)
        return dict(DEFAULT_BENCHMARK_BASKETS)

    try:
        with open(target_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Ensure benchmark baskets always exist
        for k, v in DEFAULT_BENCHMARK_BASKETS.items():
            if k not in data:
                data[k] = v
        return data
    except Exception:
        return dict(DEFAULT_BENCHMARK_BASKETS)


def save_custom_baskets(baskets: Dict[str, Any], filepath: Optional[Path] = None) -> bool:
    """Save baskets dictionary to JSON file."""
    target_path = Path(filepath or DEFAULT_STORAGE_PATH)
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            json.dump(baskets, f, indent=2, ensure_ascii=False)
        return True
    except Exception:
        return False


def create_custom_basket(
    basket_id: str,
    name: str,
    anchor_ccy: str = "USD",
    weights: Optional[Dict[str, float]] = None,
    base_value: float = 100.0,
    filepath: Optional[Path] = None,
) -> bool:
    """Create or update a custom basket."""
    baskets = load_custom_baskets(filepath=filepath)
    clean_id = basket_id.strip().replace(" ", "_").upper()
    baskets[clean_id] = {
        "name": name.strip(),
        "anchor_ccy": anchor_ccy.strip().upper(),
        "base_value": float(base_value),
        "weights": weights or {},
    }
    return save_custom_baskets(baskets, filepath=filepath)


def delete_custom_basket(basket_id: str, filepath: Optional[Path] = None) -> bool:
    """Delete a basket by id (benchmarks cannot be permanently removed)."""
    baskets = load_custom_baskets(filepath=filepath)
    if basket_id in baskets:
        del baskets[basket_id]
        return save_custom_baskets(baskets, filepath=filepath)
    return False


def _fetch_daily_prices_fwd_points(currencies: List[str]) -> Dict[str, Dict[str, float]]:
    """
    Fetch latest live Bloomberg swap points (in market pips) from daily_prices
    via UnifiedDAO for currencies that have canonical swap-points tickers.
    """
    from datetime import date, timedelta

    sym_map: Dict[str, Tuple[str, str]] = {}
    for ccy in currencies:
        c = ccy.strip().upper()
        prefix = BLOOMBERG_FWD_PTS_PREFIX.get(c)
        if not prefix:
            continue
        for tenor in FWD_TENORS:
            sym_map[f"{prefix}{tenor} Curncy"] = (c, tenor)

    if not sym_map:
        return {}

    out: Dict[str, Dict[str, float]] = {}
    try:
        res = unified_dao.market.history(
            symbols=tuple(sym_map.keys()),
            start=date.today() - timedelta(days=200),
            end=date.today(),
            fields=("close_price",),
            policy=AccessPolicy.ANALYSIS,
        )
        df = getattr(res, "data", None)
        if df is None or df.empty:
            return out
        for sym, (ccy, tenor) in sym_map.items():
            if sym not in df.columns:
                continue
            series = pd.to_numeric(df[sym], errors="coerce").dropna()
            if not series.empty:
                out.setdefault(ccy, {})[tenor] = float(series.iloc[-1])
    except Exception:
        pass
    return out


def _fetch_fx_forwards_table() -> Dict[str, Dict[str, Dict[str, float]]]:
    """Fetch latest quote-date snapshot from fx_forwards table."""
    fwd_records: Dict[str, Dict[str, Dict[str, float]]] = {}
    try:
        comp = unified_dao._get_components()
        engine = comp.query._canonical_store.engine
        from sqlalchemy import text
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT pair, tenor, outright, fwd_points
                FROM fx_forwards
                WHERE quote_date = (SELECT MAX(quote_date) FROM fx_forwards)
            """)).fetchall()
            for r in rows:
                p, t, out_v, pts_v = r[0], r[1], float(r[2]), float(r[3])
                fwd_records.setdefault(p, {})[t] = {"outright": out_v, "points": pts_v}
    except Exception:
        pass
    return fwd_records


def _resolve_currency_forwards(
    ccy: str,
    pair: str,
    spot_val: Optional[float],
    dp_pts: Dict[str, float],
    pair_fwds: Dict[str, Dict[str, float]],
) -> Dict[str, Any]:
    """
    Compute currency-consistent forward outrights and 6M points (in true market pips)
    applying FXForwardPricer.pip_scale(pair).
    """
    pip_scale = FXForwardPricer.pip_scale(pair)
    pip_val = FXForwardPricer.pip_value(pair)

    if ccy == "USD":
        return {
            "pair": "USDUSD", "spot": 1.0, "1W": 1.0, "1M": 1.0,
            "3M": 1.0, "6M": 1.0, "12M": 1.0,
            "pip_value": pip_val, "pip_scale": pip_scale, "fwd_pts_6m": 0.0,
        }

    outrights: Dict[str, Optional[float]] = {t: None for t in FWD_TENORS}
    pts_6m_pips: Optional[float] = None

    if dp_pts and spot_val is not None and spot_val > 0:
        # Priority 1: Live Bloomberg swap points from daily_prices (already in market pips)
        for t in FWD_TENORS:
            if t in dp_pts:
                outrights[t] = FXForwardPricer.points_to_outright(spot_val, dp_pts[t], pair)
        if "6M" in dp_pts:
            pts_6m_pips = dp_pts["6M"]
    elif pair_fwds and spot_val is not None and spot_val > 0:
        # Priority 2: Re-anchor fx_forwards table to live spot via scale-invariant forward factor
        for t in FWD_TENORS:
            rec = pair_fwds.get(t)
            if not rec:
                continue
            ref_out, ref_pts = rec["outright"], rec["points"]
            implied_spot = ref_out - ref_pts
            if implied_spot > 0:
                outrights[t] = spot_val * (ref_out / implied_spot)
        if outrights["6M"] is not None:
            pts_6m_pips = FXForwardPricer.outright_to_points(spot_val, outrights["6M"], pair)

    return {
        "pair": pair,
        "spot": round(spot_val, 4) if spot_val is not None else None,
        "1W": round(outrights["1W"], 4) if outrights["1W"] is not None else None,
        "1M": round(outrights["1M"], 4) if outrights["1M"] is not None else None,
        "3M": round(outrights["3M"], 4) if outrights["3M"] is not None else None,
        "6M": round(outrights["6M"], 4) if outrights["6M"] is not None else None,
        "12M": round(outrights["12M"], 4) if outrights["12M"] is not None else None,
        "pip_value": pip_val,
        "pip_scale": pip_scale,
        "fwd_pts_6m": round(pts_6m_pips, 2) if pts_6m_pips is not None else None,
    }


def lookup_constituent_forward_prices(
    currencies: List[str],
    anchor: str = "USD",
) -> Dict[str, Dict[str, Any]]:
    """
    Look up current spot and forward outright prices (1W, 1M, 3M, 6M, 12M)
    with currency-specific pip scaling from Unified DAO (daily_prices + fx_forwards).
    """
    results: Dict[str, Dict[str, Any]] = {}
    if not currencies:
        return results

    clean_ccys = [c.strip().upper() for c in currencies if c and c.strip()]
    dp_fwd_pts = _fetch_daily_prices_fwd_points(clean_ccys)
    fwd_records = _fetch_fx_forwards_table()

    from src.analytics.engines.currency_basket_engine import CurrencyBasketEngine
    spot_df = pd.DataFrame()
    try:
        spot_df = CurrencyBasketEngine.fetch_spot_rates(lookback_days=10, extra_currencies=clean_ccys)
    except Exception:
        pass

    for ccy_clean in clean_ccys:
        pair = f"{ccy_clean}USD" if ccy_clean in BASE_CCY else f"USD{ccy_clean}"
        if ccy_clean in ("CNY", "CNH"):
            pair = "USDCNH"

        spot_val = None
        if not spot_df.empty and ccy_clean in spot_df.columns:
            series = spot_df[ccy_clean].dropna()
            if not series.empty:
                usd_per_ccy = float(series.iloc[-1])
                spot_val = usd_per_ccy if ccy_clean in BASE_CCY else (1.0 / usd_per_ccy if usd_per_ccy > 0 else None)

        results[ccy_clean] = _resolve_currency_forwards(
            ccy=ccy_clean,
            pair=pair,
            spot_val=spot_val,
            dp_pts=dp_fwd_pts.get(ccy_clean, {}),
            pair_fwds=fwd_records.get(pair, {}),
        )

    return results


def compute_generic_basket_carry(
    weights: Dict[str, float],
    anchor: str = "USD",
) -> Dict[str, float]:
    """
    Compute aggregate implied carry (% p.a.) across tenors 1W, 1M, 3M, 6M, 12M
    using the canonical re-anchored constituent forward prices.
    """
    tenor_days = {"1W": 7, "1M": 30, "3M": 91, "6M": 182, "12M": 365}
    carry_summary = {t: 0.0 for t in FWD_TENORS}
    if not weights:
        return carry_summary

    pricing = lookup_constituent_forward_prices(list(weights.keys()), anchor=anchor)
    avail_peers = [
        c for c in weights
        if c != anchor and c in pricing and pricing[c].get("spot")
    ]
    if not avail_peers:
        return carry_summary

    w_series = pd.Series({c: float(weights[c]) for c in avail_peers})
    total_w = float(w_series.sum())
    if total_w <= 0:
        return carry_summary
    w_norm = w_series / total_w

    for t in FWD_TENORS:
        days = tenor_days[t]
        weighted_drifts = []
        used_w = 0.0
        for ccy in w_norm.index:
            info = pricing[ccy]
            spot_q = info.get("spot")
            fwd_q = info.get(t)
            if not spot_q or not fwd_q or spot_q <= 0 or fwd_q <= 0:
                continue
            spot_usd = float(spot_q) if ccy in BASE_CCY else (1.0 / float(spot_q))
            fwd_usd = float(fwd_q) if ccy in BASE_CCY else (1.0 / float(fwd_q))
            weighted_drifts.append(np.log(fwd_usd / spot_usd) * float(w_norm[ccy]))
            used_w += float(w_norm[ccy])

        if weighted_drifts and used_w > 0:
            agg_drift = sum(weighted_drifts) / used_w
            carry_pa = (np.exp(agg_drift) - 1.0) * (360.0 / days) * 100.0
            carry_summary[t] = round(float(carry_pa), 2)

    return carry_summary

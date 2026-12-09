"""
Live Intraday Bloomberg bdp/bdbars CIP & Front-OIS Pass-Through Updater.

Exits immediately in OFFLINE mode whenever Bloomberg port 8194 is closed so
offline tests, backtests, and headless environments never block.
"""

from __future__ import annotations

import datetime
import logging
import math
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from src.core.api_bloomberg import (
    bdbars as bbg_bdbars,
    bdp as bbg_bdp,
    healthcheck as bbg_healthcheck,
)
from src.pricing.rates.fixing_predictor.stage1_anchor import compute_cip_implied_rate
from src.pricing.rates.fixing_predictor.types import (
    BENCHMARK_SPECS,
    BenchmarkId,
    IntradayUpdateResult,
)

logger = logging.getLogger(__name__)

_SGT_TZ = ZoneInfo("Asia/Singapore")

INTRADAY_TICKER_MAP: Dict[BenchmarkId, Dict[str, Any]] = {
    BenchmarkId.HIBOR_ON: {
        "spot": "USDHKD Curncy",
        "fwd": "HKDON Curncy",
        "ois": "HDSO1Z Curncy",
        "ois_tenor": "1W",
        "tenor_days": 1,
    },
    BenchmarkId.HIBOR_1M: {
        "spot": "USDHKD Curncy",
        "fwd": "HKD1M Curncy",
        "ois": "HDSOAA Curncy",
        "ois_tenor": "1M",
        "tenor_days": 30,
    },
    BenchmarkId.SORA_ON: {
        "spot": "USDSGD Curncy",
        "fwd": "SGDON Curncy",
        "ois": "SDSOAA Curncy",
        "ois_tenor": "1M",
        "tenor_days": 1,
    },
    BenchmarkId.THOR_ON: {
        "spot": "USDTHB Curncy",
        "fwd": "THBON Curncy",
        "ois": "THBOS1Z Curncy",
        "ois_tenor": "1W",
        "tenor_days": 1,
    },
}


def _to_naive_sgt(dt_val: datetime.datetime) -> datetime.datetime:
    """Normalize datetime/Timestamp to naive Asia/Singapore wall clock for api_bloomberg.bdbars."""
    py_dt = dt_val.to_pydatetime() if isinstance(dt_val, pd.Timestamp) else dt_val
    if py_dt.tzinfo is not None:
        return py_dt.astimezone(_SGT_TZ).replace(tzinfo=None)
    return py_dt


def _finite_float(val: Any) -> Optional[float]:
    """Coerce scalar to finite float, returning None if missing or non-finite."""
    if val is None or pd.isna(val):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _lookup_prior(prior_row: Mapping[str, Any], keys: Sequence[str]) -> Optional[float]:
    """Return first finite float found in ``prior_row`` across candidate keys."""
    for key in keys:
        if key in prior_row:
            val = _finite_float(prior_row[key])
            if val is not None:
                return val
    return None


def _resolve_prior_ois(benchmark_id: BenchmarkId, prior_row: Mapping[str, Any]) -> Optional[float]:
    """Resolve strictly tenor-matched lagged front-OIS reference level (never cross-tenor)."""
    ois_tenor = str(INTRADAY_TICKER_MAP[benchmark_id]["ois_tenor"]).upper()
    if ois_tenor == "1M":
        direct = _lookup_prior(prior_row, ("ois_1m_pit", "ois_1m"))
        if direct is not None:
            return direct
        prior_fix = _lookup_prior(prior_row, ("prior_fixing",))
        slope = _lookup_prior(prior_row, ("curve_slope_1m_on",))
        if prior_fix is not None and slope is not None:
            return prior_fix + slope
        return None
    if ois_tenor == "1W":
        return _lookup_prior(prior_row, ("ois_1w_pit", "ois_1w"))
    return None


def _resolve_prior_cip(
    benchmark_id: BenchmarkId, prior_row: Mapping[str, Any], tenor_days: int
) -> Optional[float]:
    """Resolve prior CIP implied rate directly or from lagged spot/fwd/SOFR."""
    direct = _lookup_prior(prior_row, ("cip_implied_pit", "cip_implied"))
    if direct is not None:
        return direct
    spot = _lookup_prior(prior_row, ("spot_fx_pit", "spot_fx"))
    fwd = _lookup_prior(prior_row, ("fwd_points_pit", "fwd_points"))
    sofr = _lookup_prior(prior_row, ("us_sofr_pit", "us_sofr"))
    if spot is None or fwd is None or sofr is None:
        return None
    spec = BENCHMARK_SPECS[benchmark_id]
    return compute_cip_implied_rate(
        spot_fx=spot,
        forward_points=fwd,
        tenor_days=tenor_days,
        us_rate=sofr,
        pair=spec.fx_pair,
        base_day_count=spec.base_day_count,
        quote_day_count=spec.quote_day_count,
    )


def _extract_bdp_price(df: Any, ticker: str) -> Optional[float]:
    """Extract finite PX_LAST price for ``ticker`` from a bdp DataFrame."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty or ticker not in df.index:
        return None
    col = "PX_LAST" if "PX_LAST" in df.columns else ("value" if "value" in df.columns else df.columns[0])
    val = df.loc[ticker, col]
    if isinstance(val, pd.Series):
        val = val.dropna().iloc[-1] if not val.dropna().empty else None
    return _finite_float(val)


def _extract_bar_price(df: Any) -> Optional[float]:
    """Extract latest finite close price from a Bloomberg bdbars DataFrame."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return None
    col = "close" if "close" in df.columns else ("PX_LAST" if "PX_LAST" in df.columns else df.columns[-1])
    ser = pd.to_numeric(df[col], errors="coerce").dropna()
    return _finite_float(ser.iloc[-1]) if not ser.empty else None


def _query_live_quotes(
    cfg: Mapping[str, Any],
    need_ois: bool,
    as_of: datetime.datetime,
    use_bdbars_fallback: bool,
) -> Tuple[Optional[float], Optional[float], Optional[float], str]:
    """Fetch live spot, active forward points, and front OIS via bdp with bdbars fallback."""
    tickers = list(dict.fromkeys([cfg["spot"], cfg["fwd"], cfg["ois"]]))
    try:
        bdp_df = bbg_bdp(tickers, "PX_LAST")
    except Exception as exc:
        logger.debug("Bloomberg bdp intraday query failed: %s", exc)
        bdp_df = None
    quotes: Dict[str, Optional[float]] = {
        k: _extract_bdp_price(bdp_df, cfg[k]) for k in ("spot", "fwd", "ois")
    }
    used_bdp = any(
        quotes[k] is not None for k in (("spot", "fwd", "ois") if need_ois else ("spot", "fwd"))
    )
    used_bdbars = False
    if use_bdbars_fallback:
        req_keys = ("spot", "fwd", "ois") if need_ois else ("spot", "fwd")
        end_dt = _to_naive_sgt(as_of)
        start_dt = end_dt - datetime.timedelta(hours=4)
        for k in req_keys:
            if quotes[k] is not None:
                continue
            try:
                bar_df = bbg_bdbars(cfg[k], start_dt, end_dt, barsize=5)
            except Exception as exc:
                logger.debug("Bloomberg bdbars fallback failed for %s: %s", cfg[k], exc)
                bar_df = None
            val = _extract_bar_price(bar_df)
            if val is not None:
                quotes[k] = val
                used_bdbars = True
    source = "BLOOMBERG_BDBARS" if used_bdbars else ("BLOOMBERG_BDP" if used_bdp else "OFFLINE")
    return quotes["spot"], quotes["fwd"], quotes["ois"], source


def _offline_result(
    benchmark_id: BenchmarkId, as_of: datetime.datetime, note: str
) -> IntradayUpdateResult:
    """Return zero-impact OFFLINE IntradayUpdateResult."""
    return IntradayUpdateResult(
        benchmark_id=benchmark_id,
        intraday_live=False,
        source="OFFLINE",
        as_of=as_of,
        note=note,
    )


def _compute_live_deltas(
    benchmark_id: BenchmarkId,
    prior_row: Mapping[str, Any],
    tenor_days: int,
    live_spot: Optional[float],
    live_fwd: Optional[float],
    live_ois: Optional[float],
) -> Tuple[float, float, bool]:
    """Compute live CIP and OIS deltas in bps vs strictly lagged prior values."""
    spec = BENCHMARK_SPECS[benchmark_id]
    prior_cip = _resolve_prior_cip(benchmark_id, prior_row, tenor_days)
    prior_ois = _resolve_prior_ois(benchmark_id, prior_row)
    prior_sofr = _lookup_prior(prior_row, ("us_sofr_pit", "us_sofr"))
    cip_delta_bps, ois_delta_bps, has_live = 0.0, 0.0, False
    if live_spot is not None and live_fwd is not None and prior_sofr is not None and prior_cip is not None:
        live_cip = compute_cip_implied_rate(
            spot_fx=live_spot, forward_points=live_fwd, tenor_days=tenor_days,
            us_rate=prior_sofr, pair=spec.fx_pair,
            base_day_count=spec.base_day_count, quote_day_count=spec.quote_day_count,
        )
        if live_cip is not None and math.isfinite(live_cip):
            cip_delta_bps = (float(live_cip) - float(prior_cip)) * 100.0
            has_live = True
    if live_ois is not None and prior_ois is not None:
        ois_delta_bps = (float(live_ois) - float(prior_ois)) * 100.0
        has_live = True
    return cip_delta_bps, ois_delta_bps, has_live


def fetch_live_intraday_delta(
    benchmark_id: BenchmarkId,
    prior_row: Mapping[str, Any],
    sensitivities: Mapping[str, float],
    as_of: Optional[datetime.datetime] = None,
    *,
    max_cap_bps: float = 50.0,
    use_bdbars_fallback: bool = True,
) -> IntradayUpdateResult:
    """Fetch live Bloomberg CIP & OIS deltas and return beta-weighted, capped bps update."""
    eff_as_of = as_of or datetime.datetime.now()
    try:
        health = bbg_healthcheck(timeout=0.3)
    except Exception as exc:
        return _offline_result(benchmark_id, eff_as_of, f"Bloomberg healthcheck error: {exc}")
    if not isinstance(health, Mapping) or not health.get("available", False):
        return _offline_result(benchmark_id, eff_as_of, "Bloomberg port closed / unavailable")

    cfg = INTRADAY_TICKER_MAP[benchmark_id]
    tenor_days = int(cfg["tenor_days"])
    cip_beta = _finite_float(sensitivities.get("cip_beta")) or 0.0
    ois_beta = _finite_float(sensitivities.get("ois_beta")) or 0.0
    need_ois = abs(ois_beta) > 0.0 and _resolve_prior_ois(benchmark_id, prior_row) is not None
    live_spot, live_fwd, live_ois, source = _query_live_quotes(
        cfg, need_ois, eff_as_of, use_bdbars_fallback
    )
    cip_delta_bps, ois_delta_bps, has_live = _compute_live_deltas(
        benchmark_id, prior_row, tenor_days, live_spot, live_fwd, live_ois
    )
    if not has_live or source == "OFFLINE":
        return _offline_result(benchmark_id, eff_as_of, "No live CIP/OIS quotes available")

    raw_bps = cip_beta * cip_delta_bps + ois_beta * ois_delta_bps
    cap = max(float(max_cap_bps), 0.0)
    applied_bps = float(np.clip(raw_bps, -cap, cap))
    was_capped = bool(abs(raw_bps) > cap + 1e-12)
    return IntradayUpdateResult(
        benchmark_id=benchmark_id, intraday_live=True, source=source, as_of=eff_as_of,
        cip_delta_bps=float(cip_delta_bps), ois_delta_bps=float(ois_delta_bps),
        raw_update_bps=float(raw_bps), applied_update_bps=applied_bps, was_capped=was_capped,
        note="capped" if was_capped else "live",
    )

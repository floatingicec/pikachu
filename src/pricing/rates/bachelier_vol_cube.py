# -*- coding: utf-8 -*-
"""Institutional Bachelier Swaption Vol Cube & Normal-SABR Smile Builder.

Wraps ``SABRSwaptionEngine`` to provide:
  * Exact analytical Bachelier swaption pricing, Greeks, ATM straddle price,
    expiry breakeven (``sqrt(2/pi) * sigma_N * sqrt(T)``), and daily breakeven.
  * Live forward swap rate matrix ``F(T_e, tau)`` built strictly from DB curve
    snapshots via ``CurveBrowserEngine`` (zero Bloomberg/Wind quota calls).
  * Honest provenance: checks ``pricing.swaption_vol_cube`` in DAO first; when
    unpopulated, flags ``status=DEGRADED`` with ``REALIZED_NORMAL_VOL_PROXY`` or
    ``DESK_QUOTE_CALIBRATION`` — never masquerading proxy vols as ``VALID``.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.analytics.engines.curve_browser_engine import CurveBrowserEngine
from src.data import dao, unified_dao
from src.data.access.live_helpers import load_live_history
from src.data.access.types import DataStatus
from src.pricing.rates.irs_xva_engine import (
    _fetch_gap_safe_history,
    compute_realized_normal_vol_from_history,
    curve_points_from_tenor_rates,
    par_forward_swap_rate_pct,
)
from src.pricing.rates.sabr_swaption_engine import SABRSwaptionEngine

logger = logging.getLogger(__name__)

STANDARD_EXPIRIES: Tuple[str, ...] = ("3M", "6M", "1Y", "2Y", "5Y", "10Y")
STANDARD_TENORS: Tuple[str, ...] = ("2Y", "5Y", "10Y", "30Y")
TENOR_YEARS_MAP: Dict[str, float] = {
    "3M": 0.25,
    "6M": 0.5,
    "1Y": 1.0,
    "2Y": 2.0,
    "5Y": 5.0,
    "10Y": 10.0,
    "30Y": 30.0,
}
DAO_VOL_CUBE_DATASET = "pricing.swaption_vol_cube"
TERM_STRUCTURE_EXPONENT = -0.08


def _forward_annuity_periodic(forward_pct: float, expiry_years: float, tenor_years: float, freq: int = 2) -> float:
    """Compute semi-annual discounted forward swap annuity consistent with ``SABRSwaptionEngine``."""
    r_dec = max(-0.02, float(forward_pct) / 100.0)
    n_cpns = max(1, int(round(float(tenor_years) * freq)))
    return float(
        sum((1.0 / freq) * ((1.0 + r_dec / freq) ** (-freq * (float(expiry_years) + (i + 1) / freq))) for i in range(n_cpns))
    )


def bachelier_swaption_price_and_greeks(
    forward_pct: float,
    strike_pct: float,
    expiry_years: float,
    tenor_years: float,
    normal_vol_bps: float,
    notional: float = 10_000_000.0,
    is_payer: bool = True,
    annuity: Optional[float] = None,
) -> Dict[str, float]:
    """Compute exact analytical Bachelier swaption price, Greeks, straddle, and breakevens."""
    f_dec = float(forward_pct) / 100.0
    k_dec = float(strike_pct) / 100.0
    t_exp = max(1e-6, float(expiry_years))
    sqrt_t = math.sqrt(t_exp)
    vol_bps = max(1e-6, float(normal_vol_bps))
    sigma_dec = vol_bps / 10000.0
    ann = float(annuity) if annuity is not None else _forward_annuity_periodic(forward_pct, t_exp, tenor_years)
    notl = float(notional)
    d = (f_dec - k_dec) / max(1e-12, sigma_dec * sqrt_t)
    pdf_d = float(norm.pdf(d))
    cdf_pos, cdf_neg = float(norm.cdf(d)), float(norm.cdf(-d))
    unit_px = ((f_dec - k_dec) * cdf_pos + sigma_dec * sqrt_t * pdf_d) if is_payer else (
        (k_dec - f_dec) * cdf_neg + sigma_dec * sqrt_t * pdf_d
    )
    delta = cdf_pos if is_payer else -cdf_neg
    gamma_rate = pdf_d / max(1e-12, sigma_dec * sqrt_t)
    vega_1bp = notl * ann * sqrt_t * pdf_d * 0.0001
    theta_1d = -(notl * ann * sigma_dec * pdf_d) / max(1e-12, 2.0 * sqrt_t * 252.0)
    exp_be_bps = math.sqrt(2.0 / math.pi) * vol_bps * sqrt_t
    atm_straddle_usd = notl * ann * (exp_be_bps / 10000.0)
    daily_be_bps = vol_bps / math.sqrt(252.0)
    return {
        "price_usd": round(notl * ann * unit_px, 2),
        "annuity": round(ann, 6),
        "delta": round(delta, 6),
        "dv01_usd": round(notl * ann * delta * 0.0001, 2),
        "gamma": round(gamma_rate, 4),
        "gamma_per_bp_usd": round(notl * ann * gamma_rate * 1e-8, 2),
        "vega_per_bp_usd": round(vega_1bp, 2),
        "theta_per_day_usd": round(theta_1d, 2),
        "atm_straddle_usd": round(atm_straddle_usd, 2),
        "expiry_breakeven_bps": round(exp_be_bps, 2),
        "daily_breakeven_bps": round(daily_be_bps, 2),
    }


def _load_dao_vol_cube() -> Optional[pd.DataFrame]:
    """Query canonical DAO swaption vol cube strictly DB-only; return ``None`` if empty."""
    try:
        res = dao.datasets.load(DAO_VOL_CUBE_DATASET)
    except Exception as exc:
        logger.debug("DAO vol cube load failed (%s): %s", DAO_VOL_CUBE_DATASET, exc)
        return None
    status = getattr(res, "status", None)
    if str(status) == DataStatus.UNAVAILABLE.value:
        return None
    frame = res.data if hasattr(res, "data") else res
    if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
        return None
    return frame


def _extract_market_vol_matrix(cube_df: pd.DataFrame) -> Optional[Dict[str, Dict[str, float]]]:
    """Parse ``(Expiry, Tenor, NormalVol_bps)`` rows into a complete expiry x tenor matrix."""
    req_cols = {"Expiry", "Tenor", "NormalVol_bps"}
    if not req_cols.issubset(cube_df.columns):
        return None
    lookup: Dict[Tuple[str, str], float] = {}
    for _, row in cube_df.iterrows():
        exp_lbl = str(row["Expiry"]).strip().upper()
        ten_lbl = str(row["Tenor"]).strip().upper()
        val = pd.to_numeric(row["NormalVol_bps"], errors="coerce")
        if pd.notna(val) and math.isfinite(float(val)) and float(val) > 0.0:
            lookup[(exp_lbl, ten_lbl)] = float(val)
    if not lookup:
        return None
    matrix: Dict[str, Dict[str, float]] = {}
    for exp_lbl in STANDARD_EXPIRIES:
        matrix[exp_lbl] = {}
        for ten_lbl in STANDARD_TENORS:
            if (exp_lbl, ten_lbl) not in lookup:
                return None
            matrix[exp_lbl][ten_lbl] = round(lookup[(exp_lbl, ten_lbl)], 2)
    return matrix


def _build_forward_matrix(tenors_y: np.ndarray, rates_pct: np.ndarray) -> Dict[str, Dict[str, float]]:
    """Compute forward par swap rate matrix ``F(T_e, tau)`` in percent across standard grid."""
    fwd_matrix: Dict[str, Dict[str, float]] = {}
    for exp_lbl in STANDARD_EXPIRIES:
        t_e = TENOR_YEARS_MAP[exp_lbl]
        fwd_matrix[exp_lbl] = {}
        for ten_lbl in STANDARD_TENORS:
            tau = TENOR_YEARS_MAP[ten_lbl]
            f_pct = par_forward_swap_rate_pct(t_e, tau, tenors_y, rates_pct)
            fwd_matrix[exp_lbl][ten_lbl] = round(float(f_pct), 4) if math.isfinite(f_pct) else float("nan")
    return fwd_matrix


def _build_override_vol_matrix(
    selected_expiry: str,
    atm_vol_override_bps: float,
) -> Dict[str, Dict[str, float]]:
    """Build term-scaled vol matrix anchored to desk ``atm_vol_override_bps`` at ``selected_expiry``."""
    base_te = TENOR_YEARS_MAP.get(selected_expiry, 1.0)
    base_factor = base_te ** TERM_STRUCTURE_EXPONENT
    matrix: Dict[str, Dict[str, float]] = {}
    for exp_lbl in STANDARD_EXPIRIES:
        scale = (TENOR_YEARS_MAP[exp_lbl] ** TERM_STRUCTURE_EXPONENT) / base_factor
        v_bps = max(1.0, float(atm_vol_override_bps) * scale)
        matrix[exp_lbl] = {ten_lbl: round(v_bps, 2) for ten_lbl in STANDARD_TENORS}
    return matrix


def _build_realized_vol_matrix(
    cbe: CurveBrowserEngine,
    curve_key: str,
    dates: List[dt.date],
) -> Optional[Dict[str, Dict[str, float]]]:
    """Compute realized normal swap vol surface from DB curve history scaled by expiry."""
    try:
        hist_df = _fetch_gap_safe_history(cbe, curve_key, dates, lookback_days=90)
    except Exception as exc:
        logger.debug("Curve history unavailable for vol proxy on %s: %s", curve_key, exc)
        return None
    if hist_df.empty:
        return None
    tenor_vols: Dict[str, float] = {}
    for ten_lbl in STANDARD_TENORS:
        v_bps, _ = compute_realized_normal_vol_from_history(hist_df, TENOR_YEARS_MAP[ten_lbl])
        if v_bps is not None:
            tenor_vols[ten_lbl] = v_bps
    if not tenor_vols:
        return None
    fallback_v = float(np.median(list(tenor_vols.values())))
    matrix: Dict[str, Dict[str, float]] = {}
    for exp_lbl in STANDARD_EXPIRIES:
        term_factor = TENOR_YEARS_MAP[exp_lbl] ** TERM_STRUCTURE_EXPONENT
        matrix[exp_lbl] = {
            ten_lbl: round(max(1.0, tenor_vols.get(ten_lbl, fallback_v) * term_factor), 2)
            for ten_lbl in STANDARD_TENORS
        }
    return matrix


def _resolve_vol_matrix(
    cbe: CurveBrowserEngine,
    curve_key: str,
    dates: List[dt.date],
    selected_expiry: str,
    atm_vol_override_bps: Optional[float],
) -> Tuple[Optional[Dict[str, Dict[str, float]]], str, str, str]:
    """Resolve ATM vol matrix with honest provenance; never claims VALID for proxy/desk vols."""
    dao_df = _load_dao_vol_cube()
    if dao_df is not None:
        mkt_matrix = _extract_market_vol_matrix(dao_df)
        if mkt_matrix is not None:
            return (
                mkt_matrix,
                DataStatus.VALID.value,
                "DAO_MARKET_VOL_CUBE",
                f"Live market swaption vol cube loaded from {DAO_VOL_CUBE_DATASET}.",
            )
    if atm_vol_override_bps is not None:
        return (
            _build_override_vol_matrix(selected_expiry, float(atm_vol_override_bps)),
            DataStatus.DEGRADED.value,
            "DESK_QUOTE_CALIBRATION",
            f"{DAO_VOL_CUBE_DATASET} is unpopulated in DAO; cube anchored to explicit desk ATM vol quote ({atm_vol_override_bps:.2f} bps).",
        )
    proxy = _build_realized_vol_matrix(cbe, curve_key, dates)
    if proxy is not None:
        return (
            proxy,
            DataStatus.DEGRADED.value,
            "REALIZED_NORMAL_VOL_PROXY",
            f"{DAO_VOL_CUBE_DATASET} is unpopulated in DAO; cube populated from gap-filtered 60D realized normal swap vol proxy.",
        )
    return (
        None,
        DataStatus.UNAVAILABLE.value,
        "UNAVAILABLE",
        f"{DAO_VOL_CUBE_DATASET} is unpopulated in DAO and realized vol history is insufficient.",
    )


def _fetch_move_regime_db_only() -> Dict[str, Any]:
    """Load MOVE Index regime context strictly from canonical MariaDB (no Bloomberg/Wind ingest)."""
    try:
        end_dt = dt.date.today()
        start_dt = end_dt - dt.timedelta(days=365)
        res = load_live_history(
            unified_dao,
            symbols=("MOVE Index",),
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
            allow_ingest=False,
        )
        raw = res.data if hasattr(res, "data") else res
        if raw is None or not isinstance(raw, pd.DataFrame) or raw.empty:
            return {"available": False, "source": "DB_ONLY"}
        if {"trade_date", "close_price"}.issubset(raw.columns):
            ordered = raw.sort_values("trade_date")
            ser = pd.to_numeric(ordered["close_price"], errors="coerce").dropna()
            dates = pd.to_datetime(ordered.loc[ser.index, "trade_date"])
        elif "MOVE Index" in raw.columns:
            ser = pd.to_numeric(raw["MOVE Index"], errors="coerce").dropna()
            dates = pd.to_datetime(ser.index)
        else:
            return {"available": False, "source": "DB_ONLY"}
        if ser.empty:
            return {"available": False, "source": "DB_ONLY"}
        cur = float(ser.iloc[-1])
        chg_1m = float(cur - ser.iloc[-22]) if len(ser) >= 22 else float(cur - ser.iloc[0])
        pct_1y = float((ser <= cur).mean() * 100.0)
        return {
            "available": True, "source": "DB_ONLY", "level": round(cur, 2),
            "chg_1m": round(chg_1m, 2), "pct_1y": round(pct_1y, 0),
            "as_of": str(dates.iloc[-1])[:10],
        }
    except Exception as exc:
        logger.debug("MOVE Index DB-only lookup unavailable: %s", exc)
        return {"available": False, "source": "DB_ONLY"}


def _build_breakeven_matrix(atm_vol_matrix: Mapping[str, Mapping[str, float]]) -> Dict[str, Dict[str, float]]:
    """Compute expiry ATM straddle breakeven matrix ``sqrt(2/pi) * sigma_N * sqrt(T_e)`` in bps."""
    be_matrix: Dict[str, Dict[str, float]] = {}
    coeff = math.sqrt(2.0 / math.pi)
    for exp_lbl in STANDARD_EXPIRIES:
        sqrt_te = math.sqrt(TENOR_YEARS_MAP[exp_lbl])
        be_matrix[exp_lbl] = {
            ten_lbl: round(coeff * float(atm_vol_matrix[exp_lbl][ten_lbl]) * sqrt_te, 1)
            for ten_lbl in STANDARD_TENORS
        }
    return be_matrix


def _serialize_smile_analytics(raw_analytics: Dict[str, Any]) -> Dict[str, Any]:
    """Convert ``SABRSwaptionEngine.compute_smile_analytics`` output to JSON-safe dict."""
    smile_df = raw_analytics.get("smile_df")
    records: List[Dict[str, Any]] = []
    if isinstance(smile_df, pd.DataFrame) and not smile_df.empty:
        records = smile_df.to_dict(orient="records")
    return {
        "smile_records": records,
        "straddle_usd": raw_analytics["straddle_usd"],
        "expiry_breakeven_bps": raw_analytics["expiry_breakeven_bps"],
        "daily_breakeven_bps": raw_analytics["daily_breakeven_bps"],
        "rr_25_bps": raw_analytics["rr_25_bps"],
        "bf_25_bps": raw_analytics["bf_25_bps"],
        "rr_10_bps": raw_analytics["rr_10_bps"],
        "bf_10_bps": raw_analytics["bf_10_bps"],
        "theta_per_day_usd": raw_analytics["theta_per_day_usd"],
        "vega_per_bp_usd": raw_analytics["vega_per_bp_usd"],
        "theta_vega_ratio": raw_analytics["theta_vega_ratio"],
    }


def _load_live_curve_snapshot(curve_key: str) -> Tuple[Optional[List[dt.date]], Optional[np.ndarray], Optional[np.ndarray], Optional[str]]:
    """Load latest DB curve snapshot arrays or return error string."""
    cbe = CurveBrowserEngine()
    try:
        dates = cbe.load_curve_dates(curve_key)
    except Exception as exc:
        return None, None, None, str(exc)
    if not dates:
        return None, None, None, f"No curve dates found in DAO for {curve_key}."
    try:
        snap = cbe.load_curve_snapshot(curve_key, dates[0])
    except Exception as exc:
        return None, None, None, str(exc)
    tr = snap.get("tenor_rates") if isinstance(snap, Mapping) else {}
    xs, ys = curve_points_from_tenor_rates(tr if isinstance(tr, Mapping) else {})
    if xs.size == 0:
        return None, None, None, f"Empty tenor_rates snapshot for {curve_key} on {dates[0]}."
    return dates, xs, ys, None


def _calibrate_selected_cell(
    sel_exp: str, sel_ten: str, sel_fwd: float, sel_atm: float,
    rr_25_bps: float, bf_25_bps: float, beta: float, notional: float,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Calibrate Normal-SABR smile and compute Bachelier Greeks for the selected cell."""
    t_e, tau = TENOR_YEARS_MAP[sel_exp], TENOR_YEARS_MAP[sel_ten]
    sabr_engine = SABRSwaptionEngine()
    sabr_res = sabr_engine.calibrate_from_rr_bf(sel_fwd, t_e, tau, sel_atm, rr_25_bps=rr_25_bps, bf_25_bps=bf_25_bps, beta=beta)
    smile_raw = sabr_engine.compute_smile_analytics(sabr_res, notional=notional)
    greeks = bachelier_swaption_price_and_greeks(sel_fwd, sel_fwd, t_e, tau, sel_atm, notional=notional, is_payer=True)
    selected_cell = {
        "expiry": sel_exp, "tenor": sel_ten, "expiry_years": t_e, "tenor_years": tau,
        "forward_pct": sel_fwd, "atm_vol_bps": sel_atm, **greeks,
    }
    sabr_params = {
        "alpha": sabr_res.alpha, "beta": sabr_res.beta, "rho": sabr_res.rho, "nu": sabr_res.nu,
        "atm_vol_bps": sabr_res.atm_vol_bps, "rmse_bps": sabr_res.rmse_bps, "max_error_bps": sabr_res.max_error_bps,
    }
    return selected_cell, sabr_params, _serialize_smile_analytics(smile_raw)


def build_bachelier_vol_cube(
    curve_key: str = "USD-OIS", selected_expiry: str = "1Y", selected_tenor: str = "10Y",
    atm_vol_override_bps: Optional[float] = None, rr_25_bps: float = -1.5,
    bf_25_bps: float = 4.0, beta: float = 0.0, notional: float = 10_000_000.0,
) -> Dict[str, Any]:
    """Build Bachelier swaption vol cube, Normal-SABR smile, and live MOVE regime context."""
    sel_exp = selected_expiry if selected_expiry in STANDARD_EXPIRIES else "1Y"
    sel_ten = selected_tenor if selected_tenor in STANDARD_TENORS else "10Y"
    dates, xs, ys, err = _load_live_curve_snapshot(curve_key)
    if err is not None or dates is None or xs is None or ys is None:
        return {"status": DataStatus.UNAVAILABLE.value, "cube_source": "UNAVAILABLE",
                "provenance_note": err or "Curve snapshot unavailable.", "curve_key": curve_key, "as_of_date": None}
    vol_matrix, status, cube_source, note = _resolve_vol_matrix(CurveBrowserEngine(), curve_key, dates, sel_exp, atm_vol_override_bps)
    if vol_matrix is None:
        return {"status": status, "cube_source": cube_source, "provenance_note": note,
                "curve_key": curve_key, "as_of_date": str(dates[0])[:10]}
    fwd_matrix = _build_forward_matrix(xs, ys)
    cell, sabr_params, smile = _calibrate_selected_cell(
        sel_exp, sel_ten, fwd_matrix[sel_exp][sel_ten], vol_matrix[sel_exp][sel_ten],
        rr_25_bps, bf_25_bps, beta, notional,
    )
    return {
        "status": status, "cube_source": cube_source, "provenance_note": note,
        "as_of_date": str(dates[0])[:10], "curve_key": curve_key,
        "move_regime": _fetch_move_regime_db_only(),
        "expiries": list(STANDARD_EXPIRIES), "tenors": list(STANDARD_TENORS),
        "forward_matrix_pct": fwd_matrix, "atm_vol_matrix_bps": vol_matrix,
        "breakeven_matrix_bps": _build_breakeven_matrix(vol_matrix),
        "selected_cell": cell, "sabr_params": sabr_params, "smile_analytics": smile,
    }

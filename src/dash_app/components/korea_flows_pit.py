# -*- coding: utf-8 -*-
"""Point-in-Time (PIT) Korea FX Flow Trend & Data-Availability component module.

Provides strict leakage-free ``as_of`` slicing, dynamic freshness badges,
deterministic FX-flow trend classification (+ = +KRW / USD supply), an 11-pillar
data-availability matrix, dual-zone official-vs-provisional Plotly figures, and
a ready-to-wire Dash panel with zero hardcoded fallback numbers.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import dash_table, dcc, html
from plotly.subplots import make_subplots

logger = logging.getLogger(__name__)

_AUTO_DATE_COLS: tuple[str, ...] = ("report_date", "date", "trade_date")
_MATRIX_COLUMNS: list[str] = [
    "pillar",
    "frequency",
    "vintage",
    "data_thru",
    "lag_days",
    "latest_display",
    "delta_display",
    "trend_3m_display",
    "trend_12m_or_z_display",
    "trend_signal",
    "trend_color",
    "latest_num",
]

_BG_DARK = "#111520"
_BG_CARD = "#151a25"
_BG_HDR = "#1a1f2b"
_GRID_COLOR = "#262d3d"
_TEXT_MAIN = "#e6eaf2"
_TEXT_MUTED = "#8d96a8"
_C_GREEN = "#20c997"
_C_MINT = "#63e6be"
_C_RED = "#fa5252"
_C_ORANGE = "#ff922b"
_C_GOLD = "#ffd43b"
_C_BLUE = "#4dabf7"
_C_CYAN = "#22d3ee"
_C_GRAY = "#868e96"

_TREND_PALETTE: dict[str, str] = {
    "▲ Accelerating +KRW": _C_GREEN,
    "↗ Modest +KRW": _C_MINT,
    "▼ Accelerating −KRW": _C_RED,
    "↘ Modest −KRW": _C_ORANGE,
    "↔ Neutral": _TEXT_MUTED,
    "— Unavailable": _TEXT_MUTED,
}

_BADGE_STYLES: dict[str, tuple[str, str, str]] = {
    "final": ("rgba(32,201,151,0.14)", _C_GREEN, "rgba(32,201,151,0.38)"),
    "flash": ("rgba(255,212,59,0.14)", _C_GOLD, "rgba(255,212,59,0.38)"),
    "live": ("rgba(77,171,247,0.14)", _C_BLUE, "rgba(77,171,247,0.38)"),
    "model": ("rgba(177,151,252,0.14)", "#b197fc", "rgba(177,151,252,0.38)"),
    "secondary": ("rgba(141,150,168,0.12)", "#adb5bd", "rgba(141,150,168,0.28)"),
}


# ---------------------------------------------------------------------------
# Internal Date & Formatting Helpers
# ---------------------------------------------------------------------------


def _normalize_as_of(as_of: date | str | pd.Timestamp | None) -> pd.Timestamp | None:
    """Normalize cutoff date to naive midnight Timestamp, or None for LATEST."""
    if as_of is None:
        return None
    if isinstance(as_of, str) and as_of.strip().upper() in ("", "LATEST"):
        return None
    ts = pd.Timestamp(as_of)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(None)
    return ts.normalize()


def _to_naive_day_index(values: Any) -> pd.DatetimeIndex:
    """Parse sequence/Index to tz-naive midnight DatetimeIndex."""
    try:
        raw = pd.to_datetime(values, format="mixed", errors="coerce")
    except TypeError:
        raw = pd.to_datetime(values, errors="coerce")
    parsed = pd.DatetimeIndex(raw)
    if parsed.tz is not None:
        parsed = parsed.tz_convert(None)
    return parsed.normalize()


def _extract_dates(df: pd.DataFrame, date_col: str | None = None) -> pd.DatetimeIndex | None:
    """Resolve the timestamp index for PIT filtering without mutating caller df."""
    if date_col is not None:
        if date_col not in df.columns:
            logger.debug("slice_as_of: date_col %r not found in columns", date_col)
            return None
        return _to_naive_day_index(df[date_col])
    if isinstance(df.index, pd.DatetimeIndex):
        return _to_naive_day_index(df.index)
    for cand in _AUTO_DATE_COLS:
        if cand in df.columns:
            return _to_naive_day_index(df[cand])
    logger.debug("slice_as_of: no DatetimeIndex or auto date column found; fail-closed")
    return None


def _max_date(df: pd.DataFrame | None) -> pd.Timestamp | None:
    """Return latest valid normalized date in df, or None if empty."""
    if df is None or df.empty:
        return None
    dates = _extract_dates(df)
    if dates is None or dates.isna().all():
        return None
    return pd.Timestamp(dates.max()).normalize()


def _is_finite(val: float | None) -> bool:
    return val is not None and not pd.isna(val) and bool(np.isfinite(val))


def _fmt_val(val: float | None, unit: str, signed: bool = True) -> str:
    """Format numeric flow value in USD Bn ('usd_b') or KRW Tn ('krw_t')."""
    if not _is_finite(val):
        return "N/A"
    v = float(val)  # type: ignore[arg-type]
    sign = "+" if (signed and v > 0) else ("-" if v < 0 else "")
    if unit == "krw_t":
        return f"{sign}₩{abs(v):,.1f}T"
    return f"{sign}${abs(v):,.1f}B"


def _horizon_cutoff(max_dt: pd.Timestamp, horizon: str) -> pd.Timestamp:
    """Return inclusive start date for display horizon anchored at max_dt."""
    h = (horizon or "2Y").upper()
    if h == "YTD":
        return pd.Timestamp(year=max_dt.year, month=1, day=1)
    months_back = {"1Y": 11, "2Y": 23, "3Y": 35, "5Y": 59}.get(h, 23)
    if h == "ALL":
        return pd.Timestamp("1900-01-01")
    return (max_dt - pd.DateOffset(months=months_back)).normalize()


def _month_end(ts_index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(ts_index.to_period("M").to_timestamp(how="end").normalize())


# ---------------------------------------------------------------------------
# Public API: Core PIT Slicing, Options, Freshness & Trend Regime
# ---------------------------------------------------------------------------


def slice_as_of(
    df: pd.DataFrame | None,
    as_of: date | str | pd.Timestamp | None,
    date_col: str | None = None,
) -> pd.DataFrame:
    """Strictly filter ``df`` to rows with calendar date ``<= as_of`` (end of day).

    Never mutates the caller's DataFrame. Fails closed (returns empty frame)
    when ``as_of`` is set and no valid date column or DatetimeIndex is present.
    """
    if df is None:
        return pd.DataFrame()
    cutoff = _normalize_as_of(as_of)
    if cutoff is None:
        return df.copy(deep=False)
    if df.empty:
        return df.copy(deep=False)
    dates = _extract_dates(df, date_col=date_col)
    if dates is None:
        return df.iloc[0:0].copy(deep=False)
    mask = np.asarray(dates.notna() & (dates <= cutoff), dtype=bool)
    return df.loc[mask].copy(deep=False)


def build_as_of_options(
    bpm6_piv: pd.DataFrame,
    max_live_date: date | str | None = None,
) -> list[dict[str, str]]:
    """Build reverse-chronological dropdown options for PIT cutoff selection."""
    options: list[dict[str, str]] = [
        {"label": "Latest Live (All Released)", "value": "LATEST"}
    ]
    bop_periods: set[pd.Period] = set()
    if bpm6_piv is not None and not bpm6_piv.empty:
        dates = _extract_dates(bpm6_piv)
        if dates is not None:
            valid = dates.dropna()
            bop_periods = set(valid.to_period("M"))

    prov_periods: set[pd.Period] = set()
    live_ts = _normalize_as_of(max_live_date)
    if live_ts is not None:
        bop_max = max(bop_periods) if bop_periods else None
        live_p = live_ts.to_period("M")
        start_p = (bop_max + 1) if bop_max is not None else live_p
        if start_p <= live_p:
            for per in pd.period_range(start_p, live_p, freq="M"):
                if per.to_timestamp(how="end").normalize() <= live_ts:
                    prov_periods.add(per)

    for per in sorted(bop_periods | prov_periods, reverse=True):
        m_end = per.to_timestamp(how="end").normalize().strftime("%Y-%m-%d")
        tag = "Closed BoP" if per in bop_periods else "Provisional / Flash"
        options.append({"label": f"{per.strftime('%Y-%m')} ({tag})", "value": m_end})
    return options


def compute_dynamic_freshness_badges(
    datasets: Mapping[str, pd.DataFrame | None],
    as_of: date | str | None = None,
) -> list[tuple[str, str]]:
    """Compute ``(label, badge_color_key)`` freshness badges strictly ``<= as_of``."""
    cutoff = _normalize_as_of(as_of)
    badges: list[tuple[str, str]] = []
    if cutoff is not None:
        badges.append((f"AS-OF {cutoff.strftime('%Y-%m-%d')}", "model"))

    def _dt(key: str) -> pd.Timestamp | None:
        return _max_date(slice_as_of(datasets.get(key), cutoff))

    bop_dt = _dt("bpm6")
    badges.append((f"BoP: {bop_dt.strftime('%Y-%m')}", "final") if bop_dt is not None else ("BoP: N/A", "secondary"))

    flash_sliced = slice_as_of(datasets.get("customs_flash"), cutoff)
    flash_dt, hist_dt = _max_date(flash_sliced), _dt("customs_hist")
    if flash_dt is not None and (hist_dt is None or flash_dt > hist_dt):
        ptype_tag = "Flash"
        if not flash_sliced.empty and "period_type" in flash_sliced.columns:
            f_dts = _extract_dates(flash_sliced)
            if f_dts is not None:
                latest_rows = flash_sliced.loc[f_dts == flash_dt]
                if not latest_rows.empty:
                    pt = str(latest_rows["period_type"].iloc[-1]).strip().upper()
                    if pt in ("10D", "20D"):
                        ptype_tag = pt
        badges.append((f"Customs: {flash_dt.strftime('%Y-%m')} {ptype_tag}", "flash"))
    elif hist_dt is not None:
        badges.append((f"Customs: {hist_dt.strftime('%Y-%m')}", "final"))
    else:
        badges.append(("Customs: N/A", "secondary"))

    res_dt = _dt("reserves")
    badges.append((f"Reserves: {res_dt.strftime('%Y-%m')}", "final") if res_dt is not None else ("Reserves: N/A", "secondary"))

    iip_dt = _dt("iip")
    if iip_dt is not None:
        q_lbl = f"{iip_dt.year}Q{(iip_dt.month - 1) // 3 + 1}"
        badges.append((f"IIP: {q_lbl}", "final"))
    else:
        badges.append(("IIP: N/A", "secondary"))

    daily_dts = [d for d in (_dt("krx_kospi"), _dt("seibro")) if d is not None]
    if daily_dts:
        badges.append((f"Daily T+1: {max(daily_dts).strftime('%Y-%m-%d')}", "live"))
    else:
        badges.append(("Daily T+1: N/A", "secondary"))
    return badges


def classify_flow_trend(
    latest: float | None,
    prev: float | None,
    r3_avg: float | None,
    r12_avg: float | None,
    z_score: float | None = None,
) -> tuple[str, str]:
    """Classify FX-flow trend regime in ``+ = +KRW / USD supply`` convention."""
    _ = z_score
    if not _is_finite(latest):
        return ("— Unavailable", _TEXT_MUTED)
    lat = float(latest)  # type: ignore[arg-type]
    r3_ok = _is_finite(r3_avg)
    r12_ok = _is_finite(r12_avg)
    prev_ok = _is_finite(prev)

    if abs(lat) < 1e-6 or (r3_ok and abs(lat) < 0.01 and abs(float(r3_avg)) < 0.01 and lat * float(r3_avg) <= 0):  # type: ignore[arg-type]
        return ("↔ Neutral", _TEXT_MUTED)
    if lat > 0:
        accel = r3_ok and float(r3_avg) > 0 and (  # type: ignore[arg-type]
            (r12_ok and float(r3_avg) > float(r12_avg))  # type: ignore[arg-type]
            or (prev_ok and lat > float(prev))  # type: ignore[arg-type]
        )
        return ("▲ Accelerating +KRW", _C_GREEN) if accel else ("↗ Modest +KRW", _C_MINT)

    accel_neg = r3_ok and float(r3_avg) < 0 and (  # type: ignore[arg-type]
        (r12_ok and float(r3_avg) < float(r12_avg))  # type: ignore[arg-type]
        or (prev_ok and lat < float(prev))  # type: ignore[arg-type]
    )
    return ("▼ Accelerating −KRW", _C_RED) if accel_neg else ("↘ Modest −KRW", _C_ORANGE)


# ---------------------------------------------------------------------------
# Internal Series Extraction & Merging Helpers
# ---------------------------------------------------------------------------


def _resolve_daily_krx_bn(df: pd.DataFrame | None) -> pd.Series:
    """Normalize KRX equity flow table into a daily Series in KRW Bn."""
    if df is None or df.empty:
        return pd.Series(dtype=float)
    dates = _extract_dates(df)
    val_col = next((c for c in ("flow_krw_bn", "foreign_cash_krw", "foreign_net_flow") if c in df.columns), None)
    if dates is None or val_col is None:
        return pd.Series(dtype=float)
    vals = pd.to_numeric(df[val_col], errors="coerce")
    ser = pd.Series(vals.to_numpy(dtype=float), index=dates).dropna()
    if ser.empty:
        return ser
    if val_col == "foreign_net_flow" and ser.abs().max() >= 100_000_000:
        ser = ser / 1_000_000_000.0
    return ser[~ser.index.duplicated(keep="last")].sort_index()


def _combined_krx_daily_bn(kospi_df: pd.DataFrame | None, kosdaq_df: pd.DataFrame | None) -> pd.Series:
    """Sum daily KOSPI and KOSDAQ foreign net flows (KRW Bn)."""
    kp = _resolve_daily_krx_bn(kospi_df)
    kd = _resolve_daily_krx_bn(kosdaq_df)
    if kp.empty and kd.empty:
        return pd.Series(dtype=float)
    if kp.empty:
        return kd
    if kd.empty:
        return kp
    return kp.add(kd, fill_value=0.0).sort_index()


def _resolve_daily_seibro_mn(df: pd.DataFrame | None) -> pd.Series:
    """Normalize KSD SEIBRO outbound settlement rows into a daily Series (Mio USD)."""
    if df is None or df.empty:
        return pd.Series(dtype=float)
    dates = _extract_dates(df)
    val_col = next((c for c in ("outbound_net_flow", "net_outbound_flow", "net_flow") if c in df.columns), None)
    if dates is None or val_col is None:
        return pd.Series(dtype=float)
    vals = pd.to_numeric(df[val_col], errors="coerce")
    ser = pd.Series(vals.to_numpy(dtype=float), index=dates).dropna()
    if ser.empty:
        return ser
    return ser.groupby(level=0).sum().sort_index()


def _extract_monthly_flash(flash_df: pd.DataFrame | None) -> pd.DataFrame:
    """Return monthly ('M') rows from customs_flash indexed by month-end Timestamp."""
    if flash_df is None or flash_df.empty:
        return pd.DataFrame()
    f = flash_df.copy(deep=False)
    if "period_type" in f.columns:
        f = f[f["period_type"].astype(str).str.upper() == "M"]
    if f.empty:
        return pd.DataFrame()
    dates = _extract_dates(f)
    if dates is None:
        return pd.DataFrame()
    out = f.copy()
    out["month_end"] = _month_end(dates)
    return out.dropna(subset=["month_end"]).drop_duplicates("month_end", keep="last").set_index("month_end").sort_index()


def _merge_monthly_customs(hist_df: pd.DataFrame | None, flash_df: pd.DataFrame | None) -> pd.DataFrame:
    """Merge customs_hist with strictly newer monthly customs_flash rows (Mil. USD)."""
    flash_m = _extract_monthly_flash(flash_df)
    hist_m = pd.DataFrame()
    if hist_df is not None and not hist_df.empty:
        dates = _extract_dates(hist_df)
        if dates is not None:
            hist_m = hist_df.copy()
            hist_m["month_end"] = _month_end(dates)
            hist_m = hist_m.dropna(subset=["month_end"]).drop_duplicates("month_end", keep="last").set_index("month_end").sort_index()
            hist_m["is_flash"] = False

    if hist_m.empty and flash_m.empty:
        return pd.DataFrame()
    cols = ["total_export_usd_mn", "total_import_usd_mn", "trade_balance_usd_mn"]
    if hist_m.empty:
        merged = flash_m[[c for c in cols + ["semiconductor_usd_mn"] if c in flash_m.columns]].copy()
        merged["is_flash"] = True
        return merged.sort_index()

    base = hist_m[[c for c in cols if c in hist_m.columns] + ["is_flash"]].copy()
    if not flash_m.empty:
        newer = flash_m.loc[flash_m.index > base.index.max()]
        if not newer.empty:
            add = newer[[c for c in cols if c in newer.columns]].copy()
            add["is_flash"] = True
            base = pd.concat([base, add]).sort_index()
        if "semiconductor_usd_mn" in flash_m.columns:
            base["semiconductor_usd_mn"] = pd.to_numeric(flash_m["semiconductor_usd_mn"], errors="coerce").reindex(base.index)
    return base.sort_index()


def _bpm6_series(bpm6: pd.DataFrame, col: str) -> pd.Series:
    """Return numeric BPM6 column or NaN-filled Series if absent."""
    if col not in bpm6.columns:
        return pd.Series(np.nan, index=bpm6.index, dtype=float)
    return pd.to_numeric(bpm6[col], errors="coerce")


def _bpm6_derived_bn(bpm6: pd.DataFrame) -> dict[str, pd.Series]:
    """Compute core BPM6 FX-clearing pillar series in USD Bn without hardcoded fallbacks."""
    if bpm6.empty or "ca" not in bpm6.columns:
        ca = pd.Series(dtype=float)
        basic = pd.Series(dtype=float)
        broad = pd.Series(dtype=float)
    else:
        idx = _extract_dates(bpm6)
        b = bpm6.copy(deep=False)
        if idx is not None:
            b.index = idx
        b = b.sort_index()
        ca_raw = _bpm6_series(b, "ca")
        fdi = _bpm6_series(b, "fdi_net").fillna(0.0)
        pia = _bpm6_series(b, "pi_asset").fillna(0.0)
        pil = _bpm6_series(b, "pi_liab").fillna(0.0)
        ca = (ca_raw / 1000.0).dropna()
        basic = ((ca_raw - fdi) / 1000.0).dropna()
        broad = ((ca_raw - fdi - pia + pil) / 1000.0).dropna()

    pi_out = pd.Series(dtype=float)
    pi_in = pd.Series(dtype=float)
    if not bpm6.empty:
        idx = _extract_dates(bpm6)
        if idx is not None:
            if "pi_asset" in bpm6.columns:
                pi_out = pd.Series(-pd.to_numeric(bpm6["pi_asset"], errors="coerce").to_numpy(dtype=float) / 1000.0, index=idx).dropna().sort_index()
            if "pi_liab" in bpm6.columns:
                pi_in = pd.Series(pd.to_numeric(bpm6["pi_liab"], errors="coerce").to_numpy(dtype=float) / 1000.0, index=idx).dropna().sort_index()
    return {"ca": ca, "basic": basic, "broad": broad, "pi_out": pi_out, "pi_in": pi_in}


def _resolve_fx_rate(usdkrw_spot: float | None, usdkrw_m: pd.DataFrame | None) -> float | None:
    """Resolve USD/KRW conversion rate from explicit spot or latest monthly obs."""
    if _is_finite(usdkrw_spot) and float(usdkrw_spot) > 0:  # type: ignore[arg-type]
        return float(usdkrw_spot)  # type: ignore[arg-type]
    if usdkrw_m is not None and not usdkrw_m.empty and "usdkrw" in usdkrw_m.columns:
        vals = pd.to_numeric(usdkrw_m["usdkrw"], errors="coerce").dropna()
        if not vals.empty and float(vals.iloc[-1]) > 0:
            return float(vals.iloc[-1])
    return None


# ---------------------------------------------------------------------------
# Public API: 11-Pillar PIT Availability Matrix
# ---------------------------------------------------------------------------


def _unavailable_row(pillar: str, frequency: str, vintage: str) -> dict[str, Any]:
    return {
        "pillar": pillar,
        "frequency": frequency,
        "vintage": vintage,
        "data_thru": "N/A",
        "lag_days": None,
        "latest_display": "N/A",
        "delta_display": "N/A",
        "trend_3m_display": "N/A",
        "trend_12m_or_z_display": "N/A",
        "trend_signal": "— Unavailable",
        "trend_color": _TEXT_MUTED,
        "latest_num": np.nan,
    }


def _trailing_zscore(ser: pd.Series, min_obs: int, window: int | None = None) -> float | None:
    """Compute z-score of the latest value vs trailing window, or None if degenerate."""
    if len(ser) < min_obs:
        return None
    win = ser.tail(window) if window is not None else ser
    std = float(win.std(ddof=0))
    return (float(ser.iloc[-1]) - float(win.mean())) / std if std > 1e-12 else None


def _monthly_row(
    pillar: str,
    ser: pd.Series,
    vintage: str,
    ref_dt: pd.Timestamp | None,
    *,
    unit: str = "usd_b",
    latest_override: str | None = None,
    trend_sign: float = 1.0,
) -> dict[str, Any]:
    clean = ser.dropna().sort_index()
    if clean.empty:
        return _unavailable_row(pillar, "Monthly", vintage)
    dt = pd.Timestamp(clean.index[-1]).normalize()
    lat = float(clean.iloc[-1])
    prev = float(clean.iloc[-2]) if len(clean) >= 2 else None
    delta = (lat - prev) if prev is not None else None
    r3 = float(clean.tail(3).mean())
    r12 = float(clean.tail(12).mean()) if len(clean) >= 3 else None
    z_val = _trailing_zscore(clean, min_obs=12, window=36)
    sig, clr = classify_flow_trend(
        lat * trend_sign,
        prev * trend_sign if prev is not None else None,
        r3 * trend_sign,
        r12 * trend_sign if r12 is not None else None,
        z_val * trend_sign if z_val is not None else None,
    )
    t12_disp = _fmt_val(r12, unit) if r12 is not None else "N/A"
    if r12 is not None and z_val is not None:
        t12_disp = f"{t12_disp} (z {z_val:+.1f})"
    return {
        "pillar": pillar, "frequency": "Monthly", "vintage": vintage,
        "data_thru": dt.strftime("%Y-%m"),
        "lag_days": int((ref_dt - dt).days) if ref_dt is not None else None,
        "latest_display": latest_override if latest_override is not None else _fmt_val(lat, unit),
        "delta_display": f"{_fmt_val(delta, unit)} MoM" if delta is not None else "N/A",
        "trend_3m_display": f"{_fmt_val(r3, unit)}/m",
        "trend_12m_or_z_display": t12_disp,
        "trend_signal": sig, "trend_color": clr, "latest_num": lat,
    }


def _daily_row(
    pillar: str,
    ser: pd.Series,
    ref_dt: pd.Timestamp | None,
    *,
    unit: str = "usd_b",
) -> dict[str, Any]:
    clean = ser.dropna().sort_index()
    if clean.empty:
        return _unavailable_row(pillar, "Daily", "Live T+1")
    dt = pd.Timestamp(clean.index[-1]).normalize()
    sum_20 = float(clean.tail(20).sum())
    prev_20 = float(clean.iloc[-40:-20].sum()) if len(clean) >= 21 else None
    sum_5 = float(clean.tail(5).sum())
    avg_5 = float(clean.tail(5).mean())
    avg_20 = float(clean.tail(20).mean())
    z_val: float | None = None
    if len(clean) >= 40:
        roll20 = clean.rolling(20, min_periods=20).sum().dropna()
        std = float(roll20.std(ddof=0))
        if std > 1e-12:
            z_val = (sum_20 - float(roll20.mean())) / std

    sig, clr = classify_flow_trend(sum_20, prev_20, avg_5, avg_20, z_val)
    z_txt = f" (z {z_val:+.1f})" if z_val is not None else ""
    return {
        "pillar": pillar,
        "frequency": "Daily",
        "vintage": "Live T+1",
        "data_thru": dt.strftime("%Y-%m-%d"),
        "lag_days": int((ref_dt - dt).days) if ref_dt is not None else None,
        "latest_display": f"{_fmt_val(sum_20, unit)} (20D)",
        "delta_display": f"{_fmt_val(sum_5, unit)} (5D)",
        "trend_3m_display": f"5D {_fmt_val(avg_5, unit)}/d",
        "trend_12m_or_z_display": f"20D {_fmt_val(avg_20, unit)}/d{z_txt}",
        "trend_signal": sig,
        "trend_color": clr,
        "latest_num": sum_20,
    }


def _stock_mom_row(
    pillar: str,
    df: pd.DataFrame,
    col: str,
    ref_dt: pd.Timestamp | None,
    *,
    unit: str,
    trend_sign: float = 1.0,
) -> dict[str, Any]:
    if df.empty or col not in df.columns:
        return _unavailable_row(pillar, "Monthly", "Official Final")
    dates = _extract_dates(df)
    if dates is None:
        return _unavailable_row(pillar, "Monthly", "Official Final")
    lvl = pd.Series(pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float) / 1000.0, index=dates).dropna().sort_index()
    if lvl.empty:
        return _unavailable_row(pillar, "Monthly", "Official Final")
    diff = lvl.diff().dropna()
    latest_lvl = _fmt_val(float(lvl.iloc[-1]), unit, signed=False)
    if diff.empty:
        row = _unavailable_row(pillar, "Monthly", "Official Final")
        row["data_thru"] = pd.Timestamp(lvl.index[-1]).strftime("%Y-%m")
        row["lag_days"] = int((ref_dt - pd.Timestamp(lvl.index[-1]).normalize()).days) if ref_dt is not None else None
        row["latest_display"] = f"Lv {latest_lvl}"
        return row
    mom_val = float(diff.iloc[-1])
    override = f"{latest_lvl} (Δ {_fmt_val(mom_val, unit)})" if unit == "krw_t" else f"{_fmt_val(mom_val, unit)} (Lv {latest_lvl})"
    return _monthly_row(pillar, diff, "Official Final", ref_dt, unit=unit, latest_override=override, trend_sign=trend_sign)


def _latest_intramonth_flash(
    flash_df: pd.DataFrame | None,
    after_month_end: pd.Timestamp | None,
) -> dict[str, Any] | None:
    """Return latest 20D/10D customs flash strictly in a newer calendar month than ``after_month_end``."""
    if flash_df is None or flash_df.empty or "period_type" not in flash_df.columns:
        return None
    f = flash_df.copy(deep=False)
    pt = f["period_type"].astype(str).str.strip().str.upper()
    f = f[pt.isin(("10D", "20D"))]
    if f.empty:
        return None
    dates = _extract_dates(f)
    if dates is None:
        return None
    f = f.copy()
    f["_dt"] = dates
    f = f.dropna(subset=["_dt"]).sort_values("_dt")
    if after_month_end is not None:
        after_per = pd.Timestamp(after_month_end).to_period("M")
        f = f[f["_dt"].dt.to_period("M") > after_per]
    if f.empty:
        return None
    r = f.iloc[-1]
    bal = pd.to_numeric(r.get("trade_balance_usd_mn"), errors="coerce")
    exp = pd.to_numeric(r.get("total_export_usd_mn"), errors="coerce")
    semi = pd.to_numeric(r.get("semiconductor_usd_mn"), errors="coerce")
    if not _is_finite(bal):
        return None
    return {
        "dt": pd.Timestamp(r["_dt"]).normalize(),
        "ptype": str(r.get("period_type", "20D")).strip().upper(),
        "bal_bn": float(bal) / 1000.0,
        "exp_bn": (float(exp) / 1000.0) if _is_finite(exp) else None,
        "semi_bn": (float(semi) / 1000.0) if (_is_finite(semi) and float(semi) > 0) else None,
    }


def _customs_and_semi_rows(
    hist_df: pd.DataFrame,
    flash_df: pd.DataFrame,
    ref_dt: pd.Timestamp | None,
) -> list[dict[str, Any]]:
    merged = _merge_monthly_customs(hist_df, flash_df)
    latest_m_dt: pd.Timestamp | None = None
    if merged.empty or "trade_balance_usd_mn" not in merged.columns:
        trade_row = _unavailable_row("Customs Trade Balance", "Monthly", "Official Final")
    else:
        tb = pd.to_numeric(merged["trade_balance_usd_mn"], errors="coerce").dropna() / 1000.0
        latest_m_dt = pd.Timestamp(tb.index[-1]).normalize() if not tb.empty else None
        vintage = "Flash" if (not tb.empty and bool(merged.loc[tb.index[-1], "is_flash"])) else "Official Final"
        trade_row = _monthly_row("Customs Trade Balance", tb, vintage, ref_dt)
        intra = _latest_intramonth_flash(flash_df, latest_m_dt)
        if intra is not None and latest_m_dt is not None:
            trade_row["vintage"] = f"Flash (+{intra['ptype']})"
            trade_row["data_thru"] = f"{latest_m_dt.strftime('%Y-%m')} (+{intra['dt'].strftime('%m/%d')} {intra['ptype']})"
            trade_row["lag_days"] = int((ref_dt - intra["dt"]).days) if ref_dt is not None else trade_row["lag_days"]
            trade_row["latest_display"] = f"{trade_row['latest_display']} ({intra['ptype']}: {_fmt_val(intra['bal_bn'], 'usd_b')})"

    flash_m = _extract_monthly_flash(flash_df)
    if flash_m.empty or "semiconductor_usd_mn" not in flash_m.columns:
        semi_row = _unavailable_row("Semiconductor Exports", "Monthly", "Flash")
    else:
        semi = pd.to_numeric(flash_m["semiconductor_usd_mn"], errors="coerce").dropna() / 1000.0
        semi = semi[semi > 0]
        override = None
        if not semi.empty and "total_export_usd_mn" in flash_m.columns:
            tot_exp = pd.to_numeric(flash_m.loc[semi.index[-1], "total_export_usd_mn"], errors="coerce")
            if _is_finite(tot_exp) and float(tot_exp) > 0:
                share = (float(semi.iloc[-1]) * 1000.0 / float(tot_exp)) * 100.0
                override = f"{_fmt_val(float(semi.iloc[-1]), 'usd_b')} ({share:.0f}%)"
        semi_row = _monthly_row("Semiconductor Exports", semi, "Flash", ref_dt, latest_override=override)
        # Annotate if a strictly newer intra-month release (e.g. 20D/10D) has published semiconductor USD value
        if not semi.empty and flash_df is not None and not flash_df.empty and "period_type" in flash_df.columns:
            semi_m_per = pd.Timestamp(semi.index[-1]).to_period("M")
            f_sub = flash_df[flash_df["period_type"].astype(str).str.upper().isin(("10D", "20D"))].copy()
            f_dts = _extract_dates(f_sub) if not f_sub.empty else None
            if f_dts is not None:
                f_sub["_dt"] = f_dts
                f_sub["_semi"] = pd.to_numeric(f_sub.get("semiconductor_usd_mn"), errors="coerce")
                f_sub = f_sub[(f_sub["_dt"].notna()) & (f_sub["_dt"].dt.to_period("M") > semi_m_per) & (f_sub["_semi"] > 0)].sort_values("_dt")
                if not f_sub.empty:
                    sr = f_sub.iloc[-1]
                    spt = str(sr["period_type"]).strip().upper()
                    sdt = pd.Timestamp(sr["_dt"]).normalize()
                    sbn = float(sr["_semi"]) / 1000.0
                    semi_row["data_thru"] = f"{pd.Timestamp(semi.index[-1]).strftime('%Y-%m')} (+{sdt.strftime('%m/%d')} {spt})"
                    semi_row["lag_days"] = int((ref_dt - sdt).days) if ref_dt is not None else semi_row["lag_days"]
                    semi_row["latest_display"] = f"{semi_row['latest_display']} · {spt}: {_fmt_val(sbn, 'usd_b')}"
    return [trade_row, semi_row]


def build_pit_availability_matrix(
    datasets: Mapping[str, pd.DataFrame | None],
    as_of: date | str | None = None,
    usdkrw_spot: float | None = None,
) -> pd.DataFrame:
    """Build the 11-pillar Korea FX flow PIT availability & trend matrix."""
    cutoff = _normalize_as_of(as_of)
    sliced = {k: slice_as_of(v, cutoff) for k, v in datasets.items()}
    all_dts = [d for d in (_max_date(df) for df in sliced.values()) if d is not None]
    ref_dt = cutoff if cutoff is not None else max([pd.Timestamp.today().normalize(), *all_dts])

    b_ser = _bpm6_derived_bn(sliced.get("bpm6", pd.DataFrame()))
    rows = [
        _monthly_row("Current Account", b_ser["ca"], "Official Final", ref_dt),
        _monthly_row("Basic Balance", b_ser["basic"], "Official Final", ref_dt),
        _monthly_row("Broad Basic Balance", b_ser["broad"], "Official Final", ref_dt),
        _monthly_row("Resident PI Outflow", b_ser["pi_out"], "Official Final", ref_dt),
        _monthly_row("Foreign PI Inflow", b_ser["pi_in"], "Official Final", ref_dt),
        *_customs_and_semi_rows(sliced.get("customs_hist", pd.DataFrame()), sliced.get("customs_flash", pd.DataFrame()), ref_dt),
        _stock_mom_row("FX Reserves", sliced.get("reserves", pd.DataFrame()), "total_usd_mn", ref_dt, unit="usd_b"),
        # Rising onshore FX deposits = unconverted exporter USD withheld from KRW spot (-trend_sign)
        _stock_mom_row("Onshore FX Deposits", sliced.get("fx_deposits", pd.DataFrame()), "fx_deposits_krw_bn", ref_dt, unit="krw_t", trend_sign=-1.0),
    ]

    krx_bn = _combined_krx_daily_bn(sliced.get("krx_kospi"), sliced.get("krx_kosdaq"))
    if _is_finite(usdkrw_spot) and float(usdkrw_spot) > 0:  # type: ignore[arg-type]
        rows.append(_daily_row("KRX Foreign Equity", krx_bn / float(usdkrw_spot), ref_dt, unit="usd_b"))  # type: ignore[arg-type]
    else:
        rows.append(_daily_row("KRX Foreign Equity", krx_bn / 1000.0, ref_dt, unit="krw_t"))

    seibro_fx_bn = -_resolve_daily_seibro_mn(sliced.get("seibro")) / 1000.0
    rows.append(_daily_row("KSD SEIBRO Outbound", seibro_fx_bn, ref_dt, unit="usd_b"))
    return pd.DataFrame(rows, columns=_MATRIX_COLUMNS)


# ---------------------------------------------------------------------------
# Public API: Institutional Dual-Axis Plotly Figures
# ---------------------------------------------------------------------------


def _apply_dark_theme(
    fig: go.Figure,
    title: str,
    y_title: str,
    y2_title: str = "",
    invert_y2: bool = False,
    height: int = 370,
) -> go.Figure:
    """Apply institutional dark Plotly styling consistent with Korea Flows tab."""
    has_title = bool(title and str(title).strip())
    fig.update_layout(
        title=dict(text=title, x=0.01, y=0.97, xanchor="left", font=dict(size=12.5, color=_TEXT_MAIN)) if has_title else None,
        template="plotly_dark",
        paper_bgcolor=_BG_DARK,
        plot_bgcolor=_BG_DARK,
        height=height,
        margin=dict(l=52, r=54 if y2_title else 18, t=38 if has_title else 16, b=88),
        hovermode="x unified",
        font=dict(family="Inter, Segoe UI, system-ui, sans-serif", size=10.8, color="#cfd6e3"),
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.18,
            xanchor="left",
            x=0.0,
            font=dict(size=10),
            bgcolor="rgba(0,0,0,0)",
            itemsizing="constant",
        ),
    )
    fig.update_xaxes(showgrid=True, gridcolor=_GRID_COLOR, zeroline=False)
    fig.update_yaxes(title_text=y_title, showgrid=True, gridcolor=_GRID_COLOR, zeroline=True, zerolinecolor="rgba(255,255,255,0.22)", secondary_y=False)
    if y2_title:
        fig.update_yaxes(
            title_text=y2_title,
            showgrid=False,
            zeroline=False,
            autorange="reversed" if invert_y2 else True,
            secondary_y=True,
        )
    return fig


def _empty_figure(title: str, message: str) -> go.Figure:
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    _apply_dark_theme(fig, title, "USD Bn")
    fig.add_annotation(
        text=message,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        font=dict(size=12, color=_TEXT_MUTED),
    )
    return fig


def _monthly_post_bop_series(ser: pd.Series, bop_max_per: pd.Period | None) -> pd.Series:
    """Aggregate a daily Series to monthly sums strictly after bop_max_per."""
    empty_dt = pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    if ser.empty:
        return empty_dt
    grouped = ser.groupby(ser.index.to_period("M")).sum()
    if bop_max_per is not None:
        grouped = grouped[grouped.index > bop_max_per]
    if grouped.empty:
        return empty_dt
    grouped.index = pd.DatetimeIndex(grouped.index.to_timestamp(how="end").normalize())
    return grouped.sort_index()


def _add_provisional_zone(fig: go.Figure, bop_max_dt: pd.Timestamp, post_max_dt: pd.Timestamp) -> None:
    """Draw dashed gold official BoP cutoff line and translucent provisional zone."""
    x0 = bop_max_dt.strftime("%Y-%m-%d")
    x1 = (post_max_dt + pd.Timedelta(days=15)).strftime("%Y-%m-%d")
    fig.add_shape(type="rect", x0=x0, x1=x1, y0=0, y1=1, yref="paper", fillcolor="rgba(255,212,59,0.08)", line_width=0, layer="below")
    fig.add_shape(type="line", x0=x0, x1=x0, y0=0, y1=1, yref="paper", line=dict(color=_C_GOLD, width=1.6, dash="dash"))
    fig.add_annotation(x=x0, y=0.99, yref="paper", text=f"Official BoP Cutoff: {bop_max_dt.strftime('%Y-%m')}", showarrow=False, xanchor="right", font=dict(size=9.5, color=_C_GOLD))
    fig.add_annotation(x=x1, y=0.93, yref="paper", text="Provisional / T+1 Proxy Zone", showarrow=False, xanchor="right", font=dict(size=9.5, color=_C_GOLD))


def _add_bridge_post_traces(
    fig: go.Figure,
    flash_s: pd.DataFrame,
    krx_bn: pd.Series,
    seibro_fx_bn: pd.Series,
    fx_rate: float | None,
    bop_max_per: pd.Period | None,
    h_cut: pd.Timestamp,
) -> list[pd.Timestamp]:
    """Add hatched post-BoP monthly proxy bars and return plotted timestamps."""
    plotted: list[pd.Timestamp] = []
    flash_m = _extract_monthly_flash(flash_s)
    latest_flash_m_dt: pd.Timestamp | None = None
    if not flash_m.empty and "trade_balance_usd_mn" in flash_m.columns:
        fb = pd.to_numeric(flash_m["trade_balance_usd_mn"], errors="coerce").dropna() / 1000.0
        latest_flash_m_dt = pd.Timestamp(fb.index.max()).normalize() if not fb.empty else None
        if bop_max_per is not None:
            fb = fb[fb.index.to_period("M") > bop_max_per]
        fb = fb[fb.index >= h_cut]
        if not fb.empty:
            fig.add_trace(go.Bar(x=fb.index, y=fb.values, name="Customs Flash Trade (USD Bn)", marker=dict(color=_C_GOLD, pattern=dict(shape="/", solidity=0.45))), secondary_y=False)
            plotted.append(pd.Timestamp(fb.index.max()))

    # Also bridge the latest intra-month 20D/10D customs flash when no full-month M exists yet
    after_dt = max([d for d in (latest_flash_m_dt, bop_max_per.to_timestamp(how="end").normalize() if bop_max_per is not None else None) if d is not None], default=None)
    intra = _latest_intramonth_flash(flash_s, after_dt)
    if intra is not None:
        m_end_ts = pd.Timestamp(intra["dt"].to_period("M").to_timestamp(how="end").normalize())
        if m_end_ts >= h_cut:
            lbl = f"{intra['dt'].strftime('%m/%d')} ({intra['ptype']})"
            fig.add_trace(
                go.Bar(
                    x=[m_end_ts],
                    y=[intra["bal_bn"]],
                    name=f"Customs {intra['ptype']} Flash (USD Bn)",
                    marker=dict(color="#ffa94d", pattern=dict(shape=".", solidity=0.45)),
                    customdata=[lbl],
                    hovertemplate="<b>KCS %{customdata}</b><br>Trade Balance: $%{y:,.2f}B<extra></extra>",
                ),
                secondary_y=False,
            )
            plotted.append(m_end_ts)

    if fx_rate is not None and not krx_bn.empty:
        km = _monthly_post_bop_series(krx_bn / fx_rate, bop_max_per)
        if not km.empty:
            km = km[km.index >= h_cut]
        if not km.empty:
            fig.add_trace(go.Bar(x=km.index, y=km.values, name="KRX Foreign Equity (USD Bn)", marker=dict(color=_C_CYAN, pattern=dict(shape="\\", solidity=0.45))), secondary_y=False)
            plotted.append(pd.Timestamp(km.index.max()))

    sm = _monthly_post_bop_series(seibro_fx_bn, bop_max_per)
    if not sm.empty:
        sm = sm[sm.index >= h_cut]
    if not sm.empty:
        fig.add_trace(go.Bar(x=sm.index, y=sm.values, name="SEIBRO Resident FX (USD Bn)", marker=dict(color=_C_ORANGE, pattern=dict(shape="x", solidity=0.45))), secondary_y=False)
        plotted.append(pd.Timestamp(sm.index.max()))
    return plotted


def _add_usdkrw_overlay(fig: go.Figure, fx_s: pd.DataFrame, h_cut: pd.Timestamp) -> None:
    """Plot inverted USD/KRW line on secondary y-axis when available."""
    if fx_s.empty or "usdkrw" not in fx_s.columns:
        return
    fx_idx = _extract_dates(fx_s)
    if fx_idx is None:
        return
    fxs = pd.Series(pd.to_numeric(fx_s["usdkrw"], errors="coerce").to_numpy(dtype=float), index=fx_idx).dropna().sort_index()
    fxs = fxs[fxs.index >= h_cut]
    if not fxs.empty:
        fig.add_trace(go.Scatter(x=fxs.index, y=fxs.values, name="USD/KRW (Inv., RHS)", mode="lines", line=dict(color="#ffffff", width=1.8, dash="dot")), secondary_y=True)


def build_pit_flow_bridge_figure(
    bpm6_piv: pd.DataFrame,
    customs_flash_df: pd.DataFrame,
    krx_kospi_df: pd.DataFrame,
    krx_kosdaq_df: pd.DataFrame,
    seibro_df: pd.DataFrame,
    usdkrw_m: pd.DataFrame,
    *,
    as_of: date | str | None = None,
    usdkrw_spot: float | None = None,
    horizon: str = "2Y",
) -> go.Figure:
    """Build dual-zone official BPM6 + post-BoP hatched proxy bridge vs inverted USD/KRW."""
    cutoff = _normalize_as_of(as_of)
    b_ser = _bpm6_derived_bn(slice_as_of(bpm6_piv, cutoff))
    flash_s = slice_as_of(customs_flash_df, cutoff)
    krx_bn = _combined_krx_daily_bn(slice_as_of(krx_kospi_df, cutoff), slice_as_of(krx_kosdaq_df, cutoff))
    sei_fx = -_resolve_daily_seibro_mn(slice_as_of(seibro_df, cutoff)) / 1000.0
    fx_s = slice_as_of(usdkrw_m, cutoff)

    bop_max_dt = pd.Timestamp(b_ser["ca"].index.max()).normalize() if not b_ser["ca"].empty else None
    bop_max_per = bop_max_dt.to_period("M") if bop_max_dt is not None else None
    candidates = [d for d in (bop_max_dt, _max_date(flash_s), _max_date(fx_s), pd.Timestamp(krx_bn.index.max()) if not krx_bn.empty else None, pd.Timestamp(sei_fx.index.max()) if not sei_fx.empty else None) if d is not None]
    if not candidates:
        return _empty_figure("PIT Korea FX Flow Bridge (Official vs. Provisional)", "No Korea flow data available as of selected cutoff.")

    h_cut = _horizon_cutoff(max(candidates), horizon)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if not b_ser["ca"].empty:
        ca_roll3 = b_ser["ca"].rolling(3, min_periods=1).mean()
        ca_v, bb_v, r3_v = b_ser["ca"][b_ser["ca"].index >= h_cut], b_ser["broad"][b_ser["broad"].index >= h_cut], ca_roll3[ca_roll3.index >= h_cut]
        fig.add_trace(go.Bar(x=ca_v.index, y=ca_v.values, name="Current Account", marker_color=_C_GREEN), secondary_y=False)
        fig.add_trace(go.Bar(x=bb_v.index, y=bb_v.values, name="Broad Basic Balance", marker_color=_C_BLUE), secondary_y=False)
        fig.add_trace(go.Scatter(x=r3_v.index, y=r3_v.values, name="3M Rolling CA Trend", mode="lines", line=dict(color=_C_GOLD, width=2.2)), secondary_y=False)

    post_dts = _add_bridge_post_traces(fig, flash_s, krx_bn, sei_fx, _resolve_fx_rate(usdkrw_spot, fx_s), bop_max_per, h_cut)
    if bop_max_dt is not None and post_dts:
        _add_provisional_zone(fig, bop_max_dt, max(post_dts))
    _add_usdkrw_overlay(fig, fx_s, h_cut)
    fig.update_layout(barmode="group")
    tag = cutoff.strftime("%Y-%m-%d") if cutoff is not None else "Latest Live"
    return _apply_dark_theme(fig, f"PIT Korea FX Flow Bridge — As-Of {tag} (USD Bn)", "USD Bn (+ = +KRW)", "USD/KRW (Inv.)", invert_y2=True)


def _add_export_breakdown_traces(fig: go.Figure, vis: pd.DataFrame) -> None:
    """Add stacked Semi vs Ex-Semi export bars, or Total Exports/Imports lines."""
    has_semi = "semiconductor_usd_mn" in vis.columns and vis["semiconductor_usd_mn"].notna().any()
    if has_semi and "total_export_usd_mn" in vis.columns:
        semi_df = vis.dropna(subset=["semiconductor_usd_mn", "total_export_usd_mn"])
        semi_bn = pd.to_numeric(semi_df["semiconductor_usd_mn"], errors="coerce") / 1000.0
        tot_bn = pd.to_numeric(semi_df["total_export_usd_mn"], errors="coerce") / 1000.0
        ex_semi = (tot_bn - semi_bn).clip(lower=0.0)
        fig.add_trace(go.Bar(x=semi_df.index, y=semi_bn.values, name="Semiconductor Exports", offsetgroup="exp", marker_color=_C_BLUE, opacity=0.72), secondary_y=False)
        fig.add_trace(go.Bar(x=semi_df.index, y=ex_semi.values, base=semi_bn.values, name="Ex-Semi Exports", offsetgroup="exp", marker_color=_C_GRAY, opacity=0.55), secondary_y=False)
        return
    if "total_export_usd_mn" in vis.columns:
        fig.add_trace(go.Scatter(x=vis.index, y=pd.to_numeric(vis["total_export_usd_mn"], errors="coerce") / 1000.0, name="Total Exports", line=dict(color=_C_BLUE, width=1.8)), secondary_y=False)
    if "total_import_usd_mn" in vis.columns:
        fig.add_trace(go.Scatter(x=vis.index, y=pd.to_numeric(vis["total_import_usd_mn"], errors="coerce") / 1000.0, name="Total Imports", line=dict(color=_C_RED, width=1.6, dash="dash")), secondary_y=False)


def build_industrial_trade_trend_figure(
    customs_hist_df: pd.DataFrame,
    customs_flash_df: pd.DataFrame,
    tot_df: pd.DataFrame,
    *,
    as_of: date | str | None = None,
    horizon: str = "2Y",
) -> go.Figure:
    """Build Industrial Export / Semiconductor Flow Trend vs Net Barter TOT (403Y005)."""
    cutoff = _normalize_as_of(as_of)
    merged = _merge_monthly_customs(slice_as_of(customs_hist_df, cutoff), slice_as_of(customs_flash_df, cutoff))
    tot_s = slice_as_of(tot_df, cutoff)
    dts = [d for d in (pd.Timestamp(merged.index.max()) if not merged.empty else None, _max_date(tot_s)) if d is not None]
    if not dts:
        return _empty_figure("Industrial Export & Semiconductor Flow Trend", "No trade or Terms of Trade data available as of selected cutoff.")

    h_cut = _horizon_cutoff(max(dts), horizon)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if not merged.empty and "trade_balance_usd_mn" in merged.columns:
        merged["tb_bn"] = pd.to_numeric(merged["trade_balance_usd_mn"], errors="coerce") / 1000.0
        merged["tb_r3"] = merged["tb_bn"].rolling(3, min_periods=1).mean()
        vis = merged[merged.index >= h_cut]
        fin, fls = vis[~vis["is_flash"]], vis[vis["is_flash"]]
        if not fin.empty:
            fig.add_trace(go.Bar(x=fin.index, y=fin["tb_bn"], name="Trade Balance (Final)", offsetgroup="bal", marker_color=_C_GREEN), secondary_y=False)
        if not fls.empty:
            fig.add_trace(go.Bar(x=fls.index, y=fls["tb_bn"], name="Trade Balance (Flash)", offsetgroup="bal", marker=dict(color=_C_GOLD, pattern=dict(shape="/", solidity=0.45))), secondary_y=False)
        fig.add_trace(go.Scatter(x=vis.index, y=vis["tb_r3"], name="3M Rolling Trend", mode="lines", line=dict(color="#ffffff", width=2.2)), secondary_y=False)
        _add_export_breakdown_traces(fig, vis)

    if not tot_s.empty and "net_barter_tot" in tot_s.columns:
        t_idx = _extract_dates(tot_s)
        if t_idx is not None:
            ts = pd.Series(pd.to_numeric(tot_s["net_barter_tot"], errors="coerce").to_numpy(dtype=float), index=t_idx).dropna().sort_index()
            ts = ts[ts.index >= h_cut]
            if not ts.empty:
                fig.add_trace(go.Scatter(x=ts.index, y=ts.values, name="Net Barter TOT (403Y005)", mode="lines+markers", marker=dict(size=3.5), line=dict(color=_C_CYAN, width=2.0)), secondary_y=True)

    fig.update_layout(barmode="group")
    tag = cutoff.strftime("%Y-%m-%d") if cutoff is not None else "Latest Live"
    return _apply_dark_theme(fig, f"Industrial Export & Semi Trend — As-Of {tag} (USD Bn)", "USD Bn", "Net Barter TOT (2020=100)")


# ---------------------------------------------------------------------------
# Public API: Composed Dash Panel
# ---------------------------------------------------------------------------


def _render_badge(text: str, color_key: str) -> html.Span:
    bg, fg, bd = _BADGE_STYLES.get(color_key, _BADGE_STYLES["secondary"])
    return html.Span(
        text,
        className="me-1 mb-1",
        style={
            "display": "inline-block",
            "padding": "2px 7px",
            "fontSize": "10px",
            "fontWeight": "700",
            "letterSpacing": "0.04em",
            "borderRadius": "4px",
            "backgroundColor": bg,
            "color": fg,
            "border": f"1px solid {bd}",
            "textTransform": "uppercase",
        },
    )


_PANEL_TABLE_COLS: tuple[tuple[str, str], ...] = (
    ("pillar", "Flow Pillar"),
    ("frequency", "Freq"),
    ("vintage", "Vintage"),
    ("data_thru", "Data Thru"),
    ("lag_days", "Lag"),
    ("latest_display", "Latest"),
    ("delta_display", "Delta / 5D"),
    ("trend_3m_display", "3M / 5D Trend"),
    ("trend_12m_or_z_display", "12M / 20D (Z)"),
    ("trend_signal", "Trend Signal"),
)
_PANEL_LEFT_COLS: list[str] = ["Flow Pillar", "Freq", "Vintage", "Data Thru", "Trend Signal"]


def _format_panel_table(matrix_df: pd.DataFrame) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[dict[str, Any]]]:
    """Build dot-free records, column specs, and conditional signal styles."""
    records: list[dict[str, Any]] = []
    for rec in matrix_df.to_dict("records"):
        lag = rec.get("lag_days")
        row: dict[str, Any] = {}
        for src, label in _PANEL_TABLE_COLS:
            row[label] = (f"{int(lag)}d" if _is_finite(lag) else "N/A") if src == "lag_days" else rec.get(src, "N/A")
        records.append(row)
    columns = [{"id": label, "name": label} for _, label in _PANEL_TABLE_COLS]
    cond = [
        {"if": {"column_id": "Trend Signal", "filter_query": f'{{Trend Signal}} = "{lbl}"'}, "color": clr, "fontWeight": "700"}
        for lbl, clr in _TREND_PALETTE.items()
    ]
    cond.append({"if": {"row_index": "odd"}, "backgroundColor": _BG_CARD})
    return records, columns, cond


def _resolve_table_builder(table_builder: Callable[..., Any] | None) -> Callable[..., Any] | None:
    """Return explicit table_builder or lazily import AG Grid ``_styled_table``."""
    if table_builder is not None:
        return table_builder
    try:
        from src.dash_app.tabs.korea_flows_views import _styled_table
        return _styled_table
    except Exception as exc:
        logger.debug("Lazy import of _styled_table failed; falling back to DataTable: %s", exc)
        return None


def _build_matrix_datatable(
    records: list[dict[str, Any]],
    columns: list[dict[str, str]],
    cond: list[dict[str, Any]],
) -> dash_table.DataTable:
    """Fallback horizontally scrollable DataTable used only when AG Grid is unavailable."""
    return dash_table.DataTable(
        data=records,
        columns=columns,
        style_table={"overflowX": "auto", "border": f"1px solid {_GRID_COLOR}", "borderRadius": "6px"},
        style_header={"backgroundColor": _BG_HDR, "color": _TEXT_MAIN, "fontWeight": "700", "fontSize": "11px", "border": f"1px solid {_GRID_COLOR}", "whiteSpace": "nowrap"},
        style_cell={"backgroundColor": _BG_DARK, "color": _TEXT_MAIN, "fontSize": "11.5px", "padding": "6px 9px", "border": f"1px solid {_GRID_COLOR}", "fontFamily": "JetBrains Mono, Consolas, monospace", "whiteSpace": "nowrap", "textAlign": "right"},
        style_cell_conditional=[{"if": {"column_id": c}, "textAlign": "left", "fontFamily": "Inter, Segoe UI, sans-serif"} for c in _PANEL_LEFT_COLS],
        style_data_conditional=cond,
        sort_action="native",
    )


def _render_matrix_table(
    matrix_df: pd.DataFrame,
    table_builder: Callable[..., Any] | None,
    *,
    grid_id: str | None = None,
) -> Any:
    """Render matrix with AG Grid (_styled_table) when available (legacyDt: 0)."""
    records, columns, cond = _format_panel_table(matrix_df)
    builder = _resolve_table_builder(table_builder)
    if builder is not None:
        kwargs: dict[str, Any] = {
            "left_cols": _PANEL_LEFT_COLS,
            "cond_styles": cond,
            "col_widths": {
                "Flow Pillar": "156px",
                "Freq": "66px",
                "Vintage": "104px",
                "Data Thru": "144px",
                "Lag": "46px",
                "Latest": "204px",
                "Delta / 5D": "86px",
                "3M / 5D Trend": "90px",
                "12M / 20D (Z)": "110px",
                "Trend Signal": "162px",
            },
        }
        try:
            import inspect
            sig = inspect.signature(builder)
            if "grid_id" in sig.parameters and grid_id:
                kwargs["grid_id"] = grid_id
            if "compact" in sig.parameters:
                kwargs["compact"] = True
        except Exception:
            pass
        return builder(
            records,
            columns,
            **{
                **kwargs,
                **({"fit_cols": False} if "fit_cols" in inspect.signature(builder).parameters else {}),
                "col_widths": {
                    "Flow Pillar": "166px",
                    "Freq": "62px",
                    "Vintage": "106px",
                    "Data Thru": "152px",
                    "Lag": "46px",
                    "Latest": "224px",
                    "Delta / 5D": "96px",
                    "3M / 5D Trend": "110px",
                    "12M / 20D (Z)": "124px",
                    "Trend Signal": "158px",
                },
            },
        )
    return _build_matrix_datatable(records, columns, cond)


def build_pit_trend_panel(
    datasets: Mapping[str, pd.DataFrame | None],
    *,
    as_of: date | str | pd.Timestamp | None = None,
    usdkrw_spot: float | None = None,
    horizon: str = "2Y",
    table_builder: Callable[..., Any] | None = None,
    show_badges: bool = True,
    grid_id: str | None = None,
) -> html.Div:
    """Render the complete PIT Data-Availability matrix (AG Grid) and side-by-side trend figures."""
    cutoff = _normalize_as_of(as_of)
    cutoff_lbl = cutoff.strftime("%Y-%m-%d") if cutoff is not None else "Latest Live (All Released)"
    badges = compute_dynamic_freshness_badges(datasets, as_of=cutoff)
    matrix_df = build_pit_availability_matrix(datasets, as_of=cutoff, usdkrw_spot=usdkrw_spot)
    fig_bridge = build_pit_flow_bridge_figure(
        datasets.get("bpm6"), datasets.get("customs_flash"), datasets.get("krx_kospi"),
        datasets.get("krx_kosdaq"), datasets.get("seibro"), datasets.get("usdkrw_m"),
        as_of=cutoff, usdkrw_spot=usdkrw_spot, horizon=horizon,
    )
    fig_trade = build_industrial_trade_trend_figure(
        datasets.get("customs_hist"), datasets.get("customs_flash"), datasets.get("tot"),
        as_of=cutoff, horizon=horizon,
    )
    caption = (
        f"As-Of Cutoff: {cutoff_lbl} · Strict Point-in-Time slicing — "
        "zero future releases, zero hardcoded fallbacks, and zero forward-fills. "
        "Click any Flow Pillar row to jump to its detail tab."
    )
    blocks: list[Any] = []
    if show_badges:
        blocks.append(html.Div([_render_badge(txt, clr) for txt, clr in badges], className="d-flex flex-wrap align-items-center mb-2"))
    blocks.extend([
        html.Small(caption, className="d-block mb-2", style={"color": _TEXT_MUTED, "fontSize": "11px"}),
        html.Div(_render_matrix_table(matrix_df, table_builder, grid_id=grid_id), className="mb-3"),
        dbc.Row(
            [
                dbc.Col(dcc.Graph(figure=fig_bridge, config={"displayModeBar": False}), lg=6, xs=12),
                dbc.Col(dcc.Graph(figure=fig_trade, config={"displayModeBar": False}), lg=6, xs=12),
            ],
            className="g-3",
        ),
    ])
    return html.Div(
        blocks,
        style={"backgroundColor": _BG_DARK, "border": f"1px solid {_GRID_COLOR}", "borderRadius": "8px", "padding": "10px"},
    )

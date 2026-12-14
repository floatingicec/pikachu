"""FX intraday microstructure loader, volume estimator, and analytics engine.

Provides deterministic microstructure metrics over canonical intraday OHLC/volume
bars from MariaDB ``minute_prices`` (``market.intraday.recent``). Supports:

1. Priority 1 (``volume_mode='reported'``): Reported intraday volume / Bloomberg
   tick count when positive volume observations exist.
2. Priority 2 (``volume_mode='estimated_ohlc'``): Garman-Klass / Parkinson
   intraday OHLC range-return activity index when OTC FX bars have real OHLC
   prices with ``volume <= 0``.

Strictly enforces the Zero-Mock Policy: fails closed when no real intraday
bars exist for any candidate symbol.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_REPORTED_VOLUME_LABEL = "Reported Volume / Tick Count (Unified DAO: minute_prices)"
_ESTIMATED_OHLC_LABEL = "Estimated Volume (OHLC Garman-Klass Activity)"
_GK_COEFF = 2.0 * float(np.log(2.0)) - 1.0


def intraday_symbol_candidates(pair: str) -> tuple[str, ...]:
    """Return ordered canonical intraday symbol candidates for an FX pair."""
    raw = str(pair or "").strip()
    if not raw:
        raise ValueError("FX pair must be a non-empty string.")
    clean_pair = raw.replace(" Curncy", "").strip().upper()
    candidates = [f"{clean_pair} Curncy"]
    if clean_pair in {"XAUUSD", "XAGUSD", "XAU", "XAG"}:
        candidates.append(f"{clean_pair[:3]} Curncy")
    elif clean_pair.startswith("USD") and len(clean_pair) >= 6:
        candidates.append(f"{clean_pair[3:]} Curncy")
    elif clean_pair.endswith("USD") and len(clean_pair) >= 6:
        candidates.append(f"{clean_pair[:-3]} Curncy")
    if clean_pair in {"USDCNH", "USDCNY", "CNH", "CNY"}:
        candidates.extend(["USDCNH Curncy", "CNH Curncy", "USDCNY Curncy"])
    if raw.upper().endswith("CURNCY"):
        candidates.insert(0, raw)
    return tuple(dict.fromkeys(candidates))


def _extract_usable_frame(result: Any) -> pd.DataFrame:
    if hasattr(result, "require_usable"):
        return result.require_usable()
    if hasattr(result, "data") and result.data is not None:
        return result.data
    if isinstance(result, pd.DataFrame):
        return result
    return pd.DataFrame()


def _infer_bar_interval(index: pd.DatetimeIndex) -> tuple[float | None, str]:
    """Infer typical intraday bar spacing from positive timestamp deltas."""
    if len(index) < 2:
        return None, "unknown"
    diffs_min = index.to_series().diff().dt.total_seconds().dropna() / 60.0
    pos = diffs_min[diffs_min > 0]
    if pos.empty:
        return None, "unknown"
    median_min = float(pos.median())
    rounded = int(round(median_min))
    if abs(median_min - rounded) < 0.05 and rounded >= 1:
        if rounded >= 60 and rounded % 60 == 0:
            return float(rounded), f"{rounded // 60}h"
        return float(rounded), f"{rounded}m"
    return round(median_min, 2), f"{median_min:.1f}m"


def _strip_tz(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.tz_localize(None) if ts.tzinfo is not None else ts


def load_intraday_microstructure_data(
    pair: str,
    lookback_days: int = 30,
    *,
    data_access: Any = None,
    now: Any = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load real canonical intraday bars for ``pair`` via ``market.intraday.recent``.

    When the latest real bar predates ``now`` (for example, on weekends or against
    a historical snapshot), the ``lookback_days`` window is anchored to the latest
    available real bar timestamp rather than returning an empty weekend slice.
    Fails closed with ``RuntimeError`` when no real intraday bars exist.
    """
    if data_access is None:
        from src.data import dao

        data_access = dao

    lookback_days = int(lookback_days or 30)
    if not 1 <= lookback_days <= 90:
        raise ValueError("Lookback days must be between 1 and 90.")

    requested_end = _strip_tz(pd.Timestamp(now if now is not None else pd.Timestamp.now()))
    limit = min(100_000, max(10_000, lookback_days * 24 * 60))
    last_error: Exception | None = None

    for symbol in intraday_symbol_candidates(pair):
        try:
            raw_res = data_access.datasets.load(
                "market.intraday.recent",
                filters={"symbol": symbol, "limit": limit},
            )
            frame = _extract_usable_frame(raw_res)
            required = {"trade_time", "close_price"}
            missing = sorted(required.difference(frame.columns))
            if missing:
                raise RuntimeError(
                    "Canonical intraday data is missing required columns: " + ", ".join(missing)
                )

            cols = ["trade_time", "close_price"]
            for opt in ("open_price", "high_price", "low_price", "volume"):
                if opt in frame.columns:
                    cols.append(opt)

            norm = frame.loc[:, cols].copy()
            norm["trade_time"] = pd.to_datetime(norm["trade_time"], errors="coerce")
            if getattr(norm["trade_time"].dt, "tz", None) is not None:
                norm["trade_time"] = norm["trade_time"].dt.tz_localize(None)

            for num_col in [c for c in cols if c != "trade_time"]:
                norm[num_col] = pd.to_numeric(norm[num_col], errors="coerce")

            if "volume" not in norm.columns:
                norm["volume"] = 0.0
            else:
                norm["volume"] = norm["volume"].fillna(0.0)

            norm = norm.dropna(subset=["trade_time", "close_price"])
            norm = norm[norm["close_price"] > 0]
            norm = norm.sort_values("trade_time").drop_duplicates(subset=["trade_time"], keep="last")
            if norm.empty:
                raise RuntimeError(f"No canonical intraday observations are available for {symbol}.")

            eligible = norm[norm["trade_time"] <= requested_end]
            if eligible.empty:
                if now is None:
                    eligible = norm
                else:
                    raise RuntimeError(
                        f"No canonical intraday observations exist at or before {requested_end} for {symbol}."
                    )

            window_end = pd.Timestamp(eligible["trade_time"].max())
            window_start = window_end - pd.Timedelta(days=lookback_days)
            windowed = eligible[eligible["trade_time"].between(window_start, window_end)].copy()
            if windowed.empty:
                raise RuntimeError(f"No canonical intraday observations are available for {symbol}.")

            indexed = windowed.set_index("trade_time").rename_axis("datetime")
            interval_min, interval_label = _infer_bar_interval(indexed.index)
            stale_hours = max(0.0, float((requested_end - window_end).total_seconds() / 3600.0))

            meta: dict[str, Any] = {
                "pair": str(pair).replace(" Curncy", "").strip().upper(),
                "symbol": symbol,
                "source_name": "Unified DAO: market.intraday.recent",
                "window_start": pd.Timestamp(indexed.index.min()),
                "window_end": window_end,
                "requested_end": requested_end,
                "stale_hours": round(stale_hours, 2),
                "is_stale_or_weekend": bool(stale_hours > 1.0),
                "bar_count": int(len(indexed)),
                "bar_interval_minutes": interval_min,
                "bar_interval_label": interval_label,
            }
            return indexed, meta
        except Exception as exc:
            last_error = exc

    raise RuntimeError(f"Canonical intraday data is unavailable: {last_error}")


def estimate_intraday_volume(df: pd.DataFrame) -> tuple[pd.Series, dict[str, Any]]:
    """Resolve reported volume/tick count or estimate activity from real OHLC bars.

    Priority 1: When ``volume`` has positive sum, returns clipped positive reported
    volume directly (``volume_mode='reported'``).
    Priority 2: When ``volume <= 0`` and real OHLC bars exist, computes Garman-Klass
    intraday variance floored by close-to-close squared returns when ``H == L`` or
    ``gk_var <= 0``, converted to bps activity ``sqrt(max(gk_var, ret^2, 0)) * 1e4``
    and scaled so the mean active bar equals ``100.0`` (``volume_mode='estimated_ohlc'``).
    """
    if df is None or df.empty:
        raise RuntimeError("Canonical intraday DataFrame is empty.")

    if "volume" in df.columns:
        rep = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).clip(lower=0.0)
        if float(rep.sum()) > 0.0:
            return rep.astype(float), {
                "volume_mode": "reported",
                "volume_source_label": _REPORTED_VOLUME_LABEL,
                "raw_volume_sum": float(rep.sum()),
                "scale_factor": 1.0,
            }

    ohlc_cols = ("open_price", "high_price", "low_price", "close_price")
    missing_ohlc = [c for c in ohlc_cols if c not in df.columns]
    if missing_ohlc:
        raise RuntimeError(
            "Canonical intraday volume is unavailable and OHLC columns are missing for estimation: "
            + ", ".join(missing_ohlc)
        )

    o = pd.to_numeric(df["open_price"], errors="coerce")
    h = pd.to_numeric(df["high_price"], errors="coerce")
    l = pd.to_numeric(df["low_price"], errors="coerce")
    c = pd.to_numeric(df["close_price"], errors="coerce")

    valid_ohlc = (o > 0) & (h > 0) & (l > 0) & (c > 0)
    if not bool(valid_ohlc.any()):
        raise RuntimeError(
            "Canonical intraday volume is unavailable and no valid positive OHLC bars exist."
        )

    hi = np.maximum(h.where(valid_ohlc, c), l.where(valid_ohlc, c))
    lo = np.minimum(h.where(valid_ohlc, c), l.where(valid_ohlc, c))
    o_safe = o.where(valid_ohlc, c)
    c_safe = c.where(c > 0, np.nan)

    log_hl = np.log(hi / lo).fillna(0.0)
    log_co = np.log(c_safe / o_safe).fillna(0.0)
    gk_var = 0.5 * (log_hl ** 2) - _GK_COEFF * (log_co ** 2)

    ret = np.log(c_safe / c_safe.shift(1)).fillna(0.0)
    ret_sq = ret ** 2

    eff_var = np.where((hi == lo) | (gk_var <= 0.0), np.maximum(gk_var, ret_sq), gk_var)
    bps_activity = pd.Series(
        np.sqrt(np.maximum(eff_var, 0.0)) * 1e4,
        index=df.index,
        dtype=float,
    ).fillna(0.0)

    active = bps_activity[bps_activity > 0.0]
    if active.empty:
        raise RuntimeError(
            "Canonical intraday volume and OHLC price-range activity are zero across all bars."
        )

    mean_active_bps = float(active.mean())
    scale_factor = 100.0 / mean_active_bps
    est_index = (bps_activity * scale_factor).astype(float)

    return est_index, {
        "volume_mode": "estimated_ohlc",
        "volume_source_label": _ESTIMATED_OHLC_LABEL,
        "mean_activity_bps": round(mean_active_bps, 4),
        "scale_factor": float(scale_factor),
    }


def _compute_price_volume_profile(
    prices: pd.Series,
    volumes: pd.Series,
    *,
    bins: int = 50,
) -> tuple[pd.DataFrame, float]:
    """Compute a 50-bin price volume profile resilient to zero/flat price ranges."""
    clean = pd.DataFrame({"price": prices.astype(float), "volume": volumes.astype(float)}).dropna()
    if clean.empty:
        raise RuntimeError("No valid observations available to construct Price Volume Profile.")

    px_min = float(clean["price"].min())
    px_max = float(clean["price"].max())

    if px_max <= px_min:
        pad = max(abs(px_min) * 1e-6, 1e-6)
        edges = np.linspace(px_min - pad, px_max + pad, bins + 1)
    else:
        edges = np.linspace(px_min, px_max, bins + 1)

    cut = pd.cut(clean["price"], bins=edges, include_lowest=True)
    grouped = clean.groupby(cut, observed=False)["volume"].sum()

    rows = []
    for interval, vol in grouped.items():
        rows.append(
            {
                "bin_low": float(interval.left),
                "bin_high": float(interval.right),
                "bin_mid": float(0.5 * (interval.left + interval.right)),
                "volume": float(vol),
            }
        )
    profile = pd.DataFrame(rows)

    if px_max <= px_min:
        poc_price = px_min
    else:
        poc_idx = profile["volume"].idxmax()
        poc_price = float(profile.loc[poc_idx, "bin_mid"])

    return profile, poc_price


def compute_microstructure_analytics(
    df: pd.DataFrame,
    lookback_days: int = 30,
    *,
    meta: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute FX microstructure analytics over real intraday bars."""
    if df is None or df.empty:
        raise RuntimeError("Canonical intraday DataFrame is empty.")
    if not isinstance(df.index, pd.DatetimeIndex):
        if "trade_time" in df.columns:
            work = df.copy()
            work["trade_time"] = pd.to_datetime(work["trade_time"], errors="coerce")
            work = work.dropna(subset=["trade_time"]).sort_values("trade_time").set_index("trade_time")
        else:
            raise ValueError("df must have a DatetimeIndex or a 'trade_time' column.")
    else:
        work = df.sort_index().copy()

    work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
    work = work.dropna(subset=["close_price"])
    work = work[work["close_price"] > 0]
    if work.empty:
        raise RuntimeError("No valid positive close_price observations exist.")

    eff_vol, vol_meta = estimate_intraday_volume(work)
    work["effective_volume"] = eff_vol

    df_weekdays = work[work.index.dayofweek < 5]
    df_active = df_weekdays if not df_weekdays.empty else work

    tod_series = df_active.groupby(df_active.index.time)["effective_volume"].agg(["mean", "count"])
    tod_series = tod_series.sort_index()
    tod_profile = pd.DataFrame(
        {
            "time_str": [t.strftime("%H:%M") for t in tod_series.index],
            "avg_volume": tod_series["mean"].astype(float).values,
            "bar_count": tod_series["count"].astype(int).values,
        }
    )
    peak_idx = int(tod_profile["avg_volume"].idxmax())
    peak_liquidity_window = str(tod_profile.loc[peak_idx, "time_str"])
    peak_liquidity_value = float(tod_profile.loc[peak_idx, "avg_volume"])

    cur_t = pd.Timestamp(df_active.index[-1])
    df_24h = df_active[df_active.index >= cur_t - pd.Timedelta(hours=24)]
    df_1w = df_active[df_active.index >= cur_t - pd.Timedelta(days=7)]

    current_spot = float(work["close_price"].iloc[-1])

    def _vwap(sub: pd.DataFrame) -> float:
        if sub.empty:
            return current_spot
        v_sum = float(sub["effective_volume"].sum())
        if v_sum > 0.0:
            return float((sub["close_price"] * sub["effective_volume"]).sum() / v_sum)
        return float(sub["close_price"].mean())

    vwap_24h = _vwap(df_24h)
    vwap_1w = _vwap(df_1w)

    volume_profile, poc_price = _compute_price_volume_profile(
        df_active["close_price"],
        df_active["effective_volume"],
        bins=50,
    )

    interval_min, interval_label = _infer_bar_interval(work.index)
    meta_dict = dict(meta or {})
    window_start = pd.Timestamp(meta_dict.get("window_start", work.index.min()))
    window_end = pd.Timestamp(meta_dict.get("window_end", work.index.max()))

    return {
        "pair": meta_dict.get("pair"),
        "symbol": meta_dict.get("symbol"),
        "data_source": meta_dict.get("source_name", "Unified DAO: market.intraday.recent"),
        "volume_mode": vol_meta["volume_mode"],
        "volume_source_label": vol_meta["volume_source_label"],
        "volume_meta": vol_meta,
        "lookback_days": int(lookback_days),
        "window_start": window_start,
        "window_end": window_end,
        "stale_hours": float(meta_dict.get("stale_hours", 0.0)),
        "is_stale_or_weekend": bool(meta_dict.get("is_stale_or_weekend", False)),
        "bar_count": int(len(work)),
        "weekday_bar_count": int(len(df_active)),
        "bar_interval_minutes": meta_dict.get("bar_interval_minutes", interval_min),
        "bar_interval_label": meta_dict.get("bar_interval_label", interval_label),
        "current_spot": current_spot,
        "vwap_24h": vwap_24h,
        "vwap_1w": vwap_1w,
        "poc_price": poc_price,
        "peak_liquidity_window": peak_liquidity_window,
        "peak_liquidity_value": peak_liquidity_value,
        "tod_profile": tod_profile,
        "volume_profile": volume_profile,
        "price_series_1w": df_1w.loc[:, ["close_price", "effective_volume"]].copy(),
        "df": work,
    }


__all__ = [
    "intraday_symbol_candidates",
    "load_intraday_microstructure_data",
    "estimate_intraday_volume",
    "compute_microstructure_analytics",
]

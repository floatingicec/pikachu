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

import datetime as dt
import logging
import time
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_REPORTED_VOLUME_LABEL = "Reported Volume / Tick Count (Unified DAO: minute_prices)"
_ESTIMATED_OHLC_LABEL = "Estimated Volume (OHLC Garman-Klass Activity)"
_GK_COEFF = 2.0 * float(np.log(2.0)) - 1.0
_REFRESH_COOLDOWN_SEC = 900.0  # 15 minutes per symbol
_LAST_REFRESH_ATTEMPT: dict[str, float] = {}

DEFAULT_INTRADAY_FX_SYMBOLS: tuple[str, ...] = (
    "EURUSD Curncy",
    "USDJPY Curncy",
    "GBPUSD Curncy",
    "AUDUSD Curncy",
    "USDCNH Curncy",
    "USDSGD Curncy",
    "USDKRW Curncy",
    "EURGBP Curncy",
    "AUDJPY Curncy",
    "EURAUD Curncy",
    "EURPLN Curncy",
    "EURHUF Curncy",
    "EURCZK Curncy",
    "EURRON Curncy",
    "XAUUSD Curncy",
    "USDCAD Curncy",
    "USDCHF Curncy",
    "NZDUSD Curncy",
    "EURJPY Curncy",
    "USDHKD Curncy",
)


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


def _is_fx_market_open(ts: pd.Timestamp) -> bool:
    """Approximate 24/5 FX market hours in Asia/Singapore (Mon 05:00 SGT -> Sat 06:00 SGT)."""
    wd = int(ts.weekday())
    hr = int(ts.hour)
    if wd == 6:  # Sunday
        return False
    if wd == 5 and hr >= 6:  # Saturday after NY close (05:00-06:00 SGT)
        return False
    if wd == 0 and hr < 5:  # Monday before Sydney open
        return False
    return True


def _staleness_threshold_hours(now_ts: pd.Timestamp) -> float:
    """Return staleness threshold (hours) before triggering a live Bloomberg delta refresh."""
    return 1.5 if _is_fx_market_open(now_ts) else 60.0


def refresh_intraday_minute_prices(
    symbols: Sequence[str] | str,
    *,
    barsize: int = 15,
    default_backfill_days: int = 14,
    max_chunk_days: int = 10,
    max_symbols: int = 20,
    timezone: str = "Asia/Singapore",
    force: bool = False,
    write_parquet: bool = True,
    intraday_store: Any = None,
    quota_governor: Any = None,
    data_access: Any = None,
) -> dict[str, Any]:
    """Delta-ingest live Bloomberg intraday OHLC/tick bars into MariaDB & Parquet.

    Protections:
    - Caps batch size at ``max_symbols`` (default 20) to prevent accidental bulk backfills.
    - Checks ``BloombergQuotaGovernor`` before querying ``api_bloomberg.bdbars`` so
      intraday refreshes cannot exhaust tight Bloomberg daily/monthly quotas.
    - Delta-fetches strictly from ``MAX(trade_time) - 2*barsize`` (checking both
      Parquet and MariaDB).
    - Mirrors ingested bars into Hive-partitioned Parquet (``IntradayBarStore``)
      and populates ``bar_size``, ``timezone``, and ``available_at`` metadata
      when those columns exist on ``minute_prices``.
    """
    from sqlalchemy import text

    from src.data.access.storage.intraday_parquet import (
        IntradayBarStore,
        ensure_minute_prices_columns,
        normalize_bar_size,
    )

    if isinstance(symbols, str):
        sym_list = [symbols]
    else:
        sym_list = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
    if not sym_list:
        return {"updated_rows": 0, "symbols": {}, "errors": {}, "parquet_rows": 0, "skipped_quota": []}

    truncated_symbols: list[str] = []
    if max_symbols is not None and max_symbols > 0 and len(sym_list) > int(max_symbols):
        truncated_symbols = sym_list[int(max_symbols):]
        sym_list = sym_list[:int(max_symbols)]
        logger.warning(
            "Intraday refresh capped at max_symbols=%d (deferred %d symbols).",
            int(max_symbols),
            len(truncated_symbols),
        )

    norm_bar = normalize_bar_size(int(barsize))
    if data_access is None:
        from src.data import dao
        data_access = dao

    gov = quota_governor
    if gov is None:
        try:
            from src.data.access.providers.bbg_quota import get_bloomberg_quota_governor
            gov = get_bloomberg_quota_governor()
        except Exception:
            gov = None

    pq_store = intraday_store if intraday_store is not None else (IntradayBarStore() if write_parquet else None)

    # Best-effort additive schema migration for metadata columns
    has_meta_cols = False
    try:
        with data_access.canonical_connection() as conn:
            eng = getattr(conn, "engine", None)
            if eng is not None:
                ensure_minute_prices_columns(eng)
            cols_res = conn.execute(text("SELECT * FROM minute_prices LIMIT 0")).keys()
            colset = {str(c).lower() for c in cols_res}
            has_meta_cols = {"bar_size", "timezone", "available_at"}.issubset(colset)
    except Exception:
        has_meta_cols = False

    now_mono = time.monotonic()
    now_local = dt.datetime.now()
    now_utc_naive = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    updated_total = 0
    parquet_total = 0
    per_sym: dict[str, int] = {}
    errors: dict[str, str] = {}
    skipped_quota: list[str] = []

    if has_meta_cols:
        upsert_sql = text(
            """
            INSERT INTO minute_prices
                (symbol, field, trade_time, open_price, high_price, low_price, close_price, volume, bar_size, timezone, available_at)
            VALUES
                (:symbol, 'OHLC', :trade_time, :open_price, :high_price, :low_price, :close_price, :volume, :bar_size, :timezone, :available_at)
            ON DUPLICATE KEY UPDATE
                trade_time = VALUES(trade_time),
                open_price = VALUES(open_price),
                high_price = VALUES(high_price),
                low_price = VALUES(low_price),
                close_price = VALUES(close_price),
                volume = VALUES(volume),
                bar_size = VALUES(bar_size),
                timezone = VALUES(timezone),
                available_at = VALUES(available_at)
            """
        )
    else:
        upsert_sql = text(
            """
            INSERT INTO minute_prices
                (symbol, field, trade_time, open_price, high_price, low_price, close_price, volume)
            VALUES
                (:symbol, 'OHLC', :trade_time, :open_price, :high_price, :low_price, :close_price, :volume)
            ON DUPLICATE KEY UPDATE
                trade_time = VALUES(trade_time),
                open_price = VALUES(open_price),
                high_price = VALUES(high_price),
                low_price = VALUES(low_price),
                close_price = VALUES(close_price),
                volume = VALUES(volume)
            """
        )

    for sym in sym_list:
        last_try = _LAST_REFRESH_ATTEMPT.get(sym, 0.0)
        if not force and (now_mono - last_try) < _REFRESH_COOLDOWN_SEC:
            per_sym[sym] = 0
            continue
        _LAST_REFRESH_ATTEMPT[sym] = now_mono

        if gov is not None and hasattr(gov, "check_budget"):
            allowed, reason = gov.check_budget([sym], 50, call_type="BDBARS")
            if not allowed:
                logger.warning("Intraday Bloomberg refresh skipped for %s (quota guard: %s)", sym, reason)
                skipped_quota.append(sym)
                errors[sym] = f"QUOTA_GUARD: {reason}"
                continue

        try:
            # 1. Inspect existing MAX(trade_time) in MariaDB minute_prices
            max_existing: dt.datetime | None = None
            with data_access.canonical_connection() as conn:
                row = conn.execute(
                    text("SELECT MAX(trade_time) FROM minute_prices WHERE symbol = :sym"),
                    {"sym": sym},
                ).fetchone()
                if row and row[0] is not None:
                    max_existing = pd.Timestamp(row[0]).to_pydatetime().replace(tzinfo=None)

            if max_existing is not None:
                start_dt = max(
                    now_local - dt.timedelta(days=max(default_backfill_days, 35)),
                    max_existing - dt.timedelta(minutes=barsize * 2),
                )
            else:
                start_dt = now_local - dt.timedelta(days=int(default_backfill_days))

            if start_dt >= now_local - dt.timedelta(minutes=barsize):
                per_sym[sym] = 0
                continue

            # 2. Fetch delta bars in safe chunks (<= max_chunk_days)
            frames: list[pd.DataFrame] = []
            cur_start = start_dt
            while cur_start < now_local:
                cur_end = min(now_local, cur_start + dt.timedelta(days=int(max_chunk_days)))
                bar_res = data_access.market.intraday_bars(
                    sym, cur_start, cur_end, bar_size=int(barsize), timezone=timezone, allow_ingest=True
                )
                chunk = bar_res.data if bar_res is not None else None
                if isinstance(chunk, pd.DataFrame) and not chunk.empty:
                    frames.append(chunk)
                cur_start = cur_end

            if not frames:
                per_sym[sym] = 0
                continue

            raw_df = pd.concat(frames).sort_index()
            raw_df = raw_df[~raw_df.index.duplicated(keep="last")]

            # 3. Normalize columns and upsert to MariaDB
            idx_naive = raw_df.index.tz_localize(None) if getattr(raw_df.index, "tz", None) is not None else raw_df.index
            records: list[dict[str, Any]] = []
            for ts_val, row_s in zip(idx_naive, raw_df.to_dict("records")):
                c_val = row_s.get("close")
                if c_val is None or not np.isfinite(float(c_val)) or float(c_val) <= 0.0:
                    continue
                o_val = float(row_s.get("open", c_val))
                h_val = float(row_s.get("high", c_val))
                l_val = float(row_s.get("low", c_val))
                vol_raw = row_s.get("volume", 0) or 0
                num_ev = row_s.get("numEvents", 0) or 0
                eff_vol = int(round(float(vol_raw))) if float(vol_raw) > 0 else int(round(float(num_ev)))
                rec: dict[str, Any] = {
                    "symbol": sym,
                    "trade_time": pd.Timestamp(ts_val).strftime("%Y-%m-%d %H:%M:%S"),
                    "open_price": round(o_val, 8),
                    "high_price": round(h_val, 8),
                    "low_price": round(l_val, 8),
                    "close_price": round(float(c_val), 8),
                    "volume": max(0, eff_vol),
                }
                if has_meta_cols:
                    rec["bar_size"] = norm_bar
                    rec["timezone"] = timezone
                    rec["available_at"] = now_utc_naive.strftime("%Y-%m-%d %H:%M:%S")
                records.append(rec)

            if records:
                with data_access.canonical_connection() as conn:
                    conn.execute(upsert_sql, records)
                    conn.commit()
                if pq_store is not None:
                    try:
                        pq_df = pd.DataFrame(records)
                        pq_res = pq_store.write_bars(
                            sym,
                            pq_df,
                            bar_size=norm_bar,
                            tz_name=timezone,
                            source="bloomberg",
                            available_at=pd.Timestamp.now(tz="UTC"),
                        )
                        parquet_total += int(pq_res.get("rows_written", 0))
                    except Exception as pq_exc:
                        logger.warning("Intraday Parquet mirror failed for %s: %s", sym, pq_exc)
                per_sym[sym] = len(records)
                updated_total += len(records)
            else:
                per_sym[sym] = 0
        except Exception as exc:
            logger.warning("Intraday refresh failed for %s: %s", sym, exc)
            errors[sym] = str(exc)

    return {
        "updated_rows": updated_total,
        "parquet_rows": parquet_total,
        "symbols": per_sym,
        "errors": errors,
        "skipped_quota": skipped_quota,
        "deferred_symbols": truncated_symbols,
    }


def load_intraday_microstructure_data(
    pair: str,
    lookback_days: int = 30,
    *,
    data_access: Any = None,
    now: Any = None,
    auto_refresh: bool = False,
    force_refresh: bool = False,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load real canonical intraday bars for ``pair`` via ``market.intraday.recent``.

    When ``auto_refresh=True`` (or ``force_refresh=True``) against the live DAO and
    bars are missing or stale past market-hour thresholds, delta-ingests fresh 15m
    Bloomberg bars into MariaDB ``minute_prices`` before reading.
    When the latest real bar predates ``now`` (for example, on weekends or against
    a historical snapshot), the ``lookback_days`` window is anchored to the latest
    available real bar timestamp rather than returning an empty weekend slice.
    Fails closed with ``RuntimeError`` when no real intraday bars exist.
    """
    is_live_dao = data_access is None and now is None
    if data_access is None:
        from src.data import dao

        data_access = dao

    lookback_days = int(lookback_days or 30)
    if not 1 <= lookback_days <= 90:
        raise ValueError("Lookback days must be between 1 and 90.")

    requested_end = _strip_tz(pd.Timestamp(now if now is not None else pd.Timestamp.now()))
    limit = min(100_000, max(10_000, lookback_days * 24 * 60))
    candidates = intraday_symbol_candidates(pair)
    if force_refresh and is_live_dao and candidates:
        refresh_intraday_minute_prices(
            candidates[0],
            default_backfill_days=max(lookback_days, 14),
            force=True,
            data_access=data_access,
        )

    def _read_best() -> tuple[pd.DataFrame, dict[str, Any]]:
        last_error: Exception | None = None
        for symbol in candidates:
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

    try:
        indexed, meta = _read_best()
    except RuntimeError:
        if auto_refresh and is_live_dao and not force_refresh and candidates:
            ref = refresh_intraday_minute_prices(
                candidates[0],
                default_backfill_days=max(lookback_days, 14),
                force=False,
                data_access=data_access,
            )
            if ref.get("updated_rows", 0) > 0:
                return _read_best()
        raise

    if (
        auto_refresh
        and is_live_dao
        and not force_refresh
        and float(meta.get("stale_hours", 0.0)) > _staleness_threshold_hours(requested_end)
    ):
        ref = refresh_intraday_minute_prices(
            str(meta.get("symbol") or candidates[0]),
            default_backfill_days=max(lookback_days, 14),
            force=False,
            data_access=data_access,
        )
        if ref.get("updated_rows", 0) > 0:
            requested_end = _strip_tz(pd.Timestamp.now())
            indexed, meta = _read_best()

    return indexed, meta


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
        "price_series_full": df_active.loc[:, ["close_price", "effective_volume"]].copy(),
        "df": work,
    }


_VWAP_PRESET_HOURS: dict[str, float] = {
    "4H": 4.0,
    "24H": 24.0,
    "3D": 72.0,
    "1W": 168.0,
    "2W": 336.0,
}


def compute_window_vwap_profile(
    df: pd.DataFrame,
    *,
    preset: str = "1W",
    custom_hours: float | None = None,
    window_start: Any = None,
    window_end: Any = None,
    anchor_time: Any = None,
    bins: int = 50,
) -> dict[str, Any]:
    """Compute rolling/window VWAP, Anchored VWAP (AVWAP) curve with ±1σ/±2σ bands,
    and window-scoped Volume Profile + POC for interactive chart selection.
    """
    if df is None or df.empty:
        raise RuntimeError("Intraday bar series is empty.")

    work = df.sort_index().copy()
    if not isinstance(work.index, pd.DatetimeIndex):
        work.index = pd.to_datetime(work.index, errors="coerce")
        work = work[~work.index.isna()]
    if getattr(work.index, "tz", None) is not None:
        work.index = work.index.tz_localize(None)

    work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
    if "effective_volume" not in work.columns:
        eff_vol, _ = estimate_intraday_volume(work)
        work["effective_volume"] = eff_vol
    else:
        work["effective_volume"] = pd.to_numeric(work["effective_volume"], errors="coerce").fillna(0.0).clip(lower=0.0)
    work = work.dropna(subset=["close_price"])
    work = work[work["close_price"] > 0]
    if work.empty:
        raise RuntimeError("No valid positive intraday bars for VWAP computation.")

    full_start = pd.Timestamp(work.index[0])
    full_end = pd.Timestamp(work.index[-1])
    preset_u = str(preset or "1W").upper().strip()

    # 1. Resolve active [start_ts, end_ts] window
    if window_start is not None or window_end is not None:
        s_ts = _strip_tz(pd.Timestamp(window_start)) if window_start is not None else full_start
        e_ts = _strip_tz(pd.Timestamp(window_end)) if window_end is not None else full_end
        if s_ts > e_ts:
            s_ts, e_ts = e_ts, s_ts
        s_ts = max(full_start, s_ts)
        e_ts = min(full_end, e_ts)
        mode_label = f"Chart Window ({s_ts.strftime('%m-%d %H:%M')} → {e_ts.strftime('%m-%d %H:%M')})"
        mode = "zoom"
    elif preset_u == "FULL":
        s_ts, e_ts = full_start, full_end
        mode_label = f"Full Lookback ({(e_ts - s_ts).days}D)"
        mode = "preset"
    elif preset_u == "SESSION":
        # Anchor to 00:00 local SGT of latest bar date (or previous day if < 4 bars)
        day_open = full_end.normalize()
        if len(work.loc[day_open:full_end]) < 4:
            day_open = day_open - pd.Timedelta(days=1)
        s_ts, e_ts = max(full_start, day_open), full_end
        mode_label = f"Session Open ({s_ts.strftime('%Y-%m-%d %H:%M')})"
        mode = "preset"
    elif preset_u == "CUSTOM":
        hrs = float(custom_hours) if (custom_hours is not None and float(custom_hours) > 0) else 48.0
        hrs = float(np.clip(hrs, 1.0, 2160.0))
        s_ts, e_ts = max(full_start, full_end - pd.Timedelta(hours=hrs)), full_end
        mode_label = f"Custom ({hrs:g}h)"
        mode = "preset"
    else:
        hrs = _VWAP_PRESET_HOURS.get(preset_u, 168.0)
        s_ts, e_ts = max(full_start, full_end - pd.Timedelta(hours=hrs)), full_end
        mode_label = f"{preset_u} Window"
        mode = "preset"

    sub = work.loc[(work.index >= s_ts) & (work.index <= e_ts)].copy()
    if sub.empty:
        # Fallback to nearest slice if user zoomed into a weekend gap
        sub = work.iloc[-min(len(work), 96):].copy()
        s_ts = pd.Timestamp(sub.index[0])
        e_ts = pd.Timestamp(sub.index[-1])

    # 2. Resolve Anchored VWAP start timestamp (clicked bar or active window start)
    clicked_anchor: pd.Timestamp | None = None
    if anchor_time is not None:
        try:
            cand = _strip_tz(pd.Timestamp(anchor_time))
            if full_start <= cand <= full_end:
                # Snap to nearest actual bar >= cand
                pos = int(work.index.searchsorted(cand))
                pos = min(max(0, pos), len(work) - 1)
                clicked_anchor = pd.Timestamp(work.index[pos])
        except Exception:
            clicked_anchor = None

    avwap_start = clicked_anchor if clicked_anchor is not None else pd.Timestamp(sub.index[0])
    avwap_end = full_end if clicked_anchor is not None else pd.Timestamp(sub.index[-1])
    if avwap_start > avwap_end:
        avwap_start, avwap_end = avwap_end, avwap_start

    avwap_slice = work.loc[(work.index >= avwap_start) & (work.index <= avwap_end)].copy()
    if avwap_slice.empty:
        avwap_slice = sub

    px_arr = avwap_slice["close_price"].to_numpy(dtype=float)
    vol_arr = avwap_slice["effective_volume"].to_numpy(dtype=float)
    if float(np.sum(vol_arr)) <= 0.0:
        vol_arr = np.ones_like(px_arr)

    cum_v = np.cumsum(vol_arr)
    cum_pv = np.cumsum(px_arr * vol_arr)
    cum_p2v = np.cumsum((px_arr ** 2) * vol_arr)
    safe_v = np.where(cum_v > 0.0, cum_v, 1.0)
    avwap_vals = cum_pv / safe_v
    var_vals = np.maximum(0.0, (cum_p2v / safe_v) - (avwap_vals ** 2))
    std_vals = np.sqrt(var_vals)

    avwap_df = pd.DataFrame(
        {
            "vwap": avwap_vals,
            "std": std_vals,
            "upper_1s": avwap_vals + std_vals,
            "lower_1s": avwap_vals - std_vals,
            "upper_2s": avwap_vals + 2.0 * std_vals,
            "lower_2s": avwap_vals - 2.0 * std_vals,
        },
        index=avwap_slice.index,
    )

    # Active VWAP headline metric & spot deviation
    active_vwap = float(avwap_vals[-1])
    active_std = float(std_vals[-1])
    ref_spot = float(avwap_slice["close_price"].iloc[-1])
    spot_vs_vwap_bps = ((ref_spot - active_vwap) / active_vwap) * 1e4 if active_vwap > 0 else 0.0
    spot_zscore = ((ref_spot - active_vwap) / active_std) if active_std > 1e-10 else 0.0

    # Synced Volume Profile over the active window (or clicked anchor → end)
    vp_slice = avwap_slice if clicked_anchor is not None else sub
    vp_df, vp_poc = _compute_price_volume_profile(
        vp_slice["close_price"],
        vp_slice["effective_volume"],
        bins=bins,
    )

    if clicked_anchor is not None:
        active_label = f"Anchored VWAP (from {clicked_anchor.strftime('%m-%d %H:%M')})"
        mode = "anchor"
    else:
        active_label = mode_label

    return {
        "mode": mode,
        "label": active_label,
        "window_start": pd.Timestamp(sub.index[0]),
        "window_end": pd.Timestamp(sub.index[-1]),
        "anchor_time": clicked_anchor,
        "avwap_start": avwap_start,
        "avwap_end": avwap_end,
        "active_vwap": active_vwap,
        "active_std": active_std,
        "ref_spot": ref_spot,
        "spot_vs_vwap_bps": round(float(spot_vs_vwap_bps), 2),
        "spot_zscore": round(float(spot_zscore), 2),
        "window_poc": float(vp_poc),
        "bar_count": int(len(vp_slice)),
        "avwap_df": avwap_df,
        "volume_profile": vp_df,
    }


__all__ = [
    "DEFAULT_INTRADAY_FX_SYMBOLS",
    "intraday_symbol_candidates",
    "refresh_intraday_minute_prices",
    "load_intraday_microstructure_data",
    "estimate_intraday_volume",
    "compute_microstructure_analytics",
    "compute_window_vwap_profile",
]

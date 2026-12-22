"""Governed Bloomberg ingestion for commodity IV, aggregate volume/OI, and OHLCV."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import logging
from typing import Any, Sequence

import pandas as pd
from sqlalchemy import text

from src.analytics.commodities.universe import (
    MAJOR_COMMODITIES,
    STANDALONE_IV_INDICES,
)
from src.data import unified_dao

logger = logging.getLogger(__name__)

_METRICS_FIELDS = (
    "30DAY_IMPVOL_100.0%MNY_DF",
    "1ST_MTH_IMPVOL_100.0%MNY_DF",
    "2ND_MTH_IMPVOL_100.0%MNY_DF",
    "FUT_AGGTE_VOL",
    "FUT_AGGTE_OPEN_INT",
)
_PRICE_FIELDS = ("PX_OPEN", "PX_HIGH", "PX_LOW", "PX_LAST", "PX_VOLUME")

_CREATE_METRICS_SQL = """
CREATE TABLE IF NOT EXISTS commodity_market_metrics (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    symbol VARCHAR(50) NOT NULL,
    trade_date DATE NOT NULL,
    iv_30d_atm DECIMAL(12,6) NULL,
    iv_1m_mny DECIMAL(12,6) NULL,
    iv_2m_mny DECIMAL(12,6) NULL,
    agg_volume BIGINT NULL,
    agg_open_interest BIGINT NULL,
    source VARCHAR(32) NOT NULL DEFAULT 'bloomberg',
    available_at DATETIME NULL,
    ingested_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_symbol_date (symbol, trade_date),
    KEY idx_trade_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

_UPSERT_METRICS_SQL = """
INSERT INTO commodity_market_metrics (
    symbol, trade_date, iv_30d_atm, iv_1m_mny, iv_2m_mny,
    agg_volume, agg_open_interest, source, available_at, ingested_at
) VALUES (
    :symbol, :trade_date, :iv_30d_atm, :iv_1m_mny, :iv_2m_mny,
    :agg_volume, :agg_open_interest, :source, :available_at, :ingested_at
)
ON DUPLICATE KEY UPDATE
    iv_30d_atm = COALESCE(VALUES(iv_30d_atm), iv_30d_atm),
    iv_1m_mny = COALESCE(VALUES(iv_1m_mny), iv_1m_mny),
    iv_2m_mny = COALESCE(VALUES(iv_2m_mny), iv_2m_mny),
    agg_volume = COALESCE(VALUES(agg_volume), agg_volume),
    agg_open_interest = COALESCE(VALUES(agg_open_interest), agg_open_interest),
    source = VALUES(source),
    available_at = COALESCE(VALUES(available_at), available_at),
    ingested_at = VALUES(ingested_at)
"""

_UPSERT_PRICE_SQL = """
INSERT INTO daily_prices (
    symbol, field, trade_date, open_price, high_price, low_price,
    close_price, volume, source, available_at, ingested_at
) VALUES (
    :symbol, 'close_price', :trade_date, :open_price, :high_price, :low_price,
    :close_price, :volume, 'bloomberg', :available_at, :ingested_at
)
ON DUPLICATE KEY UPDATE
    open_price = COALESCE(VALUES(open_price), open_price),
    high_price = COALESCE(VALUES(high_price), high_price),
    low_price = COALESCE(VALUES(low_price), low_price),
    close_price = COALESCE(VALUES(close_price), close_price),
    volume = COALESCE(VALUES(volume), volume),
    source = COALESCE(VALUES(source), source),
    available_at = COALESCE(VALUES(available_at), available_at),
    ingested_at = VALUES(ingested_at)
"""


def _safe_float(val: Any) -> float | None:
    if val is None or pd.isna(val):
        return None
    fval = float(val)
    return fval if pd.notna(fval) else None


def _safe_int(val: Any) -> int | None:
    fval = _safe_float(val)
    return int(round(fval)) if fval is not None else None


def _avail_dt(trade_dt: date) -> datetime:
    return datetime.combine(trade_dt, time(23, 59, 59))


def ensure_commodity_metrics_table(dao: Any = unified_dao) -> None:
    """Create canonical ``commodity_market_metrics`` table if absent."""
    with dao.canonical_transaction() as conn:
        conn.execute(text(_CREATE_METRICS_SQL))


def _bdh_long_frame(
    symbols: Sequence[str],
    fields: Sequence[str],
    start_date: date,
    end_date: date,
    batch_size: int = 10,
    dao: Any = unified_dao,
) -> tuple[pd.DataFrame, list[str]]:
    """Query Bloomberg BDH strictly via Unified DAO in batches and return normalized long frame."""
    warnings: list[str] = []
    frames: list[pd.DataFrame] = []
    sym_list = list(dict.fromkeys(symbols))
    for i in range(0, len(sym_list), batch_size):
        chunk = sym_list[i : i + batch_size]
        try:
            res = dao.reference.fields_history(
                chunk,
                list(fields),
                start=start_date,
                end=end_date,
                allow_ingest=True,
            )
            df = res.data if res is not None else None
            if isinstance(df, pd.DataFrame) and not df.empty:
                frames.append(df)
            elif res is not None and getattr(res, "warnings", ()):
                warnings.extend(w.message for w in res.warnings)
        except Exception as exc:
            warnings.append(f"DAO BBG BDH batch {chunk[:2]} failed: {exc}")
    if not frames:
        return pd.DataFrame(), warnings
    return pd.concat(frames, ignore_index=True), warnings


def fetch_bloomberg_commodity_metrics(
    symbols: Sequence[str],
    start_date: date,
    end_date: date,
    dao: Any = unified_dao,
) -> tuple[pd.DataFrame, list[str]]:
    """Fetch 30D/1M/2M ATM IV and aggregate futures volume/OI via Unified DAO."""
    raw, warnings = _bdh_long_frame(symbols, _METRICS_FIELDS, start_date, end_date, dao=dao)
    if raw.empty:
        return pd.DataFrame(), warnings
    piv = raw.pivot_table(
        index=["ticker", "date"], columns="field", values="value", aggfunc="last"
    ).reset_index()
    out = pd.DataFrame({
        "symbol": piv["ticker"].astype(str),
        "trade_date": pd.to_datetime(piv["date"]).dt.date,
        "iv_30d_atm": pd.to_numeric(piv.get("30DAY_IMPVOL_100.0%MNY_DF"), errors="coerce"),
        "iv_1m_mny": pd.to_numeric(piv.get("1ST_MTH_IMPVOL_100.0%MNY_DF"), errors="coerce"),
        "iv_2m_mny": pd.to_numeric(piv.get("2ND_MTH_IMPVOL_100.0%MNY_DF"), errors="coerce"),
        "agg_volume": pd.to_numeric(piv.get("FUT_AGGTE_VOL"), errors="coerce"),
        "agg_open_interest": pd.to_numeric(piv.get("FUT_AGGTE_OPEN_INT"), errors="coerce"),
    })
    return out.dropna(subset=["symbol", "trade_date"]), warnings


def upsert_commodity_metrics(frame: pd.DataFrame, dao: Any = unified_dao) -> int:
    """Idempotently upsert commodity IV & aggregate volume/OI rows into MariaDB."""
    if frame is None or frame.empty:
        return 0
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    records = [
        {
            "symbol": str(r["symbol"]),
            "trade_date": r["trade_date"],
            "iv_30d_atm": _safe_float(r.get("iv_30d_atm")),
            "iv_1m_mny": _safe_float(r.get("iv_1m_mny")),
            "iv_2m_mny": _safe_float(r.get("iv_2m_mny")),
            "agg_volume": _safe_int(r.get("agg_volume")),
            "agg_open_interest": _safe_int(r.get("agg_open_interest")),
            "source": "bloomberg",
            "available_at": _avail_dt(r["trade_date"]),
            "ingested_at": now_utc,
        }
        for r in frame.to_dict("records")
    ]
    with dao.canonical_transaction() as conn:
        for i in range(0, len(records), 500):
            conn.execute(text(_UPSERT_METRICS_SQL), records[i : i + 500])
    return len(records)


def refresh_commodity_daily_prices(
    symbols: Sequence[str],
    start_date: date,
    end_date: date,
    dao: Any = unified_dao,
) -> tuple[int, list[str]]:
    """Refresh OHLCV rows in ``daily_prices`` for commodities & IV indices via Unified DAO."""
    raw, warnings = _bdh_long_frame(symbols, _PRICE_FIELDS, start_date, end_date, dao=dao)
    if raw.empty:
        return 0, warnings
    piv = raw.pivot_table(
        index=["ticker", "date"], columns="field", values="value", aggfunc="last"
    ).reset_index()
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    records: list[dict[str, Any]] = []
    for r in piv.to_dict("records"):
        close_px = _safe_float(r.get("PX_LAST"))
        if close_px is None:
            continue
        td = pd.Timestamp(r["date"]).date()
        records.append({
            "symbol": str(r["ticker"]),
            "trade_date": td,
            "open_price": _safe_float(r.get("PX_OPEN")),
            "high_price": _safe_float(r.get("PX_HIGH")),
            "low_price": _safe_float(r.get("PX_LOW")),
            "close_price": close_px,
            "volume": _safe_int(r.get("PX_VOLUME")),
            "available_at": _avail_dt(td),
            "ingested_at": now_utc,
        })
    if records:
        with dao.canonical_transaction() as conn:
            for i in range(0, len(records), 500):
                conn.execute(text(_UPSERT_PRICE_SQL), records[i : i + 500])
    return len(records), warnings


def sync_commodity_universe(
    lookback_days: int = 420,
    dao: Any = unified_dao,
    end_date: date | None = None,
) -> dict[str, Any]:
    """Ensure schema and sync commodity OHLCV + IV + aggregate volume/OI from BBG."""
    ref_end = end_date or date.today()
    start_dt = ref_end - timedelta(days=max(7, int(lookback_days)))
    fut_syms = [s.futures_symbol for s in MAJOR_COMMODITIES]
    all_px_syms = list(dict.fromkeys(fut_syms + list(STANDALONE_IV_INDICES)))
    ensure_commodity_metrics_table(dao=dao)
    metrics_df, w_metrics = fetch_bloomberg_commodity_metrics(fut_syms, start_dt, ref_end, dao=dao)
    n_metrics = upsert_commodity_metrics(metrics_df, dao=dao)
    n_prices, w_prices = refresh_commodity_daily_prices(all_px_syms, start_dt, ref_end, dao=dao)
    updated_syms = sorted(set(metrics_df["symbol"].unique())) if not metrics_df.empty else []
    return {
        "metrics_rows": n_metrics,
        "price_rows": n_prices,
        "symbols_updated": len(updated_syms),
        "start_date": start_dt.isoformat(),
        "end_date": ref_end.isoformat(),
        "warnings": w_metrics + w_prices,
    }

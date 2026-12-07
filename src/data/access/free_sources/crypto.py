"""Crypto exchange public OHLCV governed DAO adapter (`free.crypto`: Binance -> Coinbase fallback)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import Callable, Sequence
import uuid

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from ..types import DataStatus, RefreshJobResult
from ..units import detect_unit_shift
from ._base import (
    date_to_utc,
    ensure_tables,
    http_get_with_retry,
    publish_notification,
    record_dataset_version,
    safe_float,
    upsert_rows,
    write_raw_parquet,
)

logger = logging.getLogger(__name__)

CRYPTO_DEFAULT_PAIRS: tuple[str, ...] = (
    "BTC-USD",
    "ETH-USD",
    "SOL-USD",
    "BNB-USD",
    "XRP-USD",
    "ADA-USD",
    "DOGE-USD",
    "AVAX-USD",
    "LINK-USD",
    "LTC-USD",
)

_MARIADB_DDL = {
    "crypto_ohlcv": """
        CREATE TABLE IF NOT EXISTS crypto_ohlcv (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            symbol VARCHAR(24) NOT NULL,
            exchange VARCHAR(24) NOT NULL,
            trade_date DATE NOT NULL,
            open_price DECIMAL(20,8) NOT NULL,
            high_price DECIMAL(20,8) NOT NULL,
            low_price DECIMAL(20,8) NOT NULL,
            close_price DECIMAL(20,8) NOT NULL,
            volume DECIMAL(24,6) DEFAULT NULL,
            quote_volume DECIMAL(24,4) DEFAULT NULL,
            unit VARCHAR(16) NOT NULL DEFAULT 'usd',
            source VARCHAR(24) NOT NULL,
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_crypto_sym_date (symbol, trade_date),
            KEY idx_crypto_date (trade_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "crypto_ohlcv": """
        CREATE TABLE IF NOT EXISTS crypto_ohlcv (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            exchange TEXT NOT NULL,
            trade_date DATE NOT NULL,
            open_price REAL NOT NULL,
            high_price REAL NOT NULL,
            low_price REAL NOT NULL,
            close_price REAL NOT NULL,
            volume REAL,
            quote_volume REAL,
            unit TEXT NOT NULL DEFAULT 'usd',
            source TEXT NOT NULL,
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (symbol, trade_date)
        )
    """,
}


def ensure_crypto_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


def _canonical_pair(raw: str) -> str:
    s = str(raw).strip().upper().replace("/", "-").replace("_", "-")
    if s.endswith("USDT") and "-" not in s:
        return f"{s[:-4]}-USD"
    if "-" not in s:
        return f"{s}-USD"
    return s


def _to_binance_symbol(pair: str) -> str:
    base, quote = pair.split("-", 1)
    return f"{base}{'USDT' if quote == 'USD' else quote}"


def fetch_binance_daily(pair: str, start: date, end: date) -> list[dict[str, object]]:
    """Fetch daily OHLCV candles from Binance public ``/api/v3/klines``."""
    b_sym = _to_binance_symbol(pair)
    cur_ms = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=timezone.utc).timestamp() * 1000)
    out: list[dict[str, object]] = []

    for _ in range(12):  # Up to 12,000 daily bars (~32 years)
        resp = http_get_with_retry(
            "https://api.binance.com/api/v3/klines",
            params={"symbol": b_sym, "interval": "1d", "startTime": cur_ms, "endTime": end_ms, "limit": 1000},
            timeout=15.0,
        )
        klines = resp.json()
        if not isinstance(klines, list) or not klines:
            break
        for k in klines:
            if not isinstance(k, list) or len(k) < 8:
                continue
            dt_val = datetime.fromtimestamp(int(k[0]) / 1000.0, tz=timezone.utc).date()
            o, h, l, c = safe_float(k[1]), safe_float(k[2]), safe_float(k[3]), safe_float(k[4])
            v, qv = safe_float(k[5]), safe_float(k[7])
            if None in (o, h, l, c):
                continue
            out.append(
                {
                    "symbol": pair,
                    "exchange": "binance",
                    "trade_date": dt_val,
                    "open_price": round(o, 8),
                    "high_price": round(h, 8),
                    "low_price": round(l, 8),
                    "close_price": round(c, 8),
                    "volume": round(v, 6) if v is not None else None,
                    "quote_volume": round(qv, 4) if qv is not None else None,
                    "source": "binance",
                }
            )
        last_open_ms = int(klines[-1][0])
        if len(klines) < 1000 or last_open_ms >= end_ms:
            break
        cur_ms = last_open_ms + 86_400_000
    return out


def fetch_coinbase_daily(pair: str, start: date, end: date) -> list[dict[str, object]]:
    """Fallback daily OHLCV candles from Coinbase Exchange public API (max 300 candles/req)."""
    out: list[dict[str, object]] = []
    cur = start
    while cur <= end:
        chunk_end = min(end, cur + timedelta(days=295))
        resp = http_get_with_retry(
            f"https://api.exchange.coinbase.com/products/{pair}/candles",
            params={
                "granularity": 86400,
                "start": f"{cur.isoformat()}T00:00:00Z",
                "end": f"{chunk_end.isoformat()}T23:59:59Z",
            },
            timeout=15.0,
        )
        candles = resp.json()
        if isinstance(candles, list):
            for c_row in candles:
                # Coinbase format: [time, low, high, open, close, volume]
                if not isinstance(c_row, list) or len(c_row) < 6:
                    continue
                dt_val = datetime.fromtimestamp(int(c_row[0]), tz=timezone.utc).date()
                l, h, o, c = safe_float(c_row[1]), safe_float(c_row[2]), safe_float(c_row[3]), safe_float(c_row[4])
                v = safe_float(c_row[5])
                if None in (o, h, l, c):
                    continue
                out.append(
                    {
                        "symbol": pair,
                        "exchange": "coinbase",
                        "trade_date": dt_val,
                        "open_price": round(o, 8),
                        "high_price": round(h, 8),
                        "low_price": round(l, 8),
                        "close_price": round(c, 8),
                        "volume": round(v, 6) if v is not None else None,
                        "quote_volume": round(v * c, 4) if v is not None else None,
                        "source": "coinbase",
                    }
                )
        cur = chunk_end + timedelta(days=1)
    return out


CryptoFetcher = Callable[[str, date, date], list[dict[str, object]]]


def _fetch_crypto_with_fallback(pair: str, start: date, end: date) -> list[dict[str, object]]:
    try:
        rows = fetch_binance_daily(pair, start, end)
        if rows:
            return rows
    except Exception as exc:
        logger.info("Binance failed for %s (%s); trying Coinbase fallback.", pair, exc)
    return fetch_coinbase_daily(pair, start, end)


def _load_existing_crypto(engine: Engine, pairs: Sequence[str]) -> dict[str, list[tuple[date, float]]]:
    clean = sorted({p for p in pairs if p})
    if not clean:
        return {}
    params = {f"p_{i}": p for i, p in enumerate(clean)}
    ph = ", ".join(f":{k}" for k in params)
    out: dict[str, list[tuple[date, float]]] = {}
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    f"SELECT symbol, trade_date, close_price FROM crypto_ohlcv "
                    f"WHERE symbol IN ({ph}) ORDER BY symbol, trade_date"
                ),
                params,
            ).fetchall()
        for sym, t_dt, val in rows:
            d_val = t_dt if isinstance(t_dt, date) else date.fromisoformat(str(t_dt)[:10])
            out.setdefault(str(sym), []).append((d_val, float(val)))
    except Exception:
        return {}
    return out


def refresh_crypto(
    engine: Engine,
    *,
    start: date | None = None,
    end: date | None = None,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    fetcher: CryptoFetcher | None = None,
    allow_unit_shift: bool = False,
) -> RefreshJobResult:
    """Ingest daily spot crypto OHLCV into ``crypto_ohlcv`` with unit-shift gating."""
    dataset_id = "free.crypto"
    started_at = datetime.now(timezone.utc)
    job_id = uuid.uuid4().hex
    end_dt = end or date.today()
    start_dt = start or date(2020, 1, 1)

    pairs = tuple(_canonical_pair(s) for s in symbols if str(s).strip()) if symbols else CRYPTO_DEFAULT_PAIRS
    ensure_crypto_tables(engine)
    prior_map = {} if allow_unit_shift else _load_existing_crypto(engine, pairs)
    fn = fetcher or _fetch_crypto_with_fallback

    ingested_at = datetime.now(timezone.utc)
    version_id = f"crypto_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    ingested_naive = ingested_at.replace(tzinfo=None)

    dedup: dict[tuple[str, date], dict[str, object]] = {}
    raw_rows: list[dict[str, object]] = []
    errors: list[str] = []
    quarantined: list[str] = []
    exchanges_used: set[str] = set()
    max_dt: date | None = None

    for pair in pairs:
        try:
            bars = fn(pair, start_dt, end_dt)
        except Exception as exc:
            errors.append(f"{pair}: {exc}")
            continue
        if not bars:
            errors.append(f"{pair}: empty")
            continue
        raw_rows.extend(bars)
        if not allow_unit_shift and pair in prior_map:
            inc_pts = [(b["trade_date"], float(b["close_price"])) for b in bars]
            hit = detect_unit_shift(prior_map[pair], inc_pts, series_key=pair, field="close_price", frequency="daily")
            if hit is not None:
                quarantined.append(hit.message)
                continue
        for b in bars:
            t_dt = b["trade_date"]
            exchanges_used.add(str(b.get("exchange", "binance")))
            dedup[(pair, t_dt)] = {
                "symbol": pair,
                "exchange": str(b.get("exchange", "binance")),
                "trade_date": t_dt,
                "open_price": float(b["open_price"]),
                "high_price": float(b["high_price"]),
                "low_price": float(b["low_price"]),
                "close_price": float(b["close_price"]),
                "volume": b.get("volume"),
                "quote_volume": b.get("quote_volume"),
                "unit": "usd",
                "source": str(b.get("source", b.get("exchange", "binance"))),
                "dataset_version": version_id,
                "ingested_at": ingested_naive,
            }
            if max_dt is None or t_dt > max_dt:
                max_dt = t_dt

    raw_uri, content_hash = ("", "")
    if raw_rows:
        raw_uri, content_hash = write_raw_parquet(
            pd.DataFrame(raw_rows),
            raw_root=raw_root,
            source_name="crypto",
            dataset_id=dataset_id,
            version_id=version_id,
            as_of_utc=ingested_at,
        )

    rows = [dedup[k] for k in sorted(dedup)]
    if not rows:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="FAILED" if quarantined else "UNAVAILABLE",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message=f"No crypto OHLCV rows ingested ({'; '.join((quarantined + errors)[:3])}).",
        )

    ok_pairs = len({r["symbol"] for r in rows})
    coverage = ok_pairs / max(1, len(pairs))
    quality = DataStatus.VALID if (not errors and not quarantined) else DataStatus.DEGRADED
    src_label = "+".join(sorted(exchanges_used)) or "binance"
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    cols = (
        "symbol", "exchange", "trade_date", "open_price", "high_price",
        "low_price", "close_price", "volume", "quote_volume", "unit",
        "source", "dataset_version", "ingested_at",
    )
    with engine.begin() as conn:
        record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id=dataset_id,
            source=src_label,
            available_at=date_to_utc(max_dt, ingested_at),
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        written = upsert_rows(
            conn,
            dialect=dialect,
            table="crypto_ohlcv",
            columns=cols,
            key_columns=("symbol", "trade_date"),
            rows=rows,
        )

    publish_notification(dataset_id)
    msg = f"Upserted {written:,} crypto OHLCV rows across {ok_pairs}/{len(pairs)} pairs (exchanges={src_label}, latest={max_dt}, version={version_id})."
    if errors:
        msg += f" Warnings: {'; '.join(errors[:2])}."
    if quarantined:
        msg += f" Quarantined: {'; '.join(quarantined[:2])}"
    return RefreshJobResult(
        job_id=job_id,
        dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        records_updated=written,
        message=msg,
    )


__all__ = [
    "CRYPTO_DEFAULT_PAIRS",
    "ensure_crypto_tables",
    "fetch_binance_daily",
    "fetch_coinbase_daily",
    "refresh_crypto",
]

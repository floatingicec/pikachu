"""FINRA Short Interest (bi-weekly consolidated API) & RegSHO daily short volume adapter (`free.finra`)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
import uuid

import pandas as pd
import requests
from sqlalchemy.engine import Engine

from ..types import DataStatus, RefreshJobResult
from ._base import (
    date_to_utc,
    ensure_tables,
    http_get_with_retry,
    publish_notification,
    record_dataset_version,
    safe_float,
    safe_int,
    upsert_rows,
    write_raw_parquet,
)

logger = logging.getLogger(__name__)

FINRA_SHORT_INTEREST_URL = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
FINRA_REGSHO_DAILY_TMPL = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{yyyymmdd}.txt"

FINRA_DEFAULT_SYMBOLS: tuple[str, ...] = (
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "BRK.B",
    "JPM", "V", "MA", "UNH", "JNJ", "XOM", "AVGO", "LLY", "HD", "PG",
    "COST", "BAC", "GS", "WMT", "NFLX", "AMD", "ORCL", "SPY", "QQQ", "IWM",
)

_MARIADB_DDL = {
    "finra_short_interest": """
        CREATE TABLE IF NOT EXISTS finra_short_interest (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            symbol VARCHAR(16) NOT NULL,
            issue_name VARCHAR(255) DEFAULT NULL,
            settlement_date DATE NOT NULL,
            short_position BIGINT NOT NULL,
            prev_short_position BIGINT DEFAULT NULL,
            avg_daily_volume BIGINT DEFAULT NULL,
            days_to_cover DECIMAL(12,4) DEFAULT NULL,
            change_pct DECIMAL(12,4) DEFAULT NULL,
            market_class VARCHAR(32) DEFAULT NULL,
            source VARCHAR(24) NOT NULL DEFAULT 'finra',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_finra_si (symbol, settlement_date),
            KEY idx_finra_si_date (settlement_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    "finra_regsho_daily": """
        CREATE TABLE IF NOT EXISTS finra_regsho_daily (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            symbol VARCHAR(16) NOT NULL,
            trade_date DATE NOT NULL,
            short_volume BIGINT NOT NULL,
            short_exempt_volume BIGINT DEFAULT NULL,
            total_volume BIGINT NOT NULL,
            short_ratio DECIMAL(10,6) DEFAULT NULL,
            market VARCHAR(16) NOT NULL DEFAULT 'CNMS',
            source VARCHAR(24) NOT NULL DEFAULT 'finra_regsho',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_finra_regsho (symbol, trade_date, market),
            KEY idx_finra_regsho_date (trade_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "finra_short_interest": """
        CREATE TABLE IF NOT EXISTS finra_short_interest (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            issue_name TEXT,
            settlement_date DATE NOT NULL,
            short_position INTEGER NOT NULL,
            prev_short_position INTEGER,
            avg_daily_volume INTEGER,
            days_to_cover REAL,
            change_pct REAL,
            market_class TEXT,
            source TEXT NOT NULL DEFAULT 'finra',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (symbol, settlement_date)
        )
    """,
    "finra_regsho_daily": """
        CREATE TABLE IF NOT EXISTS finra_regsho_daily (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            trade_date DATE NOT NULL,
            short_volume INTEGER NOT NULL,
            short_exempt_volume INTEGER,
            total_volume INTEGER NOT NULL,
            short_ratio REAL,
            market TEXT NOT NULL DEFAULT 'CNMS',
            source TEXT NOT NULL DEFAULT 'finra_regsho',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (symbol, trade_date, market)
        )
    """,
}


def ensure_finra_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


def _normalize_finra_symbol(raw: str) -> str:
    s = str(raw).strip().upper()
    if s == "BRK-B":
        return "BRK.B"
    return s


def fetch_finra_short_interest(
    symbols: Sequence[str],
    start: date,
    end: date,
    *,
    timeout: float = 20.0,
) -> list[dict[str, Any]]:
    """Query FINRA ``consolidatedShortInterest`` anonymous Query API for target symbols."""
    headers = {
        "User-Agent": "PikachuDAO/1.0 (+https://localhost/pikachu)",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    clean_syms = sorted({_normalize_finra_symbol(s) for s in symbols if str(s).strip()})
    if not clean_syms:
        return []

    out: list[dict[str, Any]] = []
    session = requests.Session()
    # Batch with domainFilters (or fallback per-symbol if API rejects domainFilters)
    batch_ok = False
    try:
        offset = 0
        limit = 5000
        for _ in range(20):
            payload = {
                "domainFilters": [{"fieldName": "symbolCode", "values": clean_syms}],
                "dateRangeFilters": [
                    {
                        "fieldName": "settlementDate",
                        "startDate": start.isoformat(),
                        "endDate": end.isoformat(),
                    }
                ],
                "limit": limit,
                "offset": offset,
            }
            resp = session.post(FINRA_SHORT_INTEREST_URL, json=payload, headers=headers, timeout=timeout)
            if resp.status_code == 204:
                batch_ok = True
                break
            if resp.status_code == 400:
                break
            resp.raise_for_status()
            rows = resp.json()
            batch_ok = True
            if not isinstance(rows, list) or not rows:
                break
            out.extend(rows)
            if len(rows) < limit:
                break
            offset += limit
    except Exception as exc:
        logger.info("FINRA batch domainFilters query failed (%s); falling back to per-symbol.", exc)

    if not batch_ok:
        for sym in clean_syms:
            payload = {
                "compareFilters": [
                    {"fieldName": "symbolCode", "fieldValue": sym, "compareType": "EQUAL"}
                ],
                "dateRangeFilters": [
                    {
                        "fieldName": "settlementDate",
                        "startDate": start.isoformat(),
                        "endDate": end.isoformat(),
                    }
                ],
                "limit": 1000,
                "offset": 0,
            }
            resp = session.post(FINRA_SHORT_INTEREST_URL, json=payload, headers=headers, timeout=timeout)
            if resp.status_code == 204:
                continue
            resp.raise_for_status()
            rows = resp.json()
            if isinstance(rows, list):
                out.extend(rows)
    return out


def parse_short_interest_records(records: Sequence[Mapping[str, Any]]) -> list[dict[str, object]]:
    """Normalize raw FINRA consolidatedShortInterest JSON rows."""
    out: list[dict[str, object]] = []
    for rec in records:
        if not isinstance(rec, Mapping):
            continue
        sym = str(rec.get("symbolCode") or rec.get("issueSymbolIdentifier") or "").strip().upper()
        s_raw = str(rec.get("settlementDate") or "").strip()[:10]
        if not sym or len(s_raw) != 10:
            continue
        try:
            s_dt = date.fromisoformat(s_raw)
        except ValueError:
            continue
        cur_pos = safe_int(rec.get("currentShortPositionQuantity") if "currentShortPositionQuantity" in rec else rec.get("currentShortShareNumber"))
        if cur_pos is None:
            continue
        prev_pos = safe_int(rec.get("previousShortPositionQuantity") if "previousShortPositionQuantity" in rec else rec.get("previousShortShareNumber"))
        adv = safe_int(rec.get("averageDailyVolumeQuantity") if "averageDailyVolumeQuantity" in rec else rec.get("averageShortShareNumber"))
        dtc = safe_float(rec.get("daysToCoverQuantity") if "daysToCoverQuantity" in rec else rec.get("daysToCoverNumber"))
        chg_pct = safe_float(rec.get("changePercent"))
        if chg_pct is None and prev_pos and prev_pos > 0:
            chg_pct = round(((cur_pos - prev_pos) / prev_pos) * 100.0, 4)
        m_cls = str(rec.get("marketClassCode") or rec.get("marketCategoryCode") or "").strip()[:32] or None
        issue_name = str(rec.get("issueName") or "").strip()[:255] or None
        out.append(
            {
                "symbol": sym,
                "issue_name": issue_name,
                "settlement_date": s_dt,
                "short_position": cur_pos,
                "prev_short_position": prev_pos,
                "avg_daily_volume": adv,
                "days_to_cover": round(dtc, 4) if dtc is not None else None,
                "change_pct": round(chg_pct, 4) if chg_pct is not None else None,
                "market_class": m_cls,
                "source": "finra",
            }
        )
    return out


def fetch_regsho_daily_text(trade_date: date) -> str | None:
    """Download FINRA CNMS RegSHO daily short volume file for ``trade_date`` (returns None on 404/holiday)."""
    url = FINRA_REGSHO_DAILY_TMPL.format(yyyymmdd=trade_date.strftime("%Y%m%d"))
    try:
        resp = http_get_with_retry(url, timeout=15.0, retries=1)
        return resp.text
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in (403, 404):
            return None
        raise


def parse_regsho_daily_text(text_body: str, target_symbols: set[str] | None = None) -> list[dict[str, object]]:
    """Parse FINRA pipe-delimited ``CNMSshvolYYYYMMDD.txt`` into normalized rows."""
    out: list[dict[str, object]] = []
    for line in text_body.splitlines():
        s = line.strip()
        if not s or s.lower().startswith("date|"):
            continue
        parts = s.split("|")
        if len(parts) < 5:
            continue
        d_raw = parts[0].strip()
        sym = parts[1].strip().upper()
        if target_symbols and sym not in target_symbols:
            continue
        if len(d_raw) != 8 or not d_raw.isdigit():
            continue
        try:
            t_dt = date(int(d_raw[:4]), int(d_raw[4:6]), int(d_raw[6:8]))
        except ValueError:
            continue
        sv = safe_int(parts[2])
        sev = safe_int(parts[3])
        tv = safe_int(parts[4])
        if sv is None or tv is None:
            continue
        mkt = (parts[5].strip()[:16] if len(parts) > 5 and parts[5].strip() else "CNMS")
        ratio = round(sv / tv, 6) if tv > 0 else None
        out.append(
            {
                "symbol": sym,
                "trade_date": t_dt,
                "short_volume": sv,
                "short_exempt_volume": sev,
                "total_volume": tv,
                "short_ratio": ratio,
                "market": mkt,
                "source": "finra_regsho",
            }
        )
    return out


ShortInterestFetcher = Callable[[Sequence[str], date, date], list[dict[str, Any]]]
RegSHOFetcher = Callable[[date], str | None]


def refresh_finra(
    engine: Engine,
    *,
    start: date | None = None,
    end: date | None = None,
    regsho_lookback_days: int = 90,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    short_interest_fetcher: ShortInterestFetcher | None = None,
    regsho_fetcher: RegSHOFetcher | None = None,
) -> RefreshJobResult:
    """Ingest FINRA bi-weekly short interest + trailing daily RegSHO short volume."""
    dataset_id = "free.finra"
    started_at = datetime.now(timezone.utc)
    job_id = uuid.uuid4().hex
    end_dt = end or date.today()
    si_start = start or date(2020, 1, 1)

    target_syms = (
        tuple(_normalize_finra_symbol(s) for s in symbols if str(s).strip())
        if symbols
        else FINRA_DEFAULT_SYMBOLS
    )
    target_set = set(target_syms)
    # Also include hyphenated aliases in RegSHO lookup (e.g. BRK.B vs BRKB)
    for sym in list(target_set):
        if "." in sym:
            target_set.add(sym.replace(".", ""))
            target_set.add(sym.replace(".", "-"))

    ensure_finra_tables(engine)
    si_fn = short_interest_fetcher or fetch_finra_short_interest
    rs_fn = regsho_fetcher or fetch_regsho_daily_text

    ingested_at = datetime.now(timezone.utc)
    version_id = f"finra_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    ingested_naive = ingested_at.replace(tzinfo=None)

    errors: list[str] = []
    si_dedup: dict[tuple[str, date], dict[str, object]] = {}
    rs_dedup: dict[tuple[str, date, str], dict[str, object]] = {}
    max_dt: date | None = None

    # 1. Bi-weekly consolidated short interest
    try:
        raw_si = si_fn(target_syms, si_start, end_dt)
        for row in parse_short_interest_records(raw_si):
            row["dataset_version"] = version_id
            row["ingested_at"] = ingested_naive
            s_dt = row["settlement_date"]
            assert isinstance(s_dt, date)
            si_dedup[(str(row["symbol"]), s_dt)] = row
            if max_dt is None or s_dt > max_dt:
                max_dt = s_dt
    except Exception as exc:
        errors.append(f"short_interest: {exc}")

    # 2. Trailing RegSHO daily short volume (business days)
    rs_start = end_dt - timedelta(days=max(1, int(regsho_lookback_days)))
    cur = rs_start
    regsho_days_ok = 0
    while cur <= end_dt:
        if cur.weekday() < 5:
            try:
                body = rs_fn(cur)
            except Exception as exc:
                errors.append(f"regsho {cur}: {exc}")
                body = None
            if body:
                parsed = parse_regsho_daily_text(body, target_set)
                if parsed:
                    regsho_days_ok += 1
                for row in parsed:
                    row["dataset_version"] = version_id
                    row["ingested_at"] = ingested_naive
                    t_dt = row["trade_date"]
                    assert isinstance(t_dt, date)
                    rs_dedup[(str(row["symbol"]), t_dt, str(row["market"]))] = row
                    if max_dt is None or t_dt > max_dt:
                        max_dt = t_dt
        cur += timedelta(days=1)

    si_rows = [si_dedup[k] for k in sorted(si_dedup)]
    rs_rows = [rs_dedup[k] for k in sorted(rs_dedup)]
    if not si_rows and not rs_rows:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="UNAVAILABLE",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message=f"No FINRA rows ingested ({'; '.join(errors[:3])}).",
        )

    raw_uri = ""
    content_hash = ""
    if si_rows:
        raw_uri, content_hash = write_raw_parquet(
            pd.DataFrame(si_rows),
            raw_root=raw_root,
            source_name="finra",
            dataset_id=f"{dataset_id}.short_interest",
            version_id=version_id,
            as_of_utc=ingested_at,
        )
    if rs_rows:
        rs_uri, rs_hash = write_raw_parquet(
            pd.DataFrame(rs_rows),
            raw_root=raw_root,
            source_name="finra",
            dataset_id=f"{dataset_id}.regsho_daily",
            version_id=version_id,
            as_of_utc=ingested_at,
        )
        if not raw_uri:
            raw_uri, content_hash = rs_uri, rs_hash

    ok_syms = {str(r["symbol"]) for r in si_rows} | {str(r["symbol"]) for r in rs_rows}
    coverage = len(ok_syms) / max(1, len(target_syms))
    quality = DataStatus.VALID if (not errors and si_rows and rs_rows) else DataStatus.DEGRADED
    dialect = getattr(getattr(engine, "dialect", None), "name", "")

    si_cols = (
        "symbol", "issue_name", "settlement_date", "short_position",
        "prev_short_position", "avg_daily_volume", "days_to_cover",
        "change_pct", "market_class", "source", "dataset_version", "ingested_at",
    )
    rs_cols = (
        "symbol", "trade_date", "short_volume", "short_exempt_volume",
        "total_volume", "short_ratio", "market", "source", "dataset_version", "ingested_at",
    )

    with engine.begin() as conn:
        record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id=dataset_id,
            source="finra",
            available_at=date_to_utc(max_dt, ingested_at),
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        w_si = upsert_rows(
            conn,
            dialect=dialect,
            table="finra_short_interest",
            columns=si_cols,
            key_columns=("symbol", "settlement_date"),
            rows=si_rows,
        )
        w_rs = upsert_rows(
            conn,
            dialect=dialect,
            table="finra_regsho_daily",
            columns=rs_cols,
            key_columns=("symbol", "trade_date", "market"),
            rows=rs_rows,
        )

    publish_notification(dataset_id)
    total = w_si + w_rs
    msg = (
        f"Upserted {w_si:,} FINRA short-interest rows and {w_rs:,} RegSHO daily rows "
        f"({regsho_days_ok} trading days, {len(ok_syms)} symbols, latest={max_dt}, version={version_id})."
    )
    if errors:
        msg += f" Warnings: {'; '.join(errors[:2])}."
    return RefreshJobResult(
        job_id=job_id,
        dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        records_updated=total,
        message=msg,
    )


__all__ = [
    "FINRA_DEFAULT_SYMBOLS",
    "ensure_finra_tables",
    "fetch_finra_short_interest",
    "fetch_regsho_daily_text",
    "parse_regsho_daily_text",
    "parse_short_interest_records",
    "refresh_finra",
]

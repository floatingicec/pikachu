"""Robert Shiller (Yale / shillerdata.com) CAPE & S&P 500 historical dataset (`free.shiller`)."""

from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
import io
import logging
from pathlib import Path
from typing import Callable
import uuid

import pandas as pd
from sqlalchemy.engine import Engine

from ..types import DataStatus, RefreshJobResult
from ._base import (
    ensure_tables,
    http_get_with_retry,
    publish_notification,
    record_dataset_version,
    safe_float,
    upsert_rows,
    write_raw_parquet,
)

logger = logging.getLogger(__name__)

SHILLER_URLS: tuple[str, ...] = (
    "https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/downloads/ie_data.xls",
    "http://www.econ.yale.edu/~shiller/data/ie_data.xls",
)

_MARIADB_DDL = {
    "shiller_market_data": """
        CREATE TABLE IF NOT EXISTS shiller_market_data (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            report_date DATE NOT NULL,
            sp500_price DECIMAL(16,4) NOT NULL,
            dividend DECIMAL(16,4) DEFAULT NULL,
            earnings DECIMAL(16,4) DEFAULT NULL,
            cpi DECIMAL(16,4) DEFAULT NULL,
            gs10 DECIMAL(12,4) DEFAULT NULL,
            real_price DECIMAL(16,4) DEFAULT NULL,
            real_dividend DECIMAL(16,4) DEFAULT NULL,
            real_earnings DECIMAL(16,4) DEFAULT NULL,
            cape DECIMAL(12,4) DEFAULT NULL,
            excess_cape_yield DECIMAL(12,6) DEFAULT NULL,
            source VARCHAR(24) NOT NULL DEFAULT 'shiller',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_shiller_date (report_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "shiller_market_data": """
        CREATE TABLE IF NOT EXISTS shiller_market_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_date DATE NOT NULL UNIQUE,
            sp500_price REAL NOT NULL,
            dividend REAL,
            earnings REAL,
            cpi REAL,
            gs10 REAL,
            real_price REAL,
            real_dividend REAL,
            real_earnings REAL,
            cape REAL,
            excess_cape_yield REAL,
            source TEXT NOT NULL DEFAULT 'shiller',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL
        )
    """,
}


def ensure_shiller_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


def parse_shiller_date(value: object) -> date | None:
    """Convert Shiller ``YYYY.MM`` float (where ``1871.1`` means Oct ``1871.10``) to month-end ``date``."""
    fv = safe_float(value)
    if fv is None or fv < 1850.0 or fv > 2100.0:
        return None
    formatted = f"{fv:.2f}"
    yr_s, mo_s = formatted.split(".")
    yr, mo = int(yr_s), int(mo_s)
    if not (1 <= mo <= 12):
        return None
    return date(yr, mo, calendar.monthrange(yr, mo)[1])


_SHILLER_UPSERT_COLS = (
    "report_date", "sp500_price", "dividend", "earnings", "cpi", "gs10",
    "real_price", "real_dividend", "real_earnings", "cape", "excess_cape_yield",
    "source", "dataset_version", "ingested_at",
)


def _locate_shiller_columns(df_raw: pd.DataFrame) -> tuple[int, dict[str, int | None]]:
    header_idx: int | None = None
    for idx in range(min(25, len(df_raw))):
        c0 = str(df_raw.iloc[idx, 0]).strip().lower()
        c1 = str(df_raw.iloc[idx, 1]).strip().lower() if df_raw.shape[1] > 1 else ""
        if c0 == "date" and c1 in {"p", "s&p comp.", "s&p comp"}:
            header_idx = idx
            break
    if header_idx is None:
        raise ValueError("Could not locate Date/P header row in Shiller ie_data.xls")
    start_hdr = max(0, header_idx - 2)
    col_labels = [
        " ".join(
            str(df_raw.iloc[r_i, col_i]).strip().lower()
            for r_i in range(start_hdr, header_idx + 1)
            if pd.notna(df_raw.iloc[r_i, col_i]) and str(df_raw.iloc[r_i, col_i]).strip()
        )
        for col_i in range(df_raw.shape[1])
    ]

    def _find(predicates: tuple[str, ...], default_idx: int | None) -> int | None:
        for i, lbl in enumerate(col_labels):
            if any(p in lbl for p in predicates):
                return i
        return default_idx if (default_idx is not None and default_idx < df_raw.shape[1]) else None

    return header_idx, {
        "d": 2, "e": 3, "cpi": _find(("cpi",), 4), "gs10": _find(("rate gs10", "gs10"), 6),
        "rp": _find(("real price",), 7), "rd": _find(("real dividend",), 8),
        "re": _find(("real earnings",), 10), "cape": _find(("cape", "p/e10"), 12),
        "ecy": _find(("excess cape yield", "ecy"), None),
    }


def _shiller_cell(row: pd.Series, c_idx: int | None, ndigits: int = 4) -> float | None:
    if c_idx is None or c_idx >= len(row):
        return None
    v = safe_float(row.iloc[c_idx])
    return round(v, ndigits) if v is not None else None


def parse_shiller_xls(xls_bytes: bytes) -> list[dict[str, object]]:
    """Parse Robert Shiller ``ie_data.xls`` ``Data`` worksheet into normalized monthly records."""
    df_raw = pd.read_excel(io.BytesIO(xls_bytes), sheet_name="Data", engine="xlrd", header=None)
    header_idx, cols = _locate_shiller_columns(df_raw)
    records: list[dict[str, object]] = []
    for r_idx in range(header_idx + 1, len(df_raw)):
        row = df_raw.iloc[r_idx]
        r_dt = parse_shiller_date(row.iloc[0])
        p_val = safe_float(row.iloc[1]) if r_dt is not None else None
        if r_dt is None or p_val is None:
            continue
        records.append(
            {
                "report_date": r_dt, "sp500_price": round(p_val, 4),
                "dividend": _shiller_cell(row, cols["d"]), "earnings": _shiller_cell(row, cols["e"]),
                "cpi": _shiller_cell(row, cols["cpi"]), "gs10": _shiller_cell(row, cols["gs10"]),
                "real_price": _shiller_cell(row, cols["rp"]), "real_dividend": _shiller_cell(row, cols["rd"]),
                "real_earnings": _shiller_cell(row, cols["re"]), "cape": _shiller_cell(row, cols["cape"]),
                "excess_cape_yield": _shiller_cell(row, cols["ecy"], 6),
            }
        )
    return records


XlsFetcher = Callable[[], bytes]


def _download_shiller_xls() -> bytes:
    last_exc: Exception | None = None
    for url in SHILLER_URLS:
        try:
            resp = http_get_with_retry(url, timeout=30.0)
            if len(resp.content) > 10_000:
                return resp.content
        except Exception as exc:
            last_exc = exc
            continue
    assert last_exc is not None
    raise last_exc


def _persist_shiller_batch(
    engine: Engine,
    *,
    rows: list[dict[str, object]],
    version_id: str,
    ingested_at: datetime,
    raw_uri: str,
    content_hash: str,
) -> int:
    ensure_shiller_tables(engine)
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    with engine.begin() as conn:
        record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id="free.shiller",
            source="shiller",
            available_at=ingested_at,
            ingested_at=ingested_at,
            quality_status=DataStatus.VALID,
            coverage=1.0,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        return upsert_rows(
            conn,
            dialect=dialect,
            table="shiller_market_data",
            columns=_SHILLER_UPSERT_COLS,
            key_columns=("report_date",),
            rows=rows,
        )


def refresh_shiller(
    engine: Engine,
    *,
    raw_root: Path | str | None = None,
    xls_fetcher: XlsFetcher | None = None,
) -> RefreshJobResult:
    """Ingest Robert Shiller monthly valuation & macro series into ``shiller_market_data``."""
    dataset_id, started_at, job_id = "free.shiller", datetime.now(timezone.utc), uuid.uuid4().hex
    try:
        parsed = parse_shiller_xls((xls_fetcher or _download_shiller_xls)())
    except Exception as exc:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=0,
            message=f"Shiller ie_data.xls fetch/parse failed: {exc}",
        )
    if not parsed:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=0,
            message="Shiller ie_data.xls yielded zero valid monthly rows.",
        )
    ingested_at = datetime.now(timezone.utc)
    version_id = f"shiller_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    ingested_naive = ingested_at.replace(tzinfo=None)
    dedup = {
        rec["report_date"]: {**rec, "source": "shiller", "dataset_version": version_id, "ingested_at": ingested_naive}
        for rec in parsed
    }
    rows = [dedup[k] for k in sorted(dedup)]
    max_dt = rows[-1]["report_date"]
    raw_uri, content_hash = write_raw_parquet(
        pd.DataFrame(rows), raw_root=raw_root, source_name="shiller",
        dataset_id=dataset_id, version_id=version_id, as_of_utc=ingested_at,
    )
    written = _persist_shiller_batch(
        engine, rows=rows, version_id=version_id, ingested_at=ingested_at,
        raw_uri=raw_uri, content_hash=content_hash,
    )
    publish_notification(dataset_id)
    return RefreshJobResult(
        job_id=job_id, dataset_id=dataset_id, status="SUCCESS",
        started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=written,
        message=f"Upserted {written:,} Shiller monthly rows ({rows[0]['report_date']}..{max_dt}, version={version_id}).",
    )


__all__ = [
    "SHILLER_URLS",
    "ensure_shiller_tables",
    "parse_shiller_date",
    "parse_shiller_xls",
    "refresh_shiller",
]

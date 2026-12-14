"""US Treasury Daily Par Yield Curve governed DAO adapter (`free.us_treasury`)."""

from __future__ import annotations

from datetime import date, datetime, timezone
import io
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
    ensure_tables,
    http_get_with_retry,
    publish_notification,
    record_dataset_version,
    safe_float,
    upsert_rows,
    write_raw_parquet,
)

logger = logging.getLogger(__name__)

_TREASURY_COL_MAP: dict[str, str] = {
    "1 Mo": "1M",
    "1.5 Month": "1.5M",
    "1.5 Mo": "1.5M",
    "2 Mo": "2M",
    "3 Mo": "3M",
    "4 Mo": "4M",
    "6 Mo": "6M",
    "1 Yr": "1Y",
    "2 Yr": "2Y",
    "3 Yr": "3Y",
    "5 Yr": "5Y",
    "7 Yr": "7Y",
    "10 Yr": "10Y",
    "20 Yr": "20Y",
    "30 Yr": "30Y",
}

_MARIADB_DDL = {
    "us_treasury_yield_curve": """
        CREATE TABLE IF NOT EXISTS us_treasury_yield_curve (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            report_date DATE NOT NULL,
            tenor VARCHAR(8) NOT NULL,
            yield_pct DECIMAL(10,4) NOT NULL,
            unit VARCHAR(16) NOT NULL DEFAULT 'pct',
            raw_value DECIMAL(10,4) DEFAULT NULL,
            raw_unit VARCHAR(16) DEFAULT NULL,
            scale_factor DECIMAL(10,6) DEFAULT NULL,
            source VARCHAR(24) NOT NULL DEFAULT 'us_treasury',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_ust_date_tenor (report_date, tenor),
            KEY idx_ust_tenor_date (tenor, report_date),
            KEY idx_ust_date (report_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "us_treasury_yield_curve": """
        CREATE TABLE IF NOT EXISTS us_treasury_yield_curve (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_date DATE NOT NULL,
            tenor TEXT NOT NULL,
            yield_pct REAL NOT NULL,
            unit TEXT NOT NULL DEFAULT 'pct',
            raw_value REAL,
            raw_unit TEXT,
            scale_factor REAL,
            source TEXT NOT NULL DEFAULT 'us_treasury',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (report_date, tenor)
        )
    """,
}


def ensure_us_treasury_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


YearCsvFetcher = Callable[[int], str]


def fetch_treasury_year_csv(year: int) -> str:
    url = (
        f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        f"daily-treasury-rates.csv/{year}/all"
        f"?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv"
    )
    resp = http_get_with_retry(url, timeout=25.0)
    return resp.text


def parse_treasury_csv(csv_text: str) -> list[dict[str, object]]:
    if not csv_text or "Date" not in csv_text:
        return []
    df = pd.read_csv(io.StringIO(csv_text))
    if "Date" not in df.columns:
        return []
    tenor_cols = [(c, _TREASURY_COL_MAP[c]) for c in df.columns if c in _TREASURY_COL_MAP]
    records: list[dict[str, object]] = []
    for _, row in df.iterrows():
        raw_dt = str(row["Date"]).strip()
        try:
            r_dt = datetime.strptime(raw_dt, "%m/%d/%Y").date()
        except ValueError:
            try:
                r_dt = date.fromisoformat(raw_dt[:10])
            except ValueError:
                continue
        for src_col, tenor in tenor_cols:
            fv = safe_float(row[src_col])
            if fv is None:
                continue
            records.append({"report_date": r_dt, "tenor": tenor, "yield_pct": round(fv, 4)})
    return records


_UST_UPSERT_COLS = (
    "report_date", "tenor", "yield_pct", "unit", "raw_value", "raw_unit",
    "scale_factor", "source", "dataset_version", "ingested_at",
)


def _resolve_treasury_filters(
    start_year: int,
    end_year: int | None,
    symbols: Sequence[str] | None,
) -> tuple[list[int], set[str] | None]:
    final_year = end_year or date.today().year
    first_year = max(1990, min(start_year, final_year))
    yr_list: list[int] = []
    tn_set: set[str] = set()
    for tok in symbols or ():
        t = str(tok).strip().upper()
        if t.isdigit() and len(t) == 4:
            yr_list.append(int(t))
        elif t:
            tn_set.add(t)
    years = sorted(set(yr_list)) if yr_list else list(range(first_year, final_year + 1))
    return years, (tn_set or None)


def _collect_treasury_rows(
    years: list[int],
    wanted_tenors: set[str] | None,
    *,
    fetcher: YearCsvFetcher,
    version_id: str,
    ingested_naive: datetime,
) -> tuple[list[dict[str, object]], list[str], date | None]:
    dedup: dict[tuple[date, str], dict[str, object]] = {}
    errors: list[str] = []
    max_dt: date | None = None
    for yr in years:
        try:
            for rec in parse_treasury_csv(fetcher(yr)):
                tenor = str(rec["tenor"])
                if wanted_tenors and tenor.upper() not in wanted_tenors:
                    continue
                r_dt = rec["report_date"]
                val = float(rec["yield_pct"])
                dedup[(r_dt, tenor)] = {
                    "report_date": r_dt, "tenor": tenor, "yield_pct": val,
                    "unit": "pct", "raw_value": val, "raw_unit": "pct",
                    "scale_factor": 1.0, "source": "us_treasury",
                    "dataset_version": version_id, "ingested_at": ingested_naive,
                }
                if max_dt is None or r_dt > max_dt:
                    max_dt = r_dt
        except Exception as exc:
            errors.append(f"{yr}: {exc}")
    return [dedup[k] for k in sorted(dedup)], errors, max_dt


def _persist_treasury_batch(
    engine: Engine,
    *,
    rows: list[dict[str, object]],
    version_id: str,
    ingested_at: datetime,
    quality: DataStatus,
    coverage: float,
    raw_uri: str,
    content_hash: str,
) -> int:
    ensure_us_treasury_tables(engine)
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    with engine.begin() as conn:
        record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id="free.us_treasury",
            source="us_treasury",
            available_at=ingested_at,
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
        return upsert_rows(
            conn,
            dialect=dialect,
            table="us_treasury_yield_curve",
            columns=_UST_UPSERT_COLS,
            key_columns=("report_date", "tenor"),
            rows=rows,
        )


def refresh_us_treasury(
    engine: Engine,
    *,
    start_year: int = 2010,
    end_year: int | None = None,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    year_fetcher: YearCsvFetcher | None = None,
) -> RefreshJobResult:
    """Ingest US Treasury daily par yield curve CSVs into ``us_treasury_yield_curve``."""
    dataset_id, started_at, job_id = "free.us_treasury", datetime.now(timezone.utc), uuid.uuid4().hex
    years, wanted_tenors = _resolve_treasury_filters(start_year, end_year, symbols)
    ingested_at = datetime.now(timezone.utc)
    version_id = f"ust_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    rows, errors, max_dt = _collect_treasury_rows(
        years, wanted_tenors, fetcher=year_fetcher or fetch_treasury_year_csv,
        version_id=version_id, ingested_naive=ingested_at.replace(tzinfo=None),
    )
    if not rows:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=0,
            message=f"US Treasury curve fetch returned zero rows ({'; '.join(errors[:3])}).",
        )
    raw_uri, content_hash = write_raw_parquet(
        pd.DataFrame(rows), raw_root=raw_root, source_name="us_treasury",
        dataset_id=dataset_id, version_id=version_id, as_of_utc=ingested_at,
    )
    ok_years = len({r["report_date"].year for r in rows})
    quality = DataStatus.VALID if not errors else DataStatus.DEGRADED
    written = _persist_treasury_batch(
        engine, rows=rows, version_id=version_id, ingested_at=ingested_at,
        quality=quality, coverage=ok_years / max(1, len(years)),
        raw_uri=raw_uri, content_hash=content_hash,
    )
    publish_notification(dataset_id)
    n_tenors = len({r["tenor"] for r in rows})
    msg = f"Upserted {written:,} US Treasury rows across {n_tenors} tenors ({rows[0]['report_date']}..{max_dt}, version={version_id})."
    if errors:
        msg += f" Warnings: {'; '.join(errors[:2])}"
    return RefreshJobResult(
        job_id=job_id, dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at, completed_at=datetime.now(timezone.utc),
        records_updated=written, message=msg,
    )


__all__ = [
    "ensure_us_treasury_tables",
    "fetch_treasury_year_csv",
    "parse_treasury_csv",
    "refresh_us_treasury",
]

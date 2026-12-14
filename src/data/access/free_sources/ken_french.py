"""Kenneth French Data Library (Dartmouth Tuck) governed DAO adapter (`free.ken_french`)."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timezone
import io
import logging
from pathlib import Path
from typing import Callable, Sequence
import uuid
import zipfile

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

_BASE_FTP = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp"


@dataclass(frozen=True)
class KenFrenchDatasetSpec:
    portfolio_set: str
    frequency: str  # 'daily' | 'monthly'
    zip_filename: str
    description: str


KEN_FRENCH_CATALOG: tuple[KenFrenchDatasetSpec, ...] = (
    KenFrenchDatasetSpec("FF3", "monthly", "F-F_Research_Data_Factors_CSV.zip", "Fama-French 3 Factors (Monthly)"),
    KenFrenchDatasetSpec("FF3", "daily", "F-F_Research_Data_Factors_daily_CSV.zip", "Fama-French 3 Factors (Daily)"),
    KenFrenchDatasetSpec("FF5", "monthly", "F-F_Research_Data_5_Factors_2x3_CSV.zip", "Fama-French 5 Factors (Monthly)"),
    KenFrenchDatasetSpec("FF5", "daily", "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip", "Fama-French 5 Factors (Daily)"),
    KenFrenchDatasetSpec("MOM", "monthly", "F-F_Momentum_Factor_CSV.zip", "Momentum Factor (Monthly)"),
    KenFrenchDatasetSpec("MOM", "daily", "F-F_Momentum_Factor_daily_CSV.zip", "Momentum Factor (Daily)"),
    KenFrenchDatasetSpec("IND49", "monthly", "49_Industry_Portfolios_CSV.zip", "49 Industry Portfolios Value-Weighted (Monthly)"),
)

_MARIADB_DDL = {
    "ken_french_factors": """
        CREATE TABLE IF NOT EXISTS ken_french_factors (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            portfolio_set VARCHAR(24) NOT NULL,
            factor_name VARCHAR(32) NOT NULL,
            frequency VARCHAR(16) NOT NULL,
            report_date DATE NOT NULL,
            metric_value DECIMAL(14,6) NOT NULL,
            unit VARCHAR(16) NOT NULL DEFAULT 'pct',
            source VARCHAR(24) NOT NULL DEFAULT 'ken_french',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_kf_set_fac_freq_date (portfolio_set, factor_name, frequency, report_date),
            KEY idx_kf_date (report_date),
            KEY idx_kf_set_freq (portfolio_set, frequency, report_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "ken_french_factors": """
        CREATE TABLE IF NOT EXISTS ken_french_factors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            portfolio_set TEXT NOT NULL,
            factor_name TEXT NOT NULL,
            frequency TEXT NOT NULL,
            report_date DATE NOT NULL,
            metric_value REAL NOT NULL,
            unit TEXT NOT NULL DEFAULT 'pct',
            source TEXT NOT NULL DEFAULT 'ken_french',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (portfolio_set, factor_name, frequency, report_date)
        )
    """,
}


def ensure_ken_french_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


def _parse_kf_date(token: str, frequency: str) -> date | None:
    s = token.strip()
    if not s.isdigit():
        return None
    if frequency == "daily" and len(s) == 8:
        try:
            return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
        except ValueError:
            return None
    if frequency == "monthly" and len(s) == 6:
        try:
            yr, mo = int(s[:4]), int(s[4:6])
            last_day = calendar.monthrange(yr, mo)[1]
            return date(yr, mo, last_day)
        except ValueError:
            return None
    return None


def _detect_kf_header(raw_line: str, line: str) -> list[str] | None:
    if raw_line.lstrip().startswith(",") and "," in line:
        parts = [p.strip() for p in raw_line.split(",")]
        col_names = [c for c in parts[1:] if c]
        if col_names and all(not c.replace("-", "").isdigit() for c in col_names[:3]):
            return parts[1:]
    return None


def parse_ken_french_csv(
    csv_text: str,
    *,
    portfolio_set: str,
    frequency: str,
    start: date | None = None,
) -> list[dict[str, object]]:
    """Parse the first (primary value-weighted) numeric table from a Ken French CSV payload."""
    header: list[str] | None = None
    data_started = False
    records: list[dict[str, object]] = []
    for raw_line in csv_text.splitlines():
        line = raw_line.strip()
        if not line:
            if data_started:
                break
            continue
        if header is None:
            header = _detect_kf_header(raw_line, line)
            continue
        parts = [p.strip() for p in raw_line.split(",")]
        r_dt = _parse_kf_date(parts[0], frequency)
        if r_dt is None:
            if data_started:
                break
            continue
        data_started = True
        if start is not None and r_dt < start:
            continue
        for col_name, raw_val in zip(header, parts[1:]):
            cname = col_name.strip()
            fv = safe_float(raw_val) if cname else None
            if fv is None or fv <= -99.0:
                continue
            records.append(
                {
                    "portfolio_set": portfolio_set, "factor_name": cname,
                    "frequency": frequency, "report_date": r_dt, "metric_value": round(fv, 6),
                }
            )
    return records


ZipFetcher = Callable[[str], bytes]


def _download_zip(filename: str) -> bytes:
    url = f"{_BASE_FTP}/{filename}"
    resp = http_get_with_retry(url, timeout=25.0)
    return resp.content


def _extract_first_csv(zip_bytes: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv") or n.lower().endswith(".txt")]
        if not csv_names:
            raise ValueError("Ken French ZIP archive contained no CSV/TXT file")
        return zf.read(csv_names[0]).decode("latin-1", errors="replace")


_KF_UPSERT_COLS = (
    "portfolio_set", "factor_name", "frequency", "report_date",
    "metric_value", "unit", "source", "dataset_version", "ingested_at",
)


def _select_kf_specs(symbols: Sequence[str] | None) -> tuple[KenFrenchDatasetSpec, ...]:
    if not symbols:
        return KEN_FRENCH_CATALOG
    wanted = {str(s).strip().upper() for s in symbols if str(s).strip()}
    return tuple(
        s for s in KEN_FRENCH_CATALOG
        if s.portfolio_set.upper() in wanted or f"{s.portfolio_set.upper()}_{s.frequency.upper()}" in wanted
    )


def _collect_kf_rows(
    specs: tuple[KenFrenchDatasetSpec, ...],
    *,
    start: date | None,
    start_dt: date,
    fetcher: ZipFetcher,
    version_id: str,
    ingested_naive: datetime,
) -> tuple[list[dict[str, object]], list[str], date | None]:
    dedup: dict[tuple[str, str, str, date], dict[str, object]] = {}
    errors: list[str] = []
    max_dt: date | None = None
    for spec in specs:
        try:
            csv_text = _extract_first_csv(fetcher(spec.zip_filename))
            eff_start = None if (start is None and spec.frequency == "monthly" and spec.portfolio_set != "IND49") else start_dt
            parsed = parse_ken_french_csv(
                csv_text, portfolio_set=spec.portfolio_set, frequency=spec.frequency, start=eff_start,
            )
            if not parsed:
                errors.append(f"{spec.portfolio_set}/{spec.frequency}: empty")
                continue
            for rec in parsed:
                r_dt = rec["report_date"]
                dedup[(spec.portfolio_set, str(rec["factor_name"]), spec.frequency, r_dt)] = {
                    **rec, "unit": "pct", "source": "ken_french",
                    "dataset_version": version_id, "ingested_at": ingested_naive,
                }
                if max_dt is None or r_dt > max_dt:
                    max_dt = r_dt
        except Exception as exc:
            errors.append(f"{spec.portfolio_set}/{spec.frequency}: {exc}")
    return [dedup[k] for k in sorted(dedup)], errors, max_dt


def _persist_kf_batch(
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
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    with engine.begin() as conn:
        record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id="free.ken_french",
            source="ken_french",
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
            table="ken_french_factors",
            columns=_KF_UPSERT_COLS,
            key_columns=("portfolio_set", "factor_name", "frequency", "report_date"),
            rows=rows,
        )


def refresh_ken_french(
    engine: Engine,
    *,
    start: date | None = None,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    zip_fetcher: ZipFetcher | None = None,
) -> RefreshJobResult:
    """Ingest Kenneth French factor & industry portfolios into ``ken_french_factors``."""
    dataset_id, started_at, job_id = "free.ken_french", datetime.now(timezone.utc), uuid.uuid4().hex
    specs = _select_kf_specs(symbols)
    if not specs:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="FAILED",
            started_at=started_at, completed_at=datetime.now(timezone.utc),
            message="No Ken French datasets matched requested symbols filter.",
        )
    ensure_ken_french_tables(engine)
    ingested_at = datetime.now(timezone.utc)
    version_id = f"kf_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    rows, errors, max_dt = _collect_kf_rows(
        specs, start=start, start_dt=start or date(1990, 1, 1),
        fetcher=zip_fetcher or _download_zip, version_id=version_id,
        ingested_naive=ingested_at.replace(tzinfo=None),
    )
    if not rows:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=0,
            message=f"Ken French download returned zero rows ({'; '.join(errors[:3])}).",
        )
    raw_uri, content_hash = write_raw_parquet(
        pd.DataFrame(rows), raw_root=raw_root, source_name="ken_french",
        dataset_id=dataset_id, version_id=version_id, as_of_utc=ingested_at,
    )
    ok_sets = len({(r["portfolio_set"], r["frequency"]) for r in rows})
    quality = DataStatus.VALID if not errors else DataStatus.DEGRADED
    written = _persist_kf_batch(
        engine, rows=rows, version_id=version_id, ingested_at=ingested_at,
        quality=quality, coverage=ok_sets / max(1, len(specs)),
        raw_uri=raw_uri, content_hash=content_hash,
    )
    publish_notification(dataset_id)
    msg = f"Upserted {written:,} Ken French factor rows across {ok_sets}/{len(specs)} tables (latest={max_dt}, version={version_id})."
    if errors:
        msg += f" Warnings: {'; '.join(errors[:2])}"
    return RefreshJobResult(
        job_id=job_id, dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at, completed_at=datetime.now(timezone.utc),
        records_updated=written, message=msg,
    )


__all__ = [
    "KEN_FRENCH_CATALOG",
    "KenFrenchDatasetSpec",
    "ensure_ken_french_tables",
    "parse_ken_french_csv",
    "refresh_ken_french",
]

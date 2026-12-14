"""FRED (Federal Reserve Economic Data) governed DAO adapter (`free.fred`)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import io
import logging
import os
from pathlib import Path
import re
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


@dataclass(frozen=True)
class FredSeriesSpec:
    series_id: str
    series_name: str
    category: str
    frequency: str
    unit: str


FRED_DEFAULT_CATALOG: tuple[FredSeriesSpec, ...] = (
    # Rates & Yield Curve
    FredSeriesSpec("DGS2", "2-Year Treasury Constant Maturity Yield", "rates", "daily", "pct"),
    FredSeriesSpec("DGS10", "10-Year Treasury Constant Maturity Yield", "rates", "daily", "pct"),
    FredSeriesSpec("DGS30", "30-Year Treasury Constant Maturity Yield", "rates", "daily", "pct"),
    FredSeriesSpec("T10Y2Y", "10Y-2Y Treasury Spread", "rates", "daily", "pct"),
    FredSeriesSpec("T10YIE", "10-Year Breakeven Inflation Rate", "rates", "daily", "pct"),
    FredSeriesSpec("SOFR", "Secured Overnight Financing Rate", "rates", "daily", "pct"),
    FredSeriesSpec("DFF", "Effective Federal Funds Rate", "rates", "daily", "pct"),
    # Fed Liquidity & Credit
    FredSeriesSpec("WALCL", "Fed Total Assets", "liquidity", "weekly", "usd_mn"),
    FredSeriesSpec("RRPONTSYD", "Overnight Reverse Repurchase Agreements (ON RRP)", "liquidity", "daily", "usd_bn"),
    FredSeriesSpec("WTREGEN", "Treasury General Account (TGA)", "liquidity", "weekly", "usd_mn"),
    FredSeriesSpec("BAMLH0A0HYM2", "ICE BofA US High Yield OAS", "credit", "daily", "pct"),
    FredSeriesSpec("BAMLC0A0CM", "ICE BofA US Corporate IG OAS", "credit", "daily", "pct"),
    # Inflation
    FredSeriesSpec("CPIAUCSL", "US CPI All Urban Consumers (Index)", "inflation", "monthly", "index"),
    FredSeriesSpec("CPILFESL", "US Core CPI ex Food & Energy (Index)", "inflation", "monthly", "index"),
    FredSeriesSpec("PCEPI", "US PCE Price Index", "inflation", "monthly", "index"),
    FredSeriesSpec("PCEPILFE", "US Core PCE Price Index", "inflation", "monthly", "index"),
    # Labor & Activity
    FredSeriesSpec("UNRATE", "US Unemployment Rate", "labor", "monthly", "pct"),
    FredSeriesSpec("PAYEMS", "US Total Nonfarm Payrolls (Thousands)", "labor", "monthly", "thousands"),
    FredSeriesSpec("ICSA", "US Initial Jobless Claims", "labor", "weekly", "units"),
    FredSeriesSpec("INDPRO", "US Industrial Production Index", "activity", "monthly", "index"),
    FredSeriesSpec("RSXFS", "US Advance Retail Sales ex Food Services", "activity", "monthly", "usd_mn"),
    FredSeriesSpec("HOUST", "US Housing Starts (SAAR, Thousands)", "housing", "monthly", "thousands"),
    FredSeriesSpec("UMCSENT", "University of Michigan Consumer Sentiment", "sentiment", "monthly", "index"),
    FredSeriesSpec("GDP", "US Nominal GDP (SAAR)", "growth", "quarterly", "usd_bn"),
    FredSeriesSpec("M2SL", "US M2 Money Stock", "liquidity", "monthly", "usd_bn"),
    # Markets & FX
    FredSeriesSpec("VIXCLS", "CBOE Volatility Index (VIX)", "volatility", "daily", "index"),
    FredSeriesSpec("DTWEXBGS", "Nominal Broad US Dollar Index", "fx", "daily", "index"),
    FredSeriesSpec("DCOILWTICO", "WTI Crude Oil Spot Price (USD/bbl)", "commodities", "daily", "usd"),
    FredSeriesSpec("DEXCHUS", "USD/CNY Spot Exchange Rate", "fx", "daily", "rate"),
    FredSeriesSpec("DEXJPUS", "USD/JPY Spot Exchange Rate", "fx", "daily", "rate"),
    FredSeriesSpec("DEXUSEU", "EUR/USD Spot Exchange Rate", "fx", "daily", "rate"),
)

_CATALOG_BY_ID = {s.series_id.upper(): s for s in FRED_DEFAULT_CATALOG}

_MARIADB_DDL = {
    "fred_series_data": """
        CREATE TABLE IF NOT EXISTS fred_series_data (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            series_id VARCHAR(48) NOT NULL,
            series_name VARCHAR(160) NOT NULL,
            category VARCHAR(32) NOT NULL,
            frequency VARCHAR(16) NOT NULL,
            report_date DATE NOT NULL,
            metric_value DECIMAL(20,6) NOT NULL,
            unit VARCHAR(24) NOT NULL,
            raw_value DECIMAL(22,6) DEFAULT NULL,
            raw_unit VARCHAR(24) DEFAULT NULL,
            scale_factor DECIMAL(14,6) DEFAULT NULL,
            source VARCHAR(24) NOT NULL,
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_fred_series_date (series_id, report_date),
            KEY idx_fred_cat_date (category, report_date),
            KEY idx_fred_date (report_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "fred_series_data": """
        CREATE TABLE IF NOT EXISTS fred_series_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            series_id TEXT NOT NULL,
            series_name TEXT NOT NULL,
            category TEXT NOT NULL,
            frequency TEXT NOT NULL,
            report_date DATE NOT NULL,
            metric_value REAL NOT NULL,
            unit TEXT NOT NULL,
            raw_value REAL,
            raw_unit TEXT,
            scale_factor REAL,
            source TEXT NOT NULL,
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (series_id, report_date)
        )
    """,
}


def ensure_fred_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


FredFetcher = Callable[[str, date, date], list[tuple[date, float]] | str]

_FRED_UPSERT_COLS = (
    "series_id", "series_name", "category", "frequency", "report_date",
    "metric_value", "unit", "raw_value", "raw_unit", "scale_factor",
    "source", "dataset_version", "ingested_at",
)


def _parse_fred_csv(
    text_body: str,
    start: date | None = None,
    end: date | None = None,
) -> list[tuple[date, float]]:
    if not text_body or "," not in text_body:
        raise RuntimeError("Empty/non-CSV FRED response")
    df = pd.read_csv(io.StringIO(text_body))
    if df.shape[1] < 2:
        raise RuntimeError("Malformed FRED CSV")
    pairs: list[tuple[date, float]] = []
    for raw_dt, raw_val in zip(df[df.columns[0]], df[df.columns[1]]):
        fv = safe_float(raw_val)
        if fv is None:
            continue
        try:
            d_val = date.fromisoformat(str(raw_dt)[:10])
        except ValueError:
            continue
        if (start is None or d_val >= start) and (end is None or d_val <= end):
            pairs.append((d_val, fv))
    return pairs


def _fetch_fred_api_json(series_id: str, api_key: str, start: date, end: date) -> list[tuple[date, float]]:
    resp = http_get_with_retry(
        "https://api.stlouisfed.org/fred/series/observations",
        params={
            "series_id": series_id,
            "api_key": api_key,
            "file_type": "json",
            "observation_start": start.isoformat(),
            "observation_end": end.isoformat(),
        },
        timeout=20.0,
    )
    pairs: list[tuple[date, float]] = []
    for item in resp.json().get("observations") or []:
        fv = safe_float(item.get("value"))
        if fv is None:
            continue
        try:
            pairs.append((date.fromisoformat(str(item["date"])[:10]), fv))
        except (KeyError, ValueError):
            continue
    return pairs


def fetch_fred_series(series_id: str, start: date, end: date) -> list[tuple[date, float]]:
    """Fetch a single FRED series via official JSON API (if ``FRED_API_KEY`` set) or public CSV."""
    api_key = (os.getenv("FRED_API_KEY") or "").strip()
    if api_key:
        return _fetch_fred_api_json(series_id, api_key, start, end)
    last_exc: Exception | None = None
    for base_url in (
        "https://fred.stlouisfed.org/graph/fredgraph.csv",
        "https://alfred.stlouisfed.org/graph/alfredgraph.csv",
    ):
        try:
            resp = http_get_with_retry(
                base_url,
                params={"id": series_id, "cosd": start.isoformat(), "coed": end.isoformat()},
                timeout=15.0,
                retries=1,
            )
            return _parse_fred_csv(resp.text, start, end)
        except Exception as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc


def _load_existing_fred(engine: Engine, series_ids: Sequence[str]) -> dict[str, list[tuple[date, float]]]:
    clean = sorted({s for s in series_ids if s})
    if not clean:
        return {}
    params = {f"s_{i}": sid for i, sid in enumerate(clean)}
    ph = ", ".join(f":{k}" for k in params)
    out: dict[str, list[tuple[date, float]]] = {}
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    f"SELECT series_id, report_date, metric_value FROM fred_series_data "
                    f"WHERE series_id IN ({ph}) ORDER BY series_id, report_date"
                ),
                params,
            ).fetchall()
        for sid, r_dt, val in rows:
            d_val = r_dt if isinstance(r_dt, date) else date.fromisoformat(str(r_dt)[:10])
            out.setdefault(str(sid), []).append((d_val, float(val)))
    except Exception:
        return {}
    return out


def _resolve_fred_specs(symbols: Sequence[str] | None) -> tuple[FredSeriesSpec, ...]:
    if not symbols:
        return FRED_DEFAULT_CATALOG
    return tuple(
        _CATALOG_BY_ID.get(
            str(s).strip().upper(),
            FredSeriesSpec(str(s).strip().upper(), str(s).strip().upper(), "custom", "daily", "level"),
        )
        for s in symbols
        if str(s).strip()
    )


def _sanitize_error(exc: Exception) -> str:
    return re.sub(r"(api_key=)[^&\s'\"]+", r"\1REDACTED", str(exc))


def _normalize_fred_pairs(raw_output: list[tuple[date, float]] | str) -> list[tuple[date, float]]:
    if isinstance(raw_output, str):
        return _parse_fred_csv(raw_output)
    return list(raw_output)


def _record_fred_spec_rows(
    spec: FredSeriesSpec,
    pairs: list[tuple[date, float]],
    *,
    version_id: str,
    ingested_naive: datetime,
    prior_map: dict[str, list[tuple[date, float]]],
    allow_unit_shift: bool,
    raw_rows: list[dict[str, object]],
    dedup: dict[tuple[str, date], dict[str, object]],
    quarantined: list[str],
) -> date | None:
    for r_dt, fv in pairs:
        raw_rows.append(
            {
                "series_id": spec.series_id, "report_date": r_dt,
                "raw_value": float(fv), "raw_unit": spec.unit, "scale_factor": 1.0,
                "canonical_unit": spec.unit, "metric_value": round(float(fv), 6),
                "dataset_version": version_id,
            }
        )
    if not allow_unit_shift and spec.series_id in prior_map:
        hit = detect_unit_shift(
            prior_map[spec.series_id], pairs,
            series_key=spec.series_id, unit=spec.unit, frequency=spec.frequency,
        )
        if hit is not None:
            logger.error("[free.fred] Quarantining %s: %s", spec.series_id, hit.message)
            quarantined.append(hit.message)
            return None
    max_dt: date | None = None
    for r_dt, fv in pairs:
        val_r = round(float(fv), 6)
        dedup[(spec.series_id, r_dt)] = {
            "series_id": spec.series_id, "series_name": spec.series_name,
            "category": spec.category, "frequency": spec.frequency,
            "report_date": r_dt, "metric_value": val_r, "unit": spec.unit,
            "raw_value": val_r, "raw_unit": spec.unit, "scale_factor": 1.0,
            "source": "fred", "dataset_version": version_id, "ingested_at": ingested_naive,
        }
        max_dt = r_dt if max_dt is None or r_dt > max_dt else max_dt
    return max_dt


def _collect_fred_rows(
    specs: tuple[FredSeriesSpec, ...],
    *,
    start_dt: date,
    end_dt: date,
    fn: FredFetcher,
    fetcher_injected: bool,
    prior_map: dict[str, list[tuple[date, float]]],
    allow_unit_shift: bool,
    version_id: str,
    ingested_naive: datetime,
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[str], list[str], date | None]:
    dedup: dict[tuple[str, date], dict[str, object]] = {}
    raw_rows: list[dict[str, object]] = []
    errors: list[str] = []
    quarantined: list[str] = []
    max_dt: date | None = None
    for spec in specs:
        try:
            pairs = _normalize_fred_pairs(fn(spec.series_id, start_dt, end_dt))
        except Exception as exc:
            errors.append(f"{spec.series_id}: {_sanitize_error(exc)}")
            if len(errors) >= 3 and not raw_rows and not fetcher_injected:
                errors.append("fast-aborted remaining series after 3 consecutive upstream failures")
                break
            continue
        if not pairs:
            errors.append(f"{spec.series_id}: empty")
            continue
        spec_max = _record_fred_spec_rows(
            spec, pairs, version_id=version_id, ingested_naive=ingested_naive,
            prior_map=prior_map, allow_unit_shift=allow_unit_shift,
            raw_rows=raw_rows, dedup=dedup, quarantined=quarantined,
        )
        if spec_max is not None and (max_dt is None or spec_max > max_dt):
            max_dt = spec_max
    return [dedup[k] for k in sorted(dedup)], raw_rows, errors, quarantined, max_dt


def _persist_fred_batch(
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
            dataset_id="free.fred",
            source="fred",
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
            table="fred_series_data",
            columns=_FRED_UPSERT_COLS,
            key_columns=("series_id", "report_date"),
            rows=rows,
        )


def _build_fred_refresh_result(
    *,
    job_id: str,
    started_at: datetime,
    written: int,
    ok_count: int,
    total_specs: int,
    max_dt: date | None,
    version_id: str,
    quality: DataStatus,
    errors: list[str],
    quarantined: list[str],
) -> RefreshJobResult:
    msg = f"Upserted {written:,} FRED rows across {ok_count}/{total_specs} series (latest={max_dt}, version={version_id})."
    if errors:
        msg += f" Errors ({len(errors)}): {'; '.join(errors[:2])}."
    if quarantined:
        msg += f" Quarantined ({len(quarantined)}): {'; '.join(quarantined[:2])}"
    return RefreshJobResult(
        job_id=job_id, dataset_id="free.fred",
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=written, message=msg,
    )


def refresh_fred(
    engine: Engine,
    *,
    start: date | None = None,
    end: date | None = None,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    fetcher: FredFetcher | None = None,
    allow_unit_shift: bool = False,
) -> RefreshJobResult:
    """Ingest FRED series into ``fred_series_data`` with Parquet provenance and shift gating."""
    dataset_id, started_at, job_id = "free.fred", datetime.now(timezone.utc), uuid.uuid4().hex
    specs = _resolve_fred_specs(symbols)
    if not specs:
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="FAILED",
            started_at=started_at, completed_at=datetime.now(timezone.utc), message="No FRED series IDs specified.",
        )
    ensure_fred_tables(engine)
    prior_map = {} if allow_unit_shift else _load_existing_fred(engine, [s.series_id for s in specs])
    ingested_at = datetime.now(timezone.utc)
    version_id = f"fred_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    rows, raw_rows, errors, quarantined, max_dt = _collect_fred_rows(
        specs, start_dt=start or date(2010, 1, 1), end_dt=end or date.today(),
        fn=fetcher or fetch_fred_series, fetcher_injected=fetcher is not None,
        prior_map=prior_map, allow_unit_shift=allow_unit_shift,
        version_id=version_id, ingested_naive=ingested_at.replace(tzinfo=None),
    )
    if not rows:
        hint = " Set FRED_API_KEY in .env to use api.stlouisfed.org if fredgraph.csv is unavailable." if not os.getenv("FRED_API_KEY") else ""
        return RefreshJobResult(
            job_id=job_id, dataset_id=dataset_id, status="FAILED" if quarantined else "UNAVAILABLE",
            started_at=started_at, completed_at=datetime.now(timezone.utc), records_updated=0,
            message=f"No FRED rows ingested ({'; '.join((quarantined + errors)[:3])}).{hint}",
        )
    raw_uri, content_hash = write_raw_parquet(
        pd.DataFrame(raw_rows), raw_root=raw_root, source_name="fred",
        dataset_id=dataset_id, version_id=version_id, as_of_utc=ingested_at,
    ) if raw_rows else ("", "")
    ok_count = len({r["series_id"] for r in rows})
    quality = DataStatus.VALID if (not errors and not quarantined) else DataStatus.DEGRADED
    written = _persist_fred_batch(
        engine, rows=rows, version_id=version_id, ingested_at=ingested_at,
        quality=quality, coverage=ok_count / max(1, len(specs)), raw_uri=raw_uri, content_hash=content_hash,
    )
    publish_notification(dataset_id)
    return _build_fred_refresh_result(
        job_id=job_id, started_at=started_at, written=written, ok_count=ok_count, total_specs=len(specs),
        max_dt=max_dt, version_id=version_id, quality=quality, errors=errors, quarantined=quarantined,
    )


__all__ = [
    "FRED_DEFAULT_CATALOG",
    "FredSeriesSpec",
    "ensure_fred_tables",
    "fetch_fred_series",
    "refresh_fred",
]

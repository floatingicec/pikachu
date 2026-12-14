"""ALFRED (Archival Federal Reserve Economic Data) first-print bitemporal vintage ingestor."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, timezone
import io
import logging
import os
import re
from typing import Callable, Mapping, Optional, Sequence
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy.engine import Engine

from ..pit_vintages import (
    PIT_GRADE_AUTHENTIC,
    PIT_GRADE_LAG_PROXY,
    compute_eop_lag_bdays,
    ensure_pit_vintages_table,
    record_pit_vintages,
)
from ..types import DataStatus, RefreshJobResult
from ._base import http_get_with_retry, safe_float

logger = logging.getLogger(__name__)

ALFRED_REVISION_SERIES: tuple[str, ...] = (
    "PAYEMS",
    "UNRATE",
    "CPIAUCSL",
    "CPILFESL",
    "PCEPI",
    "PCEPILFE",
    "INDPRO",
    "RSXFS",
    "HOUST",
    "GDP",
    "ICSA",
    "M2SL",
    "WALCL",
    "WTREGEN",
)

_DATASET_ID = "free.fred"
_NY_TZ = ZoneInfo("America/New_York")
_FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"
_ALFRED_GRAPH_CSV_URL = "https://alfred.stlouisfed.org/graph/alfredgraph.csv"
_EARLIEST_REALTIME_START = date(1776, 7, 4)


@dataclass(frozen=True)
class AlfredRefreshResult(RefreshJobResult):
    """RefreshJobResult exposing ``rows_written`` alongside ``records_updated``."""

    @property
    def rows_written(self) -> int:
        return self.records_updated


def _parse_iso_date(raw: object) -> date | None:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if raw is None:
        return None
    text_val = str(raw).strip()[:10]
    if len(text_val) != 10:
        return None
    try:
        return date.fromisoformat(text_val)
    except ValueError:
        return None


def _parse_numeric_value(raw: object) -> float | None:
    if isinstance(raw, bool):
        return None
    return safe_float(raw)


def _sanitize_error(exc: Exception) -> str:
    return re.sub(r"(api_key=)[^&\s'\"]+", r"\1REDACTED", str(exc))


def _release_available_at_utc(real_date: date) -> datetime:
    return datetime(
        real_date.year,
        real_date.month,
        real_date.day,
        8,
        30,
        tzinfo=_NY_TZ,
    ).astimezone(timezone.utc)


def _build_vintage_row(
    series_id: str,
    period_end: date,
    real_date: date,
    value: float,
    *,
    grading: int = PIT_GRADE_AUTHENTIC,
) -> dict[str, object]:
    return {
        "dataset_id": _DATASET_ID,
        "series_id": series_id,
        "period_end": period_end,
        "real_date": real_date,
        "available_at": _release_available_at_utc(real_date),
        "vintage_id": f"alfred_{real_date.isoformat()}",
        "value": value,
        "eop_lag": compute_eop_lag_bdays(period_end, real_date),
        "mop_lag": None,
        "grading": grading,
        "source": "alfred",
    }


def parse_alfred_observations_json(
    series_id: str,
    payload: Mapping[str, object],
) -> list[dict[str, object]]:
    """Convert FRED/ALFRED JSON observations into ``pit_vintages`` row dicts."""
    sid = str(series_id).strip().upper()
    if not sid or not isinstance(payload, Mapping):
        return []
    observations = payload.get("observations")
    if not isinstance(observations, Sequence) or isinstance(observations, (str, bytes)):
        return []
    rows: list[dict[str, object]] = []
    for obs in observations:
        if not isinstance(obs, Mapping):
            continue
        val = _parse_numeric_value(obs.get("value"))
        if val is None:
            continue
        period_end = _parse_iso_date(obs.get("date"))
        real_date = _parse_iso_date(obs.get("realtime_start"))
        if period_end is None or real_date is None:
            continue
        rows.append(_build_vintage_row(sid, period_end, real_date, val))
    return rows


def parse_alfred_csv(
    series_id: str,
    csv_text: str,
    vintage_date: date,
    *,
    grading: int = PIT_GRADE_LAG_PROXY,
) -> list[dict[str, object]]:
    """Parse two-column ALFRED CSV text for a single ``vintage_date``."""
    sid = str(series_id).strip().upper()
    v_date = _parse_iso_date(vintage_date)
    if v_date is None:
        raise ValueError(f"vintage_date must be a valid date, got {vintage_date!r}")
    if not sid or not isinstance(csv_text, str) or "," not in csv_text:
        return []
    rows: list[dict[str, object]] = []
    for record in csv.reader(io.StringIO(csv_text)):
        if len(record) < 2:
            continue
        period_end = _parse_iso_date(record[0])
        if period_end is None:
            continue
        val = _parse_numeric_value(record[1])
        if val is None:
            continue
        rows.append(_build_vintage_row(sid, period_end, v_date, val, grading=grading))
    return rows


def _fetch_alfred_api_json(
    series_id: str,
    api_key: str,
    start: Optional[date],
    eff_end: date,
) -> Mapping[str, object]:
    params: dict[str, str] = {
        "series_id": series_id,
        "api_key": api_key,
        "file_type": "json",
        "output_type": "1",
        "realtime_start": (start or _EARLIEST_REALTIME_START).isoformat(),
        "realtime_end": eff_end.isoformat(),
    }
    if start is not None:
        params["observation_start"] = start.isoformat()
    params["observation_end"] = eff_end.isoformat()
    resp = http_get_with_retry(_FRED_OBSERVATIONS_URL, params=params, timeout=25.0)
    return resp.json()


def _fetch_alfred_csv_fallback(
    series_id: str,
    start: Optional[date],
    eff_end: date,
) -> str:
    params: dict[str, str] = {
        "id": series_id,
        "vintage_date": eff_end.isoformat(),
        "coed": eff_end.isoformat(),
    }
    if start is not None:
        params["cosd"] = start.isoformat()
    resp = http_get_with_retry(
        _ALFRED_GRAPH_CSV_URL,
        params=params,
        timeout=20.0,
        retries=1,
    )
    if not resp.text or "," not in resp.text:
        raise RuntimeError(f"Empty/non-CSV ALFRED response for {series_id}")
    return resp.text


def fetch_alfred_series(
    series_id: str,
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> Mapping[str, object] | str:
    """Fetch ALFRED vintages via ``FRED_API_KEY`` JSON API or governed CSV fallback."""
    eff_end = end or date.today()
    api_key = (os.getenv("FRED_API_KEY") or "").strip()
    if api_key:
        return _fetch_alfred_api_json(series_id, api_key, start, eff_end)
    return _fetch_alfred_csv_fallback(series_id, start, eff_end)


def _parse_fetched_payload(
    series_id: str,
    payload: object,
    vintage_date: date,
) -> list[dict[str, object]]:
    if isinstance(payload, Mapping):
        return parse_alfred_observations_json(series_id, payload)
    if isinstance(payload, str):
        return parse_alfred_csv(series_id, payload, vintage_date)
    raise TypeError(f"Unsupported ALFRED payload type: {type(payload).__name__}")


def _ingest_alfred_targets(
    engine: Engine,
    targets: Sequence[str],
    start: Optional[date],
    end: Optional[date],
    fetch_fn: Callable[..., object],
) -> tuple[int, int, list[str]]:
    eff_end = end or date.today()
    rows_written = 0
    ok_count = 0
    errors: list[str] = []
    for sid in targets:
        try:
            payload = fetch_fn(sid, start, end)
            parsed = _parse_fetched_payload(sid, payload, eff_end)
        except Exception as exc:
            safe_err = _sanitize_error(exc)
            logger.warning("ALFRED fetch/parse failed for %s: %s", sid, safe_err)
            errors.append(f"{sid}: {safe_err}")
            continue
        if not parsed:
            errors.append(f"{sid}: empty")
            continue
        rows_written += record_pit_vintages(engine, parsed)
        ok_count += 1
    return rows_written, ok_count, errors


def refresh_alfred_vintages(
    engine: Engine,
    *,
    series_ids: Optional[Sequence[str]] = None,
    start: Optional[date] = None,
    end: Optional[date] = None,
    fetcher: Optional[Callable[..., object]] = None,
) -> RefreshJobResult:
    """Ingest first-print and revised ALFRED vintages into ``pit_vintages``."""
    started_at, job_id = datetime.now(timezone.utc), uuid.uuid4().hex
    targets = (
        ALFRED_REVISION_SERIES
        if series_ids is None
        else tuple(str(s).strip().upper() for s in series_ids if str(s).strip())
    )
    if not targets:
        return AlfredRefreshResult(
            job_id=job_id, dataset_id=_DATASET_ID, status=DataStatus.UNAVAILABLE,
            started_at=started_at, completed_at=datetime.now(timezone.utc),
            records_updated=0, message="No ALFRED series IDs specified.",
        )
    ensure_pit_vintages_table(engine)
    rows_written, ok_count, errors = _ingest_alfred_targets(
        engine, targets, start, end, fetcher or fetch_alfred_series,
    )
    if ok_count == 0:
        status = DataStatus.UNAVAILABLE
        msg = f"ALFRED vintage refresh unavailable ({'; '.join(errors[:3])})."
    elif errors:
        status = DataStatus.DEGRADED
        msg = (
            f"Recorded {rows_written:,} ALFRED vintages across "
            f"{ok_count}/{len(targets)} series; errors: {'; '.join(errors[:2])}."
        )
    else:
        status = DataStatus.VALID
        msg = f"Recorded {rows_written:,} ALFRED vintages across {ok_count}/{len(targets)} series."
    return AlfredRefreshResult(
        job_id=job_id, dataset_id=_DATASET_ID, status=status,
        started_at=started_at, completed_at=datetime.now(timezone.utc),
        records_updated=rows_written, message=msg,
    )


__all__ = [
    "ALFRED_REVISION_SERIES",
    "AlfredRefreshResult",
    "fetch_alfred_series",
    "parse_alfred_csv",
    "parse_alfred_observations_json",
    "refresh_alfred_vintages",
]

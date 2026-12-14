"""Bitemporal point-in-time (PIT) vintages ledger and lag-shifted proxy helpers."""

from __future__ import annotations

from datetime import date, datetime, timezone
import logging
import math
import re
from typing import Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from .types import DataStatus, DataWarning

logger = logging.getLogger(__name__)

PIT_GRADE_AUTHENTIC = 1
PIT_GRADE_LAG_PROXY = 2
PIT_GRADE_UNVERIFIED = 3

_VALID_GRADINGS = frozenset({
    PIT_GRADE_AUTHENTIC,
    PIT_GRADE_LAG_PROXY,
    PIT_GRADE_UNVERIFIED,
})
_RELEASE_TIME_RE = re.compile(r"^\d{2}:\d{2}$")
_UTC_TEXT_FMT = "%Y-%m-%d %H:%M:%S.%f"
_INSERT_COLUMNS = (
    "dataset_id",
    "series_id",
    "period_end",
    "real_date",
    "available_at",
    "vintage_id",
    "value",
    "eop_lag",
    "mop_lag",
    "grading",
    "source",
)
_QUERY_COLUMNS = (
    "period_end",
    "real_date",
    "available_at",
    "vintage_id",
    "value",
    "eop_lag",
    "mop_lag",
    "grading",
    "source",
)
_PROXY_EXTRA_COLUMNS = ("real_date", "available_at", "eop_lag", "grading")

_MARIADB_DDL = (
    """
    CREATE TABLE IF NOT EXISTS pit_vintages (
        dataset_id VARCHAR(128) NOT NULL,
        series_id VARCHAR(128) NOT NULL,
        period_end DATE NOT NULL,
        real_date DATE NOT NULL,
        available_at DATETIME(6) NOT NULL,
        vintage_id VARCHAR(128) NOT NULL,
        value DOUBLE NULL,
        eop_lag INT NULL,
        mop_lag INT NULL,
        grading TINYINT NOT NULL DEFAULT 3,
        source VARCHAR(64) NOT NULL DEFAULT '',
        ingested_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (dataset_id, series_id, period_end, vintage_id),
        INDEX idx_pit_vintages_lookup (dataset_id, series_id, period_end, available_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
)

_SQLITE_DDL = (
    """
    CREATE TABLE IF NOT EXISTS pit_vintages (
        dataset_id TEXT NOT NULL,
        series_id TEXT NOT NULL,
        period_end TEXT NOT NULL,
        real_date TEXT NOT NULL,
        available_at TEXT NOT NULL,
        vintage_id TEXT NOT NULL,
        value REAL NULL,
        eop_lag INTEGER NULL,
        mop_lag INTEGER NULL,
        grading INTEGER NOT NULL DEFAULT 3,
        source TEXT NOT NULL DEFAULT '',
        ingested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (dataset_id, series_id, period_end, vintage_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_pit_vintages_lookup
    ON pit_vintages (dataset_id, series_id, period_end, available_at)
    """,
)


def _dialect_name(engine: Engine) -> str:
    return str(getattr(getattr(engine, "dialect", None), "name", "")).lower()


def _require_utc_datetime(value: object, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _coerce_date(value: object, label: str) -> date:
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            raise ValueError(f"{label} must not be NaT")
        return value.date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        return date.fromisoformat(value.strip()[:10])
    raise ValueError(f"{label} must be a valid date, got {value!r}")


def _encode_date(value: date, dialect: str) -> date | str:
    return value.isoformat() if dialect == "sqlite" else value


def _encode_utc_datetime(utc_dt: datetime, dialect: str) -> datetime | str:
    if dialect == "sqlite":
        return utc_dt.strftime(_UTC_TEXT_FMT)
    return utc_dt.replace(tzinfo=None)


def _parse_db_datetime_utc(value: object) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value))
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _coerce_optional_float(value: object, label: str) -> float | None:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{label} must be numeric, not bool")
    fv = float(value)  # type: ignore[arg-type]
    if math.isnan(fv):
        return None
    if not math.isfinite(fv):
        raise ValueError(f"{label} must be finite, got {value!r}")
    return fv


def _coerce_optional_int(value: object, label: str) -> int | None:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{label} must be an integer, not bool")
    if isinstance(value, (float, np.floating)):
        fv = float(value)
        if math.isnan(fv):
            return None
        if not math.isfinite(fv) or not fv.is_integer():
            raise ValueError(f"{label} must be an integer, got {value!r}")
        return int(fv)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return int(value)  # type: ignore[arg-type]


def _parse_release_time(release_time_local: str) -> tuple[int, int]:
    if not isinstance(release_time_local, str) or not _RELEASE_TIME_RE.fullmatch(release_time_local):
        raise ValueError(f"release_time_local must match HH:MM, got {release_time_local!r}")
    hour, minute = int(release_time_local[:2]), int(release_time_local[3:])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"release_time_local out of range: {release_time_local!r}")
    return hour, minute


def _require_nonempty_str(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _normalize_vintage_row(row: Mapping[str, object], dialect: str) -> dict[str, object]:
    period_end = _coerce_date(row["period_end"], "period_end")
    real_date = _coerce_date(row["real_date"], "real_date")
    available_utc = _require_utc_datetime(row["available_at"], "available_at")
    eop_lag = (
        _coerce_optional_int(row["eop_lag"], "eop_lag")
        if "eop_lag" in row
        else compute_eop_lag_bdays(period_end, real_date)
    )
    grading_raw = row.get("grading", PIT_GRADE_UNVERIFIED)
    grading = _coerce_optional_int(grading_raw, "grading")
    if grading not in _VALID_GRADINGS:
        raise ValueError(f"grading must be in {{1, 2, 3}}, got {grading_raw!r}")
    source_raw = row.get("source")
    return {
        "dataset_id": _require_nonempty_str(row["dataset_id"], "dataset_id"),
        "series_id": _require_nonempty_str(row["series_id"], "series_id"),
        "period_end": _encode_date(period_end, dialect),
        "real_date": _encode_date(real_date, dialect),
        "available_at": _encode_utc_datetime(available_utc, dialect),
        "vintage_id": _require_nonempty_str(row["vintage_id"], "vintage_id"),
        "value": _coerce_optional_float(row.get("value"), "value"),
        "eop_lag": eop_lag,
        "mop_lag": _coerce_optional_int(row.get("mop_lag"), "mop_lag"),
        "grading": grading,
        "source": "" if source_raw is None else str(source_raw),
    }


def ensure_pit_vintages_table(engine: Engine) -> None:
    """Create the bitemporal ``pit_vintages`` table and lookup index idempotently."""
    ddl_statements = _SQLITE_DDL if _dialect_name(engine) == "sqlite" else _MARIADB_DDL
    with engine.begin() as conn:
        for ddl in ddl_statements:
            conn.execute(text(ddl))


def compute_eop_lag_bdays(period_end: date, real_date: date) -> int:
    """Return business-day lag between ``period_end`` and ``real_date``, floored at 0."""
    p_end = _coerce_date(period_end, "period_end")
    r_date = _coerce_date(real_date, "real_date")
    bdays = int(
        np.busday_count(
            np.datetime64(p_end.isoformat(), "D"),
            np.datetime64(r_date.isoformat(), "D"),
        )
    )
    return max(0, bdays)


def record_pit_vintages(engine: Engine, rows: Sequence[Mapping[str, object]]) -> int:
    """Append-only insert of bitemporal vintages; never overwrites existing rows."""
    if not rows:
        return 0
    dialect = _dialect_name(engine)
    normalized = [_normalize_vintage_row(row, dialect) for row in rows]
    col_list = ", ".join(_INSERT_COLUMNS)
    val_list = ", ".join(f":{col}" for col in _INSERT_COLUMNS)
    verb = "INSERT OR IGNORE" if dialect == "sqlite" else "INSERT IGNORE"
    stmt = text(f"{verb} INTO pit_vintages ({col_list}) VALUES ({val_list})")
    inserted = 0
    batch_size = 400
    with engine.begin() as conn:
        for start in range(0, len(normalized), batch_size):
            batch = normalized[start : start + batch_size]
            result = conn.execute(stmt, batch)
            if result.rowcount is not None and result.rowcount >= 0:
                inserted += int(result.rowcount)
    logger.debug("Recorded %d/%d new pit_vintages rows", inserted, len(normalized))
    return inserted


def _build_pit_as_of_sql(extra_clauses: Sequence[str]) -> str:
    col_list = ", ".join(_QUERY_COLUMNS)
    date_filter = " ".join(extra_clauses)
    return f"""
        SELECT {col_list}
        FROM (
            SELECT {col_list},
                   ROW_NUMBER() OVER (
                       PARTITION BY period_end
                       ORDER BY available_at DESC, vintage_id DESC
                   ) AS rn
            FROM pit_vintages
            WHERE dataset_id = :dataset_id
              AND series_id = :series_id
              AND available_at <= :decision_ts
              {date_filter}
        ) ranked
        WHERE rn = 1
        ORDER BY period_end ASC
    """


def _row_mapping_to_record(m: Mapping[str, object]) -> dict[str, object]:
    return {
        "period_end": _coerce_date(m["period_end"], "period_end"),
        "real_date": _coerce_date(m["real_date"], "real_date"),
        "available_at": _parse_db_datetime_utc(m["available_at"]),
        "vintage_id": str(m["vintage_id"]),
        "value": m["value"],
        "eop_lag": m["eop_lag"],
        "mop_lag": m["mop_lag"],
        "grading": int(m["grading"]),  # type: ignore[arg-type]
        "source": str(m["source"]),
    }


def query_pit_as_of(
    engine: Engine,
    dataset_id: str,
    series_id: str,
    decision_ts_utc: datetime,
    *,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> pd.DataFrame:
    """Query latest vintage per ``period_end`` with ``available_at <= decision_ts_utc``."""
    cutoff_utc = _require_utc_datetime(decision_ts_utc, "decision_ts_utc")
    dialect = _dialect_name(engine)
    params: dict[str, object] = {
        "dataset_id": _require_nonempty_str(dataset_id, "dataset_id"),
        "series_id": _require_nonempty_str(series_id, "series_id"),
        "decision_ts": _encode_utc_datetime(cutoff_utc, dialect),
    }
    extra_clauses: list[str] = []
    if start_date is not None:
        extra_clauses.append("AND period_end >= :start_date")
        params["start_date"] = _encode_date(_coerce_date(start_date, "start_date"), dialect)
    if end_date is not None:
        extra_clauses.append("AND period_end <= :end_date")
        params["end_date"] = _encode_date(_coerce_date(end_date, "end_date"), dialect)
    sql = text(_build_pit_as_of_sql(extra_clauses))
    with engine.connect() as conn:
        mappings = conn.execute(sql, params).mappings().all()
    if not mappings:
        return pd.DataFrame(columns=list(_QUERY_COLUMNS))
    records = [_row_mapping_to_record(m) for m in mappings]
    return pd.DataFrame(records, columns=list(_QUERY_COLUMNS))


def _shift_date_to_available_utc(
    raw_val: object,
    eop_lag_days: int,
    hour: int,
    minute: int,
    tz: ZoneInfo,
) -> tuple[date, datetime] | None:
    if raw_val is None or pd.isna(raw_val):
        return None
    period_d = _coerce_date(raw_val, "date_col")
    shifted = np.busday_offset(
        np.datetime64(period_d.isoformat(), "D"),
        eop_lag_days,
        roll="forward",
    )
    real_d = date.fromisoformat(str(shifted))
    avail_utc = datetime(
        real_d.year, real_d.month, real_d.day, hour, minute, tzinfo=tz
    ).astimezone(timezone.utc)
    return real_d, avail_utc


def _empty_proxy_frame(df: pd.DataFrame) -> pd.DataFrame:
    cols = list(df.columns) + [c for c in _PROXY_EXTRA_COLUMNS if c not in df.columns]
    return pd.DataFrame(columns=cols)


def _make_lag_proxy_warning(
    date_col: str,
    eop_lag_days: int,
    release_time_local: str,
    tz_name: str,
    cutoff_utc: datetime,
) -> DataWarning:
    return DataWarning(
        code="REVISED_PROXY_LAG_SHIFTED",
        message=(
            f"Applied {eop_lag_days}-business-day lag-shifted PIT proxy "
            f"at {release_time_local} {tz_name}; revised series degraded."
        ),
        severity="warning",
        details={
            "date_col": date_col,
            "eop_lag_days": eop_lag_days,
            "release_time_local": release_time_local,
            "timezone": tz_name,
            "decision_ts_utc": cutoff_utc.isoformat(),
        },
    )


def apply_lag_shifted_proxy(
    df: pd.DataFrame,
    *,
    date_col: str,
    eop_lag_days: int,
    release_time_local: str,
    tz_name: str,
    decision_ts_utc: datetime,
) -> tuple[pd.DataFrame, DataStatus, tuple[DataWarning, ...]]:
    """Shift an unvintaged frame forward by ``eop_lag_days`` bdays and tag DEGRADED."""
    cutoff_utc = _require_utc_datetime(decision_ts_utc, "decision_ts_utc")
    if type(eop_lag_days) is not int or eop_lag_days < 0:
        raise ValueError(f"eop_lag_days must be a non-negative integer, got {eop_lag_days!r}")
    hour, minute = _parse_release_time(release_time_local)
    tz = ZoneInfo(tz_name)
    warning = _make_lag_proxy_warning(date_col, eop_lag_days, release_time_local, tz_name, cutoff_utc)
    if date_col not in df.columns:
        raise KeyError(f"date_col {date_col!r} not found in DataFrame columns")
    if df.empty:
        return _empty_proxy_frame(df), DataStatus.DEGRADED, (warning,)
    keep_positions: list[int] = []
    real_dates: list[date] = []
    avail_times: list[datetime] = []
    for pos, raw_val in enumerate(df[date_col].tolist()):
        shifted = _shift_date_to_available_utc(raw_val, eop_lag_days, hour, minute, tz)
        if shifted is not None and shifted[1] <= cutoff_utc:
            keep_positions.append(pos)
            real_dates.append(shifted[0])
            avail_times.append(shifted[1])
    if not keep_positions:
        return _empty_proxy_frame(df), DataStatus.DEGRADED, (warning,)
    filtered = df.iloc[keep_positions].copy().reset_index(drop=True)
    filtered["real_date"] = real_dates
    filtered["available_at"] = avail_times
    filtered["eop_lag"] = eop_lag_days
    filtered["grading"] = PIT_GRADE_LAG_PROXY
    return filtered, DataStatus.DEGRADED, (warning,)


__all__ = [
    "PIT_GRADE_AUTHENTIC",
    "PIT_GRADE_LAG_PROXY",
    "PIT_GRADE_UNVERIFIED",
    "apply_lag_shifted_proxy",
    "compute_eop_lag_bdays",
    "ensure_pit_vintages_table",
    "query_pit_as_of",
    "record_pit_vintages",
]

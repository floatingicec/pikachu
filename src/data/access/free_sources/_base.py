"""Shared HTTP, Parquet archiving, lineage publication, and SQL upsert helpers for free data sources."""

from __future__ import annotations

from datetime import date, datetime, timezone
import logging
import math
import os
from pathlib import Path
import time
from typing import Any, Mapping, Sequence
import uuid

import pandas as pd
import requests
from sqlalchemy import text
from sqlalchemy.engine import Engine

from ..storage.mariadb import notify_publish_listeners
from ..storage.raw_parquet import frame_content_hash
from ..types import DataStatus


def _sqlite_bind_params(row: Mapping[str, object]) -> dict[str, object]:
    """Normalize date/datetime values to ISO strings for SQLite parameter binding."""
    out: dict[str, object] = {}
    for k, v in row.items():
        if isinstance(v, datetime):
            out[k] = v.strftime("%Y-%m-%d %H:%M:%S.%f")
        elif isinstance(v, date):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[4]


def resolve_raw_root(raw_root: Path | str | None) -> Path:
    if raw_root is not None:
        return Path(raw_root)
    env_raw = os.getenv("PIKACHU_RAW_DATA_ROOT")
    if env_raw:
        return Path(env_raw)
    unified = os.getenv("PIKACHU_UNIFIED_DATA_ROOT") or os.getenv("PIKACHU_DATA_ROOT")
    if unified:
        return Path(unified) / "raw"
    return _PROJECT_ROOT / "data" / "raw"


def http_get_with_retry(
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, Any] | None = None,
    timeout: float = 20.0,
    retries: int = 2,
    backoff_seconds: float = 0.8,
    session: requests.Session | None = None,
) -> requests.Response:
    """Perform a strictly TLS-verified HTTP GET with bounded retry on 429/5xx."""
    req_headers = {"User-Agent": "PikachuDAO/1.0 (+https://localhost/pikachu)"}
    if headers:
        req_headers.update(headers)
    client = session or requests
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = client.get(url, headers=req_headers, params=params, timeout=timeout)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(backoff_seconds * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(backoff_seconds * (attempt + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc


def safe_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        fv = float(value)
        return fv if math.isfinite(fv) else None
    s = str(value).strip().replace(",", "")
    if not s or s in {".", "NA", "N/A", "nan", "NaN", "None", "-", "--"}:
        return None
    try:
        fv = float(s)
        return fv if math.isfinite(fv) else None
    except ValueError:
        return None


def safe_int(value: object) -> int | None:
    fv = safe_float(value)
    if fv is None:
        return None
    return int(round(fv))


def write_raw_parquet(
    frame: pd.DataFrame,
    *,
    raw_root: Path | str | None,
    source_name: str,
    dataset_id: str,
    version_id: str,
    as_of_utc: datetime,
) -> tuple[str, str]:
    """Archive an immutable Parquet snapshot under ``raw/free/<source_name>/<dataset_id>/``."""
    root = resolve_raw_root(raw_root)
    content_hash = frame_content_hash(frame)
    safe_src = source_name.replace("+", "_").replace("/", "_")
    target_dir = root / "free" / safe_src / dataset_id / as_of_utc.strftime("%Y-%m-%d")
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{version_id}.parquet"
    tmp_path = target_dir / f".{version_id}.{uuid.uuid4().hex[:8]}.tmp"
    frame.to_parquet(tmp_path, index=False)
    os.replace(tmp_path, target_path)
    return str(target_path), content_hash


def record_dataset_version(
    conn,
    *,
    version_id: str,
    dataset_id: str,
    source: str,
    available_at: datetime,
    ingested_at: datetime,
    quality_status: DataStatus,
    coverage: float,
    raw_uri: str,
    content_hash: str,
) -> None:
    try:
        dialect = getattr(getattr(conn, "dialect", None), "name", "")
        params: dict[str, object] = {
            "version_id": version_id,
            "dataset_id": dataset_id,
            "contract_version": 1,
            "source": source,
            "provider_timestamp": available_at.replace(tzinfo=None),
            "available_at": available_at.replace(tzinfo=None),
            "ingested_at": ingested_at.replace(tzinfo=None),
            "quality_status": quality_status.value,
            "coverage": round(float(coverage), 6),
            "raw_uri": raw_uri,
            "content_hash": content_hash,
        }
        if dialect == "sqlite":
            params = _sqlite_bind_params(params)
        conn.execute(
            text(
                """
                INSERT INTO dataset_versions
                    (version_id, dataset_id, contract_version, source,
                     provider_timestamp, available_at, ingested_at,
                     quality_status, coverage, raw_uri, content_hash, published)
                VALUES
                    (:version_id, :dataset_id, :contract_version, :source,
                     :provider_timestamp, :available_at, :ingested_at,
                     :quality_status, :coverage, :raw_uri, :content_hash, 1)
                """
            ),
            params,
        )
    except Exception as exc:
        logger.warning("dataset_versions insert skipped/failed for %s: %s", dataset_id, exc)


def upsert_rows(
    conn,
    *,
    dialect: str,
    table: str,
    columns: Sequence[str],
    key_columns: Sequence[str],
    rows: list[dict[str, object]],
    batch_size: int = 400,
) -> int:
    """Idempotent batched upsert compatible with both MariaDB and SQLite."""
    if not rows:
        return 0
    col_list = ", ".join(columns)
    val_list = ", ".join(f":{c}" for c in columns)
    key_set = set(key_columns)
    update_cols = [c for c in columns if c not in key_set]
    if dialect == "sqlite":
        conflict = ", ".join(key_columns)
        if update_cols:
            updates = ", ".join(f"{c} = excluded.{c}" for c in update_cols)
            sql = f"INSERT INTO {table} ({col_list}) VALUES ({val_list}) ON CONFLICT ({conflict}) DO UPDATE SET {updates}"
        else:
            sql = f"INSERT OR IGNORE INTO {table} ({col_list}) VALUES ({val_list})"
    else:
        if update_cols:
            updates = ", ".join(f"{c} = VALUES({c})" for c in update_cols)
            sql = f"INSERT INTO {table} ({col_list}) VALUES ({val_list}) ON DUPLICATE KEY UPDATE {updates}"
        else:
            sql = f"INSERT IGNORE INTO {table} ({col_list}) VALUES ({val_list})"
    stmt = text(sql)
    for i in range(0, len(rows), batch_size):
        chunk = rows[i:i + batch_size]
        if dialect == "sqlite":
            chunk = [_sqlite_bind_params(r) for r in chunk]
        conn.execute(stmt, chunk)
    return len(rows)


def ensure_tables(engine: Engine, mariadb_ddl: Mapping[str, str], sqlite_ddl: Mapping[str, str]) -> None:
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    ddl_map = sqlite_ddl if dialect == "sqlite" else mariadb_ddl
    with engine.begin() as conn:
        for ddl in ddl_map.values():
            conn.execute(text(ddl))


def date_to_utc(d: date | None, fallback: datetime) -> datetime:
    if d is None:
        return fallback
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def publish_notification(dataset_id: str) -> None:
    notify_publish_listeners(dataset_id)


__all__ = [
    "date_to_utc",
    "ensure_tables",
    "http_get_with_retry",
    "publish_notification",
    "record_dataset_version",
    "resolve_raw_root",
    "safe_float",
    "safe_int",
    "upsert_rows",
    "write_raw_parquet",
]

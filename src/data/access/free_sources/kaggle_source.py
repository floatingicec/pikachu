"""Kaggle REST API v1 governed dataset downloader & Parquet registry adapter (`free.kaggle`)."""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
import logging
import os
from pathlib import Path
from typing import Callable, Sequence
import uuid
import zipfile

import pandas as pd
import requests
from sqlalchemy import text
from sqlalchemy.engine import Engine

from ..storage.raw_parquet import frame_content_hash
from ..types import DataStatus, RefreshJobResult
from ._base import (
    ensure_tables,
    publish_notification,
    record_dataset_version,
    resolve_raw_root,
    upsert_rows,
)

logger = logging.getLogger(__name__)

KAGGLE_DOWNLOAD_TMPL = "https://www.kaggle.com/api/v1/datasets/download/{owner}/{slug}"

_MARIADB_DDL = {
    "kaggle_dataset_registry": """
        CREATE TABLE IF NOT EXISTS kaggle_dataset_registry (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            dataset_slug VARCHAR(160) NOT NULL,
            file_name VARCHAR(255) NOT NULL,
            row_count BIGINT NOT NULL DEFAULT 0,
            column_count INT NOT NULL DEFAULT 0,
            columns_json TEXT DEFAULT NULL,
            parquet_uri VARCHAR(512) NOT NULL,
            content_hash VARCHAR(64) NOT NULL,
            source VARCHAR(24) NOT NULL DEFAULT 'kaggle',
            dataset_version VARCHAR(64) DEFAULT NULL,
            ingested_at DATETIME NOT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uk_kaggle_slug_file (dataset_slug, file_name),
            KEY idx_kaggle_ingested (ingested_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
}

_SQLITE_DDL = {
    "kaggle_dataset_registry": """
        CREATE TABLE IF NOT EXISTS kaggle_dataset_registry (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dataset_slug TEXT NOT NULL,
            file_name TEXT NOT NULL,
            row_count INTEGER NOT NULL DEFAULT 0,
            column_count INTEGER NOT NULL DEFAULT 0,
            columns_json TEXT,
            parquet_uri TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'kaggle',
            dataset_version TEXT,
            ingested_at TIMESTAMP NOT NULL,
            UNIQUE (dataset_slug, file_name)
        )
    """,
}


def ensure_kaggle_tables(engine: Engine) -> None:
    ensure_tables(engine, _MARIADB_DDL, _SQLITE_DDL)


def resolve_kaggle_credentials(kaggle_json_path: Path | None = None) -> tuple[str, str] | tuple[str, None] | None:
    """Resolve Kaggle credentials from env vars or ``~/.kaggle/kaggle.json``.

    Returns:
      - ``(username, key)`` for HTTP Basic Auth
      - ``(bearer_token, None)`` for ``KAGGLE_API_TOKEN`` Bearer Auth
      - ``None`` when no credentials are configured (adapter fails closed)
    """
    user = (os.getenv("KAGGLE_USERNAME") or "").strip()
    key = (os.getenv("KAGGLE_KEY") or "").strip()
    if user and key:
        return (user, key)

    token = (os.getenv("KAGGLE_API_TOKEN") or "").strip()
    if token:
        if ":" in token and not token.startswith("KGAT_"):
            u, k = token.split(":", 1)
            if u.strip() and k.strip():
                return (u.strip(), k.strip())
        return (token, None)

    cfg_path = kaggle_json_path or (Path.home() / ".kaggle" / "kaggle.json")
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            u = str(data.get("username") or "").strip()
            k = str(data.get("key") or "").strip()
            if u and k:
                return (u, k)
        except Exception as exc:
            logger.warning("Failed to parse %s: %s", cfg_path, exc)
    return None


def download_kaggle_zip(
    dataset_slug: str,
    creds: tuple[str, str] | tuple[str, None],
    *,
    timeout: float = 60.0,
) -> bytes:
    """Download a Kaggle dataset archive as ZIP bytes via REST API v1."""
    slug_clean = dataset_slug.strip().strip("/")
    if "/" not in slug_clean:
        raise ValueError(f"Invalid Kaggle dataset slug {dataset_slug!r}; expected 'owner/dataset-name'.")
    owner, slug = slug_clean.split("/", 1)
    url = KAGGLE_DOWNLOAD_TMPL.format(owner=owner, slug=slug)
    headers = {"User-Agent": "PikachuDAO/1.0 (+https://localhost/pikachu)"}
    auth = None
    if creds[1] is None:
        headers["Authorization"] = f"Bearer {creds[0]}"
    else:
        auth = (creds[0], creds[1])
    resp = requests.get(url, headers=headers, auth=auth, timeout=timeout, allow_redirects=True)
    resp.raise_for_status()
    return resp.content


def _read_member_dataframe(member_name: str, raw_bytes: bytes) -> pd.DataFrame | None:
    lower = member_name.lower()
    if lower.endswith(".csv"):
        return pd.read_csv(io.BytesIO(raw_bytes))
    if lower.endswith(".tsv"):
        return pd.read_csv(io.BytesIO(raw_bytes), sep="\t")
    if lower.endswith(".parquet"):
        return pd.read_parquet(io.BytesIO(raw_bytes))
    if lower.endswith(".json"):
        try:
            return pd.read_json(io.BytesIO(raw_bytes))
        except ValueError:
            return pd.read_json(io.BytesIO(raw_bytes), lines=True)
    return None


KaggleZipFetcher = Callable[[str, tuple[str, str] | tuple[str, None]], bytes]


def refresh_kaggle(
    engine: Engine,
    *,
    symbols: Sequence[str] | None = None,
    raw_root: Path | str | None = None,
    credentials: tuple[str, str] | tuple[str, None] | None = None,
    kaggle_json_path: Path | None = None,
    zip_fetcher: KaggleZipFetcher | None = None,
) -> RefreshJobResult:
    """Download requested Kaggle datasets (``symbols=['owner/slug', ...]``) to Parquet & register metadata.

    Strictly fail-closed (``status='UNAVAILABLE'``) when credentials or slugs are missing.
    """
    dataset_id = "free.kaggle"
    started_at = datetime.now(timezone.utc)
    job_id = uuid.uuid4().hex

    ensure_kaggle_tables(engine)
    creds = credentials if credentials is not None else resolve_kaggle_credentials(kaggle_json_path)
    if creds is None:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="UNAVAILABLE",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message=(
                "Kaggle credentials not configured. Set KAGGLE_USERNAME and KAGGLE_KEY "
                "(or KAGGLE_API_TOKEN) in .env, or place kaggle.json in ~/.kaggle/kaggle.json."
            ),
        )

    slugs = tuple(str(s).strip().strip("/") for s in (symbols or ()) if str(s).strip())
    if not slugs:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="UNAVAILABLE",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message="No Kaggle dataset slugs supplied; pass symbols=['owner/dataset-slug'] to refresh.",
        )

    fn = zip_fetcher or download_kaggle_zip
    ingested_at = datetime.now(timezone.utc)
    version_id = f"kaggle_{ingested_at.strftime('%Y%m%dT%H%M%SZ')}_{job_id[:8]}"
    ingested_naive = ingested_at.replace(tzinfo=None)
    root = resolve_raw_root(raw_root)

    rows: list[dict[str, object]] = []
    errors: list[str] = []
    first_uri = ""
    first_hash = ""

    for slug in slugs:
        try:
            payload = fn(slug, creds)
            safe_slug = slug.replace("/", "__")
            out_dir = root / "free" / "kaggle" / safe_slug / ingested_at.strftime("%Y-%m-%d")
            out_dir.mkdir(parents=True, exist_ok=True)
            extracted_any = False

            with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    fname = Path(info.filename).name
                    df = _read_member_dataframe(fname, zf.read(info))
                    if df is None:
                        continue
                    c_hash = frame_content_hash(df)
                    pq_name = f"{Path(fname).stem}_{version_id}.parquet"
                    pq_path = out_dir / pq_name
                    tmp_path = out_dir / f".{pq_name}.{uuid.uuid4().hex[:8]}.tmp"
                    df.to_parquet(tmp_path, index=False)
                    os.replace(tmp_path, pq_path)
                    uri = str(pq_path)
                    if not first_uri:
                        first_uri, first_hash = uri, c_hash
                    rows.append(
                        {
                            "dataset_slug": slug,
                            "file_name": fname[:255],
                            "row_count": int(len(df)),
                            "column_count": int(len(df.columns)),
                            "columns_json": json.dumps([str(c) for c in df.columns]),
                            "parquet_uri": uri[:512],
                            "content_hash": c_hash,
                            "source": "kaggle",
                            "dataset_version": version_id,
                            "ingested_at": ingested_naive,
                        }
                    )
                    extracted_any = True
            if not extracted_any:
                errors.append(f"{slug}: no tabular CSV/TSV/Parquet/JSON files found in archive")
        except Exception as exc:
            errors.append(f"{slug}: {exc}")

    if not rows:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="UNAVAILABLE",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message=f"No Kaggle files archived ({'; '.join(errors[:3])}).",
        )

    ok_slugs = len({str(r["dataset_slug"]) for r in rows})
    coverage = ok_slugs / max(1, len(slugs))
    quality = DataStatus.VALID if not errors else DataStatus.DEGRADED
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    cols = (
        "dataset_slug", "file_name", "row_count", "column_count",
        "columns_json", "parquet_uri", "content_hash",
        "source", "dataset_version", "ingested_at",
    )

    with engine.begin() as conn:
        record_dataset_version(
            conn,
            version_id=version_id,
            dataset_id=dataset_id,
            source="kaggle",
            available_at=ingested_at,
            ingested_at=ingested_at,
            quality_status=quality,
            coverage=coverage,
            raw_uri=first_uri,
            content_hash=first_hash,
        )
        written = upsert_rows(
            conn,
            dialect=dialect,
            table="kaggle_dataset_registry",
            columns=cols,
            key_columns=("dataset_slug", "file_name"),
            rows=rows,
        )

    publish_notification(dataset_id)
    msg = f"Archived {written:,} Kaggle table(s) across {ok_slugs}/{len(slugs)} dataset(s) (version={version_id})."
    if errors:
        msg += f" Warnings: {'; '.join(errors[:2])}."
    return RefreshJobResult(
        job_id=job_id,
        dataset_id=dataset_id,
        status="SUCCESS" if quality is DataStatus.VALID else "DEGRADED",
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        records_updated=written,
        message=msg,
    )


def load_kaggle_table(
    engine: Engine,
    dataset_slug: str,
    *,
    file_name: str | None = None,
) -> pd.DataFrame:
    """Load an archived Kaggle table directly from its registered Parquet URI."""
    sql = "SELECT parquet_uri FROM kaggle_dataset_registry WHERE dataset_slug = :slug"
    params: dict[str, object] = {"slug": dataset_slug.strip().strip("/")}
    if file_name:
        sql += " AND file_name = :file_name"
        params["file_name"] = file_name
    sql += " ORDER BY ingested_at DESC LIMIT 1"
    with engine.connect() as conn:
        row = conn.execute(text(sql), params).fetchone()
    if row is None or not row[0]:
        raise FileNotFoundError(f"No archived Kaggle dataset registered for {dataset_slug!r} ({file_name or 'any file'}).")
    return pd.read_parquet(Path(str(row[0])))


__all__ = [
    "download_kaggle_zip",
    "ensure_kaggle_tables",
    "load_kaggle_table",
    "refresh_kaggle",
    "resolve_kaggle_credentials",
]

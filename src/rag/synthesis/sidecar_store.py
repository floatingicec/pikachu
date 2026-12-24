"""
Sidecar Store.
Provides zero-runtime-LLM document fetching backed by DuckDB (`sidecars` table)
for sub-100ms listing & batch reads over NAS/SMB, with fast `os.scandir()` fallback
for isolated/test directories.
"""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import duckdb


_SIDECARS_DDL = """
CREATE TABLE IF NOT EXISTS sidecars (
    doc_id VARCHAR PRIMARY KEY,
    doc_name VARCHAR,
    source VARCHAR,
    publication_date VARCHAR,
    region VARCHAR,
    topic VARCHAR,
    charts_count INTEGER DEFAULT 0,
    chunks_count INTEGER DEFAULT 0,
    sidecar_path VARCHAR,
    sidecar_json TEXT,
    updated_at VARCHAR
);
CREATE INDEX IF NOT EXISTS idx_sidecars_pub_date ON sidecars(publication_date);
CREATE INDEX IF NOT EXISTS idx_sidecars_doc_name ON sidecars(doc_name);
"""


def _extract_summary(data: Dict[str, Any], sidecar_path: str) -> Dict[str, Any]:
    meta = data.get("metadata") or {}
    return {
        "doc_id": meta.get("doc_id"),
        "doc_name": meta.get("doc_name"),
        "source": meta.get("source"),
        "publication_date": meta.get("publication_date"),
        "region": meta.get("region"),
        "topic": meta.get("topic"),
        "charts_count": len(data.get("charts") or []),
        "chunks_count": len(data.get("chunks") or []),
        "sidecar_path": sidecar_path,
    }


class SidecarStore:
    """
    Manages precomputed document extraction sidecars and chart manifests.
    Reads from DuckDB (`sidecars` table) when populated to avoid slow SMB directory
    scans, while continuing to persist sidecar JSON files on disk for compatibility.
    """

    def __init__(
        self,
        processed_root: Optional[Path] = None,
        *,
        db_path: Optional[Path] = None,
        shared_conn: Optional[Any] = None,
    ):
        is_default_root = processed_root is None
        if processed_root is not None:
            self.processed_root = Path(processed_root)
        else:
            try:
                from src.core.config import PROCESSED_RESEARCH_DIR
                self.processed_root = Path(PROCESSED_RESEARCH_DIR)
            except Exception:
                self.processed_root = Path("data/processed")
        self.processed_root.mkdir(parents=True, exist_ok=True)

        self._shared_conn = shared_conn
        if db_path is not None:
            self.db_path: Optional[Path] = Path(db_path)
        elif is_default_root:
            try:
                from src.core.config import RESEARCH_RAG_DB_PATH
                self.db_path = Path(RESEARCH_RAG_DB_PATH)
            except Exception:
                candidate = self.processed_root.parent / "db" / "research_rag.duckdb"
                self.db_path = candidate if candidate.exists() else None
        else:
            candidate = self.processed_root.parent / "db" / "research_rag.duckdb"
            self.db_path = candidate if candidate.exists() else None

        # O(1) disk path cache used only when falling back to filesystem reads
        self._path_cache: Dict[str, Path] = {}

    def _open_ro_conn(self) -> Tuple[Optional[Any], bool]:
        """Returns (conn, should_close) for read-only DuckDB access."""
        if self._shared_conn is not None:
            return self._shared_conn, False
        if self.db_path is None or not self.db_path.exists():
            return None, False
        try:
            return duckdb.connect(str(self.db_path), read_only=True), True
        except Exception:
            return None, False

    def _open_rw_conn(self) -> Tuple[Optional[Any], bool]:
        """Returns (conn, should_close) for read-write DuckDB access."""
        if self._shared_conn is not None:
            return self._shared_conn, False
        if self.db_path is None:
            return None, False
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            return duckdb.connect(str(self.db_path), read_only=False), True
        except Exception:
            return None, False

    def _iter_disk_sidecar_paths(self) -> List[Path]:
        """Fast single-level os.scandir() enumeration (avoids slow recursive Path.glob over SMB)."""
        paths: List[Path] = []
        try:
            with os.scandir(self.processed_root) as entries:
                for entry in entries:
                    if not entry.is_dir() or entry.name == "_artifacts":
                        continue
                    try:
                        with os.scandir(entry.path) as sub_entries:
                            for sub in sub_entries:
                                if sub.is_file() and sub.name.endswith("_sidecar.json"):
                                    paths.append(Path(sub.path))
                    except OSError:
                        continue
        except OSError:
            pass
        return paths

    def _refresh_path_cache(self) -> None:
        cache: Dict[str, Path] = {}
        for p in self._iter_disk_sidecar_paths():
            cache[p.parent.name] = p
            cache[p.stem.replace("_sidecar", "")] = p
            cache[p.name] = p
        self._path_cache = cache

    def list_documents(self) -> List[Dict[str, Any]]:
        """Returns summaries of all processed documents available in the store."""
        # Fast path: single DuckDB query (~50-120ms vs 12+ seconds over SMB)
        conn, should_close = self._open_ro_conn()
        if conn is not None:
            try:
                rows = conn.execute(
                    """
                    SELECT doc_id, doc_name, source, publication_date, region, topic,
                           charts_count, chunks_count, sidecar_path
                    FROM sidecars
                    ORDER BY publication_date DESC
                    """
                ).fetchall()
                if rows:
                    return [
                        {
                            "doc_id": r[0],
                            "doc_name": r[1],
                            "source": r[2],
                            "publication_date": r[3],
                            "region": r[4],
                            "topic": r[5],
                            "charts_count": int(r[6] or 0),
                            "chunks_count": int(r[7] or 0),
                            "sidecar_path": r[8] or "",
                        }
                        for r in rows
                    ]
            except Exception:
                pass
            finally:
                if should_close:
                    conn.close()

        # Fallback: fast os.scandir() on local/test directory
        docs: List[Dict[str, Any]] = []
        cache: Dict[str, Path] = {}
        for sidecar_file in self._iter_disk_sidecar_paths():
            try:
                with open(sidecar_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                summary = _extract_summary(data, str(sidecar_file.resolve()))
                docs.append(summary)
                if summary.get("doc_id"):
                    cache[str(summary["doc_id"])] = sidecar_file
                if summary.get("doc_name"):
                    cache[str(summary["doc_name"])] = sidecar_file
                cache[sidecar_file.parent.name] = sidecar_file
            except Exception:
                continue

        self._path_cache = cache
        docs.sort(key=lambda x: str(x.get("publication_date") or ""), reverse=True)
        return docs

    def get_document(self, doc_name_or_id: str) -> Optional[Dict[str, Any]]:
        """Fetches full sidecar for a specific document in O(1) via DuckDB or path cache."""
        if not doc_name_or_id or not isinstance(doc_name_or_id, str):
            return None

        # 1. Fast path: DuckDB primary/indexed lookup (<5ms)
        conn, should_close = self._open_ro_conn()
        if conn is not None:
            try:
                row = conn.execute(
                    """
                    SELECT sidecar_json
                    FROM sidecars
                    WHERE doc_id = ? OR doc_name = ?
                    LIMIT 1
                    """,
                    [doc_name_or_id, doc_name_or_id],
                ).fetchone()
                if row and row[0]:
                    return json.loads(row[0])
            except Exception:
                pass
            finally:
                if should_close:
                    conn.close()

        # 2. Fast O(1) disk path cache lookup (avoids O(N^2) re-globbing)
        cached_path = self._path_cache.get(doc_name_or_id)
        if cached_path is not None and cached_path.exists():
            try:
                with open(cached_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass

        # 3. Direct slug path probe
        safe_slug = (
            f"{doc_name_or_id[:60]}_{hashlib.md5(doc_name_or_id.encode('utf-8')).hexdigest()[:8]}"
            if len(doc_name_or_id) > 72
            else doc_name_or_id
        )
        direct = self.processed_root / safe_slug / f"{safe_slug}_sidecar.json"
        if direct.exists():
            try:
                self._path_cache[doc_name_or_id] = direct
                with open(direct, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass

        # 4. One-time scan fallback
        if not self._path_cache:
            self._refresh_path_cache()
            cached_path = self._path_cache.get(doc_name_or_id)
            if cached_path is not None and cached_path.exists():
                try:
                    with open(cached_path, "r", encoding="utf-8") as f:
                        return json.load(f)
                except Exception:
                    pass

        for sidecar_file in self._iter_disk_sidecar_paths():
            if doc_name_or_id in sidecar_file.name or doc_name_or_id in sidecar_file.parent.name:
                try:
                    with open(sidecar_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    self._path_cache[doc_name_or_id] = sidecar_file
                    return data
                except Exception:
                    continue
            try:
                with open(sidecar_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                meta = data.get("metadata") or {}
                if meta.get("doc_id"):
                    self._path_cache[str(meta["doc_id"])] = sidecar_file
                if meta.get("doc_name"):
                    self._path_cache[str(meta["doc_name"])] = sidecar_file
                if meta.get("doc_id") == doc_name_or_id or meta.get("doc_name") == doc_name_or_id:
                    return data
            except Exception:
                continue
        return None

    def load_documents_for_window(
        self,
        *,
        cutoff_date: Optional[str] = None,
        max_date: Optional[str] = None,
    ) -> List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]:
        """
        Batch-loads (doc_summary, chunks) pairs for a date window in a single DuckDB query
        (or single os.scandir() pass on isolated test dirs), eliminating O(N^2) SMB scans.
        """
        conn, should_close = self._open_ro_conn()
        if conn is not None:
            try:
                clauses: List[str] = []
                params: List[Any] = []
                if cutoff_date:
                    clauses.append("publication_date >= ?")
                    params.append(cutoff_date)
                if max_date:
                    clauses.append("publication_date <= ?")
                    params.append(max_date)
                where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
                rows = conn.execute(
                    f"""
                    SELECT doc_id, doc_name, source, publication_date, region, topic,
                           charts_count, chunks_count, sidecar_path, sidecar_json
                    FROM sidecars
                    {where}
                    ORDER BY publication_date DESC
                    """,
                    params,
                ).fetchall()
                if rows or not cutoff_date:
                    out: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
                    for r in rows:
                        summary = {
                            "doc_id": r[0],
                            "doc_name": r[1],
                            "source": r[2],
                            "publication_date": r[3],
                            "region": r[4],
                            "topic": r[5],
                            "charts_count": int(r[6] or 0),
                            "chunks_count": int(r[7] or 0),
                            "sidecar_path": r[8] or "",
                        }
                        chunks: List[Dict[str, Any]] = []
                        if r[9]:
                            try:
                                parsed = json.loads(r[9])
                                chunks = parsed.get("chunks") or []
                            except Exception:
                                chunks = []
                        out.append((summary, chunks))
                    if out:
                        return out
            except Exception:
                pass
            finally:
                if should_close:
                    conn.close()

        # Single-pass filesystem fallback
        loaded: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
        for sidecar_file in self._iter_disk_sidecar_paths():
            try:
                with open(sidecar_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                summary = _extract_summary(data, str(sidecar_file.resolve()))
                pub = str(summary.get("publication_date") or "")
                if cutoff_date and pub < cutoff_date:
                    continue
                if max_date and pub > max_date:
                    continue
                loaded.append((summary, data.get("chunks") or []))
            except Exception:
                continue
        loaded.sort(key=lambda pair: str(pair[0].get("publication_date") or ""), reverse=True)
        return loaded

    def _upsert_db_row(self, sidecar_data: Dict[str, Any], sidecar_path: str) -> None:
        conn, should_close = self._open_rw_conn()
        if conn is None:
            return
        try:
            conn.execute(_SIDECARS_DDL)
            summary = _extract_summary(sidecar_data, sidecar_path)
            doc_id = str(summary.get("doc_id") or summary.get("doc_name") or Path(sidecar_path).stem)
            now_iso = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT OR REPLACE INTO sidecars (
                    doc_id, doc_name, source, publication_date, region, topic,
                    charts_count, chunks_count, sidecar_path, sidecar_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    doc_id,
                    summary.get("doc_name") or doc_id,
                    summary.get("source") or "External Research",
                    summary.get("publication_date") or "",
                    summary.get("region") or "Global",
                    summary.get("topic") or "Macro",
                    int(summary.get("charts_count") or 0),
                    int(summary.get("chunks_count") or 0),
                    sidecar_path,
                    json.dumps(sidecar_data),
                    now_iso,
                ],
            )
        except Exception:
            pass
        finally:
            if should_close:
                conn.close()

    def save_sidecar(self, doc_name: str, sidecar_data: Dict[str, Any]) -> str:
        """Saves a structured sidecar JSON to disk and upserts into DuckDB (Windows MAX_PATH safe)."""
        safe_slug = (
            f"{doc_name[:60]}_{hashlib.md5(doc_name.encode('utf-8')).hexdigest()[:8]}"
            if len(doc_name) > 72
            else doc_name
        )
        doc_dir = self.processed_root / safe_slug
        doc_dir.mkdir(parents=True, exist_ok=True)
        target_path = doc_dir / f"{safe_slug}_sidecar.json"
        with open(target_path, "w", encoding="utf-8") as f:
            json.dump(sidecar_data, f, indent=2)

        resolved = str(target_path.resolve())
        meta = sidecar_data.get("metadata") or {}
        if meta.get("doc_id"):
            self._path_cache[str(meta["doc_id"])] = target_path
        if meta.get("doc_name"):
            self._path_cache[str(meta["doc_name"])] = target_path
        self._path_cache[doc_name] = target_path

        self._upsert_db_row(sidecar_data, resolved)
        return resolved

    def sync_disk_to_db(self) -> int:
        """Backfills all existing `*_sidecar.json` files on disk into the DuckDB `sidecars` table."""
        conn, should_close = self._open_rw_conn()
        if conn is None:
            return 0
        count = 0
        try:
            conn.execute(_SIDECARS_DDL)
            now_iso = datetime.now(timezone.utc).isoformat()
            rows = []
            for sidecar_file in self._iter_disk_sidecar_paths():
                try:
                    raw_text = sidecar_file.read_text(encoding="utf-8")
                    data = json.loads(raw_text)
                    summary = _extract_summary(data, str(sidecar_file.resolve()))
                    doc_id = str(summary.get("doc_id") or summary.get("doc_name") or sidecar_file.stem)
                    rows.append((
                        doc_id,
                        summary.get("doc_name") or doc_id,
                        summary.get("source") or "External Research",
                        summary.get("publication_date") or "",
                        summary.get("region") or "Global",
                        summary.get("topic") or "Macro",
                        int(summary.get("charts_count") or 0),
                        int(summary.get("chunks_count") or 0),
                        summary["sidecar_path"],
                        raw_text,
                        now_iso,
                    ))
                except Exception:
                    continue
            if rows:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO sidecars (
                        doc_id, doc_name, source, publication_date, region, topic,
                        charts_count, chunks_count, sidecar_path, sidecar_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
                count = len(rows)
        finally:
            if should_close:
                conn.close()
        return count

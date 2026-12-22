"""
High-Performance Embedded Vector & Chunk Store.
Uses DuckDB for zero-dependency, ultra-fast disk-backed storage of document chunks,
metadata, and vector representations.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Dict, Any, Sequence
import json
import logging
import math
import os
import re
import threading
import urllib.error
import urllib.request
import duckdb

logger = logging.getLogger(__name__)

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _sanitize_embedding(vec: Optional[Sequence[float]]) -> Optional[List[float]]:
    """Validate and convert a sequence of numbers into a finite float list, or None."""
    if vec is None:
        return None
    try:
        out = [float(x) for x in vec]
    except (TypeError, ValueError):
        return None
    if not out or not all(math.isfinite(x) for x in out):
        return None
    return out


def compute_embedding(
    text: str,
    *,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    timeout: float = 5.0,
) -> Optional[List[float]]:
    """
    Compute a dense text embedding via an OpenAI-compatible ``/embeddings`` endpoint.

    Safe & non-blocking by design: only performs network I/O when explicitly enabled
    via ``RAG_ENABLE_EMBEDDINGS=1`` or explicit ``base_url`` + ``api_key`` arguments.
    Returns ``None`` cleanly when disabled, unconfigured, or on any transport/API error.
    """
    clean = (text or "").strip()
    if not clean:
        return None

    explicit_creds = bool(base_url and api_key)
    env_enabled = os.environ.get("RAG_ENABLE_EMBEDDINGS", "").strip().lower() in _TRUTHY
    if not (explicit_creds or env_enabled):
        return None

    eff_base_url = (
        base_url
        or os.environ.get("RAG_EMBEDDING_BASE_URL", "").strip()
        or os.environ.get("OPENAI_BASE_URL", "").strip()
    )
    eff_api_key = (
        api_key
        or os.environ.get("RAG_EMBEDDING_API_KEY", "").strip()
        or os.environ.get("OPENAI_API_KEY", "").strip()
    )
    eff_model = (
        model
        or os.environ.get("RAG_EMBEDDING_MODEL", "").strip()
        or "text-embedding-3-small"
    )

    if not eff_base_url or not eff_api_key:
        try:
            from src.core.llm_profiles import load_profiles

            profiles = load_profiles()
            default_prof = next((p for p in profiles if getattr(p, "is_default", False)), None)
            if default_prof is None and profiles:
                default_prof = profiles[0]
            if default_prof is not None:
                eff_base_url = eff_base_url or (getattr(default_prof, "base_url", "") or "").strip()
                eff_api_key = eff_api_key or (getattr(default_prof, "api_key", "") or "").strip()
        except Exception:
            pass

    if not eff_base_url:
        eff_base_url = "https://api.openai.com/v1"
    if not eff_api_key:
        return None

    endpoint = eff_base_url.rstrip("/") + "/embeddings"
    payload = json.dumps({"model": eff_model, "input": clean[:8000]}).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Authorization": f"Bearer {eff_api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        data = body.get("data") if isinstance(body, dict) else None
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return _sanitize_embedding(data[0].get("embedding"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        logger.debug("compute_embedding skipped/failed (%s): %s", endpoint, exc)
    except Exception as exc:
        logger.debug("compute_embedding unexpected failure: %s", exc)
    return None

STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "what", "how", "why",
    "are", "was", "were", "been", "have", "has", "had", "will", "would", "should",
    "can", "could", "about", "into", "over", "after", "before", "their", "there",
    "who", "when", "where", "which", "does", "did", "not", "but", "our", "your",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize_query(text: str) -> List[str]:
    """Extract normalized alphanumeric tokens, filtering common stopwords."""
    raw = _TOKEN_RE.findall((text or "").lower())
    terms = [t for t in raw if len(t) >= 2 and t not in STOP_WORDS]
    if not terms:
        terms = [t for t in raw if len(t) >= 2] or ([text.lower().strip()] if text and text.strip() else [])
    return list(dict.fromkeys(terms))


@dataclass
class IndexedChunk:
    """Represents a chunk indexed in the database."""
    chunk_id: str
    doc_id: str
    source: str
    publication_date: str
    region: str
    topic: str
    content: str
    author: Optional[str] = "Research Team"
    embedding: Optional[List[float]] = None
    metadata_json: Optional[str] = None


class VectorIndex:
    """
    Manages embedded chunk storage and similarity search.
    """

    def __init__(self, db_path: Optional[Path] = None, read_only: bool = False):
        if db_path is not None:
            self.db_path = Path(db_path)
        else:
            try:
                from src.core.config import RESEARCH_RAG_DB_PATH
                self.db_path = RESEARCH_RAG_DB_PATH
            except Exception:
                self.db_path = Path("data/db/research_rag.duckdb")
        if not read_only:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._version: int = 0
        self._lock = threading.RLock()
        self.read_only: bool = bool(read_only)
        try:
            self.conn = duckdb.connect(str(self.db_path), read_only=self.read_only)
            if not self.read_only:
                self._init_schema()
        except duckdb.IOException:
            self.read_only = True
            self.conn = duckdb.connect(str(self.db_path), read_only=True)

    def close(self) -> None:
        """Safely close the underlying DuckDB connection."""
        with self._lock:
            try:
                if getattr(self, "conn", None) is not None:
                    self.conn.close()
            except Exception:
                pass

    def _init_schema(self):
        """Initializes tables for documents and chunks, with safe backward-compatible migrations."""
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id VARCHAR PRIMARY KEY,
                doc_id VARCHAR,
                source VARCHAR,
                publication_date VARCHAR,
                region VARCHAR,
                topic VARCHAR,
                content TEXT,
                author VARCHAR DEFAULT 'Research Team',
                metadata_json TEXT,
                embedding DOUBLE[]
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
            CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);
            CREATE INDEX IF NOT EXISTS idx_chunks_topic ON chunks(topic);
            CREATE INDEX IF NOT EXISTS idx_chunks_region ON chunks(region);
        """)
        # Safe migrations for pre-existing DuckDB schemas
        try:
            existing_cols = {
                str(row[1]).lower()
                for row in self.conn.execute("PRAGMA table_info('chunks')").fetchall()
            }
        except Exception:
            existing_cols = set()

        if "author" not in existing_cols:
            try:
                self.conn.execute("ALTER TABLE chunks ADD COLUMN author VARCHAR DEFAULT 'Research Team';")
            except Exception:
                pass

        if "embedding" not in existing_cols:
            try:
                self.conn.execute("ALTER TABLE chunks ADD COLUMN embedding DOUBLE[];")
            except Exception:
                pass

        # Ensure chunk_id retains its PRIMARY KEY constraint (tables recreated via CTAS lose PK)
        try:
            tinfo = self.conn.execute("PRAGMA table_info('chunks')").fetchall()
            has_pk = any(str(row[1]).lower() == "chunk_id" and bool(row[5]) for row in tinfo)
            if tinfo and not has_pk:
                for idx_name in ("idx_chunks_doc", "idx_chunks_source", "idx_chunks_topic", "idx_chunks_region"):
                    self.conn.execute(f"DROP INDEX IF EXISTS {idx_name};")
                self.conn.execute("""
                    CREATE TABLE chunks_pk_tmp (
                        chunk_id VARCHAR PRIMARY KEY,
                        doc_id VARCHAR,
                        source VARCHAR,
                        publication_date VARCHAR,
                        region VARCHAR,
                        topic VARCHAR,
                        content TEXT,
                        author VARCHAR DEFAULT 'Research Team',
                        metadata_json TEXT,
                        embedding DOUBLE[]
                    );
                """)
                self.conn.execute("""
                    INSERT INTO chunks_pk_tmp (
                        chunk_id, doc_id, source, publication_date, region, topic,
                        content, author, metadata_json, embedding
                    )
                    SELECT chunk_id, doc_id, source, publication_date, region, topic,
                           content, COALESCE(author, 'Research Team'), COALESCE(metadata_json, '{}'), embedding
                    FROM (
                        SELECT *, ROW_NUMBER() OVER (PARTITION BY chunk_id ORDER BY publication_date DESC) AS _rn
                        FROM chunks
                        WHERE chunk_id IS NOT NULL
                    ) WHERE _rn = 1;
                """)
                self.conn.execute("DROP TABLE chunks;")
                self.conn.execute("ALTER TABLE chunks_pk_tmp RENAME TO chunks;")
                self.conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);")
                self.conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);")
                self.conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_topic ON chunks(topic);")
                self.conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_region ON chunks(region);")
        except Exception:
            pass

    def insert_chunks(self, chunks: List[IndexedChunk]):
        """Batch inserts document chunks (including optional dense embeddings) into the store."""
        with self._lock:
            for c in chunks:
                emb = _sanitize_embedding(c.embedding)
                params = (
                    c.chunk_id,
                    c.doc_id,
                    c.source,
                    c.publication_date,
                    c.region,
                    c.topic,
                    c.content,
                    c.author or "Research Team",
                    c.metadata_json or "{}",
                    emb,
                )
                try:
                    self.conn.execute("""
                        INSERT OR REPLACE INTO chunks (
                            chunk_id, doc_id, source, publication_date, region, topic,
                            content, author, metadata_json, embedding
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, params)
                except duckdb.BinderException:
                    self.conn.execute("DELETE FROM chunks WHERE chunk_id = ?", (c.chunk_id,))
                    self.conn.execute("""
                        INSERT INTO chunks (
                            chunk_id, doc_id, source, publication_date, region, topic,
                            content, author, metadata_json, embedding
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, params)

            if chunks:
                self._version += 1

    def update_doc_source(self, doc_id: str, new_source: str) -> None:
        """Update the publisher source tag for all chunks of a document."""
        with self._lock:
            self.conn.execute(
                "UPDATE chunks SET source = ? WHERE doc_id = ?",
                (new_source, doc_id),
            )
            self._version += 1

    def search_keyword(
        self,
        query: str,
        top_k: int = 50,
        region: Optional[str] = None,
        topic: Optional[str] = None,
        author: Optional[str] = None,
        source: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Executes parameterized lexical search ordered by term-match count across content, doc_id, and source.
        """
        terms = tokenize_query(query)
        if not terms:
            return []

        # Parameterized LIKE clauses across content, doc_id, and source
        term_clauses = []
        score_clauses = []
        score_params: List[Any] = []
        where_params: List[Any] = []
        for t in terms:
            pat = f"%{t}%"
            clause = "(LOWER(content) LIKE ? OR LOWER(doc_id) LIKE ? OR LOWER(source) LIKE ?)"
            term_clauses.append(clause)
            score_clauses.append(f"(CASE WHEN {clause} THEN 1 ELSE 0 END)")
            score_params.extend([pat, pat, pat])
            where_params.extend([pat, pat, pat])

        where_clauses = ["(" + " OR ".join(term_clauses) + ")"]
        filter_params: List[Any] = []

        if region and region != "Global":
            where_clauses.append("region = ?")
            filter_params.append(region)
        if topic and topic != "Macro":
            where_clauses.append("topic = ?")
            filter_params.append(topic)
        if author:
            where_clauses.append("(LOWER(author) LIKE ? OR LOWER(content) LIKE ?)")
            filter_params.extend([f"%{author.lower()}%", f"%{author.lower()}%"])
        if source:
            where_clauses.append("LOWER(source) LIKE ?")
            filter_params.append(f"%{source.lower()}%")

        where_stmt = " AND ".join(where_clauses)
        score_expr = " + ".join(score_clauses)
        sql = f"""
            SELECT chunk_id, doc_id, source, publication_date, region, topic, content, metadata_json, author,
                   ({score_expr}) AS term_hits
            FROM chunks
            WHERE {where_stmt}
            ORDER BY term_hits DESC, publication_date DESC
            LIMIT ?
        """
        params = score_params + where_params + filter_params + [int(top_k)]

        try:
            with self._lock:
                res = self.conn.execute(sql, params).fetchall()
        except Exception:
            res = []

        results = []
        for row in res:
            meta_dict = {}
            if row[7]:
                try:
                    meta_dict = json.loads(row[7])
                except Exception:
                    pass
            results.append({
                "chunk_id": row[0],
                "doc_id": row[1],
                "source": row[2],
                "publication_date": row[3],
                "region": row[4],
                "topic": row[5],
                "content": row[6],
                "metadata": meta_dict,
                "author": row[8] if len(row) > 8 else "Research Team",
            })
        return results

    def get_all_chunks(self) -> List[Dict[str, Any]]:
        """Returns all indexed chunks (including optional embeddings) for in-memory indexing."""
        with self._lock:
            try:
                res = self.conn.execute(
                    "SELECT chunk_id, doc_id, source, publication_date, region, topic, "
                    "content, metadata_json, author, embedding FROM chunks"
                ).fetchall()
            except Exception:
                try:
                    res = self.conn.execute(
                        "SELECT chunk_id, doc_id, source, publication_date, region, topic, "
                        "content, metadata_json, author FROM chunks"
                    ).fetchall()
                except Exception:
                    res = self.conn.execute(
                        "SELECT chunk_id, doc_id, source, publication_date, region, topic, "
                        "content, metadata_json FROM chunks"
                    ).fetchall()
        results = []
        for r in res:
            meta_dict = {}
            if r[7]:
                try:
                    meta_dict = json.loads(r[7])
                except Exception:
                    pass
            emb_raw = r[9] if len(r) > 9 else None
            results.append({
                "chunk_id": r[0],
                "doc_id": r[1],
                "source": r[2],
                "publication_date": r[3],
                "region": r[4],
                "topic": r[5],
                "content": r[6],
                "metadata": meta_dict,
                "author": r[8] if len(r) > 8 else "Research Team",
                "embedding": _sanitize_embedding(emb_raw) if emb_raw is not None else None,
            })
        return results

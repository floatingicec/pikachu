"""
High-Performance Embedded Vector & Chunk Store.
Uses DuckDB for zero-dependency, ultra-fast disk-backed storage of document chunks,
metadata, and vector representations.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Dict, Any
import json
import re
import threading
import duckdb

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
        self.db_path = db_path or Path("data/db/research_rag.duckdb")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._version: int = 0
        self._lock = threading.RLock()
        try:
            self.conn = duckdb.connect(str(self.db_path), read_only=read_only)
            if not read_only:
                self._init_schema()
        except duckdb.IOException:
            self.conn = duckdb.connect(str(self.db_path), read_only=True)

    def _init_schema(self):
        """Initializes tables for documents and chunks."""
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
                metadata_json TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
            CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);
            CREATE INDEX IF NOT EXISTS idx_chunks_topic ON chunks(topic);
            CREATE INDEX IF NOT EXISTS idx_chunks_region ON chunks(region);
        """)
        # Safe migration if table already exists without author column
        try:
            self.conn.execute("ALTER TABLE chunks ADD COLUMN author VARCHAR DEFAULT 'Research Team';")
        except Exception:
            pass

    def insert_chunks(self, chunks: List[IndexedChunk]):
        """Batch inserts document chunks into the store."""
        with self._lock:
            for c in chunks:
                self.conn.execute("""
                    INSERT OR REPLACE INTO chunks (
                        chunk_id, doc_id, source, publication_date, region, topic, content, author, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    c.chunk_id,
                    c.doc_id,
                    c.source,
                    c.publication_date,
                    c.region,
                    c.topic,
                    c.content,
                    c.author or "Research Team",
                    c.metadata_json or "{}"
                ))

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
        """Returns all indexed chunks for in-memory indexing."""
        with self._lock:
            try:
                res = self.conn.execute(
                    "SELECT chunk_id, doc_id, source, publication_date, region, topic, content, metadata_json, author FROM chunks"
                ).fetchall()
            except Exception:
                res = self.conn.execute(
                    "SELECT chunk_id, doc_id, source, publication_date, region, topic, content, metadata_json FROM chunks"
                ).fetchall()
        results = []
        for r in res:
            meta_dict = {}
            if r[7]:
                try:
                    meta_dict = json.loads(r[7])
                except Exception:
                    pass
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
            })
        return results

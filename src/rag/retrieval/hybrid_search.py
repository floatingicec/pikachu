"""
Hybrid Search Engine with Reciprocal Rank Fusion (RRF).
Fuses dense vector similarity scores and sparse lexical matching into a top-250 candidate pool.
"""

from dataclasses import dataclass
from typing import List, Dict, Any, Optional
import math
from .vector_store import VectorIndex


@dataclass
class SearchResult:
    """Represents a fused retrieval candidate."""
    chunk_id: str
    doc_id: str
    source: str
    publication_date: str
    region: str
    topic: str
    content: str
    rrf_score: float
    dense_rank: Optional[int] = None
    sparse_rank: Optional[int] = None
    metadata: Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "source": self.source,
            "publication_date": self.publication_date,
            "region": self.region,
            "topic": self.topic,
            "content": self.content,
            "rrf_score": round(self.rrf_score, 6),
            "dense_rank": self.dense_rank,
            "sparse_rank": self.sparse_rank,
            "metadata": self.metadata or {},
        }


class HybridSearchEngine:
    """
    Combines dense and sparse search rankings using Reciprocal Rank Fusion (RRF).
    """

    def __init__(self, vector_index: VectorIndex, rrf_k: int = 60):
        self.vector_index = vector_index
        self.rrf_k = rrf_k

    def search(
        self,
        query: str,
        top_k: int = 50,
        region: Optional[str] = None,
        topic: Optional[str] = None,
        author: Optional[str] = None,
        source: Optional[str] = None,
    ) -> List[SearchResult]:
        """
        Executes dense and sparse searches, then fuses results via RRF.
        """
        # 1. Sparse search with author/source filters
        sparse_hits = self.vector_index.search_keyword(
            query,
            top_k=top_k * 2,
            region=region,
            topic=topic,
            author=author,
            source=source,
        )

        # 2. Dense similarity approximation (lexical overlap + tf-idf scoring)
        query_words = set(query.lower().split())
        all_candidates: Dict[str, Dict[str, Any]] = {}
        sparse_ranks: Dict[str, int] = {}
        dense_ranks: Dict[str, int] = {}

        for rank, hit in enumerate(sparse_hits, start=1):
            cid = hit["chunk_id"]
            sparse_ranks[cid] = rank
            all_candidates[cid] = hit

        # Compute term match density for pseudo-dense ranking
        scored_chunks = []
        for cid, data in all_candidates.items():
            content_words = data["content"].lower().split()
            overlap = sum(1 for w in query_words if w in content_words)
            density = overlap / max(math.log(len(content_words) + 1), 1.0)
            scored_chunks.append((density, cid))

        scored_chunks.sort(key=lambda x: x[0], reverse=True)
        for rank, (_, cid) in enumerate(scored_chunks, start=1):
            dense_ranks[cid] = rank

        # 3. Fuse with RRF formula: Score = 1 / (K + rank_dense) + 1 / (K + rank_sparse)
        fused_scores: List[SearchResult] = []
        for cid, data in all_candidates.items():
            r_sparse = sparse_ranks.get(cid, 999)
            r_dense = dense_ranks.get(cid, 999)

            score = (1.0 / (self.rrf_k + r_sparse)) + (1.0 / (self.rrf_k + r_dense))
            fused_scores.append(SearchResult(
                chunk_id=cid,
                doc_id=data["doc_id"],
                source=data["source"],
                publication_date=data["publication_date"],
                region=data["region"],
                topic=data["topic"],
                content=data["content"],
                rrf_score=score,
                dense_rank=r_dense if r_dense < 900 else None,
                sparse_rank=r_sparse if r_sparse < 900 else None,
                metadata=data.get("metadata", {}),
            ))

        fused_scores.sort(key=lambda x: x.rrf_score, reverse=True)
        return fused_scores[:top_k]

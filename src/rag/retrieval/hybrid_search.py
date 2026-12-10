"""
Hybrid Search Engine with Okapi BM25, TF-IDF Cosine/Subword Scoring, and Reciprocal Rank Fusion (RRF).
Maintains an auto-invalidated in-memory inverted index over DuckDB chunks for sub-5ms retrieval.
"""

from collections import Counter
from dataclasses import dataclass
import math
import re
from typing import List, Dict, Any, Optional, Tuple
from .vector_store import VectorIndex, STOP_WORDS

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> List[str]:
    """Extract normalized alphanumeric tokens excluding common stopwords."""
    raw = _TOKEN_RE.findall((text or "").lower())
    return [t for t in raw if len(t) >= 2 and t not in STOP_WORDS]


def _bigrams(tokens: List[str]) -> List[str]:
    """Extract adjacent word bigrams for phrase matching."""
    if len(tokens) < 2:
        return []
    return [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]


def _char_ngrams(tokens: List[str], n: int = 4) -> List[str]:
    """Extract character n-grams for morphological / acronym matching."""
    grams: List[str] = []
    for tok in tokens:
        if len(tok) <= n:
            grams.append(tok)
        else:
            for i in range(len(tok) - n + 1):
                grams.append(tok[i : i + n])
    return grams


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
    Combines Okapi BM25 sparse retrieval and TF-IDF cosine + phrase/subword similarity
    using Reciprocal Rank Fusion (RRF).
    """

    def __init__(
        self,
        vector_index: VectorIndex,
        rrf_k: int = 60,
        bm25_k1: float = 1.5,
        bm25_b: float = 0.75,
    ):
        self.vector_index = vector_index
        self.rrf_k = rrf_k
        self.bm25_k1 = bm25_k1
        self.bm25_b = bm25_b

        # In-memory index cache (invalidated when vector_index._version changes)
        self._cached_version: int = -1
        self._chunks: List[Dict[str, Any]] = []
        self._doc_tf: List[Counter] = []
        self._doc_len: List[int] = []
        self._avg_doc_len: float = 1.0
        self._idf: Dict[str, float] = {}
        self._doc_tfidf_norm: List[float] = []
        self._doc_bigrams: List[set] = []
        self._doc_chargrams: List[set] = []

    def _ensure_index(self) -> None:
        """Rebuild the in-memory BM25/TF-IDF index if the underlying store changed."""
        current_ver = getattr(self.vector_index, "_version", 0)
        if self._cached_version == current_ver and self._chunks:
            return

        chunks = self.vector_index.get_all_chunks()
        self._cached_version = current_ver
        self._chunks = chunks
        self._doc_tf = []
        self._doc_len = []
        self._doc_bigrams = []
        self._doc_chargrams = []

        if not chunks:
            self._avg_doc_len = 1.0
            self._idf = {}
            self._doc_tfidf_norm = []
            return

        df: Counter = Counter()
        for ch in chunks:
            content_tokens = _tokenize(ch.get("content", ""))
            # Strip timestamp suffix from doc_id (e.g. _20260829115452) before tokenizing
            clean_doc_id = re.sub(r"_\d{14}$", "", ch.get("doc_id", ""))
            doc_id_tokens = [t for t in _tokenize(clean_doc_id) if t not in {"doc", "gps"}]
            source_tokens = _tokenize(ch.get("source", ""))
            author_tokens = _tokenize(ch.get("author", ""))

            tf: Counter = Counter(content_tokens)
            # Field-weighted boosts for title/doc_id, dealer source, and author
            for t in doc_id_tokens:
                tf[t] += 3
            for t in source_tokens:
                tf[t] += 2
            for t in author_tokens:
                tf[t] += 2

            self._doc_tf.append(tf)
            self._doc_len.append(max(sum(tf.values()), 1))
            for term in tf:
                df[term] += 1

            combined_tokens = doc_id_tokens + source_tokens + content_tokens
            self._doc_bigrams.append(set(_bigrams(combined_tokens)))
            self._doc_chargrams.append(set(_char_ngrams(list(tf.keys()), n=4)))

        n_docs = len(chunks)
        self._avg_doc_len = sum(self._doc_len) / max(n_docs, 1)
        # Standard Robertson-Sparck Jones BM25 IDF (non-negative smoothed)
        self._idf = {
            term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

        # Precompute L2 norms for TF-IDF cosine similarity
        self._doc_tfidf_norm = []
        for tf in self._doc_tf:
            sq_sum = 0.0
            for term, count in tf.items():
                w = (1.0 + math.log(count)) * self._idf.get(term, 0.0)
                sq_sum += w * w
            self._doc_tfidf_norm.append(math.sqrt(sq_sum) if sq_sum > 0.0 else 1.0)

    def _matches_hard_filters(
        self,
        ch: Dict[str, Any],
        region: Optional[str],
        topic: Optional[str],
        author: Optional[str],
        source: Optional[str],
    ) -> bool:
        if region and region not in ("Global", "All"):
            if (ch.get("region") or "").lower() != region.lower():
                return False
        if topic and topic not in ("Macro", "All"):
            if (ch.get("topic") or "").lower() != topic.lower():
                return False
        if author:
            alow = author.lower()
            if alow not in (ch.get("author") or "").lower() and alow not in (ch.get("content") or "").lower():
                return False
        if source:
            slow = source.lower()
            if slow not in (ch.get("source") or "").lower() and slow not in (ch.get("doc_id") or "").lower():
                return False
        return True

    def _score_pool(
        self,
        query_tokens: List[str],
        query_bigrams: set,
        query_chargrams: set,
        indices: List[int],
        preferred_region: Optional[str] = None,
        preferred_topic: Optional[str] = None,
    ) -> List[Tuple[int, float, int, int]]:
        """Score a pool of chunk indices with BM25 + TF-IDF Cosine/Subword and fuse via RRF."""
        if not indices or not query_tokens:
            return []

        q_tf = Counter(query_tokens)
        q_weights: Dict[str, float] = {}
        q_norm_sq = 0.0
        default_idf = math.log(1.0 + len(self._chunks) + 0.5)
        for term, cnt in q_tf.items():
            idf = self._idf.get(term, default_idf)
            w = (1.0 + math.log(cnt)) * idf
            q_weights[term] = w
            q_norm_sq += w * w
        q_norm = math.sqrt(q_norm_sq) if q_norm_sq > 0.0 else 1.0

        bm25_scored: List[Tuple[float, int]] = []
        dense_scored: List[Tuple[float, int]] = []

        k1 = self.bm25_k1
        b = self.bm25_b
        avgdl = self._avg_doc_len

        for idx in indices:
            tf = self._doc_tf[idx]
            dl = self._doc_len[idx]
            bm25 = 0.0
            dot = 0.0

            for term, q_w in q_weights.items():
                freq = tf.get(term, 0)
                if freq > 0:
                    idf = self._idf.get(term, 0.0)
                    denom = freq + k1 * (1.0 - b + b * (dl / avgdl))
                    bm25 += idf * ((freq * (k1 + 1.0)) / denom)
                    dot += q_w * ((1.0 + math.log(freq)) * idf)

            cosine = dot / (q_norm * self._doc_tfidf_norm[idx]) if dot > 0.0 else 0.0

            # Phrase (bigram) & morphological (char 4-gram) bonus for semantic/subword matching
            phrase_bonus = 0.0
            if query_bigrams:
                bg_hits = len(query_bigrams.intersection(self._doc_bigrams[idx]))
                if bg_hits:
                    phrase_bonus = 0.25 * (bg_hits / len(query_bigrams))

            subword_sim = 0.0
            if query_chargrams:
                cg_hits = len(query_chargrams.intersection(self._doc_chargrams[idx]))
                if cg_hits:
                    subword_sim = 0.15 * (cg_hits / len(query_chargrams))

            dense_sim = cosine + phrase_bonus + subword_sim

            # Keep candidates with any lexical or strong subword signal
            if bm25 > 0.0 or dense_sim > 0.04:
                bm25_scored.append((bm25, idx))
                dense_scored.append((dense_sim, idx))

        if not bm25_scored:
            return []

        bm25_scored.sort(key=lambda x: x[0], reverse=True)
        dense_scored.sort(key=lambda x: x[0], reverse=True)

        sparse_ranks = {idx: rank for rank, (_, idx) in enumerate(bm25_scored, start=1)}
        dense_ranks = {idx: rank for rank, (_, idx) in enumerate(dense_scored, start=1)}

        fused: List[Tuple[int, float, int, int]] = []
        for idx in sparse_ranks:
            r_s = sparse_ranks[idx]
            r_d = dense_ranks.get(idx, len(dense_scored) + 1)
            rrf = (1.0 / (self.rrf_k + r_s)) + (1.0 / (self.rrf_k + r_d))

            # Soft metadata preference boosts (never exclude relevant documents)
            ch = self._chunks[idx]
            if preferred_region and (ch.get("region") or "").lower() == preferred_region.lower():
                rrf *= 1.10
            if preferred_topic and (ch.get("topic") or "").lower() == preferred_topic.lower():
                rrf *= 1.10

            fused.append((idx, rrf, r_d, r_s))

        fused.sort(key=lambda x: x[1], reverse=True)
        return fused

    def search(
        self,
        query: str,
        top_k: int = 50,
        region: Optional[str] = None,
        topic: Optional[str] = None,
        author: Optional[str] = None,
        source: Optional[str] = None,
        preferred_region: Optional[str] = None,
        preferred_topic: Optional[str] = None,
    ) -> List[SearchResult]:
        """
        Executes BM25 + TF-IDF Cosine/Subword search and fuses results via RRF.
        Supports both strict filters (region/topic/author/source) and soft preference boosts
        (preferred_region/preferred_topic).
        """
        self._ensure_index()
        if not self._chunks:
            return []

        query_tokens = _tokenize(query)
        if not query_tokens:
            return []

        query_bigrams = set(_bigrams(query_tokens))
        query_chargrams = set(_char_ngrams(list(dict.fromkeys(query_tokens)), n=4))

        eligible = [
            i
            for i, ch in enumerate(self._chunks)
            if self._matches_hard_filters(ch, region, topic, author, source)
        ]

        fused = self._score_pool(
            query_tokens,
            query_bigrams,
            query_chargrams,
            eligible,
            preferred_region=preferred_region or region,
            preferred_topic=preferred_topic or topic,
        )

        # Graceful fallback: if strict region/topic filter yielded 0 hits, relax to soft boost
        if not fused and (region or topic) and not (author or source):
            all_indices = list(range(len(self._chunks)))
            fused = self._score_pool(
                query_tokens,
                query_bigrams,
                query_chargrams,
                all_indices,
                preferred_region=region or preferred_region,
                preferred_topic=topic or preferred_topic,
            )

        results: List[SearchResult] = []
        for idx, score, r_dense, r_sparse in fused[:top_k]:
            data = self._chunks[idx]
            results.append(
                SearchResult(
                    chunk_id=data["chunk_id"],
                    doc_id=data["doc_id"],
                    source=data["source"],
                    publication_date=data["publication_date"],
                    region=data["region"],
                    topic=data["topic"],
                    content=data["content"],
                    rrf_score=score,
                    dense_rank=r_dense,
                    sparse_rank=r_sparse,
                    metadata=data.get("metadata", {}),
                )
            )
        return results

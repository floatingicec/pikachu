"""
Cross-Encoder Reranker with Bounded Recency Decay, Near-Duplicate Suppression,
and Normalized Greedy Maximal Marginal Relevance (MMR).
"""

from dataclasses import dataclass
from datetime import datetime
import hashlib
import math
import re
from typing import List, Dict, Set, Optional
from .hybrid_search import SearchResult
from .vector_store import STOP_WORDS

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> List[str]:
    return [t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) >= 2 and t not in STOP_WORDS]


def _bigrams(tokens: List[str]) -> Set[str]:
    if len(tokens) < 2:
        return set()
    return {f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)}


# Source Quality Multipliers
SOURCE_QUALITY_TIERS = {
    "Goldman Sachs": 1.15,
    "Morgan Stanley": 1.15,
    "J.P. Morgan": 1.15,
    "Barclays": 1.10,
    "BNP Paribas": 1.10,
    "Deutsche Bank": 1.10,
    "Citi": 1.10,
    "Bank of America": 1.10,
    "UBS": 1.05,
    "Vanda Research": 1.05,
    "Nomura": 1.05,
    "External Research": 1.00,
}


@dataclass
class RerankedResult:
    """Final reranked search result ready for prompt context assembly."""
    chunk_id: str
    doc_id: str
    source: str
    publication_date: str
    region: str
    topic: str
    content: str
    raw_score: float
    recency_multiplier: float
    source_multiplier: float
    final_score: float
    citation_id: int = 1

    def to_dict(self) -> dict:
        return {
            "citation_id": self.citation_id,
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "source": self.source,
            "publication_date": self.publication_date,
            "region": self.region,
            "topic": self.topic,
            "content": self.content,
            "recency_multiplier": round(self.recency_multiplier, 3),
            "source_multiplier": round(self.source_multiplier, 2),
            "final_score": round(self.final_score, 4),
        }


class RecencyCrossEncoderReranker:
    """
    Reranks candidate retrieval chunks applying cross-encoder scoring,
    bounded 90-day half-life recency decay, source multipliers,
    near-duplicate suppression, and normalized greedy MMR diversity selection.
    """

    def __init__(
        self,
        half_life_days: float = 90.0,
        mmr_lambda: float = 0.70,
        max_chunks_per_doc: int = 3,
        recency_floor: float = 0.45,
        dedup_jaccard_threshold: float = 0.85,
    ):
        self.half_life_days = half_life_days
        self.decay_constant = math.log(2.0) / half_life_days  # lambda = ln(2) / 90
        self.mmr_lambda = mmr_lambda
        self.max_chunks_per_doc = max_chunks_per_doc
        self.recency_floor = recency_floor
        self.dedup_jaccard_threshold = dedup_jaccard_threshold

    def rerank(
        self,
        query: str,
        candidates: List[SearchResult],
        top_n: int = 10,
        reference_date: Optional[datetime] = None,
    ) -> List[RerankedResult]:
        """Applies full reranking pipeline."""
        if not candidates or top_n <= 0:
            return []

        ref_date = reference_date or datetime.now()
        query_tokens = _tokenize(query)
        query_words = set(query_tokens)
        query_bigrams = _bigrams(query_tokens)

        # Step 1: Score each candidate with Cross-Encoder heuristic + Bounded Recency + Source Boost
        scored_candidates: List[RerankedResult] = []
        norm_fps: Dict[str, str] = {}

        for cand in candidates:
            clean_content = self._strip_boilerplate(cand.content)
            content_tokens = _tokenize(clean_content)
            if len(content_tokens) < 4:
                continue

            norm_fps[cand.chunk_id] = hashlib.sha1(" ".join(content_tokens[:120]).encode("utf-8")).hexdigest()

            # Semantic relevance heuristic across content + doc_id + source
            clean_doc_id = re.sub(r"_\d{14}$", "", cand.doc_id)
            meta_tokens = _tokenize(f"{clean_doc_id} {cand.source}")
            cand_word_set = set(content_tokens) | set(meta_tokens)

            if query_words:
                word_coverage = len(query_words.intersection(cand_word_set)) / len(query_words)
                title_hits = len(query_words.intersection(set(meta_tokens))) / len(query_words)
            else:
                word_coverage = 0.0
                title_hits = 0.0

            phrase_hits = 0.0
            if query_bigrams:
                cand_bigrams = _bigrams(meta_tokens + content_tokens)
                phrase_hits = len(query_bigrams.intersection(cand_bigrams)) / len(query_bigrams)

            rel_score = cand.rrf_score * (
                1.0 + (1.20 * word_coverage) + (0.80 * title_hits) + (0.60 * phrase_hits)
            )

            # Bounded recency decay: preserves recency preference without crushing archival ground truth
            days_ago = self._calculate_days_ago(cand.publication_date, ref_date)
            raw_decay = math.exp(-self.decay_constant * max(0.0, days_ago))
            recency_mult = self.recency_floor + (1.0 - self.recency_floor) * raw_decay

            # Source quality boost
            source_mult = SOURCE_QUALITY_TIERS.get(cand.source, 1.00)

            final_score = rel_score * recency_mult * source_mult

            scored_candidates.append(
                RerankedResult(
                    chunk_id=cand.chunk_id,
                    doc_id=cand.doc_id,
                    source=cand.source,
                    publication_date=cand.publication_date,
                    region=cand.region,
                    topic=cand.topic,
                    content=clean_content,
                    raw_score=rel_score,
                    recency_multiplier=recency_mult,
                    source_multiplier=source_mult,
                    final_score=final_score,
                )
            )

        if not scored_candidates:
            return []

        # Step 2: Sort by intermediate score so higher-tier/fresher copies win deduplication
        scored_candidates.sort(key=lambda x: x.final_score, reverse=True)

        # Step 3: Exact-content deduplication + Max Chunks per Document diversity cap
        seen_hashes: Set[str] = set()
        doc_counts: Dict[str, int] = {}
        diversity_filtered: List[RerankedResult] = []
        for item in scored_candidates:
            fp = norm_fps.get(item.chunk_id, "")
            if fp and fp in seen_hashes:
                continue
            canonical_doc = re.sub(r"_\d{14}$", "", item.doc_id)
            count = doc_counts.get(canonical_doc, 0)
            if count < self.max_chunks_per_doc:
                diversity_filtered.append(item)
                if fp:
                    seen_hashes.add(fp)
                doc_counts[canonical_doc] = count + 1

        # Step 4: Normalized Greedy Maximal Marginal Relevance (MMR)
        max_score = max(item.final_score for item in diversity_filtered) or 1.0
        token_sets = [set(_tokenize(item.content)) for item in diversity_filtered]

        selected_results: List[RerankedResult] = []
        selected_token_sets: List[Set[str]] = []
        remaining = list(range(len(diversity_filtered)))

        while remaining and len(selected_results) < top_n:
            best_pos = None
            best_mmr = -1e9

            for pos in remaining:
                item = diversity_filtered[pos]
                item_tokens = token_sets[pos]
                norm_rel = item.final_score / max_score

                if not selected_token_sets:
                    mmr_val = norm_rel
                else:
                    max_sim = 0.0
                    for s_tokens in selected_token_sets:
                        union_len = len(item_tokens | s_tokens)
                        if union_len > 0:
                            sim = len(item_tokens & s_tokens) / union_len
                            if sim > max_sim:
                                max_sim = sim
                    # Suppress near-duplicate chunks
                    if max_sim >= self.dedup_jaccard_threshold:
                        continue
                    mmr_val = (self.mmr_lambda * norm_rel) - ((1.0 - self.mmr_lambda) * max_sim)

                if mmr_val > best_mmr:
                    best_mmr = mmr_val
                    best_pos = pos

            if best_pos is None:
                break

            selected_results.append(diversity_filtered[best_pos])
            selected_token_sets.append(token_sets[best_pos])
            remaining.remove(best_pos)

        # Assign clean numbered citations [1], [2], ...
        for idx, res in enumerate(selected_results, start=1):
            res.citation_id = idx

        return selected_results

    def _calculate_days_ago(self, pub_date_str: str, ref_date: datetime) -> float:
        """Calculates days elapsed since publication date."""
        try:
            p_date = datetime.strptime(pub_date_str, "%Y-%m-%d")
            delta = (ref_date - p_date).total_seconds() / 86400.0
            return max(0.0, delta)
        except Exception:
            return 30.0  # Default 30 days if date cannot be parsed

    def _strip_boilerplate(self, text: str) -> str:
        """Removes legal disclaimers and disclaimer headers."""
        lines = text.split("\n")
        clean_lines = []
        for line in lines:
            trimmed = line.strip()
            if any(
                term in trimmed.lower()
                for term in [
                    "all rights reserved",
                    "confidential and proprietary",
                    "past performance is not indicative",
                    "regulatory disclosures",
                    "for institutional clients only",
                ]
            ):
                continue
            clean_lines.append(line)
        return "\n".join(clean_lines)

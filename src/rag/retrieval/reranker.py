"""
Cross-Encoder Reranker with Recency Decay & Maximal Marginal Relevance (MMR).
Models Slide 25 reranking logic: 90-day half-life decay, source-quality weighting,
document-level diversity cap (max 3 chunks/doc), and MMR diversity filtering.
"""

from dataclasses import dataclass
from datetime import datetime
import math
from typing import List, Dict, Set, Optional
from .hybrid_search import SearchResult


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
    90-day half-life decay, source multipliers, and MMR deduplication.
    """

    def __init__(self, half_life_days: float = 90.0, mmr_lambda: float = 0.70, max_chunks_per_doc: int = 3):
        self.half_life_days = half_life_days
        self.decay_constant = math.log(2.0) / half_life_days  # lambda = ln(2) / 90
        self.mmr_lambda = mmr_lambda
        self.max_chunks_per_doc = max_chunks_per_doc

    def rerank(
        self,
        query: str,
        candidates: List[SearchResult],
        top_n: int = 10,
        reference_date: Optional[datetime] = None,
    ) -> List[RerankedResult]:
        """
        Applies full reranking pipeline.
        """
        ref_date = reference_date or datetime.now()
        query_words = set(query.lower().split())

        # Step 1: Score each candidate with Cross-Encoder heuristic + Recency + Source Boost
        scored_candidates: List[RerankedResult] = []
        for cand in candidates:
            # 1. Clean boilerplate
            clean_content = self._strip_boilerplate(cand.content)
            if len(clean_content.split()) < 5:
                continue

            # 2. Semantic relevance heuristic
            cand_words = clean_content.lower().split()
            word_matches = sum(1 for w in query_words if w in cand_words)
            rel_score = cand.rrf_score * (1.0 + (word_matches * 0.25))

            # 3. Recency decay calculation
            days_ago = self._calculate_days_ago(cand.publication_date, ref_date)
            recency_mult = math.exp(-self.decay_constant * max(0, days_ago))

            # 4. Source quality boost
            source_mult = SOURCE_QUALITY_TIERS.get(cand.source, 1.00)

            # Combined score
            final_score = rel_score * recency_mult * source_mult

            scored_candidates.append(RerankedResult(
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
            ))

        # Step 2: Sort by intermediate score
        scored_candidates.sort(key=lambda x: x.final_score, reverse=True)

        # Step 3: Apply Max Chunks per Document diversity cap
        doc_counts: Dict[str, int] = {}
        diversity_filtered: List[RerankedResult] = []

        for item in scored_candidates:
            count = doc_counts.get(item.doc_id, 0)
            if count < self.max_chunks_per_doc:
                diversity_filtered.append(item)
                doc_counts[item.doc_id] = count + 1

        # Step 4: Apply Maximal Marginal Relevance (MMR)
        selected_results: List[RerankedResult] = []
        selected_words_set: Set[str] = set()

        for item in diversity_filtered:
            if len(selected_results) >= top_n:
                break

            item_words = set(item.content.lower().split())
            if not selected_results:
                selected_results.append(item)
                selected_words_set.update(item_words)
                continue

            # Compute Jaccard overlap with already selected pool
            overlap = len(item_words.intersection(selected_words_set)) / max(len(item_words), 1)
            # MMR formula: lambda * Relevance - (1 - lambda) * Redundancy
            mmr_score = (self.mmr_lambda * item.final_score) - ((1.0 - self.mmr_lambda) * overlap)

            if mmr_score > 0.001 or len(selected_results) < 3:
                selected_results.append(item)
                selected_words_set.update(item_words)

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
            if any(term in trimmed.lower() for term in [
                "all rights reserved",
                "confidential and proprietary",
                "past performance is not indicative",
                "regulatory disclosures",
                "for institutional clients only",
            ]):
                continue
            clean_lines.append(line)
        return "\n".join(clean_lines)

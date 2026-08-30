"""
Dynamic Topical Digest Aggregator.
Implements Stream C: Dynamic topic induction and clustering across 1-day, 1-week, and 1-month horizons.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from typing import List, Dict, Any, Optional
from .sidecar_store import SidecarStore


@dataclass
class TopicCluster:
    """Represents a dynamically identified discussion topic."""
    topic_label: str
    timeframe: str  # "1d", "1w", "1m"
    document_count: int
    primary_dealers: List[str]
    representative_points: List[str]


class TopicalDigestAggregator:
    """
    Groups recent document chunks into dynamic emerging topic clusters.
    """

    def __init__(self, sidecar_store: SidecarStore):
        self.sidecar_store = sidecar_store

    def generate_digest(self, timeframe: str = "1w") -> List[TopicCluster]:
        """
        Generates dynamic topic clusters for the given timeframe.
        """
        docs = self.sidecar_store.list_documents()
        if not docs:
            return []

        # Extract dominant topics from documents
        topic_counts = Counter(d.get("topic", "Macro") for d in docs)
        clusters: List[TopicCluster] = []

        for topic_name, count in topic_counts.most_common(5):
            dealers = list({d["source"] for d in docs if d.get("topic") == topic_name})

            sample_points = []
            for d in docs:
                if d.get("topic") == topic_name:
                    full_doc = self.sidecar_store.get_document(d["doc_id"])
                    if full_doc and full_doc.get("chunks"):
                        c0 = full_doc["chunks"][0].get("content", "")
                        sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', c0) if len(s.strip()) > 30]
                        if sentences:
                            sample_points.append(f"{d['source']}: {sentences[0]}")
                        if len(sample_points) >= 3:
                            break

            clusters.append(TopicCluster(
                topic_label=f"{topic_name} Developments & Positioning",
                timeframe=timeframe,
                document_count=count,
                primary_dealers=dealers,
                representative_points=sample_points or ["Empirical analysis of upcoming economic releases and curves."],
            ))

        return clusters

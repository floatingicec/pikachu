"""
Dynamic Topical Digest Aggregator.
Implements Stream C: Dynamic topic induction and clustering across 1-day, 1-week, and 1-month horizons.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from typing import List, Optional
from .macro_themes import _parse_doc_date
from .sidecar_store import SidecarStore


_TIMEFRAME_DAYS = {
    "1d": 1,
    "1w": 7,
    "2w": 14,
    "1m": 30,
    "3m": 90,
}


def _timeframe_to_days(timeframe: str) -> int:
    clean = str(timeframe or "1w").strip().lower()
    if clean in _TIMEFRAME_DAYS:
        return _TIMEFRAME_DAYS[clean]
    m = re.fullmatch(r"(\d+)\s*([dwmy])", clean)
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        mult = {"d": 1, "w": 7, "m": 30, "y": 365}[unit]
        return max(0, n * mult)
    return 7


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

    def generate_digest(
        self,
        timeframe: str = "1w",
        reference_date: Optional[datetime | date] = None,
        window_days: Optional[int] = None,
    ) -> List[TopicCluster]:
        """
        Generates dynamic topic clusters strictly for documents within the requested timeframe window.
        """
        if reference_date is None:
            ref_d = datetime.now().date()
        elif isinstance(reference_date, datetime):
            ref_d = reference_date.date()
        else:
            ref_d = reference_date
        eff_days = max(0, int(window_days)) if window_days is not None else _timeframe_to_days(timeframe)
        cutoff_d = ref_d - timedelta(days=eff_days)

        # Single-query batch load avoids O(N^2) per-doc SMB fetches
        if hasattr(self.sidecar_store, "load_documents_for_window"):
            loaded = self.sidecar_store.load_documents_for_window(
                cutoff_date=cutoff_d.isoformat(),
                max_date=ref_d.isoformat(),
            )
            docs_with_chunks = [
                (d, chunks)
                for d, chunks in loaded
                if (pub_d := _parse_doc_date(d.get("publication_date"))) is not None and cutoff_d <= pub_d <= ref_d
            ]
        else:
            all_docs = self.sidecar_store.list_documents()
            docs_with_chunks = []
            for d in all_docs:
                pub_d = _parse_doc_date(d.get("publication_date"))
                if pub_d is not None and cutoff_d <= pub_d <= ref_d:
                    full_doc = self.sidecar_store.get_document(d["doc_id"])
                    docs_with_chunks.append((d, (full_doc or {}).get("chunks") or []))

        if not docs_with_chunks:
            return []

        # Extract dominant topics from documents inside the active window
        topic_counts = Counter(d.get("topic", "Macro") for d, _ in docs_with_chunks)
        clusters: List[TopicCluster] = []

        for topic_name, count in topic_counts.most_common(5):
            dealers = sorted({d["source"] for d, _ in docs_with_chunks if d.get("topic") == topic_name})

            sample_points = []
            for d, chunks in docs_with_chunks:
                if d.get("topic") == topic_name and chunks:
                    c0 = chunks[0].get("content", "")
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
                representative_points=sample_points,
            ))

        return clusters

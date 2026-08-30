"""
Tests for Hybrid Search, RRF fusion, and Recency Cross-Encoder Reranking.
"""

from datetime import datetime, timedelta
from pathlib import Path
import pytest
from src.rag.retrieval.vector_store import VectorIndex, IndexedChunk
from src.rag.retrieval.hybrid_search import HybridSearchEngine
from src.rag.retrieval.reranker import RecencyCrossEncoderReranker
from src.rag.retrieval.query_planner import QueryPlanner


def build_test_index(target_dir: Path) -> VectorIndex:
    """Helper to populate a test vector index."""
    db_file = target_dir / "test_rag.duckdb"
    index = VectorIndex(db_path=db_file)

    now = datetime.now()
    d_recent = (now - timedelta(days=5)).strftime("%Y-%m-%d")
    d_old = (now - timedelta(days=180)).strftime("%Y-%m-%d")

    chunks = [
        IndexedChunk(
            chunk_id="chk_001",
            doc_id="doc_gs_cpi",
            source="Goldman Sachs",
            publication_date=d_recent,
            region="US",
            topic="Inflation",
            content="We expect US core CPI inflation to moderate toward 0.22% monthly run rate as used cars and shelter cool.",
        ),
        IndexedChunk(
            chunk_id="chk_002",
            doc_id="doc_barc_rates",
            source="Barclays",
            publication_date=d_recent,
            region="US",
            topic="Rates",
            content="Recommend entering USD 2s10s curve steepeners anticipating FOMC rate cuts later this year.",
        ),
        IndexedChunk(
            chunk_id="chk_003",
            doc_id="doc_old_cpi",
            source="External Research",
            publication_date=d_old,
            region="US",
            topic="Inflation",
            content="US core CPI inflation was hot earlier last year driven by shelter costs.",
        ),
    ]
    index.insert_chunks(chunks)
    return index


@pytest.fixture
def populated_index(tmp_path):
    return build_test_index(tmp_path)


def test_hybrid_search_rrf(populated_index):
    """Tests that RRF fuses keywords effectively."""
    engine = HybridSearchEngine(populated_index)
    results = engine.search("core CPI inflation shelter", top_k=5)

    assert len(results) >= 2
    assert results[0].rrf_score > 0.0


def test_recency_reranking_favors_fresh_reports(populated_index):
    """Tests that 90-day half-life decay discounts 180-day old research."""
    engine = HybridSearchEngine(populated_index)
    reranker = RecencyCrossEncoderReranker(half_life_days=90.0)

    candidates = engine.search("CPI inflation shelter", top_k=5)
    reranked = reranker.rerank("CPI inflation shelter", candidates, top_n=5)

    assert len(reranked) >= 2
    # The recent Goldman Sachs report should rank above the 180-day old report
    assert reranked[0].source == "Goldman Sachs"
    assert reranked[0].recency_multiplier > reranked[-1].recency_multiplier


def test_query_planner_end_to_end(populated_index):
    """Tests the 4-stage query planner execution."""
    planner = QueryPlanner(populated_index)
    response = planner.execute_rag("What is Goldman Sachs view on US core CPI?")

    assert "Goldman Sachs" in response.answer_text
    assert len(response.citations) > 0
    assert response.execution_plan["region"] == "US"
    assert response.execution_plan["topic"] == "Inflation"

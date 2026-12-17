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


def test_taxonomy_mismatch_does_not_zero_out_results(tmp_path):
    """Auto-detected region/topic should act as soft boosts, never dropping relevant docs with different tags."""
    idx = VectorIndex(db_path=tmp_path / "tax.duckdb")
    idx.insert_chunks([
        IndexedChunk(
            chunk_id="cn_001",
            doc_id="doc_china_excess_reserve_rate",
            source="External Research",
            publication_date="2024-04-04",
            region="China",
            topic="Money Markets",
            content="PBOC excess reserve rate and RRR cut liquidity tracking in China interbank markets.",
        )
    ])
    planner = QueryPlanner(idx)
    # QueryPlanner detects region='EM', topic='Monetary Policy' — must still retrieve region='China', topic='Money Markets'
    resp = planner.execute_rag("China RRR cut excess reserve rate liquidity PBOC", top_sources=5)
    assert len(resp.citations) == 1
    assert resp.citations[0]["doc_id"] == "doc_china_excess_reserve_rate"


def test_reranker_deduplicates_and_respects_top_n(tmp_path):
    """Near-duplicate chunks from re-ingested docs are suppressed (highest tier wins), and MMR fills top_n > 3."""
    idx = VectorIndex(db_path=tmp_path / "mmr.duckdb")
    now_str = datetime.now().strftime("%Y-%m-%d")
    dup_text = "US core CPI inflation preview highlights shelter disinflation and used car moderation."
    chunks = [
        IndexedChunk("c_ubs", "doc_CPI_20260101000001", "UBS", now_str, "US", "Inflation", dup_text),
        IndexedChunk("c_gs", "doc_CPI_20260101000002", "Goldman Sachs", now_str, "US", "Inflation", dup_text),
        IndexedChunk("c_2", "doc_rates_1", "J.P. Morgan", now_str, "US", "Inflation", "Treasury yields and CPI breakevens repriced sharply after shelter data."),
        IndexedChunk("c_3", "doc_fx_1", "Morgan Stanley", now_str, "US", "Inflation", "Dollar strength tracks CPI surprises and core services inflation trends."),
        IndexedChunk("c_4", "doc_cmd_1", "Barclays", now_str, "US", "Inflation", "Energy gasoline CPI components offset sticky core shelter inflation prints."),
        IndexedChunk("c_5", "doc_eq_1", "Citi", now_str, "US", "Inflation", "Equity multiples expand when core CPI inflation moderates below consensus."),
    ]
    idx.insert_chunks(chunks)

    engine = HybridSearchEngine(idx)
    reranker = RecencyCrossEncoderReranker()
    cands = engine.search("core CPI inflation shelter", top_k=20)
    reranked = reranker.rerank("core CPI inflation shelter", cands, top_n=5)

    assert len(reranked) == 5
    # Higher-tier Goldman Sachs copy should win exact-content deduplication over UBS
    cpi_sources = [r.source for r in reranked if r.doc_id.startswith("doc_CPI")]
    assert cpi_sources == ["Goldman Sachs"]


def test_keyword_search_safe_punctuation_and_cache_invalidation(tmp_path):
    """Parameterized search_keyword handles punctuation safely and HybridSearchEngine invalidates cache on insert."""
    idx = VectorIndex(db_path=tmp_path / "cache.duckdb")
    idx.insert_chunks([
        IndexedChunk("k1", "doc_1", "Citi", "2026-07-01", "US", "Rates", "Fed neutral rate outlook remains elevated."),
    ])
    hits = idx.search_keyword("What's the Fed's 'neutral' rate outlook?", top_k=5)
    assert len(hits) == 1

    engine = HybridSearchEngine(idx)
    assert len(engine.search("Brazil ETF inflows", top_k=5)) == 0

    idx.insert_chunks([
        IndexedChunk("k2", "doc_brazil_etf", "J.P. Morgan", "2026-10-14", "EM", "Macro", "Record Brazil ETF inflows in Delta-One positioning."),
    ])
    res = engine.search("Brazil ETF inflows", top_k=5)
    assert len(res) == 1
    assert res[0].chunk_id == "k2"

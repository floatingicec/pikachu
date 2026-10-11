"""
Tests for Query Planner integration with Institutional Data Catalog.
Verifies multi-source recommendation routing for quantitative and flow feeds.
"""

import pytest
from src.rag.retrieval.vector_store import VectorIndex
from src.rag.retrieval.query_planner import QueryPlanner, QueryPlan, RAGResponse


@pytest.fixture
def dummy_planner(tmp_path):
    idx = VectorIndex(persist_path=tmp_path / "vec.duckdb")
    return QueryPlanner(vector_index=idx)


def test_query_plan_has_catalog_suggestions(dummy_planner):
    """Verify QueryPlan produces suggested_data_sources."""
    query = "What are the latest Treasury auction tails and primary dealer take-down allotments?"
    plan = dummy_planner.plan_query(query)

    assert hasattr(plan, "suggested_data_sources")
    assert isinstance(plan.suggested_data_sources, list)
    assert len(plan.suggested_data_sources) > 0

    source_ids = [s["id"] for s in plan.suggested_data_sources]
    assert "flows_api" in source_ids


def test_query_plan_cpi_source_routing(dummy_planner):
    """Verify CPI query suggests BLS and FRED."""
    query = "US core CPI inflation shelter persistence"
    plan = dummy_planner.plan_query(query)

    source_ids = [s["id"] for s in plan.suggested_data_sources]
    assert "bls" in source_ids or "fred" in source_ids


def test_execute_rag_includes_catalog_in_execution_plan(dummy_planner):
    """Verify execute_rag propagates catalog sources in execution_plan."""
    query = "USD SOFR and EUR ESTR yield curve steepener trades"
    response = dummy_planner.execute_rag(query)

    assert isinstance(response, RAGResponse)
    assert "suggested_data_sources" in response.execution_plan
    assert len(response.execution_plan["suggested_data_sources"]) > 0

    source_ids = [s["id"] for s in response.execution_plan["suggested_data_sources"]]
    assert "amadis_dao" in source_ids or "flows_api" in source_ids

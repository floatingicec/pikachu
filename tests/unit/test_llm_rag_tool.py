"""Unit tests for the `search_research_rag` tool wired into /llm and `unified_dao.research.search`."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from src.core import llm_agent, llm_tools
from src.data.access.types import DataStatus, DataWarning


def test_search_research_rag_registered_with_schema() -> None:
    reg = llm_tools.get_registry()
    tool = reg.get("search_research_rag")
    assert tool is not None
    assert tool.category == "research"
    props = tool.parameters["properties"]
    assert "query" in tool.parameters["required"]
    for key in ("query", "top_sources", "region", "topic", "strategist_id", "half_life_days"):
        assert key in props

    # System prompt & /llm tab advertise RAG capability
    assert "search_research_rag" in llm_agent.SYSTEM_PROMPT_BASE
    from src.dash_app.tabs import llm_tab
    assert any("RAG" in p for p in llm_tab._STARTER_PROMPTS)


def test_search_research_rag_formats_citations_and_skips_nested_llm(monkeypatch) -> None:
    captured = {}

    def _fake_search(query, **kwargs):
        captured["query"] = query
        captured["kwargs"] = kwargs
        resp = SimpleNamespace(
            citations=[
                {
                    "citation_id": 1,
                    "source": "Goldman Sachs",
                    "publication_date": "2026-12-18",
                    "region": "Japan",
                    "topic": "FX",
                    "doc_id": "gs_boj_20261218",
                    "final_score": 0.9123,
                    "content": "BoJ normalization supports lower USD/JPY over 3M as rate differentials compress.",
                },
                {
                    "citation_id": 2,
                    "source": "Barclays",
                    "publication_date": "2026-12-19",
                    "region": "Japan",
                    "topic": "Positioning & Flows",
                    "doc_id": "barc_cta_20261219",
                    "final_score": 0.8456,
                    "content": "CTAs remain modestly long USD/JPY with reversal trigger near 158.50.",
                },
            ],
            execution_plan={
                "region": "Japan",
                "topic": "FX",
                "strategist": "All Dealers (Consensus)",
                "candidate_pool_size": 14,
            },
            retrieval_latency_ms=12.4,
        )
        return SimpleNamespace(data=resp, status=DataStatus.VALID, warnings=())

    monkeypatch.setattr(
        llm_tools,
        "unified_dao",
        SimpleNamespace(research=SimpleNamespace(search=_fake_search)),
    )

    out = llm_tools.get_registry().execute(
        "search_research_rag",
        {
            "query": "USDJPY BOJ dealer views",
            "top_sources": 4,
            "region": "Japan",
            "topic": "FX",
            "strategist_id": "all",
            "half_life_days": 60,
        },
    )
    assert out.is_error is False
    assert captured["query"] == "USDJPY BOJ dealer views"
    assert captured["kwargs"]["synthesize_with_llm"] is False
    assert captured["kwargs"]["top_sources"] == 4
    assert captured["kwargs"]["region"] == "Japan"
    assert captured["kwargs"]["strategist_id"] is None
    assert captured["kwargs"]["half_life_days"] == 60.0
    assert "[1] **Goldman Sachs**" in out.content
    assert "[2] **Barclays**" in out.content
    assert "gs_boj_20261218" in out.content
    assert "12.4 ms" in out.content


def test_search_research_rag_empty_query_and_fail_closed(monkeypatch) -> None:
    empty_res = llm_tools.get_registry().execute("search_research_rag", {"query": "   "})
    assert "Error:" in empty_res.content

    def _unavailable(query, **kwargs):
        return SimpleNamespace(
            data=None,
            status=DataStatus.UNAVAILABLE,
            warnings=(DataWarning(code="RESEARCH_RAG_UNAVAILABLE", message="DuckDB lock", severity="warning"),),
        )

    monkeypatch.setattr(
        llm_tools,
        "unified_dao",
        SimpleNamespace(research=SimpleNamespace(search=_unavailable)),
    )
    out = llm_tools.get_registry().execute("search_research_rag", {"query": "inflation"})
    assert "DataStatus.UNAVAILABLE" in out.content
    assert "DuckDB lock" in out.content

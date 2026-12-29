# -*- coding: utf-8 -*-
"""TDD tests for DAO-centralized Copilot intelligence, Research RAG fallback, and Perplexity Sonar."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool

from src.data.access.context import snapshot_context
from src.data.access.types import AccessPolicy, DataResult, DataStatus, DataWarning


def test_copilot_modules_have_no_direct_bloomberg_imports():
    """Copilot modules must route exclusively through UnifiedDAO, never importing Bloomberg directly."""
    forbidden = ("import api_bloomberg", "from src.core import api_bloomberg", "from src.core.api_bloomberg", "import blpapi", "import xbbg", "from xbbg")
    for rel in ("src/core/llm_tools.py", "src/core/copilot_ui_tools.py", "src/core/copilot_graph.py"):
        text = Path(rel).read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"Forbidden direct Bloomberg import {token!r} found in {rel}"


def test_dataset_refresh_target_resolution_for_view_ids():
    """View dataset IDs resolve to parent refresh contract IDs and extract symbol hints from filters."""
    from src.data.access.facade import _resolve_dataset_refresh_target

    assert _resolve_dataset_refresh_target("free.fred.history", {"series_id": "UNRATE"}) == ("free.fred", ("UNRATE",))
    assert _resolve_dataset_refresh_target("free.us_treasury.history", {"tenor": "10Y"}) == ("free.us_treasury", ("10Y",))
    assert _resolve_dataset_refresh_target("free.cftc_cot.history", {"contract_code": "099741"}) == ("free.cftc_cot", ("099741",))
    assert _resolve_dataset_refresh_target("free.sec_edgar.filings", {"ticker": "AAPL"}) == ("free.sec_edgar", ("AAPL",))
    assert _resolve_dataset_refresh_target("free.crypto.history", {"symbol": "BTCUSDT"}) == ("free.crypto", ("BTCUSDT",))
    assert _resolve_dataset_refresh_target("macro.china.property.history", {"symbols": ["CITY1", "CITY2"]}) == (
        "macro.china.property",
        ("CITY1", "CITY2"),
    )
    assert _resolve_dataset_refresh_target("custom.dataset", {}) == ("custom.dataset", ())


def test_dataset_load_auto_refreshes_parent_contract_on_miss(monkeypatch):
    """On empty DB read outside BACKTEST, datasets.load triggers parent refresh with extracted symbols."""
    from src.data.access.facade import _DatasetNamespace

    load_calls = []
    refresh_calls = []
    populated_df = pd.DataFrame([{"series_id": "UNRATE", "report_date": date(2026, 11, 1), "metric_value": 4.1, "unit": "%"}])

    class _FakeService:
        def load(self, request, filters=None):
            load_calls.append((request, filters))
            if len(load_calls) == 1:
                return DataResult(data=pd.DataFrame(), status=DataStatus.UNAVAILABLE, source="canonical_db")
            return DataResult(data=populated_df, status=DataStatus.VALID, source="canonical_db")

    class _FakeAdmin:
        def refresh(self, *, dataset_id=None, symbols=(), force=False):
            refresh_calls.append((dataset_id, tuple(symbols), force))
            return SimpleNamespace(status="SUCCESS", records_updated=1)

    fake_dao = SimpleNamespace(admin=_FakeAdmin())
    ns = _DatasetNamespace(fake_dao)
    monkeypatch.setattr(_DatasetNamespace, "_get_service", lambda self: _FakeService())

    res = ns.load("free.fred.history", filters={"series_id": "UNRATE"})
    assert res.status is DataStatus.VALID
    assert not res.data.empty
    assert refresh_calls == [("free.fred", ("UNRATE",), True)]

    # Under BACKTEST policy, auto-refresh must NOT fire
    refresh_calls.clear()
    load_calls.clear()
    with snapshot_context(policy=AccessPolicy.BACKTEST):
        res_bt = ns.load("free.fred.history", filters={"series_id": "UNRATE"})
    assert res_bt.status is DataStatus.UNAVAILABLE
    assert refresh_calls == []


def test_perplexity_provider_requires_key_and_caches(monkeypatch):
    """PerplexityWebProvider fails closed without key, parses citations, caches, and rejects empty query."""
    from src.data.access.providers.base import ProviderUnavailableError
    from src.data.access.providers.perplexity import PerplexityWebProvider

    monkeypatch.delenv("PERPLEXITY_API_KEY", raising=False)
    no_key_prov = PerplexityWebProvider(api_key="")
    with pytest.raises(ProviderUnavailableError):
        no_key_prov.search("BOJ December 2026 decision")

    with pytest.raises(ValueError):
        no_key_prov.search("   ")

    calls = []

    def _fake_post(url, *, headers, json, timeout):
        calls.append((url, headers, json, timeout))
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "BOJ held policy rate steady."}}],
                "citations": ["https://www.boj.or.jp/en/mopo/mpmdeci/index.htm"],
            },
            text="",
        )

    prov = PerplexityWebProvider(api_key="pplx-test-key", http_post=_fake_post)
    r1 = prov.search("BOJ December 2026 decision", model="sonar-pro", recency="week")
    r2 = prov.search("BOJ December 2026 decision", model="sonar-pro", recency="week")

    assert r1.answer == "BOJ held policy rate steady."
    assert r1.citations == ("https://www.boj.or.jp/en/mopo/mpmdeci/index.htm",)
    assert r1.cached is False
    assert r2.cached is True
    assert len(calls) == 1
    assert calls[0][0].endswith("/chat/completions")
    assert calls[0][2]["search_recency_filter"] == "week"


def test_dao_research_web_search_and_rag_web_fallback(monkeypatch):
    """UnifiedDAO.research.web_search respects BACKTEST and research.search falls back only when requested."""
    from src.data.access.facade import _ResearchNamespace
    from src.data.access.providers.perplexity import PerplexitySearchResult

    web_calls = []

    class _FakePerplexity:
        def search(self, query, *, model="sonar-pro", recency="week", domains=None, allow_live=True, cache_ttl=900):
            web_calls.append((query, model, allow_live))
            if not allow_live:
                from src.data.access.providers.base import ProviderUnavailableError
                raise ProviderUnavailableError("live disabled")
            return PerplexitySearchResult(
                query=query,
                model=model,
                answer="Live web summary about USDJPY intervention.",
                citations=("https://example.com/usdjpy",),
                retrieved_at=datetime.now(timezone.utc),
                cached=False,
            )

    ns = _ResearchNamespace(SimpleNamespace())
    prov = _FakePerplexity()

    ok = ns.web_search("USDJPY intervention", model="sonar-pro", provider=prov)
    assert ok.status is DataStatus.VALID
    assert ok.source == "perplexity:sonar-pro"
    assert ok.dataset_id == "research.web.perplexity"
    assert ok.data["citations"] == ["https://example.com/usdjpy"]

    bt = ns.web_search("USDJPY intervention", policy=AccessPolicy.BACKTEST, provider=prov)
    assert bt.status is DataStatus.UNAVAILABLE
    assert web_calls[-1][2] is False

    # Stub empty local RAG response to test allow_web_fallback
    import src.rag.retrieval.query_planner as qp_mod
    import src.rag.retrieval.vector_store as vs_mod

    class _DummyIndex:
        def __init__(self, read_only=True):
            pass

        def close(self):
            pass

    class _EmptyPlanner:
        def __init__(self, vector_index, llm_synthesizer=None):
            self.reranker = SimpleNamespace(half_life_days=90.0, decay_constant=0.0077)

        def execute_rag(self, **kwargs):
            return qp_mod.RAGResponse(
                query=kwargs["query"],
                answer_text="No hits.",
                citations=[],
                execution_plan={"region": "Japan"},
                retrieval_latency_ms=12.0,
            )

    monkeypatch.setattr(vs_mod, "VectorIndex", _DummyIndex)
    monkeypatch.setattr(qp_mod, "QueryPlanner", _EmptyPlanner)
    monkeypatch.setattr(_ResearchNamespace, "web_search", lambda self, q, **kw: DataResult(
        data={"query": q, "model": "sonar-pro", "answer": "Web fallback hit.", "citations": ["https://example.com/fb"], "cached": False},
        status=DataStatus.VALID,
        source="perplexity:sonar-pro",
        dataset_id="research.web.perplexity",
    ))

    # Default allow_web_fallback=False keeps local DEGRADED with no fallback attached
    res_no_fb = ns.search("BOJ shock", synthesize_with_llm=False)
    assert res_no_fb.status is DataStatus.DEGRADED
    assert getattr(res_no_fb.data, "web_fallback", None) is None

    # Opt-in allow_web_fallback=True attaches web_fallback and marks source
    res_fb = ns.search("BOJ shock", synthesize_with_llm=False, allow_web_fallback=True)
    assert res_fb.status is DataStatus.DEGRADED
    assert res_fb.source == "research_rag+perplexity:sonar-pro"
    assert res_fb.data.web_fallback["citations"] == ["https://example.com/fb"]
    assert any(w.code == "RESEARCH_RAG_WEB_FALLBACK" for w in res_fb.warnings)


def test_copilot_dao_tools_schemas_and_handlers(monkeypatch):
    """All DAO-centralized Copilot tools expose real schemas and never bypass UnifiedDAO."""
    from src.core import llm_tools
    from src.core.copilot_graph import build_copilot_tools

    tools = {t.name: t for t in build_copilot_tools()}
    for name in (
        "load_series",
        "get_fx_rate",
        "get_latest_quotes",
        "get_reference_data",
        "fetch_economics",
        "search_research_rag",
        "get_macro_themes",
        "web_research_perplexity",
    ):
        assert name in tools, f"Missing tool {name}"
        schema = convert_to_openai_tool(tools[name])["function"]["parameters"]
        assert "kwargs" not in schema.get("properties", {}), f"{name} wrapped in kwargs"

    # Market ensure_history routing
    ensure_calls = []
    hist_df = pd.DataFrame({("USDJPY Curncy", "close_price"): [151.2, 152.0]}, index=pd.to_datetime(["2026-12-22", "2026-12-23"]))

    class _FakeMarket:
        def ensure_history(self, symbols, **kw):
            ensure_calls.append((symbols, kw))
            return DataResult(data=hist_df, status=DataStatus.VALID, source="canonical_db+bloomberg")

        def latest_quotes(self, symbols, **kw):
            return DataResult(data={s: 152.0 for s in symbols}, status=DataStatus.VALID, source="canonical_db", as_of=datetime(2026, 12, 23, tzinfo=timezone.utc))

    class _FakeRef:
        def snapshot(self, symbols, fields, **kw):
            df = pd.DataFrame({f: [152.0] for f in fields}, index=list(symbols))
            return DataResult(data=df, status=DataStatus.VALID, source="bloomberg")

        def bulk(self, symbols, field, **kw):
            return DataResult(data=pd.DataFrame({"val": [1, 2]}), status=DataStatus.VALID, source="canonical_cache")

        def fields_history(self, symbols, fields, **kw):
            return DataResult(data=pd.DataFrame({"ticker": list(symbols), "date": ["2026-12-23"], "field": [fields[0]], "value": [4.5]}), status=DataStatus.VALID, source="bloomberg")

    class _FakeFree:
        def fred_history(self, **kw):
            assert kw["series_id"] == "UNRATE"
            return DataResult(
                data=pd.DataFrame([{"series_id": "UNRATE", "report_date": "2026-11-01", "metric_value": 4.1, "unit": "%"}]),
                status=DataStatus.VALID,
                source="free.fred",
            )

        def us_treasury_history(self, **kw):
            return DataResult(data=pd.DataFrame(), status=DataStatus.UNAVAILABLE, source="free.us_treasury")

        def cftc_cot_history(self, **kw):
            return DataResult(data=pd.DataFrame(), status=DataStatus.UNAVAILABLE, source="free.cftc_cot")

        def sec_filings(self, **kw):
            return DataResult(data=pd.DataFrame(), status=DataStatus.UNAVAILABLE, source="free.sec_edgar")

    class _FakeResearch:
        def search(self, query, **kw):
            resp = SimpleNamespace(
                citations=[],
                execution_plan={"region": "Japan", "topic": "FX"},
                retrieval_latency_ms=15.0,
                web_fallback={"model": "sonar-pro", "answer": "BOJ held rates.", "citations": ["https://boj.or.jp"]},
            )
            return DataResult(data=resp, status=DataStatus.DEGRADED, source="research_rag+perplexity:sonar-pro")

        def macro_themes(self, **kw):
            return DataResult(data=pd.DataFrame([{"theme": "BOJ Normalization", "mentions": 7}]), status=DataStatus.VALID, source="research_rag")

        def topical_digest(self, **kw):
            return DataResult(data=[{"topic_label": "USDJPY Carry", "document_count": 3, "primary_dealers": ["JPM"]}], status=DataStatus.VALID, source="research_rag")

        def web_search(self, query, **kw):
            return DataResult(
                data={"model": "sonar-pro", "answer": "US CPI printed inline.", "citations": ["https://bls.gov"], "cached": False},
                status=DataStatus.VALID,
                source="perplexity:sonar-pro",
            )

    monkeypatch.setattr(llm_tools.unified_dao, "market", _FakeMarket())
    monkeypatch.setattr(llm_tools.unified_dao, "reference", _FakeRef())
    monkeypatch.setattr(llm_tools.unified_dao, "free", _FakeFree())
    monkeypatch.setattr(llm_tools.unified_dao, "research", _FakeResearch())

    s_out = llm_tools._tool_load_series({"ticker": "USDJPY Curncy", "days": 30})
    assert "canonical_db+bloomberg" in s_out
    assert ensure_calls[0][1]["allow_ingest"] is True

    fx_out = llm_tools._tool_get_fx_rate({"pair": "USDJPY Curncy", "days": 5})
    assert "152.0000" in fx_out and "canonical_db+bloomberg" in fx_out

    q_out = llm_tools._tool_get_latest_quotes({"symbols": "USDJPY Curncy, EURUSD Curncy"})
    assert "USDJPY Curncy" in q_out and "152.0" in q_out

    ref_out = llm_tools._tool_get_reference_data({"symbols": "USDJPY Curncy", "fields": "PX_LAST", "mode": "snapshot"})
    assert "bloomberg" in ref_out and "152.0" in ref_out

    econ_out = llm_tools._tool_fetch_economics({"source": "fred", "series_id": "UNRATE"})
    assert "UNRATE" in econ_out and "4.1" in econ_out and "free.fred" in econ_out

    econ_miss = llm_tools._tool_fetch_economics({"source": "us_treasury", "series_id": "10Y"})
    assert "UNAVAILABLE" in econ_miss

    rag_out = llm_tools._tool_search_research_rag({"query": "BOJ policy", "allow_web_fallback": True})
    assert "BOJ held rates." in rag_out and "https://boj.or.jp" in rag_out

    th_out = llm_tools._tool_get_macro_themes({"window_days": 10})
    assert "BOJ Normalization" in th_out and "USDJPY Carry" in th_out

    web_out = llm_tools._tool_web_research_perplexity({"query": "latest US CPI", "depth": "pro"})
    assert "US CPI printed inline." in web_out and "https://bls.gov" in web_out


def test_perplexity_registered_in_llm_providers(monkeypatch):
    """Perplexity is configured as an OpenAI-compatible provider reading PERPLEXITY_API_KEY."""
    from src.core.llm_providers import PROVIDER_BASE_URLS, PROVIDER_MODELS, load_provider_config

    assert PROVIDER_BASE_URLS["perplexity"] == "https://api.perplexity.ai"
    assert "sonar-pro" in PROVIDER_MODELS["perplexity"]
    monkeypatch.setenv("PERPLEXITY_API_KEY", "pplx-env-secret")
    cfg = load_provider_config("perplexity")
    assert cfg.api_key == "pplx-env-secret"
    assert cfg.base_url == "https://api.perplexity.ai"

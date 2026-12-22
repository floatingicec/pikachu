"""Tests for declarative portal recipes, redacted session recording, and recipe compilation."""
from __future__ import annotations

import base64
import json

from src.rag.ingestion.harvesters import (
    BNPParibasHarvester,
    DiscoveredReport,
    PortalRecipe,
    RecipeCompiler,
    RecipeExecutor,
    RecipeStore,
)
from src.rag.ingestion.harvesters.recipe_engine import (
    extract_by_path,
    extract_scalar,
    extract_string_list,
)
from src.rag.ingestion.harvesters.session_recorder import redact_url
from src.rag.ingestion import teach as teach_cli


def test_path_extractors_handle_nested_arrays_and_authors():
    payload = [
        {
            "sectionId": "Economics",
            "sectionContentList": [
                {
                    "cardList": [
                        {
                            "reportCardDetail": {
                                "id": "abc-123",
                                "hl": "  Global Macro Outlook  ",
                                "co": [{"n": " Michael Gapen"}, {"n": "Matthew Hornbach"}, {"n": "Michael Gapen"}],
                            }
                        }
                    ]
                }
            ],
        }
    ]
    cards = extract_by_path(payload, "$[*].sectionContentList[*].cardList[*]")
    assert len(cards) == 1
    assert extract_scalar(cards[0], "reportCardDetail.hl") == "Global Macro Outlook"
    assert extract_string_list(cards[0], "reportCardDetail.co[*].n") == ["Michael Gapen", "Matthew Hornbach"]


def test_recipe_store_yaml_round_trip(tmp_path):
    store = RecipeStore(recipes_dir=tmp_path / "recipes")
    recipe = PortalRecipe(
        portal="bnp",
        research_url="https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360",
        source="recorded_llm",
        discovery={
            "strategy": "json_feeds",
            "endpoints": ["/contentportal/api/feed"],
            "items_path": "items[*]",
            "fields": {"id": "id", "title": "headline", "pub_date": "publishedAt"},
        },
        pdf_resolver={"strategy": "url_template", "url_template": "/contentportal/pdf/{id}.pdf"},
    )
    saved = store.save_recipe(recipe)
    assert saved.is_file()

    loaded = store.load_recipe("bnp")
    assert loaded is not None
    assert loaded.portal == "bnp"
    assert loaded.research_url == recipe.research_url
    assert loaded.discovery["endpoints"] == ["/contentportal/api/feed"]
    assert "bnp" in store.list_recipes()

    assert store.delete_recipe("bnp") is True
    assert store.load_recipe("bnp") is None


def test_recipe_executor_and_harvester_integration(tmp_path):
    store = RecipeStore(recipes_dir=tmp_path / "recipes")
    recipe = PortalRecipe(
        portal="bnp",
        research_url="https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360",
        source="recorded_heuristic",
        discovery={
            "strategy": "json_feeds",
            "endpoints": ["/contentportal/api/latest"],
            "items_path": "publications[*]",
            "fields": {
                "id": "docId",
                "title": "title",
                "pub_date": "publishedDate",
                "authors": "authors[*].name",
                "report_url": "webUrl",
            },
            "filter_exclude": {"url_contains": ["rt=audio"]},
        },
        pdf_resolver={
            "strategy": "json_lookup",
            "lookup_url": "/contentportal/api/meta?docId={id}",
            "pdf_url_path": "download.pdfUrl",
        },
    )
    store.save_recipe(recipe)

    fake_pdf = b"%PDF-1.7 BNP Markets 360 Test PDF"

    class _FakePage:
        url = "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360"

        def query_selector_all(self, _sel):
            return []

        def evaluate(self, _script, arg=None):
            if arg == "/contentportal/api/latest":
                return {
                    "publications": [
                        {
                            "docId": "BNP-99881",
                            "title": "MarFA FX Strategy: EUR/USD Regime Shift",
                            "publishedDate": "2026-12-15T08:30:00Z",
                            "authors": [{"name": "Michael Sneyd"}],
                            "webUrl": "/contentportal/doc/BNP-99881",
                        },
                        {
                            "docId": "BNP-AUD-1",
                            "title": "Markets 360 Podcast",
                            "publishedDate": "2026-12-15T09:00:00Z",
                            "webUrl": "/contentportal/doc/BNP-AUD-1?rt=audio",
                        },
                    ]
                }
            if isinstance(arg, str) and "/contentportal/api/meta?docId=BNP-99881" in arg:
                return {"download": {"pdfUrl": "/contentportal/files/BNP-99881.pdf"}}
            if isinstance(arg, str) and "/contentportal/files/BNP-99881.pdf" in arg:
                return base64.b64encode(fake_pdf).decode("ascii")
            return None

    harvester = BNPParibasHarvester(output_dir=tmp_path / "bnp", recipe_store=store)
    page = _FakePage()
    reps = harvester.discover_reports(page, limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == "BNP-99881"
    assert reps[0].publication_date == "2026-12-15"
    assert reps[0].authors == ["Michael Sneyd"]
    assert reps[0].category == "G10 FX Strategy"

    saved = harvester.download_report(page, reps[0])
    assert saved is not None and saved.read_bytes() == fake_pdf


def test_redact_url_and_recipe_compiler_llm_plus_heuristic_fallback():
    redacted = redact_url(
        "https://research.db.com/api/feed?language=EN&token=SECRET123&contactId=N999&email=a@b.com"
    )
    assert "SECRET123" not in redacted
    assert "N999" not in redacted
    assert "a@b.com" not in redacted
    assert "language=EN" in redacted

    sample_trace = {
        "portal": "db",
        "start_url": "https://research.db.com/Research/",
        "visited_urls": ["https://research.db.com/Research/Home"],
        "json_feeds": [
            {
                "url": "https://research.db.com/api/publications?lang=en",
                "items_path": "$.reports[*]",
                "item_count": 12,
                "sample_items": [
                    {
                        "docId": "DB77661",
                        "headline": "Early Morning Reid: Fed Outlook",
                        "pubDate": "2026-12-15",
                        "reportUrl": "/Research/Document?id=DB77661",
                    }
                ],
            }
        ],
        "json_lookups": [
            {
                "url": "https://research.db.com/api/doc/meta?docId=DB77661",
                "pdf_paths": [{"path": "assets.pdfUrl", "sample_url": "/pdf/DB77661.pdf"}],
            }
        ],
        "pdf_downloads": [{"url": "https://research.db.com/pdf/DB77661.pdf"}],
    }

    # 1. Heuristic fallback when LLM fails
    recipe_h = RecipeCompiler.compile_from_trace(
        "db",
        sample_trace,
        llm_callable=lambda _p: (_ for _ in ()).throw(RuntimeError("llm offline")),
    )
    assert recipe_h.source == "recorded_heuristic"
    assert recipe_h.discovery["strategy"] == "json_feeds"
    assert recipe_h.discovery["fields"]["id"] == "docId"
    assert recipe_h.discovery["fields"]["title"] == "headline"
    assert recipe_h.pdf_resolver["strategy"] == "json_lookup"
    assert "{id}" in recipe_h.pdf_resolver["lookup_url"]
    assert recipe_h.pdf_resolver["pdf_url_path"] == "assets.pdfUrl"

    # 2. LLM compiler path when LLM returns valid JSON
    llm_json = json.dumps(
        {
            "portal": "db",
            "research_url": "https://research.db.com/Research/Home",
            "blocked_url_tokens": ["/login"],
            "discovery": {
                "strategy": "json_feeds",
                "endpoints": ["https://research.db.com/api/publications?lang=en"],
                "items_path": "$.reports[*]",
                "fields": {"id": "docId", "title": "headline", "pub_date": "pubDate"},
            },
            "pdf_resolver": {
                "strategy": "url_template",
                "url_template": "https://research.db.com/pdf/{id}.pdf",
            },
        }
    )
    recipe_llm = RecipeCompiler.compile_from_trace("db", sample_trace, llm_callable=lambda _p: f"```json\n{llm_json}\n```")
    assert recipe_llm.source == "recorded_llm"
    assert recipe_llm.pdf_resolver["strategy"] == "url_template"

    # 3. CLI parser accepts all 6 portals
    for pid in ("jpmm", "citi", "gs", "bnp", "db", "ms"):
        assert teach_cli.build_parser().parse_args(["--portal", pid]).portal == pid

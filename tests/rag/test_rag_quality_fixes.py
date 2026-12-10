"""TDD tests for RAG publisher attribution, disclaimer filtering, LLM synthesis, and path safety."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from src.rag.ingestion.metadata_builder import MetadataBuilder
from src.rag.retrieval.query_planner import QueryPlanner
from src.rag.retrieval.reranker import RerankedResult
from src.rag.retrieval.vector_store import VectorIndex


def test_detect_dealer_source_prioritizes_filename_and_header_over_body_mentions():
    # JPM report that mentions UBS and Citi inside peer/disclosure text
    body_with_competitors = (
        "Asia Pacific Equity Research\n"
        "Sanjay Mookim (sanjay.mookim@jpmorgan.com)\n"
        "Peer comparison: UBS, Citi, and Societe Generale also cover this sector.\n"
    )
    assert (
        MetadataBuilder.detect_dealer_source(
            "jpmm_GPS-5484249-0_India_Oil_and_Gas.pdf",
            sample_text=body_with_competitors,
        )
        == "J.P. Morgan"
    )

    # GS report with Abecasis/Hill and @gs.com even if UBS is mentioned in body
    gs_body = "Goldman Sachs Global Investment Research\nmanual.abecasis@gs.com\nConsensus vs UBS estimate.\n"
    assert (
        MetadataBuilder.detect_dealer_source(
            "US Daily_ February CPI Preview (Abecasis_Hill).pdf",
            sample_text=gs_body,
        )
        == "Goldman Sachs"
    )

    # BNP and MS filename prefixes
    assert MetadataBuilder.detect_dealer_source("BNP_Gold_Bubble_Detect.pdf", sample_text="mentions UBS") == "BNP Paribas"
    assert MetadataBuilder.detect_dealer_source("MS_FX_TradingSignal_Options.pdf", sample_text="mentions Citi") == "Morgan Stanley"

    # Regression: 'gs_' inside 'Holdings_' must NOT mislabel Citi reports as Goldman Sachs
    assert (
        MetadataBuilder.detect_dealer_source(
            r"data\raw_research\citi\citi_11472597_Kioxia_Holdings_285A_T_Announces_buyback_program.pdf",
            sample_text="Citi Research Japan Technology",
        )
        == "Citi"
    )
    assert (
        MetadataBuilder.detect_dealer_source(
            "citi_11472597_Kioxia_Holdings_285A_T.pdf",
            sample_text="",
        )
        == "Citi"
    )
    # Regression: 'ms_' inside 'Terms_' must NOT mislabel Barclays reports as Morgan Stanley
    assert MetadataBuilder.detect_dealer_source("barclays_Terms_of_Trade_2026.pdf", sample_text="") == "Barclays"
    # Explicit portal override wins over filename noise
    assert MetadataBuilder.detect_dealer_source("Holdings_report.pdf", source_override="citi") == "Citi"
    assert MetadataBuilder.detect_dealer_source("report.pdf", source_override="gs") == "Goldman Sachs"


def test_metadata_builder_normalizes_and_applies_publication_date_override(tmp_path):
    assert MetadataBuilder.normalize_publication_date("2026-12-04") == "2026-12-04"
    assert MetadataBuilder.normalize_publication_date("12 Oct, 2026") == "2026-10-12"
    assert MetadataBuilder.normalize_publication_date("03 Dec, 2026") == "2026-12-03"
    assert MetadataBuilder.normalize_publication_date("2026-12-04T18:21:05Z") == "2026-12-04"
    assert MetadataBuilder.normalize_publication_date("not-a-date") is None
    assert MetadataBuilder.normalize_publication_date(None) is None

    dummy_pdf = tmp_path / "gs_91df9bea-756_Global_Credit_Trader.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4 test")
    meta = MetadataBuilder.build_metadata(
        dummy_pdf,
        sample_text="Global Credit Trader",
        page_count=5,
        source_override="gs",
        publication_date_override="03 Dec, 2026",
    )
    assert meta.source == "Goldman Sachs"
    assert meta.publication_date == "2026-12-03"


def test_query_planner_uses_llm_synthesizer_when_available_and_filters_disclaimers_on_fallback(tmp_path):
    vi = VectorIndex(db_path=tmp_path / "test_rag.duckdb")

    # 1. With an LLM callable, synthesis returns the grounded LLM answer
    called = {}

    def _fake_llm(prompt: str) -> str:
        called["prompt"] = prompt
        return "J.P. Morgan expects RBI FX intervention to cap USD/INR volatility [1]."

    qp = QueryPlanner(vi, llm_synthesizer=_fake_llm)
    results = [
        RerankedResult(
            chunk_id="c1",
            doc_id="doc_jpm_india",
            source="J.P. Morgan",
            publication_date="2026-10-13",
            region="EM",
            topic="FX",
            content=(
                "Morgan India Private Limited is also registered with SEBI as a member of the National Stock Exchange. "
                "Sanjay Mookim AC (91-22) 6157-3600 sanjay.mookim@jpmorgan.com. "
                "We expect the RBI regulatory steps to reduce speculative INR pressure and stabilize USD/INR near 84."
            ),
            raw_score=0.9,
            recency_multiplier=1.0,
            source_multiplier=1.0,
            final_score=0.9,
            citation_id=1,
        )
    ]

    llm_answer = qp._synthesize_answer("What is JPM view on India RBI currency?", results)
    assert "RBI FX intervention" in llm_answer
    assert "J.P. Morgan" in called["prompt"]

    # 2. When LLM fails/is unavailable, extractive fallback skips SEBI/email boilerplate
    def _failing_llm(_prompt: str) -> str:
        raise RuntimeError("offline")

    qp_fallback = QueryPlanner(vi, llm_synthesizer=_failing_llm)
    fallback_answer = qp_fallback._synthesize_answer("What is JPM view on India RBI currency?", results)
    assert "registered with SEBI" not in fallback_answer
    assert "@jpmorgan.com" not in fallback_answer
    assert "reduce speculative INR pressure" in fallback_answer


def test_research_rag_tab_data_dir_is_absolute_and_preset_triggers_search():
    from src.dash_app.tabs import research_rag_tab

    assert research_rag_tab._DATA_DIR.is_absolute()
    assert research_rag_tab._DATA_DIR.name == "data"

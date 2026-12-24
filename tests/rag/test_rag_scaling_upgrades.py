"""Tests for the 3 RAG scaling upgrades: metadata-only charts, DuckDB sidecars, inverted HybridSearch."""
from __future__ import annotations

import json
from pathlib import Path

import fitz
import pytest

from src.rag.ingestion.chart_extractor import ChartExtractor
from src.rag.retrieval.hybrid_search import HybridSearchEngine
from src.rag.retrieval.vector_store import IndexedChunk, VectorIndex
from src.rag.synthesis.macro_themes import MacroThemesAggregator
from src.rag.synthesis.sidecar_store import SidecarStore
from src.rag.synthesis.topical_digest import TopicalDigestAggregator


def _make_pdf_with_images(pdf_path: Path) -> None:
    """Create a 4-page PDF with 1 repeated logo (all 4 pages) + 1 unique chart on page 2."""
    from PIL import Image
    import io

    logo_buf = io.BytesIO()
    Image.new("RGB", (300, 200), color=(20, 40, 80)).save(logo_buf, format="PNG")
    logo_bytes = logo_buf.getvalue()

    chart_buf = io.BytesIO()
    Image.new("RGB", (600, 360), color=(220, 80, 40)).save(chart_buf, format="PNG")
    chart_bytes = chart_buf.getvalue()

    doc = fitz.open()
    for pno in range(4):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 72), f"Macro Strategy Report Page {pno + 1}")
        # Insert the exact same logo XObject on all 4 pages (should be filtered as repeated logo)
        page.insert_image(fitz.Rect(20, 20, 120, 80), stream=logo_bytes)
        if pno == 1:
            page.insert_image(fitz.Rect(60, 140, 540, 440), stream=chart_bytes)
    doc.save(str(pdf_path))
    doc.close()


def test_chart_extractor_default_metadata_only_and_deduplicates_logos(tmp_path):
    pdf_path = tmp_path / "sample_macro.pdf"
    _make_pdf_with_images(pdf_path)

    art_dir = tmp_path / "_artifacts"
    extractor = ChartExtractor(artifacts_base_dir=art_dir)
    assert extractor.save_images is False

    charts = extractor.extract_from_pdf(pdf_path, output_subfolder="sample_macro")
    # Repeated 4-page logo must be excluded; unique page-2 chart captured with real bbox
    assert len(charts) == 1
    assert charts[0].page_number == 2
    assert charts[0].image_path == ""
    assert charts[0].width == 600 and charts[0].height == 360
    assert not list(tmp_path.rglob("*.png")), "No PNGs should be dumped in default metadata-only mode"

    # On-demand renderer still works whenever explicitly requested
    png_bytes = ChartExtractor.render_page_exhibit(pdf_path, page_number=2, bbox=charts[0].bbox)
    assert png_bytes is not None and png_bytes[:8] == b"\x89PNG\r\n\x1a\n"


def test_sidecar_store_duckdb_backing_and_window_batch_reads(tmp_path):
    proc = tmp_path / "processed"
    db_file = tmp_path / "db" / "research_rag.duckdb"
    store = SidecarStore(processed_root=proc, db_path=db_file)

    sidecar_1 = {
        "metadata": {
            "doc_id": "doc_gs_cpi_1",
            "doc_name": "gs_cpi_note",
            "source": "Goldman Sachs",
            "publication_date": "2026-12-23",
            "region": "US",
            "topic": "Inflation",
        },
        "charts": [],
        "chunks": [{"chunk_id": "c1", "content": "US Core CPI shelter disinflation and FOMC policy divergence."}],
    }
    sidecar_2 = {
        "metadata": {
            "doc_id": "doc_bnp_fx_2",
            "doc_name": "bnp_fx_vol",
            "source": "BNP Paribas",
            "publication_date": "2026-12-22",
            "region": "Euro",
            "topic": "Volatility",
        },
        "charts": [],
        "chunks": [{"chunk_id": "c2", "content": "EURUSD FX volatility skew and USDJPY carry trade intervention risk."}],
    }
    store.save_sidecar("gs_cpi_note", sidecar_1)
    store.save_sidecar("bnp_fx_vol", sidecar_2)

    # Fresh SidecarStore instance reads directly from DuckDB `sidecars` table
    reader = SidecarStore(processed_root=proc, db_path=db_file)
    docs = reader.list_documents()
    assert len(docs) == 2
    assert docs[0]["doc_id"] == "doc_gs_cpi_1"

    fetched = reader.get_document("doc_bnp_fx_2")
    assert fetched is not None and fetched["metadata"]["source"] == "BNP Paribas"

    batch = reader.load_documents_for_window(cutoff_date="2026-12-23")
    assert len(batch) == 1 and batch[0][0]["doc_id"] == "doc_gs_cpi_1"

    # MacroThemesAggregator & TopicalDigestAggregator consume batch seamlessly
    themes = MacroThemesAggregator(reader).build_themes_digest(window_days=10)
    assert len(themes) == 18
    clusters = TopicalDigestAggregator(reader).generate_digest(timeframe="1w")
    assert len(clusters) >= 1


def test_inverted_hybrid_search_lexical_subword_phrase_and_dense(tmp_path):
    idx = VectorIndex(db_path=tmp_path / "vec.duckdb")
    idx.insert_chunks([
        IndexedChunk(
            chunk_id="c1",
            doc_id="doc_rates",
            source="J.P. Morgan",
            publication_date="2026-12-22",
            region="US",
            topic="Rates",
            content="Recommend 2s10s curve steepeners as Treasury refunding supply lifts term premium.",
            embedding=[1.0, 0.0, 0.0, 0.0],
        ),
        IndexedChunk(
            chunk_id="c2",
            doc_id="doc_fx",
            source="BNP Paribas",
            publication_date="2026-12-22",
            region="Asia",
            topic="FX",
            content="Singapore MAS S$NEER band slope steady while Korea NPS overseas equity flows weigh on KRW.",
            embedding=[0.0, 1.0, 0.0, 0.0],
        ),
    ])

    hs = HybridSearchEngine(idx)
    # Morphological subword match: singular 'steepener' finds plural 'steepeners'
    hits = hs.search("curve steepener refunding", top_k=5, use_embeddings=False)
    assert len(hits) >= 1
    assert hits[0].chunk_id == "c1"

    # Dense vector cosine path works when embeddings match even with non-overlapping query text
    vec_hits = hs.search("completely unrelated words", top_k=5, query_embedding=[0.0, 1.0, 0.0, 0.0])
    assert len(vec_hits) >= 1
    assert vec_hits[0].chunk_id == "c2"
    assert vec_hits[0].vector_rank == 1
    idx.close()

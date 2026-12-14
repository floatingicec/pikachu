"""Unit & integration tests for Milestone 4 (Pillar 4): RAG Information Capture & Cross-Workflow Wiring."""

from __future__ import annotations

import json
from pathlib import Path
import time

import duckdb
import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.analytics.lead_lag.macro_panel import UnifiedMacroPanel
from src.dash_app.tabs import cta_analysis_tab, research_rag_tab
from src.data.access.types import DataStatus
from src.rag.ingestion.collectors.bloomberg_commentary import BloombergCommentaryCollector
from src.rag.ingestion.collectors.google_trends_collector import (
    DEFAULT_MACRO_BASKETS,
    GoogleTrendsCollector,
)
from src.rag.retrieval.hybrid_search import HybridSearchEngine, query_workflow_context
from src.rag.retrieval.vector_store import IndexedChunk, VectorIndex
from src.rag.synthesis.sidecar_store import SidecarStore
from src.risk.cta_multi_dealer_engine import load_rag_dealer_cta_overrides


REPO_ROOT = Path(__file__).resolve().parents[2]
LIVE_RAG_DB = REPO_ROOT / "data" / "db" / "research_rag.duckdb"


def test_bloomberg_commentary_dedup_and_pillar3_cta_roundtrip(tmp_path: Path):
    data_root = tmp_path / "data"
    bbg_inbox = data_root / "inbox" / "bloomberg"
    res_inbox = data_root / "inbox" / "research"
    bbg_inbox.mkdir(parents=True, exist_ok=True)
    res_inbox.mkdir(parents=True, exist_ok=True)

    (bbg_inbox / "barclays_cta.txt").write_text(
        "Barclays CTA desk notes SPX is crowded long at the 94th percentile with flip trigger at 5850.\n"
        "Goldman Sachs reports EURUSD is max short with reversal level around 1.0720.\n",
        encoding="utf-8",
    )
    (res_inbox / "bofa_gold.md").write_text(
        "# BofA Metals Flow\nBofA estimates systematic funds hold modest long Gold exposure.\n",
        encoding="utf-8",
    )
    (bbg_inbox / "desk_note.eml").write_text(
        "Subject: MLIV Morning Macro Brief\nFrom: mliv@bloomberg.net\nDate: Mon, 14 Dec 2026 08:00:00 +0000\n\n"
        "UBS Q-Series trend positioning remains net long USDJPY ahead of BoJ.\n",
        encoding="utf-8",
    )

    vi = VectorIndex(db_path=data_root / "db" / "research_rag.duckdb")
    ss = SidecarStore(processed_root=data_root / "processed")
    try:
        collector = BloombergCommentaryCollector(
            inbox_dir=bbg_inbox,
            research_inbox_dir=res_inbox,
            data_root=data_root,
            vector_index=vi,
            sidecar_store=ss,
        )
        scan1 = collector.scan_inbox()
        assert scan1["scanned"] == 3
        assert scan1["ingested"] == 3
        assert scan1["skipped_duplicate"] == 0
        assert scan1["errors"] == []

        # Second scan must deduplicate via SHA-256
        scan2 = collector.scan_inbox()
        assert scan2["ingested"] == 0
        assert scan2["skipped_duplicate"] == 3

        # Pillar 3 round-trip verification
        overrides = load_rag_dealer_cta_overrides(processed_root=data_root / "processed")
        assert "SPX Index" in overrides
        assert any(m["dealer"] == "Barclays" and m["signal"] > 0.5 for m in overrides["SPX Index"])
        assert "EURUSD Curncy" in overrides
        assert any(m["dealer"] == "Goldman Sachs" and m["signal"] < -0.5 for m in overrides["EURUSD Curncy"])
        assert "GC1 Comdty" in overrides
        assert any(m["dealer"] == "BofA" and m["signal"] > 0.0 for m in overrides["GC1 Comdty"])
    finally:
        vi.close()


def test_google_trends_csv_lkg_fail_closed_and_pillar2_roundtrip(tmp_path: Path):
    data_root = tmp_path / "data"
    cache_dir = data_root / "cache" / "google_trends"
    inbox_dir = data_root / "inbox" / "google_trends"
    inbox_dir.mkdir(parents=True, exist_ok=True)

    # Create standard Google Trends exported CSV with 65 weeks and '<1' sentinel
    dates = pd.date_range("2025-09-07", periods=65, freq="W-SUN")
    lines = ["Category: All categories", "", "Week,recession: (Worldwide),layoffs: (Worldwide)"]
    for i, d in enumerate(dates):
        v1 = "<1" if i == 0 else str(25 + (i % 15) + (35 if i >= 60 else 0))
        v2 = str(20 + (i % 10) + (30 if i >= 60 else 0))
        lines.append(f"{d.strftime('%Y-%m-%d')},{v1},{v2}")
    csv_path = inbox_dir / "US_RECESSION.csv"
    csv_path.write_text("\n".join(lines), encoding="utf-8")

    vi = VectorIndex(db_path=data_root / "db" / "research_rag.duckdb")
    ss = SidecarStore(processed_root=data_root / "processed")
    try:
        gt = GoogleTrendsCollector(
            cache_dir=cache_dir,
            inbox_dir=inbox_dir,
            data_root=data_root,
            vector_index=vi,
            sidecar_store=ss,
        )
        assert len(DEFAULT_MACRO_BASKETS) == 7

        df = gt.import_csv_export(csv_path, "US_RECESSION")
        assert len(df) == 65
        assert float(df["recession"].iloc[0]) == pytest.approx(0.5)
        assert "composite" in df.columns
        assert (cache_dir / "US_RECESSION.parquet").exists()

        surges = gt.compute_trend_surges(df, window=52)
        assert not surges.empty
        assert float(surges.loc[surges["series"] == "composite", "z_score_52w"].iloc[0]) > 1.0

        # Publish narratives into RAG idempotently
        pub1 = gt.publish_trend_narratives_to_rag()
        assert pub1["baskets"] == 1 and pub1["ingested"] == 1
        pub2 = gt.publish_trend_narratives_to_rag()
        assert pub2["ingested"] == 0 and pub2["skipped_duplicate"] == 1

        # Uncached offline fetch MUST fail closed with DataStatus.UNAVAILABLE (Zero-Mock)
        uncached = gt.fetch_basket("FED_RATES", allow_network=False)
        assert uncached["data_status"] == DataStatus.UNAVAILABLE
        assert uncached["df"].empty

        # Pillar 2 UnifiedMacroPanel round-trip discovery
        ump = UnifiedMacroPanel(google_trends_dir=cache_dir)
        gt_specs = [k for k in ump.discover_catalog().keys() if str(k).startswith("GT_US_RECESSION_")]
        assert len(gt_specs) >= 3
    finally:
        vi.close()


def test_vector_index_embedding_migration_3way_rrf_and_live_corpus(tmp_path: Path):
    # 1. Create a legacy DuckDB without `embedding` column to verify safe schema migration
    db_file = tmp_path / "legacy_rag.duckdb"
    con = duckdb.connect(str(db_file))
    con.execute(
        """
        CREATE TABLE chunks (
            chunk_id VARCHAR PRIMARY KEY,
            doc_id VARCHAR,
            source VARCHAR,
            publication_date VARCHAR,
            region VARCHAR,
            topic VARCHAR,
            content VARCHAR,
            author VARCHAR,
            metadata_json VARCHAR
        )
        """
    )
    con.close()

    vi = VectorIndex(db_path=db_file)
    try:
        c1 = IndexedChunk(
            chunk_id="c1",
            doc_id="d1",
            source="Desk",
            publication_date="2026-12-10",
            region="Global",
            topic="FX",
            content="EURUSD carry basket volatility and spot return analysis.",
            embedding=[1.0, 0.0, 0.0],
        )
        c2 = IndexedChunk(
            chunk_id="c2",
            doc_id="d2",
            source="Desk",
            publication_date="2026-12-10",
            region="Global",
            topic="FX",
            content="EURUSD carry basket spot analysis.",
            embedding=[0.0, 1.0, 0.0],
        )
        c3 = IndexedChunk(
            chunk_id="c3",
            doc_id="d3",
            source="Desk",
            publication_date="2026-12-10",
            region="Global",
            topic="Macro",
            content="Unrelated lexical wording with high semantic alignment.",
            embedding=[0.0, 0.99, 0.05],
        )
        vi.insert_chunks([c1, c2, c3])

        # Backward compatibility without query_embedding (pure 2-way lexical RRF)
        engine = HybridSearchEngine(vi)
        res_lex = engine.search("EURUSD carry basket volatility", top_k=3)
        assert res_lex[0].chunk_id == "c1"

        # 3-way RRF with query_embedding aligned to c2/c3 boosts c2 above c1
        res_vec = engine.search("EURUSD carry basket volatility", top_k=3, query_embedding=[0.0, 1.0, 0.0])
        assert res_vec[0].chunk_id == "c2"
        assert res_vec[0].vector_rank == 1
        assert any(r.chunk_id == "c3" for r in res_vec)
    finally:
        vi.close()

    # 2. Live seeded research_rag.duckdb check
    assert LIVE_RAG_DB.exists()
    live_hits = query_workflow_context("UBS CTA momentum volatility scaling", top_k=4, db_path=LIVE_RAG_DB)
    assert len(live_hits) >= 1
    assert any("UBS" in str(h.get("source", "")) for h in live_hits)


def test_info_capture_hub_and_cta_rag_context_ui_strict_json(tmp_path: Path):
    # 1. Fast cold layouts (< 20 ms)
    t0 = time.perf_counter()
    rag_lay = research_rag_tab.layout()
    rag_ms = (time.perf_counter() - t0) * 1000.0
    assert rag_ms < 20.0, f"research_rag_tab.layout() took {rag_ms:.2f} ms (>= 20 ms)"
    rag_js = json.dumps(rag_lay, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "tab-info-capture" in rag_js

    t1 = time.perf_counter()
    cta_lay = cta_analysis_tab.layout()
    cta_ms = (time.perf_counter() - t1) * 1000.0
    assert cta_ms < 20.0, f"cta_analysis_tab.layout() took {cta_ms:.2f} ms (>= 20 ms)"
    assert json.dumps(cta_lay, cls=PlotlyJSONEncoder, allow_nan=False)

    # 2. Information Capture Hub renders cleanly (both uncached & live data root)
    hub_empty = research_rag_tab._render_info_capture_hub(data_root=tmp_path)
    hub_empty_js = json.dumps(hub_empty, cls=PlotlyJSONEncoder, allow_nan=False)
    for req_id in (
        "rag-capture-kpis",
        "rag-bbg-title",
        "rag-bbg-source",
        "rag-bbg-body",
        "rag-bbg-ingest-btn",
        "rag-bbg-scan-btn",
        "rag-gtrends-basket",
        "rag-gtrends-fetch-btn",
        "rag-gtrends-publish-btn",
        "rag-gtrends-chart",
    ):
        assert req_id in hub_empty_js
    assert "DataStatus.UNAVAILABLE" in hub_empty_js

    # 3. CTA RAG Context Card renders cleanly both on live DB and missing DB
    card_live = cta_analysis_tab._build_rag_cta_context_card(db_path=LIVE_RAG_DB)
    card_live_js = json.dumps(card_live, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "cta-rag-context-card" in card_live_js
    assert "UBS" in card_live_js or "CTA" in card_live_js

    card_empty = cta_analysis_tab._build_rag_cta_context_card(db_path=tmp_path / "missing.duckdb")
    card_empty_js = json.dumps(card_empty, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "cta-rag-context-card" in card_empty_js
    assert "Information Capture Hub" in card_empty_js

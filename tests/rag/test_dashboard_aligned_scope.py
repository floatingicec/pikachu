"""
Tests verifying that RAG harvester rules, metadata classification, query planning,
and rolling macro themes are aligned with the dashboard's full investment scope.
"""

from datetime import datetime, timedelta, timezone
import json

import pytest

from src.rag.ingestion.metadata_builder import MetadataBuilder
from src.rag.ingestion.rules_engine import HarvesterRulesEngine
from src.rag.retrieval.query_planner import QueryPlanner
from src.rag.retrieval.vector_store import VectorIndex
from src.rag.synthesis.macro_themes import CORE_MACRO_THEMES, MacroThemesAggregator
from src.rag.synthesis.sidecar_store import SidecarStore


def test_production_rules_cover_all_8_portals_and_dashboard_scope():
    engine = HarvesterRulesEngine()
    expected_portals = {"jpmm", "citi", "gs", "bnp", "db", "ms", "ubs", "vanda"}
    assert expected_portals.issubset(set(engine.list_enabled_portals()))

    for pid in expected_portals:
        cfg = engine.get_portal_config(pid)
        assert cfg is not None
        assert cfg.max_search_queries == 5
        assert len(cfg.keyword_watchlist) >= 35
        cat_set = {c.lower() for c in cfg.categories}
        assert any("commodit" in c for c in cat_set), f"{pid} missing Commodities category"
        assert any("volatil" in c for c in cat_set), f"{pid} missing Volatility category"
        assert any("equit" in c for c in cat_set), f"{pid} missing Equity category"

    # Verify Asia/rates-RV/positioning/strategy terms on major dealer watchlists
    for pid in ("jpmm", "citi", "gs", "bnp", "db", "ms", "ubs"):
        kws = {k.lower() for k in engine.get_portal_config(pid).keyword_watchlist}
        for must_have in (
            "sora", "s$neer", "ktb", "usdkrw", "rbi", "cfets", "xccy", "cta", "nfp", "gold", "tariff",
            "macro strategy", "cross-asset strategy", "asset allocation", "equity risk premium", "stock-bond correlation",
        ):
            assert must_have in kws, f"{pid} missing keyword '{must_have}'"


def test_should_harvest_acronym_boundary_and_tags_summary(tmp_path):
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        browser:
          default_channel: "chrome"
        gs:
          enabled: true
          author_watchlist: []
          keyword_watchlist: ["FX", "QT", "AI", "SORA", "XCCY"]
          categories: ["Rates"]
          max_lookback_days: 7
        """,
        encoding="utf-8",
    )
    engine = HarvesterRulesEngine(config_path=rules_file)
    recent = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")

    # Short acronym false positives must be blocked
    assert not engine.should_harvest("gs", title="Details of European Retail", authors=[], category="Other", pub_date=recent)
    assert not engine.should_harvest("gs", title="Containing Market Noise", authors=[], category="Other", pub_date=recent)

    # Exact acronym hits must match
    assert engine.should_harvest("gs", title="Global FX Weekly", authors=[], category="Other", pub_date=recent)
    assert engine.should_harvest("gs", title="QT runoff and reserve scarcity", authors=[], category="Other", pub_date=recent)

    # Tags and summary metadata must also trigger keyword matching
    assert engine.should_harvest(
        "gs",
        title="Weekly Asian Markets Note",
        authors=[],
        category="Other",
        pub_date=recent,
        tags=["Rates", "SORA"],
    )
    assert engine.should_harvest(
        "gs",
        title="Funding Desk Wrap",
        authors=[],
        category="Other",
        pub_date=recent,
        summary="Focus on USDKRW XCCY basis dislocations after quarter-end.",
    )


@pytest.mark.parametrize(
    ("text", "expected_region", "expected_topic"),
    [
        ("MAS policy S$NEER slope and Singapore SORA interbank liquidity", "Asia", "Money Markets"),
        ("Korea BPM6 balance of payments, NPS overseas flows and USDKRW", "Asia", "Balance of Payments"),
        ("India RBI MIBOR TREPS liquidity and IGB FAR inflows", "Asia", "Money Markets"),
        ("China PBoC RRR cut, CFETS fixing and CNH liquidity", "China", "Monetary Policy"),
        ("USDKRW cross-currency basis XCCY and futures basis CTD box trade", "Asia", "Relative Value"),
        ("EURUSD FX volatility skew, risk reversal and gamma surface", "Euro", "Volatility"),
        ("CTA trend following, CFTC COT crowding and VandaTrack retail flows", "Global", "Positioning & Flows"),
        ("WTI Brent crude oil, OPEC, gold and copper inventory balance", "Global", "Commodities"),
        ("US Nonfarm Payrolls NFP nowcast, JOLTS and wage growth outlook", "US", "Economics"),
        ("S&P 500 earnings EPS, AI capex and semiconductor factor rotation", "US", "Equities"),
        ("Global macro strategy, cross-asset tactical allocation, equity risk premium and cyclicals vs defensives", "Global", "Strategy"),
        ("US-China tariffs, geopolitical fragmentation and export controls", "China", "Geopolitics"),
        ("Bitcoin and Ethereum crypto digital assets institutional flows", "Global", "Crypto & Digital Assets"),
    ],
)
def test_metadata_and_query_planner_share_expanded_taxonomy(tmp_path, text, expected_region, expected_topic):
    reg = MetadataBuilder.detect_region(text)
    top = MetadataBuilder.detect_topic(text)
    assert reg == expected_region
    assert top == expected_topic

    planner = QueryPlanner(vector_index=VectorIndex(db_path=tmp_path / "vec.duckdb"))
    plan = planner.plan_query(text)
    if expected_region != "Global":
        assert plan.detected_region == expected_region
    assert plan.detected_topic == expected_topic


def test_expanded_macro_themes_count_and_honest_mentions(tmp_path):
    assert len(CORE_MACRO_THEMES) == 18
    store = SidecarStore(processed_root=tmp_path / "processed")
    doc_dir = tmp_path / "processed" / "vanda_doc1"
    doc_dir.mkdir(parents=True)
    today = datetime.now().strftime("%Y-%m-%d")
    sidecar = {
        "metadata": {
            "doc_id": "vanda_doc1",
            "doc_name": "vanda_doc1",
            "source": "Vanda Research",
            "publication_date": today,
            "region": "Asia",
            "topic": "Positioning & Flows",
        },
        "chunks": [
            {
                "chunk_id": "c1",
                "content": (
                    "CTA positioning and retail flow crowding surged in semiconductors; "
                    "Singapore S$NEER and SORA liquidity remained resilient with inflow tailwinds. "
                    "Our cross-asset macro strategy stays overweight equities on falling real yields and improving market breadth."
                ),
            }
        ],
    }
    (doc_dir / "vanda_doc1_sidecar.json").write_text(json.dumps(sidecar), encoding="utf-8")

    agg = MacroThemesAggregator(store)
    digests = agg.build_themes_digest(window_days=10)
    by_name = {d.theme_name: d for d in digests}

    assert by_name["CTA Trend Positioning, CFTC Crowding & Retail Flows"].mention_count == 1
    assert by_name["Singapore MAS S$NEER Policy & SORA Interbank Liquidity"].mention_count == 1
    assert by_name["Cross-Asset Strategy, Tactical Allocation & Top Macro Trades"].mention_count == 1
    assert by_name["Macro-to-Equity Strategy: ERP, Real Yields, Breadth & Regional Allocation"].mention_count == 1
    # Unmentioned theme must honestly report 0 rather than a fabricated 1
    assert by_name["India RBI Liquidity (MIBOR/TREPS), IGB & FAR Inflows"].mention_count == 0
    assert by_name["India RBI Liquidity (MIBOR/TREPS), IGB & FAR Inflows"].dealers_contributing == []


def test_macro_equity_strategy_extraction_trade_normalizer_and_personas():
    from src.rag.extractors.report_extractor import ReportExtractor
    from src.rag.extractors.trade_normalizer import TradeNormalizer
    from src.rag.ingestion.metadata_builder import DocumentMetadata
    from src.rag.ingestion.parser import ParsedDocument
    from src.rag.schemas.strategists import STRATEGIST_REGISTRY, detect_strategist_from_text

    # Strategist personas for Macro & Equity Strategy
    for sid in ("gs_kostin", "gs_mueller_glissmann", "ms_wilson", "jpm_matejka", "db_chadha", "ubs_baweja"):
        assert sid in STRATEGIST_REGISTRY
        assert STRATEGIST_REGISTRY[sid].topic == "Strategy"
    assert detect_strategist_from_text("David Kostin S&P 500 equity strategy").id == "gs_kostin"
    assert detect_strategist_from_text("Michael Wilson Weekly Warm-up earnings revisions").id == "ms_wilson"

    # Equity strategy trade normalization & DAO symbol compilation
    t_spx = TradeNormalizer.normalize_trade_text("Overweight S&P 500 (SPX) at 5850 targeting 6300 stop 5600")
    assert t_spx.asset_class == "Equities"
    assert t_spx.dao_symbols == ["SPX Index"]
    assert t_spx.direction == "long"
    assert t_spx.entry == 5850.0 and t_spx.target == 6300.0 and t_spx.stop == 5600.0

    t_sx5e = TradeNormalizer.normalize_trade_text("Underweight Euro Stoxx 50 SX5E on tariff headwinds")
    assert t_sx5e.asset_class == "Equities"
    assert t_sx5e.dao_symbols == ["SX5E Index"]
    assert t_sx5e.direction == "short" and t_sx5e.sign == -1

    # 6th pillar: strategy_summary extracted cleanly
    doc = ParsedDocument(
        metadata=DocumentMetadata(
            doc_id="gs_strat_1",
            doc_name="GS_Cross_Asset_Macro_Equity_Strategy",
            file_path="gs_strat_1.pdf",
            source="Goldman Sachs",
            authors="Christian Mueller-Glissmann",
            publication_date="2026-12-23",
            region="Global",
            topic="Strategy",
            file_size_bytes=1024,
            page_count=4,
        ),
        markdown_content=(
            "Cross-asset macro strategy remains overweight equities as real yields stabilize and earnings breadth improves. "
            "Overweight S&P 500 at 5850 targeting 6300 stop 5600 on resilient AI capex and equity risk premium support."
        ),
        chunks=[],
        charts=[],
        markdown_path="gs_strat_1.md",
        sidecar_path="gs_strat_1_sidecar.json",
    )
    ext = ReportExtractor.extract(doc)
    assert ext.strategy_summary is not None
    assert len(ext.strategy_summary.key_points) >= 1
    assert any("S&P 500" in tr for tr in (ext.trade_recommendations or []))

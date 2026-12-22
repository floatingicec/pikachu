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

    # Verify Asia/rates-RV/positioning terms on major dealer watchlists
    for pid in ("jpmm", "citi", "gs", "bnp", "db", "ms", "ubs"):
        kws = {k.lower() for k in engine.get_portal_config(pid).keyword_watchlist}
        for must_have in ("sora", "s$neer", "ktb", "usdkrw", "rbi", "cfets", "xccy", "cta", "nfp", "gold", "tariff"):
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
    assert len(CORE_MACRO_THEMES) == 16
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
                "content": "CTA positioning and retail flow crowding surged in semiconductors; Singapore S$NEER and SORA liquidity remained resilient with inflow tailwinds.",
            }
        ],
    }
    (doc_dir / "vanda_doc1_sidecar.json").write_text(json.dumps(sidecar), encoding="utf-8")

    agg = MacroThemesAggregator(store)
    digests = agg.build_themes_digest(window_days=10)
    by_name = {d.theme_name: d for d in digests}

    assert by_name["CTA Trend Positioning, CFTC Crowding & Retail Flows"].mention_count == 1
    assert by_name["Singapore MAS S$NEER Policy & SORA Interbank Liquidity"].mention_count == 1
    # Unmentioned theme must honestly report 0 rather than a fabricated 1
    assert by_name["India RBI Liquidity (MIBOR/TREPS), IGB & FAR Inflows"].mention_count == 0
    assert by_name["India RBI Liquidity (MIBOR/TREPS), IGB & FAR Inflows"].dealers_contributing == []

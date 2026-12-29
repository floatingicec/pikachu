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
        assert cfg.max_search_queries >= 5
        assert len(cfg.keyword_watchlist) >= 35
        cat_set = {c.lower() for c in cfg.categories}
        assert any("commodit" in c for c in cat_set), f"{pid} missing Commodities category"
        assert any("volatil" in c for c in cat_set), f"{pid} missing Volatility category"
        assert any("equit" in c for c in cat_set), f"{pid} missing Equity category"

    # Verify Asia/rates-RV/positioning/strategy terms on major dealer watchlists
    for pid in ("jpmm", "citi", "gs", "bnp", "db", "ms", "ubs"):
        cfg = engine.get_portal_config(pid)
        assert cfg.exclude_single_stock is True
        kws = {k.lower() for k in cfg.keyword_watchlist}
        for must_have in (
            "sora", "s$neer", "ktb", "usdkrw", "rbi", "cfets", "xccy", "cta", "nfp", "gold", "tariff",
            "macro strategy", "cross-asset strategy", "asset allocation", "equity risk premium", "stock-bond correlation",
        ):
            assert must_have in kws, f"{pid} missing keyword '{must_have}'"


def test_single_stock_exclusion_gate_blocks_company_notes_and_keeps_macro_equities(tmp_path):
    from src.rag.ingestion.rules_engine import is_single_stock_research

    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        browser:
          default_channel: "chrome"
        gs:
          enabled: true
          exclude_single_stock: true
          author_watchlist: []
          keyword_watchlist: ["AI Capex", "Semiconductors", "Equity Strategy", "Macro Strategy", "S&P 500"]
          categories: ["Equity Strategy", "Economic Research", "Macro Strategy"]
          max_lookback_days: 180
        """,
        encoding="utf-8",
    )
    engine = HarvesterRulesEngine(config_path=rules_file)
    recent = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")

    # Single-stock company notes (non-AI) MUST be rejected
    single_stock_titles = [
        "Walt Disney Co. (DIS): F1Q27 preview: Experiences and Entertainment to drive growth",
        "Arcutis Biotherapeutics Inc. (ARQT): ZORYVE Patent Litigation Resumes",
        "UBS Fast Take: DraftKings Inc - NFL Week 15",
        "First Read: Praxis Precision Medicines Inc",
        "China Overseas Grand Oceans (0081.HK): Model Update",
        "Cars.com Inc (CARS) to be acquired by COF for $17/share (Neutral)",
        "Costco Wholesale: A COSTmas Story (COST) 1Q27 Review",
        "Nike Inc (NKE.N): Updating Estimates After Earnings",
        "Viatris Inc. (VTRS): Fast-acting meloxicam approved for moderate-to-severe acute pain",
    ]
    for title in single_stock_titles:
        assert is_single_stock_research(title), f"Expected single-stock rejection for: {title}"
        assert not engine.should_harvest("gs", title=title, authors=[], category="Equity", pub_date=recent)
        assert not engine.should_harvest("gs", title=title, authors=[], category="Equity Strategy", pub_date=recent)

    # 5-Layer AI Cake bellwether single stocks MUST be preserved & approved
    from src.rag.ingestion.rules_engine import is_ai_chain_bellwether
    ai_cake_titles = [
        "NVIDIA Corp (NVDA): Blackwell rack shipments and hyperscaler capex cycle",
        "Alphabet Inc. (GOOG): Cloud AI monetization and TPU infrastructure",
        "Microsoft Corp (MSFT): Azure AI capacity and capex trajectory",
        "Oracle Corp (ORCL): OCI AI cluster backlog and Stargate buildout",
        "Space Exploration Technologies Corp. (SPCX): First Full Recovery of Starship",
        "Micron Technology Inc (MU.O): Model Update Post 10-Q on HBM demand",
        "Kioxia Holdings (285A.T): Announces buyback program and NAND capex",
        "Innolight (300308.SZ/3308.HK): 800G/1.6T optical transceiver orders",
        "Vertiv Holdings (VRT): Data center liquid cooling backlog update",
        "Constellation Energy (CEG): Nuclear PPA pricing for AI data centers",
        "TSMC (2330.TW): CoWoS advanced packaging expansion for 2027",
        "Palantir Technologies (PLTR): Enterprise AIP adoption",
    ]
    for title in ai_cake_titles:
        assert is_ai_chain_bellwether(title), f"Expected AI 5-Layer Cake match for: {title}"
        assert not is_single_stock_research(title), f"AI bellwether wrongly flagged as non-macro single stock: {title}"
        assert engine.should_harvest("gs", title=title, authors=[], category="Equity", pub_date=recent)

    # Bare category 'Equity' or 'Research' must NOT match 'Equity Strategy' / 'Economic Research'
    assert not engine.should_harvest("gs", title="Generic Company Flash", authors=[], category="Equity", pub_date=recent)
    assert not engine.should_harvest("gs", title="Generic Company Flash", authors=[], category="Research", pub_date=recent)

    # Macro-linked equity strategy & cross-asset notes MUST be kept
    macro_equity_titles = [
        "US Equity Strategy Weekly Warm-up: S&P 500 Valuation and Real Yields",
        "J.P. Morgan Equity Strategy December Chartbook",
        "Strategy in Style: Europe Portfolio Passport",
        "BNP Paribas US Tactical Equity Indicator - Update 24 December 2026",
        "US Economics Analyst: Tracking AI Price Pressures",
        "Global Macro Commentary: BoJ Hikes to Three-Decade High",
        "Buy the Dip: Core Holdings Amid Broader Market Uncertainty",
    ]
    for title in macro_equity_titles:
        assert not is_single_stock_research(title), f"Unexpected single-stock flag on macro title: {title}"
    assert engine.should_harvest(
        "gs",
        title="US Equity Strategy Weekly Warm-up: S&P 500 Valuation and Real Yields",
        authors=[],
        category="Equity Strategy",
        pub_date=recent,
    )


def test_relevance_scorer_blocks_micro_noise_and_ranks_top_k_candidates(tmp_path):
    from unittest.mock import MagicMock
    from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport
    from src.rag.ingestion.manifest_store import ManifestStore
    from src.rag.ingestion.rules_engine import score_report_relevance

    # High-relevance macro, FX, strategy & AI-5-layer titles score >= 50
    for good in (
        "US Economics Analyst: 10 Questions for 2027",
        "US Flash PMIs point to solid 4Q growth",
        "FX Macro Quant: Carry continues to dominate in a low vol environment",
        "Anthropic PBC (ANT): Scaling Intelligence Against the Enterprise",
        "China Grid Tech: Power Transformer Export Tracker",
        "Dividend peak, Currency weak: Tracking the impact of dividends on FX",
    ):
        sc, _ = score_report_relevance(good)
        assert sc >= 50, f"Expected >=50 for '{good}', got {sc}"

    # Narrow micro-subsector & untickered single-company noise scores < 50
    for noisy in (
        "HY Packaging Weekly Rel Val: Week Ended 12/24/2026",
        "HY Chemicals Weekly Rel Val: Week Ended 12/24/2026",
        "HY Building Products Weekly Rel Val",
        "HY Gaming, Lodging and Leisure: The Weekly Spin",
        "DB Daily Fibre: VOD VEGA FR WSALE FIBRE UK BB SAT",
        "Weekly Capacity Monitor: Airline schedulers take a break",
        "Eli Lilly & Company: Obesity Prescription Tracker",
        "Jenoptik: Walking the Talk - first major disposal under the CEO",
        "Merlin Entertainments: Expecto Profitum",
        "Americas Business Information Services: Weekly debt issuance",
        "Internet: JPM Internet Comps 12/27/26",
        "Japan Transportation: Updating GSe, Focus on airline earnings",
        "Ecuador: Real GDP Rebounded Strongly in the Third Quarter",
    ):
        sc, _ = score_report_relevance(noisy)
        assert sc < 50, f"Expected <50 for noisy title '{noisy}', got {sc}"

    # Verify filter_and_deduplicate rejects <50 even from subscriptions AND ranks top-K by relevance score
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        browser:
          default_channel: "chrome"
        db:
          enabled: true
          exclude_single_stock: true
          min_relevance_score: 50
          author_watchlist: ["George Saravelos"]
          keyword_watchlist: ["FOMC", "CPI", "Yield Curve", "Credit", "Weekly"]
          categories: ["Global Economics", "Rates Research", "Credit Strategy"]
          max_lookback_days: 180
        """,
        encoding="utf-8",
    )
    engine = HarvesterRulesEngine(config_path=rules_file)
    manifest = ManifestStore(manifest_path=tmp_path / "manifest.json")

    class _DummyHarvester(BasePortalHarvester):
        portal_id = "db"
        portal_name = "Deutsche Bank"
        login_url = "https://research.db.com"
        research_url = "https://research.db.com"
        def navigate_to_research(self, page): return True
        def discover_reports(self, page, limit=20): return []
        def download_report(self, page, report): return None

    harv = _DummyHarvester(
        auth_manager=MagicMock(),
        rules_engine=engine,
        manifest_store=manifest,
    )
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    candidates = [
        # Micro noise sitting at TOP of chronological feed (even marked from_subscription=True!)
        DiscoveredReport("db", "n1", "HY Packaging Weekly Rel Val", [], today, "Credit Strategy", "u1", from_subscription=True),
        DiscoveredReport("db", "n2", "Jenoptik: Walking the Talk - first major disposal under the CEO", [], today, "Equities", "u2", from_subscription=True),
        DiscoveredReport("db", "n3", "Eli Lilly & Company: Obesity Prescription Tracker", [], today, "Global Economics", "u3", from_subscription=True),
        # Moderate valid report
        DiscoveredReport("db", "m1", "Covered Bonds and SSA Update: CADES 2027 funding", [], today, "Rates Research", "u4", from_subscription=True),
        # High-value macro report sitting LAST in chronological feed
        DiscoveredReport("db", "h1", "Global Macro Strategy: FOMC Rate Cut Path, Core CPI Disinflation & Yield Curve Steepeners", ["George Saravelos"], today, "Global Economics", "u5", from_subscription=False),
        # 5-Layer AI Cake bellwether
        DiscoveredReport("db", "a1", "NVIDIA (NVDA): Blackwell AI Capex & Data Center Power Demand", [], today, "Equities", "u6", from_subscription=False),
    ]

    approved = harv.filter_and_deduplicate(candidates, max_reports=2)
    approved_ids = [r.report_id for r in approved]
    # Noise n1/n2/n3 must be rejected; top 2 by relevance score must be h1 and a1 (NOT m1!)
    assert len(approved_ids) == 2
    assert set(approved_ids) == {"h1", "a1"}
    assert approved[0].extra_metadata["relevance_score"] >= approved[1].extra_metadata["relevance_score"] >= 70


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

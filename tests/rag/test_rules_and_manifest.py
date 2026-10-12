from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from src.rag.ingestion.rules_engine import HarvesterRulesEngine, PortalRuleConfig
from src.rag.ingestion.manifest_store import ManifestStore


def test_rules_engine_matching(tmp_path):
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        browser:
          default_channel: "chrome"
        jpmm:
          enabled: true
          author_watchlist: ["Bruce Kasman", "Joseph Lupton"]
          keyword_watchlist: ["Global Data Watch", "FOMC"]
          categories: ["Economic Research"]
          max_lookback_days: 7
          max_downloads_per_run: 5
        """
    )
    engine = HarvesterRulesEngine(config_path=rules_file)
    assert engine.is_portal_enabled("jpmm")
    assert not engine.is_portal_enabled("citi")

    recent_date = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    old_date = (datetime.now(timezone.utc) - timedelta(days=15)).strftime("%Y-%m-%d")

    # Match by author
    assert engine.should_harvest("jpmm", title="Markets Today", authors=["Bruce Kasman"], category="Other", pub_date=recent_date)
    # Match by keyword
    assert engine.should_harvest("jpmm", title="FOMC Preview Note", authors=["Unknown"], category="Other", pub_date=recent_date)
    # Match by category
    assert engine.should_harvest("jpmm", title="Random Note", authors=["Unknown"], category="Economic Research", pub_date=recent_date)
    # Reject: too old
    assert not engine.should_harvest("jpmm", title="Global Data Watch", authors=["Bruce Kasman"], category="Economic Research", pub_date=old_date)
    # Reject: no match
    assert not engine.should_harvest("jpmm", title="Random Equity Note", authors=["Random"], category="Other", pub_date=recent_date)
    # Reject: disabled portal
    assert not engine.should_harvest("citi", title="Markets Today", authors=["Bruce Kasman"], category="Economic Research", pub_date=recent_date)


def test_manifest_store_deduplication(tmp_path):
    store = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    assert not store.is_duplicate("jpmm", report_id="5455782", sha256="abc123hash")

    store.record_download(
        portal="jpmm",
        report_id="5455782",
        title="Global Data Watch",
        authors=["Bruce Kasman"],
        pub_date="2026-09-19",
        file_path="data/raw_research/jpmm/test.pdf",
        sha256="abc123hash"
    )

    assert store.is_duplicate("jpmm", report_id="5455782", sha256="different_hash")
    assert store.is_duplicate("jpmm", report_id="9999999", sha256="abc123hash")
    assert not store.is_duplicate("citi", report_id="5455782", sha256="another_hash")


def test_production_harvester_rules_yaml():
    """Verify production config/harvester_rules.yaml satisfies institutional zero-mock requirements."""
    engine = HarvesterRulesEngine()
    assert engine.is_portal_enabled("jpmm")
    assert engine.is_portal_enabled("citi")
    assert engine.is_portal_enabled("gs")

    # Portal aliases
    assert engine.is_portal_enabled("citi_velocity")
    assert engine.is_portal_enabled("gs_marquee")

    # JPMM configuration & zero-mock strategist verification
    jpmm_cfg = engine.get_portal_config("jpmm")
    assert jpmm_cfg is not None
    assert "Bruce Kasman" in jpmm_cfg.author_watchlist
    assert "Global Data Watch" in jpmm_cfg.keyword_watchlist
    assert "Economic Research" in jpmm_cfg.categories

    # Citi configuration & zero-mock strategist verification
    citi_cfg = engine.get_portal_config("citi")
    assert citi_cfg is not None
    assert "Dirk Willer" in citi_cfg.author_watchlist
    assert "FX Strategy" in citi_cfg.keyword_watchlist
    assert "Global Economics" in citi_cfg.categories

    # GS Marquee configuration & zero-mock strategist verification
    gs_cfg = engine.get_portal_config("gs")
    assert gs_cfg is not None
    assert "Jan Hatzius" in gs_cfg.author_watchlist
    assert "Top of Mind" in gs_cfg.keyword_watchlist
    assert "Macro Research" in gs_cfg.categories

    # Check browser settings
    assert engine.browser_config.get("default_channel") == "chrome"


def test_manifest_store_persistence_and_filtering(tmp_path):
    manifest_file = tmp_path / "research_manifest.json"
    store = ManifestStore(manifest_path=manifest_file)

    dummy_pdf = tmp_path / "report_001.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4 Mock Institutional Research Content\n")

    calculated_sha256 = store.compute_sha256(dummy_pdf)
    assert len(calculated_sha256) == 64

    rec1 = store.record_download(
        portal="jpmm",
        report_id="1001",
        title="US Rates Weekly",
        authors=["Jay Barry"],
        pub_date="2026-10-01",
        file_path=str(dummy_pdf),
        sha256=calculated_sha256
    )
    assert rec1["file_size"] == dummy_pdf.stat().st_size
    assert rec1["portal"] == "jpmm"

    rec2 = store.record_download(
        portal="citi",
        report_id="2002",
        title="ASEAN Macro Monitor",
        authors=["Kit Wei Zheng"],
        pub_date="2026-10-02",
        file_path=str(dummy_pdf),
        sha256="different_citi_sha256_hash_here"
    )

    # Verify filtering
    assert len(store.get_all_reports()) == 2
    assert len(store.get_all_reports("jpmm")) == 1
    assert len(store.get_all_reports("citi")) == 1
    assert len(store.get_all_reports("citi_velocity")) == 1
    assert len(store.get_all_reports("gs")) == 0

    # Test disk reload into a new instance
    store2 = ManifestStore(manifest_path=manifest_file)
    assert len(store2.get_all_reports()) == 2
    assert store2.is_duplicate("jpmm", report_id="1001")
    assert store2.is_duplicate("citi", report_id="2002")
    assert store2.is_duplicate("any_portal", report_id="unknown_id", sha256=calculated_sha256)
    assert not store2.is_duplicate("gs", report_id="unknown_id", sha256="brand_new_hash")


def test_rules_engine_pub_date_handling(tmp_path):
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        jpmm:
          enabled: true
          author_watchlist: ["Bruce Kasman"]
          categories: ["Economic Research"]
          max_lookback_days: 10
        """
    )
    engine = HarvesterRulesEngine(config_path=rules_file)

    # Date with UTC timezone
    recent_utc = datetime.now(timezone.utc).isoformat()
    assert engine.should_harvest("jpmm", title="Daily", authors=["Bruce Kasman"], category="Economic Research", pub_date=recent_utc)

    # Date without timezone
    recent_naive = datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
    assert engine.should_harvest("jpmm", title="Daily", authors=["Bruce Kasman"], category="Economic Research", pub_date=recent_naive)

    # Date is None (allowed when date unknown)
    assert engine.should_harvest("jpmm", title="Daily", authors=["Bruce Kasman"], category="Economic Research", pub_date=None)

    # Date far in the past
    past_date = "2020-01-01"
    assert not engine.should_harvest("jpmm", title="Daily", authors=["Bruce Kasman"], category="Economic Research", pub_date=past_date)


def test_compute_sha256_missing_file(tmp_path):
    missing_file = tmp_path / "non_existent.pdf"
    with pytest.raises(FileNotFoundError):
        ManifestStore.compute_sha256(missing_file)


def test_pacing_config_defaults_and_save(tmp_path):
    """Verifies PortalRuleConfig loads min/max download interval and save_portal_config updates YAML."""
    test_yaml = tmp_path / "rules.yaml"
    test_yaml.write_text("""
jpmm:
  enabled: true
  name: "J.P. Morgan Markets"
  login_url: "https://jpmm.com"
  research_url: "https://markets.jpmorgan.com/research/CFP?page=home"
  min_download_interval_sec: 25.0
  max_download_interval_sec: 90.0
  categories: ["Economic Research"]
  author_watchlist: ["Bruce Kasman"]
  keyword_watchlist: ["FOMC"]
  max_lookback_days: 14
  max_downloads_per_run: 20
""", encoding="utf-8")

    engine = HarvesterRulesEngine(config_path=test_yaml)
    cfg = engine.get_portal_config("jpmm")
    assert cfg is not None
    assert cfg.min_download_interval_sec == 25.0
    assert cfg.max_download_interval_sec == 90.0

    # Test updating and saving config
    updated = engine.save_portal_config(
        "jpmm",
        author_watchlist=["Bruce Kasman", "Mislav Matejka"],
        keyword_watchlist=["FOMC", "Equity Strategy"],
        min_download_interval_sec=30.0,
        max_download_interval_sec=100.0,
    )
    assert updated.min_download_interval_sec == 30.0
    assert "Mislav Matejka" in updated.author_watchlist
    assert "Equity Strategy" in updated.keyword_watchlist

    # Verify reloaded from disk
    engine2 = HarvesterRulesEngine(config_path=test_yaml)
    cfg2 = engine2.get_portal_config("jpmm")
    assert cfg2.min_download_interval_sec == 30.0
    assert "Mislav Matejka" in cfg2.author_watchlist


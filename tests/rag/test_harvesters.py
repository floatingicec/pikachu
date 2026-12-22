"""
Unit and Integration Tests for Polymorphic Research Harvester Fleet.
Tests BasePortalHarvester, JPMMHarvester, CitiVelocityHarvester, GSMarqueeHarvester,
and the get_harvester factory with mock Playwright DOM fixtures and unauthenticated session guards.
"""

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from src.rag.ingestion.harvesters import (
    BasePortalHarvester,
    DiscoveredReport,
    JPMMHarvester,
    CitiVelocityHarvester,
    GSMarqueeHarvester,
    get_harvester,
)
from src.rag.ingestion.portal_auth import PortalAuthManager
from src.rag.ingestion.rules_engine import HarvesterRulesEngine, PortalRuleConfig
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.audit.audit_logger import ExternalSourceAuditLogger


class MockDownload:
    """Simulates a Playwright Download object."""
    def __init__(self, content: bytes = b"%PDF-1.5 Institutional Research Mock"):
        self.content = content

    def save_as(self, path: str):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(self.content)


class MockDownloadInfo:
    """Simulates Playwright EventInfo for download event."""
    def __init__(self, download: MockDownload = None):
        self.value = download or MockDownload()


class MockDownloadContext:
    """Context manager simulating page.expect_download()."""
    def __init__(self, download: MockDownload = None, should_raise: bool = False):
        self.download_info = MockDownloadInfo(download)
        self.should_raise = should_raise

    def __enter__(self):
        if self.should_raise:
            raise TimeoutError("Download timed out waiting for event")
        return self.download_info

    def __exit__(self, exc_type, exc_val, exc_tb):
        pass


class MockElementHandle:
    """Simulates a Playwright ElementHandle for DOM scraping."""
    def __init__(self, tag: str = "div", text: str = "", attrs: dict = None, children: dict = None):
        self.tag = tag
        self._text = text
        self._attrs = attrs or {}
        self._children = children or {}

    def get_attribute(self, name: str):
        return self._attrs.get(name)

    def inner_text(self):
        return self._text

    def text_content(self):
        return self._text

    def query_selector(self, selector: str):
        for sel_key, child in self._children.items():
            if sel_key in selector or selector in sel_key:
                return child
        return None

    def query_selector_all(self, selector: str):
        results = []
        for sel_key, child in self._children.items():
            if sel_key in selector or selector in sel_key:
                if isinstance(child, list):
                    results.extend(child)
                else:
                    results.append(child)
        return results


def test_factory_resolution():
    """Verifies get_harvester resolves canonical and alias names to concrete harvester classes."""
    jpmm = get_harvester("jpmm")
    assert isinstance(jpmm, JPMMHarvester)
    assert jpmm.portal_id == "jpmm"
    assert "J.P. Morgan" in jpmm.portal_name

    citi1 = get_harvester("citi")
    assert isinstance(citi1, CitiVelocityHarvester)
    assert citi1.portal_id == "citi"

    citi2 = get_harvester("citi_velocity")
    assert isinstance(citi2, CitiVelocityHarvester)

    gs1 = get_harvester("gs")
    assert isinstance(gs1, GSMarqueeHarvester)
    assert gs1.portal_id == "gs"

    gs2 = get_harvester("gs_marquee")
    assert isinstance(gs2, GSMarqueeHarvester)

    with pytest.raises(ValueError, match="Unknown portal"):
        get_harvester("non_existent_portal")


def test_factory_custom_dependency_injection(tmp_path):
    """Verifies factory passes injected dependencies down to harvester instance."""
    mock_auth = MagicMock(spec=PortalAuthManager)
    mock_rules = MagicMock(spec=HarvesterRulesEngine)
    mock_manifest = MagicMock(spec=ManifestStore)
    mock_audit = MagicMock(spec=ExternalSourceAuditLogger)
    custom_out = tmp_path / "custom_jpmm"

    harvester = get_harvester(
        "jpmm",
        auth_manager=mock_auth,
        rules_engine=mock_rules,
        manifest_store=mock_manifest,
        audit_logger=mock_audit,
        output_dir=custom_out,
    )
    assert harvester.auth_manager is mock_auth
    assert harvester.rules_engine is mock_rules
    assert harvester.manifest_store is mock_manifest
    assert harvester.audit_logger is mock_audit
    assert harvester.output_dir == custom_out


def test_base_filter_and_deduplicate(tmp_path):
    """Verifies base harvester deduplication against manifest store and filtering against rules engine."""
    mock_manifest = MagicMock(spec=ManifestStore)
    mock_rules = MagicMock(spec=HarvesterRulesEngine)

    # Setup deduplication: report_2 is already downloaded
    def mock_is_duplicate(portal, report_id, sha256=None):
        return report_id == "rep_002"
    mock_manifest.is_duplicate.side_effect = mock_is_duplicate

    # Setup rules engine: rep_003 is rejected by rules
    def mock_should_harvest(portal, title, authors, category, pub_date=None):
        return title != "Unrelated Equity Note"
    mock_rules.should_harvest.side_effect = mock_should_harvest

    harvester = JPMMHarvester(
        manifest_store=mock_manifest,
        rules_engine=mock_rules,
        output_dir=tmp_path / "jpmm"
    )

    r1 = DiscoveredReport(
        portal="jpmm",
        report_id="rep_001",
        title="Global Data Watch: Resilient Growth",
        authors=["Bruce Kasman"],
        publication_date="2026-10-08",
        category="Economic Research",
        download_url_or_selector="https://jpmm.com/download/rep_001",
    )
    r2 = DiscoveredReport(
        portal="jpmm",
        report_id="rep_002",
        title="US Weekly Prospects",
        authors=["Michael Feroli"],
        publication_date="2026-10-07",
        category="US Fixed Income Strategy",
        download_url_or_selector="https://jpmm.com/download/rep_002",
    )
    r3 = DiscoveredReport(
        portal="jpmm",
        report_id="rep_003",
        title="Unrelated Equity Note",
        authors=["Unknown"],
        publication_date="2026-10-06",
        category="Equity Research",
        download_url_or_selector="https://jpmm.com/download/rep_003",
    )
    r4 = DiscoveredReport(
        portal="jpmm",
        report_id="rep_004",
        title="FOMC Preview: Rate Trajectory",
        authors=["Jay Barry"],
        publication_date="2026-10-08",
        category="US Fixed Income Strategy",
        download_url_or_selector="https://jpmm.com/download/rep_004",
    )

    all_reports = [r1, r2, r3, r4]

    # Without max_reports: r1 and r4 pass
    filtered = harvester.filter_and_deduplicate(all_reports)
    assert len(filtered) == 2
    assert filtered[0].report_id == "rep_001"
    assert filtered[1].report_id == "rep_004"

    # With max_reports=1: only r1 is returned
    capped = harvester.filter_and_deduplicate(all_reports, max_reports=1)
    assert len(capped) == 1
    assert capped[0].report_id == "rep_001"


def test_jpmm_harvester_discovery_and_download(tmp_path):
    """Verifies JPMM DOM report extraction, download path formatting, and PDF download capture."""
    out_dir = tmp_path / "jpmm"
    harvester = JPMMHarvester(output_dir=out_dir)

    # Test download path formatting
    rep = DiscoveredReport(
        portal="jpmm",
        report_id="5455782",
        title="Global Data Watch: Growth & Inflation",
        authors=["Bruce Kasman", "Joseph Lupton"],
        publication_date="2026-10-08",
        category="Economic Research",
        download_url_or_selector="https://markets.jpmorgan.com/research/download/5455782",
    )
    dest_path = harvester.format_download_path(rep)
    assert dest_path.name.startswith("jpmm_5455782_")
    assert dest_path.name.endswith(".pdf")
    assert "Global_Data_Watch" in dest_path.name

    # Mock DOM element for discovery
    title_node = MockElementHandle(text="Global Data Watch: Growth & Inflation")
    author_node = MockElementHandle(text="Bruce Kasman, Joseph Lupton")
    date_node = MockElementHandle(text="2026-10-08", attrs={"datetime": "2026-10-08"})
    cat_node = MockElementHandle(text="Economic Research")
    dl_node = MockElementHandle(attrs={"href": "https://markets.jpmorgan.com/research/download/5455782"})

    card_node = MockElementHandle(
        attrs={"data-report-id": "5455782"},
        children={
            ".title": title_node,
            ".authors": author_node,
            ".date": date_node,
            ".category": cat_node,
            "a.download": dl_node,
        }
    )

    mock_page = MagicMock()
    mock_page.query_selector_all.return_value = [card_node]
    mock_page.evaluate.return_value = None

    discovered = harvester.discover_reports(mock_page, limit=5)
    assert len(discovered) == 1
    d = discovered[0]
    assert d.portal == "jpmm"
    assert d.report_id == "5455782"
    assert d.title == "Global Data Watch: Growth & Inflation"
    assert "Bruce Kasman" in d.authors
    assert d.category == "Economic Research"

    # Mock download execution
    mock_page.expect_download.return_value = MockDownloadContext()
    downloaded_file = harvester.download_report(mock_page, d)
    assert downloaded_file is not None
    assert downloaded_file.exists()
    assert downloaded_file.read_bytes().startswith(b"%PDF")


def test_citi_velocity_harvester_discovery_and_download(tmp_path):
    """Verifies Citi Velocity DOM report extraction and PDF capture."""
    out_dir = tmp_path / "citi"
    harvester = CitiVelocityHarvester(output_dir=out_dir)

    rep = DiscoveredReport(
        portal="citi",
        report_id="cv_88921",
        title="Daily Macro: S$NEER & MAS Policy",
        authors=["Dirk Willer", "Kit Wei Zheng"],
        publication_date="2026-10-08",
        category="Emerging Markets Strategy",
        download_url_or_selector="https://www.citivelocity.com/cv/research/download/88921",
    )
    dest_path = harvester.format_download_path(rep)
    assert dest_path.name.startswith("citi_cv_88921_")
    assert dest_path.name.endswith(".pdf")

    title_node = MockElementHandle(text="Daily Macro: S$NEER & MAS Policy")
    author_node = MockElementHandle(text="Dirk Willer; Kit Wei Zheng")
    date_node = MockElementHandle(text="08-Oct-2026")
    cat_node = MockElementHandle(text="Emerging Markets Strategy")
    dl_node = MockElementHandle(attrs={"href": "https://www.citivelocity.com/cv/research/download/88921"})

    card_node = MockElementHandle(
        attrs={"data-doc-id": "cv_88921"},
        children={
            ".citi-title": title_node,
            ".citi-byline": author_node,
            ".citi-date": date_node,
            ".citi-category": cat_node,
            ".citi-download-link": dl_node,
        }
    )

    mock_page = MagicMock()
    mock_page.query_selector_all.return_value = [card_node]
    mock_page.evaluate.return_value = None

    discovered = harvester.discover_reports(mock_page, limit=10)
    assert len(discovered) == 1
    d = discovered[0]
    assert d.portal == "citi"
    assert d.report_id == "cv_88921"
    assert d.title == "Daily Macro: S$NEER & MAS Policy"
    assert "Dirk Willer" in d.authors
    assert "Kit Wei Zheng" in d.authors

    mock_page.expect_download.return_value = MockDownloadContext()
    downloaded_file = harvester.download_report(mock_page, d)
    assert downloaded_file is not None
    assert downloaded_file.exists()


def test_gs_marquee_harvester_discovery_and_download(tmp_path):
    """Verifies GS Marquee DOM report extraction and PDF capture."""
    out_dir = tmp_path / "gs"
    harvester = GSMarqueeHarvester(output_dir=out_dir)

    rep = DiscoveredReport(
        portal="gs",
        report_id="gs_44120",
        title="Top of Mind: AI Capex Wave",
        authors=["Jan Hatzius", "Dominic Wilson"],
        publication_date="2026-10-08",
        category="Global Economics",
        download_url_or_selector="https://marquee.gs.com/content/research/articles/44120/pdf",
    )
    dest_path = harvester.format_download_path(rep)
    assert dest_path.name.startswith("gs_gs_44120_")
    assert dest_path.name.endswith(".pdf")

    title_node = MockElementHandle(text="Top of Mind: AI Capex Wave")
    author_node = MockElementHandle(text="Jan Hatzius & Dominic Wilson")
    date_node = MockElementHandle(text="2026-10-08T08:00:00Z", attrs={"datetime": "2026-10-08T08:00:00Z"})
    cat_node = MockElementHandle(text="Global Economics")
    dl_node = MockElementHandle(attrs={"href": "https://marquee.gs.com/content/research/articles/44120/pdf"})

    card_node = MockElementHandle(
        attrs={"data-article-id": "gs_44120"},
        children={
            "h3.headline": title_node,
            ".authors": author_node,
            "time": date_node,
            ".topic": cat_node,
            "a[href*='pdf']": dl_node,
        }
    )

    mock_page = MagicMock()
    mock_page.query_selector_all.return_value = [card_node]
    mock_page.evaluate.return_value = None

    discovered = harvester.discover_reports(mock_page, limit=10)
    assert len(discovered) == 1
    d = discovered[0]
    assert d.portal == "gs"
    assert d.report_id == "gs_44120"
    assert d.title == "Top of Mind: AI Capex Wave"
    assert "Jan Hatzius" in d.authors
    assert "Dominic Wilson" in d.authors

    mock_page.expect_download.return_value = MockDownloadContext()
    downloaded_file = harvester.download_report(mock_page, d)
    assert downloaded_file is not None
    assert downloaded_file.exists()


def test_unauthenticated_error_handling_abstains(tmp_path):
    """Verifies that harvester gracefully halts and logs an audit event when session is expired or unconfigured."""
    mock_auth = MagicMock(spec=PortalAuthManager)
    mock_auth.check_session_status.return_value = {
        "status": "EXPIRED",
        "cookie_count": 2,
        "hours_remaining": 0.0,
    }
    mock_audit = MagicMock(spec=ExternalSourceAuditLogger)

    harvester = JPMMHarvester(
        auth_manager=mock_auth,
        audit_logger=mock_audit,
        output_dir=tmp_path / "jpmm",
    )

    # Calling harvest_new_reports should return [] without raising an exception
    result = harvester.harvest_new_reports(max_reports=5)
    assert result == []

    # Verify audit event logged with ABSTAIN or FAILURE
    assert mock_audit.log_event.called
    call_kwargs = mock_audit.log_event.call_args.kwargs
    assert call_kwargs["source_id"] == "jpmm"
    assert call_kwargs["status"] in ("ABSTAIN", "FAILURE")
    assert "EXPIRED" in call_kwargs["error_message"]


def test_harvest_new_reports_end_to_end_mocked(tmp_path):
    """Verifies harvest_new_reports workflow from discovery to deduplication, downloading, and manifest recording."""
    mock_auth = MagicMock(spec=PortalAuthManager)
    mock_auth.check_session_status.return_value = {
        "status": "ACTIVE",
        "cookie_count": 5,
        "hours_remaining": 12.0,
    }
    mock_manifest = MagicMock(spec=ManifestStore)
    mock_manifest.is_duplicate.return_value = False
    mock_manifest.compute_sha256.return_value = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

    mock_rules = MagicMock(spec=HarvesterRulesEngine)
    mock_rules.should_harvest.return_value = True

    mock_audit = MagicMock(spec=ExternalSourceAuditLogger)

    harvester = JPMMHarvester(
        auth_manager=mock_auth,
        rules_engine=mock_rules,
        manifest_store=mock_manifest,
        audit_logger=mock_audit,
        output_dir=tmp_path / "jpmm",
    )

    # Mock page and DOM
    card_node = MockElementHandle(
        attrs={"data-report-id": "5455782"},
        children={
            ".title": MockElementHandle(text="Global Data Watch: Growth"),
            ".authors": MockElementHandle(text="Bruce Kasman"),
            ".date": MockElementHandle(text="2026-10-08"),
            ".category": MockElementHandle(text="Economic Research"),
            "a.download": MockElementHandle(attrs={"href": "https://markets.jpmorgan.com/download/5455782"}),
        }
    )
    mock_page = MagicMock()
    mock_page.url = "https://markets.jpmorgan.com/research/open/published"
    mock_page.query_selector_all.return_value = [card_node]
    mock_page.evaluate.return_value = None
    mock_page.expect_download.return_value = MockDownloadContext()

    downloaded_paths = harvester.harvest_new_reports(max_reports=5, page=mock_page)

    assert len(downloaded_paths) == 1
    assert downloaded_paths[0].exists()

    # Verify manifest store recorded the download
    assert mock_manifest.record_download.called
    rec_kwargs = mock_manifest.record_download.call_args.kwargs
    assert rec_kwargs["portal"] == "jpmm"
    assert rec_kwargs["report_id"] == "5455782"
    assert rec_kwargs["title"] == "Global Data Watch: Growth"

    # Verify audit event recorded
    assert mock_audit.log_event.called


def test_download_failure_resilience(tmp_path):
    """Verifies that download failures do not crash the harvest run and are logged to audit."""
    mock_auth = MagicMock(spec=PortalAuthManager)
    mock_auth.check_session_status.return_value = {"status": "ACTIVE"}
    mock_manifest = MagicMock(spec=ManifestStore)
    mock_manifest.is_duplicate.return_value = False
    mock_rules = MagicMock(spec=HarvesterRulesEngine)
    mock_rules.should_harvest.return_value = True
    mock_audit = MagicMock(spec=ExternalSourceAuditLogger)

    harvester = JPMMHarvester(
        auth_manager=mock_auth,
        rules_engine=mock_rules,
        manifest_store=mock_manifest,
        audit_logger=mock_audit,
        output_dir=tmp_path / "jpmm",
    )

    card_node = MockElementHandle(
        attrs={"data-report-id": "bad_download_999"},
        children={
            ".title": MockElementHandle(text="Faulty Note"),
            ".authors": MockElementHandle(text="Strategist"),
            ".date": MockElementHandle(text="2026-10-08"),
            ".category": MockElementHandle(text="Economic Research"),
            "a.download": MockElementHandle(attrs={"href": "https://markets.jpmorgan.com/fail"}),
        }
    )
    mock_page = MagicMock()
    mock_page.url = "https://markets.jpmorgan.com/research/open/published"
    mock_page.query_selector_all.return_value = [card_node]
    mock_page.evaluate.return_value = None
    # Simulate download timeout
    mock_page.expect_download.return_value = MockDownloadContext(should_raise=True)

    downloaded = harvester.harvest_new_reports(max_reports=1, page=mock_page)
    # Should not crash, returns empty list
    assert downloaded == []
    # Audit log recorded the failure
    assert mock_audit.log_event.called


def test_harvester_human_pacing_between_downloads(tmp_path, monkeypatch):
    """Verifies that BasePortalHarvester applies human-like sleep and logs PACING_WAIT for multi-download batches."""
    out_dir = tmp_path / "pacing_test"
    rules_mock = MagicMock(spec=HarvesterRulesEngine)
    portal_cfg = PortalRuleConfig(
        enabled=True,
        min_download_interval_sec=20.0,
        max_download_interval_sec=60.0
    )
    rules_mock.get_portal_config.return_value = portal_cfg
    rules_mock.should_harvest.return_value = True

    audit_mock = MagicMock(spec=ExternalSourceAuditLogger)
    manifest_mock = MagicMock(spec=ManifestStore)
    manifest_mock.is_duplicate.return_value = False

    harvester = JPMMHarvester(
        rules_engine=rules_mock,
        audit_logger=audit_mock,
        manifest_store=manifest_mock,
        output_dir=out_dir,
    )

    r1 = DiscoveredReport(portal="jpmm", report_id="101", title="Report One", download_url_or_selector="https://jpmm.com/101")
    r2 = DiscoveredReport(portal="jpmm", report_id="102", title="Report Two", download_url_or_selector="https://jpmm.com/102")

    sleep_calls = []
    monkeypatch.setattr("time.sleep", lambda s: sleep_calls.append(s))

    # Mock download_report to return a fake path
    def fake_dl(page, r):
        p = out_dir / f"{r.report_id}.pdf"
        p.write_bytes(b"%PDF-1.4 test")
        return p
    monkeypatch.setattr(harvester, "download_report", fake_dl)
    monkeypatch.setattr(harvester, "discover_reports", lambda page, limit: [r1, r2])

    page_mock = MagicMock()
    page_mock.url = "https://markets.jpmorgan.com/research/CFP?page=home"
    monkeypatch.setattr(harvester, "navigate_to_research", lambda p: True)

    downloaded = harvester.harvest_new_reports(page=page_mock, max_reports=2)
    assert len(downloaded) == 2
    # Verify sleep was called for the 2nd report with delay in [20, 60]
    assert len(sleep_calls) == 1
    assert 20.0 <= sleep_calls[0] <= 60.0

    # Verify audit event logged for PACING_WAIT
    pacing_events = [call for call in audit_mock.log_event.call_args_list if call.kwargs.get("action_type") == "PACING_WAIT"]
    assert len(pacing_events) == 1
    assert pacing_events[0].kwargs.get("status") == "SUCCESS"


def test_gs_marquee_defaults_to_headed_and_discovers_aem_anchors(tmp_path):
    """GSMarqueeHarvester sets prefer_headed=True (passing headless=False to Playwright) and parses live links."""
    mock_auth = MagicMock(spec=PortalAuthManager)
    mock_auth.check_session_status.return_value = {"status": "ACTIVE", "cookie_count": 5, "hours_remaining": 12.0}
    mock_ctx = MagicMock()
    mock_auth.get_authenticated_context.return_value = (mock_ctx, False)
    mock_audit = MagicMock(spec=ExternalSourceAuditLogger)

    harvester = GSMarqueeHarvester(auth_manager=mock_auth, audit_logger=mock_audit, output_dir=tmp_path / "gs")
    assert harvester.prefer_headed is True

    with patch("src.rag.ingestion.harvesters.base.sync_playwright") as mock_pw:
        mock_pw.return_value.__enter__.return_value = MagicMock()
        harvester.harvest_new_reports(max_reports=2, headless=True, page=None)

    assert mock_auth.get_authenticated_context.called
    assert mock_auth.get_authenticated_context.call_args.kwargs["headless"] is False

    # Live Marquee link discovery via page.evaluate (plain fake page avoids unittest.mock skip guard)
    class _FakePage:
        def __init__(self):
            self._calls = 0

        def query_selector_all(self, _sel):
            return []

        def evaluate(self, _script):
            self._calls += 1
            if self._calls == 1:
                return None
            return [
                {
                    "href": "https://marquee.gs.com/content/research/en/reports/2026/12/04/b751d812-13af-4ce0-bd98-e1a2fcc6575c.html",
                    "text": "Global FX Trader: More Burn Before the Turn",
                },
                {
                    "href": "https://marquee.gs.com/content/research/en/reports/2025/03/04/709eaa51-5994-4de0-bf22-b8573179f4de.html",
                    "text": "prior research",
                },
            ]

    reps = harvester.discover_reports(_FakePage(), limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == "b751d812-13a"
    assert reps[0].publication_date == "2026-12-04"
    assert reps[0].category == "Global FX"
    assert reps[0].title == "Global FX Trader: More Burn Before the Turn"
    assert reps[0].download_url_or_selector.endswith(".pdf")


def test_gs_marquee_skips_blogs_strips_query_and_avoids_rate_substring_bug(tmp_path):
    """GS live link discovery skips HTML blogs, normalizes query params to .pdf, and uses word boundaries."""
    harvester = GSMarqueeHarvester(output_dir=tmp_path / "gs")

    class _FakeGSPage:
        def __init__(self):
            self._calls = 0

        def query_selector_all(self, _sel):
            return []

        def evaluate(self, _script):
            self._calls += 1
            if self._calls == 1:
                return None
            return [
                {
                    "href": "https://marquee.gs.com/content/research/en/blogs/2026/12/04/4d2ef850-184a-4525-b1f5-8d9ebb0c0c0e.html",
                    "text": "Weekly FX Wrap Up",
                },
                {
                    "href": "https://marquee.gs.com/content/research/en/reports/2026/12/06/135e6b80-5120-4c46-9761-341460d200b5.html?ref=home#top",
                    "text": "Index Strategy: FTSE Global Equity Index Series Rebalancing Review",
                },
                {
                    "href": "https://marquee.gs.com/content/research/en/reports/2026/12/04/aaaabbbb-cccc-4444-8888-111122223333.html",
                    "text": "US Rates Watch: Treasury Supply Outlook",
                },
            ]

    reps = harvester.discover_reports(_FakeGSPage(), limit=10)
    assert [r.report_id for r in reps] == ["135e6b80-512", "aaaabbbb-ccc"]
    assert reps[0].category == "Global Economics"
    assert reps[0].download_url_or_selector == (
        "https://marquee.gs.com/content/research/en/reports/2026/12/06/"
        "135e6b80-5120-4c46-9761-341460d200b5.pdf"
    )
    assert reps[1].category == "US Interest Rates"


def test_citi_navigate_polls_until_feed_arrives_and_category_word_boundary(tmp_path):
    """Citi navigation waits adaptively for delayed MarketBuzz feed JSON and avoids 'strategy'->Rates bug."""
    harvester = CitiVelocityHarvester(output_dir=tmp_path / "citi")

    class _FakeResp:
        url = "https://www.citivelocity.com/marketbuzz-content-service/content/feeds/query"
        status = 200

        def json(self):
            return {
                "rsItems": [
                    {
                        "id": "999001",
                        "headline": "Japan Equity Strategy: Buyback Momentum",
                        "authorName": "T. Analyst",
                        "pubTimeInDate": "2026-12-06T12:00:00Z",
                        "assetClasses": ["Equities"],
                        "app": "CIR",
                    }
                ]
            }

    class _FakeCitiPage:
        url = "https://www.citivelocity.com/cv2/go/Content"

        def __init__(self):
            self._handlers = []
            self.elapsed_ms = 0

        def on(self, event, fn):
            if event == "response":
                self._handlers.append(fn)

        def goto(self, _url, **_kw):
            pass

        def query_selector(self, _sel):
            return None

        def query_selector_all(self, _sel):
            return []

        def evaluate(self, _script):
            return None

        def wait_for_timeout(self, ms):
            self.elapsed_ms += ms
            # Simulate cold feed arriving at 18s (after the old 15s fixed wait!)
            if self.elapsed_ms >= 18000 and self._handlers:
                for h in list(self._handlers):
                    h(_FakeResp())
                self._handlers.clear()

    fp = _FakeCitiPage()
    assert harvester.navigate_to_research(fp) is True
    reps = harvester.discover_reports(fp, limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == "999001"
    assert reps[0].category == "Global Economics"


def test_base_harvester_fetches_enough_candidates_past_duplicates(tmp_path):
    """Small max_reports still discovers at least 25 candidates so duplicates at top don't starve harvest."""
    mock_auth = MagicMock(spec=PortalAuthManager)
    mock_auth.check_session_status.return_value = {"status": "ACTIVE"}
    mock_manifest = MagicMock(spec=ManifestStore)
    mock_manifest.is_duplicate.return_value = True
    mock_rules = MagicMock(spec=HarvesterRulesEngine)
    mock_rules.get_portal_config.return_value = PortalRuleConfig(enabled=True)
    mock_audit = MagicMock(spec=ExternalSourceAuditLogger)

    harvester = GSMarqueeHarvester(
        auth_manager=mock_auth,
        rules_engine=mock_rules,
        manifest_store=mock_manifest,
        audit_logger=mock_audit,
        output_dir=tmp_path / "gs",
    )
    seen_limits = []
    harvester.navigate_to_research = lambda _p: True
    harvester.discover_reports = lambda _p, limit=20: (seen_limits.append(limit) or [])
    harvester.harvest_new_reports(max_reports=2, page=MagicMock())
    assert seen_limits and seen_limits[0] >= 25


def test_citi_skips_spa_shell_when_rendition_url_missing(tmp_path):
    """Citi must not print the 'Loading...' smartlink SPA shell when view.json returns no rendition URL."""
    harvester = CitiVelocityHarvester(output_dir=tmp_path / "citi")
    rep = DiscoveredReport(
        portal="citi",
        report_id="APIc4527ea0f1a311f18eb681b245ab3574",
        title="one and done ?",
        publication_date="2026-12-06",
        category="Global Economics",
        download_url_or_selector="https://www.citivelocity.com/cv2/smartlink/research/APIc4527ea0f1a311f18eb681b245ab3574?menuCode=Content",
        extra_metadata={"app": "CIR"},
    )

    calls = []

    class _FakeCtx:
        def new_page(self):
            calls.append("new_page")
            raise RuntimeError("boom")

    class _FakePage:
        context = _FakeCtx()

        def evaluate(self, _script, _arg=None):
            return {}

        def expect_download(self, **_kw):
            calls.append("expect_download")
            raise RuntimeError("boom")

    assert harvester.download_report(_FakePage(), rep) is None
    assert calls == []


def test_bnp_db_ms_factory_auth_rules_cli_and_metadata(tmp_path):
    """Verify BNP, Deutsche Bank, and Morgan Stanley are wired across factory, auth, rules, metadata, and CLI."""
    from src.rag.ingestion.harvesters import (
        BNPParibasHarvester,
        DeutscheBankHarvester,
        MorganStanleyHarvester,
    )
    from src.rag.ingestion.metadata_builder import MetadataBuilder
    from src.rag.ingestion import auth as auth_cli
    from src.rag.ingestion import harvest as harvest_cli

    assert isinstance(get_harvester("bnp", output_dir=tmp_path / "bnp"), BNPParibasHarvester)
    assert isinstance(get_harvester("markets360", output_dir=tmp_path / "bnp"), BNPParibasHarvester)
    assert isinstance(get_harvester("bnp_paribas", output_dir=tmp_path / "bnp"), BNPParibasHarvester)
    assert isinstance(get_harvester("db", output_dir=tmp_path / "db"), DeutscheBankHarvester)
    assert isinstance(get_harvester("deutsche_bank", output_dir=tmp_path / "db"), DeutscheBankHarvester)
    assert isinstance(get_harvester("dbresearch", output_dir=tmp_path / "db"), DeutscheBankHarvester)
    assert isinstance(get_harvester("ms", output_dir=tmp_path / "ms"), MorganStanleyHarvester)
    assert isinstance(get_harvester("morgan_stanley", output_dir=tmp_path / "ms"), MorganStanleyHarvester)
    assert isinstance(get_harvester("matrix", output_dir=tmp_path / "ms"), MorganStanleyHarvester)

    assert MetadataBuilder.resolve_source_override("bnp") == "BNP Paribas"
    assert MetadataBuilder.resolve_source_override("db") == "Deutsche Bank"
    assert MetadataBuilder.resolve_source_override("ms") == "Morgan Stanley"

    engine = HarvesterRulesEngine()
    enabled = set(engine.list_enabled_portals())
    assert {"jpmm", "citi", "gs", "bnp", "db", "ms"}.issubset(enabled)
    for pid in ("bnp", "db", "ms"):
        cfg = engine.get_portal_config(pid)
        assert cfg is not None
        assert cfg.login_url.startswith("https://")
        assert cfg.research_url.startswith("https://")
        assert len(cfg.author_watchlist) >= 5
        assert len(cfg.keyword_watchlist) >= 5

    auth_mgr = PortalAuthManager(
        browser_state_dir=tmp_path / "state",
        audit_logger=ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb"),
    )
    assert auth_mgr.is_authenticated_url("bnp", "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360")
    assert not auth_mgr.is_authenticated_url("bnp", "https://ssologin.bnpparibas.com/cib/Select.aspx")
    assert not auth_mgr.is_authenticated_url("bnp", "https://globalmarkets.cib.bnpparibas/")
    assert auth_mgr.is_authenticated_url("db", "https://research.db.com/Research/Document?id=12345")
    assert not auth_mgr.is_authenticated_url("db", "https://login.db.com/sso")
    assert auth_mgr.is_authenticated_url("ms", "https://ny.matrix.ms.com/eqr/research/webapp/rl/")
    assert not auth_mgr.is_authenticated_url("ms", "https://ny.matrix.ms.com/login")

    for pid in ("bnp", "db", "ms"):
        imp = auth_mgr.import_session_cookies(pid, "SESSION_TOK=dummy_val_12345")
        assert imp["success"] is True
        assert imp["session_status"]["status"] == "ACTIVE"

        assert auth_cli.build_parser().parse_args(["--portal", pid]).portal == pid
        assert harvest_cli.build_parser().parse_args(["--portal", pid]).portal == pid


def test_bnp_db_ms_discover_and_download_pdf_validation(tmp_path):
    """Verify live link discovery, login-redirect blocking, and %PDF check on new web harvesters."""
    from src.rag.ingestion.harvesters import (
        BNPParibasHarvester,
        DeutscheBankHarvester,
        MorganStanleyHarvester,
    )

    class _FakeResp:
        def __init__(self, status: int, body: bytes):
            self.status = status
            self._body = body

        def body(self) -> bytes:
            return self._body

    class _FakeRequest:
        def __init__(self, payload: bytes):
            self._payload = payload

        def get(self, _url, **_kw):
            return _FakeResp(200, self._payload)

    class _FakeContext:
        def __init__(self, payload: bytes):
            self.request = _FakeRequest(payload)

    class _FakePage:
        def __init__(self, url: str, links, payload: bytes):
            self.url = url
            self._links = links
            self.context = _FakeContext(payload)

        def goto(self, _url, **_kw):
            return None

        def query_selector_all(self, _sel):
            return []

        def evaluate(self, script, _arg=None):
            if "document.querySelectorAll" in script:
                return self._links
            return None

    bnp = BNPParibasHarvester(output_dir=tmp_path / "bnp")
    assert bnp.navigate_to_research(_FakePage("https://ssologin.bnpparibas.com/auth", [], b"")) is False
    bnp_page = _FakePage(
        "https://markets360.bnpparibas.com/",
        [
            {"href": "https://markets360.bnpparibas.com/publications/2026/12/05/bnp-marfa-fx-note.pdf", "text": "MarFA Macro FX Outlook 2027"},
            {"href": "https://markets360.bnpparibas.com/disclosures/legal.pdf", "text": "Legal Disclosures Notice"},
        ],
        b"%PDF-1.7 fake bnp content",
    )
    assert bnp.navigate_to_research(bnp_page) is True
    reps = bnp.discover_reports(bnp_page, limit=10)
    assert len(reps) == 1
    assert reps[0].publication_date == "2026-12-05"
    assert reps[0].category == "G10 FX Strategy"
    saved = bnp.download_report(bnp_page, reps[0])
    assert saved is not None and saved.read_bytes().startswith(b"%PDF")

    db = DeutscheBankHarvester(output_dir=tmp_path / "db")
    db_page = _FakePage(
        "https://research.db.com/Research/",
        [{"href": "https://research.db.com/Research/Document?id=DB99881", "text": "Early Morning Reid Rates Weekly"}],
        b"%PDF-1.7 fake db content",
    )
    db_reps = db.discover_reports(db_page, limit=10)
    assert len(db_reps) == 1
    assert db_reps[0].category == "Rates Research"

    ms = MorganStanleyHarvester(output_dir=tmp_path / "ms")
    ms_page = _FakePage(
        "https://ny.matrix.ms.com/",
        [{"href": "https://ny.matrix.ms.com/eqr/article/webapp/ms123456.html", "text": "Global Macro Strategist Sunday Start"}],
        b"<html>not a pdf</html>",
    )
    ms_reps = ms.discover_reports(ms_page, limit=10)
    assert len(ms_reps) == 1
    assert ms_reps[0].category == "Global Macro Strategy"


def test_ms_matrix_json_feed_and_frontmatter_pdf_rendition(tmp_path):
    """Verify MorganStanleyHarvester parses portal-content-service JSON, skips audio/video, and fetches pdfRenditionUrl."""
    import base64
    from src.rag.ingestion.harvesters import MorganStanleyHarvester

    sample_uuid = "04a4023a-ecc2-11f1-8407-8603f2f33133"
    fake_pdf = b"%PDF-1.7 Morgan Stanley Research Test PDF"
    fake_feed = [
        {
            "sectionId": "Economics",
            "sectionContentList": [
                {
                    "zone": "KEY_CONTENT",
                    "cardList": [
                        {
                            "type": "REPORT",
                            "subType": "REPORT",
                            "reportCardDetail": {
                                "id": sample_uuid,
                                "hl": "Federal Reserve Monitor: December FOMC Preview",
                                "pd": "2026-12-02T22:51:37.000Z",
                                "dt": "application/pdf",
                                "topic": "Federal Reserve Monitor",
                                "reportUrl": f"/eqr/article/webapp/{sample_uuid}?ch=rp&sch=hgdek",
                                "a": {"n": " Michael T Gapen"},
                                "co": [{"n": " Michael T Gapen"}, {"n": " Matthew Hornbach"}],
                            },
                        },
                        {
                            "type": "REPORT",
                            "subType": "REPORT",
                            "reportCardDetail": {
                                "id": "14ddeb16-ef06-11f1-8407-8603f2f33133",
                                "hl": "Buy Risk, Sell GBP (Audio)",
                                "pd": "2026-12-03T10:00:00.000Z",
                                "dt": "application/pdf",
                                "reportUrl": "/eqr/article/webapp/14ddeb16-ef06-11f1-8407-8603f2f33133?rt=audio",
                            },
                        },
                    ],
                }
            ],
        },
        {
            "sectionId": "TopVideoSeries",
            "sectionContentList": [
                {
                    "zone": "MAIN",
                    "cardList": [
                        {
                            "type": "REPORT",
                            "subType": "REPORT",
                            "reportCardDetail": {
                                "id": "9d055bcc-e796-11f1-b968-d14bf99cc9f5",
                                "hl": "Video Outlook",
                                "pd": "2026-12-03T10:00:00.000Z",
                                "reportUrl": "/eqr/article/webapp/9d055bcc-e796-11f1-b968-d14bf99cc9f5",
                            },
                        }
                    ],
                }
            ],
        },
    ]

    class _FakeMatrixPage:
        url = "https://ny.matrix.ms.com/eqr/research/portal/home/global"

        def query_selector_all(self, _sel):
            return []

        def evaluate(self, _script, arg=None):
            if isinstance(arg, str):
                if "content/Home" in arg:
                    return fake_feed
                if "content/auto/Home" in arg:
                    return []
                if f"frontmatter?uuid={sample_uuid}" in arg:
                    return {
                        "uuid": sample_uuid,
                        "frontMatter": {
                            "pdfRenditionUrl": f"/eqr/article/webapp/services/published/rendition/pdf/USRATES.pdf?uuid={sample_uuid}"
                        },
                    }
                if "rendition/pdf/USRATES.pdf" in arg:
                    return base64.b64encode(fake_pdf).decode("ascii")
            return None

    ms = MorganStanleyHarvester(output_dir=tmp_path / "ms")
    page = _FakeMatrixPage()
    reps = ms.discover_reports(page, limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == sample_uuid[:12]
    assert reps[0].publication_date == "2026-12-02"
    assert reps[0].authors == ["Michael T Gapen", "Matthew Hornbach"]
    assert reps[0].extra_metadata["uuid"] == sample_uuid

    saved = ms.download_report(page, reps[0])
    assert saved is not None and saved.read_bytes() == fake_pdf

    # Missing pdfRenditionUrl returns None instead of downloading HTML SPA
    no_pdf_rep = DiscoveredReport(
        portal="ms",
        report_id="missing12345",
        title="HTML Only Note",
        download_url_or_selector="https://ny.matrix.ms.com/eqr/article/webapp/11111111-1111-1111-1111-111111111111",
    )
    assert ms.download_report(page, no_pdf_rep) is None


def test_bnp_research_documents_put_api_and_slink_pdf_download(tmp_path):
    """Verify BNPParibasHarvester parses research_documents PUT JSON and downloads Evo slink PDFs."""
    import base64
    from src.rag.ingestion.harvesters import BNPParibasHarvester

    fake_pdf = b"%PDF-1.7 BNP Paribas Research Test PDF"
    slink = "https://markets360.bnpparibas.com/evo/slink/test-signed-token-937893"

    class _FakeBNPPage:
        url = "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360"

        def query_selector_all(self, _sel):
            return []

        def evaluate(self, _script, arg=None):
            if isinstance(arg, dict) and arg.get("endpoint") == "/contentportal/research-service/v1.1/research_documents":
                return {
                    "totalHit": 2,
                    "researchDocuments": [
                        {
                            "id": "937893",
                            "title": "DM rates: Receive EUR 1y1y vs short GER 5y5y",
                            "publishDate": "Wed, 16 Dec 2026 17:26:53 GMT",
                            "primaryAuthor": "Camille De Courcel",
                            "documentLink": slink,
                            "tags": {
                                "assetClasses": ["Rates"],
                                "authors": ["Camille De Courcel", "Anubhav Lamichhane"],
                            },
                        },
                        {
                            "id": "937894",
                            "title": "Video Only Clip",
                            "publishDate": "Wed, 16 Dec 2026 17:30:00 GMT",
                            "documentLink": "",
                        },
                    ],
                }
            if arg == slink:
                return base64.b64encode(fake_pdf).decode("ascii")
            return None

    bnp = BNPParibasHarvester(output_dir=tmp_path / "bnp")
    page = _FakeBNPPage()
    reps = bnp.discover_reports(page, limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == "937893"
    assert reps[0].publication_date == "2026-12-16"
    assert reps[0].authors == ["Camille De Courcel", "Anubhav Lamichhane"]
    assert reps[0].category == "Global Rates Strategy"

    saved = bnp.download_report(page, reps[0])
    assert saved is not None and saved.read_bytes() == fake_pdf


def test_db_research_latest_api_and_named_file_proxy_pdf_download(tmp_path):
    from src.rag.ingestion.harvesters.deutsche_bank import DeutscheBankHarvester

    fake_pdf = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF"

    class _FakeResp:
        def __init__(self, url: str, ct: str, body: bytes):
            self.url = url
            self.status = 200
            self.headers = {"content-type": ct}
            self._body = body

        def body(self):
            return self._body

    class _FakeDocPage:
        def __init__(self):
            self._handlers = []
            self.url = ""

        def on(self, evt, fn):
            if evt == "response":
                self._handlers.append(fn)

        def goto(self, url, **_kw):
            proxy_url = "https://research.db.com/research/namedFileProxy/2795-01M9YWY/01M9YWY.pdf?filetoken=abc"
            self.url = proxy_url
            for fn in self._handlers:
                fn(_FakeResp(proxy_url, "application/pdf", fake_pdf))

        def wait_for_timeout(self, _ms):
            pass

        def close(self):
            pass

    class _FakeCtx:
        def new_page(self):
            return _FakeDocPage()

    class _FakeDBPage:
        url = "https://research.db.com/research/Research/Latest"
        context = _FakeCtx()

        def evaluate(self, script, arg=None):
            if isinstance(arg, str) and "/research/api/1.0/research/latest" in arg:
                return {
                    "ok": True,
                    "status": 200,
                    "data": {
                        "data": {
                            "count": 2,
                            "items": [
                                {
                                    "documentKey": "2795-01M9YWYED38D33GMEZM62026Q6-20261217",
                                    "title": "Focus Europe: ECB Reaction: Let the data decide ",
                                    "dateAsOf": "2026-12-17T18:45:14.999Z",
                                    "analysts": [{"name": "Mark Wall"}, {"name": "Peter Sidorov"}],
                                    "topics": [{"name": "European Economics"}],
                                    "presComponentFormat": "PDF",
                                },
                                {
                                    "documentKey": "2795-AUDIO1-20261217",
                                    "title": "Podcast Episode",
                                    "dateAsOf": "2026-12-17T18:00:00.000Z",
                                    "presComponentFormat": "AUDIO",
                                },
                            ],
                        }
                    },
                }
            return None

    db = DeutscheBankHarvester(output_dir=tmp_path / "db")
    page = _FakeDBPage()
    reps = db.discover_reports(page, limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == "01M9YWYED38D33GMEZM62026Q6"
    assert reps[0].publication_date == "2026-12-17"
    assert reps[0].authors == ["Mark Wall", "Peter Sidorov"]
    assert reps[0].category == "Global Economics"
    assert "rid=01M9YWYED38D33GMEZM62026Q6" in reps[0].download_url_or_selector

    saved = db.download_report(page, reps[0])
    assert saved is not None and saved.read_bytes() == fake_pdf


def test_subscription_reports_merged_deduplicated_and_approved(tmp_path):
    from src.rag.ingestion.harvesters.deutsche_bank import DeutscheBankHarvester
    from src.rag.ingestion.harvesters.base import DiscoveredReport
    from src.rag.ingestion.manifest_store import ManifestStore
    from src.rag.ingestion.rules_engine import HarvesterRulesEngine

    manifest = ManifestStore(manifest_path=tmp_path / "manifest.json")
    manifest.record_download("db", "ALREADY_DL", "Already Downloaded", [], "2026-12-17", "x.pdf", "sha1", 10)
    rules = HarvesterRulesEngine()

    db = DeutscheBankHarvester(
        rules_engine=rules,
        manifest_store=manifest,
        output_dir=tmp_path / "db",
    )

    # 1. Subscribed report with non-matching category should still be approved (within lookback)
    # 2. Duplicate by report_id or normalized title in the same batch should be collapsed
    # 3. Report already in manifest should be skipped
    # 4. Subscribed report older than lookback should be rejected
    candidates = [
        DiscoveredReport("db", "SUB_1", "Unique Niche Subscribed Note", [], "2026-12-17", "Unlisted Category", "u1", from_subscription=True),
        DiscoveredReport("db", "SUB_1", "Unique Niche Subscribed Note", [], "2026-12-17", "Unlisted Category", "u1", from_subscription=True),
        DiscoveredReport("db", "SUB_1_ALT", "Unique Niche Subscribed Note!", [], "2026-12-17", "Unlisted Category", "u2", from_subscription=True),
        DiscoveredReport("db", "ALREADY_DL", "Already Downloaded", [], "2026-12-17", "Global Economics", "u3", from_subscription=True),
        DiscoveredReport("db", "OLD_SUB", "Ancient Subscribed Report", [], "2020-01-01", "Global Economics", "u4", from_subscription=True),
    ]
    approved = db.filter_and_deduplicate(candidates)
    assert [r.report_id for r in approved] == ["SUB_1"]


def test_db_discover_subscription_reports_uses_saved_alerts(tmp_path):
    from src.rag.ingestion.harvesters.deutsche_bank import DeutscheBankHarvester

    class _FakeSubDBPage:
        url = "https://research.db.com/research/Research/Latest"

        def evaluate(self, script, arg=None):
            if arg == "/research/api/1.0/alerts/saved":
                return {
                    "ok": True,
                    "data": {
                        "data": {
                            "items": [
                                {"alertType": "periodical", "alertTypeId": "47301", "criteria": '{"periodicalIds":["47301"]}', "isSubscribed": True},
                                {"alertType": "topic", "alertTypeId": "RS0039", "criteria": '{"topicIds":["RS0039"]}', "isSubscribed": True},
                            ]
                        }
                    },
                }
            if isinstance(arg, str) and "periodicalIds=47301" in arg:
                return {
                    "ok": True,
                    "data": {
                        "data": {
                            "items": [
                                {
                                    "documentKey": "2795-SUBDOC1-20261217",
                                    "title": "Asia Macro Strategy Notes: China Liquidity",
                                    "dateAsOf": "2026-12-17T12:00:00Z",
                                    "analysts": [{"name": "Perry Kojodjojo"}],
                                    "topics": [{"name": "Asia Macro Strategy"}],
                                    "presComponentFormat": "PDF",
                                }
                            ]
                        }
                    },
                }
            if isinstance(arg, str) and "topicIds=RS0039" in arg:
                return {
                    "ok": True,
                    "data": {
                        "data": {
                            "items": [
                                {
                                    "documentKey": "2795-SUBDOC1-20261217",
                                    "title": "Asia Macro Strategy Notes: China Liquidity",
                                    "dateAsOf": "2026-12-17T12:00:00Z",
                                    "presComponentFormat": "PDF",
                                }
                            ]
                        }
                    },
                }
            return {"ok": False}

    db = DeutscheBankHarvester(output_dir=tmp_path / "db")
    reps = db.discover_subscription_reports(_FakeSubDBPage(), limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == "SUBDOC1"
    assert reps[0].from_subscription is True


def test_gs_discover_subscription_reports_from_my_content(tmp_path):
    from src.rag.ingestion.harvesters.gs_marquee import GSMarqueeHarvester

    class _FakeGSPage:
        url = ""

        def goto(self, url, **_kw):
            self.url = url

        def wait_for_selector(self, *_a, **_kw):
            pass

        def wait_for_timeout(self, *_a, **_kw):
            pass

        def evaluate(self, _script):
            if "my-content.html" in self.url:
                return [
                    {
                        "href": "https://marquee.gs.com/content/research/en/reports/2026/12/17/42eb61c7-13e.html",
                        "text": "European Daily: ECB Recap",
                        "byline": "By Sven Jari Stehn",
                    }
                ]
            return []

    gs = GSMarqueeHarvester(output_dir=tmp_path / "gs")
    reps = gs.discover_subscription_reports(_FakeGSPage(), limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == "42eb61c7-13e"
    assert reps[0].from_subscription is True
    assert reps[0].publication_date == "2026-12-17"


def test_all_six_fleet_harvesters_enforce_human_like_download_pacing(tmp_path, monkeypatch):
    from src.rag.ingestion.harvesters import get_harvester
    from src.rag.ingestion.harvesters.base import sample_human_delay

    samples = [sample_human_delay(35.0, 180.0) for _ in range(50)]
    assert all(35.0 <= s <= 180.0 for s in samples)
    assert len(set(samples)) > 20  # organic non-constant timing

    for pid in ("jpmm", "citi", "gs", "bnp", "db", "ms", "ubs", "vanda"):
        out_dir = tmp_path / f"pace_{pid}"
        rules_mock = MagicMock(spec=HarvesterRulesEngine)
        rules_mock.get_portal_config.return_value = PortalRuleConfig(
            enabled=True,
            min_download_interval_sec=35.0,
            max_download_interval_sec=180.0,
        )
        rules_mock.should_harvest.return_value = True
        audit_mock = MagicMock(spec=ExternalSourceAuditLogger)
        manifest_mock = MagicMock(spec=ManifestStore)
        manifest_mock.is_duplicate.return_value = False
        manifest_mock.compute_sha256.side_effect = lambda p: f"sha_{p.name}"
        auth_mock = MagicMock(spec=PortalAuthManager)
        auth_mock.check_session_status.return_value = {"status": "ACTIVE"}

        h = get_harvester(
            pid,
            auth_manager=auth_mock,
            rules_engine=rules_mock,
            manifest_store=manifest_mock,
            audit_logger=audit_mock,
            output_dir=out_dir,
        )
        r1 = DiscoveredReport(portal=pid, report_id=f"{pid}_1", title="Macro Outlook One", download_url_or_selector="https://example.com/1.pdf")
        r2 = DiscoveredReport(portal=pid, report_id=f"{pid}_2", title="Macro Outlook Two", download_url_or_selector="https://example.com/2.pdf")

        sleeps = []
        monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
        monkeypatch.setattr(h, "navigate_to_research", lambda _p: True)
        monkeypatch.setattr(h, "discover_reports", lambda _p, limit=25: [r1, r2])
        monkeypatch.setattr(h, "discover_subscription_reports", lambda _p, limit=20: [])

        def _fake_dl(_p, r, _out=out_dir):
            _out.mkdir(parents=True, exist_ok=True)
            fp = _out / f"{r.report_id}.pdf"
            fp.write_bytes(b"%PDF-1.7 test")
            return fp

        monkeypatch.setattr(h, "download_report", _fake_dl)
        downloaded = h.harvest_new_reports(page=MagicMock(), max_reports=2)
        assert len(downloaded) == 2, f"{pid} did not download 2 reports"
        assert len(sleeps) == 1, f"{pid} did not sleep between downloads"
        assert 35.0 <= sleeps[0] <= 180.0, f"{pid} sleep {sleeps[0]} outside [35, 180]"
        pacing_evts = [c for c in audit_mock.log_event.call_args_list if c.kwargs.get("action_type") == "PACING_WAIT"]
        assert len(pacing_evts) == 1, f"{pid} missing PACING_WAIT audit log"


def test_ubs_neo_global_content_follows_and_pdf_download(tmp_path):
    import base64
    from src.rag.ingestion.harvesters.ubs_neo import UBSNeoHarvester

    fake_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"
    pdf_url = "https://neo.ubs.com/api/super-grid-provider-research/v1/document/ued57726.pdf"

    class _FakeUBSPage:
        url = "https://neo.ubs.com/feed/discover/suggested"

        def evaluate(self, script, arg=None):
            if isinstance(arg, list) and arg and "/api/search/v2/global-content" in str(arg[0]):
                body_obj = arg[2] if len(arg) > 2 else None
                if body_obj and body_obj.get("author"):
                    return {
                        "ok": True,
                        "data": {
                            "categories": {
                                "global-content": [
                                    {
                                        "publicationId": "researchMetadata-cta99001",
                                        "publicationType": "RESEARCH",
                                        "title": ["CTA Positioning Weekly"],
                                        "publicationDate": "2026-12-18T09:00:00Z",
                                        "gpn": ["43675413"],
                                        "productName": ["Quantitative Strategy"],
                                    }
                                ]
                            }
                        },
                    }
                return {
                    "ok": True,
                    "data": {
                        "categories": {
                            "global-content": [
                                {
                                    "publicationId": "researchMetadata-ued57726",
                                    "publicationType": "RESEARCH",
                                    "title": ["US Economics Weekly: Fed Outlook"],
                                    "publicationDate": "2026-12-18T13:52:54Z",
                                    "gpn": ["43513604"],
                                    "productName": ["US Economics Weekly"],
                                }
                            ]
                        }
                    },
                }
            if isinstance(arg, list) and arg and "/api/people/v1/profiles" in str(arg[0]):
                return {"profiles": [{"gpn": "43513604", "firstName": "Jonathan", "lastName": "Pingle"}]}
            if arg is None and "/follows" in script:
                return [{"authorName": "Nicolas Le Roux", "authorGuid": "PSI43675413"}]
            if arg == pdf_url:
                return base64.b64encode(fake_pdf).decode("ascii")
            return None

    ubs = UBSNeoHarvester(output_dir=tmp_path / "ubs")
    page = _FakeUBSPage()
    reps = ubs.discover_reports(page, limit=10)
    assert len(reps) == 1
    assert reps[0].report_id == "ued57726"
    assert reps[0].publication_date == "2026-12-18"
    assert reps[0].authors == ["Jonathan Pingle"]
    assert reps[0].download_url_or_selector == pdf_url

    subs = ubs.discover_subscription_reports(page, limit=10)
    assert len(subs) == 1
    assert subs[0].report_id == "cta99001"
    assert subs[0].authors == ["Nicolas Le Roux"]
    assert subs[0].from_subscription is True

    saved = ubs.download_report(page, reps[0])
    assert saved is not None and saved.read_bytes() == fake_pdf


def test_vanda_cms_discovery_and_direct_markdown_adapter(tmp_path):
    from src.rag.ingestion.harvesters.vanda_research import (
        VandaResearchHarvester,
        html_to_compact_markdown,
    )
    from src.rag.ingestion.parser import DocumentParser
    from src.data.access.providers.vanda import VandaStructuredAdapter
    import pandas as pd

    # 1. HTML -> compact Markdown preserves data tables and strips style/boilerplate
    sample_html = (
        "<!DOCTYPE html><html><head><style>.x{color:red}</style></head><body>"
        "<h2>US Equity Positioning</h2><p>Aggregate z-score remains stretched.</p>"
        "<table><tr><th>Asset</th><th>Z-Score</th></tr><tr><td>USDCLP</td><td>+2.48</td></tr></table>"
        "<img src='https://media.vanda-analytics.com/charts/retail_flows.png' alt='Retail Net Flows'/>"
        "<p>Read on Vanda Analytics</p></body></html>"
    )
    md = html_to_compact_markdown(sample_html)
    assert "## US Equity Positioning" in md
    assert "| Asset | Z-Score |" in md
    assert "| USDCLP | +2.48 |" in md
    assert "Retail Net Flows" in md
    assert "color:red" not in md
    assert "Read on Vanda Analytics" not in md

    # 2. Lane 1 structured adapter DuckDB + Parquet + compact Positioning Snapshot
    adapter = VandaStructuredAdapter(data_dir=tmp_path)
    pos_df = pd.DataFrame([
        {"series_id": "1", "series_label": "CLFXCOMB-USDCLP", "name": "USDCLP", "asset_type": "FX", "ts": "2026-12-18T00:00:00Z", "as_of_date": "2026-12-18", "zscore": 2.48, "unit": "zscore", "signal": "crowded_long", "direction": "LONG", "captured_at": "2026-12-20T00:00:00Z"},
        {"series_id": "2", "series_label": "JPFICOMB", "name": "Japan Bonds", "asset_type": "FI", "ts": "2026-12-18T00:00:00Z", "as_of_date": "2026-12-18", "zscore": -1.75, "unit": "zscore", "signal": "crowded_short", "direction": "SHORT", "captured_at": "2026-12-20T00:00:00Z"},
    ])
    charts_df = pd.DataFrame([
        {"chart_id": "cht_1", "title": "US equity disaggregated positioning", "subtitle": "Z-score by investor type", "chart_type": "us_equities", "data_mode": "live", "thumbnail_url": "https://example.com/c.png", "updated_at": "2026-12-19T13:17:00Z", "captured_at": "2026-12-20T00:00:00Z"}
    ])
    saved_meta = adapter.save_snapshots(pos_df, charts_df)
    assert saved_meta["positioning_rows"] == 2
    assert saved_meta["chart_rows"] == 1
    reloaded = adapter.load_latest_positioning()
    assert len(reloaded) == 2 and reloaded.iloc[0]["series_label"] == "CLFXCOMB-USDCLP"
    as_of, snap_md = adapter.build_positioning_snapshot_markdown(pos_df, charts_df)
    assert as_of == "2026-12-18"
    assert "USDCLP" in snap_md and "Japan Bonds" in snap_md and "US equity disaggregated positioning" in snap_md

    # 3. Lane 2 direct HTML -> Markdown harvest + DocumentParser.parse_document()
    class _FakeVandaPage:
        url = "https://www.vanda-analytics.com/launchpad"

        def evaluate(self, _script, arg=None):
            if not isinstance(arg, list) or len(arg) < 2:
                return None
            api_url = str(arg[1])
            if "creation_type=manual" in api_url:
                return {
                    "ok": True,
                    "data": {
                        "data": [
                            {
                                "id": 708,
                                "title": "Equities will continue rallying in Q1",
                                "content_type": "The CIO Risk Report",
                                "asset_type": "The CIO Risk Report",
                                "creation_type": "manual",
                                "authors": [{"name": "Eric Liu"}],
                                "published_at": "2026-12-19T13:17:21Z",
                            }
                        ]
                    },
                }
            if "creation_type=automated" in api_url:
                return {
                    "ok": True,
                    "data": {
                        "data": [
                            {
                                "id": 705,
                                "title": "Positioning stays defensive as retail shorts cash",
                                "content_type": "US Equity Insight",
                                "tags": ["Positioning"],
                                "creation_type": "automated",
                                "author": "cms-api",
                                "authors": [],
                                "published_at": "2026-12-18T10:01:32Z",
                            }
                        ]
                    },
                }
            if "/cms/intelligence/vanda/" in api_url:
                return {
                    "ok": True,
                    "data": {
                        "data": [
                            {
                                "id": 999,
                                "title": "How oil and the franc shape inflation",
                                "post_author": "Rebecca Marks",
                                "post_date": "2026-12-08T16:53:07Z",
                                "post_content": "<p>Oil and CHF macro view.</p>",
                            }
                        ]
                    },
                }
            if "/cms/intelligence/exantedata/" in api_url:
                return {"ok": True, "data": {"data": []}}
            if api_url.endswith("/cms/pages/708"):
                return {
                    "ok": True,
                    "data": {
                        "id": 708,
                        "content_type": "The CIO Risk Report",
                        "content_html": sample_html,
                    },
                }
            return {"ok": False, "status": 404}

    vanda = VandaResearchHarvester(output_dir=tmp_path / "vanda")
    vanda._fetch_vanda_v1_api_json = lambda _u: None
    vanda._sync_structured_snapshot_report = lambda _p: None
    page = _FakeVandaPage()
    reps = vanda.discover_reports(page, limit=10)
    assert [r.report_id for r in reps] == ["page_708", "page_705", "intel_999"]
    assert reps[0].authors == ["Eric Liu"]
    assert reps[1].category == "Retail Flows"

    saved_md = vanda.download_report(page, reps[0])
    assert saved_md is not None and saved_md.suffix == ".md"
    txt = saved_md.read_text(encoding="utf-8")
    assert "| USDCLP | +2.48 |" in txt

    parsed = DocumentParser(output_root=tmp_path / "processed").parse_document(saved_md, source_override="vanda")
    assert parsed.metadata.source == "Vanda Research"
    assert len(parsed.chunks) >= 1
    assert "USDCLP" in parsed.chunks[0].content















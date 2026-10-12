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


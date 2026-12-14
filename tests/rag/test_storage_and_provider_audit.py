"""Regression tests for unified storage path resolution and research provider pipeline fixes."""

from __future__ import annotations

import json
from pathlib import Path
import time
from unittest.mock import MagicMock

import pytest

from src.core.config import (
    DATA_DIR,
    RAW_RESEARCH_DIR,
    PROCESSED_RESEARCH_DIR,
    RESEARCH_RAG_DB_PATH,
    resolve_storage_path,
)
from src.rag.audit.audit_logger import ExternalSourceAuditLogger
from src.rag.ingestion.harvest_manager import HarvestManager
from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport
from src.rag.ingestion.harvesters.bnp_markets360 import BNPParibasHarvester
from src.rag.ingestion.harvesters.citi_velocity import CitiVelocityHarvester
from src.rag.ingestion.harvesters.deutsche_bank import DeutscheBankHarvester
from src.rag.ingestion.harvesters.gs_marquee import GSMarqueeHarvester
from src.rag.ingestion.harvesters.jpmm import JPMMHarvester
from src.rag.ingestion.harvesters.morgan_stanley import MorganStanleyHarvester
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.ingestion.portal_auth import PortalAuthManager
from src.rag.ingestion.rules_engine import HarvesterRulesEngine
from src.rag.tracing.tracer import RAGTracer


def test_resolve_storage_path_anchors_relative_data_and_config_paths() -> None:
    resolved = resolve_storage_path("data/raw_research")
    assert resolved == DATA_DIR / "raw_research"
    assert resolved.is_absolute()
    assert RAW_RESEARCH_DIR.is_absolute()
    assert PROCESSED_RESEARCH_DIR.is_absolute()
    assert RESEARCH_RAG_DB_PATH.is_absolute()


def test_portal_auth_filters_webtrends_glassbox_gzip_and_device_cookies(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    mgr = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit)
    future = time.time() + 86400 * 300

    # Deutsche Bank analytics + compression cookies only -> MUST be EXPIRED
    db_state = {
        "cookies": [
            {"name": "wt_rla", "value": "1", "domain": ".db.com", "expires": future},
            {"name": "wt3_eid", "value": "2", "domain": ".db.com", "expires": future},
            {"name": "GZIP", "value": "1", "domain": "research.db.com", "expires": future},
            {"name": "_ga", "value": "3", "domain": ".db.com", "expires": future},
        ],
        "origins": [],
    }
    mgr.get_storage_state_path("db").write_text(json.dumps(db_state), encoding="utf-8")
    assert mgr.check_session_status("db")["status"] == "EXPIRED"

    # Citi analytics + device/remember-me cookies only -> MUST be EXPIRED
    citi_state = {
        "cookies": [
            {"name": "_cls_v", "value": "a", "domain": ".citivelocity.com", "expires": future},
            {"name": "_pk_id.70.98cb", "value": "b", "domain": "www.citivelocity.com", "expires": future},
            {"name": "EyeStatus", "value": "c", "domain": "www.citivelocity.com", "expires": future},
            {"name": "cv_device_id", "value": "d", "domain": ".citivelocity.com", "expires": future},
            {"name": "cp-rememberme", "value": "e", "domain": "www.citivelocity.com", "expires": future},
        ],
        "origins": [],
    }
    mgr.get_storage_state_path("citi").write_text(json.dumps(citi_state), encoding="utf-8")
    assert mgr.check_session_status("citi")["status"] == "EXPIRED"


def test_portal_auth_blocks_register_urls_on_all_portals(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    mgr = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit)

    assert not mgr.is_authenticated_url("db", "https://research.db.com/research/Register")
    assert not mgr.is_authenticated_url("db", "https://research.db.com/Research/Registration")
    assert not mgr.is_authenticated_url("bnp", "https://markets360.bnpparibas.com/register")
    assert not mgr.is_authenticated_url("jpmm", "https://ssologin.jpmorgan.com/research")
    assert not mgr.is_authenticated_url("citi", "https://sso.citivelocity.com/cv2/go/Content")
    assert mgr.is_authenticated_url("db", "https://research.db.com/Research/Home")


def test_db_and_bnp_harvesters_reject_register_redirects(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    auth = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit)

    db_h = DeutscheBankHarvester(auth_manager=auth, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "db")
    page_db = MagicMock()
    page_db.url = "https://research.db.com/research/Register"
    assert db_h.navigate_to_research(page_db) is False

    bnp_h = BNPParibasHarvester(auth_manager=auth, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "bnp")
    page_bnp = MagicMock()
    page_bnp.url = "https://markets360.bnpparibas.com/register"
    assert bnp_h.navigate_to_research(page_bnp) is False


def test_harvest_manager_reports_abstain_and_nav_failed_honestly(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    tracer = RAGTracer(jsonl_path=tmp_path / "t.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    auth = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit)

    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text("db:\n  enabled: true\n  categories: ['Global Economics']\n", encoding="utf-8")
    rules = HarvesterRulesEngine(config_path=rules_file)

    # 1. Unconfigured session -> ABSTAIN (never falsely SUCCESS!)
    mgr = HarvestManager(
        auth_manager=auth,
        rules_engine=rules,
        manifest_store=manifest,
        audit_logger=audit,
        tracer=tracer,
        pipeline=MagicMock(),
    )
    res_abstain = mgr.run_harvest("db", auto_ingest=False, page=MagicMock())
    assert res_abstain["status"] == "ABSTAIN"
    assert res_abstain["outcome"] == "ABSTAIN"
    assert res_abstain["error"] is not None

    # 2. Active session but redirected to /research/Register -> FAILED (NAV_FAILED)
    auth_active = MagicMock(spec=PortalAuthManager)
    auth_active.check_session_status.return_value = {"status": "ACTIVE", "cookie_count": 2}
    mgr2 = HarvestManager(
        auth_manager=auth_active,
        rules_engine=rules,
        manifest_store=manifest,
        audit_logger=audit,
        tracer=tracer,
        pipeline=MagicMock(),
    )
    bad_page = MagicMock()
    bad_page.url = "https://research.db.com/research/Register"
    res_nav = mgr2.run_harvest("db", auto_ingest=False, page=bad_page)
    assert res_nav["status"] == "FAILED"
    assert res_nav["outcome"] == "NAV_FAILED"


def test_base_harvester_deduplicates_identical_sha256_under_new_report_id(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        "jpmm:\n  enabled: true\n  categories: ['Economic Research']\n  min_download_interval_sec: 0\n  max_download_interval_sec: 0\n",
        encoding="utf-8",
    )
    rules = HarvesterRulesEngine(config_path=rules_file)
    auth = MagicMock(spec=PortalAuthManager)
    auth.check_session_status.return_value = {"status": "ACTIVE"}

    pdf_bytes = b"%PDF-1.4\nsame identical bytes across reissued report ids\n%%EOF\n"

    class _DupHarvester(BasePortalHarvester):
        portal_id = "jpmm"
        portal_name = "JPMM"

        def navigate_to_research(self, page):
            return True

        def discover_reports(self, page, limit=20):
            return [
                DiscoveredReport("jpmm", "ID-1", "Global Data Watch", ["Bruce Kasman"], "", "Economic Research", "https://x/1"),
                DiscoveredReport("jpmm", "ID-2", "Global Data Watch", ["Bruce Kasman"], "", "Economic Research", "https://x/2"),
            ]

        def download_report(self, page, report):
            p = self.format_download_path(report)
            p.write_bytes(pdf_bytes)
            return p

    h = _DupHarvester(
        auth_manager=auth,
        rules_engine=rules,
        manifest_store=manifest,
        audit_logger=audit,
        output_dir=tmp_path / "out",
    )
    paths = h.harvest_new_reports(page=MagicMock())
    assert len(paths) == 1
    assert h._last_run_meta["skipped_sha256_duplicates"] == 1
    assert len(manifest.get_all_reports("jpmm")) == 1


# ---------------------------------------------------------------------------
# UI Calibration Inspector, SELECTOR_DRIFT Diagnostics & Active Watchlist Search
# ---------------------------------------------------------------------------

class _FakeResp:
    def __init__(self, url: str, status: int, payload: object, content_type: str = "application/json") -> None:
        self.url = url
        self.status = status
        self._payload = payload
        self.headers = {"content-type": content_type}

    def json(self) -> object:
        return self._payload


class _FakeInput:
    def __init__(self, on_enter) -> None:
        self._on_enter = on_enter
        self.filled: list[str] = []

    def is_visible(self) -> bool:
        return True

    def click(self) -> None:
        return None

    def fill(self, text: str) -> None:
        self.filled.append(text)

    def press(self, key: str) -> None:
        if key == "Enter" and self.filled:
            self._on_enter(self.filled[-1])


class _FakePage:
    """Minimal non-mock page object (not in unittest.mock) to exercise live Playwright code paths."""

    def __init__(self, url: str = "https://portal.example.com/research") -> None:
        self.url = url
        self.frames: list[object] = []
        self._listeners: dict[str, list[object]] = {}
        self.visited_urls: list[str] = []
        self._inputs: list[_FakeInput] = []
        self._eval_fn = None

    def on(self, event: str, cb) -> None:
        self._listeners.setdefault(event, []).append(cb)

    def remove_listener(self, event: str, cb) -> None:
        if event in self._listeners and cb in self._listeners[event]:
            self._listeners[event].remove(cb)

    def emit(self, event: str, payload: object) -> None:
        for cb in list(self._listeners.get(event, [])):
            cb(payload)

    def goto(self, url: str, **kwargs) -> None:
        self.url = url
        self.visited_urls.append(url)

    def wait_for_selector(self, sel: str, **kwargs) -> None:
        return None

    def wait_for_timeout(self, ms: int) -> None:
        return None

    def query_selector_all(self, sel: str):
        if "input" in sel or "#salt-8" in sel:
            return self._inputs
        return []

    def evaluate(self, script: str, arg=None):
        if self._eval_fn is not None:
            return self._eval_fn(script, arg)
        return []

    def title(self) -> str:
        return "Authenticated Research Portal"

    def screenshot(self, path: str, full_page: bool = False) -> None:
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\nfake")


def test_inspect_portal_ui_sanitizes_secrets_and_summarizes_json_shape() -> None:
    from scripts.inspect_portal_ui import _summarize_json_shape, sanitize_url

    raw = "https://ny.matrix.ms.com/api/search?entityId=GLOBAL&access_token=SECRET123&sessionId=XYZ&lang=EN"
    clean = sanitize_url(raw)
    assert "entityId=GLOBAL" in clean
    assert "lang=EN" in clean
    assert "SECRET123" not in clean
    assert "XYZ" not in clean
    assert "REDACTED" in clean

    shape = _summarize_json_shape({"rcsResponse": {"reportcards": [{"id": "1", "hl": "Title"}]}})
    assert shape["rcsResponse"]["reportcards"]["__type__"] == "list(len=1)"
    assert shape["rcsResponse"]["reportcards"]["__sample_0__"]["id"].startswith("str")


def test_base_harvester_selector_drift_bundle_and_audit_event(tmp_path: Path, monkeypatch) -> None:
    import src.rag.ingestion.harvesters.base as base_mod

    monkeypatch.setattr(base_mod, "DEFAULT_LOGS_DIR", tmp_path / "logs")
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        "ms:\n  enabled: true\n  enable_watchlist_search: false\n  categories: ['Global Economics']\n",
        encoding="utf-8",
    )
    rules = HarvesterRulesEngine(config_path=rules_file)
    auth = MagicMock(spec=PortalAuthManager)
    auth.check_session_status.return_value = {"status": "ACTIVE"}

    class _EmptyHarvester(BasePortalHarvester):
        portal_id = "ms"
        portal_name = "Morgan Stanley Matrix"
        research_url = "https://ny.matrix.ms.com/eqr/research/portal/home/global"

        def navigate_to_research(self, page):
            page.emit("response", _FakeResp("https://ny.matrix.ms.com/api/home?token=abc", 200, {"ok": True}))
            return True

        def discover_reports(self, page, limit=20):
            return []

        def download_report(self, page, report):
            return None

    h = _EmptyHarvester(
        auth_manager=auth,
        rules_engine=rules,
        manifest_store=manifest,
        audit_logger=audit,
        output_dir=tmp_path / "out",
    )
    fake_page = _FakePage("https://ny.matrix.ms.com/eqr/research/portal/home/global")
    paths = h.harvest_new_reports(page=fake_page)
    assert paths == []
    assert h._last_run_meta["outcome"] == "EMPTY"
    drift_dir = Path(h._last_run_meta["drift_artifact_dir"])
    assert (drift_dir / "drift_report.json").exists()
    assert (drift_dir / "page_snapshot.png").exists()

    payload = json.loads((drift_dir / "drift_report.json").read_text(encoding="utf-8"))
    assert payload["portal"] == "ms"
    assert len(payload["json_xhr_endpoints"]) == 1
    assert "token=" not in payload["json_xhr_endpoints"][0]["url"]

    events = [json.loads(line) for line in (tmp_path / "a.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    drift_events = [e for e in events if e.get("action_type") == "SELECTOR_DRIFT"]
    assert len(drift_events) == 1
    assert drift_events[0]["status"] == "WARNING"


def test_build_watchlist_queries_interleaves_and_respects_flags(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
jpmm:
  enabled: true
  enable_watchlist_search: true
  max_search_queries: 3
  keyword_watchlist: ['FOMC', 'Yield Curve', 'FOMC']
  author_watchlist: ['Bruce Kasman', 'Jay Barry']
citi:
  enabled: true
  enable_watchlist_search: false
  keyword_watchlist: ['Daily Macro']
""".strip(),
        encoding="utf-8",
    )
    rules = HarvesterRulesEngine(config_path=rules_file)
    auth = MagicMock(spec=PortalAuthManager)
    jpmm = JPMMHarvester(auth_manager=auth, rules_engine=rules, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "jpmm")
    citi = CitiVelocityHarvester(auth_manager=auth, rules_engine=rules, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "citi")

    assert jpmm.build_watchlist_queries() == ["FOMC", "Bruce Kasman", "Yield Curve"]
    assert citi.build_watchlist_queries() == []


def test_harvest_manager_merges_active_watchlist_search_results(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    tracer = RAGTracer(jsonl_path=tmp_path / "t.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
jpmm:
  enabled: true
  enable_watchlist_search: true
  max_search_queries: 2
  categories: ['Economic Research']
  keyword_watchlist: ['FOMC']
  min_download_interval_sec: 0
  max_download_interval_sec: 0
""".strip(),
        encoding="utf-8",
    )
    rules = HarvesterRulesEngine(config_path=rules_file)
    auth = MagicMock(spec=PortalAuthManager)
    auth.check_session_status.return_value = {"status": "ACTIVE"}

    class _SearchMergeHarvester(BasePortalHarvester):
        portal_id = "jpmm"
        portal_name = "JPMM"

        def navigate_to_research(self, page):
            return True

        def discover_reports(self, page, limit=20):
            return [
                DiscoveredReport("jpmm", "GPS-100-0", "Home Macro Note", ["Bruce Kasman"], "", "Economic Research", "https://x/1"),
            ]

        def search_reports(self, page, queries, limit=20):
            return [
                DiscoveredReport("jpmm", "GPS-100-0", "Home Macro Note", ["Bruce Kasman"], "", "Economic Research", "https://x/1"),
                DiscoveredReport("jpmm", "GPS-200-0", "FOMC Preview", ["Michael Feroli"], "", "Economic Research", "https://x/2"),
            ]

        def download_report(self, page, report):
            p = self.format_download_path(report)
            p.write_bytes(f"%PDF-1.4\n{report.report_id}\n%%EOF\n".encode("utf-8"))
            return p

    h = _SearchMergeHarvester(
        auth_manager=auth,
        rules_engine=rules,
        manifest_store=manifest,
        audit_logger=audit,
        output_dir=tmp_path / "jpmm",
    )
    mgr = HarvestManager(
        auth_manager=auth,
        rules_engine=rules,
        manifest_store=manifest,
        audit_logger=audit,
        tracer=tracer,
        pipeline=MagicMock(),
        harvester_factory=lambda *args, **kwargs: h,
    )

    res = mgr.run_harvest("jpmm", max_reports=5, auto_ingest=False, page=_FakePage())
    assert res["status"] == "SUCCESS"
    assert res["discovered_count"] == 2
    assert res["watchlist_discovered"] == 1
    assert res["downloaded_count"] == 2


def test_morgan_stanley_search_reports_regional_feeds_and_search_api(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    auth = MagicMock(spec=PortalAuthManager)
    h = MorganStanleyHarvester(auth_manager=auth, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "ms")

    page = _FakePage("https://ny.matrix.ms.com/eqr/research/portal/home/global")

    def _eval(script: str, arg=None):
        if isinstance(arg, str) and "entityId=AMERICAS" in arg:
            return [
                {
                    "sectionId": "Economics",
                    "sectionContentList": [
                        {
                            "cardList": [
                                {
                                    "type": "REPORT",
                                    "subType": "REPORT",
                                    "reportCardDetail": {
                                        "id": "11111111-2222-3333-4444-555555555555",
                                        "hl": "US Economics: FOMC Outlook",
                                        "pd": "2026-12-13T10:00:00Z",
                                        "topic": "Economics",
                                        "reportUrl": "/eqr/article/webapp/11111111-2222-3333-4444-555555555555",
                                        "a": {"n": "Michael T Gapen"},
                                    },
                                }
                            ]
                        }
                    ],
                }
            ]
        return []

    page._eval_fn = _eval

    def _on_enter(q: str) -> None:
        search_payload = {
            "rcsResponse": {
                "reportcards": [
                    {
                        "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                        "hl": f'<span class="highlight">{q}</span>: Global Rates &amp; FX Update',
                        "pd": "2026-12-14",
                        "reportUrl": "/eqr/article/webapp/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                        "a": {"n": "Matthew Hornbach"},
                    },
                    {
                        "id": "ffffffff-0000-1111-2222-333333333333",
                        "hl": "Audio Podcast Should Be Skipped",
                        "dt": "audio/mp3",
                        "reportUrl": "/eqr/article/webapp/ffffffff-0000-1111-2222-333333333333?rt=audio",
                    },
                ]
            }
        }
        page.emit(
            "response",
            _FakeResp("https://ny.matrix.ms.com/eqr/research/webapp/portalservices/portal-content-service/search", 200, search_payload),
        )

    page._inputs = [_FakeInput(_on_enter)]
    found = h.search_reports(page, queries=["FOMC"], limit=10)
    assert len(found) == 2
    assert {r.report_id for r in found} == {"11111111-222", "aaaaaaaa-bbb"}
    assert any("Matthew Hornbach" in r.authors for r in found)
    assert any(r.title == "FOMC: Global Rates & FX Update" for r in found)


def test_jpmm_graphql_search_extraction_and_search_reports(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    auth = MagicMock(spec=PortalAuthManager)
    h = JPMMHarvester(auth_manager=auth, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "jpmm")

    page = _FakePage("https://markets.jpmorgan.com/jpmm/research")

    def _on_enter(q: str) -> None:
        gql_payload = {
            "data": {
                "researchService": {
                    "research": {
                        "count": 2,
                        "results": [
                            {
                                "id": "GPS-5199999-0",
                                "title": f"{q} Policy Reaction Function",
                                "subtitle": "December Update",
                                "publicationDate": "Sat Dec 12 00:54:25 UTC 2026",
                                "analysts": {
                                    "results": [
                                        {"displayName": "Michael Feroli"},
                                        {"displayName": "Bruce Kasman"},
                                    ]
                                },
                                "businessGroup": {"displayName": "Economic Research"},
                                "documentFormats": [{"mimeType": "application/pdf"}],
                                "videoDetails": None,
                            },
                            {
                                "id": "GPS-5199998-0",
                                "title": "Video Replay Should Be Skipped",
                                "publicationDate": "Sat Dec 12 00:54:25 UTC 2026",
                                "videoDetails": {"duration": 180},
                            },
                        ],
                    }
                }
            }
        }
        page.emit(
            "response",
            _FakeResp("https://markets.jpmorgan.com/research/controller/graphql/query-v2", 200, gql_payload),
        )

    page._inputs = [_FakeInput(_on_enter)]
    found = h.search_reports(page, queries=["FOMC"], limit=10)
    assert len(found) == 1
    assert found[0].report_id == "GPS-5199999-0"
    assert found[0].title == "FOMC Policy Reaction Function: December Update"
    assert found[0].authors == ["Michael Feroli", "Bruce Kasman"]
    assert found[0].publication_date == "2026-12-12"
    assert found[0].category == "Economic Research"
    assert "PubServlet?action=open&doc=GPS-5199999-0.pdf" in found[0].download_url_or_selector


def test_citi_velocity_search_reports_intercepts_marketbuzz_json(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    auth = MagicMock(spec=PortalAuthManager)
    h = CitiVelocityHarvester(auth_manager=auth, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "citi")

    page = _FakePage("https://www.citivelocity.com/cv2/go/Content")

    def _on_enter(q: str) -> None:
        mb_payload = {
            "rsItems": [
                {
                    "id": "CITI-9001",
                    "headline": f"{q} — G10 FX Strategy Weekly",
                    "authorName": "Dirk Willer, Luis Costa",
                    "pubTimeInDate": "2026-12-14T09:00:00Z",
                    "assetClasses": ["FX"],
                    "fdContentType": "Research",
                    "isVideo": False,
                },
                {
                    "id": "CITI-EVT",
                    "headline": "Upcoming Conference Call",
                    "fdContentType": "Events",
                    "isVideo": False,
                },
            ]
        }
        page.emit(
            "response",
            _FakeResp("https://www.citivelocity.com/marketbuzz-content-service/content/search", 200, mb_payload),
        )

    page._inputs = [_FakeInput(_on_enter)]
    found = h.search_reports(page, queries=["FX Strategy"], limit=10)
    assert len(found) == 1
    assert found[0].report_id == "CITI-9001"
    assert found[0].authors == ["Dirk Willer", "Luis Costa"]
    assert found[0].category == "FX Strategy"


def test_gs_marquee_multi_theme_search_and_byline_extraction(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
gs:
  enabled: true
  research_url: https://marquee.gs.com/content/research/themes/homepage.html
  extra_research_urls:
    - https://marquee.gs.com/content/research/themes/homepage-rates.html
    - https://marquee.gs.com/content/research/themes/homepage-fx.html
""".strip(),
        encoding="utf-8",
    )
    rules = HarvesterRulesEngine(config_path=rules_file)
    auth = MagicMock(spec=PortalAuthManager)
    h = GSMarqueeHarvester(auth_manager=auth, rules_engine=rules, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "gs")

    page = _FakePage("https://marquee.gs.com/content/research/themes/homepage.html")

    def _eval(script: str, arg=None):
        if "homepage-rates" in page.url:
            return [
                {
                    "href": "/content/research/en/reports/2026/12/14/abcdef12-3456-7890-abcd-ef1234567890.html",
                    "text": "US Rates Watch: Treasury Supply Outlook",
                    "byline": "By Praveen Korapaty, William Marshall | 14 Dec 2026",
                }
            ]
        return []

    page._eval_fn = _eval
    found = h.search_reports(page, queries=["FOMC"], limit=10)
    assert len(found) == 1
    assert found[0].report_id == "abcdef12-345"
    assert found[0].authors == ["Praveen Korapaty", "William Marshall"]
    assert found[0].download_url_or_selector.endswith(".pdf")
    assert len(page.visited_urls) == 2


def test_configurable_web_harvester_search_reports_for_bnp_and_db(tmp_path: Path) -> None:
    audit = ExternalSourceAuditLogger(jsonl_path=tmp_path / "a.jsonl", db_path=tmp_path / "a.duckdb")
    manifest = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
bnp:
  enabled: true
  research_url: https://markets360.bnpparibas.com/
  extra_research_urls:
    - https://markets360.bnpparibas.com/macro
  search_url_template: https://markets360.bnpparibas.com/search?q={query}
""".strip(),
        encoding="utf-8",
    )
    rules = HarvesterRulesEngine(config_path=rules_file)
    auth = MagicMock(spec=PortalAuthManager)
    bnp = BNPParibasHarvester(auth_manager=auth, rules_engine=rules, manifest_store=manifest, audit_logger=audit, output_dir=tmp_path / "bnp")

    page = _FakePage("https://markets360.bnpparibas.com/")

    def _eval(script: str, arg=None):
        if "window.__" in script:
            if "search?q=FOMC" in page.url:
                return [{"id": "bnp-fomc-1", "title": "BNP FOMC Preview", "authors": ["Calvin Tse"], "pdfUrl": "/reports/bnp-fomc-1.pdf"}]
            if "/macro" in page.url:
                return [{"id": "bnp-macro-1", "title": "Global Macro Outlook", "authors": ["Luigi Speranza"], "pdfUrl": "/reports/bnp-macro-1.pdf"}]
        return []

    page._eval_fn = _eval
    found = bnp.search_reports(page, queries=["FOMC"], limit=10)
    assert {r.report_id for r in found} == {"bnp-macro-1", "bnp-fomc-1"}
    assert "https://markets360.bnpparibas.com/search?q=FOMC" in page.visited_urls

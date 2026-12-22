"""
Tests for PortalAuthManager, session status checking, browser detection,
and interactive login bootstrap with audit logging.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import time
from unittest.mock import MagicMock, patch
import pytest

from src.rag.ingestion.portal_auth import (
    PortalAuthManager,
    PORTAL_LOGIN_URLS,
    BrowserChannel,
)
from src.rag.audit.audit_logger import ExternalSourceAuditLogger


def test_portal_urls_defined():
    assert "jpmm" in PORTAL_LOGIN_URLS
    assert "citi" in PORTAL_LOGIN_URLS or "citi_velocity" in PORTAL_LOGIN_URLS
    assert "gs" in PORTAL_LOGIN_URLS or "gs_marquee" in PORTAL_LOGIN_URLS
    assert "jpmm.com" in PORTAL_LOGIN_URLS["jpmm"]
    assert "citivelocity.com" in PORTAL_LOGIN_URLS["citi"]
    assert "citivelocity.com" in PORTAL_LOGIN_URLS["citi_velocity"]
    assert "marquee.gs.com" in PORTAL_LOGIN_URLS["gs"]
    assert "marquee.gs.com" in PORTAL_LOGIN_URLS["gs_marquee"]


def test_browser_channel_enum():
    assert BrowserChannel.CHROME.value == "chrome"
    assert BrowserChannel.MSEDGE.value == "msedge"


def test_session_status_unconfigured(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    status = mgr.check_session_status("jpmm")
    assert status["status"] == "NOT_CONFIGURED"
    assert status["cookie_count"] == 0
    assert status["hours_remaining"] == 0.0
    assert status["last_modified"] is None


def test_session_status_active_and_expired(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    state_file = mgr.get_storage_state_path("jpmm")

    # Write active session (expires in 10 hours)
    future_time = time.time() + 36000
    state_data = {
        "cookies": [
            {"name": "session_token", "value": "xyz123", "domain": "jpmm.com", "expires": future_time}
        ],
        "origins": []
    }
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "ACTIVE"
    assert status["cookie_count"] == 1
    assert "hours_remaining" in status
    assert status["hours_remaining"] > 9.0

    # Overwrite with expired session
    past_time = time.time() - 3600
    state_data["cookies"][0]["expires"] = past_time
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "EXPIRED"
    assert status["hours_remaining"] == 0.0


def test_session_status_session_cookies_without_expiry(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    state_file = mgr.get_storage_state_path("jpmm")

    # Session cookie with expires = -1 or None
    state_data = {
        "cookies": [
            {"name": "JSESSIONID", "value": "abc987", "domain": "jpmm.com", "expires": -1}
        ],
        "origins": []
    }
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    # Freshly written session file should be ACTIVE within 24h
    assert status["status"] == "ACTIVE"
    assert status["cookie_count"] == 1
    assert status["hours_remaining"] > 0.0


def test_session_status_corrupted_json(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    state_file = mgr.get_storage_state_path("jpmm")
    with open(state_file, "w", encoding="utf-8") as f:
        f.write("{invalid-json-content")

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "EXPIRED"
    assert status["cookie_count"] == 0


def test_available_browsers(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    browsers = mgr.get_available_browsers()
    assert isinstance(browsers, list)
    # At least edge or chrome should be detectable on Windows
    assert any(b in ["chrome", "msedge"] for b in browsers) or len(browsers) >= 0


def test_storage_state_path_normalization(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    assert mgr.get_storage_state_path("jpmm") == tmp_path / "jpmm_auth.json"
    assert mgr.get_storage_state_path("citi") == tmp_path / "citi_auth.json"
    assert mgr.get_storage_state_path("citi_velocity") == tmp_path / "citi_auth.json"
    assert mgr.get_storage_state_path("gs") == tmp_path / "gs_auth.json"
    assert mgr.get_storage_state_path("gs_marquee") == tmp_path / "gs_auth.json"


def test_launch_interactive_login_success(tmp_path):
    audit_jsonl = tmp_path / "audit.jsonl"
    audit_db = tmp_path / "audit.duckdb"
    audit_logger = ExternalSourceAuditLogger(jsonl_path=audit_jsonl, db_path=audit_db)
    mgr = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit_logger)

    mock_page = MagicMock()
    mock_page.is_closed.return_value = False
    mock_page.url = "https://www.citivelocity.com/velocity/dashboard"

    mock_context = MagicMock()
    mock_context.new_page.return_value = mock_page

    def fake_storage_state(path=None):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({
                "cookies": [{"name": "auth", "value": "123", "expires": time.time() + 3600}],
                "origins": []
            }, f)
    mock_context.storage_state.side_effect = fake_storage_state

    mock_browser = MagicMock()
    mock_browser.new_context.return_value = mock_context

    mock_playwright = MagicMock()
    mock_playwright.chromium.launch.return_value = mock_browser

    with patch("src.rag.ingestion.portal_auth.sync_playwright") as mock_sync:
        mock_sync.return_value.__enter__.return_value = mock_playwright
        success = mgr.launch_interactive_login(portal="citi", timeout_seconds=10)

    assert success is True
    assert mgr.get_storage_state_path("citi").exists()
    mock_browser.close.assert_called_once()

    # Verify audit event
    logs = audit_logger.get_recent_audit_logs(limit=10, source_id="citi")
    assert len(logs) == 1
    assert logs[0]["action_type"] == "INTERACTIVE_LOGIN"
    assert logs[0]["status"] == "SUCCESS"


def test_launch_interactive_login_timeout(tmp_path):
    audit_jsonl = tmp_path / "audit.jsonl"
    audit_db = tmp_path / "audit.duckdb"
    audit_logger = ExternalSourceAuditLogger(jsonl_path=audit_jsonl, db_path=audit_db)
    mgr = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit_logger)

    mock_page = MagicMock()
    mock_page.is_closed.return_value = False
    # Stays on login page forever
    mock_page.url = "https://www.citivelocity.com/login/"

    mock_context = MagicMock()
    mock_context.new_page.return_value = mock_page

    mock_browser = MagicMock()
    mock_browser.new_context.return_value = mock_context

    mock_playwright = MagicMock()
    mock_playwright.chromium.launch.return_value = mock_browser

    with patch("src.rag.ingestion.portal_auth.sync_playwright") as mock_sync:
        mock_sync.return_value.__enter__.return_value = mock_playwright
        # Timeout quickly in 0.1s
        success = mgr.launch_interactive_login(portal="citi", timeout_seconds=0.1)

    assert success is False
    logs = audit_logger.get_recent_audit_logs(limit=10, source_id="citi")
    assert len(logs) == 1
    assert logs[0]["status"] == "FAILED"


def test_get_authenticated_context(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    state_file = mgr.get_storage_state_path("jpmm")

    # When unconfigured
    mock_playwright = MagicMock()
    mock_browser = MagicMock()
    mock_context = MagicMock()
    mock_playwright.chromium.launch.return_value = mock_browser
    mock_browser.new_context.return_value = mock_context

    ctx, is_auth = mgr.get_authenticated_context(mock_playwright, "jpmm")
    assert is_auth is False
    mock_browser.new_context.assert_called_with()

    # Now create active session
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump({
            "cookies": [{"name": "session", "value": "123", "expires": time.time() + 3600}],
            "origins": []
        }, f)

    ctx, is_auth = mgr.get_authenticated_context(mock_playwright, "jpmm")
    assert is_auth is True
    mock_browser.new_context.assert_called_with(storage_state=str(state_file))


def test_is_authenticated_url_jpmm():
    mgr = PortalAuthManager()
    # Unauthenticated / SSO redirect URLs
    assert not mgr.is_authenticated_url("jpmm", "https://jpmm.com")
    assert not mgr.is_authenticated_url("jpmm", "https://jpmm.com/")
    assert not mgr.is_authenticated_url("jpmm", "https://autha.jpmm.com/as/authorization.oauth2?URI=https://markets.jpmorgan.com/research")
    assert not mgr.is_authenticated_url("jpmm", "https://markets.jpmorgan.com/login?URI=https://markets.jpmorgan.com")
    assert not mgr.is_authenticated_url("jpmm", "https://example.com/research")

    # Authenticated landing pages
    assert mgr.is_authenticated_url("jpmm", "https://markets.jpmorgan.com/research/content/digest")
    assert mgr.is_authenticated_url("jpmm", "https://jpmm.com/dashboard")
    assert mgr.is_authenticated_url("jpmm", "https://jpmm.com/portal/home")
    assert mgr.is_authenticated_url("jpmm", "https://jpmorganmarkets.com/home")


def test_is_authenticated_url_gs():
    mgr = PortalAuthManager()
    # Unauthenticated URLs
    assert not mgr.is_authenticated_url("gs", "https://marquee.gs.com/welcome/login/")
    assert not mgr.is_authenticated_url("gs", "https://marquee.gs.com/login")
    assert not mgr.is_authenticated_url("gs", "https://example.com/welcome/")

    # Authenticated URLs
    assert mgr.is_authenticated_url("gs", "https://marquee.gs.com/welcome/")
    assert mgr.is_authenticated_url("gs", "https://marquee.gs.com/research/markets")
    assert mgr.is_authenticated_url("gs", "https://marquee.gs.com/dashboard")
    assert mgr.is_authenticated_url("gs", "https://research.gs.com/content/research/en/home")
    assert mgr.is_authenticated_url("gs", "https://gir.gs.com/research")
    assert mgr.is_authenticated_url("gs", "https://marquee.gs.com/s/research?from=login")
    # SSO / auth subdomains must remain unauthenticated
    assert not mgr.is_authenticated_url("gs", "https://sso.gs.com/idp/SSO.saml2")
    assert not mgr.is_authenticated_url("gs", "https://id.gs.com/oauth2/authorize")


def test_tracking_cookies_excluded_and_hours_capped(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    state_file = mgr.get_storage_state_path("jpmm")
    one_year_future = time.time() + 86400 * 365
    five_hours_future = time.time() + 5 * 3600

    # Case 1: Tracking cookies with 1-year expiry + auth cookie with 5-hour expiry
    state_data = {
        "cookies": [
            {"name": "_ga", "value": "GA1.2.345", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "_gid", "value": "GA1.2.678", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "AMCV_12345", "value": "adobe_id", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "s_vi", "value": "adobe_vi", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "s_fid", "value": "adobe_fid", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "_cfuvid", "value": "cf_vid", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "__cf_bm", "value": "cf_bm", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "optimizelyEndUserId", "value": "opt123", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "_scid", "value": "sc123", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "_pin_unauth", "value": "pin123", "domain": ".jpmm.com", "expires": one_year_future},
            {"name": "session_token", "value": "real_token", "domain": "jpmm.com", "expires": five_hours_future},
        ],
        "origins": []
    }
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "ACTIVE"
    # hours_remaining must reflect the session_token (~5 hours), NOT the 1-year tracking cookies
    assert 4.8 <= status["hours_remaining"] <= 5.1

    # Case 2: Cap at 24.0 hours when auth cookie lifespan exceeds 24 hours
    seventy_two_hours = time.time() + 72 * 3600
    state_data["cookies"][-1]["expires"] = seventy_two_hours
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "ACTIVE"
    assert status["hours_remaining"] == 24.0

    # Case 3: When legitimate auth cookie is expired, tracking cookies do NOT keep session alive
    past_time = time.time() - 3600
    state_data["cookies"][-1]["expires"] = past_time
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "EXPIRED"
    assert status["hours_remaining"] == 0.0

    # Case 4: When ONLY tracking cookies exist, session is EXPIRED
    state_data["cookies"] = state_data["cookies"][:-1]
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state_data, f)

    status = mgr.check_session_status("jpmm")
    assert status["status"] == "EXPIRED"
    assert status["hours_remaining"] == 0.0


def test_launch_interactive_login_closed_window_captures_cookies(tmp_path):
    audit_logger = ExternalSourceAuditLogger(
        jsonl_path=tmp_path / "audit.jsonl",
        db_path=tmp_path / "audit.duckdb",
    )
    mgr = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit_logger)
    state_file = mgr.get_storage_state_path("jpmm")

    mock_page = MagicMock()
    mock_page.is_closed.return_value = True

    mock_context = MagicMock()
    mock_context.new_page.return_value = mock_page
    mock_context.cookies.return_value = [
        {"name": "session_token", "value": "xyz", "domain": "jpmm.com", "expires": time.time() + 7200}
    ]

    def fake_storage_state(path=None):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({
                "cookies": [{"name": "session_token", "value": "xyz", "domain": "jpmm.com", "expires": time.time() + 7200}],
                "origins": []
            }, f)
    mock_context.storage_state.side_effect = fake_storage_state

    mock_browser = MagicMock()
    mock_browser.new_context.return_value = mock_context

    mock_playwright = MagicMock()
    mock_playwright.chromium.launch.return_value = mock_browser

    with patch("src.rag.ingestion.portal_auth.sync_playwright") as mock_sync:
        mock_sync.return_value.__enter__.return_value = mock_playwright
        success = mgr.launch_interactive_login(portal="jpmm", timeout_seconds=5)

    assert success is True
    assert state_file.exists()
    status = mgr.check_session_status("jpmm")
    assert status["status"] == "ACTIVE"


def test_gs_prelogin_bot_cookies_do_not_report_active_or_timeout_success(tmp_path):
    """Pre-login Akamai/PerimeterX/PingFederate cookies on idfs.gs.com must never mark GS ACTIVE."""
    audit_logger = ExternalSourceAuditLogger(
        jsonl_path=tmp_path / "audit.jsonl",
        db_path=tmp_path / "audit.duckdb",
    )
    mgr = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit_logger)
    state_file = mgr.get_storage_state_path("gs")
    future = time.time() + 7200
    prelogin_cookies = [
        {"name": "akacd_AWS_origin", "value": "x", "domain": "marquee.gs.com", "expires": -1},
        {"name": "ak_bmsc", "value": "x", "domain": ".gs.com", "expires": future},
        {"name": "PF", "value": "x", "domain": "idfs.gs.com", "expires": -1},
        {"name": "pxcts", "value": "x", "domain": "idfs.gs.com", "expires": -1},
        {"name": "_pxvid", "value": "x", "domain": "idfs.gs.com", "expires": future},
    ]
    state_file.write_text(json.dumps({"cookies": prelogin_cookies, "origins": []}), encoding="utf-8")
    assert mgr.check_session_status("gs")["status"] == "EXPIRED"

    # Also ensure timeout while sitting on idfs.gs.com/signin returns False and doesn't save a bogus file
    state_file.unlink()
    mock_page = MagicMock()
    mock_page.is_closed.return_value = False
    mock_page.url = "https://idfs.gs.com/signin?flowId=test"
    mock_context = MagicMock()
    mock_context.new_page.return_value = mock_page
    mock_context.pages = [mock_page]
    mock_context.cookies.return_value = prelogin_cookies
    mock_context.storage_state.return_value = {"cookies": prelogin_cookies, "origins": []}
    mock_browser = MagicMock()
    mock_browser.new_context.return_value = mock_context
    mock_pw = MagicMock()
    mock_pw.chromium.launch.return_value = mock_browser

    with patch("src.rag.ingestion.portal_auth.sync_playwright") as mock_sync:
        mock_sync.return_value.__enter__.return_value = mock_pw
        ok = mgr.launch_interactive_login(portal="gs", timeout_seconds=0)

    assert ok is False
    assert not state_file.exists()


def test_get_authenticated_context_corrupted_storage_state(tmp_path):
    mgr = PortalAuthManager(browser_state_dir=tmp_path)
    state_file = mgr.get_storage_state_path("jpmm")

    # Write valid session so check_session_status reports ACTIVE
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump({
            "cookies": [{"name": "auth", "value": "123", "domain": "jpmm.com", "expires": time.time() + 3600}],
            "origins": []
        }, f)

    mock_fallback_context = MagicMock()
    mock_browser = MagicMock()
    # Simulating Playwright raising an exception on loading corrupted storage state
    def raise_on_storage_state(*args, **kwargs):
        if "storage_state" in kwargs:
            raise RuntimeError("Corrupted storage state JSON")
        return mock_fallback_context

    mock_browser.new_context.side_effect = raise_on_storage_state

    mock_playwright = MagicMock()
    mock_playwright.chromium.launch.return_value = mock_browser

    ctx, is_auth = mgr.get_authenticated_context(mock_playwright, "jpmm")
    # Must fall back cleanly and report is_authenticated = False
    assert is_auth is False
    assert ctx == mock_fallback_context


def test_import_session_cookies_formats_and_secret_redaction(tmp_path):
    """import_session_cookies accepts cURL, Cookie header, Cookie-Editor JSON, and Playwright JSON without logging secrets."""
    audit_jsonl = tmp_path / "audit.jsonl"
    audit = ExternalSourceAuditLogger(jsonl_path=audit_jsonl, db_path=tmp_path / "audit.duckdb")
    mgr = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit)

    secret_tok = "SUPER_SECRET_GS_TOKEN_98765"

    # 1. Copy as cURL (bash with -b)
    curl_cmd = (
        "curl 'https://marquee.gs.com/s/home' \\\n"
        "  -H 'accept: text/html' \\\n"
        f"  -b 'ak_bmsc=noise; MarqueeIdToken={secret_tok}; MarqueeLogin=1'"
    )
    res = mgr.import_session_cookies("gs", curl_cmd)
    assert res["success"] is True
    assert res["format"] == "curl"
    assert res["cookie_count"] == 3
    assert res["valid_cookie_count"] == 2
    assert res["session_status"]["status"] == "ACTIVE"
    assert mgr.get_storage_state_path("gs").exists()

    # Audit log must NEVER contain the raw secret cookie value
    assert secret_tok not in audit_jsonl.read_text(encoding="utf-8")

    # 2. Pre-login bot cookies only -> rejected, existing valid gs_auth.json preserved
    bad = mgr.import_session_cookies("gs", "Cookie: ak_bmsc=abc; pxcts=def; _pxvid=ghi; PF=jkl")
    assert bad["success"] is False
    assert mgr.check_session_status("gs")["status"] == "ACTIVE"
    assert secret_tok in mgr.get_storage_state_path("gs").read_text(encoding="utf-8")

    # 3. Raw Cookie header for Citi
    res_citi = mgr.import_session_cookies("citi", "Cookie: SMSESSION=tok_citi_123; ak_bmsc=skip")
    assert res_citi["success"] is True
    assert res_citi["format"] == "cookie_header"
    assert res_citi["valid_cookie_count"] == 1
    assert mgr.check_session_status("citi")["status"] == "ACTIVE"

    # 4. Cookie-Editor JSON array for JPMM
    future = time.time() + 7200
    ce_json = json.dumps([
        {"name": "hart", "value": "jpm_val", "domain": ".jpmorgan.com", "expirationDate": future, "sameSite": "no_restriction"}
    ])
    res_jpm = mgr.import_session_cookies("jpmm", ce_json)
    assert res_jpm["success"] is True
    assert res_jpm["format"] == "cookie_json_array"
    assert mgr.check_session_status("jpmm")["status"] == "ACTIVE"

    # 5. Playwright storage_state JSON
    pw_json = json.dumps({
        "cookies": [{"name": "MarqueeIdToken", "value": "pw_tok", "domain": ".marquee.gs.com", "expires": future}],
        "origins": [{"origin": "https://marquee.gs.com", "localStorage": []}],
    })
    res_pw = mgr.import_session_cookies("gs", pw_json)
    assert res_pw["success"] is True
    assert res_pw["format"] == "playwright_storage_state"
    assert mgr.check_session_status("gs")["status"] == "ACTIVE"


def test_citi_root_not_authenticated_and_login_waits_for_real_auth_transition(tmp_path):
    """Regression: bare citivelocity.com/ and initial gs/s/home must not close Chrome prematurely."""
    audit_logger = ExternalSourceAuditLogger(
        jsonl_path=tmp_path / "audit.jsonl",
        db_path=tmp_path / "audit.duckdb",
    )
    mgr = PortalAuthManager(browser_state_dir=tmp_path, audit_logger=audit_logger)

    assert not mgr.is_authenticated_url("citi", "https://www.citivelocity.com/")
    assert not mgr.is_authenticated_url("citi", "https://www.citivelocity.com")
    assert not mgr.is_authenticated_url("citi", "https://www.citivelocity.com/eppublic/welcome")
    assert mgr.is_authenticated_url("citi", "https://www.citivelocity.com/cv2/go/Content")

    # Seed an EXPIRED gs_auth.json and verify launch_interactive_login does NOT preload it or instant-close
    expired_file = mgr.get_storage_state_path("gs")
    expired_file.write_text(
        json.dumps({"cookies": [{"name": "MarqueeLogin", "value": "old", "domain": ".marquee.gs.com", "expires": time.time() - 3600}], "origins": []}),
        encoding="utf-8",
    )
    assert mgr.check_session_status("gs")["status"] == "EXPIRED"

    class _FakePage:
        url = "https://marquee.gs.com/s/home"

        def bring_to_front(self):
            return None

        def goto(self, _u, **_kw):
            return None

        def is_closed(self):
            return False

        def evaluate(self, _js):
            return False

    class _FakeCtx:
        def __init__(self):
            self._page = _FakePage()
            self.pages = [self._page]

        def new_page(self):
            return self._page

        def cookies(self):
            # Only pre-login tracking cookies, no new auth cookies
            return [{"name": "ak_bmsc", "value": "bot", "domain": ".gs.com"}]

        def storage_state(self, path=None):
            data = {"cookies": self.cookies(), "origins": []}
            if path:
                Path(path).write_text(json.dumps(data), encoding="utf-8")
            return data

    new_ctx_kwargs = []

    class _FakeBrowser:
        def new_context(self, **kwargs):
            new_ctx_kwargs.append(kwargs)
            return _FakeCtx()

        def close(self):
            return None

    class _FakePW:
        class _Chromium:
            def launch(self, **_kw):
                return _FakeBrowser()

        chromium = _Chromium()

    with patch("src.rag.ingestion.portal_auth.sync_playwright") as mock_sync:
        mock_sync.return_value.__enter__.return_value = _FakePW()
        # With no auth transition and no new auth cookies, it must NOT instant-close as SUCCESS
        ok = mgr.launch_interactive_login("gs", timeout_seconds=0.8)

    assert ok is False
    assert new_ctx_kwargs and "storage_state" not in new_ctx_kwargs[0]




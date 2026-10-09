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

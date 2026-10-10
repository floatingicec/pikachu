"""
Interactive Browser Authentication & Persistent Session Manager.
Manages persistent session storage files for external institutional dealer portals
(J.P. Morgan Markets, Citi Velocity, Goldman Sachs Marquee) with Chrome and Edge
detection, session expiry tracking, interactive DOM bootstrap, and audit logging.
"""

from datetime import datetime, timezone
from enum import Enum
import json
import os
from pathlib import Path
import shutil
import time
import traceback
from typing import Dict, List, Optional, Tuple, Any, Union

from playwright.sync_api import BrowserContext, sync_playwright

from src.rag.audit.audit_logger import ExternalSourceAuditLogger

# Canonical portal login endpoints
PORTAL_LOGIN_URLS: Dict[str, str] = {
    "jpmm": "https://jpmm.com",
    "citi": "https://www.citivelocity.com/login/",
    "citi_velocity": "https://www.citivelocity.com/login/",
    "gs": "https://marquee.gs.com/welcome/login/",
    "gs_marquee": "https://marquee.gs.com/welcome/login/",
}

# Alias normalization map
PORTAL_CANONICAL_NAMES: Dict[str, str] = {
    "jpmm": "jpmm",
    "citi": "citi",
    "citi_velocity": "citi",
    "gs": "gs",
    "gs_marquee": "gs",
}

PORTAL_DISPLAY_NAMES: Dict[str, str] = {
    "jpmm": "J.P. Morgan Markets",
    "citi": "Citi Velocity",
    "gs": "Goldman Sachs Marquee",
}

PORTAL_DOMAINS: Dict[str, Tuple[str, ...]] = {
    "jpmm": ("jpmm.com", "jpmorgan.com", "jpmorganmarkets.com"),
    "citi": ("citivelocity.com", "citi.com"),
    "gs": ("gs.com", "marquee.gs.com"),
}

TRACKING_COOKIE_PREFIXES: Tuple[str, ...] = (
    "_ga",
    "_gid",
    "AMCV_",
    "s_",
    "_cf",
    "__cf",
    "optimizely",
    "_sc",
    "_pin",
)

MAX_PORTAL_SESSION_HOURS: float = 24.0

DEFAULT_BROWSER_STATE_DIR = Path("config/browser_state")


class BrowserChannel(str, Enum):
    """Supported browser channels with preference for Google Chrome and Microsoft Edge fallback."""
    CHROME = "chrome"
    MSEDGE = "msedge"


class PortalAuthManager:
    """
    Manages Playwright session storage state files (`{portal}_auth.json`),
    detects installed Chromium-based browsers, inspects cookie lifespans,
    and bootstraps interactive DOM authentication sessions.
    """

    def __init__(
        self,
        browser_state_dir: Optional[Union[str, Path]] = None,
        audit_logger: Optional[ExternalSourceAuditLogger] = None,
    ):
        self.browser_state_dir = Path(browser_state_dir) if browser_state_dir else DEFAULT_BROWSER_STATE_DIR
        self.browser_state_dir.mkdir(parents=True, exist_ok=True)
        self.audit_logger = audit_logger if audit_logger is not None else ExternalSourceAuditLogger()

    @staticmethod
    def _normalize_portal(portal: str) -> str:
        """Normalizes alias portal strings (e.g. citi_velocity -> citi)."""
        clean = portal.lower().strip()
        return PORTAL_CANONICAL_NAMES.get(clean, clean)

    def get_storage_state_path(self, portal: str) -> Path:
        """Returns the filesystem path for the portal's storage state JSON file."""
        canon = self._normalize_portal(portal)
        return self.browser_state_dir / f"{canon}_auth.json"

    def get_available_browsers(self) -> List[str]:
        """
        Detects installed Google Chrome and Microsoft Edge executables on the host.
        Returns ordered list with Chrome given primary priority and Edge fallback.
        """
        available: List[str] = []

        # 1. Detect Chrome
        chrome_candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ]
        has_chrome = any(os.path.isfile(p) for p in chrome_candidates) or (
            shutil.which("chrome") is not None
            or shutil.which("google-chrome") is not None
            or shutil.which("google-chrome-stable") is not None
        )
        if has_chrome:
            available.append(BrowserChannel.CHROME.value)

        # 2. Detect Edge
        edge_candidates = [
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]
        has_edge = any(os.path.isfile(p) for p in edge_candidates) or (
            shutil.which("msedge") is not None or shutil.which("edge") is not None
        )
        if has_edge:
            available.append(BrowserChannel.MSEDGE.value)

        return available

    @staticmethod
    def _is_tracking_cookie(name: str) -> bool:
        """Identifies analytical/marketing tracking cookies (GA, Adobe, Cloudflare, Optimizely, Snapchat, Pinterest)."""
        if not name:
            return False
        lower_name = name.lower()
        for pfx in TRACKING_COOKIE_PREFIXES:
            if name.startswith(pfx) or lower_name.startswith(pfx.lower()):
                return True
        return False

    def _is_portal_domain(self, domain: str, portal: str) -> bool:
        """Validates if cookie domain belongs to the target institutional portal."""
        if not domain:
            return True
        canon = self._normalize_portal(portal)
        allowed = PORTAL_DOMAINS.get(canon)
        if not allowed:
            return True
        d_clean = domain.lstrip(".").lower()
        return any(d_clean == target or d_clean.endswith("." + target) or target in d_clean for target in allowed)

    def is_authenticated_url(self, portal: str, current_url: str) -> bool:
        """
        Determines whether the given URL indicates a successfully authenticated session
        for the specified portal.
        """
        if not current_url:
            return False
        canon = self._normalize_portal(portal)

        if canon == "citi":
            return "/login" not in current_url and "citivelocity.com" in current_url
        elif canon == "gs":
            return "/welcome/login" not in current_url and "/login" not in current_url and "marquee.gs.com" in current_url
        elif canon == "jpmm":
            is_jpmm_domain = any(d in current_url for d in ["jpmm.com", "jpmorgan.com", "jpmorganmarkets.com"])
            landing_indicators = ["/research", "/portal", "/dashboard", "/home"]
            has_indicator = any(ind in current_url for ind in landing_indicators)
            return (
                is_jpmm_domain
                and has_indicator
                and "URI=" not in current_url
                and "/login" not in current_url
            )
        return False

    def check_session_status(self, portal: str) -> Dict[str, Any]:
        """
        Checks session persistence status: ACTIVE, EXPIRED, or NOT_CONFIGURED.
        Filters out tracking cookies and irrelevant domains, calculates remaining cookie
        lifespan in hours (capped at 24.0 hours), and records last modified timestamp.
        """
        state_file = self.get_storage_state_path(portal)
        if not state_file.exists():
            return {
                "status": "NOT_CONFIGURED",
                "cookie_count": 0,
                "hours_remaining": 0.0,
                "last_modified": None,
            }

        last_modified = None
        try:
            mtime = state_file.stat().st_mtime
            last_modified = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
            with open(state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return {
                "status": "EXPIRED",
                "cookie_count": 0,
                "hours_remaining": 0.0,
                "last_modified": last_modified,
            }

        cookies = data.get("cookies", [])
        if not isinstance(cookies, list) or len(cookies) == 0:
            return {
                "status": "EXPIRED",
                "cookie_count": 0,
                "hours_remaining": 0.0,
                "last_modified": last_modified,
            }

        canon_portal = self._normalize_portal(portal)

        # Filter out tracking/analytics cookies and cookies outside portal domain
        valid_portal_cookies = [
            c
            for c in cookies
            if isinstance(c, dict)
            and self._is_portal_domain(c.get("domain", ""), canon_portal)
            and not self._is_tracking_cookie(c.get("name", ""))
        ]

        if not valid_portal_cookies:
            return {
                "status": "EXPIRED",
                "cookie_count": len(cookies),
                "hours_remaining": 0.0,
                "last_modified": last_modified,
            }

        now = time.time()
        # Find explicit cookie expiries among valid non-tracking portal cookies
        expiries = [
            c["expires"]
            for c in valid_portal_cookies
            if isinstance(c.get("expires"), (int, float))
            and c["expires"] > 0
        ]

        if expiries:
            max_exp = max(expiries)
            if max_exp > now:
                status = "ACTIVE"
                raw_hours = (max_exp - now) / 3600.0
                hours_remaining = round(min(raw_hours, MAX_PORTAL_SESSION_HOURS), 2)
            else:
                status = "EXPIRED"
                hours_remaining = 0.0
        else:
            # Session cookies without explicit expiration: assume 24h lifespan from mtime
            elapsed_hours = (now - mtime) / 3600.0
            if elapsed_hours < MAX_PORTAL_SESSION_HOURS:
                status = "ACTIVE"
                hours_remaining = round(max(0.0, MAX_PORTAL_SESSION_HOURS - elapsed_hours), 2)
            else:
                status = "EXPIRED"
                hours_remaining = 0.0

        return {
            "status": status,
            "cookie_count": len(cookies),
            "hours_remaining": hours_remaining,
            "last_modified": last_modified,
        }

    def launch_interactive_login(
        self,
        portal: str,
        browser_choice: str = "chrome",
        timeout_seconds: int = 300,
    ) -> bool:
        """
        Launches visible browser DOM window via Playwright (headless=False) for manual authentication.
        Monitors URL navigation away from login pages or cookie arrival, captures storage state,
        and logs the outcome to the ExternalSourceAuditLogger.
        """
        canon_portal = self._normalize_portal(portal)
        login_url = PORTAL_LOGIN_URLS.get(canon_portal) or PORTAL_LOGIN_URLS.get(portal)
        if not login_url:
            raise ValueError(f"Unknown portal: {portal}")

        display_name = PORTAL_DISPLAY_NAMES.get(canon_portal, f"Dealer Portal {canon_portal.upper()}")
        state_path = self.get_storage_state_path(canon_portal)
        start_time = time.time()
        success = False
        error_msg = None
        stack_trace = None

        # Build fallback channel sequence
        channels_to_try: List[Optional[str]] = [browser_choice]
        fallback_ch = "msedge" if browser_choice == "chrome" else "chrome"
        if fallback_ch not in channels_to_try:
            channels_to_try.append(fallback_ch)
        channels_to_try.append(None)  # Bundled chromium fallback

        # Launch args for interactive foreground window display
        launch_args = [
            "--start-maximized",
            "--window-position=50,50",
            "--disable-blink-features=AutomationControlled",
            "--no-default-browser-check",
        ]

        try:
            with sync_playwright() as p:
                browser = None
                for ch in channels_to_try:
                    try:
                        if ch:
                            browser = p.chromium.launch(headless=False, channel=ch, args=launch_args)
                        else:
                            browser = p.chromium.launch(headless=False, args=launch_args)
                        break
                    except Exception:
                        continue

                if browser is None:
                    raise RuntimeError(f"Unable to launch browser channel {browser_choice} or fallbacks.")

                # If existing state exists, reuse it to preserve established session context
                context_kwargs = {"no_viewport": True}
                if state_path.exists():
                    try:
                        context = browser.new_context(storage_state=str(state_path), **context_kwargs)
                    except Exception:
                        context = browser.new_context(**context_kwargs)
                else:
                    context = browser.new_context(**context_kwargs)

                page = context.new_page()
                try:
                    page.bring_to_front()
                except Exception:
                    pass

                # Navigate with domcontentloaded to pop UI immediately without blocking on tracking/CDNs
                try:
                    page.goto(login_url, wait_until="domcontentloaded", timeout=45000)
                except Exception as nav_exc:
                    logger.warning(f"Initial navigation notice for {canon_portal} ({login_url}): {nav_exc}")

                try:
                    page.bring_to_front()
                except Exception:
                    pass

                poll_interval = 0.5
                while time.time() - start_time < timeout_seconds:
                    if page.is_closed():
                        try:
                            cookies = context.cookies()
                            if len(cookies) > 0:
                                state_path.parent.mkdir(parents=True, exist_ok=True)
                                context.storage_state(path=str(state_path))
                        except Exception:
                            pass
                        if state_path.exists() and self.check_session_status(canon_portal)["status"] == "ACTIVE":
                            success = True
                        break

                    current_url = ""
                    try:
                        current_url = page.url or ""
                    except Exception:
                        break

                    # Detect redirection away from institutional login page
                    if self.is_authenticated_url(canon_portal, current_url):
                        # Brief stabilization to let security cookies/local storage settle
                        time.sleep(1.0)
                        state_path.parent.mkdir(parents=True, exist_ok=True)
                        context.storage_state(path=str(state_path))
                        success = True
                        break

                    time.sleep(poll_interval)

                try:
                    browser.close()
                except Exception:
                    pass

                if not success and time.time() - start_time >= timeout_seconds:
                    error_msg = f"Interactive login timed out after {timeout_seconds} seconds."
                elif not success:
                    error_msg = "Browser was closed before authentication completed."

        except Exception as exc:
            success = False
            error_msg = str(exc)
            stack_trace = traceback.format_exc()

        latency_ms = (time.time() - start_time) * 1000.0
        status_str = "SUCCESS" if success else "FAILED"

        if self.audit_logger:
            self.audit_logger.log_event(
                source_id=canon_portal,
                source_name=display_name,
                action_type="INTERACTIVE_LOGIN",
                status=status_str,
                latency_ms=latency_ms,
                endpoint_or_url=login_url,
                request_details={"browser_choice": browser_choice, "timeout_seconds": timeout_seconds},
                response_details={"success": success},
                artifacts_generated=[str(state_path)] if success else [],
                error_message=error_msg,
                stack_trace=stack_trace,
            )

        return success

    def get_authenticated_context(
        self,
        playwright: Any,
        portal: str,
        headless: bool = True,
        browser_choice: str = "chrome",
    ) -> Tuple[BrowserContext, bool]:
        """
        Creates a Playwright BrowserContext initialized with the persistent storage state if active.
        Returns a tuple of `(context, is_authenticated)`.
        """
        canon_portal = self._normalize_portal(portal)
        state_path = self.get_storage_state_path(canon_portal)
        session_info = self.check_session_status(canon_portal)
        is_authenticated = session_info["status"] == "ACTIVE"

        channels_to_try: List[Optional[str]] = [browser_choice]
        fallback_ch = "msedge" if browser_choice == "chrome" else "chrome"
        if fallback_ch not in channels_to_try:
            channels_to_try.append(fallback_ch)
        channels_to_try.append(None)

        browser = None
        for ch in channels_to_try:
            try:
                if ch:
                    browser = playwright.chromium.launch(headless=headless, channel=ch)
                else:
                    browser = playwright.chromium.launch(headless=headless)
                break
            except Exception:
                continue

        if browser is None:
            raise RuntimeError(f"Unable to launch browser for portal {portal}.")

        if is_authenticated and state_path.exists():
            try:
                context = browser.new_context(storage_state=str(state_path))
            except Exception:
                context = browser.new_context()
                is_authenticated = False
        else:
            context = browser.new_context()
            is_authenticated = False

        return context, is_authenticated

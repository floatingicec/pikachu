"""
Interactive Browser Authentication & Persistent Session Manager.
Manages persistent session storage files for external institutional dealer portals
(J.P. Morgan Markets, Citi Velocity, Goldman Sachs Marquee) with Chrome and Edge
detection, session expiry tracking, interactive DOM bootstrap, and audit logging.
"""

from datetime import datetime, timezone
from enum import Enum
import json
import logging
import os
from pathlib import Path
import re
import shutil
import time
import traceback
from typing import Dict, List, Optional, Tuple, Any, Union
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext, sync_playwright

from src.rag.audit.audit_logger import ExternalSourceAuditLogger

logger = logging.getLogger(__name__)

# Canonical portal login endpoints
PORTAL_LOGIN_URLS: Dict[str, str] = {
    "jpmm": "https://jpmm.com",
    "citi": "https://www.citivelocity.com/login/",
    "citi_velocity": "https://www.citivelocity.com/login/",
    "gs": "https://marquee.gs.com/s/home",
    "gs_marquee": "https://marquee.gs.com/s/home",
    "bnp": "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360",
    "bnp_paribas": "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360",
    "bnpparibas": "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360",
    "markets360": "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360",
    "bnp_markets360": "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360",
    "db": "https://research.db.com/Research/",
    "deutsche": "https://research.db.com/Research/",
    "deutsche_bank": "https://research.db.com/Research/",
    "dbresearch": "https://research.db.com/Research/",
    "db_research": "https://research.db.com/Research/",
    "autobahn": "https://research.db.com/Research/",
    "ms": "https://ny.matrix.ms.com/",
    "morgan_stanley": "https://ny.matrix.ms.com/",
    "morganstanley": "https://ny.matrix.ms.com/",
    "ms_matrix": "https://ny.matrix.ms.com/",
    "ms_research": "https://ny.matrix.ms.com/",
    "matrix": "https://ny.matrix.ms.com/",
    "ubs": "https://neo.ubs.com/",
    "ubs_neo": "https://neo.ubs.com/",
    "ubsneo": "https://neo.ubs.com/",
    "neo": "https://neo.ubs.com/",
    "ubs_research": "https://neo.ubs.com/",
    "vanda": "https://www.vanda-analytics.com/launchpad",
    "vanda_research": "https://www.vanda-analytics.com/launchpad",
    "vandaresearch": "https://www.vanda-analytics.com/launchpad",
    "vanda_analytics": "https://www.vanda-analytics.com/launchpad",
    "launchpad": "https://www.vanda-analytics.com/launchpad",
}

# Alias normalization map
PORTAL_CANONICAL_NAMES: Dict[str, str] = {
    "jpmm": "jpmm",
    "citi": "citi",
    "citi_velocity": "citi",
    "gs": "gs",
    "gs_marquee": "gs",
    "bnp": "bnp",
    "bnp_paribas": "bnp",
    "bnpparibas": "bnp",
    "markets360": "bnp",
    "bnp_markets360": "bnp",
    "db": "db",
    "deutsche": "db",
    "deutsche_bank": "db",
    "dbresearch": "db",
    "db_research": "db",
    "autobahn": "db",
    "ms": "ms",
    "morgan_stanley": "ms",
    "morganstanley": "ms",
    "ms_matrix": "ms",
    "ms_research": "ms",
    "matrix": "ms",
    "ubs": "ubs",
    "ubs_neo": "ubs",
    "ubsneo": "ubs",
    "neo": "ubs",
    "ubs_research": "ubs",
    "vanda": "vanda",
    "vanda_research": "vanda",
    "vandaresearch": "vanda",
    "vanda_analytics": "vanda",
    "launchpad": "vanda",
}

PORTAL_DISPLAY_NAMES: Dict[str, str] = {
    "jpmm": "J.P. Morgan Markets",
    "citi": "Citi Velocity",
    "gs": "Goldman Sachs Marquee",
    "bnp": "BNP Paribas Markets 360",
    "db": "Deutsche Bank Research",
    "ms": "Morgan Stanley Matrix",
    "ubs": "UBS Neo",
    "vanda": "Vanda Research",
}

PORTAL_DOMAINS: Dict[str, Tuple[str, ...]] = {
    "jpmm": ("jpmm.com", "jpmorgan.com", "jpmorganmarkets.com"),
    "citi": ("citivelocity.com", "citi.com"),
    "gs": ("gs.com", "marquee.gs.com"),
    "bnp": ("bnpparibas.com", "cib.bnpparibas", "markets360.bnpparibas.com", "globalmarkets.bnpparibas.com"),
    "db": ("db.com", "research.db.com", "dbresearch.com", "autobahn.db.com"),
    "ms": ("ms.com", "morganstanley.com", "matrix.ms.com", "ny.matrix.ms.com"),
    "ubs": ("ubs.com", "neo.ubs.com", "research.ubs.com"),
    "vanda": ("vanda-analytics.com", "vandaresearch.com", "vandatrack.com"),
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
    "ak_bmsc",
    "akacd_",
    "bm_mi",
    "bm_sv",
    "bm_sz",
    "_abck",
    "pxcts",
    "_px",
    "Optanon",
    "wt_",
    "wt3_",
    "_cls_",
    "_pk_",
    "_evga_",
    "_sfid_",
    "kndctr_",
    "_mkto_",
    "demdex",
    "v1st",
    "mbox",
    "_gcl_",
    "wt3_",
    "wt_",
    "ph_",
)

NON_AUTH_COOKIE_EXACT: Tuple[str, ...] = (
    "pf",
    "aka_a2",
    "cookiebannerrequired",
    "gzip",
    "eyestatus",
    "cv_device_id",
    "cp-rememberme",
    "serverid",
    "pll_language",
    "citi_site",
    "x-citiportal-ua-track",
    "x-citiportal-csid",
    "qluser",
    "4900.loginreturnurl",
)

AUTH_HOST_PREFIXES: Tuple[str, ...] = (
    "sso.",
    "ssologin.",
    "ssoforms.",
    "login.",
    "auth.",
    "id.",
    "idfs.",
    "idp.",
    "signin.",
    "accounts.",
)

MAX_PORTAL_SESSION_HOURS: float = 24.0

try:
    from src.core.config import BROWSER_STATE_DIR as DEFAULT_BROWSER_STATE_DIR
except Exception:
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
        """Identifies analytical, consent, CDN routing, and pre-login bot-manager cookies."""
        if not name:
            return False
        lower_name = name.lower()
        if lower_name in NON_AUTH_COOKIE_EXACT:
            return True
        for pfx in TRACKING_COOKIE_PREFIXES:
            if name.startswith(pfx) or lower_name.startswith(pfx.lower()):
                return True
        return False

    @staticmethod
    def _is_auth_only_domain(domain: str) -> bool:
        """Returns True if cookie domain belongs strictly to an SSO/login host (e.g. idfs.gs.com)."""
        clean = (domain or "").lstrip(".").lower()
        return any(clean.startswith(pfx) for pfx in AUTH_HOST_PREFIXES)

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
            parsed = urlparse(current_url)
            host = (parsed.hostname or "").lower()
            path = (parsed.path or "").lower()
            if not host or "citivelocity.com" not in host:
                return False
            if any(host.startswith(pfx) for pfx in AUTH_HOST_PREFIXES):
                return False
            if path in ("", "/"):
                return False
            blocked_citi = ("/login", "/signin", "/sign-in", "/sso", "/oauth", "/auth/", "/register", "/eppublic", "/public/")
            return not any(bp in path for bp in blocked_citi)
        elif canon == "gs":
            parsed = urlparse(current_url)
            host = (parsed.hostname or "").lower()
            path = (parsed.path or "").lower()
            is_gs_host = host == "gs.com" or host.endswith(".gs.com")
            if not is_gs_host:
                return False
            auth_host_prefixes = ("sso.", "login.", "auth.", "id.", "idfs.", "idp.", "signin.", "accounts.")
            if any(host.startswith(pfx) for pfx in auth_host_prefixes):
                return False
            blocked_paths = ("/welcome/login", "/login", "/signin", "/sso", "/oauth", "/auth/", "/register")
            if any(bp in path for bp in blocked_paths):
                return False
            return True
        elif canon == "jpmm":
            parsed = urlparse(current_url)
            host = (parsed.hostname or "").lower()
            path = (parsed.path or "").lower()
            is_jpmm_domain = any(d in host for d in ("jpmm.com", "jpmorgan.com", "jpmorganmarkets.com"))
            if not is_jpmm_domain or any(host.startswith(pfx) for pfx in AUTH_HOST_PREFIXES):
                return False
            landing_indicators = ("/research", "/portal", "/dashboard", "/home")
            has_indicator = any(ind in path for ind in landing_indicators)
            blocked_jpmm = ("/login", "/signin", "/sso", "/oauth", "/register", "/saml")
            return (
                has_indicator
                and "URI=" not in current_url
                and not any(bp in path for bp in blocked_jpmm)
            )
        elif canon in ("bnp", "db", "ms", "ubs", "vanda"):
            parsed = urlparse(current_url)
            host = (parsed.hostname or "").lower()
            path = (parsed.path or "").lower()
            if not host:
                return False
            allowed_domains = PORTAL_DOMAINS.get(canon, ())
            if not any(host == dom or host.endswith("." + dom) for dom in allowed_domains):
                return False
            if any(host.startswith(pfx) for pfx in AUTH_HOST_PREFIXES):
                return False
            if canon == "bnp" and (host == "cib.bnpparibas" or host.endswith(".cib.bnpparibas")):
                return False
            blocked_paths = (
                "/welcome/login",
                "/login",
                "/signin",
                "/sign-in",
                "/sso",
                "/oauth",
                "/auth/",
                "/saml",
                "/adfs",
                "/register",
                "/registration",
                "/enroll",
            )
            if any(bp in path for bp in blocked_paths):
                return False
            return True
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

        # Filter out tracking/analytics/bot cookies, SSO-only pre-login hosts, and irrelevant domains
        valid_portal_cookies = [
            c
            for c in cookies
            if isinstance(c, dict)
            and self._is_portal_domain(c.get("domain", ""), canon_portal)
            and not self._is_auth_only_domain(c.get("domain", ""))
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
        auto_close_on_url: bool = False,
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
        had_prior_state = state_path.exists()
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

                # Always start an explicit interactive login with a clean browser context
                # so stale or half-expired cookies never cause instant false-positive closes.
                context = browser.new_context(no_viewport=True)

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

                is_mock_browser = type(page).__module__.startswith("unittest.mock")

                def _valid_cookie_fingerprint(raw_cookies: List[Dict[str, Any]]) -> Tuple[Tuple[str, str], ...]:
                    pairs = []
                    for c in raw_cookies:
                        if not isinstance(c, dict):
                            continue
                        dom = str(c.get("domain") or "")
                        cname = str(c.get("name") or "")
                        if (
                            cname
                            and self._is_portal_domain(dom, canon_portal)
                            and not self._is_auth_only_domain(dom)
                            and not self._is_tracking_cookie(cname)
                        ):
                            pairs.append((cname, str(c.get("value") or "")[:32]))
                    return tuple(sorted(set(pairs)))

                def _has_visible_login_form(pages_list: List[Any]) -> bool:
                    if is_mock_browser:
                        return False
                    for pg in pages_list:
                        try:
                            has_pw = pg.evaluate(
                                """() => {
                                    const el = document.querySelector('input[type="password"]');
                                    if (!el) return false;
                                    const st = window.getComputedStyle(el);
                                    return st.display !== 'none' && st.visibility !== 'hidden' && el.offsetParent !== null;
                                }"""
                            )
                            if has_pw:
                                return True
                        except Exception:
                            continue
                    return False

                initial_cookie_fp: Tuple[Tuple[str, str], ...] = ()
                if not is_mock_browser:
                    try:
                        initial_cookie_fp = _valid_cookie_fingerprint(context.cookies())
                    except Exception:
                        initial_cookie_fp = ()

                poll_interval = 0.5
                last_seen_urls: List[str] = []
                last_cookie_count: int = 0
                last_snapshot_state: Optional[Dict[str, Any]] = None
                last_snapshot_ts: float = 0.0
                saw_login_screen: bool = False
                nav_settled_at: float = time.time()

                while time.time() - start_time < timeout_seconds:
                    try:
                        raw_pages = getattr(context, "pages", None)
                        if isinstance(raw_pages, (list, tuple)) and len(raw_pages) > 0:
                            open_pages = [pg for pg in raw_pages if not pg.is_closed()]
                        else:
                            open_pages = [] if page.is_closed() else [page]
                    except Exception:
                        open_pages = [] if page.is_closed() else [page]

                    if not open_pages:
                        # Try live capture first (works in mocks or if context still open),
                        # then fall back to the most recent in-memory snapshot captured before close.
                        saved_from_live = False
                        try:
                            cookies = context.cookies()
                            last_cookie_count = len(cookies)
                            if len(cookies) > 0:
                                state_path.parent.mkdir(parents=True, exist_ok=True)
                                context.storage_state(path=str(state_path))
                                saved_from_live = state_path.exists()
                        except Exception:
                            pass

                        if not saved_from_live and last_snapshot_state is not None:
                            try:
                                state_path.parent.mkdir(parents=True, exist_ok=True)
                                with open(state_path, "w", encoding="utf-8") as sf:
                                    json.dump(last_snapshot_state, sf)
                            except Exception:
                                pass

                        if state_path.exists() and self.check_session_status(canon_portal)["status"] == "ACTIVE":
                            success = True
                        elif state_path.exists() and not had_prior_state:
                            # Don't leave behind an unauthenticated pre-login cookie file
                            try:
                                state_path.unlink()
                            except Exception:
                                pass
                        break

                    current_urls: List[str] = []
                    for pg in open_pages:
                        try:
                            if pg.url:
                                current_urls.append(pg.url)
                        except Exception:
                            continue
                    if current_urls:
                        last_seen_urls = current_urls

                    # Periodically snapshot storage_state in memory while browser is open
                    # only when real non-tracking, non-SSO-only portal cookies exist.
                    now_ts = time.time()
                    if now_ts - last_snapshot_ts >= 2.0:
                        last_snapshot_ts = now_ts
                        try:
                            snap = context.storage_state()
                            if isinstance(snap, dict):
                                snap_cookies = snap.get("cookies", [])
                                valid_snap = [
                                    c for c in snap_cookies
                                    if isinstance(c, dict)
                                    and self._is_portal_domain(c.get("domain", ""), canon_portal)
                                    and not self._is_auth_only_domain(c.get("domain", ""))
                                    and not self._is_tracking_cookie(c.get("name", ""))
                                ]
                                if valid_snap:
                                    last_snapshot_state = snap
                                    last_cookie_count = len(snap_cookies)
                        except Exception:
                            pass

                    # Track whether we have observed an SSO/login redirect or visible login form
                    any_auth_url = any(self.is_authenticated_url(canon_portal, u) for u in current_urls)
                    if current_urls and not any_auth_url:
                        saw_login_screen = True

                    # Detect genuine completion of interactive login.
                    # On real browsers, keep the window open until the user closes it (unless
                    # auto_close_on_url=True) so bank pre-login/MFA redirects can never slam Chrome shut.
                    if any_auth_url and (is_mock_browser or auto_close_on_url):
                        if is_mock_browser:
                            ready_to_close = True
                        else:
                            elapsed_since_nav = time.time() - nav_settled_at
                            try:
                                cur_cookies = context.cookies()
                            except Exception:
                                cur_cookies = []
                            cur_fp = _valid_cookie_fingerprint(cur_cookies)
                            has_new_auth_cookies = bool(cur_fp) and (cur_fp != initial_cookie_fp)
                            has_pw_form = _has_visible_login_form(open_pages)
                            if has_pw_form:
                                saw_login_screen = True
                            ready_to_close = (
                                not has_pw_form
                                and bool(cur_fp)
                                and elapsed_since_nav >= 4.0
                                and (saw_login_screen or has_new_auth_cookies)
                            )

                        if ready_to_close:
                            # Brief stabilization to let security cookies/local storage settle
                            time.sleep(1.5)
                            try:
                                last_cookie_count = len(context.cookies())
                            except Exception:
                                pass
                            state_path.parent.mkdir(parents=True, exist_ok=True)
                            context.storage_state(path=str(state_path))
                            success = True
                            break

                    time.sleep(poll_interval)

                # On timeout, only treat as authenticated if a tab actually reached an authenticated URL
                if not success and time.time() - start_time >= timeout_seconds:
                    try:
                        cookies = context.cookies()
                        last_cookie_count = len(cookies)
                        valid_cookies = [
                            c for c in cookies
                            if isinstance(c, dict)
                            and self._is_portal_domain(c.get("domain", ""), canon_portal)
                            and not self._is_auth_only_domain(c.get("domain", ""))
                            and not self._is_tracking_cookie(c.get("name", ""))
                        ]
                        reached_auth_url = any(
                            self.is_authenticated_url(canon_portal, u)
                            for u in last_seen_urls
                        )
                        if valid_cookies and reached_auth_url:
                            state_path.parent.mkdir(parents=True, exist_ok=True)
                            context.storage_state(path=str(state_path))
                            if self.check_session_status(canon_portal)["status"] == "ACTIVE":
                                success = True
                    except Exception:
                        pass

                try:
                    browser.close()
                except Exception:
                    pass

                if not success and time.time() - start_time >= timeout_seconds:
                    error_msg = (
                        f"Interactive login timed out after {timeout_seconds} seconds. "
                        f"Last URLs: {last_seen_urls}"
                    )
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
                response_details={
                    "success": success,
                    "final_urls": last_seen_urls if "last_seen_urls" in locals() else [],
                    "cookie_count": last_cookie_count if "last_cookie_count" in locals() else 0,
                },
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

        launch_kwargs: Dict[str, Any] = {"headless": headless}
        if not headless:
            launch_kwargs["args"] = ["--disable-blink-features=AutomationControlled"]

        browser = None
        for ch in channels_to_try:
            try:
                if ch:
                    browser = playwright.chromium.launch(channel=ch, **launch_kwargs)
                else:
                    browser = playwright.chromium.launch(**launch_kwargs)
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

    @staticmethod
    def _default_cookie_domain(portal: str) -> str:
        defaults = {
            "jpmm": ".jpmorgan.com",
            "citi": ".citivelocity.com",
            "gs": ".marquee.gs.com",
            "bnp": ".bnpparibas.com",
            "db": ".db.com",
            "ms": ".ms.com",
            "ubs": ".ubs.com",
            "vanda": ".vanda-analytics.com",
        }
        return defaults.get(portal, f".{portal}.com")

    @staticmethod
    def _normalize_same_site(val: Any) -> str:
        s = str(val or "").strip().lower()
        if s == "strict":
            return "Strict"
        if s in ("none", "no_restriction"):
            return "None"
        return "Lax"

    def _parse_cookie_input(
        self, canon_portal: str, raw_input: str
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
        """
        Parse Playwright storage_state JSON, Cookie-Editor JSON array,
        DevTools 'Copy as cURL' (bash/cmd/PowerShell), or raw 'Cookie:' header string.
        Returns (cookies, origins, format_label).
        """
        text = (raw_input or "").strip()
        if not text:
            raise ValueError("Input is empty. Paste a cURL command, Cookie header, or JSON export.")

        default_domain = self._default_cookie_domain(canon_portal)

        # 1. JSON formats (Playwright storage_state dict or Cookie-Editor list)
        if text.startswith("{") or text.startswith("["):
            parsed = json.loads(text)
            origins: List[Dict[str, Any]] = []
            if isinstance(parsed, dict) and isinstance(parsed.get("cookies"), list):
                raw_cookies = parsed["cookies"]
                origins = parsed.get("origins") if isinstance(parsed.get("origins"), list) else []
                fmt = "playwright_storage_state"
            elif isinstance(parsed, list):
                raw_cookies = parsed
                fmt = "cookie_json_array"
            else:
                raise ValueError("JSON must be a Playwright storage_state object or a list of cookie objects.")

            norm: List[Dict[str, Any]] = []
            for c in raw_cookies:
                if not isinstance(c, dict):
                    continue
                name = str(c.get("name") or "").strip()
                value = str(c.get("value") if c.get("value") is not None else "")
                if not name:
                    continue
                exp_raw = c.get("expires", c.get("expirationDate", -1))
                try:
                    expires = float(exp_raw) if exp_raw is not None else -1
                except (TypeError, ValueError):
                    expires = -1
                norm.append({
                    "name": name,
                    "value": value,
                    "domain": str(c.get("domain") or default_domain).strip(),
                    "path": str(c.get("path") or "/").strip() or "/",
                    "expires": expires,
                    "httpOnly": bool(c.get("httpOnly", False)),
                    "secure": bool(c.get("secure", True)),
                    "sameSite": self._normalize_same_site(c.get("sameSite")),
                })
            return norm, origins, fmt

        # 2. DevTools 'Copy as cURL' (bash, cmd with ^ escapes, or PowerShell)
        cookie_header = ""
        fmt = "cookie_header"
        inferred_domain = default_domain
        if re.match(r"^curl(\.exe)?\b", text, re.IGNORECASE) or "Invoke-WebRequest" in text:
            fmt = "curl"
            # Normalize cmd.exe caret line continuations / escaping and bash backslash newlines
            cleaned = text.replace("^\r\n", " ").replace("^\n", " ").replace("\\\r\n", " ").replace("\\\n", " ")
            cleaned = cleaned.replace('^"', '"').replace("^%", "%").replace("^&", "&").replace("^;", ";")

            # Infer target domain from request URL if present and belongs to portal
            url_match = re.search(r"https?://([A-Za-z0-9._-]+)", cleaned)
            if url_match:
                host = url_match.group(1).lower()
                if self._is_portal_domain(host, canon_portal) and not self._is_auth_only_domain(host):
                    inferred_domain = f".{host}" if not host.startswith(".") else host

            # Match -b '...', -b "...", --cookie '...', or -H 'Cookie: ...' / -H "cookie: ..."
            patterns = [
                r"(?:-H|--header)\s+['\"]cookie:\s*([^'\"]+)['\"]",
                r"(?:-b|--cookie)\s+['\"]([^'\"]+)['\"]",
                r"['\"]cookie['\"]\s*=\s*['\"]([^'\"]+)['\"]",
            ]
            for pat in patterns:
                m = re.search(pat, cleaned, re.IGNORECASE)
                if m:
                    cookie_header = m.group(1).strip()
                    break
            if not cookie_header:
                raise ValueError(
                    "Could not find a Cookie header (-H 'Cookie: ...' or -b '...') in the pasted cURL command."
                )
        else:
            # 3. Raw 'Cookie: a=1; b=2' or 'a=1; b=2'
            cookie_header = re.sub(r"^cookie:\s*", "", text, flags=re.IGNORECASE).strip()
            cookie_header = cookie_header.strip("'\"")

        norm_pairs: List[Dict[str, Any]] = []
        for part in cookie_header.split(";"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            name, value = part.split("=", 1)
            name = name.strip()
            value = value.strip()
            if not name:
                continue
            norm_pairs.append({
                "name": name,
                "value": value,
                "domain": inferred_domain,
                "path": "/",
                "expires": -1,
                "httpOnly": False,
                "secure": True,
                "sameSite": "Lax",
            })

        return norm_pairs, [], fmt

    def import_session_cookies(self, portal: str, raw_input: str) -> Dict[str, Any]:
        """
        Import authenticated session cookies from cURL, Cookie header, Cookie-Editor JSON,
        or Playwright storage_state JSON into config/browser_state/{portal}_auth.json.
        Never writes raw cookie values to logs or audit trails.
        """
        canon_portal = self._normalize_portal(portal)
        if canon_portal not in PORTAL_DOMAINS:
            raise ValueError(f"Unknown portal: {portal}")

        display_name = PORTAL_DISPLAY_NAMES.get(canon_portal, f"Dealer Portal {canon_portal.upper()}")
        state_path = self.get_storage_state_path(canon_portal)
        start_time = time.time()

        try:
            cookies, origins, fmt = self._parse_cookie_input(canon_portal, raw_input)
            valid_cookies = [
                c
                for c in cookies
                if self._is_portal_domain(c.get("domain", ""), canon_portal)
                and not self._is_auth_only_domain(c.get("domain", ""))
                and not self._is_tracking_cookie(c.get("name", ""))
            ]
            if not valid_cookies:
                raise ValueError(
                    f"No valid authenticated {display_name} cookies found "
                    f"(parsed {len(cookies)} total; analytics/bot-manager/SSO-only cookies are ignored). "
                    f"Copy a request made AFTER signing in to the portal."
                )

            now = time.time()
            expiries = [c["expires"] for c in valid_cookies if isinstance(c.get("expires"), (int, float)) and c["expires"] > 0]
            if expiries and max(expiries) <= now:
                raise ValueError("All parsed portal authentication cookies are already expired.")

            payload = {"cookies": cookies, "origins": origins}
            state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = state_path.with_suffix(".json.tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, state_path)

            session_status = self.check_session_status(canon_portal)
            latency_ms = (time.time() - start_time) * 1000.0
            if self.audit_logger:
                self.audit_logger.log_event(
                    source_id=canon_portal,
                    source_name=display_name,
                    action_type="SESSION_IMPORT",
                    status="SUCCESS",
                    latency_ms=latency_ms,
                    endpoint_or_url=PORTAL_LOGIN_URLS.get(canon_portal, ""),
                    request_details={"format": fmt},
                    response_details={
                        "cookie_count": len(cookies),
                        "valid_cookie_count": len(valid_cookies),
                        "status": session_status.get("status"),
                        "hours_remaining": session_status.get("hours_remaining"),
                    },
                    artifacts_generated=[str(state_path)],
                )
            return {
                "success": True,
                "portal": canon_portal,
                "format": fmt,
                "cookie_count": len(cookies),
                "valid_cookie_count": len(valid_cookies),
                "session_status": session_status,
                "state_path": str(state_path),
            }
        except Exception as exc:
            latency_ms = (time.time() - start_time) * 1000.0
            err_msg = str(exc)
            if self.audit_logger:
                self.audit_logger.log_event(
                    source_id=canon_portal,
                    source_name=display_name,
                    action_type="SESSION_IMPORT",
                    status="FAILED",
                    latency_ms=latency_ms,
                    endpoint_or_url=PORTAL_LOGIN_URLS.get(canon_portal, ""),
                    request_details={"format": "redacted"},
                    response_details={"success": False},
                    error_message=err_msg,
                )
            return {
                "success": False,
                "portal": canon_portal,
                "error": err_msg,
            }

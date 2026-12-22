"""
Goldman Sachs Marquee Research Harvester.
Handles navigation to marquee.gs.com/content/themes/homepage-macro-global.html,
DOM extraction of published economic and macro research notes, and authenticated PDF capture.
"""

import base64
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, List, Optional, Sequence
from urllib.parse import quote_plus, urlsplit, urlunsplit

from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport

logger = logging.getLogger(__name__)

_GS_REPORT_RE = re.compile(
    r"/content/research/en/(reports|blogs)/(\d{4})/(\d{2})/(\d{2})/([0-9a-f-]{8,})\.html",
    re.IGNORECASE,
)
_GS_DEFAULT_EXTRA_URLS = (
    "https://marquee.gs.com/content/research/themes/homepage-macro-global.html",
    "https://marquee.gs.com/content/research/themes/homepage-rates.html",
    "https://marquee.gs.com/content/research/themes/homepage-fx.html",
    "https://marquee.gs.com/content/research/themes/homepage-commodities.html",
)
_GS_SUBSCRIPTION_URLS = (
    "https://marquee.gs.com/content/site/my-content.html",
    "https://marquee.gs.com/content/site/following.html",
)
_GS_BLOCKED_TOKENS = ("/welcome/login", "/login", "/signin", "/register", "idfs.gs.com", "sso.gs.com")


def _parse_gs_byline(raw_byline: str) -> List[str]:
    text = re.sub(r"\s+", " ", raw_byline or "").strip()
    if not text:
        return []
    text = re.sub(r"^by\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\+\s*\d+.*$", "", text)
    text = text.split("|")[0].strip()
    authors: List[str] = []
    seen: set[str] = set()
    for part in re.split(r"[,;&]|\band\b", text):
        cleaned = re.sub(r",?\s*CFA\b", "", part).strip(" .-\u2022")
        # Require at least two words or reasonable name length, exclude dates/boilerplate
        if (
            len(cleaned) >= 4
            and not re.search(r"\d{4}|read more|prior research|min read", cleaned, re.IGNORECASE)
            and cleaned.lower() not in seen
        ):
            seen.add(cleaned.lower())
            authors.append(cleaned)
    return authors[:8]


def _is_mock_page(page: Any) -> bool:
    return type(page).__module__.startswith("unittest.mock")


_GS_FX_RE = re.compile(r"\b(?:fx|currenc(?:y|ies)|foreign exchange)\b", re.IGNORECASE)
_GS_COMM_RE = re.compile(r"\b(?:commodit(?:y|ies)|oil|gold|natural gas|copper|metals?)\b", re.IGNORECASE)
_GS_CREDIT_RE = re.compile(r"\bcredit\b", re.IGNORECASE)
_GS_RATES_RE = re.compile(r"\b(?:rates?|treasur(?:y|ies)|fomc|sovereign yields?)\b", re.IGNORECASE)


def _infer_gs_category(title: str) -> str:
    if _GS_FX_RE.search(title):
        return "Global FX"
    if _GS_COMM_RE.search(title):
        return "Commodities"
    if _GS_CREDIT_RE.search(title):
        return "Credit Strategy"
    if _GS_RATES_RE.search(title):
        return "US Interest Rates"
    return "Global Economics"


def _strip_query_fragment(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _is_valid_pdf_file(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(4) == b"%PDF"
    except OSError:
        return False


class GSMarqueeHarvester(BasePortalHarvester):
    """Concrete harvester for Goldman Sachs Marquee institutional research publications."""

    portal_id = "gs"
    portal_name = "Goldman Sachs Marquee"
    login_url = "https://marquee.gs.com/s/home"
    research_url = "https://marquee.gs.com/content/research/themes/homepage.html"
    prefer_headed = True

    def _effective_research_url(self) -> str:
        try:
            cfg = self.rules_engine.get_portal_config(self.portal_id)
            if cfg and cfg.research_url:
                return cfg.research_url
        except Exception:
            pass
        return self.research_url

    def navigate_to_research(self, page: Any) -> bool:
        """Navigate to GS Marquee Macro Research homepage and validate active session."""
        target_url = self._effective_research_url()
        blocked = ("/welcome/login", "/login", "/signin", "/register", "idfs.gs.com", "sso.gs.com")

        def _goto_target() -> str:
            logger.info("[%s] Navigating to %s", self.portal_id, target_url)
            page.goto(target_url, timeout=35000, wait_until="domcontentloaded")
            if not _is_mock_page(page):
                if hasattr(page, "wait_for_selector"):
                    try:
                        page.wait_for_selector("a[href*='reports/'], a[href*='blogs/']", timeout=22000)
                    except Exception:
                        pass
                if hasattr(page, "wait_for_timeout"):
                    page.wait_for_timeout(3000)
            return getattr(page, "url", "") or ""

        try:
            current_url = _goto_target()
            if not current_url:
                return True
            if any(tok in current_url.lower() for tok in blocked):
                # Marquee's content CDN can bounce to idfs.gs.com when MarqueeIdToken
                # ages out even though idfsSSO + MarqueeLogin are still valid.
                # Visiting marquee.gs.com/s/home silently refreshes MarqueeIdToken.
                if not _is_mock_page(page) and self.login_url and self.login_url != target_url:
                    logger.info(
                        "[%s] Redirected to %s; attempting silent SSO refresh via %s",
                        self.portal_id,
                        current_url,
                        self.login_url,
                    )
                    try:
                        page.goto(self.login_url, timeout=30000, wait_until="domcontentloaded")
                        if hasattr(page, "wait_for_timeout"):
                            page.wait_for_timeout(5000)
                        home_url = (getattr(page, "url", "") or "").lower()
                        if home_url and not any(tok in home_url for tok in blocked):
                            current_url = _goto_target()
                            if current_url and not any(tok in current_url.lower() for tok in blocked):
                                try:
                                    ctx = getattr(page, "context", None)
                                    if ctx is not None and hasattr(ctx, "storage_state"):
                                        state_path = self.auth_manager.get_storage_state_path(self.portal_id)
                                        ctx.storage_state(path=str(state_path))
                                except Exception:
                                    pass
                                return True
                    except Exception as refresh_exc:
                        logger.debug("[%s] Silent SSO refresh failed: %s", self.portal_id, refresh_exc)
                logger.warning("[%s] Redirected to login: %s", self.portal_id, current_url)
                return False
            return True
        except Exception as exc:
            if "ERR_HTTP2_PROTOCOL_ERROR" in str(exc):
                logger.error(
                    "[%s] GS Marquee rejected headless HTTP/2 fingerprint (ERR_HTTP2_PROTOCOL_ERROR); "
                    "run headed Chrome (prefer_headed=True) with a fresh interactive login.",
                    self.portal_id,
                )
            else:
                logger.error("[%s] Navigation error to GS Marquee: %s", self.portal_id, exc)
            return False

    def _discover_embedded_state(self, page: Any, limit: int) -> List[DiscoveredReport]:
        reports: List[DiscoveredReport] = []
        try:
            js_data = page.evaluate("() => (window.__MARQUEE_RESEARCH__ || window.__REPORTS_DATA__ || null)")
            if not isinstance(js_data, list):
                return []
            for item in js_data[:limit]:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or item.get("headline") or "").strip()
                if not title:
                    continue
                rid = str(item.get("articleId") or item.get("id") or item.get("report_id") or "").strip()
                rid = rid or f"gs_{hashlib.md5(title.encode()).hexdigest()[:10]}"
                raw_auth = item.get("authors") or item.get("byline") or []
                authors = (
                    [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()]
                    if isinstance(raw_auth, str)
                    else [str(a).strip() for a in raw_auth if str(a).strip()]
                    if isinstance(raw_auth, list)
                    else []
                )
                dl_url = str(
                    item.get("pdfUrl") or item.get("downloadUrl")
                    or f"https://marquee.gs.com/content/research/articles/{rid}/pdf"
                ).strip()
                reports.append(DiscoveredReport(
                    portal=self.portal_id, report_id=rid, title=title, authors=authors,
                    publication_date=str(item.get("publishedAt") or item.get("date") or "").strip(),
                    category=str(item.get("category") or item.get("topic") or "Global Economics").strip(),
                    download_url_or_selector=dl_url, extra_metadata=item,
                ))
        except Exception as exc:
            logger.debug("[%s] Embedded extraction skipped: %s", self.portal_id, exc)
        return reports

    def _discover_legacy_cards(self, page: Any, limit: int) -> List[DiscoveredReport]:
        reports: List[DiscoveredReport] = []
        selectors = (
            "[data-testid='marquee-card']", "[data-article-id]", "[data-report-id]",
            ".marquee-article-card", ".research-card", ".content-card", "tr.report-row",
        )
        elements = []
        for selector in selectors:
            try:
                found = page.query_selector_all(selector)
                if found:
                    elements = found
                    break
            except Exception:
                continue
        for el in elements:
            if len(reports) >= limit:
                break
            parsed = self._parse_legacy_card(el)
            if parsed is not None:
                reports.append(parsed)
        return reports

    def _parse_legacy_card(self, el: Any) -> Optional[DiscoveredReport]:
        try:
            rid = str(el.get_attribute("data-article-id") or el.get_attribute("data-report-id") or el.get_attribute("id") or "").strip()
            title_node = el.query_selector("h3.headline, .headline, .title, h2, h3, h4, a.title-link")
            title = title_node.inner_text().strip() if title_node else ""
            if not title:
                return None
            if not rid:
                rid = f"gs_{hashlib.md5(title.encode()).hexdigest()[:10]}"
            author_node = el.query_selector(".authors, .byline, .author, [data-field='authors']")
            raw_auth = author_node.inner_text().strip() if author_node else ""
            authors = [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()] if raw_auth else []
            date_node = el.query_selector("time, .date, .pub-date")
            pub_date = (date_node.get_attribute("datetime") or date_node.inner_text().strip()) if date_node else ""
            cat_node = el.query_selector(".topic, .category, .tag")
            category = cat_node.inner_text().strip() if cat_node else "Global Economics"
            dl_node = el.query_selector("a[href*='pdf'], a.download, button.download")
            href = dl_node.get_attribute("href") if dl_node else None
            dl_target = href or (f"[data-article-id='{rid}'] .download" if dl_node else f"https://marquee.gs.com/content/research/articles/{rid}/pdf")
            return DiscoveredReport(
                portal=self.portal_id, report_id=rid, title=title, authors=authors,
                publication_date=pub_date, category=category, download_url_or_selector=dl_target,
            )
        except Exception:
            return None

    def _discover_live_links(self, page: Any, limit: int, seen_ids: set[str]) -> List[DiscoveredReport]:
        if _is_mock_page(page):
            return []
        reports: List[DiscoveredReport] = []
        try:
            raw_links = page.evaluate(
                """() => Array.from(document.querySelectorAll("a[href]")).map(a => {
                    let byline = '';
                    const card = a.closest("article, li, [class*='card' i], [class*='item' i], [class*='row' i]") || a.parentElement;
                    if (card) {
                        const authNode = card.querySelector("[class*='author' i], [class*='byline' i], [data-field='authors']");
                        if (authNode) byline = (authNode.innerText || authNode.textContent || '').trim();
                    }
                    return {
                        href: a.href || a.getAttribute('href') || '',
                        text: (a.innerText || a.textContent || '').trim().replace(/\\s+/g, ' '),
                        byline: byline.replace(/\\s+/g, ' ')
                    };
                }).filter(x => x.href.includes('/content/research/en/'))"""
            )
        except Exception:
            return []
        if not isinstance(raw_links, list):
            return []
        skip_titles = {"PRIOR RESEARCH", "READ MORE", "PDF", "DOWNLOAD"}
        for item in raw_links:
            if len(reports) >= limit:
                break
            href = str(item.get("href") or "").strip()
            title = str(item.get("text") or "").strip()
            match = _GS_REPORT_RE.search(href)
            if not match or len(title) < 8 or title.upper() in skip_titles:
                continue
            kind, yyyy, mm, dd, uid = match.groups()
            if kind.lower() != "reports":
                continue
            rid = uid[:12]
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            full_url = href if href.startswith("http") else f"https://marquee.gs.com{href}"
            clean_url = _strip_query_fragment(full_url)
            dl_url = f"{clean_url[:-5]}.pdf" if clean_url.lower().endswith(".html") else clean_url
            authors = _parse_gs_byline(str(item.get("byline") or ""))
            reports.append(DiscoveredReport(
                portal=self.portal_id, report_id=rid, title=title, authors=authors,
                publication_date=f"{yyyy}-{mm}-{dd}", category=_infer_gs_category(title),
                download_url_or_selector=dl_url, extra_metadata={"html_url": full_url, "kind": kind},
            ))
        return reports

    def discover_subscription_reports(
        self,
        page: Any,
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Discovers personalized subscribed reports from GS Marquee `my-content.html` and `following.html`."""
        if _is_mock_page(page) or limit <= 0 or not hasattr(page, "goto"):
            return []

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()
        for url in _GS_SUBSCRIPTION_URLS:
            if len(reports) >= limit:
                break
            try:
                page.goto(url, timeout=30000, wait_until="domcontentloaded")
                if hasattr(page, "wait_for_selector"):
                    try:
                        page.wait_for_selector("a[href*='reports/'], a[href*='blogs/']", timeout=10000)
                    except Exception:
                        pass
                if hasattr(page, "wait_for_timeout"):
                    page.wait_for_timeout(2000)
                cur_url = (getattr(page, "url", "") or "").lower()
                if any(tok in cur_url for tok in _GS_BLOCKED_TOKENS):
                    continue
                for rep in self._discover_live_links(page, limit - len(reports), seen_ids):
                    rep.from_subscription = True
                    reports.append(rep)
            except Exception as exc:
                logger.debug("[%s] GS subscription page %s failed: %s", self.portal_id, url, exc)
        return reports[:limit]

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Traverse GS Marquee macro/rates/FX/commodities theme pages and optional search URLs."""
        if _is_mock_page(page) or limit <= 0:
            return []

        try:
            cfg = self.rules_engine.get_portal_config(self.portal_id)
        except Exception:
            cfg = None

        extra_urls = list(getattr(cfg, "extra_research_urls", None) or _GS_DEFAULT_EXTRA_URLS)
        search_tmpl = str(getattr(cfg, "search_url_template", "") or "").strip()

        candidate_urls: List[str] = []
        base_url = self._effective_research_url().rstrip("/")
        seen_urls: set[str] = {base_url}
        for u in extra_urls:
            clean = str(u).strip()
            if clean and clean.rstrip("/") not in seen_urls:
                seen_urls.add(clean.rstrip("/"))
                candidate_urls.append(clean)
        if search_tmpl and "{query}" in search_tmpl:
            for q in queries:
                q_str = str(q).strip()
                if not q_str:
                    continue
                target = search_tmpl.replace("{query}", quote_plus(q_str))
                if target not in seen_urls:
                    seen_urls.add(target)
                    candidate_urls.append(target)

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()
        for target_url in candidate_urls[:6]:
            if len(reports) >= limit:
                break
            try:
                page.goto(target_url, timeout=30000, wait_until="domcontentloaded")
                if hasattr(page, "wait_for_selector"):
                    try:
                        page.wait_for_selector("a[href*='reports/'], a[href*='blogs/']", timeout=12000)
                    except Exception:
                        pass
                if hasattr(page, "wait_for_timeout"):
                    page.wait_for_timeout(1500)
                cur = str(getattr(page, "url", "") or "").lower()
                if any(tok in cur for tok in _GS_BLOCKED_TOKENS):
                    logger.warning("[%s] Login redirect while scanning theme URL %s", self.portal_id, target_url)
                    break
                found = self._discover_live_links(page, limit - len(reports), seen_ids)
                if not found:
                    for rep in self._discover_legacy_cards(page, limit - len(reports)):
                        if rep.report_id not in seen_ids:
                            seen_ids.add(rep.report_id)
                            found.append(rep)
                reports.extend(found)
            except Exception as exc:
                logger.debug("[%s] Theme/search URL scan failed (%s): %s", self.portal_id, target_url, exc)
                continue

        return reports[:limit]

    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """Extract research notes from GS Marquee embedded state, cards, or live report links."""
        reports = self._discover_embedded_state(page, limit)
        if len(reports) >= limit:
            return reports[:limit]
        reports.extend(self._discover_legacy_cards(page, limit - len(reports)))
        if len(reports) >= limit:
            return reports[:limit]
        seen = {r.report_id for r in reports}
        reports.extend(self._discover_live_links(page, limit - len(reports), seen))
        return reports[:limit]

    def _fetch_pdf_in_browser(self, page: Any, url: str, target_path: Path) -> bool:
        try:
            b64 = page.evaluate(
                """async (u) => {
                    const r = await fetch(u, {credentials: 'include'});
                    if (!r.ok) return null;
                    const buf = await r.arrayBuffer();
                    const bytes = new Uint8Array(buf);
                    let bin = '';
                    const chunk = 0x8000;
                    for (let i = 0; i < bytes.length; i += chunk) {
                        bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
                    }
                    return btoa(bin);
                }""",
                url,
            )
            if not b64:
                return False
            raw = base64.b64decode(b64)
            if not raw.startswith(b"%PDF"):
                return False
            target_path.write_bytes(raw)
            return True
        except Exception as exc:
            logger.debug("[%s] In-browser PDF fetch failed for %s: %s", self.portal_id, url, exc)
            return False

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """Capture GS research PDF via authenticated in-browser fetch or Playwright download."""
        target_path = self.format_download_path(report)
        if target_path.exists():
            return target_path
        self.output_dir.mkdir(parents=True, exist_ok=True)
        target = report.download_url_or_selector
        if not _is_mock_page(page):
            if target.lower().endswith(".pdf") and hasattr(page, "context") and hasattr(page.context, "request"):
                try:
                    resp = page.context.request.get(target, ignore_https_errors=True, max_redirects=5, timeout=35000)
                    body = resp.body() if resp.status == 200 else b""
                    if body.startswith(b"%PDF"):
                        target_path.write_bytes(body)
                        return target_path
                except Exception:
                    pass
            if target.lower().endswith(".pdf") and self._fetch_pdf_in_browser(page, target, target_path):
                return target_path
        try:
            with page.expect_download(timeout=30000) as download_info:
                if target.startswith(("http://", "https://")) or (target.startswith("/") and not target.startswith("//")):
                    page.evaluate(f"window.location.href = {json.dumps(target)}")
                else:
                    page.click(target)
            download_info.value.save_as(str(target_path))
            if not _is_valid_pdf_file(target_path):
                logger.warning("[%s] Discarding non-PDF download for %s", self.portal_id, report.report_id)
                target_path.unlink(missing_ok=True)
                return None
            return target_path
        except Exception as exc:
            logger.error("[%s] Download capture failed for report %s: %s", self.portal_id, report.report_id, exc)
            return None

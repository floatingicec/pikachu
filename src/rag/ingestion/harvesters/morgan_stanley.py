"""
Morgan Stanley Matrix Research Harvester.
Targets Morgan Stanley Research portal (ny.matrix.ms.com/eqr/research/portal/home/global),
discovers structured REPORT cards from portal-content-service JSON feeds, and fetches
authenticated PDF renditions via article frontmatter ``pdfRenditionUrl``.
"""
from __future__ import annotations

import html
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urljoin

from src.rag.ingestion.harvesters.base import DiscoveredReport
from src.rag.ingestion.harvesters.web_portal import ConfigurableWebHarvester, is_mock_page

logger = logging.getLogger(__name__)

_MS_ORIGIN = "https://ny.matrix.ms.com"
_MS_RESEARCH_HOME = f"{_MS_ORIGIN}/eqr/research/portal/home/global"
_MS_FEED_ENDPOINTS = (
    "/eqr/research/webapp/portalservices/portal-content-service/content/Home"
    "?entityType=REGION&entityId=GLOBAL&language=EN",
    "/eqr/research/webapp/portalservices/portal-content-service/content/auto/Home"
    "?entityType=REGION&entityId=GLOBAL&language=EN&reportLanguages=EN",
)
_MS_REGIONAL_FEED_ENDPOINTS = (
    "/eqr/research/webapp/portalservices/portal-content-service/content/Home"
    "?entityType=REGION&entityId=AMERICAS&language=EN",
    "/eqr/research/webapp/portalservices/portal-content-service/content/Home"
    "?entityType=REGION&entityId=EMEA&language=EN",
    "/eqr/research/webapp/portalservices/portal-content-service/content/Home"
    "?entityType=REGION&entityId=ASIA&language=EN",
)
_MS_FRONTMATTER_PATH = "/eqr/article/webapp/services/published/article/frontmatter?uuid="
_MS_ARTICLE_UUID_RE = re.compile(
    r"/eqr/article/webapp/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.IGNORECASE,
)
_MS_SKIP_SUBTYPES = frozenset({"AUDIO", "VIDEO", "PODCAST"})
_MS_SKIP_SECTIONS = frozenset({"TopAudioSeries", "TopVideoSeries"})


def _extract_ms_authors(rcd: Dict[str, Any]) -> List[str]:
    names: List[str] = []
    seen: set[str] = set()
    primary = rcd.get("a")
    candidates: List[Any] = []
    if isinstance(primary, dict):
        candidates.append(primary)
    co = rcd.get("co")
    if isinstance(co, list):
        candidates.extend(co)
    for item in candidates:
        if not isinstance(item, dict):
            continue
        name = re.sub(r"\s+", " ", str(item.get("n") or "")).strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names


class MorganStanleyHarvester(ConfigurableWebHarvester):
    """Concrete harvester for Morgan Stanley Matrix institutional research publications."""

    portal_id = "ms"
    portal_name = "Morgan Stanley Matrix"
    login_url = "https://ny.matrix.ms.com/"
    research_url = _MS_RESEARCH_HOME
    default_category = "Global Macro Strategy"
    wait_selector = "a[href*='/eqr/article/webapp/'], article, [data-report-id]"
    embedded_state_js = (
        "() => (window.__MS_RESEARCH__ || window.__MATRIX_REPORTS__ "
        "|| window.__REPORTS_DATA__ || window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
    )
    blocked_url_tokens = (
        "/welcome/login",
        "/login",
        "/signin",
        "/sso",
        "/oauth",
        "/auth/",
        "/saml",
        "login.ms.com",
        "login.matrix.ms.com",
        "sso.ms.com",
        "auth.morganstanley.com",
    )
    live_link_substrings = (
        ".pdf",
        "/pdf",
        "/eqr/article/",
        "/eqr/research/",
        "/research/",
        "/publication/",
    )
    report_url_regex = re.compile(
        r"/(?:eqr/article/webapp|research|articles?|publications?|reports?)/([a-zA-Z0-9_-]{5,})(?:\.pdf|\.html|\?|$)",
        re.IGNORECASE,
    )

    def _effective_research_url(self) -> str:
        url = super()._effective_research_url().strip()
        # Automatically jump past the bare Matrix app-launcher splash to the Research home portal
        if url.rstrip("/") in (_MS_ORIGIN, f"{_MS_ORIGIN}/matrix/portal/docs"):
            return _MS_RESEARCH_HOME
        return url or _MS_RESEARCH_HOME

    def _infer_category(self, title: str, section_id: str = "") -> str:
        sec_low = (section_id or "").lower()
        cat = super()._infer_category(title)
        if cat == "Quantitative Strategy":
            return "Cross-Asset Strategy"
        if cat == self.default_category:
            if sec_low == "economics":
                return "Global Economics"
            if sec_low == "equity":
                return "Equity Strategy"
        return cat

    def _parse_report_card(
        self,
        rcd: Dict[str, Any],
        seen_ids: set[str],
        *,
        section_id: str = "",
        source: str = "feed",
    ) -> Optional[DiscoveredReport]:
        """Parse a single Matrix ``reportCardDetail`` / search reportcard dict."""
        if not isinstance(rcd, dict):
            return None
        report_url = str(rcd.get("reportUrl") or rcd.get("url") or "").strip()
        low_rurl = report_url.lower()
        if "rt=audio" in low_rurl or "rt=video" in low_rurl:
            return None
        dt = str(rcd.get("dt") or "").strip().lower()
        if "audio" in dt or "video" in dt:
            return None
        uuid = str(rcd.get("id") or rcd.get("uuid") or "").strip()
        if not uuid and report_url:
            m = _MS_ARTICLE_UUID_RE.search(report_url)
            uuid = m.group(1) if m else ""
        raw_title = str(rcd.get("hl") or rcd.get("headline") or rcd.get("title") or "")
        # Matrix search wraps matched keywords in <span class="highlight">...</span>
        title = re.sub(r"<[^>]+>", "", raw_title)
        title = re.sub(r"\s+", " ", html.unescape(title)).strip()
        if not uuid or not title:
            return None
        rid = uuid[:12]
        if rid in seen_ids:
            return None
        seen_ids.add(rid)
        raw_pd = str(rcd.get("pd") or rcd.get("publishDate") or "").strip()
        pub_date = raw_pd[:10] if len(raw_pd) >= 10 and raw_pd[4] == "-" else raw_pd
        topic = str(rcd.get("topic") or "").strip()
        authors = _extract_ms_authors(rcd)
        full_article_url = (
            urljoin(_MS_ORIGIN, report_url)
            if report_url
            else f"{_MS_ORIGIN}/eqr/article/webapp/{uuid}"
        )
        return DiscoveredReport(
            portal=self.portal_id,
            report_id=rid,
            title=title,
            authors=authors,
            publication_date=pub_date,
            category=self._infer_category(f"{topic} {title}", section_id=section_id),
            download_url_or_selector=full_article_url,
            extra_metadata={
                "uuid": uuid,
                "report_url": full_article_url,
                "topic": topic,
                "section_id": section_id,
                "mime_type": dt or "application/pdf",
                "discovery_source": source,
            },
        )

    def _parse_feed_sections(
        self, sections: Any, limit: int, seen_ids: set[str]
    ) -> List[DiscoveredReport]:
        """Parse Matrix portal-content-service section arrays into DiscoveredReport items."""
        if not isinstance(sections, list):
            return []
        reports: List[DiscoveredReport] = []
        for sec in sections:
            if not isinstance(sec, dict):
                continue
            section_id = str(sec.get("sectionId") or "")
            if section_id in _MS_SKIP_SECTIONS:
                continue
            for zone in sec.get("sectionContentList") or []:
                if not isinstance(zone, dict):
                    continue
                for card in zone.get("cardList") or []:
                    if len(reports) >= limit:
                        return reports
                    if not isinstance(card, dict):
                        continue
                    ctype = str(card.get("type") or "").upper()
                    subtype = str(card.get("subType") or "").upper()
                    if ctype != "REPORT" or subtype in _MS_SKIP_SUBTYPES:
                        continue
                    rcd = card.get("reportCardDetail")
                    parsed = self._parse_report_card(rcd, seen_ids, section_id=section_id, source="feed")
                    if parsed is not None:
                        reports.append(parsed)
        return reports

    def _parse_search_payload(
        self, payload: Any, limit: int, seen_ids: set[str]
    ) -> List[DiscoveredReport]:
        """Parse Matrix ``portal-content-service/search`` JSON response into DiscoveredReport items."""
        if not isinstance(payload, dict):
            return []
        cards: List[Any] = []
        rcs = payload.get("rcsResponse")
        if isinstance(rcs, dict) and isinstance(rcs.get("reportcards"), list):
            cards = rcs["reportcards"]
        elif isinstance(payload.get("reportcards"), list):
            cards = payload["reportcards"]
        elif isinstance(payload.get("results"), list):
            cards = payload["results"]
        reports: List[DiscoveredReport] = []
        for item in cards:
            if len(reports) >= limit:
                break
            if not isinstance(item, dict):
                continue
            rcd = item.get("reportCardDetail") if isinstance(item.get("reportCardDetail"), dict) else item
            parsed = self._parse_report_card(rcd, seen_ids, section_id="search", source="search")
            if parsed is not None:
                reports.append(parsed)
        return reports

    def _discover_matrix_feeds(
        self,
        page: Any,
        limit: int,
        seen_ids: set[str],
        endpoints: Sequence[str] = _MS_FEED_ENDPOINTS,
    ) -> List[DiscoveredReport]:
        """Fetch curated and automated report feeds from Matrix portal-content-service."""
        if is_mock_page(page):
            return []
        reports: List[DiscoveredReport] = []
        for endpoint in endpoints:
            if len(reports) >= limit:
                break
            try:
                payload = page.evaluate(
                    """async (u) => {
                        const r = await fetch(u, {credentials: 'include'});
                        if (!r.ok) return null;
                        return await r.json();
                    }""",
                    endpoint,
                )
            except Exception as exc:
                logger.debug("[%s] Feed fetch failed for %s: %s", self.portal_id, endpoint, exc)
                continue
            reports.extend(self._parse_feed_sections(payload, limit - len(reports), seen_ids))
        return reports

    def discover_subscription_reports(
        self,
        page: Any,
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Reads MS Matrix subscriptions (`/subscriptionservice/v3/get`) and fetches matching reports."""
        if is_mock_page(page) or not hasattr(page, "evaluate") or limit <= 0:
            return []
        try:
            sub_names = page.evaluate(
                """async () => {
                    try {
                        const r = await fetch('/eqr/research/webapp/rlservices/subscriptionservice/v3/get', {credentials: 'include'});
                        if (!r.ok) return [];
                        const d = await r.json();
                        const subs = Array.isArray(d && d.subscription) ? d.subscription : [];
                        const enabled = [];
                        const fallback = [];
                        for (const s of subs) {
                            if (!s || !s.name) continue;
                            const name = String(s.name).trim();
                            if (!name) continue;
                            fallback.push(name);
                            const types = Array.isArray(s.alertContentType) ? s.alertContentType : [];
                            if (types.some(t => t && t.enabled === true)) {
                                enabled.push(name);
                            }
                        }
                        return enabled.length ? enabled : fallback;
                    } catch (e) {
                        return [];
                    }
                }"""
            )
        except Exception as exc:
            logger.debug("[%s] MS subscription list fetch failed: %s", self.portal_id, exc)
            return []

        if not isinstance(sub_names, list) or not sub_names:
            return []

        unique_names: List[str] = []
        seen_n: set[str] = set()
        for nm in sub_names:
            k = str(nm).strip().lower()
            if k and k not in seen_n:
                seen_n.add(k)
                unique_names.append(str(nm).strip())

        found = self.search_reports(page, queries=unique_names[:6], limit=limit)
        for rep in found:
            rep.from_subscription = True
        return found

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Expand discovery via Matrix regional feeds (AMERICAS/EMEA/ASIA) and live search API."""
        if is_mock_page(page) or limit <= 0:
            return []
        seen: set[str] = set()
        reports: List[DiscoveredReport] = []

        # 1. Pull regional feeds using the same authenticated portal-content-service schema
        reports.extend(
            self._discover_matrix_feeds(page, limit, seen, endpoints=_MS_REGIONAL_FEED_ENDPOINTS)
        )
        if len(reports) >= limit or not queries:
            return reports[:limit]

        # 2. Drive Matrix's own search bar and capture portal-content-service/search JSON
        captured_payloads: List[Any] = []

        def _on_resp(resp: Any) -> None:
            r_url = str(getattr(resp, "url", "") or "")
            if "portal-content-service/search" not in r_url or "/filters" in r_url or "/suggest" in r_url:
                return
            if getattr(resp, "status", 0) != 200:
                return
            try:
                captured_payloads.append(resp.json())
            except Exception:
                pass

        attached = False
        if hasattr(page, "on"):
            try:
                page.on("response", _on_resp)
                attached = True
            except Exception:
                pass

        search_sel = "input[type='search'], input[placeholder*='earch' i], input[aria-label*='earch' i]"
        try:
            for query in queries:
                if len(reports) >= limit:
                    break
                q = str(query).strip()
                if not q:
                    continue
                before_cnt = len(captured_payloads)
                search_box = None
                contexts = [page]
                try:
                    contexts.extend(getattr(page, "frames", []) or [])
                except Exception:
                    pass
                for ctx in contexts:
                    try:
                        for cand in ctx.query_selector_all(search_sel) or []:
                            if not hasattr(cand, "is_visible") or cand.is_visible():
                                search_box = cand
                                break
                    except Exception:
                        continue
                    if search_box is not None:
                        break
                if search_box is None:
                    logger.debug("[%s] No visible Matrix search box found for query '%s'", self.portal_id, q)
                    break
                try:
                    if hasattr(search_box, "click"):
                        search_box.click()
                    search_box.fill(q)
                    if hasattr(search_box, "press"):
                        search_box.press("Enter")
                    elif hasattr(page, "keyboard"):
                        page.keyboard.press("Enter")
                    waited = 0
                    while waited < 4000 and len(captured_payloads) == before_cnt:
                        if hasattr(page, "wait_for_timeout"):
                            page.wait_for_timeout(500)
                        waited += 500
                    for payload in captured_payloads[before_cnt:]:
                        reports.extend(
                            self._parse_search_payload(payload, limit - len(reports), seen)
                        )
                        if len(reports) >= limit:
                            break
                except Exception as exc:
                    logger.debug("[%s] Matrix search failed for '%s': %s", self.portal_id, q, exc)
                    continue
        finally:
            if attached and hasattr(page, "remove_listener"):
                try:
                    page.remove_listener("response", _on_resp)
                except Exception:
                    pass

        return reports[:limit]

    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """Discover reports from Matrix JSON content feeds, with embedded/DOM/anchor fallback."""
        seen: set[str] = set()
        reports = self._discover_matrix_feeds(page, limit, seen)
        if len(reports) >= limit:
            return reports[:limit]
        fallback = super().discover_reports(page, limit - len(reports))
        for rep in fallback:
            low_dl = (rep.download_url_or_selector or "").lower()
            if "rt=audio" in low_dl or "rt=video" in low_dl:
                continue
            if rep.report_id not in seen:
                seen.add(rep.report_id)
                reports.append(rep)
        return reports[:limit]

    def _resolve_pdf_rendition_url(self, page: Any, report: DiscoveredReport) -> Optional[str]:
        """Query article frontmatter JSON to retrieve the signed ``pdfRenditionUrl``."""
        uuid = str((report.extra_metadata or {}).get("uuid") or "").strip()
        if not uuid:
            m = _MS_ARTICLE_UUID_RE.search(report.download_url_or_selector or "")
            uuid = m.group(1) if m else ""
        if not uuid:
            return None
        endpoint = f"{_MS_FRONTMATTER_PATH}{uuid}"
        try:
            payload = page.evaluate(
                """async (u) => {
                    const r = await fetch(u, {credentials: 'include'});
                    if (!r.ok) return null;
                    return await r.json();
                }""",
                endpoint,
            )
        except Exception as exc:
            logger.debug("[%s] Frontmatter fetch failed for %s: %s", self.portal_id, uuid, exc)
            return None
        if not isinstance(payload, dict):
            return None
        fm = payload.get("frontMatter")
        if not isinstance(fm, dict):
            return None
        pdf_rel = str(fm.get("pdfRenditionUrl") or "").strip()
        if not pdf_rel:
            return None
        base = getattr(page, "url", "") or _MS_ORIGIN
        return urljoin(base, pdf_rel)

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """Resolve Matrix ``pdfRenditionUrl`` from frontmatter and save validated PDF."""
        target_path = self.format_download_path(report)
        if target_path.exists():
            return target_path
        self.output_dir.mkdir(parents=True, exist_ok=True)

        if not is_mock_page(page):
            pdf_url = self._resolve_pdf_rendition_url(page, report)
            if pdf_url:
                if self._fetch_pdf_in_browser(page, pdf_url, target_path):
                    return target_path
                logger.warning(
                    "[%s] In-browser fetch did not return %%PDF for %s (%s)",
                    self.portal_id,
                    report.report_id,
                    pdf_url[:100],
                )
            target = report.download_url_or_selector or ""
            if "/eqr/article/webapp/" in target and not target.lower().endswith(".pdf"):
                logger.info(
                    "[%s] Skipping %s — no downloadable PDF rendition available.",
                    self.portal_id,
                    report.report_id,
                )
                return None

        return super().download_report(page, report)

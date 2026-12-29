"""
BNP Paribas Markets 360 Research Harvester.
Targets BNP Paribas Global Markets / Markets 360 institutional research portal
(``markets360.bnpparibas.com/contentportal/portal-content-service/markets360``),
queries the structured ``PUT /contentportal/research-service/v1.1/research_documents`` API,
and downloads signed Evo PDF renditions (``documentLink``) in-browser.
"""
from __future__ import annotations

from email.utils import parsedate_to_datetime
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urljoin

from src.rag.ingestion.harvesters.base import DiscoveredReport
from src.rag.ingestion.harvesters.web_portal import ConfigurableWebHarvester, is_mock_page

logger = logging.getLogger(__name__)

_BNP_ORIGIN = "https://markets360.bnpparibas.com"
_BNP_PORTAL_URL = f"{_BNP_ORIGIN}/contentportal/portal-content-service/markets360"
_BNP_DOCS_ENDPOINT = "/contentportal/research-service/v1.1/research_documents"

_BNP_ASSET_CLASS_MAP = {
    "rates": "Global Rates Strategy",
    "fx": "G10 FX Strategy",
    "credit": "Credit Strategy",
    "economics": "Global Economics",
    "emerging markets": "Emerging Markets",
    "em": "Emerging Markets",
    "cross-asset": "Cross-Asset Strategy",
    "quant": "Macro Quantitative Strategy",
}


def _parse_bnp_pub_date(raw_date: Any) -> str:
    text = str(raw_date or "").strip()
    if not text:
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    try:
        return parsedate_to_datetime(text).strftime("%Y-%m-%d")
    except Exception:
        return text


class BNPParibasHarvester(ConfigurableWebHarvester):
    """Concrete harvester for BNP Paribas Markets 360 research publications."""

    portal_id = "bnp"
    portal_name = "BNP Paribas Markets 360"
    login_url = _BNP_PORTAL_URL
    research_url = _BNP_PORTAL_URL
    default_category = "Global Economics"
    embedded_state_js = (
        "() => (window.__MARKETS360_REPORTS__ || window.__BNP_RESEARCH__ "
        "|| window.__REPORTS_DATA__ || window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
    )
    blocked_url_tokens = (
        "ssologin.bnpparibas.com",
        "ssoforms.",
        "cib.bnpparibas/login",
        "/welcome/login",
        "/login",
        "/signin",
        "/sign-in",
        "/sso",
        "/oauth",
        "/auth/",
        "/saml",
        "/register",
        "/registration",
        "/public/",
    )
    live_link_substrings = (
        ".pdf",
        "/pdf",
        "/evo/slink/",
        "/contentportal/",
        "/portal-content-service/",
        "/publications/",
        "/publication/",
        "/research/",
        "/article/",
        "/documents/",
        "/gm/commons/",
    )
    report_url_regex = re.compile(
        r"/(?:publications?|research|articles?|documents?|reports?|contentportal/[^/]+)/([a-zA-Z0-9_-]{5,})(?:\.pdf|\.html|/|$)",
        re.IGNORECASE,
    )

    def _effective_research_url(self) -> str:
        url = super()._effective_research_url().strip()
        if url.rstrip("/") == _BNP_ORIGIN:
            return _BNP_PORTAL_URL
        return url or _BNP_PORTAL_URL

    def _infer_category(self, title: str, asset_classes: Optional[List[str]] = None) -> str:
        for ac in asset_classes or []:
            mapped = _BNP_ASSET_CLASS_MAP.get(str(ac).strip().lower())
            if mapped:
                return mapped
        cat = super()._infer_category(title)
        if cat == "Quantitative Strategy":
            return "Macro Quantitative Strategy"
        return cat

    def _build_query_payload(
        self,
        num_entries: int = 36,
        search_text: Optional[str] = None,
        lookback_days: int = 30,
    ) -> Dict[str, Any]:
        return {
            "domain": "RESEARCH",
            "searchText": search_text,
            "startIdx": None,
            "numOfEntries": max(10, int(num_entries)),
            "publicationTypes": None,
            "issuers": None,
            "tickers": None,
            "regions": None,
            "countries": None,
            "assetClasses": None,
            "themes": None,
            "subThemes": None,
            "authors": None,
            "languages": ["English"],
            "startDate": f"now-{max(7, int(lookback_days))}d/d",
            "endDate": None,
            "industryGroups": None,
            "currentTimeZone": "Asia/Singapore",
        }

    def _parse_bnp_documents(
        self,
        payload: Any,
        limit: int,
        seen_ids: set[str],
    ) -> List[DiscoveredReport]:
        if not isinstance(payload, dict):
            return []
        raw_docs = payload.get("researchDocuments")
        if not isinstance(raw_docs, list):
            return []

        reports: List[DiscoveredReport] = []
        for item in raw_docs:
            if len(reports) >= limit:
                break
            if not isinstance(item, dict):
                continue
            rid = str(item.get("id") or "").strip()
            title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()
            doc_link = str(item.get("documentLink") or "").strip()
            if not rid or not title or not doc_link:
                continue
            if rid in seen_ids:
                continue
            seen_ids.add(rid)

            tags = item.get("tags") if isinstance(item.get("tags"), dict) else {}
            raw_authors = tags.get("authors") if isinstance(tags.get("authors"), list) else []
            authors = [str(a).strip() for a in raw_authors if str(a).strip()]
            if not authors:
                prim = str(item.get("primaryAuthor") or "").strip()
                if prim:
                    authors = [prim]

            asset_classes = tags.get("assetClasses") if isinstance(tags.get("assetClasses"), list) else []
            pub_date = _parse_bnp_pub_date(item.get("publishDate") or item.get("lastModifiedTime"))
            full_link = urljoin(_BNP_ORIGIN, doc_link)

            reports.append(
                DiscoveredReport(
                    portal=self.portal_id,
                    report_id=rid,
                    title=title,
                    authors=authors,
                    publication_date=pub_date,
                    category=self._infer_category(title, asset_classes=asset_classes),
                    download_url_or_selector=full_link,
                    extra_metadata={
                        "document_name": item.get("documentName"),
                        "publication_class": item.get("publicationClass"),
                        "asset_classes": asset_classes,
                        "regions": tags.get("regions") or [],
                        "trade_included": bool(item.get("tradeIncluded")),
                    },
                )
            )
        return reports

    def _query_bnp_api(
        self,
        page: Any,
        limit: int,
        seen_ids: set[str],
        search_text: Optional[str] = None,
    ) -> List[DiscoveredReport]:
        if is_mock_page(page):
            return []
        try:
            cfg = self.rules_engine.get_portal_config(self.portal_id)
            lookback = max(int(getattr(cfg, "max_lookback_days", 14) or 14), 30) if cfg else 30
        except Exception:
            lookback = 30
        body = self._build_query_payload(
            num_entries=min(max(limit, 36), 120),
            search_text=search_text,
            lookback_days=lookback,
        )
        try:
            payload = page.evaluate(
                """async (args) => {
                    const r = await fetch(args.endpoint, {
                        method: 'PUT',
                        credentials: 'include',
                        headers: {'Content-Type': 'application/json', 'Accept': 'application/json'},
                        body: JSON.stringify(args.body)
                    });
                    if (!r.ok) return null;
                    return await r.json();
                }""",
                {"endpoint": _BNP_DOCS_ENDPOINT, "body": body},
            )
        except Exception as exc:
            logger.debug("[%s] BNP research_documents PUT failed: %s", self.portal_id, exc)
            return []
        return self._parse_bnp_documents(payload, limit=limit, seen_ids=seen_ids)

    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """Discover reports via BNP research_documents PUT API, falling back to recipe/DOM/anchors."""
        seen: set[str] = set()
        reports = self._query_bnp_api(page, limit=limit, seen_ids=seen)
        if len(reports) >= limit:
            return reports[:limit]
        for rep in super().discover_reports(page, limit - len(reports)):
            if rep.report_id not in seen:
                seen.add(rep.report_id)
                reports.append(rep)
        return reports[:limit]

    def discover_subscription_reports(
        self,
        page: Any,
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Reads BNP Markets 360 `My Feed` (`/evo/api-auth/auth/myFeed/{enablementContactId}`) for subscribed content."""
        if is_mock_page(page) or not hasattr(page, "evaluate") or limit <= 0:
            return []
        try:
            payload = page.evaluate(
                """async () => {
                    try {
                        const mr = await fetch('/contentportal/spandex-refdatasvc/singletrack_api/v1.0/refdata/contact/me?fields=full&app=GM', {credentials: 'include'});
                        if (!mr.ok) return null;
                        const me = await mr.json();
                        const cid = me && me.enablementContactId;
                        const tok = me && me.evoApiAuthToken;
                        if (!cid) return null;
                        const headers = tok ? {'Authorization': 'Bearer ' + tok} : {};
                        const fr = await fetch('/evo/api-auth/auth/myFeed/' + encodeURIComponent(cid) + '?category=ALL&startIndex=0', {
                            credentials: 'include',
                            headers,
                        });
                        if (!fr.ok) return null;
                        return await fr.json();
                    } catch (e) {
                        return null;
                    }
                }"""
            )
        except Exception as exc:
            logger.debug("[%s] BNP myFeed fetch failed: %s", self.portal_id, exc)
            return []

        if not isinstance(payload, (dict, list)):
            return []

        raw_docs = (
            payload
            if isinstance(payload, list)
            else (
                payload.get("researchDocuments")
                or payload.get("documents")
                or payload.get("items")
                or payload.get("data")
                or []
            )
        )
        if not isinstance(raw_docs, list):
            return []

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()
        for item in raw_docs:
            if not isinstance(item, dict) or len(reports) >= limit:
                continue
            title = re.sub(r"\s+", " ", str(item.get("title") or item.get("headline") or "")).strip()
            doc_link = str(item.get("documentLink") or item.get("pdfUrl") or item.get("url") or "").strip()
            if not title or not doc_link:
                continue
            rid = str(item.get("id") or item.get("documentId") or "").strip()
            if not rid or rid in seen_ids:
                continue
            seen_ids.add(rid)
            tags = item.get("tags") if isinstance(item.get("tags"), dict) else {}
            raw_authors = tags.get("authors") or item.get("authors") or []
            authors = [str(a).strip() for a in raw_authors if str(a).strip()] if isinstance(raw_authors, list) else []
            if not authors and item.get("primaryAuthor"):
                authors = [str(item["primaryAuthor"]).strip()]
            raw_date = str(item.get("publishDate") or item.get("publishedDate") or "").strip()
            pub_date = _parse_bnp_date(raw_date)
            asset_classes = tags.get("assetClasses") if isinstance(tags.get("assetClasses"), list) else []
            category = self._map_asset_classes(asset_classes, title)
            reports.append(
                DiscoveredReport(
                    portal=self.portal_id,
                    report_id=rid,
                    title=title,
                    authors=authors[:8],
                    publication_date=pub_date,
                    category=category,
                    download_url_or_selector=doc_link,
                    from_subscription=True,
                )
            )
        return reports

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Query BNP research_documents directly with watchlist searchText terms."""
        if is_mock_page(page) or limit <= 0:
            return []
        seen: set[str] = set()
        found: List[DiscoveredReport] = []
        for q in queries:
            if len(found) >= limit:
                break
            q_clean = str(q or "").strip()
            if not q_clean:
                continue
            found.extend(self._query_bnp_api(page, limit=limit - len(found), seen_ids=seen, search_text=q_clean))
        if len(found) < limit:
            for rep in super().search_reports(page, queries, limit=limit - len(found)):
                if rep.report_id not in seen:
                    seen.add(rep.report_id)
                    found.append(rep)
        return found[:limit]

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """Fetch BNP Evo signed PDF link directly in-browser and validate %PDF header."""
        target_path = self.format_download_path(report)
        if target_path.exists():
            return target_path
        self.output_dir.mkdir(parents=True, exist_ok=True)
        target = report.download_url_or_selector or ""
        if not is_mock_page(page) and target.startswith(("http://", "https://")):
            if self._fetch_pdf_in_browser(page, target, target_path):
                return target_path
        return super().download_report(page, report)

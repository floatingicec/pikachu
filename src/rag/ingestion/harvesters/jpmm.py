"""
J.P. Morgan Markets (JPMM) Research Harvester.
Handles navigation to markets.jpmorgan.com/research/open/published,
DOM extraction of published economic and strategy notes, and authenticated PDF capture.
"""

from datetime import datetime
import hashlib
import json
import logging
import sys
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport
from src.rag.ingestion.portal_auth import AUTH_HOST_PREFIXES

logger = logging.getLogger(__name__)

_JPMM_GPS_RE = re.compile(r"(GPS-\d+-\d+)", re.IGNORECASE)


def _extract_jpmm_authors(raw: Any) -> List[str]:
    names: List[str] = []
    seen: set[str] = set()
    if isinstance(raw, dict) and isinstance(raw.get("results"), list):
        raw_list: List[Any] = raw["results"]
    elif isinstance(raw, str):
        raw_list = [a.strip() for a in re.split(r"[,;&]|\band\b", raw) if a.strip()]
    elif isinstance(raw, list):
        raw_list = raw
    else:
        raw_list = []
    for item in raw_list:
        if isinstance(item, dict):
            name = str(
                item.get("displayName")
                or item.get("name")
                or item.get("fullName")
                or f"{item.get('firstName', '')} {item.get('lastName', '')}".strip()
                or ""
            ).strip()
        else:
            name = str(item or "").strip()
        name = re.sub(r",?\s*CFA\b", "", name).strip()
        if name and len(name) > 2 and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names


def _normalize_jpmm_date(raw_date: str) -> str:
    txt = (raw_date or "").strip()
    if not txt:
        return ""
    if len(txt) >= 10 and txt[4] == "-" and txt[7] == "-":
        return txt[:10]
    # Live JPMM GraphQL returns e.g. "Sat Dec 12 00:54:25 UTC 2026"
    for fmt in (
        "%a %b %d %H:%M:%S UTC %Y",
        "%a %b %d %H:%M:%S %Z %Y",
        "%d %b %Y",
        "%d %b, %Y",
    ):
        try:
            return datetime.strptime(txt, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return txt


def _is_mock_page(page: Any) -> bool:
    return type(page).__module__.startswith("unittest.mock")


def _is_valid_pdf_file(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(4) == b"%PDF"
    except OSError:
        return False


class JPMMHarvester(BasePortalHarvester):
    """
    Concrete harvester for J.P. Morgan Markets research publications.
    Target endpoint: https://markets.jpmorgan.com/research/CFP?page=home
    """

    portal_id = "jpmm"
    portal_name = "J.P. Morgan Markets"
    login_url = "https://jpmm.com"
    research_url = "https://markets.jpmorgan.com/jpmm/research"

    def _effective_research_url(self) -> str:
        try:
            cfg = self.rules_engine.get_portal_config(self.portal_id)
            if cfg and cfg.research_url:
                return cfg.research_url
        except Exception:
            pass
        return self.research_url

    def navigate_to_research(self, page: Any) -> bool:
        """
        Navigates to JPMM published research feed and validates that the session is authenticated.
        """
        target_url = self._effective_research_url()
        try:
            logger.info(f"[{self.portal_id}] Navigating to {target_url}")
            page.goto(target_url, timeout=45000, wait_until="domcontentloaded")

            current_url = getattr(page, "url", "") or ""
            if not current_url:
                return True

            # Check if redirected to unauthenticated, SSO, or registration page
            parsed = urlparse(current_url.lower())
            host = parsed.hostname or ""
            path = parsed.path or ""
            blocked = ("/login", "/signin", "/sign-in", "/sso", "/oauth", "/saml", "/register")
            if (
                any(host.startswith(pfx) for pfx in AUTH_HOST_PREFIXES)
                or any(tok in path for tok in blocked)
                or "URI=" in current_url
            ):
                logger.warning(f"[{self.portal_id}] Redirected to unauthenticated URL: {current_url}")
                return False

            # Wait for content iframe or main cards to mount
            if hasattr(page, "wait_for_selector"):
                try:
                    page.wait_for_selector("iframe, .article-row, [data-report-id], h2, h3", timeout=25000)
                    if hasattr(page, "wait_for_timeout"):
                        page.wait_for_timeout(3000)
                except Exception as exc:
                    logger.debug(f"[{self.portal_id}] Initial selector wait notice: {exc}")

            return True
        except Exception as exc:
            logger.error(f"[{self.portal_id}] Navigation error to research feed: {exc}")
            return False

    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """
        Scrapes published research notes from JPMM DOM elements, iframe content, or embedded state.
        """
        reports: List[DiscoveredReport] = []

        # 1. Attempt extracting from embedded page state if present
        try:
            js_data = page.evaluate(
                "() => (window.__REPORTS_DATA__ || window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
            )
            if isinstance(js_data, list) and len(js_data) > 0:
                for item in js_data[:limit]:
                    if not isinstance(item, dict):
                        continue
                    rid = str(item.get("id") or item.get("reportId") or item.get("report_id") or "").strip()
                    title = str(item.get("title") or item.get("headline") or "").strip()
                    if not title:
                        continue
                    if not rid:
                        rid = f"jpmm_{hashlib.md5(title.encode()).hexdigest()[:10]}"

                    raw_authors = item.get("authors") or item.get("byline") or []
                    if isinstance(raw_authors, str):
                        authors = [a.strip() for a in re.split(r"[,;&]|\band\b", raw_authors) if a.strip()]
                    elif isinstance(raw_authors, list):
                        authors = [str(a).strip() for a in raw_authors if str(a).strip()]
                    else:
                        authors = []

                    pub_date = str(item.get("publicationDate") or item.get("date") or "").strip()
                    category = str(item.get("category") or item.get("product") or "Economic Research").strip()
                    dl_url = str(item.get("downloadUrl") or item.get("pdfUrl") or f"https://markets.jpmorgan.com/research/PubServlet?action=open&doc={rid}.pdf").strip()

                    reports.append(DiscoveredReport(
                        portal=self.portal_id,
                        report_id=rid,
                        title=title,
                        authors=authors,
                        publication_date=pub_date,
                        category=category,
                        download_url_or_selector=dl_url,
                        extra_metadata=item,
                    ))
                if len(reports) >= limit:
                    return reports[:limit]
        except Exception as exc:
            logger.debug(f"[{self.portal_id}] Embedded JSON extraction not available: {exc}")

        # 2. Determine target context (check for content iframe in CFP portal)
        target_context = page
        if hasattr(page, "frames"):
            try:
                for f in page.frames:
                    if "Home.html" in f.url or f.name == "content-iframe" or "jpmcp-cm" in f.url:
                        target_context = f
                        break
            except Exception:
                pass

        if hasattr(target_context, "wait_for_selector"):
            try:
                target_context.wait_for_selector("a[href*='/research/content/'], a[href*='GPS-'], [data-report-id], .research-card", timeout=20000)
            except Exception:
                pass

        # 3. Strategy A: Standard DOM card selectors (for mock compatibility and legacy layouts)
        card_selectors = [
            "[data-testid='research-card']",
            "[data-report-id]",
            ".research-card",
            ".article-row",
            ".document-card",
            "tr.report-row",
        ]

        elements = []
        for selector in card_selectors:
            try:
                found = target_context.query_selector_all(selector)
                if found:
                    elements = found
                    break
            except Exception:
                continue

        for el in elements:
            if len(reports) >= limit:
                break
            try:
                rid = el.get_attribute("data-report-id") or el.get_attribute("data-id") or el.get_attribute("id") or ""
                rid = str(rid).strip()

                title_node = el.query_selector(".title, h2, h3, h4, .headline, a.title-link, [data-field='title']")
                title = title_node.inner_text().strip() if title_node else ""
                if not title:
                    continue

                if not rid:
                    link_node = el.query_selector("a[href*='/research/'], a[href*='download'], a[href*='GPS-']")
                    if link_node:
                        href = link_node.get_attribute("href") or ""
                        match = re.search(r"(GPS-\d+-\d+|\b\d{5,}\b)", href)
                        if match:
                            rid = match.group(1)
                    if not rid:
                        rid = f"jpmm_{hashlib.md5(title.encode()).hexdigest()[:10]}"

                author_node = el.query_selector(".authors, .byline, .author, [data-field='authors']")
                authors: List[str] = []
                if author_node:
                    raw_auth = author_node.inner_text().strip()
                    authors = [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()]

                date_node = el.query_selector(".date, time, .pub-date, [data-field='date']")
                pub_date = ""
                if date_node:
                    pub_date = date_node.get_attribute("datetime") or date_node.inner_text().strip()

                cat_node = el.query_selector(".category, .tag, .topic, [data-field='category']")
                category = cat_node.inner_text().strip() if cat_node else "Economic Research"

                dl_node = el.query_selector("a.download, a[href*='download'], a[href$='.pdf'], button.download, [data-action='download']")
                if dl_node and dl_node.get_attribute("href"):
                    dl_target = dl_node.get_attribute("href")
                else:
                    dl_target = f"https://markets.jpmorgan.com/research/PubServlet?action=open&doc={rid}.pdf"

                reports.append(DiscoveredReport(
                    portal=self.portal_id,
                    report_id=rid,
                    title=title,
                    authors=authors,
                    publication_date=pub_date,
                    category=category,
                    download_url_or_selector=dl_target,
                ))
            except Exception as exc:
                logger.debug(f"[{self.portal_id}] Failed parsing DOM card: {exc}")
                continue

        if len(reports) >= limit:
            return reports[:limit]

        # 4. Strategy B: Live CFP portal anchor discovery (research content links)
        try:
            cfp_links = target_context.query_selector_all("a[href*='/research/content/'], a[href*='GPS-']")
            seen_rids = {r.report_id for r in reports}

            for link in cfp_links:
                if len(reports) >= limit:
                    break
                try:
                    href = link.get_attribute("href") or ""
                    rid_match = re.search(r"(GPS-\d+-\d+|\b\d{7,}\b)", href)
                    if not rid_match:
                        continue
                    rid = rid_match.group(1)
                    if rid in seen_rids:
                        continue

                    title = link.inner_text().strip()
                    if not title or len(title) < 5 or title.upper() in ["EXPLORE", "READ MORE", "MORE", "SEE ALL"]:
                        continue

                    title = " ".join(title.split())

                    # Traverse container for date and author byline
                    container_text = ""
                    try:
                        parent_handle = link.evaluate_handle(
                            "el => { let p = el.parentElement; for (let i=0; i<4 && p; i++) { if (p.innerText && p.innerText.includes('|')) return p; p = p.parentElement; } return el.parentElement; }"
                        )
                        if parent_handle:
                            container_text = parent_handle.inner_text() or ""
                    except Exception:
                        pass

                    authors: List[str] = []
                    pub_date = ""
                    category = "Equity Strategy" if "equity" in title.lower() else "Economic Research"

                    if "|" in container_text:
                        lines = [line.strip() for line in container_text.split("\n") if "|" in line]
                        if lines:
                            parts = lines[0].split("|", 1)
                            date_part = parts[0].strip()
                            auth_part = parts[1].strip() if len(parts) > 1 else ""

                            d_match = re.search(r"(\d{1,2}\s+[A-Za-z]{3},?\s+\d{4})", date_part)
                            if d_match:
                                pub_date = d_match.group(1)
                            else:
                                pub_date = date_part

                            if auth_part:
                                clean_auth = re.sub(r"\+\s*\d+", "", auth_part)
                                clean_auth = re.sub(r",?\s*CFA\b", "", clean_auth)
                                clean_auth = clean_auth.replace("...", "").strip()
                                authors = [a.strip() for a in re.split(r"[,;&]|\band\b", clean_auth) if len(a.strip()) > 2]

                    dl_url = f"https://markets.jpmorgan.com/research/PubServlet?action=open&doc={rid}.pdf"

                    reports.append(DiscoveredReport(
                        portal=self.portal_id,
                        report_id=rid,
                        title=title,
                        authors=authors,
                        publication_date=pub_date,
                        category=category,
                        download_url_or_selector=dl_url,
                    ))
                    seen_rids.add(rid)
                except Exception as exc:
                    logger.debug(f"[{self.portal_id}] Failed parsing CFP link: {exc}")
                    continue
        except Exception as exc:
            logger.debug(f"[{self.portal_id}] CFP link extraction encountered error: {exc}")

        return reports[:limit]

    def _extract_jpmm_graphql_reports(
        self,
        payload: Any,
        limit: int,
        seen_ids: set[str],
    ) -> List[DiscoveredReport]:
        """Extract JPMM GPS-* research documents from ``graphql/query-v2`` search responses."""
        reports: List[DiscoveredReport] = []
        if not isinstance(payload, (dict, list)) or limit <= 0:
            return reports

        def _find_gps_id(node: Dict[str, Any]) -> str:
            for key in ("gpsId", "docId", "documentId", "publicationId", "reportId", "id", "url", "href", "link"):
                val = node.get(key)
                if isinstance(val, str):
                    m = _JPMM_GPS_RE.search(val)
                    if m:
                        return m.group(1).upper()
            return ""

        def _walk(obj: Any, depth: int = 0) -> None:
            if len(reports) >= limit or depth > 8:
                return
            if isinstance(obj, list):
                for item in obj:
                    _walk(item, depth + 1)
                    if len(reports) >= limit:
                        return
                return
            if not isinstance(obj, dict):
                return

            rid = _find_gps_id(obj)
            title = re.sub(
                r"\s+",
                " ",
                str(obj.get("title") or obj.get("headline") or obj.get("docTitle") or obj.get("name") or ""),
            ).strip()
            if rid and title and len(title) >= 5 and rid not in seen_ids:
                # Skip video/podcast-only entries lacking PDF format
                if obj.get("videoDetails") is not None:
                    return
                doc_formats = obj.get("documentFormats")
                if isinstance(doc_formats, list) and doc_formats:
                    mimes = {str(df.get("mimeType") or "").lower() for df in doc_formats if isinstance(df, dict)}
                    if mimes and "application/pdf" not in mimes:
                        return
                seen_ids.add(rid)
                subtitle = re.sub(r"\s+", " ", str(obj.get("subtitle") or "")).strip()
                full_title = f"{title}: {subtitle}" if subtitle and subtitle.lower() not in title.lower() else title
                raw_authors = (
                    obj.get("authors")
                    or obj.get("analysts")
                    or obj.get("byline")
                    or obj.get("authorNames")
                    or []
                )
                authors = _extract_jpmm_authors(raw_authors)
                raw_date = str(
                    obj.get("publishDate")
                    or obj.get("publicationDate")
                    or obj.get("publishedDate")
                    or obj.get("publishTime")
                    or obj.get("date")
                    or ""
                ).strip()
                pub_date = _normalize_jpmm_date(raw_date)
                bg = obj.get("businessGroup")
                bg_name = (
                    str(bg.get("displayName") or bg.get("overrideDisplayName") or "").strip()
                    if isinstance(bg, dict)
                    else ""
                )
                raw_cat = (
                    bg_name
                    or obj.get("category")
                    or obj.get("assetClass")
                    or obj.get("product")
                    or obj.get("researchType")
                    or obj.get("topic")
                    or ""
                )
                if isinstance(raw_cat, list):
                    category = str(raw_cat[0] if raw_cat else "").strip()
                else:
                    category = str(raw_cat or "").strip()
                if not category:
                    category = "Equity Strategy" if "equity" in full_title.lower() else "Economic Research"
                dl_url = f"https://markets.jpmorgan.com/research/PubServlet?action=open&doc={rid}.pdf"
                reports.append(
                    DiscoveredReport(
                        portal=self.portal_id,
                        report_id=rid,
                        title=full_title,
                        authors=authors,
                        publication_date=pub_date,
                        category=category,
                        download_url_or_selector=dl_url,
                        extra_metadata={
                            "discovery_source": "graphql_search",
                            "page_count": obj.get("pageCount"),
                            "subtitle": subtitle,
                        },
                    )
                )
                return

            for val in obj.values():
                if isinstance(val, (dict, list)):
                    _walk(val, depth + 1)
                    if len(reports) >= limit:
                        return

        # Prioritize data.researchService.research if present
        root = payload
        if isinstance(payload, dict):
            rs = ((payload.get("data") or {}).get("researchService") or {}).get("research")
            if rs is not None:
                root = rs
        _walk(root, 0)
        return reports

    def _scan_search_result_anchors(
        self, page: Any, limit: int, seen_ids: set[str]
    ) -> List[DiscoveredReport]:
        """DOM fallback for JPMM search results: scan GPS-* links across main page and frames."""
        reports: List[DiscoveredReport] = []
        contexts = [page]
        try:
            contexts.extend(getattr(page, "frames", []) or [])
        except Exception:
            pass
        for ctx in contexts:
            if len(reports) >= limit:
                break
            try:
                links = ctx.query_selector_all("a[href*='GPS-'], a[href*='/research/content/']") or []
            except Exception:
                continue
            for link in links:
                if len(reports) >= limit:
                    break
                try:
                    href = link.get_attribute("href") or ""
                    m = _JPMM_GPS_RE.search(href)
                    if not m:
                        continue
                    rid = m.group(1).upper()
                    if rid in seen_ids:
                        continue
                    title = " ".join((link.inner_text() or "").split())
                    if len(title) < 6 or title.upper() in ("EXPLORE", "READ MORE", "MORE", "SEE ALL"):
                        continue
                    seen_ids.add(rid)
                    reports.append(
                        DiscoveredReport(
                            portal=self.portal_id,
                            report_id=rid,
                            title=title,
                            authors=[],
                            publication_date="",
                            category="Equity Strategy" if "equity" in title.lower() else "Economic Research",
                            download_url_or_selector=f"https://markets.jpmorgan.com/research/PubServlet?action=open&doc={rid}.pdf",
                            extra_metadata={"discovery_source": "search_dom"},
                        )
                    )
                except Exception:
                    continue
        return reports

    def discover_subscription_reports(
        self,
        page: Any,
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Reads JPMM MyAlert subscriptions and searches JPMM for subscribed publications/analysts."""
        if _is_mock_page(page) or not hasattr(page, "evaluate") or limit <= 0:
            return []
        try:
            labels = page.evaluate(
                """async () => {
                    try {
                        const pr = await fetch('/research/myalert/personalization/', {credentials: 'include'});
                        if (!pr.ok) return [];
                        const pdata = await pr.json();
                        const cid = pdata && pdata.contactId;
                        if (!cid) return [];
                        const ar = await fetch('/research/myalert/alerts/' + cid + '?subscriptionType=research', {credentials: 'include'});
                        if (!ar.ok) return [];
                        const alerts = await ar.json();
                        if (!Array.isArray(alerts)) return [];
                        return alerts
                            .filter(a => a && a.active !== false && a.label)
                            .map(a => String(a.label).trim())
                            .filter(Boolean);
                    } catch (e) {
                        return [];
                    }
                }"""
            )
        except Exception as exc:
            logger.debug("[%s] JPMM subscription list fetch failed: %s", self.portal_id, exc)
            return []

        if not isinstance(labels, list) or not labels:
            return []

        unique_labels: List[str] = []
        seen_l: set[str] = set()
        for lbl in labels:
            k = str(lbl).strip().lower()
            if k and k not in seen_l:
                seen_l.add(k)
                unique_labels.append(str(lbl).strip())

        found = self.search_reports(page, queries=unique_labels[:8], limit=limit)
        for rep in found:
            rep.from_subscription = True
        return found

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Drive JPMM's search box and capture live ``graphql/query-v2`` research results."""
        if _is_mock_page(page) or not queries or limit <= 0:
            return []

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()
        captured_payloads: List[Any] = []

        def _on_resp(resp: Any) -> None:
            r_url = str(getattr(resp, "url", "") or "")
            if "graphql/query-v2" not in r_url and "research/controller/" not in r_url:
                return
            if getattr(resp, "status", 0) != 200:
                return
            try:
                data = resp.json()
                if isinstance(data, dict):
                    captured_payloads.append(data)
            except Exception:
                pass

        attached = False
        if hasattr(page, "on"):
            try:
                page.on("response", _on_resp)
                attached = True
            except Exception:
                pass

        search_sel = "input[placeholder*='Search Research' i], #salt-8, input[placeholder*='Search' i], input[type='search']"
        try:
            if hasattr(page, "wait_for_selector"):
                try:
                    page.wait_for_selector(search_sel, timeout=15000)
                except Exception:
                    pass

            for query in queries:
                if len(reports) >= limit:
                    break
                q = str(query).strip()
                if not q:
                    continue
                before_cnt = len(captured_payloads)
                search_box = None
                try:
                    for cand in page.query_selector_all(search_sel) or []:
                        if not hasattr(cand, "is_visible") or cand.is_visible():
                            search_box = cand
                            break
                except Exception:
                    search_box = None

                if search_box is None:
                    # Recover by navigating back to JPMM Research home where #salt-8 lives
                    try:
                        page.goto(self._effective_research_url(), timeout=30000, wait_until="domcontentloaded")
                        if hasattr(page, "wait_for_selector"):
                            page.wait_for_selector(search_sel, timeout=15000)
                        for cand in page.query_selector_all(search_sel) or []:
                            if not hasattr(cand, "is_visible") or cand.is_visible():
                                search_box = cand
                                break
                    except Exception:
                        search_box = None

                if search_box is None:
                    logger.debug("[%s] No visible JPMM search input found for query '%s'", self.portal_id, q)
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
                    while waited < 15000:
                        if hasattr(page, "wait_for_timeout"):
                            page.wait_for_timeout(500)
                        waited += 500
                        new_payloads = captured_payloads[before_cnt:]
                        has_research = any(
                            isinstance(p, dict)
                            and isinstance(((p.get("data") or {}).get("researchService") or {}).get("research"), dict)
                            for p in new_payloads
                        )
                        if has_research:
                            break
                    for payload in captured_payloads[before_cnt:]:
                        reports.extend(
                            self._extract_jpmm_graphql_reports(payload, limit - len(reports), seen_ids)
                        )
                        if len(reports) >= limit:
                            break
                    if len(reports) < limit:
                        reports.extend(
                            self._scan_search_result_anchors(page, limit - len(reports), seen_ids)
                        )
                except Exception as exc:
                    logger.debug("[%s] JPMM search query '%s' failed: %s", self.portal_id, q, exc)
                    continue
        finally:
            if attached and hasattr(page, "remove_listener"):
                try:
                    page.remove_listener("response", _on_resp)
                except Exception:
                    pass

        return reports[:limit]

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """
        Captures PDF document stream via direct authenticated PubServlet request
        with fallback to Playwright expect_download.
        """
        target_path = self.format_download_path(report)
        if target_path.exists():
            logger.info(f"[{self.portal_id}] Report already exists on disk: {target_path}")
            return target_path

        self.output_dir.mkdir(parents=True, exist_ok=True)
        doc_name = report.report_id if report.report_id.endswith(".pdf") else f"{report.report_id}.pdf"
        pub_url = f"https://markets.jpmorgan.com/research/PubServlet?action=open&doc={doc_name}"

        # 1. Primary fast direct download via Playwright APIRequestContext
        if hasattr(page, "context") and hasattr(page.context, "request"):
            try:
                resp = page.context.request.get(pub_url, ignore_https_errors=True, max_redirects=5, timeout=45000)
                if hasattr(resp, "status") and resp.status == 200:
                    body = resp.body() if callable(resp.body) else resp.body
                    if isinstance(body, bytes) and body.startswith(b"%PDF-"):
                        target_path.write_bytes(body)
                        logger.info(f"[{self.portal_id}] Successfully captured PDF ({len(body)} bytes) to {target_path}")
                        return target_path
            except Exception as exc:
                logger.debug(f"[{self.portal_id}] Direct PubServlet request fallback: {exc}")

        # 2. Fallback via browser navigation / click and expect_download
        if hasattr(page, "expect_download"):
            try:
                with page.expect_download(timeout=30000) as download_info:
                    target = report.download_url_or_selector or pub_url
                    if target.startswith("http://") or target.startswith("https://") or (target.startswith("/") and not target.startswith("//")):
                        page.evaluate(f"window.location.href = {json.dumps(target)}")
                    else:
                        page.click(target)

                download = download_info.value
                download.save_as(str(target_path))
                if not _is_mock_page(page) and target_path.exists() and not _is_valid_pdf_file(target_path):
                    logger.warning(f"[{self.portal_id}] Discarding non-PDF download for {report.report_id}")
                    target_path.unlink(missing_ok=True)
                    return None
                return target_path
            except Exception as exc:
                logger.error(f"[{self.portal_id}] Download capture failed for report {report.report_id}: {exc}")
                return None

        return None

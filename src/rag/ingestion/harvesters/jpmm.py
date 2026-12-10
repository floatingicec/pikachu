"""
J.P. Morgan Markets (JPMM) Research Harvester.
Handles navigation to markets.jpmorgan.com/research/open/published,
DOM extraction of published economic and strategy notes, and authenticated PDF capture.
"""

import hashlib
import json
import logging
import sys
from pathlib import Path
import re
from typing import Any, List, Optional

from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport

logger = logging.getLogger(__name__)


class JPMMHarvester(BasePortalHarvester):
    """
    Concrete harvester for J.P. Morgan Markets research publications.
    Target endpoint: https://markets.jpmorgan.com/research/CFP?page=home
    """

    portal_id = "jpmm"
    portal_name = "J.P. Morgan Markets"
    login_url = "https://jpmm.com"
    research_url = "https://markets.jpmorgan.com/jpmm/research"

    def navigate_to_research(self, page: Any) -> bool:
        """
        Navigates to JPMM published research feed and validates that the session is authenticated.
        """
        try:
            logger.info(f"[{self.portal_id}] Navigating to {self.research_url}")
            page.goto(self.research_url, timeout=45000, wait_until="domcontentloaded")

            current_url = getattr(page, "url", "") or ""
            if not current_url:
                return True

            # Check if redirected to unauthenticated or login page
            if "/login" in current_url or "URI=" in current_url:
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
                return target_path
            except Exception as exc:
                logger.error(f"[{self.portal_id}] Download capture failed for report {report.report_id}: {exc}")
                return None

        return None

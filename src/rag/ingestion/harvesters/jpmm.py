"""
J.P. Morgan Markets (JPMM) Research Harvester.
Handles navigation to markets.jpmorgan.com/research/open/published,
DOM extraction of published economic and strategy notes, and authenticated PDF capture.
"""

import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, List, Optional

from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport

logger = logging.getLogger(__name__)


class JPMMHarvester(BasePortalHarvester):
    """
    Concrete harvester for J.P. Morgan Markets research publications.
    Target endpoint: https://markets.jpmorgan.com/research/open/published
    """

    portal_id = "jpmm"
    portal_name = "J.P. Morgan Markets"
    login_url = "https://jpmm.com"
    research_url = "https://markets.jpmorgan.com/research/open/published"

    def navigate_to_research(self, page: Any) -> bool:
        """
        Navigates to JPMM published research feed and validates that the session is authenticated.
        """
        try:
            logger.info(f"[{self.portal_id}] Navigating to {self.research_url}")
            page.goto(self.research_url, timeout=30000, wait_until="domcontentloaded")

            current_url = getattr(page, "url", "") or ""
            if not current_url:
                return True

            # Check if redirected to unauthenticated or login page
            if "/login" in current_url or "URI=" in current_url:
                logger.warning(f"[{self.portal_id}] Redirected to unauthenticated URL: {current_url}")
                return False

            return True
        except Exception as exc:
            logger.error(f"[{self.portal_id}] Navigation error to research feed: {exc}")
            return False

    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """
        Scrapes published research notes from JPMM DOM elements or embedded state.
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
                    dl_url = str(item.get("downloadUrl") or item.get("pdfUrl") or f"https://markets.jpmorgan.com/research/download/{rid}").strip()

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

        # 2. DOM scraping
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
                found = page.query_selector_all(selector)
                if found:
                    elements = found
                    break
            except Exception:
                continue

        for el in elements:
            if len(reports) >= limit:
                break
            try:
                # Report ID
                rid = el.get_attribute("data-report-id") or el.get_attribute("data-id") or el.get_attribute("id") or ""
                rid = str(rid).strip()

                # Title
                title_node = el.query_selector(".title, h2, h3, h4, .headline, a.title-link, [data-field='title']")
                title = title_node.inner_text().strip() if title_node else ""
                if not title:
                    continue

                if not rid:
                    # Try finding link containing /research/ or download
                    link_node = el.query_selector("a[href*='/research/'], a[href*='download']")
                    if link_node:
                        href = link_node.get_attribute("href") or ""
                        match = re.search(r"(\d{5,})", href)
                        if match:
                            rid = match.group(1)
                    if not rid:
                        rid = f"jpmm_{hashlib.md5(title.encode()).hexdigest()[:10]}"

                # Authors
                author_node = el.query_selector(".authors, .byline, .author, [data-field='authors']")
                authors: List[str] = []
                if author_node:
                    raw_auth = author_node.inner_text().strip()
                    authors = [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()]

                # Publication Date
                date_node = el.query_selector(".date, time, .pub-date, [data-field='date']")
                pub_date = ""
                if date_node:
                    pub_date = date_node.get_attribute("datetime") or date_node.inner_text().strip()

                # Category
                cat_node = el.query_selector(".category, .tag, .topic, [data-field='category']")
                category = cat_node.inner_text().strip() if cat_node else "Economic Research"

                # Download selector / link
                dl_node = el.query_selector("a.download, a[href*='download'], a[href$='.pdf'], button.download, [data-action='download']")
                dl_target = ""
                if dl_node:
                    href = dl_node.get_attribute("href")
                    if href:
                        dl_target = href
                    else:
                        dl_target = f"[data-report-id='{rid}'] .download"
                else:
                    dl_target = f"https://markets.jpmorgan.com/research/download/{rid}"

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

        return reports

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """
        Captures PDF document stream via Playwright expect_download and saves to output_dir.
        """
        target_path = self.format_download_path(report)
        if target_path.exists():
            logger.info(f"[{self.portal_id}] Report already exists on disk: {target_path}")
            return target_path

        self.output_dir.mkdir(parents=True, exist_ok=True)
        try:
            with page.expect_download(timeout=30000) as download_info:
                target = report.download_url_or_selector
                if target.startswith("http://") or target.startswith("https://") or (target.startswith("/") and not target.startswith("//")):
                    # Execute browser navigation / location change
                    page.evaluate(f"window.location.href = {json.dumps(target)}")
                else:
                    page.click(target)

            download = download_info.value
            download.save_as(str(target_path))
            return target_path
        except Exception as exc:
            logger.error(f"[{self.portal_id}] Download capture failed for report {report.report_id}: {exc}")
            return None

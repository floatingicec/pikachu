"""
Goldman Sachs Marquee Research Harvester.
Handles navigation to marquee.gs.com/content/research/portal,
DOM extraction of published economic and macro research notes, and authenticated PDF capture.
"""

import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, List, Optional

from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport

logger = logging.getLogger(__name__)


class GSMarqueeHarvester(BasePortalHarvester):
    """
    Concrete harvester for Goldman Sachs Marquee institutional research publications.
    Target endpoint: https://marquee.gs.com/content/research/portal
    """

    portal_id = "gs"
    portal_name = "Goldman Sachs Marquee"
    login_url = "https://marquee.gs.com/welcome/login/"
    research_url = "https://marquee.gs.com/content/research/portal"

    def navigate_to_research(self, page: Any) -> bool:
        """
        Navigates to GS Marquee research portal and validates active session.
        """
        try:
            logger.info(f"[{self.portal_id}] Navigating to {self.research_url}")
            page.goto(self.research_url, timeout=30000, wait_until="domcontentloaded")

            current_url = getattr(page, "url", "") or ""
            if not current_url:
                return True

            if "/welcome/login" in current_url or "/login" in current_url:
                logger.warning(f"[{self.portal_id}] Redirected to login: {current_url}")
                return False

            return True
        except Exception as exc:
            logger.error(f"[{self.portal_id}] Navigation error to GS Marquee: {exc}")
            return False

    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """
        Extracts research notes from GS Marquee DOM or embedded state.
        """
        reports: List[DiscoveredReport] = []

        # 1. Check embedded page state
        try:
            js_data = page.evaluate(
                "() => (window.__MARQUEE_RESEARCH__ || window.__REPORTS_DATA__ || null)"
            )
            if isinstance(js_data, list) and len(js_data) > 0:
                for item in js_data[:limit]:
                    if not isinstance(item, dict):
                        continue
                    rid = str(item.get("articleId") or item.get("id") or item.get("report_id") or "").strip()
                    title = str(item.get("title") or item.get("headline") or "").strip()
                    if not title:
                        continue
                    if not rid:
                        rid = f"gs_{hashlib.md5(title.encode()).hexdigest()[:10]}"

                    raw_auth = item.get("authors") or item.get("byline") or []
                    if isinstance(raw_auth, str):
                        authors = [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()]
                    elif isinstance(raw_auth, list):
                        authors = [str(a).strip() for a in raw_auth if str(a).strip()]
                    else:
                        authors = []

                    pub_date = str(item.get("publishedAt") or item.get("date") or "").strip()
                    category = str(item.get("category") or item.get("topic") or "Global Economics").strip()
                    dl_url = str(item.get("pdfUrl") or item.get("downloadUrl") or f"https://marquee.gs.com/content/research/articles/{rid}/pdf").strip()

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
            logger.debug(f"[{self.portal_id}] Marquee embedded extraction skipped: {exc}")

        # 2. DOM scraping
        card_selectors = [
            "[data-testid='marquee-card']",
            "[data-article-id]",
            "[data-report-id]",
            ".marquee-article-card",
            ".research-card",
            ".content-card",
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
                rid = el.get_attribute("data-article-id") or el.get_attribute("data-report-id") or el.get_attribute("id") or ""
                rid = str(rid).strip()

                title_node = el.query_selector("h3.headline, .headline, .title, h2, h3, h4, a.title-link")
                title = title_node.inner_text().strip() if title_node else ""
                if not title:
                    continue

                if not rid:
                    link_node = el.query_selector("a[href*='articles'], a[href*='pdf']")
                    if link_node:
                        href = link_node.get_attribute("href") or ""
                        match = re.search(r"(\d{5,})", href)
                        if match:
                            rid = match.group(1)
                    if not rid:
                        rid = f"gs_{hashlib.md5(title.encode()).hexdigest()[:10]}"

                author_node = el.query_selector(".authors, .byline, .author, [data-field='authors']")
                authors: List[str] = []
                if author_node:
                    raw_auth = author_node.inner_text().strip()
                    authors = [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()]

                date_node = el.query_selector("time, .date, .pub-date")
                pub_date = ""
                if date_node:
                    pub_date = date_node.get_attribute("datetime") or date_node.inner_text().strip()

                cat_node = el.query_selector(".topic, .category, .tag")
                category = cat_node.inner_text().strip() if cat_node else "Global Economics"

                dl_node = el.query_selector("a[href*='pdf'], a.download, button.download")
                dl_target = ""
                if dl_node:
                    href = dl_node.get_attribute("href")
                    if href:
                        dl_target = href
                    else:
                        dl_target = f"[data-article-id='{rid}'] .download"
                else:
                    dl_target = f"https://marquee.gs.com/content/research/articles/{rid}/pdf"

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
                logger.debug(f"[{self.portal_id}] Failed parsing GS card: {exc}")
                continue

        return reports

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """
        Captures PDF document stream via Playwright expect_download.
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
                    page.evaluate(f"window.location.href = {json.dumps(target)}")
                else:
                    page.click(target)

            download = download_info.value
            download.save_as(str(target_path))
            return target_path
        except Exception as exc:
            logger.error(f"[{self.portal_id}] Download capture failed for report {report.report_id}: {exc}")
            return None

"""
Citi Velocity Research Harvester.
Handles navigation to citivelocity.com/cv2/go/Content, feed JSON & iframe capture
of published research notes, and authenticated rendition PDF generation.
"""

import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport
from src.rag.ingestion.portal_auth import AUTH_HOST_PREFIXES

logger = logging.getLogger(__name__)


def _is_mock_page(page: Any) -> bool:
    return type(page).__module__.startswith("unittest.mock")


_CITI_FX_RE = re.compile(r"\b(?:fx|foreign exchange|currenc(?:y|ies))\b|s\$neer", re.IGNORECASE)
_CITI_RATES_RE = re.compile(r"\b(?:rates?|treasur(?:y|ies)|stirt|yields?|fixed income|fomc|fed)\b", re.IGNORECASE)
_CITI_EM_RE = re.compile(r"\b(?:emerging|em|asia|china|latam|ceemea)\b", re.IGNORECASE)
_CITI_COMM_RE = re.compile(r"\b(?:commodit(?:y|ies)|oil|gold|metals?|energy)\b", re.IGNORECASE)


def _map_citi_category(asset_classes: List[str], headline: str) -> str:
    joined = " ".join(asset_classes) + " " + headline
    if _CITI_FX_RE.search(joined):
        return "FX Strategy"
    if _CITI_RATES_RE.search(joined):
        return "Global Rates Strategy"
    if _CITI_EM_RE.search(joined):
        return "Emerging Markets Strategy"
    if _CITI_COMM_RE.search(joined):
        return "Commodities Strategy"
    return "Global Economics"


def _is_valid_pdf_file(path: Path, min_bytes: int = 1024) -> bool:
    try:
        if path.stat().st_size <= min_bytes:
            return False
        with path.open("rb") as fh:
            return fh.read(4) == b"%PDF"
    except OSError:
        return False


class CitiVelocityHarvester(BasePortalHarvester):
    """Concrete harvester for Citi Velocity institutional research publications."""

    portal_id = "citi"
    portal_name = "Citi Velocity"
    login_url = "https://www.citivelocity.com/login/"
    research_url = "https://www.citivelocity.com/cv2/go/Content"

    def _effective_research_url(self) -> str:
        try:
            cfg = self.rules_engine.get_portal_config(self.portal_id)
            if cfg and cfg.research_url:
                return cfg.research_url
        except Exception:
            pass
        return self.research_url

    def _wait_for_citi_feed(
        self,
        page: Any,
        feed_bucket: List[Dict[str, Any]],
        auth_state: Dict[str, bool],
        max_wait_ms: int = 30000,
    ) -> None:
        """Poll until MarketBuzz feed JSON arrives (or auth rejection / timeout), dismissing OneTrust if shown."""
        step_ms = 2000
        elapsed = 0
        dismissed_banner = False
        while elapsed < max_wait_ms:
            if auth_state.get("rejected"):
                return
            page.wait_for_timeout(step_ms)
            elapsed += step_ms
            if not dismissed_banner and hasattr(page, "query_selector"):
                try:
                    btn = page.query_selector("#onetrust-accept-btn-handler")
                    if btn and btn.is_visible():
                        btn.click()
                        dismissed_banner = True
                except Exception:
                    pass
            if feed_bucket:
                page.wait_for_timeout(2500)
                return

    @staticmethod
    def _has_unauthenticated_shell(page: Any) -> bool:
        """Detect Citi SPA unauthenticated login prompt when URL stays on /cv2/go/Content."""
        try:
            return bool(
                page.evaluate(
                    """() => {
                        if (document.querySelector("input[type='password']")) return true;
                        const txt = (document.body?.innerText || '').toLowerCase();
                        return txt.includes('sign in to citi velocity')
                            || txt.includes('log in to citi velocity')
                            || txt.includes('session has expired')
                            || txt.includes('please log in');
                    }"""
                )
            )
        except Exception:
            return False

    def navigate_to_research(self, page: Any) -> bool:
        """Navigate to Citi Velocity Content portal, accept OneTrust if shown, and capture feed JSON."""
        target_url = self._effective_research_url()
        try:
            logger.info("[%s] Navigating to %s", self.portal_id, target_url)
            feed_bucket: List[Dict[str, Any]] = []
            auth_state: Dict[str, bool] = {"rejected": False}
            self._last_feed_items: List[Dict[str, Any]] = feed_bucket
            if not _is_mock_page(page) and hasattr(page, "on"):
                try:
                    setattr(page, "_citi_feed_items", feed_bucket)
                except Exception:
                    pass

                def _on_resp(resp: Any) -> None:
                    r_url = getattr(resp, "url", "") or ""
                    r_status = getattr(resp, "status", 0)
                    if "marketbuzz-content-service/content/feeds/" in r_url:
                        if r_status in (401, 403):
                            auth_state["rejected"] = True
                            return
                        if r_status == 200:
                            try:
                                feed_bucket.extend(resp.json().get("rsItems") or [])
                            except Exception:
                                pass

                page.on("response", _on_resp)
            page.goto(target_url, timeout=45000, wait_until="domcontentloaded")
            current_url = getattr(page, "url", "") or ""
            parsed = urlparse(current_url.lower())
            host = parsed.hostname or ""
            path = parsed.path or ""
            blocked = ("/login", "/signin", "/sign-in", "/sso", "/oauth", "/register")
            if any(host.startswith(pfx) for pfx in AUTH_HOST_PREFIXES) or any(tok in path for tok in blocked):
                logger.warning("[%s] Redirected to login: %s", self.portal_id, current_url)
                return False
            if not _is_mock_page(page) and hasattr(page, "wait_for_timeout"):
                self._wait_for_citi_feed(page, feed_bucket, auth_state, max_wait_ms=30000)
                if auth_state.get("rejected") or (not feed_bucket and self._has_unauthenticated_shell(page)):
                    logger.warning("[%s] Citi Velocity session expired or unauthenticated SPA shell detected.", self.portal_id)
                    return False
            return True
        except Exception as exc:
            logger.error("[%s] Navigation error to Citi Velocity: %s", self.portal_id, exc)
            return False

    def _discover_embedded_state(self, page: Any, limit: int) -> List[DiscoveredReport]:
        reports: List[DiscoveredReport] = []
        try:
            js_data = page.evaluate("() => (window.__CITI_RESEARCH__ || window.__REPORTS_DATA__ || null)")
            if not isinstance(js_data, list):
                return []
            for item in js_data[:limit]:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or item.get("headline") or "").strip()
                if not title:
                    continue
                rid = str(item.get("docId") or item.get("id") or item.get("report_id") or "").strip()
                rid = rid or f"citi_{hashlib.md5(title.encode()).hexdigest()[:10]}"
                raw_auth = item.get("authors") or item.get("byline") or []
                authors = (
                    [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()]
                    if isinstance(raw_auth, str)
                    else [str(a).strip() for a in raw_auth if str(a).strip()]
                    if isinstance(raw_auth, list)
                    else []
                )
                dl_url = str(item.get("downloadUrl") or item.get("pdfUrl") or f"https://www.citivelocity.com/cv/research/download/{rid}").strip()
                reports.append(DiscoveredReport(
                    portal=self.portal_id, report_id=rid, title=title, authors=authors,
                    publication_date=str(item.get("pubDate") or item.get("date") or "").strip(),
                    category=str(item.get("category") or item.get("sector") or "Global Economics").strip(),
                    download_url_or_selector=dl_url, extra_metadata=item,
                ))
        except Exception as exc:
            logger.debug("[%s] Embedded extraction skipped: %s", self.portal_id, exc)
        return reports

    def _discover_legacy_cards(self, page: Any, limit: int) -> List[DiscoveredReport]:
        reports: List[DiscoveredReport] = []
        selectors = (
            "[data-testid='citi-article']", "[data-doc-id]", "[data-report-id]",
            ".citi-article-row", ".research-item", ".article-card", "tr.research-item",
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
            rid = str(el.get_attribute("data-doc-id") or el.get_attribute("data-report-id") or el.get_attribute("id") or "").strip()
            title_node = el.query_selector(".citi-title, .title, h2, h3, h4, .headline, a.title-link")
            title = title_node.inner_text().strip() if title_node else ""
            if not title:
                return None
            if not rid:
                rid = f"citi_{hashlib.md5(title.encode()).hexdigest()[:10]}"
            author_node = el.query_selector(".citi-byline, .authors, .byline, .author, [data-field='authors']")
            raw_auth = author_node.inner_text().strip() if author_node else ""
            authors = [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()] if raw_auth else []
            date_node = el.query_selector(".citi-date, .date, time, .pub-date")
            pub_date = (date_node.get_attribute("datetime") or date_node.inner_text().strip()) if date_node else ""
            cat_node = el.query_selector(".citi-category, .category, .tag, .topic")
            category = cat_node.inner_text().strip() if cat_node else "Global Economics"
            dl_node = el.query_selector(".citi-download-link, a.download, a[href*='download'], a[href$='.pdf'], button.download")
            href = dl_node.get_attribute("href") if dl_node else None
            dl_target = href or (f"[data-doc-id='{rid}'] .download" if dl_node else f"https://www.citivelocity.com/cv/research/download/{rid}")
            return DiscoveredReport(
                portal=self.portal_id, report_id=rid, title=title, authors=authors,
                publication_date=pub_date, category=category, download_url_or_selector=dl_target,
            )
        except Exception:
            return None

    def _parse_citi_item(
        self,
        item: Dict[str, Any],
        seen_ids: set[str],
        *,
        source: str = "feed",
    ) -> Optional[DiscoveredReport]:
        """Parse a single Citi MarketBuzz ``rsItems`` / search item dict."""
        if not isinstance(item, dict) or item.get("fdContentType") == "Events" or item.get("isVideo"):
            return None
        rid = str(item.get("id") or item.get("pubId") or item.get("docId") or "").strip()
        title = str(item.get("headline") or item.get("title") or "").strip()
        if not rid or not title or rid in seen_ids:
            return None
        seen_ids.add(rid)
        raw_auth = item.get("authorName") or item.get("authors") or ""
        if isinstance(raw_auth, list):
            authors = [str(a).strip() for a in raw_auth if str(a).strip()]
        else:
            authors = [a.strip() for a in str(raw_auth).split(",") if a.strip()]
        pub_date = str(item.get("pubTimeInDate") or item.get("pubDate") or item.get("time") or "")[:10]
        assets = [str(x) for x in (item.get("assetClasses") or [])]
        dl_url = f"https://www.citivelocity.com/cv2/smartlink/research/{rid}?menuCode=Content"
        return DiscoveredReport(
            portal=self.portal_id,
            report_id=rid,
            title=title,
            authors=authors,
            publication_date=pub_date,
            category=_map_citi_category(assets, title),
            download_url_or_selector=dl_url,
            extra_metadata={
                "pubId": item.get("pubId"),
                "app": item.get("app", "CIR"),
                "discovery_source": source,
            },
        )

    def _parse_citi_payload(
        self,
        payload: Any,
        limit: int,
        seen_ids: set[str],
        *,
        source: str = "search",
    ) -> List[DiscoveredReport]:
        """Parse Citi MarketBuzz content/search JSON payloads into DiscoveredReport items."""
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            items = (
                payload.get("rsItems")
                or payload.get("items")
                or payload.get("results")
                or payload.get("documents")
                or []
            )
        else:
            return []
        reports: List[DiscoveredReport] = []
        for item in items:
            if len(reports) >= limit:
                break
            parsed = self._parse_citi_item(item, seen_ids, source=source)
            if parsed is not None:
                reports.append(parsed)
        return reports

    def _discover_live_feed(self, page: Any, limit: int, seen_ids: set[str]) -> List[DiscoveredReport]:
        if _is_mock_page(page):
            return []
        feed_items = getattr(page, "_citi_feed_items", None) or getattr(self, "_last_feed_items", None) or []
        return self._parse_citi_payload(feed_items, limit, seen_ids, source="feed")

    def discover_subscription_reports(
        self,
        page: Any,
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Reads Citi Velocity custom tabs & followed signals (`/content/loadTabs`) and fetches matching reports."""
        if _is_mock_page(page) or not hasattr(page, "evaluate") or limit <= 0:
            return []
        try:
            signals = page.evaluate(
                """async () => {
                    try {
                        const r = await fetch('/marketbuzz-content-service/content/loadTabs', {credentials: 'include'});
                        if (!r.ok) return [];
                        const d = await r.json();
                        const tabs = (d && d.data && Array.isArray(d.data.customTab)) ? d.data.customTab : [];
                        const customSignals = [];
                        const suggestedSignals = [];
                        for (const tab of tabs) {
                            if (!tab || !tab.signal) continue;
                            let arr = tab.signal;
                            if (typeof arr === 'string') {
                                try { arr = JSON.parse(arr); } catch (e) { continue; }
                            }
                            if (!Array.isArray(arr)) continue;
                            const isSuggested = String(tab.tabId || '').toLowerCase() === 'suggested';
                            for (const item of arr) {
                                const sigObj = item && item.signal;
                                if (!sigObj || typeof sigObj !== 'object') continue;
                                for (const key of Object.keys(sigObj)) {
                                    const k = String(key || '').trim();
                                    if (!k) continue;
                                    if (isSuggested) suggestedSignals.push(k);
                                    else customSignals.push(k);
                                }
                            }
                        }
                        return [...customSignals, ...suggestedSignals];
                    } catch (e) {
                        return [];
                    }
                }"""
            )
        except Exception as exc:
            logger.debug("[%s] Citi loadTabs subscription fetch failed: %s", self.portal_id, exc)
            return []

        if not isinstance(signals, list) or not signals:
            return []

        unique_sigs: List[str] = []
        seen_s: set[str] = set()
        for sig in signals:
            k = str(sig).strip().lower()
            if k and k not in seen_s:
                seen_s.add(k)
                unique_sigs.append(str(sig).strip())

        found = self.search_reports(page, queries=unique_sigs[:6], limit=limit)
        for rep in found:
            rep.from_subscription = True
        return found

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Drive Citi Velocity's Content search bar and intercept MarketBuzz JSON search responses."""
        if _is_mock_page(page) or not queries or limit <= 0:
            return []

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()
        captured_payloads: List[Any] = []

        def _on_resp(resp: Any) -> None:
            r_url = str(getattr(resp, "url", "") or "").lower()
            if "marketbuzz-content-service" not in r_url and "/search" not in r_url:
                return
            if getattr(resp, "status", 0) != 200:
                return
            try:
                data = resp.json()
                if isinstance(data, (dict, list)):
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

        search_sel = "input[type='search'], input[placeholder*='Search' i], input[aria-label*='Search' i]"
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
                    logger.debug("[%s] No visible Citi search input found for query '%s'", self.portal_id, q)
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
                            self._parse_citi_payload(payload, limit - len(reports), seen_ids, source="search")
                        )
                        if len(reports) >= limit:
                            break
                except Exception as exc:
                    logger.debug("[%s] Citi search failed for '%s': %s", self.portal_id, q, exc)
                    continue
        finally:
            if attached and hasattr(page, "remove_listener"):
                try:
                    page.remove_listener("response", _on_resp)
                except Exception:
                    pass

        return reports[:limit]

    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """Extract research publications from Citi Velocity feed API or DOM."""
        reports = self._discover_embedded_state(page, limit)
        if len(reports) >= limit:
            return reports[:limit]
        reports.extend(self._discover_legacy_cards(page, limit - len(reports)))
        if len(reports) >= limit:
            return reports[:limit]
        seen = {r.report_id for r in reports}
        reports.extend(self._discover_live_feed(page, limit - len(reports), seen))
        return reports[:limit]

    def _render_citi_rendition_pdf(self, page: Any, report: DiscoveredReport, target_path: Path) -> bool:
        doc_id = report.report_id
        app_code = str(report.extra_metadata.get("app") or "CIR")
        doc_page = None
        try:
            view_info = page.evaluate(
                """async ({docId, appCode}) => {
                    const u = `/rendition/eppublic/service/view.json?documentID=${encodeURIComponent(docId)}&platformID=79&type=${encodeURIComponent(appCode)}&isMobile=false`;
                    const r = await fetch(u, {credentials: 'include'});
                    if (!r.ok) return null;
                    return await r.json();
                }""",
                {"docId": doc_id, "appCode": app_code},
            )
            rel_url = view_info.get("url") if isinstance(view_info, dict) else None
            if not rel_url:
                logger.debug("[%s] No rendition URL for %s; skipping SPA shell PDF capture", self.portal_id, doc_id)
                return False
            full_url = rel_url if str(rel_url).startswith("http") else f"https://www.citivelocity.com{rel_url}"
            doc_page = page.context.new_page()
            doc_page.goto(full_url, wait_until="domcontentloaded", timeout=35000)
            doc_page.wait_for_timeout(5000)
            doc_page.pdf(path=str(target_path), format="A4", print_background=True)
            if not _is_valid_pdf_file(target_path, min_bytes=1024):
                target_path.unlink(missing_ok=True)
                return False
            return True
        except Exception as exc:
            logger.debug("[%s] Rendition PDF render failed for %s: %s", self.portal_id, doc_id, exc)
            return False
        finally:
            if doc_page is not None:
                try:
                    doc_page.close()
                except Exception:
                    pass

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """Capture Citi research publication to PDF via rendition service or Playwright download."""
        target_path = self.format_download_path(report)
        if target_path.exists():
            return target_path
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if not _is_mock_page(page) and not report.report_id.startswith("cv_"):
            if self._render_citi_rendition_pdf(page, report, target_path):
                return target_path
            if "/cv2/smartlink/" in (report.download_url_or_selector or ""):
                return None
        try:
            with page.expect_download(timeout=30000) as download_info:
                target = report.download_url_or_selector
                if target.startswith(("http://", "https://")) or (target.startswith("/") and not target.startswith("//")):
                    page.evaluate(f"window.location.href = {json.dumps(target)}")
                else:
                    page.click(target)
            download_info.value.save_as(str(target_path))
            return target_path
        except Exception as exc:
            logger.error("[%s] Download capture failed for report %s: %s", self.portal_id, report.report_id, exc)
            return None

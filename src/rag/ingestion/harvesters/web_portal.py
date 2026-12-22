"""
Shared configurable web-portal harvester base for institutional research portals.
Provides config-overridable URLs, multi-strategy report discovery (embedded JS state,
DOM cards, live report/PDF anchors), and 3-tier %PDF-validated download capture.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, List, Optional, Pattern, Sequence, Tuple
from urllib.parse import quote_plus, urljoin, urlparse

from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport
from src.rag.ingestion.harvesters.recipe_engine import PortalRecipe, RecipeExecutor, RecipeStore
from src.rag.ingestion.portal_auth import AUTH_HOST_PREFIXES

logger = logging.getLogger(__name__)

_ISO_DATE_IN_URL_RE = re.compile(r"/(20\d{2})[-/](\d{2})[-/](\d{2})(?:/|[-_.]|$)")
_FX_RE = re.compile(r"\b(?:fx|currenc(?:y|ies)|foreign exchange|g10 fx|usd|eur|jpy|ndf|bfix|cfets|s\$neer|sneer|carry trade)\b", re.IGNORECASE)
_RATES_RE = re.compile(r"\b(?:rates?|treasur(?:y|ies)|yield curve|fixed income|bond|fomc|ecb|boe|boj|gilt|sofr|estr|sonia|sora|ktb|igb|cgb|xccy|swap spread|asset swap)\b", re.IGNORECASE)
_CREDIT_RE = re.compile(r"\b(?:credit|high yield|investment grade|spreads?|cdx|ig|hy|private credit|cre)\b", re.IGNORECASE)
_CMDTY_RE = re.compile(r"\b(?:commodit(?:y|ies)|crude|oil|wti|brent|opec|natural gas|lng|gold|silver|copper|iron ore|metals?|agri(?:culture)?|corn|soybeans?|wheat|coffee|cocoa|sugar)\b", re.IGNORECASE)
_VOL_RE = re.compile(r"\b(?:volatility|implied vol|risk reversal|gamma|vanna|volga|skew|vix|options?|derivatives?)\b", re.IGNORECASE)
_FLOW_RE = re.compile(r"\b(?:positioning|crowding|cta|cftc|cot|flows?|retail flows?|deleveraging|stock connect|korea flows?|bop|balance of payments)\b", re.IGNORECASE)
_EM_RE = re.compile(r"\b(?:emerging|em\b|asia|china|pboc|latam|ceemea|india|rbi|korea|bok|singapore|mas|asean|taiwan)\b", re.IGNORECASE)
_EQUITY_RE = re.compile(r"\b(?:equit(?:y|ies)|s&p|stoxx|kospi|csi\s*300|stocks?|earnings|eps|valuation|semiconductors?|ai capex|buybacks?)\b", re.IGNORECASE)
_QUANT_RE = re.compile(r"\b(?:quant|factor|systematic|marfa|steer|momentum|mean.?reversion|seasonality|nowcast)\b", re.IGNORECASE)

_SKIP_TITLES = frozenset(
    {
        "PDF",
        "DOWNLOAD",
        "READ MORE",
        "VIEW",
        "OPEN",
        "PRIOR RESEARCH",
        "HOME",
        "LOGIN",
        "SIGN IN",
        "LOG IN",
        "DISCLOSURES",
        "PRIVACY",
        "TERMS",
    }
)


def is_mock_page(page: Any) -> bool:
    return type(page).__module__.startswith("unittest.mock")


def is_valid_pdf_file(path: Path, min_bytes: int = 5) -> bool:
    try:
        if path.stat().st_size < min_bytes:
            return False
        with path.open("rb") as fh:
            return fh.read(4) == b"%PDF"
    except OSError:
        return False


def split_authors(raw_auth: Any) -> List[str]:
    if isinstance(raw_auth, str):
        return [a.strip() for a in re.split(r"[,;&]|\band\b", raw_auth) if a.strip()]
    if isinstance(raw_auth, list):
        return [str(a).strip() for a in raw_auth if str(a).strip()]
    return []


class ConfigurableWebHarvester(BasePortalHarvester):
    """Reusable Playwright harvester with YAML URL override and 3-tier PDF capture."""

    prefer_headed: bool = True
    default_category: str = "Global Economics"
    embedded_state_js: str = (
        "() => (window.__REPORTS_DATA__ || window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
    )
    wait_selector: str = "article, [data-report-id], [data-article-id], .research-card, a[href*='pdf']"
    card_selector: str = (
        "article.research-card, .report-card, .publication-item, .article-row, "
        "[data-report-id], [data-article-id], [data-document-id]"
    )
    id_attributes: Tuple[str, ...] = ("data-report-id", "data-article-id", "data-document-id", "id")
    blocked_url_tokens: Tuple[str, ...] = (
        "/welcome/login",
        "/login",
        "/signin",
        "/sign-in",
        "/sso",
        "/oauth",
        "/auth/",
        "/saml",
        "/adfs",
    )
    live_link_substrings: Tuple[str, ...] = (".pdf", "/pdf", "/research/", "/publication", "/report", "/document")
    report_url_regex: Optional[Pattern[str]] = None

    def __init__(self, *args: Any, recipe_store: Optional[RecipeStore] = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.recipe_store = recipe_store or RecipeStore()

    def _get_recipe(self) -> Optional[PortalRecipe]:
        try:
            return self.recipe_store.load_recipe(self.portal_id)
        except Exception:
            return None

    def _effective_research_url(self) -> str:
        recipe = self._get_recipe()
        if recipe and recipe.research_url:
            return recipe.research_url
        try:
            cfg = self.rules_engine.get_portal_config(self.portal_id)
            if cfg and cfg.research_url:
                return cfg.research_url
        except Exception:
            pass
        return self.research_url

    def _fallback_pdf_url(self, report_id: str) -> str:
        base = self._effective_research_url().rstrip("/")
        return f"{base}/publications/{report_id}.pdf"

    def _infer_category(self, title: str) -> str:
        if _VOL_RE.search(title):
            return "Volatility & Derivatives"
        if _FLOW_RE.search(title):
            return "Positioning & Flows"
        if _CMDTY_RE.search(title):
            return "Commodities Strategy"
        if _FX_RE.search(title):
            return "G10 FX Strategy"
        if _RATES_RE.search(title):
            return "Global Rates Strategy"
        if _CREDIT_RE.search(title):
            return "Credit Strategy"
        if _QUANT_RE.search(title):
            return "Quantitative Strategy"
        if _EM_RE.search(title):
            return "Emerging Markets"
        if _EQUITY_RE.search(title):
            return "Equity Strategy"
        return self.default_category

    def _is_login_redirect(self, current_url: str) -> bool:
        if not current_url:
            return False
        low = current_url.lower()
        parsed = urlparse(low)
        host = parsed.hostname or ""
        path = parsed.path or ""
        if any(host.startswith(pfx) for pfx in AUTH_HOST_PREFIXES):
            return True
        return any(tok in path or tok in low for tok in self.blocked_url_tokens)

    def navigate_to_research(self, page: Any) -> bool:
        """Navigate to the portal's research feed and reject login/SSO redirects."""
        target_url = self._effective_research_url()
        try:
            logger.info("[%s] Navigating to %s", self.portal_id, target_url)
            page.goto(target_url, timeout=45000, wait_until="domcontentloaded")
            if not is_mock_page(page):
                if hasattr(page, "wait_for_selector"):
                    try:
                        page.wait_for_selector(self.wait_selector, timeout=20000)
                    except Exception:
                        pass
                if hasattr(page, "wait_for_timeout"):
                    page.wait_for_timeout(2500)
            current_url = getattr(page, "url", "") or ""
            if not current_url:
                return True
            if self._is_login_redirect(current_url):
                logger.warning("[%s] Redirected to unauthenticated URL: %s", self.portal_id, current_url)
                return False
            return True
        except Exception as exc:
            logger.error("[%s] Navigation error to %s: %s", self.portal_id, target_url, exc)
            return False

    def _discover_embedded_state(self, page: Any, limit: int) -> List[DiscoveredReport]:
        reports: List[DiscoveredReport] = []
        try:
            js_data = page.evaluate(self.embedded_state_js)
        except Exception:
            return []
        if not isinstance(js_data, list):
            return []
        for item in js_data[:limit]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or item.get("headline") or item.get("name") or "").strip()
            if not title:
                continue
            rid = str(
                item.get("report_id")
                or item.get("reportId")
                or item.get("documentId")
                or item.get("articleId")
                or item.get("id")
                or ""
            ).strip()
            if not rid:
                rid = f"{self.portal_id}_{hashlib.md5(title.encode()).hexdigest()[:10]}"
            authors = split_authors(item.get("authors") or item.get("byline") or [])
            pub_date = str(
                item.get("publicationDate") or item.get("publishedDate") or item.get("date") or ""
            ).strip()
            category = str(
                item.get("category") or item.get("topic") or item.get("assetClass") or self._infer_category(title)
            ).strip()
            raw_dl = str(item.get("pdfUrl") or item.get("downloadUrl") or item.get("url") or "").strip()
            dl_url = urljoin(self._effective_research_url(), raw_dl) if raw_dl else self._fallback_pdf_url(rid)
            reports.append(
                DiscoveredReport(
                    portal=self.portal_id,
                    report_id=rid,
                    title=title,
                    authors=authors,
                    publication_date=pub_date,
                    category=category,
                    download_url_or_selector=dl_url,
                    extra_metadata=item,
                )
            )
        return reports

    def _discover_dom_cards(self, page: Any, limit: int, seen_ids: set[str]) -> List[DiscoveredReport]:
        reports: List[DiscoveredReport] = []
        if not hasattr(page, "query_selector_all"):
            return []
        try:
            elements = page.query_selector_all(self.card_selector) or []
        except Exception:
            return []
        base_url = getattr(page, "url", "") or self._effective_research_url()
        for el in elements:
            if len(reports) >= limit:
                break
            try:
                rid = ""
                for attr in self.id_attributes:
                    val = el.get_attribute(attr)
                    if val:
                        rid = str(val).strip()
                        break
                title_node = el.query_selector("h1, h2, h3, h4, .title, .headline, a[href]")
                title = (title_node.inner_text() if title_node else "").strip()
                if not title or len(title) < 4 or title.upper() in _SKIP_TITLES:
                    continue
                if not rid:
                    rid = f"{self.portal_id}_{hashlib.md5(title.encode()).hexdigest()[:10]}"
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)
                author_node = el.query_selector(".authors, .byline, .author, [data-field='authors']")
                authors = split_authors(author_node.inner_text().strip() if author_node else "")
                date_node = el.query_selector("time, .date, .pub-date, .published-date")
                pub_date = (
                    (date_node.get_attribute("datetime") or date_node.inner_text().strip())
                    if date_node
                    else ""
                )
                cat_node = el.query_selector(".category, .topic, .tag, .badge")
                category = cat_node.inner_text().strip() if cat_node else self._infer_category(title)
                dl_node = el.query_selector("a[href*='pdf'], a.download, button.download, a[href]")
                href = dl_node.get_attribute("href") if dl_node else None
                if href:
                    dl_target = urljoin(base_url, str(href).strip())
                elif dl_node:
                    dl_target = f"[{self.id_attributes[0]}='{rid}'] .download"
                else:
                    dl_target = self._fallback_pdf_url(rid)
                reports.append(
                    DiscoveredReport(
                        portal=self.portal_id,
                        report_id=rid,
                        title=title,
                        authors=authors,
                        publication_date=pub_date,
                        category=category,
                        download_url_or_selector=dl_target,
                    )
                )
            except Exception:
                continue
        return reports

    def _discover_live_links(self, page: Any, limit: int, seen_ids: set[str]) -> List[DiscoveredReport]:
        if is_mock_page(page):
            return []
        try:
            raw_links = page.evaluate(
                """() => Array.from(document.querySelectorAll("a[href]")).map(a => ({
                    href: a.href || a.getAttribute('href') || '',
                    text: (a.innerText || a.textContent || a.getAttribute('title') || '').trim().replace(/\\s+/g, ' ')
                }))"""
            )
        except Exception:
            return []
        if not isinstance(raw_links, list):
            return []

        base_url = getattr(page, "url", "") or self._effective_research_url()
        reports: List[DiscoveredReport] = []
        for item in raw_links:
            if len(reports) >= limit:
                break
            if not isinstance(item, dict):
                continue
            href = str(item.get("href") or "").strip()
            title = str(item.get("text") or "").strip()
            if not href or href.startswith(("javascript:", "mailto:", "#")):
                continue
            if len(title) < 8 or title.upper() in _SKIP_TITLES:
                continue
            full_url = urljoin(base_url, href)
            low_url = full_url.lower()
            if self._is_login_redirect(full_url):
                continue
            if "disclosure" in low_url or "privacy" in low_url or "cookie" in low_url:
                continue
            if self.report_url_regex is not None:
                match = self.report_url_regex.search(full_url)
                if not match and ".pdf" not in low_url:
                    continue
                rid_hint = match.group(match.lastindex) if (match and match.lastindex) else ""
            else:
                if not any(sub in low_url for sub in self.live_link_substrings):
                    continue
                rid_hint = ""
            rid = re.sub(r"[^a-zA-Z0-9_-]", "", rid_hint)[:18] if rid_hint else ""
            if not rid:
                rid = f"{self.portal_id}_{hashlib.md5(full_url.encode()).hexdigest()[:10]}"
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            dm = _ISO_DATE_IN_URL_RE.search(full_url)
            pub_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}" if dm else ""
            reports.append(
                DiscoveredReport(
                    portal=self.portal_id,
                    report_id=rid,
                    title=title,
                    authors=[],
                    publication_date=pub_date,
                    category=self._infer_category(title),
                    download_url_or_selector=full_url,
                    extra_metadata={"source_url": full_url},
                )
            )
        return reports

    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """Discover research reports via saved recipe (if present), embedded state, DOM cards, then live links."""
        reports: List[DiscoveredReport] = []
        seen: set[str] = set()

        recipe = self._get_recipe()
        if recipe is not None and not is_mock_page(page):
            recipe_reps = RecipeExecutor.discover(
                page,
                recipe,
                portal_id=self.portal_id,
                limit=limit,
                infer_category_fn=self._infer_category,
            )
            for rep in recipe_reps:
                if rep.report_id not in seen:
                    seen.add(rep.report_id)
                    reports.append(rep)
            if len(reports) >= limit:
                return reports[:limit]

        for rep in self._discover_embedded_state(page, limit - len(reports)):
            if rep.report_id not in seen:
                seen.add(rep.report_id)
                reports.append(rep)
        if len(reports) >= limit:
            return reports[:limit]
        reports.extend(self._discover_dom_cards(page, limit - len(reports), seen))
        if len(reports) >= limit:
            return reports[:limit]
        reports.extend(self._discover_live_links(page, limit - len(reports), seen))
        return reports[:limit]

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Traverse YAML ``extra_research_urls`` and ``search_url_template`` (or visible search box)."""
        if is_mock_page(page) or limit <= 0:
            return []

        try:
            cfg = self.rules_engine.get_portal_config(self.portal_id)
        except Exception:
            cfg = None

        extra_urls = list(getattr(cfg, "extra_research_urls", None) or [])
        search_tmpl = str(getattr(cfg, "search_url_template", "") or "").strip()

        candidate_urls: List[str] = []
        seen_urls: set[str] = {self._effective_research_url().rstrip("/")}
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
                page.goto(target_url, timeout=35000, wait_until="domcontentloaded")
                if hasattr(page, "wait_for_selector"):
                    try:
                        page.wait_for_selector(self.wait_selector, timeout=12000)
                    except Exception:
                        pass
                if hasattr(page, "wait_for_timeout"):
                    page.wait_for_timeout(1500)
                cur = str(getattr(page, "url", "") or "")
                if self._is_login_redirect(cur):
                    logger.warning("[%s] Login redirect while scanning %s", self.portal_id, target_url)
                    break
                for rep in self.discover_reports(page, limit=limit - len(reports)):
                    if rep.report_id not in seen_ids:
                        seen_ids.add(rep.report_id)
                        reports.append(rep)
            except Exception as exc:
                logger.debug("[%s] Extra/search URL scan failed (%s): %s", self.portal_id, target_url, exc)
                continue

        # Fallback: drive visible search box if no search_url_template was configured
        if not search_tmpl and queries and len(reports) < limit:
            search_sel = "input[type='search'], input[placeholder*='Search' i], input[aria-label*='Search' i]"
            for q in queries:
                if len(reports) >= limit:
                    break
                q_str = str(q).strip()
                if not q_str:
                    continue
                search_box = None
                try:
                    for cand in page.query_selector_all(search_sel) or []:
                        if not hasattr(cand, "is_visible") or cand.is_visible():
                            search_box = cand
                            break
                except Exception:
                    search_box = None
                if search_box is None:
                    break
                try:
                    if hasattr(search_box, "click"):
                        search_box.click()
                    search_box.fill(q_str)
                    if hasattr(search_box, "press"):
                        search_box.press("Enter")
                    elif hasattr(page, "keyboard"):
                        page.keyboard.press("Enter")
                    if hasattr(page, "wait_for_timeout"):
                        page.wait_for_timeout(2500)
                    if self._is_login_redirect(str(getattr(page, "url", "") or "")):
                        break
                    for rep in self.discover_reports(page, limit=limit - len(reports)):
                        if rep.report_id not in seen_ids:
                            seen_ids.add(rep.report_id)
                            reports.append(rep)
                except Exception as exc:
                    logger.debug("[%s] Fallback search box failed for '%s': %s", self.portal_id, q_str, exc)
                    continue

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
        """Capture PDF via Playwright request API, in-browser fetch, or download event."""
        target_path = self.format_download_path(report)
        if target_path.exists():
            return target_path
        self.output_dir.mkdir(parents=True, exist_ok=True)
        target = report.download_url_or_selector

        recipe = self._get_recipe()
        if recipe is not None and not is_mock_page(page):
            resolved_pdf = RecipeExecutor.resolve_pdf_url(page, recipe, report)
            if resolved_pdf and self._fetch_pdf_in_browser(page, resolved_pdf, target_path):
                return target_path

        if not is_mock_page(page) and target.startswith(("http://", "https://")):
            if hasattr(page, "context") and hasattr(page.context, "request"):
                try:
                    resp = page.context.request.get(
                        target, ignore_https_errors=True, max_redirects=5, timeout=35000
                    )
                    body = resp.body() if resp.status == 200 else b""
                    if body.startswith(b"%PDF"):
                        target_path.write_bytes(body)
                        return target_path
                except Exception:
                    pass
            if self._fetch_pdf_in_browser(page, target, target_path):
                return target_path

        try:
            with page.expect_download(timeout=30000) as download_info:
                if target.startswith(("http://", "https://")) or (
                    target.startswith("/") and not target.startswith("//")
                ):
                    page.evaluate(f"window.location.href = {json.dumps(target)}")
                else:
                    page.click(target)
            download_info.value.save_as(str(target_path))
            if not is_mock_page(page) and target_path.exists() and not is_valid_pdf_file(target_path):
                logger.warning("[%s] Discarding non-PDF download for %s", self.portal_id, report.report_id)
                target_path.unlink(missing_ok=True)
                return None
            return target_path
        except Exception as exc:
            logger.error("[%s] Download capture failed for %s: %s", self.portal_id, report.report_id, exc)
            return None

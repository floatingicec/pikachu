"""
Vanda Research Two-Lane Adapter & Harvester.
Targets Vanda Research's Launchpad platform (https://www.vanda-analytics.com/launchpad):

  Lane 1 (Structured Data):
    Invokes `VandaStructuredAdapter` to pull live cross-asset positioning z-scores
    (`/positioning/latest`) and Chart Library metadata (`/chart-library/charts`)
    directly into DuckDB (`vanda_analytics.duckdb`) + Parquet, and emits a compact
    daily Positioning Snapshot Markdown brief (~400 tokens) into RAG.

  Lane 2 (Direct HTML/JSON -> Compact Markdown RAG):
    Discovers Vanda's written insights via official Intelligence API v1 (`x-api-key`
    when `VANDA_API_KEY` is entitled) or Launchpad CMS feeds (`manual`, `automated`,
    `intelligence/vanda`, `intelligence/exantedata`) and converts `content_html` /
    `post_content` directly into clean, token-efficient Markdown (preserving HTML
    tables as Markdown pipe tables and chart captions/URLs) — skipping wasteful
    HTML -> PDF -> PyMuPDF round-trips.
"""
from __future__ import annotations

from html import unescape
from html.parser import HTMLParser
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence

from src.rag.ingestion.harvesters.base import DiscoveredReport
from src.rag.ingestion.harvesters.web_portal import ConfigurableWebHarvester, is_mock_page

logger = logging.getLogger(__name__)

_VANDA_API_BASE = "https://api.vanda-analytics.com"
_VANDA_TOKEN_PATH = "/auth/access-token"
_VANDA_CMS_PAGE_URL_TMPL = f"{_VANDA_API_BASE}/cms/pages/{{page_id}}"
_VANDA_INTEL_V1_LIST_TMPL = f"{_VANDA_API_BASE}/cms/intelligence/v1/publications/?limit={{limit}}"
_VANDA_INTEL_V1_DETAIL_TMPL = f"{_VANDA_API_BASE}/cms/intelligence/v1/publications/{{pub_id}}/"

_VANDA_DISCOVERY_FEEDS = (
    ("page", f"{_VANDA_API_BASE}/cms/pages/?records_per_page={{limit}}&creation_type=manual&published=true&page_number=1"),
    ("page", f"{_VANDA_API_BASE}/cms/pages/?records_per_page={{limit}}&creation_type=automated&published=true&page_number=1"),
    ("intel", f"{_VANDA_API_BASE}/cms/intelligence/vanda/?page_number=1&records_per_page={{limit}}"),
    ("exante", f"{_VANDA_API_BASE}/cms/intelligence/exantedata/?page_number=1&records_per_page={{limit}}"),
)

_BOILERPLATE_LINES = (
    "read on vanda analytics",
    "unsubscribe",
    "manage preferences",
    "view in browser",
    "all rights reserved",
    "this email was sent to",
)


def _get_vanda_api_key() -> str:
    """Reads VANDA_API_KEY from environment or AppSettings without logging raw secrets."""
    env_val = (os.environ.get("VANDA_API_KEY") or "").strip()
    if env_val:
        return env_val
    try:
        from src.core.settings import settings
        return (getattr(settings, "VANDA_API_KEY", "") or "").strip()
    except Exception:
        return ""


def _normalize_vanda_date(raw: Any) -> str:
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
        return s[:10]
    return s


def _map_vanda_category(item: Dict[str, Any], title: str) -> str:
    """Maps Vanda CMS tags/content_type/asset_type to harvester_rules.yaml categories."""
    parts: List[str] = [title or ""]
    for key in ("asset_type", "content_type", "content_group"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val)
    for key in ("tags", "category", "sectors"):
        val = item.get(key)
        if isinstance(val, list):
            parts.extend(str(v) for v in val if v)
        elif isinstance(val, str) and val.strip():
            parts.append(val)
    joined = " ".join(parts).lower()

    if any(k in joined for k in ("crypto", "bitcoin", "btc", "eth", "digital asset")):
        return "Crypto & Digital Assets"
    if any(k in joined for k in ("retail", "vandatrack", "retail flow")):
        return "Retail Flows"
    if any(k in joined for k in ("commodit", "oil", "wti", "brent", "gold", "silver", "copper", "metal")):
        return "Commodities Strategy"
    if any(k in joined for k in ("volatility", "vix", "skew", "gamma", "options", "vol ")):
        return "Volatility & Derivatives"
    if any(k in joined for k in ("positioning", "sentiment", "cta", "crowding", "deleveraging")):
        return "Positioning & Sentiment"
    if any(k in joined for k in ("quant", "systematic", "factor", "model")):
        return "Quantitative Strategy"
    if any(k in joined for k in ("fx", "dollar", "usd", "yen", "usdjpy", "eurusd", "usdkrw", "cnh", "carry")):
        return "FX Strategy"
    if any(k in joined for k in ("rates", "bond", "treasury", "yield", "sofr", "curve")):
        return "Rates Strategy"
    if any(k in joined for k in ("flows & facts", "capital flow", "flowpro", "inflation", "gdp", "macro", "economy", "fomc", "ecb", "boj", "tariff")):
        return "Global Economics"
    if any(k in joined for k in ("equit", "stock", "spx", "nasdaq", "kospi", "cio risk", "semiconductor", "earnings")):
        return "Equity Strategy"
    if any(k in joined for k in ("emerging", "china", "korea", "india", "asia", "em ")):
        return "Emerging Markets"
    return "Cross-Asset Strategy"


def _extract_vanda_authors(item: Dict[str, Any]) -> List[str]:
    authors: List[str] = []
    raw_list = item.get("authors")
    if isinstance(raw_list, list):
        for a in raw_list:
            if isinstance(a, dict) and a.get("name"):
                name = str(a["name"]).strip()
                if name and name not in authors:
                    authors.append(name)
            elif isinstance(a, str) and a.strip() and a.strip() not in authors:
                authors.append(a.strip())
    if not authors:
        for key in ("post_author", "author"):
            raw = str(item.get(key) or "").strip()
            if raw and raw.lower() not in ("cms-api", "system", "admin", "vanda"):
                if "." in raw and " " not in raw:
                    raw = " ".join(part.capitalize() for part in raw.split(".") if part)
                authors.append(raw)
                break
    return authors[:8]


class _CompactHTMLToMarkdown(HTMLParser):
    """Lightweight stdlib HTML -> clean Markdown converter preserving tables, headings, lists & chart captions."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: List[str] = []
        self._in_table_depth = 0
        self._current_table_rows: List[List[str]] = []
        self._current_row: Optional[List[str]] = None
        self._current_cell: Optional[List[str]] = None
        self._chart_refs: List[str] = []
        self._seen_charts: set[str] = set()

    def handle_starttag(self, tag: str, attrs: List[tuple]) -> None:
        t = tag.lower()
        if t in ("style", "script", "head", "noscript", "svg", "title"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t == "img":
            src = attr_map.get("src", "").strip()
            alt = re.sub(r"\s+", " ", attr_map.get("alt", "")).strip()
            # Keep meaningful chart exhibits; skip tracking pixels & tiny brand logos
            low_src = src.lower()
            if src and not any(skip in low_src for skip in ("pixel", "track", "spacer", "logo", "icon", "avatar", "twitter", "linkedin")):
                label = alt or Path(src.split("?")[0]).stem.replace("-", " ").replace("_", " ")[:80]
                if label and src not in self._seen_charts:
                    self._seen_charts.add(src)
                    self._chart_refs.append(f"- Chart: {label} ({src})")
            return

        if t == "table":
            # Only treat leaf data tables as Markdown tables (email templates nest layout tables)
            self._in_table_depth += 1
            if self._in_table_depth == 1:
                self._current_table_rows = []
            return
        if t == "tr" and self._in_table_depth >= 1:
            self._current_row = []
            return
        if t in ("td", "th") and self._current_row is not None:
            self._current_cell = []
            return

        if self._current_cell is not None:
            if t == "br":
                self._current_cell.append(" ")
            return

        if t in ("h1", "h2", "h3", "h4"):
            lvl = {"h1": "##", "h2": "##", "h3": "###", "h4": "###"}[t]
            self._chunks.append(f"\n\n{lvl} ")
        elif t in ("p", "div", "section", "article"):
            self._chunks.append("\n\n")
        elif t == "br":
            self._chunks.append("\n")
        elif t == "li":
            self._chunks.append("\n- ")
        elif t in ("strong", "b"):
            self._chunks.append("**")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("style", "script", "head", "noscript", "svg", "title"):
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth > 0:
            return

        if t in ("td", "th") and self._current_cell is not None and self._current_row is not None:
            cell_txt = re.sub(r"\s+", " ", "".join(self._current_cell)).strip()
            cell_txt = cell_txt.replace("|", "/")
            self._current_row.append(cell_txt)
            self._current_cell = None
            return
        if t == "tr" and self._current_row is not None:
            non_empty = [c for c in self._current_row if c]
            if non_empty:
                self._current_table_rows.append(self._current_row)
            self._current_row = None
            return
        if t == "table" and self._in_table_depth > 0:
            self._in_table_depth -= 1
            if self._in_table_depth == 0 and self._current_table_rows:
                # Distinguish compact data tables (>=2 columns, short cells) from 1-col email layout wrappers
                max_cols = max(len(r) for r in self._current_table_rows)
                avg_cell_len = sum(len(c) for r in self._current_table_rows for c in r) / max(
                    1, sum(len(r) for r in self._current_table_rows)
                )
                if 2 <= max_cols <= 12 and avg_cell_len <= 120:
                    md_rows = ["\n"]
                    for r_idx, row in enumerate(self._current_table_rows):
                        padded = row + [""] * (max_cols - len(row))
                        md_rows.append("| " + " | ".join(padded[:max_cols]) + " |")
                        if r_idx == 0:
                            md_rows.append("|" + "|".join(["---"] * max_cols) + "|")
                    self._chunks.append("\n".join(md_rows) + "\n")
                else:
                    # Layout wrapper table -> emit as clean paragraphs
                    for row in self._current_table_rows:
                        for cell in row:
                            if cell:
                                self._chunks.append(f"\n\n{cell}")
                self._current_table_rows = []
            return

        if self._current_cell is not None:
            return

        if t in ("strong", "b"):
            self._chunks.append("**")
        elif t in ("h1", "h2", "h3", "h4", "p"):
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._current_cell is not None:
            self._current_cell.append(data)
        else:
            self._chunks.append(data)

    def get_markdown(self) -> str:
        raw = unescape("".join(self._chunks))
        raw = re.sub(r"\*\*\s*\*\*", "", raw)
        lines: List[str] = []
        for ln in raw.splitlines():
            clean = re.sub(r"[ \t]{2,}", " ", ln).strip()
            if not clean:
                if lines and lines[-1] != "":
                    lines.append("")
                continue
            low = clean.lower()
            if any(bp in low for bp in _BOILERPLATE_LINES) and len(clean) < 140:
                continue
            lines.append(clean)
        body = "\n".join(lines).strip()
        if self._chart_refs:
            body += "\n\n## Embedded Charts & Exhibits\n" + "\n".join(self._chart_refs[:20])
        return body


def html_to_compact_markdown(html: str) -> str:
    """Converts Vanda CMS HTML (including Outlook/email templates) into token-efficient Markdown."""
    if not html or not html.strip():
        return ""
    # Strip MSO/VML conditional comments before parsing
    cleaned = re.sub(r"<!--\[if[^\]]*\]>.*?<!\[endif\]-->", "", html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<!--.*?-->", "", cleaned, flags=re.DOTALL)
    parser = _CompactHTMLToMarkdown()
    parser.feed(cleaned)
    parser.close()
    return parser.get_markdown()


class VandaResearchHarvester(ConfigurableWebHarvester):
    """Two-lane harvester & adapter for Vanda Research (Launchpad)."""

    portal_id = "vanda"
    portal_name = "Vanda Research"
    login_url = "https://www.vanda-analytics.com/launchpad"
    research_url = "https://www.vanda-analytics.com/launchpad"
    default_category = "Positioning & Sentiment"
    embedded_state_js = (
        "() => (window.__VANDA_RESEARCH__ || window.__REPORTS_DATA__ "
        "|| window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
    )
    blocked_url_tokens = (
        "/login",
        "/signin",
        "/sign-in",
        "/sso",
        "/oauth",
        "/auth/",
        "/saml",
        "/register",
        "/signup",
        "/sign-up",
        "login.vanda-analytics.com",
    )
    live_link_substrings = (
        ".pdf",
        "/pdf",
        "/vandainsights/",
        "/briefings",
        "/research/",
        "/report/",
    )
    report_url_regex = re.compile(
        r"(?:/(?:cms/pages|research|reports?|publications?|documents?|briefings)/)([a-zA-Z0-9_-]{2,})",
        re.IGNORECASE,
    )

    def format_download_path(self, report: DiscoveredReport) -> Path:
        """Uses `.md` for Vanda's direct HTML->Markdown adapter and `.pdf` only for explicit PDF URLs."""
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", report.report_id)[:40]
        safe_title = re.sub(r"[^a-zA-Z0-9]+", "_", report.title).strip("_")[:60] or "report"
        url_low = (report.download_url_or_selector or "").lower()
        ext = ".pdf" if url_low.endswith(".pdf") else ".md"
        return self.output_dir / f"{self.portal_id}_{safe_id}_{safe_title}{ext}"

    def _fetch_vanda_v1_api_json(self, url: str) -> Optional[Any]:
        """Calls Vanda's official Intelligence API v1 using `x-api-key` when `VANDA_API_KEY` is configured."""
        api_key = _get_vanda_api_key()
        if not api_key:
            return None
        try:
            import requests
            try:
                import certifi
                verify_ca: Any = certifi.where()
            except Exception:
                verify_ca = True
            resp = requests.get(
                url,
                headers={"x-api-key": api_key, "Accept": "application/json"},
                timeout=20,
                verify=verify_ca,
            )
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in (401, 403):
                logger.debug(
                    "[%s] Vanda API key lacks entitlement for %s (HTTP %s); falling back to Launchpad session.",
                    self.portal_id,
                    url.split("?")[0],
                    resp.status_code,
                )
        except Exception as exc:
            logger.debug("[%s] Vanda v1 API call skipped (%s)", self.portal_id, type(exc).__name__)
        return None

    def _fetch_vanda_api_json(self, page: Any, url: str) -> Optional[Any]:
        """Fetches a Vanda API JSON endpoint in-browser using a fresh `/auth/access-token` Bearer token."""
        if is_mock_page(page) or not hasattr(page, "evaluate"):
            return None
        try:
            res = page.evaluate(
                """async ([tokenPath, apiUrl]) => {
                    try {
                        const tr = await fetch(tokenPath, {credentials: 'include'});
                        if (!tr.ok) return {ok: false, status: tr.status};
                        const tj = await tr.json();
                        const tok = (tj && (tj.token || tj.accessToken || tj.access_token)) || '';
                        if (!tok) return {ok: false, status: 401};
                        const r = await fetch(apiUrl, {
                            credentials: 'omit',
                            headers: {
                                'Authorization': 'Bearer ' + tok,
                                'Accept': 'application/json',
                                'x-client-type': 'web',
                            },
                        });
                        if (!r.ok) return {ok: false, status: r.status};
                        return {ok: true, data: await r.json()};
                    } catch (e) {
                        return {ok: false, error: String(e)};
                    }
                }""",
                [_VANDA_TOKEN_PATH, url],
            )
        except Exception as exc:
            logger.debug("[%s] Vanda API fetch failed for %s: %s", self.portal_id, url, exc)
            return None

        if isinstance(res, dict) and res.get("ok"):
            return res.get("data")
        return None

    def _parse_feed_items(
        self,
        kind: str,
        payload: Any,
        seen_ids: set[str],
    ) -> List[DiscoveredReport]:
        items = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            return []

        reports: List[DiscoveredReport] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            raw_id = it.get("id")
            if raw_id is None:
                continue
            title = re.sub(r"\s+", " ", str(it.get("title") or "")).strip()
            if not title:
                continue

            if kind == "page":
                rid = f"page_{raw_id}"
                pub_date = _normalize_vanda_date(it.get("published_at") or it.get("data_date") or it.get("updated_at"))
                dl_url = _VANDA_CMS_PAGE_URL_TMPL.format(page_id=raw_id)
                extra: Dict[str, Any] = {
                    "vanda_kind": "page",
                    "creation_type": str(it.get("creation_type") or ""),
                    "content_type": str(it.get("content_type") or ""),
                    "slug": str(it.get("slug") or ""),
                }
            elif kind == "v1_pub":
                rid = f"pub_{raw_id}"
                pub_date = _normalize_vanda_date(
                    it.get("published_at") or it.get("publication_date") or it.get("post_date") or it.get("updated_at")
                )
                dl_url = _VANDA_INTEL_V1_DETAIL_TMPL.format(pub_id=raw_id)
                extra = {
                    "vanda_kind": "v1_pub",
                    "content_type": str(it.get("series") or it.get("content_type") or ""),
                    "html_body": str(it.get("content_html") or it.get("body_html") or it.get("html") or ""),
                    "markdown_body": str(it.get("content_markdown") or it.get("markdown") or it.get("body") or ""),
                }
            else:
                rid = f"{kind}_{raw_id}"
                pub_date = _normalize_vanda_date(it.get("post_date") or it.get("published_at"))
                dl_url = f"vanda-inline://{kind}/{raw_id}"
                extra = {
                    "vanda_kind": kind,
                    "source_url": str(it.get("url") or ""),
                    "html_body": str(it.get("post_content") or ""),
                    "summary": str(it.get("summary") or ""),
                }

            if rid in seen_ids:
                continue
            seen_ids.add(rid)

            reports.append(
                DiscoveredReport(
                    portal=self.portal_id,
                    report_id=rid,
                    title=title,
                    authors=_extract_vanda_authors(it),
                    publication_date=pub_date,
                    category=_map_vanda_category(it, title),
                    download_url_or_selector=dl_url,
                    extra_metadata=extra,
                )
            )
        return reports

    def _sync_structured_snapshot_report(self, page: Any) -> Optional[DiscoveredReport]:
        """
        Lane 1 hook: syncs Vanda's live cross-asset positioning & chart library into DuckDB/Parquet
        and returns a compact daily Positioning Snapshot DiscoveredReport (~400 tokens) for RAG.
        """
        if is_mock_page(page) or not hasattr(page, "evaluate"):
            return None
        try:
            from src.data.access.providers.vanda import VandaStructuredAdapter
            adapter = VandaStructuredAdapter()
            res = adapter.sync_from_page(page)
            snapshot_md = str(res.get("snapshot_markdown") or "").strip()
            as_of = str(res.get("as_of_date") or "").strip()
            if snapshot_md and as_of:
                logger.info(
                    "[%s] Lane 1 structured sync saved %s positioning rows & %s charts (as_of=%s).",
                    self.portal_id,
                    res.get("positioning_rows", 0),
                    res.get("chart_rows", 0),
                    as_of,
                )
                return DiscoveredReport(
                    portal=self.portal_id,
                    report_id=f"positioning_snapshot_{as_of}",
                    title=f"Vanda Cross-Asset Positioning Snapshot ({as_of})",
                    authors=["Vanda Research"],
                    publication_date=as_of,
                    category="Positioning & Sentiment",
                    download_url_or_selector=f"vanda-snapshot://{as_of}",
                    extra_metadata={
                        "vanda_kind": "positioning_snapshot",
                        "markdown_body": snapshot_md,
                        "positioning_rows": res.get("positioning_rows", 0),
                        "chart_rows": res.get("chart_rows", 0),
                    },
                    from_subscription=True,
                )
        except Exception as exc:
            logger.debug("[%s] Lane 1 structured snapshot skipped: %s", self.portal_id, exc)
        return None

    def discover_reports(self, page: Any, limit: int = 25) -> List[DiscoveredReport]:
        """Discovers Vanda publications (Lane 2) + refreshes live structured positioning snapshot (Lane 1)."""
        if not is_mock_page(page) and limit > 0:
            snapshot_rep = self._sync_structured_snapshot_report(page)

            # 1. Try official Vanda Intelligence API v1 via x-api-key if configured & entitled
            v1_payload = self._fetch_vanda_v1_api_json(_VANDA_INTEL_V1_LIST_TMPL.format(limit=min(int(limit), 50)))
            if v1_payload is not None:
                v1_items = (
                    v1_payload.get("data")
                    or v1_payload.get("results")
                    or v1_payload.get("publications")
                    or (v1_payload if isinstance(v1_payload, list) else [])
                )
                v1_reports = self._parse_feed_items("v1_pub", v1_items, set())
                if v1_reports:
                    v1_reports.sort(key=lambda r: r.publication_date or "", reverse=True)
                    if snapshot_rep is not None:
                        v1_reports.insert(0, snapshot_rep)
                    return v1_reports[:limit]

            # 2. Fall back to authenticated Launchpad browser CMS feeds
            if hasattr(page, "evaluate"):
                per_feed = max(10, min(int(limit), 30))
                seen_ids: set[str] = set()
                collected: List[DiscoveredReport] = []
                for kind, url_tmpl in _VANDA_DISCOVERY_FEEDS:
                    payload = self._fetch_vanda_api_json(page, url_tmpl.format(limit=per_feed))
                    if payload is not None:
                        collected.extend(self._parse_feed_items(kind, payload, seen_ids))
                if collected:
                    collected.sort(key=lambda r: r.publication_date or "", reverse=True)
                    if snapshot_rep is not None:
                        collected.insert(0, snapshot_rep)
                    return collected[:limit]
                if snapshot_rep is not None:
                    return [snapshot_rep]
        return super().discover_reports(page, limit=limit)

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Searches across a wider 60-item window of Vanda CMS pages & intelligence feeds."""
        if is_mock_page(page) or not hasattr(page, "evaluate") or limit <= 0:
            return []
        q_terms = [str(q or "").strip().lower() for q in (queries or []) if str(q or "").strip()]
        if not q_terms:
            return []

        seen_ids: set[str] = set()
        pool: List[DiscoveredReport] = []
        for kind, url_tmpl in _VANDA_DISCOVERY_FEEDS[:3]:
            payload = self._fetch_vanda_api_json(page, url_tmpl.format(limit=60))
            if payload is not None:
                pool.extend(self._parse_feed_items(kind, payload, seen_ids))

        matched: List[DiscoveredReport] = []
        for rep in sorted(pool, key=lambda r: r.publication_date or "", reverse=True):
            hay = f"{rep.title} {' '.join(rep.authors)} {rep.category}".lower()
            if any(term in hay for term in q_terms):
                matched.append(rep)
                if len(matched) >= limit:
                    break
        return matched

    @staticmethod
    def _compose_markdown_document(
        report: DiscoveredReport,
        body_markdown: str,
        content_label: str = "Vanda Research",
    ) -> str:
        header = [
            f"# {report.title}",
            f"**Publisher:** {content_label} | **Date:** {report.publication_date or 'Unknown'} | **Category:** {report.category or 'Macro'}",
        ]
        if report.authors:
            header.append(f"**Authors:** {', '.join(report.authors)}")
        header.append("")
        header.append("---")
        header.append("")
        return "\n".join(header) + body_markdown.strip() + "\n"

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """
        Directly converts Vanda CMS `content_html` / inline intelligence / positioning snapshots
        into clean, token-efficient `.md` files (no HTML->PDF->PyMuPDF round-trip).
        """
        target_path = self.format_download_path(report)
        if target_path.exists():
            return target_path
        self.output_dir.mkdir(parents=True, exist_ok=True)

        target = (report.download_url_or_selector or "").strip()
        if not is_mock_page(page):
            extra = report.extra_metadata or {}
            content_label = "Vanda Research"

            # 1. Pre-built Markdown (Lane 1 daily positioning snapshot or v1 Markdown field)
            if target.startswith("vanda-snapshot://") or extra.get("markdown_body"):
                md_body = str(extra.get("markdown_body") or "").strip()
                if md_body:
                    if not md_body.lstrip().startswith("#"):
                        md_body = self._compose_markdown_document(report, md_body, content_label)
                    target_path.write_text(md_body, encoding="utf-8")
                    return target_path

            body_html = ""
            body_md = ""
            if target.startswith(_VANDA_API_BASE) and "/cms/intelligence/v1/publications/" in target:
                detail = self._fetch_vanda_v1_api_json(target) or self._fetch_vanda_api_json(page, target)
                if isinstance(detail, dict):
                    inner = detail.get("data") if isinstance(detail.get("data"), dict) else detail
                    body_md = str(inner.get("content_markdown") or inner.get("markdown") or "").strip()
                    body_html = str(inner.get("content_html") or inner.get("body_html") or inner.get("html") or inner.get("summary") or "").strip()
            elif target.startswith(_VANDA_API_BASE) and "/cms/pages/" in target:
                detail = self._fetch_vanda_api_json(page, target)
                if isinstance(detail, dict):
                    body_html = str(
                        detail.get("content_html")
                        or detail.get("summary")
                        or detail.get("text_summary")
                        or ""
                    ).strip()
                    ctype = str(detail.get("content_type") or extra.get("content_type") or "").strip()
                    if ctype:
                        content_label = f"Vanda Research — {ctype}"
            elif target.startswith("vanda-inline://") or extra.get("html_body"):
                body_html = str(extra.get("html_body") or extra.get("summary") or "").strip()
                if extra.get("vanda_kind") == "exante":
                    content_label = "Vanda Research — Exante Data Intelligence"
                else:
                    content_label = "Vanda Research — Intelligence"
            elif target.lower().endswith(".pdf") and target.startswith(("http://", "https://")):
                if self._fetch_pdf_in_browser(page, target, target_path):
                    return target_path

            final_md = body_md or (html_to_compact_markdown(body_html) if body_html else "")
            if final_md.strip():
                doc_text = self._compose_markdown_document(report, final_md, content_label)
                target_path.write_text(doc_text, encoding="utf-8")
                return target_path

        return super().download_report(page, report)

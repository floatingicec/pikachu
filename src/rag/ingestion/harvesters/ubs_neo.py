"""
UBS Neo Research Harvester.
Targets UBS institutional research portal (https://neo.ubs.com/).
Uses UBS Neo's authenticated `/api/search/v2/global-content` REST API for discovery
and watchlist search, `/api/content-feed/v1/users/{userId}/follows` for subscribed
authors, `/api/people/v1/profiles` for analyst name resolution, and
`/api/super-grid-provider-research/v1/document/{wireId}.pdf` for direct PDF capture.
"""
from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import quote_plus

from src.rag.ingestion.harvesters.base import DiscoveredReport
from src.rag.ingestion.harvesters.web_portal import ConfigurableWebHarvester, is_mock_page

logger = logging.getLogger(__name__)

_UBS_GLOBAL_CONTENT_PATH = "/api/search/v2/global-content"
_UBS_PROFILES_PATH = "/api/people/v1/profiles"
_UBS_CMS_PREFIX = "/api/cms/v1/"
_UBS_DOCUMENT_PDF_TMPL = "https://neo.ubs.com/api/super-grid-provider-research/v1/document/{wire_id}.pdf"
_UBS_CLIENT_COMPONENT_ID = "FedPCC_pcc-client-content-feed"


def _extract_ubs_wire_id(publication_id: str) -> str:
    """Extracts wireId from a UBS publicationId like 'researchMetadata-ued57726' or 'cms-publications/.../uuid'."""
    pid = (publication_id or "").strip()
    if not pid:
        return ""
    if pid.lower().startswith("researchmetadata-"):
        return pid.split("-", 1)[1].strip()
    if pid.lower().startswith("cms-"):
        tail = pid.rsplit("/", 1)[-1].strip()
        return tail[:24] if tail else pid
    return pid


def _map_ubs_category(product_names: Sequence[str], title: str, fallback_fn) -> str:
    """Maps UBS Neo productName/title to harvester_rules.yaml categories."""
    joined = " ".join([*(str(p) for p in (product_names or [])), title or ""]).lower()
    if any(k in joined for k in ("volatility", "derivative", "option", "gamma", "skew")):
        return "Volatility & Derivatives"
    if any(k in joined for k in ("commodit", "oil", "wti", "brent", "energy", "gold", "silver", "copper", "metal", "agricult")):
        return "Commodities Strategy"
    if any(k in joined for k in ("fx ", "foreign exchange", "currency", "currencies", "usdcnh", "eurusd", "usdjpy", "usdkrw", "usdsgd", "ndf", "bfix", "carry")):
        return "FX Strategy"
    if any(k in joined for k in ("rates", "fixed income", "treasury", "bond", "yield", "stir", "swap", "fomc", "ecb", "boj", "sora", "ktb", "igb", "xccy")):
        return "Rates Strategy"
    if any(k in joined for k in ("credit", "high yield", "ig ", "spread", "private credit")):
        return "Credit Strategy"
    if any(k in joined for k in ("emerging market", "em ", "china", "asia", "latam", "ceemea", "india", "korea", "singapore", "mas", "rbi", "bok")):
        return "Emerging Markets"
    if any(k in joined for k in ("positioning", "flow", "cta", "cftc", "cot")):
        return "Positioning & Flows"
    if any(k in joined for k in ("quant", "systematic", "factor", "momentum")):
        return "Quantitative Strategy"
    if any(k in joined for k in ("cross-asset", "cross asset", "multi-asset", "multi asset", "macro")):
        return "Cross-Asset Strategy"
    if any(k in joined for k in ("stock", "equity", "equities", "company model", "earnings", "eps", "semiconductor")):
        return "Equity Strategy"
    if any(k in joined for k in ("economics", "economy", "cpi", "gdp", "inflation", "payroll", "nfp", "pmi")):
        return "Global Economics"
    return fallback_fn(title)


class UBSNeoHarvester(ConfigurableWebHarvester):
    """Concrete harvester for UBS Neo institutional research publications."""

    portal_id = "ubs"
    portal_name = "UBS Neo"
    login_url = "https://neo.ubs.com/"
    research_url = "https://neo.ubs.com/feed/discover/suggested"
    default_category = "Global Economics"
    embedded_state_js = (
        "() => (window.__UBS_RESEARCH__ || window.__NEO_RESEARCH__ "
        "|| window.__REPORTS_DATA__ || window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
    )
    blocked_url_tokens = (
        "/welcome/login",
        "/login",
        "/signin",
        "/sign-in",
        "/sso",
        "/oauth",
        "/auth/",
        "/saml",
        "/adfs",
        "/register",
        "/registration",
        "/enroll",
        "auth.ubs.com",
        "login.ubs.com",
        "sso.ubs.com",
        "idp-global.nexa.ubs.com",
    )
    live_link_substrings = (
        ".pdf",
        "/pdf",
        "/article-reader/research/",
        "/super-grid-provider-research/",
        "/research/",
    )
    report_url_regex = re.compile(
        r"(?:/article-reader/research/|/super-grid-provider-research/v1/document/|/(?:documents?|publications?|reports?)/)([a-zA-Z0-9_-]{4,})",
        re.IGNORECASE,
    )

    def _infer_category(self, title: str) -> str:
        cat = super()._infer_category(title)
        if cat == "G10 FX Strategy":
            return "FX Strategy"
        if cat == "Global Rates Strategy":
            return "Rates Strategy"
        return cat

    def _resolve_gpn_names(self, page: Any, gpns: Sequence[str]) -> Dict[str, str]:
        """Batch-resolves UBS analyst GPN IDs to full names via `/api/people/v1/profiles`."""
        clean_gpns = sorted({str(g).strip() for g in gpns if str(g).strip()})[:40]
        if not clean_gpns or is_mock_page(page) or not hasattr(page, "evaluate"):
            return {}
        try:
            payload = page.evaluate(
                """async ([apiUrl, gpnList]) => {
                    try {
                        const r = await fetch(apiUrl, {
                            method: 'POST',
                            credentials: 'include',
                            headers: {'Content-Type': 'application/json', 'Accept': 'application/json'},
                            body: JSON.stringify({fields: ['firstName', 'lastName', 'gpn'], gpns: gpnList}),
                        });
                        if (!r.ok) return null;
                        return await r.json();
                    } catch (e) {
                        return null;
                    }
                }""",
                [_UBS_PROFILES_PATH, clean_gpns],
            )
        except Exception:
            return {}

        mapping: Dict[str, str] = {}
        entries = (
            payload
            if isinstance(payload, list)
            else (
                payload.get("profiles")
                or (payload.get("_embedded") or {}).get("profiles")
                or payload.get("items")
                or []
            )
            if isinstance(payload, dict)
            else []
        )
        if isinstance(entries, list):
            for prof in entries:
                if not isinstance(prof, dict):
                    continue
                gpn = str(prof.get("gpn") or "").strip()
                first = str(prof.get("firstName") or "").strip()
                last = str(prof.get("lastName") or "").strip()
                full = f"{first} {last}".strip()
                if gpn and full:
                    mapping[gpn] = full
        return mapping

    def _query_ubs_global_content(
        self,
        page: Any,
        query: str = "*",
        limit: int = 25,
        post_body: Optional[Dict[str, Any]] = None,
        from_subscription: bool = False,
        author_name_map: Optional[Dict[str, str]] = None,
    ) -> List[DiscoveredReport]:
        """Queries UBS Neo `/api/search/v2/global-content` inside the authenticated browser."""
        if is_mock_page(page) or not hasattr(page, "evaluate") or limit <= 0:
            return []
        q = (query or "*").strip() or "*"
        items: List[Any] = []
        page_sz = 40
        max_pages = max(1, min((int(limit) + page_sz - 1) // page_sz, 3))
        for page_idx in range(max_pages):
            offset = page_idx * page_sz
            req_lim = max(1, min(int(limit) - len(items), page_sz)) if page_idx == 0 and limit < page_sz else page_sz
            api_url = (
                f"{_UBS_GLOBAL_CONTENT_PATH}?q={quote_plus(q)}"
                f"&cmsOffset={offset}&researchOffset={offset}&wmrOffset={offset}&limit={req_lim}"
            )
            try:
                payload = page.evaluate(
                    """async ([url, cid, bodyObj]) => {
                        try {
                            const opts = {
                                method: bodyObj ? 'POST' : 'GET',
                                credentials: 'include',
                                headers: {
                                    'x-client-component-id': cid,
                                    'x-original-client-component-id': cid,
                                    'Accept': 'application/json',
                                },
                            };
                            if (bodyObj) {
                                opts.headers['Content-Type'] = 'application/json';
                                opts.body = JSON.stringify(bodyObj);
                            }
                            const resp = await fetch(url, opts);
                            if (!resp.ok) return {ok: false, status: resp.status};
                            return {ok: true, data: await resp.json()};
                        } catch (e) {
                            return {ok: false, error: String(e)};
                        }
                    }""",
                    [api_url, _UBS_CLIENT_COMPONENT_ID, post_body],
                )
            except Exception as exc:
                logger.debug("[%s] UBS global-content fetch failed (page %d): %s", self.portal_id, page_idx, exc)
                break

            if not isinstance(payload, dict) or not payload.get("ok"):
                break

            data = payload.get("data") or {}
            cats = data.get("categories") if isinstance(data, dict) else {}
            batch = cats.get("global-content") if isinstance(cats, dict) else None
            if not isinstance(batch, list) or not batch:
                break
            items.extend(batch)
            if len(batch) < req_lim or len(items) >= int(limit) * 2:
                break

        if not items:
            return []

        # Collect GPNs for optional batch name resolution
        all_gpns: List[str] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            for field_name in ("primaryGpn", "gpn"):
                vals = it.get(field_name)
                if isinstance(vals, list):
                    all_gpns.extend(str(v).strip() for v in vals if str(v).strip())
                elif isinstance(vals, str) and vals.strip():
                    all_gpns.append(vals.strip())

        resolved_names = dict(author_name_map or {})
        unresolved = [g for g in all_gpns if g not in resolved_names]
        if unresolved:
            resolved_names.update(self._resolve_gpn_names(page, unresolved))

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()
        for it in items:
            if not isinstance(it, dict) or len(reports) >= limit:
                continue
            pub_type = str(it.get("publicationType") or "").strip().upper()
            if pub_type and pub_type not in ("RESEARCH", "CMS"):
                continue
            pub_id = str(it.get("publicationId") or "").strip()
            wire_id = _extract_ubs_wire_id(pub_id)
            if not wire_id or wire_id in seen_ids:
                continue

            raw_title = it.get("title")
            if isinstance(raw_title, list):
                title = " ".join(str(t).strip() for t in raw_title if str(t).strip())
            else:
                title = str(raw_title or "").strip()
            title = re.sub(r"\s+", " ", title).strip()
            if not title:
                continue

            seen_ids.add(wire_id)
            raw_date = str(it.get("publicationDate") or it.get("pubDate") or it.get("date") or "").strip()
            pub_date = raw_date[:10] if len(raw_date) >= 10 and raw_date[4:5] == "-" else raw_date

            raw_gpns = it.get("gpn") or it.get("primaryGpn") or it.get("author") or []
            if isinstance(raw_gpns, str):
                raw_gpns = [raw_gpns]
            authors: List[str] = []
            for g in raw_gpns:
                g_str = re.sub(r"^PSI", "", str(g).strip(), flags=re.IGNORECASE)
                name = resolved_names.get(g_str)
                if name and name not in authors:
                    authors.append(name)

            prod_names = it.get("productName") or it.get("ontologyTags") or []
            if isinstance(prod_names, str):
                prod_names = [prod_names]
            category = _map_ubs_category(prod_names, title, self._infer_category)
            if pub_type == "CMS" or pub_id.lower().startswith("cms-"):
                cms_path = re.sub(r"^cms-", "", pub_id, flags=re.IGNORECASE).lstrip("/")
                dl_url = f"https://neo.ubs.com{_UBS_CMS_PREFIX}{cms_path}"
                extra_meta = {"ubs_type": "CMS", "publication_id": pub_id}
            else:
                dl_url = _UBS_DOCUMENT_PDF_TMPL.format(wire_id=quote_plus(wire_id))
                extra_meta = {"ubs_type": "RESEARCH", "publication_id": pub_id}

            reports.append(
                DiscoveredReport(
                    portal=self.portal_id,
                    report_id=wire_id,
                    title=title,
                    authors=authors[:8],
                    publication_date=pub_date,
                    category=category,
                    download_url_or_selector=dl_url,
                    extra_metadata=extra_meta,
                    from_subscription=from_subscription,
                )
            )
        return reports

    def discover_reports(self, page: Any, limit: int = 25) -> List[DiscoveredReport]:
        """Discovers latest UBS Neo research via `/api/search/v2/global-content`, with recipe/DOM fallback."""
        api_reports = self._query_ubs_global_content(page, query="*", limit=limit)
        if api_reports:
            return api_reports
        return super().discover_reports(page, limit=limit)

    def discover_subscription_reports(
        self,
        page: Any,
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Reads UBS Neo followed authors (`/api/content-feed/v1/users/{userId}/follows`) and fetches their reports."""
        if is_mock_page(page) or not hasattr(page, "evaluate") or limit <= 0:
            return []
        try:
            follows = page.evaluate(
                """async () => {
                    try {
                        let uid = null;
                        for (const k of Object.keys(localStorage || {})) {
                            const m = k.match(/(PCC\\d+)/);
                            if (m) { uid = m[1]; break; }
                        }
                        if (!uid) return [];
                        const r = await fetch('/api/content-feed/v1/users/' + encodeURIComponent(uid) + '/follows', {credentials: 'include'});
                        if (!r.ok) return [];
                        const d = await r.json();
                        return Array.isArray(d) ? d : [];
                    } catch (e) {
                        return [];
                    }
                }"""
            )
        except Exception as exc:
            logger.debug("[%s] UBS follows fetch failed: %s", self.portal_id, exc)
            return []

        if not isinstance(follows, list) or not follows:
            return []

        author_gpns: List[str] = []
        name_map: Dict[str, str] = {}
        for f in follows:
            if not isinstance(f, dict):
                continue
            guid = str(f.get("authorGuid") or "").strip()
            gpn = re.sub(r"^PSI", "", guid, flags=re.IGNORECASE).strip()
            name = str(f.get("authorName") or "").strip()
            if gpn and gpn not in author_gpns:
                author_gpns.append(gpn)
            if gpn and name:
                name_map[gpn] = name

        if not author_gpns:
            return []

        return self._query_ubs_global_content(
            page,
            query="*",
            limit=limit,
            post_body={"author": author_gpns},
            from_subscription=True,
            author_name_map=name_map,
        )

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Searches UBS Neo `/api/search/v2/global-content?q=...` for watchlist terms."""
        if is_mock_page(page) or limit <= 0:
            return []
        q_list = [queries] if isinstance(queries, str) else list(queries or [])
        found: List[DiscoveredReport] = []
        seen: set[str] = set()
        for q in q_list:
            q_clean = str(q or "").strip()
            if not q_clean or len(found) >= limit:
                continue
            for rep in self._query_ubs_global_content(page, query=q_clean, limit=limit - len(found)):
                if rep.report_id not in seen:
                    seen.add(rep.report_id)
                    found.append(rep)
        if found:
            return found[:limit]
        return super().search_reports(page, q_list, limit=limit)

    def _download_cms_as_pdf(self, page: Any, cms_url: str, report: DiscoveredReport, target_path: Path) -> bool:
        """Fetches a UBS Neo CMS commentary article JSON and renders it into a clean searchable PDF."""
        if not hasattr(page, "evaluate"):
            return False
        try:
            cms_data = page.evaluate(
                """async (u) => {
                    try {
                        const r = await fetch(u, {credentials: 'include'});
                        if (!r.ok) return null;
                        return await r.json();
                    } catch (e) {
                        return null;
                    }
                }""",
                cms_url,
            )
        except Exception as exc:
            logger.debug("[%s] UBS CMS fetch failed for %s: %s", self.portal_id, cms_url, exc)
            return False

        if not isinstance(cms_data, dict):
            return False

        # Check if CMS article carries a direct PDF attachment URL first
        for att_key in ("pdfUrl", "attachmentUrl", "documentUrl"):
            att = cms_data.get(att_key)
            if isinstance(att, str) and att.strip():
                att_url = att if att.startswith("http") else f"https://neo.ubs.com/{att.lstrip('/')}"
                if self._fetch_pdf_in_browser(page, att_url, target_path):
                    return True

        body_html = str(cms_data.get("body") or cms_data.get("summaryText") or "").strip()
        if not body_html:
            return False

        title = str(cms_data.get("title") or report.title or "UBS Neo Commentary")
        authors_str = ", ".join(report.authors) if report.authors else "UBS Neo"
        pub_date = report.publication_date or str(cms_data.get("createDate") or "")[:10]
        full_html = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<style>body{font-family:Arial,Helvetica,sans-serif;font-size:11pt;line-height:1.45;"
            "color:#111;margin:28px;} h1{font-size:16pt;margin-bottom:4px;} "
            ".meta{color:#555;font-size:9.5pt;margin-bottom:16px;border-bottom:1px solid #ccc;padding-bottom:8px;}"
            "img{max-width:100%;height:auto;} table{border-collapse:collapse;width:100%;}"
            "td,th{border:1px solid #ddd;padding:4px 6px;font-size:9.5pt;}</style></head><body>"
            f"<h1>{title}</h1>"
            f"<div class='meta'><strong>UBS Neo</strong> | {authors_str} | {pub_date}</div>"
            f"<div class='content'>{body_html}</div></body></html>"
        )

        ctx = getattr(page, "context", None)
        if ctx is not None and hasattr(ctx, "new_page"):
            render_page = None
            try:
                render_page = ctx.new_page()
                render_page.set_content(full_html, wait_until="domcontentloaded")
                render_page.pdf(path=str(target_path), format="A4", print_background=True)
                if target_path.exists() and target_path.read_bytes()[:4] == b"%PDF":
                    return True
            except Exception as exc:
                logger.warning("[%s] UBS CMS PDF render failed for %s: %s", self.portal_id, report.report_id, exc)
            finally:
                if render_page is not None:
                    try:
                        render_page.close()
                    except Exception:
                        pass
        return False

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """Downloads UBS Neo RESEARCH PDF directly or renders CMS desk commentary to PDF."""
        target_path = self.format_download_path(report)
        if target_path.exists():
            return target_path
        self.output_dir.mkdir(parents=True, exist_ok=True)
        target = (report.download_url_or_selector or "").strip()
        if not is_mock_page(page) and target.startswith(("http://", "https://")):
            if _UBS_CMS_PREFIX in target or (report.extra_metadata or {}).get("ubs_type") == "CMS":
                if self._download_cms_as_pdf(page, target, report, target_path):
                    return target_path
            elif self._fetch_pdf_in_browser(page, target, target_path):
                return target_path
        return super().download_report(page, report)

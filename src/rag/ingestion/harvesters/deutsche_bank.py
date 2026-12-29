"""
Deutsche Bank Research Harvester.
Targets Deutsche Bank institutional research portal (research.db.com / Autobahn).
Uses DB Research's authenticated REST API (`/research/api/1.0/research/latest`)
for discovery/search and resolves `/research/Document?rid=...` -> `namedFileProxy/*.pdf`
for authenticated PDF capture.
"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import quote_plus

from src.rag.ingestion.harvesters.base import DiscoveredReport
from src.rag.ingestion.harvesters.web_portal import ConfigurableWebHarvester

logger = logging.getLogger(__name__)

_DB_LATEST_API_PATH = "/research/api/1.0/research/latest"
_DB_ALERTS_SAVED_PATH = "/research/api/1.0/alerts/saved"
_DB_DOCUMENT_URL_TMPL = "https://research.db.com/research/Document?rid={rid}&kid=RP0001"


def _extract_db_rid(document_key: str) -> str:
    """Extracts the DB Research `rid` from a documentKey like '2795-01M9YWYED38D33GMEZM62026Q6-20261217'."""
    key = (document_key or "").strip()
    if not key:
        return ""
    parts = key.split("-")
    if len(parts) >= 3:
        return "-".join(parts[1:-1]).strip()
    return key


def _map_db_topic_to_category(topics: Any, title: str, fallback_fn) -> str:
    """Maps DB Research topic metadata to harvester_rules.yaml categories."""
    names: List[str] = []
    if isinstance(topics, list):
        for t in topics:
            if isinstance(t, dict) and t.get("name"):
                names.append(str(t["name"]))
            elif isinstance(t, str) and t.strip():
                names.append(t.strip())
    joined = " ".join(names).lower()
    if any(k in joined for k in ("volatility", "derivative", "option")):
        return "Volatility & Derivatives"
    if any(k in joined for k in ("positioning", "flow", "cta", "cftc")):
        return "Positioning & Flows"
    if any(k in joined for k in ("commodit", "oil", "energy", "metal", "gold", "agricult")):
        return "Commodities Strategy"
    if any(k in joined for k in ("fx", "currency", "currencies", "ndf", "bfix")):
        return "FX Strategy"
    if any(k in joined for k in ("rate", "fixed income", "bond", "treasury", "swap", "xccy", "sora", "ktb", "igb")):
        return "Rates Research"
    if "credit" in joined or "high yield" in joined:
        return "Credit Strategy"
    if "quant" in joined or "systematic" in joined:
        return "Quantitative Strategy"
    if any(k in joined for k in ("emerging", "ceemea", "latam", "asia macro", "em ", "china", "india", "korea", "singapore")):
        return "Emerging Markets"
    if "equit" in joined or "stock" in joined or "earnings" in joined:
        return "Equity Strategy"
    if "cross-asset" in joined or "cross asset" in joined:
        return "Cross-Asset Strategy"
    if "macro" in joined:
        return "Macro Research"
    if "econ" in joined:
        return "Global Economics"
    return fallback_fn(title)


class DeutscheBankHarvester(ConfigurableWebHarvester):
    """Concrete harvester for Deutsche Bank institutional research publications."""

    portal_id = "db"
    portal_name = "Deutsche Bank Research"
    login_url = "https://research.db.com/Research/"
    research_url = "https://research.db.com/research/Research/Latest"
    default_category = "Global Economics"
    embedded_state_js = (
        "() => (window.__DB_RESEARCH__ || window.__REPORTS_DATA__ "
        "|| window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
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
        "/research/register",
        "/registration",
        "/enroll",
        "login.db.com",
        "sso.db.com",
    )
    live_link_substrings = (
        ".pdf",
        "/pdf",
        "/Research/Document",
        "/research/Document",
        "/research/document",
        "/Research/Publication",
        "/PROD/",
        "Document/Redirect",
        "namedFileProxy",
    )
    report_url_regex = re.compile(
        r"(?:/[Rr]esearch/(?:Document|Publication|Report)[^/]*[/?](?:.*?(?:rid|docId|id|documentId)=)?|/(?:reports?|publications?)/)([a-zA-Z0-9_-]{4,})",
        re.IGNORECASE,
    )

    def _infer_category(self, title: str) -> str:
        cat = super()._infer_category(title)
        if cat == "G10 FX Strategy":
            return "FX Strategy"
        if cat == "Global Rates Strategy":
            return "Rates Research"
        return cat

    def _query_db_api(
        self,
        page: Any,
        limit: int = 25,
        search_term: Optional[str] = None,
        extra_params: Optional[Dict[str, str]] = None,
        from_subscription: bool = False,
    ) -> List[DiscoveredReport]:
        """Queries DB Research `/research/api/1.0/research/latest` inside the authenticated browser."""
        if not hasattr(page, "evaluate"):
            return []
        base_params = ""
        if search_term and search_term.strip():
            base_params += f"&searchTerm={quote_plus(search_term.strip())}"
        if extra_params:
            for k, v in extra_params.items():
                if k and v:
                    base_params += f"&{quote_plus(str(k))}={quote_plus(str(v))}"

        items: List[Any] = []
        page_size = 20
        max_pages = max(1, min((int(limit) + page_size - 1) // page_size, 6))
        for page_idx in range(max_pages):
            remaining = max(1, int(limit) - len(items))
            batch_sz = min(page_size, remaining) if page_idx == 0 and limit < page_size else page_size
            url = (
                f"{_DB_LATEST_API_PATH}?includeFacets=false"
                f"&itemsPerPage={batch_sz}"
                f"&sortBy=date&sortOrder=desc&startIndex={page_idx * page_size}{base_params}"
            )
            try:
                payload = page.evaluate(
                    """async (apiUrl) => {
                        try {
                            const resp = await fetch(apiUrl, {credentials: 'include'});
                            if (!resp.ok) return {ok: false, status: resp.status};
                            const data = await resp.json();
                            return {ok: true, status: resp.status, data};
                        } catch (e) {
                            return {ok: false, error: String(e)};
                        }
                    }""",
                    url,
                )
            except Exception as exc:
                logger.debug("[%s] DB latest API evaluate failed (page %d): %s", self.portal_id, page_idx, exc)
                break

            if not isinstance(payload, dict) or not payload.get("ok"):
                break

            root = payload.get("data") or {}
            inner = root.get("data") if isinstance(root, dict) and isinstance(root.get("data"), dict) else root
            batch = inner.get("items") if isinstance(inner, dict) else None
            if not isinstance(batch, list) or not batch:
                break
            items.extend(batch)
            if len(batch) < batch_sz or len(items) >= int(limit) * 2:
                break

        if not items:
            return []

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            fmt = str(item.get("presComponentFormat") or "PDF").strip().upper()
            if fmt and fmt != "PDF":
                continue
            title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()
            if not title:
                continue
            doc_key = str(item.get("documentKey") or "").strip()
            rid = _extract_db_rid(doc_key) or f"db_{hashlib.md5(title.encode()).hexdigest()[:10]}"
            if rid in seen_ids:
                continue
            seen_ids.add(rid)

            analysts = item.get("analysts") or []
            authors: List[str] = []
            if isinstance(analysts, list):
                for a in analysts:
                    if isinstance(a, dict) and a.get("name"):
                        authors.append(str(a["name"]).strip())
                    elif isinstance(a, str) and a.strip():
                        authors.append(a.strip())

            raw_date = str(item.get("dateAsOf") or "").strip()
            pub_date = raw_date[:10] if len(raw_date) >= 10 and raw_date[4:5] == "-" else raw_date
            category = _map_db_topic_to_category(item.get("topics"), title, self._infer_category)
            dl_url = _DB_DOCUMENT_URL_TMPL.format(rid=quote_plus(rid))

            reports.append(
                DiscoveredReport(
                    portal=self.portal_id,
                    report_id=rid,
                    title=title,
                    authors=authors[:8],
                    publication_date=pub_date,
                    category=category,
                    download_url_or_selector=dl_url,
                    from_subscription=from_subscription,
                )
            )
            if len(reports) >= limit:
                break

        return reports

    def discover_reports(self, page: Any, limit: int = 25) -> List[DiscoveredReport]:
        """Discovers DB Research reports via live REST API first, then falls back to recipe/DOM."""
        api_reports = self._query_db_api(page, limit=limit)
        if not api_reports:
            cur_url = (getattr(page, "url", "") or "").lower()
            if "research/latest" not in cur_url and hasattr(page, "goto"):
                try:
                    page.goto(self.research_url, timeout=35000, wait_until="domcontentloaded")
                    if hasattr(page, "wait_for_timeout"):
                        page.wait_for_timeout(2000)
                    api_reports = self._query_db_api(page, limit=limit)
                except Exception as exc:
                    logger.debug("[%s] DB /Latest fallback navigation failed: %s", self.portal_id, exc)
        if api_reports:
            return api_reports
        return super().discover_reports(page, limit=limit)

    def discover_subscription_reports(
        self,
        page: Any,
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Fetches reports matching the user's DB Research saved subscriptions (`/alerts/saved`)."""
        if not hasattr(page, "evaluate") or limit <= 0:
            return []
        try:
            payload = page.evaluate(
                """async (apiUrl) => {
                    try {
                        const r = await fetch(apiUrl, {credentials: 'include'});
                        if (!r.ok) return {ok: false, status: r.status};
                        return {ok: true, data: await r.json()};
                    } catch (e) {
                        return {ok: false, error: String(e)};
                    }
                }""",
                _DB_ALERTS_SAVED_PATH,
            )
        except Exception as exc:
            logger.debug("[%s] DB saved subscriptions fetch failed: %s", self.portal_id, exc)
            return []

        if not isinstance(payload, dict) or not payload.get("ok"):
            return []

        root = payload.get("data") or {}
        inner = root.get("data") if isinstance(root, dict) and isinstance(root.get("data"), dict) else root
        items = inner.get("items") if isinstance(inner, dict) else None
        if not isinstance(items, list):
            return []

        periodical_ids: List[str] = []
        topic_ids: List[str] = []
        for it in items:
            if not isinstance(it, dict) or not it.get("isSubscribed", True):
                continue
            atype = str(it.get("alertType") or "").lower()
            aid = str(it.get("alertTypeId") or "").strip()
            crit_raw = it.get("criteria")
            crit: Dict[str, Any] = {}
            if isinstance(crit_raw, str) and crit_raw.strip().startswith("{"):
                try:
                    crit = json.loads(crit_raw)
                except Exception:
                    crit = {}
            elif isinstance(crit_raw, dict):
                crit = crit_raw

            for pid_val in crit.get("periodicalIds") or ([] if atype != "periodical" or not aid else [aid]):
                s = str(pid_val).strip()
                if s and s not in periodical_ids:
                    periodical_ids.append(s)
            for tid_val in crit.get("topicIds") or ([] if atype != "topic" or not aid else [aid]):
                s = str(tid_val).strip()
                if s and s not in topic_ids:
                    topic_ids.append(s)

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()
        if periodical_ids:
            for rep in self._query_db_api(
                page,
                limit=min(limit, 20),
                extra_params={"periodicalIds": ",".join(periodical_ids)},
                from_subscription=True,
            ):
                if rep.report_id not in seen_ids:
                    seen_ids.add(rep.report_id)
                    reports.append(rep)
        if topic_ids and len(reports) < limit:
            for rep in self._query_db_api(
                page,
                limit=min(limit - len(reports), 20),
                extra_params={"topicIds": ",".join(topic_ids)},
                from_subscription=True,
            ):
                if rep.report_id not in seen_ids:
                    seen_ids.add(rep.report_id)
                    reports.append(rep)
        return reports[:limit]

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 10,
    ) -> List[DiscoveredReport]:
        """Searches DB Research via `/research/api/1.0/research/latest?searchTerm=...`."""
        q_list = [queries] if isinstance(queries, str) else list(queries or [])
        found: List[DiscoveredReport] = []
        seen: set[str] = set()
        for q in q_list:
            q_clean = str(q or "").strip()
            if not q_clean or len(found) >= limit:
                continue
            for rep in self._query_db_api(page, limit=limit - len(found), search_term=q_clean):
                if rep.report_id not in seen:
                    seen.add(rep.report_id)
                    found.append(rep)
        if found:
            return found[:limit]
        return super().search_reports(page, q_list, limit=limit)

    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """
        Resolves DB's `/research/Document?rid=...` redirect to `namedFileProxy/*.pdf`
        and saves the verified PDF bytes to disk.
        """
        target_url = (report.download_url_or_selector or "").strip()
        if not target_url:
            return None

        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", report.report_id)[:40]
        safe_title = re.sub(r"[^a-zA-Z0-9]+", "_", report.title).strip("_")[:60] or "report"
        dest_path = self.output_dir / f"{self.portal_id}_{safe_id}_{safe_title}.pdf"

        # If already a direct PDF URL, try in-browser fetch first
        if ".pdf" in target_url.lower() and "namedfileproxy" in target_url.lower():
            if self._fetch_pdf_in_browser(page, target_url, dest_path):
                return dest_path

        # Open DB Document viewer URL in a short-lived tab to capture the namedFileProxy PDF response
        ctx = getattr(page, "context", None)
        if ctx is not None and hasattr(ctx, "new_page"):
            doc_page = None
            captured_bytes: List[bytes] = []
            captured_pdf_url: List[str] = []
            try:
                doc_page = ctx.new_page()

                def _on_resp(resp: Any) -> None:
                    try:
                        u = getattr(resp, "url", "") or ""
                        ct = str((getattr(resp, "headers", None) or {}).get("content-type", "")).lower()
                        if resp.status == 200 and ("application/pdf" in ct or "namedfileproxy" in u.lower()):
                            if "namedfileproxy" in u.lower():
                                captured_pdf_url.append(u)
                            if "application/pdf" in ct and not captured_bytes:
                                raw = resp.body()
                                if raw and raw[:4] == b"%PDF":
                                    captured_bytes.append(raw)
                    except Exception:
                        pass

                doc_page.on("response", _on_resp)
                doc_page.goto(target_url, timeout=35000, wait_until="domcontentloaded")
                for _ in range(16):
                    if captured_bytes:
                        break
                    cur_u = (getattr(doc_page, "url", "") or "").lower()
                    if "namedfileproxy" in cur_u and not captured_pdf_url:
                        captured_pdf_url.append(doc_page.url)
                    doc_page.wait_for_timeout(500)

                if captured_bytes:
                    dest_path.write_bytes(captured_bytes[0])
                    return dest_path

                # Fallback: fetch the resolved namedFileProxy URL inside Chrome (uses OS TLS store & session cookies)
                if captured_pdf_url:
                    if self._fetch_pdf_in_browser(page, captured_pdf_url[-1], dest_path):
                        return dest_path
            except Exception as exc:
                logger.warning("[%s] DB document PDF capture failed for %s: %s", self.portal_id, report.report_id, exc)
            finally:
                if doc_page is not None:
                    try:
                        doc_page.close()
                    except Exception:
                        pass

        # Final fallback to base ConfigurableWebHarvester download (also covers unit-test mocks)
        return super().download_report(page, report)

"""
Passive Playwright Navigation Session Recorder & Recipe Compiler.
Records redacted network XHR schemas and PDF downloads while an analyst browses an
authenticated research portal once, then compiles a deterministic ``PortalRecipe`` YAML
via the active LLM profile (with a deterministic heuristic compiler fallback).
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.sync_api import sync_playwright

from src.rag.audit.audit_logger import ExternalSourceAuditLogger
from src.rag.ingestion.harvesters.recipe_engine import PortalRecipe, RecipeStore
from src.rag.ingestion.portal_auth import (
    AUTH_HOST_PREFIXES,
    PORTAL_DISPLAY_NAMES,
    PORTAL_LOGIN_URLS,
    PortalAuthManager,
)

logger = logging.getLogger(__name__)

DEFAULT_TRACES_DIR = Path("data/logs/recorded_sessions")

_SENSITIVE_QUERY_KEYS = frozenset(
    {
        "token",
        "access_token",
        "id_token",
        "jwt",
        "session",
        "sessionid",
        "sid",
        "key",
        "api_key",
        "apikey",
        "sig",
        "signature",
        "auth",
        "password",
        "passwd",
        "secret",
        "email",
        "contactid",
        "userid",
        "username",
    }
)
_STATIC_EXTS = (".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".woff", ".woff2", ".ico", ".map")
_NOISE_URL_TOKENS = ("itrak", "remotelogs", "smetrics", "demdex", "google-analytics", "doubleclick", "onetrust", "youtube")
_TITLE_KEY_HINTS = ("hl", "headline", "title", "reporttitle", "name", "subject")
_ID_KEY_HINTS = ("id", "uuid", "reportid", "report_id", "docid", "documentid", "articleid")
_DATE_KEY_HINTS = ("pd", "pubdate", "publicationdate", "publisheddate", "date", "createdat", "timestamp")
_URL_KEY_HINTS = ("reporturl", "articleurl", "url", "href", "link", "weburl")
_PDF_KEY_HINTS = ("pdfrenditionurl", "pdfurl", "downloadurl", "pdflink", "renditionurl")
_AUTHOR_KEY_HINTS = ("authors", "co", "authorlist", "a", "byline", "author")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def redact_url(url: str) -> str:
    """Strip sensitive query parameters while preserving route structure and safe params."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        if not parts.query:
            return url
        clean_params = []
        for k, v in parse_qsl(parts.query, keep_blank_values=True):
            if k.strip().lower() in _SENSITIVE_QUERY_KEYS:
                clean_params.append((k, "<REDACTED>"))
            else:
                clean_params.append((k, v))
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(clean_params), ""))
    except Exception:
        return url.split("?")[0]


def _redact_text(val: Any, max_len: int = 120) -> str:
    text = re.sub(r"\s+", " ", str(val or "")).strip()
    text = _EMAIL_RE.sub("<EMAIL>", text)
    return text[:max_len]


def _find_candidate_item_lists(obj: Any, prefix: str = "$", depth: int = 0) -> List[Tuple[str, List[Dict[str, Any]]]]:
    """Walk a JSON payload (up to depth 4) and return (path, list_of_dicts) for report-like lists."""
    if depth > 4:
        return []
    found: List[Tuple[str, List[Dict[str, Any]]]] = []
    if isinstance(obj, list):
        dict_items = [x for x in obj if isinstance(x, dict)]
        if len(dict_items) >= 2:
            # Check if items themselves look like report cards or wrappers containing nested card lists
            sample_keys = {k.lower() for k in dict_items[0].keys()}
            if sample_keys & (set(_TITLE_KEY_HINTS) | set(_ID_KEY_HINTS) | {"reportcarddetail"}):
                found.append((f"{prefix}[*]", dict_items))
            # Also descend into list[0] in case of nested sections -> zones -> cards
            for k, v in dict_items[0].items():
                if isinstance(v, (list, dict)):
                    found.extend(_find_candidate_item_lists(v, f"{prefix}[*].{k}", depth + 1))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (list, dict)):
                found.extend(_find_candidate_item_lists(v, f"{prefix}.{k}", depth + 1))
    return found


def _find_pdf_paths_in_json(obj: Any, prefix: str = "", depth: int = 0) -> List[Tuple[str, str]]:
    """Return (dot_path, redacted_url) for any string field containing '.pdf' or '/pdf'."""
    if depth > 5:
        return []
    hits: List[Tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            cur = f"{prefix}.{k}" if prefix else k
            if isinstance(v, str) and (".pdf" in v.lower() or "/rendition/pdf" in v.lower() or "/pdf/" in v.lower()):
                hits.append((cur, redact_url(v)[:200]))
            elif isinstance(v, (dict, list)):
                hits.extend(_find_pdf_paths_in_json(v, cur, depth + 1))
    elif isinstance(obj, list):
        for item in obj[:3]:
            if isinstance(item, (dict, list)):
                hits.extend(_find_pdf_paths_in_json(item, f"{prefix}[*]" if prefix else "$[*]", depth + 1))
    return hits


def summarize_json_sample(item: Dict[str, Any]) -> Dict[str, Any]:
    """Produce a compact, redacted 2-level dict preview safe to persist or send to an LLM."""
    out: Dict[str, Any] = {}
    for k, v in list(item.items())[:18]:
        if isinstance(v, (str, int, float, bool)):
            out[k] = _redact_text(v, max_len=110)
        elif isinstance(v, dict):
            sub = {}
            for sk, sv in list(v.items())[:12]:
                if isinstance(sv, (str, int, float, bool)):
                    sub[sk] = _redact_text(sv, max_len=100)
                elif isinstance(sv, list) and sv and isinstance(sv[0], dict):
                    sub[sk] = [{kk: _redact_text(vv, 50) for kk, vv in list(sv[0].items())[:4]}]
            out[k] = sub
        elif isinstance(v, list) and v:
            if isinstance(v[0], dict):
                out[k] = [{kk: _redact_text(vv, 50) for kk, vv in list(v[0].items())[:4]}]
            else:
                out[k] = [_redact_text(x, 60) for x in v[:3]]
    return out


class NavigationRecorder:
    """Passively records redacted XHR feeds, PDF lookups, and downloads during a human session."""

    def __init__(
        self,
        auth_manager: Optional[PortalAuthManager] = None,
        audit_logger: Optional[ExternalSourceAuditLogger] = None,
        traces_dir: Optional[Path] = None,
    ):
        self.auth_manager = auth_manager or PortalAuthManager()
        self.audit_logger = audit_logger if audit_logger is not None else ExternalSourceAuditLogger()
        self.traces_dir = Path(traces_dir) if traces_dir else DEFAULT_TRACES_DIR

    @staticmethod
    def _is_login_or_sso(url: str) -> bool:
        low = (url or "").lower()
        host = (urlsplit(low).hostname or "")
        path = (urlsplit(low).path or "")
        if any(host.startswith(pfx) for pfx in AUTH_HOST_PREFIXES):
            return True
        return any(tok in path for tok in ("/login", "/signin", "/sso", "/oauth", "/saml", "/auth/"))

    def record_session(
        self,
        portal: str,
        browser_choice: str = "chrome",
        timeout_seconds: int = 300,
        start_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Launch headed Chrome and record redacted network activity until the user closes the window."""
        canon = self.auth_manager._normalize_portal(portal)
        display_name = PORTAL_DISPLAY_NAMES.get(canon, f"Dealer Portal {canon.upper()}")
        target_url = start_url or PORTAL_LOGIN_URLS.get(canon)
        if not target_url:
            raise ValueError(f"Unknown portal: {portal}")

        trace: Dict[str, Any] = {
            "portal": canon,
            "display_name": display_name,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "start_url": redact_url(target_url),
            "visited_urls": [],
            "json_feeds": [],
            "json_lookups": [],
            "pdf_downloads": [],
        }
        seen_feeds: set[str] = set()
        seen_lookups: set[str] = set()
        seen_pdfs: set[str] = set()
        start_ts = time.time()

        def _attach_page(pg: Any) -> None:
            def _on_frame_nav(frame: Any) -> None:
                try:
                    if frame == pg.main_frame:
                        u = redact_url(frame.url or "")
                        if u.startswith("http") and not self._is_login_or_sso(u):
                            if not trace["visited_urls"] or trace["visited_urls"][-1] != u:
                                trace["visited_urls"].append(u)
                except Exception:
                    pass

            def _on_download(dl: Any) -> None:
                try:
                    u = redact_url(getattr(dl, "url", "") or "")
                    if u and u not in seen_pdfs:
                        seen_pdfs.add(u)
                        trace["pdf_downloads"].append(
                            {
                                "url": u,
                                "suggested_filename": getattr(dl, "suggested_filename", "") or "",
                                "via": "download_event",
                            }
                        )
                except Exception:
                    pass

            def _on_resp(resp: Any) -> None:
                try:
                    url = resp.url or ""
                    low = url.lower()
                    if any(low.endswith(ext) for ext in _STATIC_EXTS):
                        return
                    if any(noise in low for noise in _NOISE_URL_TOKENS):
                        return
                    if resp.status != 200:
                        return
                    ct = ((resp.headers or {}).get("content-type") or "").lower()
                    redacted = redact_url(url)

                    if "application/pdf" in ct or (".pdf" in low and "html" not in ct and "json" not in ct):
                        if redacted not in seen_pdfs:
                            seen_pdfs.add(redacted)
                            trace["pdf_downloads"].append({"url": redacted, "content_type": ct[:45], "via": "response"})
                        return

                    if "json" not in ct:
                        return
                    txt = resp.text()
                    if not txt or len(txt) < 40 or len(txt) > 3_000_000:
                        return
                    obj = json.loads(txt)

                    # 1. Check for PDF URL pointers inside JSON (e.g., frontmatter -> pdfRenditionUrl)
                    pdf_hits = _find_pdf_paths_in_json(obj)
                    if pdf_hits and redacted not in seen_lookups and len(trace["json_lookups"]) < 15:
                        seen_lookups.add(redacted)
                        trace["json_lookups"].append(
                            {
                                "url": redacted,
                                "method": resp.request.method,
                                "pdf_paths": [{"path": p, "sample_url": su} for p, su in pdf_hits[:5]],
                            }
                        )

                    # 2. Check for report-card arrays
                    cand_lists = _find_candidate_item_lists(obj)
                    if cand_lists and redacted not in seen_feeds and len(trace["json_feeds"]) < 15:
                        # Prefer the deepest/richest list (e.g. cardList[*])
                        best_path, best_items = max(cand_lists, key=lambda pair: (len(pair[1]), len(pair[0])))
                        seen_feeds.add(redacted)
                        trace["json_feeds"].append(
                            {
                                "url": redacted,
                                "method": resp.request.method,
                                "items_path": best_path,
                                "item_count": len(best_items),
                                "sample_items": [summarize_json_sample(it) for it in best_items[:2]],
                            }
                        )
                except Exception:
                    pass

            pg.on("framenavigated", _on_frame_nav)
            pg.on("download", _on_download)
            pg.on("response", _on_resp)

        with sync_playwright() as p:
            context, _ = self.auth_manager.get_authenticated_context(
                p, portal=canon, headless=False, browser_choice=browser_choice
            )
            context.on("page", _attach_page)
            page = context.new_page()
            _attach_page(page)
            try:
                page.goto(target_url, timeout=45000, wait_until="domcontentloaded")
            except Exception as exc:
                logger.warning("[%s] Teach initial navigation notice: %s", canon, exc)

            # Wait until user closes all pages/browser or timeout expires; also snapshot auth cookies if logged in
            deadline = time.time() + max(15, int(timeout_seconds))
            saved_auth_during_teach = False
            while time.time() < deadline:
                try:
                    pages = list(context.pages)
                except Exception:
                    break
                if not pages:
                    break
                if not saved_auth_during_teach:
                    for pg in pages:
                        try:
                            if self.auth_manager.is_authenticated_url(canon, pg.url or ""):
                                state_path = self.auth_manager.get_storage_state_path(canon)
                                context.storage_state(path=str(state_path))
                                saved_auth_during_teach = True
                                break
                        except Exception:
                            pass
                time.sleep(1.5)

            try:
                context.close()
            except Exception:
                pass

        self.traces_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        trace_path = self.traces_dir / f"{canon}_{stamp}.json"
        trace_path.write_text(json.dumps(trace, indent=2), encoding="utf-8")
        trace["trace_path"] = str(trace_path)

        self.audit_logger.log_event(
            source_id=canon,
            source_name=display_name,
            action_type="TEACH_RECORD",
            status="SUCCESS",
            latency_ms=(time.time() - start_ts) * 1000.0,
            endpoint_or_url=redact_url(target_url),
            response_details={
                "visited_count": len(trace["visited_urls"]),
                "json_feeds_count": len(trace["json_feeds"]),
                "json_lookups_count": len(trace["json_lookups"]),
                "pdf_downloads_count": len(trace["pdf_downloads"]),
                "trace_path": str(trace_path),
            },
        )
        return trace


def _find_key_path_in_sample(sample: Dict[str, Any], hints: Tuple[str, ...], prefix: str = "") -> str:
    """Locate the best matching field path inside a 1–2 level sample dict."""
    if not isinstance(sample, dict):
        return ""
    lower_map = {k.lower(): k for k in sample.keys()}
    for h in hints:
        if h in lower_map:
            key = lower_map[h]
            return f"{prefix}.{key}" if prefix else key
    # Descend one level into nested dicts (e.g., reportCardDetail)
    for k, v in sample.items():
        if isinstance(v, dict):
            sub_prefix = f"{prefix}.{k}" if prefix else k
            hit = _find_key_path_in_sample(v, hints, prefix=sub_prefix)
            if hit:
                return hit
    return ""


def _default_llm_compile(prompt: str) -> str:
    """Invoke the active/backup LLM profile to compile a PortalRecipe JSON from a redacted trace."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("Skip live LLM calls during pytest unless explicitly injected")
    from langchain_core.messages import HumanMessage, SystemMessage
    from src.core.copilot_graph import get_chat_model
    from src.core.llm_profiles import get_active_profile, get_backup_profile

    profiles = [p for p in (get_active_profile(), get_backup_profile()) if p]
    messages = [
        SystemMessage(
            content=(
                "You are a web-scraping recipe compiler for institutional financial research portals. "
                "Given a REDACTED Playwright network trace (visited URLs, JSON feed schemas, JSON PDF lookups, PDF downloads), "
                "return ONLY a valid JSON object (no markdown fences) with keys: "
                "portal, research_url, blocked_url_tokens, discovery, pdf_resolver, notes. "
                "discovery must use strategy 'json_feeds' (with endpoints, items_path, fields: {id,title,pub_date,authors,category,report_url,pdf_url}, filter_exclude) "
                "or strategy 'dom_links' (with link_selector, url_include, url_exclude, id_regex). "
                "pdf_resolver must use strategy 'json_lookup' (lookup_url with {id}, pdf_url_path), 'url_template' (url_template with {id}), or 'direct_field'."
            )
        ),
        HumanMessage(content=prompt),
    ]
    last_exc: Optional[Exception] = None
    for profile in profiles:
        try:
            model = get_chat_model(profile)
            resp = model.invoke(messages)
            text = getattr(resp, "content", resp)
            if isinstance(text, list):
                text = "\n".join(str(part.get("text", part)) if isinstance(part, dict) else str(part) for part in text)
            cleaned = str(text or "").strip()
            if cleaned:
                return cleaned
        except Exception as exc:
            last_exc = exc
            continue
    raise RuntimeError(f"All configured LLM profiles failed for recipe compilation: {last_exc}")


class RecipeCompiler:
    """Compiles a redacted ``NavigationRecorder`` trace into a validated ``PortalRecipe``."""

    @staticmethod
    def _extract_json_block(raw_text: str) -> Dict[str, Any]:
        text = (raw_text or "").strip()
        fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
        if fenced:
            text = fenced.group(1)
        else:
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                text = text[start : end + 1]
        obj = json.loads(text)
        if not isinstance(obj, dict):
            raise ValueError("LLM recipe output must be a JSON object.")
        return obj

    @classmethod
    def compile_heuristic(cls, portal: str, trace: Dict[str, Any]) -> PortalRecipe:
        """Deterministically derive a PortalRecipe from a recorded trace with zero LLM calls."""
        canon = (portal or trace.get("portal") or "").strip().lower()
        visited = [u for u in (trace.get("visited_urls") or []) if isinstance(u, str) and u.startswith("http")]
        research_url = visited[0] if visited else str(trace.get("start_url") or PORTAL_LOGIN_URLS.get(canon, ""))
        # Prefer a non-article portal/home/research URL if multiple pages were visited
        for u in visited:
            low = u.lower()
            if any(k in low for k in ("/home", "/portal", "/research", "/content", "/markets360")) and "/article/" not in low:
                research_url = u
                break

        feeds = trace.get("json_feeds") or []
        lookups = trace.get("json_lookups") or []
        pdfs = trace.get("pdf_downloads") or []

        discovery: Dict[str, Any]
        sample_id = ""
        if feeds:
            best_feed = max(feeds, key=lambda f: int(f.get("item_count") or 0))
            samples = best_feed.get("sample_items") or []
            s0 = samples[0] if samples and isinstance(samples[0], dict) else {}
            id_path = _find_key_path_in_sample(s0, _ID_KEY_HINTS) or "id"
            title_path = _find_key_path_in_sample(s0, _TITLE_KEY_HINTS) or "title"
            date_path = _find_key_path_in_sample(s0, _DATE_KEY_HINTS)
            url_path = _find_key_path_in_sample(s0, _URL_KEY_HINTS)
            pdf_path = _find_key_path_in_sample(s0, _PDF_KEY_HINTS)
            auth_path = _find_key_path_in_sample(s0, _AUTHOR_KEY_HINTS)
            if auth_path.endswith((".co", "co")):
                auth_path = f"{auth_path}[*].n"

            # Extract sample id value to detect lookup URL templates
            if id_path:
                from src.rag.ingestion.harvesters.recipe_engine import extract_scalar
                sample_id = extract_scalar(s0, id_path)

            endpoints = [f["url"] for f in feeds if f.get("items_path") == best_feed.get("items_path")][:3]
            if not endpoints:
                endpoints = [best_feed["url"]]

            discovery = {
                "strategy": "json_feeds",
                "endpoints": endpoints,
                "items_path": best_feed.get("items_path") or "$[*]",
                "fields": {
                    k: v
                    for k, v in (
                        ("id", id_path),
                        ("title", title_path),
                        ("pub_date", date_path),
                        ("authors", auth_path),
                        ("report_url", url_path),
                        ("pdf_url", pdf_path),
                    )
                    if v
                },
                "filter_exclude": {"url_contains": ["rt=audio", "rt=video"]},
            }
        else:
            include_tokens = [".pdf"]
            for p in pdfs:
                path_part = urlsplit(str(p.get("url") or "")).path
                segs = [s for s in path_part.split("/") if s]
                if segs:
                    include_tokens.append(f"/{segs[0]}/")
            discovery = {
                "strategy": "dom_links",
                "link_selector": "a[href]",
                "url_include": list(dict.fromkeys(include_tokens)),
                "url_exclude": ["disclosure", "privacy", "cookie", "/login", "/signin"],
            }

        # Determine PDF resolver strategy
        pdf_resolver: Dict[str, Any] = {"strategy": "direct_field"}
        if lookups:
            lk = lookups[0]
            lk_url = str(lk.get("url") or "")
            pdf_paths = lk.get("pdf_paths") or []
            if lk_url and pdf_paths:
                pdf_field_path = str(pdf_paths[0].get("path") or "")
                tmpl = lk_url
                if sample_id and sample_id in lk_url:
                    tmpl = lk_url.replace(sample_id, "{id}")
                else:
                    # Replace UUID or numeric id query param value with {id}
                    tmpl = re.sub(
                        r"([?&](?:uuid|id|docId|documentId|reportId)=)[^&]+",
                        r"\1{id}",
                        lk_url,
                        count=1,
                        flags=re.IGNORECASE,
                    )
                if "{id}" in tmpl and pdf_field_path:
                    pdf_resolver = {
                        "strategy": "json_lookup",
                        "lookup_url": tmpl,
                        "pdf_url_path": pdf_field_path,
                    }
        elif pdfs and sample_id:
            p_url = str(pdfs[0].get("url") or "")
            if sample_id in p_url:
                pdf_resolver = {
                    "strategy": "url_template",
                    "url_template": p_url.replace(sample_id, "{id}"),
                }

        return PortalRecipe(
            portal=canon,
            research_url=research_url,
            source="recorded_heuristic",
            blocked_url_tokens=["/login", "/signin", "/sso", "/oauth", "/auth/"],
            discovery=discovery,
            pdf_resolver=pdf_resolver,
            notes=f"Auto-compiled from {len(feeds)} JSON feed(s), {len(lookups)} lookup(s), {len(pdfs)} PDF download(s).",
        )

    @classmethod
    def compile_from_trace(
        cls,
        portal: str,
        trace: Dict[str, Any],
        llm_callable: Optional[Callable[[str], str]] = None,
    ) -> PortalRecipe:
        """Compile a PortalRecipe using the active LLM profile, falling back cleanly to heuristics."""
        canon = (portal or trace.get("portal") or "").strip().lower()
        llm_fn = llm_callable or _default_llm_compile
        compact_trace = {
            "portal": canon,
            "start_url": trace.get("start_url"),
            "visited_urls": (trace.get("visited_urls") or [])[:10],
            "json_feeds": (trace.get("json_feeds") or [])[:6],
            "json_lookups": (trace.get("json_lookups") or [])[:6],
            "pdf_downloads": (trace.get("pdf_downloads") or [])[:6],
        }
        try:
            prompt = (
                f"Compile a PortalRecipe JSON for portal '{canon}' from this redacted session trace:\n"
                f"{json.dumps(compact_trace, indent=2)[:12000]}"
            )
            raw_resp = llm_fn(prompt)
            data = cls._extract_json_block(raw_resp)
            data["portal"] = canon
            data["source"] = "recorded_llm"
            return PortalRecipe.from_dict(data, default_portal=canon)
        except Exception as exc:
            logger.info("[%s] Using deterministic heuristic recipe compiler (%s)", canon, exc)
            return cls.compile_heuristic(canon, trace)


def teach_portal_navigation(
    portal: str,
    browser_choice: str = "chrome",
    timeout_seconds: int = 300,
    recipes_dir: Optional[Path] = None,
    llm_callable: Optional[Callable[[str], str]] = None,
) -> Dict[str, Any]:
    """End-to-end helper: record session -> compile recipe -> save YAML."""
    recorder = NavigationRecorder()
    trace = recorder.record_session(
        portal=portal,
        browser_choice=browser_choice,
        timeout_seconds=timeout_seconds,
    )
    recipe = RecipeCompiler.compile_from_trace(portal=portal, trace=trace, llm_callable=llm_callable)
    store = RecipeStore(recipes_dir=recipes_dir)
    saved_path = store.save_recipe(recipe)
    return {
        "portal": recipe.portal,
        "recipe_path": str(saved_path),
        "source": recipe.source,
        "strategy": (recipe.discovery or {}).get("strategy"),
        "pdf_strategy": (recipe.pdf_resolver or {}).get("strategy"),
        "trace_path": trace.get("trace_path"),
    }

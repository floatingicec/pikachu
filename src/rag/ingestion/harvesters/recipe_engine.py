"""
Declarative Portal Navigation Recipe Engine.
Stores learned portal navigation playbooks under ``config/harvester_recipes/<portal>.yaml``
and executes deterministic JSON-feed / DOM-link discovery and PDF rendition resolution
without requiring per-harvest LLM calls.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import logging
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import yaml

from src.rag.ingestion.harvesters.base import DiscoveredReport

logger = logging.getLogger(__name__)

DEFAULT_RECIPES_DIR = Path("config/harvester_recipes")

_ISO_DATE_RE = re.compile(r"(20\d{2})[-/](\d{2})[-/](\d{2})")
_SKIP_LINK_TITLES = frozenset(
    {"PDF", "DOWNLOAD", "READ MORE", "VIEW", "OPEN", "HOME", "LOGIN", "SIGN IN", "DISCLOSURES", "PRIVACY"}
)


def extract_by_path(data: Any, path: str) -> List[Any]:
    """Lightweight dot + ``[*]`` path extractor (zero external jsonpath dependency).

    Examples:
        - ``"$[*].sectionContentList[*].cardList[*]"``
        - ``"rsItems[*]"``
        - ``"reportCardDetail.co[*].n"``
        - ``"frontMatter.pdfRenditionUrl"``
    """
    if data is None or not path:
        return []
    cleaned = str(path).strip()
    if cleaned.startswith("$"):
        cleaned = cleaned[1:]
    if cleaned.startswith("."):
        cleaned = cleaned[1:]
    if not cleaned:
        return [data]

    # Tokenize into key segments and [*] wildcards
    tokens: List[str] = []
    for raw_seg in cleaned.split("."):
        seg = raw_seg.strip()
        if not seg:
            continue
        while "[*]" in seg:
            before, seg = seg.split("[*]", 1)
            if before:
                tokens.append(before)
            tokens.append("[*]")
        if seg:
            tokens.append(seg)

    current: List[Any] = [data]
    for tok in tokens:
        nxt: List[Any] = []
        if tok == "[*]":
            for item in current:
                if isinstance(item, list):
                    nxt.extend(item)
                elif isinstance(item, dict):
                    nxt.extend(item.values())
        else:
            for item in current:
                if isinstance(item, dict) and tok in item and item[tok] is not None:
                    nxt.append(item[tok])
                elif isinstance(item, list):
                    for sub in item:
                        if isinstance(sub, dict) and tok in sub and sub[tok] is not None:
                            nxt.append(sub[tok])
        current = nxt
        if not current:
            break
    return current


def extract_scalar(data: Any, path: str) -> str:
    """Extract the first non-empty string value at *path*."""
    if not path:
        return ""
    for val in extract_by_path(data, path):
        if isinstance(val, (str, int, float)):
            text = re.sub(r"\s+", " ", str(val)).strip()
            if text:
                return text
    return ""


def extract_string_list(data: Any, path: str) -> List[str]:
    """Extract a deduplicated list of strings at *path*."""
    if not path:
        return []
    out: List[str] = []
    seen: set[str] = set()
    for val in extract_by_path(data, path):
        items = val if isinstance(val, list) else [val]
        for item in items:
            if isinstance(item, str):
                parts = [p.strip() for p in re.split(r"[,;&]|\band\b", item) if p.strip()]
            elif isinstance(item, dict):
                cand = item.get("name") or item.get("n") or item.get("fullName") or ""
                parts = [str(cand).strip()] if str(cand).strip() else []
            else:
                parts = []
            for p in parts:
                low = p.lower()
                if p and low not in seen:
                    seen.add(low)
                    out.append(p)
    return out


@dataclass
class PortalRecipe:
    """Declarative navigation, discovery, and PDF-resolution playbook for a dealer portal."""

    portal: str
    research_url: str
    version: int = 1
    learned_at: str = ""
    source: str = "manual"
    blocked_url_tokens: List[str] = field(default_factory=list)
    discovery: Dict[str, Any] = field(default_factory=dict)
    pdf_resolver: Dict[str, Any] = field(default_factory=dict)
    notes: str = ""

    def __post_init__(self) -> None:
        self.portal = (self.portal or "").strip().lower()
        if not self.learned_at:
            self.learned_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "portal": self.portal,
            "version": int(self.version),
            "learned_at": self.learned_at,
            "source": self.source,
            "research_url": self.research_url,
            "blocked_url_tokens": list(self.blocked_url_tokens or []),
            "discovery": dict(self.discovery or {}),
            "pdf_resolver": dict(self.pdf_resolver or {}),
            "notes": self.notes,
        }

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True)

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_portal: str = "") -> "PortalRecipe":
        if not isinstance(data, dict):
            raise ValueError("Recipe YAML must be a mapping.")
        portal = str(data.get("portal") or default_portal).strip().lower()
        research_url = str(data.get("research_url") or "").strip()
        if not portal:
            raise ValueError("Recipe is missing required 'portal' field.")
        if not research_url.startswith(("http://", "https://")):
            raise ValueError("Recipe 'research_url' must start with http:// or https://.")
        return cls(
            portal=portal,
            research_url=research_url,
            version=int(data.get("version") or 1),
            learned_at=str(data.get("learned_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")),
            source=str(data.get("source") or "manual"),
            blocked_url_tokens=[str(x) for x in (data.get("blocked_url_tokens") or []) if str(x).strip()],
            discovery=dict(data.get("discovery") or {}),
            pdf_resolver=dict(data.get("pdf_resolver") or {}),
            notes=str(data.get("notes") or ""),
        )

    @classmethod
    def from_yaml(cls, raw_yaml: str, default_portal: str = "") -> "PortalRecipe":
        parsed = yaml.safe_load(raw_yaml or "")
        return cls.from_dict(parsed, default_portal=default_portal)


class RecipeStore:
    """Persists and loads per-portal YAML recipes atomically."""

    def __init__(self, recipes_dir: Optional[Path] = None):
        self.recipes_dir = Path(recipes_dir) if recipes_dir else DEFAULT_RECIPES_DIR

    def recipe_path(self, portal: str) -> Path:
        clean = re.sub(r"[^a-z0-9_-]", "", (portal or "").strip().lower())
        return self.recipes_dir / f"{clean}.yaml"

    def load_recipe(self, portal: str) -> Optional[PortalRecipe]:
        path = self.recipe_path(portal)
        if not path.is_file():
            return None
        try:
            raw = path.read_text(encoding="utf-8")
            return PortalRecipe.from_yaml(raw, default_portal=portal)
        except Exception as exc:
            logger.warning("Failed to load harvester recipe %s: %s", path, exc)
            return None

    def save_recipe(self, recipe: PortalRecipe) -> Path:
        self.recipes_dir.mkdir(parents=True, exist_ok=True)
        path = self.recipe_path(recipe.portal)
        tmp = path.with_suffix(".yaml.tmp")
        tmp.write_text(recipe.to_yaml(), encoding="utf-8")
        tmp.replace(path)
        return path

    def delete_recipe(self, portal: str) -> bool:
        path = self.recipe_path(portal)
        if path.is_file():
            path.unlink()
            return True
        return False

    def list_recipes(self) -> Dict[str, PortalRecipe]:
        out: Dict[str, PortalRecipe] = {}
        if not self.recipes_dir.is_dir():
            return out
        for path in sorted(self.recipes_dir.glob("*.yaml")):
            rec = self.load_recipe(path.stem)
            if rec is not None:
                out[rec.portal] = rec
        return out


class RecipeExecutor:
    """Executes a declarative ``PortalRecipe`` on an authenticated Playwright page."""

    @staticmethod
    def _matches_exclusions(
        item: Any,
        title: str,
        report_url: str,
        exclusions: Dict[str, Any],
    ) -> bool:
        if not isinstance(exclusions, dict):
            return False
        low_url = (report_url or "").lower()
        low_title = (title or "").lower()
        for tok in exclusions.get("url_contains") or []:
            if str(tok).lower() in low_url:
                return True
        for tok in exclusions.get("title_contains") or []:
            if str(tok).lower() in low_title:
                return True
        field_eq = exclusions.get("field_equals") or {}
        if isinstance(field_eq, dict):
            for fpath, bad_vals in field_eq.items():
                actual = extract_scalar(item, str(fpath)).lower()
                bad_list = bad_vals if isinstance(bad_vals, list) else [bad_vals]
                if actual and any(actual == str(b).lower() for b in bad_list):
                    return True
        return False

    @classmethod
    def discover(
        cls,
        page: Any,
        recipe: PortalRecipe,
        portal_id: str,
        limit: int = 20,
        infer_category_fn: Optional[Callable[[str], str]] = None,
    ) -> List[DiscoveredReport]:
        """Run the recipe's discovery strategy (``json_feeds`` or ``dom_links``)."""
        disc = recipe.discovery or {}
        strategy = str(disc.get("strategy") or "json_feeds").strip().lower()
        base_url = getattr(page, "url", "") or recipe.research_url

        if strategy == "json_feeds":
            return cls._discover_json_feeds(page, recipe, portal_id, limit, base_url, infer_category_fn)
        if strategy == "dom_links":
            return cls._discover_dom_links(page, recipe, portal_id, limit, base_url, infer_category_fn)
        return []

    @classmethod
    def _discover_json_feeds(
        cls,
        page: Any,
        recipe: PortalRecipe,
        portal_id: str,
        limit: int,
        base_url: str,
        infer_category_fn: Optional[Callable[[str], str]],
    ) -> List[DiscoveredReport]:
        disc = recipe.discovery or {}
        endpoints = disc.get("endpoints") or []
        items_path = str(disc.get("items_path") or "$[*]")
        fields = disc.get("fields") or {}
        exclusions = disc.get("filter_exclude") or {}

        reports: List[DiscoveredReport] = []
        seen_ids: set[str] = set()

        for ep in endpoints:
            if len(reports) >= limit:
                break
            ep_url = str(ep).strip()
            if not ep_url:
                continue
            try:
                payload = page.evaluate(
                    """async (u) => {
                        const r = await fetch(u, {credentials: 'include'});
                        if (!r.ok) return null;
                        return await r.json();
                    }""",
                    ep_url,
                )
            except Exception as exc:
                logger.debug("[%s] Recipe feed fetch failed for %s: %s", portal_id, ep_url, exc)
                continue
            if payload is None:
                continue

            for item in extract_by_path(payload, items_path):
                if len(reports) >= limit:
                    break
                if not isinstance(item, dict):
                    continue
                title = extract_scalar(item, str(fields.get("title") or "title"))
                if not title or len(title) < 4:
                    continue
                raw_url = extract_scalar(item, str(fields.get("report_url") or fields.get("url") or ""))
                raw_pdf = extract_scalar(item, str(fields.get("pdf_url") or ""))
                full_url = urljoin(base_url, raw_url) if raw_url else ""
                full_pdf = urljoin(base_url, raw_pdf) if raw_pdf else ""
                if cls._matches_exclusions(item, title, full_url or full_pdf, exclusions):
                    continue

                raw_id = extract_scalar(item, str(fields.get("id") or "id"))
                rid_full = raw_id or hashlib.md5((full_url or full_pdf or title).encode()).hexdigest()[:12]
                rid_short = re.sub(r"[^a-zA-Z0-9_-]", "", rid_full)[:16] or hashlib.md5(title.encode()).hexdigest()[:12]
                if rid_short in seen_ids:
                    continue
                seen_ids.add(rid_short)

                raw_date = extract_scalar(item, str(fields.get("pub_date") or ""))
                dm = _ISO_DATE_RE.search(raw_date)
                pub_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}" if dm else raw_date
                authors = extract_string_list(item, str(fields.get("authors") or ""))
                raw_cat = extract_scalar(item, str(fields.get("category") or ""))
                category = raw_cat or (infer_category_fn(title) if infer_category_fn else "Global Economics")
                dl_target = full_pdf or full_url or ""

                reports.append(
                    DiscoveredReport(
                        portal=portal_id,
                        report_id=rid_short,
                        title=title,
                        authors=authors,
                        publication_date=pub_date,
                        category=category,
                        download_url_or_selector=dl_target,
                        extra_metadata={
                            "raw_id": rid_full,
                            "report_url": full_url,
                            "pdf_url": full_pdf,
                            "recipe_endpoint": ep_url,
                        },
                    )
                )
        return reports

    @classmethod
    def _discover_dom_links(
        cls,
        page: Any,
        recipe: PortalRecipe,
        portal_id: str,
        limit: int,
        base_url: str,
        infer_category_fn: Optional[Callable[[str], str]],
    ) -> List[DiscoveredReport]:
        disc = recipe.discovery or {}
        selector = str(disc.get("link_selector") or "a[href]")
        url_include = [str(x).lower() for x in (disc.get("url_include") or []) if str(x).strip()]
        url_exclude = [str(x).lower() for x in (disc.get("url_exclude") or []) if str(x).strip()]
        id_regex_str = str(disc.get("id_regex") or "").strip()
        id_re = re.compile(id_regex_str, re.IGNORECASE) if id_regex_str else None

        try:
            raw_links = page.evaluate(
                """(sel) => Array.from(document.querySelectorAll(sel)).map(a => ({
                    href: a.href || a.getAttribute('href') || '',
                    text: (a.innerText || a.textContent || a.getAttribute('title') || '').trim().replace(/\\s+/g, ' ')
                }))""",
                selector,
            )
        except Exception:
            return []
        if not isinstance(raw_links, list):
            return []

        reports: List[DiscoveredReport] = []
        seen: set[str] = set()
        for item in raw_links:
            if len(reports) >= limit:
                break
            if not isinstance(item, dict):
                continue
            href = str(item.get("href") or "").strip()
            title = str(item.get("text") or "").strip()
            if not href or href.startswith(("javascript:", "mailto:", "#")):
                continue
            if len(title) < 6 or title.upper() in _SKIP_LINK_TITLES:
                continue
            full_url = urljoin(base_url, href)
            low_url = full_url.lower()
            if url_include and not any(tok in low_url for tok in url_include):
                continue
            if url_exclude and any(tok in low_url for tok in url_exclude):
                continue

            rid_full = ""
            if id_re is not None:
                m = id_re.search(full_url)
                if m:
                    rid_full = m.group(m.lastindex or 0)
            if not rid_full:
                rid_full = f"{portal_id}_{hashlib.md5(full_url.encode()).hexdigest()[:10]}"
            rid_short = re.sub(r"[^a-zA-Z0-9_-]", "", rid_full)[:16]
            if rid_short in seen:
                continue
            seen.add(rid_short)

            dm = _ISO_DATE_RE.search(full_url)
            pub_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}" if dm else ""
            category = infer_category_fn(title) if infer_category_fn else "Global Economics"
            reports.append(
                DiscoveredReport(
                    portal=portal_id,
                    report_id=rid_short,
                    title=title,
                    authors=[],
                    publication_date=pub_date,
                    category=category,
                    download_url_or_selector=full_url,
                    extra_metadata={"raw_id": rid_full, "report_url": full_url},
                )
            )
        return reports

    @classmethod
    def resolve_pdf_url(cls, page: Any, recipe: PortalRecipe, report: DiscoveredReport) -> Optional[str]:
        """Resolve the downloadable PDF URL for *report* according to ``recipe.pdf_resolver``."""
        resolver = recipe.pdf_resolver or {}
        strategy = str(resolver.get("strategy") or "direct_field").strip().lower()
        base_url = getattr(page, "url", "") or recipe.research_url
        extra = report.extra_metadata or {}
        raw_id = str(extra.get("raw_id") or extra.get("uuid") or report.report_id or "").strip()

        if strategy == "direct_field":
            cand = str(extra.get("pdf_url") or report.download_url_or_selector or "").strip()
            replace_pair = resolver.get("replace_suffix")
            if cand and isinstance(replace_pair, list) and len(replace_pair) == 2:
                old_suf, new_suf = str(replace_pair[0]), str(replace_pair[1])
                if cand.lower().endswith(old_suf.lower()):
                    cand = cand[: -len(old_suf)] + new_suf
            return urljoin(base_url, cand) if cand else None

        if strategy == "url_template":
            tmpl = str(resolver.get("url_template") or "").strip()
            if not tmpl or not raw_id:
                return None
            return urljoin(base_url, tmpl.format(id=raw_id, report_id=report.report_id))

        if strategy == "json_lookup":
            tmpl = str(resolver.get("lookup_url") or "").strip()
            pdf_path = str(resolver.get("pdf_url_path") or "").strip()
            if not tmpl or not pdf_path or not raw_id:
                return None
            lookup_url = urljoin(base_url, tmpl.format(id=raw_id, report_id=report.report_id))
            try:
                payload = page.evaluate(
                    """async (u) => {
                        const r = await fetch(u, {credentials: 'include'});
                        if (!r.ok) return null;
                        return await r.json();
                    }""",
                    lookup_url,
                )
            except Exception as exc:
                logger.debug("[%s] Recipe PDF lookup failed (%s): %s", recipe.portal, lookup_url, exc)
                return None
            rel_pdf = extract_scalar(payload, pdf_path)
            return urljoin(base_url, rel_pdf) if rel_pdf else None

        return None

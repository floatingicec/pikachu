"""
Base Portal Harvester and DiscoveredReport Data Model.
Provides polymorphic foundation for institutional research harvesters
(JPMM, Citi Velocity, Goldman Sachs Marquee) with rules filtering,
manifest deduplication, and external source audit logging.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import random
import re
import time
import traceback
from typing import Dict, List, Optional, Sequence, Union, Any

from playwright.sync_api import sync_playwright

from src.rag.ingestion.portal_auth import PortalAuthManager
from src.rag.ingestion.rules_engine import HarvesterRulesEngine
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.audit.audit_logger import ExternalSourceAuditLogger

logger = logging.getLogger(__name__)

try:
    from src.core.config import LOGS_DIR as DEFAULT_LOGS_DIR, RAW_RESEARCH_DIR as DEFAULT_RAW_RESEARCH_DIR, resolve_storage_path
except Exception:
    DEFAULT_LOGS_DIR = Path("data/logs")
    DEFAULT_RAW_RESEARCH_DIR = Path("data/raw_research")
    resolve_storage_path = None  # type: ignore[assignment]


def _is_mock_obj(obj: Any) -> bool:
    return type(obj).__module__.startswith("unittest.mock")


def _normalize_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (title or "").lower())


def sample_human_delay(min_sec: float, max_sec: float) -> float:
    """
    Samples a human-like dwell delay strictly within [min_sec, max_sec].
    Uses a right-skewed Beta distribution (mostly brisk skimming, occasionally
    a longer deep-read pause) so consecutive download intervals look organic
    rather than metronomic or uniformly flat.
    """
    lo = max(0.0, float(min_sec))
    hi = max(lo, float(max_sec))
    if hi <= lo:
        return lo
    span = hi - lo
    # 15% chance of a longer "reading a dense report" pause in the upper band
    if random.random() < 0.15:
        u = 0.55 + 0.45 * random.betavariate(2.0, 2.2)
    else:
        u = random.betavariate(2.0, 3.2)
    delay = lo + span * u
    # Sub-second natural jitter, clamped to [lo, hi]
    delay = min(hi, max(lo, delay + random.uniform(-0.4, 0.4)))
    return round(delay, 2)


@dataclass
class DiscoveredReport:
    """Represents a discovered research report publication before ingestion."""
    portal: str
    report_id: str
    title: str
    authors: List[str] = field(default_factory=list)
    publication_date: str = ""
    category: str = ""
    download_url_or_selector: str = ""
    extra_metadata: Dict[str, Any] = field(default_factory=dict)
    from_subscription: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Serializes DiscoveredReport to a dictionary."""
        return asdict(self)


class BasePortalHarvester(ABC):
    """
    Abstract base class for institutional research portal harvesters.
    Encapsulates session authentication checks, navigation, DOM discovery,
    rule-based filtering, deduplication, and PDF acquisition.
    """

    portal_id: str = ""
    portal_name: str = ""
    login_url: str = ""
    research_url: str = ""
    prefer_headed: bool = False

    def __init__(
        self,
        auth_manager: Optional[PortalAuthManager] = None,
        rules_engine: Optional[HarvesterRulesEngine] = None,
        manifest_store: Optional[ManifestStore] = None,
        audit_logger: Optional[ExternalSourceAuditLogger] = None,
        output_dir: Optional[Union[str, Path]] = None,
    ):
        self.auth_manager = auth_manager or PortalAuthManager()
        self.rules_engine = rules_engine or HarvesterRulesEngine()
        self.manifest_store = manifest_store or ManifestStore()
        self.audit_logger = audit_logger if audit_logger is not None else ExternalSourceAuditLogger()
        self._last_run_meta: Dict[str, Any] = {}

        if output_dir:
            self.output_dir = Path(output_dir)
        else:
            cfg_dl = (getattr(self.rules_engine, "browser_config", None) or {}).get("download_dir")
            if cfg_dl and resolve_storage_path is not None:
                base_dir = resolve_storage_path(cfg_dl, default_dir=DEFAULT_RAW_RESEARCH_DIR)
            elif cfg_dl:
                base_dir = Path(cfg_dl)
            else:
                base_dir = DEFAULT_RAW_RESEARCH_DIR
            self.output_dir = base_dir / self.portal_id

        self.output_dir.mkdir(parents=True, exist_ok=True)

    def format_download_path(self, report: DiscoveredReport) -> Path:
        """
        Formats a clean, deterministic filename for downloaded research PDFs:
        `{portal}_{report_id}_{sanitized_title}.pdf`
        """
        clean_title = re.sub(r"[^\w\-_]", "_", report.title)
        clean_title = re.sub(r"_+", "_", clean_title).strip("_")[:60]
        if not clean_title:
            clean_title = "research_report"
        filename = f"{self.portal_id}_{report.report_id}_{clean_title}.pdf"
        return self.output_dir / filename

    @abstractmethod
    def navigate_to_research(self, page: Any) -> bool:
        """
        Navigates to the portal's research publication landing page.
        Returns True if navigation succeeded and session remains valid.
        """
        pass

    @abstractmethod
    def discover_reports(self, page: Any, limit: int = 20) -> List[DiscoveredReport]:
        """
        Scrapes or extracts research report publications from the research feed DOM.
        """
        pass

    @abstractmethod
    def download_report(self, page: Any, report: DiscoveredReport) -> Optional[Path]:
        """
        Triggers PDF download for the specified report and captures it to output_dir.
        Returns the saved Path on success, or None on failure.
        """
        pass

    def search_reports(
        self,
        page: Any,
        queries: Sequence[str],
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """Optional active watchlist search / multi-feed discovery hook overridden by bank adapters."""
        return []

    def build_watchlist_queries(self, max_queries: Optional[int] = None) -> List[str]:
        """Build a compact, deduplicated search query list from this portal's YAML watchlist."""
        try:
            cfg = self.rules_engine.get_portal_config(self.portal_id)
        except Exception:
            cfg = None
        if cfg is None or not getattr(cfg, "enable_watchlist_search", True):
            return []
        cap = max_queries if max_queries is not None else int(getattr(cfg, "max_search_queries", 3) or 3)
        if cap <= 0:
            return []
        keywords = [str(k).strip() for k in (getattr(cfg, "keyword_watchlist", None) or []) if str(k).strip()]
        authors = [str(a).strip() for a in (getattr(cfg, "author_watchlist", None) or []) if str(a).strip()]
        # Interleave keywords and authors so both topics and key strategists are queried
        merged: List[str] = []
        seen: set[str] = set()
        for i in range(max(len(keywords), len(authors))):
            for pool in (keywords, authors):
                if i < len(pool):
                    tok = pool[i]
                    low = tok.lower()
                    if low not in seen:
                        seen.add(low)
                        merged.append(tok)
                        if len(merged) >= cap:
                            return merged
        return merged

    def _capture_drift_diagnostics(
        self,
        page: Any,
        captured_xhrs: List[Dict[str, Any]],
        *,
        debug_root: Optional[Path] = None,
    ) -> Optional[Path]:
        """Save screenshot + XHR/DOM snapshot when an authenticated portal unexpectedly discovers 0 reports."""
        if _is_mock_obj(page):
            return None
        try:
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            base_dir = Path(debug_root) if debug_root else (DEFAULT_LOGS_DIR / "harvester_debug")
            bundle_dir = base_dir / f"{self.portal_id}_drift_{ts}"
            bundle_dir.mkdir(parents=True, exist_ok=True)

            sample_links: List[Dict[str, str]] = []
            try:
                raw_links = page.evaluate(
                    """() => Array.from(document.querySelectorAll("a[href]"))
                        .map(a => ({
                            href: (a.href || a.getAttribute('href') || '').split('?')[0],
                            text: (a.innerText || a.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 100)
                        }))
                        .filter(x => x.text.length >= 6)
                        .slice(0, 35)"""
                )
                if isinstance(raw_links, list):
                    sample_links = raw_links
            except Exception:
                pass

            frames: List[str] = []
            try:
                frames = [str(f.url).split("?")[0] for f in getattr(page, "frames", []) if getattr(f, "url", "")]
            except Exception:
                pass

            title = ""
            try:
                title = page.title() if callable(getattr(page, "title", None)) else ""
            except Exception:
                pass

            shot_file: Optional[str] = None
            if hasattr(page, "screenshot"):
                try:
                    sp = bundle_dir / "page_snapshot.png"
                    page.screenshot(path=str(sp), full_page=False)
                    shot_file = str(sp)
                except Exception:
                    pass

            report_payload = {
                "portal": self.portal_id,
                "portal_name": self.portal_name,
                "captured_at_utc": ts,
                "final_url": str(getattr(page, "url", "") or "").split("?")[0],
                "page_title": title,
                "frames": frames[:15],
                "json_xhr_endpoints": captured_xhrs[:40],
                "sample_links": sample_links,
                "screenshot_path": shot_file,
            }
            (bundle_dir / "drift_report.json").write_text(json.dumps(report_payload, indent=2), encoding="utf-8")
            return bundle_dir
        except Exception as exc:
            logger.debug("[%s] Drift diagnostics capture skipped: %s", self.portal_id, exc)
            return None

    def discover_subscription_reports(
        self,
        page: Any,
        limit: int = 20,
    ) -> List[DiscoveredReport]:
        """
        Optional hook for portals that expose a user subscription / followed-feed API.
        Returns reports explicitly matched to the user's portal subscriptions, marked
        with ``from_subscription=True``. Default no-op returns an empty list.
        """
        return []

    def filter_and_deduplicate(
        self,
        reports: List[DiscoveredReport],
        max_reports: Optional[int] = None
    ) -> List[DiscoveredReport]:
        """
        Evaluates ALL unique non-duplicate candidate reports against ManifestStore deduplication,
        single-stock exclusion, and macro/strategy/AI-5-layer relevance scoring (0-100).
        Ranks approved reports by (relevance_score DESC, publication_date DESC) BEFORE applying
        max_reports so the highest-value macro & AI-cycle reports always win download slots.
        """
        scored_candidates: List[tuple[int, str, int, DiscoveredReport]] = []
        seen_batch_ids: set[str] = set()
        seen_batch_titles: set[str] = set()
        limit = max_reports if (max_reports is not None and max_reports > 0) else None

        for idx, r in enumerate(reports):
            # 0. In-batch deduplication (by report_id and normalized title)
            tkey = _normalize_title_key(r.title)
            if r.report_id in seen_batch_ids or (len(tkey) >= 12 and tkey in seen_batch_titles):
                continue

            # 1. Deduplication check against manifest store
            if self.manifest_store.is_duplicate(self.portal_id, r.report_id):
                logger.debug(f"[{self.portal_id}] Skipping duplicate report {r.report_id}: {r.title}")
                continue

            # Extract optional tags & summary metadata
            extra = r.extra_metadata if isinstance(r.extra_metadata, dict) else {}
            raw_tags = extra.get("tags") or extra.get("topics") or extra.get("keywords") or []
            if isinstance(raw_tags, list):
                tag_list = [
                    str(t.get("name") if isinstance(t, dict) else t).strip()
                    for t in raw_tags
                    if t
                ]
            elif isinstance(raw_tags, str) and raw_tags.strip():
                tag_list = [t.strip() for t in re.split(r"[,;|]", raw_tags) if t.strip()]
            else:
                tag_list = []
            summary_txt = str(
                extra.get("summary")
                or extra.get("abstract")
                or extra.get("description")
                or extra.get("subtitle")
                or ""
            ).strip()[:600]
            from_sub = bool(getattr(r, "from_subscription", False))

            # 2. Rule & Relevance Gate evaluation (both regular and subscribed feeds obey lookback + single-stock + min_relevance_score)
            try:
                should_harvest = self.rules_engine.should_harvest(
                    portal=self.portal_id,
                    title=r.title,
                    authors=r.authors,
                    category=r.category,
                    pub_date=r.publication_date,
                    tags=tag_list or None,
                    summary=summary_txt,
                    from_subscription=from_sub,
                )
            except TypeError:
                if from_sub:
                    should_harvest = (
                        self.rules_engine.is_within_lookback(portal=self.portal_id, pub_date=r.publication_date)
                        if hasattr(self.rules_engine, "is_within_lookback")
                        else True
                    )
                else:
                    should_harvest = self.rules_engine.should_harvest(
                        portal=self.portal_id,
                        title=r.title,
                        authors=r.authors,
                        category=r.category,
                        pub_date=r.publication_date,
                    )

            if not should_harvest:
                logger.debug(f"[{self.portal_id}] Report {r.report_id} rejected by rules/relevance gate: {r.title}")
                continue

            # 3. Compute 0-100 relevance score for top-K prioritization
            rel_score = 60
            rel_reasons: List[str] = []
            if hasattr(self.rules_engine, "score_report"):
                try:
                    rel_score, rel_reasons = self.rules_engine.score_report(
                        portal=self.portal_id,
                        title=r.title,
                        authors=r.authors,
                        category=r.category,
                        tags=tag_list or None,
                        summary=summary_txt,
                        from_subscription=from_sub,
                    )
                except Exception:
                    pass
            if isinstance(r.extra_metadata, dict):
                r.extra_metadata["relevance_score"] = rel_score
                r.extra_metadata["relevance_reasons"] = rel_reasons

            seen_batch_ids.add(r.report_id)
            if len(tkey) >= 12:
                seen_batch_titles.add(tkey)
            pub_key = str(r.publication_date or "")
            scored_candidates.append((rel_score, pub_key, -idx, r))

        # Rank highest relevance first, breaking ties by newest publication date then feed order
        scored_candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        passed = [item[3] for item in scored_candidates]
        if limit is not None:
            passed = passed[:limit]
        return passed

    def harvest_new_reports(
        self,
        max_reports: Optional[int] = None,
        headless: bool = True,
        browser_choice: str = "chrome",
        page: Optional[Any] = None,
    ) -> List[Path]:
        """
        Executes end-to-end harvest workflow:
        1. Validates active session via auth_manager; gracefully abstains if expired/missing.
        2. Navigates to research feed in browser session (or supplied mock page).
        3. Discovers published reports.
        4. Deduplicates against manifest and filters against rules.
        5. Downloads approved PDFs, hashes content, and registers in manifest.
        6. Emits audit telemetry for all network and download actions.
        """
        start_time = time.time()
        self._last_run_meta = {
            "outcome": "SUCCESS",
            "discovered": 0,
            "watchlist_discovered": 0,
            "subscription_discovered": 0,
            "filtered": 0,
            "downloaded": 0,
            "failed_downloads": 0,
            "skipped_sha256_duplicates": 0,
            "drift_artifact_dir": None,
            "error": None,
        }

        # 1. Pre-flight session check
        session_status = self.auth_manager.check_session_status(self.portal_id)
        status_str = session_status.get("status", "NOT_CONFIGURED")
        if status_str != "ACTIVE":
            latency = (time.time() - start_time) * 1000.0
            err = f"Session status is {status_str}. Interactive login required."
            self._last_run_meta.update({"outcome": "ABSTAIN", "error": err})
            logger.warning(f"[{self.portal_id}] Cannot harvest: session is {status_str}.")
            if self.audit_logger:
                self.audit_logger.log_event(
                    source_id=self.portal_id,
                    source_name=self.portal_name,
                    action_type="HARVEST",
                    status="ABSTAIN",
                    latency_ms=latency,
                    endpoint_or_url=self.research_url,
                    request_details={
                        "headless": headless,
                        "browser_choice": browser_choice,
                        "max_reports": max_reports,
                    },
                    response_details={"session_status": session_status},
                    error_message=err,
                )
            return []

        def _execute_harvest(active_page: Any) -> List[Path]:
            # Attach lightweight JSON XHR monitor on real Playwright pages for drift diagnostics
            captured_xhrs: List[Dict[str, Any]] = []
            seen_xhr_urls: set[str] = set()
            if not _is_mock_obj(active_page) and hasattr(active_page, "on"):
                def _on_xhr_resp(resp: Any) -> None:
                    try:
                        r_url = getattr(resp, "url", "") or ""
                        headers = getattr(resp, "headers", None) or {}
                        ctype = str(headers.get("content-type", "")).lower()
                        if "json" in ctype or ".pdf" in r_url.lower():
                            clean_u = r_url.split("?")[0]
                            if clean_u not in seen_xhr_urls and len(captured_xhrs) < 40:
                                seen_xhr_urls.add(clean_u)
                                captured_xhrs.append({
                                    "url": clean_u,
                                    "status": getattr(resp, "status", 0),
                                    "content_type": ctype[:50],
                                })
                    except Exception:
                        pass
                try:
                    active_page.on("response", _on_xhr_resp)
                except Exception:
                    pass

            # Navigate to research
            nav_ok = self.navigate_to_research(active_page)
            if not nav_ok:
                err = "Failed to navigate to research feed or unauthenticated redirect detected."
                self._last_run_meta.update({"outcome": "NAV_FAILED", "error": err})
                logger.warning(f"[{self.portal_id}] Navigation to research portal failed.")
                if self.audit_logger:
                    self.audit_logger.log_event(
                        source_id=self.portal_id,
                        source_name=self.portal_name,
                        action_type="NAVIGATE",
                        status="FAILURE",
                        latency_ms=(time.time() - start_time) * 1000.0,
                        endpoint_or_url=self.research_url,
                        error_message=err,
                    )
                return []

            # Discover (keep a floor of 25 so small max_reports skips past prior duplicates)
            fetch_limit = max(max_reports * 5, 25) if max_reports else 30
            discovered = self.discover_reports(active_page, limit=fetch_limit)
            by_id: Dict[str, DiscoveredReport] = {r.report_id: r for r in discovered}
            by_title: Dict[str, DiscoveredReport] = {}
            for r in discovered:
                tk = _normalize_title_key(r.title)
                if len(tk) >= 12 and tk not in by_title:
                    by_title[tk] = r

            # Merge portal subscription list reports into scope (deduped by report_id + title)
            try:
                sub_reports = self.discover_subscription_reports(active_page, limit=fetch_limit) or []
                sub_added = 0
                for srep in sub_reports:
                    srep.from_subscription = True
                    tk = _normalize_title_key(srep.title)
                    existing = by_id.get(srep.report_id) or (by_title.get(tk) if len(tk) >= 12 else None)
                    if existing is not None:
                        existing.from_subscription = True
                        continue
                    by_id[srep.report_id] = srep
                    if len(tk) >= 12:
                        by_title[tk] = srep
                    discovered.append(srep)
                    sub_added += 1
                self._last_run_meta["subscription_discovered"] = sub_added
                if sub_reports:
                    logger.info(
                        f"[{self.portal_id}] Subscription list yielded {len(sub_reports)} reports "
                        f"({sub_added} net new after dedup)."
                    )
            except Exception as sub_exc:
                logger.debug(f"[{self.portal_id}] Subscription list discovery skipped: {sub_exc}")

            # Optional Active Watchlist Search (fills beyond homepage when fewer than desired reports found)
            target_cap = max_reports if (max_reports is not None and max_reports > 0) else 20
            prelim_filtered = self.filter_and_deduplicate(discovered, max_reports=max_reports)
            if len(prelim_filtered) < target_cap:
                queries = self.build_watchlist_queries()
                pcfg_search = self.rules_engine.get_portal_config(self.portal_id)
                search_enabled = bool(getattr(pcfg_search, "enable_watchlist_search", True)) if pcfg_search else True
                has_extra_urls = bool(getattr(pcfg_search, "extra_research_urls", None)) if pcfg_search else False
                if search_enabled and (queries or has_extra_urls):
                    try:
                        extra = self.search_reports(active_page, queries=queries, limit=fetch_limit) or []
                        added = 0
                        for rep in extra:
                            tk = _normalize_title_key(rep.title)
                            if rep.report_id in by_id or (len(tk) >= 12 and tk in by_title):
                                continue
                            by_id[rep.report_id] = rep
                            if len(tk) >= 12:
                                by_title[tk] = rep
                            discovered.append(rep)
                            added += 1
                        self._last_run_meta["watchlist_discovered"] = added
                        if added:
                            logger.info(f"[{self.portal_id}] Active watchlist search added {added} extra candidate reports.")
                    except Exception as search_exc:
                        logger.debug(f"[{self.portal_id}] Active watchlist search skipped: {search_exc}")

            self._last_run_meta["discovered"] = len(discovered)
            logger.info(f"[{self.portal_id}] Discovered {len(discovered)} candidate reports.")

            # Emit SELECTOR_DRIFT alert & debug bundle if authenticated page yielded 0 candidates
            if len(discovered) == 0:
                drift_dir = self._capture_drift_diagnostics(active_page, captured_xhrs)
                self._last_run_meta["drift_artifact_dir"] = str(drift_dir) if drift_dir else None
                self._last_run_meta["outcome"] = "EMPTY"
                logger.warning(
                    f"[{self.portal_id}] Authenticated page returned 0 reports (possible SELECTOR_DRIFT; bundle={drift_dir})."
                )
                if self.audit_logger:
                    self.audit_logger.log_event(
                        source_id=self.portal_id,
                        source_name=self.portal_name,
                        action_type="SELECTOR_DRIFT",
                        status="WARNING",
                        latency_ms=(time.time() - start_time) * 1000.0,
                        endpoint_or_url=str(getattr(active_page, "url", "") or self.research_url),
                        response_details={
                            "discovered": 0,
                            "xhr_count": len(captured_xhrs),
                            "drift_artifact_dir": str(drift_dir) if drift_dir else None,
                        },
                        artifacts_generated=[str(drift_dir)] if drift_dir else [],
                        error_message="Authenticated portal returned 0 candidate reports; inspect drift bundle or run scripts/inspect_portal_ui.py.",
                    )
                return []

            # Filter and Deduplicate
            filtered = self.filter_and_deduplicate(discovered, max_reports=max_reports)
            self._last_run_meta["filtered"] = len(filtered)
            logger.info(f"[{self.portal_id}] {len(filtered)} reports approved for download.")

            # Query pacing configuration
            pcfg = self.rules_engine.get_portal_config(self.portal_id)
            min_sec = float(getattr(pcfg, "min_download_interval_sec", 35.0)) if pcfg else 35.0
            max_sec = float(getattr(pcfg, "max_download_interval_sec", 180.0)) if pcfg else 180.0

            # Download and register
            successful_paths: List[Path] = []
            is_live_browser = not _is_mock_obj(active_page) and page is None
            for idx, r in enumerate(filtered):
                # Short natural "glance at page" pause before first download on real browsers
                if idx == 0 and is_live_browser and max_sec > 0:
                    init_pause = sample_human_delay(2.5, min(6.5, max(2.5, min_sec)))
                    logger.debug(f"[{self.portal_id}] Initial human glance pause: {init_pause:.1f}s")
                    time.sleep(init_pause)

                # Apply human-like randomized pacing delay between consecutive downloads
                if idx > 0 and max_sec > 0:
                    pacing_sec = sample_human_delay(min_sec, max(min_sec, max_sec))
                    logger.info(f"[{self.portal_id}] Human-like pacing: waiting {pacing_sec:.1f}s before downloading next report...")
                    if is_live_browser and hasattr(active_page, "evaluate"):
                        try:
                            scroll_delta = random.randint(120, 480) * random.choice((-1, 1))
                            active_page.evaluate("(dy) => { try { window.scrollBy({top: dy, behavior: 'smooth'}); } catch(e) {} }", scroll_delta)
                        except Exception:
                            pass
                    if self.audit_logger:
                        self.audit_logger.log_event(
                            source_id=self.portal_id,
                            source_name=self.portal_name,
                            action_type="PACING_WAIT",
                            status="SUCCESS",
                            latency_ms=pacing_sec * 1000.0,
                            endpoint_or_url=r.download_url_or_selector,
                            request_details={"report_id": r.report_id, "pacing_sec": pacing_sec},
                        )
                    time.sleep(pacing_sec)

                t0 = time.time()
                try:
                    saved_path = self.download_report(active_page, r)
                    dl_latency = (time.time() - t0) * 1000.0
                    if saved_path and saved_path.exists():
                        sha256 = self.manifest_store.compute_sha256(saved_path)
                        # Post-download content-hash deduplication (guards re-issued IDs)
                        if self.manifest_store.is_duplicate(self.portal_id, r.report_id, sha256=sha256):
                            self._last_run_meta["skipped_sha256_duplicates"] += 1
                            logger.info(
                                "[%s] Skipping content-duplicate PDF for %s (sha256=%s...)",
                                self.portal_id, r.report_id, sha256[:12],
                            )
                            try:
                                saved_path.unlink(missing_ok=True)
                            except OSError:
                                pass
                            continue
                        file_size = saved_path.stat().st_size
                        self.manifest_store.record_download(
                            portal=self.portal_id,
                            report_id=r.report_id,
                            title=r.title,
                            authors=r.authors,
                            pub_date=r.publication_date,
                            file_path=str(saved_path),
                            sha256=sha256,
                            file_size=file_size,
                        )
                        if self.audit_logger:
                            self.audit_logger.log_event(
                                source_id=self.portal_id,
                                source_name=self.portal_name,
                                action_type="REPORT_DOWNLOAD",
                                status="SUCCESS",
                                latency_ms=dl_latency,
                                endpoint_or_url=r.download_url_or_selector,
                                request_details={"report_id": r.report_id, "title": r.title, "authors": r.authors},
                                response_details={"sha256": sha256, "file_size": file_size},
                                artifacts_generated=[str(saved_path)],
                            )
                        successful_paths.append(saved_path)
                    else:
                        self._last_run_meta["failed_downloads"] += 1
                        if self.audit_logger:
                            self.audit_logger.log_event(
                                source_id=self.portal_id,
                                source_name=self.portal_name,
                                action_type="REPORT_DOWNLOAD",
                                status="FAILURE",
                                latency_ms=dl_latency,
                                endpoint_or_url=r.download_url_or_selector,
                                request_details={"report_id": r.report_id, "title": r.title},
                                error_message="Download operation yielded no file on disk.",
                            )
                except Exception as exc:
                    dl_latency = (time.time() - t0) * 1000.0
                    self._last_run_meta["failed_downloads"] += 1
                    logger.error(f"[{self.portal_id}] Download failed for report {r.report_id}: {exc}")
                    if self.audit_logger:
                        self.audit_logger.log_event(
                            source_id=self.portal_id,
                            source_name=self.portal_name,
                            action_type="REPORT_DOWNLOAD",
                            status="FAILURE",
                            latency_ms=dl_latency,
                            endpoint_or_url=r.download_url_or_selector,
                            request_details={"report_id": r.report_id, "title": r.title},
                            error_message=str(exc),
                            stack_trace=traceback.format_exc(),
                        )

            self._last_run_meta["downloaded"] = len(successful_paths)
            if len(discovered) == 0:
                self._last_run_meta["outcome"] = "EMPTY"
            else:
                self._last_run_meta["outcome"] = "SUCCESS"
            return successful_paths

        # If page is directly supplied (e.g. mock fixture in unit tests)
        if page is not None:
            try:
                return _execute_harvest(page)
            except Exception as exc:
                self._last_run_meta.update({"outcome": "FAILED", "error": str(exc)})
                logger.error(f"[{self.portal_id}] Harvest run failed on provided page: {exc}")
                if self.audit_logger:
                    self.audit_logger.log_event(
                        source_id=self.portal_id,
                        source_name=self.portal_name,
                        action_type="HARVEST",
                        status="FAILURE",
                        latency_ms=(time.time() - start_time) * 1000.0,
                        endpoint_or_url=self.research_url,
                        error_message=str(exc),
                        stack_trace=traceback.format_exc(),
                    )
                return []

        # Real Playwright execution
        effective_headless = False if self.prefer_headed else headless
        try:
            with sync_playwright() as p:
                context, is_auth = self.auth_manager.get_authenticated_context(
                    p,
                    portal=self.portal_id,
                    headless=effective_headless,
                    browser_choice=browser_choice,
                )
                browser = getattr(context, "browser", None)
                try:
                    if not is_auth:
                        err = "Authenticated context check failed during browser launch."
                        self._last_run_meta.update({"outcome": "ABSTAIN", "error": err})
                        logger.warning(f"[{self.portal_id}] Authenticated context acquisition returned unauthenticated.")
                        if self.audit_logger:
                            self.audit_logger.log_event(
                                source_id=self.portal_id,
                                source_name=self.portal_name,
                                action_type="HARVEST",
                                status="ABSTAIN",
                                latency_ms=(time.time() - start_time) * 1000.0,
                                endpoint_or_url=self.research_url,
                                error_message=err,
                            )
                        return []

                    active_page = context.new_page()
                    return _execute_harvest(active_page)
                finally:
                    try:
                        context.close()
                    except Exception:
                        pass
                    if browser is not None:
                        try:
                            browser.close()
                        except Exception:
                            pass
        except Exception as exc:
            self._last_run_meta.update({"outcome": "FAILED", "error": str(exc)})
            logger.error(f"[{self.portal_id}] Harvester execution failed: {exc}")
            if self.audit_logger:
                self.audit_logger.log_event(
                    source_id=self.portal_id,
                    source_name=self.portal_name,
                    action_type="HARVEST",
                    status="FAILURE",
                    latency_ms=(time.time() - start_time) * 1000.0,
                    endpoint_or_url=self.research_url,
                    error_message=str(exc),
                    stack_trace=traceback.format_exc(),
                )
            return []

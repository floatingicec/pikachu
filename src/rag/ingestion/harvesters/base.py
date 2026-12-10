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
from typing import Dict, List, Optional, Union, Any

from playwright.sync_api import sync_playwright

from src.rag.ingestion.portal_auth import PortalAuthManager
from src.rag.ingestion.rules_engine import HarvesterRulesEngine
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.audit.audit_logger import ExternalSourceAuditLogger

logger = logging.getLogger(__name__)

DEFAULT_RAW_RESEARCH_DIR = Path("data/raw_research")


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
        self.audit_logger = audit_logger or ExternalSourceAuditLogger()

        if output_dir:
            self.output_dir = Path(output_dir)
        else:
            self.output_dir = DEFAULT_RAW_RESEARCH_DIR / self.portal_id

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

    def filter_and_deduplicate(
        self,
        reports: List[DiscoveredReport],
        max_reports: Optional[int] = None
    ) -> List[DiscoveredReport]:
        """
        Evaluates candidate reports against ManifestStore deduplication and HarvesterRulesEngine criteria.
        Filters out already downloaded reports and publications not matching author/keyword/category watchlists.
        Respects max_reports cap if specified.
        """
        passed: List[DiscoveredReport] = []
        limit = max_reports if (max_reports is not None and max_reports > 0) else None

        for r in reports:
            if limit is not None and len(passed) >= limit:
                break

            # 1. Deduplication check against manifest store
            if self.manifest_store.is_duplicate(self.portal_id, r.report_id):
                logger.debug(f"[{self.portal_id}] Skipping duplicate report {r.report_id}: {r.title}")
                continue

            # 2. Rule evaluation (author watchlist, keyword watchlist, category, lookback)
            should_harvest = self.rules_engine.should_harvest(
                portal=self.portal_id,
                title=r.title,
                authors=r.authors,
                category=r.category,
                pub_date=r.publication_date,
            )
            if not should_harvest:
                logger.debug(f"[{self.portal_id}] Report {r.report_id} did not match harvest rules: {r.title}")
                continue

            passed.append(r)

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

        # 1. Pre-flight session check
        session_status = self.auth_manager.check_session_status(self.portal_id)
        status_str = session_status.get("status", "NOT_CONFIGURED")
        if status_str != "ACTIVE":
            latency = (time.time() - start_time) * 1000.0
            logger.warning(f"[{self.portal_id}] Cannot harvest: session is {status_str}.")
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
                error_message=f"Session status is {status_str}. Interactive login required.",
            )
            return []

        def _execute_harvest(active_page: Any) -> List[Path]:
            # Navigate to research
            nav_ok = self.navigate_to_research(active_page)
            if not nav_ok:
                logger.warning(f"[{self.portal_id}] Navigation to research portal failed.")
                self.audit_logger.log_event(
                    source_id=self.portal_id,
                    source_name=self.portal_name,
                    action_type="NAVIGATE",
                    status="FAILURE",
                    latency_ms=(time.time() - start_time) * 1000.0,
                    endpoint_or_url=self.research_url,
                    error_message="Failed to navigate to research feed or unauthenticated redirect detected.",
                )
                return []

            # Discover (keep a floor of 25 so small max_reports skips past prior duplicates)
            fetch_limit = max(max_reports * 5, 25) if max_reports else 30
            discovered = self.discover_reports(active_page, limit=fetch_limit)
            logger.info(f"[{self.portal_id}] Discovered {len(discovered)} candidate reports.")

            # Filter and Deduplicate
            filtered = self.filter_and_deduplicate(discovered, max_reports=max_reports)
            logger.info(f"[{self.portal_id}] {len(filtered)} reports approved for download.")

            # Query pacing configuration
            pcfg = self.rules_engine.get_portal_config(self.portal_id)
            min_sec = float(getattr(pcfg, "min_download_interval_sec", 35.0)) if pcfg else 35.0
            max_sec = float(getattr(pcfg, "max_download_interval_sec", 180.0)) if pcfg else 180.0

            # Download and register
            successful_paths: List[Path] = []
            for idx, r in enumerate(filtered):
                # Apply human-like randomized pacing delay between consecutive downloads
                if idx > 0 and max_sec > 0:
                    pacing_sec = random.uniform(min_sec, max(min_sec, max_sec))
                    logger.info(f"[{self.portal_id}] Human-like pacing: waiting {pacing_sec:.1f}s before downloading next report...")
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
                    logger.error(f"[{self.portal_id}] Download failed for report {r.report_id}: {exc}")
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

            return successful_paths

        # If page is directly supplied (e.g. mock fixture in unit tests)
        if page is not None:
            try:
                return _execute_harvest(page)
            except Exception as exc:
                logger.error(f"[{self.portal_id}] Harvest run failed on provided page: {exc}")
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
                if not is_auth:
                    logger.warning(f"[{self.portal_id}] Authenticated context acquisition returned unauthenticated.")
                    self.audit_logger.log_event(
                        source_id=self.portal_id,
                        source_name=self.portal_name,
                        action_type="HARVEST",
                        status="ABSTAIN",
                        latency_ms=(time.time() - start_time) * 1000.0,
                        endpoint_or_url=self.research_url,
                        error_message="Authenticated context check failed during browser launch.",
                    )
                    return []

                active_page = context.new_page()
                try:
                    return _execute_harvest(active_page)
                finally:
                    try:
                        context.close()
                    except Exception:
                        pass
        except Exception as exc:
            logger.error(f"[{self.portal_id}] Harvester execution failed: {exc}")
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

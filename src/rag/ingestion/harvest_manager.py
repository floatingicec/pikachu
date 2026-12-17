"""
Institutional Research Harvest Manager.
Orchestrates multi-dealer research harvesters (JPMM, Citi Velocity, GS Marquee,
BNP Paribas Markets 360, Deutsche Bank Research, Morgan Stanley Matrix)
and manages automated ingestion into the RAG pipeline with end-to-end trace propagation.
"""

import logging
from pathlib import Path
import time
from typing import Dict, List, Optional, Union, Any, TYPE_CHECKING

if TYPE_CHECKING:
    from src.rag.pipeline import RAGPipeline

from src.rag.tracing.tracer import RAGTracer, RAGJobTrace
from src.rag.audit.audit_logger import ExternalSourceAuditLogger
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.ingestion.rules_engine import HarvesterRulesEngine
from src.rag.ingestion.portal_auth import PortalAuthManager
from src.rag.ingestion.harvesters import get_harvester, BasePortalHarvester
from src.rag.ingestion.harvesters.base import sample_human_delay

logger = logging.getLogger(__name__)


class HarvestManager:
    """
    Central orchestrator for sell-side institutional research harvesting.
    Coordinates session state checks, rule evaluation, PDF downloads, deduplication,
    and automatic downstream RAG pipeline ingestion with telemetry.
    """

    def __init__(
        self,
        auth_manager: Optional[PortalAuthManager] = None,
        rules_engine: Optional[HarvesterRulesEngine] = None,
        manifest_store: Optional[ManifestStore] = None,
        audit_logger: Optional[ExternalSourceAuditLogger] = None,
        tracer: Optional[RAGTracer] = None,
        pipeline: Optional[Any] = None,
        harvester_factory: Optional[Any] = None,
    ):
        self.auth_manager = auth_manager or PortalAuthManager()
        self.rules_engine = rules_engine or HarvesterRulesEngine()
        self.manifest_store = manifest_store or ManifestStore()
        self.audit_logger = audit_logger or ExternalSourceAuditLogger()
        self.tracer = tracer or RAGTracer()
        if pipeline is not None:
            self.pipeline = pipeline
        else:
            from src.rag.pipeline import RAGPipeline
            self.pipeline = RAGPipeline(tracer=self.tracer)
        self.harvester_factory = harvester_factory or get_harvester

    def run_harvest(
        self,
        portal: str,
        auto_ingest: bool = True,
        max_reports: Optional[int] = None,
        headless: bool = True,
        browser_choice: str = "chrome",
        page: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Runs research harvester for a specific institutional dealer portal.
        Optionally triggers immediate RAG pipeline ingestion on downloaded PDFs.
        Returns execution status, counts, downloaded files, trace_id, and any error message.
        """
        canonical_portal = self.rules_engine.normalize_portal_name(portal)

        # 1. Resolve harvester instance
        try:
            harvester: BasePortalHarvester = self.harvester_factory(
                canonical_portal,
                auth_manager=self.auth_manager,
                rules_engine=self.rules_engine,
                manifest_store=self.manifest_store,
                audit_logger=self.audit_logger,
            )
        except Exception as exc:
            logger.error(f"Failed to resolve harvester for portal '{portal}': {exc}")
            return {
                "portal": portal,
                "status": "FAILED",
                "downloaded_count": 0,
                "downloaded_files": [],
                "ingested_count": 0,
                "trace_id": None,
                "error": str(exc),
            }

        # 2. Execute harvester with top-level job trace
        downloaded_paths: List[Path] = []
        ingested_count = 0
        error_msg: Optional[str] = None

        with self.tracer.start_job(
            job_type="HARVEST",
            source=canonical_portal,
            initiator="SYSTEM",
        ) as job:
            try:
                # Wrap network acquisition in a dedicated trace span
                with self.tracer.span(
                    "source_acquisition",
                    input_data={
                        "portal": canonical_portal,
                        "max_reports": max_reports,
                        "headless": headless,
                        "browser_choice": browser_choice,
                    },
                    parent_job=job,
                ) as acq_span:
                    downloaded_paths = harvester.harvest_new_reports(
                        max_reports=max_reports,
                        headless=headless,
                        browser_choice=browser_choice,
                        page=page,
                    )
                    run_meta = dict(getattr(harvester, "_last_run_meta", None) or {})
                    acq_span.output_summary = {
                        "outcome": run_meta.get("outcome", "SUCCESS"),
                        "discovered": run_meta.get("discovered", 0),
                        "watchlist_discovered": run_meta.get("watchlist_discovered", 0),
                        "filtered": run_meta.get("filtered", 0),
                        "downloaded_count": len(downloaded_paths),
                        "failed_downloads": run_meta.get("failed_downloads", 0),
                        "drift_artifact_dir": run_meta.get("drift_artifact_dir"),
                        "downloaded_files": [str(p) for p in downloaded_paths],
                    }
                    if run_meta.get("error") and not error_msg:
                        error_msg = str(run_meta["error"])
                    if run_meta.get("outcome") in ("NAV_FAILED", "FAILED"):
                        job.status = "FAILED"
                    elif run_meta.get("outcome") == "ABSTAIN":
                        job.status = "ABSTAIN"

                job.artifacts_created.extend([str(p) for p in downloaded_paths])

                # 3. Auto-ingest into RAG Pipeline with child spans
                if auto_ingest and downloaded_paths:
                    manifest_by_name: Dict[str, Dict[str, Any]] = {}
                    try:
                        for rep in self.manifest_store.get_all_reports():
                            fp = rep.get("file_path") or ""
                            if fp:
                                manifest_by_name[Path(fp).name] = rep
                    except Exception:
                        manifest_by_name = {}

                    for pdf_path in downloaded_paths:
                        try:
                            rep_meta = manifest_by_name.get(Path(pdf_path).name) or {}
                            ingest_res = self.pipeline.ingest_pdf(
                                pdf_path=pdf_path,
                                tracer=self.tracer,
                                trace=job,
                                source_override=canonical_portal,
                                publication_date_override=rep_meta.get("pub_date"),
                            )
                            ingested_count += 1
                            sidecar_path = ingest_res.get("sidecar_path")
                            if sidecar_path and sidecar_path not in job.artifacts_created:
                                job.artifacts_created.append(sidecar_path)
                        except Exception as ingest_err:
                            logger.error(f"Failed to auto-ingest {pdf_path}: {ingest_err}")
                            error_msg = str(ingest_err)

            except Exception as exc:
                logger.error(f"Harvest execution error for portal {portal}: {exc}")
                job.status = "FAILED"
                error_msg = str(exc)

            run_meta = dict(getattr(harvester, "_last_run_meta", None) or {})
            outcome = run_meta.get("outcome")
            if job.status == "ABSTAIN" or outcome == "ABSTAIN":
                final_status = "ABSTAIN"
            elif job.status == "FAILED" or error_msg is not None:
                final_status = "PARTIAL" if (ingested_count > 0 or len(downloaded_paths) > 0) else "FAILED"
            else:
                final_status = "SUCCESS"

            return {
                "portal": canonical_portal,
                "status": final_status,
                "outcome": outcome or final_status,
                "discovered_count": int(run_meta.get("discovered", 0)),
                "watchlist_discovered": int(run_meta.get("watchlist_discovered", 0)),
                "filtered_count": int(run_meta.get("filtered", 0)),
                "downloaded_count": len(downloaded_paths),
                "downloaded_files": [str(p) for p in downloaded_paths],
                "ingested_count": ingested_count,
                "failed_downloads": int(run_meta.get("failed_downloads", 0)),
                "drift_artifact_dir": run_meta.get("drift_artifact_dir"),
                "trace_id": job.trace_id,
                "error": error_msg,
            }

    def run_all(
        self,
        auto_ingest: bool = True,
        max_reports_per_portal: Optional[int] = None,
        headless: bool = True,
        browser_choice: str = "chrome",
        page_map: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Runs harvesters sequentially across all enabled portals in HarvesterRulesEngine.
        Aggregates results and returns a consolidated summary report with overall trace_id.
        """
        enabled = self.rules_engine.list_enabled_portals()
        portals_to_run = enabled if enabled else ["jpmm", "citi", "gs", "bnp", "db", "ms"]

        with self.tracer.start_job(
            job_type="HARVEST_ALL",
            source="all",
            initiator="SYSTEM",
        ) as overall_job:
            portal_results: Dict[str, Dict[str, Any]] = {}
            prev_ran_browser = False
            for portal in portals_to_run:
                page = (page_map or {}).get(portal)
                # Human-like pause between switching institutional portals during live fleet runs
                if prev_ran_browser and page is None and page_map is None:
                    inter_portal_sec = sample_human_delay(8.0, 22.0)
                    logger.info(f"[fleet] Human-like portal switch pause: waiting {inter_portal_sec:.1f}s before {portal}...")
                    time.sleep(inter_portal_sec)
                res = self.run_harvest(
                    portal=portal,
                    auto_ingest=auto_ingest,
                    max_reports=max_reports_per_portal,
                    headless=headless,
                    browser_choice=browser_choice,
                    page=page,
                )
                portal_results[portal] = res
                prev_ran_browser = res.get("status") != "ABSTAIN"
                if res.get("downloaded_files"):
                    overall_job.artifacts_created.extend(res["downloaded_files"])

            total_disc = sum(r.get("discovered_count", 0) for r in portal_results.values())
            total_dl = sum(r.get("downloaded_count", 0) for r in portal_results.values())
            total_ing = sum(r.get("ingested_count", 0) for r in portal_results.values())
            all_succeeded = all(r.get("status") == "SUCCESS" for r in portal_results.values())
            any_succeeded = any(r.get("status") in ("SUCCESS", "PARTIAL") for r in portal_results.values())

            if all_succeeded:
                overall_status = "SUCCESS"
            elif any_succeeded:
                overall_status = "PARTIAL"
            else:
                overall_status = "FAILED"

            overall_job.status = overall_status
            with self.tracer.span(
                "fleet_summary",
                input_data={"portals": list(portals_to_run)},
                parent_job=overall_job,
            ) as summary_span:
                summary_span.output_summary = {
                    "total_discovered": total_disc,
                    "total_downloaded": total_dl,
                    "total_ingested": total_ing,
                    "portals": {
                        pid: {
                            "status": r.get("status", "UNKNOWN"),
                            "discovered": int(r.get("discovered_count", 0)),
                            "downloaded": int(r.get("downloaded_count", 0)),
                            "ingested": int(r.get("ingested_count", 0)),
                        }
                        for pid, r in portal_results.items()
                    },
                }

            return {
                "trace_id": overall_job.trace_id,
                "status": overall_status,
                "portals": portal_results,
                "results": portal_results,
                "total_discovered": total_disc,
                "total_downloaded": total_dl,
                "total_ingested": total_ing,
            }

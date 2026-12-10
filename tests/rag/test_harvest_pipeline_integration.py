"""
Integration Tests for HarvestManager and Ingestion Pipeline Auto-Trigger with Trace Propagation.
Tests end-to-end flow:
1. HarvestManager runs harvester, capturing research PDF.
2. Manifest store is updated with download records.
3. External source audit logger records download events.
4. RAGPipeline.ingest_pdf is auto-triggered.
5. Child spans (document_parsing, schema_extraction, trade_normalization,
   vector_embedding_indexing, sidecar_generation) are attached to job trace.
6. Sidecar JSON has trace_id injected.
7. CLI argument parsers for auth.py and harvest.py.
8. Non-breaking backwards compatibility of RAGPipeline.ingest_pdf.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, List, Optional, Dict
from unittest.mock import MagicMock, patch
import pytest

from src.rag.tracing.tracer import RAGTracer, RAGJobTrace
from src.rag.audit.audit_logger import ExternalSourceAuditLogger
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.ingestion.rules_engine import HarvesterRulesEngine
from src.rag.ingestion.portal_auth import PortalAuthManager
from src.rag.pipeline import RAGPipeline
from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport

# These will fail to import until implemented in Step 3
from src.rag.ingestion.harvest_manager import HarvestManager
from src.rag.ingestion import auth as auth_cli
from src.rag.ingestion import harvest as harvest_cli


def _create_sample_pdf(file_path: Path, text: str = "US Economic Research FOMC Preview"):
    """Helper to create a valid minimal PDF file for testing without external deps."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_bytes = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj 3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R/Resources<<>>>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000052 00000 n \n0000000108 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n185\n%%EOF\n"
    file_path.write_bytes(pdf_bytes)


class MockTestHarvester(BasePortalHarvester):
    """Concrete mock harvester for integration testing."""
    portal_id = "jpmm"
    portal_name = "J.P. Morgan Markets"
    login_url = "https://jpmm.com"
    research_url = "https://markets.jpmorgan.com/research"

    def __init__(self, sample_pdf_content: bytes = b"%PDF-1.4 test", **kwargs):
        super().__init__(**kwargs)
        self.sample_pdf_content = sample_pdf_content

    def navigate_to_research(self, page: Any = None) -> bool:
        return True

    def discover_reports(self, page: Any = None, limit: int = 20):
        return [
            DiscoveredReport(
                portal=self.portal_id,
                report_id="10101",
                title="Global Data Watch and FOMC Outlook",
                authors=["Bruce Kasman"],
                publication_date=datetime.now().strftime("%Y-%m-%d"),
                category="Economic Research",
                download_url_or_selector="https://jpmm.com/download/10101",
            )
        ]

    def download_report(self, page: Any, report: DiscoveredReport):
        target = self.format_download_path(report)
        _create_sample_pdf(target)
        return target


def test_harvest_manager_run_harvest_with_auto_ingest(tmp_path):
    """
    Verifies HarvestManager.run_harvest end-to-end:
    - Downloads PDF via harvester
    - Deduplicates and records download in manifest
    - Emits audit log event
    - Auto-ingests PDF via RAGPipeline
    - Traces execution with granular child spans
    - Injects trace_id into sidecar
    """
    manifest_file = tmp_path / "raw_research" / ".manifest.json"
    audit_file = tmp_path / "logs" / "audit.jsonl"
    traces_file = tmp_path / "logs" / "traces.jsonl"
    duckdb_file = tmp_path / "db" / "research_rag.duckdb"

    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        browser:
          default_channel: "chrome"
        jpmm:
          enabled: true
          author_watchlist: ["Bruce Kasman"]
          keyword_watchlist: ["FOMC"]
          categories: ["Economic Research"]
          max_lookback_days: 14
        """
    )

    manifest_store = ManifestStore(manifest_path=manifest_file)
    audit_logger = ExternalSourceAuditLogger(jsonl_path=audit_file, db_path=duckdb_file)
    tracer = RAGTracer(jsonl_path=traces_file, db_path=duckdb_file)
    rules_engine = HarvesterRulesEngine(config_path=rules_file)

    auth_manager = MagicMock(spec=PortalAuthManager)
    auth_manager.check_session_status.return_value = {"status": "ACTIVE", "cookie_count": 2}

    pipeline = RAGPipeline(data_root=tmp_path)

    # Instantiate mock harvester
    harvester = MockTestHarvester(
        auth_manager=auth_manager,
        rules_engine=rules_engine,
        manifest_store=manifest_store,
        audit_logger=audit_logger,
        output_dir=tmp_path / "raw_research" / "jpmm",
    )

    def factory(portal, **kwargs):
        if portal == "jpmm":
            return harvester
        raise ValueError(f"Unknown portal: {portal}")

    manager = HarvestManager(
        auth_manager=auth_manager,
        rules_engine=rules_engine,
        manifest_store=manifest_store,
        audit_logger=audit_logger,
        tracer=tracer,
        pipeline=pipeline,
        harvester_factory=factory,
    )

    mock_page = MagicMock()
    result = manager.run_harvest("jpmm", auto_ingest=True, page=mock_page)

    # 1. Check returned structure
    assert result["portal"] == "jpmm"
    assert result["status"] == "SUCCESS"
    assert result["downloaded_count"] == 1
    assert len(result["downloaded_files"]) == 1
    assert result["ingested_count"] == 1
    assert result["trace_id"] is not None
    assert result["error"] is None

    # 2. Check manifest store was updated
    assert manifest_store.is_duplicate("jpmm", report_id="10101")

    # 3. Check audit logger logged download
    audit_logs = audit_logger.get_recent_audit_logs(source_id="jpmm")
    assert len(audit_logs) >= 1
    assert any(log["action_type"] == "REPORT_DOWNLOAD" and log["status"] == "SUCCESS" for log in audit_logs)

    # 4. Check tracer recorded top-level job and child spans
    recent_traces = tracer.get_recent_traces(source="jpmm")
    assert len(recent_traces) >= 1
    job_trace = recent_traces[0]
    assert job_trace["trace_id"] == result["trace_id"]
    assert job_trace["status"] == "SUCCESS"

    spans = tracer.get_trace_spans(result["trace_id"])
    span_names = [s["span_name"] for s in spans]
    assert "source_acquisition" in span_names
    assert "document_parsing" in span_names
    assert "schema_extraction" in span_names
    assert "trade_normalization" in span_names
    assert "vector_embedding_indexing" in span_names
    assert "sidecar_generation" in span_names

    # 5. Check sidecar has trace_id injected
    sidecar_files = list((tmp_path / "processed").glob("*/*_sidecar.json"))
    assert len(sidecar_files) >= 1
    with open(sidecar_files[0], "r", encoding="utf-8") as f:
        sidecar_data = json.load(f)
    assert sidecar_data.get("trace_id") == result["trace_id"]


def test_harvest_manager_run_harvest_no_ingest(tmp_path):
    """Verifies auto_ingest=False downloads and traces acquisition without invoking pipeline."""
    manifest_store = ManifestStore(manifest_path=tmp_path / ".manifest.json")
    audit_logger = ExternalSourceAuditLogger(jsonl_path=tmp_path / "audit.jsonl", db_path=tmp_path / "rag.duckdb")
    tracer = RAGTracer(jsonl_path=tmp_path / "traces.jsonl", db_path=tmp_path / "rag.duckdb")

    auth_manager = MagicMock(spec=PortalAuthManager)
    auth_manager.check_session_status.return_value = {"status": "ACTIVE"}

    pipeline = MagicMock(spec=RAGPipeline)

    harvester = MockTestHarvester(
        auth_manager=auth_manager,
        manifest_store=manifest_store,
        audit_logger=audit_logger,
        output_dir=tmp_path / "raw" / "jpmm",
    )

    manager = HarvestManager(
        auth_manager=auth_manager,
        manifest_store=manifest_store,
        audit_logger=audit_logger,
        tracer=tracer,
        pipeline=pipeline,
        harvester_factory=lambda p, **kw: harvester,
    )

    result = manager.run_harvest("jpmm", auto_ingest=False, page=MagicMock())
    assert result["downloaded_count"] == 1
    assert result["ingested_count"] == 0
    assert result["status"] == "SUCCESS"
    pipeline.ingest_pdf.assert_not_called()

    # Verify only acquisition span exists
    spans = tracer.get_trace_spans(result["trace_id"])
    span_names = [s["span_name"] for s in spans]
    assert "source_acquisition" in span_names
    assert "document_parsing" not in span_names


def test_harvest_manager_run_all(tmp_path):
    """Verifies HarvestManager.run_all iterates over enabled portals and returns aggregated summary."""
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        jpmm:
          enabled: true
        citi:
          enabled: true
        gs:
          enabled: false
        """
    )
    rules_engine = HarvesterRulesEngine(config_path=rules_file)
    tracer = RAGTracer(jsonl_path=tmp_path / "traces.jsonl", db_path=tmp_path / "rag.duckdb")

    manager = HarvestManager(
        rules_engine=rules_engine,
        tracer=tracer,
    )

    # Mock run_harvest to isolate run_all aggregation logic
    def mock_run_harvest(portal, auto_ingest=True, max_reports=None, headless=True, browser_choice="chrome", page=None):
        return {
            "portal": portal,
            "status": "SUCCESS",
            "downloaded_count": 2 if portal == "jpmm" else 1,
            "downloaded_files": [f"file_{portal}_1.pdf"],
            "ingested_count": 2 if portal == "jpmm" else 1,
            "trace_id": f"trace_{portal}",
            "error": None,
        }

    with patch.object(manager, "run_harvest", side_effect=mock_run_harvest):
        result = manager.run_all(auto_ingest=True)

    assert result["status"] == "SUCCESS"
    assert result["trace_id"] is not None
    assert "jpmm" in result["portals"]
    assert "citi" in result["portals"]
    assert "gs" not in result["portals"]
    assert result["total_downloaded"] == 3
    assert result["total_ingested"] == 3


def test_pipeline_ingest_pdf_standalone_non_breaking(tmp_path):
    """Verifies that calling RAGPipeline.ingest_pdf without tracer/trace continues to succeed."""
    pdf_path = tmp_path / "test_report.pdf"
    _create_sample_pdf(pdf_path)

    pipeline = RAGPipeline(data_root=tmp_path)
    res = pipeline.ingest_pdf(pdf_path)

    assert "doc_id" in res
    assert "doc_name" in res
    assert "sidecar_path" in res
    assert "trace_id" in res
    assert res["trace_id"] is None or isinstance(res["trace_id"], str)
    assert Path(res["sidecar_path"]).exists()


def test_cli_auth_parser_and_execution():
    """Verifies CLI argument parser for auth.py and simulated run."""
    parser = auth_cli.build_parser()

    # Valid args
    args = parser.parse_args(["--portal", "jpmm", "--browser", "msedge", "--timeout", "120"])
    assert args.portal == "jpmm"
    assert args.browser == "msedge"
    assert args.timeout == 120

    # Test main execution mock
    with patch("src.rag.ingestion.auth.PortalAuthManager") as mock_cls:
        instance = mock_cls.return_value
        instance.launch_interactive_login.return_value = True

        ret = auth_cli.main(["--portal", "citi", "--browser", "chrome"])
        assert ret == 0
        instance.launch_interactive_login.assert_called_once_with(
            portal="citi",
            browser_choice="chrome",
            timeout_seconds=300,
        )


def test_cli_harvest_parser_and_execution():
    """Verifies CLI argument parser for harvest.py and simulated execution."""
    parser = harvest_cli.build_parser()

    args = parser.parse_args(["--portal", "gs", "--no-ingest", "--max-reports", "5", "--browser", "chrome"])
    assert args.portal == "gs"
    assert args.no_ingest is True
    assert args.max_reports == 5
    assert args.browser == "chrome"

    # Test main execution mock
    with patch("src.rag.ingestion.harvest.HarvestManager") as mock_cls:
        instance = mock_cls.return_value
        instance.run_harvest.return_value = {
            "portal": "gs",
            "status": "SUCCESS",
            "downloaded_count": 1,
            "downloaded_files": ["report.pdf"],
            "ingested_count": 0,
            "trace_id": "test_trace",
            "error": None,
        }

        ret = harvest_cli.main(["--portal", "gs", "--no-ingest"])
        assert ret == 0
        instance.run_harvest.assert_called_once_with(
            portal="gs",
            auto_ingest=False,
            max_reports=None,
            headless=True,
            browser_choice="chrome",
        )

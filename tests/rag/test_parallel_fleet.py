"""Tests for parallel multi-provider harvesting with per-provider pacing & single-writer ingest."""
from __future__ import annotations

from pathlib import Path
import threading
import time
from unittest.mock import MagicMock

from src.rag.audit.audit_logger import ExternalSourceAuditLogger
from src.rag.ingestion.harvest_manager import HarvestManager
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.ingestion.rules_engine import HarvesterRulesEngine
from src.rag.tracing.tracer import RAGTracer


def test_parallel_fleet_runs_providers_concurrently_and_serializes_ingest(tmp_path):
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        """
        browser:
          default_channel: chrome
          max_parallel_portals: 4
        jpmm: {enabled: true, min_download_interval_sec: 35, max_download_interval_sec: 180}
        citi: {enabled: true, min_download_interval_sec: 35, max_download_interval_sec: 180}
        gs:   {enabled: true, min_download_interval_sec: 35, max_download_interval_sec: 180}
        ubs:  {enabled: true, min_download_interval_sec: 35, max_download_interval_sec: 180}
        """,
        encoding="utf-8",
    )

    active_ingest = 0
    max_concurrent_ingest = 0
    ingest_lock = threading.Lock()
    ingest_threads: set[int] = set()
    worker_threads: dict[str, int] = {}
    wt_lock = threading.Lock()

    class _FakeHarvester:
        def __init__(self, portal: str):
            self.portal = portal
            self._last_run_meta = {"outcome": "SUCCESS", "discovered": 2, "filtered": 1, "failed_downloads": 0}

        def harvest_new_reports(self, **kwargs):
            with wt_lock:
                worker_threads[self.portal] = threading.get_ident()
            time.sleep(0.4)
            f = tmp_path / f"{self.portal}_rep.pdf"
            f.write_bytes(b"%PDF-1.4\n%%EOF\n")
            return [f]

    class _FakePipeline:
        def ingest_pdf(self, pdf_path, **kwargs):
            nonlocal active_ingest, max_concurrent_ingest
            with ingest_lock:
                active_ingest += 1
                max_concurrent_ingest = max(max_concurrent_ingest, active_ingest)
                ingest_threads.add(threading.get_ident())
            try:
                time.sleep(0.05)
                return {"doc_id": Path(pdf_path).stem, "sidecar_path": str(pdf_path) + ".json"}
            finally:
                with ingest_lock:
                    active_ingest -= 1

    mgr = HarvestManager(
        auth_manager=MagicMock(),
        rules_engine=HarvesterRulesEngine(config_path=rules_file),
        manifest_store=ManifestStore(manifest_path=tmp_path / "manifest.json"),
        audit_logger=ExternalSourceAuditLogger(jsonl_path=tmp_path / "audit.jsonl", db_path=tmp_path / "audit.duckdb"),
        tracer=RAGTracer(jsonl_path=tmp_path / "traces.jsonl", db_path=tmp_path / "traces.duckdb"),
        pipeline=_FakePipeline(),
        harvester_factory=lambda portal, **kw: _FakeHarvester(portal),
    )

    t0 = time.perf_counter()
    res = mgr.run_all(auto_ingest=True, max_reports_per_portal=1, startup_stagger_sec=0.0)
    elapsed = time.perf_counter() - t0

    assert res["status"] == "SUCCESS"
    assert res["total_downloaded"] == 4
    assert res["total_ingested"] == 4
    assert list(res["portals"].keys()) == ["jpmm", "citi", "gs", "ubs"]
    # 4 portals sleeping 0.4s each must overlap in parallel (well under 1.6s sequential sum)
    assert elapsed < 1.25, f"Expected parallel execution (<1.25s), got {elapsed:.2f}s"
    assert len(set(worker_threads.values())) >= 2
    # DuckDB single-writer safety: ingest never ran concurrently
    assert max_concurrent_ingest == 1
    assert len(ingest_threads) == 1


def test_production_yaml_sets_max_parallel_portals():
    rules = HarvesterRulesEngine()
    assert int(rules.browser_config.get("max_parallel_portals", 0)) == 8
    for pid in rules.list_enabled_portals():
        cfg = rules.get_portal_config(pid)
        assert cfg.min_download_interval_sec >= 35.0
        assert cfg.max_download_interval_sec >= 180.0

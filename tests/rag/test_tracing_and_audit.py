import json
import uuid
from pathlib import Path
import duckdb
import pytest

from src.rag.tracing.tracer import RAGTracer, RAGJobTrace, TraceSpan
from src.rag.audit.audit_logger import ExternalSourceAuditLogger, ExternalSourceAuditEvent


def test_rag_tracer_lifecycle(tmp_path):
    log_file = tmp_path / "test_traces.jsonl"
    db_file = tmp_path / "test_rag.duckdb"

    tracer = RAGTracer(jsonl_path=log_file, db_path=db_file)
    with tracer.start_job(job_type="PDF_INGESTION", source="jpmm", doc_id="TEST_DOC_001") as job:
        assert job.trace_id is not None
        assert job.status == "RUNNING"

        with tracer.span("docling_parse", input_data={"pages": 10}) as span:
            span.output_summary = {"markdown_len": 5000, "tables": 2}

        with tracer.span("vector_indexing") as span:
            span.output_summary = {"chunks": 25}

    assert job.status == "SUCCESS"
    assert job.duration_ms > 0
    assert len(job.spans) == 2
    assert job.spans[0].span_name == "docling_parse"
    assert job.spans[0].output_summary["markdown_len"] == 5000
    assert job.spans[1].span_name == "vector_indexing"

    # Verify JSONL
    assert log_file.exists()
    with open(log_file, "r", encoding="utf-8") as f:
        line = f.readline()
        record = json.loads(line)
        assert record["trace_id"] == job.trace_id
        assert len(record["spans"]) == 2

    # Verify DuckDB
    con = duckdb.connect(str(db_file), read_only=True)
    traces = con.execute("SELECT * FROM rag_job_traces WHERE trace_id = ?", [job.trace_id]).fetchall()
    assert len(traces) == 1
    spans = con.execute("SELECT * FROM rag_trace_spans WHERE trace_id = ?", [job.trace_id]).fetchall()
    assert len(spans) == 2
    con.close()


def test_external_source_audit_logger(tmp_path):
    log_file = tmp_path / "test_audit.jsonl"
    db_file = tmp_path / "test_rag.duckdb"

    logger = ExternalSourceAuditLogger(jsonl_path=log_file, db_path=db_file)
    event = logger.log_event(
        source_id="jpmm",
        source_name="J.P. Morgan Markets",
        action_type="REPORT_DOWNLOAD",
        status="SUCCESS",
        latency_ms=124.5,
        endpoint_or_url="https://jpmm.com/research/download/12345",
        request_details={"report_id": "12345"},
        response_details={"status_code": 200, "bytes": 102400},
        artifacts_generated=["data/raw_research/jpmm/test.pdf"],
    )

    assert event.event_id is not None
    assert log_file.exists()

    # Verify DuckDB
    con = duckdb.connect(str(db_file), read_only=True)
    rows = con.execute("SELECT source_id, action_type, status, latency_ms FROM external_sources_audit WHERE event_id = ?", [event.event_id]).fetchall()
    assert len(rows) == 1
    assert rows[0] == ("jpmm", "REPORT_DOWNLOAD", "SUCCESS", 124.5)
    con.close()


def test_rag_tracer_error_handling(tmp_path):
    log_file = tmp_path / "test_traces_err.jsonl"
    db_file = tmp_path / "test_rag_err.duckdb"

    tracer = RAGTracer(jsonl_path=log_file, db_path=db_file)
    with pytest.raises(ValueError, match="Parse error simulation"):
        with tracer.start_job(job_type="PDF_INGESTION", source="citi", doc_id="ERR_DOC_001") as job:
            with tracer.span("failing_step") as span:
                raise ValueError("Parse error simulation")

    assert job.status == "FAILED"
    assert len(job.spans) == 1
    assert job.spans[0].status == "FAILED"
    assert "Parse error simulation" in (job.spans[0].error_message or "")
    assert job.spans[0].stack_trace is not None

    # Verify DB persistence of failed status
    con = duckdb.connect(str(db_file), read_only=True)
    traces = con.execute("SELECT status FROM rag_job_traces WHERE trace_id = ?", [job.trace_id]).fetchall()
    assert traces[0][0] == "FAILED"
    spans = con.execute("SELECT status, error_message FROM rag_trace_spans WHERE trace_id = ?", [job.trace_id]).fetchall()
    assert spans[0][0] == "FAILED"
    assert "Parse error simulation" in spans[0][1]
    con.close()


def test_audit_logger_query_apis(tmp_path):
    log_file = tmp_path / "test_audit_query.jsonl"
    db_file = tmp_path / "test_audit_query.duckdb"

    logger = ExternalSourceAuditLogger(jsonl_path=log_file, db_path=db_file)
    logger.log_event(source_id="jpmm", source_name="JPMM", action_type="LOGIN", status="SUCCESS")
    logger.log_event(source_id="gs", source_name="GS Marquee", action_type="LOGIN", status="FAILED", error_message="Invalid creds")
    logger.log_event(source_id="jpmm", source_name="JPMM", action_type="DOWNLOAD", status="SUCCESS")

    recent = logger.get_recent_audit_logs(limit=10)
    assert len(recent) == 3

    jpmm_logs = logger.get_recent_audit_logs(source_id="jpmm")
    assert len(jpmm_logs) == 2

    failed_logs = logger.get_recent_audit_logs(status="FAILED")
    assert len(failed_logs) == 1
    assert failed_logs[0]["source_id"] == "gs"


def test_tracer_query_apis(tmp_path):
    log_file = tmp_path / "test_tracer_query.jsonl"
    db_file = tmp_path / "test_tracer_query.duckdb"

    tracer = RAGTracer(jsonl_path=log_file, db_path=db_file)
    with tracer.start_job(job_type="PDF_INGESTION", source="jpmm") as job1:
        with tracer.span("step1"):
            pass

    with tracer.start_job(job_type="PORTAL_SCRAPE", source="citi") as job2:
        with tracer.span("scrape1"):
            pass

    recent_jobs = tracer.get_recent_traces(limit=10)
    assert len(recent_jobs) == 2

    citi_jobs = tracer.get_recent_traces(source="citi")
    assert len(citi_jobs) == 1
    assert citi_jobs[0]["trace_id"] == job2.trace_id

    spans = tracer.get_trace_spans(job1.trace_id)
    assert len(spans) == 1
    assert spans[0]["span_name"] == "step1"

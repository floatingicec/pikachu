"""
RAG Job Tracing and Performance Telemetry Subsystem.
Tracks execution lifecycles, sub-stage durations, and artifacts in DuckDB & JSONL.
"""

from contextlib import contextmanager
import contextvars
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import time
import traceback
from typing import List, Optional, Dict, Any, Union
import uuid

import duckdb

try:
    from src.core.config import DATA_DIR, DB_DIR
    DEFAULT_TRACES_JSONL = DATA_DIR / "logs" / "rag_job_traces.jsonl"
    DEFAULT_DB_PATH = DB_DIR / "research_rag.duckdb"
except Exception:
    DEFAULT_TRACES_JSONL = Path("data/logs/rag_job_traces.jsonl")
    DEFAULT_DB_PATH = Path("data/db/research_rag.duckdb")


@dataclass
class TraceSpan:
    """Represents a discrete stage or operation within a RAG job trace."""
    span_id: str = ""
    span_name: str = ""
    status: str = "RUNNING"
    start_time: str = ""
    end_time: Optional[str] = None
    duration_ms: float = 0.0
    input_summary: Optional[Dict[str, Any]] = None
    output_summary: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    stack_trace: Optional[str] = None

    def __post_init__(self):
        if not self.span_id:
            self.span_id = str(uuid.uuid4())
        if not self.start_time:
            self.start_time = datetime.now(timezone.utc).isoformat()
        if self.input_summary is None:
            self.input_summary = {}
        if self.output_summary is None:
            self.output_summary = {}

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RAGJobTrace:
    """Represents the end-to-end trace of an ingestion or retrieval job."""
    trace_id: str = ""
    job_type: str = "GENERAL"
    source: str = "unknown"
    doc_id: Optional[str] = None
    status: str = "RUNNING"
    start_time: str = ""
    end_time: Optional[str] = None
    duration_ms: float = 0.0
    initiator: str = "SYSTEM"
    spans: List[TraceSpan] = field(default_factory=list)
    artifacts_created: List[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.trace_id:
            self.trace_id = str(uuid.uuid4())
        if not self.start_time:
            self.start_time = datetime.now(timezone.utc).isoformat()
        if self.spans is None:
            self.spans = []
        if self.artifacts_created is None:
            self.artifacts_created = []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "job_type": self.job_type,
            "source": self.source,
            "doc_id": self.doc_id,
            "status": self.status,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_ms": self.duration_ms,
            "initiator": self.initiator,
            "spans": [s.to_dict() if hasattr(s, "to_dict") else asdict(s) for s in self.spans],
            "artifacts_created": list(self.artifacts_created or []),
        }


_active_job_ctx: contextvars.ContextVar[Optional[RAGJobTrace]] = contextvars.ContextVar(
    "_active_job_ctx", default=None
)


class RAGTracer:
    """
    Context manager and API for tracking RAG jobs, measuring granular span durations,
    and persisting telemetry to both JSONL audit logs and DuckDB analytical tables.
    """

    def __init__(
        self,
        jsonl_path: Optional[Union[str, Path]] = None,
        db_path: Optional[Union[str, Path]] = None,
    ):
        self.jsonl_path = Path(jsonl_path) if jsonl_path else DEFAULT_TRACES_JSONL
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH

        self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _init_db(self) -> None:
        """Initializes tables for job traces and spans in DuckDB."""
        try:
            with duckdb.connect(str(self.db_path)) as con:
                con.execute("""
                    CREATE TABLE IF NOT EXISTS rag_job_traces (
                        trace_id VARCHAR PRIMARY KEY,
                        job_type VARCHAR,
                        source VARCHAR,
                        doc_id VARCHAR,
                        status VARCHAR,
                        start_time VARCHAR,
                        end_time VARCHAR,
                        duration_ms DOUBLE,
                        initiator VARCHAR,
                        artifacts_created VARCHAR
                    );
                """)
                con.execute("""
                    CREATE TABLE IF NOT EXISTS rag_trace_spans (
                        span_id VARCHAR PRIMARY KEY,
                        trace_id VARCHAR,
                        span_name VARCHAR,
                        status VARCHAR,
                        start_time VARCHAR,
                        end_time VARCHAR,
                        duration_ms DOUBLE,
                        input_summary VARCHAR,
                        output_summary VARCHAR,
                        error_message VARCHAR,
                        stack_trace VARCHAR
                    );
                """)
        except Exception as e:
            # Fallback for transient lock or creation edge case
            pass

    def get_active_job(self) -> Optional[RAGJobTrace]:
        """Returns the currently active RAGJobTrace in the execution context."""
        return _active_job_ctx.get()

    @contextmanager
    def start_job(
        self,
        job_type: str,
        source: str,
        doc_id: Optional[str] = None,
        initiator: str = "SYSTEM",
        trace_id: Optional[str] = None,
        artifacts_created: Optional[List[str]] = None,
    ):
        """
        Starts a top-level RAG job trace. Manages start/end timestamps,
        overall duration, execution status, and persists telemetry upon exit.
        """
        job = RAGJobTrace(
            trace_id=trace_id or str(uuid.uuid4()),
            job_type=job_type,
            source=source,
            doc_id=doc_id,
            status="RUNNING",
            start_time=datetime.now(timezone.utc).isoformat(),
            initiator=initiator,
            artifacts_created=artifacts_created or [],
        )
        token = _active_job_ctx.set(job)
        start_perf = time.perf_counter()

        try:
            yield job
            if job.status == "RUNNING":
                job.status = "SUCCESS"
        except Exception:
            job.status = "FAILED"
            raise
        finally:
            end_perf = time.perf_counter()
            job.end_time = datetime.now(timezone.utc).isoformat()
            job.duration_ms = round((end_perf - start_perf) * 1000.0, 2)
            _active_job_ctx.reset(token)
            self.record_job_trace(job)

    @contextmanager
    def span(
        self,
        span_name: str,
        input_data: Optional[Dict[str, Any]] = None,
        span_id: Optional[str] = None,
        parent_job: Optional[RAGJobTrace] = None,
    ):
        """
        Context manager wrapping a discrete step inside an active job.
        Records input/output summaries, timing, and error traces.
        """
        target_job = parent_job or self.get_active_job()
        span_obj = TraceSpan(
            span_id=span_id or str(uuid.uuid4()),
            span_name=span_name,
            status="RUNNING",
            start_time=datetime.now(timezone.utc).isoformat(),
            input_summary=dict(input_data) if input_data is not None else {},
        )

        if target_job is not None:
            target_job.spans.append(span_obj)

        start_perf = time.perf_counter()
        try:
            yield span_obj
            if span_obj.status == "RUNNING":
                span_obj.status = "SUCCESS"
        except Exception as exc:
            span_obj.status = "FAILED"
            span_obj.error_message = str(exc)
            span_obj.stack_trace = traceback.format_exc()
            raise
        finally:
            end_perf = time.perf_counter()
            span_obj.end_time = datetime.now(timezone.utc).isoformat()
            span_obj.duration_ms = round((end_perf - start_perf) * 1000.0, 2)

    def record_job_trace(self, job: RAGJobTrace) -> None:
        """Persists the completed job and all associated child spans to JSONL and DuckDB (thread-safe)."""
        with self._lock:
            self._record_job_trace_unlocked(job)

    def _record_job_trace_unlocked(self, job: RAGJobTrace) -> None:
        # 1. Append to JSONL log
        try:
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(job.to_dict(), default=str) + "\n")
        except Exception:
            pass

        # 2. Persist to DuckDB
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            with duckdb.connect(str(self.db_path)) as con:
                con.execute("""
                    INSERT OR REPLACE INTO rag_job_traces (
                        trace_id, job_type, source, doc_id, status,
                        start_time, end_time, duration_ms, initiator, artifacts_created
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, [
                    job.trace_id,
                    job.job_type,
                    job.source,
                    job.doc_id,
                    job.status,
                    job.start_time,
                    job.end_time,
                    job.duration_ms,
                    job.initiator,
                    json.dumps(job.artifacts_created or []),
                ])

                for s in job.spans:
                    con.execute("""
                        INSERT OR REPLACE INTO rag_trace_spans (
                            span_id, trace_id, span_name, status,
                            start_time, end_time, duration_ms,
                            input_summary, output_summary, error_message, stack_trace
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, [
                        s.span_id,
                        job.trace_id,
                        s.span_name,
                        s.status,
                        s.start_time,
                        s.end_time,
                        s.duration_ms,
                        json.dumps(s.input_summary or {}),
                        json.dumps(s.output_summary or {}),
                        s.error_message,
                        s.stack_trace,
                    ])
        except Exception:
            pass

    def get_recent_traces(
        self,
        limit: int = 50,
        job_type: Optional[str] = None,
        source: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Queries recent job traces from DuckDB."""
        query = """
            SELECT trace_id, job_type, source, doc_id, status,
                   start_time, end_time, duration_ms, initiator, artifacts_created
            FROM rag_job_traces
            WHERE 1=1
        """
        params: List[Any] = []
        if job_type:
            query += " AND job_type = ?"
            params.append(job_type)
        if source:
            query += " AND source = ?"
            params.append(source)
        if status:
            query += " AND status = ?"
            params.append(status)

        query += " ORDER BY start_time DESC LIMIT ?"
        params.append(limit)

        try:
            with duckdb.connect(str(self.db_path), read_only=True) as con:
                rows = con.execute(query, params).fetchall()
        except duckdb.ConnectionException:
            with duckdb.connect(str(self.db_path)) as con:
                rows = con.execute(query, params).fetchall()

        results = []
        for r in rows:
            results.append({
                "trace_id": r[0],
                "job_type": r[1],
                "source": r[2],
                "doc_id": r[3],
                "status": r[4],
                "start_time": r[5],
                "end_time": r[6],
                "duration_ms": r[7],
                "initiator": r[8],
                "artifacts_created": json.loads(r[9]) if r[9] else [],
            })
        return results

    def get_trace_spans(self, trace_id: str) -> List[Dict[str, Any]]:
        """Queries child spans for a specific job trace ordered by start_time."""
        query = """
            SELECT span_id, trace_id, span_name, status, start_time,
                   end_time, duration_ms, input_summary, output_summary,
                   error_message, stack_trace
            FROM rag_trace_spans
            WHERE trace_id = ?
            ORDER BY start_time ASC
        """
        try:
            with duckdb.connect(str(self.db_path), read_only=True) as con:
                rows = con.execute(query, [trace_id]).fetchall()
        except duckdb.ConnectionException:
            with duckdb.connect(str(self.db_path)) as con:
                rows = con.execute(query, [trace_id]).fetchall()

        results = []
        for r in rows:
            results.append({
                "span_id": r[0],
                "trace_id": r[1],
                "span_name": r[2],
                "status": r[3],
                "start_time": r[4],
                "end_time": r[5],
                "duration_ms": r[6],
                "input_summary": json.loads(r[7]) if r[7] else {},
                "output_summary": json.loads(r[8]) if r[8] else {},
                "error_message": r[9],
                "stack_trace": r[10],
            })
        return results

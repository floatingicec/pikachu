"""
External Source Audit Telemetry Subsystem.
Tracks outbound network requests, scraping actions, authentication cycles,
and downloads across external research portals in DuckDB and JSONL.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
from typing import List, Optional, Dict, Any, Union
import uuid

import duckdb

try:
    from src.core.config import DATA_DIR, DB_DIR
    DEFAULT_AUDIT_JSONL = DATA_DIR / "logs" / "rag_external_audit.jsonl"
    DEFAULT_DB_PATH = DB_DIR / "research_rag.duckdb"
except Exception:
    DEFAULT_AUDIT_JSONL = Path("data/logs/rag_external_audit.jsonl")
    DEFAULT_DB_PATH = Path("data/db/research_rag.duckdb")


@dataclass
class ExternalSourceAuditEvent:
    """Represents a discrete network interaction or harvest attempt with an external portal."""
    event_id: str = ""
    timestamp: str = ""
    source_id: str = ""
    source_name: str = ""
    action_type: str = ""
    status: str = "SUCCESS"
    latency_ms: float = 0.0
    endpoint_or_url: Optional[str] = None
    request_details: Optional[Dict[str, Any]] = None
    response_details: Optional[Dict[str, Any]] = None
    artifacts_generated: Optional[List[str]] = None
    error_message: Optional[str] = None
    stack_trace: Optional[str] = None

    def __post_init__(self):
        if not self.event_id:
            self.event_id = str(uuid.uuid4())
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()
        if self.request_details is None:
            self.request_details = {}
        if self.response_details is None:
            self.response_details = {}
        if self.artifacts_generated is None:
            self.artifacts_generated = []

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ExternalSourceAuditLogger:
    """
    API for recording external dealer portal interactions to JSONL and DuckDB table external_sources_audit.
    Provides query methods for UI consoles and health monitoring.
    """

    def __init__(
        self,
        jsonl_path: Optional[Union[str, Path]] = None,
        db_path: Optional[Union[str, Path]] = None,
    ):
        self.jsonl_path = Path(jsonl_path) if jsonl_path else DEFAULT_AUDIT_JSONL
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH

        self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _init_db(self) -> None:
        """Initializes external_sources_audit table in DuckDB."""
        try:
            with duckdb.connect(str(self.db_path)) as con:
                con.execute("""
                    CREATE TABLE IF NOT EXISTS external_sources_audit (
                        event_id VARCHAR PRIMARY KEY,
                        timestamp VARCHAR,
                        source_id VARCHAR,
                        source_name VARCHAR,
                        action_type VARCHAR,
                        status VARCHAR,
                        latency_ms DOUBLE,
                        endpoint_or_url VARCHAR,
                        request_details VARCHAR,
                        response_details VARCHAR,
                        artifacts_generated VARCHAR,
                        error_message VARCHAR,
                        stack_trace VARCHAR
                    );
                """)
        except Exception:
            pass

    def log_event(
        self,
        source_id: str,
        source_name: str,
        action_type: str,
        status: str,
        latency_ms: float = 0.0,
        endpoint_or_url: Optional[str] = None,
        request_details: Optional[Dict[str, Any]] = None,
        response_details: Optional[Dict[str, Any]] = None,
        artifacts_generated: Optional[List[str]] = None,
        error_message: Optional[str] = None,
        stack_trace: Optional[str] = None,
        event_id: Optional[str] = None,
        timestamp: Optional[str] = None,
    ) -> ExternalSourceAuditEvent:
        """
        Records an audit event to JSONL and persists it into DuckDB.
        Returns the constructed ExternalSourceAuditEvent.
        """
        event = ExternalSourceAuditEvent(
            event_id=event_id or str(uuid.uuid4()),
            timestamp=timestamp or datetime.now(timezone.utc).isoformat(),
            source_id=source_id,
            source_name=source_name,
            action_type=action_type,
            status=status,
            latency_ms=latency_ms,
            endpoint_or_url=endpoint_or_url,
            request_details=dict(request_details) if request_details is not None else {},
            response_details=dict(response_details) if response_details is not None else {},
            artifacts_generated=list(artifacts_generated) if artifacts_generated is not None else [],
            error_message=error_message,
            stack_trace=stack_trace,
        )

        # 1. JSONL write (thread-safe for parallel portal harvesters)
        with self._lock:
            try:
                self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.jsonl_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(event.to_dict(), default=str) + "\n")
            except Exception:
                pass

            # 2. DuckDB write
            try:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
                with duckdb.connect(str(self.db_path)) as con:
                    con.execute("""
                        INSERT OR REPLACE INTO external_sources_audit (
                            event_id, timestamp, source_id, source_name,
                            action_type, status, latency_ms, endpoint_or_url,
                            request_details, response_details, artifacts_generated,
                            error_message, stack_trace
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, [
                        event.event_id,
                        event.timestamp,
                        event.source_id,
                        event.source_name,
                        event.action_type,
                        event.status,
                        event.latency_ms,
                        event.endpoint_or_url,
                        json.dumps(event.request_details or {}),
                        json.dumps(event.response_details or {}),
                        json.dumps(event.artifacts_generated or []),
                        event.error_message,
                        event.stack_trace,
                    ])
            except Exception:
                pass

        return event

    def get_recent_audit_logs(
        self,
        limit: int = 50,
        source_id: Optional[str] = None,
        status: Optional[str] = None,
        action_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Queries recent audit logs from DuckDB filtered by source_id, status, or action_type."""
        query = """
            SELECT event_id, timestamp, source_id, source_name, action_type,
                   status, latency_ms, endpoint_or_url, request_details,
                   response_details, artifacts_generated, error_message, stack_trace
            FROM external_sources_audit
            WHERE 1=1
        """
        params: List[Any] = []
        if source_id:
            query += " AND source_id = ?"
            params.append(source_id)
        if status:
            query += " AND status = ?"
            params.append(status)
        if action_type:
            query += " AND action_type = ?"
            params.append(action_type)

        query += " ORDER BY timestamp DESC LIMIT ?"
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
                "event_id": r[0],
                "timestamp": r[1],
                "source_id": r[2],
                "source_name": r[3],
                "action_type": r[4],
                "status": r[5],
                "latency_ms": r[6],
                "endpoint_or_url": r[7],
                "request_details": json.loads(r[8]) if r[8] else {},
                "response_details": json.loads(r[9]) if r[9] else {},
                "artifacts_generated": json.loads(r[10]) if r[10] else [],
                "error_message": r[11],
                "stack_trace": r[12],
            })
        return results

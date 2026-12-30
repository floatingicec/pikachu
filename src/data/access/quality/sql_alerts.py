"""Database-backed IssueStore persisting DataIssue alerts across restarts."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
import json
import re
from threading import RLock
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from .alerts import (
    TRANSIENT_OPERATIONAL_CODES,
    ExistingIssueMutation,
    IssueMutation,
    _symbol_issue_matches,
)
from .models import DataIssue

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _safe_table(name: str) -> str:
    if not isinstance(name, str) or not _IDENTIFIER_RE.match(name):
        raise ValueError(f"unsafe SQL table identifier: {name!r}")
    return name


def _dt_to_str(value: datetime | None) -> str | None:
    if value is None:
        return None
    utc_val = value.astimezone(timezone.utc)
    return utc_val.strftime("%Y-%m-%d %H:%M:%S.%f")


def _str_to_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    raw = str(value).strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw.replace("Z", ""), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.fromisoformat(raw).astimezone(timezone.utc)


def _bounded_json_list(values: Sequence[str], max_bytes: int = 60000) -> str:
    """Serialize a string sequence to JSON, bounding size for MariaDB TEXT columns."""
    items = list(values)
    encoded = json.dumps(items)
    if len(encoded.encode("utf-8")) <= max_bytes:
        return encoded
    if len(items) > 500:
        omitted = len(items) - 500
        bounded = items[:250] + [f"... (+{omitted} omitted)"] + items[-250:]
        candidate = json.dumps(bounded)
        if len(candidate.encode("utf-8")) <= max_bytes:
            return candidate
    keep = max(1, min(len(items) // 2, 100))
    while keep > 1:
        omitted = len(items) - 2 * keep
        candidate = json.dumps(items[:keep] + [f"... (+{omitted} omitted)"] + items[-keep:])
        if len(candidate.encode("utf-8")) <= max_bytes:
            return candidate
        keep //= 2
    return json.dumps([f"... ({len(items)} items omitted)"])


def _row_to_issue(row: Any) -> DataIssue:
    mapping = row._mapping if hasattr(row, "_mapping") else row
    first_seen = _str_to_dt(mapping["first_seen"])
    last_seen = _str_to_dt(mapping["last_seen"])
    assert first_seen is not None and last_seen is not None
    return DataIssue(
        issue_id=str(mapping["issue_id"]),
        dataset_id=str(mapping["dataset_id"]),
        code=str(mapping["code"]),
        severity=str(mapping["severity"]),  # type: ignore[arg-type]
        message=str(mapping["message"]),
        symbols=tuple(json.loads(str(mapping["symbols_json"] or "[]"))),
        affected_dates=tuple(json.loads(str(mapping["affected_dates_json"] or "[]"))),
        fields=tuple(json.loads(str(mapping["fields_json"] or "[]"))),
        first_seen=first_seen,
        last_seen=last_seen,
        correlation_id=str(mapping["correlation_id"]),
        resolved_at=_str_to_dt(mapping.get("resolved_at")),
        acknowledged_by=str(mapping["acknowledged_by"]) if mapping.get("acknowledged_by") is not None else None,
        acknowledged_at=_str_to_dt(mapping.get("acknowledged_at")),
    )


class SQLIssueStore:
    """SQLAlchemy-backed IssueStore compatible with MariaDB and SQLite."""

    def __init__(self, engine: Engine, *, table_name: str = "data_quality_issues") -> None:
        self._engine = engine
        self._table = _safe_table(table_name)
        self._lock = RLock()
        self._ensure_table()

    def _ensure_table(self) -> None:
        ddl = f"""
        CREATE TABLE IF NOT EXISTS {self._table} (
            fingerprint VARCHAR(64) PRIMARY KEY,
            issue_id VARCHAR(64) NOT NULL UNIQUE,
            dataset_id VARCHAR(128) NOT NULL,
            code VARCHAR(64) NOT NULL,
            severity VARCHAR(16) NOT NULL,
            message TEXT NOT NULL,
            symbols_json TEXT NOT NULL,
            affected_dates_json TEXT NOT NULL,
            fields_json TEXT NOT NULL,
            first_seen VARCHAR(32) NOT NULL,
            last_seen VARCHAR(32) NOT NULL,
            correlation_id VARCHAR(64) NOT NULL,
            resolved_at VARCHAR(32) NULL,
            acknowledged_by VARCHAR(128) NULL,
            acknowledged_at VARCHAR(32) NULL
        )
        """
        with self._engine.begin() as conn:
            conn.execute(text(ddl))
            try:
                conn.execute(
                    text(
                        f"CREATE INDEX IF NOT EXISTS idx_{self._table}_open_lookup "
                        f"ON {self._table} (resolved_at, dataset_id, last_seen)"
                    )
                )
            except Exception:
                pass

    def get_by_fingerprint(self, fingerprint: str) -> DataIssue | None:
        with self._lock, self._engine.connect() as conn:
            row = conn.execute(
                text(f"SELECT * FROM {self._table} WHERE fingerprint = :fp"),
                {"fp": fingerprint},
            ).mappings().one_or_none()
            return _row_to_issue(row) if row is not None else None

    def get_by_issue_id(self, issue_id: str) -> DataIssue | None:
        with self._lock, self._engine.connect() as conn:
            row = conn.execute(
                text(f"SELECT * FROM {self._table} WHERE issue_id = :id"),
                {"id": issue_id},
            ).mappings().one_or_none()
            return _row_to_issue(row) if row is not None else None

    def upsert(self, issue: DataIssue) -> DataIssue:
        with self._lock, self._engine.begin() as conn:
            return self._upsert_conn(conn, issue)

    def _upsert_conn(self, conn: Any, issue: DataIssue) -> DataIssue:
        fp = issue.fingerprint
        existing_id = conn.execute(
            text(f"SELECT fingerprint FROM {self._table} WHERE issue_id = :id"),
            {"id": issue.issue_id},
        ).scalar_one_or_none()
        if existing_id is not None and existing_id != fp:
            raise ValueError("issue_id cannot be reassigned to another fingerprint")

        params = {
            "fp": fp,
            "issue_id": issue.issue_id,
            "dataset_id": issue.dataset_id,
            "code": issue.code,
            "severity": issue.severity,
            "message": issue.message,
            "symbols_json": _bounded_json_list(issue.symbols),
            "affected_dates_json": _bounded_json_list(issue.affected_dates),
            "fields_json": json.dumps(list(issue.fields)),
            "first_seen": _dt_to_str(issue.first_seen),
            "last_seen": _dt_to_str(issue.last_seen),
            "correlation_id": issue.correlation_id,
            "resolved_at": _dt_to_str(issue.resolved_at),
            "acknowledged_by": issue.acknowledged_by,
            "acknowledged_at": _dt_to_str(issue.acknowledged_at),
        }
        exists = conn.execute(
            text(f"SELECT 1 FROM {self._table} WHERE fingerprint = :fp"),
            {"fp": fp},
        ).scalar_one_or_none()
        if exists:
            conn.execute(
                text(
                    f"""
                    UPDATE {self._table}
                    SET message = :message,
                        last_seen = :last_seen,
                        correlation_id = :correlation_id,
                        resolved_at = :resolved_at,
                        acknowledged_by = :acknowledged_by,
                        acknowledged_at = :acknowledged_at
                    WHERE fingerprint = :fp
                    """
                ),
                params,
            )
        else:
            conn.execute(
                text(
                    f"""
                    INSERT INTO {self._table} (
                        fingerprint, issue_id, dataset_id, code, severity, message,
                        symbols_json, affected_dates_json, fields_json,
                        first_seen, last_seen, correlation_id,
                        resolved_at, acknowledged_by, acknowledged_at
                    ) VALUES (
                        :fp, :issue_id, :dataset_id, :code, :severity, :message,
                        :symbols_json, :affected_dates_json, :fields_json,
                        :first_seen, :last_seen, :correlation_id,
                        :resolved_at, :acknowledged_by, :acknowledged_at
                    )
                    """
                ),
                params,
            )
        return issue

    def mutate_by_fingerprint(self, fingerprint: str, mutation: IssueMutation) -> DataIssue:
        with self._lock, self._engine.begin() as conn:
            row = conn.execute(
                text(f"SELECT * FROM {self._table} WHERE fingerprint = :fp"),
                {"fp": fingerprint},
            ).mappings().one_or_none()
            existing = _row_to_issue(row) if row is not None else None
            issue = mutation(existing)
            if not isinstance(issue, DataIssue) or issue.fingerprint != fingerprint:
                raise ValueError("fingerprint mutation must preserve fingerprint identity")
            if existing is not None and issue.issue_id != existing.issue_id:
                raise ValueError("fingerprint mutation must preserve issue_id")
            return self._upsert_conn(conn, issue)

    def mutate_by_issue_id(self, issue_id: str, mutation: ExistingIssueMutation) -> DataIssue:
        with self._lock, self._engine.begin() as conn:
            row = conn.execute(
                text(f"SELECT * FROM {self._table} WHERE issue_id = :id"),
                {"id": issue_id},
            ).mappings().one_or_none()
            if row is None:
                raise KeyError(issue_id)
            existing = _row_to_issue(row)
            issue = mutation(existing)
            if not isinstance(issue, DataIssue):
                raise TypeError("issue mutation must return a DataIssue")
            if issue.issue_id != issue_id or issue.fingerprint != existing.fingerprint:
                raise ValueError("issue mutation must preserve issue identity")
            return self._upsert_conn(conn, issue)

    def report(self, *, dataset_id: str | None, include_resolved: bool) -> tuple[DataIssue, ...]:
        clauses: list[str] = []
        params: dict[str, object] = {}
        if dataset_id is not None:
            clauses.append("dataset_id = :dataset_id")
            params["dataset_id"] = dataset_id
        if not include_resolved:
            clauses.append("resolved_at IS NULL")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._engine.connect() as conn:
            rows = conn.execute(
                text(f"SELECT * FROM {self._table} {where_sql} ORDER BY issue_id ASC"),
                params,
            ).mappings().all()
            return tuple(_row_to_issue(r) for r in rows)

    def resolve_symbols(
        self,
        dataset_id: str,
        symbols: Sequence[str],
        *,
        codes: Sequence[str] | None = None,
        resolved_at: datetime,
    ) -> int:
        healed_set = {str(s).strip() for s in symbols if str(s).strip()}
        if not healed_set:
            return 0
        target_codes = tuple(codes) if codes is not None else TRANSIENT_OPERATIONAL_CODES
        if not target_codes:
            return 0

        code_params = {f"c_{i}": c for i, c in enumerate(target_codes)}
        code_in = ", ".join(f":c_{i}" for i in range(len(target_codes)))
        select_sql = text(
            f"SELECT fingerprint, code, symbols_json FROM {self._table} "
            f"WHERE resolved_at IS NULL AND dataset_id = :dataset_id AND code IN ({code_in})"
        )
        select_params: dict[str, object] = {"dataset_id": dataset_id, **code_params}

        with self._lock, self._engine.begin() as conn:
            candidates = conn.execute(select_sql, select_params).fetchall()
            matched_fps: list[str] = []
            for fp, code_val, syms_json in candidates:
                try:
                    issue_syms = json.loads(str(syms_json or "[]"))
                except Exception:
                    issue_syms = []
                if _symbol_issue_matches(str(code_val), issue_syms, healed_set):
                    matched_fps.append(str(fp))

            if not matched_fps:
                return 0

            resolved_str = _dt_to_str(resolved_at)
            updated = 0
            chunk_size = 500
            for idx in range(0, len(matched_fps), chunk_size):
                chunk = matched_fps[idx : idx + chunk_size]
                fp_params: dict[str, object] = {"resolved_at": resolved_str}
                fp_placeholders: list[str] = []
                for f_idx, fp_val in enumerate(chunk):
                    key = f"fp_{f_idx}"
                    fp_placeholders.append(f":{key}")
                    fp_params[key] = fp_val
                upd_sql = text(
                    f"UPDATE {self._table} "
                    f"SET resolved_at = :resolved_at "
                    f"WHERE resolved_at IS NULL AND fingerprint IN ({', '.join(fp_placeholders)})"
                )
                res = conn.execute(upd_sql, fp_params)
                updated += int(res.rowcount or 0)
            return updated

    def resolve_stale_issues(
        self,
        *,
        max_age_hours: float = 24.0,
        dataset_id: str | None = None,
        resolved_at: datetime,
    ) -> int:
        cutoff = resolved_at - timedelta(hours=float(max_age_hours))
        params: dict[str, object] = {
            "resolved_at": _dt_to_str(resolved_at),
            "cutoff": _dt_to_str(cutoff),
        }
        cmp_op = "<=" if float(max_age_hours) <= 0.0 else "<"
        clauses = ["resolved_at IS NULL", f"last_seen {cmp_op} :cutoff"]
        if dataset_id is not None:
            clauses.append("dataset_id = :dataset_id")
            params["dataset_id"] = dataset_id
        upd_sql = text(
            f"UPDATE {self._table} SET resolved_at = :resolved_at WHERE {' AND '.join(clauses)}"
        )
        with self._lock, self._engine.begin() as conn:
            res = conn.execute(upd_sql, params)
            return int(res.rowcount or 0)


__all__ = ["SQLIssueStore"]

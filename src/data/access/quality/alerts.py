"""Deduplicated, injectable persistence for structured quality issues."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from threading import RLock
from typing import Protocol, runtime_checkable

from .models import DataIssue


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@runtime_checkable
class IssueStore(Protocol):
    """Persistence boundary for alert state; implementations may be database-backed."""

    def get_by_fingerprint(self, fingerprint: str) -> DataIssue | None: ...

    def get_by_issue_id(self, issue_id: str) -> DataIssue | None: ...

    def upsert(self, issue: DataIssue) -> DataIssue: ...

    def report(self, *, dataset_id: str | None, include_resolved: bool) -> tuple[DataIssue, ...]: ...


class InMemoryIssueStore:
    """Deterministic local issue store suitable for tests and composition roots."""

    def __init__(self) -> None:
        self._by_fingerprint: dict[str, DataIssue] = {}
        self._by_issue_id: dict[str, str] = {}
        self._lock = RLock()

    def get_by_fingerprint(self, fingerprint: str) -> DataIssue | None:
        with self._lock:
            return self._by_fingerprint.get(fingerprint)

    def get_by_issue_id(self, issue_id: str) -> DataIssue | None:
        with self._lock:
            fingerprint = self._by_issue_id.get(issue_id)
            return self._by_fingerprint.get(fingerprint) if fingerprint is not None else None

    def upsert(self, issue: DataIssue) -> DataIssue:
        with self._lock:
            fingerprint = issue.fingerprint
            prior = self._by_issue_id.get(issue.issue_id)
            if prior is not None and prior != fingerprint:
                raise ValueError("issue_id cannot be reassigned to another fingerprint")
            self._by_fingerprint[fingerprint] = issue
            self._by_issue_id[issue.issue_id] = fingerprint
            return issue

    def report(self, *, dataset_id: str | None, include_resolved: bool) -> tuple[DataIssue, ...]:
        with self._lock:
            issues = tuple(self._by_fingerprint.values())
        filtered = (
            issue for issue in issues
            if (dataset_id is None or issue.dataset_id == dataset_id)
            and (include_resolved or issue.resolved_at is None)
        )
        return tuple(sorted(filtered, key=lambda issue: issue.issue_id))


class AlertManager:
    """Record, retrieve, and acknowledge quality issues without alert flooding."""

    def __init__(
        self,
        store: IssueStore | None = None,
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._store = store or InMemoryIssueStore()
        self._clock = clock

    def record(self, issue: DataIssue) -> DataIssue:
        """Persist an issue, coalescing repeat observations by deterministic fingerprint."""
        if not isinstance(issue, DataIssue):
            raise TypeError("issue must be a DataIssue")
        existing = self._store.get_by_fingerprint(issue.fingerprint)
        stored = issue if existing is None else _coalesce(existing, issue)
        return self._store.upsert(stored)

    def report(
        self, *, dataset_id: str | None = None, include_resolved: bool = False
    ) -> tuple[DataIssue, ...]:
        """Return active issues, optionally constrained to one dataset."""
        if dataset_id is not None and (not isinstance(dataset_id, str) or not dataset_id.strip()):
            raise ValueError("dataset_id must be a non-empty string")
        return self._store.report(dataset_id=dataset_id, include_resolved=include_resolved)

    def acknowledge(
        self,
        issue_id: str,
        *,
        actor: str,
        acknowledged_at: datetime | None = None,
    ) -> DataIssue:
        """Attach a durable acknowledgement without resolving the underlying issue."""
        if not isinstance(issue_id, str) or not issue_id.strip():
            raise ValueError("issue_id must be a non-empty string")
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor must be a non-empty string")
        issue = self._store.get_by_issue_id(issue_id)
        if issue is None:
            raise KeyError(issue_id)
        timestamp = acknowledged_at if acknowledged_at is not None else self._clock()
        _require_aware(timestamp, "acknowledged_at")
        return self._store.upsert(replace(
            issue, acknowledged_by=actor.strip(), acknowledged_at=timestamp
        ))


def _coalesce(existing: DataIssue, observed: DataIssue) -> DataIssue:
    return replace(
        existing,
        message=observed.message,
        correlation_id=observed.correlation_id,
        last_seen=max(existing.last_seen, observed.last_seen),
        resolved_at=None,
    )


def _require_aware(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")

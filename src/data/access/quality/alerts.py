"""Deduplicated, injectable persistence for structured quality issues."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from threading import RLock
from typing import Protocol, runtime_checkable

from ..types import DataStatus
from .models import DataIssue, ValidationReport


TRANSIENT_OPERATIONAL_CODES: tuple[str, ...] = (
    "MISSING_EXPECTED_OBSERVATION",
    "MISSING_REQUIRED_SYMBOL",
    "NULL_LIMIT_EXCEEDED",
    "PROVIDER_REFRESH_FAILED",
    "PRIMARY_REFRESH_FAILED",
    "REFRESH_DEGRADED",
    "PROVIDER_BREAKER_OPEN",
    "STALE_FALLBACK_USED",
    "FALLBACK_PROVIDER_USED",
    "DATA_UNAVAILABLE",
    "EMPTY_CANONICAL_FRAME",
    "REFRESH_WAIT_TIMEOUT",
)


def _symbol_issue_matches(
    issue_code: str,
    issue_symbols: Sequence[str],
    healed_set: set[str],
) -> bool:
    syms = {str(s).strip() for s in issue_symbols if str(s).strip()}
    if syms:
        return syms.issubset(healed_set)
    return issue_code == "EMPTY_CANONICAL_FRAME"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


IssueMutation = Callable[[DataIssue | None], DataIssue]
ExistingIssueMutation = Callable[[DataIssue], DataIssue]


@runtime_checkable
class IssueStore(Protocol):
    """Persistence boundary for alert state; implementations may be database-backed."""

    def get_by_fingerprint(self, fingerprint: str) -> DataIssue | None: ...

    def get_by_issue_id(self, issue_id: str) -> DataIssue | None: ...

    def upsert(self, issue: DataIssue) -> DataIssue: ...

    def mutate_by_fingerprint(
        self, fingerprint: str, mutation: IssueMutation
    ) -> DataIssue: ...

    def mutate_by_issue_id(
        self, issue_id: str, mutation: ExistingIssueMutation
    ) -> DataIssue: ...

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
            return self._upsert_locked(issue)

    def mutate_by_fingerprint(
        self, fingerprint: str, mutation: IssueMutation
    ) -> DataIssue:
        """Atomically read, transform, and persist one fingerprint."""
        with self._lock:
            existing = self._by_fingerprint.get(fingerprint)
            issue = mutation(existing)
            if not isinstance(issue, DataIssue) or issue.fingerprint != fingerprint:
                raise ValueError("fingerprint mutation must preserve fingerprint identity")
            if existing is not None and issue.issue_id != existing.issue_id:
                raise ValueError("fingerprint mutation must preserve issue_id")
            return self._upsert_locked(issue)

    def mutate_by_issue_id(
        self, issue_id: str, mutation: ExistingIssueMutation
    ) -> DataIssue:
        """Atomically transform a persisted issue without changing its identity."""
        with self._lock:
            fingerprint = self._by_issue_id.get(issue_id)
            if fingerprint is None:
                raise KeyError(issue_id)
            existing = self._by_fingerprint[fingerprint]
            issue = mutation(existing)
            if not isinstance(issue, DataIssue):
                raise TypeError("issue mutation must return a DataIssue")
            if issue.issue_id != issue_id or issue.fingerprint != fingerprint:
                raise ValueError("issue mutation must preserve issue identity")
            return self._upsert_locked(issue)

    def report(self, *, dataset_id: str | None, include_resolved: bool) -> tuple[DataIssue, ...]:
        with self._lock:
            issues = tuple(self._by_fingerprint.values())
        filtered = (
            issue for issue in issues
            if (dataset_id is None or issue.dataset_id == dataset_id)
            and (include_resolved or issue.resolved_at is None)
        )
        return tuple(sorted(filtered, key=lambda issue: issue.issue_id))

    def _upsert_locked(self, issue: DataIssue) -> DataIssue:
        fingerprint = issue.fingerprint
        prior = self._by_issue_id.get(issue.issue_id)
        if prior is not None and prior != fingerprint:
            raise ValueError("issue_id cannot be reassigned to another fingerprint")
        self._by_fingerprint[fingerprint] = issue
        self._by_issue_id[issue.issue_id] = fingerprint
        return issue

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
        code_set = set(codes) if codes is not None else set(TRANSIENT_OPERATIONAL_CODES)
        count = 0
        with self._lock:
            for fp, issue in list(self._by_fingerprint.items()):
                if issue.resolved_at is not None or issue.dataset_id != dataset_id:
                    continue
                if issue.code not in code_set:
                    continue
                if _symbol_issue_matches(issue.code, issue.symbols, healed_set):
                    self._by_fingerprint[fp] = replace(issue, resolved_at=resolved_at)
                    count += 1
        return count

    def resolve_stale_issues(
        self,
        *,
        max_age_hours: float = 24.0,
        dataset_id: str | None = None,
        resolved_at: datetime,
    ) -> int:
        cutoff = resolved_at - timedelta(hours=float(max_age_hours))
        count = 0
        with self._lock:
            for fp, issue in list(self._by_fingerprint.items()):
                if issue.resolved_at is not None:
                    continue
                if dataset_id is not None and issue.dataset_id != dataset_id:
                    continue
                age_match = issue.last_seen <= cutoff if float(max_age_hours) <= 0.0 else issue.last_seen < cutoff
                if age_match:
                    self._by_fingerprint[fp] = replace(issue, resolved_at=resolved_at)
                    count += 1
        return count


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
        return self._store.mutate_by_fingerprint(
            issue.fingerprint,
            lambda existing: issue if existing is None else _coalesce(existing, issue),
        )

    def report(
        self, *, dataset_id: str | None = None, include_resolved: bool = False
    ) -> tuple[DataIssue, ...]:
        """Return active issues, optionally constrained to one dataset."""
        if dataset_id is not None and (not isinstance(dataset_id, str) or not dataset_id.strip()):
            raise ValueError("dataset_id must be a non-empty string")
        return self._store.report(dataset_id=dataset_id, include_resolved=include_resolved)

    def get_quality_report(self, dataset_id: str | None = None) -> ValidationReport:
        """Return the active issue set in the Data Hub quality-report contract."""
        issues = self.report(dataset_id=dataset_id)
        if not issues:
            return ValidationReport(
                status=DataStatus.VALID,
                coverage=1.0,
                missing=(),
                issues=(),
            )
        has_critical = any(issue.severity == "critical" for issue in issues)
        missing = tuple(
            sorted(
                {
                    affected_date
                    for issue in issues
                    for affected_date in issue.affected_dates
                }
            )
        )
        return ValidationReport(
            status=DataStatus.INVALID if has_critical else DataStatus.DEGRADED,
            coverage=0.0 if has_critical else 1.0,
            missing=missing,
            issues=issues,
        )

    def acknowledge_issue(self, issue_id: str, actor: str) -> DataIssue:
        """Acknowledge an issue through the Data Hub admin service contract."""
        return self.acknowledge(issue_id, actor=actor)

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
        timestamp = acknowledged_at if acknowledged_at is not None else self._clock()
        _require_aware(timestamp, "acknowledged_at")
        return self._store.mutate_by_issue_id(
            issue_id.strip(),
            lambda issue: replace(
                issue, acknowledged_by=actor.strip(), acknowledged_at=timestamp
            ),
        )

    def resolve(
        self,
        issue_id: str,
        *,
        resolved_at: datetime | None = None,
    ) -> DataIssue:
        """Resolve an issue while retaining it for history and recurrence detection."""
        if not isinstance(issue_id, str) or not issue_id.strip():
            raise ValueError("issue_id must be a non-empty string")
        timestamp = resolved_at if resolved_at is not None else self._clock()
        _require_aware(timestamp, "resolved_at")
        return self._store.mutate_by_issue_id(
            issue_id.strip(), lambda issue: replace(issue, resolved_at=timestamp)
        )

    def resolve_symbols(
        self,
        dataset_id: str,
        symbols: Sequence[str],
        *,
        codes: Sequence[str] | None = None,
        resolved_at: datetime | None = None,
    ) -> int:
        """Resolve open transient operational issues when constituent symbols recover."""
        healed_set = {str(s).strip() for s in symbols if str(s).strip()}
        if not healed_set:
            return 0
        timestamp = resolved_at if resolved_at is not None else self._clock()
        _require_aware(timestamp, "resolved_at")
        target_codes = tuple(codes) if codes is not None else TRANSIENT_OPERATIONAL_CODES

        store_fn = getattr(self._store, "resolve_symbols", None)
        if callable(store_fn):
            return int(
                store_fn(
                    dataset_id,
                    tuple(sorted(healed_set)),
                    codes=target_codes,
                    resolved_at=timestamp,
                )
            )

        code_set = set(target_codes)
        resolved_count = 0
        for issue in self.report(dataset_id=dataset_id, include_resolved=False):
            if issue.code in code_set and _symbol_issue_matches(
                issue.code, issue.symbols, healed_set
            ):
                self.resolve(issue.issue_id, resolved_at=timestamp)
                resolved_count += 1
        return resolved_count

    def resolve_symbol_gaps(
        self,
        dataset_id: str,
        symbols: tuple[str, ...] | list[str],
        *,
        codes: Sequence[str] | None = None,
        resolved_at: datetime | None = None,
    ) -> int:
        """Mark open transient symbol issues resolved when symbols are healed/refreshed."""
        return self.resolve_symbols(
            dataset_id,
            symbols,
            codes=codes,
            resolved_at=resolved_at,
        )

    def resolve_stale_issues(
        self,
        max_age_hours: float = 24.0,
        *,
        dataset_id: str | None = None,
        resolved_at: datetime | None = None,
    ) -> int:
        """Resolve open issues older than ``max_age_hours`` without deleting history (0.0 = all open)."""
        hours = float(max_age_hours)
        if hours < 0.0:
            raise ValueError("max_age_hours must be non-negative")
        timestamp = resolved_at if resolved_at is not None else self._clock()
        _require_aware(timestamp, "resolved_at")

        store_fn = getattr(self._store, "resolve_stale_issues", None)
        if callable(store_fn):
            return int(
                store_fn(
                    max_age_hours=hours,
                    dataset_id=dataset_id,
                    resolved_at=timestamp,
                )
            )

        cutoff = timestamp - timedelta(hours=hours)
        resolved_count = 0
        for issue in self.report(dataset_id=dataset_id, include_resolved=False):
            if (issue.last_seen <= cutoff) if hours <= 0.0 else (issue.last_seen < cutoff):
                self.resolve(issue.issue_id, resolved_at=timestamp)
                resolved_count += 1
        return resolved_count


def _coalesce(existing: DataIssue, observed: DataIssue) -> DataIssue:
    return replace(
        existing,
        message=observed.message,
        correlation_id=observed.correlation_id,
        last_seen=max(existing.last_seen, observed.last_seen),
        resolved_at=None,
    )


def _require_aware(value: datetime, label: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")

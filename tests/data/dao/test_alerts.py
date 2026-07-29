"""Behaviour tests for structured data-quality alerts."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

import pytest

from src.data.access import DataStatus
from src.data.access.quality import AlertManager, DataIssue, InMemoryIssueStore


UTC = timezone.utc
FIRST_SEEN = datetime(2026, 7, 22, 9, tzinfo=UTC)


def _issue(
    *,
    issue_id: str = "incoming-issue",
    last_seen: datetime = FIRST_SEEN,
    correlation_id: str = "request-1",
    symbols: tuple[str, ...] = ("SPX Index",),
    affected_dates: tuple[str, ...] = ("2026-07-21",),
    fields: tuple[str, ...] = (),
    severity: str = "warning",
) -> DataIssue:
    return DataIssue(
        issue_id=issue_id,
        dataset_id="market.daily_prices",
        code="MISSING_EXPECTED_OBSERVATION",
        severity=severity,  # type: ignore[arg-type]
        message="market.daily_prices is missing expected observations",
        symbols=symbols,
        affected_dates=affected_dates,
        fields=fields,
        first_seen=FIRST_SEEN,
        last_seen=last_seen,
        correlation_id=correlation_id,
    )


def test_issue_is_immutable_and_has_an_order_independent_fingerprint():
    """Catches issue identity changing because equivalent affected values arrive reordered."""
    first = _issue(symbols=("VIX Index", "SPX Index"), affected_dates=("2026-07-22", "2026-07-21"))
    second = _issue(symbols=("SPX Index", "VIX Index"), affected_dates=("2026-07-21", "2026-07-22"))

    assert first.symbols == ("SPX Index", "VIX Index")
    assert first.affected_dates == ("2026-07-21", "2026-07-22")
    assert first.fingerprint == second.fingerprint
    with pytest.raises(FrozenInstanceError):
        first.code = "OTHER"  # type: ignore[misc]


def test_issue_fingerprint_distinguishes_affected_fields():
    """Catches separate field failures being coalesced into one misleading alert."""
    close_price = _issue(fields=("close_price",))
    volume = _issue(fields=("volume",))

    assert close_price.fields == ("close_price",)
    assert close_price.fingerprint != volume.fingerprint


def test_record_coalesces_repeated_fingerprint_and_preserves_first_seen():
    """Catches a recurring issue creating a new dashboard alert on every validation run."""
    manager = AlertManager(InMemoryIssueStore())
    original = manager.record(_issue(issue_id="first"))
    repeated = manager.record(
        _issue(
            issue_id="second",
            last_seen=FIRST_SEEN + timedelta(minutes=5),
            correlation_id="request-2",
        )
    )

    assert repeated.issue_id == "first"
    assert repeated.first_seen == FIRST_SEEN
    assert repeated.last_seen == FIRST_SEEN + timedelta(minutes=5)
    assert repeated.correlation_id == "request-2"
    assert manager.report() == (repeated,)
    assert original.fingerprint == repeated.fingerprint


def test_acknowledge_records_actor_and_keeps_issue_visible():
    """Catches acknowledgement either being lost or incorrectly resolving an active issue."""
    manager = AlertManager(InMemoryIssueStore())
    recorded = manager.record(_issue(issue_id="ack-me"))
    acknowledged_at = FIRST_SEEN + timedelta(minutes=2)

    acknowledged = manager.acknowledge(
        recorded.issue_id, actor="risk-ops", acknowledged_at=acknowledged_at
    )

    assert acknowledged.acknowledged_by == "risk-ops"
    assert acknowledged.acknowledged_at == acknowledged_at
    assert acknowledged.resolved_at is None
    assert manager.report(dataset_id="market.daily_prices") == (acknowledged,)


def test_acknowledge_rejects_unknown_issue_id():
    """Catches an acknowledgement request silently succeeding for no persisted alert."""
    manager = AlertManager(InMemoryIssueStore())

    with pytest.raises(KeyError, match="missing"):
        manager.acknowledge("missing", actor="risk-ops", acknowledged_at=FIRST_SEEN)


def test_admin_quality_contract_is_supported_by_real_alert_manager():
    manager = AlertManager(InMemoryIssueStore())

    assert manager.get_quality_report().status is DataStatus.VALID

    warning = manager.record(_issue(issue_id="admin-warning"))
    report = manager.get_quality_report("market.daily_prices")

    assert report.status is DataStatus.DEGRADED
    assert report.issues == (warning,)
    assert report.missing == ("2026-07-21",)

    acknowledged = manager.acknowledge_issue(warning.issue_id, "risk-ops")
    assert acknowledged.acknowledged_by == "risk-ops"


def test_critical_issue_makes_admin_quality_report_invalid():
    manager = AlertManager(InMemoryIssueStore())
    manager.record(_issue(issue_id="critical", severity="critical"))

    report = manager.get_quality_report("market.daily_prices")

    assert report.status is DataStatus.INVALID
    assert report.coverage == 0.0


class _CoordinatedRecordStore(InMemoryIssueStore):
    """Forces the stale-write ordering exposed by manager-level read/modify/write."""

    def __init__(self) -> None:
        super().__init__()
        self._read_count = 0
        self._coordination_lock = Lock()
        self._both_read = Event()
        self._newer_written = Event()

    def get_by_fingerprint(self, fingerprint: str) -> DataIssue | None:
        issue = super().get_by_fingerprint(fingerprint)
        with self._coordination_lock:
            self._read_count += 1
            if self._read_count == 2:
                self._both_read.set()
        assert self._both_read.wait(timeout=5)
        return issue

    def upsert(self, issue: DataIssue) -> DataIssue:
        if issue.correlation_id == "request-older":
            assert self._newer_written.wait(timeout=5)
        result = super().upsert(issue)
        if issue.correlation_id == "request-newer":
            self._newer_written.set()
        return result


def test_concurrent_record_atomically_preserves_the_latest_observation():
    """Catches a stale coalesce overwriting a newer last_seen under concurrency."""
    store = _CoordinatedRecordStore()
    store.upsert(_issue(issue_id="seed"))
    manager = AlertManager(store)
    older = _issue(
        issue_id="older",
        last_seen=FIRST_SEEN + timedelta(minutes=5),
        correlation_id="request-older",
    )
    newer = _issue(
        issue_id="newer",
        last_seen=FIRST_SEEN + timedelta(minutes=10),
        correlation_id="request-newer",
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = tuple(executor.map(manager.record, (older, newer)))

    assert max(result.last_seen for result in results) == newer.last_seen
    assert manager.report()[0].last_seen == newer.last_seen


class _CoordinatedAcknowledgeStore(InMemoryIssueStore):
    """Forces record between a legacy acknowledgement read and write."""

    def __init__(self) -> None:
        super().__init__()
        self.acknowledgement_started = Event()
        self.record_completed = Event()

    def get_by_issue_id(self, issue_id: str) -> DataIssue | None:
        issue = super().get_by_issue_id(issue_id)
        self.acknowledgement_started.set()
        assert self.record_completed.wait(timeout=5)
        return issue

    def mutate_by_issue_id(self, issue_id, mutation):
        self.acknowledgement_started.set()
        return super().mutate_by_issue_id(issue_id, mutation)

    def upsert(self, issue: DataIssue) -> DataIssue:
        result = super().upsert(issue)
        if issue.correlation_id == "request-newer":
            self.record_completed.set()
        return result

    def mutate_by_fingerprint(self, fingerprint, mutation):
        result = super().mutate_by_fingerprint(fingerprint, mutation)
        if result.correlation_id == "request-newer":
            self.record_completed.set()
        return result


def test_acknowledge_and_record_are_one_atomic_store_mutation():
    """Catches acknowledgement racing with observation and losing either update."""
    store = _CoordinatedAcknowledgeStore()
    recorded = store.upsert(_issue(issue_id="atomic-ack"))
    manager = AlertManager(store)
    newer = _issue(
        issue_id="new-observation",
        last_seen=FIRST_SEEN + timedelta(minutes=10),
        correlation_id="request-newer",
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        acknowledgement = executor.submit(
            manager.acknowledge,
            recorded.issue_id,
            actor="risk-ops",
            acknowledged_at=FIRST_SEEN + timedelta(minutes=2),
        )
        assert store.acknowledgement_started.wait(timeout=5)
        observation = executor.submit(manager.record, newer)
        acknowledgement.result(timeout=5)
        observation.result(timeout=5)

    stored = manager.report()[0]
    assert stored.acknowledged_by == "risk-ops"
    assert stored.last_seen == newer.last_seen


def test_resolve_hides_active_issue_and_reobservation_reopens_it():
    """Catches resolved alerts remaining active or recurring failures staying hidden."""
    manager = AlertManager(InMemoryIssueStore())
    recorded = manager.record(_issue(issue_id="resolve-me"))
    resolved_at = FIRST_SEEN + timedelta(minutes=3)

    resolved = manager.resolve(recorded.issue_id, resolved_at=resolved_at)

    assert resolved.resolved_at == resolved_at
    assert manager.report() == ()
    assert manager.report(include_resolved=True) == (resolved,)

    reopened = manager.record(
        _issue(
            issue_id="recurring",
            last_seen=FIRST_SEEN + timedelta(minutes=10),
            correlation_id="request-recurring",
        )
    )

    assert reopened.issue_id == recorded.issue_id
    assert reopened.resolved_at is None
    assert manager.report() == (reopened,)


def test_resolve_requires_timezone_aware_datetime():
    """Catches ambiguous local timestamps entering durable alert state."""
    manager = AlertManager(InMemoryIssueStore())
    recorded = manager.record(_issue(issue_id="resolve-aware"))

    with pytest.raises(ValueError, match="resolved_at must be timezone-aware"):
        manager.resolve(recorded.issue_id, resolved_at=datetime(2026, 7, 22, 9))

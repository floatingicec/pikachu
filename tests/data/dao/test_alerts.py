"""Behaviour tests for structured data-quality alerts."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

import pytest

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
) -> DataIssue:
    return DataIssue(
        issue_id=issue_id,
        dataset_id="market.daily_prices",
        code="MISSING_EXPECTED_OBSERVATION",
        severity="warning",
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

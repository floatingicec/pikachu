"""Fault-injection tests for query refresh coordination."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event, Lock
import time

import pandas as pd
import pytest

from src.data.access import DataStatus, DatasetContract, HistoryRequest
from src.data.access.providers import ProviderUnavailableError
from src.data.access.quality import DataIssue, ValidationReport

from test_query_coordinator import (
    NOW,
    _Alerts,
    _CanonicalStore,
    _Provider,
    _RawStore,
    _coordinator,
    _version,
)


@pytest.fixture
def contract() -> DatasetContract:
    return DatasetContract(
        dataset_id="market.daily_prices",
        version=1,
        canonical_fields=("close_price",),
        required_fields=("close_price",),
        natural_key=("symbol", "trade_date", "field"),
        frequency="business_daily",
        freshness_target_seconds=3_600,
        maximum_usable_age_seconds=7 * 24 * 3_600,
        minimum_coverage=0.995,
        duplicate_policy="reject",
        null_limits={"close_price": 0.0},
        provider_priority=("bloomberg", "wind"),
        reconciliation_tolerance_bps=5.0,
        timezone="UTC",
        manual_override_allowed=True,
    )


@pytest.fixture
def history_request() -> HistoryRequest:
    return HistoryRequest(
        symbols=("SPX Index",),
        fields=("close_price",),
        start=NOW.date() - timedelta(days=2),
        end=NOW.date() - timedelta(days=1),
    )


class _BlockingProvider(_Provider):
    def __init__(self) -> None:
        super().__init__("bloomberg")
        self.started = Event()
        self.release = Event()
        self._count_lock = Lock()

    def fetch_history(self, request):
        self.started.set()
        assert self.release.wait(timeout=5)
        return super().fetch_history(request)


class _InvalidQuality:
    def __init__(self) -> None:
        self.calls = 0

    def validate(self, frame, contract, calendar, **kwargs):
        self.calls += 1
        issue = DataIssue(
            issue_id="invalid-frame",
            dataset_id=contract.dataset_id,
            code="DUPLICATE_NATURAL_KEY",
            severity="critical",
            message="provider frame contains duplicate natural keys",
            symbols=("SPX Index",),
            affected_dates=("2026-07-21",),
            fields=("close_price",),
            first_seen=NOW,
            last_seen=NOW,
            correlation_id=kwargs["correlation_id"],
        )
        return ValidationReport(
            status=DataStatus.INVALID,
            coverage=1.0,
            missing=(),
            issues=(issue,),
        )


def test_concurrent_requests_share_one_refresh(contract, history_request):
    """Catches eight stale callers launching eight identical provider refreshes."""
    provider = _BlockingProvider()
    store = _CanonicalStore()
    coordinator = _coordinator(contract, store, {"bloomberg": provider})

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(coordinator.history, history_request) for _ in range(8)]
        assert provider.started.wait(timeout=5)
        provider.release.set()
        results = [future.result(timeout=5) for future in futures]

    assert provider.fetch_calls == 1
    assert all(result.status is DataStatus.VALID for result in results)
    assert all(result.data is not None for result in results)


def test_invalid_provider_data_is_never_published_and_is_alerted(contract, history_request):
    """Catches quality-invalid provider rows becoming visible canonical data."""
    store = _CanonicalStore()
    alerts = _Alerts()
    raw_store = _RawStore()
    provider = _Provider("bloomberg")

    result = _coordinator(
        contract,
        store,
        {"bloomberg": provider},
        raw_store=raw_store,
        alerts=alerts,
        quality_engine=_InvalidQuality(),
    ).history(history_request)

    assert result.status is DataStatus.INVALID
    assert store.published == []
    assert len(raw_store.batches) == 1
    assert any(issue.code == "DUPLICATE_NATURAL_KEY" for issue in alerts.issues)


def test_open_bloomberg_breaker_does_not_block_wind_or_canonical_reads(contract, history_request):
    """Catches one failed provider disabling unrelated provider and storage boundaries."""
    primary = _Provider("bloomberg", error=ProviderUnavailableError("offline"))
    secondary = _Provider("wind")
    store = _CanonicalStore()
    coordinator = _coordinator(contract, store, {"bloomberg": primary, "wind": secondary})

    first = coordinator.history(history_request)
    store.version = _version(history_request, available_at=NOW - timedelta(hours=2), source="wind")
    second = coordinator.history(history_request)

    assert first.status is DataStatus.DEGRADED
    assert second.status is DataStatus.DEGRADED
    assert primary.fetch_calls == 1
    assert secondary.fetch_calls == 2
    assert store.read_calls >= 2


def test_storage_read_failure_still_attempts_provider_refresh(contract, history_request):
    """Catches a canonical read outage preventing an independent provider recovery."""
    class BrokenStore(_CanonicalStore):
        def read_history(self, request):
            self.read_calls += 1
            raise RuntimeError("canonical database unavailable")

    provider = _Provider("bloomberg")
    store = BrokenStore()

    alerts = _Alerts()
    result = _coordinator(
        contract, store, {"bloomberg": provider}, alerts=alerts
    ).history(history_request)

    assert provider.fetch_calls == 1
    assert result.status is DataStatus.DEGRADED
    assert any(w.code == "CANONICAL_READ_FAILED" and w.severity == "critical" for w in result.warnings)
    assert any(issue.code == "CANONICAL_READ_FAILED" for issue in alerts.issues)


def test_open_breaker_is_recorded_as_quality_issue(contract, history_request):
    """Catches breaker-open skipped refreshes disappearing from the issue ledger."""
    primary = _Provider("bloomberg", error=ProviderUnavailableError("offline"))
    secondary = _Provider("wind", error=ProviderUnavailableError("offline"))
    alerts = _Alerts()
    coordinator = _coordinator(
        contract, _CanonicalStore(), {"bloomberg": primary, "wind": secondary}, alerts=alerts
    )

    coordinator.history(history_request)
    coordinator.history(history_request)

    assert any(issue.code == "PROVIDER_BREAKER_OPEN" for issue in alerts.issues)


def test_degraded_quality_result_includes_concrete_issue_warning(contract, history_request):
    """Catches a non-valid result showing only a generic banner with no actionable issue."""
    class DegradedQuality:
        def validate(self, frame, resolved, calendar, **kwargs):
            issue = DataIssue(
                issue_id="coverage-gap", dataset_id=resolved.dataset_id,
                code="MISSING_EXPECTED_ROWS", severity="warning",
                message="one expected date is missing", symbols=("SPX Index",),
                affected_dates=("2026-07-21",), fields=("close_price",),
                first_seen=NOW, last_seen=NOW,
                correlation_id=kwargs["correlation_id"],
            )
            return ValidationReport(
                status=DataStatus.DEGRADED, coverage=0.999, missing=("2026-07-21",),
                issues=(issue,),
            )

    result = _coordinator(
        contract, _CanonicalStore(), {"bloomberg": _Provider("bloomberg")},
        quality_engine=DegradedQuality(),
    ).history(history_request)

    assert result.status is DataStatus.DEGRADED
    assert any(w.code == "MISSING_EXPECTED_ROWS" for w in result.warnings)


def test_symbol_and_field_order_share_flight_but_each_caller_keeps_requested_order(
    contract, history_request
):
    """Catches equivalent set requests duplicating refresh or inheriting the leader's display order."""
    contract = DatasetContract(
        dataset_id=contract.dataset_id, version=contract.version,
        canonical_fields=("close_price", "open_price"), required_fields=("close_price", "open_price"),
        natural_key=contract.natural_key, frequency=contract.frequency,
        freshness_target_seconds=contract.freshness_target_seconds,
        maximum_usable_age_seconds=contract.maximum_usable_age_seconds,
        minimum_coverage=contract.minimum_coverage, duplicate_policy=contract.duplicate_policy,
        null_limits={"close_price": 0.0, "open_price": 0.0},
        provider_priority=("bloomberg",),
        reconciliation_tolerance_bps=contract.reconciliation_tolerance_bps,
        timezone=contract.timezone, manual_override_allowed=contract.manual_override_allowed,
    )
    frame = pd.DataFrame(
        {
            ("SPX Index", "close_price"): [10.0, 11.0],
            ("SPX Index", "open_price"): [9.0, 10.0],
            ("NDX Index", "close_price"): [20.0, 21.0],
            ("NDX Index", "open_price"): [19.0, 20.0],
        }, index=pd.to_datetime(["2026-07-20", "2026-07-21"]),
    )
    provider = _BlockingProvider()
    provider.frame = frame
    first = HistoryRequest(
        symbols=("SPX Index", "NDX Index"), fields=("close_price", "open_price"),
        start=history_request.start, end=history_request.end,
    )
    second = HistoryRequest(
        symbols=("NDX Index", "SPX Index"), fields=("open_price", "close_price"),
        start=history_request.start, end=history_request.end,
    )
    coordinator = _coordinator(contract, _CanonicalStore(), {"bloomberg": provider})

    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(coordinator.history, first)
        assert provider.started.wait(timeout=5)
        two = pool.submit(coordinator.history, second)
        provider.release.set()
        first_result, second_result = one.result(timeout=5), two.result(timeout=5)

    assert provider.fetch_calls == 1
    assert first_result.data is not None and second_result.data is not None
    assert first_result.data.columns.tolist() == [
        ("SPX Index", "close_price"), ("SPX Index", "open_price"),
        ("NDX Index", "close_price"), ("NDX Index", "open_price"),
    ]
    assert second_result.data.columns.tolist() == [
        ("NDX Index", "open_price"), ("NDX Index", "close_price"),
        ("SPX Index", "open_price"), ("SPX Index", "close_price"),
    ]


def test_leader_timeout_is_bounded_and_late_refresh_cannot_publish(contract, history_request):
    """Catches the leader blocking indefinitely and a timed-out refresh publishing later."""
    provider = _BlockingProvider()
    store = _CanonicalStore()
    coordinator = _coordinator(
        contract, store, {"bloomberg": provider}, wait_timeout_seconds=0.05
    )

    started = time.monotonic()
    result = coordinator.history(history_request)
    elapsed = time.monotonic() - started
    provider.release.set()
    time.sleep(0.1)

    assert elapsed < 0.5
    assert result.status is DataStatus.UNAVAILABLE
    assert any(w.code == "REFRESH_WAIT_TIMEOUT" for w in result.warnings)
    assert store.published == []


def test_timeout_cancels_refresh_paused_before_atomic_publication_claim(contract, history_request):
    """Catches a timeout between final refresh preparation and the publication claim."""
    entered_prepublication = Event()
    release_prepublication = Event()

    def pause_before_publication() -> None:
        entered_prepublication.set()
        assert release_prepublication.wait(timeout=5)

    store = _CanonicalStore()
    with (
        ThreadPoolExecutor(max_workers=1) as refresh_executor,
        ThreadPoolExecutor(max_workers=1) as caller_executor,
    ):
        coordinator = _coordinator(
            contract,
            store,
            {"bloomberg": _Provider("bloomberg")},
            executor=refresh_executor,
            wait_timeout_seconds=1.0,
            before_publish=pause_before_publication,
        )

        caller = caller_executor.submit(coordinator.history, history_request)
        assert entered_prepublication.wait(timeout=5)
        result = caller.result(timeout=5)
        release_prepublication.set()

    assert result.status is DataStatus.UNAVAILABLE
    assert any(w.code == "REFRESH_WAIT_TIMEOUT" for w in result.warnings)
    assert store.published == []


def test_timeout_after_publication_claim_reports_in_progress_and_allows_commit(contract, history_request):
    """Catches a caller misreporting a claimed, still-running publication as cancelled."""
    entered_publish = Event()
    release_publish = Event()

    class _BlockingPublishStore(_CanonicalStore):
        def publish_version(self, batch):
            entered_publish.set()
            assert release_publish.wait(timeout=5)
            return super().publish_version(batch)

    class _WaitForPublicationFuture:
        """Start the caller deadline only after the real store has been entered."""

        def __init__(self, inner) -> None:
            self._inner = inner

        def result(self, timeout=None):
            assert entered_publish.wait(timeout=1)
            return self._inner.result(timeout=timeout)

        def done(self):
            return self._inner.done()

    class _WaitForPublicationExecutor:
        def __init__(self) -> None:
            self._inner = ThreadPoolExecutor(max_workers=1)

        def submit(self, fn, /, *args, **kwargs):
            return _WaitForPublicationFuture(self._inner.submit(fn, *args, **kwargs))

        def shutdown(self) -> None:
            self._inner.shutdown(wait=True)

    store = _BlockingPublishStore(
        _version(history_request, available_at=NOW - timedelta(hours=2))
    )
    refresh_executor = _WaitForPublicationExecutor()
    caller_executor = ThreadPoolExecutor(max_workers=1)
    try:
        coordinator = _coordinator(
            contract,
            store,
            {"bloomberg": _Provider("bloomberg")},
            executor=refresh_executor,
            wait_timeout_seconds=0.05,
        )

        caller = caller_executor.submit(coordinator.history, history_request)
        result = caller.result(timeout=1)
    finally:
        # Release publication before joining either executor, even if an assertion above fails.
        release_publish.set()
        caller_executor.shutdown(wait=True)
        refresh_executor.shutdown()

    assert result.status is DataStatus.DEGRADED
    assert result.data is not None
    warning = next(w for w in result.warnings if w.code == "REFRESH_PUBLICATION_IN_PROGRESS")
    assert warning.severity == "critical"
    assert "may still complete" in warning.message
    assert "retry" in warning.message
    assert len(store.published) == 1


def test_postclaim_timeout_without_usable_fallback_is_unavailable_and_critical(contract, history_request):
    """Catches an in-progress publication masquerading as usable data without a fallback."""
    entered_publish = Event()
    release_publish = Event()

    class _BlockingPublishStore(_CanonicalStore):
        def publish_version(self, batch):
            entered_publish.set()
            assert release_publish.wait(timeout=1)
            return super().publish_version(batch)

    class _WaitForPublicationFuture:
        def __init__(self, inner) -> None:
            self._inner = inner

        def result(self, timeout=None):
            assert entered_publish.wait(timeout=1)
            return self._inner.result(timeout=timeout)

        def done(self):
            return self._inner.done()

    class _WaitForPublicationExecutor:
        def __init__(self) -> None:
            self._inner = ThreadPoolExecutor(max_workers=1)

        def submit(self, fn, /, *args, **kwargs):
            return _WaitForPublicationFuture(self._inner.submit(fn, *args, **kwargs))

        def shutdown(self) -> None:
            self._inner.shutdown(wait=True)

    refresh_executor = _WaitForPublicationExecutor()
    caller_executor = ThreadPoolExecutor(max_workers=1)
    try:
        coordinator = _coordinator(
            contract,
            _BlockingPublishStore(),
            {"bloomberg": _Provider("bloomberg")},
            executor=refresh_executor,
            wait_timeout_seconds=0.05,
        )

        result = caller_executor.submit(coordinator.history, history_request).result(timeout=1)
    finally:
        release_publish.set()
        caller_executor.shutdown(wait=True)
        refresh_executor.shutdown()

    assert result.status is DataStatus.UNAVAILABLE
    assert result.data is None
    warning = next(w for w in result.warnings if w.code == "REFRESH_PUBLICATION_IN_PROGRESS")
    assert warning.severity == "critical"

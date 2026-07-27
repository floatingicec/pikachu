"""Fault-injection tests for query refresh coordination."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event, Lock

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

    result = _coordinator(contract, store, {"bloomberg": provider}).history(history_request)

    assert provider.fetch_calls == 1
    assert result.status is DataStatus.VALID

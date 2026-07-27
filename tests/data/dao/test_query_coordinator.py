"""Behaviour tests for the unified market-history query coordinator."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Lock
import time

import pandas as pd
import pytest

from src.data.access import (
    AccessPolicy,
    DataUnavailableError,
    DataStatus,
    DatasetContract,
    DatasetRegistry,
    HistoryRequest,
)
from src.data.access.providers import ProviderBatch, ProviderUnavailableError
from src.data.access.quality import QualityEngine
from src.data.access.storage import CanonicalVersion, RawWriteReceipt
from src.data.access.storage.raw_parquet import frame_content_hash


UTC = timezone.utc
NOW = datetime(2026, 7, 22, 12, tzinfo=UTC)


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
        start=date(2026, 7, 20),
        end=date(2026, 7, 21),
    )


def _canonical_frame(value: float = 6335.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["SPX Index", "SPX Index"],
            "field": ["close_price", "close_price"],
            "trade_date": pd.to_datetime(["2026-07-20", "2026-07-21"]),
            "close_price": [6310.0, value],
        }
    )


def _version(
    request: HistoryRequest,
    *,
    available_at: datetime,
    source: str = "bloomberg",
    status: DataStatus = DataStatus.VALID,
    coverage: float = 1.0,
    value: float = 6335.0,
) -> CanonicalVersion:
    frame = _canonical_frame(value)
    return CanonicalVersion(
        version_id=f"version-{source}-{int(available_at.timestamp())}",
        dataset_id="market.daily_prices",
        contract_version=1,
        request=request,
        frame=frame,
        source=source,
        provider_timestamp=available_at,
        available_at=available_at,
        ingested_at=available_at,
        quality_status=status,
        coverage=coverage,
        raw_uri=f"raw://{source}/market/daily_prices/request.parquet",
        content_hash=frame_content_hash(frame),
        is_manual_override=False,
        published=True,
    )


class _CanonicalStore:
    def __init__(self, version: CanonicalVersion | None = None, *, events: list[str] | None = None):
        self.version = version
        self.events = events if events is not None else []
        self.read_calls = 0
        self.published = []

    def read_history(self, request: HistoryRequest) -> CanonicalVersion | None:
        self.read_calls += 1
        self.events.append("read")
        return self.version

    def publish_version(self, batch):
        self.events.append("publish")
        self.published.append(batch)
        self.version = CanonicalVersion(
            version_id=batch.version_id,
            dataset_id=batch.dataset_id,
            contract_version=batch.contract_version,
            request=batch.request,
            frame=batch.frame,
            source=batch.source,
            provider_timestamp=batch.provider_timestamp,
            available_at=batch.available_at,
            ingested_at=batch.ingested_at,
            quality_status=batch.quality_status,
            coverage=batch.coverage,
            raw_uri=batch.raw_uri,
            content_hash=batch.content_hash,
            is_manual_override=batch.is_manual_override,
            published=True,
        )
        return self.version


class _RawStore:
    def __init__(self, *, events: list[str] | None = None):
        self.events = events if events is not None else []
        self.batches = []

    def write_batch(self, batch: ProviderBatch) -> RawWriteReceipt:
        self.events.append("raw")
        self.batches.append(batch)
        return RawWriteReceipt(
            path=Path("raw") / f"{batch.request_id}.parquet",
            content_hash=frame_content_hash(batch.frame),
            provider=batch.provider,
            dataset_id="market.daily_prices",
            request_id=batch.request_id,
            received_at=batch.received_at,
            row_count=len(batch.frame),
        )


class _Alerts:
    def __init__(self, *, events: list[str] | None = None):
        self.events = events if events is not None else []
        self.issues = []

    def record(self, issue):
        self.events.append("alert")
        self.issues.append(issue)
        return issue


class _Provider:
    def __init__(
        self,
        name: str,
        frame: pd.DataFrame | None = None,
        *,
        error: Exception | None = None,
        events: list[str] | None = None,
    ) -> None:
        self.name = name
        self.frame = frame if frame is not None else pd.DataFrame(
            {"SPX Index": [6310.0, 6335.0]},
            index=pd.to_datetime(["2026-07-20", "2026-07-21"]),
        )
        self.error = error
        self.events = events if events is not None else []
        self.fetch_calls = 0

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
        self.events.append(f"fetch:{self.name}")
        self.fetch_calls += 1
        if self.error is not None:
            raise self.error
        return ProviderBatch(
            request_id=f"{self.name}-{self.fetch_calls}",
            provider=self.name,
            request=request,
            frame=self.frame,
            received_at=NOW,
            provider_timestamp=NOW,
        )


class _RecordingQualityEngine(QualityEngine):
    def __init__(self, *, events: list[str] | None = None):
        super().__init__(clock=lambda: NOW)
        self.events = events if events is not None else []

    def validate(self, *args, **kwargs):
        self.events.append("validate")
        return super().validate(*args, **kwargs)


def _coordinator(
    contract: DatasetContract,
    store: _CanonicalStore,
    providers: dict[str, _Provider],
    *,
    raw_store: _RawStore | None = None,
    alerts: _Alerts | None = None,
    quality_engine: QualityEngine | None = None,
):
    from src.data.access.query import QueryCoordinator

    return QueryCoordinator(
        registry=DatasetRegistry((contract,)),
        providers=providers,
        canonical_store=store,
        raw_store=raw_store or _RawStore(),
        quality_engine=quality_engine or QualityEngine(clock=lambda: NOW),
        alerts=alerts or _Alerts(),
        calendar=lambda request, resolved: pd.bdate_range(request.start, request.end),
        clock=lambda: NOW,
        breaker_failure_threshold=1,
        breaker_cooldown_seconds=60.0,
        wait_timeout_seconds=5.0,
    )


def test_current_canonical_data_avoids_provider(
    contract: DatasetContract, history_request: HistoryRequest
):
    """Catches a fresh validated canonical version triggering needless vendor I/O."""
    provider = _Provider("bloomberg")
    store = _CanonicalStore(_version(history_request, available_at=NOW - timedelta(minutes=5)))

    result = _coordinator(contract, store, {"bloomberg": provider}).history(history_request)

    assert result.status is DataStatus.VALID
    assert provider.fetch_calls == 0
    assert result.data is not None
    assert result.data.index.equals(pd.DatetimeIndex(["2026-07-20", "2026-07-21"], name="datetime"))
    assert result.data.columns.tolist() == ["SPX Index"]


def test_provider_failure_returns_validated_stale_data_with_warning(
    contract: DatasetContract, history_request: HistoryRequest
):
    """Catches an outage hiding an otherwise usable stale canonical version."""
    stale = _version(history_request, available_at=NOW - timedelta(hours=2), source="canonical")
    provider = _Provider("bloomberg", error=ProviderUnavailableError("terminal offline"))
    alerts = _Alerts()

    result = _coordinator(contract, _CanonicalStore(stale), {"bloomberg": provider}, alerts=alerts).history(
        HistoryRequest(
            symbols=history_request.symbols,
            fields=history_request.fields,
            start=history_request.start,
            end=history_request.end,
            policy=AccessPolicy.INTERACTIVE,
        )
    )

    assert result.status is DataStatus.DEGRADED
    assert result.source == stale.source
    assert any(warning.code == "PRIMARY_REFRESH_FAILED" for warning in result.warnings)
    assert any(issue.code == "PRIMARY_REFRESH_FAILED" for issue in alerts.issues)


def test_expired_fallback_is_unavailable(
    contract: DatasetContract, history_request: HistoryRequest
):
    """Catches a canonical version beyond its maximum age being shown as usable."""
    expired = _version(history_request, available_at=NOW - timedelta(days=8), source="canonical")
    provider = _Provider("bloomberg", error=ProviderUnavailableError("terminal offline"))

    result = _coordinator(contract, _CanonicalStore(expired), {"bloomberg": provider}).history(history_request)

    assert result.status is DataStatus.UNAVAILABLE
    with pytest.raises(DataUnavailableError):
        result.require_usable()


def test_provider_priority_uses_secondary_only_after_primary_fails(
    contract: DatasetContract, history_request: HistoryRequest
):
    """Catches provider iteration ignoring the contract's declared source priority."""
    events: list[str] = []
    primary = _Provider("bloomberg", error=ProviderUnavailableError("offline"), events=events)
    secondary = _Provider("wind", events=events)
    store = _CanonicalStore(events=events)

    result = _coordinator(
        contract, store, {"bloomberg": primary, "wind": secondary}, raw_store=_RawStore(events=events)
    ).history(history_request)

    assert events.index("fetch:bloomberg") < events.index("fetch:wind")
    assert primary.fetch_calls == 1
    assert secondary.fetch_calls == 1
    assert result.status is DataStatus.DEGRADED
    assert result.source == "wind"


def test_refresh_persists_raw_before_normalizing_validating_and_publishing(
    contract: DatasetContract, history_request: HistoryRequest
):
    """Catches transformed or un-audited provider data reaching canonical publication."""
    events: list[str] = []
    store = _CanonicalStore(events=events)
    raw_store = _RawStore(events=events)
    provider = _Provider("bloomberg", events=events)
    quality = _RecordingQualityEngine(events=events)

    result = _coordinator(
        contract, store, {"bloomberg": provider}, raw_store=raw_store, quality_engine=quality
    ).history(history_request)

    assert result.status is DataStatus.VALID
    assert events.index("raw") < events.index("validate") < events.index("publish")
    assert len(raw_store.batches) == 1
    assert len(store.published) == 1


def test_result_frame_is_a_private_copy_of_the_canonical_data(
    contract: DatasetContract, history_request: HistoryRequest
):
    """Catches one caller mutating another caller's returned history result."""
    store = _CanonicalStore(_version(history_request, available_at=NOW - timedelta(minutes=5)))
    coordinator = _coordinator(contract, store, {"bloomberg": _Provider("bloomberg")})

    first = coordinator.history(history_request)
    assert first.data is not None
    first.data.loc[pd.Timestamp("2026-07-20"), "SPX Index"] = 1.0
    second = coordinator.history(history_request)

    assert second.data is not None
    assert second.data.loc[pd.Timestamp("2026-07-20"), "SPX Index"] == 6310.0

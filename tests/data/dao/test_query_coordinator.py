"""Behaviour tests for the unified market-history query coordinator."""

from __future__ import annotations

from dataclasses import replace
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
    RefreshRequest,
)
from src.data.access.providers import ProviderBatch, ProviderUnavailableError
from src.data.access.quality import QualityEngine
from src.data.access.storage import CanonicalVersion, RawWriteReceipt
from src.data.access.storage.raw_parquet import frame_content_hash
from src.data.access.types import RefreshJobResult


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
    frame: pd.DataFrame | None = None,
) -> CanonicalVersion:
    frame = frame if frame is not None else _canonical_frame(value)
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
    snapshot_store=None,
    executor=None,
    wait_timeout_seconds: float = 5.0,
    before_publish=None,
    curve_snapshot_refresh=None,
):
    from src.data.access.query import QueryCoordinator

    return QueryCoordinator(
        registry=DatasetRegistry((contract,)),
        providers=providers,
        canonical_store=store,
        raw_store=raw_store or _RawStore(),
        quality_engine=quality_engine or QualityEngine(clock=lambda: NOW),
        alerts=alerts or _Alerts(),
        snapshot_store=snapshot_store,
        executor=executor,
        calendar=lambda request, resolved: pd.bdate_range(request.start, request.end),
        clock=lambda: NOW,
        breaker_failure_threshold=1,
        breaker_cooldown_seconds=60.0,
        wait_timeout_seconds=wait_timeout_seconds,
        before_publish=before_publish,
        curve_snapshot_refresh=curve_snapshot_refresh,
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


def test_admin_refresh_forces_provider_even_when_canonical_data_is_current(
    contract: DatasetContract, history_request: HistoryRequest
):
    provider = _Provider("bloomberg")
    store = _CanonicalStore(
        _version(history_request, available_at=NOW - timedelta(minutes=5))
    )
    coordinator = _coordinator(contract, store, {"bloomberg": provider})

    job = coordinator.refresh(
        RefreshRequest(
            dataset_id="market.daily_prices",
            symbols=("SPX Index",),
            force=True,
        )
    )

    assert job.status == "COMPLETED"
    assert job.records_updated == 2
    assert provider.fetch_calls == 1


def test_admin_refresh_rejects_missing_symbol_scope(contract: DatasetContract):
    coordinator = _coordinator(contract, _CanonicalStore(), {})

    job = coordinator.refresh(
        RefreshRequest(dataset_id="market.daily_prices", force=True)
    )

    assert job.status == "FAILED"
    assert "symbol" in (job.message or "").lower()


def test_admin_refresh_reports_unsupported_dataset(contract: DatasetContract):
    coordinator = _coordinator(contract, _CanonicalStore(), {})

    job = coordinator.refresh(
        RefreshRequest(dataset_id="unregistered.dataset_id", force=True)
    )

    assert job.status == "UNSUPPORTED"
    assert "contract" in (job.message or "").lower()


def test_admin_refresh_delegates_curve_snapshots_to_governed_service(
    contract: DatasetContract,
):
    called = []

    def refresh(request):
        called.append(request)
        return RefreshJobResult(
            job_id="curve-job",
            dataset_id=request.dataset_id,
            status="COMPLETED",
            started_at=NOW,
            completed_at=NOW,
            records_updated=2,
        )

    coordinator = _coordinator(
        contract,
        _CanonicalStore(),
        {},
        curve_snapshot_refresh=refresh,
    )

    job = coordinator.refresh(
        RefreshRequest(
            dataset_id="curves.snapshots",
            symbols=("USD-IRS",),
            force=True,
        )
    )

    assert job.status == "COMPLETED"
    assert job.records_updated == 2
    assert called[0].symbols == ("USD-IRS",)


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


class _SnapshotManifest:
    snapshot_id = "a" * 64
    dataset_id = "market.daily_prices"
    dataset_version = "snapshot-version"
    contract_version = 1
    created_at = NOW - timedelta(days=1)
    path = Path("snapshot.parquet")
    content_hash = "b" * 64


class _SnapshotStore:
    def __init__(self, frame: pd.DataFrame | None = None):
        self.frame = frame if frame is not None else _canonical_frame()
        self.resolve_calls = 0
        self.read_calls = 0

    def resolve(self, snapshot_id: str):
        self.resolve_calls += 1
        return _SnapshotManifest()

    def read_history(self, snapshot_id: str, request: HistoryRequest) -> pd.DataFrame:
        self.read_calls += 1
        return self.frame.copy(deep=True)


@pytest.mark.parametrize(
    "pinned_request",
    [
        HistoryRequest(
            symbols=("SPX Index",), fields=("close_price",),
            start=date(2026, 7, 20), end=date(2026, 7, 21),
            policy=AccessPolicy.BACKTEST, snapshot_id="a" * 64,
        ),
        HistoryRequest(
            symbols=("SPX Index",), fields=("close_price",),
            start=date(2026, 7, 20), end=date(2026, 7, 21),
            snapshot_id="a" * 64, knowledge_cutoff=NOW,
        ),
    ],
)
def test_pinned_history_uses_only_snapshot_and_never_live_sources(contract, pinned_request):
    """Catches pinned/backtest requests reading mutable canonical or provider data."""
    snapshot = _SnapshotStore()
    provider = _Provider("bloomberg")
    canonical = _CanonicalStore(_version(pinned_request, available_at=NOW))

    result = _coordinator(
        contract, canonical, {"bloomberg": provider}, snapshot_store=snapshot
    ).history(pinned_request)

    assert result.status is DataStatus.VALID
    assert result.snapshot_id == pinned_request.snapshot_id
    assert snapshot.read_calls == 1
    assert canonical.read_calls == 0
    assert provider.fetch_calls == 0


def test_backtest_without_pinned_snapshot_is_unavailable_without_live_io(contract, history_request):
    """Catches an unpinned backtest silently reading today's mutable data."""
    request = replace(history_request, policy=AccessPolicy.BACKTEST, knowledge_cutoff=NOW)
    provider = _Provider("bloomberg")
    canonical = _CanonicalStore(_version(request, available_at=NOW))

    result = _coordinator(contract, canonical, {"bloomberg": provider}).history(request)

    assert result.status is DataStatus.UNAVAILABLE
    assert any(w.code == "BACKTEST_SNAPSHOT_REQUIRED" for w in result.warnings)
    assert canonical.read_calls == 0
    assert provider.fetch_calls == 0


def test_snapshot_newer_than_knowledge_cutoff_is_rejected_without_live_io(contract, history_request):
    """Catches point-in-time reads seeing snapshot evidence created after their cutoff."""
    request = replace(
        history_request, policy=AccessPolicy.BACKTEST, snapshot_id="a" * 64,
        knowledge_cutoff=NOW - timedelta(days=2),
    )
    snapshot = _SnapshotStore()
    provider = _Provider("bloomberg")

    result = _coordinator(
        contract, _CanonicalStore(), {"bloomberg": provider}, snapshot_store=snapshot
    ).history(request)

    assert result.status is DataStatus.UNAVAILABLE
    assert any(w.code == "SNAPSHOT_AFTER_KNOWLEDGE_CUTOFF" for w in result.warnings)
    assert provider.fetch_calls == 0


def test_fresh_canonical_slice_is_revalidated_against_active_contract(contract, history_request):
    """Catches persisted quality flags bypassing validation of the exact requested slice."""
    frame = _canonical_frame()
    frame["close_price"] = pd.Series([None, None], dtype="Float64")
    invalid = _version(
        history_request, available_at=NOW - timedelta(minutes=5), frame=frame
    )
    provider = _Provider("bloomberg", error=ProviderUnavailableError("offline"))
    alerts = _Alerts()

    result = _coordinator(
        contract, _CanonicalStore(invalid), {"bloomberg": provider}, alerts=alerts
    ).history(history_request)

    assert result.status is DataStatus.INVALID
    assert any(w.code == "NULL_LIMIT_EXCEEDED" for w in result.warnings)
    assert any(issue.code == "NULL_LIMIT_EXCEEDED" for issue in alerts.issues)


@pytest.mark.parametrize("wrong_attribute", ["dataset_id", "contract_version"])
def test_canonical_identity_must_match_active_contract(
    contract, history_request, wrong_attribute
):
    """Catches a foreign dataset/schema version being served under today's contract."""
    version = _version(history_request, available_at=NOW - timedelta(minutes=5))
    object.__setattr__(
        version, wrong_attribute,
        "market.other" if wrong_attribute == "dataset_id" else 2,
    )
    provider = _Provider("bloomberg", error=ProviderUnavailableError("offline"))

    result = _coordinator(contract, _CanonicalStore(version), {"bloomberg": provider}).history(
        history_request
    )

    assert result.status is DataStatus.INVALID
    assert any(w.code == "CANONICAL_CONTRACT_MISMATCH" for w in result.warnings)


def test_refresh_fetches_all_canonical_fields_then_projects_public_request(history_request):
    """Catches a close-only request publishing nulls for other required canonical fields."""
    contract = DatasetContract(
        dataset_id="market.daily_prices", version=1,
        canonical_fields=("close_price", "open_price"),
        required_fields=("close_price", "open_price"),
        natural_key=("symbol", "trade_date", "field"), frequency="business_daily",
        freshness_target_seconds=3_600, maximum_usable_age_seconds=86_400,
        minimum_coverage=1.0, duplicate_policy="reject",
        null_limits={"close_price": 0.0, "open_price": 0.0},
        provider_priority=("bloomberg",), reconciliation_tolerance_bps=5.0,
        timezone="UTC", manual_override_allowed=True,
    )
    frame = pd.DataFrame(
        {
            ("SPX Index", "close_price"): [6310.0, 6335.0],
            ("SPX Index", "open_price"): [6290.0, 6320.0],
        },
        index=pd.to_datetime(["2026-07-20", "2026-07-21"]),
    )
    provider = _Provider("bloomberg", frame=frame)
    store = _CanonicalStore()

    result = _coordinator(contract, store, {"bloomberg": provider}).history(history_request)

    assert provider.fetch_calls == 1
    assert store.published[0].request.fields == ("close_price", "open_price")
    assert not store.published[0].frame[["close_price", "open_price"]].isna().any().any()
    assert result.status is DataStatus.VALID
    assert result.data is not None and result.data.columns.tolist() == ["SPX Index"]

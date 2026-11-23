"""Freshness-aware coordination for validated market-history reads."""

from __future__ import annotations

from concurrent.futures import Executor, Future, ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from threading import Event, Lock, RLock
from typing import Callable, Mapping
import uuid

import pandas as pd

from .contracts import DatasetContract, DatasetRegistry
from .providers import MarketDataProvider, ProviderBatch
from .quality import AlertManager, DataIssue, QualityEngine, ValidationReport
from .requests import HistoryRequest, RefreshRequest
from .storage import (
    CanonicalBatch,
    CanonicalMarketStore,
    CanonicalVersion,
    RawStore,
    SnapshotStore,
)
from .types import DataInvalidError, DataUnavailableError, DataStatus, DataLineage, DataResult, DataWarning, RefreshJobResult


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class _Flight:
    future: Future[DataResult[pd.DataFrame]] | None = None
    cancelled: Event = field(default_factory=Event)
    participants: int = 0
    _publication_lock: Lock = field(default_factory=Lock, repr=False)
    _publication_claimed: bool = field(default=False, init=False, repr=False)
    _data_lock: Lock = field(default_factory=Lock, repr=False)

    def cancel(self) -> bool:
        """Attempt cancellation and return whether that cancellation won."""
        with self._publication_lock:
            if self._publication_claimed:
                return False
            self.cancelled.set()
            return True

    def claim_publication(self) -> bool:
        """Make cancellation and publication ordering deterministic without serializing I/O."""
        with self._publication_lock:
            if self.cancelled.is_set():
                return False
            self._publication_claimed = True
            return True


@dataclass
class _Breaker:
    failures: int = 0
    opened_at: datetime | None = None


class QueryCoordinator:
    """Resolve canonical history, refreshing it through injectable boundaries."""

    def __init__(
        self,
        *,
        registry: DatasetRegistry,
        providers: Mapping[str, MarketDataProvider],
        canonical_store: CanonicalMarketStore,
        raw_store: RawStore,
        quality_engine: QualityEngine,
        alerts: AlertManager,
        calendar: Callable[[HistoryRequest, DatasetContract], object],
        snapshot_store: SnapshotStore | None = None,
        executor: Executor | None = None,
        clock: Callable[[], datetime] = _utc_now,
        breaker_failure_threshold: int = 3,
        breaker_cooldown_seconds: float = 60.0,
        wait_timeout_seconds: float = 30.0,
        max_refresh_workers: int = 4,
        before_publish: Callable[[], None] | None = None,
        curve_snapshot_refresh: Callable[[RefreshRequest], RefreshJobResult] | None = None,
    ) -> None:
        if not isinstance(registry, DatasetRegistry):
            raise TypeError("registry must be a DatasetRegistry")
        if breaker_failure_threshold < 1:
            raise ValueError("breaker_failure_threshold must be positive")
        if breaker_cooldown_seconds < 0 or wait_timeout_seconds <= 0:
            raise ValueError("breaker cooldown and wait timeout must be bounded")
        if max_refresh_workers < 1:
            raise ValueError("max_refresh_workers must be positive")
        if before_publish is not None and not callable(before_publish):
            raise TypeError("before_publish must be callable when provided")
        if curve_snapshot_refresh is not None and not callable(curve_snapshot_refresh):
            raise TypeError("curve_snapshot_refresh must be callable when provided")
        self._registry = registry
        self._providers = dict(providers)
        self._canonical_store = canonical_store
        self._raw_store = raw_store
        self._quality = quality_engine
        self._alerts = alerts
        self._calendar = calendar
        self._snapshot_store = snapshot_store
        self._executor = executor or ThreadPoolExecutor(
            max_workers=max_refresh_workers, thread_name_prefix="data-refresh"
        )
        self._clock = clock
        self._breaker_threshold = breaker_failure_threshold
        self._breaker_cooldown = float(breaker_cooldown_seconds)
        self._wait_timeout = float(wait_timeout_seconds)
        self._before_publish = before_publish
        self._curve_snapshot_refresh = curve_snapshot_refresh
        self._lock = RLock()
        self._flights: dict[tuple[object, ...], _Flight] = {}
        self._breakers: dict[tuple[str, str], _Breaker] = {}

    def history(self, request: HistoryRequest) -> DataResult[pd.DataFrame]:
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        contract = self._registry.for_history(request)
        if (
            str(request.policy) == "BACKTEST"
            or request.snapshot_id is not None
            or request.knowledge_cutoff is not None
        ):
            return self._snapshot_history(request, contract)

        now = self._now()
        correlation_id = uuid.uuid4().hex
        prior_warnings: list[DataWarning] = []
        invalid_report: ValidationReport | None = None
        try:
            current = self._canonical_store.read_history(request)
        except Exception as exc:
            current = None
            from src.data.access.types import DataWarning
            warning = DataWarning(code="CANONICAL_READ_FAILED",
                message=f"canonical read failed; attempting provider recovery: {exc}",
                severity="critical",
            )
            prior_warnings.append(warning)
            self._record_issue(
                contract, warning.code, warning.severity, warning.message, request, correlation_id
            )

        current_report: ValidationReport | None = None
        if current is not None:
            current_report = self._validate_version(current, request, contract, correlation_id)
            if current_report.status is DataStatus.INVALID:
                invalid_report = current_report
                prior_warnings.extend(_issue_warnings(current_report))
            elif self._is_current(current, current_report, contract, now):
                result = self._version_result(current, request, now, current_report)
                if prior_warnings:
                    return _replace_result(
                        result, DataStatus.DEGRADED,
                        tuple(prior_warnings) + result.warnings, correlation_id,
                    )
                return result

        fallback = (
            current
            if current_report is not None and current_report.status is not DataStatus.INVALID
            else None
        )
        fallback_report = current_report if fallback is not None else None

        key = self._request_key(contract, request)
        with self._lock:
            flight = self._flights.get(key)
            if flight is None:
                flight = _Flight()
                future = self._executor.submit(
                    self._run_refresh,
                    request,
                    contract,
                    fallback,
                    fallback_report,
                    now,
                    tuple(prior_warnings),
                    invalid_report,
                    flight,
                )
                flight.future = future
                self._flights[key] = flight
            flight.participants += 1

        try:
            if flight.future is None:
                raise RuntimeError("refresh flight has no future")
            result = flight.future.result(timeout=self._wait_timeout)
            return _project_result(result, request)
        except FutureTimeoutError:
            if not flight.cancel():
                return self._failed_result(
                    request, contract, fallback, fallback_report, self._now(), "REFRESH_PUBLICATION_IN_PROGRESS",
                    "refresh publication has started and may still complete; retry to obtain the latest data",
                )
            return self._failed_result(
                request, contract, fallback, fallback_report, self._now(), "REFRESH_WAIT_TIMEOUT",
                "timed out waiting for the in-flight refresh",
            )
        except Exception as exc:
            flight.cancel()
            return self._failed_result(
                request, contract, None, None, self._now(), "REFRESH_COORDINATION_FAILED", str(exc)
            )
        finally:
            with self._lock:
                flight.participants -= 1
                if flight.participants == 0:
                    if flight.future is not None and not flight.future.done():
                        flight.cancel()
                    if self._flights.get(key) is flight:
                        self._flights.pop(key, None)

    def refresh(self, request: RefreshRequest) -> RefreshJobResult:
        """Run a governed on-demand refresh and return an auditable job result."""
        if not isinstance(request, RefreshRequest):
            raise TypeError("request must be a RefreshRequest")
        started_at = self._now()
        job_id = uuid.uuid4().hex
        if request.dataset_id == "curves.snapshots":
            if self._curve_snapshot_refresh is None:
                return RefreshJobResult(
                    job_id=job_id,
                    dataset_id=request.dataset_id,
                    status="UNSUPPORTED",
                    started_at=started_at,
                    completed_at=self._now(),
                    message="No governed curve snapshot refresh service is configured.",
                )
            return self._curve_snapshot_refresh(request)
        supported_datasets = {'market.daily_prices', 'macro.indicators', 'pricing.swaption_vol_cube', 'curves.ir_curves', 'bonds.issuance.calendar', 'commodity.futures_curves', 'positioning.cot', 'fx.carry_analysis', 'analytics.fx_carry.history', 'macro.cb_meeting_dates', 'equity.korea.flows', 'pikachu_v2.ir_curves', 'pikachu_v2.fx_forwards', 'pikachu_v2.daily_prices', 'pikachu_v2.fx_carry_analysis', 'macro_data.macro_scores'}
        if request.dataset_id not in supported_datasets:
            return RefreshJobResult(
                job_id=job_id,
                dataset_id=request.dataset_id,
                status="UNSUPPORTED",
                started_at=started_at,
                completed_at=self._now(),
                message=(
                    f"No refresh contract is registered for {request.dataset_id}."
                ),
            )
        if request.dataset_id == "equity.korea.flows":
            try:
                from src.data.korea_flows.sync import sync_korea_flows
                sync_res = sync_korea_flows(force=request.force)
                return RefreshJobResult(
                    job_id=job_id,
                    dataset_id=request.dataset_id,
                    status="SUCCESS",
                    started_at=started_at,
                    completed_at=self._now(),
                    records_updated=len(sync_res.get("synced_dates", [])),
                    message=f"Korea flows synchronized successfully through {sync_res.get('latest_date')}.",
                )
            except Exception as exc:
                return RefreshJobResult(
                    job_id=job_id,
                    dataset_id=request.dataset_id,
                    status="FAILED",
                    started_at=started_at,
                    completed_at=self._now(),
                    message=f"Failed to synchronize Korea flows: {exc}",
                )

        symbols = request.symbols
        if not symbols:
            return RefreshJobResult(
                job_id=job_id,
                dataset_id=request.dataset_id,
                status="FAILED",
                started_at=started_at,
                completed_at=self._now(),
                message="Refresh requires an explicit symbol scope.",
            )
        end = (started_at - timedelta(days=1)).date()
        try:
            contract = self._registry.get(request.dataset_id)
            fields = contract.canonical_fields
            # Compute lookback dynamically from contract SLA and age limits
            if contract.maximum_usable_age_seconds and contract.maximum_usable_age_seconds > 86400:
                lookback_days = max(7, int(contract.maximum_usable_age_seconds / 86400))
            elif getattr(contract, "frequency", "") in {"monthly", "quarterly", "annual"}:
                lookback_days = 365
            else:
                lookback_days = 7
        except Exception:
            contract = None
            fields = ("close_price",)
            lookback_days = 7

        history_request = HistoryRequest(
            symbols=symbols,
            start=end - timedelta(days=lookback_days),
            end=end,
            fields=fields,
            dataset_id=request.dataset_id,
        )
        if not request.force:
            result = self.history(history_request)
        else:
            result = self._forced_history_refresh(history_request, started_at)
        usable = result.status in {DataStatus.VALID, DataStatus.DEGRADED}
        records_updated = len(result.data) if usable and result.data is not None else 0
        # Provider and quality layers can report the same condition while a
        # forced refresh moves through canonical validation and fallback.
        # Preserve ordering but avoid repeating identical operator messages.
        warning_messages: list[str] = []
        for warning in result.warnings:
            if warning.message not in warning_messages:
                warning_messages.append(warning.message)
        message = "; ".join(warning_messages) or None
        # A forced refresh is an operational request, not permission to erase
        # a previously published version when live vendors are unavailable.
        # The coordinator has already attempted the provider chain and, where
        # possible, returned the canonical fallback.  Preserve that outcome
        # as a completed-with-warning job so the dashboard does not present a
        # recoverable provider outage as a failed ingestion contract.
        has_rows = result.data is not None and not result.data.empty
        if usable:
            job_status = "COMPLETED"
        elif request.force and has_rows and result.status in {DataStatus.INVALID, DataStatus.UNAVAILABLE} and result.warnings:
            job_status = "COMPLETED_WITH_DEGRADED_FALLBACK"
        else:
            job_status = "FAILED"
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=request.dataset_id,
            status=job_status,
            started_at=started_at,
            completed_at=self._now(),
            records_updated=records_updated,
            message=message,
        )

    def _forced_history_refresh(
        self,
        request: HistoryRequest,
        started_at: datetime,
    ) -> DataResult[pd.DataFrame]:
        """Bypass a fresh canonical hit while retaining it as a safe fallback."""
        contract = self._registry.for_history(request)
        correlation_id = uuid.uuid4().hex
        fallback: CanonicalVersion | None = None
        fallback_report: ValidationReport | None = None
        invalid_report: ValidationReport | None = None
        warnings: list[DataWarning] = []
        try:
            current = self._canonical_store.read_history(request)
        except Exception as exc:
            current = None
            warnings.append(
                DataWarning(
                    code="CANONICAL_READ_FAILED",
                    message=f"canonical read failed during forced refresh: {exc}",
                    severity="critical",
                )
            )
        if current is not None:
            current_report = self._validate_version(
                current, request, contract, correlation_id
            )
            if current_report.status is DataStatus.INVALID:
                invalid_report = current_report
                warnings.extend(_issue_warnings(current_report))
            else:
                fallback = current
                fallback_report = current_report

        flight = _Flight(participants=1)
        return self._run_refresh(
            request,
            contract,
            fallback,
            fallback_report,
            started_at,
            tuple(warnings),
            invalid_report,
            flight,
        )

    def _run_refresh(
        self,
        request: HistoryRequest,
        contract: DatasetContract,
        fallback: CanonicalVersion | None,
        fallback_report: ValidationReport | None,
        started_at: datetime,
        prior_warnings: tuple[DataWarning, ...],
        invalid_report: ValidationReport | None,
        flight: _Flight,
    ) -> DataResult[pd.DataFrame]:
        try:
            return self._refresh(
                request, contract, fallback, fallback_report, started_at,
                prior_warnings=prior_warnings, invalid_report=invalid_report,
                flight=flight,
            )
        except Exception as exc:  # executor boundaries always resolve to typed results
            return self._failed_result(
                request, contract, fallback, fallback_report, self._now(),
                "REFRESH_COORDINATION_FAILED", str(exc), prior_warnings=prior_warnings,
            )

    def _refresh(
        self,
        request: HistoryRequest,
        contract: DatasetContract,
        fallback: CanonicalVersion | None,
        fallback_report: ValidationReport | None,
        started_at: datetime,
        *,
        prior_warnings: tuple[DataWarning, ...] = (),
        invalid_report: ValidationReport | None = None,
        flight: _Flight,
    ) -> DataResult[pd.DataFrame]:
        correlation_id = uuid.uuid4().hex
        cancelled = flight.cancelled
        warnings: list[DataWarning] = list(prior_warnings)
        saw_invalid: ValidationReport | None = invalid_report
        canonical_request = replace(request, fields=contract.canonical_fields)

        for position, provider_name in enumerate(contract.provider_priority):
            provider = self._providers.get(provider_name)
            if provider is None:
                code = "PRIMARY_REFRESH_FAILED" if position == 0 else "PROVIDER_REFRESH_FAILED"
                warnings.append(self._provider_warning(provider_name, "provider is not configured", code))
                self._record_issue(
                    contract, code,
                    "warning", f"{provider_name} is not configured", request, correlation_id,
                )
                continue
            if self._breaker_open(provider_name, "fetch_history", started_at, dataset_id=contract.dataset_id):
                warning = self._provider_warning(
                    provider_name, "provider circuit breaker is open", "PROVIDER_BREAKER_OPEN"
                )
                warnings.append(warning)
                self._record_issue(
                    contract, warning.code, warning.severity, warning.message,
                    request, correlation_id,
                )
                continue
            try:
                batch = provider.fetch_history(canonical_request)
            except Exception as exc:
                self._breaker_failure(provider_name, "fetch_history", self._now(), dataset_id=contract.dataset_id)
                code = "PRIMARY_REFRESH_FAILED" if position == 0 else "PROVIDER_REFRESH_FAILED"
                message = f"{provider_name} refresh failed: {exc}"
                warnings.append(
                    DataWarning(code=code, message=message, severity="warning", details={"provider": provider_name})
                )
                self._record_issue(contract, code, "warning", message, request, correlation_id)
                continue
            self._breaker_success(provider_name, "fetch_history", dataset_id=contract.dataset_id)

            try:
                if cancelled.is_set():
                    return self._failed_result(
                        request, contract, fallback, fallback_report, self._now(),
                        "REFRESH_WAIT_TIMEOUT", "refresh completed after its caller deadline",
                        prior_warnings=tuple(warnings), correlation_id=correlation_id,
                    )
                receipt = self._raw_store.write_batch(batch)
                canonical = _normalize_history(batch, contract)
                report = self._quality.validate(
                    canonical,
                    contract,
                    self._calendar(canonical_request, contract),
                    requested_symbols=canonical_request.symbols,
                    correlation_id=correlation_id,
                )
                for issue in report.issues:
                    self._alerts.record(issue)
                if report.status is DataStatus.INVALID:
                    saw_invalid = report
                    warnings.extend(_issue_warnings(report))
                    continue

                if cancelled.is_set():
                    return self._failed_result(
                        request, contract, fallback, fallback_report, self._now(),
                        "REFRESH_WAIT_TIMEOUT", "refresh exceeded its caller deadline before publication",
                        prior_warnings=tuple(warnings) + _issue_warnings(report),
                        correlation_id=correlation_id,
                    )

                if self._before_publish is not None:
                    self._before_publish()
                if not flight.claim_publication():
                    return self._failed_result(
                        request, contract, fallback, fallback_report, self._now(),
                        "REFRESH_WAIT_TIMEOUT", "refresh was cancelled before publication",
                        prior_warnings=tuple(warnings) + _issue_warnings(report),
                        correlation_id=correlation_id,
                    )

                available_at = batch.provider_timestamp or batch.received_at
                canonical_batch = CanonicalBatch(
                    request=canonical_request,
                    frame=canonical,
                    source=batch.provider,
                    contract_version=contract.version,
                    provider_timestamp=batch.provider_timestamp,
                    available_at=available_at,
                    ingested_at=self._now(),
                    quality_status=report.status,
                    coverage=report.coverage,
                    raw_uri=str(receipt.path),
                    content_hash=receipt.content_hash,
                    dataset_id=contract.dataset_id,
                )
                try:
                    published = self._canonical_store.publish_version(canonical_batch)
                except Exception as pub_exc:
                    code = "CANONICAL_PUBLISH_FAILED"
                    message = f"canonical store write failed ({pub_exc}); serving ephemeral version from {provider_name}"
                    warnings.append(
                        DataWarning(code=code, message=message, severity="warning", details={"provider": provider_name})
                    )
                    self._record_issue(contract, code, "warning", message, request, correlation_id)
                    from .storage.mariadb import _version_from_batch
                    published = _version_from_batch(canonical_batch, canonical)

                result = self._version_result(published, request, self._now(), report)
                warnings.extend(_issue_warnings(report))
                if position or warnings or result.status is DataStatus.DEGRADED:
                    warning = DataWarning(
                        code="FALLBACK_PROVIDER_USED" if position else "REFRESH_DEGRADED",
                        message=f"history was refreshed from {provider_name} with degraded conditions",
                        severity="warning",
                        details={"provider": provider_name},
                    )
                    warnings.append(warning)
                    self._record_issue(
                        contract, warning.code, "warning", warning.message,
                        request, correlation_id,
                    )
                    return _replace_result(result, DataStatus.DEGRADED, tuple(warnings), correlation_id)
                return _replace_result(result, result.status, (), correlation_id)
            except Exception as exc:
                code = "REFRESH_PIPELINE_FAILED"
                message = f"{provider_name} data could not be validated and published: {exc}"
                warnings.append(
                    DataWarning(code=code, message=message, severity="warning", details={"provider": provider_name})
                )
                self._record_issue(contract, code, "warning", message, request, correlation_id)

        if self._is_usable_fallback(fallback, fallback_report, contract, started_at):
            warning = DataWarning(
                code="STALE_FALLBACK_USED",
                message="upstream vendor offline; refreshed from validated canonical historical store",
                severity="warning",
                details={"version_id": fallback.version_id},
            )
            warnings.append(warning)
            self._record_issue(contract, warning.code, "warning", warning.message, request, correlation_id)
            result = self._version_result(fallback, request, self._now(), fallback_report)
            return _replace_result(result, DataStatus.DEGRADED, tuple(warnings), correlation_id)

        if saw_invalid is not None:
            return DataResult(
                data=None, status=DataStatus.INVALID, retrieved_at=self._now(),
                coverage=saw_invalid.coverage, missing=saw_invalid.missing,
                warnings=tuple(warnings) or _issue_warnings(saw_invalid), correlation_id=correlation_id,
            )
        return self._failed_result(
            request, contract, fallback, fallback_report, self._now(), "DATA_UNAVAILABLE",
            "no provider or canonical version satisfies the usability contract",
            prior_warnings=tuple(warnings), correlation_id=correlation_id,
        )

    def _failed_result(
        self,
        request: HistoryRequest,
        contract: DatasetContract,
        fallback: CanonicalVersion | None,
        fallback_report: ValidationReport | None,
        now: datetime,
        code: str,
        message: str,
        *,
        prior_warnings: tuple[DataWarning, ...] = (),
        correlation_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        correlation_id = correlation_id or uuid.uuid4().hex
        if self._is_usable_fallback(fallback, fallback_report, contract, now):
            severity = "critical" if code == "REFRESH_PUBLICATION_IN_PROGRESS" else "warning"
            warning = DataWarning(code=code, message=message, severity=severity)
            self._record_issue(contract, code, severity, message, request, correlation_id)
            result = self._version_result(fallback, request, now, fallback_report)
            return _replace_result(
                result, DataStatus.DEGRADED, prior_warnings + (warning,), correlation_id
            )
        warning = DataWarning(code=code, message=message, severity="critical")
        self._record_issue(contract, code, "critical", message, request, correlation_id)
        return DataResult(
            data=None, status=DataStatus.UNAVAILABLE, retrieved_at=now,
            warnings=prior_warnings + (warning,), correlation_id=correlation_id,
        )

    def _snapshot_history(
        self, request: HistoryRequest, contract: DatasetContract
    ) -> DataResult[pd.DataFrame]:
        correlation_id = uuid.uuid4().hex
        now = self._now()
        if request.snapshot_id is None:
            # Under BACKTEST policy, strictly require an explicitly pinned snapshot_id or knowledge_cutoff
            if str(request.policy) == "BACKTEST" and request.knowledge_cutoff is None:
                return self._snapshot_failure(
                    request, contract, "BACKTEST_SNAPSHOT_REQUIRED",
                    "point-in-time backtest requires an explicitly pinned snapshot_id or knowledge_cutoff to prevent lookahead bias",
                    correlation_id, now,
                )
            if self._snapshot_store is not None and self._canonical_store is not None:
                try:
                    canonical = self._canonical_store.read_history(request)
                    if canonical is not None and canonical.published:
                        if (
                            request.knowledge_cutoff is not None
                            and canonical.available_at > request.knowledge_cutoff
                        ):
                            return self._snapshot_failure(
                                 request,
                                 contract,
                                 "SNAPSHOT_AFTER_KNOWLEDGE_CUTOFF",
                                 "the pinned snapshot was created after the request knowledge cutoff",
                                 correlation_id,
                                 now,
                            )
                        manifest = self._snapshot_store.create(canonical)
                        request = replace(request, snapshot_id=manifest.snapshot_id)
                except Exception:
                    pass
        if request.snapshot_id is None:
            return self._snapshot_failure(
                request, contract, "BACKTEST_SNAPSHOT_REQUIRED",
                "point-in-time history requires an explicitly pinned snapshot_id",
                correlation_id, now,
            )
        if self._snapshot_store is None:
            return self._snapshot_failure(
                request, contract, "SNAPSHOT_STORE_UNAVAILABLE",
                "the pinned snapshot store is not configured", correlation_id, now,
            )
        try:
            manifest = self._snapshot_store.resolve(request.snapshot_id)
            if (
                manifest.dataset_id != contract.dataset_id
                or manifest.contract_version != contract.version
            ):
                return self._snapshot_failure(
                    request, contract, "SNAPSHOT_CONTRACT_MISMATCH",
                    "the pinned snapshot does not match the active dataset contract",
                    correlation_id, now,
                )
            if (
                request.knowledge_cutoff is not None
                and manifest.created_at > request.knowledge_cutoff
            ):
                return self._snapshot_failure(
                    request, contract, "SNAPSHOT_AFTER_KNOWLEDGE_CUTOFF",
                    "the pinned snapshot was created after the request knowledge cutoff",
                    correlation_id, now,
                )
            canonical_request = replace(request, fields=contract.canonical_fields)
            frame = self._snapshot_store.read_history(request.snapshot_id, canonical_request)
            report = self._validate_frame(
                frame, canonical_request, contract, correlation_id
            )
        except Exception as exc:
            return self._snapshot_failure(
                request, contract, "SNAPSHOT_READ_FAILED",
                f"the pinned snapshot could not be read and verified: {exc}",
                correlation_id, now,
            )

        warnings = _issue_warnings(report)
        lineage = DataLineage(
            dataset_id=manifest.dataset_id,
            dataset_version=manifest.dataset_version,
            contract_version=manifest.contract_version,
            source="snapshot",
            available_at=manifest.created_at,
            raw_uri=str(manifest.path),
            content_hash=manifest.content_hash,
        )
        return DataResult(
            data=(
                _public_history(frame, request)
                if report.status in (DataStatus.VALID, DataStatus.DEGRADED)
                else None
            ),
            status=report.status,
            source="snapshot",
            as_of=manifest.created_at,
            retrieved_at=now,
            coverage=report.coverage,
            freshness_seconds=max(0.0, (now - manifest.created_at).total_seconds()),
            missing=report.missing,
            warnings=warnings,
            lineage=(lineage,),
            snapshot_id=manifest.snapshot_id,
            correlation_id=correlation_id,
        )

    def _snapshot_failure(
        self,
        request: HistoryRequest,
        contract: DatasetContract,
        code: str,
        message: str,
        correlation_id: str,
        now: datetime,
    ) -> DataResult[pd.DataFrame]:
        warning = DataWarning(code=code, message=message, severity="critical")
        self._record_issue(contract, code, "critical", message, request, correlation_id)
        return DataResult(
            data=None, status=DataStatus.UNAVAILABLE, retrieved_at=now,
            warnings=(warning,), snapshot_id=request.snapshot_id,
            correlation_id=correlation_id,
        )

    def _validate_version(
        self,
        version: CanonicalVersion,
        request: HistoryRequest,
        contract: DatasetContract,
        correlation_id: str,
    ) -> ValidationReport:
        if (
            version.dataset_id != contract.dataset_id
            or version.contract_version != contract.version
        ):
            now = self._now()
            issue = DataIssue(
                issue_id=uuid.uuid4().hex,
                dataset_id=contract.dataset_id,
                code="CANONICAL_CONTRACT_MISMATCH",
                severity="critical",
                message="canonical version identity does not match the active dataset contract",
                symbols=request.symbols,
                affected_dates=(),
                fields=request.fields,
                first_seen=now,
                last_seen=now,
                correlation_id=correlation_id,
            )
            self._alerts.record(issue)
            return ValidationReport(
                status=DataStatus.INVALID, coverage=0.0, missing=(), issues=(issue,)
            )
        canonical_request = replace(request, fields=contract.canonical_fields)
        return self._validate_frame(
            _canonical_slice(version.frame, canonical_request),
            canonical_request,
            contract,
            correlation_id,
        )

    def _validate_frame(
        self,
        frame: pd.DataFrame,
        request: HistoryRequest,
        contract: DatasetContract,
        correlation_id: str,
    ) -> ValidationReport:
        report = self._quality.validate(
            frame,
            contract,
            self._calendar(request, contract),
            requested_symbols=request.symbols,
            correlation_id=correlation_id,
        )
        for issue in report.issues:
            self._alerts.record(issue)
        return report

    @staticmethod
    def _age(version: CanonicalVersion, now: datetime) -> float:
        return max(0.0, (now - version.available_at).total_seconds())

    def _is_current(
        self,
        version: CanonicalVersion,
        report: ValidationReport,
        contract: DatasetContract,
        now: datetime,
    ) -> bool:
        return (
            version.quality_status in (DataStatus.VALID, DataStatus.DEGRADED)
            and report.status in (DataStatus.VALID, DataStatus.DEGRADED)
            and report.coverage >= contract.minimum_coverage
            and self._age(version, now) <= contract.freshness_target_seconds
        )

    def _is_usable_fallback(
        self,
        version: CanonicalVersion | None,
        report: ValidationReport | None,
        contract: DatasetContract,
        now: datetime,
    ) -> bool:
        return bool(
            version is not None
            and report is not None
            and version.quality_status in (DataStatus.VALID, DataStatus.DEGRADED)
            and report.status in (DataStatus.VALID, DataStatus.DEGRADED)
            and report.coverage >= contract.minimum_coverage
            and self._age(version, now) <= contract.maximum_usable_age_seconds
        )

    def _version_result(
        self,
        version: CanonicalVersion,
        request: HistoryRequest,
        retrieved_at: datetime,
        report: ValidationReport | None,
    ) -> DataResult[pd.DataFrame]:
        age = self._age(version, retrieved_at)
        lineage = DataLineage(
            dataset_id=version.dataset_id,
            dataset_version=version.version_id,
            contract_version=version.contract_version,
            source=version.source,
            available_at=version.available_at,
            raw_uri=version.raw_uri,
            content_hash=version.content_hash,
        )
        warnings = _issue_warnings(report) if report is not None else ()
        # A version-level status describes the broad publication that first
        # carried this data.  The request-level validation below is more
        # specific: a clean slice must be reported as usable instead of
        # inheriting a stale degraded status from another symbol/date range.
        status = version.quality_status
        coverage = version.coverage
        missing: tuple[str, ...] = ()
        if report is not None:
            coverage = report.coverage
            missing = report.missing
            status = report.status
        if report is None and version.quality_status is DataStatus.DEGRADED and not warnings:
            warnings += (
                DataWarning(
                    code="CANONICAL_DATA_DEGRADED",
                    message="the current canonical version carries a degraded quality status",
                    severity="warning",
                    details={"version_id": version.version_id},
                ),
            )
        
        contract = self._registry.for_history(request)
        if age > contract.freshness_target_seconds:
            age_days = round(age / 86400.0, 1)
            warnings += (
                DataWarning(
                    code="STALE_MARKET_DATA",
                    message=f"Market data is stale ({age_days} days old, exceeding SLA target of {contract.freshness_target_seconds / 3600.0:.1f}h).",
                    severity="warning",
                    details={"age_seconds": age, "age_days": age_days, "available_at": str(version.available_at)}
                ),
            )
            if status is DataStatus.VALID:
                status = DataStatus.DEGRADED

        return DataResult(
            data=_public_history(version.frame, request),
            status=status,
            source=version.source,
            as_of=version.provider_timestamp or version.available_at,
            retrieved_at=retrieved_at,
            coverage=coverage,
            freshness_seconds=age,
            missing=missing,
            warnings=warnings,
            lineage=(lineage,),
        )

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return value

    @staticmethod
    def _request_key(contract: DatasetContract, request: HistoryRequest) -> tuple[object, ...]:
        return (
            contract.dataset_id, contract.version,
            tuple(sorted(request.symbols)), tuple(sorted(request.fields)),
            request.start, request.end, request.frequency, request.policy,
            request.snapshot_id, request.knowledge_cutoff,
        )

    def _breaker_open(self, provider: str, operation: str, now: datetime, dataset_id: str | None = None) -> bool:
        key = (provider, operation, dataset_id or "")
        with self._lock:
            state = self._breakers.get(key)
            if state is None or state.opened_at is None:
                return False
            if (now - state.opened_at).total_seconds() >= self._breaker_cooldown:
                state.failures = 0
                state.opened_at = None
                return False
            return True

    def _breaker_failure(self, provider: str, operation: str, now: datetime, dataset_id: str | None = None) -> None:
        key = (provider, operation, dataset_id or "")
        with self._lock:
            state = self._breakers.setdefault(key, _Breaker())
            state.failures += 1
            if state.failures >= self._breaker_threshold:
                state.opened_at = now

    def _breaker_success(self, provider: str, operation: str, dataset_id: str | None = None) -> None:
        key = (provider, operation, dataset_id or "")
        with self._lock:
            self._breakers.pop(key, None)

    @staticmethod
    def _provider_warning(
        provider: str, reason: str, code: str = "PRIMARY_REFRESH_FAILED"
    ) -> DataWarning:
        return DataWarning(
            code=code, message=f"{provider}: {reason}",
            severity="warning", details={"provider": provider},
        )

    def _record_issue(
        self,
        contract: DatasetContract,
        code: str,
        severity: str,
        message: str,
        request: HistoryRequest,
        correlation_id: str,
    ) -> None:
        now = self._now()
        issue_id = uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"{contract.dataset_id}:{code}:{','.join(request.symbols)}:{','.join(request.fields)}:{correlation_id}",
        ).hex
        self._alerts.record(
            DataIssue(
                issue_id=issue_id, dataset_id=contract.dataset_id, code=code,
                severity=severity, message=message, symbols=request.symbols,
                affected_dates=(), fields=request.fields, first_seen=now,
                last_seen=now, correlation_id=correlation_id,
            )
        )


def _normalize_history(batch: ProviderBatch, contract: DatasetContract) -> pd.DataFrame:
    """DAO Coordinator: Unconditionally normalize any provider output into canonical contract schema."""
    frame = batch.frame.copy(deep=True)

    # Path 1: Frame already contains tabular symbol & trade_date columns
    if {"symbol", "trade_date"}.issubset(frame.columns):
        frame["trade_date"] = pd.to_datetime(frame["trade_date"], errors="coerce")
        # Handle field alias mappings if provider emitted alternative canonical columns
        if "value" in contract.canonical_fields and "value" not in frame.columns:
            for alt in ("close_price", "price", "PX_LAST", "PX_CLOSE"):
                if alt in frame.columns:
                    frame["value"] = frame[alt]
                    break
        if "close_price" in contract.canonical_fields and "close_price" not in frame.columns:
            for alt in ("value", "price", "PX_LAST"):
                if alt in frame.columns:
                    frame["close_price"] = frame[alt]
                    break
        if "price" in contract.canonical_fields and "price" not in frame.columns:
            for alt in ("close_price", "value", "PX_LAST", "PX_CLOSE", "sett_price"):
                if alt in frame.columns:
                    frame["price"] = frame[alt]
                    break

        for key in contract.natural_key:
            if key not in frame.columns:
                if key == "field":
                    frame["field"] = "close_price" if "close_price" in frame.columns else ("value" if "value" in frame.columns else "price")
                else:
                    frame[key] = pd.NA

        for field in contract.canonical_fields:
            if field not in frame.columns:
                frame[field] = pd.NA

        # Deduplicate strictly on the contract's natural key
        key_cols = [k for k in contract.natural_key if k in frame.columns]
        if key_cols:
            frame = frame.drop_duplicates(subset=key_cols, keep="last")

        cols = list(dict.fromkeys(list(contract.natural_key) + list(contract.canonical_fields)))
        for c in cols:
            if c not in frame.columns:
                frame[c] = pd.NA
        return frame.loc[:, cols].copy()

    # Path 2: Frame is a wide matrix indexed by date
    dates = pd.to_datetime(frame.index, errors="coerce")
    if dates.isna().any():
        raise ValueError("provider history index contains invalid dates")
    rows: list[dict[str, object]] = []
    symbols = batch.request.symbols
    fields = batch.request.fields
    for row_number, trade_date in enumerate(dates):
        for symbol in symbols:
            values: dict[str, object] = {}
            for field in fields:
                values[field] = _provider_value(frame, row_number, symbol, field, batch)
            # If contract uses 1 row per (symbol, date) with value
            if "field" not in contract.natural_key:
                row = {"symbol": symbol, "trade_date": trade_date}
                row.update({name: pd.NA for name in contract.canonical_fields})
                row.update(values)
                if "value" in contract.canonical_fields and "value" not in row and values:
                    row["value"] = next(iter(values.values()))
                if "price" in contract.canonical_fields and "price" not in row and values:
                    row["price"] = next(iter(values.values()))
                rows.append(row)
            else:
                for field in fields:
                    row = {"symbol": symbol, "trade_date": trade_date, "field": field}
                    row.update({name: pd.NA for name in contract.canonical_fields})
                    row.update(values)
                    rows.append(row)

    df_out = pd.DataFrame(rows)
    key_cols = [k for k in contract.natural_key if k in df_out.columns]
    if key_cols:
        df_out = df_out.drop_duplicates(subset=key_cols, keep="last")
    target_cols = list(dict.fromkeys(list(contract.natural_key) + list(contract.canonical_fields)))
    for col in target_cols:
        if col not in df_out.columns:
            df_out[col] = pd.NA
    return df_out.loc[:, target_cols]


def _provider_value(
    frame: pd.DataFrame, row: int, symbol: str, field: str, batch: ProviderBatch
) -> object:
    vendor_symbol = batch.symbol_map.get(symbol, symbol)
    if isinstance(frame.columns, pd.MultiIndex):
        for key in ((symbol, field), (vendor_symbol, field), (field, symbol), (field, vendor_symbol)):
            if key in frame.columns:
                return frame.iloc[row][key]
    else:
        for key in (symbol, vendor_symbol) if len(batch.request.fields) == 1 else (field,):
            if key in frame.columns:
                return frame.iloc[row][key]
        if len(batch.request.symbols) == len(batch.request.fields) == 1 and len(frame.columns) == 1:
            return frame.iloc[row, 0]
    raise ValueError(f"provider response has no value for {symbol!r} {field!r}")


def _public_history(frame: pd.DataFrame, request: HistoryRequest) -> pd.DataFrame:
    sym_col = 'symbol' if 'symbol' in frame.columns else ('curve_key' if 'curve_key' in frame.columns else ('issuer' if 'issuer' in frame.columns else None))
    date_col = 'trade_date' if 'trade_date' in frame.columns else ('as_of_date' if 'as_of_date' in frame.columns else ('issue_date' if 'issue_date' in frame.columns else None))
    
    if sym_col is None or date_col is None:
        return frame.copy()
        
    mask = frame[sym_col].astype(str).isin(request.symbols)
    filtered = frame.loc[mask].copy()
    if filtered.empty:
        if len(request.fields) > 1:
            cols = pd.MultiIndex.from_product(
                (request.symbols, request.fields), names=("symbol", "field")
            )
        else:
            cols = pd.Index(list(request.symbols))
        empty_df = pd.DataFrame(columns=cols)
        empty_df.index.name = "datetime"
        return empty_df
        
    filtered[date_col] = pd.to_datetime(filtered[date_col], errors='coerce')
    
    if len(request.fields) > 1:
        available_fields = [f for f in request.fields if f in filtered.columns]
        if available_fields:
            try:
                result = filtered.pivot_table(index=date_col, columns=[sym_col], values=available_fields, aggfunc='last')
                if isinstance(result.columns, pd.MultiIndex):
                    result.columns = result.columns.swaplevel(0, 1)
            except Exception:
                result = pd.DataFrame(index=filtered[date_col].unique())
        else:
            result = pd.DataFrame(index=filtered[date_col].unique())
    else:
        val_col = None
        if len(request.fields) == 1 and request.fields[0] in filtered.columns:
            val_col = request.fields[0]
        else:
            for c in ('value', 'price', 'close_price', 'volatility', 'rate', 'amount'):
                if c in filtered.columns:
                    val_col = c
                    break
                    
        if val_col is not None:
            try:
                result = filtered.pivot_table(index=date_col, columns=sym_col, values=val_col, aggfunc='last')
            except Exception:
                result = pd.DataFrame(index=filtered[date_col].unique())
        else:
            result = pd.DataFrame(index=filtered[date_col].unique())
        
    result.index.name = 'datetime'
    return result.apply(lambda col: pd.to_numeric(col, errors='coerce'))


def _canonical_slice(frame: pd.DataFrame, request: HistoryRequest) -> pd.DataFrame:
    """Return only the requested symbol/date/field slice for active-contract validation."""
    sliced = frame.copy(deep=True)
    required = {"symbol", "trade_date", "field"}
    if not required.issubset(sliced.columns):
        return sliced
    dates = pd.to_datetime(sliced["trade_date"], errors="coerce")
    field_match = (
        sliced["field"].astype(str).isin(request.fields)
        | sliced["field"].astype(str).str.startswith("OHLC")
        | (sliced["field"].astype(str) == "value")
    )
    mask = (
        sliced["symbol"].astype(str).isin(request.symbols)
        & field_match
        & dates.dt.date.ge(request.start)
        & dates.dt.date.le(request.end)
    )
    out = sliced.loc[mask].copy(deep=True)
    if "close_price" in out.columns and out["close_price"].isna().any() and out["close_price"].notna().any():
        out = out.loc[out["close_price"].notna()].copy(deep=True)
    if set(request.fields).issubset(out.columns):
        out = out.drop_duplicates(subset=["symbol", "trade_date"], keep="last")
    return out


def _issue_warnings(report: ValidationReport) -> tuple[DataWarning, ...]:
    return tuple(
        DataWarning(
            code=issue.code, message=issue.message, severity=issue.severity,
            details={"issue_id": issue.issue_id},
        )
        for issue in report.issues
    )


def _replace_result(
    result: DataResult[pd.DataFrame],
    status: DataStatus,
    warnings: tuple[DataWarning, ...],
    correlation_id: str,
) -> DataResult[pd.DataFrame]:
    return DataResult(
        data=result.data.copy(deep=True) if result.data is not None else None,
        status=status, source=result.source, as_of=result.as_of,
        retrieved_at=result.retrieved_at, coverage=result.coverage,
        freshness_seconds=result.freshness_seconds, missing=result.missing,
        warnings=warnings, lineage=result.lineage, snapshot_id=result.snapshot_id,
        dataset_id=result.dataset_id,
        correlation_id=correlation_id,
    )


def _copy_result(result: DataResult[pd.DataFrame]) -> DataResult[pd.DataFrame]:
    return _replace_result(result, result.status, result.warnings, result.correlation_id)


def _project_result(
    result: DataResult[pd.DataFrame], request: HistoryRequest
) -> DataResult[pd.DataFrame]:
    """Give each single-flight participant its own requested presentation order."""
    copied = _copy_result(result)
    if copied.data is None:
        return copied
    data = copied.data
    if len(request.fields) == 1:
        data = data.reindex(columns=list(request.symbols))
    else:
        columns = pd.MultiIndex.from_product(
            (request.symbols, request.fields), names=("symbol", "field")
        )
        data = data.reindex(columns=columns)
    return DataResult(
        data=data.copy(deep=True), status=copied.status, source=copied.source,
        as_of=copied.as_of, retrieved_at=copied.retrieved_at,
        coverage=copied.coverage, freshness_seconds=copied.freshness_seconds,
        missing=copied.missing, warnings=copied.warnings, lineage=copied.lineage,
        snapshot_id=copied.snapshot_id, dataset_id=copied.dataset_id,
        correlation_id=copied.correlation_id,
    )


"""Freshness-aware coordination for validated market-history reads."""

from __future__ import annotations

from concurrent.futures import Future, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock
from typing import Callable, Mapping
import uuid

import pandas as pd

from .contracts import DatasetContract, DatasetRegistry
from .providers import MarketDataProvider, ProviderBatch
from .quality import AlertManager, DataIssue, QualityEngine, ValidationReport
from .requests import HistoryRequest
from .storage import CanonicalBatch, CanonicalMarketStore, CanonicalVersion, RawStore
from .types import DataLineage, DataResult, DataStatus, DataWarning


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class _Flight:
    future: Future[DataResult[pd.DataFrame]]
    participants: int = 0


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
        clock: Callable[[], datetime] = _utc_now,
        breaker_failure_threshold: int = 3,
        breaker_cooldown_seconds: float = 60.0,
        wait_timeout_seconds: float = 30.0,
    ) -> None:
        if not isinstance(registry, DatasetRegistry):
            raise TypeError("registry must be a DatasetRegistry")
        if breaker_failure_threshold < 1:
            raise ValueError("breaker_failure_threshold must be positive")
        if breaker_cooldown_seconds < 0 or wait_timeout_seconds <= 0:
            raise ValueError("breaker cooldown and wait timeout must be bounded")
        self._registry = registry
        self._providers = dict(providers)
        self._canonical_store = canonical_store
        self._raw_store = raw_store
        self._quality = quality_engine
        self._alerts = alerts
        self._calendar = calendar
        self._clock = clock
        self._breaker_threshold = breaker_failure_threshold
        self._breaker_cooldown = float(breaker_cooldown_seconds)
        self._wait_timeout = float(wait_timeout_seconds)
        self._lock = RLock()
        self._flights: dict[tuple[object, ...], _Flight] = {}
        self._breakers: dict[tuple[str, str], _Breaker] = {}

    def history(self, request: HistoryRequest) -> DataResult[pd.DataFrame]:
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        contract = self._registry.for_history(request)
        now = self._now()
        current = self._read_canonical(request)
        if current is not None and self._is_current(current, contract, now):
            return self._version_result(current, request, now)

        key = self._request_key(contract, request)
        with self._lock:
            flight = self._flights.get(key)
            leader = flight is None
            if flight is None:
                flight = _Flight(Future())
                self._flights[key] = flight
            flight.participants += 1

        if leader:
            try:
                outcome = self._refresh(request, contract, current, now)
            except Exception as exc:  # coordinator boundaries must return typed results
                outcome = self._failed_result(
                    request, contract, current, now, "REFRESH_COORDINATION_FAILED", str(exc)
                )
            flight.future.set_result(outcome)

        try:
            result = flight.future.result(timeout=self._wait_timeout)
            return _copy_result(result)
        except FutureTimeoutError:
            return self._failed_result(
                request, contract, current, self._now(), "REFRESH_WAIT_TIMEOUT",
                "timed out waiting for the in-flight refresh",
            )
        finally:
            with self._lock:
                flight.participants -= 1
                if flight.participants == 0 and flight.future.done():
                    self._flights.pop(key, None)

    def _refresh(
        self,
        request: HistoryRequest,
        contract: DatasetContract,
        fallback: CanonicalVersion | None,
        started_at: datetime,
    ) -> DataResult[pd.DataFrame]:
        correlation_id = uuid.uuid4().hex
        warnings: list[DataWarning] = []
        saw_invalid: ValidationReport | None = None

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
            if self._breaker_open(provider_name, "fetch_history", started_at):
                code = "PRIMARY_REFRESH_FAILED" if position == 0 else "PROVIDER_REFRESH_FAILED"
                warnings.append(
                    self._provider_warning(provider_name, "provider circuit breaker is open", code)
                )
                continue
            try:
                batch = provider.fetch_history(request)
            except Exception as exc:
                self._breaker_failure(provider_name, "fetch_history", self._now())
                code = "PRIMARY_REFRESH_FAILED" if position == 0 else "PROVIDER_REFRESH_FAILED"
                message = f"{provider_name} refresh failed: {exc}"
                warnings.append(
                    DataWarning(code=code, message=message, severity="warning", details={"provider": provider_name})
                )
                self._record_issue(contract, code, "warning", message, request, correlation_id)
                continue
            self._breaker_success(provider_name, "fetch_history")

            try:
                receipt = self._raw_store.write_batch(batch)
                canonical = _normalize_history(batch, contract)
                report = self._quality.validate(
                    canonical,
                    contract,
                    self._calendar(request, contract),
                    requested_symbols=request.symbols,
                    correlation_id=correlation_id,
                )
                for issue in report.issues:
                    self._alerts.record(issue)
                if report.status is DataStatus.INVALID:
                    saw_invalid = report
                    warnings.extend(_issue_warnings(report))
                    continue

                available_at = batch.provider_timestamp or batch.received_at
                published = self._canonical_store.publish_version(
                    CanonicalBatch(
                        request=request,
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
                )
                result = self._version_result(published, request, self._now())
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

        if self._is_usable_fallback(fallback, contract, self._now()):
            warning = DataWarning(
                code="STALE_FALLBACK_USED",
                message="latest refresh failed; using the freshest validated canonical version",
                severity="warning",
                details={"version_id": fallback.version_id},
            )
            warnings.append(warning)
            self._record_issue(contract, warning.code, "warning", warning.message, request, correlation_id)
            result = self._version_result(fallback, request, self._now())
            return _replace_result(result, DataStatus.DEGRADED, tuple(warnings), correlation_id)

        if saw_invalid is not None:
            return DataResult(
                data=None, status=DataStatus.INVALID, retrieved_at=self._now(),
                coverage=saw_invalid.coverage, missing=saw_invalid.missing,
                warnings=tuple(warnings) or _issue_warnings(saw_invalid), correlation_id=correlation_id,
            )
        return self._failed_result(
            request, contract, fallback, self._now(), "DATA_UNAVAILABLE",
            "no provider or canonical version satisfies the usability contract",
            prior_warnings=tuple(warnings), correlation_id=correlation_id,
        )

    def _failed_result(
        self,
        request: HistoryRequest,
        contract: DatasetContract,
        fallback: CanonicalVersion | None,
        now: datetime,
        code: str,
        message: str,
        *,
        prior_warnings: tuple[DataWarning, ...] = (),
        correlation_id: str | None = None,
    ) -> DataResult[pd.DataFrame]:
        correlation_id = correlation_id or uuid.uuid4().hex
        if self._is_usable_fallback(fallback, contract, now):
            warning = DataWarning(code=code, message=message, severity="warning")
            self._record_issue(contract, code, "warning", message, request, correlation_id)
            result = self._version_result(fallback, request, now)
            return _replace_result(
                result, DataStatus.DEGRADED, prior_warnings + (warning,), correlation_id
            )
        warning = DataWarning(code=code, message=message, severity="critical")
        self._record_issue(contract, code, "critical", message, request, correlation_id)
        return DataResult(
            data=None, status=DataStatus.UNAVAILABLE, retrieved_at=now,
            warnings=prior_warnings + (warning,), correlation_id=correlation_id,
        )

    def _read_canonical(self, request: HistoryRequest) -> CanonicalVersion | None:
        try:
            return self._canonical_store.read_history(request)
        except Exception:
            return None

    @staticmethod
    def _age(version: CanonicalVersion, now: datetime) -> float:
        return max(0.0, (now - version.available_at).total_seconds())

    def _is_current(self, version: CanonicalVersion, contract: DatasetContract, now: datetime) -> bool:
        return (
            version.quality_status in (DataStatus.VALID, DataStatus.DEGRADED)
            and version.coverage >= contract.minimum_coverage
            and self._age(version, now) <= contract.freshness_target_seconds
        )

    def _is_usable_fallback(
        self, version: CanonicalVersion | None, contract: DatasetContract, now: datetime
    ) -> bool:
        return bool(
            version is not None
            and version.quality_status in (DataStatus.VALID, DataStatus.DEGRADED)
            and version.coverage >= contract.minimum_coverage
            and self._age(version, now) <= contract.maximum_usable_age_seconds
        )

    def _version_result(
        self, version: CanonicalVersion, request: HistoryRequest, retrieved_at: datetime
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
        warnings: tuple[DataWarning, ...] = ()
        if version.quality_status is DataStatus.DEGRADED:
            warnings = (
                DataWarning(
                    code="CANONICAL_DATA_DEGRADED",
                    message="the current canonical version carries a degraded quality status",
                    severity="warning",
                    details={"version_id": version.version_id},
                ),
            )
        return DataResult(
            data=_public_history(version.frame, request),
            status=version.quality_status,
            source=version.source,
            as_of=version.provider_timestamp or version.available_at,
            retrieved_at=retrieved_at,
            coverage=version.coverage,
            freshness_seconds=age,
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
            contract.dataset_id, contract.version, request.symbols, request.fields,
            request.start, request.end, request.frequency, request.policy,
            request.snapshot_id, request.knowledge_cutoff,
        )

    def _breaker_open(self, provider: str, operation: str, now: datetime) -> bool:
        key = (provider, operation)
        with self._lock:
            state = self._breakers.get(key)
            if state is None or state.opened_at is None:
                return False
            if (now - state.opened_at).total_seconds() >= self._breaker_cooldown:
                state.failures = 0
                state.opened_at = None
                return False
            return True

    def _breaker_failure(self, provider: str, operation: str, now: datetime) -> None:
        with self._lock:
            state = self._breakers.setdefault((provider, operation), _Breaker())
            state.failures += 1
            if state.failures >= self._breaker_threshold:
                state.opened_at = now

    def _breaker_success(self, provider: str, operation: str) -> None:
        with self._lock:
            self._breakers.pop((provider, operation), None)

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
    frame = batch.frame.copy(deep=True)
    required_keys = {"symbol", "trade_date", "field"}
    if required_keys.issubset(frame.columns):
        frame["trade_date"] = pd.to_datetime(frame["trade_date"], errors="coerce")
        for field in contract.canonical_fields:
            if field not in frame.columns:
                frame[field] = pd.NA
        return frame.loc[:, list(contract.natural_key) + list(contract.canonical_fields)].copy()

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
            for field in fields:
                row: dict[str, object] = {
                    "symbol": symbol, "trade_date": trade_date, "field": field,
                }
                row.update({name: pd.NA for name in contract.canonical_fields})
                row.update(values)
                rows.append(row)
    return pd.DataFrame(rows, columns=list(contract.natural_key) + list(contract.canonical_fields))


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
    series: dict[tuple[str, str], pd.Series] = {}
    for symbol in request.symbols:
        for field in request.fields:
            rows = frame.loc[frame["symbol"].astype(str) == symbol]
            if "field" in rows.columns:
                selected = rows.loc[rows["field"].astype(str) == field]
                if not selected.empty:
                    rows = selected
            if field not in rows.columns:
                continue
            values = pd.Series(
                rows[field].to_numpy(copy=True),
                index=pd.to_datetime(rows["trade_date"], errors="coerce"),
            )
            series[(symbol, field)] = values
    result = pd.DataFrame(series)
    result.index.name = "datetime"
    result = result.sort_index()
    if len(request.fields) == 1:
        result.columns = pd.Index([column[0] for column in result.columns])
        result = result.reindex(columns=list(request.symbols))
    else:
        result.columns = pd.MultiIndex.from_tuples(result.columns, names=("symbol", "field"))
        result = result.reindex(columns=pd.MultiIndex.from_product(
            (request.symbols, request.fields), names=("symbol", "field")
        ))
    return result.copy(deep=True)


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
        correlation_id=correlation_id,
    )


def _copy_result(result: DataResult[pd.DataFrame]) -> DataResult[pd.DataFrame]:
    return _replace_result(result, result.status, result.warnings, result.correlation_id)

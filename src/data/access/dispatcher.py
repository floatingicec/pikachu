"""Central bounded ingestion dispatcher and fallback coordinator.

Provides bounded, thread-pooled execution for upstream fetchers so the
DAO can trigger on-demand ingestions without hanging web worker callbacks
or UI rendering.
"""

from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass
from datetime import date, datetime
import inspect
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)


@dataclass
class IngestionResult:
    """Outcome of an ingestion attempt for a dataset."""

    dataset_id: str
    success: bool
    records_updated: int = 0
    as_of: Optional[date] = None
    latency_seconds: float = 0.0
    message: str = ""
    status: DataStatus = DataStatus.UNAVAILABLE

    def __post_init__(self) -> None:
        if self.success and self.status == DataStatus.UNAVAILABLE:
            self.status = DataStatus.VALID
        elif not self.success and self.status == DataStatus.VALID:
            self.status = DataStatus.UNAVAILABLE


@dataclass
class CircuitBreakerState:
    """State tracker for a per-dataset circuit breaker."""

    failure_threshold: int = 3
    recovery_timeout: float = 30.0
    failure_count: int = 0
    last_failure_time: float = 0.0
    is_open: bool = False

    def record_success(self) -> None:
        """Reset failures and close circuit upon success."""
        self.failure_count = 0
        self.is_open = False

    def record_failure(self) -> None:
        """Increment failure count and trip circuit if threshold reached."""
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.failure_count >= self.failure_threshold:
            self.is_open = True

    @property
    def state(self) -> str:
        """Return current state name: CLOSED, OPEN, or HALF_OPEN."""
        if not self.is_open:
            return "CLOSED"
        if (time.time() - self.last_failure_time) > self.recovery_timeout:
            return "HALF_OPEN"
        return "OPEN"

    def can_attempt(self) -> bool:
        """Return True if execution is permitted, False if fast-failing."""
        return self.state in ("CLOSED", "HALF_OPEN")


def _parse_result_records(raw_res: dict) -> int:
    """Extract updated record count from handler response dictionary."""
    if "records_updated" in raw_res and isinstance(raw_res["records_updated"], int):
        return raw_res["records_updated"]
    if "rows" in raw_res and isinstance(raw_res["rows"], int):
        return raw_res["rows"]
    if "count" in raw_res and isinstance(raw_res["count"], int):
        return raw_res["count"]
    if "synced_dates" in raw_res and isinstance(raw_res["synced_dates"], list):
        return len(raw_res["synced_dates"])
    row_counts = [
        v for k, v in raw_res.items()
        if k.endswith("_rows") and isinstance(v, int)
    ]
    return sum(row_counts) if row_counts else 0


def _parse_result_as_of(raw_res: dict) -> Optional[date]:
    """Extract as_of date from handler response dictionary."""
    as_of_val = raw_res.get("as_of") or raw_res.get("latest_date") or raw_res.get("target_date")
    if as_of_val is None:
        return None
    if isinstance(as_of_val, datetime):
        return as_of_val.date()
    if isinstance(as_of_val, date):
        return as_of_val
    if isinstance(as_of_val, str) and as_of_val.strip():
        try:
            return date.fromisoformat(as_of_val.split("T")[0].strip())
        except Exception:
            return None
    return None


def _normalize_dict_result(
    dataset_id: str,
    raw_res: dict,
    latency: float,
) -> IngestionResult:
    """Normalize dictionary returned by ingestion handler."""
    status_val = raw_res.get("status")
    success = True
    if status_val is not None:
        if isinstance(status_val, bool):
            success = status_val
        elif isinstance(status_val, str):
            success = status_val.upper() in ("SUCCESS", "COMPLETED", "OK", "TRUE", "NOOP")
    elif "success" in raw_res:
        success = bool(raw_res["success"])

    records_updated = _parse_result_records(raw_res)
    as_of_date = _parse_result_as_of(raw_res)

    message = raw_res.get("message")
    if not message:
        if success:
            message = f"Ingestion completed successfully ({records_updated} records updated)"
        else:
            message = raw_res.get("error", "Ingestion failed with non-success status")

    return IngestionResult(
        dataset_id=dataset_id,
        success=success,
        records_updated=records_updated,
        as_of=as_of_date,
        latency_seconds=latency,
        message=message,
        status=DataStatus.VALID if success else DataStatus.UNAVAILABLE,
    )


class IngestionDispatcher:
    """Bounded, thread-pooled coordinator for upstream dataset ingestion fetchers."""

    def __init__(
        self,
        timeout_seconds: float = 8.0,
        max_workers: int = 4,
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0,
    ) -> None:
        self._timeout: float = timeout_seconds
        self._max_workers: int = max_workers
        self._failure_threshold: int = failure_threshold
        self._recovery_timeout: float = recovery_timeout
        self._breakers: Dict[str, CircuitBreakerState] = {}
        self._handlers: Dict[str, Callable[..., Any]] = {}
        self._lock = threading.Lock()
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="ingestion_worker",
        )

    def register(self, dataset_id: str, handler: Callable[..., Any]) -> None:
        """Register an ingestion handler callable for a dataset ID."""
        self._handlers[dataset_id] = handler

    def is_registered(self, dataset_id: str) -> bool:
        """Return True if an ingestion handler is registered for the dataset ID."""
        return dataset_id in self._handlers

    @property
    def registered_datasets(self) -> List[str]:
        """Return list of all registered dataset IDs."""
        return list(self._handlers.keys())

    @property
    def circuit_breakers(self) -> Dict[str, CircuitBreakerState]:
        """Return dictionary of circuit breakers by dataset ID."""
        return self._breakers

    def get_circuit_breaker(self, dataset_id: str) -> CircuitBreakerState:
        """Return or initialize circuit breaker state for a dataset."""
        with self._lock:
            if dataset_id not in self._breakers:
                self._breakers[dataset_id] = CircuitBreakerState(
                    failure_threshold=self._failure_threshold,
                    recovery_timeout=self._recovery_timeout,
                )
            return self._breakers[dataset_id]

    def reset_circuit_breaker(self, dataset_id: Optional[str] = None) -> None:
        """Reset circuit breaker state for a dataset or all datasets."""
        with self._lock:
            if dataset_id:
                if dataset_id in self._breakers:
                    self._breakers[dataset_id].record_success()
            else:
                for breaker in self._breakers.values():
                    breaker.record_success()

    def dispatch_ingestion(
        self,
        dataset_id: str,
        timeout: float = 5.0,
        force: bool = False,
    ) -> IngestionResult:
        """Convenience alias bounded to specified timeout."""
        return self.dispatch(dataset_id, force=force, timeout_seconds=timeout)

    def _call_handler(self, handler: Callable[..., Any], force: bool) -> Any:
        accepts_force = False
        try:
            sig = inspect.signature(handler)
            for p in sig.parameters.values():
                if p.kind == inspect.Parameter.VAR_KEYWORD or p.name == "force":
                    accepts_force = True
                    break
        except (TypeError, ValueError):
            accepts_force = True

        if accepts_force:
            try:
                return handler(force=force)
            except TypeError as exc:
                if "unexpected keyword argument 'force'" in str(exc):
                    return handler()
                raise
        else:
            return handler()

    def _normalize_result(
        self,
        dataset_id: str,
        raw_res: Any,
        latency: float,
    ) -> IngestionResult:
        if isinstance(raw_res, IngestionResult):
            return IngestionResult(
                dataset_id=raw_res.dataset_id or dataset_id,
                success=raw_res.success,
                records_updated=raw_res.records_updated,
                as_of=raw_res.as_of,
                latency_seconds=raw_res.latency_seconds if raw_res.latency_seconds > 0.0 else latency,
                message=raw_res.message,
                status=raw_res.status,
            )
        if isinstance(raw_res, dict):
            return _normalize_dict_result(dataset_id, raw_res, latency)
        if isinstance(raw_res, int):
            return IngestionResult(
                dataset_id=dataset_id,
                success=True,
                records_updated=raw_res,
                as_of=None,
                latency_seconds=latency,
                message=f"Ingestion updated {raw_res} records",
                status=DataStatus.VALID,
            )
        if isinstance(raw_res, bool):
            return IngestionResult(
                dataset_id=dataset_id,
                success=raw_res,
                records_updated=0,
                as_of=None,
                latency_seconds=latency,
                message="Ingestion completed" if raw_res else "Ingestion reported failure",
                status=DataStatus.VALID if raw_res else DataStatus.UNAVAILABLE,
            )
        return IngestionResult(
            dataset_id=dataset_id,
            success=True,
            records_updated=0,
            as_of=None,
            latency_seconds=latency,
            message="Ingestion completed successfully",
            status=DataStatus.VALID,
        )

    def _execute_with_timeout(
        self,
        dataset_id: str,
        handler: Callable[..., Any],
        force: bool,
        timeout: float,
        start_time: float,
        breaker: CircuitBreakerState,
    ) -> IngestionResult:
        """Run handler in thread pool with strict timeout and breaker updates."""
        future = None
        try:
            future = self._executor.submit(self._call_handler, handler, force)
            raw_res = future.result(timeout=timeout)
            latency = time.perf_counter() - start_time
            res = self._normalize_result(dataset_id, raw_res, latency)
            if res.success:
                breaker.record_success()
            else:
                breaker.record_failure()
            return res
        except (concurrent.futures.TimeoutError, TimeoutError):
            if future is not None:
                future.cancel()
            breaker.record_failure()
            latency = time.perf_counter() - start_time
            logger.warning("Ingestion timed out for dataset '%s' after %.2fs", dataset_id, timeout)
            return IngestionResult(
                dataset_id=dataset_id,
                success=False,
                records_updated=0,
                latency_seconds=latency,
                message=f"Ingestion timed out after {timeout:.2f}s",
                status=DataStatus.UNAVAILABLE,
            )
        except Exception as exc:
            breaker.record_failure()
            latency = time.perf_counter() - start_time
            logger.warning("Ingestion failed for dataset '%s': %s", dataset_id, exc, exc_info=True)
            return IngestionResult(
                dataset_id=dataset_id,
                success=False,
                records_updated=0,
                latency_seconds=latency,
                message=f"Ingestion failed: {exc}",
                status=DataStatus.UNAVAILABLE,
            )

    def dispatch(
        self,
        dataset_id: str,
        force: bool = False,
        timeout_seconds: Optional[float] = None,
    ) -> IngestionResult:
        """Dispatch ingestion for dataset_id within bounded timeout."""
        start_time = time.perf_counter()
        timeout = timeout_seconds if timeout_seconds is not None else self._timeout

        breaker = self.get_circuit_breaker(dataset_id)
        if not breaker.can_attempt():
            latency = time.perf_counter() - start_time
            logger.warning("Circuit breaker OPEN for dataset '%s'; skipping upstream fetch", dataset_id)
            return IngestionResult(
                dataset_id=dataset_id,
                success=False,
                records_updated=0,
                latency_seconds=latency,
                message=f"Circuit breaker open for dataset '{dataset_id}': service temporarily unavailable",
                status=DataStatus.UNAVAILABLE,
            )

        handler = self._handlers.get(dataset_id)
        if handler is None:
            latency = time.perf_counter() - start_time
            return IngestionResult(
                dataset_id=dataset_id,
                success=False,
                records_updated=0,
                latency_seconds=latency,
                message=f"No ingestion handler registered for dataset '{dataset_id}'",
                status=DataStatus.UNAVAILABLE,
            )

        return self._execute_with_timeout(dataset_id, handler, force, timeout, start_time, breaker)

    def shutdown(self, wait: bool = False) -> None:
        """Shutdown the underlying ThreadPoolExecutor."""
        self._executor.shutdown(wait=wait)


def _handle_korea_flows(force: bool = False, **kwargs: Any) -> Dict[str, Any]:
    from src.data.korea_flows.sync import sync_korea_flows
    from src.data.korea_flows.bop import sync_all_bop_data

    flows_res = sync_korea_flows(force=force)
    bop_res = sync_all_bop_data(force=force)

    flows_status = flows_res.get("status", "SUCCESS")
    bop_status = bop_res.get("status", "SUCCESS")
    flows_ok = flows_status in ("SUCCESS", "OK", True, "NOOP") if isinstance(flows_status, (str, bool)) else bool(flows_status)
    bop_ok = bop_status in ("SUCCESS", "OK", True, "NOOP") if isinstance(bop_status, (str, bool)) else bool(bop_status)
    composite_status = "SUCCESS" if (flows_ok and bop_ok) else "FAILED"

    flows_count = len(flows_res.get("synced_dates", []))
    bop_count = sum(
        v for k, v in bop_res.items()
        if k.endswith("_rows") and isinstance(v, (int, float))
    )
    total_rows = flows_count + int(bop_count)
    as_of = bop_res.get("as_of") or flows_res.get("latest_date")

    return {
        "status": composite_status,
        "rows": total_rows,
        "as_of": as_of,
        "details": {"flows": flows_res, "bop": bop_res},
    }


def _handle_korea_bop(force: bool = False, **kwargs: Any) -> Dict[str, Any]:
    from src.data.korea_flows.bop import sync_all_bop_data

    bop_res = sync_all_bop_data(force=force)
    bop_count = sum(
        v for k, v in bop_res.items()
        if k.endswith("_rows") and isinstance(v, (int, float))
    )
    return {
        "status": bop_res.get("status", "SUCCESS"),
        "rows": int(bop_count),
        "as_of": bop_res.get("as_of"),
        "details": bop_res,
    }


def _handle_taylor_inputs(force: bool = False, **kwargs: Any) -> Dict[str, Any]:
    from src.data.ingestion.taylor_inputs_sync import sync_taylor_inputs

    return sync_taylor_inputs(force=force)


def _handle_fx_carry(force: bool = False, **kwargs: Any) -> Dict[str, Any]:
    from src.analytics.engines.fx_carry_engine import FXCarryEngine

    return FXCarryEngine.sync_live_fx_carry_table(force=force)


def _handle_cb_policy(force: bool = False, **kwargs: Any) -> Dict[str, Any]:
    from src.risk.cb_policy_monitor import CBPolicyMonitor

    return CBPolicyMonitor().refresh_snapshot(force=force)


def _handle_vanda_structured(force: bool = False, **kwargs: Any) -> Dict[str, Any]:
    from src.data.access.providers.vanda import VandaStructuredAdapter

    adapter = VandaStructuredAdapter()
    return adapter.sync_all(headless=True)


def _handle_cftc_cot(force: bool = False, **kwargs: Any) -> Dict[str, Any]:
    from datetime import timedelta
    from src.data import unified_dao
    from src.data.access.free_sources.cftc_cot import refresh_cftc_cot

    eng = unified_dao._get_components().query._canonical_store.engine
    start_dt = date(2018, 1, 1) if force else (date.today() - timedelta(days=35))
    res = refresh_cftc_cot(eng, start=start_dt)
    return {
        "status": "SUCCESS" if str(getattr(res, "status", "")).upper() in ("SUCCESS", "OK", "VALID") else str(getattr(res, "status", "COMPLETED")),
        "rows": int(getattr(res, "records_updated", 0) or 0),
        "as_of": res.max_date.isoformat() if getattr(res, "max_date", None) is not None else None,
        "message": str(getattr(res, "message", "") or "CFTC COT refreshed."),
    }


def _wire_default_handlers(dispatcher: Optional[IngestionDispatcher] = None) -> None:
    """Wire default upstream fetcher handlers to the dispatcher."""
    target = dispatcher if dispatcher is not None else ingestion_dispatcher
    for ds_id in (
        "equity.korea.flows",
        "equity.korea.retail",
        "equity.korea.seibro",
    ):
        target.register(ds_id, _handle_korea_flows)

    for ds_id in (
        "bop.korea.current_account",
        "bop.korea.nps_flows",
        "bop.korea.household_foreign_assets",
        "bop.korea.foreign_local_holdings",
        "trade.korea.customs_flash",
    ):
        target.register(ds_id, _handle_korea_bop)

    for ds_id in (
        "macro.taylor.inputs.latest_all",
        "macro.taylor.inputs.history",
    ):
        target.register(ds_id, _handle_taylor_inputs)

    for ds_id in (
        "analytics.fx_carry.latest",
        "analytics.fx_carry.history",
    ):
        target.register(ds_id, _handle_fx_carry)

    target.register("macro.central_bank_policy.latest", _handle_cb_policy)

    for ds_id in (
        "free.cftc_cot.latest",
        "free.cftc_cot.history",
    ):
        target.register(ds_id, _handle_cftc_cot)

    for ds_id in (
        "positioning.canonical.latest",
        "positioning.vanda.latest",
        "research.chart_catalog",
    ):
        target.register(ds_id, _handle_vanda_structured)


def get_dispatcher() -> IngestionDispatcher:
    """Return the singleton IngestionDispatcher instance."""
    return ingestion_dispatcher


def dispatch_ingestion(
    dataset_id: str,
    timeout: float = 5.0,
    force: bool = False,
) -> IngestionResult:
    """Bounded dispatcher convenience entrypoint."""
    return get_dispatcher().dispatch(dataset_id, force=force, timeout_seconds=timeout)


# Singleton instance
ingestion_dispatcher = IngestionDispatcher(timeout_seconds=8.0)
_wire_default_handlers(ingestion_dispatcher)

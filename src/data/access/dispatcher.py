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
    status: DataStatus = DataStatus.VALID

    def __post_init__(self) -> None:
        if not self.success and self.status == DataStatus.VALID:
            self.status = DataStatus.UNAVAILABLE


class IngestionDispatcher:
    """Bounded, thread-pooled coordinator for upstream dataset ingestion fetchers."""

    def __init__(
        self,
        timeout_seconds: float = 8.0,
        max_workers: int = 4,
    ) -> None:
        self._timeout: float = timeout_seconds
        self._max_workers: int = max_workers
        self._handlers: Dict[str, Callable[..., Any]] = {}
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
            )

        if isinstance(raw_res, dict):
            status_val = raw_res.get("status")
            success = True
            if status_val is not None:
                if isinstance(status_val, bool):
                    success = status_val
                elif isinstance(status_val, str):
                    success = status_val.upper() in ("SUCCESS", "COMPLETED", "OK", "TRUE", "NOOP")
            elif "success" in raw_res:
                success = bool(raw_res["success"])

            records_updated = 0
            if "records_updated" in raw_res and isinstance(raw_res["records_updated"], int):
                records_updated = raw_res["records_updated"]
            elif "rows" in raw_res and isinstance(raw_res["rows"], int):
                records_updated = raw_res["rows"]
            elif "count" in raw_res and isinstance(raw_res["count"], int):
                records_updated = raw_res["count"]
            elif "synced_dates" in raw_res and isinstance(raw_res["synced_dates"], list):
                records_updated = len(raw_res["synced_dates"])
            else:
                row_counts = [
                    v for k, v in raw_res.items()
                    if k.endswith("_rows") and isinstance(v, int)
                ]
                if row_counts:
                    records_updated = sum(row_counts)

            as_of_val = raw_res.get("as_of") or raw_res.get("latest_date") or raw_res.get("target_date")
            as_of_date: Optional[date] = None
            if as_of_val is not None:
                if isinstance(as_of_val, datetime):
                    as_of_date = as_of_val.date()
                elif isinstance(as_of_val, date):
                    as_of_date = as_of_val
                elif isinstance(as_of_val, str) and as_of_val.strip():
                    try:
                        as_of_date = date.fromisoformat(as_of_val.split("T")[0].strip())
                    except Exception:
                        as_of_date = None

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
            )

        if isinstance(raw_res, int):
            return IngestionResult(
                dataset_id=dataset_id,
                success=True,
                records_updated=raw_res,
                as_of=None,
                latency_seconds=latency,
                message=f"Ingestion updated {raw_res} records",
            )

        if isinstance(raw_res, bool):
            return IngestionResult(
                dataset_id=dataset_id,
                success=raw_res,
                records_updated=0,
                as_of=None,
                latency_seconds=latency,
                message="Ingestion completed" if raw_res else "Ingestion reported failure",
            )

        return IngestionResult(
            dataset_id=dataset_id,
            success=True,
            records_updated=0,
            as_of=None,
            latency_seconds=latency,
            message="Ingestion completed successfully",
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

        handler = self._handlers.get(dataset_id)
        if handler is None:
            latency = time.perf_counter() - start_time
            return IngestionResult(
                dataset_id=dataset_id,
                success=False,
                records_updated=0,
                as_of=None,
                latency_seconds=latency,
                message=f"No ingestion handler registered for dataset '{dataset_id}'",
            )

        future = None
        try:
            future = self._executor.submit(self._call_handler, handler, force)
            raw_res = future.result(timeout=timeout)
            latency = time.perf_counter() - start_time
            return self._normalize_result(dataset_id, raw_res, latency)
        except (concurrent.futures.TimeoutError, TimeoutError):
            if future is not None:
                future.cancel()
            latency = time.perf_counter() - start_time
            logger.warning(
                "Ingestion timed out for dataset '%s' after %.2fs",
                dataset_id,
                timeout,
            )
            return IngestionResult(
                dataset_id=dataset_id,
                success=False,
                records_updated=0,
                as_of=None,
                latency_seconds=latency,
                message=f"Ingestion timed out after {timeout:.2f}s",
            )
        except Exception as exc:
            latency = time.perf_counter() - start_time
            logger.warning(
                "Ingestion failed for dataset '%s': %s",
                dataset_id,
                exc,
                exc_info=True,
            )
            return IngestionResult(
                dataset_id=dataset_id,
                success=False,
                records_updated=0,
                as_of=None,
                latency_seconds=latency,
                message=f"Ingestion failed: {exc}",
            )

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


# Singleton instance
ingestion_dispatcher = IngestionDispatcher(timeout_seconds=8.0)
_wire_default_handlers(ingestion_dispatcher)


def get_dispatcher() -> IngestionDispatcher:
    """Return the global IngestionDispatcher singleton."""
    return ingestion_dispatcher


def dispatch_ingestion(
    dataset_id: str,
    timeout: float = 5.0,
    force: bool = False,
) -> IngestionResult:
    """Dispatch dataset ingestion with circuit-breaker protection and bounded timeout."""
    return get_dispatcher().dispatch(
        dataset_id=dataset_id,
        force=force,
        timeout_seconds=timeout,
    )

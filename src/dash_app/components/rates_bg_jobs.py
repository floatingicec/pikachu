"""Single-flight non-blocking background job manager for Rates Desk pages."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
import threading
from typing import Any, Callable

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rates-bg")
_LOCK = threading.RLock()
_JOBS: dict[str, dict[str, Any]] = {}


def _snapshot_job(entry: dict[str, Any]) -> dict[str, Any]:
    """Resolve future state into a clean serializable status dict."""
    fut: Future | None = entry.get("future")
    if fut is None:
        return {
            "status": str(entry.get("status", "IDLE")),
            "result": entry.get("result"),
            "error": entry.get("error"),
        }
    if not fut.done():
        return {"status": "RUNNING", "result": None, "error": None}
    if entry.get("status") == "RUNNING":
        exc = fut.exception()
        if exc is not None:
            entry["status"] = "ERROR"
            entry["result"] = None
            entry["error"] = f"{type(exc).__name__}: {exc}"
        else:
            entry["status"] = "DONE"
            entry["result"] = fut.result()
            entry["error"] = None
    return {
        "status": entry["status"],
        "result": entry["result"],
        "error": entry["error"],
    }


def submit_rates_job(job_key: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Submit fn under single-flight job_key; returns RUNNING if already active."""
    key = str(job_key)
    with _LOCK:
        existing = _JOBS.get(key)
        if existing is not None:
            fut = existing.get("future")
            if fut is not None and not fut.done():
                return {"status": "RUNNING", "job_key": key, "result": None, "error": None}
        future = _EXECUTOR.submit(fn, *args, **kwargs)
        _JOBS[key] = {
            "future": future,
            "status": "RUNNING",
            "result": None,
            "error": None,
        }
        return {"status": "SUBMITTED", "job_key": key, "result": None, "error": None}


def get_rates_job_status(job_key: str) -> dict[str, Any]:
    """Return {status: IDLE|RUNNING|DONE|ERROR, result, error} for job_key."""
    key = str(job_key)
    with _LOCK:
        entry = _JOBS.get(key)
        if entry is None:
            return {"status": "IDLE", "result": None, "error": None}
        return _snapshot_job(entry)


def clear_rates_job(job_key: str) -> bool:
    """Clear completed or failed job state for job_key."""
    key = str(job_key)
    with _LOCK:
        entry = _JOBS.get(key)
        if entry is None:
            return False
        fut = entry.get("future")
        if fut is not None and not fut.done():
            return False
        _JOBS.pop(key, None)
        return True


__all__ = ["submit_rates_job", "get_rates_job_status", "clear_rates_job"]

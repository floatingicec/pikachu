# -*- coding: utf-8 -*-
"""Bounded thread-pool & concurrency circuit-breaker for Dash LLM callbacks.

Prevents concurrent slow LLM calls from starving Waitress's 8-thread WSGI worker pool.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import logging
import threading
from typing import Any, Callable, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

_MAX_CONCURRENT_LLM_CALLS = 3
_LLM_SEMAPHORE = threading.BoundedSemaphore(_MAX_CONCURRENT_LLM_CALLS)
_LLM_EXECUTOR = ThreadPoolExecutor(
    max_workers=_MAX_CONCURRENT_LLM_CALLS,
    thread_name_prefix="pikachu_llm_guard",
)


def run_bounded_llm(
    fn: Callable[..., T],
    *args: Any,
    timeout_seconds: float = 45.0,
    acquire_timeout: float = 1.0,
    label: str = "LLM call",
    **kwargs: Any,
) -> T:
    """Execute ``fn`` inside a bounded executor with fast overload rejection and timeout."""
    acquired = _LLM_SEMAPHORE.acquire(timeout=acquire_timeout)
    if not acquired:
        raise RuntimeError(
            f"DataStatus.DEGRADED: {label} busy — max {_MAX_CONCURRENT_LLM_CALLS} concurrent LLM requests active. "
            "Please retry shortly so dashboard responsiveness is preserved."
        )
    future = _LLM_EXECUTOR.submit(fn, *args, **kwargs)
    try:
        return future.result(timeout=timeout_seconds)
    except FuturesTimeoutError as exc:
        future.cancel()
        logger.warning("%s timed out after %.1fs", label, timeout_seconds)
        raise TimeoutError(
            f"DataStatus.DEGRADED: {label} timed out after {timeout_seconds:.0f}s."
        ) from exc
    finally:
        _LLM_SEMAPHORE.release()

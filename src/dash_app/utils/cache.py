# -*- coding: utf-8 -*-
"""Cache utilities for Dash application using functools.lru_cache."""
from __future__ import annotations

import functools
import time
from typing import Any, Callable


def _wrap_with_optional_ttl(fn: Callable, *, maxsize: int, ttl: float | None) -> Callable:
    if ttl is None or ttl <= 0:
        return functools.lru_cache(maxsize=maxsize)(fn)

    ttl_sec = float(ttl)

    @functools.lru_cache(maxsize=maxsize)
    def _bucketed(_ttl_bucket: int, *args: Any, **kwargs: Any) -> Any:
        return fn(*args, **kwargs)

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        bucket = int(time.monotonic() // ttl_sec)
        return _bucketed(bucket, *args, **kwargs)

    wrapper.cache_clear = _bucketed.cache_clear  # type: ignore[attr-defined]
    wrapper.cache_info = _bucketed.cache_info  # type: ignore[attr-defined]
    return wrapper


def cached_data(func: Callable | None = None, **kwargs: Any) -> Callable:
    """Decorator caching return values via lru_cache with optional ``ttl`` (seconds)."""
    maxsize = int(kwargs.get("maxsize", 128))
    ttl = kwargs.get("ttl", 300)

    def decorator(fn: Callable) -> Callable:
        return _wrap_with_optional_ttl(fn, maxsize=maxsize, ttl=ttl)

    if func is not None and callable(func):
        return _wrap_with_optional_ttl(func, maxsize=128, ttl=300)
    return decorator


def cached_resource(func: Callable | None = None, **kwargs: Any) -> Callable:
    """Decorator mimicking cached_resource using functools.lru_cache."""
    maxsize = kwargs.get("maxsize", 32)
    def decorator(fn: Callable) -> Callable:
        return functools.lru_cache(maxsize=maxsize)(fn)

    if func is not None and callable(func):
        return functools.lru_cache(maxsize=32)(func)
    return decorator


class CacheManager:
    """In-memory cache manager for Dash app."""

    def __init__(self) -> None:
        self._store: dict[str, Any] = {}

    def get(self, key: str, default: Any = None) -> Any:
        return self._store.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value

    def clear(self) -> None:
        self._store.clear()

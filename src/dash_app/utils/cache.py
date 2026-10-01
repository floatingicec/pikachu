# -*- coding: utf-8 -*-
"""Cache utilities for Dash application using functools.lru_cache."""
from __future__ import annotations

import functools
from typing import Any, Callable


def cached_data(func: Callable | None = None, **kwargs: Any) -> Callable:
    """Decorator mimicking cached_data using functools.lru_cache."""
    maxsize = kwargs.get("maxsize", 128)
    def decorator(fn: Callable) -> Callable:
        return functools.lru_cache(maxsize=maxsize)(fn)

    if func is not None and callable(func):
        return functools.lru_cache(maxsize=128)(func)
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

"""Explicit SQLAlchemy engine lifecycle management for storage adapters."""

from __future__ import annotations

from dataclasses import dataclass
import re
import threading
from typing import Any, Callable

import sqlalchemy

from .base import DataStoreConfigurationError


EngineFactory = Callable[..., Any]
_PASSWORD_IN_URL = re.compile(r"(://)([^/@]+)(@)")


def _redact_database_url(database_url: str) -> str:
    return _PASSWORD_IN_URL.sub(r"\1***\3", database_url)


def _validate_pool_options(pool_size: int, max_overflow: int, pool_recycle: int) -> None:
    if type(pool_size) is not int or pool_size < 1:
        raise DataStoreConfigurationError("pool_size must be a positive integer")
    if type(max_overflow) is not int or max_overflow < 0:
        raise DataStoreConfigurationError("max_overflow must be a non-negative integer")
    if type(pool_recycle) is not int or pool_recycle < 0:
        raise DataStoreConfigurationError("pool_recycle must be a non-negative integer")


def create_database_engine(
    database_url: str,
    *,
    pool_size: int = 5,
    max_overflow: int = 10,
    pool_recycle: int = 3600,
    echo: bool = False,
    engine_factory: EngineFactory | None = None,
) -> Any:
    """Create one configured engine and never replace a failure with another database."""
    if not isinstance(database_url, str) or not database_url.strip():
        raise DataStoreConfigurationError("database_url must be a non-empty string")
    _validate_pool_options(pool_size, max_overflow, pool_recycle)
    factory = engine_factory or sqlalchemy.create_engine
    kwargs: dict[str, object] = {"echo": echo, "pool_pre_ping": True}
    if not database_url.startswith("sqlite"):
        kwargs.update(
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_recycle=pool_recycle,
        )
    if database_url.startswith("mariadb+mariadbconnector://"):
        try:
            import mariadb  # noqa: F401
        except ImportError:
            database_url = "mysql+pymysql://" + database_url[len("mariadb+mariadbconnector://"):]
    elif database_url.startswith("mariadb://"):
        try:
            import mariadb  # noqa: F401
        except ImportError:
            database_url = "mysql+pymysql://" + database_url[len("mariadb://"):]
    try:
        return factory(database_url, **kwargs)
    except Exception as exc:
        raise DataStoreConfigurationError(
            f"could not create database engine for {_redact_database_url(database_url)}"
        ) from exc


@dataclass(frozen=True)
class _EngineSettings:
    database_url: str
    pool_size: int
    max_overflow: int
    pool_recycle: int
    echo: bool


class EnginePool:
    """Thread-safe process-local engine cache with explicit disposal."""

    def __init__(self, engine_factory: EngineFactory | None = None) -> None:
        self._engine_factory = engine_factory
        self._engines: dict[_EngineSettings, Any] = {}
        self._lock = threading.Lock()

    def get_engine(
        self,
        database_url: str,
        *,
        pool_size: int = 5,
        max_overflow: int = 10,
        pool_recycle: int = 3600,
        echo: bool = False,
    ) -> Any:
        settings = _EngineSettings(database_url, pool_size, max_overflow, pool_recycle, echo)
        with self._lock:
            engine = self._engines.get(settings)
            if engine is None:
                engine = create_database_engine(
                    database_url,
                    pool_size=pool_size,
                    max_overflow=max_overflow,
                    pool_recycle=pool_recycle,
                    echo=echo,
                    engine_factory=self._engine_factory,
                )
                self._engines[settings] = engine
            return engine

    def dispose_all(self) -> None:
        with self._lock:
            engines = tuple(self._engines.values())
            self._engines.clear()
        for engine in engines:
            engine.dispose()

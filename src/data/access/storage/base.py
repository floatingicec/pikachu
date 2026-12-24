"""Immutable contracts shared by canonical and raw storage adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from math import isfinite
from pathlib import Path
import re
from typing import Protocol, runtime_checkable
import uuid

import pandas as pd

from ..providers.base import ProviderBatch
from ..requests import HistoryRequest
from ..types import DataStatus, DataWarning


_HEX_HASH = re.compile(r"^[0-9a-fA-F]{64}$")


class DataStoreError(RuntimeError):
    """Base error raised at the persistent-data boundary."""


class DataStoreConfigurationError(DataStoreError):
    """Raised for invalid storage configuration or unavailable SQL drivers."""


class DataStoreReadError(DataStoreError):
    """Raised when canonical data cannot be read reliably."""


class DataStoreWriteError(DataStoreError):
    """Raised when canonical or raw data cannot be written reliably."""


class RawDataConflictError(DataStoreWriteError):
    """Raised when a deterministic raw target already contains different data."""


def _require_aware(value: datetime | None, label: str, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if value is None or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")


def _copy_frame(value: pd.DataFrame, label: str) -> pd.DataFrame:
    if not isinstance(value, pd.DataFrame) or value.empty:
        raise ValueError(f"{label} must be a non-empty pandas DataFrame")
    return value.copy(deep=True)


class _DefensiveFrame:
    """DataFrame descriptor that owns one private snapshot and exposes copies only."""

    def __set_name__(self, owner: type[object], name: str) -> None:
        self._storage_name = f"_{owner.__name__}__{name}"

    def __get__(
        self, instance: object | None, owner: type[object] | None = None
    ) -> pd.DataFrame:
        if instance is None:
            raise AttributeError
        captured = object.__getattribute__(instance, self._storage_name)
        return captured.copy(deep=True)

    def __set__(self, instance: object, value: pd.DataFrame) -> None:
        object.__setattr__(
            instance,
            self._storage_name,
            _copy_frame(value, "frame"),
        )


@dataclass(frozen=True)
class CanonicalBatch:
    """Validated canonical rows ready for one transactional publication."""

    request: HistoryRequest
    frame: pd.DataFrame = _DefensiveFrame()
    source: str
    contract_version: int
    provider_timestamp: datetime | None
    available_at: datetime
    ingested_at: datetime
    quality_status: DataStatus
    coverage: float
    raw_uri: str
    content_hash: str
    dataset_id: str = "market.daily_prices"
    is_manual_override: bool = False
    version_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def __post_init__(self) -> None:
        if not isinstance(self.request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        if not all(isinstance(value, str) and value.strip() for value in (self.source, self.dataset_id, self.raw_uri, self.version_id)):
            raise ValueError("source, dataset_id, raw_uri, and version_id must be non-empty strings")
        if type(self.contract_version) is not int or self.contract_version < 1:
            raise ValueError("contract_version must be a positive integer")
        if not isinstance(self.quality_status, DataStatus):
            raise ValueError("quality_status must be a DataStatus")
        if not isinstance(self.coverage, (int, float)) or not isfinite(float(self.coverage)) or not 0 <= self.coverage <= 1:
            raise ValueError("coverage must be between 0 and 1")
        if not isinstance(self.content_hash, str) or not _HEX_HASH.fullmatch(self.content_hash):
            raise ValueError("content_hash must be a 64-character hexadecimal SHA-256 hash")
        if type(self.is_manual_override) is not bool:
            raise ValueError("is_manual_override must be a boolean")
        _require_aware(self.provider_timestamp, "provider_timestamp", optional=True)
        _require_aware(self.available_at, "available_at")
        _require_aware(self.ingested_at, "ingested_at")
        object.__setattr__(self, "coverage", float(self.coverage))


CanonicalMarketBatch = CanonicalBatch


@dataclass(frozen=True)
class CanonicalVersion:
    """One complete canonical version resolved from the operational store."""

    version_id: str
    dataset_id: str
    contract_version: int
    request: HistoryRequest
    frame: pd.DataFrame = _DefensiveFrame()
    source: str
    provider_timestamp: datetime | None
    available_at: datetime
    ingested_at: datetime
    quality_status: DataStatus
    coverage: float
    raw_uri: str
    content_hash: str
    is_manual_override: bool
    published: bool
    warnings: tuple[DataWarning, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        if not self.published:
            raise ValueError("CanonicalVersion must represent a published version")


@dataclass(frozen=True)
class RawWriteReceipt:
    """Stable evidence of an immutable raw provider response."""

    path: Path
    content_hash: str
    provider: str
    dataset_id: str
    request_id: str
    received_at: datetime
    row_count: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "path", Path(self.path))
        if not _HEX_HASH.fullmatch(self.content_hash):
            raise ValueError("content_hash must be a SHA-256 hash")
        _require_aware(self.received_at, "received_at")


@runtime_checkable
class CanonicalMarketStore(Protocol):
    """Canonical operational repository for market-history versions."""

    def read_history(self, request: HistoryRequest) -> CanonicalVersion | None: ...

    def publish_version(self, batch: CanonicalBatch) -> CanonicalVersion: ...


@runtime_checkable
class RawStore(Protocol):
    """Immutable provider-response repository."""

    def write_batch(self, batch: ProviderBatch) -> RawWriteReceipt: ...

"""Provider contracts shared by all external market-data adapters."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Protocol, runtime_checkable

import pandas as pd

from ..requests import HistoryRequest


class ProviderError(RuntimeError):
    """Base class for failures at an external provider boundary."""


class ProviderConfigurationError(ProviderError):
    """Raised when a provider is missing configuration or violates policy."""


class ProviderUnavailableError(ProviderError):
    """Raised when a configured provider cannot be reached or loaded."""


class ProviderTimeoutError(ProviderError):
    """Raised when a bounded provider operation exceeds its deadline."""


class ProviderResponseError(ProviderError):
    """Raised when a provider returns an unusable response."""


def _require_aware(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")


def _deep_freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType(
            {deepcopy(key): _deep_freeze(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(_deep_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_deep_freeze(item) for item in value)
    return deepcopy(value)


def _freeze_string_mapping(value: Mapping[str, str]) -> Mapping[str, str]:
    copied = dict(value)
    if any(not isinstance(key, str) or not isinstance(item, str) for key, item in copied.items()):
        raise ValueError("symbol_map must contain string keys and values")
    return MappingProxyType(copied)


@dataclass(frozen=True)
class ProviderBatch:
    """One defensively captured response from a market-data provider."""

    request_id: str
    provider: str
    request: HistoryRequest
    frame: pd.DataFrame
    received_at: datetime
    provider_timestamp: datetime | None
    symbol_map: Mapping[str, str] = field(default_factory=dict)
    raw_metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.request_id, str) or not self.request_id.strip():
            raise ValueError("request_id must be a non-empty string")
        if not isinstance(self.provider, str) or not self.provider.strip():
            raise ValueError("provider must be a non-empty string")
        if not isinstance(self.request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        if not isinstance(self.frame, pd.DataFrame) or self.frame.empty:
            raise ProviderResponseError(f"{self.provider} returned an empty or malformed frame")
        _require_aware(self.received_at, "received_at")
        if self.provider_timestamp is not None:
            _require_aware(self.provider_timestamp, "provider_timestamp")
        if not isinstance(self.symbol_map, Mapping):
            raise ValueError("symbol_map must be a mapping")
        if not isinstance(self.raw_metadata, Mapping):
            raise ValueError("raw_metadata must be a mapping")

        object.__setattr__(self, "frame", self.frame.copy(deep=True))
        object.__setattr__(self, "symbol_map", _freeze_string_mapping(self.symbol_map))
        object.__setattr__(self, "raw_metadata", _deep_freeze(self.raw_metadata))


@dataclass(frozen=True)
class ProviderHealth:
    """A point-in-time provider availability observation."""

    provider: str
    available: bool
    checked_at: datetime
    message: str | None = None
    details: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.provider, str) or not self.provider.strip():
            raise ValueError("provider must be a non-empty string")
        if type(self.available) is not bool:
            raise ValueError("available must be a boolean")
        _require_aware(self.checked_at, "checked_at")
        if not isinstance(self.details, Mapping):
            raise ValueError("details must be a mapping")
        object.__setattr__(self, "details", _deep_freeze(self.details))


@runtime_checkable
class MarketDataProvider(Protocol):
    name: str

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch: ...

    def health(self) -> ProviderHealth: ...


@runtime_checkable
class ApprovedWebProvider(MarketDataProvider, Protocol):
    """A market-data provider restricted to an explicit web allowlist."""

    allowed_hosts: tuple[str, ...]

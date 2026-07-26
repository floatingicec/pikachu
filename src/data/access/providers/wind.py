"""Injection-first Wind history adapter with bounded native-runtime access."""

from __future__ import annotations

from datetime import datetime, timezone
import threading
from types import MappingProxyType
from typing import Mapping, Protocol
import uuid

import pandas as pd

from ..requests import HistoryRequest
from .base import (
    ProviderBatch,
    ProviderError,
    ProviderHealth,
    ProviderResponseError,
    ProviderTimeoutError,
)
from .wind_worker import WindWorkerClient


class WindHistoryClient(Protocol):
    def fetch_history(
        self,
        symbols: tuple[str, ...],
        fields: tuple[str, ...],
        start: object,
        end: object,
    ) -> object: ...


_WIND_LOCK = threading.Lock()


class WindProvider:
    """Fetch raw Wind history while bounding serialized worker access."""

    name = "wind"

    def __init__(
        self,
        client: WindHistoryClient | None = None,
        *,
        instrument_map: Mapping[str, str] | None = None,
        lock: object | None = None,
        lock_timeout: float = 5.0,
    ) -> None:
        if lock_timeout <= 0:
            raise ValueError("lock_timeout must be positive")
        copied_map = dict(instrument_map or {})
        if any(not isinstance(key, str) or not isinstance(value, str) for key, value in copied_map.items()):
            raise ValueError("instrument_map must contain string keys and values")
        self._client = client if client is not None else WindWorkerClient()
        self._instrument_map = MappingProxyType(copied_map)
        self._lock = lock if lock is not None else _WIND_LOCK
        self._lock_timeout = float(lock_timeout)

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        vendor_symbols = tuple(
            self._instrument_map.get(symbol, symbol) for symbol in request.symbols
        )
        acquired = self._lock.acquire(timeout=self._lock_timeout)
        if not acquired:
            raise ProviderTimeoutError(
                f"wind lock was not acquired within {self._lock_timeout:g}s"
            )
        try:
            response = self._client.fetch_history(
                vendor_symbols,
                request.fields,
                request.start,
                request.end,
            )
        except (TimeoutError, ProviderTimeoutError) as exc:
            raise ProviderTimeoutError("wind history request timed out") from exc
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderResponseError(f"wind history request failed: {exc}") from exc
        finally:
            self._lock.release()

        if not isinstance(response, pd.DataFrame) or response.empty:
            raise ProviderResponseError("wind returned an empty or malformed response")

        return ProviderBatch(
            request_id=uuid.uuid4().hex,
            provider=self.name,
            request=request,
            frame=response,
            received_at=datetime.now(timezone.utc),
            provider_timestamp=None,
            symbol_map=dict(zip(request.symbols, vendor_symbols, strict=True)),
            raw_metadata={},
        )

    def health(self) -> ProviderHealth:
        checked_at = datetime.now(timezone.utc)
        health = getattr(self._client, "health", None)
        if health is None:
            return ProviderHealth(
                provider=self.name,
                available=True,
                checked_at=checked_at,
                details={"client": "injected"},
            )
        try:
            result = health()
        except Exception as exc:
            return ProviderHealth(
                provider=self.name,
                available=False,
                checked_at=checked_at,
                message=str(exc),
            )
        return ProviderHealth(
            provider=self.name,
            available=bool(result),
            checked_at=checked_at,
        )

"""Injection-first Bloomberg history adapter."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol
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


class BloombergHistoryClient(Protocol):
    def bdh(
        self,
        tickers: list[str],
        fields: list[str],
        start: str,
        end: str,
        *,
        ovrds: list[object],
        elms: list[object],
        longdata: bool,
    ) -> object: ...


class _LazyLegacyBloombergClient:
    """Load the legacy wrapper only when an actual request is made."""

    def bdh(
        self,
        tickers: list[str],
        fields: list[str],
        start: str,
        end: str,
        *,
        ovrds: list[object],
        elms: list[object],
        longdata: bool,
    ) -> object:
        from src.core import api_bloomberg

        return api_bloomberg.bdh(
            tickers,
            fields,
            start,
            end,
            overrides=ovrds,
            elements=elms,
            raise_errors=True,
        )

    def health(self) -> object:
        from src.core import api_bloomberg

        return api_bloomberg.healthcheck()


class BloombergProvider:
    """Fetch raw Bloomberg history without quality, storage, or cache policy."""

    name = "bloomberg"

    def __init__(self, client: BloombergHistoryClient | None = None) -> None:
        self._client = client if client is not None else _LazyLegacyBloombergClient()

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        try:
            response = self._client.bdh(
                list(request.symbols),
                list(request.fields),
                request.start.strftime("%Y%m%d"),
                request.end.strftime("%Y%m%d"),
                ovrds=[],
                elms=[],
                longdata=False,
            )
        except (TimeoutError, ProviderTimeoutError) as exc:
            raise ProviderTimeoutError("bloomberg history request timed out") from exc
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderResponseError(f"bloomberg history request failed: {exc}") from exc

        if not isinstance(response, pd.DataFrame) or response.empty:
            raise ProviderResponseError("bloomberg returned an empty or malformed response")

        return ProviderBatch(
            request_id=uuid.uuid4().hex,
            provider=self.name,
            request=request,
            frame=response,
            received_at=datetime.now(timezone.utc),
            provider_timestamp=None,
            symbol_map={symbol: symbol for symbol in request.symbols},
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
        if isinstance(result, ProviderHealth):
            return result
        if isinstance(result, dict):
            return ProviderHealth(
                provider=self.name,
                available=bool(result.get("available")),
                checked_at=checked_at,
                message=str(result.get("reason")) if result.get("reason") else None,
                details=result,
            )
        return ProviderHealth(
            provider=self.name,
            available=bool(result),
            checked_at=checked_at,
        )

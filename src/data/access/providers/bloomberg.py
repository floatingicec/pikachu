"""Injection-first Bloomberg history adapter."""

from __future__ import annotations

from datetime import datetime, timezone
import threading
from typing import Callable, Protocol
import uuid

import pandas as pd

from ..requests import HistoryRequest
from .base import (
    ProviderBatch,
    ProviderError,
    ProviderHealth,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


class BloombergSessionUnavailable(RuntimeError):
    """Internal signal that no usable Bloomberg session can be established."""


class BloombergQueryFailure(RuntimeError):
    """Internal signal that an established Bloomberg session rejected a query."""


_BLOOMBERG_HISTORY_IO_LOCK = threading.Lock()


class LegacyBloombergHistoryClient:
    """Own Bloomberg BDH execution and legacy response shaping.

    The caller supplies the session factory so ``src.core.api_bloomberg`` can
    retain its long-standing ``get_connection`` monkeypatch seam without
    retaining request or response implementation.
    """

    def __init__(
        self,
        *,
        connection_factory: Callable[[], object],
        io_lock: object | None = None,
    ) -> None:
        self._connection_factory = connection_factory
        self._io_lock = io_lock if io_lock is not None else _BLOOMBERG_HISTORY_IO_LOCK

    def bdh(
        self,
        tickers: object,
        fields: object,
        start: object,
        end: object,
        *,
        ovrds: list[object],
        elms: list[object],
        longdata: bool,
        dates: object = None,
    ) -> pd.DataFrame:
        start_text = start.strftime("%Y%m%d") if hasattr(start, "strftime") else start
        end_text = end.strftime("%Y%m%d") if hasattr(end, "strftime") else end
        try:
            connection = self._connection_factory()
        except (ImportError, ModuleNotFoundError, ConnectionError, OSError) as exc:
            raise BloombergSessionUnavailable(str(exc)) from exc
        if connection is None:
            raise BloombergSessionUnavailable("Bloomberg connection is unavailable.")

        try:
            with self._io_lock:
                quotes = connection.bdh(
                    tickers,
                    fields,
                    start_text,
                    end_text,
                    ovrds=ovrds,
                    elms=elms,
                    longdata=longdata,
                )
        except (ImportError, ModuleNotFoundError, ConnectionError, OSError) as exc:
            raise BloombergSessionUnavailable(str(exc)) from exc
        except ValueError as exc:
            raise BloombergQueryFailure(str(exc)) from exc
        except Exception as exc:
            raise BloombergQueryFailure(str(exc)) from exc

        if not isinstance(quotes, pd.DataFrame):
            raise BloombergQueryFailure("Bloomberg returned a non-DataFrame response")
        return _shape_legacy_bdh_response(quotes, tickers, fields, dates=dates)


def _shape_legacy_bdh_response(
    quotes: pd.DataFrame,
    tickers: object,
    fields: object,
    *,
    dates: object = None,
) -> pd.DataFrame:
    """Preserve the established ``api_bloomberg.bdh`` result shapes."""
    if type(tickers) is list:
        if len(tickers) > 1:
            if isinstance(quotes.columns, pd.MultiIndex) and (
                len(fields) == 1 if isinstance(fields, list) else not isinstance(fields, list)
            ):
                quotes.columns = quotes.columns.droplevel(1)
            quotes = quotes.set_index(pd.to_datetime(quotes.index, dayfirst=False))
            if isinstance(quotes.columns, pd.MultiIndex):
                quotes = quotes.loc[:, (tickers, slice(None))]
            else:
                quotes = quotes[[ticker for ticker in tickers if ticker in quotes.columns]]
            quotes.index.name = "datetime"
        elif type(fields) is list and len(fields) == 1:
            if isinstance(quotes.columns, pd.MultiIndex):
                quotes.columns = quotes.columns.droplevel(1)
            else:
                for field in fields:
                    if field in quotes.columns:
                        quotes = quotes.rename(columns={field: tickers[0]})
                        break
            quotes = quotes.set_index(pd.to_datetime(quotes.index, dayfirst=False))
            quotes.index.name = "datetime"
    elif type(fields) is list:
        if len(fields) > 1:
            if isinstance(quotes.columns, pd.MultiIndex):
                quotes.columns = quotes.columns.droplevel(0)
            quotes = quotes.set_index(pd.to_datetime(quotes.index, dayfirst=False))
            quotes = quotes.loc[:, [column in fields for column in quotes.columns]]
            quotes.columns.name = ""
            quotes.index.name = "datetime"
        else:
            if isinstance(quotes.columns, pd.MultiIndex):
                quotes.columns = quotes.columns.droplevel(1)
            else:
                for field in fields:
                    if field in quotes.columns:
                        ticker_name = tickers if isinstance(tickers, str) else tickers[0]
                        quotes = quotes.rename(columns={field: ticker_name})
                        break
            quotes = quotes.set_index(pd.to_datetime(quotes.index, dayfirst=False))
            quotes.index.name = "datetime"
    else:
        if isinstance(quotes.columns, pd.MultiIndex):
            quotes.columns = quotes.columns.droplevel(1)
            quotes = quotes.set_index(pd.to_datetime(quotes.index, dayfirst=False))
            quotes.index.name = "datetime"
    if dates is not None and not (isinstance(dates, list) and not dates):
        quotes = quotes.reindex(index=dates).ffill()
    return quotes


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

        try:
            return api_bloomberg.bdh(
                tickers,
                fields,
                start,
                end,
                overrides=ovrds,
                elements=elms,
                raise_errors=True,
            )
        except api_bloomberg.BloombergUnavailable as exc:
            raise ProviderUnavailableError(
                f"bloomberg history service is unavailable: {exc}"
            ) from exc
        except api_bloomberg.BloombergQueryError as exc:
            raise ProviderResponseError(
                f"bloomberg history request failed: {exc}"
            ) from exc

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
        except (
            BloombergSessionUnavailable,
            ImportError,
            ModuleNotFoundError,
            ConnectionError,
            OSError,
        ) as exc:
            raise ProviderUnavailableError(
                f"bloomberg history service is unavailable: {exc}"
            ) from exc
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

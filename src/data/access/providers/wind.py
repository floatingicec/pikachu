"""Injection-first Wind history adapter with bounded native-runtime access."""

from __future__ import annotations

from datetime import datetime, timezone
import threading
from types import MappingProxyType
from typing import Callable, Mapping, Protocol, TypeVar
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
from .wind_worker import WindWorkerClient


class WindHistoryClient(Protocol):
    def fetch_history(
        self,
        symbols: tuple[str, ...],
        fields: tuple[str, ...],
        start: object,
        end: object,
    ) -> object: ...


_T = TypeVar("_T")


class WindOperationCoordinator:
    """Serialize every native Wind operation behind one bounded lock."""

    def __init__(self, lock: object | None = None) -> None:
        self._lock = lock if lock is not None else threading.Lock()

    def run(self, operation: Callable[[], _T], *, timeout: float) -> _T:
        acquired = self._lock.acquire(timeout=timeout)
        if not acquired:
            raise ProviderTimeoutError(
                f"wind lock was not acquired within {timeout:g}s"
            )
        try:
            return operation()
        finally:
            self._lock.release()


_DEFAULT_WIND_COORDINATOR = WindOperationCoordinator()


def run_serialized_wind_operation(
    operation: Callable[[], _T], *, timeout: float = 5.0
) -> _T:
    """Run adapter and compatibility-wrapper Wind work through one coordinator."""
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    return _DEFAULT_WIND_COORDINATOR.run(operation, timeout=float(timeout))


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
        
        default_map = {
            "SPX Index": "SPX.GI",
            "NKY Index": "N225.GI",
            "HSI Index": "HSI.HI",
            "HSCEI Index": "HSCEI.HI",
            "HSTECH Index": "HSTECH.HI",
            "SHCOMP Index": "000001.SH",
            "000300 Index": "000300.SH",
            "SHSZ300 Index": "000300.SH",
            "510300 CH Equity": "510300.SH",
            "510050 CH Equity": "510050.SH",
            "510500 CH Equity": "510500.SH",
            "159919 CH Equity": "159919.SZ",
            ".SCSBA Index": "S0057526",
            "CNRR007 Index": "M0066350",
            "HKSCSH.WI": "M0017126",
            "SHSCNC.WI": "S2707371",
            "KOSPI Index": "KS11.GI",
            "TWSE Index": "TWII.TW",
            "AS51 Index": "AS51.GI",
            "SENSEX Index": "SENSEX.GI",
            "EURUSD Curncy": "EURUSD.FX",
            "USDJPY Curncy": "USDJPY.FX",
            "GBPUSD Curncy": "GBPUSD.FX",
            "AUDUSD Curncy": "AUDUSD.FX",
            "USDCAD Curncy": "USDCAD.FX",
            "USDCHF Curncy": "USDCHF.FX",
            "NZDUSD Curncy": "NZDUSD.FX",
            "USDSGD Curncy": "USDSGD.FX",
            "USDCNH Curncy": "USDCNH.FX",
            "USDCNY Curncy": "USDCNY.FX",
            "USDKRW Curncy": "USDKRW.FX",
            "USDTHB Curncy": "USDTHB.FX",
            "USDILS Curncy": "USDILS.FX",
            "EUR Curncy": "EURUSD.FX",
            "JPY Curncy": "USDJPY.FX",
            "GBP Curncy": "GBPUSD.FX",
            "AUD Curncy": "AUDUSD.FX",
            "NZD Curncy": "NZDUSD.FX",
            "SGD Curncy": "USDSGD.FX",
            "CHF Curncy": "USDCHF.FX",
            "CNH Curncy": "USDCNH.FX",
            "CNY Curncy": "USDCNY.FX",
            "KRW Curncy": "USDKRW.FX",
            "THB Curncy": "USDTHB.FX",
            "ILS Curncy": "USDILS.FX",
        }
        copied_map = dict(default_map)
        try:
            from ..china_macro_ingest import CHINA_WIND_EDB_SYMBOL_MAP
            for _alias, _edb_code in CHINA_WIND_EDB_SYMBOL_MAP.items():
                copied_map.setdefault(_alias, _edb_code)
        except Exception:
            pass
        if instrument_map is not None:
            copied_map.update(instrument_map)
            
        if any(not isinstance(key, str) or not isinstance(value, str) for key, value in copied_map.items()):
            raise ValueError("instrument_map must contain string keys and values")
        self._client = client if client is not None else WindWorkerClient()
        self._instrument_map = MappingProxyType(copied_map)
        self._coordinator = (
            WindOperationCoordinator(lock) if lock is not None else _DEFAULT_WIND_COORDINATOR
        )
        self._lock_timeout = float(lock_timeout)

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        vendor_symbols = tuple(
            self._instrument_map.get(symbol, symbol) for symbol in request.symbols
        )
        try:
            response = self._coordinator.run(
                lambda: self._client.fetch_history(
                    vendor_symbols,
                    request.fields,
                    request.start,
                    request.end,
                ),
                timeout=self._lock_timeout,
            )
        except ProviderTimeoutError:
            raise
        except TimeoutError as exc:
            raise ProviderTimeoutError("wind history request timed out") from exc
        except ProviderError:
            raise
        except (ImportError, ModuleNotFoundError, ConnectionError, OSError) as exc:
            raise ProviderUnavailableError(
                f"wind history service is unavailable: {exc}"
            ) from exc
        except Exception as exc:
            raise ProviderResponseError(f"wind history request failed: {exc}") from exc

        if not isinstance(response, pd.DataFrame) or response.empty:
            raise ProviderResponseError("wind returned an empty or malformed response")

        if "symbol" in response.columns:
            reverse_symbol_map = dict(zip(vendor_symbols, request.symbols))
            response["symbol"] = response["symbol"].map(reverse_symbol_map).fillna(response["symbol"])

        return ProviderBatch(
            request_id=uuid.uuid4().hex,
            provider=self.name,
            request=request,
            frame=response,
            received_at=datetime.now(timezone.utc),
            provider_timestamp=None,
            symbol_map=MappingProxyType(dict(zip(request.symbols, vendor_symbols, strict=True))),
            raw_metadata={},
        )

    def health(self) -> ProviderHealth:
        checked_at = datetime.now(timezone.utc)
        health = getattr(self._client, "health", None)
        if health is None:
            return ProviderHealth(
                provider=self.name,
                available=False,
                checked_at=checked_at,
                message="wind client health has not been established",
                details={"reason": "unestablished"},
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
        if isinstance(result, Mapping):
            return ProviderHealth(
                provider=self.name,
                available=result.get("available") is True,
                checked_at=checked_at,
                message=str(result.get("reason")) if result.get("reason") else None,
                details=result,
            )
        if type(result) is bool:
            return ProviderHealth(
                provider=self.name,
                available=result,
                checked_at=checked_at,
            )
        return ProviderHealth(
            provider=self.name,
            available=False,
            checked_at=checked_at,
            message="wind health probe returned an unsupported result",
        )

"""Injection-first Bloomberg history adapter."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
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
    """Run Bloomberg history in an installed Bloomberg-capable Python runtime.

    The Dash runtime is Python 3.12, while the locally installed Bloomberg SDK
    is Python 3.11.  The bridge keeps the DAO boundary in-process while running
    only the vendor SDK call in that compatible runtime.
    """

    _FIELD_MAP = {
        "open_price": "PX_OPEN",
        "high_price": "PX_HIGH",
        "low_price": "PX_LOW",
        "close_price": "PX_LAST",
        "volume": "PX_VOLUME",
    }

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
        runtime = os.environ.get("PIKACHU_BLOOMBERG_PYTHON")
        if not runtime:
            candidate = Path.home() / "anaconda3_old" / "python.exe"
            runtime = str(candidate) if candidate.is_file() else ""
        if not runtime:
            raise ProviderUnavailableError(
                "No Bloomberg-capable Python runtime is configured. Set "
                "PIKACHU_BLOOMBERG_PYTHON to a Python executable with pdblp/blpapi."
            )

        vendor_fields = [self._FIELD_MAP.get(field, field) for field in fields]
        payload = {
            "tickers": tickers,
            "fields": vendor_fields,
            "start": start,
            "end": end,
        }
        script = """
import json, sys
import pdblp
p = json.load(sys.stdin)
c = pdblp.BCon(host='127.0.0.1', port=8194, timeout=10000)
try:
    c.start()
    f = c.bdh(p['tickers'], p['fields'], p['start'], p['end'], longdata=True)
    if f is None or f.empty:
        raise RuntimeError('Bloomberg returned no history')
    f['date'] = f['date'].astype(str)
    json.dump(f.to_dict('records'), sys.stdout)
finally:
    c.stop()
"""
        try:
            bridge_env = os.environ.copy()
            # Do not leak the active virtual environment's interpreter paths
            # into the independently installed Bloomberg runtime.
            bridge_env.pop("PYTHONHOME", None)
            bridge_env.pop("PYTHONPATH", None)
            bridge_env.pop("VIRTUAL_ENV", None)
            completed = subprocess.run(
                [runtime, "-c", script], input=json.dumps(payload), text=True,
                capture_output=True, timeout=30, check=False, env=bridge_env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderUnavailableError(f"Bloomberg runtime failed: {exc}") from exc
        if completed.returncode != 0:
            raise ProviderUnavailableError(
                f"Bloomberg history request failed: {completed.stderr.strip() or completed.stdout.strip()}"
            )
        try:
            raw_rows = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise ProviderResponseError("Bloomberg runtime returned malformed JSON") from exc

        reverse = {vendor: canonical for canonical, vendor in self._FIELD_MAP.items()}
        observations: dict[tuple[object, object], dict[str, object]] = {}
        for raw in raw_rows:
            canonical = reverse.get(str(raw.get("field", "")))
            if canonical is None:
                continue
            key = (raw.get("ticker"), raw.get("date"))
            observations.setdefault(key, {})[canonical] = raw.get("value")

        # The DAO's canonical natural key includes ``field`` but each row must
        # retain the complete OHLCV observation for contract validation.
        rows: list[dict[str, object]] = []
        canonical_fields = tuple(self._FIELD_MAP)
        for (symbol, trade_date), values in observations.items():
            observation = {
                "symbol": symbol,
                "trade_date": trade_date,
                **{field: values.get(field, pd.NA) for field in canonical_fields},
            }
            for field in canonical_fields:
                rows.append({**observation, "field": field})
        if not rows:
            raise ProviderResponseError("Bloomberg response contained no canonical fields")
        return pd.DataFrame(rows)

    def health(self) -> object:
        runtime = os.environ.get("PIKACHU_BLOOMBERG_PYTHON")
        if runtime:
            return {"available": Path(runtime).is_file(), "runtime": runtime}
        candidate = Path.home() / "anaconda3_old" / "python.exe"
        return {"available": candidate.is_file(), "runtime": str(candidate)}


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

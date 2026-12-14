"""Injection-first Bloomberg history adapter."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
import socket
from pathlib import Path
import subprocess
import threading
from typing import Callable, Mapping, Protocol, Sequence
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
_NON_BLOOMBERG_CFTC_PREFIXES: tuple[str, ...] = (
    "IMM0",
    "CFTCGCNL",
    "CFTCSINL",
    "CFTCCLNL",
    "CFTCHGNL",
)
logger = logging.getLogger(__name__)


def _is_non_bloomberg_cftc_symbol(symbol: object) -> bool:
    return str(symbol or "").strip().upper().startswith(_NON_BLOOMBERG_CFTC_PREFIXES)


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


def _records_to_canonical_bdh_frame(raw_rows: list[dict[str, object]]) -> pd.DataFrame:
    """Convert raw xbbg/pdblp long-format BDH records into canonical history rows."""
    observations: dict[tuple[object, object], dict[str, object]] = {}
    for raw in raw_rows:
        raw_field = str(raw.get("field", ""))
        raw_val = raw.get("value")
        ticker = str(raw.get("ticker", ""))
        raw_date = str(raw.get("date", "")).split()[0].split("T")[0]
        if not ticker or not raw_date:
            continue
        obs = observations.setdefault((ticker, raw_date), {})
        obs[raw_field] = raw_val
        if raw_field == "PX_LAST":
            obs["close_price"] = raw_val
            obs["value"] = raw_val
            obs["net_position"] = raw_val
        elif raw_field == "PX_OPEN":
            obs["open_price"] = raw_val
        elif raw_field == "PX_HIGH":
            obs["high_price"] = raw_val
        elif raw_field == "PX_LOW":
            obs["low_price"] = raw_val
        elif raw_field == "PX_VOLUME":
            obs["volume"] = raw_val

    rows: list[dict[str, object]] = []
    for (symbol, trade_date), values in observations.items():
        row: dict[str, object] = {
            "symbol": symbol,
            "trade_date": trade_date,
            "open_price": values.get("open_price", values.get("PX_OPEN", pd.NA)),
            "high_price": values.get("high_price", values.get("PX_HIGH", pd.NA)),
            "low_price": values.get("low_price", values.get("PX_LOW", pd.NA)),
            "close_price": values.get("close_price", values.get("PX_LAST", pd.NA)),
            "volume": values.get("volume", values.get("PX_VOLUME", pd.NA)),
            "value": values.get("value", values.get("PX_LAST", pd.NA)),
            "net_position": values.get("net_position", values.get("PX_LAST", pd.NA)),
        }
        for k, v in values.items():
            if k not in row:
                row[k] = v
        rows.append(row)
    return pd.DataFrame(rows)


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
        "value": "PX_LAST",
        "price": "PX_LAST",
        "net_position": "PX_LAST",
    }

    def _try_xbbg_inprocess(
        self, tickers: list[str], vendor_fields: list[str], start: str, end: str
    ) -> pd.DataFrame | None:
        try:
            from xbbg import blp
            raw = blp.bdh(tickers=tickers, flds=vendor_fields, start_date=start, end_date=end)
            if raw is None:
                return None
            df = raw.to_pandas() if hasattr(raw, "to_pandas") else pd.DataFrame(raw)
            if df is None:
                return None
            if df.empty:
                # Live in-process xbbg succeeded and Bloomberg legitimately returned 0 rows
                # (e.g. weekend/holiday/pre-market delta window); do not re-query via subprocesses.
                return pd.DataFrame()
            df = df.copy()
            df["date"] = df["date"].astype(str)
            frame = _records_to_canonical_bdh_frame(df.to_dict("records"))
            return frame if not frame.empty else pd.DataFrame()
        except Exception as exc:
            msg = str(exc)
            logger.warning("xbbg in-process request failed (%s); falling back to subprocess", msg)
            if any(tok in msg.lower() for tok in ("sessionterminated", "worker", "terminated", "disconnect")):
                try:
                    from xbbg import blp
                    for hook_name in ("disconnect", "reset", "stop"):
                        hook = getattr(blp, hook_name, None)
                        if callable(hook):
                            hook()
                except Exception:
                    pass
            return None

    def _try_xbbg_subprocess(
        self, tickers: list[str], vendor_fields: list[str], start: str, end: str
    ) -> pd.DataFrame | None:
        antig_py = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
        if not os.path.isfile(antig_py):
            return None
        script = (
            f"import json\nfrom xbbg import blp\n"
            f"raw = blp.bdh(tickers={tickers!r}, flds={vendor_fields!r}, start_date={start!r}, end_date={end!r})\n"
            f"df = raw.to_pandas()\n"
            f"if not df.empty:\n    df['date'] = df['date'].astype(str)\n"
            f"    print(json.dumps(df.to_dict('records')))\n"
        )
        bridge_env = os.environ.copy()
        bridge_env.pop("PYTHONPATH", None)
        bridge_env.pop("PYTHONHOME", None)
        try:
            proc = subprocess.run(
                [antig_py, "-c", script], capture_output=True, text=True, timeout=25,
                env=bridge_env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            if proc.returncode == 0:
                payload = proc.stdout.strip()
                if not payload:
                    return pd.DataFrame()
                frame = _records_to_canonical_bdh_frame(json.loads(payload))
                return frame if not frame.empty else pd.DataFrame()
        except Exception as exc:
            msg = str(exc)
            logger.warning("xbbg in-process request failed (%s); falling back to subprocess", msg)
            if any(tok in msg.lower() for tok in ("sessionterminated", "worker", "terminated", "disconnect")):
                try:
                    from xbbg import blp
                    for hook_name in ("disconnect", "reset", "stop"):
                        hook = getattr(blp, hook_name, None)
                        if callable(hook):
                            hook()
                except Exception:
                    pass
            return None
        return None

    def _legacy_pdblp_subprocess(
        self, tickers: list[str], vendor_fields: list[str], start: str, end: str
    ) -> pd.DataFrame:
        runtime = os.environ.get("PIKACHU_BLOOMBERG_PYTHON")
        if not runtime:
            candidate = Path.home() / "anaconda3_old" / "python.exe"
            runtime = str(candidate) if candidate.is_file() else ""
        if not runtime:
            raise ProviderUnavailableError(
                "No Bloomberg-capable Python runtime is configured. Set PIKACHU_BLOOMBERG_PYTHON."
            )
        payload = {"tickers": tickers, "fields": vendor_fields, "start": start, "end": end}
        script = (
            "import json, sys, pandas as pd, pdblp\np = json.load(sys.stdin)\n"
            "c = pdblp.BCon(host='127.0.0.1', port=8194, timeout=10000)\ntry:\n    c.start()\n"
            "    frames = []\n    for ticker in p['tickers']:\n        try:\n"
            "            df = c.bdh([ticker], p['fields'], p['start'], p['end'], longdata=True)\n"
            "            if df is not None and not df.empty: frames.append(df)\n"
            "        except ValueError as err:\n"
            "            raw = err.args[0] if err.args else None\n"
            "            if isinstance(raw, list) and raw:\n"
            "                frames.append(pd.DataFrame([{'date': str(i[0]), 'ticker': str(i[1]), "
            "'field': str(i[2]), 'value': float(i[3])} for i in raw if len(i) == 4]))\n"
            "    if not frames: raise RuntimeError('Bloomberg returned no history for requested symbols')\n"
            "    f = pd.concat(frames, ignore_index=True); f['date'] = f['date'].astype(str)\n"
            "    json.dump(f.to_dict('records'), sys.stdout)\nfinally:\n    c.stop()\n"
        )
        bridge_env = os.environ.copy()
        for var in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            bridge_env.pop(var, None)
        try:
            done = subprocess.run(
                [runtime, "-c", script], input=json.dumps(payload), text=True, capture_output=True,
                timeout=30, check=False, env=bridge_env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderUnavailableError(f"Bloomberg runtime failed: {exc}") from exc
        if done.returncode != 0:
            raise ProviderUnavailableError(
                f"Bloomberg history request failed: {done.stderr.strip() or done.stdout.strip()}"
            )
        try:
            raw_rows = json.loads(done.stdout)
        except json.JSONDecodeError as exc:
            raise ProviderResponseError("Bloomberg runtime returned malformed JSON") from exc
        frame = _records_to_canonical_bdh_frame(raw_rows)
        if frame.empty:
            raise ProviderResponseError("Bloomberg response contained no observations")
        return frame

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
        vendor_fields = list(dict.fromkeys([
            self._FIELD_MAP.get(field, field)
            for field in fields
            if field not in {"symbol", "trade_date", "date", "ticker"}
        ])) or ["PX_LAST"]
        if not _is_bloomberg_listening():
            raise ProviderUnavailableError("Bloomberg Desktop API is not listening on 127.0.0.1:8194")
        for loader in (self._try_xbbg_inprocess, self._try_xbbg_subprocess):
            frame = loader(tickers, vendor_fields, start, end)
            if frame is not None:
                return frame
        return self._legacy_pdblp_subprocess(tickers, vendor_fields, start, end)

    def bulkref(self, ticker: str, field: str) -> pd.DataFrame:
        """Fetch one Bloomberg bulk reference field through xbbg or legacy bridge."""
        try:
            from xbbg import blp
            raw = blp.bds(tickers=ticker, flds=field)
            if raw is not None:
                df_xbbg = raw.to_pandas() if hasattr(raw, "to_pandas") else pd.DataFrame(raw)
                if isinstance(df_xbbg, pd.DataFrame):
                    return df_xbbg
        except Exception:
            pass

        runtime = os.environ.get("PIKACHU_BLOOMBERG_PYTHON")
        if not runtime:
            candidate = Path.home() / "anaconda3_old" / "python.exe"
            runtime = str(candidate) if candidate.is_file() else ""
        if not runtime:
            raise ProviderUnavailableError(
                "No Bloomberg-capable Python runtime is configured. Set "
                "PIKACHU_BLOOMBERG_PYTHON to a Python executable with pdblp/blpapi."
            )

        payload = {"ticker": ticker, "field": field}
        script = """
import json, sys
import pdblp
p = json.load(sys.stdin)
c = pdblp.BCon(host='127.0.0.1', port=8194, timeout=10000)
try:
    c.start()
    f = c.bulkref(p['ticker'], p['field'])
    if f is None or f.empty:
        raise RuntimeError('Bloomberg returned no curve snapshot')
    json.dump(f.to_dict('records'), sys.stdout, default=str)
finally:
    c.stop()
"""
        try:
            bridge_env = os.environ.copy()
            bridge_env.pop("PYTHONHOME", None)
            bridge_env.pop("PYTHONPATH", None)
            bridge_env.pop("VIRTUAL_ENV", None)
            completed = subprocess.run(
                [runtime, "-c", script], input=json.dumps(payload), text=True,
                capture_output=True, timeout=30, check=False, env=bridge_env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderUnavailableError(f"Bloomberg runtime failed: {exc}") from exc
        if completed.returncode != 0:
            raise ProviderUnavailableError(
                "Bloomberg curve request failed: "
                f"{completed.stderr.strip() or completed.stdout.strip()}"
            )
        try:
            raw_rows = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise ProviderResponseError("Bloomberg runtime returned malformed curve JSON") from exc
        if not isinstance(raw_rows, list) or not raw_rows:
            raise ProviderResponseError("Bloomberg returned no curve snapshot rows")
        return pd.DataFrame(raw_rows)

    def health(self) -> object:
        if not _is_bloomberg_listening():
            return {"available": False, "reason": "Bloomberg port 8194 is not listening"}
        antig_py = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
        if os.path.isfile(antig_py):
            return {"available": True, "runtime": antig_py, "source": "xbbg/antig"}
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
        valid_symbols = [s for s in request.symbols if not _is_non_bloomberg_cftc_symbol(s)]
        if not valid_symbols:
            raise ProviderUnavailableError("CFTC-only symbols routed to public_market provider")
        try:
            start_fmt = request.start.strftime("%Y%m%d") if hasattr(request.start, "strftime") else str(request.start).replace("-", "")
            end_fmt = request.end.strftime("%Y%m%d") if hasattr(request.end, "strftime") else str(request.end).replace("-", "")
            response = self._client.bdh(
                valid_symbols,
                list(request.fields),
                start_fmt,
                end_fmt,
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
            symbol_map={symbol: symbol for symbol in valid_symbols},
            raw_metadata={},
        )

    def fetch_curve_snapshot(
        self,
        ticker: str,
        *,
        field: str = "CURVE_TENOR_RATES",
    ) -> dict[str, float]:
        """Fetch and normalize one YCSW curve snapshot for the governed DAO."""
        if not isinstance(ticker, str) or not ticker.strip():
            raise ValueError("ticker must be a non-empty string")
        bulkref = getattr(self._client, "bulkref", None)
        if not callable(bulkref):
            raise ProviderUnavailableError(
                "Bloomberg client does not support governed curve snapshots"
            )
        try:
            response = bulkref(ticker.strip(), field)
        except ProviderError:
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise ProviderUnavailableError(
                f"bloomberg curve service is unavailable: {exc}"
            ) from exc
        except Exception as exc:
            raise ProviderResponseError(
                f"bloomberg curve request failed: {exc}"
            ) from exc
        rates = parse_curve_snapshot_response(response)
        if not rates:
            raise ProviderResponseError(
                f"bloomberg returned no tenor rates for {ticker.strip()}"
            )
        return rates

    def fetch_curve_snapshots_batch(
        self,
        tickers: Sequence[str],
        *,
        field: str = "CURVE_TENOR_RATES",
        chunk_size: int = 20,
    ) -> dict[str, dict[str, float]]:
        """Batch-fetch multiple YCSW curve snapshots via in-process xbbg ``bds``."""
        clean = list(dict.fromkeys(str(t).strip() for t in tickers if str(t).strip()))
        if not clean or not _is_bloomberg_listening():
            return {}
        try:
            from xbbg import blp
        except Exception:
            return {}
        results: dict[str, dict[str, float]] = {}
        step = max(1, int(chunk_size))
        for idx in range(0, len(clean), step):
            chunk = clean[idx : idx + step]
            try:
                raw = blp.bds(tickers=chunk, flds=field)
                df = raw.to_pandas() if hasattr(raw, "to_pandas") else (
                    raw.to_native().to_pandas() if hasattr(raw, "to_native") else pd.DataFrame(raw)
                )
            except Exception:
                continue
            if not isinstance(df, pd.DataFrame) or df.empty or "ticker" not in df.columns:
                continue
            for tkr, grp in df.groupby("ticker"):
                rates = parse_curve_snapshot_response(grp)
                if rates:
                    results[str(tkr).strip()] = rates
        return results

    def fetch_tenors_snapshot(
        self,
        tenor_map: Mapping[str, str],
        *,
        field: str = "PX_LAST",
    ) -> dict[str, float]:
        """Fetch and normalize individual tenor tickers (e.g. USGG10YR Index) for benchmark curves."""
        if not tenor_map or not isinstance(tenor_map, Mapping):
            raise ValueError("tenor_map must be a non-empty mapping of tenor -> ticker")

        tickers = list(tenor_map.values())
        rates: dict[str, float] = {}

        # 1. Direct xbbg in environment
        try:
            from xbbg import blp
            raw = blp.bdp(tickers=tickers, flds=[field])
            df = raw.to_pandas() if hasattr(raw, "to_pandas") else pd.DataFrame(raw)
            if not df.empty:
                ticker_to_val: dict[str, float] = {}
                for r in df.to_dict("records"):
                    t = str(r.get("ticker", "")).strip()
                    val = r.get("value")
                    if val is not None and not pd.isna(val):
                        try:
                            ticker_to_val[t] = round(float(val), 6)
                        except (ValueError, TypeError):
                            pass
                for tenor, ticker in tenor_map.items():
                    if ticker in ticker_to_val:
                        rates[tenor] = ticker_to_val[ticker]
                if rates:
                    return rates
        except Exception:
            pass

        # 2. Fallback via batch history
        try:
            today = date.today()
            batch_df = self.fetch_history_batch(
                ProviderHistoryRequest(
                    symbols=tuple(tickers),
                    fields=(field,),
                    start=today - timedelta(days=5),
                    end=today,
                )
            ).frame
            if not batch_df.empty:
                for tenor, ticker in tenor_map.items():
                    sub = batch_df[batch_df["symbol"] == ticker]
                    if not sub.empty:
                        last_val = sub.iloc[-1].get("close_price") or sub.iloc[-1].get("value")
                        if last_val is not None and not pd.isna(last_val):
                            rates[tenor] = round(float(last_val), 6)
                if rates:
                    return rates
        except Exception:
            pass

        if not rates:
            raise ProviderResponseError(
                f"bloomberg returned no tenor rates for constituent tickers {tickers[:3]}"
            )
        return rates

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
            msg = str(result.get("reason")) if result.get("reason") else (f"Connected via {result.get('source', 'runtime')}" if result.get("available") else None)
            return ProviderHealth(
                provider=self.name,
                available=bool(result.get("available")),
                checked_at=checked_at,
                message=msg,
                details=result,
            )
        return ProviderHealth(
            provider=self.name,
            available=bool(result),
            checked_at=checked_at,
        )


def parse_curve_snapshot_response(response: object) -> dict[str, float]:
    """Normalize the row or column layouts returned by Bloomberg ``bulkref``."""
    if not isinstance(response, pd.DataFrame) or response.empty:
        return {}
    columns = list(response.columns)
    rates: dict[str, float] = {}

    if {"name", "value", "position"}.issubset(columns):
        for _position, group in response.groupby("position"):
            tenor: str | None = None
            rate: float | None = None
            for _, row in group.iterrows():
                name = str(row.get("name", "")).strip().upper()
                if name == "TENOR":
                    value = row.get("value")
                    if value is not None:
                        tenor = str(value).strip()
                elif "MID" in name and ("YIELD" in name or "RATE" in name or "RT" in name):
                    try:
                        rate = float(row.get("value"))
                    except (TypeError, ValueError):
                        rate = None
            if tenor and rate is not None:
                rates[tenor] = round(rate, 6)
        return rates

    tenor_column = next(
        (column for column in columns if str(column).strip().lower() in {"tenor", "tenor name"}),
        None,
    )
    rate_column = next(
        (
            column for column in columns
            if "MID" in str(column).upper()
            and any(token in str(column).upper() for token in ("YIELD", "RATE", "RT"))
        ),
        None,
    )
    if tenor_column is None or rate_column is None:
        return {}
    for _, row in response.iterrows():
        tenor = str(row.get(tenor_column, "")).strip()
        if not tenor or tenor.lower() == "nan":
            continue
        try:
            rates[tenor] = round(float(row.get(rate_column)), 6)
        except (TypeError, ValueError):
            continue
    return rates


def _is_bloomberg_listening(host: str = '127.0.0.1', port: int = 8194, timeout: float = 0.1) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ConnectionRefusedError, TimeoutError):
        return False




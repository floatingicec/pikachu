"""Injection-first Bloomberg history adapter."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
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
from .bbg_quota import BloombergQuotaGovernor, get_bloomberg_quota_governor, make_bbg_cache_key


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

    def bdh_long(
        self,
        tickers: Sequence[str],
        fields: Sequence[str],
        start: str,
        end: str,
    ) -> pd.DataFrame:
        """Fetch multi-field historical series in canonical long format (ticker, date, field, value)."""
        clean_tickers = list(dict.fromkeys(str(t).strip() for t in tickers if str(t).strip()))
        clean_fields = list(dict.fromkeys(str(f).strip() for f in fields if str(f).strip()))
        if not clean_tickers or not clean_fields:
            return pd.DataFrame()
        if not _is_bloomberg_listening():
            raise ProviderUnavailableError("Bloomberg Desktop API is not listening on 127.0.0.1:8194")

        # 1. In-process xbbg (natively returns ticker/date/field/value)
        try:
            from xbbg import blp

            raw = blp.bdh(tickers=clean_tickers, flds=clean_fields, start_date=start, end_date=end)
            if raw is not None:
                df = raw.to_pandas() if hasattr(raw, "to_pandas") else pd.DataFrame(raw)
                norm = _normalize_long_bdh_frame(df, clean_tickers)
                if not norm.empty:
                    return norm
                if isinstance(df, pd.DataFrame) and df.empty:
                    return pd.DataFrame()
        except Exception as exc:
            logger.warning("xbbg in-process bdh_long failed (%s); falling back to subprocess", exc)

        # 2. Subprocess xbbg in antig runtime
        antig_py = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
        if os.path.isfile(antig_py):
            script = (
                "import json\nfrom xbbg import blp\n"
                f"raw = blp.bdh(tickers={clean_tickers!r}, flds={clean_fields!r}, start_date={start!r}, end_date={end!r})\n"
                "df = raw.to_pandas() if hasattr(raw, 'to_pandas') else raw\n"
                "if df is not None and not df.empty:\n"
                "    df = df.copy()\n"
                "    if 'date' in df.columns: df['date'] = df['date'].astype(str)\n"
                "    print(json.dumps(df.to_dict('records'), default=str))\n"
            )
            bridge_env = os.environ.copy()
            bridge_env.pop("PYTHONPATH", None)
            bridge_env.pop("PYTHONHOME", None)
            try:
                proc = subprocess.run(
                    [antig_py, "-c", script],
                    capture_output=True,
                    text=True,
                    timeout=35,
                    env=bridge_env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
                if proc.returncode == 0:
                    payload = proc.stdout.strip()
                    if not payload:
                        return pd.DataFrame()
                    return _normalize_long_bdh_frame(pd.DataFrame(json.loads(payload)), clean_tickers)
            except Exception as exc:
                logger.warning("xbbg subprocess bdh_long failed (%s)", exc)

        # 3. Legacy pdblp subprocess (longdata=True)
        runtime = os.environ.get("PIKACHU_BLOOMBERG_PYTHON")
        if not runtime:
            candidate = Path.home() / "anaconda3_old" / "python.exe"
            runtime = str(candidate) if candidate.is_file() else ""
        if not runtime:
            raise ProviderUnavailableError(
                "No Bloomberg-capable Python runtime is configured for multi-field BDH."
            )
        payload = {"tickers": clean_tickers, "fields": clean_fields, "start": start, "end": end}
        script = (
            "import json, sys, pandas as pd, pdblp\n"
            "p = json.load(sys.stdin)\n"
            "c = pdblp.BCon(host='127.0.0.1', port=8194, timeout=10000)\n"
            "try:\n"
            "    c.start()\n"
            "    f = c.bdh(p['tickers'], p['fields'], p['start'], p['end'], longdata=True)\n"
            "    if f is None or f.empty:\n"
            "        json.dump([], sys.stdout)\n"
            "    else:\n"
            "        f = f.copy()\n"
            "        if 'date' in f.columns: f['date'] = f['date'].astype(str)\n"
            "        json.dump(f.to_dict('records'), sys.stdout, default=str)\n"
            "finally:\n"
            "    c.stop()\n"
        )
        bridge_env = os.environ.copy()
        for var in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            bridge_env.pop(var, None)
        try:
            done = subprocess.run(
                [runtime, "-c", script],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                timeout=45,
                check=False,
                env=bridge_env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderUnavailableError(f"Bloomberg bdh_long runtime failed: {exc}") from exc
        if done.returncode != 0:
            raise ProviderUnavailableError(
                f"Bloomberg bdh_long request failed: {done.stderr.strip() or done.stdout.strip()}"
            )
        try:
            rows = json.loads(done.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise ProviderResponseError("Bloomberg bdh_long runtime returned malformed JSON") from exc
        return _normalize_long_bdh_frame(pd.DataFrame(rows), clean_tickers)

    def intraday_bars(
        self,
        ticker: str,
        start: str,
        end: str,
        *,
        bar_size: int = 15,
        event_type: str = "TRADE",
    ) -> pd.DataFrame:
        """Fetch intraday OHLCV bars (UTC timestamps) via in-process pdblp or legacy subprocess."""
        if not _is_bloomberg_listening():
            raise ProviderUnavailableError("Bloomberg Desktop API is not listening on 127.0.0.1:8194")
        # 1. In-process pdblp if available
        try:
            import pdblp

            con = pdblp.BCon(host="127.0.0.1", port=8194, timeout=10000)
            con.start()
            try:
                quotes = con.bdib(
                    ticker=ticker,
                    start_datetime=start,
                    end_datetime=end,
                    event_type=event_type,
                    interval=int(bar_size),
                )
            finally:
                con.stop()
            return quotes if isinstance(quotes, pd.DataFrame) else pd.DataFrame()
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("In-process pdblp bdib failed for %s (%s); falling back to subprocess", ticker, exc)

        # 2. Legacy pdblp subprocess
        runtime = os.environ.get("PIKACHU_BLOOMBERG_PYTHON")
        if not runtime:
            candidate = Path.home() / "anaconda3_old" / "python.exe"
            runtime = str(candidate) if candidate.is_file() else ""
        if not runtime:
            raise ProviderUnavailableError(
                "No Bloomberg-capable Python runtime is configured for intraday bars (bdib)."
            )
        payload = {
            "ticker": ticker,
            "start": start,
            "end": end,
            "bar_size": int(bar_size),
            "event_type": event_type,
        }
        script = (
            "import json, sys, pdblp\n"
            "p = json.load(sys.stdin)\n"
            "c = pdblp.BCon(host='127.0.0.1', port=8194, timeout=10000)\n"
            "try:\n"
            "    c.start()\n"
            "    q = c.bdib(ticker=p['ticker'], start_datetime=p['start'], end_datetime=p['end'], "
            "event_type=p['event_type'], interval=p['bar_size'])\n"
            "    if q is None or q.empty:\n"
            "        json.dump([], sys.stdout)\n"
            "    else:\n"
            "        q = q.copy().reset_index()\n"
            "        idx_col = q.columns[0]\n"
            "        q[idx_col] = q[idx_col].astype(str)\n"
            "        json.dump({'index_col': idx_col, 'rows': q.to_dict('records')}, sys.stdout, default=str)\n"
            "finally:\n"
            "    c.stop()\n"
        )
        bridge_env = os.environ.copy()
        for var in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            bridge_env.pop(var, None)
        try:
            done = subprocess.run(
                [runtime, "-c", script],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
                env=bridge_env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderUnavailableError(f"Bloomberg bdib runtime failed: {exc}") from exc
        if done.returncode != 0:
            raise ProviderUnavailableError(
                f"Bloomberg bdib request failed: {done.stderr.strip() or done.stdout.strip()}"
            )
        raw_obj = json.loads(done.stdout or "[]")
        if isinstance(raw_obj, dict) and raw_obj.get("rows"):
            df = pd.DataFrame(raw_obj["rows"])
            idx_col = raw_obj.get("index_col")
            if idx_col in df.columns:
                df[idx_col] = pd.to_datetime(df[idx_col])
                df = df.set_index(idx_col)
            return df
        return pd.DataFrame()

    def bdp(self, tickers: Sequence[str], fields: Sequence[str]) -> pd.DataFrame:
        """Fetch Bloomberg reference snapshot fields via in-process xbbg, antig subprocess, or pdblp."""
        clean_tickers = list(dict.fromkeys(str(t).strip() for t in tickers if str(t).strip()))
        clean_fields = list(dict.fromkeys(str(f).strip() for f in fields if str(f).strip()))
        if not clean_tickers or not clean_fields:
            return pd.DataFrame()
        if not _is_bloomberg_listening():
            raise ProviderUnavailableError("Bloomberg Desktop API is not listening on 127.0.0.1:8194")

        # 1. In-process xbbg
        try:
            from xbbg import blp

            raw = blp.bdp(tickers=clean_tickers, flds=clean_fields)
            if raw is not None:
                df = raw.to_pandas() if hasattr(raw, "to_pandas") else pd.DataFrame(raw)
                norm = _normalize_bdp_frame(df, clean_tickers, clean_fields)
                if not norm.empty:
                    return norm
        except Exception as exc:
            logger.warning("xbbg in-process bdp failed (%s); falling back to subprocess", exc)

        # 2. Subprocess xbbg in antig runtime
        antig_py = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
        if os.path.isfile(antig_py):
            script = (
                "import json\nfrom xbbg import blp\n"
                f"raw = blp.bdp(tickers={clean_tickers!r}, flds={clean_fields!r})\n"
                "df = raw.to_pandas() if hasattr(raw, 'to_pandas') else raw\n"
                "if df is not None and not df.empty:\n"
                "    print(json.dumps(df.to_dict('records'), default=str))\n"
            )
            bridge_env = os.environ.copy()
            bridge_env.pop("PYTHONPATH", None)
            bridge_env.pop("PYTHONHOME", None)
            try:
                proc = subprocess.run(
                    [antig_py, "-c", script],
                    capture_output=True,
                    text=True,
                    timeout=25,
                    env=bridge_env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    norm = _normalize_bdp_frame(
                        pd.DataFrame(json.loads(proc.stdout.strip())),
                        clean_tickers,
                        clean_fields,
                    )
                    if not norm.empty:
                        return norm
            except Exception as exc:
                logger.warning("xbbg subprocess bdp failed (%s)", exc)

        # 3. Legacy pdblp subprocess
        runtime = os.environ.get("PIKACHU_BLOOMBERG_PYTHON")
        if not runtime:
            candidate = Path.home() / "anaconda3_old" / "python.exe"
            runtime = str(candidate) if candidate.is_file() else ""
        if not runtime:
            raise ProviderUnavailableError(
                "No Bloomberg-capable Python runtime is configured for BDP."
            )
        payload = {"tickers": clean_tickers, "fields": clean_fields}
        script = (
            "import json, sys, pdblp\n"
            "p = json.load(sys.stdin)\n"
            "c = pdblp.BCon(host='127.0.0.1', port=8194, timeout=10000)\n"
            "try:\n"
            "    c.start()\n"
            "    f = c.ref(p['tickers'], p['fields'])\n"
            "    json.dump(f.to_dict('records') if f is not None and not f.empty else [], sys.stdout, default=str)\n"
            "finally:\n"
            "    c.stop()\n"
        )
        bridge_env = os.environ.copy()
        for var in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            bridge_env.pop(var, None)
        try:
            done = subprocess.run(
                [runtime, "-c", script],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
                env=bridge_env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderUnavailableError(f"Bloomberg BDP runtime failed: {exc}") from exc
        if done.returncode != 0:
            raise ProviderUnavailableError(
                f"Bloomberg BDP request failed: {done.stderr.strip() or done.stdout.strip()}"
            )
        try:
            rows = json.loads(done.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise ProviderResponseError("Bloomberg BDP runtime returned malformed JSON") from exc
        return _normalize_bdp_frame(pd.DataFrame(rows), clean_tickers, clean_fields)

    def bulkref_batch(self, tickers: Sequence[str], field: str) -> pd.DataFrame:
        """Fetch one Bloomberg bulk reference field for multiple tickers via xbbg or per-ticker fallback."""
        clean_tickers = list(dict.fromkeys(str(t).strip() for t in tickers if str(t).strip()))
        clean_field = str(field).strip()
        if not clean_tickers or not clean_field:
            return pd.DataFrame()
        if not _is_bloomberg_listening():
            raise ProviderUnavailableError("Bloomberg Desktop API is not listening on 127.0.0.1:8194")

        # 1. Batch in-process xbbg
        try:
            from xbbg import blp

            raw = blp.bds(tickers=clean_tickers, flds=clean_field)
            if raw is not None:
                df_xbbg = raw.to_pandas() if hasattr(raw, "to_pandas") else pd.DataFrame(raw)
                norm = _normalize_bulk_frame(df_xbbg, clean_tickers)
                if not norm.empty:
                    return norm
        except Exception as exc:
            logger.warning("xbbg batch bds(%s) failed (%s); falling back", clean_field, exc)

        # 2. Subprocess xbbg in antig runtime
        antig_py = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
        if os.path.isfile(antig_py):
            script = (
                "import json\nfrom xbbg import blp\n"
                f"raw = blp.bds(tickers={clean_tickers!r}, flds={clean_field!r})\n"
                "df = raw.to_pandas() if hasattr(raw, 'to_pandas') else raw\n"
                "if df is not None and not df.empty:\n"
                "    print(json.dumps(df.to_dict('records'), default=str))\n"
            )
            bridge_env = os.environ.copy()
            bridge_env.pop("PYTHONPATH", None)
            bridge_env.pop("PYTHONHOME", None)
            try:
                proc = subprocess.run(
                    [antig_py, "-c", script],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    env=bridge_env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    norm = _normalize_bulk_frame(
                        pd.DataFrame(json.loads(proc.stdout.strip())),
                        clean_tickers,
                    )
                    if not norm.empty:
                        return norm
            except Exception as exc:
                logger.warning("xbbg subprocess bds(%s) failed (%s)", clean_field, exc)

        # 3. Per-ticker fallback via bulkref()
        frames: list[pd.DataFrame] = []
        for tkr in clean_tickers:
            try:
                sub = self.bulkref(tkr, clean_field)
                norm_sub = _normalize_bulk_frame(sub, [tkr])
                if not norm_sub.empty:
                    frames.append(norm_sub)
            except Exception as exc:
                logger.debug("Per-ticker bulkref(%s, %s) failed: %s", tkr, clean_field, exc)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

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

    def __init__(
        self,
        client: BloombergHistoryClient | None = None,
        quota_governor: BloombergQuotaGovernor | None = None,
    ) -> None:
        self._client = client if client is not None else _LazyLegacyBloombergClient()
        self._quota = (
            quota_governor
            if quota_governor is not None
            else (get_bloomberg_quota_governor() if client is None else None)
        )

    def fetch_history(self, request: HistoryRequest) -> ProviderBatch:
        if not isinstance(request, HistoryRequest):
            raise TypeError("request must be a HistoryRequest")
        valid_symbols = [s for s in request.symbols if not _is_non_bloomberg_cftc_symbol(s)]
        if not valid_symbols:
            raise ProviderUnavailableError("CFTC-only symbols routed to public_market provider")

        # Estimate data points before hitting Bloomberg (symbols * fields * approx business days)
        if self._quota is not None:
            try:
                span_days = max(1, (request.end - request.start).days + 1)
                est_bdays = max(1, int(span_days * 5 / 7) + 1)
            except Exception:
                est_bdays = 5
            est_points = max(1, len(valid_symbols) * max(1, len(request.fields)) * est_bdays)
            allowed, reason = self._quota.check_budget(
                valid_symbols, estimated_points=est_points, call_type="BDH"
            )
            if not allowed:
                raise ProviderUnavailableError(reason)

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
            if self._quota is not None:
                self._quota.record_usage(valid_symbols, len(valid_symbols), call_type="BDH")
            raise ProviderResponseError("bloomberg returned an empty or malformed response")

        if self._quota is not None:
            actual_pts = max(len(valid_symbols), len(response) * max(1, len(request.fields)))
            self._quota.record_usage(valid_symbols, actual_pts, call_type="BDH")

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
        if self._quota is not None:
            allowed, reason = self._quota.check_budget([ticker.strip()], estimated_points=25, call_type="BDS")
            if not allowed:
                raise ProviderUnavailableError(reason)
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
        if self._quota is not None:
            self._quota.record_usage([ticker.strip()], max(1, len(rates)), call_type="BDS")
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
        if self._quota is not None:
            allowed, _reason = self._quota.check_budget(clean, estimated_points=len(clean) * 20, call_type="BDS")
            if not allowed:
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
            chunk_pts = 0
            for tkr, grp in df.groupby("ticker"):
                rates = parse_curve_snapshot_response(grp)
                if rates:
                    results[str(tkr).strip()] = rates
                    chunk_pts += len(rates)
            if self._quota is not None:
                self._quota.record_usage(chunk, max(len(chunk), chunk_pts), call_type="BDS")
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
        if self._quota is not None:
            allowed, reason = self._quota.check_budget(tickers, estimated_points=len(tickers), call_type="BDP")
            if not allowed:
                raise ProviderUnavailableError(reason)
        try:
            from xbbg import blp
            raw = blp.bdp(tickers=tickers, flds=[field])
            df = raw.to_pandas() if hasattr(raw, "to_pandas") else pd.DataFrame(raw)
            if not df.empty:
                if self._quota is not None:
                    self._quota.record_usage(tickers, max(len(tickers), len(df)), call_type="BDP")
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

    def fetch_reference(
        self,
        symbols: Sequence[str],
        fields: Sequence[str],
        *,
        use_cache: bool = True,
        cache_ttl: int = 3600,
        allow_ingest: bool = True,
        force_refresh: bool = False,
    ) -> tuple[pd.DataFrame, str]:
        """Fetch governed Bloomberg BDP reference snapshot with SQL cache + quota enforcement.

        Returns ``(frame, source)`` where ``frame`` is indexed by symbol with requested field columns,
        and ``source`` is ``"canonical_cache"``, ``"canonical_cache_stale"``, or ``"bloomberg"``.
        """
        clean_syms = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        clean_fields = list(dict.fromkeys(str(f).strip() for f in fields if str(f).strip()))
        if not clean_syms or not clean_fields:
            return pd.DataFrame(), "canonical_cache"

        cache_key = make_bbg_cache_key("DAO_BDP", sorted(clean_syms), clean_fields)
        if self._quota is not None and use_cache and not force_refresh:
            cached, is_fresh = self._quota.cache_get(
                cache_key, max_age_seconds=cache_ttl, allow_stale=not allow_ingest
            )
            if isinstance(cached, pd.DataFrame) and not cached.empty:
                return _normalize_bdp_frame(cached, clean_syms, clean_fields), (
                    "canonical_cache" if is_fresh else "canonical_cache_stale"
                )

        if not allow_ingest:
            return pd.DataFrame(), "canonical_cache"

        if self._quota is not None:
            est_pts = max(1, len(clean_syms) * len(clean_fields))
            allowed, reason = self._quota.check_budget(
                clean_syms, estimated_points=est_pts, call_type="BDP"
            )
            if not allowed:
                if use_cache:
                    stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                    if isinstance(stale, pd.DataFrame) and not stale.empty:
                        return _normalize_bdp_frame(stale, clean_syms, clean_fields), "canonical_cache_stale"
                raise ProviderUnavailableError(reason)

        bdp_fn = getattr(self._client, "bdp", None)
        if not callable(bdp_fn):
            raise ProviderUnavailableError("Bloomberg client does not support governed BDP reference snapshots")

        try:
            raw = bdp_fn(clean_syms, clean_fields)
            frame = _normalize_bdp_frame(raw, clean_syms, clean_fields)
        except ProviderError:
            if self._quota is not None and use_cache and not force_refresh:
                stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    return _normalize_bdp_frame(stale, clean_syms, clean_fields), "canonical_cache_stale"
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            if self._quota is not None and use_cache and not force_refresh:
                stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    return _normalize_bdp_frame(stale, clean_syms, clean_fields), "canonical_cache_stale"
            raise ProviderUnavailableError(f"bloomberg reference service is unavailable: {exc}") from exc
        except Exception as exc:
            raise ProviderResponseError(f"bloomberg reference request failed: {exc}") from exc

        if frame.empty:
            if self._quota is not None:
                self._quota.record_usage(clean_syms, len(clean_syms), call_type="BDP")
            raise ProviderResponseError("bloomberg returned an empty reference snapshot")

        if self._quota is not None:
            pts = max(len(clean_syms), len(frame) * max(1, len(frame.columns)))
            self._quota.record_usage(clean_syms, pts, call_type="BDP")
            if use_cache:
                self._quota.cache_set(cache_key, "BDP", clean_syms, frame, ttl_seconds=cache_ttl)
        return frame, "bloomberg"

    def fetch_bulk_reference(
        self,
        symbols: Sequence[str],
        field: str,
        *,
        use_cache: bool = True,
        cache_ttl: int = 86400,
        allow_ingest: bool = True,
        force_refresh: bool = False,
    ) -> tuple[pd.DataFrame, str]:
        """Fetch governed Bloomberg BDS bulk reference table (e.g. ``DVD_HIST_ALL``) with SQL cache + quota."""
        clean_syms = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        clean_field = str(field).strip()
        if not clean_syms or not clean_field:
            return pd.DataFrame(), "canonical_cache"

        cache_key = make_bbg_cache_key("DAO_BDS", sorted(clean_syms), clean_field)
        if self._quota is not None and use_cache and not force_refresh:
            cached, is_fresh = self._quota.cache_get(
                cache_key, max_age_seconds=cache_ttl, allow_stale=not allow_ingest
            )
            if isinstance(cached, pd.DataFrame) and not cached.empty:
                return _normalize_bulk_frame(cached, clean_syms), (
                    "canonical_cache" if is_fresh else "canonical_cache_stale"
                )

        if not allow_ingest:
            return pd.DataFrame(), "canonical_cache"

        if self._quota is not None:
            est_pts = max(1, len(clean_syms) * 20)
            allowed, reason = self._quota.check_budget(
                clean_syms, estimated_points=est_pts, call_type="BDS"
            )
            if not allowed:
                if use_cache:
                    stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                    if isinstance(stale, pd.DataFrame) and not stale.empty:
                        return _normalize_bulk_frame(stale, clean_syms), "canonical_cache_stale"
                raise ProviderUnavailableError(reason)

        batch_fn = getattr(self._client, "bulkref_batch", None)
        single_fn = getattr(self._client, "bulkref", None)
        if not callable(batch_fn) and not callable(single_fn):
            raise ProviderUnavailableError("Bloomberg client does not support governed BDS bulk reference queries")

        try:
            if callable(batch_fn):
                raw = batch_fn(clean_syms, clean_field)
                frame = _normalize_bulk_frame(raw, clean_syms)
            else:
                parts: list[pd.DataFrame] = []
                for sym in clean_syms:
                    sub = single_fn(sym, clean_field)
                    norm_sub = _normalize_bulk_frame(sub, [sym])
                    if not norm_sub.empty:
                        parts.append(norm_sub)
                frame = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        except ProviderError:
            if self._quota is not None and use_cache and not force_refresh:
                stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    return _normalize_bulk_frame(stale, clean_syms), "canonical_cache_stale"
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            if self._quota is not None and use_cache and not force_refresh:
                stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    return _normalize_bulk_frame(stale, clean_syms), "canonical_cache_stale"
            raise ProviderUnavailableError(f"bloomberg bulk reference service is unavailable: {exc}") from exc
        except Exception as exc:
            raise ProviderResponseError(f"bloomberg bulk reference request failed: {exc}") from exc

        if frame.empty:
            if self._quota is not None:
                self._quota.record_usage(clean_syms, len(clean_syms), call_type="BDS")
            raise ProviderResponseError(f"bloomberg returned no bulk reference rows for {clean_field}")

        if self._quota is not None:
            self._quota.record_usage(clean_syms, max(len(clean_syms), len(frame)), call_type="BDS")
            if use_cache:
                self._quota.cache_set(cache_key, "BDS", clean_syms, frame, ttl_seconds=cache_ttl)
        return frame, "bloomberg"

    def fetch_field_history(
        self,
        symbols: Sequence[str],
        field: str,
        *,
        start: date | str,
        end: date | str,
        use_cache: bool = True,
        cache_ttl: int = 43200,
        allow_ingest: bool = True,
        force_refresh: bool = False,
    ) -> tuple[pd.DataFrame, str]:
        """Fetch governed historical series for one non-price Bloomberg field (e.g. ``EQY_SH_OUT``).

        Returns ``(wide_df, source)`` where ``wide_df`` has a tz-naive normalized DatetimeIndex
        and one numeric column per symbol, persisted in ``dao_bloomberg_cache`` without polluting
        ``daily_prices.close_price``.
        """
        clean_syms = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        clean_field = str(field).strip()
        if not clean_syms or not clean_field:
            return pd.DataFrame(), "canonical_cache"

        start_dt = date.fromisoformat(str(start)[:10]) if isinstance(start, str) else (
            start.date() if isinstance(start, datetime) else start
        )
        end_dt = date.fromisoformat(str(end)[:10]) if isinstance(end, str) else (
            end.date() if isinstance(end, datetime) else end
        )
        cache_key = make_bbg_cache_key(
            "DAO_BDH_FIELD", sorted(clean_syms), clean_field, start_dt.isoformat(), end_dt.isoformat()
        )
        if self._quota is not None and use_cache and not force_refresh:
            cached, is_fresh = self._quota.cache_get(
                cache_key, max_age_seconds=cache_ttl, allow_stale=not allow_ingest
            )
            if isinstance(cached, pd.DataFrame) and not cached.empty:
                return _normalize_field_history_frame(cached, clean_syms, clean_field), (
                    "canonical_cache" if is_fresh else "canonical_cache_stale"
                )

        if not allow_ingest:
            return pd.DataFrame(), "canonical_cache"

        if self._quota is not None:
            span_days = max(1, (end_dt - start_dt).days + 1)
            est_bdays = max(1, int(span_days * 5 / 7) + 1)
            est_pts = max(1, len(clean_syms) * est_bdays)
            allowed, reason = self._quota.check_budget(
                clean_syms, estimated_points=est_pts, call_type="BDH"
            )
            if not allowed:
                if use_cache:
                    stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                    if isinstance(stale, pd.DataFrame) and not stale.empty:
                        return _normalize_field_history_frame(stale, clean_syms, clean_field), "canonical_cache_stale"
                raise ProviderUnavailableError(reason)

        try:
            raw = self._client.bdh(
                clean_syms,
                [clean_field],
                start_dt.strftime("%Y%m%d"),
                end_dt.strftime("%Y%m%d"),
                ovrds=[],
                elms=[],
                longdata=False,
            )
            wide = _normalize_field_history_frame(raw, clean_syms, clean_field)
        except ProviderError:
            if self._quota is not None and use_cache and not force_refresh:
                stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    return _normalize_field_history_frame(stale, clean_syms, clean_field), "canonical_cache_stale"
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            if self._quota is not None and use_cache and not force_refresh:
                stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    return _normalize_field_history_frame(stale, clean_syms, clean_field), "canonical_cache_stale"
            raise ProviderUnavailableError(f"bloomberg field history service is unavailable: {exc}") from exc
        except Exception as exc:
            raise ProviderResponseError(f"bloomberg field history request failed: {exc}") from exc

        if wide.empty:
            if self._quota is not None:
                self._quota.record_usage(clean_syms, len(clean_syms), call_type="BDH")
            raise ProviderResponseError(f"bloomberg returned no history for field {clean_field}")

        if self._quota is not None:
            pts = max(len(clean_syms), wide.shape[0] * max(1, wide.shape[1]))
            self._quota.record_usage(clean_syms, pts, call_type="BDH")
            if use_cache:
                self._quota.cache_set(cache_key, "BDH", clean_syms, wide, ttl_seconds=cache_ttl)
        return wide, "bloomberg"

    def fetch_multi_field_history(
        self,
        symbols: Sequence[str],
        fields: Sequence[str],
        *,
        start: date | str,
        end: date | str,
        use_cache: bool = True,
        cache_ttl: int = 43200,
        allow_ingest: bool = True,
        force_refresh: bool = False,
    ) -> tuple[pd.DataFrame, str]:
        """Fetch governed multi-field Bloomberg BDH series in canonical long format (ticker, date, field, value)."""
        clean_syms = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
        clean_fields = list(dict.fromkeys(str(f).strip() for f in fields if str(f).strip()))
        if not clean_syms or not clean_fields:
            return pd.DataFrame(), "canonical_cache"

        start_dt = date.fromisoformat(str(start)[:10]) if isinstance(start, str) else (
            start.date() if isinstance(start, datetime) else start
        )
        end_dt = date.fromisoformat(str(end)[:10]) if isinstance(end, str) else (
            end.date() if isinstance(end, datetime) else end
        )
        cache_key = make_bbg_cache_key(
            "DAO_BDH_LONG", sorted(clean_syms), sorted(clean_fields), start_dt.isoformat(), end_dt.isoformat()
        )
        if self._quota is not None and use_cache and not force_refresh:
            cached, is_fresh = self._quota.cache_get(
                cache_key, max_age_seconds=cache_ttl, allow_stale=not allow_ingest
            )
            if isinstance(cached, pd.DataFrame) and not cached.empty:
                return _normalize_long_bdh_frame(cached, clean_syms), (
                    "canonical_cache" if is_fresh else "canonical_cache_stale"
                )

        if not allow_ingest:
            return pd.DataFrame(), "canonical_cache"

        if self._quota is not None:
            span_days = max(1, (end_dt - start_dt).days + 1)
            est_bdays = max(1, int(span_days * 5 / 7) + 1)
            est_pts = max(1, len(clean_syms) * len(clean_fields) * est_bdays)
            allowed, reason = self._quota.check_budget(
                clean_syms, estimated_points=est_pts, call_type="BDH"
            )
            if not allowed:
                if use_cache:
                    stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                    if isinstance(stale, pd.DataFrame) and not stale.empty:
                        return _normalize_long_bdh_frame(stale, clean_syms), "canonical_cache_stale"
                raise ProviderUnavailableError(reason)

        long_fn = getattr(self._client, "bdh_long", None)
        if not callable(long_fn):
            raise ProviderUnavailableError("Bloomberg client does not support governed multi-field BDH")

        try:
            raw = long_fn(clean_syms, clean_fields, start_dt.isoformat(), end_dt.isoformat())
            frame = _normalize_long_bdh_frame(raw, clean_syms)
        except ProviderError:
            if self._quota is not None and use_cache and not force_refresh:
                stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    return _normalize_long_bdh_frame(stale, clean_syms), "canonical_cache_stale"
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            if self._quota is not None and use_cache and not force_refresh:
                stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                if isinstance(stale, pd.DataFrame) and not stale.empty:
                    return _normalize_long_bdh_frame(stale, clean_syms), "canonical_cache_stale"
            raise ProviderUnavailableError(f"bloomberg multi-field history service is unavailable: {exc}") from exc
        except Exception as exc:
            raise ProviderResponseError(f"bloomberg multi-field history request failed: {exc}") from exc

        if frame.empty:
            if self._quota is not None:
                self._quota.record_usage(clean_syms, len(clean_syms), call_type="BDH")
            return pd.DataFrame(), "bloomberg"

        if self._quota is not None:
            self._quota.record_usage(clean_syms, max(len(clean_syms), len(frame)), call_type="BDH")
            if use_cache:
                self._quota.cache_set(cache_key, "BDH", clean_syms, frame, ttl_seconds=cache_ttl)
        return frame, "bloomberg"

    def fetch_intraday_bars(
        self,
        symbol: str,
        start: datetime | str,
        end: datetime | str,
        *,
        bar_size: int = 15,
        tz_name: str = "Asia/Singapore",
        use_cache: bool = True,
        cache_ttl: int = 300,
        allow_ingest: bool = True,
    ) -> tuple[pd.DataFrame, str]:
        """Fetch governed intraday OHLCV bars (localized to ``tz_name``) with quota & SQL caching."""
        clean_sym = str(symbol).strip()
        if not clean_sym:
            return pd.DataFrame(), "canonical_cache"

        try:
            import pytz as _tz

            local_tz = _tz.timezone(tz_name)
            utc_tz = _tz.timezone("UTC")

            def _to_utc_iso(val: datetime | str) -> str:
                if hasattr(val, "strftime"):
                    ts = pd.to_datetime(val)
                    if ts.tzinfo is None:
                        ts = local_tz.localize(ts.to_pydatetime())
                    return ts.astimezone(utc_tz).strftime("%Y-%m-%dT%H:%M:%S")
                return str(val)

            start_utc = _to_utc_iso(start)
            end_utc = _to_utc_iso(end)
        except Exception:
            start_utc = start.strftime("%Y-%m-%dT%H:%M:%S") if hasattr(start, "strftime") else str(start)
            end_utc = end.strftime("%Y-%m-%dT%H:%M:%S") if hasattr(end, "strftime") else str(end)

        cache_key = make_bbg_cache_key("DAO_BDBARS", clean_sym, start_utc, end_utc, int(bar_size), tz_name)
        if self._quota is not None and use_cache:
            cached, is_fresh = self._quota.cache_get(
                cache_key, max_age_seconds=cache_ttl, allow_stale=not allow_ingest
            )
            if isinstance(cached, pd.DataFrame) and not cached.empty:
                return cached, ("canonical_cache" if is_fresh else "canonical_cache_stale")

        if not allow_ingest:
            return pd.DataFrame(), "canonical_cache"

        if self._quota is not None:
            allowed, reason = self._quota.check_budget([clean_sym], estimated_points=50, call_type="BDBARS")
            if not allowed:
                if use_cache:
                    stale, _ = self._quota.cache_get(cache_key, allow_stale=True)
                    if isinstance(stale, pd.DataFrame) and not stale.empty:
                        return stale, "canonical_cache_stale"
                raise ProviderUnavailableError(reason)

        bars_fn = getattr(self._client, "intraday_bars", None)
        if not callable(bars_fn):
            raise ProviderUnavailableError("Bloomberg client does not support governed intraday bars")

        try:
            quotes = bars_fn(clean_sym, start_utc, end_utc, bar_size=int(bar_size))
        except ProviderError:
            raise
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise ProviderUnavailableError(f"bloomberg intraday bar service is unavailable: {exc}") from exc
        except Exception as exc:
            raise ProviderResponseError(f"bloomberg intraday bar request failed: {exc}") from exc

        if not isinstance(quotes, pd.DataFrame) or quotes.empty:
            return pd.DataFrame(), "bloomberg"

        out = quotes.copy()
        if getattr(out.index, "tz", None) is None:
            out.index = pd.to_datetime(out.index).tz_localize("UTC").tz_convert(tz_name)
        else:
            out.index = out.index.tz_convert(tz_name)

        if self._quota is not None:
            self._quota.record_usage([clean_sym], max(1, len(out)), call_type="BDBARS")
            if use_cache:
                self._quota.cache_set(cache_key, "BDBARS", [clean_sym], out, ttl_seconds=cache_ttl)
        return out, "bloomberg"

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


def _normalize_bdp_frame(
    raw: object,
    symbols: Sequence[str],
    fields: Sequence[str],
) -> pd.DataFrame:
    """Normalize xbbg/pdblp/cached BDP frames into a wide DataFrame indexed by symbol."""
    if not isinstance(raw, pd.DataFrame) or raw.empty:
        return pd.DataFrame()
    df = raw.copy()
    lower_cols = {str(c).strip().lower(): c for c in df.columns}
    if {"ticker", "field", "value"}.issubset(lower_cols):
        t_col = lower_cols["ticker"]
        f_col = lower_cols["field"]
        v_col = lower_cols["value"]
        df[t_col] = df[t_col].astype(str).str.strip()
        df[f_col] = df[f_col].astype(str).str.strip()
        wide = df.pivot_table(index=t_col, columns=f_col, values=v_col, aggfunc="last")
        wide.index.name = "symbol"
        wide.columns.name = None
    else:
        wide = df.copy()
        if "ticker" in lower_cols:
            wide = wide.set_index(lower_cols["ticker"])
        elif "symbol" in lower_cols:
            wide = wide.set_index(lower_cols["symbol"])
        wide.index = pd.Index([str(idx).strip() for idx in wide.index], name="symbol")

    # Map case-insensitive column names back to caller-requested field names
    req_field_by_upper = {str(f).strip().upper(): str(f).strip() for f in fields}
    rename_map = {}
    for col in wide.columns:
        u = str(col).strip().upper()
        if u in req_field_by_upper:
            rename_map[col] = req_field_by_upper[u]
    if rename_map:
        wide = wide.rename(columns=rename_map)

    # Map case-insensitive index back to caller-requested symbol casing
    req_sym_by_upper = {str(s).strip().upper(): str(s).strip() for s in symbols}
    wide.index = pd.Index(
        [req_sym_by_upper.get(str(idx).strip().upper(), str(idx).strip()) for idx in wide.index],
        name="symbol",
    )
    return wide


def _normalize_bulk_frame(
    raw: object,
    symbols: Sequence[str],
) -> pd.DataFrame:
    """Normalize xbbg/pdblp/cached BDS bulk reference frames, ensuring a ``ticker`` column."""
    if not isinstance(raw, pd.DataFrame) or raw.empty:
        return pd.DataFrame()
    df = raw.copy()
    lower_cols = {str(c).strip().lower(): c for c in df.columns}
    if "ticker" in lower_cols:
        t_col = lower_cols["ticker"]
        if t_col != "ticker":
            df = df.rename(columns={t_col: "ticker"})
    elif "symbol" in lower_cols:
        df = df.rename(columns={lower_cols["symbol"]: "ticker"})
    elif df.index.name and str(df.index.name).strip().lower() in {"ticker", "symbol"}:
        df = df.reset_index().rename(columns={df.index.name: "ticker"})
    elif len(symbols) == 1:
        df.insert(0, "ticker", str(symbols[0]).strip())
    if "ticker" in df.columns:
        req_sym_by_upper = {str(s).strip().upper(): str(s).strip() for s in symbols}
        df["ticker"] = df["ticker"].astype(str).str.strip().map(
            lambda x: req_sym_by_upper.get(x.upper(), x)
        )
    return df.reset_index(drop=True)


def _normalize_field_history_frame(
    raw: object,
    symbols: Sequence[str],
    field: str,
) -> pd.DataFrame:
    """Normalize canonical long or wide BDH output for one custom field into wide DatetimeIndex x symbol."""
    if not isinstance(raw, pd.DataFrame) or raw.empty:
        return pd.DataFrame()
    df = raw.copy()
    clean_field = str(field).strip()
    lower_cols = {str(c).strip().lower(): c for c in df.columns}

    if {"symbol", "trade_date"}.issubset(lower_cols):
        sym_col = lower_cols["symbol"]
        dt_col = lower_cols["trade_date"]
        val_col = (
            lower_cols.get(clean_field.lower())
            or lower_cols.get("value")
            or lower_cols.get("close_price")
        )
        if val_col is None:
            return pd.DataFrame()
        df[dt_col] = pd.to_datetime(df[dt_col], errors="coerce").dt.tz_localize(None).dt.normalize()
        df[val_col] = pd.to_numeric(df[val_col], errors="coerce")
        df = df.dropna(subset=[dt_col])
        wide = df.pivot_table(index=dt_col, columns=sym_col, values=val_col, aggfunc="last")
    elif {"ticker", "date", "value"}.issubset(lower_cols):
        sym_col = lower_cols["ticker"]
        dt_col = lower_cols["date"]
        val_col = lower_cols["value"]
        df[dt_col] = pd.to_datetime(df[dt_col], errors="coerce").dt.tz_localize(None).dt.normalize()
        df[val_col] = pd.to_numeric(df[val_col], errors="coerce")
        df = df.dropna(subset=[dt_col])
        wide = df.pivot_table(index=dt_col, columns=sym_col, values=val_col, aggfunc="last")
    else:
        wide = df.copy()
        if isinstance(wide.columns, pd.MultiIndex):
            wide = wide.droplevel(1, axis=1)
        wide.index = pd.to_datetime(wide.index, errors="coerce")
        if getattr(wide.index, "tz", None) is not None:
            wide.index = wide.index.tz_localize(None)
        wide.index = wide.index.normalize()
        wide = wide.loc[wide.index.notna()]
        for col in wide.columns:
            wide[col] = pd.to_numeric(wide[col], errors="coerce")

    req_sym_by_upper = {str(s).strip().upper(): str(s).strip() for s in symbols}
    wide = wide.rename(
        columns={c: req_sym_by_upper.get(str(c).strip().upper(), str(c).strip()) for c in wide.columns}
    )
    wide.index.name = "trade_date"
    wide.columns.name = None
    return wide.sort_index()


def _normalize_long_bdh_frame(
    raw: object,
    symbols: Sequence[str],
) -> pd.DataFrame:
    """Normalize xbbg/pdblp/cached multi-field BDH output into (ticker, date, field, value)."""
    if not isinstance(raw, pd.DataFrame) or raw.empty:
        return pd.DataFrame()
    df = raw.copy()
    lower_cols = {str(c).strip().lower(): c for c in df.columns}
    if {"ticker", "date", "field", "value"}.issubset(lower_cols):
        out = pd.DataFrame({
            "ticker": df[lower_cols["ticker"]].astype(str).str.strip(),
            "date": pd.to_datetime(df[lower_cols["date"]], errors="coerce").dt.date,
            "field": df[lower_cols["field"]].astype(str).str.strip(),
            "value": df[lower_cols["value"]],
        })
    elif {"symbol", "trade_date", "field", "value"}.issubset(lower_cols):
        out = pd.DataFrame({
            "ticker": df[lower_cols["symbol"]].astype(str).str.strip(),
            "date": pd.to_datetime(df[lower_cols["trade_date"]], errors="coerce").dt.date,
            "field": df[lower_cols["field"]].astype(str).str.strip(),
            "value": df[lower_cols["value"]],
        })
    else:
        return pd.DataFrame()
    req_sym_by_upper = {str(s).strip().upper(): str(s).strip() for s in symbols}
    out["ticker"] = out["ticker"].map(lambda x: req_sym_by_upper.get(x.upper(), x))
    return out.dropna(subset=["ticker", "date", "field"]).reset_index(drop=True)


def _is_bloomberg_listening(host: str = '127.0.0.1', port: int = 8194, timeout: float = 0.1) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ConnectionRefusedError, TimeoutError):
        return False




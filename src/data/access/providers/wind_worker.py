"""Bounded subprocess client for the isolated WindPy worker."""

from __future__ import annotations

from datetime import date
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys

import pandas as pd

from .base import ProviderResponseError, ProviderTimeoutError, ProviderUnavailableError


logger = logging.getLogger("wind_provider_worker")
_EDB_CODE_RE = re.compile(r"^[MSG]\d{6,}$", re.IGNORECASE)


class WindWorkerClient:
    """Invoke WindPy out of process so its native runtime stays isolated."""

    def __init__(
        self,
        *,
        worker_path: str | Path | None = None,
        python_executable: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._worker_path = Path(worker_path) if worker_path else Path(__file__).resolve().parents[2] / "windpy_worker.py"
        self._python_executable = python_executable or sys.executable
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self._timeout = float(timeout)

    def call(
        self,
        action: str,
        ticker: str,
        start: date,
        end: date,
        fields: str = "close",
    ) -> dict[str, object]:
        command = [
            self._python_executable,
            "-u",
            str(self._worker_path),
            action,
            ticker,
            start.strftime("%Y-%m-%d") if hasattr(start, "strftime") else str(start),
            end.strftime("%Y-%m-%d") if hasattr(end, "strftime") else str(end),
            fields,
        ]
        process: subprocess.Popen[bytes] | None = None
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            stdout, stderr = process.communicate(timeout=self._timeout)
        except subprocess.TimeoutExpired as exc:
            if process is not None:
                process.kill()
                process.communicate()
            raise ProviderTimeoutError(f"wind worker timed out after {self._timeout:g}s") from exc
        except OSError as exc:
            raise ProviderUnavailableError(f"wind worker could not start: {exc}") from exc

        if process.returncode != 0 and not stdout:
            detail = stderr.decode("utf-8", errors="replace")[:500]
            raise ProviderUnavailableError(
                f"wind worker exited with code {process.returncode}: {detail}"
            )
        try:
            payload = json.loads(stdout)
        except (TypeError, ValueError) as exc:
            raise ProviderResponseError("wind worker returned malformed JSON") from exc
        if not isinstance(payload, dict):
            raise ProviderResponseError("wind worker returned a non-object response")
        return payload

    def health(self) -> dict[str, object]:
        """Probe live Wind Terminal connection inside the isolated worker subprocess."""
        try:
            today = date.today()
            payload = self.call("health", "health", today, today, "")
            ok = payload.get("available") is True and payload.get("ErrorCode") == 0
            return {
                "available": ok,
                "reason": "connected" if ok else str(payload.get("error") or f"ErrorCode={payload.get('ErrorCode')}"),
            }
        except Exception as exc:
            return {"available": False, "reason": str(exc)}

    def _fetch_direct_windpy(
        self,
        symbols: tuple[str, ...],
        fields: tuple[str, ...],
        start: date,
        end: date,
    ) -> pd.DataFrame | None:
        try:
            if hasattr(os, "add_dll_directory"):
                for p in (r"C:\Wind\Wind.NET.Client\WindNET\x64", r"C:\Wind\Wind.NET.Client\WindNET\bin"):
                    if os.path.exists(p):
                        try:
                            os.add_dll_directory(p)
                        except Exception:
                            pass
            from WindPy import w
            if not w.isconnected():
                w.start(waitTime=5)
            if not w.isconnected():
                return None
            
            field_map = {
                "open_price": "open",
                "high_price": "high",
                "low_price": "low",
                "close_price": "close",
                "volume": "volume",
            }
            wind_fields = [field_map.get(f, f) for f in fields]
            field_text = ",".join(wind_fields)
            reverse_map = {
                "OPEN": "open_price",
                "HIGH": "high_price",
                "LOW": "low_price",
                "CLOSE": "close_price",
                "VOLUME": "volume",
            }
            start_s = start.strftime("%Y-%m-%d") if hasattr(start, "strftime") else str(start)
            end_s = end.strftime("%Y-%m-%d") if hasattr(end, "strftime") else str(end)
            
            canon_row_field = "OHLC" if len(fields) > 1 else (fields[0] if fields else "close_price")
            rows = []
            for symbol in symbols:
                is_edb = bool(_EDB_CODE_RE.fullmatch(str(symbol).strip()))
                res = w.edb(symbol, start_s, end_s) if is_edb else w.wsd(symbol, field_text, start_s, end_s, "")
                ec = getattr(res, "ErrorCode", -1)
                if res is None or type(ec) is not int or ec != 0:
                    continue
                times = [str(t)[:10] for t in (res.Times or [])]
                data = list(res.Data or [])
                fields_list = ["CLOSE"] if is_edb else list(res.Fields or [])
                for j, date_str in enumerate(times):
                    obs = {"symbol": symbol, "trade_date": date_str, "field": canon_row_field}
                    for i, wfield in enumerate(fields_list):
                        canon = reverse_map.get(str(wfield).upper(), str(wfield).lower())
                        val = data[i][j] if i < len(data) and j < len(data[i]) else None
                        obs[canon] = val if val is not None and pd.notna(val) else pd.NA
                    for f in fields:
                        if f not in obs:
                            obs[f] = pd.NA
                    rows.append(obs)
            if not rows:
                return None
            df = pd.DataFrame(rows)
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            return df
        except Exception:
            return None

    def fetch_history(
        self,
        symbols: tuple[str, ...],
        fields: tuple[str, ...],
        start: date,
        end: date,
    ) -> pd.DataFrame:
        df_direct = self._fetch_direct_windpy(symbols, fields, start, end)
        if df_direct is not None and not df_direct.empty:
            return df_direct

        # Map canonical fields to Wind fields
        field_map = {
            "open_price": "open",
            "high_price": "high",
            "low_price": "low",
            "close_price": "close",
            "volume": "volume",
        }
        wind_fields = [field_map.get(f, f) for f in fields]
        field_text = ",".join(wind_fields)

        # Reverse map to convert Wind returned uppercase columns to canonical fields
        reverse_map = {
            "OPEN": "open_price",
            "HIGH": "high_price",
            "LOW": "low_price",
            "CLOSE": "close_price",
            "VOLUME": "volume",
        }

        canon_row_field = "OHLC" if len(fields) > 1 else (fields[0] if fields else "close_price")
        rows: list[dict[str, object]] = []

        for symbol in symbols:
            is_edb = bool(_EDB_CODE_RE.fullmatch(str(symbol).strip()))
            payload = self.call("edb" if is_edb else "wsd", symbol, start, end, fields=field_text)
            if payload.get("ErrorCode") != 0 or "Times" not in payload or "Data" not in payload:
                raise ProviderResponseError(
                    f"wind returned an unusable response for {symbol}"
                )
            times = payload.get("Times") or []
            fields_list = ["CLOSE"] if is_edb else (payload.get("Fields") or [])
            data = payload.get("Data") or []

            if not times:
                continue

            for j, t in enumerate(times):
                date_str = str(t)[:10]
                observation: dict[str, object] = {
                    "symbol": symbol,
                    "trade_date": date_str,
                    "field": canon_row_field,
                }
                for i, wfield in enumerate(fields_list):
                    canonical_field = reverse_map.get(str(wfield).upper(), str(wfield).lower())
                    val = data[i][j] if i < len(data) and j < len(data[i]) else None
                    observation[canonical_field] = val if val is not None and pd.notna(val) else pd.NA
                for f in fields:
                    if f not in observation:
                        observation[f] = pd.NA

                rows.append(observation)
                    
        return pd.DataFrame(rows)

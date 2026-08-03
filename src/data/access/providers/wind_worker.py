"""Bounded subprocess client for the isolated WindPy worker."""

from __future__ import annotations

from datetime import date
import json
import logging
from pathlib import Path
import subprocess
import sys

import pandas as pd

from .base import ProviderResponseError, ProviderTimeoutError, ProviderUnavailableError


logger = logging.getLogger("wind_provider_worker")


class WindWorkerClient:
    """Invoke WindPy out of process so its native runtime stays isolated."""

    def __init__(
        self,
        *,
        worker_path: str | Path | None = None,
        python_executable: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self._worker_path = Path(worker_path) if worker_path else Path(__file__).parents[2] / "windpy_worker.py"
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

    def fetch_history(
        self,
        symbols: tuple[str, ...],
        fields: tuple[str, ...],
        start: date,
        end: date,
    ) -> pd.DataFrame:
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

        rows: list[dict[str, object]] = []

        for symbol in symbols:
            payload = self.call("wsd_df", symbol, start, end, fields=field_text)
            if payload.get("ErrorCode") != 0 or not payload.get("DataFrame"):
                raise ProviderResponseError(
                    f"wind returned an unusable response for {symbol}"
                )
            frame = pd.DataFrame.from_dict(payload["DataFrame"])
            if frame.empty:
                raise ProviderResponseError(f"wind returned an empty frame for {symbol}")
            
            # Map uppercase Wind columns to canonical field names
            frame = frame.rename(columns=reverse_map)
            
            for trade_date, series in frame.iterrows():
                date_str = str(trade_date)[:10]  # yyyy-mm-dd
                observation = {
                    "symbol": symbol,
                    "trade_date": date_str,
                }
                for f in fields:
                    val = series.get(f)
                    observation[f] = val if pd.notna(val) else pd.NA
                
                for f in fields:
                    rows.append({**observation, "field": f})
                    
        return pd.DataFrame(rows)

"""
Subprocess-based WindPy wrapper.

WindPy's C library (wind_c.dll) creates background threads that crash the
Streamlit server after the script run completes.  By running every WindPy
call in an isolated subprocess, any crash is safely contained.
"""

import sys
import os
import json
import subprocess
import logging
import datetime as _dt

import pandas as pd

logger = logging.getLogger("windpy_wrapper")

_WORKER = os.path.join(os.path.dirname(__file__), "windpy_worker.py")
_PYTHON = sys.executable


def _call_windpy(action: str, ticker: str, start: _dt.datetime, end: _dt.datetime,
                  fields: str = "close") -> dict:
    """Run a WindPy call in a subprocess and return the JSON result."""
    start_s = start.strftime("%Y-%m-%d") if hasattr(start, 'strftime') else str(start)
    end_s = end.strftime("%Y-%m-%d") if hasattr(end, 'strftime') else str(end)

    proc = None
    try:
        proc = subprocess.Popen(
            [_PYTHON, "-u", _WORKER, action, ticker, start_s, end_s, fields],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stdout_bytes, stderr_bytes = proc.communicate(timeout=60)

        if proc.returncode != 0 and not stdout_bytes:
            err = stderr_bytes.decode("utf-8", errors="replace")[:500]
            logger.warning("WindPy worker exited with code %d: %s", proc.returncode, err)
            return {"error": f"Worker exited with code {proc.returncode}", "ErrorCode": -1}

        result = json.loads(stdout_bytes)
        return result

    except subprocess.TimeoutExpired:
        if proc:
            proc.kill()
            proc.communicate()  # reap process to avoid zombie
        logger.warning("WindPy worker timed out for %s %s", action, ticker)
        return {"error": "Timed out", "ErrorCode": -1}
    except Exception as exc:
        logger.warning("WindPy worker error: %s", exc)
        return {"error": str(exc), "ErrorCode": -1}


def fetch_edb(ticker: str, start: _dt.datetime, end: _dt.datetime) -> pd.DataFrame:
    """Fetch a Wind EDB indicator via subprocess. Returns an empty DataFrame on failure."""
    raw = _call_windpy("edb", ticker, start, end)

    if raw.get("ErrorCode") != 0:
        logger.warning("Wind EDB %s returned code %s", ticker, raw.get("ErrorCode"))
        return pd.DataFrame()

    data = raw.get("Data")
    times = raw.get("Times")
    if not data or not times or not data[0]:
        return pd.DataFrame()

    return pd.DataFrame(
        data[0],
        index=pd.to_datetime(times),
        columns=["value"],
    )


def fetch_wsd(ticker: str, start: _dt.datetime, end: _dt.datetime) -> pd.DataFrame:
    """Fetch a Wind WSD time series via subprocess. Returns empty DataFrame on failure."""
    raw = _call_windpy("wsd", ticker, start, end)

    if raw.get("ErrorCode") != 0:
        logger.warning("Wind WSD %s returned code %s", ticker, raw.get("ErrorCode"))
        return pd.DataFrame()

    data = raw.get("Data")
    times = raw.get("Times")
    if not data or not times:
        return pd.DataFrame()

    return pd.DataFrame(
        data[0],
        index=pd.to_datetime(times),
        columns=[ticker],
    )


def fetch_wsd_df(ticker: str, fields: str, start: _dt.datetime, end: _dt.datetime
                 ) -> pd.DataFrame:
    """Fetch Wind WSD with fields and ``usedf=True``. Returns empty DataFrame on failure."""
    raw = _call_windpy("wsd_df", ticker, start, end, fields=fields)

    if raw.get("ErrorCode") != 0:
        logger.warning("Wind WSD DF %s returned code %s", ticker, raw.get("ErrorCode"))
        return pd.DataFrame()

    df_dict = raw.get("DataFrame")
    if not df_dict:
        return pd.DataFrame()

    df = pd.DataFrame.from_dict(df_dict)
    # Ensure datetime index from the JSON round-trip
    if not df.empty and not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index)
    return df

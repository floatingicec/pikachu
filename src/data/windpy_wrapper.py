"""
Subprocess-based WindPy wrapper.

WindPy's C library (wind_c.dll) creates background threads that crash the
Streamlit server after the script run completes.  By running every WindPy
call in an isolated subprocess, any crash is safely contained.
"""

import logging
import datetime as _dt

import pandas as pd

logger = logging.getLogger("windpy_wrapper")

def _call_windpy(action: str, ticker: str, start: _dt.datetime, end: _dt.datetime,
                  fields: str = "close") -> dict:
    """Lazily delegate subprocess lifecycle to the provider-owned client."""
    try:
        from src.data.access.providers import ProviderError
        from src.data.access.providers.wind import run_serialized_wind_operation
        from src.data.access.providers.wind_worker import WindWorkerClient

        client = WindWorkerClient()
        return run_serialized_wind_operation(
            lambda: client.call(
                action,
                ticker,
                start,
                end,
                fields=fields,
            )
        )
    except ProviderError as exc:
        logger.warning("WindPy worker error for %s %s: %s", action, ticker, exc)
        return {"error": str(exc), "ErrorCode": -1}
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

# -*- coding: utf-8 -*-
"""
Created on Fri Jul 31 14:24:09 2020

@author: carso
"""

try:
    import blpapi
    import pdblp
    HAS_BLP = True
except ImportError:
    blpapi = None
    pdblp = None
    HAS_BLP = False

try:
    from xbbg import blp
    HAS_XBBG = True
except ImportError:
    blp = None
    HAS_XBBG = False

import pandas as pd
import numpy as np
# Dynamic patch for NumPy 2.0 compatibility with pdblp library
if not hasattr(np, "NaN"):
    np.NaN = np.nan

import datetime as dt
import logging
import copy
import json
import os
logger = logging.getLogger('api_bloomberg')


class BloombergError(RuntimeError):
    """Base error for Bloomberg wrapper failures."""


class BloombergUnavailable(BloombergError):
    """Raised when Bloomberg libraries, port, or connection are unavailable."""


class BloombergQueryError(BloombergError):
    """Raised when Bloomberg accepts the connection but rejects/fails a query."""

try:
    import bql as bql_module
    bq = None
    logger.info("bql natively imported successfully and Service initialized.")
except ModuleNotFoundError:
    logger.debug("Notice: The native module 'bql' is not installed. Falling back to 'blp' wrapper.")
    bq = None

try:
    from blp import blp as blp_api # Matthew Gilbert's blp library for BQL
except ImportError:
    blp_api = None

host_name=""
port_num=0

import pytz as tz
import threading
import atexit

# ============================================================================
# Singleton Bloomberg Connection Manager
# ============================================================================
_shared_con = None
_shared_bql_query = None
_bloomberg_failed = False
_con_lock = threading.Lock()
_bbg_io_lock = threading.Lock()

def _ensure_host_port():
    global host_name, port_num
    if host_name == "": host_name = '127.0.0.1'
    if port_num == 0: port_num = 8194


def _as_list(value):
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _copy_result(value):
    if hasattr(value, "copy"):
        return value.copy()
    return copy.deepcopy(value)


def healthcheck(timeout=0.5):
    """Return Bloomberg connectivity status without creating a pdblp session."""
    _ensure_host_port()
    if not HAS_BLP:
        return {
            "available": False,
            "reason": "missing_libraries",
            "host": host_name,
            "port": port_num,
        }

    import socket
    try:
        with socket.create_connection((host_name, port_num), timeout=timeout):
            return {
                "available": True,
                "reason": "ok",
                "host": host_name,
                "port": port_num,
            }
    except Exception as exc:
        return {
            "available": False,
            "reason": "port_closed",
            "host": host_name,
            "port": port_num,
            "error": str(exc),
        }

def get_bql_query(timeout=60000):
    """Return a persistent BlpQuery session for BQL queries. Creates one if needed."""
    global _shared_bql_query
    with _con_lock:
        _ensure_host_port()
        if _shared_bql_query is None:
            _shared_bql_query = blp_api.BlpQuery(timeout=timeout)
            _shared_bql_query.start()
        return _shared_bql_query

def get_connection(timeout=60000):
    if not HAS_BLP:
        logger.warning('Bloomberg API (pdblp/blpapi) is not installed. Running in mock/offline mode.')
        return None
    """Return the shared pdblp.BCon singleton, creating it on first call."""
    global _shared_con, _bloomberg_failed
    with _con_lock:
        _ensure_host_port()

        # If previously failed, check if the port is now open before raising ConnectionError
        if _bloomberg_failed:
            import socket
            try:
                with socket.create_connection((host_name, port_num), timeout=0.5):
                    # Port is open now! Reset the failed flag
                    _bloomberg_failed = False
                    logger.info("Bloomberg port is now open. Resetting failed flag.")
            except Exception:
                _shared_con = None
                return None

        if _shared_con is not None:
            return _shared_con
        
        # Check if Bloomberg port is open to avoid long timeout hang
        import socket
        port_ok = False
        try:
            with socket.create_connection((host_name, port_num), timeout=0.2):
                port_ok = True
        except Exception:
            pass

        if not port_ok:
            if host_name in ('localhost', '127.0.0.1') and port_num == 8194:
                from src.core.config import PROJECT_ROOT
                import subprocess
                import time
                bbcomm_path = PROJECT_ROOT / "blp" / "DAPI" / "bbcomm.exe"
                if bbcomm_path.exists():
                    logger.info("Attempting to auto-start bbcomm.exe...")
                    try:
                        # CREATE_NO_WINDOW is 0x08000000
                        subprocess.Popen([bbcomm_path], creationflags=0x08000000)
                        for _ in range(1):
                            try:
                                with socket.create_connection((host_name, port_num), timeout=0.2):
                                    port_ok = True
                                    _bloomberg_failed = False
                                    break
                            except Exception:
                                time.sleep(0.05)
                    except Exception as e:
                        logger.error(f"Failed to auto-start bbcomm.exe: {e}")

        if not port_ok:
            logger.warning(f"Bloomberg connection failed: Port {port_num} on {host_name} is closed.")
            _bloomberg_failed = True
            _shared_con = None
            return None

        # Create new connection
        logger.info(f"Opening new BCon -> {host_name}:{port_num}")
        _shared_con = pdblp.BCon(host=host_name, port=port_num, timeout=timeout)
        _shared_con.start()
        return _shared_con

def reset_bloomberg():
    """
    Reset the 'failed' flag and close any stale connection so the next call
    to get_connection() re-checks the Bloomberg port and creates a fresh session.
    """
    global _shared_con, _bloomberg_failed
    with _con_lock:
        _bloomberg_failed = False
        if _shared_con is not None:
            try:
                _shared_con.stop()
            except Exception:
                pass
            _shared_con = None
            logger.info("Bloomberg flag reset and stale connection closed.")

def close_connection():
    """Explicitly close the shared Bloomberg connection."""
    global _shared_con
    with _con_lock:
        if _shared_con is not None:
            try:
                _shared_con.stop()
            except Exception:
                pass
            _shared_con = None
            logger.info("BCon closed.")

atexit.register(close_connection)

def _format_overrides_for_xbbg(overrides):
    """Normalize override parameter formats into dict/kwargs for xbbg."""
    if not overrides:
        return {}
    if isinstance(overrides, dict):
        return overrides
    if isinstance(overrides, (list, tuple)):
        # Could be list of tuples: [('BEST_FPE_CUR_YR', '2024'), ...]
        ovr_dict = {}
        for item in overrides:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                ovr_dict[str(item[0])] = item[1]
            elif isinstance(item, dict):
                ovr_dict.update(item)
        return ovr_dict
    return {}


def _get_quota_governor():
    """Return the shared DAO BloombergQuotaGovernor (never raises)."""
    try:
        from src.data.access.providers.bbg_quota import get_bloomberg_quota_governor
        return get_bloomberg_quota_governor()
    except Exception:
        return None


def _default_ttl(env_name: str, fallback: int) -> int:
    try:
        raw = os.environ.get(env_name)
        return max(60, int(raw)) if raw else fallback
    except Exception:
        return fallback


def bdp(tickers_,field_,overrides=None, *, raise_errors=False, use_cache=True, cache_ttl=None):
    if overrides is None:
        overrides = []
    field_ = _as_list(field_)
    tickers_ = _as_list(tickers_)
    field = list(dict.fromkeys(field_))
    tickers = list(dict.fromkeys(tickers_))

    gov = _get_quota_governor()
    ttl = int(cache_ttl) if cache_ttl is not None else _default_ttl("PIKACHU_BBG_BDP_CACHE_TTL_SECONDS", 900)
    cache_key = None
    if gov is not None and use_cache:
        from src.data.access.providers.bbg_quota import make_bbg_cache_key
        cache_key = make_bbg_cache_key("BDP", sorted(tickers), field_, overrides)
        cached_val, is_fresh = gov.cache_get(cache_key, max_age_seconds=ttl)
        if cached_val is not None and is_fresh:
            return cached_val
        allowed, reason = gov.check_budget(tickers, max(1, len(tickers) * len(field)), call_type="BDP")
        if not allowed:
            stale_val, _ = gov.cache_get(cache_key, allow_stale=True)
            if stale_val is not None:
                logger.warning("Bloomberg quota guard active (%s); serving persisted BDP cache.", reason)
                return stale_val
            if raise_errors:
                raise BloombergUnavailable(reason)
            return pd.DataFrame()
    elif gov is not None:
        allowed, reason = gov.check_budget(tickers, max(1, len(tickers) * len(field)), call_type="BDP")
        if not allowed:
            if raise_errors:
                raise BloombergUnavailable(reason)
            return pd.DataFrame()

    def _finish_bdp(df_out: pd.DataFrame) -> pd.DataFrame:
        if gov is not None and isinstance(df_out, pd.DataFrame) and not df_out.empty:
            gov.record_usage(tickers, max(len(tickers), df_out.shape[0] * max(1, len(field))), call_type="BDP")
            if cache_key is not None and use_cache:
                gov.cache_set(cache_key, "BDP", tickers, df_out, ttl_seconds=ttl)
        return df_out

    # Try xbbg first if available
    if HAS_XBBG and blp is not None:
        try:
            ovr_kwargs = _format_overrides_for_xbbg(overrides)
            res = blp.bdp(tickers=tickers, flds=field, **ovr_kwargs)
            if res is not None:
                # In modern xbbg versions, results are returned wrapped in narwhals.stable.v1.DataFrame
                if hasattr(res, "to_pandas"):
                    res = res.to_pandas()
                if not getattr(res, "empty", True):
                    # If xbbg returns long format (ticker, field, value)
                    if isinstance(res, pd.DataFrame) and {"ticker", "field", "value"}.issubset(res.columns):
                        r = res.pivot(index="ticker", columns="field", values="value")
                        r = r.reindex(index=tickers, columns=field)
                        r.index.name = "ticker"
                        r.columns.name = "field"
                        if len(r.columns) > 1:
                            r = r[field_]
                        if len(field_) == 1 and "value" not in r.columns:
                            r["value"] = r.iloc[:, 0]
                        return _finish_bdp(r)
                    # If xbbg already pivoted to DataFrame (index=tickers, columns=fields)
                    elif isinstance(res, pd.DataFrame):
                        r = res.reindex(index=tickers)
                        if len(field_) == 1 and "value" not in r.columns and len(r.columns) > 0:
                            r["value"] = r.iloc[:, 0]
                        return _finish_bdp(r)
        except Exception as e:
            logger.debug(f"xbbg bdp attempt failed, falling back to pdblp/con: {e}")
            if raise_errors and not HAS_BLP:
                raise BloombergQueryError(str(e)) from e

    try:
        con = get_connection(timeout=30000)
        if con is None:
            raise BloombergUnavailable("Bloomberg connection is unavailable.")
        with _bbg_io_lock:
            quotes = con.ref(tickers,field,ovrds=overrides)
        quotes = quotes.set_index('ticker')
        r = quotes.pivot(columns='field',values='value')[field]
        r = r.reindex(tickers)
        if len(r.columns) > 1:
            r = r[field_]   # rearrange col names
        if len(field_) == 1 and "value" not in r.columns and len(r.columns) > 0:
            r["value"] = r.iloc[:, 0]
        return _finish_bdp(r)
    except Exception as e:
        logger.error("bw: bdp error")
        logger.error(e)
        # Only mark connection as failed if it's not a query-specific ValueError (like Unknown security or empty)
        if not isinstance(e, ValueError):
            global _bloomberg_failed
            _bloomberg_failed = True
        close_connection()  # Always close connection to prevent dirty state leakage
        if gov is not None and cache_key is not None and use_cache and not raise_errors:
            stale_val, _ = gov.cache_get(cache_key, allow_stale=True)
            if stale_val is not None:
                logger.warning("Bloomberg BDP failed; serving persisted stale cache.")
                return stale_val
        if raise_errors:
            if isinstance(e, BloombergError):
                raise
            raise BloombergQueryError(str(e)) from e
        return pd.DataFrame()
    
    
#bdh 
def bdh(tickers_,field,date1=None,date2=None,dates=None,overrides=None,elements=None, *, raise_errors=False, use_cache=True, cache_ttl=None):
    """
    Compatibility facade for the provider-owned Bloomberg BDH client.
    Backed by persistent DAO SQL cache + Bloomberg quota governor.
    """
    if date1 is None:
        date1 = dt.datetime.now()-dt.timedelta(days=365)
    if date2 is None:
        date2 = dt.datetime.now()
    if overrides is None:
        overrides = []
    if elements is None:
        elements = []

    norm_tickers = _as_list(tickers_)
    norm_fields = _as_list(field)
    d1_str = date1.strftime("%Y-%m-%d") if hasattr(date1, "strftime") else str(date1)
    d2_str = date2.strftime("%Y-%m-%d") if hasattr(date2, "strftime") else str(date2)
    today_iso = dt.date.today().isoformat()
    # Strictly historical windows (end < today) rarely change -> 7-day persistent TTL
    default_bdh_ttl = 604800 if d2_str[:10] < today_iso else _default_ttl("PIKACHU_BBG_BDH_CACHE_TTL_SECONDS", 43200)
    ttl = int(cache_ttl) if cache_ttl is not None else default_bdh_ttl

    gov = _get_quota_governor()
    cache_key = None
    if gov is not None and use_cache:
        from src.data.access.providers.bbg_quota import make_bbg_cache_key
        cache_key = make_bbg_cache_key("BDH", tickers_, field, d1_str[:10], d2_str[:10], overrides, elements)
        cached_val, is_fresh = gov.cache_get(cache_key, max_age_seconds=ttl)
        if cached_val is not None and is_fresh:
            if dates is not None and not (isinstance(dates, list) and not dates) and isinstance(cached_val, pd.DataFrame):
                return cached_val.reindex(index=dates).ffill()
            return cached_val

    if gov is not None:
        est_pts = max(1, len(norm_tickers) * max(1, len(norm_fields)) * 20)
        allowed, reason = gov.check_budget(norm_tickers, est_pts, call_type="BDH")
        if not allowed:
            if cache_key is not None and use_cache:
                stale_val, _ = gov.cache_get(cache_key, allow_stale=True)
                if stale_val is not None:
                    logger.warning("Bloomberg quota guard active (%s); serving persisted BDH cache.", reason)
                    return stale_val
            if raise_errors:
                raise BloombergUnavailable(reason)
            return pd.DataFrame()

    def _finish_bdh(df_out: pd.DataFrame) -> pd.DataFrame:
        if gov is not None and isinstance(df_out, pd.DataFrame) and not df_out.empty:
            pts = max(len(norm_tickers), df_out.shape[0] * max(1, df_out.shape[1]))
            gov.record_usage(norm_tickers, pts, call_type="BDH")
            if cache_key is not None and use_cache:
                gov.cache_set(cache_key, "BDH", norm_tickers, df_out, ttl_seconds=ttl)
        return df_out

    from src.data.access.providers.bloomberg import (
        BloombergQueryFailure,
        BloombergSessionUnavailable,
        LegacyBloombergHistoryClient,
        _shape_legacy_bdh_response,
    )

    # Try xbbg first if available
    if HAS_XBBG and blp is not None:
        try:
            s_dt = date1.strftime("%Y-%m-%d") if hasattr(date1, "strftime") else str(date1)
            e_dt = date2.strftime("%Y-%m-%d") if hasattr(date2, "strftime") else str(date2)
            ovr_kwargs = _format_overrides_for_xbbg(overrides)
            res = blp.bdh(
                tickers=tickers_,
                flds=field,
                start_date=s_dt,
                end_date=e_dt,
                **ovr_kwargs,
            )
            if res is not None:
                # In modern xbbg versions, results are returned wrapped in narwhals.stable.v1.DataFrame
                if hasattr(res, "to_pandas"):
                    res = res.to_pandas()
                if not getattr(res, "empty", True):
                    if isinstance(res, pd.DataFrame) and {"ticker", "field", "value"}.issubset(res.columns):
                        date_col = "date" if "date" in res.columns else res.columns[0]
                        res[date_col] = pd.to_datetime(res[date_col])
                        pivoted = res.pivot(index=date_col, columns=["ticker", "field"], values="value")
                        shaped = _shape_legacy_bdh_response(pivoted, tickers_, field, dates=dates)
                        return _finish_bdh(shaped)
                    elif isinstance(res, pd.DataFrame):
                        shaped = _shape_legacy_bdh_response(res, tickers_, field, dates=dates)
                        return _finish_bdh(shaped)
        except Exception as e:
            logger.debug(f"xbbg bdh attempt failed, falling back to legacy client: {e}")
            if raise_errors and not HAS_BLP:
                raise BloombergQueryError(str(e)) from e

    client = LegacyBloombergHistoryClient(
        connection_factory=get_connection,
        io_lock=_bbg_io_lock,
    )
    try:
        logger.info(f"Fetching {tickers_} from Live Bloomberg API...")
        shaped = client.bdh(
            tickers_,
            field,
            date1,
            date2,
            ovrds=overrides,
            elms=elements,
            longdata=False,
            dates=dates,
        )
        return _finish_bdh(shaped)
    except BloombergSessionUnavailable as e:
        logger.error("bw: bdh error")
        logger.error(e)
        global _bloomberg_failed
        _bloomberg_failed = True
        close_connection()
        if raise_errors:
            raise BloombergUnavailable(str(e)) from e
        return pd.DataFrame()
    except BloombergQueryFailure as e:
        logger.error("bw: bdh error")
        logger.error(e)
        close_connection()
        if raise_errors:
            raise BloombergQueryError(str(e)) from e
        return pd.DataFrame()


# Maximum tickers per single bdh() call to avoid request-size limits
MAX_TICKERS_PER_CALL = 10

def batch_bdh(field_ticker_map: dict, date1=None, date2=None, overrides=None, elements=None) -> dict:
    """Batch multiple field→ticker requests into fewer API calls.

    Groups tickers by field, chunks into MAX_TICKERS_PER_CALL per call.

    Args:
        field_ticker_map:  {"PX_LAST": ["T1", "T2"], "PX_HIGH": ["T3"]}
        date1, date2:      Optional date range (same for all)

    Returns:
        {"PX_LAST": DataFrame(cols=T1,T2), "PX_HIGH": DataFrame(cols=T3)}
    """
    result = {}
    for field, tickers in field_ticker_map.items():
        dfs = []
        for i in range(0, len(tickers), MAX_TICKERS_PER_CALL):
            chunk = tickers[i:i + MAX_TICKERS_PER_CALL]
            df = bdh(chunk, field, date1, date2, overrides=overrides, elements=elements)
            if df is not None and not df.empty:
                dfs.append(df)
        if dfs:
            result[field] = pd.concat(dfs, axis=1) if len(dfs) > 1 else dfs[0]
        else:
            result[field] = pd.DataFrame()
    return result


def bdih_hour(tickers_,date1=None,date2=None,h=5,timezone='Asia/Singapore'):
    #only support single ticker
    if date1 is None:
        date1 = dt.datetime.now()-dt.timedelta(days=30)
    if date2 is None:
        date2 = dt.datetime.now()
    con = get_connection(timeout=10000)
    if type(tickers_)==str:
        quotes=pd.DataFrame()
        with _bbg_io_lock:
            quotes = con.bdib(ticker=tickers_,start_datetime=date1.strftime("%Y-%m-%dT%H:%M:%S"),end_datetime=date2.strftime("%Y-%m-%dT%H:%M:%S"),event_type='TRADE',interval=60)
        local_time = quotes.index.tz_localize('UTC').tz_convert(timezone)
        quotes.index = local_time
        quotes=quotes[quotes.index.hour==h]
        return quotes[:][['close']]
    elif type(tickers_)==list:
        quotes=pd.DataFrame()
        for t in tickers_:
            with _bbg_io_lock:
                res = con.bdib(ticker=t,start_datetime=date1.strftime("%Y-%m-%dT%H:%M:%S"),end_datetime=date2.strftime("%Y-%m-%dT%H:%M:%S"),event_type='TRADE',interval=60)
            local_time = res.index.tz_localize('UTC').tz_convert(timezone)
            res.index = local_time
            res=res[res.index.hour==h][['close']]
            res.rename(columns={'close': t},inplace=True)
           # print(quotes)
            quotes=quotes.join(other=res,how='outer')
        return quotes

def bdbars(tickers_,date1,date2,barsize=5,timezone='Asia/Singapore'):
    #date1/date2 if string they are not converted tz
    #timestamp/dt has strftime. convert to UTC. think again
    #this function output should be timezone sensitive. setting to none should be handles by higher level function
    sg = tz.timezone('Asia/Singapore')
    utc =tz.timezone('UTC')
    if hasattr(date1, 'strftime'):
        if type(date1)==dt.datetime:
            date1=pd.to_datetime(date1)
        date1=date1.replace(tzinfo=sg).astimezone(utc)
        date1=date1.strftime("%Y-%m-%dT%H:%M:%S")
    # elif hasattr(date1, 'to_pydatetime'):
    #     date1=date1.to_pydatetime()
    if hasattr(date2, 'strftime'):
        if type(date2)==dt.datetime:
            date2=pd.to_datetime(date2)
        date2=date2.replace(tzinfo=sg).astimezone(utc)
        date2=date2.strftime("%Y-%m-%dT%H:%M:%S")

    gov = _get_quota_governor()
    norm_tkr = _as_list(tickers_)
    ttl = _default_ttl("PIKACHU_BBG_BDBARS_CACHE_TTL_SECONDS", 300)
    cache_key = None
    if gov is not None:
        from src.data.access.providers.bbg_quota import make_bbg_cache_key
        cache_key = make_bbg_cache_key("BDBARS", norm_tkr, date1, date2, barsize, timezone)
        cached_val, is_fresh = gov.cache_get(cache_key, max_age_seconds=ttl)
        if cached_val is not None and is_fresh:
            return cached_val
        allowed, reason = gov.check_budget(norm_tkr, max(1, len(norm_tkr) * 50), call_type="BDBARS")
        if not allowed:
            stale_val, _ = gov.cache_get(cache_key, allow_stale=True)
            if stale_val is not None:
                logger.warning("Bloomberg quota guard active (%s); serving persisted BDBARS cache.", reason)
                return stale_val
            return pd.DataFrame()

    con = get_connection(timeout=8000)
    if con is None:
        return pd.DataFrame()
    #print(f'bdbars: {date1} | {date2}')
    with _bbg_io_lock:
        quotes = con.bdib(ticker=tickers_, start_datetime=date1,end_datetime=date2,event_type='TRADE',interval=barsize)
    if len(quotes)==0:
        quotes=pd.DataFrame()
    else:
        local_time = quotes.index.tz_localize('UTC').tz_convert(timezone)
        quotes.index = local_time
        if gov is not None:
            gov.record_usage(norm_tkr, max(len(norm_tkr), len(quotes)), call_type="BDBARS")
            if cache_key is not None:
                gov.cache_set(cache_key, "BDBARS", norm_tkr, quotes, ttl_seconds=ttl)

    return quotes

def bulkref(tickers_,field,ovrds=None, *, use_cache=True, cache_ttl=None):
    norm_tickers = _as_list(tickers_)
    gov = _get_quota_governor()
    ttl = int(cache_ttl) if cache_ttl is not None else _default_ttl("PIKACHU_BBG_BDS_CACHE_TTL_SECONDS", 86400)
    cache_key = None
    if gov is not None and use_cache:
        from src.data.access.providers.bbg_quota import make_bbg_cache_key
        cache_key = make_bbg_cache_key("BDS", norm_tickers, field, ovrds)
        cached_val, is_fresh = gov.cache_get(cache_key, max_age_seconds=ttl)
        if cached_val is not None and is_fresh:
            return cached_val
    if gov is not None:
        allowed, reason = gov.check_budget(norm_tickers, max(1, len(norm_tickers) * 20), call_type="BDS")
        if not allowed:
            if cache_key is not None and use_cache:
                stale_val, _ = gov.cache_get(cache_key, allow_stale=True)
                if stale_val is not None:
                    logger.warning("Bloomberg quota guard active (%s); serving persisted BDS cache.", reason)
                    return stale_val
            return pd.DataFrame()

    def _finish_bds(df_out: pd.DataFrame) -> pd.DataFrame:
        if gov is not None and isinstance(df_out, pd.DataFrame) and not df_out.empty:
            gov.record_usage(norm_tickers, max(len(norm_tickers), len(df_out)), call_type="BDS")
            if cache_key is not None and use_cache:
                gov.cache_set(cache_key, "BDS", norm_tickers, df_out, ttl_seconds=ttl)
        return df_out

    if HAS_XBBG and blp is not None:
        try:
            ovr_kwargs = _format_overrides_for_xbbg(ovrds)
            # xbbg's bds takes tickers and flds
            raw = blp.bds(tickers=tickers_, flds=field, **ovr_kwargs)
            df_xbbg = raw.to_pandas() if hasattr(raw, "to_pandas") else pd.DataFrame(raw)
            if not df_xbbg.empty:
                return _finish_bds(df_xbbg)
        except Exception as e:
            logger.debug(f"xbbg bds attempt failed, falling back to con.bulkref: {e}")

    con = get_connection(timeout=8000)
    with _bbg_io_lock:
        bkref = con.bulkref(tickers_,field,ovrds)
    return _finish_bds(bkref)


def bds(tickers_, field, ovrds=None, *, use_cache=True, cache_ttl=None):
    """Alias for bulkref using xbbg bds semantics."""
    return bulkref(tickers_, field, ovrds, use_cache=use_cache, cache_ttl=cache_ttl)

def beqs(namew="Core Capital Ratios",screen_typew="GLOBAL",optionw={"Group": "General"}):
    if bq is not None and hasattr(bq, 'beqs'):
        return bq.beqs(namew,screen_type=screen_typew,option=optionw)
    else:
        logger.error("Error: beqs is not supported by the native BQL service module.")
        return None
    
import concurrent.futures

_bql_executor = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="bql_worker")


def bql(bqlstr, timeout=120000, *, use_cache=True, cache_ttl=None):
    """
    Executes a Bloomberg BQL string query and returns a Pandas DataFrame.
    Uses 'blp' library as the primary engine with a persistent BlpQuery session.
    Backed by persistent DAO SQL cache + Bloomberg quota governor.
    Example: bql("get(PX_LAST) for(['AAPL US Equity', 'MSFT US Equity'])")
    """
    gov = _get_quota_governor()
    ttl = int(cache_ttl) if cache_ttl is not None else _default_ttl("PIKACHU_BBG_BQL_CACHE_TTL_SECONDS", 900)
    cache_key = None
    if gov is not None and use_cache:
        from src.data.access.providers.bbg_quota import make_bbg_cache_key
        cache_key = make_bbg_cache_key("BQL", str(bqlstr).strip())
        cached_val, is_fresh = gov.cache_get(cache_key, max_age_seconds=ttl)
        if cached_val is not None and is_fresh:
            return cached_val
    if gov is not None:
        allowed, reason = gov.check_budget(["__BQL__"], 10, call_type="BQL")
        if not allowed:
            if cache_key is not None and use_cache:
                stale_val, _ = gov.cache_get(cache_key, allow_stale=True)
                if stale_val is not None:
                    logger.warning("Bloomberg quota guard active (%s); serving persisted BQL cache.", reason)
                    return stale_val
            return None

    def _finish_bql(out):
        if gov is not None and out is not None:
            pts = len(out) if hasattr(out, "__len__") else 1
            gov.record_usage(["__BQL__"], max(1, pts), call_type="BQL")
            if cache_key is not None and use_cache and isinstance(out, pd.DataFrame) and not out.empty:
                gov.cache_set(cache_key, "BQL", ["__BQL__"], out, ttl_seconds=ttl)
        return out

    if blp_api is not None:
        try:
            bquery = get_bql_query(timeout=timeout)
            res = bquery.bql(bqlstr)
            return _finish_bql(res)
        except Exception as e:
            logger.error(f"blp BQL Error: {e}")

    if bq is not None:
        try:
            logger.info("Falling back to native BQL service...")
            timeout_sec = (timeout / 1000.0) if timeout else None
            # Offload blocking native bq.execute call via thread pool executor with timeout
            fut = _bql_executor.submit(bq.execute, bqlstr)
            response = fut.result(timeout=timeout_sec)
            try:
                return _finish_bql(bql_module.combined_df(response).reset_index())
            except AttributeError:
                if hasattr(response, 'to_df'):
                    return _finish_bql(response.to_df())
                return _finish_bql(response)
        except concurrent.futures.TimeoutError:
            logger.error(f"Native BQL execution timed out after {timeout_sec}s")
            return None
        except Exception as e:
            logger.error(f"Native BQL fallback error: {e}")

    return None


def bql_async(bqlstr: str, timeout: int = 120000) -> concurrent.futures.Future:
    """
    Asynchronously offload BQL query execution to a background thread pool.
    Returns a concurrent.futures.Future object without blocking the calling thread.
    """
    return _bql_executor.submit(bql, bqlstr, timeout)


async def async_bql(bqlstr: str, timeout: int = 120000):
    """
    Async coroutine wrapper for BQL query execution using asyncio.to_thread.
    Allows UI and async pipelines to await BQL results without blocking event loops.
    """
    import asyncio
    return await asyncio.to_thread(bql, bqlstr, timeout)

def bql_list(tickers, fields):
    """
    Fetches current data for a list of tickers and fields using BQL.
    Efficient for large batches.
    """
    if isinstance(fields, str): fields = [fields]
    if isinstance(tickers, str): tickers = [tickers]
    
    # Format strings for BQL
    ticker_str = str(tickers).replace("'", '"')
    field_str = ", ".join(fields)
    query = f"get({field_str}) for({ticker_str})"
    return bql(query)


def bql_list_async(tickers, fields) -> concurrent.futures.Future:
    """Asynchronously fetch BQL list data using thread pool."""
    return _bql_executor.submit(bql_list, tickers, fields)

def bql_members(universe_ticker, fields):
    """
    Fetches data for all members of an index, universe, or chain.
    Example: bql_members('INDU Index', 'PX_LAST')
    """
    if isinstance(fields, str): fields = [fields]
    field_str = ", ".join(fields)
    query = f"get({field_str}) for(members('{universe_ticker}'))"
    return bql(query)

def bql_fx_fwd_curve(currency_pair, tenors=["SN","1W","1M","3M","6M","1Y"], quote_type='POINTS', market_type='OFFSHORE'):
    """
    Fetches an FX Forward curve using BQL curveMembers syntax.
    quote_type: 'POINTS', 'IMPLIED_YIELD', 'OUTRIGHTS', 'POINTS_PER_DAY'
    """
    if not currency_pair.endswith(" Curncy"):
        currency_pair += " Curncy"
    
    tenor_str = str(tenors).replace("'", '"')
    query = f"get(PX_LAST) for(curveMembers(symbols='{currency_pair}', curve_type=FX, tenors={tenor_str}, quote_type='{quote_type}', market_type='{market_type}'))"
    return bql(query)

def bql_historical(tickers, fields, start_date, end_date=None):
    """
    Fetches historical time-series data using BQL.
    Faster than BDH for large datasets.
    """
    if isinstance(fields, str): fields = [fields]
    if isinstance(tickers, str): tickers = [tickers]
    
    if end_date is None:
        end_date = dt.datetime.now()
    if hasattr(start_date, 'strftime'): start_date = start_date.strftime('%Y-%m-%d')
import hashlib as _hashlib
import time as _time
import threading as _threading

_bbg_cache: dict = {}
_bbg_cache_lock = _threading.Lock()

_BDP_TTL = 60       # seconds: snapshot/reference data (PX_LAST, static fields)
_BDH_TTL = 3600     # seconds: historical series (changes at most once per day)


def _bbg_key(*args) -> str:
    raw = json.dumps([_canonicalize(a) for a in args], sort_keys=True, default=str)
    return _hashlib.md5(raw.encode()).hexdigest()


def _canonicalize(value):
    if isinstance(value, dict):
        return {str(k): _canonicalize(v) for k, v in sorted(value.items(), key=lambda item: str(item[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonicalize(v) for v in value]
    if isinstance(value, set):
        return sorted(_canonicalize(v) for v in value)
    return value


def _cache_get(key: str, ttl: float):
    with _bbg_cache_lock:
        entry = _bbg_cache.get(key)
        if entry is not None:
            ts, val = entry
            if _time.time() - ts < ttl:
                return _copy_result(val)
    return None


def _cache_set(key: str, val) -> None:
    with _bbg_cache_lock:
        _bbg_cache[key] = (_time.time(), _copy_result(val))


def clear_bbg_cache() -> None:
    """Clear all cached Bloomberg responses (call after a data update)."""
    with _bbg_cache_lock:
        _bbg_cache.clear()
    gov = _get_quota_governor()
    if gov is not None:
        gov.clear_memory_cache()
    logger.info("Bloomberg response cache cleared.")


def bdp_cached(tickers_, field_, overrides=None, ttl: float = _BDP_TTL):
    if overrides is None:
        overrides = []
    """
    Cached wrapper for bdp().
    Identical requests within `ttl` seconds return the cached result without
    hitting Bloomberg. Use for snapshot data: PX_LAST, static reference fields.
    """
    key = _bbg_key("bdp", tickers_, field_, overrides)
    cached = _cache_get(key, ttl)
    if cached is not None:
        return cached
    result = bdp(tickers_, field_, overrides)
    if result is not None:
        _cache_set(key, result)
    return result


def bdh_cached(tickers_, field, date1=None, date2=None,
               dates=None, overrides=None, elements=None,
               ttl: float = _BDH_TTL):
    """
    Cached wrapper for bdh().
    Identical requests within `ttl` seconds return the cached result.
    Default TTL is 1 hour; pass ttl=60 for frequently updated series.
    """
    import datetime as _dt
    if date1 is None:
        date1 = _dt.datetime.now() - _dt.timedelta(days=365)
    if date2 is None:
        date2 = _dt.datetime.now()
    if overrides is None:
        overrides = []
    if elements is None:
        elements = []
    d1_str = date1.strftime('%Y%m%d') if hasattr(date1, 'strftime') else str(date1)
    d2_str = date2.strftime('%Y%m%d') if hasattr(date2, 'strftime') else str(date2)
    key = _bbg_key("bdh", tickers_, field, d1_str, d2_str, overrides, elements)
    cached = _cache_get(key, ttl)
    if cached is not None:
        return cached
    result = bdh(tickers_, field, date1, date2, dates, overrides, elements)
    if result is not None and not (hasattr(result, 'empty') and result.empty):
        _cache_set(key, result)
    return result





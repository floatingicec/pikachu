# -*- coding: utf-8 -*-
"""
Created on Fri Jul 31 14:24:09 2020

@author: carso
"""

import blpapi
import pdblp

import pandas as pd
import numpy as np

import datetime as dt
try:
    import bql as bql_module
    bq = bql_module.Service()
    logger.info("bql natively imported successfully and Service initialized.")
except ModuleNotFoundError:
    logger.error("Error: The native module 'bql' could not be found.")
    bq = None

try:
    from blp import blp as blp_api # Matthew Gilbert's blp library for BQL
except ImportError:
    blp_api = None

host_name=""
port_num=0

import pytz as tz
import threading
import logging

logger = logging.getLogger('api_bloomberg')

# ============================================================================
# Singleton Bloomberg Connection Manager
# ============================================================================
_shared_con = None
_shared_bql_query = None
_con_lock = threading.Lock()

def _ensure_host_port():
    global host_name, port_num
    if host_name == "": host_name = 'localhost'
    if port_num == 0: port_num = 8194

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
    """Return a persistent pdblp.BCon connection. Creates one if needed, reconnects if dead."""
    global _shared_con
    with _con_lock:
        _ensure_host_port()
        if _shared_con is not None:
            # pdblp BCon doesn't expose is_connected(), so we trust the reference 
            # If a call fails downstream, the function will catch and retry
            return _shared_con
        # Create new connection
        logger.info(f"Opening new BCon → {host_name}:{port_num}")
        _shared_con = pdblp.BCon(host=host_name, port=port_num, timeout=timeout)
        _shared_con.start()
        return _shared_con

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

def bdp(tickers_,field_,overrides=[]):
        if type(field_)==str:
                field_ =[field_]
        if type(tickers_) == str:
                tickers_ =[tickers_]
        field = list(set(field_)) #set can remove dup
        tickers = list(set(tickers_))
        con = get_connection(timeout=30000)
        quotes = con.ref(tickers,field,ovrds=overrides)
        quotes = quotes.set_index('ticker')
        r = quotes.pivot(columns='field',values='value')[field]
        if len(r.columns)==1:
            r.columns=['value']
        else:
            r=r[field_]   #rearrange col names
        return r
    
    
#bdh 
def bdh(tickers_,field,date1=dt.datetime.now()-dt.timedelta(days=365),date2=dt.datetime.now(),dates=None,overrides=[],elements=[]):
    quotes=pd.DataFrame()
    if hasattr(date1, 'strftime'):
        date1=date1.strftime('%Y%m%d')
    if hasattr(date2, 'strftime'):
        date2=date2.strftime('%Y%m%d')
    try:
        con = get_connection()
        quotes=con.bdh(tickers_, field,date1,date2,ovrds=overrides,elms=elements,longdata=False)
    except Exception as e:
        logger.error("bw: bdh error")
        logger.error(e)
        return None
    if type(tickers_)==list:
        if len(tickers_)>1:
            if not isinstance(quotes.columns, pd.MultiIndex):
                 # Case where it was already single-level, maybe only one field
                 pass
            elif len(field) == 1 if isinstance(field, list) else (not isinstance(field, list)):
                 # Only drop if it's a single field request
                 quotes.columns=quotes.columns.droplevel(1)
            
            quotes.set_index(pd.to_datetime(arg=quotes.index,dayfirst=False))
            # Safe selection
            if isinstance(quotes.columns, pd.MultiIndex):
                quotes = quotes.loc[:, (tickers_, slice(None))]
            else:
                quotes = quotes[[t for t in tickers_ if t in quotes.columns]]
            quotes.index.name = 'datetime'
    elif type(field)==list: #only deal with one of them is list
        if len(field)>1:
            if isinstance(quotes.columns, pd.MultiIndex):
                quotes.columns=quotes.columns.droplevel(0)
            quotes.set_index(pd.to_datetime(arg=quotes.index,dayfirst=False))
            col=[x in field for x in quotes.columns] #for index the open_int is missing.
            quotes=quotes.loc[:,col]
            #quotes = quotes[field]
            quotes.columns.name=''
            quotes.index.name = 'datetime'
    else: #neither are list
        if isinstance(quotes.columns, pd.MultiIndex):
            quotes.columns=quotes.columns.droplevel(1)
    if (dates != [] and dates is not None):
        quotes = quotes.reindex(index = dates).ffill()
    return quotes
    

def bdih_hour(tickers_,date1=dt.datetime.now()-dt.timedelta(days=30),date2=dt.datetime.now(),h=5,timezone='Asia/Singapore'):
    #only support single ticker
    con = get_connection(timeout=10000)
    if type(tickers_)==str:
        quotes=pd.DataFrame()
        quotes = con.bdib(ticker=tickers_,start_datetime=date1.strftime("%Y-%m-%dT%H:%M:%S"),end_datetime=date2.strftime("%Y-%m-%dT%H:%M:%S"),event_type='TRADE',interval=60)
        local_time = quotes.index.tz_localize('UTC').tz_convert(timezone)
        quotes.index = local_time
        quotes=quotes[quotes.index.hour==h]
        return quotes[:][['close']]
    elif type(tickers_)==list:
        quotes=pd.DataFrame()
        for t in tickers_:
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

    con = get_connection(timeout=8000)
    #print(f'bdbars: {date1} | {date2}')
    quotes = con.bdib(ticker=tickers_, start_datetime=date1,end_datetime=date2,event_type='TRADE',interval=barsize)
    if len(quotes)==0:
        quotes=pd.DataFrame()
    else:
        local_time = quotes.index.tz_localize('UTC').tz_convert(timezone)
        quotes.index = local_time

   
        
    return quotes

def bulkref(tickers_,field,ovrds=None):
    con = get_connection(timeout=8000)
    bkref = con.bulkref(tickers_,field,ovrds)
    return bkref

def beqs(namew="Core Capital Ratios",screen_typew="GLOBAL",optionw={"Group": "General"}):
    if bq is not None and hasattr(bq, 'beqs'):
        return bq.beqs(namew,screen_type=screen_typew,option=optionw)
    else:
        logger.error("Error: beqs is not supported by the native BQL service module.")
        return None
    
def bql(bqlstr, timeout=120000):
    """
    Executes a Bloomberg BQL string query and returns a Pandas DataFrame.
    Uses 'blp' library as the primary engine with a persistent BlpQuery session.
    Example: bql("get(PX_LAST) for(['AAPL US Equity', 'MSFT US Equity'])")
    """
    if blp_api is not None:
        try:
            bquery = get_bql_query(timeout=timeout)
            res = bquery.bql(bqlstr)
            return res
        except Exception as e:
            logger.error(f"blp BQL Error: {e}")

    if bq is not None:
        try:
            logger.info("Falling back to native BQL service...")
            response = bq.execute(bqlstr)
            try:
                return bql_module.combined_df(response).reset_index()
            except AttributeError:
                if hasattr(response, 'to_df'):
                    return response.to_df()
                return response
        except Exception as e:
            logger.error(f"Native BQL fallback error: {e}")

    return None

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

def bql_historical(tickers, fields, start_date, end_date=dt.datetime.now()):
    """
    Fetches historical time-series data using BQL.
    Faster than BDH for large datasets.
    """
    if isinstance(fields, str): fields = [fields]
    if isinstance(tickers, str): tickers = [tickers]
    
    if hasattr(start_date, 'strftime'): start_date = start_date.strftime('%Y-%m-%d')
    if hasattr(end_date, 'strftime'): end_date = end_date.strftime('%Y-%m-%d')
    
    ticker_str = str(tickers).replace("'", '"')
    # Use range() for historical data in BQL
    # Example: get(PX_LAST(start='2023-01-01', end='2023-12-31'))
    field_exprs = [f"{f}(start='{start_date}', end='{end_date}')" for f in fields]
    field_str = ", ".join(field_exprs)
    
    query = f"get({field_str}) for({ticker_str})"
    return bql(query)

# ============================================================================
# Bloomberg Response Cache (in-process, TTL-based)
# Eliminates repeated live BBG calls within the same Streamlit session.
# Uses a module-level dict with timestamps; thread-safe via Lock.
# ============================================================================
import hashlib as _hashlib
import time as _time
import threading as _threading

_bbg_cache: dict = {}
_bbg_cache_lock = _threading.Lock()

_BDP_TTL = 60       # seconds: snapshot/reference data (PX_LAST, static fields)
_BDH_TTL = 3600     # seconds: historical series (changes at most once per day)


def _bbg_key(*args) -> str:
    raw = "|".join(str(a) for a in args)
    return _hashlib.md5(raw.encode()).hexdigest()


def _cache_get(key: str, ttl: float):
    with _bbg_cache_lock:
        entry = _bbg_cache.get(key)
        if entry is not None:
            ts, val = entry
            if _time.time() - ts < ttl:
                return val
    return None


def _cache_set(key: str, val) -> None:
    with _bbg_cache_lock:
        _bbg_cache[key] = (_time.time(), val)


def clear_bbg_cache() -> None:
    """Clear all cached Bloomberg responses (call after a data update)."""
    with _bbg_cache_lock:
        _bbg_cache.clear()
    logger.info("Bloomberg response cache cleared.")


def bdp_cached(tickers_, field_, overrides=[], ttl: float = _BDP_TTL):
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
               dates=None, overrides=[], elements=[],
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
    d1_str = date1.strftime('%Y%m%d') if hasattr(date1, 'strftime') else str(date1)
    d2_str = date2.strftime('%Y%m%d') if hasattr(date2, 'strftime') else str(date2)
    key = _bbg_key("bdh", tickers_, field, d1_str, d2_str, overrides)
    cached = _cache_get(key, ttl)
    if cached is not None:
        return cached
    result = bdh(tickers_, field, date1, date2, dates, overrides, elements)
    if result is not None and not (hasattr(result, 'empty') and result.empty):
        _cache_set(key, result)
    return result

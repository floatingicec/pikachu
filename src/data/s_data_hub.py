# -*- coding: utf-8 -*-
"""
s_data_hub — Unified Market Data Access Layer

Single entry point for all market data retrieval.
Provides: caching, connection pooling, concurrent fetching.

Usage:
    from s_data_hub import hub
    
    # Single ticker
    df = hub.get("CNH Curncy", days=365)
    
    # Multiple tickers (concurrent)
    result = hub.get_bulk(["CNH Curncy", "JPY Curncy", "HSI Index"], days=365)
    
    # Force refresh from Bloomberg
    df = hub.get("CNH Curncy", days=365, force_bbg=True)
    
    # Clear cache
    hub.clear_cache()

@author: carso / antigravity
"""

import pandas as pd
import numpy as np
import datetime as dt
import threading
import time
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, Dict, List, Tuple, Any

# Project imports
from .s_data_load import s_data_load as sdl
from src.core.cfg_base import bbg_dict

logger = logging.getLogger('s_data_hub')

# ============================================================================
# LRU Cache with TTL
# ============================================================================
class _TTLCache:
    """Thread-safe dictionary cache with per-entry TTL expiry and LRU eviction."""

    def __init__(self, default_ttl: int = 300, max_size: int = 500):
        self._store: Dict[str, Tuple[pd.DataFrame, float, float]] = {}
        self._lock = threading.Lock()
        self._default_ttl = default_ttl
        self._max_size = max_size
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> Optional[pd.DataFrame]:
        with self._lock:
            if key in self._store:
                df, expiry, _ = self._store[key]
                if time.time() < expiry:
                    self._hits += 1
                    self._store[key] = (df, expiry, time.time())
                    return df.copy()
                else:
                    del self._store[key]
            self._misses += 1
            return None

    def put(self, key: str, df: pd.DataFrame, ttl: Optional[int] = None):
        if df is None or df.empty:
            return
        with self._lock:
            if len(self._store) >= self._max_size:
                oldest_key = min(self._store, key=lambda k: self._store[k][2])
                del self._store[oldest_key]
            self._store[key] = (df.copy(), time.time() + (ttl or self._default_ttl), time.time())
    
    def invalidate(self, key: str):
        with self._lock:
            self._store.pop(key, None)
    
    def clear(self):
        with self._lock:
            self._store.clear()
            self._hits = 0
            self._misses = 0
    
    @property
    def stats(self) -> Dict[str, int]:
        return {
            'size': len(self._store),
            'hits': self._hits,
            'misses': self._misses,
            'hit_rate': round(self._hits / max(1, self._hits + self._misses) * 100, 1)
        }


# ============================================================================
# Data Hub — Unified Access Point
# ============================================================================
class DataHub:
    """
    Unified market data retrieval with:
    - In-memory LRU/TTL cache
    - SQL connection pooling (via s_data_load._get_engine)
    - Bloomberg singleton connection (via api_bloomberg.get_connection)
    - Concurrent multi-ticker fetching
    """
    
    def __init__(self, cache_ttl: int = 300, max_cache: int = 500, max_workers: int = 4):
        self._cache = _TTLCache(default_ttl=cache_ttl, max_size=max_cache)
        self._max_workers = max_workers
        logger.info(f"DataHub initialized | cache_ttl={cache_ttl}s | max_cache={max_cache} | workers={max_workers}")
    
    def _make_key(self, ticker: str, period: str, field: str, days: int) -> str:
        """Generate a cache key from query parameters."""
        return f"{ticker}|{period}|{field}|{days}"
    
    def get(self, ticker: str, days: int = 365, period: str = 'D',
            field: str = 'OHLC', force_bbg: bool = False,
            cache_ttl: Optional[int] = None) -> Optional[pd.DataFrame]:
        """
        Single entry point: cache → SQL → BBG → cache+upload.
        
        Args:
            ticker: Bloomberg ticker (e.g., "CNH Curncy")
            days: Lookback in calendar days
            period: 'D' for daily, 'm' for minute
            field: 'OHLC' for standard, or specific Bloomberg field
            force_bbg: Skip cache and SQL, go straight to Bloomberg
            cache_ttl: Override default TTL for this entry
        
        Returns:
            DataFrame with OHLC data, or None
        """
        key = self._make_key(ticker, period, field, days)
        
        # 1. Cache check
        if not force_bbg:
            cached = self._cache.get(key)
            if cached is not None:
                logger.debug(f"CACHE HIT: {ticker}")
                return cached
        
        end_date = dt.datetime.now()
        start_date = end_date - dt.timedelta(days=days)
        
        # 2. SQL check
        if not force_bbg:
            try:
                fld_param = field if field != 'OHLC' else 'OHLC'
                df = sdl.load_sql(ticker, start_date, end_date, period, fld=fld_param)
                if df is not None and not df.empty:
                    self._cache.put(key, df, ttl=cache_ttl)
                    return df
            except Exception as e:
                logger.warning(f"SQL failed for {ticker}: {e}")
        
        # 3. Bloomberg fallback
        try:
            fld_param = None if field == 'OHLC' else field
            df = sdl.load_bbg(ticker, start_date, end_date, period, fld=fld_param)
            if df is not None and not df.empty:
                self._cache.put(key, df, ttl=cache_ttl)
                # Async upload to SQL for future speed
                threading.Thread(
                    target=self._background_upload,
                    args=(ticker, df, period, field),
                    daemon=True
                ).start()
                return df
        except Exception as e:
            logger.error(f"BBG failed for {ticker}: {e}")
        
        return None
    
    def get_bulk(self, tickers: List[str], days: int = 365, period: str = 'D',
                 field: str = 'OHLC', force_bbg: bool = False) -> Dict[str, pd.DataFrame]:
        """
        Concurrent multi-ticker fetch.
        
        Returns:
            Dict mapping ticker → DataFrame
        """
        result = {}
        tickers_to_fetch = []
        
        # 1. Serve from cache first
        if not force_bbg:
            for t in tickers:
                key = self._make_key(t, period, field, days)
                cached = self._cache.get(key)
                if cached is not None:
                    result[t] = cached
                else:
                    tickers_to_fetch.append(t)
        else:
            tickers_to_fetch = list(tickers)
        
        if not tickers_to_fetch:
            logger.info(f"get_bulk: all {len(tickers)} tickers served from cache")
            return result
        
        # 2. Bulk SQL attempt
        if not force_bbg:
            try:
                end_date = dt.datetime.now()
                start_date = end_date - dt.timedelta(days=days)
                fld_param = field if field != 'OHLC' else 'OHLC'
                sql_result = sdl.load_sql_bulk(tickers_to_fetch, start_date, end_date, period, fld=fld_param)
                for t, df in sql_result.items():
                    if df is not None and not df.empty:
                        key = self._make_key(t, period, field, days)
                        self._cache.put(key, df)
                        result[t] = df
                tickers_to_fetch = [t for t in tickers_to_fetch if t not in sql_result]
            except Exception as e:
                logger.warning(f"Bulk SQL failed: {e}")
        
        # 3. Concurrent BBG for remaining tickers
        if tickers_to_fetch:
            logger.info(f"get_bulk: fetching {len(tickers_to_fetch)} tickers from BBG concurrently")
            with ThreadPoolExecutor(max_workers=min(self._max_workers, len(tickers_to_fetch))) as executor:
                futures = {
                    executor.submit(self.get, t, days, period, field, True): t
                    for t in tickers_to_fetch
                }
                for future in as_completed(futures):
                    ticker = futures[future]
                    try:
                        df = future.result(timeout=30)
                        if df is not None:
                            result[ticker] = df
                    except Exception as e:
                        logger.error(f"BBG concurrent fetch failed for {ticker}: {e}")
        
        logger.info(f"get_bulk: returned {len(result)}/{len(tickers)} tickers")
        return result
    
    def _background_upload(self, ticker: str, df: pd.DataFrame, period: str, field: str):
        """Upload fetched BBG data to SQL in the background."""
        try:
            from .s_sql import update_daily, update_minute
            fld = field if field != 'OHLC' else 'OHLC'
            if period in ('D', 'd'):
                update_daily(code_=ticker, dfin_=df, fld_=fld)
            else:
                update_minute(code_=ticker, dfin_=df, fld_=fld)
            logger.debug(f"Background upload: {ticker}:{fld} → SQL")
        except Exception as e:
            logger.debug(f"Background upload failed for {ticker}: {e}")
    
    def invalidate(self, ticker: str, period: str = 'D', field: str = 'OHLC', days: int = 365):
        """Remove a specific ticker from cache."""
        key = self._make_key(ticker, period, field, days)
        self._cache.invalidate(key)
    
    def clear_cache(self):
        """Clear all cached data."""
        self._cache.clear()
        logger.info("Cache cleared")
    
    @property
    def cache_stats(self) -> Dict[str, Any]:
        """Return cache performance statistics."""
        return self._cache.stats
        
    def create_basket(self, name: str, weights: Dict[str, float], base_ccy: str = "USD") -> 'FXBasket':
        """
        Creates a custom FXBasket tied to this DataHub.
        
        Parameters:
        -----------
        name : str
            Name of the basket.
        weights : Dict[str, float]
            Weights for each currency against the base currency.
        base_ccy : str
            Base currency (e.g., 'USD', 'CNY').
            
        Returns:
        --------
        FXBasket
            Configured FXBasket object.
        """
        from .fx_basket import FXBasket
        return FXBasket(name, weights, base_ccy)


# ============================================================================
# Module-level singleton instance
# ============================================================================
hub = DataHub()


# ============================================================================
# Convenience functions (for callers that prefer functional style)
# ============================================================================
def get(ticker: str, days: int = 365, **kwargs) -> Optional[pd.DataFrame]:
    """Shortcut for hub.get()."""
    return hub.get(ticker, days, **kwargs)

def get_bulk(tickers: List[str], days: int = 365, **kwargs) -> Dict[str, pd.DataFrame]:
    """Shortcut for hub.get_bulk()."""
    return hub.get_bulk(tickers, days, **kwargs)

def clear_cache():
    """Shortcut for hub.clear_cache()."""
    hub.clear_cache()

def cache_stats():
    """Shortcut for hub.cache_stats."""
    return hub.cache_stats

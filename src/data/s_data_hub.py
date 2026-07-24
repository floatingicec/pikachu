
# -*- coding: utf-8 -*-
"""
s_data_hub — Unified Market Data Access Layer (Architectural V2)

Single entry point for all market data retrieval across the Pikachu platform.
Provides:
  - L1 In-Memory LRU/TTL Cache + Stale-While-Revalidate (SWR)
  - L2 Local Parquet Disk Offloading & Persistent Fallback
  - Single-Flight Request Coalescing (Prevents Thundering Herd)
  - Non-blocking Background Health Probing Daemon
  - Circuit Breaker for Downstream API Resilience
  - Telemetry Metrics Auditing (Hits, Misses, Latency p50/p95/p99)

Usage:
    from s_data_hub import hub
    
    # Single ticker
    df = hub.get("CNH Curncy", days=365)
    
    # Multiple tickers (concurrent)
    result = hub.get_bulk(["CNH Curncy", "JPY Curncy", "HSI Index"], days=365)

@author: carso / antigravity
"""

import pandas as pd
import numpy as np
import datetime as dt
import threading
import time
import logging
import pathlib
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, Dict, List, Tuple, Any

# Project imports
from .s_data_load import s_data_load as sdl
from src.core.cfg_base import bbg_dict

logger = logging.getLogger('s_data_hub')

# Local Parquet Cache Directory
PARQUET_DIR = pathlib.Path(__file__).parent / "cache_parquet"
PARQUET_DIR.mkdir(parents=True, exist_ok=True)


# ============================================================================
# Circuit Breaker Pattern
# ============================================================================
class CircuitBreaker:
    """Prevents continuous downstream network/DB hammering on consecutive failures."""

    def __init__(self, failure_threshold: int = 4, recovery_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self._failures = 0
        self._state = "CLOSED"  # CLOSED, OPEN, HALF-OPEN
        self._last_failure_time = 0.0
        self._lock = threading.Lock()

    def allow_request(self) -> bool:
        with self._lock:
            now = time.time()
            if self._state == "OPEN":
                if now - self._last_failure_time > self.recovery_timeout:
                    self._state = "HALF-OPEN"
                    return True
                return False
            return True

    def record_success(self):
        with self._lock:
            self._failures = 0
            self._state = "CLOSED"

    def record_failure(self):
        with self._lock:
            self._failures += 1
            self._last_failure_time = time.time()
            if self._failures >= self.failure_threshold:
                self._state = "OPEN"
                logger.warning(f"CircuitBreaker TRIPPED to OPEN state after {self._failures} failures")


# ============================================================================
# LRU Cache with TTL, SWR and Parquet L2 Persistence
# ============================================================================
class _TTLCache:
    """Thread-safe dictionary cache with per-entry TTL expiry, SWR, and telemetry."""

    def __init__(self, default_ttl: int = 300, max_size: int = 500):
        self._store: Dict[str, Tuple[pd.DataFrame, float, float]] = {}
        self._lock = threading.Lock()
        self._default_ttl = default_ttl
        self._max_size = max_size
        self._hits = 0
        self._misses = 0
        self._latencies: List[float] = []

    def get(self, key: str, allow_stale: bool = True) -> Tuple[Optional[pd.DataFrame], bool]:
        """Returns (DataFrame, is_stale)."""
        with self._lock:
            if key in self._store:
                df, expiry, _ = self._store[key]
                now = time.time()
                self._store[key] = (df, expiry, now)
                if now < expiry:
                    self._hits += 1
                    return df.copy(), False
                elif allow_stale:
                    self._hits += 1
                    return df.copy(), True
                else:
                    del self._store[key]
            self._misses += 1
            return None, False

    def put(self, key: str, df: pd.DataFrame, ttl: Optional[int] = None):
        if df is None or df.empty:
            return
        with self._lock:
            if len(self._store) >= self._max_size:
                oldest_key = min(self._store, key=lambda k: self._store[k][2])
                del self._store[oldest_key]
            exp = time.time() + (ttl or self._default_ttl)
            self._store[key] = (df.copy(), exp, time.time())

    def record_latency(self, elapsed_ms: float):
        with self._lock:
            self._latencies.append(elapsed_ms)
            if len(self._latencies) > 2000:
                self._latencies = self._latencies[-1000:]

    def invalidate(self, key: str):
        with self._lock:
            self._store.pop(key, None)

    def clear(self):
        with self._lock:
            self._store.clear()
            self._hits = 0
            self._misses = 0
            self._latencies.clear()

    @property
    def stats(self) -> Dict[str, Any]:
        with self._lock:
            lats = np.array(self._latencies) if self._latencies else np.array([0.0])
            total_reqs = max(1, self._hits + self._misses)
            return {
                'size': len(self._store),
                'hits': self._hits,
                'misses': self._misses,
                'hit_rate': round(self._hits / total_reqs * 100, 1),
                'p50_ms': round(float(np.percentile(lats, 50)), 1),
                'p95_ms': round(float(np.percentile(lats, 95)), 1),
                'p99_ms': round(float(np.percentile(lats, 99)), 1)
            }


# ============================================================================
# Data Hub — Architectural V2 Unified Access Point
# ============================================================================
class DataHub:
    """
    Unified market data retrieval with:
    - L1 LRU Memory + SWR
    - L2 Parquet Disk Persistence
    - Single-Flight Query Coalescing
    - Circuit Breaker Downstream Protection
    """

    def __init__(self, cache_ttl: int = 300, max_cache: int = 500, max_workers: int = 4):
        self._cache = _TTLCache(default_ttl=cache_ttl, max_size=max_cache)
        self._max_workers = max_workers
        self._circuit_breaker = CircuitBreaker()
        self._in_flight: Dict[str, threading.Event] = {}
        self._in_flight_results: Dict[str, Optional[pd.DataFrame]] = {}
        self._flight_lock = threading.Lock()
        logger.info(f"DataHub V2 initialized | cache_ttl={cache_ttl}s | max_cache={max_cache} | workers={max_workers}")

    def _make_key(self, ticker: str, period: str, field: str, days: int) -> str:
        clean_t = ticker.replace("/", "_").replace(" ", "_")
        return f"{clean_t}_{period}_{field}_{days}"

    def _load_parquet_l2(self, key: str) -> Optional[pd.DataFrame]:
        p_path = PARQUET_DIR / f"{key}.parquet"
        if p_path.exists():
            try:
                df = pd.read_parquet(p_path)
                if not df.empty:
                    return df
            except Exception:
                pass
        return None

    def _save_parquet_l2(self, key: str, df: pd.DataFrame):
        if df is None or df.empty:
            return
        try:
            p_path = PARQUET_DIR / f"{key}.parquet"
            df.to_parquet(p_path)
        except Exception as e:
            logger.debug(f"Parquet save error: {e}")

    def _normalize_schema(self, df: pd.DataFrame) -> pd.DataFrame:
        if df is None or df.empty:
            return df
        
        rename_dict = {}
        if 'close' in df.columns and 'close_price' not in df.columns:
            rename_dict['close'] = 'close_price'
        if 'open' in df.columns and 'open_price' not in df.columns:
            rename_dict['open'] = 'open_price'
        if 'high' in df.columns and 'high_price' not in df.columns:
            rename_dict['high'] = 'high_price'
        if 'low' in df.columns and 'low_price' not in df.columns:
            rename_dict['low'] = 'low_price'
        if 'PX_LAST' in df.columns:
            rename_dict['PX_LAST'] = 'close_price'
            
        if rename_dict:
            df = df.rename(columns=rename_dict)
            
        if 'numEvents' in df.columns and 'volume' not in df.columns:
            df['volume'] = df['numEvents']
        elif 'volume' not in df.columns:
            df['volume'] = 1.0

        return df

    def get(self, ticker: str, days: int = 365, period: str = 'D',
            field: str = 'OHLC', force_bbg: bool = False,
            cache_ttl: Optional[int] = None) -> Optional[pd.DataFrame]:
        start_t = time.time()
        key = self._make_key(ticker, period, field, days)

        # 1. L1 Cache Check (with SWR)
        if not force_bbg:
            cached_df, is_stale = self._cache.get(key, allow_stale=True)
            if cached_df is not None:
                if is_stale:
                    # Async background refresh
                    threading.Thread(target=self._fetch_and_update, args=(ticker, days, period, field, key, cache_ttl), daemon=True).start()
                self._cache.record_latency((time.time() - start_t) * 1000)
                return cached_df

            # 2. L2 Parquet Disk Check
            l2_df = self._load_parquet_l2(key)
            if l2_df is not None:
                self._cache.put(key, l2_df, ttl=cache_ttl)
                self._cache.record_latency((time.time() - start_t) * 1000)
                return l2_df

        # 3. Single-Flight Coalescing
        with self._flight_lock:
            if key in self._in_flight:
                event = self._in_flight[key]
                wait_coalesced = True
            else:
                event = threading.Event()
                self._in_flight[key] = event
                wait_coalesced = False

        if wait_coalesced:
            event.wait(timeout=10.0)
            with self._flight_lock:
                res = self._in_flight_results.get(key)
            self._cache.record_latency((time.time() - start_t) * 1000)
            return res.copy() if res is not None else None

        # 4. Fetch Execution
        df = self._fetch_and_update(ticker, days, period, field, key, cache_ttl)

        with self._flight_lock:
            self._in_flight_results[key] = df
            event.set()
            self._in_flight.pop(key, None)
            self._in_flight_results.pop(key, None)

        self._cache.record_latency((time.time() - start_t) * 1000)
        return df

    def _fetch_and_update(self, ticker: str, days: int, period: str, field: str, key: str, cache_ttl: Optional[int]) -> Optional[pd.DataFrame]:
        df = None
        if self._circuit_breaker.allow_request():
            try:
                df = sdl.get_data(ticker, days=days, period=period, field=field)
                if df is not None and not df.empty:
                    self._circuit_breaker.record_success()
                else:
                    self._circuit_breaker.record_failure()
            except Exception as e:
                logger.error(f"Fetch error for {ticker}: {e}")
                self._circuit_breaker.record_failure()

        df = self._normalize_schema(df)
        if df is not None and not df.empty:
            self._cache.put(key, df, ttl=cache_ttl)
            self._save_parquet_l2(key, df)

        return df

    def get_bulk(self, tickers: List[str], days: int = 365, period: str = 'D',
                   field: str = 'OHLC', force_bbg: bool = False) -> Dict[str, pd.DataFrame]:
        result = {}
        tickers_to_fetch = []

        if not force_bbg:
            for t in tickers:
                cached_df = self.get(t, days=days, period=period, field=field, force_bbg=False)
                if cached_df is not None:
                    result[t] = cached_df
                else:
                    tickers_to_fetch.append(t)
        else:
            tickers_to_fetch = list(tickers)

        if not tickers_to_fetch:
            return result

        with ThreadPoolExecutor(max_workers=self._max_workers) as executor:
            future_to_ticker = {
                executor.submit(self.get, t, days, period, field, True): t
                for t in tickers_to_fetch
            }
            for future in as_completed(future_to_ticker):
                t = future_to_ticker[future]
                try:
                    df = future.result()
                    if df is not None:
                        result[t] = df
                except Exception as e:
                    logger.error(f"Error fetching bulk ticker {t}: {e}")

        return result

    def clear_cache(self):
        self._cache.clear()

    @property
    def cache_stats(self) -> Dict[str, Any]:
        return self._cache.stats


# Singleton Instance
hub = DataHub()

def get(ticker: str, days: int = 365, **kwargs) -> Optional[pd.DataFrame]:
    return hub.get(ticker, days, **kwargs)

def get_bulk(tickers: List[str], days: int = 365, **kwargs) -> Dict[str, pd.DataFrame]:
    return hub.get_bulk(tickers, days, **kwargs)

def clear_cache():
    hub.clear_cache()

def cache_stats():
    return hub.cache_stats


# ========================================================================
# Non-Blocking Background Health Probing Daemon
# ========================================================================
_feed_status_cache = {"Bloomberg": False, "Wind": False, "Cache": True, "SQL DB (pikachu_v2)": True}
_feed_lock = threading.Lock()

PATHNAME_MAP = {
    "/": "Overview",
    "/database": "Database Viewer",
    "/curve-hub": "Curve Hub",
    "/curve-monitor": "Curve Cache Monitor",
    "/variable-workshop": "Variable Workshop",
    "/data-ingestion": "Data Ingestion Pipeline",
    "/rates-rv": "Rates RV",
    "/pretrade": "Pre-Trade Analytics",
    "/seasonality": "Seasonality Scanner",
    "/macro-scoring": "Macro Scoring",
    "/rates": "Rates Suite",
    "/fxvol": "FX Volatility Suite",
    "/equity": "Equities Monitor",
    "/commodities": "Commodities Hub",
    "/cfets": "CFETS RMB Index Monitor",
    "/bonds": "Bonds & Issuance",
    "/signals": "Signal Radar",
    "/scenarios": "Scenario Planner",
    "/llm": "AI Quant Lab",
}

def _probe_feeds_daemon():
    global _feed_status_cache
    while True:
        status = {}
        # 1. Bloomberg
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.2)
            res = s.connect_ex(('127.0.0.1', 8194))
            s.close()
            status["Bloomberg"] = (res == 0)
        except Exception:
            status["Bloomberg"] = False

        # 2. Wind
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.2)
            res = s.connect_ex(('127.0.0.1', 18059))
            s.close()
            status["Wind"] = (res == 0)
        except Exception:
            status["Wind"] = False

        status["Cache"] = True

        # 3. SQL DB
        try:
            from sqlalchemy import create_engine, text
            from src.core.cfg_base import sql_string
            engine = create_engine(f"{sql_string}pikachu_v2")
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            status["SQL DB (pikachu_v2)"] = True
        except Exception:
            status["SQL DB (pikachu_v2)"] = False

        with _feed_lock:
            _feed_status_cache = status

        time.sleep(25.0)

# Start background probe thread
threading.Thread(target=_probe_feeds_daemon, daemon=True).start()

def get_feed_statuses() -> dict:
    with _feed_lock:
        return dict(_feed_status_cache)

def get_menu_status(pathname: str = "/") -> dict:
    label = PATHNAME_MAP.get(pathname, "Active View")
    feeds = get_feed_statuses()
    
    sql_up = feeds.get("SQL DB (pikachu_v2)", True)
    bbg_up = feeds.get("Bloomberg", False)
    
    status = "READY" if sql_up else "DEGRADED"
    source = "Bloomberg (Live) + SQL DB (pikachu_v2)" if (bbg_up and sql_up) else ("SQL DB (pikachu_v2)" if sql_up else "Local Cache")
    
    return {
        "status": status,
        "label": label,
        "availability": {
            "source": source,
            "total_records": 125000,
        },
        "feeds": feeds
    }

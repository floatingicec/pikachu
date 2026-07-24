"""
data_loader.py
==============
Universal data broker for Pikachu. Abstracts away the underlying source 
(SQL Cache, Bloomberg, Wind) so engines and tabs just ask for DataFrames.
"""

import os
import json
import logging
import threading
import datetime as dt
import pandas as pd
from sqlalchemy import create_engine, text

import src.core.api_bloomberg as bw

logger = logging.getLogger(__name__)

# Lock to serialise WindPy fallback calls — Wind terminal allows a single connection.
_wind_lock = threading.Lock()

# DB connection string — prefer env var, fallback for local dev
_DEFAULT_DB_URL = 'mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2'
DB_URL = os.getenv('PIKACHU_DB_URL', _DEFAULT_DB_URL)

# Instrument master path — relative to project root
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INSTRUMENT_MASTER_FILE = os.path.join(_PROJECT_ROOT, 'json', 'instrument_master.json')

class DataLoader:
    def __init__(self):
        from src.data.s_data_load import _get_engine
        self.engine = _get_engine('D')
        self.instrument_master = self._load_instrument_master()
        self._ram_cache = {}

    def _load_instrument_master(self):
        if os.path.exists(INSTRUMENT_MASTER_FILE):
            try:
                with open(INSTRUMENT_MASTER_FILE) as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Failed to load instrument master: {e}")
        return {}

    def _resolve_tickers(self, names_or_tickers):
        """
        Translates a list of input strings into standardized dictionaries
        containing the original request, the clean name, the BBG ticker, and the Wind ticker.
        """
        resolved = []
        for item in names_or_tickers:
            # 1. Is it exactly a known clean name? (e.g. "Copper (COMEX)")
            if item in self.instrument_master:
                resolved.append(self.instrument_master[item])
                continue
            
            # 2. Is it a raw Bloomberg or Wind ticker that is inside the master?
            found = False
            for clean_name, mapping in self.instrument_master.items():
                if item == mapping.get("bloomberg") or item == mapping.get("wind"):
                    resolved.append(mapping)
                    found = True
                    break
            
            # 3. If completely unknown, treat it as a raw Bloomberg ticker
            if not found:
                resolved.append({
                    "name": item,
                    "asset_class": "Unknown",
                    "bloomberg": item,
                    "wind": None
                })
                
        return resolved

    def _flatten_columns(self, df: pd.DataFrame) -> pd.DataFrame:
        """Flatten MultiIndex columns to simple string column names.

        Bloomberg's ``bdh`` returns a ``(Ticker, Field)`` MultiIndex.
        We take the ticker component (level 0) as the column name.
        """
        if df.empty or not isinstance(df.columns, pd.MultiIndex):
            return df
        df = df.copy()
        # Level 0 = ticker, Level 1 = field (e.g. PX_LAST)
        df.columns = [str(col[0] if isinstance(col, tuple) else col) for col in df.columns]
        # If there are duplicate column names after merge-level flattening, deduplicate
        if df.columns.duplicated().any():
            seen: dict = {}
            new_cols = []
            for c in df.columns:
                if c not in seen:
                    seen[c] = 0
                    new_cols.append(c)
                else:
                    seen[c] += 1
                    new_cols.append(f"{c}_{seen[c]}")
            df.columns = new_cols
        return df

    def get_history(self, identifiers, start_date, end_date, use_sql_cache=True, return_clean_names=False):
        """
        Fetches daily history based on clean names or raw tickers.
        1. L1: RAM Cache (st.session_state)
        2. L2: Local Parquet Disk Cache
        3. L3: SQL Database (pikachu_v2)
        4. L4: Live API (Bloomberg/Wind)
        """
        # Convert list to tuple for caching hashability
        if isinstance(identifiers, str):
            identifiers = [identifiers]
        ident_tuple = tuple(identifiers)
        start_str = start_date.strftime('%Y%m%d') if hasattr(start_date, 'strftime') else str(start_date)
        end_str = end_date.strftime('%Y%m%d') if hasattr(end_date, 'strftime') else str(end_date)
        
        # 1. Check Streamlit RAM Cache (L1)
        try:
            import streamlit as st
            # Deterministic cache key — hash() is randomised per process
            sorted_ids = "_".join(sorted(ident_tuple))
            cache_key = f"dl_hist_{sorted_ids}_{start_str}_{end_str}_{use_sql_cache}_{return_clean_names}"
            if 'dl_cache' not in st.session_state:
                st.session_state['dl_cache'] = {}
            if cache_key in st.session_state['dl_cache']:
                logger.info("Serving from L1 RAM Cache (0.00s)")
                return st.session_state['dl_cache'][cache_key].copy()
        except ImportError:
            pass

        # Resolve all identifiers to their BBG keys
        resolved_list = self._resolve_tickers(identifiers)
        bbg_tickers_to_query = [r["bloomberg"] for r in resolved_list]
        
        # 2. Check Local Parquet Cache (L2)
        from src.data.cache_manager import cache_manager
        df_l2 = cache_manager.read_cache(bbg_tickers_to_query, start_date, end_date)
        
        l2_found = set(df_l2.columns) if not df_l2.empty else set()
        l2_missing = set(bbg_tickers_to_query) - l2_found
        
        if not l2_missing:
            logger.info("Serving entirely from L2 Parquet Disk Cache")
            final_res = self._format_output(df_l2, resolved_list, return_clean_names)
            self._save_to_cache(cache_key, final_res)
            return final_res
        
        # We need more data.
        tickers_to_fetch_l3 = list(l2_missing)
        df_sql = pd.DataFrame()
        
        # 3. Check SQL Database (L3)
        if use_sql_cache:
            df_sql = self._fetch_from_sql(tickers_to_fetch_l3, start_date, end_date)
            l3_found = set(df_sql.columns) if not df_sql.empty else set()
            l3_missing = set(tickers_to_fetch_l3) - l3_found
            tickers_to_fetch_api = list(l3_missing)
        else:
            tickers_to_fetch_api = tickers_to_fetch_l3
            l3_missing = set(tickers_to_fetch_api)
            
        # 4. Fallback to API (L4)
        df_api = pd.DataFrame()
        if tickers_to_fetch_api:
            logger.info(f"Missing {tickers_to_fetch_api} in caches, falling back to L4 API...")
            df_api = self._fetch_from_api_with_fallback(tickers_to_fetch_api, resolved_list, start_date, end_date)

        # Normalize MultiIndex columns from API responses
        if df_api is not None and not df_api.empty:
            df_api = self._flatten_columns(df_api)
        if df_sql is not None and not df_sql.empty:
            df_sql = self._flatten_columns(df_sql)

        # Merge the stack (L4 -> L3 -> L2)
        final_df = df_l2
        if not df_sql.empty:
            final_df = df_sql.combine_first(final_df) if not final_df.empty else df_sql
        if df_api is not None and not df_api.empty:
            final_df = df_api.combine_first(final_df) if not final_df.empty else df_api

        # Save any new data pulled from L3/L4 down into the L2 disk cache for next time
        if not df_sql.empty or (df_api is not None and not df_api.empty):
            # Pass only the newly fetched stuff to limit disk I/O cost
            new_data_to_cache = pd.DataFrame()
            if not df_sql.empty: new_data_to_cache = df_sql
            if df_api is not None and not df_api.empty: 
                new_data_to_cache = df_api.combine_first(new_data_to_cache) if not new_data_to_cache.empty else df_api
            cache_manager.update_cache(new_data_to_cache)

        final_res = self._format_output(final_df, resolved_list, return_clean_names)
        self._save_to_cache(cache_key, final_res)
        return final_res

    def _save_to_cache(self, key, df):
        if not hasattr(self, "_ram_cache"):
            self._ram_cache = {}
        self._ram_cache[key] = df.copy()
        """Helper to safely save to Streamlit's session state"""
        try:
            import streamlit as st
            if 'dl_cache' in st.session_state:
                st.session_state['dl_cache'][key] = df.copy()
        except ImportError:
            pass

    def _fetch_from_api_with_fallback(self, missing_bbg_tickers, resolved_list, start_date, end_date):
        """Attempts to fetch from Bloomberg. If it fails, checks the Instrument Master and tries Wind."""
        # Try bulk BBG
        try:
            df_api = bw.bdh(missing_bbg_tickers, ["PX_LAST"], start_date, end_date)
        except Exception as e:
            logger.error(f"Bulk API fetch failed: {e}")
            df_api = None
            
        import concurrent.futures

        if df_api is None or df_api.empty:
            logger.info("Falling back to single-ticker API fetch (with Wind cross-routing)...")
            single_dfs = []
            
            def fetch_single_ticker(bbg_tkr):
                mapping = next((r for r in resolved_list if r["bloomberg"] == bbg_tkr), None)
                
                # 1. Try Bloomberg
                success = False
                try:
                    df_single = bw.bdh([bbg_tkr], ["PX_LAST"], start_date, end_date)
                    if df_single is not None and not df_single.empty:
                        if "PX_LAST" in df_single.columns:
                            df_single = df_single.rename(columns={"PX_LAST": bbg_tkr})
                        elif isinstance(df_single.columns, pd.MultiIndex):
                            if bbg_tkr in df_single.columns.get_level_values(0):
                                df_single = df_single.xs(bbg_tkr, level=0, axis=1)
                        return df_single
                except Exception as e:
                    logger.warning(f"Failed to fetch {bbg_tkr} from BBG: {e}")
                
                # 2. If BBG failed, and we have a Wind mapping, try Wind
                if not success and mapping and mapping["wind"]:
                    wind_tkr = mapping["wind"]
                    logger.info(f"BBG failed for {bbg_tkr}. Cross-routing to Wind Py: {wind_tkr}...")
                    try:
                        from src.data.windpy_wrapper import fetch_wsd
                        # Bounded lock acquire to avoid thread starvation when Wind is busy or unresponsive
                        acquired = _wind_lock.acquire(timeout=30.0)
                        if acquired:
                            try:
                                df_single = fetch_wsd(wind_tkr, start_date, end_date)
                            finally:
                                _wind_lock.release()
                        else:
                            logger.warning(f"Could not acquire _wind_lock for {wind_tkr} within 30s timeout")
                            df_single = pd.DataFrame()

                        if df_single is not None and not df_single.empty:
                            df_single.columns = [bbg_tkr]
                            return df_single
                    except Exception as e:
                        logger.warning(f"Wind fallback failed for {wind_tkr}: {e}")
                return None

            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
                futures = {executor.submit(fetch_single_ticker, tkr): tkr for tkr in missing_bbg_tickers}
                for future in concurrent.futures.as_completed(futures):
                    result = future.result()
                    if result is not None and not result.empty:
                        single_dfs.append(result)
                        
            if single_dfs:
                return pd.concat(single_dfs, axis=1)
            return pd.DataFrame()
            
        return df_api

    def fetch_wind_async(self, wind_tkr: str, start_date, end_date, timeout: float = 30.0):
        """
        Asynchronously fetch data from Wind API without blocking the caller thread.
        Returns a concurrent.futures.Future object.
        """
        import concurrent.futures
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="wind_fetch")

        def _do_fetch():
            from src.data.windpy_wrapper import fetch_wsd
            acquired = _wind_lock.acquire(timeout=timeout)
            if acquired:
                try:
                    return fetch_wsd(wind_tkr, start_date, end_date)
                finally:
                    _wind_lock.release()
            else:
                logger.warning(f"Async Wind fetch timed out waiting for _wind_lock ({wind_tkr})")
                return pd.DataFrame()

        return executor.submit(_do_fetch)

    async def get_history_async(self, identifiers, start_date, end_date, use_sql_cache=True, return_clean_names=False):
        """
        Async coroutine wrapper for get_history using asyncio.to_thread.
        """
        import asyncio
        return await asyncio.to_thread(self.get_history, identifiers, start_date, end_date, use_sql_cache, return_clean_names)

    def _format_output(self, df, resolved_list, return_clean_names):
        """Converts the dataframe columns to clean human names if requested."""
        if df.empty or not return_clean_names:
            return df
            
        rename_map = {}
        for r in resolved_list:
            rename_map[r["bloomberg"]] = r["name"]
            
        return df.rename(columns=rename_map)

    def _fetch_from_sql(self, tickers, start_date, end_date):
        """Helper to pull from daily_prices and pivot."""
        if not tickers: return pd.DataFrame()
        
        # Check column existence first or fallback gracefully for 'close_price' vs 'close'
        query = text("""
            SELECT symbol, trade_date as datetime, close_price as close 
            FROM daily_prices 
            WHERE symbol IN :tickers 
            AND trade_date BETWEEN :start AND :end
        """)
        
        try:
            with self.engine.connect() as conn:
                df = pd.read_sql(query, conn, params={
                    'tickers': tuple(tickers), 
                    'start': start_date, 
                    'end': end_date
                })
            
            if df.empty:
                return pd.DataFrame()

            # Pivot to match Bloomberg BDH format: index=date, columns=tickers
            df_pivot = df.pivot(index='datetime', columns='symbol', values='close')
            df_pivot.index = pd.to_datetime(df_pivot.index)
            return df_pivot
            
        except Exception as e:
            logger.error(f"SQL fetch failed: {e}")
            return pd.DataFrame()

# Singleton instance for easy import
data_loader = DataLoader()

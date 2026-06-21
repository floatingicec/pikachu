"""
cache_manager.py
================
L2 Local File Cache using Parquet. Provides lightning-fast disk reads 
to prevent constantly hitting the SQL DB or Bloomberg API.
Uses threading locks to prevent file corruption if multiple tabs read/write at once.
"""

import os
import pandas as pd
import threading
import logging
import datetime as dt
import duckdb
from pathlib import Path

logger = logging.getLogger(__name__)

# Use relative pathing to support the network share correctly
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CACHE_DIR = PROJECT_ROOT / "cache" / "tickers"

# Ensure thread-safe reads and writes
_file_lock = threading.Lock()

class CacheManager:
    def __init__(self):
        if not os.path.exists(CACHE_DIR):
            os.makedirs(CACHE_DIR, exist_ok=True)

    def read_cache(self, tickers, start_date, end_date):
        """Read requested tickers from partitioned local Parquet files using DuckDB."""
        if not tickers:
            return pd.DataFrame()
            
        try:
            start_str = pd.to_datetime(start_date).strftime('%Y-%m-%d')
            end_str = pd.to_datetime(end_date).strftime('%Y-%m-%d')
            
            result_df = pd.DataFrame()
            
            with _file_lock:
                for ticker in tickers:
                    # Clean ticker name for file system
                    safe_ticker = str(ticker).replace("/", "_").replace("\\", "_").replace(":", "_")
                    file_path = os.path.join(CACHE_DIR, f"{safe_ticker}.parquet")
                    
                    if os.path.exists(file_path):
                        # Use DuckDB to natively query the parquet file, filtering by date instantly
                        # Use parameterised query to prevent SQL injection
                        try:
                            df_ticker = duckdb.query("""
                                SELECT * FROM read_parquet(?)
                                WHERE datetime >= ? AND datetime <= ?
                                ORDER BY datetime
                            """, params=[file_path, start_str, end_str]).df()
                            
                            if not df_ticker.empty:
                                # Set datetime index
                                df_ticker.set_index('datetime', inplace=True)
                                
                                # Combine with main result
                                if result_df.empty:
                                    result_df = df_ticker
                                else:
                                    result_df = result_df.join(df_ticker, how='outer')
                        except Exception as inner_e:
                            logger.debug(f"DuckDB failed to read {file_path}: {inner_e}")
                            
            return result_df
            
        except Exception as e:
            logger.warning(f"Failed to read L2 partitioned Parquet cache: {e}")
            return pd.DataFrame()

    def update_cache(self, new_data: pd.DataFrame):
        """Update individual Parquet files per ticker."""
        if new_data is None or new_data.empty:
            return

        # Defensive: flatten MultiIndex columns so we never write tuple filenames
        if isinstance(new_data.columns, pd.MultiIndex):
            new_data = new_data.copy()
            new_data.columns = [str(col[-1] if isinstance(col, tuple) else col) for col in new_data.columns]

        try:
            # Ensure the index is datetime and named 'datetime'
            if not isinstance(new_data.index, pd.DatetimeIndex):
                new_data.index = pd.to_datetime(new_data.index)
            if new_data.index.name != 'datetime':
                new_data.index.name = 'datetime'

            with _file_lock:
                for ticker in new_data.columns:
                    # Extract the single ticker series, drop NaNs to save space
                    ticker_series = new_data[[ticker]].dropna()
                    
                    if ticker_series.empty:
                        continue
                        
                    safe_ticker = str(ticker).replace("/", "_").replace("\\", "_").replace(":", "_")
                    file_path = os.path.join(CACHE_DIR, f"{safe_ticker}.parquet")
                    
                    if os.path.exists(file_path):
                        # Read existing, combine, and overwrite (append-only logic can be complex with pure pandas/parquet)
                        old_data = pd.read_parquet(file_path)
                        merged = ticker_series.combine_first(old_data)
                        merged.to_parquet(file_path)
                    else:
                        ticker_series.to_parquet(file_path)
                        
            logger.info(f"L2 Partitioned Parquet Cache updated for {len(new_data.columns)} tickers.")
        except Exception as e:
            logger.error(f"Failed to write to L2 partitioned Parquet cache: {e}")

# Singleton instance
cache_manager = CacheManager()

# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional
import pandas as pd
import duckdb

from src.core.config import DB_DIR, PROJECT_ROOT

logger = logging.getLogger(__name__)

KOREA_FLOWS_DB = DB_DIR / 'korea_flows.duckdb'

import threading

_duckdb_lock = threading.RLock()
_shared_conn: duckdb.DuckDBPyConnection | None = None

def get_duckdb_connection(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Return a process-wide shared connection with uniform configuration."""
    global _shared_conn
    with _duckdb_lock:
        if _shared_conn is None:
            if read_only:
                if KOREA_FLOWS_DB.exists():
                    return duckdb.connect(str(KOREA_FLOWS_DB), read_only=True)
                raise FileNotFoundError(f"Database {KOREA_FLOWS_DB} does not exist for read_only connection")
            DB_DIR.mkdir(parents=True, exist_ok=True)
            _shared_conn = duckdb.connect(str(KOREA_FLOWS_DB), read_only=False)
        return _shared_conn.cursor()

def _get_conn(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    return get_duckdb_connection(read_only=read_only)

def upsert_data(source: str, category: str, df: pd.DataFrame) -> None:
    """
    Write DataFrame with as_of_timestamp.
    Performs deduplication by removing existing rows that overlap the new data's date range.
    """
    if df.empty:
        return

    # Avoid mutating the caller's DataFrame
    df = df.copy()
    if 'as_of_timestamp' not in df.columns:
        df['as_of_timestamp'] = datetime.now()
        
    table_name = f"{source}_{category}"
    conn = _get_conn(read_only=False)
    try:
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {table_name} AS 
            SELECT * FROM df WHERE 1=0
        """)
        
        # Deduplicate: find the date column and delete overlapping rows
        columns = {row[0] for row in conn.execute(f"DESCRIBE {table_name}").fetchall()}
        date_column = "date" if "date" in columns else "trade_date" if "trade_date" in columns else None
        if date_column:
            # Determine date range from the incoming DataFrame
            df_date_col = "date" if "date" in df.columns else "trade_date" if "trade_date" in df.columns else None
            if df_date_col:
                min_date = pd.to_datetime(df[df_date_col], errors='coerce').min()
                max_date = pd.to_datetime(df[df_date_col], errors='coerce').max()
                if pd.notna(min_date) and pd.notna(max_date):
                    conn.execute(
                        f"DELETE FROM {table_name} WHERE CAST({date_column} AS DATE) >= ? AND CAST({date_column} AS DATE) <= ?",
                        [min_date.strftime('%Y-%m-%d'), max_date.strftime('%Y-%m-%d')]
                    )

        conn.register('df_view', df)
        conn.execute(f"INSERT INTO {table_name} SELECT * FROM df_view")
    except Exception as e:
        logger.error(f"Failed to upsert data to {table_name}: {e}")
    finally:
        conn.close()

def read_data(source: str, category: str, start_date: str, end_date: str) -> pd.DataFrame:
    """
    Read from cache.
    """
    table_name = f"{source}_{category}"
    conn = _get_conn(read_only=True)
    try:
        # Check if table exists
        tables = conn.execute("SHOW TABLES").fetchall()
        if table_name not in [t[0] for t in tables]:
            return pd.DataFrame()
            
        columns = {row[0] for row in conn.execute(f"DESCRIBE {table_name}").fetchall()}
        date_column = "date" if "date" in columns else "trade_date" if "trade_date" in columns else None
        if date_column is None:
            logger.warning("Cache table %s has no date column", table_name)
            return pd.DataFrame()
        query = f"SELECT * FROM {table_name} WHERE CAST({date_column} AS DATE) >= ? AND CAST({date_column} AS DATE) <= ?"
        df = conn.execute(query, [str(start_date), str(end_date)]).df()
        return df
    except Exception as e:
        logger.error(f"Failed to read data from {table_name}: {e}")
        return pd.DataFrame()
    finally:
        conn.close()

def get_latest_as_of(source: str) -> Optional[datetime]:
    """
    Return the most recent as_of timestamp for a source.
    """
    conn = _get_conn(read_only=True)
    try:
        tables = conn.execute("SHOW TABLES").fetchall()
        latest = None
        for t in tables:
            table_name = t[0]
            if table_name.startswith(f"{source}_"):
                cols = {row[0] for row in conn.execute(f"DESCRIBE {table_name}").fetchall()}
                if "as_of_timestamp" in cols:
                    res = conn.execute(f"SELECT MAX(as_of_timestamp) FROM {table_name}").fetchone()
                    if res and res[0]:
                        dt = pd.to_datetime(res[0]).to_pydatetime()
                        if not latest or dt > latest:
                            latest = dt
                elif any(c in cols for c in ("date", "trade_date", "report_date")):
                    dcol = next(c for c in ("date", "trade_date", "report_date") if c in cols)
                    res = conn.execute(f"SELECT MAX({dcol}) FROM {table_name}").fetchone()
                    if res and res[0]:
                        dt = pd.to_datetime(res[0]).to_pydatetime()
                        if not latest or dt > latest:
                            latest = dt
        return latest
    except Exception as e:
        logger.error(f"Failed to get latest as_of for {source}: {e}")
        return None
    finally:
        conn.close()

def is_stale(source: str) -> bool:
    """
    Check against release schedule.
    """
    from .models import get_staleness
    latest = get_latest_as_of(source)
    if not latest:
        return True
        
    config_path = PROJECT_ROOT / "config" / "data" / "korea_flows.json"
    return get_staleness(source, latest, str(config_path))

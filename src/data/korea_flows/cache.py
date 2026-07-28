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

def _get_conn() -> duckdb.DuckDBPyConnection:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(KOREA_FLOWS_DB))
    return conn

def upsert_data(source: str, category: str, df: pd.DataFrame) -> None:
    """
    Write DataFrame with as_of_timestamp.
    """
    if df.empty:
        return
        
    if 'as_of_timestamp' not in df.columns:
        df['as_of_timestamp'] = datetime.now()
        
    table_name = f"{source}_{category}"
    conn = _get_conn()
    try:
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {table_name} AS 
            SELECT * FROM df WHERE 1=0
        """)
        
        # Simple insert for now, ideally would do an upsert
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
    conn = _get_conn()
    try:
        # Check if table exists
        tables = conn.execute("SHOW TABLES").fetchall()
        if table_name not in [t[0] for t in tables]:
            return pd.DataFrame()
            
        query = f"""
            SELECT * FROM {table_name} 
            WHERE date >= '{start_date}' AND date <= '{end_date}'
        """
        df = conn.execute(query).df()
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
    conn = _get_conn()
    try:
        tables = conn.execute("SHOW TABLES").fetchall()
        latest = None
        for t in tables:
            table_name = t[0]
            if table_name.startswith(f"{source}_"):
                res = conn.execute(f"SELECT MAX(as_of_timestamp) FROM {table_name}").fetchone()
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

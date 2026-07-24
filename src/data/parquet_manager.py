import os
import re
import pandas as pd
import logging
from sqlalchemy import text
from src.core.db_pool import get_pooled_engine

logger = logging.getLogger(__name__)

from src.core.config import PARQUET_DIR as _PARQUET_DIR

PARQUET_DIR = str(_PARQUET_DIR)


def validate_identifier(name: str) -> str:
    """Validate SQL identifier (table/column name) against allowed character pattern."""
    if not isinstance(name, str) or not re.match(r'^[a-zA-Z0-9_\.]+$', name):
        raise ValueError(f"Invalid identifier name: {name}")
    return name


def init_parquet_dir():
    if not os.path.exists(PARQUET_DIR):
        os.makedirs(PARQUET_DIR)

def get_parquet_path(table_name: str) -> str:
    return os.path.join(PARQUET_DIR, f"{table_name}.parquet")

def dump_table_to_parquet(db_name: str, table_name: str) -> bool:
    """
    Dumps a full database table to a local Parquet file for blazing fast cached reads.
    Should be scheduled to run after daily market closes.
    """
    init_parquet_dir()
    engine = get_pooled_engine(db_name)
    
    try:
        clean_table = validate_identifier(table_name)
        query = text(f"SELECT * FROM `{clean_table}`")
        with engine.connect() as conn:
            res = conn.execute(query)
            df = pd.DataFrame(res.fetchall(), columns=res.keys())
            
        if df.empty:
            logger.warning(f"[parquet_manager] Table {table_name} is empty, skipping parquet dump.")
            return False
            
        # Ensure datetime column is properly typed
        if 'datetime' in df.columns:
            df['datetime'] = pd.to_datetime(df['datetime'])
            
        out_path = get_parquet_path(table_name)
        df.to_parquet(out_path, engine='pyarrow', compression='snappy', index=False)
        logger.info(f"[parquet_manager] Successfully dumped {len(df)} rows from {table_name} to {out_path}")
        return True
    except Exception as e:
        logger.error(f"[parquet_manager] Failed to dump {table_name} to parquet: {e}")
        return False

def load_sql_from_parquet(table_name: str, symbol: str, start_date, end_date) -> pd.DataFrame:
    """
    Attempts to serve a query from the local Parquet cache before hitting the database.
    """
    p_path = get_parquet_path(table_name)
    if not os.path.exists(p_path):
        return None
        
    try:
        # We can use Pandas to read the entire parquet or DuckDB to query it without loading everything into memory.
        # Since parquet is columnar, DuckDB is incredibly fast for filtering specific symbols.
        import duckdb
        try:
            sample_cols = list(duckdb.execute("SELECT * FROM read_parquet(?) LIMIT 1", [p_path]).fetchdf().columns)
            raw_date_col = 'trade_date' if 'trade_date' in sample_cols else ('datetime' if 'datetime' in sample_cols else sample_cols[0])
        except Exception:
            raw_date_col = 'datetime'
        
        clean_date_col = validate_identifier(raw_date_col)
        query = f'SELECT * FROM read_parquet(?) WHERE symbol = ? AND "{clean_date_col}" >= ? AND "{clean_date_col}" <= ?'
        
        df = duckdb.execute(query, [p_path, symbol, start_date, end_date]).fetchdf()
        
        if not df.empty:
            logger.info(f"[parquet_manager] Cache HIT for {symbol} in {table_name}. Returning {len(df)} rows.")
            return df
        return None
    except Exception as e:
        logger.error(f"[parquet_manager] Failed to read from parquet cache: {e}")
        return None

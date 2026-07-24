import os
import threading
from sqlalchemy import create_engine
import logging

logger = logging.getLogger(__name__)

# Global dictionary to hold engine singletons securely across threads
_engine_pool = {}
_pool_lock = threading.Lock()

def get_duckdb(read_only: bool = True):
    import duckdb
    from src.core.config import RISKV_DUCKDB_PATH
    return duckdb.connect(str(RISKV_DUCKDB_PATH), read_only=read_only)

def get_pooled_engine(db_name: str, conn_type: str = 'maria', pool_size: int = 5, max_overflow: int = 10, pool_recycle: int = 3600):
    """
    Returns a connection-pooled SQLAlchemy engine.
    Ensures that engines are not recreated continuously (which drops the QueuePool).
    """
    from src.core.cfg_base import sql_maria, sql_string, sql_fast

    if conn_type == 'custom' or any(db_name.startswith(p) for p in ('mysql://', 'mysql+pymysql://', 'mariadb', 'postgresql', 'sqlite')):
        conn_str = db_name
        cache_key = f"custom_{db_name}"
    elif conn_type == 'maria':
        conn_str = f"{sql_maria}{db_name}"
        cache_key = f"{conn_type}_{db_name}"
    elif conn_type == 'string':
        conn_str = f"{sql_string}{db_name}"
        cache_key = f"{conn_type}_{db_name}"
    else:
        conn_str = f"{sql_fast}{db_name}"
        cache_key = f"{conn_type}_{db_name}"

    with _pool_lock:
        if cache_key not in _engine_pool:
            logger.info(f"[db_pool] Creating persistent engine pool for {cache_key}")
            try:
                _engine_pool[cache_key] = create_engine(
                    conn_str,
                    echo=False,
                    pool_size=pool_size,
                    max_overflow=max_overflow,
                    pool_recycle=pool_recycle,
                    pool_pre_ping=True
                )
            except (ImportError, ModuleNotFoundError) as e:
                logger.warning(f"[db_pool] Driver import failed for {conn_str}: {e}. Falling back to pymysql/sqlite.")
                fallback_str = f"{sql_string}{db_name}"
                try:
                    _engine_pool[cache_key] = create_engine(
                        fallback_str,
                        echo=False,
                        pool_size=pool_size,
                        max_overflow=max_overflow,
                        pool_recycle=pool_recycle,
                        pool_pre_ping=True
                    )
                except Exception:
                    _engine_pool[cache_key] = create_engine("sqlite:///:memory:")
            except Exception as e:
                logger.warning(f"[db_pool] Failed to create engine for {conn_str}: {e}. Falling back to sqlite.")
                _engine_pool[cache_key] = create_engine("sqlite:///:memory:")
        return _engine_pool[cache_key]

def dispose_all_engines():
    """Cleanly shut down all connections in the pool. Used during app shutdown."""
    with _pool_lock:
        for key, engine in list(_engine_pool.items()):
            engine.dispose()
            logger.info(f"[db_pool] Disposed engine pool for {key}")
        _engine_pool.clear()

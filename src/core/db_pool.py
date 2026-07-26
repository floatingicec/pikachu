import logging

from src.data.access.storage.connections import EnginePool

logger = logging.getLogger(__name__)

# Process-wide cache remains available for legacy callers, without a fallback DB.
_engine_pool = EnginePool()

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
    elif conn_type == 'maria':
        conn_str = f"{sql_maria}{db_name}"
    elif conn_type == 'string':
        conn_str = f"{sql_string}{db_name}"
    else:
        conn_str = f"{sql_fast}{db_name}"

    logger.info("[db_pool] Creating or reusing persistent engine pool (%s)", conn_type)
    return _engine_pool.get_engine(
        conn_str,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_recycle=pool_recycle,
        echo=False,
    )

def dispose_all_engines():
    """Cleanly shut down all connections in the pool. Used during app shutdown."""
    _engine_pool.dispose_all()
    logger.info("[db_pool] Disposed all engine pools")

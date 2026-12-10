"""Compatibility accessors backed by the unified engine pool.

This module preserves the historical import surface for older tests and
non-Dash utilities while delegating all connections to the current storage
connection manager. It does not recreate the removed legacy fallback paths.
"""

import logging

from src.data.access.storage.connections import EnginePool

logger = logging.getLogger(__name__)
_engine_pool = EnginePool()


def get_duckdb(read_only: bool = True):
    import duckdb
    from src.core.config import RISKV_DUCKDB_PATH

    return duckdb.connect(str(RISKV_DUCKDB_PATH), read_only=read_only)


def get_pooled_engine(
    db_name: str,
    conn_type: str = "maria",
    pool_size: int = 5,
    max_overflow: int = 10,
    pool_recycle: int = 3600,
):
    from src.core.cfg_base import sql_fast, sql_maria, sql_string

    if conn_type == "custom" or any(
        db_name.startswith(prefix)
        for prefix in ("mysql://", "mysql+pymysql://", "mariadb", "postgresql", "sqlite")
    ):
        connection_url = db_name
    elif conn_type == "maria":
        connection_url = f"{sql_maria}{db_name}"
    elif conn_type == "string":
        connection_url = f"{sql_string}{db_name}"
    else:
        connection_url = f"{sql_fast}{db_name}"

    return _engine_pool.get_engine(
        connection_url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_recycle=pool_recycle,
        echo=False,
    )


def dispose_all_engines() -> None:
    _engine_pool.dispose_all()

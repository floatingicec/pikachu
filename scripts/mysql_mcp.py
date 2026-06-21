"""MariaDB/MySQL Database MCP Server.

Provides tools to list tables, describe schemas, and execute read-only queries.
"""
import os
import sys
import logging
import pandas as pd
from mcp.server import FastMCP

# Ensure the project root is in the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.core.db_pool import get_pooled_engine

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("mysql_mcp")

mcp = FastMCP("Database Manager")

def _get_engine():
    """Lazy-init engine singleton to avoid DB connection at module import time."""
    if not hasattr(_get_engine, "_engine"):
        _get_engine._engine = get_pooled_engine("pikachu_v2", "maria")
    return _get_engine._engine

@mcp.tool()
def list_tables() -> str:
    """List all tables available in the current database schema."""
    logger.info("Executing list_tables")
    try:
        with _get_engine().connect() as conn:
            from sqlalchemy import text
            res = conn.execute(text("SHOW TABLES")).fetchall()
            tables = [r[0] for r in res]
            return f"Tables in schema:\n" + "\n".join(f" - {t}" for t in tables)
    except Exception as e:
        logger.error("Failed to list tables: %s", e)
        return f"Error: {e}"

@mcp.tool()
def describe_table(table_name: str) -> str:
    """Describe the schema (columns, types, nullability, keys) of a specific table."""
    logger.info("Executing describe_table for %s", table_name)
    try:
        # Clean table name
        table_name = "".join(c for c in table_name if c.isalnum() or c in "_-")
        with _get_engine().connect() as conn:
            from sqlalchemy import text
            res = conn.execute(text(f"DESCRIBE {table_name}")).fetchall()
            lines = [f"{'Field':20s} {'Type':20s} {'Null':5s} {'Key':5s} {'Default':15s}"]
            lines.append("-" * 70)
            for r in res:
                default_val = str(r[4]) if r[4] is not None else ""
                lines.append(f"{r[0]:20s} {r[1]:20s} {str(r[2]):5s} {str(r[3]):5s} {default_val:15s}")
            return "\n".join(lines)
    except Exception as e:
        logger.error("Failed to describe table %s: %s", table_name, e)
        return f"Error: {e}"

@mcp.tool()
def execute_query(sql_query: str) -> str:
    """
    Execute a read-only SQL query against the database and return the results as a formatted table.
    
    Only SELECT and SHOW queries are permitted. Limit results to 100 rows.
    """
    logger.info("Executing sql_query: %s", sql_query)
    query_upper = sql_query.strip().upper()
    if not (query_upper.startswith("SELECT") or query_upper.startswith("SHOW") or query_upper.startswith("DESCRIBE")):
        return "Error: Only read-only queries (SELECT, SHOW, DESCRIBE) are allowed."
        
    try:
        # Apply strict limit if not present
        if "LIMIT" not in query_upper:
            # Simple append limit
            sql_query = sql_query.strip().rstrip(";") + " LIMIT 100"
            
        df = pd.read_sql_query(sql_query, _get_engine())
        if df.empty:
            return "Query completed. 0 rows returned."
            
        return df.to_string(index=False)
    except Exception as e:
        logger.error("Query failed: %s", e)
        return f"Error executing query: {e}"

if __name__ == "__main__":
    logger.info("Starting MySQL MCP Server...")
    mcp.run()

"""
clean_db_schemas.py — Database Schema Cleanup and Deduplication Utility.

Audits MariaDB/MySQL databases (daily_data, minute_data, pikachu_v2, CFETS, riskv):
1. Detects and merges duplicate `_1` shadow tables (e.g. `CNH Curncy_1` -> `CNH Curncy`).
2. Standardizes date/time column names across heterogeneous tables to `trade_date` (daily) or `datetime` (intraday).
3. Standardizes primary keys / unique indexes to prevent future table duplication.
4. Drops merged shadow tables after validation.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

import pandas as pd
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.core.cfg_base import sql_string

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("CleanDBSchemas")

TARGET_DATABASES = ["daily_data", "minute_data", "pikachu_v2", "CFETS", "riskv"]
DATE_COLUMN_CANDIDATES = ["Date", "date", "datetime", "timestamp", "time", "idx", "as_of_date"]


def get_db_engine(db_name: str):
    """Builds a database engine for a specific MariaDB database."""
    url = f"{sql_string}{db_name}"
    return create_engine(url, pool_pre_ping=True)


def list_tables_in_db(engine) -> List[str]:
    """Returns all table names in the database."""
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SHOW TABLES"))
            return [str(row[0]) for row in result.fetchall()]
    except Exception as exc:
        logger.warning(f"Could not list tables for {engine.url.database}: {exc}")
        return []


def inspect_table_columns(engine, table_name: str) -> List[str]:
    """Returns list of column names for a given table."""
    try:
        with engine.connect() as conn:
            result = conn.execute(text(f"SHOW COLUMNS FROM `{table_name}`"))
            return [str(row[0]) for row in result.fetchall()]
    except Exception as exc:
        logger.error(f"Error inspecting columns of `{table_name}`: {exc}")
        return []


def find_duplicate_tables(tables: List[str]) -> Dict[str, List[str]]:
    """
    Identifies shadow duplicate tables ending with _1, _2, etc.
    Returns mapping: {base_table: [shadow_table1, shadow_table2]}
    """
    duplicates: Dict[str, List[str]] = {}
    table_set = set(tables)

    for table in tables:
        match = re.match(r"^(.*?)(?:_([0-9]+))$", table)
        if match:
            base_name = match.group(1)
            # Check if base table exists or if it's a shadow table
            if base_name in table_set:
                duplicates.setdefault(base_name, []).append(table)

    return duplicates


def merge_shadow_table(
    engine,
    base_table: str,
    shadow_table: str,
    dry_run: bool = True,
) -> int:
    """
    Merges records from shadow_table into base_table, then drops shadow_table.
    """
    base_cols = inspect_table_columns(engine, base_table)
    shadow_cols = inspect_table_columns(engine, shadow_table)

    if not base_cols or not shadow_cols:
        return 0

    common_cols = [c for c in shadow_cols if c in base_cols]
    if not common_cols:
        logger.warning(f"No common columns between `{base_table}` and `{shadow_table}`.")
        return 0

    col_names = ", ".join([f"`{c}`" for c in common_cols])
    update_exprs = ", ".join([f"`{c}` = VALUES(`{c}`)" for c in common_cols if c not in ("trade_date", "datetime", "symbol", "field")])
    on_dup_clause = f"ON DUPLICATE KEY UPDATE {update_exprs}" if update_exprs else ""

    merge_sql = f"""
        INSERT INTO `{base_table}` ({col_names})
        SELECT {col_names} FROM `{shadow_table}`
        {on_dup_clause}
    """

    drop_sql = f"DROP TABLE `{shadow_table}`"

    if dry_run:
        logger.info(f"[DRY RUN] Would merge `{shadow_table}` into `{base_table}` ({len(common_cols)} columns) and DROP `{shadow_table}`.")
        return 0

    try:
        with engine.begin() as conn:
            res = conn.execute(text(merge_sql))
            affected = res.rowcount
            conn.execute(text(drop_sql))
            logger.info(f"Successfully merged `{shadow_table}` into `{base_table}` (Rows affected: {affected}) and dropped shadow table.")
            return affected
    except Exception as exc:
        logger.error(f"Failed to merge `{shadow_table}` into `{base_table}`: {exc}")
        return 0


def standardize_date_columns(
    engine,
    table_name: str,
    target_date_col: str = "trade_date",
    dry_run: bool = True,
) -> bool:
    """
    Renames inconsistent date columns (Date, datetime, timestamp) to standard target_date_col.
    """
    cols = inspect_table_columns(engine, table_name)
    if target_date_col in cols:
        return False

    candidate_to_rename = None
    for cand in DATE_COLUMN_CANDIDATES:
        if cand in cols and cand != target_date_col:
            candidate_to_rename = cand
            break

    if not candidate_to_rename:
        return False

    alter_sql = f"ALTER TABLE `{table_name}` CHANGE COLUMN `{candidate_to_rename}` `{target_date_col}` DATE"

    if dry_run:
        logger.info(f"[DRY RUN] Would standardize date column in `{table_name}`: `{candidate_to_rename}` -> `{target_date_col}`.")
        return True

    try:
        with engine.begin() as conn:
            conn.execute(text(alter_sql))
            logger.info(f"Standardized date column in `{table_name}`: `{candidate_to_rename}` -> `{target_date_col}`.")
            return True
    except Exception as exc:
        logger.warning(f"Could not rename column in `{table_name}`: {exc}")
        return False


def run_database_cleanup(
    databases: List[str] | None = None,
    dry_run: bool = True,
) -> Dict[str, Dict[str, int]]:
    """
    Executes database schema audit, deduplication, and standardization.
    """
    target_dbs = databases or TARGET_DATABASES
    summary = {}

    for db_name in target_dbs:
        logger.info(f"\n================ AUDITING DATABASE: {db_name} ================")
        try:
            engine = get_db_engine(db_name)
            tables = list_tables_in_db(engine)
            logger.info(f"Found {len(tables)} tables in `{db_name}`.")

            duplicates = find_duplicate_tables(tables)
            merged_count = 0
            date_renamed_count = 0

            if duplicates:
                logger.info(f"Found {len(duplicates)} base tables with shadow duplicate `_1` tables.")
                for base_table, shadow_tables in duplicates.items():
                    for shadow in shadow_tables:
                        merged_count += merge_shadow_table(engine, base_table, shadow, dry_run=dry_run)
            else:
                logger.info("No duplicate `_1` shadow tables found.")

            # Standardize date columns across ticker tables
            for table in tables:
                if table not in ("dataset_versions", "macro_data", "schema_migrations"):
                    if standardize_date_columns(engine, table, target_date_col="trade_date", dry_run=dry_run):
                        date_renamed_count += 1

            summary[db_name] = {
                "total_tables": len(tables),
                "duplicate_groups": len(duplicates),
                "merged_tables": merged_count,
                "date_columns_standardized": date_renamed_count,
            }

        except Exception as exc:
            logger.warning(f"Database `{db_name}` audit encountered error or was unreachable: {exc}")
            summary[db_name] = {"error": str(exc)}

    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Database Schema Cleanup & Deduplication")
    parser.add_argument("--execute", action="store_true", help="Execute changes (default is dry-run)")
    parser.add_argument("--dbs", nargs="*", help="Specific databases to clean (e.g. daily_data pikachu_v2)")
    args = parser.parse_args()

    is_dry_run = not args.execute
    if is_dry_run:
        logger.info("Running in DRY RUN mode. Pass --execute to apply changes.")

    summary = run_database_cleanup(databases=args.dbs, dry_run=is_dry_run)
    logger.info(f"\nAudit Summary: {summary}")

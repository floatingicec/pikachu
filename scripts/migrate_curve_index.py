"""
Migration: Add composite index idx_curve_date (curve_key, as_of_date)
to the curve_objects table in pikachu_v2.

Speeds up all curve lookups by curve_key + date range.
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from src.core.cfg_base import sql_string

DB = "pikachu_v2"
TABLE = "curve_objects"
INDEX_NAME = "idx_curve_date"
INDEX_COLS = "curve_key, as_of_date"

ADD_INDEX_SQL = f"ALTER TABLE `{TABLE}` ADD INDEX `{INDEX_NAME}` (`{INDEX_COLS.replace(', ', '`, `')}`)"

DROP_INDEX_SQL = f"ALTER TABLE `{TABLE}` DROP INDEX IF EXISTS `{INDEX_NAME}`"


def main():
    engine = create_engine(f"{sql_string}{DB}", echo=False)
    with engine.begin() as conn:
        # Check if index already exists
        existing = conn.execute(
            text(f"SHOW INDEX FROM `{TABLE}` WHERE Key_name = '{INDEX_NAME}'")
        ).fetchone()

        if existing:
            print(f"OK - Index `{INDEX_NAME}` already exists on `{TABLE}`")
        else:
            conn.execute(text(ADD_INDEX_SQL))
            print(f"OK - Index `{INDEX_NAME}` created on `{TABLE}` ({INDEX_COLS})")

        # Verify
        rows = conn.execute(
            text(f"SHOW INDEX FROM `{TABLE}` WHERE Key_name = '{INDEX_NAME}'")
        ).fetchall()
        if rows:
            cols_in_index = [r[4] for r in rows]
            print(f"Verified: index `{INDEX_NAME}` columns = {cols_in_index}")
        else:
            print(f"FAIL - Index `{INDEX_NAME}` NOT found after creation")
            sys.exit(1)

    engine.dispose()


if __name__ == "__main__":
    main()

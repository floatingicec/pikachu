# -*- coding: utf-8 -*-
"""
macro_storage.py — Pikachu Macro Framework Storage Layer

Dual storage architecture:
  - DuckDB: Primary for fast analytics (macro_framework.duckdb)
  - MariaDB: Backup for durability (macro_data schema)

Tables:
  - macro_data: Raw macro indicators
  - macro_scores: Computed country scores
  - countries: Country metadata
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Dict, List, Optional, Any

import pandas as pd
import numpy as np

import os
from src.core.config import MACRO_DUCKDB_PATH

logger = logging.getLogger(__name__)

# =============================================================================
# DuckDB Storage
# =============================================================================

DUCKDB_PATH = str(MACRO_DUCKDB_PATH)
if os.environ.get("USE_LOCAL_DUCKDB") == "1":
    DUCKDB_PATH = "C:/Users/carso/AppData/Local/Temp/macro_framework.duckdb"


def get_duckdb_connection() -> Any:
    """Get DuckDB connection (singleton)."""
    import duckdb
    if not hasattr(get_duckdb_connection, "_conn"):
        get_duckdb_connection._conn = duckdb.connect(DUCKDB_PATH)
    return get_duckdb_connection._conn


def close_duckdb_connection() -> None:
    """Close the DuckDB connection if open, releasing the file lock."""
    if hasattr(get_duckdb_connection, "_conn"):
        try:
            get_duckdb_connection._conn.close()
        except Exception:
            pass
        delattr(get_duckdb_connection, "_conn")


def init_duckdb_schema() -> None:
    """Initialize DuckDB schema for macro framework."""
    con = get_duckdb_connection()

    # Countries table
    con.execute("""
        CREATE TABLE IF NOT EXISTS countries (
            country_code VARCHAR PRIMARY KEY,
            name VARCHAR,
            currency VARCHAR,
            bbg_ticker VARCHAR,
            region VARCHAR,
            world_bank_code VARCHAR,
            imf_code VARCHAR,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Macro data table (raw indicators) — with indicator_code for traceability
    con.execute("""
        CREATE TABLE IF NOT EXISTS macro_data (
            country_code VARCHAR,
            report_date DATE,
            angle VARCHAR,              -- abbreviated angle code (CA, CPI, GROWTH, etc.)
            indicator_code VARCHAR,     -- abbreviated indicator code (CA_GDP, CPI_Y, etc.)
            metric_name VARCHAR,        -- display name
            metric_value DOUBLE,
            source VARCHAR,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (country_code, report_date, angle, indicator_code)
        )
    """)

    # Macro scores table (computed scores) — using IMF abbreviated angle codes
    con.execute("""
        CREATE TABLE IF NOT EXISTS macro_scores (
            country_code VARCHAR,
            report_date DATE,
            CA_SCORE DOUBLE,
            CPI_SCORE DOUBLE,
            GROWTH_SCORE DOUBLE,
            FCI_SCORE DOUBLE,
            MON_SCORE DOUBLE,
            GFS_SCORE DOUBLE,
            TOT_SCORE DOUBLE,
            KA_SCORE DOUBLE,
            WGI_SCORE DOUBLE,
            COMPOSITE_SCORE DOUBLE,
            overall_sentiment VARCHAR,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (country_code, report_date)
        )
    """)

    # Indexes for faster queries
    con.execute("""
        CREATE INDEX IF NOT EXISTS idx_macro_data_country_date
        ON macro_data(country_code, report_date)
    """)
    con.execute("""
        CREATE INDEX IF NOT EXISTS idx_macro_scores_date
        ON macro_scores(report_date)
    """)

    logger.info("[macro_storage] DuckDB schema initialized")


def save_macro_data_duckdb(data: Dict[str, pd.DataFrame]) -> int:
    """
    Save raw macro data to DuckDB.

    Args:
        data: Dict mapping country_code to DataFrame with columns:
              country_code, angle, indicator_code, metric_name, value, report_date, source

    Returns:
        Number of records saved
    """
    con = get_duckdb_connection()
    total_saved = 0

    for country_code, df in data.items():
        if df.empty:
            continue

        df_to_save = df.copy()
        df_to_save["report_date"] = pd.to_datetime(df_to_save["report_date"]).dt.date

        params_list = []
        for _, row in df_to_save.iterrows():
            ind_code = row.get("indicator_code", row.get("indicator", row.get("metric_name", "")))
            name_val = row.get("metric_name", row.get("indicator", ""))
            val_col = row.get("value", row.get("metric_value", None))
            val_float = float(val_col) if pd.notna(val_col) else None
            params_list.append([
                row["country_code"],
                row["report_date"],
                row["angle"],
                ind_code,
                name_val,
                val_float,
                row.get("source", "unknown"),
            ])
        try:
            con.executemany("""
                INSERT INTO macro_data
                (country_code, report_date, angle, indicator_code, metric_name, metric_value, source)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (country_code, report_date, angle, indicator_code)
                DO UPDATE SET metric_value = EXCLUDED.metric_value, source = EXCLUDED.source
            """, params_list)
            total_saved += len(params_list)
        except Exception as e:
            logger.warning(f"Failed to bulk insert records for {country_code}: {e}")

    logger.info(f"[macro_storage] Saved {total_saved} records to DuckDB")
    return total_saved


def save_scores_duckdb(scores: List[Dict]) -> int:
    """
    Save computed macro scores to DuckDB.

    Args:
        scores: List of score dicts from CountryScore.to_dict()

    Returns:
        Number of records saved
    """
    con = get_duckdb_connection()
    saved = 0

    # Angle code mapping: abbreviated code -> DB column name
    angle_to_col = {
        "CA": "CA_SCORE",
        "CPI": "CPI_SCORE",
        "GROWTH": "GROWTH_SCORE",
        "FCI": "FCI_SCORE",
        "MON": "MON_SCORE",
        "GFS": "GFS_SCORE",
        "TOT": "TOT_SCORE",
        "KA": "KA_SCORE",
        "WGI": "WGI_SCORE",
    }

    for score in scores:
        try:
            report_date = pd.to_datetime(score["report_date"]).date()

            # Build dynamic insert with all angle scores
            cols = ["country_code", "report_date"]
            placeholders = ["?", "?"]
            params = [score["country_code"], report_date]

            for angle_code, col_name in angle_to_col.items():
                cols.append(col_name)
                placeholders.append("?")
                params.append(score.get("angles", {}).get(angle_code, {}).get("score", 50.0))

            cols.append("COMPOSITE_SCORE")
            placeholders.append("?")
            params.append(score["composite_score"])

            cols.append("overall_sentiment")
            placeholders.append("?")
            params.append(score["overall_sentiment"])

            col_str = ", ".join(cols)
            place_str = ", ".join(placeholders)

            # Build UPDATE SET clause
            set_parts = [f"{c} = EXCLUDED.{c}" for c in cols[2:]]  # Skip country_code, report_date
            set_str = ", ".join(set_parts)

            query = f"""
                INSERT INTO macro_scores ({col_str})
                VALUES ({place_str})
                ON CONFLICT (country_code, report_date)
                DO UPDATE SET {set_str}
            """

            con.execute(query, params)
            saved += 1
        except Exception as e:
            logger.warning(f"Failed to save score for {score.get('country_code')}: {e}")

    logger.info(f"[macro_storage] Saved {saved} scores to DuckDB")
    return saved


def load_macro_data_duckdb(
    countries: Optional[List[str]] = None,
    angles: Optional[List[str]] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> pd.DataFrame:
    """
    Load macro data from DuckDB with filters.

    Returns:
        DataFrame with columns: country_code, report_date, angle, metric_name, value, source
    """
    con = get_duckdb_connection()

    query = "SELECT * FROM macro_data WHERE 1=1"
    params = []

    if countries:
        query += f" AND country_code IN ({','.join(['?' for _ in countries])})"
        params.extend(countries)

    if angles:
        query += f" AND angle IN ({','.join(['?' for _ in angles])})"
        params.extend(angles)

    if start_date:
        query += " AND report_date >= ?"
        params.append(start_date)

    if end_date:
        query += " AND report_date <= ?"
        params.append(end_date)

    query += " ORDER BY country_code, report_date, angle, metric_name"

    try:
        df = con.execute(query, params).fetchdf()
        return df
    except Exception as e:
        logger.error(f"Failed to load macro data from DuckDB: {e}")
        return pd.DataFrame()


def load_scores_duckdb(
    countries: Optional[List[str]] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    latest_only: bool = True,
) -> pd.DataFrame:
    """
    Load macro scores from DuckDB.

    Args:
        countries: List of country codes to filter
        start_date: Start date filter
        end_date: End date filter
        latest_only: If True, only return latest scores per country

    Returns:
        DataFrame with scores
    """
    con = get_duckdb_connection()

    if latest_only:
        query = """
            SELECT s.*
            FROM macro_scores s
            INNER JOIN (
                SELECT country_code, MAX(report_date) as max_date
                FROM macro_scores
                WHERE 1=1
        """
        params = []
        if end_date:
            query += " AND report_date <= ?"
            params.append(end_date)
        if start_date:
            query += " AND report_date >= ?"
            params.append(start_date)
        if countries:
            query += f" AND country_code IN ({','.join(['?' for _ in countries])})"
            params.extend(countries)
        query += """
                GROUP BY country_code
            ) latest ON s.country_code = latest.country_code AND s.report_date = latest.max_date
            ORDER BY s.country_code
        """
    else:
        query = "SELECT * FROM macro_scores WHERE 1=1"
        params = []

        if countries:
            query += f" AND country_code IN ({','.join(['?' for _ in countries])})"
            params.extend(countries)

        if start_date:
            query += " AND report_date >= ?"
            params.append(start_date)

        if end_date:
            query += " AND report_date <= ?"
            params.append(end_date)

        query += " ORDER BY country_code, report_date DESC"

    try:
        df = con.execute(query, params).fetchdf()
        return df
    except Exception as e:
        logger.error(f"Failed to load scores from DuckDB: {e}")
        return pd.DataFrame()


# =============================================================================
# MariaDB Storage (Backup)
# =============================================================================

def get_maria_connection():
    """Get MariaDB connection using cfg_base settings."""
    from sqlalchemy import create_engine
    from src.core.cfg_base import sql_maria
    engine = create_engine(f"{sql_maria}macro_data", echo=False)
    return engine


def init_maria_schema():
    """Initialize MariaDB schema for macro framework (backup)."""
    try:
        from sqlalchemy import create_engine, text
        from src.core.cfg_base import sql_maria

        # Create database if not exists
        engine = create_engine(f"{sql_maria}", echo=False)
        with engine.connect() as conn:
            conn.execute(text("CREATE DATABASE IF NOT EXISTS macro_data"))
            conn.commit()
        engine.dispose()

        # Create tables
        engine = create_engine(f"{sql_maria}macro_data", echo=False)

        with engine.connect() as conn:
            # Countries table
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS countries (
                    country_code VARCHAR(10) PRIMARY KEY,
                    name VARCHAR(100),
                    currency VARCHAR(10),
                    bbg_ticker VARCHAR(50),
                    region VARCHAR(50),
                    world_bank_code VARCHAR(10),
                    imf_code VARCHAR(10),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """))

            # Macro data table
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS macro_data (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    country_code VARCHAR(10),
                    report_date DATE,
                    angle VARCHAR(50),
                    metric_name VARCHAR(100),
                    metric_value DECIMAL(18, 6),
                    source VARCHAR(100),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_country_date (country_code, report_date),
                    INDEX idx_angle (angle),
                    UNIQUE KEY uk_data (country_code, report_date, angle, metric_name)
                )
            """))

            # Macro scores table
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS macro_scores (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    country_code VARCHAR(10),
                    report_date DATE,
                    bop_score DECIMAL(8, 4),
                    inflation_score DECIMAL(8, 4),
                    growth_score DECIMAL(8, 4),
                    financial_score DECIMAL(8, 4),
                    monetary_score DECIMAL(8, 4),
                    fiscal_score DECIMAL(8, 4),
                    tot_score DECIMAL(8, 4),
                    capital_flows_score DECIMAL(8, 4),
                    political_score DECIMAL(8, 4),
                    composite_score DECIMAL(8, 4),
                    overall_sentiment VARCHAR(20),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_country_date (country_code, report_date),
                    UNIQUE KEY uk_scores (country_code, report_date)
                )
            """))
            conn.commit()

        engine.dispose()
        logger.info("[macro_storage] MariaDB schema initialized")

    except Exception as e:
        logger.error(f"[macro_storage] MariaDB schema init failed: {e}")


def sync_duckdb_to_maria() -> Dict[str, int]:
    """
    Sync data from DuckDB to MariaDB (backup).

    Uses chunked inserts (500 rows/batch) and retries on connection drops.

    Returns:
        Dict with counts of synced records
    """
    results: Dict[str, int] = {"data": 0, "scores": 0}
    _CHUNK = 500

    try:
        from sqlalchemy import create_engine, text
        from src.core.cfg_base import sql_maria

        con_duckdb = get_duckdb_connection()
        engine_maria = create_engine(
            f"{sql_maria}macro_data",
            echo=False,
            pool_pre_ping=True,
            pool_recycle=60,
        )

        def _chunked_execute(
            query: str,
            params_list: List[Dict],
            engine,
            chunk_size: int = _CHUNK,
        ) -> int:
            """Execute a parameterised INSERT in chunks, reconnecting if needed."""
            inserted = 0
            for i in range(0, len(params_list), chunk_size):
                chunk = params_list[i : i + chunk_size]
                for attempt in range(2):  # one retry
                    try:
                        with engine.connect() as conn:
                            conn.execute(text(query), chunk)
                            conn.commit()
                        inserted += len(chunk)
                        break
                    except Exception as exc:
                        if attempt == 0 and "gone away" in str(exc).lower():
                            logger.warning(
                                "MariaDB connection lost, reconnecting..."
                            )
                            engine.dispose()
                            continue
                        logger.warning(
                            "Chunk %d-%d failed: %s", i, i + len(chunk), exc
                        )
                        break
            return inserted

        # Sync macro_data
        data_df = con_duckdb.execute("SELECT * FROM macro_data").fetchdf()
        if not data_df.empty:
            data_df = data_df.copy()
            data_df["metric_value"] = data_df["metric_value"].apply(
                lambda x: float(x) if pd.notna(x) else None
            )
            data_df["source"] = (
                data_df.get("source", pd.Series(["unknown"] * len(data_df)))
                .fillna("unknown")
            )
            data_params = [
                {
                    "cc": row["country_code"],
                    "rd": row["report_date"],
                    "a": row["angle"],
                    "mn": row["metric_name"],
                    "mv": (
                        float(row["metric_value"])
                        if pd.notna(row["metric_value"])
                        else None
                    ),
                    "src": row.get("source", "unknown"),
                }
                for _, row in data_df.iterrows()
            ]
            logger.info(
                "Syncing %d macro_data rows to MariaDB...", len(data_params)
            )
            inserted = _chunked_execute(
                """
                INSERT INTO macro_data
                (country_code, report_date, angle, metric_name, metric_value, source)
                VALUES (:cc, :rd, :a, :mn, :mv, :src)
                ON DUPLICATE KEY UPDATE
                    metric_value = VALUES(metric_value),
                    source = VALUES(source)
                """,
                data_params,
                engine_maria,
            )
            results["data"] = inserted

        # Sync macro_scores
        scores_df = con_duckdb.execute("SELECT * FROM macro_scores").fetchdf()
        if not scores_df.empty:
            scores_params = [
                {
                    "cc": row["country_code"],
                    "rd": row["report_date"],
                    "bop": (
                        float(row["CA_SCORE"])
                        if pd.notna(row.get("CA_SCORE"))
                        else None
                    ),
                    "inf": (
                        float(row["CPI_SCORE"])
                        if pd.notna(row.get("CPI_SCORE"))
                        else None
                    ),
                    "grw": (
                        float(row["GROWTH_SCORE"])
                        if pd.notna(row.get("GROWTH_SCORE"))
                        else None
                    ),
                    "fin": (
                        float(row["FCI_SCORE"])
                        if pd.notna(row.get("FCI_SCORE"))
                        else None
                    ),
                    "mon": (
                        float(row["MON_SCORE"])
                        if pd.notna(row.get("MON_SCORE"))
                        else None
                    ),
                    "fsc": (
                        float(row["GFS_SCORE"])
                        if pd.notna(row.get("GFS_SCORE"))
                        else None
                    ),
                    "tot": (
                        float(row["TOT_SCORE"])
                        if pd.notna(row.get("TOT_SCORE"))
                        else None
                    ),
                    "cf": (
                        float(row["KA_SCORE"])
                        if pd.notna(row.get("KA_SCORE"))
                        else None
                    ),
                    "pol": (
                        float(row["WGI_SCORE"])
                        if pd.notna(row.get("WGI_SCORE"))
                        else None
                    ),
                    "comp": (
                        float(row["COMPOSITE_SCORE"])
                        if pd.notna(row.get("COMPOSITE_SCORE"))
                        else None
                    ),
                    "sent": (
                        row["overall_sentiment"]
                        if pd.notna(row.get("overall_sentiment"))
                        else None
                    ),
                }
                for _, row in scores_df.iterrows()
            ]
            logger.info(
                "Syncing %d macro_scores rows to MariaDB...",
                len(scores_params),
            )
            inserted = _chunked_execute(
                """
                INSERT INTO macro_scores
                (country_code, report_date, bop_score, inflation_score, growth_score,
                 financial_score, monetary_score, fiscal_score, tot_score,
                 capital_flows_score, political_score, composite_score, overall_sentiment)
                VALUES (:cc, :rd, :bop, :inf, :grw, :fin, :mon, :fsc, :tot, :cf, :pol, :comp, :sent)
                ON DUPLICATE KEY UPDATE
                    bop_score = VALUES(bop_score),
                    inflation_score = VALUES(inflation_score),
                    growth_score = VALUES(growth_score),
                    financial_score = VALUES(financial_score),
                    monetary_score = VALUES(monetary_score),
                    fiscal_score = VALUES(fiscal_score),
                    tot_score = VALUES(tot_score),
                    capital_flows_score = VALUES(capital_flows_score),
                    political_score = VALUES(political_score),
                    composite_score = VALUES(composite_score),
                    overall_sentiment = VALUES(overall_sentiment)
                """,
                scores_params,
                engine_maria,
            )
            results["scores"] = inserted

        engine_maria.dispose()
        logger.info(f"[macro_storage] Synced to MariaDB: {results}")

    except Exception as e:
        logger.error(f"[macro_storage] MariaDB sync failed: {e}")

    return results


# =============================================================================
# Convenience Functions
# =============================================================================

def init_all_schemas():
    """Initialize both DuckDB and MariaDB schemas."""
    init_duckdb_schema()
    init_maria_schema()


def save_all(
    data: Dict[str, pd.DataFrame],
    scores: List[Dict],
    sync_to_maria: bool = False,
) -> Dict[str, int]:
    """
    Save all macro data and scores.

    Args:
        data: Raw macro data by country
        scores: Computed scores
        sync_to_maria: Whether to also sync to MariaDB backup

    Returns:
        Dict with save counts
    """
    results = {
        "duckdb_data": save_macro_data_duckdb(data),
        "duckdb_scores": save_scores_duckdb(scores),
    }

    if sync_to_maria:
        sync_results = sync_duckdb_to_maria()
        results["maria_data"] = sync_results["data"]
        results["maria_scores"] = sync_results["scores"]

    return results


def load_latest_scores(countries: Optional[List[str]] = None) -> pd.DataFrame:
    """Load latest scores for given countries."""
    return load_scores_duckdb(countries=countries, latest_only=True)


def load_latest_data(
    countries: Optional[List[str]] = None,
    angles: Optional[List[str]] = None,
) -> pd.DataFrame:
    """Load latest data for given countries and angles."""
    con = get_duckdb_connection()

    if not countries:
        countries = list(con.execute("SELECT DISTINCT country_code FROM macro_data").fetchdf()["country_code"])

    if not countries:
        return pd.DataFrame()

    latest_data = []
    for cc in countries:
        for angle in (angles or [None]):
            query = """
                SELECT * FROM macro_data
                WHERE country_code = ?
            """
            params = [cc]

            if angle:
                query += " AND angle = ?"
                params.append(angle)

            query += " ORDER BY report_date DESC LIMIT 1"

            df = con.execute(query, params).fetchdf()
            if not df.empty:
                latest_data.append(df)

    if not latest_data:
        return pd.DataFrame()

    return pd.concat(latest_data, ignore_index=True)


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    print("=== Macro Storage Test ===")

    # Initialize schemas
    print("\n1. Initializing schemas...")
    init_all_schemas()
    print("   Done")

    # Test save/load
    print("\n2. Testing DuckDB operations...")
    con = get_duckdb_connection()
    df = con.execute("SELECT COUNT(*) as cnt FROM macro_data").fetchdf()
    print(f"   Current macro_data records: {df['cnt'].iloc[0]}")

# -*- coding: utf-8 -*-
"""
RiskV Database Initialization
Creates the riskv MariaDB database with all tables and seed data.
Also initializes DuckDB file for fast analytical queries.
"""

import sys
sys.path.insert(0, 'U:/PythonN')

from sqlalchemy import create_engine, text
import pandas as pd
from datetime import datetime, date
import duckdb
import logging
from typing import Any

from src.core.cfg_base import sql_maria

logger = logging.getLogger(__name__)

DB_NAME = "riskv"
DUCKDB_PATH = "U:/pythonN/data/db/riskv.duckdb"

MARKET_CONVENTIONS = [
    ("USD", "DEPOSIT", "SHORT", "Actual360", "Annual", "ModifiedFollowing", "UnitedStates"),
    ("USD", "SWAP", "ALL", "Actual360", "Semiannual", "ModifiedFollowing", "UnitedStates"),
    ("USD", "FRA", "SHORT", "Actual360", "Annual", "ModifiedFollowing", "UnitedStates"),
    ("USD", "BOND", "ALL", "Thirty360", "Semiannual", "ModifiedFollowing", "UnitedStates"),
    ("USD", "GOVERNMENT_BOND", "ALL", "ActualActual", "Semiannual", "ModifiedFollowing", "UnitedStates"),
    ("EUR", "DEPOSIT", "SHORT", "Actual360", "Annual", "ModifiedFollowing", "TARGET"),
    ("EUR", "SWAP", "ALL", "Actual360", "Annual", "ModifiedFollowing", "TARGET"),
    ("EUR", "GOVERNMENT_BOND", "ALL", "Thirty360", "Annual", "ModifiedFollowing", "TARGET"),
    ("HKD", "DEPOSIT", "SHORT", "Actual365Fixed", "Annual", "ModifiedFollowing", "HongKong"),
    ("HKD", "SWAP", "ALL", "Actual365Fixed", "Semiannual", "ModifiedFollowing", "HongKong"),
    ("HKD", "BOND", "ALL", "Actual365Fixed", "Semiannual", "ModifiedFollowing", "HongKong"),
    ("CNH", "DEPOSIT", "SHORT", "Actual360", "Annual", "ModifiedFollowing", "China"),
    ("CNH", "SWAP", "ALL", "Actual365Fixed", "Annual", "ModifiedFollowing", "China"),
    ("SGD", "DEPOSIT", "SHORT", "Actual365Fixed", "Annual", "ModifiedFollowing", "Singapore"),
    ("SGD", "SWAP", "ALL", "Actual365Fixed", "Semiannual", "ModifiedFollowing", "Singapore"),
    ("JPY", "DEPOSIT", "SHORT", "Actual365Fixed", "Annual", "ModifiedFollowing", "Japan"),
    ("JPY", "SWAP", "ALL", "Actual365Fixed", "Semiannual", "ModifiedFollowing", "Japan"),
    ("JPY", "GOVERNMENT_BOND", "ALL", "Actual365Fixed", "Annual", "ModifiedFollowing", "Japan"),
    ("GBP", "DEPOSIT", "SHORT", "Actual365Fixed", "Annual", "ModifiedFollowing", "UnitedKingdom"),
    ("GBP", "SWAP", "ALL", "Actual365Fixed", "Semiannual", "ModifiedFollowing", "UnitedKingdom"),
    ("GBP", "GOVERNMENT_BOND", "ALL", "ActualActual", "Semiannual", "ModifiedFollowing", "UnitedKingdom"),
    ("AUD", "DEPOSIT", "SHORT", "Actual365Fixed", "Annual", "ModifiedFollowing", "Australia"),
    ("AUD", "SWAP", "ALL", "Actual365Fixed", "Semiannual", "ModifiedFollowing", "Australia"),
    ("AUD", "GOVERNMENT_BOND", "ALL", "ActualActual", "Semiannual", "ModifiedFollowing", "Australia"),
    ("CHF", "DEPOSIT", "SHORT", "Actual360", "Annual", "ModifiedFollowing", "Switzerland"),
    ("CHF", "SWAP", "ALL", "Actual360", "Annual", "ModifiedFollowing", "Switzerland"),
    ("KRW", "DEPOSIT", "SHORT", "Actual365Fixed", "Annual", "ModifiedFollowing", "SouthKorea"),
    ("KRW", "SWAP", "ALL", "Actual365Fixed", "Semiannual", "ModifiedFollowing", "SouthKorea"),
    ("BRL", "DEPOSIT", "SHORT", "Business252", "Annual", "ModifiedFollowing", "Brazil"),
    ("BRL", "SWAP", "ALL", "Business252", "Semiannual", "ModifiedFollowing", "Brazil"),
    ("ZAR", "DEPOSIT", "SHORT", "Business252", "Annual", "ModifiedFollowing", "SouthAfrica"),
    ("ZAR", "SWAP", "ALL", "Business252", "Semiannual", "ModifiedFollowing", "SouthAfrica"),
]

BENCHMARK_RATES = [
    ("USD", "SOFR", "ON", "USOSFR1 Index", "Actual360"),
    ("USD", "SOFR", "1M", "USOSFR1M Index", "Actual360"),
    ("USD", "SOFR", "3M", "USOSFR3 Index", "Actual360"),
    ("USD", "SOFR", "6M", "USOSFR6 Index", "Actual360"),
    ("USD", "LIBOR", "1M", "US0001M Index", "Actual360"),
    ("USD", "LIBOR", "3M", "US0003M Index", "Actual360"),
    ("USD", "LIBOR", "6M", "US0006M Index", "Actual360"),
    ("EUR", "ESTR", "ON", "EURESTR1 Index", "Actual360"),
    ("EUR", "EURIBOR", "1M", "EURIBOR1M Index", "Actual360"),
    ("EUR", "EURIBOR", "3M", "EURIBOR3M Index", "Actual360"),
    ("EUR", "EURIBOR", "6M", "EURIBOR6M Index", "Actual360"),
    ("EUR", "EURIBOR", "12M", "EURIBOR12M Index", "Actual360"),
    ("HKD", "HIBOR", "1W", "HIBOR1W Index", "Actual365Fixed"),
    ("HKD", "HIBOR", "1M", "HIBOR1M Index", "Actual365Fixed"),
    ("HKD", "HIBOR", "3M", "HIBOR3M Index", "Actual365Fixed"),
    ("HKD", "HIBOR", "6M", "HIBOR6M Index", "Actual365Fixed"),
    ("HKD", "HIBOR", "12M", "HIBOR12M Index", "Actual365Fixed"),
    ("CNH", "HIBOR", "ON", "CNHRDON Index", "Actual360"),
    ("CNH", "HIBOR", "1M", "CNH1MDF", "Actual365Fixed"),
    ("CNH", "HIBOR", "3M", "CNH3MDF", "Actual365Fixed"),
    ("SGD", "SOR", "1M", "SORACURN Index", "Actual365Fixed"),
    ("SGD", "SOR", "3M", "SORACURN Index", "Actual365Fixed"),
    ("SGD", "SOR", "6M", "SORACURN Index", "Actual365Fixed"),
    ("GBP", "SONIA", "ON", "SONIA Index", "Actual365Fixed"),
    ("GBP", "LIBOR", "1M", "GB0001M Index", "Actual365Fixed"),
    ("GBP", "LIBOR", "3M", "GB0003M Index", "Actual365Fixed"),
    ("GBP", "LIBOR", "6M", "GB0006M Index", "Actual365Fixed"),
    ("JPY", "TONAR", "ON", "TONAR Index", "Actual365Fixed"),
    ("JPY", "LIBOR", "1M", "JP0001M Index", "Actual365Fixed"),
    ("JPY", "LIBOR", "3M", "JP0003M Index", "Actual365Fixed"),
    ("AUD", "AONIA", "ON", "AONIA Index", "Actual365Fixed"),
    ("AUD", "LIBOR", "1M", "AU0001M Index", "Actual365Fixed"),
    ("AUD", "LIBOR", "3M", "AU0003M Index", "Actual365Fixed"),
    ("KRW", "KRDCD3M", "3M", "KRDCD3M Index", "Actual365Fixed"),
    ("CHF", "SARON", "ON", "SARON Index", "Actual360"),
    ("CHF", "LIBOR", "1M", "SF0001M Index", "Actual360"),
    ("CHF", "LIBOR", "3M", "SF0003M Index", "Actual360"),
]

def create_database() -> None:
    """Create riskv database and all tables."""
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    
    with engine.connect() as conn:
        conn.execute(text(f"CREATE DATABASE IF NOT EXISTS {DB_NAME}"))
        conn.commit()
    
    logger.info(f"[riskv_db] Database '{DB_NAME}' created/verified.")
    return engine

def create_tables(engine: Any) -> None:
    """Create all tables in riskv database."""
    
    with engine.connect() as conn:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.market_day_count_conventions (
                id INT AUTO_INCREMENT PRIMARY KEY,
                market_code VARCHAR(10) NOT NULL,
                instrument_type VARCHAR(30) NOT NULL,
                tenor_bucket VARCHAR(20),
                day_counter VARCHAR(30) NOT NULL,
                compounding VARCHAR(20) DEFAULT 'Continuous',
                business_day_conv VARCHAR(30) DEFAULT 'ModifiedFollowing',
                calendar VARCHAR(50),
                UNIQUE KEY uk_market_instrument_tenor (market_code, instrument_type, tenor_bucket),
                INDEX idx_market (market_code)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.benchmark_rates (
                id INT AUTO_INCREMENT PRIMARY KEY,
                ccy VARCHAR(10) NOT NULL,
                rate_type VARCHAR(30) NOT NULL,
                tenor VARCHAR(10) NOT NULL,
                bbg_ticker VARCHAR(50),
                day_counter VARCHAR(30) NOT NULL,
                UNIQUE KEY uk_ccy_type_tenor (ccy, rate_type, tenor),
                INDEX idx_ccy (ccy)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.ir_deposits (
                id INT AUTO_INCREMENT PRIMARY KEY,
                ccy VARCHAR(10) NOT NULL,
                tenor VARCHAR(10) NOT NULL,
                rate DOUBLE NOT NULL,
                val_date DATE NOT NULL,
                source VARCHAR(20) DEFAULT 'BLOOMBERG',
                UNIQUE KEY uk_ccy_tenor_date (ccy, tenor, val_date),
                INDEX idx_val_date (val_date)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.ir_swaps (
                id INT AUTO_INCREMENT PRIMARY KEY,
                ccy VARCHAR(10) NOT NULL,
                tenor VARCHAR(10) NOT NULL,
                rate DOUBLE NOT NULL,
                val_date DATE NOT NULL,
                source VARCHAR(20) DEFAULT 'BLOOMBERG',
                UNIQUE KEY uk_ccy_tenor_date (ccy, tenor, val_date),
                INDEX idx_val_date (val_date)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.ir_curves (
                id INT AUTO_INCREMENT PRIMARY KEY,
                ccy VARCHAR(10) NOT NULL,
                curve_date DATE NOT NULL,
                tenor VARCHAR(10) NOT NULL,
                zero_rate DOUBLE NOT NULL,
                discount_factor DOUBLE,
                forward_rate DOUBLE,
                interpolation_method VARCHAR(20) DEFAULT 'LOG_LINEAR',
                UNIQUE KEY uk_ccy_date_tenor (ccy, curve_date, tenor),
                INDEX idx_curve_date (curve_date)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.fx_forwards (
                id INT AUTO_INCREMENT PRIMARY KEY,
                pair VARCHAR(20) NOT NULL,
                tenor VARCHAR(10) NOT NULL,
                spot_rate DOUBLE NOT NULL,
                forward_points DOUBLE NOT NULL,
                forward_rate DOUBLE NOT NULL,
                val_date DATE NOT NULL,
                UNIQUE KEY uk_pair_tenor_date (pair, tenor, val_date),
                INDEX idx_val_date (val_date)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.fx_carry_analysis (
                id INT AUTO_INCREMENT PRIMARY KEY,
                pair VARCHAR(20) NOT NULL,
                analysis_date DATE NOT NULL,
                carry_bps DOUBLE,
                carry_zscore DOUBLE,
                fwd_zscore DOUBLE,
                basis_zscore DOUBLE,
                UNIQUE KEY uk_pair_date (pair, analysis_date),
                INDEX idx_analysis_date (analysis_date)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.scenarios (
                scenario_id VARCHAR(36) PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                description TEXT,
                probability DOUBLE NOT NULL DEFAULT 0.25,
                created_by VARCHAR(50),
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                INDEX idx_name (name)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.scenario_shocks (
                id INT AUTO_INCREMENT PRIMARY KEY,
                scenario_id VARCHAR(36) NOT NULL,
                instrument VARCHAR(50) NOT NULL,
                shock_type VARCHAR(20) NOT NULL,
                shock_value DOUBLE NOT NULL,
                INDEX idx_scenario (scenario_id)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.trade_ideas (
                trade_id VARCHAR(36) PRIMARY KEY,
                name VARCHAR(200) NOT NULL,
                instrument VARCHAR(50) NOT NULL,
                asset_class VARCHAR(20) NOT NULL,
                direction DOUBLE NOT NULL,
                notional DOUBLE NOT NULL,
                sensitivity DOUBLE DEFAULT 1.0,
                source VARCHAR(50),
                source_id VARCHAR(36),
                status VARCHAR(20) DEFAULT 'active',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                INDEX idx_status (status),
                INDEX idx_asset_class (asset_class)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.scenario_results (
                id INT AUTO_INCREMENT PRIMARY KEY,
                trade_id VARCHAR(36) NOT NULL,
                scenario_id VARCHAR(36) NOT NULL,
                pnl DOUBLE NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uk_trade_scenario (trade_id, scenario_id)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.trade_scenario_summary (
                trade_id VARCHAR(36) PRIMARY KEY,
                expected_pnl DOUBLE,
                pnl_std DOUBLE,
                scenario_sharpe DOUBLE,
                best_scenario VARCHAR(100),
                analyzed_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.risk_metrics (
                id INT AUTO_INCREMENT PRIMARY KEY,
                portfolio_id VARCHAR(50) NOT NULL,
                metric_date DATE NOT NULL,
                var_95 DOUBLE,
                var_99 DOUBLE,
                cvar_95 DOUBLE,
                cvar_99 DOUBLE,
                max_drawdown DOUBLE,
                sharpe_ratio DOUBLE,
                sortino_ratio DOUBLE,
                UNIQUE KEY uk_portfolio_date (portfolio_id, metric_date),
                INDEX idx_metric_date (metric_date)
            )
        """))
        
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.vol_surfaces (
                id INT AUTO_INCREMENT PRIMARY KEY,
                pair VARCHAR(20) NOT NULL,
                tenor VARCHAR(10) NOT NULL,
                surface_date DATE NOT NULL,
                atm_vol DOUBLE,
                rr_25_vol DOUBLE,
                bf_25_vol DOUBLE,
                UNIQUE KEY uk_pair_tenor_date (pair, tenor, surface_date),
                INDEX idx_surface_date (surface_date)
            )
        """))
        
        conn.commit()
    
    logger.info(f"[riskv_db] All tables created in '{DB_NAME}' database.")

def seed_data(engine):
    """Pre-populate reference data tables."""
    
    with engine.connect() as conn:
        for row in MARKET_CONVENTIONS:
            conn.execute(text(f"""
                INSERT IGNORE INTO {DB_NAME}.market_day_count_conventions 
                (market_code, instrument_type, tenor_bucket, day_counter, compounding, business_day_conv, calendar)
                VALUES (:m, :i, :t, :d, :c, :b, :ca)
            """), {"m": row[0], "i": row[1], "t": row[2], "d": row[3], "c": row[4], "b": row[5], "ca": row[6]})
        
        for row in BENCHMARK_RATES:
            conn.execute(text(f"""
                INSERT IGNORE INTO {DB_NAME}.benchmark_rates 
                (ccy, rate_type, tenor, bbg_ticker, day_counter)
                VALUES (:c, :r, :t, :b, :d)
            """), {"c": row[0], "r": row[1], "t": row[2], "b": row[3], "d": row[4]})
        
        conn.commit()
    
    logger.info(f"[riskv_db] Seeded {len(MARKET_CONVENTIONS)} market conventions and {len(BENCHMARK_RATES)} benchmark rates.")

def init_duckdb() -> None:
    """Initialize DuckDB file with same schema."""
    con = duckdb.connect(DUCKDB_PATH)
    
    con.execute("CREATE TABLE IF NOT EXISTS ir_curves (ccy VARCHAR, curve_date DATE, tenor VARCHAR, zero_rate DOUBLE, discount_factor DOUBLE, forward_rate DOUBLE, interpolation_method VARCHAR)")
    con.execute("CREATE TABLE IF NOT EXISTS ir_deposits (ccy VARCHAR, tenor VARCHAR, rate DOUBLE, val_date DATE, source VARCHAR)")
    con.execute("CREATE TABLE IF NOT EXISTS ir_swaps (ccy VARCHAR, tenor VARCHAR, rate DOUBLE, val_date DATE, source VARCHAR)")
    con.execute("CREATE TABLE IF NOT EXISTS fx_forwards (pair VARCHAR, tenor VARCHAR, spot_rate DOUBLE, forward_points DOUBLE, forward_rate DOUBLE, val_date DATE)")
    con.execute("CREATE TABLE IF NOT EXISTS fx_carry_analysis (pair VARCHAR, analysis_date DATE, carry_bps DOUBLE, carry_zscore DOUBLE, fwd_zscore DOUBLE, basis_zscore DOUBLE)")
    con.execute("CREATE TABLE IF NOT EXISTS risk_metrics (portfolio_id VARCHAR, metric_date DATE, var_95 DOUBLE, var_99 DOUBLE, cvar_95 DOUBLE, cvar_99 DOUBLE, max_drawdown DOUBLE, sharpe_ratio DOUBLE, sortino_ratio DOUBLE)")
    con.execute("CREATE TABLE IF NOT EXISTS vol_surfaces (pair VARCHAR, tenor VARCHAR, surface_date DATE, atm_vol DOUBLE, rr_25_vol DOUBLE, bf_25_vol DOUBLE)")
    
    con.execute("CREATE INDEX IF NOT EXISTS idx_ir_curves_date ON ir_curves(curve_date)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_ir_curves_ccy ON ir_curves(ccy)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_fx_carry_date ON fx_carry_analysis(analysis_date)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_risk_metrics_date ON risk_metrics(metric_date)")
    
    con.close()
    logger.info(f"[riskv_db] DuckDB file initialized at {DUCKDB_PATH}")

def sync_to_duckdb(engine: Any) -> None:
    """Sync historical data from MariaDB to DuckDB."""
    con = duckdb.connect(DUCKDB_PATH)
    
    tables = ['ir_deposits', 'ir_swaps', 'ir_curves', 'fx_forwards', 'fx_carry_analysis', 'risk_metrics', 'vol_surfaces']
    allowed_tables = set(tables)

    for table in tables:
        if table not in allowed_tables:
            continue
        try:
            df = pd.read_sql(f"SELECT * FROM {DB_NAME}.{table}", engine)
            if not df.empty:
                con.execute(f"DELETE FROM {table}")
                con.execute(f"INSERT INTO {table} SELECT * FROM df")
                logger.info(f"[riskv_db] Synced {len(df)} rows to DuckDB.{table}")
        except Exception as e:
            logger.warning(f"[riskv_db] Could not sync {table}: {e}")
    
    con.close()

def init_db():
    """Main initialization function."""
    logger.info("=" * 60)
    logger.info("RiskV Database Initialization")
    logger.info("=" * 60)
    
    logger.info("\n[1/5] Creating database...")
    
    logger.info("\n[2/5] Creating tables...")
    
    logger.info("\n[3/5] Seeding reference data...")
    
    logger.info("\n[4/5] Initializing DuckDB...")
    
    logger.info("\n[5/5] Syncing to DuckDB...")
    
    
    logger.info("\n" + "=" * 60)
    logger.info("RiskV Database Initialization Complete!")
    logger.info(f"MariaDB: {DB_NAME} database")
    logger.info(f"DuckDB: {DUCKDB_PATH}")
    logger.info("=" * 60)
    
    print("\n[1/5] Creating database...")
    engine = create_database()
    
    print("\n[2/5] Creating tables...")
    create_tables(engine)
    
    print("\n[3/5] Seeding reference data...")
    seed_data(engine)
    
    print("\n[4/5] Initializing DuckDB...")
    init_duckdb()
    
    print("\n[5/5] Syncing to DuckDB...")
    sync_to_duckdb(engine)
    
    engine.dispose()
    
    print("\n" + "=" * 60)
    print("RiskV Database Initialization Complete!")
    print(f"MariaDB: {DB_NAME} database")
    print(f"DuckDB: {DUCKDB_PATH}")
    print("=" * 60)

if __name__ == "__main__":
    init_db()
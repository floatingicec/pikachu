import sys
import os
import logging
from sqlalchemy import text

sys.path.insert(0, r"U:\PythonN")
from src.core.db_pool import get_pooled_engine

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

def migrate():
    engine = get_pooled_engine('pikachu_v2', 'maria')
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS fx_signal_log (
                signal_id VARCHAR(36) PRIMARY KEY,
                timestamp DATETIME,
                pair VARCHAR(10),
                direction VARCHAR(10),
                strategy VARCHAR(50),
                confidence DOUBLE,
                entry_price DOUBLE,
                target_price DOUBLE,
                stop_price DOUBLE,
                rationale TEXT,
                is_optimal BOOLEAN,
                forward_pips_pnl DOUBLE
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS fx_active_trades (
                trade_id VARCHAR(36) PRIMARY KEY,
                signal_id VARCHAR(36),
                pair VARCHAR(10),
                direction VARCHAR(10),
                entry_date DATE,
                expiry_date DATE,
                entry_rate DOUBLE,
                current_mtm_pips DOUBLE,
                status VARCHAR(10),
                realised_pnl_pips DOUBLE,
                FOREIGN KEY (signal_id) REFERENCES fx_signal_log(signal_id)
            )
        """))
    logger.info("Migration complete: added fx_signal_log and fx_active_trades")

if __name__ == "__main__":
    migrate()

# -*- coding: utf-8 -*-
"""
Signal DB — MariaDB CRUD operations for Quant Signal Tracking
Handles persistence of signals, outcomes, and performance metrics.
"""

from __future__ import annotations

from sqlalchemy import text
import pandas as pd
from datetime import datetime
from typing import Optional, List
import json

from src.core.cfg_base import sql_maria
from .signal_engine import Signal
import logging

logger = logging.getLogger(__name__)

DB_NAME = 'pikachu_v2'

# =============================================================================
# Database Initialization
# =============================================================================

def init_db():
    """Create quant_signals database and all tables if they don't exist."""
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    
    with engine.connect() as conn:
        conn.execute(text(f"CREATE DATABASE IF NOT EXISTS {DB_NAME}"))
        conn.commit()
        
    with engine.connect() as conn:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.signals (
                signal_id     VARCHAR(36) PRIMARY KEY,
                timestamp     DATETIME NOT NULL,
                asset         VARCHAR(20) NOT NULL,
                direction     VARCHAR(10) NOT NULL,
                strategy      VARCHAR(50) NOT NULL,
                confidence    DECIMAL(5,4) NOT NULL,
                entry_price   DECIMAL(18,8) NOT NULL,
                target_price  DECIMAL(18,8),
                stop_price    DECIMAL(18,8),
                rationale     TEXT,
                meta_json     TEXT,
                status        VARCHAR(20) DEFAULT 'active',
                created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at    DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                INDEX idx_asset (asset),
                INDEX idx_strategy (strategy),
                INDEX idx_status (status),
                INDEX idx_timestamp (timestamp)
            )
        """))
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.signal_outcomes (
                outcome_id    VARCHAR(36) PRIMARY KEY,
                signal_id     VARCHAR(36) NOT NULL,
                exit_price    DECIMAL(18,8),
                exit_reason   VARCHAR(20),
                pnl_bps       DECIMAL(10,4),
                pnl_pct       DECIMAL(10,4),
                closed_at     DATETIME,
                FOREIGN KEY (signal_id) REFERENCES {DB_NAME}.signals(signal_id)
            )
        """))
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {DB_NAME}.signal_performance (
                strategy      VARCHAR(50) PRIMARY KEY,
                total_signals INT DEFAULT 0,
                hit_rate      DECIMAL(5,4),
                avg_pnl_bps   DECIMAL(10,4),
                sharpe_ratio  DECIMAL(8,4),
                max_drawdown  DECIMAL(10,4),
                updated_at    DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            )
        """))
        conn.commit()
        
    # Engine managed by pool — no dispose needed
    logger.info(f"[signal_db] Database '{DB_NAME}' initialized.")

# =============================================================================
# Signal CRUD
# =============================================================================

def save_signal(sig: Signal) -> bool:
    """Save a single Signal to the database."""
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    try:
        meta_str = json.dumps(sig.meta, default=str)
        with engine.connect() as conn:
            conn.execute(text(f"""
                INSERT INTO {DB_NAME}.signals 
                (signal_id, timestamp, asset, direction, strategy, confidence, 
                 entry_price, target_price, stop_price, rationale, meta_json, status)
                VALUES 
                (:sid, :ts, :asset, :dir, :strategy, :conf, 
                 :entry, :target, :stop, :rationale, :meta, 'active')
            """), {
                "sid": sig.signal_id,
                "ts": sig.timestamp,
                "asset": sig.asset,
                "dir": sig.direction,
                "strategy": sig.strategy,
                "conf": sig.confidence,
                "entry": sig.entry_price,
                "target": sig.target_price,
                "stop": sig.stop_price,
                "rationale": sig.rationale,
                "meta": meta_str,
            })
            conn.commit()
        pass  # Engine managed by pool
        return True
    except Exception as e:
        logger.error(f"[signal_db] save_signal error: {e}")
        pass  # Engine managed by pool
        return False


def save_signals_batch(signals: List[Signal]) -> int:
    """Save multiple signals. Returns count saved."""
    if not signals:
        return 0
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    saved = 0
    try:
        for sig in signals:
            try:
                meta_str = json.dumps(sig.meta, default=str)
                with engine.connect() as conn:
                    conn.execute(text(f"""
                        INSERT INTO {DB_NAME}.signals 
                        (signal_id, timestamp, asset, direction, strategy, confidence, 
                         entry_price, target_price, stop_price, rationale, meta_json, status)
                        VALUES 
                        (:sid, :ts, :asset, :dir, :strategy, :conf, 
                         :entry, :target, :stop, :rationale, :meta, 'active')
                    """), {
                        "sid": sig.signal_id,
                        "ts": sig.timestamp,
                        "asset": sig.asset,
                        "dir": sig.direction,
                        "strategy": sig.strategy,
                        "conf": sig.confidence,
                        "entry": sig.entry_price,
                        "target": sig.target_price,
                        "stop": sig.stop_price,
                        "rationale": sig.rationale,
                        "meta": meta_str,
                    })
                    conn.commit()
                saved += 1
            except Exception:
                pass
    finally:
        pass  # Engine managed by pool
    return saved


def get_active_signals() -> pd.DataFrame:
    """Return all active (non-closed) signals."""
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    try:
        df = pd.read_sql(text(f"SELECT * FROM {DB_NAME}.signals WHERE status='active' ORDER BY timestamp DESC"), engine)
        pass  # Engine managed by pool
        return df
    except Exception as e:
        logger.error(f"[signal_db] get_active_signals error: {e}")
        pass  # Engine managed by pool
        return pd.DataFrame()


def get_signal_history(asset: Optional[str] = None, strategy: Optional[str] = None, days: int = 90) -> pd.DataFrame:
    """Return signal history, optionally filtered by asset/strategy."""
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    try:
        query = f"SELECT * FROM {DB_NAME}.signals WHERE timestamp >= DATE_SUB(NOW(), INTERVAL :days DAY)"
        params = {"days": days}
        if asset:
            query += " AND asset = :asset"
            params["asset"] = asset
        if strategy:
            query += " AND strategy = :strategy"
            params["strategy"] = strategy
        query += " ORDER BY timestamp DESC"
        df = pd.read_sql(text(query), engine, params=params)
        pass  # Engine managed by pool
        return df
    except Exception as e:
        logger.error(f"[signal_db] get_signal_history error: {e}")
        pass  # Engine managed by pool
        return pd.DataFrame()


def close_signal(signal_id: str, exit_price: float, exit_reason: str) -> bool:
    """
    Close a signal: update status to 'closed', compute P&L, store outcome.
    exit_reason: 'target' | 'stop' | 'time' | 'manual'
    """
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    try:
        # Get the signal
        with engine.connect() as conn:
            row = conn.execute(text(f"SELECT * FROM {DB_NAME}.signals WHERE signal_id = :sid"), {"sid": signal_id}).fetchone()
            
        if row is None:
            engine.dispose()
            return False

        # Compute P&L
        entry_px = float(row[6])  # entry_price column
        direction = str(row[3])     # direction column

        if direction == 'long':
            pnl_pct = (exit_price - entry_px) / entry_px
            pnl_bps = pnl_pct * 10000
        else:  # short
            pnl_pct = (entry_px - exit_price) / entry_px
            pnl_bps = pnl_pct * 10000

        outcome_id = signal_id[:8] + "-OUT"
        closed_at = datetime.now()

        with engine.connect() as conn:
            conn.execute(text(f"UPDATE {DB_NAME}.signals SET status='closed' WHERE signal_id=:sid"), {"sid": signal_id})
            conn.execute(text(f"""
                INSERT INTO {DB_NAME}.signal_outcomes 
                (outcome_id, signal_id, exit_price, exit_reason, pnl_bps, pnl_pct, closed_at)
                VALUES (:oid, :sid, :ep, :er, :pnl_bps, :pnl_pct, :ca)
            """), {
                "oid": outcome_id, "sid": signal_id, "ep": exit_price,
                "er": exit_reason, "pnl_bps": pnl_bps, "pnl_pct": pnl_pct, "ca": closed_at
            })
            conn.commit()

        # Update performance stats
        _update_performance(row[4])  # row[4] = strategy

        pass  # Engine managed by pool
        return True
    except Exception as e:
        logger.error(f"[signal_db] close_signal error: {e}")
        pass  # Engine managed by pool
        return False


def _update_performance(strategy: str):
    """Recompute rolling performance stats for a strategy."""
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    try:
        with engine.connect() as conn:
            res = conn.execute(text(f"""
                SELECT COUNT(*) as total,
                       SUM(CASE WHEN pnl_bps > 0 THEN 1 ELSE 0 END) as hits,
                       AVG(pnl_bps) as avg_pnl,
                       STD(pnl_bps) as std_pnl
                FROM {DB_NAME}.signal_outcomes o
                JOIN {DB_NAME}.signals s ON o.signal_id = s.signal_id
                WHERE s.strategy = :str
            """), {"str": strategy}).fetchone()

        total = res[0] if res else 0
        hits = res[1] if res and res[1] else 0
        avg_pnl = res[2] if res and res[2] else 0
        std_pnl = res[3] if res and res[3] else 0

        hit_rate = (hits / total) if total > 0 else 0
        sharpe = (avg_pnl / std_pnl) if std_pnl and std_pnl > 0 else 0

        conn.execute(text(f"""
            INSERT INTO {DB_NAME}.signal_performance (strategy, total_signals, hit_rate, avg_pnl_bps, sharpe_ratio)
            VALUES (:str, :total, :hr, :avg, :sh)
            ON DUPLICATE KEY UPDATE
                total_signals=:total, hit_rate=:hr, avg_pnl_bps=:avg, sharpe_ratio=:sh
        """), {"str": strategy, "total": total, "hr": hit_rate, "avg": avg_pnl, "sh": sharpe})
        conn.commit()
        pass  # Engine managed by pool
    except Exception as e:
        logger.error(f"[signal_db] _update_performance error: {e}")
        pass  # Engine managed by pool


def get_strategy_performance() -> pd.DataFrame:
    """Return performance stats for all strategies."""
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    try:
        df = pd.read_sql(text(f"SELECT * FROM {DB_NAME}.signal_performance ORDER BY strategy"), engine)
        pass  # Engine managed by pool
        return df
    except Exception as e:
        logger.error(f"[signal_db] get_strategy_performance error: {e}")
        pass  # Engine managed by pool
        return pd.DataFrame()


def get_equity_curve(strategy: Optional[str] = None, days: int = 90) -> pd.DataFrame:
    """
    Return cumulative P&L over time for equity curve charting.
    Returns DataFrame with 'date' and 'cum_pnl_bps' columns.
    """
    from src.core.db_pool import get_pooled_engine
    engine = get_pooled_engine('', 'maria')
    try:
        params = {"days": days}
        strat_filter = ""
        if strategy:
            strat_filter = "AND s.strategy = :strategy"
            params["strategy"] = strategy
        query = f"""
            SELECT DATE(o.closed_at) as date, SUM(o.pnl_bps) as daily_pnl
            FROM {DB_NAME}.signal_outcomes o
            JOIN {DB_NAME}.signals s ON o.signal_id = s.signal_id
            WHERE o.closed_at >= DATE_SUB(NOW(), INTERVAL :days DAY) {strat_filter}
            GROUP BY DATE(o.closed_at)
            ORDER BY date
        """
        df = pd.read_sql(text(query), engine, params=params)
        if not df.empty:
            df['cum_pnl_bps'] = df['daily_pnl'].cumsum()
        pass  # Engine managed by pool
        return df
    except Exception as e:
        logger.error(f"[signal_db] get_equity_curve error: {e}")
        pass  # Engine managed by pool
        return pd.DataFrame()


# =============================================================================
# CLI Test
# =============================================================================

if __name__ == "__main__":
    print("=== Signal DB Test ===")
    init_db()
    print("Tables created. DB functions ready.")
    
    from src.strategies.signal_engine import Signal, generate_signals
    
    # Generate some test signals
    signals = generate_signals(min_confidence=0.6)
    print(f"Generated {len(signals)} signals from engine.")
    
    if signals:
        saved = save_signals_batch(signals[:3])
        print(f"Saved {saved} test signals to DB.")
    
    df = get_active_signals()
    print(f"Active signals: {len(df)}")
    
    perf = get_strategy_performance()
    print(f"Strategy performance: {len(perf)} strategies tracked")
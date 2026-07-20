from __future__ import annotations
import abc
import pandas as pd
from typing import Any, Optional
import uuid
from datetime import datetime
from sqlalchemy import text as sa_text
from src.core.db_pool import get_pooled_engine
from src.core.settings import settings
import numpy as np

class DashboardDAO(abc.ABC):
    @abc.abstractmethod
    def load_latest_carry(self) -> pd.DataFrame:
        pass
    
    @abc.abstractmethod
    def load_signal_log(self, limit: int = 200) -> pd.DataFrame:
        pass

    @abc.abstractmethod
    def load_active_trades(self) -> pd.DataFrame:
        pass
    
    @abc.abstractmethod
    def load_macro_data(self) -> pd.DataFrame:
        pass

    @abc.abstractmethod
    def log_trade_expression(self, asset_class: str, ticker: str, direction: str, entry: float, target: float, stop: float, thesis: str) -> bool:
        pass

    @abc.abstractmethod
    def get_available_symbols(self) -> list[str]:
        pass


    @abc.abstractmethod
    def get_databases(self) -> list[str]: pass

    @abc.abstractmethod
    def get_tables(self, db_name: str) -> list[str]: pass

    @abc.abstractmethod
    def get_table_data(self, db_name: str, table_name: str, limit: int, offset: int, last_seen_date: str = None) -> pd.DataFrame: pass

    @abc.abstractmethod
    def get_table_info(self, db_name: str, table_name: str) -> pd.DataFrame: pass

    @abc.abstractmethod
    def get_table_row_count(self, db_name: str, table_name: str) -> int: pass

    @abc.abstractmethod
    def load_data_from_db(self, db_name: str, table_name: str, limit: int) -> pd.DataFrame: pass

class SQLDashboardDAO(DashboardDAO):
    def _engine(self):
        return get_pooled_engine("pikachu_v2", "maria")

    def load_latest_carry(self) -> pd.DataFrame:
        q = """
            WITH ranked AS (
                SELECT pair, analysis_date, carry_bps, carry_zscore,
                       fwd_zscore, basis_zscore,
                       ROW_NUMBER() OVER (PARTITION BY pair ORDER BY analysis_date DESC) AS rn
                FROM fx_carry_analysis
            )
            SELECT pair, analysis_date, carry_bps, carry_zscore,
                   fwd_zscore, basis_zscore
            FROM ranked WHERE rn = 1
            ORDER BY carry_zscore DESC
        """
        try:
            return pd.read_sql(q, self._engine())
        except Exception:
            return pd.DataFrame()

    def load_signal_log(self, limit: int = 200) -> pd.DataFrame:
        q = """
            SELECT timestamp, pair, direction, strategy, confidence,
                   entry_price, is_optimal, forward_pips_pnl
            FROM fx_signal_log
            ORDER BY timestamp DESC
            LIMIT :lim
        """
        try:
            return pd.read_sql(q, self._engine(), params={"lim": limit})
        except Exception:
            return pd.DataFrame()

    def load_active_trades(self) -> pd.DataFrame:
        q = """
            SELECT trade_id, pair, direction, entry_date, status,
                   current_mtm_pips, realised_pnl_pips
            FROM fx_active_trades
            ORDER BY entry_date DESC
        """
        try:
            return pd.read_sql(q, self._engine())
        except Exception:
            return pd.DataFrame()

    def load_macro_data(self) -> pd.DataFrame:
        return pd.DataFrame()

    def log_trade_expression(self, asset_class: str, ticker: str, direction: str, entry: float, target: float, stop: float, thesis: str) -> bool:
        try:
            with self._engine().begin() as conn:
                from sqlalchemy import text
                conn.execute(text('''
                    CREATE TABLE IF NOT EXISTS trade_expressions (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        timestamp DATETIME,
                        asset_class VARCHAR(255),
                        ticker VARCHAR(255),
                        direction VARCHAR(50),
                        entry FLOAT,
                        target FLOAT,
                        stop FLOAT,
                        thesis TEXT
                    )
                '''))
                q = text('''
                    INSERT INTO trade_expressions (timestamp, asset_class, ticker, direction, entry, target, stop, thesis)
                    VALUES (:ts, :ac, :tck, :dir, :ent, :tgt, :stp, :thes)
                ''')
                conn.execute(q, {
                    "ts": datetime.now(),
                    "ac": asset_class,
                    "tck": ticker,
                    "dir": direction,
                    "ent": entry,
                    "tgt": target,
                    "stp": stop,
                    "thes": thesis
                })
                return True
        except Exception as e:
            print(f"DAO log_trade_expression error: {e}")
            return False

    def get_available_symbols(self) -> list[str]:
        return ['AAPL', 'MSFT', 'GOOGL', 'EURUSD', 'USDJPY']

    def get_available_symbols(self) -> list[str]:
        try:
            with self._engine().connect() as conn:
                from sqlalchemy import text
                res = conn.execute(text("SELECT DISTINCT symbol FROM daily_prices ORDER BY symbol ASC"))
                return [row[0] for row in res.fetchall() if row[0]]
        except Exception:
            return []


    def get_databases(self) -> list[str]:
        try:
            with self._engine().connect() as conn:
                from sqlalchemy import text
                res = conn.execute(text("SHOW DATABASES"))
                return [row[0] for row in res.fetchall() if row[0] not in ['information_schema', 'mysql', 'performance_schema', 'sys']]
        except Exception:
            return ['pikachu_v2', 'minute_data']

    def get_tables(self, db_name: str) -> list[str]:
        try:
            engine = get_pooled_engine(db_name)
            from sqlalchemy import inspect
            inspector = inspect(engine)
            tables = inspector.get_table_names()
            return [t for t in tables if not t.endswith('_1')]
        except Exception:
            return []

    def get_table_data(self, db_name: str, table_name: str, limit: int, offset: int, last_seen_date: str = None) -> pd.DataFrame:
        try:
            engine = get_pooled_engine(db_name)
            from sqlalchemy import text
            if last_seen_date:
                query = text(f"SELECT * FROM {table_name} WHERE datetime < :last_seen ORDER BY datetime DESC LIMIT :limit")
                params = {"limit": limit, "last_seen": last_seen_date}
            else:
                query = text(f"SELECT * FROM {table_name} LIMIT :limit OFFSET :offset")
                params = {"limit": limit, "offset": offset}
            with engine.connect() as conn:
                res = conn.execute(query, params)
                return pd.DataFrame(res.fetchall(), columns=res.keys())
        except Exception:
            return pd.DataFrame()

    def get_table_info(self, db_name: str, table_name: str) -> pd.DataFrame:
        try:
            engine = get_pooled_engine(db_name)
            from sqlalchemy import text
            query = text(f"SHOW COLUMNS FROM {table_name}")
            with engine.connect() as conn:
                res = conn.execute(query)
                return pd.DataFrame(res.fetchall(), columns=res.keys())
        except Exception:
            return pd.DataFrame()

    def get_table_row_count(self, db_name: str, table_name: str) -> int:
        try:
            engine = get_pooled_engine(db_name)
            from sqlalchemy import text
            query = text(f"SELECT COUNT(*) as cnt FROM {table_name}")
            with engine.connect() as conn:
                cnt = conn.execute(query).scalar()
            return int(cnt) if cnt else 0
        except Exception:
            return 0

    def load_data_from_db(self, db_name: str, table_name: str, limit: int) -> pd.DataFrame:
        try:
            engine = get_pooled_engine(db_name)
            from sqlalchemy import text
            query = text(f"SELECT * FROM {table_name} ORDER BY datetime DESC LIMIT :limit")
            with engine.connect() as conn:
                res = conn.execute(query, {"limit": limit})
                df = pd.DataFrame(res.fetchall(), columns=res.keys())
            if not df.empty and 'datetime' in df.columns:
                df['datetime'] = pd.to_datetime(df['datetime'], errors='coerce')
                df = df.set_index('datetime').sort_index()
                df = df[df.index.notna()]
            return df
        except Exception:
            return pd.DataFrame()

def get_dashboard_dao() -> DashboardDAO:
    return SQLDashboardDAO()

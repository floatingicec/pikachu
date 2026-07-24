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
    def load_latest_carry(self) -> pd.DataFrame: pass
    
    @abc.abstractmethod
    def load_signal_log(self, limit: int = 200) -> pd.DataFrame: pass

    @abc.abstractmethod
    def load_active_trades(self) -> pd.DataFrame: pass
    
    @abc.abstractmethod
    def load_macro_data(self) -> pd.DataFrame: pass

    @abc.abstractmethod
    def log_trade_expression(self, asset_class: str, ticker: str, direction: str, entry: float, target: float, stop: float, thesis: str) -> bool: pass

    @abc.abstractmethod
    def get_available_symbols(self) -> list[str]: pass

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

    @abc.abstractmethod
    def get_daily_prices_by_pattern(self, pattern: str, limit: int = 120) -> pd.DataFrame: pass

    @abc.abstractmethod
    def get_spx_ohlc_history(self) -> pd.DataFrame: pass

    @abc.abstractmethod
    def get_vol_indicators_history(self, symbols: tuple[str, ...] = ('VIX Index', 'MOVE Index', '.USS25 Index')) -> pd.DataFrame: pass

    @abc.abstractmethod
    def get_symbol_inventory(self, symbols: tuple[str, ...]) -> pd.DataFrame: pass

    @abc.abstractmethod
    def get_recent_ohlc(self, symbol: str, limit: int = 63) -> pd.DataFrame: pass

    @abc.abstractmethod
    def get_database_health_summary(self) -> tuple[int, Any, pd.DataFrame]: pass

    @abc.abstractmethod
    def get_daily_prices_summary(self) -> dict[str, Any]: pass

    @abc.abstractmethod
    def get_ingestion_active_symbols(self, limit: int = 40) -> list[str]: pass

    @abc.abstractmethod
    def upsert_daily_prices(self, records: list[dict[str, Any]]) -> int: pass


class SQLDashboardDAO(DashboardDAO):
    def _engine(self):
        return get_pooled_engine("pikachu_v2", "maria")

    def _validate_table_name(self, db_name: str, table_name: str) -> bool:
        """Validates that a table name exists in the database to prevent SQL injection."""
        tables = self.get_tables(db_name)
        if table_name not in tables:
            raise ValueError(f"Invalid or unauthorized table name: {table_name}")
        return True

    def load_latest_carry(self) -> pd.DataFrame:
        q = sa_text("""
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
        """)
        try:
            return pd.read_sql(q, self._engine())
        except Exception:
            return pd.DataFrame()

    def load_signal_log(self, limit: int = 200) -> pd.DataFrame:
        q = sa_text("""
            SELECT timestamp, pair, direction, strategy, confidence,
                   entry_price, is_optimal, forward_pips_pnl
            FROM fx_signal_log
            ORDER BY timestamp DESC
            LIMIT :lim
        """)
        try:
            return pd.read_sql(q, self._engine(), params={"lim": limit})
        except Exception:
            return pd.DataFrame()

    def load_active_trades(self) -> pd.DataFrame:
        q = sa_text("""
            SELECT trade_id, pair, direction, entry_date, status,
                   current_mtm_pips, realised_pnl_pips
            FROM fx_active_trades
            ORDER BY entry_date DESC
        """)
        try:
            return pd.read_sql(q, self._engine())
        except Exception:
            return pd.DataFrame()

    def load_macro_data(self) -> pd.DataFrame:
        return pd.DataFrame()

    def log_trade_expression(self, asset_class: str, ticker: str, direction: str, entry: float, target: float, stop: float, thesis: str) -> bool:
        try:
            with self._engine().begin() as conn:
                conn.execute(sa_text('''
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
                q = sa_text('''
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
        try:
            with self._engine().connect() as conn:
                res = conn.execute(sa_text("SELECT DISTINCT symbol FROM daily_prices ORDER BY symbol ASC"))
                return [row[0] for row in res.fetchall() if row[0]]
        except Exception:
            return []

    def get_databases(self) -> list[str]:
        try:
            with self._engine().connect() as conn:
                res = conn.execute(sa_text("SHOW DATABASES"))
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
            self._validate_table_name(db_name, table_name)
            engine = get_pooled_engine(db_name)
            if last_seen_date:
                query = sa_text(f"SELECT * FROM {table_name} WHERE datetime < :last_seen ORDER BY datetime DESC LIMIT :limit")
                params = {"limit": limit, "last_seen": last_seen_date}
            else:
                query = sa_text(f"SELECT * FROM {table_name} LIMIT :limit OFFSET :offset")
                params = {"limit": limit, "offset": offset}
            with engine.connect() as conn:
                res = conn.execute(query, params)
                return pd.DataFrame(res.fetchall(), columns=res.keys())
        except Exception:
            return pd.DataFrame()

    def get_table_info(self, db_name: str, table_name: str) -> pd.DataFrame:
        try:
            self._validate_table_name(db_name, table_name)
            engine = get_pooled_engine(db_name)
            query = sa_text(f"SHOW COLUMNS FROM {table_name}")
            with engine.connect() as conn:
                res = conn.execute(query)
                return pd.DataFrame(res.fetchall(), columns=res.keys())
        except Exception:
            return pd.DataFrame()

    def get_table_row_count(self, db_name: str, table_name: str) -> int:
        try:
            self._validate_table_name(db_name, table_name)
            engine = get_pooled_engine(db_name)
            query = sa_text(f"SELECT COUNT(*) as cnt FROM {table_name}")
            with engine.connect() as conn:
                cnt = conn.execute(query).scalar()
            return int(cnt) if cnt else 0
        except Exception:
            return 0

    def load_data_from_db(self, db_name: str, table_name: str, limit: int) -> pd.DataFrame:
        try:
            self._validate_table_name(db_name, table_name)
            engine = get_pooled_engine(db_name)
            query = sa_text(f"SELECT * FROM {table_name} ORDER BY datetime DESC LIMIT :limit")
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

    def get_daily_prices_by_pattern(self, pattern: str, limit: int = 120) -> pd.DataFrame:
        q = sa_text("SELECT trade_date, close_price FROM daily_prices WHERE symbol LIKE :s ORDER BY trade_date DESC LIMIT :lim")
        try:
            with self._engine().connect() as conn:
                return pd.read_sql(q, conn, params={"s": pattern, "lim": limit})
        except Exception as e:
            print(f"DAO get_daily_prices_by_pattern error: {e}")
            return pd.DataFrame()

    def get_spx_ohlc_history(self) -> pd.DataFrame:
        q = sa_text("""
            SELECT trade_date, close_price
            FROM daily_prices
            WHERE symbol = 'SPX Index' AND field LIKE '%OHLC%'
            ORDER BY trade_date ASC
        """)
        try:
            with self._engine().connect() as conn:
                return pd.read_sql_query(q, conn)
        except Exception as e:
            print(f"DAO get_spx_ohlc_history error: {e}")
            return pd.DataFrame()

    def get_vol_indicators_history(self, symbols: tuple[str, ...] = ('VIX Index', 'MOVE Index', '.USS25 Index')) -> pd.DataFrame:
        q = sa_text("""
            SELECT symbol, trade_date, close_price
            FROM daily_prices
            WHERE symbol IN :syms
              AND field LIKE '%OHLC%'
            ORDER BY trade_date ASC
        """)
        try:
            with self._engine().connect() as conn:
                return pd.read_sql_query(q, conn, params={"syms": tuple(symbols)})
        except Exception as e:
            print(f"DAO get_vol_indicators_history error: {e}")
            return pd.DataFrame()

    def get_symbol_inventory(self, symbols: tuple[str, ...]) -> pd.DataFrame:
        q = sa_text("""
            SELECT symbol, COUNT(*) as cnt, MIN(trade_date) as min_date, MAX(trade_date) as max_date
            FROM daily_prices
            WHERE symbol IN :syms
            GROUP BY symbol
        """)
        try:
            with self._engine().connect() as conn:
                return pd.read_sql_query(q, conn, params={"syms": tuple(symbols)})
        except Exception as e:
            print(f"DAO get_symbol_inventory error: {e}")
            return pd.DataFrame()

    def get_recent_ohlc(self, symbol: str, limit: int = 63) -> pd.DataFrame:
        q = sa_text("SELECT trade_date, close_price, open_price, high_price, low_price FROM daily_prices WHERE symbol = :t ORDER BY trade_date DESC LIMIT :lim")
        try:
            with self._engine().connect() as conn:
                return pd.read_sql(q, conn, params={"t": symbol, "lim": limit})
        except Exception as e:
            print(f"DAO get_recent_ohlc error: {e}")
            return pd.DataFrame()

    def get_database_health_summary(self) -> tuple[int, Any, pd.DataFrame]:
        try:
            with self._engine().connect() as conn:
                res_prices = conn.execute(sa_text("SELECT COUNT(*) FROM daily_prices")).fetchone()
                count_prices = res_prices[0] if res_prices else 0

                count_llm = 0
                try:
                    res_llm = conn.execute(sa_text("SELECT COUNT(*) FROM llm_runs")).fetchone()
                    count_llm = res_llm[0] if res_llm else 0
                except Exception as e:
                    if "no such table" in str(e).lower() or "doesn't exist" in str(e).lower():
                        count_llm = "Table missing"
                    else:
                        raise e

                df_sample = pd.DataFrame(conn.execute(sa_text("SELECT * FROM daily_prices ORDER BY trade_date DESC LIMIT 5")).fetchall())
                return count_prices, count_llm, df_sample
        except Exception as e:
            print(f"DAO get_database_health_summary error: {e}")
            return 0, "Error", pd.DataFrame()

    def get_daily_prices_summary(self) -> dict[str, Any]:
        try:
            with self._engine().connect() as conn:
                total_cnt = pd.read_sql(sa_text("SELECT COUNT(*) as cnt FROM daily_prices"), conn)['cnt'].iloc[0]
                ticker_cnt = pd.read_sql(sa_text("SELECT COUNT(DISTINCT symbol) as cnt FROM daily_prices"), conn)['cnt'].iloc[0]
                max_date = pd.read_sql(sa_text("SELECT MAX(trade_date) as max_date FROM daily_prices"), conn)['max_date'].iloc[0]

                summary_df = pd.read_sql(sa_text("""
                    SELECT 
                        CASE 
                            WHEN symbol LIKE '%%Curncy%%' THEN 'FX Spot & Options'
                            WHEN symbol LIKE '%%Index%%' THEN 'Rates & Macro Indices'
                            WHEN symbol LIKE '%%Equity%%' THEN 'Equities & ETFs'
                            ELSE 'Commodities & Other'
                        END as `Asset Class`,
                        COUNT(DISTINCT symbol) as `Active Tickers`,
                        COUNT(*) as `Total Records`,
                        MAX(trade_date) as `Latest Trade Date`
                    FROM daily_prices
                    GROUP BY 1
                    ORDER BY `Total Records` DESC
                """), conn)

                recent_df = pd.read_sql(sa_text("""
                    SELECT symbol as `Ticker`, MAX(trade_date) as `Latest Date`, COUNT(*) as `Records`
                    FROM daily_prices
                    GROUP BY symbol
                    ORDER BY `Latest Date` DESC, `Records` DESC
                    LIMIT 10
                """), conn)

                return {
                    "total_cnt": total_cnt,
                    "ticker_cnt": ticker_cnt,
                    "max_date": max_date,
                    "summary_df": summary_df,
                    "recent_df": recent_df
                }
        except Exception as e:
            print(f"DAO get_daily_prices_summary error: {e}")
            return {"total_cnt": 0, "ticker_cnt": 0, "max_date": "N/A", "summary_df": pd.DataFrame(), "recent_df": pd.DataFrame()}

    def get_ingestion_active_symbols(self, limit: int = 40) -> list[str]:
        try:
            with self._engine().connect() as conn:
                res = conn.execute(sa_text("SELECT DISTINCT symbol FROM daily_prices WHERE symbol LIKE '%Curncy%' OR symbol LIKE '%Index%' OR symbol LIKE '%Equity%' ORDER BY trade_date DESC LIMIT :limit"), {"limit": limit}).fetchall()
                return [r[0] for r in res]
        except Exception as e:
            print(f"DAO get_ingestion_active_symbols error: {e}")
            return []

    def upsert_daily_prices(self, records: list[dict[str, Any]]) -> int:
        if not records:
            return 0
        stmt = sa_text("""
            INSERT INTO daily_prices (symbol, field, trade_date, open_price, high_price, low_price, close_price, source)
            VALUES (:symbol, 'OHLC', :trade_date, :open_price, :high_price, :low_price, :close_price, 'BLOOMBERG')
            ON DUPLICATE KEY UPDATE 
                open_price = VALUES(open_price),
                high_price = VALUES(high_price),
                low_price = VALUES(low_price),
                close_price = VALUES(close_price)
        """)
        try:
            with self._engine().connect() as conn:
                conn.execute(stmt, records)
                conn.commit()
            return len(records)
        except Exception as e:
            print(f"DAO upsert_daily_prices error: {e}")
            return 0

def get_dashboard_dao() -> DashboardDAO:
    return SQLDashboardDAO()


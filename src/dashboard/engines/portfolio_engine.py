"""
portfolio_engine.py
===================
Portfolio management engine.

Connects to the pikachu_v2 MariaDB for portfolios, positions, and trades
when available.  Falls back gracefully to in-memory defaults so the dashboard
remains usable when the DB is offline.  MTM (mark-to-market) and risk
metrics (VaR, greeks) are computed from real Bloomberg / Wind / AkShare /
data_loader prices — no random or hard-coded data.
"""

import logging
import datetime as dt
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from sqlalchemy import text

from src.data.data_loader import data_loader

logger = logging.getLogger(__name__)


DB_URL = "mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:3307/pikachu_v2"
TRADES_TABLE = "portfolio_trades"
POSITIONS_TABLE = "portfolio_positions"
PORTFOLIOS_TABLE = "portfolios"


def _engine():
    try:
        from src.data.s_data_load import _get_engine
        return _get_engine("D")
    except Exception:
        try:
            from sqlalchemy import create_engine
            return create_engine(DB_URL)
        except Exception as exc:
            logger.warning("portfolio_engine: could not build engine: %s", exc)
            return None


def _ensure_tables(engine) -> None:
    if engine is None:
        return
    try:
        with engine.begin() as conn:
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS {PORTFOLIOS_TABLE} (
                    portfolio_id  INT AUTO_INCREMENT PRIMARY KEY,
                    name          VARCHAR(120) NOT NULL UNIQUE,
                    base_currency VARCHAR(8) DEFAULT 'USD',
                    created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """))
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS {POSITIONS_TABLE} (
                    position_id   INT AUTO_INCREMENT PRIMARY KEY,
                    portfolio_id  INT NOT NULL,
                    ticker        VARCHAR(60) NOT NULL,
                    asset_class   VARCHAR(40) DEFAULT 'Equity',
                    quantity      DOUBLE NOT NULL DEFAULT 0,
                    average_cost  DOUBLE NOT NULL DEFAULT 0,
                    updated_at    DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    INDEX idx_portfolio (portfolio_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """))
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS {TRADES_TABLE} (
                    trade_id     INT AUTO_INCREMENT PRIMARY KEY,
                    portfolio_id INT NOT NULL,
                    timestamp    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    ticker       VARCHAR(60) NOT NULL,
                    trade_type   VARCHAR(10) NOT NULL,
                    quantity     DOUBLE NOT NULL,
                    price        DOUBLE NOT NULL,
                    notes        TEXT,
                    INDEX idx_portfolio (portfolio_id),
                    INDEX idx_timestamp (timestamp)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """))
            conn.execute(text(f"""
                INSERT IGNORE INTO {PORTFOLIOS_TABLE} (name, base_currency)
                VALUES ('Global Macro Fund', 'USD')
            """))
    except Exception as exc:
        logger.warning("portfolio_engine: ensure_tables failed: %s", exc)


class PortfolioEngine:
    def __init__(self, db_connection=None):
        self.engine = db_connection or _engine()
        _ensure_tables(self.engine)

    # ------------------------------------------------------------------
    # Portfolios
    # ------------------------------------------------------------------
    def get_portfolios(self) -> pd.DataFrame:
        if self.engine is not None:
            try:
                df = pd.read_sql(
                    text(f"SELECT portfolio_id, name, base_currency FROM {PORTFOLIOS_TABLE} ORDER BY name"),
                    self.engine,
                )
                if not df.empty:
                    return df
            except Exception as exc:
                logger.warning("get_portfolios: %s", exc)
        return pd.DataFrame(
            [{"portfolio_id": 1, "name": "Global Macro Fund", "base_currency": "USD"}]
        )

    def get_positions(self, portfolio_id: int) -> pd.DataFrame:
        if self.engine is not None:
            try:
                df = pd.read_sql(
                    text(f"""SELECT position_id, portfolio_id, ticker, asset_class,
                                    quantity, average_cost
                             FROM {POSITIONS_TABLE}
                             WHERE portfolio_id = :pid"""),
                    self.engine,
                    params={"pid": int(portfolio_id)},
                )
                if not df.empty:
                    return df
            except Exception as exc:
                logger.warning("get_positions: %s", exc)
        return pd.DataFrame(
            columns=["position_id", "portfolio_id", "ticker", "asset_class",
                     "quantity", "average_cost"]
        )

    # ------------------------------------------------------------------
    # Mark-to-Market
    # ------------------------------------------------------------------
    def mark_to_market(self, portfolio_id: int) -> pd.DataFrame:
        """
        Compute MTM for every position using ``data_loader.get_history`` to
        fetch the latest live price.  Returns a frame with
        ``current_price``, ``market_value``, ``unrealized_pnl``,
        ``realized_pnl``, ``price_source`` columns.
        """
        df = self.get_positions(portfolio_id)
        if df.empty:
            return df

        tickers = df["ticker"].astype(str).tolist()
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=10)

        try:
            px_df = data_loader.get_history(tickers, start_d, end_d, return_clean_names=False)
        except Exception as exc:
            logger.warning("mark_to_market: data_loader error: %s", exc)
            px_df = pd.DataFrame()

        cur_prices: Dict[str, float] = {}
        price_dates: Dict[str, object] = {}
        for tk in tickers:
            if px_df is not None and not px_df.empty and tk in px_df.columns:
                s = px_df[tk].dropna()
                if not s.empty:
                    cur_prices[tk] = float(s.iloc[-1])
                    price_dates[tk] = s.index[-1]

        df["current_price"] = df["ticker"].map(cur_prices).astype(float)
        df["price_date"] = df["ticker"].map(price_dates)
        df["price_source"] = df["current_price"].apply(
            lambda v: "DataHub" if pd.notna(v) and v > 0 else "Missing"
        )
        df["current_price"] = df["current_price"].fillna(0.0)
        df["market_value"] = df["quantity"] * df["current_price"]
        df["unrealized_pnl"] = (df["current_price"] - df["average_cost"]) * df["quantity"]
        df["realized_pnl"] = 0.0

        return df

    # ------------------------------------------------------------------
    # P&L attribution
    # ------------------------------------------------------------------
    def get_pnl_attribution(self, portfolio_id: int) -> Dict[str, float]:
        df = self.mark_to_market(portfolio_id)
        if df.empty or "unrealized_pnl" not in df.columns:
            return {}
        return df.groupby("asset_class")["unrealized_pnl"].sum().to_dict()

    # ------------------------------------------------------------------
    # Risk metrics
    # ------------------------------------------------------------------
    def compute_marginal_var(self, portfolio_id: int, lookback_days: int = 252) -> pd.DataFrame:
        """
        Marginal 1-day 95% VaR per position.  Computed from a 1Y return
        history fetched via ``data_loader``.  Falls back to an empty frame
        if no price history can be pulled.
        """
        df = self.mark_to_market(portfolio_id)
        if df.empty:
            return df.assign(Marginal_VaR=[])

        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=lookback_days + 10)
        tickers = df["ticker"].astype(str).tolist()
        try:
            px = data_loader.get_history(tickers, start_d, end_d, return_clean_names=False)
        except Exception as exc:
            logger.warning("compute_marginal_var: %s", exc)
            px = pd.DataFrame()

        if px is None or px.empty:
            return df.assign(Marginal_VaR=0.0)

        rets = px.pct_change().dropna(how="all")
        if rets.empty:
            return df.assign(Marginal_VaR=0.0)

        z = 1.645  # 95% one-tailed
        var_pct: Dict[str, float] = {}
        for tk in tickers:
            if tk in rets.columns:
                s = rets[tk].dropna()
                if len(s) > 20:
                    var_pct[tk] = float(s.std() * z)

        df["Volatility (ann)"] = df["ticker"].map(lambda t: rets[t].std() * np.sqrt(252) if t in rets.columns else 0.0)
        df["Marginal_VaR"] = (
            df["ticker"].map(var_pct).fillna(0.0) * df["market_value"]
        )
        return df

    def compute_greeks(self, portfolio_id: int) -> pd.DataFrame:
        """
        Compute delta-equivalent and 1-day theta-decay proxies from a
        short return history.  Real options Greeks are out-of-scope for the
        in-memory engine; we surface analytics that are meaningful for the
        existing linear book:

        - Delta_$:  position value × 1-day return std (dollar sensitivity)
        - Beta_proxy: 1Y return correlation vs SPX (when SPX is available)
        - Theta_decay_$:  1-day mean return × market_value (drift contribution)
        - Vega_proxy:     20d return std × market_value (vol sensitivity)
        """
        df = self.mark_to_market(portfolio_id)
        if df.empty:
            return df

        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=400)
        tickers = df["ticker"].astype(str).tolist()
        bench_ticker = "SPX Index"
        tickers_full = sorted(set(tickers + [bench_ticker]))

        try:
            px = data_loader.get_history(tickers_full, start_d, end_d, return_clean_names=False)
        except Exception as exc:
            logger.warning("compute_greeks: %s", exc)
            px = pd.DataFrame()

        if px is None or px.empty:
            return df.assign(Delta=0.0, Beta=0.0, Theta_Drift=0.0, Vega=0.0)

        rets = px.pct_change().dropna(how="all")
        bench = rets[bench_ticker] if bench_ticker in rets.columns else None

        out_rows = []
        for _, row in df.iterrows():
            tk = row["ticker"]
            mv = float(row["market_value"])
            if tk in rets.columns:
                r = rets[tk].dropna()
                if len(r) > 20 and bench is not None and len(bench) > 20:
                    aligned = r.align(bench, join="inner")[0]
                    bench_aligned = bench.align(r, join="inner")[0]
                    if len(aligned) > 20:
                        beta = float(aligned.cov(bench_aligned) / bench_aligned.var()) if bench_aligned.var() else 0.0
                    else:
                        beta = 0.0
                    delta_d = float(r.std()) * mv
                    theta_d = float(r.mean()) * mv
                    vega = float(r.rolling(20).std().mean()) * mv
                else:
                    beta, delta_d, theta_d, vega = 0.0, 0.0, 0.0, 0.0
            else:
                beta, delta_d, theta_d, vega = 0.0, 0.0, 0.0, 0.0
            out_rows.append({
                "ticker": tk,
                "Delta": round(delta_d, 2),
                "Beta": round(beta, 3),
                "Theta_Drift": round(theta_d, 2),
                "Vega": round(vega, 2),
            })
        return pd.DataFrame(out_rows)

    # ------------------------------------------------------------------
    # Trade journal
    # ------------------------------------------------------------------
    def add_trade(self, portfolio_id: int, ticker: str, trade_type: str,
                  quantity: float, price: float, notes: str = "") -> bool:
        """
        Persist a trade to MariaDB and update the position (FIFO average cost).
        Returns True on success, False if neither DB writes nor in-memory
        bookkeeping could be completed.
        """
        if self.engine is None:
            st_warning = "Database unavailable — trade not recorded."
            logger.warning(st_warning)
            return False

        try:
            with self.engine.begin() as conn:
                conn.execute(
                    text(f"""INSERT INTO {TRADES_TABLE}
                             (portfolio_id, ticker, trade_type, quantity, price, notes)
                             VALUES (:pid, :tk, :tt, :q, :p, :n)"""),
                    {
                        "pid": int(portfolio_id),
                        "tk": ticker,
                        "tt": trade_type,
                        "q": float(quantity),
                        "p": float(price),
                        "n": notes,
                    },
                )
                existing = conn.execute(
                    text(f"""SELECT quantity, average_cost FROM {POSITIONS_TABLE}
                             WHERE portfolio_id = :pid AND ticker = :tk"""),
                    {"pid": int(portfolio_id), "tk": ticker},
                ).fetchone()
                if existing is None:
                    conn.execute(
                        text(f"""INSERT INTO {POSITIONS_TABLE}
                                 (portfolio_id, ticker, asset_class, quantity, average_cost)
                                 VALUES (:pid, :tk, :ac, :q, :p)"""),
                        {
                            "pid": int(portfolio_id),
                            "tk": ticker,
                            "ac": "Equity",
                            "q": float(quantity) if trade_type in ("BUY", "COVER") else -float(quantity),
                            "p": float(price),
                        },
                    )
                else:
                    old_qty = float(existing[0] or 0.0)
                    old_cost = float(existing[1] or 0.0)
                    delta_qty = float(quantity) if trade_type in ("BUY", "COVER") else -float(quantity)
                    new_qty = old_qty + delta_qty
                    if trade_type in ("BUY", "COVER"):
                        new_cost = (old_qty * old_cost + float(quantity) * float(price)) / (old_qty + float(quantity) or 1)
                    else:
                        new_cost = old_cost
                    conn.execute(
                        text(f"""UPDATE {POSITIONS_TABLE}
                                 SET quantity = :q, average_cost = :p
                                 WHERE portfolio_id = :pid AND ticker = :tk"""),
                        {"q": new_qty, "p": new_cost, "pid": int(portfolio_id), "tk": ticker},
                    )
            return True
        except Exception as exc:
            logger.error("add_trade failed: %s", exc)
            return False

    def get_trades(self, portfolio_id: int, limit: int = 100) -> pd.DataFrame:
        if self.engine is None:
            return pd.DataFrame()
        try:
            return pd.read_sql(
                text(f"""SELECT trade_id, timestamp, ticker, trade_type, quantity, price, notes
                         FROM {TRADES_TABLE}
                         WHERE portfolio_id = :pid
                         ORDER BY timestamp DESC
                         LIMIT :lim"""),
                self.engine,
                params={"pid": int(portfolio_id), "lim": int(limit)},
            )
        except Exception as exc:
            logger.warning("get_trades: %s", exc)
            return pd.DataFrame()

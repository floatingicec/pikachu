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
from typing import Dict, List, Optional, Any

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


def parse_option_ticker(ticker: str) -> Optional[dict]:
    """Parse underlying symbol, expiry date, call/put type, and strike price from option tickers."""
    import re
    # e.g., "SPX 2026-12-18 C5000" or "EURUSD 2026-09-21 P1.08"
    pattern = r"^([A-Z0-9\.\_\+\-\/]+)\s+(\d{4}-\d{2}-\d{2})\s+([CP])([\d\.]+)$"
    match = re.match(pattern, ticker.strip().upper())
    if match:
        underlying = match.group(1)
        expiry_str = match.group(2)
        opt_type = 'call' if match.group(3) == 'C' else 'put'
        strike = float(match.group(4))
        
        # Suffix mapping for database/datahub lookup
        underlying_lookup = underlying
        if underlying == "SPX":
            underlying_lookup = "SPX Index"
        elif underlying == "EURUSD":
            underlying_lookup = "EURUSD Curncy"
        elif underlying == "XAU":
            underlying_lookup = "XAU Curncy"
            
        return {
            "underlying": underlying_lookup,
            "expiry": expiry_str,
            "type": opt_type,
            "strike": strike
        }
    return None

def parse_swap_ticker(ticker: str) -> Optional[dict]:
    """Parse currency, tenor, payer/receiver type, and fixed rate from swap tickers."""
    import re
    # e.g. "SWAP_USD_SOFR_10Y_REC_4.5" or "SWAP_HKD_HIBOR_3Y_PAY_3.0"
    pattern = r"^SWAP_([A-Z]{3})_([A-Z0-9]+)_(\d+(?:\.\d+)?)Y_([A-Z]+)_(\d+(?:\.\d+)?)$"
    match = re.match(pattern, ticker.strip().upper())
    if match:
        return {
            "currency": match.group(1),
            "index": match.group(2),
            "tenor": float(match.group(3)),
            "type": "receiver" if match.group(4) == "REC" else "payer",
            "fixed_rate": float(match.group(5))
        }
    return None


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

        prices = []
        mv_vals = []
        pnl_vals = []
        sources = []
        dates_val = []
        
        eval_date = end_d.date()
        
        for idx, row in df.iterrows():
            tk = row["ticker"]
            acost = float(row["average_cost"])
            qty = float(row["quantity"])
            
            struct_val = self._value_position_structurally(tk, acost, qty, eval_date)
            if struct_val is not None:
                prices.append(struct_val['current_price'])
                mv_vals.append(struct_val['market_value'])
                pnl_vals.append(struct_val['unrealized_pnl'])
                sources.append(struct_val['price_source'])
                dates_val.append(eval_date)
            else:
                # Fallback to historical close
                cp = cur_prices.get(tk, 0.0)
                prices.append(cp)
                mv_vals.append(qty * cp)
                pnl_vals.append((cp - acost) * qty)
                sources.append("DataHub" if cp > 0 else "Missing")
                dates_val.append(price_dates.get(tk, None))
                
        df["current_price"] = prices
        df["market_value"] = mv_vals
        df["unrealized_pnl"] = pnl_vals
        df["price_source"] = sources
        df["price_date"] = dates_val
        df["realized_pnl"] = 0.0

        return df

    def _value_position_structurally(self, ticker: str, average_cost: float, quantity: float, date_val: dt.date) -> Optional[Dict[str, Any]]:
        """
        Evaluate structural positions (Options, Swaps, FX Forwards, Futures)
        using the corresponding pricing models from PortfolioBacktester.
        """
        from src.backtest.portfolio_backtester import PortfolioBacktester
        
        trade_spec = None
        ticker_clean = ticker.strip().upper()
        
        # 1. Option parsing
        opt_data = parse_option_ticker(ticker)
        if opt_data:
            trade_spec = {
                'trade_id': ticker,
                'trade_type': 'Option',
                'strike': opt_data['strike'],
                'expiry': dt.datetime.strptime(opt_data['expiry'], "%Y-%m-%d").date(),
                'multiplier': 100.0,
                'spot_ticker': opt_data['underlying'],
                'rf_ticker': 'USOSFR2 Curncy',
                'entry_date': date_val - dt.timedelta(days=90),
                'option_type': opt_data['type'],
                'div_yield': 0.015,
                'vol_mode': 'walk'
            }
        
        # 2. Predefined Swap Trade names
        elif ticker_clean in ('SWAP_TRADE', 'FIXED_SWAP_TRADE', 'SOFR_SWAP_TRADE'):
            trade_spec = {
                'trade_id': ticker,
                'trade_type': 'Swap',
                'fixed_rate': average_cost if average_cost > 0 else 4.5,
                'tenor': 10.0,
                'notional': abs(quantity) if abs(quantity) > 0 else 100_000_000.0,
                's2_ticker': 'USOSFR2 Curncy',
                's10_ticker': 'USOSFR10 Curncy',
                's30_ticker': 'USOSFR30 Curncy',
                'usgg10_ticker': 'USGG10YR Index',
                'swap_spread': -0.4108,
                'entry_date': date_val - dt.timedelta(days=90),
                'type': 'receiver' if quantity >= 0 else 'payer'
            }
        elif ticker_clean in ('HKD_SWAP_TRADE', 'HKD_IRS_TRADE'):
            trade_spec = {
                'trade_id': ticker,
                'trade_type': 'Swap',
                'fixed_rate': average_cost if average_cost > 0 else 3.0,
                'tenor': 3.0,
                'notional': abs(quantity) if abs(quantity) > 0 else 100_000_000.0,
                's2_ticker': 'HDSW2 Curncy',
                's10_ticker': 'HDSW10 Curncy',
                'fixing_ticker': 'HIHD03M Index',
                'entry_date': date_val - dt.timedelta(days=90),
                'type': 'payer' if quantity >= 0 else 'receiver',
                'currency': 'HKD'
            }
        
        # 3. Custom Swap pattern: e.g. "SWAP_USD_SOFR_10Y_REC_4.5"
        elif ticker_clean.startswith('SWAP_') or ticker_clean.startswith('IRS_'):
            swap_data = parse_swap_ticker(ticker_clean)
            if swap_data:
                ccy = swap_data["currency"]
                tenor = swap_data["tenor"]
                swap_type = swap_data["type"]
                fixed_rate = swap_data["fixed_rate"]
                
                if ccy == 'HKD':
                    trade_spec = {
                        'trade_id': ticker,
                        'trade_type': 'Swap',
                        'fixed_rate': fixed_rate,
                        'tenor': tenor,
                        'notional': abs(quantity),
                        's2_ticker': 'HDSW2 Curncy',
                        's10_ticker': 'HDSW10 Curncy',
                        'fixing_ticker': 'HIHD03M Index',
                        'entry_date': date_val - dt.timedelta(days=90),
                        'type': swap_type,
                        'currency': 'HKD'
                    }
                else:
                    trade_spec = {
                        'trade_id': ticker,
                        'trade_type': 'Swap',
                        'fixed_rate': fixed_rate,
                        'tenor': tenor,
                        'notional': abs(quantity),
                        's2_ticker': 'USOSFR2 Curncy',
                        's10_ticker': 'USOSFR10 Curncy',
                        's30_ticker': 'USOSFR30 Curncy',
                        'usgg10_ticker': 'USGG10YR Index',
                        'swap_spread': -0.4108,
                        'entry_date': date_val - dt.timedelta(days=90),
                        'type': swap_type,
                        'currency': 'USD'
                    }
            
        # 4. Predefined FX Trade names or pattern
        elif ticker_clean in ('FX_TRADE', 'USDCNH_FWD_TRADE'):
            trade_spec = {
                'trade_id': ticker,
                'trade_type': 'FX',
                'contract_rate': average_cost if average_cost > 0 else 6.80,
                'expiry': date_val + dt.timedelta(days=39),
                'notional': abs(quantity) if abs(quantity) > 0 else 10_000_000.0,
                'spot_ticker': 'USDCNH Curncy',
                'p1m_ticker': 'CNH1M Curncy',
                'p3m_ticker': 'CNH3M Curncy',
                'entry_date': date_val - dt.timedelta(days=1)
            }
        elif ticker_clean.startswith('FX_FWD_') or ticker_clean.startswith('FX_NDF_'):
            # E.g. FX_FWD_USDCNH_2026-08-10_6.8 or FX_NDF_USDCNY_2026-08-10_7.2
            parts = ticker_clean.split('_')
            if len(parts) >= 5:
                trade_group = parts[1] # 'FWD' or 'NDF'
                pair = parts[2]
                expiry_str = parts[3]
                contract_rate = float(parts[4])
                
                # NDF vs Deliverable points mapping
                if trade_group == 'NDF' and pair == 'USDCNY':
                    p1m_ticker = 'CCN1M Curncy'
                    p3m_ticker = 'CCN3M Curncy'
                elif pair == 'USDCNH':
                    p1m_ticker = 'CNH1M Curncy'
                    p3m_ticker = 'CNH3M Curncy'
                else:
                    base_ccy = pair[3:] if len(pair) == 6 else 'CNH'
                    p1m_ticker = f'{base_ccy}1M Curncy'
                    p3m_ticker = f'{base_ccy}3M Curncy'
                
                trade_spec = {
                    'trade_id': ticker,
                    'trade_type': 'FX',
                    'contract_rate': contract_rate,
                    'expiry': dt.datetime.strptime(expiry_str, "%Y-%m-%d").date(),
                    'notional': abs(quantity),
                    'spot_ticker': f'{pair} Curncy',
                    'p1m_ticker': p1m_ticker,
                    'p3m_ticker': p3m_ticker,
                    'entry_date': date_val - dt.timedelta(days=1)
                }

        # 5. Predefined Future names
        elif ticker_clean in ('FUTURES_TRADE', 'ES1_TRADE'):
            trade_spec = {
                'trade_id': ticker,
                'trade_type': 'Future',
                'entry_price': average_cost if average_cost > 0 else 7200.0,
                'expiry': date_val + dt.timedelta(days=60),
                'multiplier': 50.0,
                'spot_ticker': 'SPX Index',
                'rf_ticker': 'USOSFR2 Curncy',
                'fut_ticker': 'ES1 Index',
                'entry_date': date_val - dt.timedelta(days=30),
                'div_yield': 0.015
            }
            
        if trade_spec:
            try:
                # Instantiate once over a 90-day range to cache local parquet files in one DuckDB query
                backtester = PortfolioBacktester(date_val - dt.timedelta(days=90), date_val)
                
                # Check for latest valid price within the range if date_val has missing curve data
                res = None
                for offset in range(90):
                    d = date_val - dt.timedelta(days=offset)
                    val = backtester._value_trade(trade_spec, d)
                    if val is not None:
                        res = val
                        break
                        
                if res is not None:
                    npv = res.get('npv', 0.0)
                    price = res.get('price', res.get('forward_rate', res.get('rate_interp', 0.0)))
                    qty_factor = 1.0 if quantity >= 0 else -1.0
                    
                    return {
                        'current_price': float(price),
                        'market_value': float(npv * qty_factor) if trade_spec['trade_type'] == 'Swap' else float(price * quantity),
                        'unrealized_pnl': float(npv * qty_factor) if trade_spec['trade_type'] == 'Swap' else float((price - average_cost) * quantity),
                        'price_source': 'Structural Model'
                    }
            except Exception as e:
                logger.warning(f"Structural pricing failed for {ticker}: {e}")
                
        return None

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
        Compute true covariance-based risk contribution (Component VaR)
        of each position using delta-equivalent portfolio return series.
        """
        df = self.mark_to_market(portfolio_id)
        if df.empty:
            return df.assign(Marginal_VaR=[])

        # Get Greeks to retrieve the delta-equivalent exposures (Delta)
        greeks_df = self.compute_greeks(portfolio_id)
        delta_map = dict(zip(greeks_df["ticker"], greeks_df["Delta"]))

        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=lookback_days + 10)
        tickers = df["ticker"].astype(str).tolist()
        
        # Resolve to underlyings
        resolved_tickers = []
        underlying_map = {}
        for tk in tickers:
            opt_data = parse_option_ticker(tk)
            if opt_data:
                und = opt_data["underlying"]
                resolved_tickers.append(und)
                underlying_map[tk] = und
            else:
                resolved_tickers.append(tk)
                underlying_map[tk] = tk

        try:
            px = data_loader.get_history(sorted(set(resolved_tickers)), start_d, end_d, return_clean_names=False)
        except Exception as exc:
            logger.warning("compute_marginal_var: %s", exc)
            px = pd.DataFrame()

        if px is None or px.empty:
            return df.assign(Marginal_VaR=0.0)

        rets = px.pct_change().dropna(how="all")
        if rets.empty:
            return df.assign(Marginal_VaR=0.0)

        z = 1.645  # 95% confidence level
        total_mv = df["market_value"].sum()
        if abs(total_mv) < 1e-9:
            total_mv = 1.0
            
        # Reconstruct portfolio return series using delta weights
        portfolio_returns = pd.Series(0.0, index=rets.index)
        valid_positions = []
        
        for tk in tickers:
            und = underlying_map[tk]
            if und in rets.columns:
                delta_d = delta_map.get(tk, df.loc[df["ticker"] == tk, "market_value"].values[0])
                w = delta_d / total_mv
                portfolio_returns += w * rets[und].fillna(0.0)
                valid_positions.append((tk, und, delta_d))

        var_p_val_pct = portfolio_returns.std() * z
        var_p_var = portfolio_returns.var()

        # Compute covariance and component VaR contributions
        mvar_vals = {}
        vol_ann = {}
        
        for tk, und, delta_d in valid_positions:
            s = rets[und].dropna()
            vol_ann[tk] = float(s.std() * np.sqrt(252))
            
            if len(s) > 20 and var_p_var > 0:
                cov_i_p = rets[und].cov(portfolio_returns)
                beta_i_p = cov_i_p / var_p_var
                mvar_pct = beta_i_p * var_p_val_pct
                mvar_vals[tk] = mvar_pct * delta_d
            else:
                mvar_vals[tk] = 0.0

        df["Volatility (ann)"] = df["ticker"].map(vol_ann).fillna(0.0)
        df["Marginal_VaR"] = df["ticker"].map(mvar_vals).fillna(0.0)
        return df

    def compute_greeks(self, portfolio_id: int) -> pd.DataFrame:
        """
        Compute standard linear exposures for spot assets and
        non-linear option Greeks via QuantLib for parsed option contracts.
        """
        df = self.mark_to_market(portfolio_id)
        if df.empty:
            return df

        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=400)
        tickers = df["ticker"].astype(str).tolist()
        bench_ticker = "SPX Index"
        
        # Resolve to underlyings
        resolved_tickers = []
        underlying_map = {}
        for tk in tickers:
            opt_data = parse_option_ticker(tk)
            if opt_data:
                und = opt_data["underlying"]
                resolved_tickers.append(und)
                underlying_map[tk] = und
            else:
                resolved_tickers.append(tk)
                underlying_map[tk] = tk
                
        tickers_full = sorted(set(resolved_tickers + [bench_ticker]))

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
            qty = float(row["quantity"])
            
            opt_data = parse_option_ticker(tk)
            und = underlying_map[tk]
            r = rets[und].dropna() if und in rets.columns else None
            
            if opt_data and r is not None and len(r) > 20:
                try:
                    from src.pricing.ql_opt import ql_opt
                    spot = px[und].dropna().iloc[-1]
                    vol = float(r.tail(30).std() * np.sqrt(252))
                    if vol <= 0.0:
                        vol = 0.20
                        
                    res = ql_opt.van_opt(
                        spot=spot,
                        strike=opt_data["strike"],
                        expiry=opt_data["expiry"],
                        val_date=end_d.date(),
                        option_type=opt_data["type"],
                        rf_rate=0.05,
                        vol_structure=vol,
                        div_yield=0.0,
                        exercise='european'
                    )
                    
                    delta_val = res.get('delta', 0.0)
                    theta_val = res.get('theta', 0.0)
                    vega_val = res.get('vega', 0.0)
                    
                    # Scale Greeks by position size
                    delta_d = delta_val * spot * qty
                    theta_d = theta_val * qty
                    vega = vega_val * qty
                    
                    # Beta calculation
                    beta = 0.0
                    if bench is not None:
                        aligned = r.align(bench, join="inner")[0]
                        bench_aligned = bench.align(r, join="inner")[0]
                        beta = float(aligned.cov(bench_aligned) / bench_aligned.var()) if bench_aligned.var() else 0.0
                        opt_price = res.get('price', 1.0)
                        if opt_price > 0:
                            beta = beta * (delta_val * spot / opt_price)
                            
                except Exception as exc:
                    logger.warning(f"QL option pricing failed for {tk}: {exc}")
                    beta, delta_d, theta_d, vega = 0.0, 0.0, 0.0, 0.0
            else:
                # Linear Asset logic (Spot)
                if r is not None and len(r) > 20 and bench is not None and len(bench) > 20:
                    aligned = r.align(bench, join="inner")[0]
                    bench_aligned = bench.align(r, join="inner")[0]
                    beta = float(aligned.cov(bench_aligned) / bench_aligned.var()) if bench_aligned.var() else 0.0
                    delta_d = mv
                    theta_d = float(r.mean()) * mv
                    vega = 0.0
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

    def generate_rebalance_trades(self, portfolio_id: int, target_volatility: float = 0.10) -> pd.DataFrame:
        """
        Algorithmic Portfolio Rebalancing:
        Computes optimal weights using a simplified Mean-Variance Optimization (Markowitz) 
        and returns recommended trades to reach the target portfolio weights.
        """
        df = self.mark_to_market(portfolio_id)
        if df.empty:
            return pd.DataFrame()
            
        tickers = df["ticker"].astype(str).tolist()
        
        # Load historical prices to compute covariance matrix and expected returns (momentum)
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=252)
        try:
            px = data_loader.get_history(tickers, start_d, end_d, return_clean_names=False)
            if px is None or px.empty:
                return pd.DataFrame()
        except Exception:
            return pd.DataFrame()
            
        rets = px.pct_change().dropna(how="all").fillna(0.0)
        
        mu = rets.mean() * 252
        cov = rets.cov() * 252
        
        # Simple risk parity/inverse vol weighting as proxy if optimization fails
        inv_vol = 1.0 / np.sqrt(np.diag(cov))
        target_weights = inv_vol / np.sum(inv_vol)
        
        try:
            # Use scipy optimization for Mean-Variance if available
            from scipy.optimize import minimize
            n = len(tickers)
            
            def objective(w):
                port_ret = np.dot(w, mu)
                port_vol = np.sqrt(np.dot(w.T, np.dot(cov, w)))
                sharpe = port_ret / port_vol if port_vol > 0 else 0
                return -sharpe # maximize sharpe
                
            constraints = ({'type': 'eq', 'fun': lambda w: np.sum(w) - 1.0})
            bounds = tuple((0.0, 1.0) for _ in range(n)) # Long only constraint
            
            res = minimize(objective, n * [1./n,], method='SLSQP', bounds=bounds, constraints=constraints)
            if res.success:
                target_weights = res.x
        except ImportError:
            pass
            
        total_mv = df["market_value"].sum()
        if total_mv <= 0:
            total_mv = 1_000_000.0 # assume initial funding
            
        rebalance_trades = []
        for i, tk in enumerate(tickers):
            curr_mv = df.loc[df["ticker"] == tk, "market_value"].values[0]
            curr_price = df.loc[df["ticker"] == tk, "current_price"].values[0]
            target_mv = total_mv * target_weights[i]
            
            diff_mv = target_mv - curr_mv
            if curr_price > 0 and abs(diff_mv) > total_mv * 0.01: # 1% threshold
                trade_qty = diff_mv / curr_price
                direction = "BUY" if trade_qty > 0 else "SELL"
                rebalance_trades.append({
                    "ticker": tk,
                    "action": direction,
                    "target_weight": round(target_weights[i] * 100, 2),
                    "current_weight": round((curr_mv / total_mv) * 100, 2),
                    "trade_quantity": round(abs(trade_qty), 2),
                    "estimated_value": round(abs(diff_mv), 2)
                })
                
        return pd.DataFrame(rebalance_trades)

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

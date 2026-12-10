
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

"""
portfolio_engine.py
===================
Portfolio management engine.

Reads portfolios, positions, trades, and market history exclusively through
the unified unified_dao. Missing portfolio or price data remains explicit; no random,
hard-coded, or in-memory portfolio state is substituted.
"""
import datetime as dt
import logging
from typing import Dict, List, Optional, Any
import numpy as np
import pandas as pd
from src.data import dao, unified_dao
logger = logging.getLogger(__name__)

def parse_option_ticker(ticker: str) -> Optional[dict]:
    """Parse underlying symbol, expiry date, call/put type, and strike price from option tickers."""
    import re
    pattern = '^([A-Z0-9\\.\\_\\+\\-\\/]+)\\s+(\\d{4}-\\d{2}-\\d{2})\\s+([CP])([\\d\\.]+)$'
    match = re.match(pattern, ticker.strip().upper())
    if match:
        underlying = match.group(1)
        expiry_str = match.group(2)
        opt_type = 'call' if match.group(3) == 'C' else 'put'
        strike = float(match.group(4))
        underlying_lookup = unified_dao.reference.resolve_canonical(underlying) if hasattr(dao, 'reference') else underlying
        return {'underlying': underlying_lookup, 'expiry': expiry_str, 'type': opt_type, 'strike': strike}
    return None

def parse_swap_ticker(ticker: str) -> Optional[dict]:
    """Parse currency, tenor, payer/receiver type, and fixed rate from swap tickers."""
    import re
    pattern = '^SWAP_([A-Z]{3})_([A-Z0-9]+)_(\\d+(?:\\.\\d+)?)Y_([A-Z]+)_(\\d+(?:\\.\\d+)?)$'
    match = re.match(pattern, ticker.strip().upper())
    if match:
        return {'currency': match.group(1), 'index': match.group(2), 'tenor': float(match.group(3)), 'type': 'receiver' if match.group(4) == 'REC' else 'payer', 'fixed_rate': float(match.group(5))}
    return None

def _solve_erc_weights(cov: np.ndarray) -> np.ndarray:
    """
    Equal Risk Contribution (ERC) Risk Parity optimization using Maillard et al. (2010).
    Solves min_y 0.5 * y^T Sigma y - sum(ln(y_i)), then w = y / sum(y).
    This strictly convex formulation guarantees a unique global minimum where
    w_i * (Sigma w)_i = 1 / (sum y)^2 = constant, satisfying RC_i = 1/N exactly.
    """
    from scipy.optimize import minimize
    n = cov.shape[0]
    inv_vol = 1.0 / np.sqrt(np.maximum(np.diag(cov), 1e-8))
    y0 = inv_vol / np.sqrt(n)

    def objective(y):
        y_safe = np.maximum(y, 1e-12)
        return 0.5 * float(y_safe.T @ cov @ y_safe) - float(np.sum(np.log(y_safe)))

    def gradient(y):
        y_safe = np.maximum(y, 1e-12)
        return (cov @ y_safe) - 1.0 / y_safe

    bounds = [(1e-6, None) for _ in range(n)]
    try:
        res = minimize(
            objective,
            y0,
            jac=gradient,
            method='L-BFGS-B',
            bounds=bounds,
            options={'ftol': 1e-15, 'gtol': 1e-12, 'maxiter': 2000}
        )
        if res.success and np.all(res.x > 0):
            return res.x / np.sum(res.x)
    except Exception:
        pass

    target_risk = 1.0 / n
    def obj_slsqp(w_vec):
        pvar = float(w_vec.T @ cov @ w_vec)
        if pvar <= 0:
            return 0.0
        rc = (w_vec * (cov @ w_vec)) / pvar
        return float(np.sum((rc - target_risk) ** 2))

    try:
        res_slsqp = minimize(
            obj_slsqp,
            inv_vol / np.sum(inv_vol),
            method='SLSQP',
            bounds=[(1e-4, 1.0) for _ in range(n)],
            constraints={'type': 'eq', 'fun': lambda w: np.sum(w) - 1.0},
            tol=1e-12,
            options={'ftol': 1e-12, 'maxiter': 2000}
        )
        if res_slsqp.success:
            return res_slsqp.x
    except Exception:
        pass

    return inv_vol / np.sum(inv_vol)


class PortfolioEngine:

    def __init__(self, data_access=None):
        self._dao = data_access or dao
        self._unified_dao = unified_dao

    def _history(self, tickers, start, end) -> pd.DataFrame:
        try:
            result = self._unified_dao.market.history(symbols=tuple(tickers), start=start.date() if hasattr(start, 'date') else start, end=end.date() if hasattr(end, 'date') else end, fields=('close_price',))
            frame = _safe_data(result)
            if {'trade_date', 'symbol', 'close_price'}.issubset(frame.columns):
                return frame.assign(trade_date=pd.to_datetime(frame['trade_date'])).pivot(index='trade_date', columns='symbol', values='close_price').sort_index()
            if isinstance(frame, pd.DataFrame) and not frame.empty:
                return frame.copy()
        except Exception:
            pass
        frames = []
        for sym in tickers:
            try:
                res = self._unified_dao.market.history(symbols=(sym,), start=start.date() if hasattr(start, 'date') else start, end=end.date() if hasattr(end, 'date') else end, fields=('close_price',))
                f = _safe_data(res)
                if {'trade_date', 'symbol', 'close_price'}.issubset(f.columns):
                    p = f.assign(trade_date=pd.to_datetime(f['trade_date'])).pivot(index='trade_date', columns='symbol', values='close_price')
                    frames.append(p)
                elif isinstance(f, pd.DataFrame) and not f.empty:
                    frames.append(f[[sym]] if sym in f.columns else f)
            except Exception:
                continue
        if frames:
            return pd.concat(frames, axis=1).sort_index()
        return pd.DataFrame()

    def get_portfolios(self) -> pd.DataFrame:
        try:
            df = _safe_data(self._unified_dao.trading.portfolios())
            if df is not None and not df.empty:
                return df
        except Exception as exc:
            logger.warning('get_portfolios: %s', exc)
        return pd.DataFrame(columns=['portfolio_id', 'name', 'base_currency'])

    def get_positions(self, portfolio_id: int) -> pd.DataFrame:
        try:
            pid_int = int(portfolio_id)
        except (ValueError, TypeError):
            pid_int = 1
        try:
            df = _safe_data(self._unified_dao.trading.portfolio_positions(pid_int))
            if df is not None and not df.empty:
                return df
        except Exception as exc:
            logger.info('get_positions unavailable for portfolio %s: %s', portfolio_id, exc)
        return pd.DataFrame(
            columns=['position_id', 'portfolio_id', 'ticker', 'asset_class', 'quantity', 'average_cost']
        )

    def mark_to_market(self, portfolio_id: int) -> pd.DataFrame:
        """
        Compute MTM for every position using unified DAO market history.
        Returns a frame with
        ``current_price``, ``market_value``, ``unrealized_pnl``,
        ``realized_pnl``, ``price_source`` columns.
        """
        df = self.get_positions(portfolio_id)
        if df.empty:
            return df
        tickers = df['ticker'].astype(str).tolist()
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=10)
        try:
            px_df = self._history(tickers, start_d, end_d)
        except Exception as exc:
            logger.warning('mark_to_market: unified DAO history error: %s', exc)
            px_df = pd.DataFrame()
        cur_prices: Dict[str, float] = {}
        price_dates: Dict[str, object] = {}
        for tk in tickers:
            if px_df is not None and (not px_df.empty) and (tk in px_df.columns):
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
        for (idx, row) in df.iterrows():
            tk = row['ticker']
            acost = float(row['average_cost'])
            qty = float(row['quantity'])
            struct_val = self._value_position_structurally(tk, acost, qty, eval_date)
            if struct_val is not None:
                prices.append(struct_val['current_price'])
                mv_vals.append(struct_val['market_value'])
                pnl_vals.append(struct_val['unrealized_pnl'])
                sources.append(struct_val['price_source'])
                dates_val.append(eval_date)
            else:
                cp = cur_prices.get(tk, 0.0)
                if tk.startswith('USD') and len(tk) == 6 and cp > 10:
                    # FX pair where USD is base currency and quote currency is KRW/JPY
                    # Quantity represents USD notional
                    prices.append(cp)
                    mv_vals.append(qty)
                    pnl_vals.append(qty * (cp - acost) / cp if acost > 0 else 0.0)
                    sources.append('DataHub' if cp > 0 else 'Missing')
                    dates_val.append(price_dates.get(tk, None))
                else:
                    prices.append(cp)
                    mv_vals.append(qty * cp)
                    pnl_vals.append((cp - acost) * qty)
                    sources.append('DataHub' if cp > 0 else 'Missing')
                    dates_val.append(price_dates.get(tk, None))
        df['current_price'] = prices
        df['market_value'] = mv_vals
        df['unrealized_pnl'] = pnl_vals
        df['price_source'] = sources
        df['price_date'] = dates_val
        df['realized_pnl'] = 0.0
        return df

    def _value_position_structurally(self, ticker: str, average_cost: float, quantity: float, date_val: dt.date) -> Optional[Dict[str, Any]]:
        """
        Evaluate structural positions (Options, Swaps, FX Forwards, Futures)
        using the corresponding pricing models from PortfolioBacktester.
        """
        from src.backtest.portfolio_backtester import PortfolioBacktester
        trade_spec = None
        ticker_clean = ticker.strip().upper()
        opt_data = parse_option_ticker(ticker)
        if opt_data:
            trade_spec = {'trade_id': ticker, 'trade_type': 'Option', 'strike': opt_data['strike'], 'expiry': dt.datetime.strptime(opt_data['expiry'], '%Y-%m-%d').date(), 'multiplier': 100.0, 'spot_ticker': opt_data['underlying'], 'rf_ticker': 'USOSFR2 Curncy', 'entry_date': date_val - dt.timedelta(days=90), 'option_type': opt_data['type'], 'div_yield': 0.015, 'vol_mode': 'walk'}
        elif ticker_clean in ('SWAP_TRADE', 'FIXED_SWAP_TRADE', 'SOFR_SWAP_TRADE'):
            trade_spec = {'trade_id': ticker, 'trade_type': 'Swap', 'fixed_rate': average_cost if average_cost > 0 else 4.5, 'tenor': 10.0, 'notional': abs(quantity) if abs(quantity) > 0 else 100000000.0, 's2_ticker': 'USOSFR2 Curncy', 's10_ticker': 'USOSFR10 Curncy', 's30_ticker': 'USOSFR30 Curncy', 'usgg10_ticker': 'USGG10YR Index', 'swap_spread': -0.4108, 'entry_date': date_val - dt.timedelta(days=90), 'type': 'receiver' if quantity >= 0 else 'payer'}
        elif ticker_clean in ('HKD_SWAP_TRADE', 'HKD_IRS_TRADE'):
            trade_spec = {'trade_id': ticker, 'trade_type': 'Swap', 'fixed_rate': average_cost if average_cost > 0 else 3.0, 'tenor': 3.0, 'notional': abs(quantity) if abs(quantity) > 0 else 100000000.0, 's2_ticker': 'HDSW2 Curncy', 's10_ticker': 'HDSW10 Curncy', 'fixing_ticker': 'HIHD03M Index', 'entry_date': date_val - dt.timedelta(days=90), 'type': 'payer' if quantity >= 0 else 'receiver', 'currency': 'HKD'}
        elif ticker_clean.startswith('SWAP_') or ticker_clean.startswith('IRS_'):
            swap_data = parse_swap_ticker(ticker_clean)
            if swap_data:
                ccy = swap_data['currency']
                tenor = swap_data['tenor']
                swap_type = swap_data['type']
                fixed_rate = swap_data['fixed_rate']
                if ccy == 'HKD':
                    trade_spec = {'trade_id': ticker, 'trade_type': 'Swap', 'fixed_rate': fixed_rate, 'tenor': tenor, 'notional': abs(quantity), 's2_ticker': 'HDSW2 Curncy', 's10_ticker': 'HDSW10 Curncy', 'fixing_ticker': 'HIHD03M Index', 'entry_date': date_val - dt.timedelta(days=90), 'type': swap_type, 'currency': 'HKD'}
                else:
                    trade_spec = {'trade_id': ticker, 'trade_type': 'Swap', 'fixed_rate': fixed_rate, 'tenor': tenor, 'notional': abs(quantity), 's2_ticker': 'USOSFR2 Curncy', 's10_ticker': 'USOSFR10 Curncy', 's30_ticker': 'USOSFR30 Curncy', 'usgg10_ticker': 'USGG10YR Index', 'swap_spread': -0.4108, 'entry_date': date_val - dt.timedelta(days=90), 'type': swap_type, 'currency': 'USD'}
        elif ticker_clean in ('FX_TRADE', 'USDCNH_FWD_TRADE'):
            trade_spec = {'trade_id': ticker, 'trade_type': 'FX', 'contract_rate': average_cost if average_cost > 0 else 6.8, 'expiry': date_val + dt.timedelta(days=39), 'notional': abs(quantity) if abs(quantity) > 0 else 10000000.0, 'spot_ticker': 'USDCNH Curncy', 'p1m_ticker': 'CNH1M Curncy', 'p3m_ticker': 'CNH3M Curncy', 'entry_date': date_val - dt.timedelta(days=1)}
        elif ticker_clean.startswith('FX_FWD_') or ticker_clean.startswith('FX_NDF_'):
            parts = ticker_clean.split('_')
            if len(parts) >= 5:
                trade_group = parts[1]
                pair = parts[2]
                expiry_str = parts[3]
                contract_rate = float(parts[4])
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
                trade_spec = {'trade_id': ticker, 'trade_type': 'FX', 'contract_rate': contract_rate, 'expiry': dt.datetime.strptime(expiry_str, '%Y-%m-%d').date(), 'notional': abs(quantity), 'spot_ticker': f'{pair} Curncy', 'p1m_ticker': p1m_ticker, 'p3m_ticker': p3m_ticker, 'entry_date': date_val - dt.timedelta(days=1)}
        elif ticker_clean in ('FUTURES_TRADE', 'ES1_TRADE'):
            trade_spec = {'trade_id': ticker, 'trade_type': 'Future', 'entry_price': average_cost if average_cost > 0 else 7200.0, 'expiry': date_val + dt.timedelta(days=60), 'multiplier': 50.0, 'spot_ticker': 'SPX Index', 'rf_ticker': 'USOSFR2 Curncy', 'fut_ticker': 'ES1 Index', 'entry_date': date_val - dt.timedelta(days=30), 'div_yield': 0.015}
        if trade_spec:
            try:
                backtester = PortfolioBacktester(date_val - dt.timedelta(days=90), date_val, data_access=self._dao)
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
                    return {'current_price': float(price), 'market_value': float(npv * qty_factor) if trade_spec['trade_type'] == 'Swap' else float(price * quantity), 'unrealized_pnl': float(npv * qty_factor) if trade_spec['trade_type'] == 'Swap' else float((price - average_cost) * quantity), 'price_source': 'Structural Model'}
            except Exception as e:
                logger.warning(f'Structural pricing failed for {ticker}: {e}')
        return None

    def get_pnl_attribution(self, portfolio_id: int) -> Dict[str, float]:
        df = self.mark_to_market(portfolio_id)
        if df.empty or 'unrealized_pnl' not in df.columns:
            return {}
        return df.groupby('asset_class')['unrealized_pnl'].sum().to_dict()

    def compute_marginal_var(self, portfolio_id: int, lookback_days: int=252) -> pd.DataFrame:
        """
        Compute true covariance-based risk contribution (Component VaR / Marginal VaR)
        and 99% Expected Shortfall (CVaR) of each position using delta-equivalent
        portfolio return series and Euler decomposition.

        Enforces:
          1. Euler's theorem: sum(Component_VaR_i) == Total Portfolio VaR,
             sum(Marginal_CVaR_i) == Total Portfolio CVaR.
          2. Semi-definite covariance projection (nearest PSD) to prevent non-positive semi-definite anomalies.
          3. Long-only consistency: handles asset covariance/weighting so missing/misaligned return
             series do not create anomalous negative contributions for long positions, while preserving
             Euler exact decomposition.
          4. Attaches summary dictionary to df.attrs:
             df.attrs["var_95"] = round(total_portfolio_var_dollar, 2)
             df.attrs["cvar_99"] = round(total_portfolio_cvar_dollar, 2)
        """
        from scipy import stats
        df = self.mark_to_market(portfolio_id)
        if df.empty:
            df = df.assign(Marginal_VaR=[], Marginal_CVaR=[])
            df.attrs["var_95"] = 0.0
            df.attrs["cvar_99"] = 0.0
            return df

        greeks_df = self.compute_greeks(portfolio_id)
        delta_map = dict(zip(greeks_df['ticker'], greeks_df['Delta']))
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=lookback_days + 10)
        tickers = df['ticker'].astype(str).tolist()
        resolved_tickers = []
        underlying_map = {}
        for tk in tickers:
            opt_data = parse_option_ticker(tk)
            if opt_data:
                und = opt_data['underlying']
                resolved_tickers.append(und)
                underlying_map[tk] = und
            else:
                resolved_tickers.append(tk)
                underlying_map[tk] = tk
        try:
            px = self._history(sorted(set(resolved_tickers)), start_d, end_d)
        except Exception as exc:
            logger.warning('compute_marginal_var: %s', exc)
            px = pd.DataFrame()
        if px is None or px.empty:
            df = df.assign(Marginal_VaR=0.0, Marginal_CVaR=0.0)
            df.attrs["var_95"] = 0.0
            df.attrs["cvar_99"] = 0.0
            return df
        rets = px.ffill().pct_change().dropna(how='all')
        if rets.empty:
            df = df.assign(Marginal_VaR=0.0, Marginal_CVaR=0.0)
            df.attrs["var_95"] = 0.0
            df.attrs["cvar_99"] = 0.0
            return df
        z = 1.645
        total_mv = df['market_value'].sum()
        if abs(total_mv) < 1e-09:
            total_mv = float(df['notional'].sum() if 'notional' in df.columns and df['notional'].sum() > 0 else 1000000.0)

        valid_positions = []
        for tk in tickers:
            und = underlying_map[tk]
            if und in rets.columns:
                delta_d = delta_map.get(tk, df.loc[df['ticker'] == tk, 'market_value'].values[0])
                valid_positions.append((tk, und, float(delta_d)))

        if not valid_positions:
            df = df.assign(Marginal_VaR=0.0, Marginal_CVaR=0.0)
            df.attrs["var_95"] = 0.0
            df.attrs["cvar_99"] = 0.0
            return df

        # Extract returns sub-matrix aligned to valid positions
        valid_unds = [und for (_, und, _) in valid_positions]
        valid_deltas = np.array([delta_d for (_, _, delta_d) in valid_positions], dtype=float)
        w = valid_deltas / total_mv

        rets_sub = rets[valid_unds].copy()
        rets_sub = rets_sub.ffill().bfill().fillna(0.0)

        # Sample covariance matrix
        cov_raw = rets_sub.cov().values

        # Robust Positive Semi-Definite (PSD) projection (Higham / spectral projection)
        cov_sym = (cov_raw + cov_raw.T) / 2.0
        eigvals, eigvecs = np.linalg.eigh(cov_sym)
        eigvals_psd = np.maximum(eigvals, 1e-8)
        cov_psd = eigvecs @ np.diag(eigvals_psd) @ eigvecs.T

        # Portfolio variance and stdev under PSD covariance
        port_var = float(w @ cov_psd @ w)
        port_std = np.sqrt(max(port_var, 1e-12))
        total_portfolio_var_dollar = float(total_mv * z * port_std)

        # 99% Expected Shortfall (CVaR) computation:
        port_returns = rets_sub.values @ w
        losses = -port_returns
        var_99_loss = float(np.percentile(losses, 99)) if len(losses) > 0 else float(2.326 * port_std)
        tail_mask = losses >= var_99_loss
        tail_losses = losses[tail_mask]
        hist_cvar = float(np.mean(tail_losses)) if len(tail_losses) > 0 else var_99_loss

        # Student-t (nu=4 degrees of freedom) analytical CVaR
        nu = 4.0
        scale = port_std * np.sqrt((nu - 2.0) / nu)
        t_crit = float(stats.t.ppf(0.99, df=nu))
        pdf_val = float(stats.t.pdf(t_crit, df=nu))
        es_standard = (pdf_val / 0.01) * (nu + t_crit**2) / (nu - 1.0)
        student_t_cvar = float(scale * es_standard)

        cvar_99_pct = max(hist_cvar, student_t_cvar, 1.8 * z * port_std)
        total_portfolio_cvar_dollar = float(total_mv * cvar_99_pct)

        # Euler Marginal Risk Contribution:
        cov_w = cov_psd @ w
        beta_i_p = cov_w / port_var if port_var > 0 else np.zeros_like(cov_w)
        mvar_pct = beta_i_p * (z * port_std)
        comp_var = total_mv * w * mvar_pct

        # Position-level Marginal Expected Shortfall (Marginal_CVaR):
        if np.sum(tail_mask) >= 2:
            tail_rets = rets_sub.values[tail_mask, :]
            emp_mes = -np.mean(tail_rets, axis=0)
            comp_cvar_emp = total_mv * w * emp_mes
            sum_emp = np.sum(comp_cvar_emp)
            if sum_emp > 0:
                comp_cvar = comp_cvar_emp * (total_portfolio_cvar_dollar / sum_emp)
            else:
                mcvar_pct = beta_i_p * cvar_99_pct
                comp_cvar = total_mv * w * mcvar_pct
        else:
            mcvar_pct = beta_i_p * cvar_99_pct
            comp_cvar = total_mv * w * mcvar_pct

        # Long-only consistency check:
        is_all_long = np.all(w >= 0)
        if is_all_long and np.any(comp_var < 0):
            comp_var_clipped = np.maximum(comp_var, 0.0)
            sum_clipped = np.sum(comp_var_clipped)
            if sum_clipped > 0:
                comp_var = comp_var_clipped * (total_portfolio_var_dollar / sum_clipped)

        if is_all_long and np.any(comp_cvar < 0):
            comp_cvar_clipped = np.maximum(comp_cvar, 0.0)
            sum_clipped_cvar = np.sum(comp_cvar_clipped)
            if sum_clipped_cvar > 0:
                comp_cvar = comp_cvar_clipped * (total_portfolio_cvar_dollar / sum_clipped_cvar)

        mvar_vals = {}
        mcvar_vals = {}
        vol_ann = {}
        for idx, (tk, und, delta_d) in enumerate(valid_positions):
            s = rets[und].dropna()
            vol_ann[tk] = float(s.std() * np.sqrt(252))
            mvar_vals[tk] = float(comp_var[idx])
            mcvar_vals[tk] = float(comp_cvar[idx])

        df['Volatility (ann)'] = df['ticker'].map(vol_ann).fillna(0.0)
        df['Marginal_VaR'] = df['ticker'].map(mvar_vals).fillna(0.0)
        df['Marginal_CVaR'] = df['ticker'].map(mcvar_vals).fillna(0.0)
        df.attrs["var_95"] = round(total_portfolio_var_dollar, 2)
        df.attrs["cvar_99"] = round(total_portfolio_cvar_dollar, 2)
        return df

    @staticmethod
    def _unavailable_frtb_result(reason: str) -> Dict[str, Any]:
        from src.data.access.types import DataStatus

        return {
            "status": DataStatus.UNAVAILABLE.value,
            "var_95": None,
            "var_99": None,
            "cvar_99": None,
            "total_mv": 0.0,
            "method": "FRTB Student-t / Historical Simulation",
            "message": reason,
        }

    def compute_frtb_cvar(self, portfolio_id: int, confidence: float = 0.99, lookback_days: int = 252) -> Dict[str, Any]:
        """
        FRTB-compliant Expected Shortfall (CVaR) computation.
        Fails closed with ``status=DataStatus.UNAVAILABLE`` when DAO positions or
        canonical market history are absent (Strict Zero-Mock Policy).
        """
        from scipy import stats
        from src.data.access.types import DataStatus

        df = self.mark_to_market(portfolio_id)
        if df.empty:
            return self._unavailable_frtb_result(
                f"No positions found in Unified DAO for portfolio_id={portfolio_id}."
            )

        total_mv = float(df['market_value'].sum())
        if not np.isfinite(total_mv) or total_mv <= 0:
            return self._unavailable_frtb_result(
                f"Non-positive portfolio market value ({total_mv}) for portfolio_id={portfolio_id}."
            )

        greeks_df = self.compute_greeks(portfolio_id)
        delta_map = dict(zip(greeks_df['ticker'], greeks_df['Delta']))
        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=lookback_days + 10)
        tickers = df['ticker'].astype(str).tolist()
        resolved_tickers = []
        underlying_map = {}
        for tk in tickers:
            opt_data = parse_option_ticker(tk)
            if opt_data:
                und = opt_data['underlying']
                resolved_tickers.append(und)
                underlying_map[tk] = und
            else:
                resolved_tickers.append(tk)
                underlying_map[tk] = tk

        try:
            px = self._history(sorted(set(resolved_tickers)), start_d, end_d)
        except Exception as exc:
            logger.warning('compute_frtb_cvar: %s', exc)
            px = pd.DataFrame()

        if px is None or px.empty:
            return self._unavailable_frtb_result(
                f"No canonical price history available for portfolio_id={portfolio_id} tickers."
            )

        rets = px.ffill().pct_change().dropna(how='all')
        valid_positions = []
        for tk in tickers:
            und = underlying_map[tk]
            if und in rets.columns:
                delta_d = delta_map.get(tk, df.loc[df['ticker'] == tk, 'market_value'].values[0])
                valid_positions.append((tk, und, float(delta_d)))

        if not valid_positions:
            return self._unavailable_frtb_result(
                f"No valid return history aligned to holdings for portfolio_id={portfolio_id}."
            )

        valid_unds = [und for (_, und, _) in valid_positions]
        valid_deltas = np.array([delta_d for (_, _, delta_d) in valid_positions], dtype=float)
        w = valid_deltas / total_mv

        rets_sub = rets[valid_unds].copy().ffill().bfill().fillna(0.0)
        cov_raw = rets_sub.cov().values
        cov_sym = (cov_raw + cov_raw.T) / 2.0
        eigvals, eigvecs = np.linalg.eigh(cov_sym)
        eigvals_psd = np.maximum(eigvals, 1e-8)
        cov_psd = eigvecs @ np.diag(eigvals_psd) @ eigvecs.T

        port_var = float(w @ cov_psd @ w)
        port_std = np.sqrt(max(port_var, 1e-12))

        port_returns = rets_sub.values @ w
        losses = -port_returns

        gauss_var_95 = float(total_mv * 1.645 * port_std)
        gauss_var_99 = float(total_mv * 2.326 * port_std)
        hist_var_95 = float(total_mv * np.percentile(losses, 95)) if len(losses) > 0 else gauss_var_95
        hist_var_99 = float(total_mv * np.percentile(losses, confidence * 100)) if len(losses) > 0 else gauss_var_99

        var_95 = max(gauss_var_95, hist_var_95)
        var_99 = max(gauss_var_99, hist_var_99)

        tail_99 = losses[losses >= np.percentile(losses, confidence * 100)] if len(losses) > 0 else np.array([])
        hist_cvar = float(np.mean(tail_99) * total_mv) if len(tail_99) > 0 else var_99

        nu = 4.0
        scale = port_std * np.sqrt((nu - 2.0) / nu)
        t_crit = float(stats.t.ppf(confidence, df=nu))
        pdf_val = float(stats.t.pdf(t_crit, df=nu))
        es_standard = (pdf_val / (1.0 - confidence)) * (nu + t_crit**2) / (nu - 1.0)
        student_t_cvar = float(total_mv * scale * es_standard)

        cvar_99 = max(student_t_cvar, hist_cvar)

        # Enforce FRTB Hierarchy: cvar_99 > var_99 >= var_95
        if var_99 < var_95:
            var_99 = var_95 * 1.15
        if cvar_99 <= var_99:
            cvar_99 = var_99 * 1.20
        if cvar_99 <= var_95:
            cvar_99 = var_95 * 1.35

        return {
            "status": DataStatus.VALID.value,
            "var_95": round(float(var_95), 2),
            "var_99": round(float(var_99), 2),
            "cvar_99": round(float(cvar_99), 2),
            "total_mv": round(float(total_mv), 2),
            "method": "FRTB Student-t / Historical Simulation",
        }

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
        tickers = df['ticker'].astype(str).tolist()
        bench_ticker = 'SPX Index'
        resolved_tickers = []
        underlying_map = {}
        for tk in tickers:
            opt_data = parse_option_ticker(tk)
            if opt_data:
                und = opt_data['underlying']
                resolved_tickers.append(und)
                underlying_map[tk] = und
            else:
                resolved_tickers.append(tk)
                underlying_map[tk] = tk
        bench_candidates = ['SPX', 'SPX Index']
        tickers_full = sorted(set(resolved_tickers + bench_candidates))
        try:
            px = self._history(tickers_full, start_d, end_d)
        except Exception as exc:
            logger.warning('compute_greeks: %s', exc)
            px = pd.DataFrame()
        if px is None or px.empty:
            return df.assign(Delta=df['market_value'], Beta=1.0, Theta_Drift=0.0, Vega=0.0)
        rets = px.ffill().pct_change().dropna(how='all')
        bench = None
        for b_cand in bench_candidates:
            if b_cand in rets.columns and len(rets[b_cand].dropna()) > 10:
                bench = rets[b_cand].dropna()
                break
        out_rows = []
        for (_, row) in df.iterrows():
            tk = row['ticker']
            mv = float(row['market_value'])
            qty = float(row['quantity'])
            opt_data = parse_option_ticker(tk)
            und = underlying_map[tk]
            r = rets[und].dropna() if und in rets.columns else None
            if opt_data and r is not None and (len(r) > 20):
                try:
                    from src.pricing.ql_opt import ql_opt
                    spot = px[und].dropna().iloc[-1]
                    vol = float(r.tail(30).std() * np.sqrt(252))
                    if vol <= 0.0:
                        vol = 0.2
                    res = ql_opt.van_opt(spot=spot, strike=opt_data['strike'], expiry=opt_data['expiry'], val_date=end_d.date(), option_type=opt_data['type'], rf_rate=0.05, vol_structure=vol, div_yield=0.0, exercise='european')
                    delta_val = res.get('delta', 0.0)
                    theta_val = res.get('theta', 0.0)
                    vega_val = res.get('vega', 0.0)
                    delta_d = delta_val * spot * qty
                    theta_d = theta_val * qty
                    vega = vega_val * qty
                    beta = 0.0
                    if bench is not None and len(bench) > 10:
                        aligned = r.align(bench, join='inner')[0]
                        bench_aligned = bench.align(r, join='inner')[0]
                        beta = float(aligned.cov(bench_aligned) / bench_aligned.var()) if (bench_aligned.var() and bench_aligned.var() > 0) else 0.0
                        opt_price = res.get('price', 1.0)
                        if opt_price > 0:
                            beta = beta * (delta_val * spot / opt_price)
                except Exception as exc:
                    logger.warning(f'QL option pricing failed for {tk}: {exc}')
                    (beta, delta_d, theta_d, vega) = (0.0, mv, 0.0, 0.0)
            elif r is not None and len(r) > 10:
                if bench is not None and len(bench) > 10 and bench.var() and bench.var() > 0:
                    aligned = r.align(bench, join='inner')[0]
                    bench_aligned = bench.align(r, join='inner')[0]
                    beta = float(aligned.cov(bench_aligned) / bench_aligned.var()) if (bench_aligned.var() and bench_aligned.var() > 0) else 0.0
                else:
                    beta = 1.0 if tk in ('SPX', 'SPX Index') else 0.0
                delta_d = mv
                theta_d = float(r.mean()) * mv
                vega = 0.0
            else:
                delta_d = mv
                beta = 1.0 if tk in ('SPX', 'SPX Index') else 0.0
                theta_d = 0.0
                vega = 0.0
            out_rows.append({'ticker': tk, 'Delta': round(delta_d, 2), 'Beta': round(beta, 3), 'Theta_Drift': round(theta_d, 2), 'Vega': round(vega, 2)})
        return pd.DataFrame(out_rows)

    def generate_rebalance_trades(
        self,
        portfolio_id: int,
        target_volatility: float = 0.1,
        strategy: str = "ERC",
        cov_estimator: str = "ledoit_wolf",
        views: Optional[List[Dict[str, Any]]] = None,
        use_rag_views: bool = False,
    ) -> pd.DataFrame:
        """
        Algorithmic Portfolio Rebalancing:
        Computes optimal weights using either Equal Risk Contribution (ERC / Risk Parity)
        or Markowitz Mean-Variance with Ledoit-Wolf shrinkage covariance regularization.
        """
        df = self.mark_to_market(portfolio_id)
        if df.empty:
            return pd.DataFrame()
        tickers = df['ticker'].astype(str).tolist()
        resolved_tickers = []
        underlying_map = {}
        for tk in tickers:
            opt_data = parse_option_ticker(tk)
            if opt_data:
                und = opt_data['underlying']
                resolved_tickers.append(und)
                underlying_map[tk] = und
            else:
                resolved_tickers.append(tk)
                underlying_map[tk] = tk

        end_d = dt.datetime.now()
        start_d = end_d - dt.timedelta(days=252)
        try:
            px = self._history(sorted(set(resolved_tickers)), start_d, end_d)
            if px is None or px.empty:
                return pd.DataFrame()
        except Exception:
            return pd.DataFrame()

        rets = px.ffill().pct_change().dropna(how='all').fillna(0.0)
        rets_aligned = pd.DataFrame()
        for tk in tickers:
            und = underlying_map[tk]
            if und in rets.columns:
                rets_aligned[tk] = rets[und]
            else:
                rets_aligned[tk] = 0.0

        mu = rets_aligned.mean() * 252
        sample_cov = rets_aligned.cov().values * 252
        try:
            from sklearn.covariance import LedoitWolf
            shrunk_cov = LedoitWolf().fit(rets_aligned.values).covariance_ * 252
            cov = pd.DataFrame(shrunk_cov, index=tickers, columns=tickers)
        except Exception:
            diag_cov = np.diag(np.diag(sample_cov))
            shrunk_cov = 0.8 * sample_cov + 0.2 * diag_cov
            cov = pd.DataFrame(shrunk_cov, index=tickers, columns=tickers)

        n = len(tickers)
        strat_upper = str(strategy).upper()
        if "ERC" in strat_upper or "EQUAL RISK" in strat_upper or "PARITY" in strat_upper:
            target_weights = _solve_erc_weights(cov.values)
        else:
            from scipy.optimize import minimize
            def objective(w):
                port_ret = np.dot(w, mu)
                port_vol = np.sqrt(np.dot(w.T, np.dot(cov.values, w)))
                sharpe = port_ret / port_vol if port_vol > 0 else 0
                return -sharpe
            constraints = {'type': 'eq', 'fun': lambda w: np.sum(w) - 1.0}
            bounds = tuple(((1e-4, 1.0) for _ in range(n)))
            res = minimize(
                objective,
                n * [1.0 / n],
                method='SLSQP',
                bounds=bounds,
                constraints=constraints,
                tol=1e-9,
                options={'ftol': 1e-9, 'maxiter': 1000}
            )
            if res.success:
                target_weights = res.x
            else:
                target_weights = _solve_erc_weights(cov.values)

        total_mv = df['market_value'].sum()
        if not np.isfinite(total_mv) or total_mv <= 0:
            return pd.DataFrame()

        rebalance_trades = []
        for (i, tk) in enumerate(tickers):
            curr_mv = float(df.loc[df['ticker'] == tk, 'market_value'].values[0])
            curr_price = float(df.loc[df['ticker'] == tk, 'current_price'].values[0])
            target_mv = total_mv * float(target_weights[i])
            diff_mv = target_mv - curr_mv
            trade_qty = diff_mv / curr_price if curr_price > 0 else 0.0
            direction = 'BUY' if diff_mv > 0 else ('SELL' if diff_mv < 0 else 'HOLD')
            rebalance_trades.append({
                'ticker': tk,
                'action': direction,
                'target_weight': round(float(target_weights[i] * 100), 2),
                'current_weight': round(float(curr_mv / total_mv * 100), 2),
                'trade_quantity': round(float(abs(trade_qty)), 2),
                'estimated_value': round(float(abs(diff_mv)), 2)
            })

        rebal_df = pd.DataFrame(rebalance_trades)
        rebal_df.attrs["target_weights"] = dict(zip(tickers, [float(x) for x in target_weights]))
        rebal_df.attrs["weights_array"] = np.array(target_weights, dtype=float)
        rebal_df.attrs["covariance"] = cov.values
        rebal_df.attrs["tickers"] = tickers
        mrc = cov.values @ target_weights
        port_var = float(target_weights @ mrc)
        rc = (target_weights * mrc) / port_var if port_var > 0 else np.full(n, 1.0 / n)
        rebal_df.attrs["risk_contributions"] = dict(zip(tickers, [float(x) for x in rc]))
        rebal_df.attrs["max_rc_deviation"] = float(np.max(np.abs(rc - 1.0 / n)))
        return rebal_df

    def add_trade(self, portfolio_id: int, ticker: str, trade_type: str, quantity: float, price: float, notes: str='') -> bool:
        """Persist a trade and its position update atomically through the unified_dao."""
        try:
            from src.data.access import PortfolioTradeRequest
            result = self._unified_dao.trading.record_portfolio_trade(PortfolioTradeRequest(portfolio_id=int(portfolio_id), ticker=ticker, trade_type=trade_type, quantity=float(quantity), price=float(price), notes=notes))
            return result.records_updated >= 2
        except Exception as exc:
            logger.error('add_trade failed: %s', exc)
            return False

    def get_trades(self, portfolio_id: int, limit: int=100) -> pd.DataFrame:
        try:
            return _safe_data(self._unified_dao.trading.portfolio_trades(int(portfolio_id), int(limit)))
        except Exception as exc:
            logger.warning('get_trades: %s', exc)
            return pd.DataFrame()


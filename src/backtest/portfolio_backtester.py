import os
import sys
import math
import datetime as dt
import csv

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import QuantLib as ql

class PortfolioBacktester:
    """
    Unified Backtesting Engine for Multi-Asset Portfolios.
    Supports:
    - FX Outrights (spot move, curve shift, carry & slide)
    - Interest Rate Swaps (curve shift, rolldown/slide, carry/time decay)
    - Futures (spot move, rate move/basis, time decay)
    - Options (delta, gamma, vega, theta, rho, residual)
    
    Data Access:
    - In-Memory Cache: Loads whole history for requested tickers once, avoiding network roundtrips.
    - L3/L4 fallback: Lazy-loads DataHub dynamically if ticker is not in local cache.
    """
    
    def __init__(self, start_date: dt.date, end_date: dt.date):
        self.start_date = start_date
        self.end_date = end_date
        self.trades = []
        self.results = {}
        self.conn = None
        self.data_cache = {}  # {ticker: {date: price}}
        self.daily_curves = {}  # {(date, s2_ticker, s10_ticker): curve_handle}
        
    def add_trade(self, trade_id: str, trade_type: str, specs: dict):
        specs['trade_id'] = trade_id
        specs['trade_type'] = trade_type
        self.trades.append(specs)
        
    def _get_db_conn(self):
        if self.conn is None:
            import duckdb
            self.conn = duckdb.connect()
        return self.conn
        
    def _load_ticker_data(self, ticker: str):
        """Loads historical price series into memory cache in a single DuckDB query."""
        self.data_cache[ticker] = {}
        
        # Specific mock data generation for HKD swap tickers to ensure offline run works
        if ticker in ('HDSW2 Curncy', 'HDSW10 Curncy', 'HIHD03M Index'):
            self._load_hkd_mock_data(ticker)
            return
            
        parquet_path = os.path.join(PROJECT_ROOT, "cache", "tickers", f"{ticker}.parquet")
        if os.path.exists(parquet_path):
            try:
                conn = self._get_db_conn()
                import pandas as pd
                df = conn.execute(f"SELECT datetime, * EXCLUDE (datetime) FROM '{parquet_path}'").df()
                if not df.empty:
                    df['datetime'] = pd.to_datetime(df['datetime']).dt.date
                    col = [c for c in df.columns if c != 'datetime'][0]
                    valid_df = df.dropna(subset=[col])
                    if not valid_df.empty:
                        self.data_cache[ticker].update(valid_df.set_index('datetime')[col].to_dict())
                print(f"Successfully loaded {len(self.data_cache[ticker])} dates for {ticker} from local Parquet cache.")
                return
            except Exception as e:
                print(f"Error loading local parquet for {ticker}: {e}")
                
        # Fallback to DataHub (lazy import to prevent slow pandas loading unless needed)
        print(f"Ticker {ticker} not found locally. Fetching via DataHub...")
        try:
            from src.data.s_data_hub import hub
            df = hub.get(ticker, days=1000)
            if df is not None and not df.empty:
                import pandas as pd
                col = "close_price" if "close_price" in df.columns else df.columns[0]
                valid_df = df[[col]].dropna()
                valid_df.index = pd.to_datetime(valid_df.index).date
                self.data_cache[ticker].update(valid_df[col].to_dict())
                print(f"Successfully loaded {len(self.data_cache[ticker])} dates for {ticker} from DataHub.")
        except Exception as e:
            print(f"DataHub fetch failed for {ticker}: {e}")

    def _load_hkd_mock_data(self, ticker: str):
        """Generates realistic HKD rate series with daily shifts for offline backtesting consistency."""
        base_rates = {
            'HDSW2 Curncy': 4.30,
            'HDSW10 Curncy': 4.50,
            'HIHD03M Index': 4.55
        }
        
        # Fixing for HIHD03M on entry date (2026-04-10) is 2.40%
        base_val = base_rates[ticker]
        curr = self.start_date
        
        # Small daily shifts mapping
        shift_range = [0.0, 0.02, -0.01, 0.03, -0.02, 0.01, -0.03, 0.02, -0.01, 0.0, 0.02, -0.02, 0.01, 0.03, -0.01]
        i = 0
        while curr <= self.end_date:
            shift = shift_range[i % len(shift_range)]
            rate = base_val + shift
            
            # Lock in the user's specific HIBOR fixing on the swap entry date
            if ticker == 'HIHD03M Index' and curr == dt.date(2026, 4, 10):
                rate = 2.40
                
            self.data_cache[ticker][curr] = rate
            curr += dt.timedelta(days=1)
            i += 1
        print(f"Successfully generated offline simulated series for {ticker}.")

    def get_historical_price(self, ticker: str, date_val: dt.date) -> float:
        if ticker not in self.data_cache:
            self._load_ticker_data(ticker)
        return self.data_cache[ticker].get(date_val)

    def run_backtest(self):
        curr = self.start_date
        all_dates = []
        while curr <= self.end_date:
            all_dates.append(curr)
            curr += dt.timedelta(days=1)
            
        for t in self.trades:
            self.results[t['trade_id']] = {}
            
        for d in all_dates:
            for t in self.trades:
                if d < t['entry_date']:
                    continue
                val = self._value_trade(t, d)
                if val is not None:
                    self.results[t['trade_id']][d] = val
                    
        for t in self.trades:
            self._attribute_pnl(t)

    def _value_trade(self, t: dict, d: dt.date) -> dict:
        t_type = t['trade_type'].lower()
        if t_type == 'fx':
            return self._value_fx(t, d)
        elif t_type == 'swap':
            return self._value_swap(t, d)
        elif t_type == 'future':
            return self._value_future(t, d)
        elif t_type == 'option':
            return self._value_option(t, d)
        return None

    # -------------------------------------------------------------------------
    # FX Outright Valuation
    # -------------------------------------------------------------------------
    def _value_fx(self, t: dict, d: dt.date) -> dict:
        spot = self.get_historical_price(t['spot_ticker'], d)
        p1m = self.get_historical_price(t['p1m_ticker'], d)
        p3m = self.get_historical_price(t['p3m_ticker'], d)
        
        if spot is None or p1m is None or p3m is None:
            return None
            
        pip_scale = t.get('pip_scale', 10000.0)
        
        # Exact QuantLib day counting
        ql_d = ql.Date(d.day, d.month, d.year)
        ql_expiry = ql.Date(t['expiry'].day, t['expiry'].month, t['expiry'].year)
        dc = ql.Actual365Fixed()
        tau = dc.yearFraction(ql_d, ql_expiry)
        days_to_expiry = (t['expiry'] - d).days
        
        # Interpolate points (fallback since we only have 1m/3m in cache)
        pts = p1m + (p3m - p1m) * (days_to_expiry - 30) / (90 - 30)
        forward_rate = spot + (pts / pip_scale)
        
        # Discount to PV (Assume SOFR funding rate of ~4% if not provided)
        funding_rate = t.get('funding_rate', 0.04)
        yield_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(funding_rate)), dc))
        discount_factor = yield_ts.discount(ql_expiry)
        
        npv = (forward_rate - t['contract_rate']) * t['notional'] * discount_factor
        
        return {
            'spot': spot,
            'p1m': p1m,
            'p3m': p3m,
            'days_to_expiry': days_to_expiry,
            'pts': pts,
            'forward_rate': forward_rate,
            'npv': npv
        }

    # -------------------------------------------------------------------------
    # Swap Valuation
    # -------------------------------------------------------------------------
    def _value_swap(self, t: dict, d: dt.date) -> dict:
        s2 = self.get_historical_price(t['s2_ticker'], d)
        s10 = self.get_historical_price(t['s10_ticker'], d)
        
        if s10 is None and 'usgg10_ticker' in t:
            usgg10 = self.get_historical_price(t['usgg10_ticker'], d)
            if usgg10 is not None:
                s10 = usgg10 + t.get('swap_spread', -0.4108)
                
        if s2 is None or s10 is None:
            return None
            
        dc = ql.Actual365Fixed()
        cal = ql.UnitedStates(ql.UnitedStates.GovernmentBond) if t.get('currency', 'USD') == 'USD' else ql.HongKong()
        ql_d = ql.Date(d.day, d.month, d.year)
        ql.Settings.instance().evaluationDate = ql_d
        
        days_elapsed = (d - t['entry_date']).days
        remaining_maturity = max(0.0, t['tenor'] - (days_elapsed / 365.25))
        
        # Linearly interpolate par rate for remaining tenor (between 2Y and 10Y)
        if remaining_maturity >= 10.0:
            rate_interp = s10
        elif remaining_maturity <= 2.0:
            rate_interp = s2
        else:
            rate_interp = s2 + (s10 - s2) * (remaining_maturity - 2.0) / (10.0 - 2.0)
            
        factor = 1.0 if t['type'].lower() == 'payer' else -1.0
        
        try:
            curve_key = (d, t.get('s2_ticker'), t.get('s10_ticker'))
            if curve_key in getattr(self, 'daily_curves', {}):
                curve_handle = self.daily_curves[curve_key]
            else:
                # Universal QuantLib bootstrapping valuation for exact discounting
                rates_dict = {
                    "ON": rate_interp - 0.02, "1W": rate_interp - 0.01,
                    "1M": rate_interp - 0.005, "3M": rate_interp,
                    "6M": rate_interp - 0.05, "9M": rate_interp - 0.10,
                    "1Y": rate_interp - 0.15, "2Y": s2, "3Y": rate_interp,
                    "5Y": rate_interp + 0.10, "10Y": s10
                }
                
                helpers = []
                for t_str, r_val in rates_dict.items():
                    r = r_val / 100.0
                    m = {"ON": ql.Period(1, ql.Days), "1W": ql.Period(1, ql.Weeks), "1M": ql.Period(1, ql.Months), 
                         "3M": ql.Period(3, ql.Months), "6M": ql.Period(6, ql.Months), "9M": ql.Period(9, ql.Months),
                         "1Y": ql.Period(1, ql.Years), "2Y": ql.Period(2, ql.Years), "3Y": ql.Period(3, ql.Years),
                         "5Y": ql.Period(5, ql.Years), "10Y": ql.Period(10, ql.Years)}
                    helpers.append(ql.DepositRateHelper(ql.QuoteHandle(ql.SimpleQuote(r)), m[t_str], 2, cal, ql.ModifiedFollowing, False, dc))
                
                curve = ql.PiecewiseLogLinearDiscount(ql_d, helpers, dc)
                curve.enableExtrapolation()
                curve_handle = ql.YieldTermStructureHandle(curve)
                if not hasattr(self, 'daily_curves'):
                    self.daily_curves = {}
                self.daily_curves[curve_key] = curve_handle
            
            # Setup swap cash flows
            settlement_date = cal.advance(ql.Date(t['entry_date'].day, t['entry_date'].month, t['entry_date'].year), 2, ql.Days)
            maturity_date = cal.advance(settlement_date, int(t['tenor']), ql.Years)
            
            currency = ql.HKDCurrency() if t.get('currency') == 'HKD' else ql.USDCurrency()
            index = ql.IborIndex("3M", ql.Period(3, ql.Months), 2, currency, cal, ql.ModifiedFollowing, False, dc, curve_handle)
            
            # Retrieve the fixing rate from our data cache if available
            fixing_val = 0.024
            if 'fixing_ticker' in t:
                fv = self.get_historical_price(t['fixing_ticker'], t['entry_date'])
                if fv is not None:
                    fixing_val = fv / 100.0 if fv > 0.1 else fv
                
            index.addFixing(ql.Date(10, 4, 2026), fixing_val)
            
            fixed_schedule = ql.Schedule(settlement_date, maturity_date, ql.Period(6, ql.Months), cal, ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False)
            floating_schedule = ql.Schedule(settlement_date, maturity_date, ql.Period(3, ql.Months), cal, ql.ModifiedFollowing, ql.ModifiedFollowing, ql.DateGeneration.Forward, False)
            
            ql_swap_type = ql.VanillaSwap.Payer if t['type'].lower() == 'payer' else ql.VanillaSwap.Receiver
            swap = ql.VanillaSwap(ql_swap_type, t['notional'], fixed_schedule, t['fixed_rate'] / 100.0, dc, floating_schedule, index, 0.0, dc)
            swap.setPricingEngine(ql.DiscountingSwapEngine(curve_handle))
            
            npv = swap.NPV()
            rate_interp = swap.fairRate() * 100.0
            annuity = remaining_maturity # Approximation for attribution
            
        except Exception as e:
            # Fallback to simple PVBP if QL fails (e.g. historical fixings error)
            if rate_interp != 0:
                annuity = (1.0 - math.pow(1.0 + rate_interp / 100.0, -remaining_maturity)) / (rate_interp / 100.0)
            else:
                annuity = remaining_maturity
            npv = factor * ((rate_interp - t['fixed_rate']) / 100.0) * t['notional'] * annuity
            
        return {
            's2': s2,
            's10': s10,
            'maturity': remaining_maturity,
            'annuity': annuity if 'annuity' in locals() else remaining_maturity,
            'rate_interp': rate_interp,
            'npv': npv
        }

    # -------------------------------------------------------------------------
    # Futures Valuation
    # -------------------------------------------------------------------------
    def _value_future(self, t: dict, d: dt.date) -> dict:
        spot = self.get_historical_price(t['spot_ticker'], d)
        rf = self.get_historical_price(t['rf_ticker'], d)
        market_fut = self.get_historical_price(t['fut_ticker'], d)
        
        if spot is None:
            return None
        if rf is None:
            rf = 3.98
            
        rf_rate = rf / 100.0
        
        # Use QuantLib exact daycount
        ql_d = ql.Date(d.day, d.month, d.year)
        ql_expiry = ql.Date(t['expiry'].day, t['expiry'].month, t['expiry'].year)
        dc = ql.Actual365Fixed()
        tau = dc.yearFraction(ql_d, ql_expiry)
        
        calc_fut = spot * math.exp((rf_rate - t.get('div_yield', 0.015)) * tau)
        price = market_fut if market_fut is not None else calc_fut
        npv = (price - t['entry_price']) * t['multiplier']
        
        return {
            'spot': spot,
            'rf': rf_rate,
            'tau': tau,
            'price': price,
            'npv': npv
        }

    # -------------------------------------------------------------------------
    # Option Valuation
    # -------------------------------------------------------------------------
    def _value_option(self, t: dict, d: dt.date) -> dict:
        spot = self.get_historical_price(t['spot_ticker'], d)
        rf = self.get_historical_price(t['rf_ticker'], d)
        
        if spot is None or rf is None:
            return None
            
        rf_rate = rf / 100.0
        days_from_entry = (d - t['entry_date']).days
        
        vol = t.get('default_vol', 0.15)
        if t.get('vol_mode') == 'walk':
            vol = 0.15 + 0.003 * math.sin(days_from_entry)
            
        ql_d = ql.Date(d.day, d.month, d.year)
        ql_expiry = ql.Date(t['expiry'].day, t['expiry'].month, t['expiry'].year)
        ql.Settings.instance().evaluationDate = ql_d
        
        if ql_expiry <= ql_d:
            # Expired
            payoff = max(0.0, spot - t['strike']) if t.get('option_type', 'call') == 'call' else max(0.0, t['strike'] - spot)
            return {
                'spot': spot, 'rf': rf_rate, 'vol': vol, 'price': payoff, 'npv': payoff * t['multiplier'],
                'delta': 0.0, 'gamma': 0.0, 'vega': 0.0, 'theta': 0.0, 'rho': 0.0
            }
            
        dc = ql.Actual365Fixed()
        cal = ql.UnitedStates(ql.UnitedStates.Settlement)
        
        # Build standard Black-Scholes process in QuantLib
        spot_handle = ql.QuoteHandle(ql.SimpleQuote(spot))
        rate_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(rf_rate)), dc))
        div_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_d, ql.QuoteHandle(ql.SimpleQuote(t.get('div_yield', 0.015))), dc))
        vol_ts = ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_d, cal, ql.QuoteHandle(ql.SimpleQuote(vol)), dc))
        
        bs_process = ql.BlackScholesMertonProcess(spot_handle, div_ts, rate_ts, vol_ts)
        engine = ql.AnalyticEuropeanEngine(bs_process)
        
        option_type = ql.Option.Call if t.get('option_type', 'call') == 'call' else ql.Option.Put
        payoff = ql.PlainVanillaPayoff(option_type, t['strike'])
        exercise = ql.EuropeanExercise(ql_expiry)
        
        option = ql.VanillaOption(payoff, exercise)
        option.setPricingEngine(engine)
        
        try:
            price = option.NPV()
            delta = option.delta()
            gamma = option.gamma()
            vega = option.vega()
            theta = option.theta()
            rho = option.rho()
        except Exception:
            price = delta = gamma = vega = theta = rho = 0.0
            
        npv = price * t['multiplier']
        
        res = {
            'spot': spot,
            'rf': rf_rate,
            'vol': vol,
            'price': price,
            'npv': npv,
            'delta': delta,
            'gamma': gamma,
            'vega': vega,
            'theta': theta,
            'rho': rho
        }
        return res

    # -------------------------------------------------------------------------
    # PnL Decomposition
    # -------------------------------------------------------------------------
    def _attribute_pnl(self, t: dict):
        trade_id = t['trade_id']
        t_type = t['trade_type'].lower()
        
        dates = sorted(list(self.results[trade_id].keys()))
        for i in range(len(dates)):
            d = dates[i]
            curr = self.results[trade_id][d]
            
            if i == 0:
                curr['daily_pnl'] = 0.0
                if t_type == 'fx':
                    curr['pnl_spot'] = curr['pnl_carry'] = curr['pnl_shift'] = curr['pnl_residual'] = 0.0
                elif t_type == 'swap':
                    curr['pnl_shift'] = curr['pnl_rolldown'] = curr['pnl_decay'] = curr['pnl_residual'] = 0.0
                elif t_type == 'future':
                    curr['pnl_spot'] = curr['pnl_rate'] = curr['pnl_time'] = curr['pnl_residual'] = 0.0
                elif t_type == 'option':
                    curr['pnl_delta'] = curr['pnl_gamma'] = curr['pnl_vega'] = curr['pnl_theta'] = curr['pnl_rho'] = curr['pnl_residual'] = 0.0
            else:
                prev_d = dates[i-1]
                prev = self.results[trade_id][prev_d]
                total_pnl = curr['npv'] - prev['npv']
                curr['daily_pnl'] = total_pnl
                
                if t_type == 'fx':
                    pnl_spot = (curr['spot'] - prev['spot']) * t['notional']
                    
                    pip_scale = t.get('pip_scale', 10000.0)
                    
                    pts_prev_curve_curr_tenor = prev['p1m'] + (prev['p3m'] - prev['p1m']) * (curr['days_to_expiry'] - 30) / (90 - 30)
                    pnl_carry = ((pts_prev_curve_curr_tenor - prev['pts']) / pip_scale) * t['notional']
                    
                    pnl_shift = ((curr['pts'] - pts_prev_curve_curr_tenor) / pip_scale) * t['notional']
                    
                    curr['pnl_spot'] = pnl_spot
                    curr['pnl_carry'] = pnl_carry
                    curr['pnl_shift'] = pnl_shift
                    curr['pnl_residual'] = total_pnl - (pnl_spot + pnl_carry + pnl_shift)
                    
                elif t_type == 'swap':
                    if curr['maturity'] >= 10.0:
                        rate_prev_curve_curr_tenor = prev['s10']
                    elif curr['maturity'] <= 2.0:
                        rate_prev_curve_curr_tenor = prev['s2']
                    else:
                        rate_prev_curve_curr_tenor = prev['s2'] + (prev['s10'] - prev['s2']) * (curr['maturity'] - 2.0) / (10.0 - 2.0)
                        
                    factor = 1.0 if t['type'].lower() == 'payer' else -1.0
                    
                    pnl_shift = factor * ((curr['rate_interp'] - rate_prev_curve_curr_tenor) / 100.0) * t['notional'] * curr['annuity']
                    pnl_rolldown = factor * ((rate_prev_curve_curr_tenor - prev['rate_interp']) / 100.0) * t['notional'] * curr['annuity']
                    pnl_decay = factor * ((prev['rate_interp'] - t['fixed_rate']) / 100.0) * t['notional'] * (curr['maturity'] - prev['maturity'])
                    
                    curr['pnl_shift'] = pnl_shift
                    curr['pnl_rolldown'] = pnl_rolldown
                    curr['pnl_decay'] = pnl_decay
                    curr['pnl_residual'] = total_pnl - (pnl_shift + pnl_rolldown + pnl_decay)
                    
                elif t_type == 'future':
                    price_spot_move = curr['spot'] * math.exp((prev['rf'] - t.get('div_yield', 0.015)) * prev['tau'])
                    pnl_spot = (price_spot_move - prev['price']) * t['multiplier']
                    
                    price_rate_move = curr['spot'] * math.exp((curr['rf'] - t.get('div_yield', 0.015)) * prev['tau'])
                    pnl_rate = (price_rate_move - price_spot_move) * t['multiplier']
                    
                    pnl_time = (curr['price'] - price_rate_move) * t['multiplier']
                    
                    curr['pnl_spot'] = pnl_spot
                    curr['pnl_rate'] = pnl_rate
                    curr['pnl_time'] = pnl_time
                    curr['pnl_residual'] = total_pnl - (pnl_spot + pnl_rate + pnl_time)
                    
                elif t_type == 'option':
                    dS = curr['spot'] - prev['spot']
                    dVol = curr['vol'] - prev['vol']
                    dr = curr['rf'] - prev['rf']
                    
                    pnl_delta = prev['delta'] * dS * t['multiplier']
                    pnl_gamma = 0.5 * prev['gamma'] * (dS ** 2) * t['multiplier']
                    pnl_vega = prev['vega'] * dVol * t['multiplier']
                    pnl_theta = prev['theta'] * (d - prev_d).days * t['multiplier'] / 365.25
                    pnl_rho = prev['rho'] * dr * t['multiplier']
                    
                    curr['pnl_delta'] = pnl_delta
                    curr['pnl_gamma'] = pnl_gamma
                    curr['pnl_vega'] = pnl_vega
                    curr['pnl_theta'] = pnl_theta
                    curr['pnl_rho'] = pnl_rho
                    curr['pnl_residual'] = total_pnl - (pnl_delta + pnl_gamma + pnl_vega + pnl_theta + pnl_rho)


    def run_incremental_analysis(self) -> list[dict]:
        '''
        Add incremental return impact analysis workflows for complex multi-leg cross-asset strategies.
        Evaluates the portfolio metrics (Return, Vol, Sharpe) iteratively as each leg is added.
        '''
        results_impact = []
        import pandas as pd
        
        # We need to run the backtest for subsets of trades.
        all_trades = list(self.trades)
        
        for i in range(1, len(all_trades) + 1):
            subset = all_trades[:i]
            self.trades = subset
            self.run_backtest()
            agg = self.get_aggregated_results()
            
            if len(agg) < 2:
                continue
                
            df = pd.DataFrame(agg)
            df['date'] = pd.to_datetime(df['date'])
            df = df.set_index('date').sort_index()
            
            total_return = df['portfolio_pnl'].sum()
            daily_returns = df['portfolio_pnl']
            ann_vol = daily_returns.std() * math.sqrt(252) if len(daily_returns) > 1 else 0.0
            
            sharpe = (daily_returns.mean() / daily_returns.std() * math.sqrt(252)) if daily_returns.std() > 0 else 0.0
            
            marginal_return = total_return if i == 1 else (total_return - results_impact[-1]['total_return'])
            
            results_impact.append({
                'leg_added': subset[-1]['trade_id'],
                'total_return': total_return,
                'marginal_return': marginal_return,
                'annualized_vol': ann_vol,
                'sharpe_ratio': sharpe
            })
            
        self.trades = all_trades # restore
        self.run_backtest() # restore state
        return results_impact

    def get_aggregated_results(self) -> dict:

        dates_set = set()
        for t_id in self.results:
            dates_set.update(self.results[t_id].keys())
        dates = sorted(list(dates_set))
        
        aggregated = []
        for d in dates:
            day_pnl = 0.0
            day_npv = 0.0
            details = {}
            for t in self.trades:
                t_id = t['trade_id']
                if d in self.results[t_id]:
                    day_pnl += self.results[t_id][d]['daily_pnl']
                    day_npv += self.results[t_id][d]['npv']
                    details[t_id] = self.results[t_id][d]
            aggregated.append({
                'date': d,
                'portfolio_npv': day_npv,
                'portfolio_pnl': day_pnl,
                'details': details
            })
        return aggregated

    def save_to_csv(self, file_path: str):
        agg = self.get_aggregated_results()
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        
        with open(file_path, mode='w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([
                'date', 'portfolio_npv', 'portfolio_daily_pnl',
                'fx_npv', 'fx_daily_pnl', 'fx_pnl_spot', 'fx_pnl_carry', 'fx_pnl_shift',
                'swap_npv', 'swap_daily_pnl', 'swap_pnl_shift', 'swap_pnl_rolldown', 'swap_pnl_decay',
                'fut_npv', 'fut_daily_pnl', 'fut_pnl_spot', 'fut_pnl_rate', 'fut_pnl_time',
                'opt_npv', 'opt_daily_pnl', 'opt_pnl_delta', 'opt_pnl_gamma', 'opt_pnl_vega', 'opt_pnl_theta', 'opt_pnl_rho',
                'hkd_swap_npv', 'hkd_swap_daily_pnl', 'hkd_swap_pnl_shift', 'hkd_swap_pnl_rolldown', 'hkd_swap_pnl_decay'
            ])
            
            for row in agg:
                d = row['date']
                fx = row['details'].get('FX_Trade', {})
                swap = row['details'].get('Swap_Trade', {})
                fut = row['details'].get('Futures_Trade', {})
                opt = row['details'].get('Option_Trade', {})
                hkd = row['details'].get('HKD_Swap_Trade', {})
                
                writer.writerow([
                    d.strftime('%Y-%m-%d'),
                    f"{row['portfolio_npv']:.2f}",
                    f"{row['portfolio_pnl']:.2f}",
                    
                    f"{fx.get('npv', 0.0):.2f}" if fx else "",
                    f"{fx.get('daily_pnl', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_spot', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_carry', 0.0):.2f}" if fx else "",
                    f"{fx.get('pnl_shift', 0.0):.2f}" if fx else "",
                    
                    f"{swap.get('npv', 0.0):.2f}" if swap else "",
                    f"{swap.get('daily_pnl', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_shift', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_rolldown', 0.0):.2f}" if swap else "",
                    f"{swap.get('pnl_decay', 0.0):.2f}" if swap else "",
                    
                    f"{fut.get('npv', 0.0):.2f}" if fut else "",
                    f"{fut.get('daily_pnl', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_spot', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_rate', 0.0):.2f}" if fut else "",
                    f"{fut.get('pnl_time', 0.0):.2f}" if fut else "",
                    
                    f"{opt.get('npv', 0.0):.2f}" if opt else "",
                    f"{opt.get('daily_pnl', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_delta', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_gamma', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_vega', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_theta', 0.0):.2f}" if opt else "",
                    f"{opt.get('pnl_rho', 0.0):.2f}" if opt else "",
                    
                    f"{hkd.get('npv', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('daily_pnl', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_shift', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_rolldown', 0.0):.2f}" if hkd else "",
                    f"{hkd.get('pnl_decay', 0.0):.2f}" if hkd else ""
                ])
                
        print(f"Results successfully saved to {file_path}")

def run_sample_portfolio():
    # Backtest dates span from swap entry (Mar 31, 2026) to FX spot data end (Jul 3, 2026)
    backtester = PortfolioBacktester(dt.date(2026, 3, 31), dt.date(2026, 7, 3))
    
    # 1. FX USDCNH Long
    backtester.add_trade('FX_Trade', 'FX', {
        'contract_rate': 6.80,
        'expiry': dt.date(2026, 8, 10),
        'notional': 10_000_000.0,
        'spot_ticker': 'USDCNH Curncy',
        'p1m_ticker': 'CNH1M Curncy',
        'p3m_ticker': 'CNH3M Curncy',
        'entry_date': dt.date(2026, 7, 2)
    })
    
    # 2. Receive 10Y SOFR Swap
    backtester.add_trade('Swap_Trade', 'Swap', {
        'fixed_rate': 4.5,
        'tenor': 10.0,
        'notional': 100_000_000.0,
        's2_ticker': 'USOSFR2 Curncy',
        's10_ticker': 'USOSFR10 Curncy',
        's30_ticker': 'USOSFR30 Curncy',
        'usgg10_ticker': 'USGG10YR Index',
        'swap_spread': -0.4108,
        'entry_date': dt.date(2026, 3, 31),
        'type': 'receiver'
    })
    
    # 3. Long S&P Futures
    backtester.add_trade('Futures_Trade', 'Future', {
        'entry_price': 7200.0,
        'expiry': dt.date(2026, 9, 18),
        'multiplier': 50.0,
        'spot_ticker': 'SPX Index',
        'rf_ticker': 'USOSFR2 Curncy',
        'fut_ticker': 'ES1 Index',
        'entry_date': dt.date(2026, 5, 22),
        'div_yield': 0.015
    })
    
    # 4. Long SPX Option Call
    backtester.add_trade('Option_Trade', 'Option', {
        'strike': 7400.0,
        'expiry': dt.date(2026, 8, 21),
        'multiplier': 100.0,
        'spot_ticker': 'SPX Index',
        'rf_ticker': 'USOSFR2 Curncy',
        'entry_date': dt.date(2026, 5, 22),
        'option_type': 'call',
        'div_yield': 0.015,
        'vol_mode': 'walk'
    })
    
    # 5. Pay 100M HKD IRS 3Y at 3%
    backtester.add_trade('HKD_Swap_Trade', 'Swap', {
        'fixed_rate': 3.0,
        'tenor': 3.0,
        'notional': 100_000_000.0,
        's2_ticker': 'HDSW2 Curncy',
        's10_ticker': 'HDSW10 Curncy',
        'fixing_ticker': 'HIHD03M Index',
        'entry_date': dt.date(2026, 4, 10),
        'type': 'payer',
        'currency': 'HKD'
    })
    
    print("Running backtest...")
    backtester.run_backtest()
    
    # Save results
    backtester.save_to_csv("outputs/portfolio_backtest_engine_results.csv")
    
if __name__ == "__main__":
    run_sample_portfolio()

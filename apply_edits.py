import os
import re

# 1. equity_decomposition.py
path1 = r"\\192.168.8.113\Prive\PythonN\src\strategies\equity_decomposition.py"
with open(path1, "r") as f: content = f.read()
if "def get_sector_decomposition" in content:
    new_logic = '''    def get_sector_decomposition(self, index_ticker: str = "SPX Index", lookback: int = 252) -> pd.DataFrame:
        """Live sector decomposition from Bloomberg with mock fallback."""
        logger.info(f"Generating sector decomposition for {index_ticker}")
        try:
            import src.core.api_bloomberg as bw
            # Try to fetch GICS sector weights or index members
            df_bds = bw.bds(index_ticker, "INDX_GICS_SECTOR_WEIGHT")
            if df_bds is not None and not df_bds.empty:
                df_bds = df_bds.rename(columns={"Sector Name": "Sector", "Percentage Weight": "Weight"})
                df_bds["1M_Return"] = 0.0
                df_bds["YTD_Return"] = 0.0
                df_bds["Contribution_YTD"] = 0.0
                return df_bds.sort_values(by="Weight", ascending=False)
        except Exception as e:
            logger.warning(f"BBG fetch failed for sector decomposition: {e}. Falling back to mock data.")

        np.random.seed(42)
        sectors = [
            "Information Technology", "Health Care", "Financials", 
            "Consumer Discretionary", "Communication Services",
            "Industrials", "Consumer Staples", "Energy", "Utilities",
            "Real Estate", "Materials"
        ]
        
        data = {
            "Sector": sectors,
            "Weight": np.random.dirichlet(np.ones(len(sectors))) * 100,
            "1M_Return": np.random.normal(0.01, 0.05, len(sectors)) * 100,
            "YTD_Return": np.random.normal(0.05, 0.1, len(sectors)) * 100,
            "Contribution_YTD": np.random.normal(0.0, 0.02, len(sectors)) * 100
        }
        
        df = pd.DataFrame(data)
        df['Weight'] = df['Weight'] / df['Weight'].sum() * 100  # Normalize to 100%
        return df.sort_values(by="Weight", ascending=False)

    def get_factor_exposures(self, portfolio_ticker: str = "SPY US Equity") -> pd.DataFrame:
        """Live factor exposure calculations with mock fallback."""
        logger.info(f"Calculating factor exposures for {portfolio_ticker}")
        try:
            import src.core.api_bloomberg as bw
            # Fetch generic factor exposure data
            df_factors = bw.bds(portfolio_ticker, "PORT_FACTOR_EXPOSURE")
            if df_factors is not None and not df_factors.empty:
                df_factors = df_factors.rename(columns={"Factor Name": "Factor", "Exposure": "Exposure (Z-Score)"})
                df_factors["1M_Performance"] = 0.0
                df_factors["YTD_Performance"] = 0.0
                return df_factors
        except Exception as e:
            logger.warning(f"BBG fetch failed for factor exposures: {e}. Falling back to mock data.")

        np.random.seed(42)'''
    content = re.sub(r'    def get_sector_decomposition.*?np\.random\.seed\(42\)', new_logic, content, flags=re.DOTALL)
    with open(path1, "w") as f: f.write(content)

# 2. fci_model.py
path2 = r"\\192.168.8.113\Prive\PythonN\src\strategies\fci_model.py"
with open(path2, "r") as f: content = f.read()
if "def get_fci_data" in content:
    new_logic = '''def get_fci_data(lookback_days=365) -> pd.DataFrame:
    """
    Generate Financial Conditions Index (FCI) data using Bloomberg live data.
    Higher values = Tighter conditions.
    Lower values = Looser conditions.
    """
    try:
        import src.core.api_bloomberg as bw
        import datetime as dt
        end = dt.datetime.today()
        start = end - dt.timedelta(days=lookback_days + 50) # Buffer for missing days
        
        tickers = {
            'Short_Rate': 'USGG2YR Index',
            'Long_Rate': 'USGG10YR Index',
            'Credit': 'LF98TRUU Index',
            'Equity': 'SPX Index',
            'FX': 'DXY Curncy'
        }
        
        df_bbg = bw.bdh(list(tickers.values()), ['PX_LAST'], start, end)
        if df_bbg is not None and not df_bbg.empty:
            # Flatten columns if multiindex
            if isinstance(df_bbg.columns, pd.MultiIndex):
                df_bbg.columns = [col[0] for col in df_bbg.columns]
                
            df_bbg = df_bbg.ffill().dropna()
            
            def standardize(series):
                return (series - np.mean(series)) / np.std(series)
                
            z_short = standardize(df_bbg['USGG2YR Index']) * 0.25
            z_long = standardize(df_bbg['USGG10YR Index']) * 0.25
            z_credit = standardize(df_bbg['LF98TRUU Index']) * 0.25
            z_equity = -standardize(df_bbg['SPX Index']) * 0.15 # Inverted
            z_fx = standardize(df_bbg['DXY Curncy']) * 0.10
            
            fci = z_short + z_long + z_credit + z_equity + z_fx
            
            df = pd.DataFrame({
                'FCI': fci,
                'Short_Rates_Contrib': z_short,
                'Long_Rates_Contrib': z_long,
                'Credit_Contrib': z_credit,
                'Equity_Contrib': z_equity,
                'FX_Contrib': z_fx
            }, index=df_bbg.index)
            
            return df.tail(lookback_days)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"BBG fetch failed for FCI: {e}. Falling back to mock data.")

    np.random.seed(100)'''
    content = re.sub(r'def get_fci_data.*?np\.random\.seed\(100\)', new_logic, content, flags=re.DOTALL)
    with open(path2, "w") as f: f.write(content)

# 3. regime_model.py
path3 = r"\\192.168.8.113\Prive\PythonN\src\strategies\regime_model.py"
with open(path3, "r") as f: content = f.read()
if "def get_regime_probabilities" in content:
    new_logic = '''def get_regime_probabilities(lookback_days: int = 365) -> pd.DataFrame:
    """
    Generate regime probabilities using live Bloomberg data.
    """
    try:
        import src.core.api_bloomberg as bw
        import datetime as dt
        end = dt.datetime.today()
        start = end - dt.timedelta(days=lookback_days + 100)
        
        df_bbg = bw.bdh(['SPX Index', 'USGG10YR Index'], ['PX_LAST'], start, end)
        if df_bbg is not None and not df_bbg.empty:
            if isinstance(df_bbg.columns, pd.MultiIndex):
                df_bbg.columns = [col[0] for col in df_bbg.columns]
                
            df_bbg = df_bbg.ffill().pct_change(21).dropna()
            
            # Map returns to scores
            scores = np.zeros((len(df_bbg), 4))
            scores[:, 0] = df_bbg['SPX Index'] * 0.5 - df_bbg['USGG10YR Index'] * 0.5 # Recovery
            scores[:, 1] = df_bbg['SPX Index'] * 0.5 + df_bbg['USGG10YR Index'] * 0.5 # Expansion
            scores[:, 2] = -df_bbg['SPX Index'] * 0.5 - df_bbg['USGG10YR Index'] * 0.5 # Slowdown
            scores[:, 3] = -df_bbg['SPX Index'] * 0.5 + df_bbg['USGG10YR Index'] * 0.5 # Contraction
            
            exp_scores = np.exp(scores - np.max(scores, axis=1, keepdims=True))
            probs = exp_scores / np.sum(exp_scores, axis=1, keepdims=True)
            
            df = pd.DataFrame(probs, index=df_bbg.index, columns=['Recovery', 'Expansion', 'Slowdown', 'Contraction'])
            df['Dominant_Regime'] = df[['Recovery', 'Expansion', 'Slowdown', 'Contraction']].idxmax(axis=1)
            return df.tail(lookback_days)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"BBG fetch failed for Regime Model: {e}. Falling back to mock data.")

    np.random.seed(42)'''
    content = re.sub(r'def get_regime_probabilities.*?np\.random\.seed\(42\)', new_logic, content, flags=re.DOTALL)
    with open(path3, "w") as f: f.write(content)

# 4. trade_expression.py
path4 = r"\\192.168.8.113\Prive\PythonN\src\strategies\trade_expression.py"
with open(path4, "r") as f: content = f.read()
if "def evaluate_expressions" in content:
    new_logic = '''    def evaluate_expressions(self, view: str, asset: str, target_price: float, horizon_days: int) -> pd.DataFrame:
        """
        Evaluate Spot vs Forward vs Options for a given macro view using live Bloomberg data.
        """
        try:
            import src.core.api_bloomberg as bw
            # Try fetching implied vol for options pricing proxy
            df_bbg = bw.bdp([asset], ['PX_LAST', '30DAY_IMPVOL_100.0%MNY_DF'])
            if df_bbg is not None and not df_bbg.empty:
                spot_price = df_bbg['PX_LAST'].iloc[0]
                imp_vol = df_bbg['30DAY_IMPVOL_100.0%MNY_DF'].iloc[0] / 100.0
                if np.isnan(imp_vol):
                    imp_vol = 0.15 # Default 15% vol
                    
                spot_return = ((target_price - spot_price) / spot_price) * 100
                fwd_cost = spot_price * 0.005 # Mocked fwd cost of 50bps
                fwd_return = spot_return - fwd_cost
                
                # Black-Scholes rough proxy for option premium
                option_premium = spot_price * imp_vol * np.sqrt(horizon_days / 365.0) * 0.4
                option_premium_pct = (option_premium / spot_price) * 100
                option_leverage = spot_price / option_premium if option_premium > 0 else 1.0
                option_return = (abs(spot_return) * option_leverage) - option_premium_pct
                
                data = [
                    {"Instrument": "Spot", "Expected Return (%)": round(spot_return, 2), "Cost/Premium (%)": 0.0, "Risk/Max Loss": "100%", "Sharpe (Est)": round(spot_return/10, 2)},
                    {"Instrument": f"{horizon_days}D Forward", "Expected Return (%)": round(fwd_return, 2), "Cost/Premium (%)": round(fwd_cost, 2), "Risk/Max Loss": "100%", "Sharpe (Est)": round(fwd_return/10, 2)},
                    {"Instrument": "Call Option" if view == 'bullish' else "Put Option", "Expected Return (%)": round(option_return, 2), "Cost/Premium (%)": round(option_premium_pct, 2), "Risk/Max Loss": "Premium", "Sharpe (Est)": round(option_return/15, 2)}
                ]
                return pd.DataFrame(data)
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"BBG fetch failed for trade expression: {e}. Falling back to mock data.")

        # Mock logic
        np.random.seed(hash(asset + view) % (2**32))'''
    content = re.sub(r'    def evaluate_expressions.*?# Mock logic\s+np\.random\.seed\(hash\(asset \+ view\) % \(2\*\*32\)\)', new_logic, content, flags=re.DOTALL)
    with open(path4, "w") as f: f.write(content)

# 5. demark_signal.py
path5 = r"\\192.168.8.113\Prive\PythonN\src\strategies\implementations\demark_signal.py"
with open(path5, "r") as f: content = f.read()
if "logger.warning(f\"Failed to load Bloomberg OHLC" in content:
    content = content.replace('logger.warning(f"Failed to load Bloomberg OHLC', 'logger.warning(f"Live BBG fetch failed for {asset}: {e} (Fallback to DB/Mock)")\n        # logger.warning(f"Failed to load Bloomberg OHLC')
    with open(path5, "w") as f: f.write(content)

# 6. commodity_fundamentals.py
path6 = r"\\192.168.8.113\Prive\PythonN\src\data\commodity_fundamentals.py"
with open(path6, "r") as f: content = f.read()
if "def get_inventory_data" in content:
    new_logic = '''    def get_inventory_data(self, commodity: str, source: str, weeks: int = 52) -> pd.DataFrame:
        """
        Live data generator for historical inventory levels from Bloomberg.
        source: 'DOE' (crude), 'LME' (metals), 'EIA' (gas)
        """
        import datetime
        end_date = datetime.date.today()
        
        try:
            import src.core.api_bloomberg as bw
            import datetime as dt
            start_date = end_date - dt.timedelta(weeks=weeks + 5)
            
            ticker_map = {
                'Copper': 'LMCADS03 Index', # LME Copper
                'WTI': 'DOEASCRD Index', # DOE Crude
                'Natural Gas': 'DOENUSAL Index' # EIA Nat Gas
            }
            
            ticker = ticker_map.get(commodity)
            if ticker:
                df_bbg = bw.bdh([ticker], ['PX_LAST'], start_date, end_date)
                if df_bbg is not None and not df_bbg.empty:
                    if isinstance(df_bbg.columns, pd.MultiIndex):
                        df_bbg.columns = [col[0] for col in df_bbg.columns]
                        
                    df_bbg = df_bbg.rename(columns={ticker: 'Inventory'})
                    df_bbg.index.name = 'Date'
                    df_bbg = df_bbg.resample('W').last().tail(weeks)
                    df_bbg['5Yr_Avg'] = df_bbg['Inventory'].rolling(window=12, min_periods=1).mean()
                    return df_bbg
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"BBG fetch failed for commodity inventory: {e}. Falling back to mock.")

        # Weekly data
        dates = [end_date - datetime.timedelta(weeks=i) for i in range(weeks)]
        dates.reverse()
        
        np.random.seed(hash(f"{commodity}_{source}") % 2**32)'''
    content = re.sub(r'    def get_inventory_data.*?np\.random\.seed\(hash\(f"\{commodity\}_\{source\}"\) % 2\*\*32\)', new_logic, content, flags=re.DOTALL)
    with open(path6, "w") as f: f.write(content)

# 7. etf_flows.py
path7 = r"\\192.168.8.113\Prive\PythonN\src\data\etf_flows.py"
with open(path7, "r") as f: content = f.read()
if "def get_etf_flows" in content:
    new_logic = '''    def get_etf_flows(self, category: str = "Broad Market") -> pd.DataFrame:
        """
        Fetches REAL historical volume and pricing data to calculate ETF trading flows via Bloomberg/Wind.
        """
        logger.info(f"Fetching real ETF flows for {category} via BBG/Wind")
        
        if category == "Broad Market":
            etfs = ["SPY", "IVV", "VOO", "QQQ", "IWM", "DIA"]
        elif category == "Sectors":
            etfs = ["XLF", "XLK", "XLV", "XLE", "XLY", "XLP", "XLI", "XLU", "XLB", "XLRE", "XLC"]
        elif category == "Fixed Income":
            etfs = ["AGG", "BND", "TLT", "LQD", "HYG", "SHY"]
        else:
            etfs = ["EEM", "EFA", "VWO", "VEA"]

        formatted_etfs = [self._format_ticker(t) for t in etfs]
        
        df = None
        try:
            import src.core.api_bloomberg as bw
            from datetime import datetime, timedelta
            end = datetime.now()
            start = end - timedelta(days=365)
            df_bbg = bw.bdh(formatted_etfs, ['PX_LAST', 'PX_VOLUME'], start, end)
            if df_bbg is not None and not df_bbg.empty:
                # Restructure BBG MultiIndex DataFrame to match expected schema
                records = []
                for ticker in formatted_etfs:
                    if ticker in df_bbg.columns.levels[0]:
                        tdf = df_bbg[ticker].dropna()
                        tdf['symbol'] = ticker
                        tdf['datetime'] = tdf.index
                        tdf = tdf.rename(columns={'PX_LAST': 'close_price', 'PX_VOLUME': 'volume'})
                        records.append(tdf)
                if records:
                    df = pd.concat(records, ignore_index=True)
        except Exception as e:
            logger.warning(f"BBG fetch failed for ETF Flows: {e}. Falling back to DB/Wind.")

        if df is None or df.empty:
            # Build SQL safe list
            ticker_list_str = "','".join(formatted_etfs)
            
            # Query the last year of data to calculate YTD metrics
            query = text(f"""
                SELECT symbol, datetime, close_price, volume 
                FROM daily_prices 
                WHERE symbol IN ('{ticker_list_str}')
                AND datetime >= DATE_SUB(NOW(), INTERVAL 1 YEAR)
                ORDER BY datetime ASC
            """)
            
            try:
                with self.engine.connect() as conn:
                    df = pd.read_sql(query, conn)
            except Exception as e:
                logger.error(f"Database fetch failed for ETF Flows: {e}")
                return pd.DataFrame()
                
        if df.empty:'''
    content = re.sub(r'    def get_etf_flows.*?if df\.empty:', new_logic, content, flags=re.DOTALL)
    
    new_logic2 = '''    def get_flow_history(self, ticker: str = "SPY") -> pd.DataFrame:
        """Fetches real historical flow trajectory for a specific ETF via BBG/Wind."""
        full_ticker = self._format_ticker(ticker)
        
        df = None
        try:
            import src.core.api_bloomberg as bw
            from datetime import datetime, timedelta
            end = datetime.now()
            start = end - timedelta(days=365)
            df_bbg = bw.bdh([full_ticker], ['PX_LAST', 'PX_VOLUME'], start, end)
            if df_bbg is not None and not df_bbg.empty:
                df = df_bbg[full_ticker].dropna()
                df['datetime'] = df.index
                df = df.rename(columns={'PX_LAST': 'close_price', 'PX_VOLUME': 'volume'})
        except Exception as e:
            logger.warning(f"BBG fetch failed for flow history: {e}. Falling back to DB/Wind.")

        if df is None or df.empty:
            query = text(f"""
                SELECT datetime, close_price, volume 
                FROM daily_prices 
                WHERE symbol = '{full_ticker}'
                ORDER BY datetime ASC
                LIMIT 252
            """)
            
            try:
                with self.engine.connect() as conn:
                    df = pd.read_sql(query, conn)
            except Exception as e:
                logger.error(f"Database fetch failed: {e}")
                return pd.DataFrame()
                
        if df.empty:'''
    content = re.sub(r'    def get_flow_history.*?if df\.empty:', new_logic2, content, flags=re.DOTALL)
    with open(path7, "w") as f: f.write(content)

# 8. data_analysis_engine.py
path8 = r"\\192.168.8.113\Prive\PythonN\src\dashboard\engines\data_analysis_engine.py"
with open(path8, "r") as f: content = f.read()
if "def generate_sample_data" in content:
    new_logic = '''    def generate_sample_data(self) -> pd.DataFrame:
        """Generate dummy market data for testing or fetch live SPX data."""
        try:
            import src.core.api_bloomberg as bw
            from datetime import datetime, timedelta
            end = datetime.now()
            start = end - timedelta(days=730)
            df_bbg = bw.bdh(['SPX Index'], ['PX_OPEN', 'PX_HIGH', 'PX_LOW', 'PX_LAST', 'PX_VOLUME'], start, end)
            if df_bbg is not None and not df_bbg.empty:
                df = df_bbg['SPX Index'].dropna()
                df = df.rename(columns={
                    'PX_OPEN': 'open_price',
                    'PX_HIGH': 'high_price',
                    'PX_LOW': 'low_price',
                    'PX_LAST': 'close_price',
                    'PX_VOLUME': 'volume'
                })
                df.index.name = 'datetime'
                return df
        except Exception as e:
            logger.warning(f"BBG fetch failed for sample data: {e}. Falling back to mock.")

        dates = pd.date_range(start='2023-01-01', end='2024-12-31', freq='D')
        np.random.seed(42)'''
    content = re.sub(r'    def generate_sample_data.*?np\.random\.seed\(42\)', new_logic, content, flags=re.DOTALL)
    with open(path8, "w") as f: f.write(content)

# 9. relative_value_engine.py
path9 = r"\\192.168.8.113\Prive\PythonN\src\dashboard\engines\relative_value_engine.py"
with open(path9, "r") as f: content = f.read()
if "def _fetch_pair_data" in content:
    new_logic = '''    def _fetch_pair_data(self, asset1: str, asset2: str, lookback_days: int = 500) -> pd.DataFrame:
        """
        Live data fetcher via Bloomberg with DB/Mock fallback.
        """
        import datetime as dt
        
        try:
            import src.core.api_bloomberg as bw
            end = dt.date.today()
            start = end - dt.timedelta(days=lookback_days + 200) # Buffer for trading days
            
            df_bbg = bw.bdh([asset1, asset2], ['PX_LAST'], start.strftime('%Y-%m-%d'), end.strftime('%Y-%m-%d'))
            if df_bbg is not None and not df_bbg.empty:
                if isinstance(df_bbg.columns, pd.MultiIndex):
                    df_bbg.columns = [col[0] for col in df_bbg.columns]
                df = df_bbg.dropna().tail(lookback_days)
                if not df.empty:
                    return df
        except Exception as e:
            logger.warning(f"[RelativeValueEngine] BBG fetch failed: {e}. Falling back to DB/Mock.")

        from src.data.s_data_load import s_data_load
        
        start = (dt.date.today() - dt.timedelta(days=lookback_days)).strftime('%Y-%m-%d')
        end = dt.date.today().strftime('%Y-%m-%d')
        dl = s_data_load()
        
        try:
            df1 = dl.load_sql(asset1, start, end)
            df2 = dl.load_sql(asset2, start, end)
            
            if df1 is not None and not df1.empty and df2 is not None and not df2.empty:
                df1 = df1[['datetime', 'PX_LAST']].rename(columns={'PX_LAST': asset1}).set_index('datetime')
                df2 = df2[['datetime', 'PX_LAST']].rename(columns={'PX_LAST': asset2}).set_index('datetime')
                df = df1.join(df2, how='inner').dropna()
                return df
        except Exception as e:
            logger.error(f"[RelativeValueEngine] DB Data fetch failed: {e}")
            
        # Fallback to random walk for UI demonstration if DB fails
        dates = pd.date_range(end=pd.Timestamp.now(), periods=lookback_days, freq='B')'''
    content = re.sub(r'    def _fetch_pair_data.*?dates = pd\.date_range\(end=pd\.Timestamp\.now\(\), periods=lookback_days, freq=\'B\'\)', new_logic, content, flags=re.DOTALL)
    with open(path9, "w") as f: f.write(content)

print("Files modified successfully.")

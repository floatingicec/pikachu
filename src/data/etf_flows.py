import pandas as pd
import numpy as np
import logging
from datetime import datetime, timedelta
from src.dash_app.utils import get_engine
from sqlalchemy import text

logger = logging.getLogger(__name__)

class ETFFlowsMonitor:
    def __init__(self):
        # Connect to the primary daily database
        self.engine = get_engine('pikachu_v2')

    def _format_ticker(self, ticker: str) -> str:
        """Helper to append Bloomberg equity suffix if missing."""
        if not ticker.endswith("Equity") and not ticker.endswith("Index") and not ticker.endswith("Curncy"):
            return f"{ticker} US Equity"
        return ticker

    def get_etf_flows(self, category: str = "Broad Market") -> pd.DataFrame:
        """
        Fetches REAL historical volume and pricing data to calculate ETF trading flows.
        """
        logger.info(f"Fetching real ETF flows for {category}")
        
        if category == "Broad Market":
            etfs = ["SPY", "IVV", "VOO", "QQQ", "IWM", "DIA"]
        elif category == "Sectors":
            etfs = ["XLF", "XLK", "XLV", "XLE", "XLY", "XLP", "XLI", "XLU", "XLB", "XLRE", "XLC"]
        elif category == "Fixed Income":
            etfs = ["AGG", "BND", "TLT", "LQD", "HYG", "SHY"]
        else:
            etfs = ["EEM", "EFA", "VWO", "VEA"]

        formatted_etfs = [self._format_ticker(t) for t in etfs]

        # Build parameterized SQL bind list
        bind_params = {f"sym_{i}": sym for i, sym in enumerate(formatted_etfs)}
        placeholders = ", ".join(f":sym_{i}" for i in range(len(formatted_etfs)))

        # Query the last year of data to calculate YTD metrics
        query = text(f"""
            SELECT symbol, trade_date AS datetime, close_price, volume 
            FROM daily_prices 
            WHERE symbol IN ({placeholders})
            AND trade_date >= DATE_SUB(NOW(), INTERVAL 1 YEAR)
            ORDER BY trade_date ASC
        """)

        try:
            with self.engine.connect() as conn:
                df = pd.read_sql(query, conn, params=bind_params)
        except Exception as e:
            logger.error(f"Database fetch failed for ETF Flows: {e}")
            return pd.DataFrame()
            
        if df.empty:
            logger.warning(f"No database records found for ETFs in category: {category}")
            return pd.DataFrame()

        df['datetime'] = pd.to_datetime(df['datetime'])
        # Proxy for Flow = Notional Value Traded (Price * Volume) in Millions
        df['flow_proxy'] = (df['close_price'] * df['volume']) / 1e6 
        
        results = []
        for raw_ticker, full_ticker in zip(etfs, formatted_etfs):
            ticker_data = df[df['symbol'] == full_ticker].set_index('datetime')
            if ticker_data.empty:
                continue
                
            # Resample to ensure clean business day spacing
            ticker_data = ticker_data.resample('B').last().ffill()
            
            if len(ticker_data) < 2:
                continue
                
            # Calculate Flow Aggregations
            flow_1d = ticker_data['flow_proxy'].iloc[-1]
            flow_1w = ticker_data['flow_proxy'].iloc[-5:].sum() if len(ticker_data) >= 5 else ticker_data['flow_proxy'].sum()
            flow_1m = ticker_data['flow_proxy'].iloc[-21:].sum() if len(ticker_data) >= 21 else ticker_data['flow_proxy'].sum()
            
            # YTD calculation
            current_year = datetime.now().year
            ytd_data = ticker_data[ticker_data.index.year == current_year]
            flow_ytd = ytd_data['flow_proxy'].sum() if not ytd_data.empty else 0
            
            results.append({
                "Ticker": raw_ticker,
                "1D Traded ($M)": round(flow_1d, 2),
                "1W Traded ($M)": round(flow_1w, 2),
                "1M Traded ($M)": round(flow_1m, 2),
                "YTD Traded ($M)": round(flow_ytd, 2),
                "Last Price": round(ticker_data['close_price'].iloc[-1], 2)
            })
            
        res_df = pd.DataFrame(results)
        if not res_df.empty:
            res_df = res_df.sort_values(by="1W Traded ($M)", ascending=False)
            
        return res_df
        
    def get_flow_history(self, ticker: str = "SPY") -> pd.DataFrame:
        """Fetches real historical flow trajectory for a specific ETF."""
        full_ticker = self._format_ticker(ticker)

        query = text("""
            SELECT trade_date AS datetime, close_price, volume 
            FROM daily_prices 
            WHERE symbol = :symbol
            ORDER BY trade_date ASC
            LIMIT 252
        """)

        try:
            with self.engine.connect() as conn:
                df = pd.read_sql(query, conn, params={"symbol": full_ticker})
        except Exception as e:
            logger.error(f"Database fetch failed: {e}")
            return pd.DataFrame()
            
        if df.empty:
            return pd.DataFrame()

        df['Date'] = pd.to_datetime(df['datetime'])
        df['Daily Traded ($M)'] = (df['close_price'] * df['volume']) / 1e6
        df['Cumulative Traded ($M)'] = df['Daily Traded ($M)'].cumsum()
        
        return df[['Date', 'Daily Traded ($M)', 'Cumulative Traded ($M)']].set_index('Date')

def get_etf_flows_monitor() -> ETFFlowsMonitor:
    return ETFFlowsMonitor()

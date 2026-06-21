import pandas as pd
import numpy as np
import logging
from sqlalchemy import text
from src.dashboard.utils import get_engine

logger = logging.getLogger(__name__)

class EMEquityScreen:
    def __init__(self):
        # Mapping of Country/Region to their representative ETF tickers
        self.etf_mapping = {
            "China": "MCHI US Equity",
            "India": "INDA US Equity",
            "Taiwan": "EWT US Equity",
            "South Korea": "EWY US Equity",
            "Brazil": "EWZ US Equity",
            "Mexico": "EWW US Equity",
            "South Africa": "EZA US Equity",
            "Indonesia": "EIDO US Equity",
            "Malaysia": "EWM US Equity",
            "Thailand": "THD US Equity",
            "Vietnam": "VNM US Equity",
            "Saudi Arabia": "KSA US Equity"
        }

    def _calculate_rsi(self, series: pd.Series, periods: int = 14) -> pd.Series:
        """Calculate Relative Strength Index."""
        delta = series.diff()
        gain = delta.where(delta > 0, 0.0).rolling(window=periods).mean()
        loss = (-delta.where(delta < 0, 0.0)).rolling(window=periods).mean()
        # Avoid division by zero
        rs = np.where(loss == 0, 100, gain / loss)
        rsi = 100 - (100 / (1 + rs))
        return pd.Series(rsi, index=series.index)

    def _get_close_col(self, df: pd.DataFrame) -> str:
        for col in ["close_price", "close", "Close", "CLOSE", "px_last"]:
            if col in df.columns:
                return col
        return df.columns[-1]

    def run_screen(self) -> pd.DataFrame:
        """EM country ETF screen using real database data."""
        logger.info("Running EM equity screen with database data")
        
        tickers = list(self.etf_mapping.values())
        tickers_str = ", ".join(f"'{t}'" for t in tickers)
        
        try:
            engine = get_engine('pikachu_v2')
            
            query = f"""
                SELECT symbol, trade_date AS datetime, close_price, volume 
                FROM daily_prices 
                WHERE symbol IN ({tickers_str})
                ORDER BY trade_date ASC
            """
            
            with engine.connect() as conn:
                df = pd.read_sql(text(query), conn)
                
            if df.empty:
                logger.warning("No data found for EM ETFs in daily_prices.")
                return pd.DataFrame()
                
            df['datetime'] = pd.to_datetime(df['datetime'])
            close_col = self._get_close_col(df)
            
            # Pivot data so rows are dates, columns are tickers
            pivot_df = df.pivot_table(index='datetime', columns='symbol', values=close_col)
            
            results = []
            
            for country, ticker in self.etf_mapping.items():
                if ticker not in pivot_df.columns:
                    continue
                    
                prices = pivot_df[ticker].dropna()
                if len(prices) < 2:
                    continue
                    
                latest_price = prices.iloc[-1]
                
                # 1 Month Return (~21 trading days)
                ret_1m = np.nan
                if len(prices) >= 21:
                    ret_1m = (latest_price / prices.iloc[-21] - 1) * 100
                    
                # YTD Return
                ret_ytd = np.nan
                latest_year = prices.index[-1].year
                ytd_prices = prices[prices.index.year == latest_year]
                if len(ytd_prices) > 0:
                    ret_ytd = (latest_price / ytd_prices.iloc[0] - 1) * 100
                
                # RSI 14D
                rsi_14 = np.nan
                if len(prices) >= 15:
                    rsi_series = self._calculate_rsi(prices, 14)
                    rsi_14 = rsi_series.iloc[-1]
                    
                # 200D MA Trend
                trend_200d = "Neutral"
                if len(prices) >= 200:
                    ma_200 = prices.rolling(200).mean().iloc[-1]
                    if latest_price > ma_200 * 1.02:
                        trend_200d = "Uptrend"
                    elif latest_price < ma_200 * 0.98:
                        trend_200d = "Downtrend"
                        
                results.append({
                    "Country / ETF": f"{country} ({ticker.split(' ')[0]})",
                    "1M Return (%)": ret_1m,
                    "YTD Return (%)": ret_ytd,
                    "P/E Ratio": np.nan,
                    "P/B Ratio": np.nan,
                    "Dividend Yield (%)": np.nan,
                    "RSI (14D)": rsi_14,
                    "200D MA Trend": trend_200d,
                    "Macro Score (1-10)": np.nan,
                })
                
            if not results:
                return pd.DataFrame()
                
            res_df = pd.DataFrame(results)
            
            # Composite Rank based on available metrics
            valid_returns = res_df["1M Return (%)"].fillna(0)
            valid_rsi = res_df["RSI (14D)"].fillna(50)
            
            res_df["Composite Rank"] = (
                valid_returns.rank() + 
                (100 - valid_rsi).rank() # Lower RSI gets higher rank (oversold)
            ) / 2.0
            
            res_df = res_df.sort_values(by="Composite Rank", ascending=False)
            return res_df

        except Exception as e:
            logger.error(f"Error querying database for EM screen: {e}")
            return pd.DataFrame()

def get_em_equity_screen() -> EMEquityScreen:
    return EMEquityScreen()

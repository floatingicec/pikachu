import pandas as pd
from typing import Optional, List
import logging
from src.strategies.signal_base import BaseStrategy, Signal

logger = logging.getLogger(__name__)

class MultiTimeframeMomentum(BaseStrategy):
    name = "mtf_momentum"
    required_days = 800  # need > 524 days for the longest MA

    def __init__(self, price_col='close'):
        self.price_col = price_col
        self.ma_pairs = [(10, 20), (20, 40), (40, 80), (80, 160), (160, 262), (262, 524)]
    
    def generate(self, asset: str) -> Optional[Signal]:
        """Generate a discrete signal based on extreme MTF momentum."""
        ts_df = self.get_time_series(asset)
        if ts_df is None or ts_df.empty:
            return None
            
        latest = ts_df.iloc[-1]
        agg_zscore = latest['Agg Signal Zscore']
        
        if pd.isna(agg_zscore):
            return None
            
        p = latest['Price']
        
        # Fire discrete signals on extreme momentum extensions
        if agg_zscore > 2.0:
            return Signal(
                asset=asset, direction="short", strategy=self.name,
                confidence=min(1.0, (agg_zscore - 2.0) / 2.0),
                entry_price=round(p, 4), target_price=round(p * 0.95, 4), stop_price=round(p * 1.05, 4),
                rationale=f"MTF Momentum Short: Agg Zscore is {agg_zscore:.2f} (Overextended)",
                meta={"agg_signal": latest['Agg Signal'], "agg_zscore": agg_zscore}
            )
        elif agg_zscore < -2.0:
            return Signal(
                asset=asset, direction="long", strategy=self.name,
                confidence=min(1.0, (abs(agg_zscore) - 2.0) / 2.0),
                entry_price=round(p, 4), target_price=round(p * 1.05, 4), stop_price=round(p * 0.95, 4),
                rationale=f"MTF Momentum Long: Agg Zscore is {agg_zscore:.2f} (Oversold)",
                meta={"agg_signal": latest['Agg Signal'], "agg_zscore": agg_zscore}
            )
        return None

    def get_time_series(self, asset: str, days: int = None) -> Optional[pd.DataFrame]:
        """Returns the full continuous momentum time series for the asset."""
        df = self.load_data(asset, days=days or self.required_days)
        if df is None or len(df) < 550:
            return None
            
        prices = df[self.price_col].dropna()
        out = pd.DataFrame({'Price': prices})
        
        agg_signal = pd.Series(0.0, index=prices.index)
        
        for short_p, long_p in self.ma_pairs:
            short_ma = prices.rolling(window=short_p).mean()
            long_ma = prices.rolling(window=long_p).mean()
            
            # Percentage spread, similar to a MACD oscillator but in % terms
            spread = (short_ma - long_ma) / long_ma * 100
            # Standardize the spread over a rolling 1-year (252 day) window
            spread_z = (spread - spread.rolling(252).mean()) / spread.rolling(252).std()
            
            col_name = f"{short_p}D MAVG/{long_p}D MAVG Score"
            out[col_name] = spread_z.fillna(0)
            agg_signal += spread_z.fillna(0)
            
        out['Agg Signal'] = agg_signal
        out['Agg Signal Zscore'] = (agg_signal - agg_signal.rolling(252).mean()) / agg_signal.rolling(252).std()
        
        # Add basic returns
        out['daily_rtn'] = prices.pct_change()
        out['cum_rtn'] = (1 + out['daily_rtn']).cumprod() - 1
        
        return out.dropna(subset=[f"{262}D MAVG/{524}D MAVG Score"])

    def compute_group_momentum(self, assets: List[str], target_date: Optional[str] = None) -> pd.DataFrame:
        """
        Calculates cross-sectional momentum for a group of tickers on a specific date (or latest).
        Returns a DataFrame matching the structure of the cross-sectional image.
        """
        results = []
        for asset in assets:
            ts = self.get_time_series(asset)
            if ts is not None and not ts.empty:
                if target_date:
                    try:
                        row = ts.loc[:target_date].iloc[-1]
                        date_val = ts.loc[:target_date].index[-1]
                    except (KeyError, IndexError):
                        logger.debug(f"MTFMomentum: No data for asset {asset} at target_date {target_date}")
                        continue
                else:
                    row = ts.iloc[-1]
                    date_val = ts.index[-1]
                    
                data = {
                    "Ticker": asset,
                    "Date": date_val.strftime("%Y-%m-%d") if hasattr(date_val, 'strftime') else date_val,
                    "Agg Signal": row['Agg Signal'],
                    "Agg Signal Zscore": row['Agg Signal Zscore'],
                    "Price": row['Price']
                }
                for short_p, long_p in self.ma_pairs:
                    col = f"{short_p}D MAVG/{long_p}D MAVG Score"
                    data[col] = row[col]
                results.append(data)
                
        df = pd.DataFrame(results)
        if not df.empty:
            # Calculate Cross Sectional Zscore
            df['Cross Sectional Zscore'] = (df['Agg Signal'] - df['Agg Signal'].mean()) / df['Agg Signal'].std()
            
            # Reorder columns to match image
            cols = ["Ticker", "Date", "Agg Signal", "Agg Signal Zscore", "Cross Sectional Zscore", "Price"]
            ma_cols = [f"{s}D MAVG/{l}D MAVG Score" for s, l in self.ma_pairs]
            df = df[cols + ma_cols]
            
        return df

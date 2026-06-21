import pandas as pd
import numpy as np
import logging

logger = logging.getLogger(__name__)

class EquityDecomposition:
    def __init__(self):
        pass

    def get_sector_decomposition(self, index_ticker: str = "SPX Index", lookback: int = 252) -> pd.DataFrame:
        """Mock sector decomposition logic."""
        logger.info(f"Generating sector decomposition for {index_ticker}")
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
        """Mock factor exposure calculations."""
        logger.info(f"Calculating factor exposures for {portfolio_ticker}")
        np.random.seed(42)
        factors = ["Value", "Momentum", "Quality", "Size", "Low Volatility", "Dividend Yield"]
        
        data = {
            "Factor": factors,
            "Exposure (Z-Score)": np.random.normal(0, 1.5, len(factors)),
            "1M_Performance": np.random.normal(0, 0.02, len(factors)) * 100,
            "YTD_Performance": np.random.normal(0, 0.05, len(factors)) * 100
        }
        return pd.DataFrame(data)

def get_equity_decomposition() -> EquityDecomposition:
    return EquityDecomposition()

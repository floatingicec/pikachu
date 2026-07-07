import os
import json
import pandas as pd
import logging
from src.core.config import MODELS_DIR

logger = logging.getLogger(__name__)

class EquityDecomposition:
    def __init__(self):
        self.model_dir = str(MODELS_DIR)

    def get_sector_decomposition(self, index_ticker: str = "SPX Index", lookback: int = 252) -> pd.DataFrame:
        """Sector decomposition loaded from JSON config/data file."""
        logger.info(f"Loading sector decomposition for {index_ticker}")
        filename = f"{index_ticker.lower().replace(' ', '_')}_decomposition.json"
        path = os.path.join(self.model_dir, filename)
        
        try:
            if not os.path.exists(path):
                logger.warning(f"Sector decomposition file not found: {path}")
                return pd.DataFrame()
            
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            df = pd.DataFrame(data)
            if not df.empty and 'Weight' in df.columns:
                df = df.sort_values(by="Weight", ascending=False)
            return df
        except Exception as e:
            logger.error(f"Error loading sector decomposition from {path}: {e}")
            return pd.DataFrame()

    def get_factor_exposures(self, portfolio_ticker: str = "SPY US Equity") -> pd.DataFrame:
        """Factor exposures loaded from JSON config/data file."""
        logger.info(f"Loading factor exposures for {portfolio_ticker}")
        filename = f"{portfolio_ticker.lower().replace(' ', '_')}_factor_exposures.json"
        path = os.path.join(self.model_dir, filename)
        
        try:
            if not os.path.exists(path):
                logger.warning(f"Factor exposures file not found: {path}")
                return pd.DataFrame()
                
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                
            return pd.DataFrame(data)
        except Exception as e:
            logger.error(f"Error loading factor exposures from {path}: {e}")
            return pd.DataFrame()

def get_equity_decomposition() -> EquityDecomposition:
    return EquityDecomposition()

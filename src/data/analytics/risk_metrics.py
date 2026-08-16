import numpy as np
import pandas as pd
import logging
from typing import Dict, Any, List, Optional, Union

logger = logging.getLogger(__name__)

class RiskMetrics:
    """
    Module for Value at Risk (VaR), Conditional VaR (CVaR), and related risk analytics.
    Extracted from s_data_analysis.py.
    """
    
    @staticmethod
    def var_historical(returns: Union[pd.Series, pd.DataFrame], confidence_level: float = 0.95) -> float:
        """
        Calculate Historical VAR (Value at Risk).
        
        Args:
            returns: Return series
            confidence_level: Confidence level (e.g., 0.95 for 95%)
            
        Returns:
            VAR value (positive number representing loss)
        """
        if isinstance(returns, pd.DataFrame):
            returns = returns.iloc[:, 0]
            
        returns = returns.dropna()
        if len(returns) == 0:
            return 0.0
            
        return float(-np.percentile(returns, (1 - confidence_level) * 100))

    @staticmethod
    def cvar_historical(returns: Union[pd.Series, pd.DataFrame], confidence_level: float = 0.95) -> float:
        """
        Calculate Conditional VAR (Expected Shortfall).
        
        Args:
            returns: Return series
            confidence_level: Confidence level (e.g., 0.95 for 95%)
            
        Returns:
            CVAR value (positive number representing average loss beyond VAR)
        """
        if isinstance(returns, pd.DataFrame):
            returns = returns.iloc[:, 0]
            
        returns = returns.dropna()
        if len(returns) == 0:
            return 0.0
            
        var_value = RiskMetrics.var_historical(returns, confidence_level)
        cvar_returns = returns[returns <= -var_value]
        
        if len(cvar_returns) == 0:
            return float(var_value)
            
        return float(-cvar_returns.mean())
        
    @staticmethod
    def var_parametric(returns: Union[pd.Series, pd.DataFrame], confidence_level: float = 0.95) -> float:
        """
        Calculate Parametric VAR using normal distribution assumption.
        """
        import scipy.stats as stats
        if isinstance(returns, pd.DataFrame):
            returns = returns.iloc[:, 0]
            
        returns = returns.dropna()
        if len(returns) == 0:
            return 0.0
            
        mean = np.mean(returns)
        std_dev = np.std(returns)
        z_score = stats.norm.ppf(1 - confidence_level)
        
        return float(-(mean + z_score * std_dev))


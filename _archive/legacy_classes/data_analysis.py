"""
Data Analysis Script
Provides statistical analysis functions for time series financial data
"""
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
from typing import Optional, Union, List


class DataAnalysis:
    """Data analysis class for financial time series"""
    
    def __init__(self, data: pd.DataFrame = None):
        """
        Initialize with optional DataFrame
        
        Args:
            data: DataFrame with datetime index and price columns
        """
        self.data = data
    
    def load_csv(self, filepath: str, date_col: str = 'datetime') -> pd.DataFrame:
        """
        Load CSV file and standardize column names
        
        Args:
            filepath: Path to CSV file
            date_col: Name of the date/datetime column
            
        Returns:
            DataFrame with standardized columns
        """
        df = pd.read_csv(filepath, parse_dates=[date_col])
        df = df.set_index(date_col)
        df = df.sort_index()
        
        # Standardize column names to lowercase
        df.columns = df.columns.str.lower()
        
        # Map common column names
        col_mapper = {
            'close': 'close_price',
            'open': 'open_price', 
            'high': 'high_price',
            'low': 'low_price',
            'vol': 'volume',
            'close_price': 'close_price',
            'open_price': 'open_price',
            'high_price': 'high_price',
            'low_price': 'low_price',
            'volume': 'volume'
        }
        
        # Rename columns that exist
        for old, new in col_mapper.items():
            if old in df.columns and old != new:
                df.rename(columns={old: new}, inplace=True)
        
        self.data = df
        return df
    
    def set_data(self, data: pd.DataFrame):
        """Set the data for analysis"""
        self.data = data
    
    def returns(self, column: str = 'close_price') -> pd.Series:
        """
        Calculate returns
        
        Args:
            column: Price column to use
            
        Returns:
            Series of returns
        """
        if self.data is None:
            raise ValueError("No data loaded")
        
        prices = self.data[column]
        return prices.pct_change().dropna()
    
    def log_returns(self, column: str = 'close_price') -> pd.Series:
        """
        Calculate log returns
        
        Args:
            column: Price column to use
            
        Returns:
            Series of log returns
        """
        if self.data is None:
            raise ValueError("No data loaded")
        
        prices = self.data[column]
        return np.log(prices / prices.shift(1)).dropna()
    
    def cumulative_returns(self, column: str = 'close_price') -> pd.Series:
        """
        Calculate cumulative returns
        
        Args:
            column: Price column to use
            
        Returns:
            Series of cumulative returns
        """
        rets = self.returns(column)
        return (1 + rets).cumprod() - 1
    
    def volatility(self, column: str = 'close_price', annualize: bool = True) -> float:
        """
        Calculate volatility (standard deviation of returns)
        
        Args:
            column: Price column to use
            annualize: Whether to annualize the volatility
            
        Returns:
            Volatility value
        """
        rets = self.returns(column)
        vol = rets.std()
        
        if annualize:
            # Assuming daily data, multiply by sqrt(252)
            vol = vol * np.sqrt(252)
        
        return vol
    
    def sharpe_ratio(self, column: str = 'close_price', risk_free_rate: float = 0.02) -> float:
        """
        Calculate Sharpe ratio
        
        Args:
            column: Price column to use
            risk_free_rate: Annual risk-free rate
            
        Returns:
            Sharpe ratio
        """
        rets = self.returns(column)
        
        # Annualize returns and volatility
        annual_ret = rets.mean() * 252
        annual_vol = rets.std() * np.sqrt(252)
        
        return (annual_ret - risk_free_rate) / annual_vol if annual_vol != 0 else 0
    
    def max_drawdown(self, column: str = 'close_price') -> float:
        """
        Calculate maximum drawdown
        
        Args:
            column: Price column to use
            
        Returns:
            Maximum drawdown (negative value)
        """
        prices = self.data[column]
        cummax = prices.cummax()
        drawdown = (prices - cummax) / cummax
        return drawdown.min()
    
    def calmar_ratio(self, column: str = 'close_price') -> float:
        """
        Calculate Calmar ratio (return / max drawdown)
        
        Args:
            column: Price column to use
            
        Returns:
            Calmar ratio
        """
        rets = self.returns(column)
        annual_ret = rets.mean() * 252
        max_dd = abs(self.max_drawdown(column))
        
        return annual_ret / max_dd if max_dd != 0 else 0
    
    def skewness(self, column: str = 'close_price') -> float:
        """Calculate skewness of returns"""
        rets = self.returns(column)
        return rets.skew()
    
    def kurtosis(self, column: str = 'close_price') -> float:
        """Calculate kurtosis of returns"""
        rets = self.returns(column)
        return rets.kurtosis()
    
    def var(self, column: str = 'close_price', confidence: float = 0.95) -> float:
        """
        Calculate Value at Risk
        
        Args:
            column: Price column to use
            confidence: Confidence level
            
        Returns:
            VaR value (negative for loss)
        """
        rets = self.returns(column)
        return rets.quantile(1 - confidence)
    
    def cvar(self, column: str = 'close_price', confidence: float = 0.95) -> float:
        """
        Calculate Conditional Value at Risk (Expected Shortfall)
        
        Args:
            column: Price column to use
            confidence: Confidence level
            
        Returns:
            CVaR value
        """
        rets = self.returns(column)
        var = self.var(column, confidence)
        return rets[rets <= var].mean()
    
    def summary_stats(self, column: str = 'close_price') -> pd.DataFrame:
        """
        Get summary statistics for the data
        
        Args:
            column: Price column to use
            
        Returns:
            DataFrame with summary statistics
        """
        if self.data is None:
            raise ValueError("No data loaded")
        
        prices = self.data[column]
        rets = self.returns(column)
        
        stats = {
            'Start Date': prices.index[0],
            'End Date': prices.index[-1],
            'Data Points': len(prices),
            'Mean Price': prices.mean(),
            'Min Price': prices.min(),
            'Max Price': prices.max(),
            'Mean Return (Ann)': rets.mean() * 252,
            'Volatility (Ann)': self.volatility(column),
            'Sharpe Ratio': self.sharpe_ratio(column),
            'Max Drawdown': self.max_drawdown(column),
            'Calmar Ratio': self.calmar_ratio(column),
            'Skewness': self.skewness(column),
            'Kurtosis': self.kurtosis(column),
            'VaR (95%)': self.var(column, 0.95),
            'CVaR (95%)': self.cvar(column, 0.95)
        }
        
        return pd.DataFrame(stats, index=[column]).T
    
    def rolling_sharpe(self, column: str = 'close_price', window: int = 252) -> pd.Series:
        """
        Calculate rolling Sharpe ratio
        
        Args:
            column: Price column to use
            window: Rolling window size
            
        Returns:
            Series of rolling Sharpe ratios
        """
        rets = self.returns(column)
        rolling_mean = rets.rolling(window).mean() * 252
        rolling_std = rets.rolling(window).std() * np.sqrt(252)
        
        return rolling_mean / rolling_std
    
    def rolling_volatility(self, column: str = 'close_price', window: int = 252) -> pd.Series:
        """
        Calculate rolling volatility
        
        Args:
            column: Price column to use
            window: Rolling window size
            
        Returns:
            Series of rolling volatilities
        """
        rets = self.returns(column)
        return rets.rolling(window).std() * np.sqrt(252)
    
    def correlation_matrix(self, columns: List[str] = None) -> pd.DataFrame:
        """
        Calculate correlation matrix for multiple columns
        
        Args:
            columns: List of columns to correlate (default: all numeric columns)
            
        Returns:
            Correlation matrix
        """
        if self.data is None:
            raise ValueError("No data loaded")
        
        if columns is None:
            data = self.data.select_dtypes(include=[np.number])
        else:
            data = self.data[columns]
        
        return data.corr()
    
    def correlation_tobenchmark(self, column: str, benchmark_col: str = 'close_price') -> float:
        """
        Calculate correlation to benchmark
        
        Args:
            column: Column to calculate correlation for
            benchmark_col: Benchmark column
            
        Returns:
            Correlation coefficient
        """
        return self.data[column].corr(self.data[benchmark_col])


def quick_analyze(filepath: str, price_col: str = 'close_price') -> pd.DataFrame:
    """
    Quick analysis function - load CSV and get summary stats
    
    Args:
        filepath: Path to CSV file
        price_col: Name of the price column
        
    Returns:
        Summary statistics DataFrame
    """
    analyzer = DataAnalysis()
    analyzer.load_csv(filepath)
    return analyzer.summary_stats(price_col)


if __name__ == "__main__":
    # Example usage
    print("Data Analysis Module")
    print("-" * 40)
    print("Usage:")
    print("  from data_analysis import DataAnalysis")
    print("  ")
    print("  # Load data")
    print("  da = DataAnalysis()")
    print("  da.load_csv('csv/AUD_bdh.csv')")
    print("  ")
    print("  # Get summary statistics")
    print("  print(da.summary_stats('close_price'))")
    print("  ")
    print("  # Or use quick function")
    print("  print(quick_analyze('csv/AUD_bdh.csv'))")

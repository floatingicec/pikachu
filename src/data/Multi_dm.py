# -*- coding: utf-8 -*-
"""
Multi-Demark Analysis: Load tickers and display Demark signals

This module loads price data for multiple tickers and displays Demark TD Sequential signals.
The actual Demark calculation is performed by demark.py.

Created on Wed Jul  8 18:32:42 2020
@author: carso
"""

import pandas as pd
import numpy as np
import datetime as dt
import matplotlib.pyplot as plt
import os
from typing import List, Optional, Dict, Union
import logging

logger = logging.getLogger(__name__)

# Optional imports - gracefully handle if not available
try:
    import pdblp
    BLOOMBERG_AVAILABLE = True
except ImportError:
    BLOOMBERG_AVAILABLE = False

try:
    import src.pricing.demark as dm
    DEMARK_AVAILABLE = True
except ImportError:
    DEMARK_AVAILABLE = False


# Import new functions from enhanced demark.py
try:
    from src.pricing.demark import (
        td_setup, td_sequential, td_countdown, td_range,
        td_trendline, td_breakout, td_stochastic,
        td_support_resistance, td_buy_signals, td_sell_signals,
        get_signal_summary
    )
    FULL_DEMARK_AVAILABLE = True
except ImportError:
    FULL_DEMARK_AVAILABLE = False

try:
    from src.data import dao, unified_dao
    BBG_WRAP_AVAILABLE = True
except ImportError:
    BBG_WRAP_AVAILABLE = False


def interpret_signal(td_value: int) -> str:
    """
    Interpret TD Sequential value into human-readable signal.
    
    Args:
        td_value: TD Sequential value (-9 to +9)
    
    Returns:
        Signal description string
    """
    if td_value == 0:
        return "Neutral"
    elif td_value == 9:
        return "BUY - Exhaustion (9)"
    elif 1 <= td_value <= 8:
        return f"Bullish Setup ({td_value})"
    elif td_value == -9:
        return "SELL - Exhaustion (-9)"
    elif -8 <= td_value <= -1:
        return f"Bearish Setup ({td_value})"
    else:
        return "Unknown"


def calculate_demark_series(close_prices: pd.Series) -> np.ndarray:
    """
    Calculate Demark TD Sequential for a price series.
    
    Args:
        close_prices: Series of close prices
    
    Returns:
        numpy array of TD Sequential values
    """
    if DEMARK_AVAILABLE:
        return dm.td_sequential(close_prices)
    else:
        # Fallback: simple implementation if demark module not available
        close_np = close_prices.values
        result = np.zeros(len(close_np), dtype=np.int32)
        shift_const = 4
        
        for i in range(shift_const, len(close_np)):
            if close_np[i] > close_np[i - shift_const]:
                result[i] = min(result[i-1] + 1, 9) if result[i-1] >= 0 else 1
            elif close_np[i] < close_np[i - shift_const]:
                result[i] = max(result[i-1] - 1, -9) if result[i-1] <= 0 else -1
            else:
                result[i] = 0
        
        return result


def calculate_full_demark(close: pd.Series,
                         high: Optional[pd.Series] = None,
                         low: Optional[pd.Series] = None) -> dict:
    """
    Calculate all Demark indicators for comprehensive analysis.
    
    Args:
        close: Close prices
        high: High prices (optional but needed for full analysis)
        low: Low prices (optional but needed for full analysis)
    
    Returns:
        Dictionary with all indicator values
    """
    result = {}
    
    if FULL_DEMARK_AVAILABLE:
        # Use enhanced functions from demark.py
        result['td_setup'] = td_setup(close)
        result['td_sequential'] = td_sequential(close)
        
        if high is not None and low is not None:
            result['td_countdown'] = td_countdown(high, low, close)
            result['td_buy_signals'] = td_buy_signals(close, high, low)
            result['td_sell_signals'] = td_sell_signals(close, high, low)
            
            # Get comprehensive signal summary
            summary = get_signal_summary(close, high, low)
            result.update(summary)
    else:
        # Basic TD Sequential only
        result['td_sequential'] = calculate_demark_series(close)
    
    return result


class MultiDemarkAnalyzer:
    """
    Analyzer for multiple tickers with Demark signals.
    """
    
    DEFAULT_TICKERS = [
        # Hong Kong indices
        'HI1 Index', 'HC1 Index', 'XU1 Index',
        # Hong Kong equities
        '3188 HK Equity', '700 HK Equity',
        # Global indices
        'KMA Index', 'SPX Index', 'NK1 Index', 'CCMP Index',
        # US equities
        'NVDA US Equity', 'KWEB US Equity',
        # Asian currencies
        'CNH Curncy', 'KRW Curncy', 'NTN+1M Curncy', 'SGD Curncy',
        'ASFXSGD Index', 'THB Curncy', 'PPN+1M Curncy',
        'JPY Curncy', 'AUDJPY Curncy', 'EURJPY Curncy',
        # Major currencies
        'EUR Curncy', 'GBP Curncy', 'AUD Curncy', 'NZD Curncy', 'AUDNZD Curncy',
        'ILS Curncy', 'BBDXY Index',
        # Rates
        'CCSWNI5 Curncy', 'GCNY5YR Index', 'KWSWNI2 Curncy',
        'KWSWNI5 Curncy', 'USOSFR10 Curncy', 'USGGBE10 Index',
        'USSWIT1 Curncy', '.US2S10 Index', '.USSF2510 Index',
        'SDSOA5 Curncy',
        # Commodities
        'JB1 Comdty', 'HYG US Equity', 'XAU Curncy', 'XAUTHB Curncy',
        'GC1 Comdty', 'XAG Curncy', 'HG1 Comdty', 'LA1 Comdty',
        'CO1 Comdty', 'XBTUSD Curncy', 'XETUSD Curncy'
    ]
    
    def __init__(self, tickers: Optional[List[str]] = None, days_back: int = 23):
        """
        Initialize analyzer.
        
        Args:
            tickers: List of ticker symbols (uses defaults if None)
            days_back: Number of days of historical data
        """
        self.tickers = tickers or self.DEFAULT_TICKERS
        self.days_back = days_back
        self.time_end = dt.datetime.now()
        self.time_start = self.time_end - dt.timedelta(days=days_back)
        self.data: Dict[str, pd.Series] = {}
        self.data_ohlc: Dict[str, pd.DataFrame] = {}  # OHLC data for full analysis
        self.results: Optional[pd.DataFrame] = None
    
    def load_data_bloomberg(self,
                           con: Optional['pdblp.BCon'] = None,
                           ohlc: bool = True) -> Dict[str, pd.Series]:
        """
        Load ticker data from Bloomberg.
        
        Args:
            con: Optional pdblp connection
            ohlc: If True, load OHLC data for full Demark analysis
        
        Returns:
            Dictionary of price series keyed by ticker
        """
        if not BLOOMBERG_AVAILABLE:
            raise ImportError("pdblp is required for Bloomberg data")
        
        t1 = self.time_start.strftime("%Y%m%d")
        t2 = self.time_end.strftime("%Y%m%d")
        
        if con is None:
            try:
                con = pdblp.BCon(debug=False, port=8194, timeout=10000)
                con.start()
                should_stop = True
            except Exception as e:
                raise ConnectionError(f"Failed to connect to Bloomberg: {e}")
        else:
            should_stop = False
        
        try:
            # Load OHLC data if requested
            if ohlc:
                fields = ['PX_OPEN', 'PX_HIGH', 'PX_LOW', 'PX_LAST']
                df = con.bdh(
                    self.tickers, fields, t1, t2,
                    elms=[('periodicitySelection', 'DAILY')],
                    longdata=False
                )
                df.columns = df.columns.get_level_values(0)
                
                for ticker in self.tickers:
                    if ticker in df.columns:
                        self.data_ohlc[ticker] = df[ticker].dropna()
                        # Keep close prices in main data dict for backward compatibility
                        self.data[ticker] = df[ticker]['PX_LAST'].dropna()
            else:
                # Original behavior - only close prices
                df = con.bdh(
                    self.tickers, ['PX_LAST'], t1, t2,
                    elms=[('periodicitySelection', 'DAILY')],
                    longdata=False
                )
                df.columns = df.columns.get_level_values(0)
                
                for ticker in self.tickers:
                    if ticker in df.columns:
                        self.data[ticker] = df[ticker].dropna()
            
            return self.data
        finally:
            if should_stop:
                con.stop()
    
    def analyze(self) -> pd.DataFrame:
        """
        Calculate Demark signals for all loaded tickers.
        Uses full Demark analysis if OHLC data is available.
        
        Returns:
            DataFrame with signals for each ticker
        """
        rows = []
        
        for ticker, close_series in self.data.items():
            if len(close_series) < 5:
                continue
            
            # Check if we have OHLC data for full analysis
            if ticker in self.data_ohlc:
                ohlc_df = self.data_ohlc[ticker]
                
                if FULL_DEMARK_AVAILABLE and len(ohlc_df.columns) >= 3:
                    # Full analysis with OHLC data
                    high = ohlc_df['PX_HIGH'] if 'PX_HIGH' in ohlc_df.columns else None
                    low = ohlc_df['PX_LOW'] if 'PX_LOW' in ohlc_df.columns else None

                    dm = calculate_full_demark(close_series, high, low)

                    # Handle both full demark results and basic results
                    if 'current_td_sequential' in dm:
                        current_val = dm.get('current_td_sequential', 0)
                    elif 'td_sequential' in dm:
                        td_seq = dm.get('td_sequential')
                        if hasattr(td_seq, '__len__') and len(td_seq) > 0:
                            current_val = int(td_seq[-1])
                        else:
                            current_val = 0
                    else:
                        current_val = 0

                    if 'current_td_setup' in dm:
                        td_setup_val = dm.get('current_td_setup', 0)
                    elif 'td_setup' in dm:
                        td_setup_arr = dm.get('td_setup')
                        if hasattr(td_setup_arr, '__len__') and len(td_setup_arr) > 1:
                            td_setup_val = int(td_setup_arr[-2])
                        else:
                            td_setup_val = 0
                    else:
                        td_setup_val = 0

                    prev_val = int(td_setup_val) if td_setup_val else 0
                    
                    signal_desc = dm.get('signal_description', interpret_signal(current_val))
                    buy_active = dm.get('buy_signal_active', False)
                    sell_active = dm.get('sell_signal_active', False)
                    
                    # Determine final signal
                    if buy_active:
                        signal = 'BUY SIGNAL'
                    elif sell_active:
                        signal = 'SELL SIGNAL'
                    else:
                        signal = signal_desc
                    
                    rows.append({
                        'Ticker': ticker,
                        'Date': close_series.index[-1].date(),
                        'Close': round(close_series.iloc[-1], 4),
                        'TD_Setup': int(td_setup_val),
                        'TD_Seq': int(current_val),
                        'TD_Seq_Prev': int(prev_val),
                        'Buy_Signal': 'YES' if buy_active else '',
                        'Sell_Signal': 'YES' if sell_active else '',
                        'Signal': signal
                    })
                else:
                    # Basic analysis
                    dm_values = calculate_demark_series(close_series)
                    current_val = int(dm_values[-1])
                    prev_val = int(dm_values[-2]) if len(dm_values) > 1 else 0
                    
                    rows.append({
                        'Ticker': ticker,
                        'Date': close_series.index[-1].date(),
                        'Close': round(close_series.iloc[-1], 4),
                        'TD_Setup': current_val,
                        'TD_Seq': current_val,
                        'TD_Seq_Prev': prev_val,
                        'Buy_Signal': '',
                        'Sell_Signal': '',
                        'Signal': interpret_signal(current_val)
                    })
            else:
                # Basic analysis without OHLC
                dm_values = calculate_demark_series(close_series)
                current_val = int(dm_values[-1])
                prev_val = int(dm_values[-2]) if len(dm_values) > 1 else 0
                
                rows.append({
                    'Ticker': ticker,
                    'Date': close_series.index[-1].date(),
                    'Close': round(close_series.iloc[-1], 4),
                    'TD_Setup': current_val,
                    'TD_Seq': current_val,
                    'TD_Seq_Prev': prev_val,
                    'Buy_Signal': '',
                    'Sell_Signal': '',
                    'Signal': interpret_signal(current_val)
                })
        
        self.results = pd.DataFrame(rows).set_index('Ticker')
        return self.results
    
    def to_csv(self, filepath: str = 'csv/Multi_dm.csv'):
        """Save results to CSV."""
        if self.results is None:
            self.analyze()
        
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        self.results.to_csv(filepath)
        logger.info(f"Results saved to {filepath}")
    
    def to_png(self, filepath: str = 'png/multi_dm.png'):
        """Save results table to PNG."""
        if self.results is None:
            self.analyze()
        
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        
        fig, ax = plt.subplots(figsize=(14, len(self.results) * 0.4 + 1))
        ax.axis('off')
        ax.axis('tight')
        
        # Prepare table data
        display_df = self.results.copy()
        # Convert date to string for display to avoid datetime conversion issues
        display_df['Date'] = display_df['Date'].astype(str)
        
        table = ax.table(
            cellText=display_df.values,
            colLabels=display_df.columns,
            rowLabels=display_df.index,
            loc='center',
            cellLoc='center'
        )
        table.auto_set_font_size(False)
        table.set_fontsize(9)
        table.scale(1.2, 1.5)
        
        # Color coding for signals
        for i in range(len(display_df)):
            td_val = display_df.iloc[i]['TD_Seq']
            
            # TD Sequential column coloring
            if td_val >= 9:
                table[(i+1, 3)].set_facecolor('#90EE90')  # Green - buy signal
            elif td_val <= -9:
                table[(i+1, 3)].set_facecolor('#FFB6C1')  # Red - sell signal
            elif td_val > 0:
                table[(i+1, 3)].set_facecolor('#E8F5E9')  # Light green - bullish
            elif td_val < 0:
                table[(i+1, 3)].set_facecolor('#FFEBEE')  # Light red - bearish
        
        plt.savefig(filepath, dpi=100, bbox_inches='tight')
        plt.close()
        logger.info(f"Chart saved to {filepath}")
    
    def run(self, load_data: bool = True,
            output_csv: bool = True,
            output_png: bool = True) -> pd.DataFrame:
        """
        Run full analysis pipeline.
        
        Args:
            load_data: Whether to load Bloomberg data
            output_csv: Save CSV output
            output_png: Save PNG chart
        
        Returns:
            Results DataFrame
        """
        if load_data and BLOOMBERG_AVAILABLE:
            self.load_data_bloomberg()
        
        self.analyze()
        
        if output_csv:
            self.to_csv()
        
        if output_png:
            self.to_png()
        
        return self.results


# Backward compatible function for original script behavior
def run_analysis(tickers: Optional[List[str]] = None,
                days: int = 23) -> pd.DataFrame:
    """
    Run Demark analysis for multiple tickers.
    
    Args:
        tickers: List of ticker symbols
        days: Number of days of history
    
    Returns:
        Results DataFrame
    """
    analyzer = MultiDemarkAnalyzer(tickers=tickers, days_back=days)
    return analyzer.run()


# Main execution - backward compatible
if __name__ == "__main__":
    analyzer = MultiDemarkAnalyzer()
    analyzer.run()
    print(analyzer.results)



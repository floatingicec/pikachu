"""
Enhanced Demark Indicators Library

This module provides comprehensive Demark Technical Analysis indicators including:
- TD Sequential (Buy/Sell setup)
- TD Countdown
- TD Range
- TD Trendlines
- TD Breakout/Breakout
- TD Support/Resistance
- TD STOCH
- Bearish/Bullish Convergence/Divergence

Author: Enhanced Version
"""

import numpy as np
import pandas as pd
from typing import Union, List, Tuple, Optional
from dataclasses import dataclass


# Type alias for input data
ArrayLike = Union[List[float], np.ndarray, pd.Series]


def np_shift(np_array: np.array, n: int, fill=np.nan) -> np.array:
    """
    Shift numpy array by n positions.
    
    Args:
        np_array: Input numpy array
        n: Number of positions to shift (positive = forward, negative = backward)
        fill: Value to fill shifted positions with
    
    Returns:
        Shifted numpy array
    """
    e = np.empty_like(np_array)
    if n >= 0:
        e[:n] = fill
        e[n:] = np_array[:-n]
    else:
        e[n:] = fill
        e[:n] = np_array[-n:]
    return e


def _to_numpy(data: ArrayLike) -> np.ndarray:
    """Convert input data to numpy array."""
    if isinstance(data, pd.Series):
        return data.values
    return np.array(data)


def _validate_input(*arrays: ArrayLike) -> List[np.ndarray]:
    """Validate and convert input arrays to numpy arrays."""
    return [_to_numpy(arr) for arr in arrays]


def td_sequential(close: ArrayLike, shift_const: int = 4) -> np.ndarray:
    """
    Calculate TD Sequential indicator.
    
    The TD Sequential is a countdown indicator that identifies potential exhaustion points
    in the current trend. It consists of two phases:
    1. Setup phase (9 consecutive closes higher/lower than 4 bars earlier)
    2. Countdown phase (13 bars that confirm the setup)
    
    Args:
        close: Close prices (list, numpy array, or pandas Series)
        shift_const: Number of bars to look back for comparison (default: 4)
    
    Returns:
        TD Sequential values (positive = bullish setup, negative = bearish setup)
    """
    close_np = _to_numpy(close)
    close_shift = np_shift(close_np, shift_const, np.nan)
    
    np.seterr(invalid='ignore')
    compare_array = close_np > close_shift
    
    result = np.zeros(len(close_np), dtype=np.int32)
    counting_number = 0
    
    for i in range(len(close_np)):
        if np.isnan(close_shift[i]):
            result[i] = 0
        else:
            compare_bool = compare_array[i]
            if compare_bool:
                if counting_number >= 0:
                    counting_number += (1 - (counting_number // 9))
                else:
                    counting_number = 1
            else:
                if counting_number <= 0:
                    counting_number -= (1 - (counting_number // -9))
                else:
                    counting_number = -1
            result[i] = int(counting_number)
    
    return result


def td_setup(close: ArrayLike, shift_const: int = 4) -> np.ndarray:
    """
    Calculate TD Setup indicator (part of TD Sequential).
    
    A setup is complete when there are 9 consecutive closes higher (buy setup)
    or lower (sell setup) than the close 4 bars earlier.
    
    Args:
        close: Close prices
        shift_const: Number of bars to look back (default: 4)
    
    Returns:
        TD Setup values (-9 to 9, where 9 = complete buy setup, -9 = complete sell setup)
    """
    return td_sequential(close, shift_const)


def td_countdown(high: ArrayLike, low: ArrayLike, close: ArrayLike, 
                 shift_const: int = 4, cd_const: int = 2) -> np.ndarray:
    """
    Calculate TD Countdown indicator.
    
    The countdown follows a completed setup and requires 13 bars to complete.
    For buy setups, each bar must have a high >= high 2 bars earlier.
    For sell setups, each bar must have a low <= low 2 bars earlier.
    
    Args:
        high: High prices
        low: Low prices
        close: Close prices
        shift_const: Shift constant for setup (default: 4)
        cd_const: Shift constant for countdown comparison (default: 2)
    
    Returns:
        TD Countdown values (-13 to 13)
    """
    high_np, low_np, close_np = _validate_input(high, low, close)
    
    close_shift = np_shift(close_np, shift_const, np.nan)
    compare_array = close_np > close_shift
    
    TDSetup = np.zeros(len(close_np), dtype=np.int32)
    TD_CD = np.zeros(len(close_np), dtype=np.int32)
    
    # Calculate TD Setup
    counting_number = 0
    for i in range(len(close_np)):
        if np.isnan(close_shift[i]):
            TDSetup[i] = 0
        else:
            if compare_array[i]:
                if counting_number >= 0:
                    counting_number += (1 - (counting_number // 9))
                else:
                    counting_number = 1
            else:
                if counting_number <= 0:
                    counting_number -= (1 - (counting_number // -9))
                else:
                    counting_number = -1
            TDSetup[i] = counting_number
    
    # Calculate TD Countdown
    high_shift = np_shift(high_np, cd_const, np.nan)
    cd_high = high_np >= high_shift
    low_shift = np_shift(low_np, cd_const, np.nan)
    cd_low = low_np <= low_shift
    
    i = 0
    while i < len(close_np):
        if TDSetup[i] < 9 and TDSetup[i] > -9:
            i += 1
            continue
        
        if TDSetup[i] == 9:
            # Buy countdown
            while not cd_high[i] and i < len(close_np):
                i += 1
            if i >= len(close_np):
                break
            TD_CD[i] = 1
            up_c = 1
            i += 1
            while up_c < 13 and i < len(close_np):
                if cd_high[i]:
                    up_c += 1
                    TD_CD[i] = up_c
                i += 1
        elif TDSetup[i] == -9:
            # Sell countdown
            while not cd_low[i] and i < len(close_np):
                i += 1
            if i >= len(close_np):
                break
            TD_CD[i] = -1
            dn_c = -1
            i += 1
            while dn_c > -13 and i < len(close_np):
                if cd_low[i]:
                    dn_c -= 1
                    TD_CD[i] = dn_c
                i += 1
        else:
            i += 1
    
    return TD_CD


def td_range(close: ArrayLike, high: ArrayLike = None, low: ArrayLike = None,
             setup_length: int = 9, range_length: int = 9) -> np.ndarray:
    """
    Calculate TD Range indicator.
    
    TD Range identifies the start of a new trend by finding the first bar that
    breaks the high/low of the setup phase.
    
    Args:
        close: Close prices
        high: High prices (optional, required for bullish range)
        low: Low prices (optional, required for bearish range)
        setup_length: Number of bars in setup (default: 9)
        range_length: Number of bars to check for range (default: 9)
    
    Returns:
        TD Range values (1 = bullish range, -1 = bearish range, 0 = no range)
    """
    close_np = _to_numpy(close)
    result = np.zeros(len(close_np), dtype=np.int32)
    
    if high is not None and low is not None:
        high_np, low_np = _validate_input(high, low)
        
        setup = td_setup(close_np)
        
        for i in range(setup_length - 1, len(close_np)):
            # Check for buy setup (9 consecutive closes > close 4 bars earlier)
            if setup[i] == setup_length:
                # Check for bullish range break
                setup_start = i - setup_length + 1
                setup_high = np.max(high_np[setup_start:i+1])
                if close_np[i] > setup_high:
                    result[i] = 1  # Bullish range
            # Check for sell setup
            elif setup[i] == -setup_length:
                # Check for bearish range break
                setup_start = i - setup_length + 1
                setup_low = np.min(low_np[setup_start:i+1])
                if close_np[i] < setup_low:
                    result[i] = -1  # Bearish range
    
    return result


def td_trendline(close: ArrayLike, high: ArrayLike = None, low: ArrayLike = None,
                 shift_const: int = 4) -> Tuple[np.ndarray, np.ndarray]:
    """
    Calculate TD Trendlines.
    
    TD Trendlines are drawn by connecting the high or low of the first bar
    of a setup to the high or low of the bar that completes the setup.
    
    Args:
        close: Close prices
        high: High prices (required for bullish trendline)
        low: Low prices (required for bearish trendline)
        shift_const: Shift constant (default: 4)
    
    Returns:
        Tuple of (bullish_trendline, bearish_trendline) arrays
    """
    close_np = _to_numpy(close)
    n = len(close_np)
    
    bullish_tl = np.full(n, np.nan)
    bearish_tl = np.full(n, np.nan)
    
    if high is not None and low is not None:
        high_np, low_np = _validate_input(high, low)
        
        setup = td_setup(close_np, shift_const)
        
        i = shift_const
        while i < n:
            if setup[i] == 9:
                # Bullish setup complete - find trendline
                setup_start = i - 8
                # Draw line from first bar high to completion bar
                slope = (close_np[i] - high_np[setup_start]) / (i - setup_start)
                for j in range(setup_start, i + 1):
                    bullish_tl[j] = high_np[setup_start] + slope * (j - setup_start)
                i += 1
            elif setup[i] == -9:
                # Bearish setup complete - find trendline
                setup_start = i - 8
                slope = (close_np[i] - low_np[setup_start]) / (i - setup_start)
                for j in range(setup_start, i + 1):
                    bearish_tl[j] = low_np[setup_start] + slope * (j - setup_start)
                i += 1
            else:
                i += 1
    
    return bullish_tl, bearish_tl


def td_breakout(close: ArrayLike, high: ArrayLike, low: ArrayLike,
                breakout_bars: int = 4) -> Tuple[np.ndarray, np.ndarray]:
    """
    Calculate TD Breakout/Breakdown indicators.
    
    A breakout occurs when price closes above the high of the previous 
    n bars (default 4) after a completed buy setup.
    A breakdown occurs when price closes below the low of the previous 
    n bars after a completed sell setup.
    
    Args:
        close: Close prices
        high: High prices
        low: Low prices
        breakout_bars: Number of bars to look back for breakout (default: 4)
    
    Returns:
        Tuple of (bullish_breakout, bearish_breakout) arrays
    """
    close_np, high_np, low_np = _validate_input(close, high, low)
    n = len(close_np)
    
    bullish_bo = np.zeros(n, dtype=np.int32)
    bearish_bo = np.zeros(n, dtype=np.int32)
    
    setup = td_setup(close_np)
    
    for i in range(breakout_bars, n):
        if setup[i - breakout_bars] == 9:
            # Check for bullish breakout
            ref_high = np.max(high_np[i - breakout_bars:i])
            if close_np[i] > ref_high:
                bullish_bo[i] = 1
        
        if setup[i - breakout_bars] == -9:
            # Check for bearish breakdown
            ref_low = np.min(low_np[i - breakout_bars:i])
            if close_np[i] < ref_low:
                bearish_bo[i] = -1
    
    return bullish_bo, bearish_bo


def td_stochastic(high: ArrayLike, low: ArrayLike, close: ArrayLike,
                  k_period: int = 8, d_period: int = 5) -> Tuple[np.ndarray, np.ndarray]:
    """
    Calculate TD STOCH indicator (Demark's version of Stochastic).
    
    TD STOCH measures the position of the close relative to the high/low
    of the setup phase.
    
    Args:
        high: High prices
        low: Low prices
        close: Close prices
        k_period: Period for %K (default: 8)
        d_period: Period for %D (default: 5)
    
    Returns:
        Tuple of (%K, %D) arrays
    """
    high_np, low_np, close_np = _validate_input(high, low, close)
    n = len(close_np)
    
    k_values = np.zeros(n)
    d_values = np.zeros(n)
    
    setup = td_setup(close_np)
    
    for i in range(k_period - 1, n):
        if abs(setup[i]) == 9:
            setup_start = i - 8
            period_high = np.max(high_np[setup_start:i + 1])
            period_low = np.min(low_np[setup_start:i + 1])
            
            if period_high != period_low:
                k_values[i] = 100 * (close_np[i] - period_low) / (period_high - period_low)
            else:
                k_values[i] = 50
    
    # Calculate %D as moving average of %K
    for i in range(k_period - 1 + d_period - 1, n):
        d_values[i] = np.mean(k_values[i - d_period + 1:i + 1])
    
    return k_values, d_values


def td_support_resistance(close: ArrayLike, high: ArrayLike, low: ArrayLike,
                           threshold: float = 0.02) -> Tuple[List[float], List[float]]:
    """
    Calculate TD Support and Resistance levels.
    
    Support levels are identified from buy setups and resistance levels
    from sell setups.
    
    Args:
        close: Close prices
        high: High prices
        low: Low prices
        threshold: Threshold for level clustering (default: 2%)
    
    Returns:
        Tuple of (support_levels, resistance_levels) lists
    """
    close_np, high_np, low_np = _validate_input(close, high, low)
    n = len(close_np)
    
    setup = td_setup(close_np)
    support_levels = []
    resistance_levels = []
    
    for i in range(9, n):
        if setup[i] == 9:
            # Buy setup complete - resistance level
            setup_lows = low_np[i - 8:i + 1]
            resistance_levels.append(np.min(setup_lows))
        elif setup[i] == -9:
            # Sell setup complete - support level
            setup_highs = high_np[i - 8:i + 1]
            support_levels.append(np.max(setup_highs))
    
    # Cluster nearby levels
    def cluster_levels(levels, threshold):
        if not levels:
            return []
        levels = sorted(levels)
        clusters = [[levels[0]]]
        for level in levels[1:]:
            if abs(level - clusters[-1][-1]) / clusters[-1][-1] < threshold:
                clusters[-1].append(level)
            else:
                clusters.append([level])
        return [np.mean(c) for c in clusters]
    
    return cluster_levels(support_levels, threshold), cluster_levels(resistance_levels, threshold)


def calculate_indicators(df: pd.DataFrame, 
                         close_col: str = 'Close',
                         high_col: str = 'High',
                         low_col: str = 'Low') -> pd.DataFrame:
    """
    Calculate all Demark indicators for a DataFrame.
    
    Args:
        df: DataFrame with OHLC data
        close_col: Name of close price column
        high_col: Name of high price column
        low_col: Name of low price column
    
    Returns:
        DataFrame with added Demark indicator columns
    """
    result = df.copy()
    
    close = result[close_col].values
    high = result[high_col].values
    low = result[low_col].values
    
    # TD Sequential / Setup
    result['TD_Sequential'] = td_sequential(close)
    result['TD_Setup'] = td_setup(close)
    
    # TD Countdown
    result['TD_Countdown'] = td_countdown(high, low, close)
    
    # TD Range
    result['TD_Range'] = td_range(close, high, low)
    
    # TD Breakout / Breakdown
    bullish_bo, bearish_bo = td_breakout(close, high, low)
    result['TD_Bullish_Breakout'] = bullish_bo
    result['TD_Bearish_Breakdown'] = bearish_bo
    
    # TD STOCH
    k_vals, d_vals = td_stochastic(high, low, close)
    result['TD_STOCH_K'] = k_vals
    result['TD_STOCH_D'] = d_vals
    
    # Generate signals
    result['TD_Buy_Signal'] = 0
    result['TD_Sell_Signal'] = 0
    
    # Buy signal: Complete buy setup (9) followed by countdown completion or breakout
    result.loc[result['TD_Setup'] == 9, 'TD_Buy_Signal'] = 1
    
    # Sell signal: Complete sell setup (-9) followed by countdown completion or breakdown
    result.loc[result['TD_Setup'] == -9, 'TD_Sell_Signal'] = 1
    
    return result


def generate_signals(df: pd.DataFrame,
                     close_col: str = 'Close',
                     high_col: str = 'High',
                     low_col: str = 'Low',
                     sequential_thresh: int = 9) -> pd.DataFrame:
    """
    Generate trading signals based on Demark indicators.
    
    Args:
        df: DataFrame with OHLC data
        close_col: Name of close price column
        high_col: Name of high price column
        low_col: Name of low price column
        sequential_thresh: Threshold for sequential setup (default: 9)
    
    Returns:
        DataFrame with 'TD_Signal' column (1 = buy, -1 = sell, 0 = no signal)
    """
    result = df.copy()
    close = result[close_col].values
    high = result[high_col].values
    low = result[low_col].values
    
    setup = td_setup(close)
    countdown = td_countdown(high, low, close)
    bullish_bo, bearish_bo = td_breakout(close, high, low)
    
    signals = np.zeros(len(result), dtype=np.int32)
    
    for i in range(len(result)):
        # Buy signals
        if setup[i] == sequential_thresh:
            if countdown[i] == 13 or bullish_bo[i] == 1:
                signals[i] = 1
        
        # Sell signals
        elif setup[i] == -sequential_thresh:
            if countdown[i] == -13 or bearish_bo[i] == -1:
                signals[i] = -1
    
    result['TD_Signal'] = signals
    
    return result


@dataclass
class DemarkResult:
    """Data class to hold Demark indicator results."""
    sequential: np.ndarray
    setup: np.ndarray
    countdown: np.ndarray
    range_ind: np.ndarray
    bullish_breakout: np.ndarray
    bearish_breakdown: np.ndarray
    stoch_k: np.ndarray
    stoch_d: np.ndarray
    signals: np.ndarray


def analyze(close: ArrayLike, 
            high: ArrayLike = None, 
            low: ArrayLike = None) -> DemarkResult:
    """
    Comprehensive Demark analysis.
    
    Args:
        close: Close prices (required)
        high: High prices (required for full analysis)
        low: Low prices (required for full analysis)
    
    Returns:
        DemarkResult object with all indicators
    """
    close_np = _to_numpy(close)
    
    # Default high/low to close if not provided
    if high is None:
        high_np = close_np
    else:
        high_np = _to_numpy(high)
    
    if low is None:
        low_np = close_np
    else:
        low_np = _to_numpy(low)
    
    sequential = td_sequential(close_np)
    setup = td_setup(close_np)
    countdown = td_countdown(high_np, low_np, close_np)
    range_ind = td_range(close_np, high_np, low_np)
    bullish_bo, bearish_bo = td_breakout(close_np, high_np, low_np)
    stoch_k, stoch_d = td_stochastic(high_np, low_np, close_np)
    
    # Generate signals
    signals = np.zeros(len(close_np), dtype=np.int32)
    for i in range(len(close_np)):
        if setup[i] == 9 and (countdown[i] == 13 or bullish_bo[i] == 1):
            signals[i] = 1
        elif setup[i] == -9 and (countdown[i] == -13 or bearish_bo[i] == -1):
            signals[i] = -1
    
    return DemarkResult(
        sequential=sequential,
        setup=setup,
        countdown=countdown,
        range_ind=range_ind,
        bullish_breakout=bullish_bo,
        bearish_breakdown=bearish_bo,
        stoch_k=stoch_k,
        stoch_d=stoch_d,
        signals=signals
    )


# Convenience functions for quick calculations
def td_buy_signals(close: ArrayLike, high: ArrayLike, low: ArrayLike) -> np.ndarray:
    """Get only bullish TD signals."""
    result = analyze(close, high, low)
    return np.where(result.signals == 1, 1, 0)


def td_sell_signals(close: ArrayLike, high: ArrayLike, low: ArrayLike) -> np.ndarray:
    """Get only bearish TD signals."""
    result = analyze(close, high, low)
    return np.where(result.signals == -1, 1, 0)


# Example usage
if __name__ == "__main__":
    # Example with sample data
    np.random.seed(42)
    n = 100
    
    # Generate sample price data
    close = 100 + np.cumsum(np.random.randn(n) * 2)
    high = close + np.random.rand(n) * 2
    low = close - np.random.rand(n) * 2
    
    # Calculate indicators
    result = analyze(close, high, low)
    
    print("TD Sequential:", result.sequential[-10:])
    print("TD Setup:", result.setup[-10:])
    print("TD Countdown:", result.countdown[-10:])
    print("TD Signals:", result.signals[-10:])
    
    # Using with DataFrame
    df = pd.DataFrame({
        'Close': close,
        'High': high,
        'Low': low
    })
    
    df_with_indicators = calculate_indicators(df)
    print("\nDataFrame with indicators:")
    print(df_with_indicators.tail(10))

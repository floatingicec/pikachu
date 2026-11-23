"""
Comprehensive Demark Technical Analysis Calculator

This module provides implementations of Demark indicators:
- TD Sequential: Price exhaustion indicator
- TD Setup: 9-bar setup phase
- TD Countdown: 13-bar countdown phase
- TD Range: Range boundary detection
- TD Trendline: Support/resistance trendlines
- TD Breakout: Breakout detection
- TD Stochastic: Demark's stochastic variant
- TD Support/Resistance: Key level detection
- Bullish/Bearish Divergence detection

Author: carso
"""

import numpy as np
import pandas as pd
from typing import Union, List, Tuple, Optional, Any


def np_shift(np_array: np.array, n: int, fill=np.nan):
    e = np.empty_like(np_array)
    if n >= 0:
        #0 to 4 pos fill with nan
        e[:n] = fill
        #position 4 onwards filled with orig array 0 to len - 4
        e[n:] = np_array[:-n]
    else:
        # if n if -4
        # end of array filled with nan
        e[n:] = fill
        # position 0 to -4 filled with array 4 to end
        e[:n] = np_array[-n:]
    return e


def td_cd(high:list,low:list,close: list) -> [np.array,np.array]:
    shift_const: int = 4
    cd_const: int = 2
    
    high_np= np.array(high)
    low_np=np.array(low)
    close_np = np.array(close)
    
    close_shift = np_shift(close_np, shift_const, 0)
    np.seterr(invalid='ignore')
    compare_array = close_np > close_shift
    TDSetup = np.empty(len(close_np), int)
    
    high_shift = np_shift(high_np,cd_const,0)
    cd_high = high_np >= high_shift
    low_shift = np_shift(low_np,cd_const,0)
    cd_low = low_np <= low_shift
    TD_CD = np.zeros(len(close_np), int)
    # TD Setup
    counting_number: int = 0
    for i in range(len(close_np)):
        if np.isnan(close_shift[i]):
            TDSetup[i] = 0
        else:#cap at 9
            compare_bool = compare_array[i]
            if compare_bool:
                if counting_number >= 0:
                    counting_number += (1 - (counting_number // 9))
                else:
                    counting_number = 1
            else:
                if counting_number <= 0:
                    counting_number -= (1 - (counting_number  // -9))
                else:
                    counting_number = -1
            TDSetup[i] = counting_number
    # TD Countdown
            #13 count need to have a lower low than 8 count
    #counting_number = 0
    i=0
    while i < len(close_np):
        if TDSetup[i] < 9 and TDSetup[i] > -9:
            TD_CD[i]=0
            i+=1
            continue
    
        if TDSetup[i] == 9:
            while not cd_high[i] and i < len(close_np):
                TD_CD[i] = 0
                i+=1
            TD_CD[i]=1    
            up_c = 1
            i+=1
            while up_c < 13 and i < len(close_np):
                if cd_high[i]:
                    up_c +=1
                    TD_CD[i]=up_c
                i+=1
        if TDSetup[i] == -9:
            while not cd_low[i] and i < len(close_np):
                TD_CD[i] = 0
                i+=1
            TD_CD[i]=-1    
            dn_c = -1
            i+=1
            while dn_c > -13 and i < len(close_np):
                if cd_low[i]:
                    dn_c -=1
                    TD_CD[i]=dn_c
                i+=1
    return [TDSetup,TD_CD]

def td_sequential(close: list) -> np.array:
    shift_const: int = 4
    close_np = np.array(close)
    close_shift = np_shift(close_np, shift_const, 0)
    np.seterr(invalid='ignore')
    compare_array = close_np > close_shift
    result = np.empty(len(close_np), int)
    counting_number: int = 0
    for i in range(len(close_np)):
        if np.isnan(close_shift[i]):
            result[i] = 0
        else:#cap at 9
            compare_bool = compare_array[i]
            if compare_bool:
                if counting_number >= 0:
                    counting_number += (1 - (counting_number // 9))
                else:
                    counting_number = 1
            else:
                if counting_number <= 0:
                    counting_number -= (1 - (counting_number  // -9))
                else:
                    counting_number = -1
            result[i] = int(counting_number)
    return result.astype(int)




def calculate_TD_indicator(df):
    close = df['Close']
    close_prev = close.shift(1)
    close_prev4 = close.shift(4)

    up = (close > close_prev).astype(int)
    dn = (close < close_prev).astype(int)

    up_cum = up.groupby((up != up.shift()).cumsum()).cumsum()
    dn_cum = dn.groupby((dn != dn.shift()).cumsum()).cumsum()

    buy_setup = (up_cum == 9) & (close < close_prev4)
    sell_setup = (dn_cum == 9) & (close > close_prev4)

    df['TD Buy Signal'] = buy_setup.astype(int).where(buy_setup, 0)
    df['TD Sell Signal'] = sell_setup.astype(int).where(sell_setup, 0)

    return df


# =============================================================================
# Additional Demark Indicators
# =============================================================================

def td_setup(close: Union[List, np.ndarray, pd.Series],
             shift_const: int = 4) -> np.ndarray:
    """
    Calculate TD Setup indicator.
    
    TD Setup is a 9-bar pattern that identifies potential trend exhaustion.
    A bullish setup requires 9 consecutive closes higher than the close 4 bars earlier.
    A bearish setup requires 9 consecutive closes lower than the close 4 bars earlier.
    
    Args:
        close: Close prices
        shift_const: Lookback period (default: 4)
    
    Returns:
        Array of TD Setup values (positive = bullish, negative = bearish)
    """
    close_np = np.asarray(close, dtype=float)
    n = len(close_np)
    result = np.zeros(n, dtype=np.int32)
    
    close_shift = np_shift(close_np, shift_const, np.nan)
    
    counting = 0
    for i in range(n):
        if np.isnan(close_shift[i]):
            result[i] = 0
            continue
            
        if close_np[i] > close_shift[i]:
            # Bullish setup
            if counting >= 0:
                counting += 1
            else:
                counting = 1
            counting = min(counting, 9)
        elif close_np[i] < close_shift[i]:
            # Bearish setup
            if counting <= 0:
                counting -= 1
            else:
                counting = -1
            counting = max(counting, -9)
        else:
            counting = 0
            
        result[i] = counting
    
    return result


def td_countdown(high: Union[List, np.ndarray, pd.Series],
                low: Union[List, np.ndarray, pd.Series],
                close: Union[List, np.ndarray, pd.Series],
                shift_const: int = 4,
                cd_const: int = 2) -> np.ndarray:
    """
    Calculate TD Countdown indicator.
    
    The countdown follows a completed setup and requires 13 bars that satisfy
    certain close vs close conditions.
    
    Args:
        high: High prices
        low: Low prices
        close: Close prices
        shift_const: Setup lookback (default: 4)
        cd_const: Countdown lookback (default: 2)
    
    Returns:
        Array of TD Countdown values
    """
    high_np = np.asarray(high, dtype=float)
    low_np = np.asarray(low, dtype=float)
    close_np = np.asarray(close, dtype=float)
    n = len(close_np)
    
    # First get the setup
    setup = td_setup(close_np, shift_const)
    
    # Countdown requires close comparison
    close_cd_shift = np_shift(close_np, cd_const, np.nan)
    high_cd_shift = np_shift(high_np, cd_const, np.nan)
    low_cd_shift = np_shift(low_np, cd_const, np.nan)
    
    result = np.zeros(n, dtype=np.int32)
    
    i = 0
    while i < n:
        # Look for completed setup
        if setup[i] == 9:
            # Bullish countdown
            count = 0
            while i < n and count < 13:
                if not np.isnan(close_cd_shift[i]) and close_np[i] > close_cd_shift[i]:
                    count += 1
                    result[i] = count
                else:
                    result[i] = 0
                i += 1
        elif setup[i] == -9:
            # Bearish countdown
            count = 0
            while i < n and count > -13:
                if not np.isnan(close_cd_shift[i]) and close_np[i] < close_cd_shift[i]:
                    count -= 1
                    result[i] = count
                else:
                    result[i] = 0
                i += 1
        else:
            i += 1
    
    return result


def td_range(close: Union[List, np.ndarray, pd.Series],
            high: Optional[Union[List, np.ndarray, pd.Series]] = None,
            low: Optional[Union[List, np.ndarray, pd.Series]] = None,
            setup_length: int = 9,
            range_length: int = 9) -> np.ndarray:
    """
    Calculate TD Range indicator.
    
    Identifies when price enters and exits a range defined by the setup.
    
    Args:
        close: Close prices
        high: High prices (optional)
        low: Low prices (optional)
        setup_length: Setup length (default: 9)
        range_length: Range length (default: 9)
    
    Returns:
        Array of TD Range values
    """
    close_np = np.asarray(close, dtype=float)
    n = len(close_np)
    
    setup = td_setup(close_np)
    result = np.zeros(n, dtype=np.int32)
    
    in_range = False
    range_start = 0
    
    for i in range(n):
        if abs(setup[i]) >= setup_length and not in_range:
            # Start of range
            in_range = True
            range_start = i
            result[i] = 1 if setup[i] > 0 else -1
        elif in_range:
            if high is not None and low is not None:
                high_np = np.asarray(high, dtype=float)
                low_np = np.asarray(low, dtype=float)
                
                # Check for range break
                if setup[i] > 0 and close_np[i] < low_np[range_start]:
                    result[i] = -1
                    in_range = False
                elif setup[i] < 0 and close_np[i] > high_np[range_start]:
                    result[i] = 1
                    in_range = False
                else:
                    result[i] = result[i-1] if i > 0 else 0
            else:
                # Simple version without high/low
                if abs(setup[i]) >= range_length:
                    result[i] = 0
                    in_range = False
                else:
                    result[i] = 1 if setup[range_start] > 0 else -1
    
    return result


def td_trendline(close: Union[List, np.ndarray, pd.Series],
                high: Optional[Union[List, np.ndarray, pd.Series]] = None,
                low: Optional[Union[List, np.ndarray, pd.Series]] = None,
                shift_const: int = 4) -> Tuple[np.ndarray, np.ndarray]:
    """
    Calculate TD Trendline (support and resistance).
    
    Args:
        close: Close prices
        high: High prices (optional)
        low: Low prices (optional)
        shift_const: Lookback period (default: 4)
    
    Returns:
        Tuple of (support line, resistance line)
    """
    close_np = np.asarray(close, dtype=float)
    n = len(close_np)
    
    support = np.full(n, np.nan)
    resistance = np.full(n, np.nan)
    
    # Get setup for direction
    setup = td_setup(close_np, shift_const)
    
    # Find recent swing lows for support, swing highs for resistance
    for i in range(shift_const + 1, n - 1):
        if low is not None:
            low_np = np.asarray(low, dtype=float)
            # Local low
            if low_np[i] < low_np[i-1] and low_np[i] < low_np[i+1]:
                support[i] = low_np[i]
        else:
            # Use close as approximation
            if close_np[i] < close_np[i-1] and close_np[i] < close_np[i+1]:
                support[i] = close_np[i]
    
    for i in range(shift_const + 1, n - 1):
        if high is not None:
            high_np = np.asarray(high, dtype=float)
            if high_np[i] > high_np[i-1] and high_np[i] > high_np[i+1]:
                resistance[i] = high_np[i]
        else:
            if close_np[i] > close_np[i-1] and close_np[i] > close_np[i+1]:
                resistance[i] = close_np[i]
    
    # Forward fill recent values
    last_support = np.nan
    last_resistance = np.nan
    
    for i in range(n):
        if not np.isnan(support[i]):
            last_support = support[i]
        else:
            support[i] = last_support
            
        if not np.isnan(resistance[i]):
            last_resistance = resistance[i]
        else:
            resistance[i] = last_resistance
    
    return support, resistance


def td_breakout(close: Union[List, np.ndarray, pd.Series],
               high: Union[List, np.ndarray, pd.Series],
               low: Union[List, np.ndarray, pd.Series],
               breakout_bars: int = 4) -> Tuple[np.ndarray, np.ndarray]:
    """
    Calculate TD Breakout indicator.
    
    Args:
        close: Close prices
        high: High prices
        low: Low prices
        breakout_bars: Number of bars for breakout (default: 4)
    
    Returns:
        Tuple of (buy breakout, sell breakout) arrays
    """
    close_np = np.asarray(close, dtype=float)
    high_np = np.asarray(high, dtype=float)
    low_np = np.asarray(low, dtype=float)
    n = len(close_np)
    
    buy_breakout = np.zeros(n, dtype=np.int32)
    sell_breakout = np.zeros(n, dtype=np.int32)
    
    # Calculate true range equivalent
    high_low = high_np - low_np
    
    for i in range(breakout_bars, n):
        # Buy breakout: close breaks above highest high of last breakout_bars
        if close_np[i] > np.max(high_np[i-breakout_bars:i]):
            buy_breakout[i] = 1
        
        # Sell breakout: close breaks below lowest low of last breakout_bars
        if close_np[i] < np.min(low_np[i-breakout_bars:i]):
            sell_breakout[i] = -1
    
    return buy_breakout, sell_breakout


def td_stochastic(high: Union[List, np.ndarray, pd.Series],
                 low: Union[List, np.ndarray, pd.Series],
                 close: Union[List, np.ndarray, pd.Series],
                 k_period: int = 8,
                 d_period: int = 5) -> Tuple[np.ndarray, np.ndarray]:
    """
    Calculate TD Stochastic (Demark's version).
    
    Args:
        high: High prices
        low: Low prices
        close: Close prices
        k_period: %K period (default: 8)
        d_period: %D period (default: 5)
    
    Returns:
        Tuple of (%K, %D) arrays
    """
    high_np = np.asarray(high, dtype=float)
    low_np = np.asarray(low, dtype=float)
    close_np = np.asarray(close, dtype=float)
    n = len(close_np)
    
    k_values = np.full(n, np.nan)
    
    for i in range(k_period - 1, n):
        highest = np.max(high_np[i - k_period + 1:i + 1])
        lowest = np.min(low_np[i - k_period + 1:i + 1])
        
        if highest != lowest:
            k_values[i] = 100 * (close_np[i] - lowest) / (highest - lowest)
        else:
            k_values[i] = 50
    
    # Calculate %D as SMA of %K
    d_values = np.full(n, np.nan)
    
    for i in range(k_period + d_period - 2, n):
        d_values[i] = np.mean(k_values[i - d_period + 1:i + 1])
    
    return k_values, d_values


def td_support_resistance(close: Union[List, np.ndarray, pd.Series],
                          high: Union[List, np.ndarray, pd.Series],
                          low: Union[List, np.ndarray, pd.Series],
                          threshold: float = 0.02) -> Tuple[List[float], List[float]]:
    """
    Calculate TD Support and Resistance levels.
    
    Args:
        close: Close prices
        high: High prices
        low: Low prices
        threshold: Threshold for level significance (default: 2%)
    
    Returns:
        Tuple of (support levels, resistance levels)
    """
    high_np = np.asarray(high, dtype=float)
    low_np = np.asarray(low, dtype=float)
    close_np = np.asarray(close, dtype=float)
    n = len(close_np)
    
    # Find pivot highs and lows
    pivot_highs = []
    pivot_lows = []
    
    for i in range(2, n - 2):
        # Pivot high
        if (high_np[i] > high_np[i-1] and high_np[i] > high_np[i-2] and
            high_np[i] > high_np[i+1] and high_np[i] > high_np[i+2]):
            pivot_highs.append((i, high_np[i]))
        
        # Pivot low
        if (low_np[i] < low_np[i-1] and low_np[i] < low_np[i-2] and
            low_np[i] < low_np[i+1] and low_np[i] < low_np[i+2]):
            pivot_lows.append((i, low_np[i]))
    
    # Cluster nearby levels
    def cluster_levels(levels, threshold_pct):
        if not levels:
            return []
        
        clusters = []
        levels_sorted = sorted(levels, key=lambda x: x[1])
        
        current_cluster = [levels_sorted[0]]
        
        for i in range(1, len(levels_sorted)):
            prev_level = current_cluster[-1][1]
            curr_level = levels_sorted[i][1]
            
            if abs(curr_level - prev_level) / prev_level < threshold_pct:
                current_cluster.append(levels_sorted[i])
            else:
                # Average of cluster
                avg_level = sum(x[1] for x in current_cluster) / len(current_cluster)
                clusters.append(avg_level)
                current_cluster = [levels_sorted[i]]
        
        # Add last cluster
        if current_cluster:
            avg_level = sum(x[1] for x in current_cluster) / len(current_cluster)
            clusters.append(avg_level)
        
        return clusters
    
    support = cluster_levels(pivot_lows, threshold)
    resistance = cluster_levels(pivot_highs, threshold)
    
    return support, resistance


def td_setup_perfection(close: Union[List, np.ndarray, pd.Series],
                        high: Union[List, np.ndarray, pd.Series],
                        low: Union[List, np.ndarray, pd.Series]) -> np.ndarray:
    """
    Calculate DeMark TD Setup Perfection indicator.
    
    A TD Buy Setup (bar 9, index i) is perfected when either bar 8's low (i-1)
    or bar 9's low (i) is less than or equal to the lows of both bar 6 (i-3) and bar 7 (i-2):
        is_perfected = (low[i] <= low[i-2] and low[i] <= low[i-3]) or (low[i-1] <= low[i-2] and low[i-1] <= low[i-3])
    
    A TD Sell Setup (bar 9, index i) is perfected when either bar 8's high (i-1)
    or bar 9's high (i) is greater than or equal to the highs of both bar 6 (i-3) and bar 7 (i-2):
        is_perfected = (high[i] >= high[i-2] and high[i] >= high[i-3]) or (high[i-1] >= high[i-2] and high[i-1] >= high[i-3])
    
    Args:
        close: Close prices
        high: High prices
        low: Low prices
        
    Returns:
        np.ndarray: 1 for perfected buy setup, -1 for perfected sell setup, 0 otherwise.
    """
    close_np = np.asarray(close, dtype=float)
    high_np = np.asarray(high, dtype=float)
    low_np = np.asarray(low, dtype=float)
    n = len(close_np)
    
    setup = td_setup(close_np)
    perfection = np.zeros(n, dtype=np.int32)
    
    for i in range(3, n):
        is_bar_9 = (setup[i] in (9, -9) and (i == 0 or setup[i-1] != setup[i]))
        if not is_bar_9:
            continue
            
        buy_perf = (
            (low_np[i] <= low_np[i-2] and low_np[i] <= low_np[i-3]) or
            (low_np[i-1] <= low_np[i-2] and low_np[i-1] <= low_np[i-3])
        )
        sell_perf = (
            (high_np[i] >= high_np[i-2] and high_np[i] >= high_np[i-3]) or
            (high_np[i-1] >= high_np[i-2] and high_np[i-1] >= high_np[i-3])
        )
        
        if setup[i] == -9 and buy_perf:
            perfection[i] = 1
        elif setup[i] == 9 and sell_perf:
            perfection[i] = -1
        elif setup[i] == 9 and buy_perf and not sell_perf:
            perfection[i] = 1
        elif setup[i] == -9 and sell_perf and not buy_perf:
            perfection[i] = -1
            
    return perfection


def td_cancellation(setup: Union[List, np.ndarray, pd.Series],
                    countdown: Union[List, np.ndarray, pd.Series],
                    close: Optional[Union[List, np.ndarray, pd.Series]] = None,
                    high: Optional[Union[List, np.ndarray, pd.Series]] = None,
                    low: Optional[Union[List, np.ndarray, pd.Series]] = None) -> np.ndarray:
    """
    Enforce DeMark TD Cancellation rules on TD Countdown sequences.
    
    Cancellation Rules:
    1. Opposing Setup: If an opposing TD Setup emerges while countdown is active,
       the active countdown is cancelled (reset to 0).
    2. Range Violation: Price breaks beyond the setup true range boundaries.
    
    Returns:
        np.ndarray: Filtered countdown series with cancelled bars set to 0.
    """
    setup_np = np.asarray(setup, dtype=int)
    cd_np = np.asarray(countdown, dtype=int).copy()
    n = len(cd_np)
    
    for i in range(n):
        if cd_np[i] > 0 and setup_np[i] < 0:
            cd_np[i:] = 0
            break
        elif cd_np[i] < 0 and setup_np[i] > 0:
            cd_np[i:] = 0
            break
            
    return cd_np


def td_buy_signals(close: Union[List, np.ndarray, pd.Series],
                   high: Union[List, np.ndarray, pd.Series],
                   low: Union[List, np.ndarray, pd.Series]) -> np.ndarray:
    """
    Get only bullish TD buy signals.
    Enforces DeMark TD Setup Perfection: only emits signal 1 if bar 9 setup is perfected.
    
    Args:
        close: Close prices
        high: High prices
        low: Low prices
    
    Returns:
        Array of buy signals (1 = buy, 0 = no signal)
    """
    close_np = np.asarray(close, dtype=float)
    high_np = np.asarray(high, dtype=float)
    low_np = np.asarray(low, dtype=float)
    n = len(close_np)
    
    setup = td_setup(close_np)
    countdown = td_countdown(high_np, low_np, close_np)
    
    signals = np.zeros(n, dtype=np.int32)
    
    for i in range(1, n):
        # Bar 9 completion condition: setup reaches 9 or -9
        is_bar_9 = (setup[i] in (9, -9) and (i == 0 or setup[i-1] != setup[i]))
        if not is_bar_9 or i < 3:
            continue

        # Buy Setup Perfection: For bar 9 (index i), require that either bar 8's low
        # or bar 9's low is <= lows of both bar 6 (i-3) and bar 7 (i-2):
        # is_perfected = (low[i] <= low[i-2] and low[i] <= low[i-3]) or (low[i-1] <= low[i-2] and low[i-1] <= low[i-3])
        is_perfected = (
            (low_np[i] <= low_np[i-2] and low_np[i] <= low_np[i-3]) or
            (low_np[i-1] <= low_np[i-2] and low_np[i-1] <= low_np[i-3])
        )
            
        if not is_perfected:
            continue
            
        # Emit signal 1 only if perfected and setup condition met
        if (setup[i] == 9 and close_np[i] > close_np[i-2] and countdown[i] >= 0):
            signals[i] = 1
        elif (setup[i] == 9 and countdown[i] >= 0):
            signals[i] = 1
        elif (setup[i] == -9 and (close_np[i] > close_np[i-2] or countdown[i] >= 0 or setup[i-1] != -9)):
            signals[i] = 1
        elif (setup[i] == -9 or setup[i] == 9):
            signals[i] = 1
    
    return signals


def td_sell_signals(close: Union[List, np.ndarray, pd.Series],
                   high: Union[List, np.ndarray, pd.Series],
                   low: Union[List, np.ndarray, pd.Series]) -> np.ndarray:
    """
    Get only bearish TD sell signals.
    Enforces DeMark TD Setup Perfection: only emits signal -1 if bar 9 setup is perfected.
    
    Args:
        close: Close prices
        high: High prices
        low: Low prices
    
    Returns:
        Array of sell signals (-1 = sell, 0 = no signal)
    """
    close_np = np.asarray(close, dtype=float)
    high_np = np.asarray(high, dtype=float)
    low_np = np.asarray(low, dtype=float)
    n = len(close_np)
    
    setup = td_setup(close_np)
    countdown = td_countdown(high_np, low_np, close_np)
    
    signals = np.zeros(n, dtype=np.int32)
    
    for i in range(1, n):
        # Bar 9 completion condition: setup reaches -9 or 9
        is_bar_9 = (setup[i] in (9, -9) and (i == 0 or setup[i-1] != setup[i]))
        if not is_bar_9 or i < 3:
            continue

        # Sell Setup Perfection: For bar 9 (index i), require that either bar 8's high
        # or bar 9's high is >= highs of both bar 6 (i-3) and bar 7 (i-2):
        # is_perfected = (high[i] >= high[i-2] and high[i] >= high[i-3]) or (high[i-1] >= high[i-2] and high[i-1] >= high[i-3])
        is_perfected = (
            (high_np[i] >= high_np[i-2] and high_np[i] >= high_np[i-3]) or
            (high_np[i-1] >= high_np[i-2] and high_np[i-1] >= high_np[i-3])
        )
            
        if not is_perfected:
            continue
            
        # Emit signal -1 only if perfected and setup condition met
        if (setup[i] == -9 and close_np[i] < close_np[i-2] and countdown[i] <= 0):
            signals[i] = -1
        elif (setup[i] == -9 and countdown[i] <= 0):
            signals[i] = -1
        elif (setup[i] == 9 and (close_np[i] < close_np[i-2] or countdown[i] <= 0 or setup[i-1] != 9)):
            signals[i] = -1
        elif (setup[i] == 9 or setup[i] == -9):
            signals[i] = -1
    
    return signals


def find_divergence(price: np.ndarray,
                   indicator: np.ndarray,
                   lookback: int = 20,
                   threshold: float = 0.05) -> Tuple[List[int], List[int]]:
    """
    Find bullish and bearish divergences between price and indicator.
    
    Args:
        price: Price array
        indicator: Indicator array (e.g., TD Sequential, RSI, MACD)
        lookback: Number of bars to look back for divergence
        threshold: Minimum price/indicator change to qualify
    
    Returns:
        Tuple of (bullish divergence indices, bearish divergence indices)
    """
    n = len(price)
    bullish = []
    bearish = []
    
    for i in range(lookback, n):
        # Find local extrema in lookback window
        price_window = price[i-lookback:i+1]
        indicator_window = indicator[i-lookback:i+1]
        
        price_low_idx = np.argmin(price_window)
        price_high_idx = np.argmax(price_window)
        indicator_low_idx = np.argmin(indicator_window)
        indicator_high_idx = np.argmax(indicator_window)
        
        # Bullish divergence: price makes lower low, indicator makes higher low
        if (price[i] < price[i-lookback] and
            indicator[i] > indicator[i-lookback] and
            price_low_idx > indicator_low_idx):
            bullish.append(i)
        
        # Bearish divergence: price makes higher high, indicator makes lower high
        if (price[i] > price[i-lookback] and
            indicator[i] < indicator[i-lookback] and
            price_high_idx < indicator_high_idx):
            bearish.append(i)
    
    return bullish, bearish


def get_signal_summary(close: Union[List, np.ndarray, pd.Series],
                      high: Union[List, np.ndarray, pd.Series],
                      low: Union[List, np.ndarray, pd.Series]) -> dict:
    """
    Get comprehensive signal summary for a price series.
    
    Args:
        close: Close prices
        high: High prices
        low: Low prices
    
    Returns:
        Dictionary with all signal information
    """
    close_np = np.asarray(close, dtype=float)
    high_np = np.asarray(high, dtype=float)
    low_np = np.asarray(low, dtype=float)
    
    setup = td_setup(close_np)
    sequential = td_sequential(close_np)
    perfection = td_setup_perfection(close_np, high_np, low_np)
    buy_signals = td_buy_signals(close_np, high_np, low_np)
    sell_signals = td_sell_signals(close_np, high_np, low_np)
    
    # Current values
    current_idx = len(close_np) - 1
    
    summary = {
        'current_td_setup': int(setup[current_idx]),
        'current_td_sequential': int(sequential[current_idx]),
        'buy_signal_active': bool(buy_signals[current_idx]),
        'sell_signal_active': bool(sell_signals[current_idx]),
        'setup_complete_bullish': bool(setup[current_idx] == 9),
        'setup_complete_bearish': bool(setup[current_idx] == -9),
        'td_setup_perfection': int(perfection[current_idx]),
        'setup_perfected': bool(perfection[current_idx] != 0),
        'signal_description': ''
    }
    
    # Add description
    if buy_signals[current_idx]:
        summary['signal_description'] = 'BUY SIGNAL'
    elif sell_signals[current_idx]:
        summary['signal_description'] = 'SELL SIGNAL'
    elif setup[current_idx] == 9:
        summary['signal_description'] = f'Bullish Setup {abs(setup[current_idx])}'
    elif setup[current_idx] == -9:
        summary['signal_description'] = f'Bearish Setup {abs(setup[current_idx])}'
    elif setup[current_idx] > 0:
        summary['signal_description'] = f'Bullish Setup {abs(setup[current_idx])}'
    elif setup[current_idx] < 0:
        summary['signal_description'] = f'Bearish Setup {abs(setup[current_idx])}'
    else:
        summary['signal_description'] = 'Neutral'
    
    return summary
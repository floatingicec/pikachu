# -*- coding: utf-8 -*-
"""
Example Usage of Backtesting Module

This file demonstrates how to use the backtesting module with various strategies
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import backtesting module
from backtest import (
    BacktestData,
    BacktestEngine,
    VectorizedBacktestEngine,
    run_backtest,
    Strategy,
    SignalType,
    create_strategy,
    GridSearch,
    WalkForwardAnalysis,
    BacktestVisualizer,
    PerformanceMetrics
)


def generate_sample_data(n_days: int = 500, seed: int = 42) -> pd.DataFrame:
    """
    Generate sample OHLCV data for testing
    
    Args:
        n_days: Number of days
        seed: Random seed
        
    Returns:
        DataFrame with OHLCV data
    """
    rng = np.random.default_rng(seed)

    start_date = datetime(2020, 1, 1)
    dates = pd.date_range(start=start_date, periods=n_days, freq='D')

    returns = rng.normal(0.0005, 0.02, n_days)
    close = 100 * (1 + returns).cumprod()

    high = close * (1 + np.abs(rng.normal(0, 0.01, n_days)))
    low = close * (1 - np.abs(rng.normal(0, 0.01, n_days)))
    open_price = close * (1 + rng.normal(0, 0.005, n_days))

    high = np.maximum(high, close)
    low = np.minimum(low, close)

    volume = rng.integers(1000000, 10000000, n_days)
    
    df = pd.DataFrame({
        'datetime': dates,
        'open_price': open_price,
        'high_price': high,
        'low_price': low,
        'close_price': close,
        'volume': volume
    })
    
    df.set_index('datetime', inplace=True)
    return df


def example_basic_backtest():
    """Example 1: Basic backtest with SMA crossover"""
    print("\n" + "="*50)
    print("Example 1: Basic Backtest with SMA Crossover")
    print("="*50)
    
    # Generate sample data
    data = generate_sample_data(n_days=500)
    
    # Create BacktestData object
    bt_data = BacktestData()
    bt_data.load_from_dataframe(data, symbol="SAMPLE")
    
    # Create and run backtest
    result = run_backtest(
        data=bt_data,
        strategy='sma',
        strategy_params={'fast_period': 10, 'slow_period': 20},
        initial_capital=100000,
        commission_rate=0.001,
        mode='vectorized',
        verbose=True
    )
    
    # Print results
    if result and result.performance_metrics:
        pm = result.performance_metrics
        print(f"\nResults:")
        print(f"  Total Return: {pm.total_return:.2%}")
        print(f"  Sharpe Ratio: {pm.sharpe_ratio:.2f}")
        print(f"  Max Drawdown: {pm.max_drawdown:.2%}")
        print(f"  Win Rate: {pm.win_rate:.2%}")
        
    return result


def example_custom_strategy():
    """Example 2: Custom strategy implementation"""
    print("\n" + "="*50)
    print("Example 2: Custom Strategy")
    print("="*50)
    
    # Generate sample data
    data = generate_sample_data(n_days=500)
    
    # Create custom strategy class
    class CustomMomentum(Strategy):
        """Custom momentum strategy"""
        
        def _init_indicators(self):
            self.lookback = self.parameters.get('lookback', 10)
            self.threshold = self.parameters.get('threshold', 0.02)
            
        def generate_signals(self, data=None):
            if data is not None:
                self.data = data
                
            if self.data is None:
                return pd.DataFrame()
                
            # Calculate momentum
            close = self.data['close_price']
            momentum = close.pct_change(self.lookback)
            
            # Generate signals
            signals = pd.Series(0, index=self.data.index, name='signal')
            signals[momentum > self.threshold] = SignalType.BUY.value
            signals[momentum < -self.threshold] = SignalType.SELL.value
            
            return signals
    
    # Create BacktestData
    bt_data = BacktestData()
    bt_data.load_from_dataframe(data, symbol="SAMPLE")
    
    # Create strategy
    strategy = CustomMomentum(name="CustomMomentum", 
                            parameters={'lookback': 20, 'threshold': 0.03})
    
    # Run backtest
    result = run_backtest(
        data=bt_data,
        strategy=strategy,
        initial_capital=100000,
        commission_rate=0.001,
        verbose=True
    )
    
    return result


def example_parameter_optimization():
    """Example 3: Parameter optimization with grid search"""
    print("\n" + "="*50)
    print("Example 3: Parameter Optimization")
    print("="*50)
    
    # Generate sample data
    data = generate_sample_data(n_days=1000)
    
    # Create BacktestData
    bt_data = BacktestData()
    bt_data.load_from_dataframe(data, symbol="SAMPLE")
    
    # Define parameter grid
    param_grid = {
        'fast_period': [5, 10, 15, 20],
        'slow_period': [20, 30, 40, 50]
    }
    
    # Run grid search
    optimizer = GridSearch(
        data=bt_data,
        strategy_type='sma',
        metric='sharpe_ratio',
        maximize=True,
        initial_capital=100000,
        commission_rate=0.001
    )
    
    result = optimizer.optimize(param_grid, verbose=True)
    
    print(f"\nBest Parameters: {result.best_params}")
    print(f"Best Score (Sharpe): {result.best_score:.4f}")
    
    # Show top results
    top_df = result.get_top_n(5)
    print("\nTop 5 Parameter Combinations:")
    print(top_df[['params', 'score', 'return', 'max_drawdown']])
    
    return result


def example_multi_asset():
    """Example 4: Multi-asset backtest"""
    print("\n" + "="*50)
    print("Example 4: Multi-Asset Backtest")
    print("="*50)
    
    # Generate sample data for multiple assets
    assets = {}
    for i, name in enumerate(['ASSET_A', 'ASSET_B', 'ASSET_C']):
        data = generate_sample_data(n_days=500, seed=42 + i)
        assets[name] = data
        
    # Create BacktestData with multiple assets
    bt_data = BacktestData()
    bt_data.load_from_dict(assets)
    
    print(f"Loaded {len(bt_data.symbols)} assets: {bt_data.symbols}")
    print(f"Data points: {len(bt_data)}")
    
    # Run backtest
    result = run_backtest(
        data=bt_data,
        strategy='sma',
        strategy_params={'fast_period': 10, 'slow_period': 30},
        initial_capital=100000,
        commission_rate=0.001,
        position_sizing='equal',
        verbose=True
    )
    
    return result


def example_visualization():
    """Example 5: Visualization"""
    print("\n" + "="*50)
    print("Example 5: Visualization")
    print("="*50)
    
    # Generate sample data
    data = generate_sample_data(n_days=500)
    
    # Create BacktestData
    bt_data = BacktestData()
    bt_data.load_from_dataframe(data, symbol="SAMPLE")
    
    # Run backtest
    result = run_backtest(
        data=bt_data,
        strategy='sma',
        strategy_params={'fast_period': 10, 'slow_period': 20},
        initial_capital=100000,
        commission_rate=0.001,
        verbose=False
    )
    
    # Create visualizer
    visualizer = BacktestVisualizer(result)
    
    # Create plots
    try:
        import matplotlib
        matplotlib.use('Agg')  # Use non-interactive backend
        
        # Equity curve
        fig1 = visualizer.plot_equity_curve()
        
        # Returns
        fig2 = visualizer.plot_returns()
        
        # Drawdown
        fig3 = visualizer.plot_drawdown()
        
        # Metrics summary
        fig4 = visualizer.plot_metrics_summary()
        
        print("Visualization plots created successfully!")
        
    except ImportError:
        print("matplotlib not available for visualization")
        
    return result


def example_walk_forward():
    """Example 6: Walk-forward analysis"""
    print("\n" + "="*50)
    print("Example 6: Walk-Forward Analysis")
    print("="*50)
    
    # Generate longer sample data
    data = generate_sample_data(n_days=1500)
    
    # Create BacktestData
    bt_data = BacktestData()
    bt_data.load_from_dataframe(data, symbol="SAMPLE")
    
    # Define parameter grid
    param_grid = {
        'fast_period': [5, 10, 15],
        'slow_period': [20, 30, 40]
    }
    
    # Run walk-forward analysis
    optimizer = WalkForwardAnalysis(
        data=bt_data,
        strategy_type='sma',
        metric='sharpe_ratio',
        maximize=True,
        train_size=500,
        test_size=100,
        step_size=50,
        initial_capital=100000,
        commission_rate=0.001
    )
    
    results = optimizer.optimize(param_grid, verbose=True)
    
    print(f"\nWalk-Forward Results:")
    print(f"  Average Train Score: {results['avg_train_score']:.4f}")
    print(f"  Average Test Score: {results['avg_test_score']:.4f}")
    print(f"  Average Test Return: {results['avg_test_return']:.2%}")
    
    return results


def example_event_driven():
    """Example 7: Event-driven backtest"""
    print("\n" + "="*50)
    print("Example 7: Event-Driven Backtest")
    print("="*50)
    
    # Generate sample data
    data = generate_sample_data(n_days=500)
    
    # Create BacktestData
    bt_data = BacktestData()
    bt_data.load_from_dataframe(data, symbol="SAMPLE")
    
    # Create engine
    engine = BacktestEngine(
        data=bt_data,
        strategy='sma',
        strategy_params={'fast_period': 10, 'slow_period': 20},
        initial_capital=100000,
        commission_rate=0.001,
        slippage=0.0005,
        allow_shorting=True
    )
    
    # Run backtest
    result = engine.run(verbose=True)
    
    return result


# Run all examples
if __name__ == "__main__":
    print("="*60)
    print("Backtesting Module - Example Usage")
    print("="*60)
    
    # Run examples
    result1 = example_basic_backtest()
    result2 = example_custom_strategy()
    result3 = example_parameter_optimization()
    result4 = example_multi_asset()
    result5 = example_visualization()
    result6 = example_walk_forward()
    result7 = example_event_driven()
    
    print("\n" + "="*60)
    print("All Examples Completed!")
    print("="*60)

# -*- coding: utf-8 -*-
"""
Parameter Optimization module

Provides tools for strategy parameter optimization including:
- Grid search
- Walk-forward analysis
- Parameter sensitivity analysis
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any, Callable, Union, Tuple
from dataclasses import dataclass, field
from datetime import datetime
from itertools import product
import warnings
import copy

from .engine import BacktestEngine, BacktestResult, run_backtest
from .data import BacktestData
from .strategy import Strategy, create_strategy


@dataclass
class OptimizationResult:
    """
    Container for optimization results
    """
    best_params: Dict[str, Any] = field(default_factory=dict)
    best_score: float = 0.0
    all_results: List[Dict[str, Any]] = field(default_factory=list)
    optimization_time: float = 0.0
    
    def get_top_n(self, n: int = 10) -> pd.DataFrame:
        """Get top N parameter combinations"""
        if not self.all_results:
            return pd.DataFrame()
            
        df = pd.DataFrame(self.all_results)
        df = df.sort_values('score', ascending=False)
        return df.head(n)
    
    def to_dataframe(self) -> pd.DataFrame:
        """Convert all results to DataFrame"""
        if not self.all_results:
            return pd.DataFrame()
        return pd.DataFrame(self.all_results)


class ParameterOptimizer:
    """
    Base class for parameter optimization
    """
    
    def __init__(self,
                 data: BacktestData,
                 strategy_type: str,
                 metric: str = "sharpe_ratio",
                 maximize: bool = True):
        """
        Initialize optimizer
        
        Args:
            data: BacktestData object
            strategy_type: Strategy type string
            metric: Metric to optimize
            maximize: Whether to maximize (True) or minimize (False)
        """
        self.data = data
        self.strategy_type = strategy_type
        self.metric = metric
        self.maximize = maximize
        
    def optimize(self, param_grid: Dict[str, List], **kwargs) -> OptimizationResult:
        """
        Run optimization
        
        Args:
            param_grid: Dictionary of parameter names to lists of values
            
        Returns:
            OptimizationResult
        """
        raise NotImplementedError


class GridSearch(ParameterOptimizer):
    """
    Grid Search Parameter Optimization
    
    Exhaustively tests all parameter combinations
    """
    
    def __init__(self,
                 data: BacktestData,
                 strategy_type: str,
                 metric: str = "sharpe_ratio",
                 maximize: bool = True,
                 initial_capital: float = 100000.0,
                 commission_rate: float = 0.0,
                 n_jobs: int = 1):
        """
        Initialize grid search optimizer
        
        Args:
            data: BacktestData object
            strategy_type: Strategy type string
            metric: Metric to optimize
            maximize: Whether to maximize metric
            initial_capital: Starting capital
            commission_rate: Commission rate
            n_jobs: Number of parallel jobs (not implemented)
        """
        super().__init__(data, strategy_type, metric, maximize)
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        self.n_jobs = n_jobs
        
    def optimize(self, 
                param_grid: Dict[str, List],
                verbose: bool = True,
                **kwargs) -> OptimizationResult:
        """
        Run grid search optimization
        
        Args:
            param_grid: Dictionary of parameter names to lists of values
            verbose: Print progress
            **kwargs: Additional arguments for backtest
            
        Returns:
            OptimizationResult
        """
        start_time = datetime.now()
        
        # Generate parameter combinations
        param_names = list(param_grid.keys())
        param_values = list(param_grid.values())
        combinations = list(product(*param_values))
        
        if verbose:
            print(f"Grid Search: Testing {len(combinations)} parameter combinations")
            
        results = []
        
        for i, combo in enumerate(combinations):
            params = dict(zip(param_names, combo))
            
            try:
                # Run backtest
                result = run_backtest(
                    data=self.data,
                    strategy=self.strategy_type,
                    strategy_params=params,
                    initial_capital=self.initial_capital,
                    commission_rate=self.commission_rate,
                    verbose=False,
                    **kwargs
                )
                
                # Extract metric
                score = self._extract_metric(result)
                
                if score is None:
                    score = -999999 if self.maximize else 999999
                    
                results.append({
                    'params': params,
                    'score': score,
                    'return': result.performance_metrics.total_return if result.performance_metrics else 0,
                    'sharpe': result.performance_metrics.sharpe_ratio if result.performance_metrics else 0,
                    'max_drawdown': result.performance_metrics.max_drawdown if result.performance_metrics else 0,
                    'total_trades': result.performance_metrics.total_trades if result.performance_metrics else 0,
                })
                
                if verbose:
                    print(f"  [{i+1}/{len(combinations)}] {params} -> {self.metric}: {score:.4f}")
                    
            except Exception as e:
                if verbose:
                    print(f"  [{i+1}/{len(combinations)}] {params} -> Error: {e}")
                results.append({
                    'params': params,
                    'score': -999999 if self.maximize else 999999,
                    'error': str(e)
                })
                
        # Find best
        valid_results = [r for r in results if 'error' not in r]
        
        if valid_results:
            if self.maximize:
                best_idx = np.argmax([r['score'] for r in valid_results])
            else:
                best_idx = np.argmin([r['score'] for r in valid_results])
                
            best_result = valid_results[best_idx]
            best_params = best_result['params']
            best_score = best_result['score']
        else:
            best_params = {}
            best_score = 0
            
        end_time = datetime.now()
        
        return OptimizationResult(
            best_params=best_params,
            best_score=best_score,
            all_results=results,
            optimization_time=(end_time - start_time).total_seconds()
        )
        
    def _extract_metric(self, result: BacktestResult) -> Optional[float]:
        """Extract optimization metric from result"""
        if not result.performance_metrics:
            return None
            
        metrics = result.performance_metrics.to_dict()
        return metrics.get(self.metric)


class WalkForwardAnalysis(ParameterOptimizer):
    """
    Walk-Forward Analysis
    
    Performs rolling window optimization to test strategy robustness
    """
    
    def __init__(self,
                 data: BacktestData,
                 strategy_type: str,
                 train_size: int = 252,  # Trading days
                 test_size: int = 63,    # ~3 months
                 step_size: int = 21,    # ~1 month
                 metric: str = "sharpe_ratio",
                 maximize: bool = True,
                 initial_capital: float = 100000.0,
                 commission_rate: float = 0.0):
        """
        Initialize walk-forward optimizer
        
        Args:
            data: BacktestData object
            strategy_type: Strategy type string
            train_size: Training window size (days)
            test_size: Testing window size (days)
            step_size: Step size between windows (days)
            metric: Metric to optimize
            maximize: Whether to maximize metric
            initial_capital: Starting capital
            commission_rate: Commission rate
        """
        super().__init__(data, strategy_type, metric, maximize)
        self.train_size = train_size
        self.test_size = test_size
        self.step_size = step_size
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        
    def optimize(self,
                param_grid: Dict[str, List],
                verbose: bool = True) -> Dict[str, Any]:
        """
        Run walk-forward analysis
        
        Args:
            param_grid: Parameter grid for optimization
            verbose: Print progress
            
        Returns:
            Dictionary with walk-forward results
        """
        # Get common dates from data
        all_dates = set()
        for df in self.data.data.values():
            all_dates.update(df.index)
            
        dates = sorted(all_dates)
        
        if len(dates) < self.train_size + self.test_size:
            raise ValueError("Insufficient data for walk-forward analysis")
            
        # Create windows
        windows = []
        start = 0
        
        while start + self.train_size + self.test_size <= len(dates):
            train_end = start + self.train_size
            test_end = train_end + self.test_size
            
            train_dates = dates[start:train_end]
            test_dates = dates[train_end:test_end]
            
            windows.append({
                'train_start': train_dates[0],
                'train_end': train_dates[-1],
                'test_start': test_dates[0],
                'test_end': test_dates[-1],
                'train_idx': (start, train_end),
                'test_idx': (train_end, test_end)
            })
            
            start += self.step_size
            
        if verbose:
            print(f"Walk-Forward: {len(windows)} windows")
            
        # Run optimization for each window
        window_results = []
        
        for i, window in enumerate(windows):
            if verbose:
                print(f"\nWindow {i+1}/{len(windows)}")
                print(f"  Train: {window['train_start'].date()} - {window['train_end'].date()}")
                print(f"  Test:  {window['test_start'].date()} - {window['test_end'].date()}")
                
            # Split data
            train_data = self._split_data(window['train_idx'])
            test_data = self._split_data(window['test_idx'])
            
            # Optimize on training data
            optimizer = GridSearch(
                data=train_data,
                strategy_type=self.strategy_type,
                metric=self.metric,
                maximize=self.maximize,
                initial_capital=self.initial_capital,
                commission_rate=self.commission_rate
            )
            
            opt_result = optimizer.optimize(param_grid, verbose=False)
            
            if verbose:
                print(f"  Best params: {opt_result.best_params}")
                print(f"  Train score: {opt_result.best_score:.4f}")
                
            # Test on out-of-sample data
            test_result = run_backtest(
                data=test_data,
                strategy=self.strategy_type,
                strategy_params=opt_result.best_params,
                initial_capital=self.initial_capital,
                commission_rate=self.commission_rate,
                verbose=False
            )
            
            test_score = self._extract_metric(test_result)
            
            if verbose:
                print(f"  Test score: {test_score:.4f}")
                
            window_results.append({
                'window': i + 1,
                'train_start': window['train_start'],
                'train_end': window['train_end'],
                'test_start': window['test_start'],
                'test_end': window['test_end'],
                'best_params': opt_result.best_params,
                'train_score': opt_result.best_score,
                'test_score': test_score,
                'test_return': test_result.performance_metrics.total_return if test_result.performance_metrics else 0,
                'test_sharpe': test_result.performance_metrics.sharpe_ratio if test_result.performance_metrics else 0,
            })
            
        return {
            'windows': window_results,
            'avg_train_score': np.mean([r['train_score'] for r in window_results]),
            'avg_test_score': np.mean([r['test_score'] for r in window_results]),
            'avg_test_return': np.mean([r['test_return'] for r in window_results]),
        }
        
    def _split_data(self, idx: Tuple[int, int]) -> BacktestData:
        """Split data by index range"""
        new_data = BacktestData()
        
        for symbol, df in self.data.data.items():
            new_data._data[symbol] = df.iloc[idx[0]:idx[1]].copy()
            new_data.symbols.append(symbol)
            
        return new_data
        
    def _extract_metric(self, result: BacktestResult) -> Optional[float]:
        """Extract optimization metric from result"""
        if not result.performance_metrics:
            return None
            
        metrics = result.performance_metrics.to_dict()
        return metrics.get(self.metric)


class RandomSearch(ParameterOptimizer):
    """
    Random Search Parameter Optimization
    
    Randomly samples parameter combinations for faster optimization
    """
    
    def __init__(self,
                 data: BacktestData,
                 strategy_type: str,
                 metric: str = "sharpe_ratio",
                 maximize: bool = True,
                 n_iterations: int = 100,
                 initial_capital: float = 100000.0,
                 commission_rate: float = 0.0,
                 random_state: int = None):
        """
        Initialize random search optimizer
        
        Args:
            data: BacktestData object
            strategy_type: Strategy type string
            metric: Metric to optimize
            maximize: Whether to maximize metric
            n_iterations: Number of random combinations to test
            initial_capital: Starting capital
            commission_rate: Commission rate
            random_state: Random seed
        """
        super().__init__(data, strategy_type, metric, maximize)
        self.n_iterations = n_iterations
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        self.random_state = random_state

        if random_state:
            import random
            random.seed(random_state)
            
    def optimize(self,
                param_distributions: Dict[str, Any],
                verbose: bool = True) -> OptimizationResult:
        """
        Run random search optimization
        
        Args:
            param_distributions: Dictionary of parameter distributions
                               - List: choose from list
                               - Tuple (min, max): uniform distribution
                               - Tuple (min, max, n): linear spaced values
            verbose: Print progress
            
        Returns:
            OptimizationResult
        """
        import random
        
        start_time = datetime.now()
        
        results = []
        
        for i in range(self.n_iterations):
            # Sample parameters
            params = {}
            for name, dist in param_distributions.items():
                if isinstance(dist, list):
                    params[name] = random.choice(dist)
                elif isinstance(dist, tuple):
                    if len(dist) == 2:
                        # Uniform distribution
                        params[name] = random.uniform(dist[0], dist[1])
                    elif len(dist) == 3:
                        # Linear spaced
                        params[name] = random.choice(np.linspace(dist[0], dist[1], dist[2]))
                    else:
                        params[name] = dist[0]
                else:
                    params[name] = dist
                    
            try:
                # Run backtest
                result = run_backtest(
                    data=self.data,
                    strategy=self.strategy_type,
                    strategy_params=params,
                    initial_capital=self.initial_capital,
                    commission_rate=self.commission_rate,
                    verbose=False
                )
                
                # Extract metric
                score = self._extract_metric(result)
                
                if score is None:
                    score = -999999 if self.maximize else 999999
                    
                results.append({
                    'params': params,
                    'score': score,
                    'return': result.performance_metrics.total_return if result.performance_metrics else 0,
                })
                
                if verbose:
                    print(f"  [{i+1}/{self.n_iterations}] {params} -> {self.metric}: {score:.4f}")
                    
            except Exception as e:
                if verbose:
                    print(f"  [{i+1}/{self.n_iterations}] {params} -> Error: {e}")
                    
        # Find best
        if results:
            if self.maximize:
                best_idx = np.argmax([r['score'] for r in results])
            else:
                best_idx = np.argmin([r['score'] for r in results])
                
            best_params = results[best_idx]['params']
            best_score = results[best_idx]['score']
        else:
            best_params = {}
            best_score = 0
            
        end_time = datetime.now()
        
        return OptimizationResult(
            best_params=best_params,
            best_score=best_score,
            all_results=results,
            optimization_time=(end_time - start_time).total_seconds()
        )
        
    def _extract_metric(self, result: BacktestResult) -> Optional[float]:
        """Extract optimization metric from result"""
        if not result.performance_metrics:
            return None
            
        metrics = result.performance_metrics.to_dict()
        return metrics.get(self.metric)


def optimize_parameters(data: BacktestData,
                       strategy_type: str,
                       param_grid: Dict[str, List],
                       method: str = "grid",
                       metric: str = "sharpe_ratio",
                       maximize: bool = True,
                       n_iterations: int = 100,
                       **kwargs) -> Union[OptimizationResult, Dict]:
    """
    Convenience function to run parameter optimization
    
    Args:
        data: BacktestData object
        strategy_type: Strategy type string
        param_grid: Parameter grid
        method: Optimization method ('grid', 'random', 'walkforward')
        metric: Metric to optimize
        maximize: Whether to maximize
        n_iterations: Number of iterations for random search
        **kwargs: Additional arguments
        
    Returns:
        OptimizationResult or walk-forward results
    """
    if method == "grid":
        optimizer = GridSearch(
            data=data,
            strategy_type=strategy_type,
            metric=metric,
            maximize=maximize,
            **kwargs
        )
        return optimizer.optimize(param_grid)
        
    elif method == "random":
        optimizer = RandomSearch(
            data=data,
            strategy_type=strategy_type,
            metric=metric,
            maximize=maximize,
            n_iterations=n_iterations,
            **kwargs
        )
        return optimizer.optimize(param_grid)
        
    elif method == "walkforward":
        optimizer = WalkForwardAnalysis(
            data=data,
            strategy_type=strategy_type,
            metric=metric,
            maximize=maximize,
            **kwargs
        )
        return optimizer.optimize(param_grid)
        
    else:
        raise ValueError(f"Unknown optimization method: {method}")

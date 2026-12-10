# -*- coding: utf-8 -*-
"""
Parameter Optimization module

Provides tools for strategy parameter optimization including:
- Grid search
- Walk-forward analysis
- Parameter sensitivity analysis
"""

import logging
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
from .validation import (
    PurgedWalkForwardCV,
    VectorizedSweepEngine,
    analyze_parameter_sensitivity,
    bootstrap_performance_ci,
    deflated_sharpe_ratio,
    probability_of_backtest_overfitting,
)

logger = logging.getLogger(__name__)


@dataclass
class OptimizationResult:
    """
    Container for optimization results
    """
    best_params: Dict[str, Any] = field(default_factory=dict)
    best_score: float = 0.0
    all_results: List[Dict[str, Any]] = field(default_factory=list)
    optimization_time: float = 0.0
    dsr: Optional[Dict[str, Any]] = None
    pbo: Optional[Dict[str, Any]] = None
    overfit_warning: bool = False
    returns_matrix: Optional[pd.DataFrame] = None
    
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


def _default_strategy_factory(
    strategy_type: str, params: Dict[str, Any], bt_data: BacktestData, symbol: Optional[str]
) -> Strategy:
    try:
        from src.strategies.backtest_adapters import create_strategy_with_adapters

        return create_strategy_with_adapters(strategy_type, params, bt_data=bt_data, symbol=symbol)
    except Exception:
        return create_strategy(strategy_type, params)


def _compute_param_stability(windows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not windows:
        return {"n_changes": 0, "stability_ratio": 1.0, "unique_param_sets": 0, "most_common_params": {}}
    param_keys = [tuple(sorted(w.get("best_params", {}).items())) for w in windows]
    n_changes = sum(1 for i in range(1, len(param_keys)) if param_keys[i] != param_keys[i - 1])
    stability_ratio = 1.0 - (n_changes / float(max(1, len(param_keys) - 1))) if len(param_keys) > 1 else 1.0
    counts: Dict[Tuple[Tuple[str, Any], ...], int] = {}
    for pk in param_keys:
        counts[pk] = counts.get(pk, 0) + 1
    top_key = max(counts, key=lambda k: counts[k])
    return {
        "n_changes": int(n_changes),
        "stability_ratio": float(stability_ratio),
        "unique_param_sets": int(len(counts)),
        "most_common_params": dict(top_key),
    }


def _stitch_returns_and_equity(
    chunks: List[pd.Series], initial_capital: float
) -> Tuple[pd.Series, pd.Series]:
    if not chunks:
        return pd.Series(dtype=float), pd.Series(dtype=float)
    stitched = pd.concat(chunks).sort_index()
    stitched = stitched[~stitched.index.duplicated(keep="last")].astype(float)
    equity = float(initial_capital) * (1.0 + stitched).cumprod()
    return stitched, equity


class PurgedWalkForwardAnalysis(ParameterOptimizer):
    """Purged & embargoed walk-forward optimization supporting expanding and rolling windows."""

    def __init__(
        self,
        data: BacktestData,
        strategy_type: str,
        n_splits: int = 5,
        purge_gap: int = 5,
        embargo_pct: float = 0.01,
        metric: str = "sharpe_ratio",
        maximize: bool = True,
        initial_capital: float = 100000.0,
        commission_rate: float = 0.0,
        *,
        wf_mode: str = "expanding",
        train_window: Optional[int] = None,
        mode: str = "vectorized",
        slippage: float = 0.0,
        roll_spec: Optional[Any] = None,
        symbol: Optional[str] = None,
        strategy_factory: Optional[Callable] = None,
        base_params: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(data, strategy_type, metric, maximize)
        self.n_splits = int(n_splits)
        self.purge_gap = int(purge_gap)
        self.embargo_pct = float(embargo_pct)
        self.initial_capital = float(initial_capital)
        self.commission_rate = float(commission_rate)
        self.wf_mode = "rolling" if str(wf_mode).lower() == "rolling" else "expanding"
        self.train_window = train_window
        self.mode = mode
        self.slippage = float(slippage)
        self.roll_spec = roll_spec
        self.symbol = symbol or (next(iter(data.data.keys()), None) if getattr(data, "data", None) else None)
        self._strategy_factory = strategy_factory or _default_strategy_factory
        self.base_params = dict(base_params or {})

    def _slice_data(self, indices: np.ndarray) -> BacktestData:
        new_data = BacktestData(data_access=self.data._dao)
        new_data._unified_dao = getattr(self.data, "_unified_dao", new_data._unified_dao)
        for symbol, df in self.data.data.items():
            valid_idx = indices[indices < len(df)]
            new_data._data[symbol] = df.iloc[valid_idx].copy()
            new_data.symbols.append(symbol)
        return new_data

    def _extract_metric(self, result: BacktestResult) -> float:
        if not result or not result.performance_metrics:
            return 0.0
        val = result.performance_metrics.to_dict().get(self.metric)
        return float(val) if val is not None and np.isfinite(val) else 0.0

    def _build_strategy(self, params: Dict[str, Any], bt_data: BacktestData) -> Strategy:
        merged = {**self.base_params, **dict(params or {})}
        try:
            return self._strategy_factory(self.strategy_type, merged, bt_data=bt_data, symbol=self.symbol)
        except TypeError:
            return self._strategy_factory(self.strategy_type, merged)

    def _evaluate_candidate(self, bt_data: BacktestData, params: Dict[str, Any]) -> BacktestResult:
        strat_inst = self._build_strategy(params, bt_data)
        return run_backtest(
            data=bt_data,
            strategy=strat_inst,
            initial_capital=self.initial_capital,
            commission_rate=self.commission_rate,
            slippage=self.slippage,
            mode=self.mode,
            roll_spec=self.roll_spec,
            verbose=False,
        )

    def _optimize_train_fold(
        self, train_data: BacktestData, param_grid: Dict[str, List]
    ) -> Tuple[Dict[str, Any], float, float, Optional[pd.Series]]:
        names = list(param_grid.keys())
        combos = [dict(zip(names, c)) for c in product(*param_grid.values())] if names else [{}]
        best_params: Dict[str, Any] = dict(combos[0]) if combos else {}
        best_score = -1e18 if self.maximize else 1e18
        best_sharpe, best_ret = 0.0, None

        for cand in combos:
            try:
                res = self._evaluate_candidate(train_data, cand)
                score = self._extract_metric(res)
                pm = res.performance_metrics if res else None
                sh = float(pm.sharpe_ratio) if pm and np.isfinite(pm.sharpe_ratio) else 0.0
                if (score > best_score) if self.maximize else (score < best_score):
                    best_params, best_score, best_sharpe = cand, float(score), sh
                    best_ret = res.returns if res is not None else None
            except Exception as exc:
                logger.debug("Walk-forward candidate %s failed: %s", cand, exc)
        return best_params, (0.0 if abs(best_score) > 1e17 else best_score), best_sharpe, best_ret

    def _run_fold(
        self,
        fold_num: int,
        all_dates: List[Any],
        train_idx: np.ndarray,
        test_idx: np.ndarray,
        param_grid: Dict[str, List],
    ) -> Tuple[Dict[str, Any], Optional[pd.Series], Optional[pd.Series]]:
        train_data = self._slice_data(train_idx)
        test_data = self._slice_data(test_idx)
        best_p, train_score, train_sh, train_ret = self._optimize_train_fold(train_data, param_grid)
        test_res = self._evaluate_candidate(test_data, best_p)
        pm = test_res.performance_metrics if test_res else None
        rec = {
            "window": fold_num,
            "train_start": all_dates[int(train_idx[0])],
            "train_end": all_dates[int(train_idx[-1])],
            "test_start": all_dates[int(test_idx[0])],
            "test_end": all_dates[int(test_idx[-1])],
            "train_bars": int(len(train_idx)),
            "test_bars": int(len(test_idx)),
            "best_params": best_p,
            "train_score": float(train_score),
            "train_sharpe": float(train_sh),
            "test_score": self._extract_metric(test_res),
            "test_sharpe": float(pm.sharpe_ratio) if pm else 0.0,
            "test_return": float(pm.total_return) if pm else 0.0,
            "test_max_dd": float(pm.max_drawdown) if pm else 0.0,
        }
        return rec, train_ret, (test_res.returns if test_res is not None else None)

    def _assemble_summary(
        self,
        windows: List[Dict[str, Any]],
        is_chunks: List[pd.Series],
        oos_chunks: List[pd.Series],
        n_combos: int,
    ) -> Dict[str, Any]:
        is_ret, is_eq = _stitch_returns_and_equity(is_chunks, self.initial_capital)
        oos_ret, oos_eq = _stitch_returns_and_equity(oos_chunks, self.initial_capital)
        avg_tr_sh = float(np.mean([r["train_sharpe"] for r in windows])) if windows else 0.0
        avg_te_sh = float(np.mean([r["test_sharpe"] for r in windows])) if windows else 0.0
        degrad_ratio = (avg_te_sh / avg_tr_sh) if abs(avg_tr_sh) > 1e-12 else (1.0 if abs(avg_te_sh) <= 1e-12 else 0.0)
        dsr_res = deflated_sharpe_ratio(oos_ret, n_trials=n_combos, annualization=252)
        return {
            "data_status": "VALID", "warning": None, "windows": windows,
            "avg_train_score": float(np.mean([r["train_score"] for r in windows])) if windows else 0.0,
            "avg_train_sharpe": avg_tr_sh,
            "avg_test_score": float(np.mean([r["test_score"] for r in windows])) if windows else 0.0,
            "avg_test_sharpe": avg_te_sh,
            "avg_test_return": float(np.mean([r["test_return"] for r in windows])) if windows else 0.0,
            "is_oos_sharpe_ratio": float(degrad_ratio),
            "sharpe_degradation": float(avg_tr_sh - avg_te_sh),
            "parameter_stability": _compute_param_stability(windows),
            "oos_returns": oos_ret, "oos_equity_curve": oos_eq,
            "is_returns": is_ret, "is_equity_curve": is_eq,
            "dsr": dsr_res, "overfit_warning": bool(dsr_res.get("overfit_warning", False)),
            "wf_mode": self.wf_mode, "purge_gap": self.purge_gap,
            "embargo_pct": self.embargo_pct, "n_splits": self.n_splits, "n_trials": n_combos,
        }

    def optimize(self, param_grid: Dict[str, List], verbose: bool = False) -> Dict[str, Any]:
        all_dates = sorted({d for df in self.data.data.values() for d in df.index})
        cv_mode = "rolling" if self.wf_mode == "rolling" else "walk_forward"
        cv = PurgedWalkForwardCV(
            n_splits=self.n_splits, purge_gap=self.purge_gap,
            embargo_pct=self.embargo_pct, mode=cv_mode, train_window=self.train_window,
        )
        splits = cv.split(len(all_dates))
        n_combos = max(1, int(np.prod([max(1, len(v)) for v in param_grid.values()]))) if param_grid else 1
        windows, is_chunks, oos_chunks = [], [], []
        for i, (train_idx, test_idx) in enumerate(splits):
            rec, is_r, oos_r = self._run_fold(i + 1, all_dates, train_idx, test_idx, param_grid)
            windows.append(rec)
            if is_r is not None and len(is_r) > 0:
                is_chunks.append(is_r)
            if oos_r is not None and len(oos_r) > 0:
                oos_chunks.append(oos_r)
        return self._assemble_summary(windows, is_chunks, oos_chunks, n_combos)


def run_walk_forward_backtest(
    data: BacktestData,
    strategy_type: str,
    param_grid: Dict[str, List],
    *,
    wf_mode: str = "expanding",
    n_splits: int = 4,
    purge_gap: int = 5,
    embargo_pct: float = 0.01,
    train_window: Optional[int] = None,
    metric: str = "sharpe_ratio",
    maximize: bool = True,
    initial_capital: float = 100000.0,
    commission_rate: float = 0.0,
    slippage: float = 0.0,
    mode: str = "vectorized",
    roll_spec: Optional[Any] = None,
    symbol: Optional[str] = None,
    base_params: Optional[Dict[str, Any]] = None,
    strategy_factory: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Unified purged/embargoed walk-forward backtest entrypoint with safe empty-data guards."""
    empty_res = {
        "data_status": "UNAVAILABLE",
        "windows": [],
        "oos_returns": pd.Series(dtype=float),
        "oos_equity_curve": pd.Series(dtype=float),
    }
    if data is None or not getattr(data, "data", None):
        return {**empty_res, "warning": "No market data available for walk-forward backtest."}
    all_dates = sorted({d for df in data.data.values() for d in df.index})
    if len(all_dates) < max(20, int(n_splits) + int(purge_gap) + 2):
        return {**empty_res, "warning": f"Insufficient observations ({len(all_dates)}) for {n_splits}-fold walk-forward."}
    try:
        analyzer = PurgedWalkForwardAnalysis(
            data=data, strategy_type=strategy_type, n_splits=n_splits, purge_gap=purge_gap,
            embargo_pct=embargo_pct, metric=metric, maximize=maximize, initial_capital=initial_capital,
            commission_rate=commission_rate, wf_mode=wf_mode, train_window=train_window,
            mode=mode, slippage=slippage, roll_spec=roll_spec, symbol=symbol,
            strategy_factory=strategy_factory, base_params=base_params,
        )
        return analyzer.optimize(param_grid, verbose=False)
    except Exception as exc:
        logger.warning("Walk-forward backtest unavailable: %s", exc)
        return {**empty_res, "warning": str(exc)}


class VectorizedGridSearch(ParameterOptimizer):
    """Fast vectorized grid search attaching DSR, CSCV PBO, and overfit warnings."""

    def __init__(
        self,
        data: BacktestData,
        strategy_type: str = "sma_crossover",
        metric: str = "sharpe_ratio",
        maximize: bool = True,
        cost_bps: float = 2.0,
        n_subsamples: int = 16,
        symbol: Optional[str] = None,
        initial_capital: float = 100000.0,
        commission_rate: float = 0.0,
    ):
        super().__init__(data, strategy_type, metric, maximize)
        self.cost_bps = float(cost_bps)
        self.n_subsamples = int(n_subsamples)
        self.symbol = symbol
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate

    def _get_close_series(self) -> pd.Series:
        if not self.data or not self.data.data:
            raise ValueError("BacktestData contains no symbols.")
        sym = self.symbol if (self.symbol and self.symbol in self.data.data) else next(iter(self.data.data))
        df = self.data.data[sym]
        col = "close_price" if "close_price" in df.columns else df.columns[0]
        return pd.to_numeric(df[col], errors="coerce").dropna()

    def _format_sweep_result(
        self,
        sweep: Dict[str, Any],
        key_map: Dict[str, str],
        elapsed: float,
    ) -> OptimizationResult:
        summary_df = sweep["summary_df"]
        score_col = self.metric if self.metric in summary_df.columns else "sharpe_ratio"
        ordered = summary_df.sort_values(score_col, ascending=not self.maximize).reset_index(drop=True)

        all_results: List[Dict[str, Any]] = []
        for _, row in ordered.iterrows():
            params = {out_k: row[src_k] for src_k, out_k in key_map.items() if src_k in row}
            all_results.append(
                {
                    "params": params,
                    "score": float(row[score_col]),
                    "return": float(row["total_return"]),
                    "sharpe": float(row["sharpe_ratio"]),
                    "max_drawdown": float(row["max_drawdown"]),
                    "trial": str(row["trial"]),
                }
            )
        best_row = all_results[0] if all_results else {"params": {}, "score": 0.0}
        dsr_res = sweep["dsr"]
        pbo_res = sweep["pbo"]
        warn_flag = bool(dsr_res.get("overfit_warning", False) or pbo_res.get("overfit_warning", False))
        return OptimizationResult(
            best_params=best_row["params"],
            best_score=float(best_row["score"]),
            all_results=all_results,
            optimization_time=elapsed,
            dsr=dsr_res,
            pbo=pbo_res,
            overfit_warning=warn_flag,
            returns_matrix=sweep["returns_matrix"],
        )

    def _fallback_matrix_search(self, param_grid: Dict[str, List], start_time: datetime) -> OptimizationResult:
        param_names = list(param_grid.keys())
        combos = list(product(*param_grid.values()))
        all_results: List[Dict[str, Any]] = []
        ret_cols: Dict[str, pd.Series] = {}

        for i, combo in enumerate(combos):
            params = dict(zip(param_names, combo))
            res = run_backtest(
                data=self.data,
                strategy=self.strategy_type,
                strategy_params=params,
                initial_capital=self.initial_capital,
                commission_rate=self.commission_rate,
                verbose=False,
            )
            pm = res.performance_metrics if res else None
            score = float(pm.to_dict().get(self.metric, 0.0)) if pm else 0.0
            trial_name = f"trial_{i}"
            if res is not None and res.returns is not None:
                ret_cols[trial_name] = res.returns
            all_results.append({"params": params, "score": score, "trial": trial_name})

        ret_matrix = pd.DataFrame(ret_cols).fillna(0.0) if ret_cols else pd.DataFrame()
        best_rec = max(all_results, key=lambda r: r["score"]) if (all_results and self.maximize) else (
            min(all_results, key=lambda r: r["score"]) if all_results else {"params": {}, "score": 0.0, "trial": ""}
        )
        best_ret = ret_matrix[best_rec["trial"]] if best_rec.get("trial") in ret_matrix.columns else pd.Series(dtype=float)
        dsr_res = deflated_sharpe_ratio(best_ret, n_trials=max(1, len(all_results)))
        pbo_res = probability_of_backtest_overfitting(ret_matrix, n_subsamples=self.n_subsamples)
        warn_flag = bool(dsr_res.get("overfit_warning", False) or pbo_res.get("overfit_warning", False))
        return OptimizationResult(
            best_params=best_rec["params"],
            best_score=float(best_rec["score"]),
            all_results=all_results,
            optimization_time=(datetime.now() - start_time).total_seconds(),
            dsr=dsr_res,
            pbo=pbo_res,
            overfit_warning=warn_flag,
            returns_matrix=ret_matrix,
        )

    def optimize(self, param_grid: Dict[str, List], verbose: bool = False, **kwargs) -> OptimizationResult:
        start_time = datetime.now()
        stype = str(self.strategy_type or "").lower()
        if stype in {"sma", "sma_crossover"}:
            fast_key = "fast_period" if "fast_period" in param_grid else "fast_windows"
            slow_key = "slow_period" if "slow_period" in param_grid else "slow_windows"
            prices = self._get_close_series()
            sweep = VectorizedSweepEngine.sweep_ma_crossover(
                prices=prices,
                fast_windows=param_grid[fast_key],
                slow_windows=param_grid[slow_key],
                cost_bps=self.cost_bps,
                n_subsamples=self.n_subsamples,
            )
            elapsed = (datetime.now() - start_time).total_seconds()
            return self._format_sweep_result(sweep, {"fast_window": fast_key, "slow_window": slow_key}, elapsed)

        if stype == "momentum":
            lb_key = "mom_period" if "mom_period" in param_grid else ("lookbacks" if "lookbacks" in param_grid else "lookback")
            th_key = "threshold" if "threshold" in param_grid else "thresholds"
            prices = self._get_close_series()
            sweep = VectorizedSweepEngine.sweep_momentum(
                prices=prices,
                lookbacks=param_grid[lb_key],
                thresholds=param_grid.get(th_key, [0.0]),
                cost_bps=self.cost_bps,
                n_subsamples=self.n_subsamples,
            )
            elapsed = (datetime.now() - start_time).total_seconds()
            key_map = {"lookback": lb_key}
            if th_key in param_grid:
                key_map["threshold"] = th_key
            return self._format_sweep_result(sweep, key_map, elapsed)

        return self._fallback_matrix_search(param_grid, start_time)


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
        method: Optimization method ('grid', 'random', 'walkforward', 'purged_walkforward', 'vectorized')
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

    elif method == "purged_walkforward":
        optimizer = PurgedWalkForwardAnalysis(
            data=data,
            strategy_type=strategy_type,
            metric=metric,
            maximize=maximize,
            **kwargs
        )
        return optimizer.optimize(param_grid)

    elif method == "vectorized":
        optimizer = VectorizedGridSearch(
            data=data,
            strategy_type=strategy_type,
            metric=metric,
            maximize=maximize,
            **kwargs
        )
        return optimizer.optimize(param_grid)
        
    else:
        raise ValueError(f"Unknown optimization method: {method}")

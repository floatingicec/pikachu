# -*- coding: utf-8 -*-
"""
Performance and Risk Metrics module

Calculates comprehensive performance and risk metrics for backtesting
"""

import logging
import pandas as pd
import numpy as np
from typing import Any, Dict, Optional, Union
from dataclasses import dataclass

from src.data.access.storage.intraday_parquet import infer_periods_per_year

from .validation import (
    PurgedWalkForwardCV,
    VectorizedSweepEngine,
    analyze_parameter_sensitivity,
    bootstrap_performance_ci,
    compute_factor_tearsheet,
    deflated_sharpe_ratio,
    export_html_tearsheet,
    probabilistic_sharpe_ratio,
    probability_of_backtest_overfitting,
)

__all__ = [
    "PerformanceMetrics",
    "RiskMetrics",
    "calculate_metrics_from_equity",
    "create_metrics_summary",
    "PurgedWalkForwardCV",
    "VectorizedSweepEngine",
    "analyze_parameter_sensitivity",
    "bootstrap_performance_ci",
    "compute_factor_tearsheet",
    "deflated_sharpe_ratio",
    "export_html_tearsheet",
    "probabilistic_sharpe_ratio",
    "probability_of_backtest_overfitting",
]

logger = logging.getLogger(__name__)


@dataclass
class PerformanceMetrics:
    """
    Performance metrics container
    
    Calculates and stores comprehensive performance metrics
    """
    returns: pd.Series = None
    equity_curve: pd.Series = None
    initial_capital: float = 100000.0
    risk_free_rate: float = 0.0
    trade_returns: pd.Series = None
    n_trials: int = 1
    periods_per_year: Optional[float] = None
    asset_class: str = "fx"
    
    # Calculated fields
    total_return: float = 0.0
    annualized_return: float = 0.0
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    
    # Risk metrics
    sharpe_ratio: float = 0.0
    sharpe_hac_se: float = 0.0
    probabilistic_sharpe: float = 0.0
    deflated_sharpe: float = 0.0
    sortino_ratio: float = 0.0
    max_drawdown: float = 0.0
    max_drawdown_duration: int = 0
    ulcer_index: float = 0.0
    calmar_ratio: float = 0.0
    
    # Trade metrics
    avg_win: float = 0.0
    avg_loss: float = 0.0
    largest_win: float = 0.0
    largest_loss: float = 0.0
    avg_trade_return: float = 0.0
    profit_factor: float = 0.0
    
    # Time metrics
    trading_days: int = 0
    num_periods: int = 0
    effective_periods_per_year: float = 252.0
    avg_holding_period: float = 0.0
    
    # Additional metrics
    volatility: float = 0.0
    skewness: float = 0.0
    kurtosis: float = 0.0
    tail_ratio: float = 0.0
    var_95: float = 0.0
    cvar_95: float = 0.0
    bootstrap_ci: Optional[Dict[str, Any]] = None
    
    def __post_init__(self):
        if self.returns is not None:
            self.calculate_all()
            
    def calculate_all(self) -> Dict[str, Any]:
        """Calculate all metrics from returns and return dict representation."""
        if self.returns is None or len(self.returns) == 0:
            return self.to_dict()

        self._calculate_return_metrics()
        self._calculate_risk_metrics()
        self._calculate_trade_metrics()
        self._calculate_distribution_metrics()
        self._calculate_validation_metrics()
        return self.to_dict()
        
    def _resolve_periods_per_year(self) -> float:
        if self.periods_per_year is not None and float(self.periods_per_year) > 0:
            return float(self.periods_per_year)
        idx = self.returns.index if self.returns is not None else None
        if not isinstance(idx, pd.DatetimeIndex) and self.equity_curve is not None:
            idx = self.equity_curve.index
        return infer_periods_per_year(idx, asset_class=self.asset_class, default=252.0)

    @staticmethod
    def _clean_returns(series: Optional[pd.Series]) -> pd.Series:
        if series is None or len(series) == 0:
            return pd.Series(dtype=float)
        return pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()

    def _calculate_return_metrics(self):
        """Calculate return-based metrics with total-loss and ±inf guards."""
        clean = self._clean_returns(self.returns)
        self.total_return = float((1.0 + clean).prod() - 1.0) if len(clean) > 0 else 0.0
        ppy = self._resolve_periods_per_year()
        self.effective_periods_per_year = ppy
        self.num_periods = len(clean)
        self.trading_days = self.num_periods
        if self.num_periods > 0:
            years = self.num_periods / ppy
            wealth = 1.0 + self.total_return
            if years > 0:
                self.annualized_return = (
                    float(wealth ** (1.0 / years) - 1.0) if wealth > 1e-12 else -1.0
                )

    @staticmethod
    def _compute_sharpe_hac_se(excess: np.ndarray, std_p: float, ppy: float) -> float:
        """Compute Lo (2002) Newey-West Bartlett HAC standard error of annualized Sharpe."""
        n = len(excess)
        if n < 5 or std_p <= 1e-12:
            return 0.0
        z = (excess - float(np.mean(excess))) / std_p
        max_lag = min(n - 1, max(1, int(round(4.0 * ((n / 100.0) ** (2.0 / 9.0))))))
        q_hat = 1.0
        for lag in range(1, max_lag + 1):
            w = 1.0 - lag / (max_lag + 1.0)
            rho = float(np.dot(z[lag:], z[:-lag])) / float(n)
            q_hat += 2.0 * w * rho
        q_hat = max(0.05, q_hat)
        sr_p = float(np.mean(excess)) / std_p
        var_p = (q_hat + 0.5 * sr_p * sr_p) / float(n)
        return float(np.sqrt(max(var_p, 0.0) * ppy))

    def _calculate_risk_metrics(self):
        """Calculate arithmetic Sharpe, HAC SE, target semi-dev Sortino, DD, Ulcer, Calmar."""
        clean = self._clean_returns(self.returns)
        if len(clean) == 0:
            return
        ppy = self.effective_periods_per_year or self._resolve_periods_per_year()
        arr = clean.to_numpy(dtype=float)
        rf_p = float(self.risk_free_rate) / ppy
        excess = arr - rf_p
        std_p = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
        sqrt_ppy = float(np.sqrt(ppy))
        self.volatility = std_p * sqrt_ppy
        self.sharpe_ratio = float(np.mean(excess) / std_p * sqrt_ppy) if std_p > 1e-12 else 0.0
        self.sharpe_hac_se = self._compute_sharpe_hac_se(excess, std_p, ppy)

        down_semi = float(np.sqrt(np.mean(np.minimum(excess, 0.0) ** 2)))
        self.sortino_ratio = float(np.mean(excess) / down_semi * sqrt_ppy) if down_semi > 1e-12 else 0.0

        if self.equity_curve is not None:
            self._calculate_drawdown()
        else:
            cumulative = (1.0 + clean).cumprod()
            self._update_drawdown_stats(cumulative, initial_peak=1.0)

        if self.max_drawdown != 0:
            self.calmar_ratio = float(self.annualized_return / abs(self.max_drawdown))

    def _update_drawdown_stats(self, series: pd.Series, initial_peak: Optional[float] = None) -> None:
        """Compute exact max drawdown, underwater duration (excluding peak bar), and Ulcer Index."""
        running_max = series.expanding().max()
        if initial_peak is not None:
            running_max = running_max.clip(lower=float(initial_peak))
        drawdown = (series - running_max) / running_max.replace(0.0, np.nan)
        dd_clean = drawdown.fillna(0.0)
        self.max_drawdown = float(dd_clean.min())
        self.ulcer_index = float(np.sqrt(np.mean(np.square(dd_clean.to_numpy(dtype=float) * 100.0))))
        in_dd = dd_clean < 0.0
        if in_dd.any():
            run_lengths = in_dd.groupby((~in_dd).cumsum()).sum()
            self.max_drawdown_duration = int(run_lengths.max())
        else:
            self.max_drawdown_duration = 0

    def _calculate_drawdown(self):
        """Calculate drawdown from equity curve."""
        if self.equity_curve is None or len(self.equity_curve) == 0:
            return
        self._update_drawdown_stats(self.equity_curve)
            
    def _calculate_trade_metrics(self):
        """Calculate trade-level metrics"""
        observations = self.trade_returns if self.trade_returns is not None else self.returns
        if observations is None or len(observations) == 0:
            return

        observations = pd.to_numeric(observations, errors="coerce").dropna()
        # Win rate
        winning = observations[observations > 0]
        losing = observations[observations < 0]
        
        self.winning_trades = len(winning)
        self.losing_trades = len(losing)
        self.total_trades = self.winning_trades + self.losing_trades
        
        if self.total_trades > 0:
            self.win_rate = self.winning_trades / self.total_trades
            
        # Average win/loss
        if len(winning) > 0:
            self.avg_win = winning.mean()
            self.largest_win = winning.max()
            
        if len(losing) > 0:
            self.avg_loss = losing.mean()
            self.largest_loss = losing.min()
            
        # Profit Factor (explicit +inf for 100% win rate with zero losses)
        if abs(self.avg_loss) > 0 and self.losing_trades > 0:
            self.profit_factor = abs(self.avg_win / self.avg_loss) * (self.winning_trades / self.losing_trades)
        elif self.winning_trades > 0 and self.losing_trades == 0:
            self.profit_factor = float("inf")
            
        # Average trade return
        self.avg_trade_return = observations.mean()
        
    def _calculate_distribution_metrics(self):
        """Calculate distribution statistics with ±inf and small-sample guards."""
        clean = self._clean_returns(self.returns)
        if len(clean) == 0:
            return
        self.skewness = float(clean.skew()) if len(clean) >= 3 else 0.0
        self.kurtosis = float(clean.kurtosis()) if len(clean) >= 4 else 0.0
        if len(clean) > 20:
            q05 = clean.quantile(0.05)
            if pd.notna(q05) and abs(float(q05)) > 1e-12:
                self.tail_ratio = abs(float(clean.quantile(0.95)) / float(q05))
        self.var_95 = float(clean.quantile(0.05))
        tail = clean[clean <= self.var_95]
        self.cvar_95 = float(tail.mean()) if len(tail) > 0 else self.var_95

    def _calculate_validation_metrics(self):
        """Calculate Probabilistic Sharpe Ratio (PSR) and Deflated Sharpe Ratio (DSR)."""
        if self.returns is None or len(self.returns) == 0:
            return
        ppy = self.effective_periods_per_year or self._resolve_periods_per_year()
        excess = (
            self.returns - (float(self.risk_free_rate) / ppy)
            if self.risk_free_rate
            else self.returns
        )
        dsr_res = deflated_sharpe_ratio(
            excess,
            n_trials=max(1, int(self.n_trials or 1)),
            sr_benchmark=0.0,
            annualization=ppy,
        )
        self.probabilistic_sharpe = float(dsr_res["psr"])
        self.deflated_sharpe = float(dsr_res["dsr"])

    def compute_bootstrap_ci(
        self,
        method: str = "stationary",
        n_bootstrap: int = 1000,
        block_size: Optional[int] = None,
        seed: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Compute block-bootstrap confidence intervals over realized returns."""
        res = bootstrap_performance_ci(
            self.returns,
            method=method,
            n_bootstrap=n_bootstrap,
            block_size=block_size,
            seed=seed,
        )
        self.bootstrap_ci = {k: v for k, v in res.items() if k != "distributions"}
        return res

    def to_dict(self) -> Dict[str, float]:
        """Convert metrics to dictionary"""
        out = {
            'total_return': self.total_return,
            'annualized_return': self.annualized_return,
            'total_trades': self.total_trades,
            'winning_trades': self.winning_trades,
            'losing_trades': self.losing_trades,
            'win_rate': self.win_rate,
            'sharpe_ratio': self.sharpe_ratio,
            'sharpe_hac_se': self.sharpe_hac_se,
            'probabilistic_sharpe': self.probabilistic_sharpe,
            'deflated_sharpe': self.deflated_sharpe,
            'sortino_ratio': self.sortino_ratio,
            'max_drawdown': self.max_drawdown,
            'max_drawdown_duration': self.max_drawdown_duration,
            'ulcer_index': self.ulcer_index,
            'calmar_ratio': self.calmar_ratio,
            'avg_win': self.avg_win,
            'avg_loss': self.avg_loss,
            'largest_win': self.largest_win,
            'largest_loss': self.largest_loss,
            'avg_trade_return': self.avg_trade_return,
            'profit_factor': self.profit_factor,
            'volatility': self.volatility,
            'periods_per_year': self.effective_periods_per_year,
            'skewness': self.skewness,
            'kurtosis': self.kurtosis,
            'tail_ratio': self.tail_ratio,
            'var_95': self.var_95,
            'cvar_95': self.cvar_95,
        }
        if isinstance(self.bootstrap_ci, dict) and self.bootstrap_ci.get("data_status") == "VALID":
            sh = self.bootstrap_ci.get("sharpe") or {}
            mdd = self.bootstrap_ci.get("max_drawdown") or {}
            out["bootstrap_sharpe_ci_low"] = float(sh.get("ci_low", 0.0))
            out["bootstrap_sharpe_ci_high"] = float(sh.get("ci_high", 0.0))
            out["bootstrap_mdd_ci_low"] = float(mdd.get("ci_low", 0.0))
            out["bootstrap_mdd_ci_high"] = float(mdd.get("ci_high", 0.0))
            out["bootstrap_p_value"] = float(self.bootstrap_ci.get("p_value", 1.0))
        return out
        
    def __repr__(self) -> str:
        return f"PerformanceMetrics(total_return={self.total_return:.2%}, sharpe={self.sharpe_ratio:.2f}, max_dd={self.max_drawdown:.2%})"


@dataclass
class RiskMetrics:
    """
    Risk metrics for portfolio analysis
    
    Calculates various risk measures including VaR, CVaR, and exposure metrics
    """
    returns: pd.Series = None
    positions: pd.DataFrame = None  # Position weights over time
    periods_per_year: Optional[float] = None
    asset_class: str = "fx"
    
    # VaR metrics
    var_95: float = 0.0
    var_99: float = 0.0
    cvar_95: float = 0.0
    cvar_99: float = 0.0
    
    # Volatility metrics
    daily_vol: float = 0.0
    annualized_vol: float = 0.0
    
    # Drawdown metrics
    max_drawdown: float = 0.0
    max_drawdown_pct: float = 0.0
    
    # Exposure metrics
    long_exposure: float = 0.0
    short_exposure: float = 0.0
    net_exposure: float = 0.0
    gross_exposure: float = 0.0
    
    # Beta (if benchmark provided)
    beta: float = 0.0
    correlation: float = 0.0
    
    # Tracking error (if benchmark provided)
    tracking_error: float = 0.0
    information_ratio: float = 0.0
    
    def __post_init__(self):
        if self.returns is not None:
            self.calculate_all()
            
    def calculate_all(self):
        """Calculate all risk metrics"""
        self._calculate_var()
        self._calculate_volatility()
        self._calculate_drawdown()
        
    def _calculate_var(self):
        """Calculate Value at Risk metrics"""
        if len(self.returns) == 0:
            return
            
        self.var_95 = self.returns.quantile(0.05)
        self.var_99 = self.returns.quantile(0.01)
        self.cvar_95 = self.returns[self.returns <= self.var_95].mean()
        self.cvar_99 = self.returns[self.returns <= self.var_99].mean()
        
    def _resolve_periods_per_year(self) -> float:
        if self.periods_per_year is not None and float(self.periods_per_year) > 0:
            return float(self.periods_per_year)
        idx = self.returns.index if self.returns is not None else None
        return infer_periods_per_year(idx, asset_class=self.asset_class, default=252.0)

    def _calculate_volatility(self):
        """Calculate volatility metrics"""
        if len(self.returns) == 0:
            return
        ppy = self._resolve_periods_per_year()
        self.daily_vol = self.returns.std()
        self.annualized_vol = self.daily_vol * np.sqrt(ppy)
        
    def _calculate_drawdown(self):
        """Calculate drawdown metrics"""
        if len(self.returns) == 0:
            return
            
        cumulative = (1 + self.returns).cumprod()
        running_max = cumulative.expanding().max()
        drawdown = (cumulative - running_max) / running_max
        
        self.max_drawdown = drawdown.min()
        self.max_drawdown_pct = abs(self.max_drawdown)
        
    def calculate_exposure(self, positions: pd.DataFrame):
        """
        Calculate exposure metrics from positions
        
        Args:
            positions: DataFrame with columns for each position, values as weights
        """
        if positions is None or len(positions) == 0:
            return
            
        # Current positions (latest)
        latest = positions.iloc[-1] if len(positions) > 0 else pd.Series()
        
        self.long_exposure = latest[latest > 0].sum()
        self.short_exposure = abs(latest[latest < 0].sum())
        self.net_exposure = self.long_exposure - self.short_exposure
        self.gross_exposure = self.long_exposure + self.short_exposure
        
    def calculate_beta(self, benchmark_returns: pd.Series, risk_free_rate: float = 0.0):
        """
        Calculate beta against benchmark
        
        Args:
            benchmark_returns: Benchmark return series
            risk_free_rate: Risk-free rate for calculations
        """
        if len(self.returns) == 0 or len(benchmark_returns) == 0:
            return
            
        # Align indices
        aligned = pd.concat([self.returns, benchmark_returns], axis=1).dropna()
        if len(aligned) < 2:
            return
            
        # Calculate covariance and variance
        cov = aligned.iloc[:, 0].cov(aligned.iloc[:, 1])
        var = aligned.iloc[:, 1].var()
        
        if var > 0:
            self.beta = cov / var
            
        # Correlation
        self.correlation = aligned.iloc[:, 0].corr(aligned.iloc[:, 1])
        
    def calculate_tracking_error(self, benchmark_returns: pd.Series):
        """
        Calculate tracking error against benchmark
        
        Args:
            benchmark_returns: Benchmark return series
        """
        if len(self.returns) == 0 or len(benchmark_returns) == 0:
            return
            
        # Align indices
        aligned = pd.concat([self.returns, benchmark_returns], axis=1).dropna()
        if len(aligned) < 2:
            return
            
        # Active returns
        active_returns = aligned.iloc[:, 0] - aligned.iloc[:, 1]
        ppy = self._resolve_periods_per_year()
        
        # Tracking error (annualized)
        self.tracking_error = active_returns.std() * np.sqrt(ppy)
        
        # Information ratio
        if self.tracking_error > 0:
            active_return = active_returns.mean() * ppy
            self.information_ratio = active_return / self.tracking_error
            
    def to_dict(self) -> Dict[str, float]:
        """Convert metrics to dictionary"""
        return {
            'var_95': self.var_95,
            'var_99': self.var_99,
            'cvar_95': self.cvar_95,
            'cvar_99': self.cvar_99,
            'daily_vol': self.daily_vol,
            'annualized_vol': self.annualized_vol,
            'max_drawdown': self.max_drawdown,
            'max_drawdown_pct': self.max_drawdown_pct,
            'long_exposure': self.long_exposure,
            'short_exposure': self.short_exposure,
            'net_exposure': self.net_exposure,
            'gross_exposure': self.gross_exposure,
            'beta': self.beta,
            'correlation': self.correlation,
            'tracking_error': self.tracking_error,
            'information_ratio': self.information_ratio,
        }


def calculate_metrics_from_equity(equity_curve: pd.Series, 
                                   initial_capital: float = 100000.0,
                                   risk_free_rate: float = 0.0,
                                   periods_per_year: Optional[float] = None,
                                   asset_class: str = "fx") -> PerformanceMetrics:
    """
    Calculate performance metrics from equity curve
    
    Args:
        equity_curve: Series of equity values
        initial_capital: Starting capital
        risk_free_rate: Risk-free rate for Sharpe calculation
        periods_per_year: Optional explicit annualization factor (auto-inferred when None)
        asset_class: Asset class trading calendar hint for intraday inference
        
    Returns:
        PerformanceMetrics object
    """
    # Calculate returns from equity
    returns = equity_curve.pct_change().dropna()
    
    return PerformanceMetrics(
        returns=returns,
        equity_curve=equity_curve,
        initial_capital=initial_capital,
        risk_free_rate=risk_free_rate,
        periods_per_year=periods_per_year,
        asset_class=asset_class,
    )


def calculate_metrics_from_trades(trades: pd.DataFrame,
                                   initial_capital: float = 100000.0) -> Dict[str, Any]:
    """
    Calculate metrics from trade-level data
    
    Args:
        trades: DataFrame with trade information
        initial_capital: Starting capital
        
    Returns:
        Dictionary of metrics
    """
    if trades is None or len(trades) == 0:
        return {}
        
    metrics = {}
    
    # PnL metrics
    if 'pnl' in trades.columns or 'realized_pnl' in trades.columns:
        pnl_col = 'pnl' if 'pnl' in trades.columns else 'realized_pnl'
        
        total_pnl = trades[pnl_col].sum()
        metrics['total_pnl'] = total_pnl
        metrics['total_return'] = total_pnl / initial_capital
        
        winning = trades[trades[pnl_col] > 0]
        losing = trades[trades[pnl_col] < 0]
        
        metrics['total_trades'] = len(trades)
        metrics['winning_trades'] = len(winning)
        metrics['losing_trades'] = len(losing)
        metrics['win_rate'] = len(winning) / len(trades) if len(trades) > 0 else 0
        
        if len(winning) > 0:
            metrics['avg_win'] = winning[pnl_col].mean()
            metrics['largest_win'] = winning[pnl_col].max()
            
        if len(losing) > 0:
            metrics['avg_loss'] = losing[pnl_col].mean()
            metrics['largest_loss'] = losing[pnl_col].min()
            
    # Holding period
    if 'entry_time' in trades.columns and 'exit_time' in trades.columns:
        trades['holding_days'] = (trades['exit_time'] - trades['entry_time']).dt.days
        metrics['avg_holding_period'] = trades['holding_days'].mean()
        
    return metrics


def create_metrics_summary(metrics: Union[PerformanceMetrics, RiskMetrics]) -> str:
    """
    Create a formatted summary string of metrics
    
    Args:
        metrics: Metrics object
        
    Returns:
        Formatted summary string
    """
    if isinstance(metrics, PerformanceMetrics):
        return f"""
=== Performance Summary ===
Total Return: {metrics.total_return:.2%}
Annualized Return: {metrics.annualized_return:.2%}
Sharpe Ratio: {metrics.sharpe_ratio:.2f}
Sortino Ratio: {metrics.sortino_ratio:.2f}
Max Drawdown: {metrics.max_drawdown:.2%}
Calmar Ratio: {metrics.calmar_ratio:.2f}

Total Trades: {metrics.total_trades}
Win Rate: {metrics.win_rate:.2%}
Profit Factor: {metrics.profit_factor:.2f}

Avg Win: {metrics.avg_win:.2%}
Avg Loss: {metrics.avg_loss:.2%}
Largest Win: {metrics.largest_win:.2%}
Largest Loss: {metrics.largest_loss:.2%}
"""
    elif isinstance(metrics, RiskMetrics):
        return f"""
=== Risk Summary ===
VaR (95%): {metrics.var_95:.2%}
VaR (99%): {metrics.var_99:.2%}
CVaR (95%): {metrics.cvar_95:.2%}
CVaR (99%): {metrics.cvar_99:.2%}

Daily Vol: {metrics.daily_vol:.2%}
Annualized Vol: {metrics.annualized_vol:.2%}
Max Drawdown: {metrics.max_drawdown:.2%}

Long Exposure: {metrics.long_exposure:.2%}
Short Exposure: {metrics.short_exposure:.2%}
Net Exposure: {metrics.net_exposure:.2%}
Gross Exposure: {metrics.gross_exposure:.2%}

Beta: {metrics.beta:.2f}
Correlation: {metrics.correlation:.2f}
Tracking Error: {metrics.tracking_error:.2%}
Information Ratio: {metrics.information_ratio:.2f}
"""
    return ""

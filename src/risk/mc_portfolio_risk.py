"""
Monte Carlo Portfolio Risk Simulation Module
VaR/CVaR analysis with return distribution and risk metrics
"""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from typing import Optional, Dict, List, Tuple
from scipy import stats
import logging

logger = logging.getLogger(__name__)


def simulate_portfolio_returns(
    returns: np.ndarray,
    n_simulations: int = 10000,
    time_horizon: int = 252,
    method: str = 'bootstrap',
    seed: Optional[int] = None
) -> np.ndarray:
    """
    Simulate portfolio returns using historical data.
    
    Parameters:
    -----------
    returns : np.ndarray
        Historical returns (n_assets, n_days)
    n_simulations : int
        Number of simulation paths
    time_horizon : int
        Number of days to simulate
    method : str
        'bootstrap' or 'parametric'
    seed : int, optional
        Random seed
        
    Returns:
    --------
    np.ndarray
        Simulated portfolio returns (n_simulations, time_horizon)
    """
    rng = np.random.default_rng(seed)

    n_assets, n_days = returns.shape

    if method == 'bootstrap':
        idx = rng.integers(0, n_days, size=(n_simulations, time_horizon))
        sim_returns = np.mean(returns[:, idx], axis=0)

    elif method == 'parametric':
        mean = np.mean(returns, axis=1)
        cov = np.cov(returns)

        # Robust positive semi-definite projection / ridge regularization
        cov_sym = (cov + cov.T) / 2.0
        try:
            # Try Cholesky first with a tiny ridge if needed
            L = np.linalg.cholesky(cov_sym)
        except np.linalg.LinAlgError:
            # Spectral decomposition for nearest PSD projection
            eigval, eigvec = np.linalg.eigh(cov_sym)
            eigval = np.maximum(eigval, 1e-8)
            cov_psd = eigvec @ np.diag(eigval) @ eigvec.T
            try:
                L = np.linalg.cholesky(cov_psd)
            except np.linalg.LinAlgError:
                # Ridge regularization fallback
                cov_ridge = cov_psd + np.eye(cov_psd.shape[0]) * 1e-6
                L = np.linalg.cholesky(cov_ridge)
            
        Z = rng.standard_normal((n_assets, n_simulations, time_horizon))
        paths = np.einsum('ij,jkl->ikl', L, Z) + mean[:, None, None]
        sim_returns = np.mean(paths, axis=0)

    return sim_returns


def compute_var_cvar(
    returns: np.ndarray,
    confidence_levels: List[float] = [0.95, 0.99]
) -> Dict[str, float]:
    """
    Compute Value at Risk and Conditional VaR.
    
    Parameters:
    -----------
    returns : np.ndarray
        Portfolio returns (can be 1D or 2D with time as second dimension)
    confidence_levels : list
        Confidence levels for VaR
        
    Returns:
    --------
    dict
        VaR and CVaR at different confidence levels
    """
    # Guard against NaN/inf inputs
    valid_returns = np.asarray(returns, dtype=float)
    valid_returns = np.nan_to_num(valid_returns, nan=0.0, posinf=0.0, neginf=0.0)

    # If 2D, compute cumulative returns
    if valid_returns.ndim > 1:
        cumulative_returns = np.sum(valid_returns, axis=1)
    else:
        cumulative_returns = valid_returns
    
    # Filter to finite values
    cumulative_returns = cumulative_returns[np.isfinite(cumulative_returns)]
    if len(cumulative_returns) == 0:
        return {f'VaR_{int(cl*100)}': 0.0 for cl in confidence_levels} | {f'CVaR_{int(cl*100)}': 0.0 for cl in confidence_levels}
    
    result = {}
    
    for cl in confidence_levels:
        alpha = 1 - cl
        var = float(-np.percentile(cumulative_returns, alpha * 100))
        
        # CVaR = E[return | return <= -VaR]
        tail_returns = cumulative_returns[cumulative_returns <= -var]
        if len(tail_returns) > 0:
            cvar = float(-np.mean(tail_returns))
        else:
            cvar = var
        
        result[f'VaR_{int(cl*100)}'] = var
        result[f'CVaR_{int(cl*100)}'] = cvar
    
    return result


def compute_max_drawdown(
    returns: np.ndarray
) -> np.ndarray:
    """
    Compute maximum drawdown from returns.
    
    Parameters:
    -----------
    returns : np.ndarray
        Portfolio returns (n_simulations, time_horizon)
        
    Returns:
    --------
    np.ndarray
        Maximum drawdown for each simulation
    """
    n_sim, n_days = returns.shape
    
    # Cumulative wealth index
    wealth = np.cumprod(1 + returns, axis=1)
    wealth = np.concatenate([np.ones((n_sim, 1)), wealth], axis=1)
    
    # Running maximum
    running_max = np.maximum.accumulate(wealth, axis=1)
    
    # Drawdown
    drawdown = (wealth - running_max) / running_max
    
    # Maximum drawdown
    max_dd = np.min(drawdown, axis=1)
    
    return max_dd


def compute_sharpe_ratio(
    returns: np.ndarray,
    risk_free_rate: float = 0.0,
    annualization: int = 252
) -> np.ndarray:
    """
    Compute annualized Sharpe ratio for each simulation.
    
    Parameters:
    -----------
    returns : np.ndarray
        Portfolio returns (n_simulations, time_horizon)
    risk_free_rate : float
        Annual risk-free rate
    annualization : int
        Days per year
        
    Returns:
    --------
    np.ndarray
        Sharpe ratio for each simulation
    """
    # Annualized returns and volatility
    annual_return = np.mean(returns, axis=1) * annualization
    annual_vol = np.std(returns, axis=1) * np.sqrt(annualization)
    
    sharpe = np.where(annual_vol > 1e-9, (annual_return - risk_free_rate) / np.maximum(annual_vol, 1e-9), 0.0)
    
    return sharpe


def compute_sortino_ratio(
    returns: np.ndarray,
    target_return: float = 0.0,
    annualization: int = 252
) -> np.ndarray:
    """
    Compute annualized Sortino ratio (downside deviation).
    
    Parameters:
    -----------
    returns : np.ndarray
        Portfolio returns (n_simulations, time_horizon)
    target_return : float
        Target return (annualized)
    annualization : int
        Days per year
        
    Returns:
    --------
    np.ndarray
        Sortino ratio for each simulation
    """
    # Annualized return
    annual_return = np.mean(returns, axis=1) * annualization

    downside_returns = np.minimum(returns - target_return / annualization, 0)
    per_sim_dr_sq_mean = np.mean(downside_returns**2, axis=1)
    annual_downside_dev = np.sqrt(per_sim_dr_sq_mean) * np.sqrt(annualization)

    sortino = np.where(annual_downside_dev > 1e-9, (annual_return - target_return) / np.maximum(annual_downside_dev, 1e-9), 0.0)
    
    return sortino


def create_return_distribution(
    cumulative_returns: np.ndarray,
    title: str = "Portfolio Return Distribution"
) -> go.Figure:
    """
    Create histogram of portfolio returns.
    
    Parameters:
    -----------
    cumulative_returns : np.ndarray
        Cumulative returns
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    fig = go.Figure()
    
    # Histogram
    fig.add_trace(go.Histogram(
        x=cumulative_returns * 100,
        nbinsx=50,
        marker_color='rgba(0, 210, 255, 0.7)',
        name='Returns'
    ))
    
    # Add VaR and Expected Shortfall lines
    var_95 = -np.percentile(cumulative_returns, 5) * 100
    var_99 = -np.percentile(cumulative_returns, 1) * 100
    
    # 99% CVaR (Expected Shortfall)
    tail_returns_99 = cumulative_returns[cumulative_returns <= -var_99 / 100.0]
    cvar_99 = float(-np.mean(tail_returns_99) * 100.0) if len(tail_returns_99) > 0 else var_99

    fig.add_vline(x=-var_95, line_dash="dash", line_color="#ff9f1c", 
                  annotation_text="95% VaR")
    fig.add_vline(x=-cvar_99, line_dash="dot", line_color="#ff1744", 
                  annotation_text="99% CVaR (Expected Shortfall)")
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Return (%)',
        yaxis_title='Frequency',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        bargap=0.1
    )
    
    return fig


def create_metrics_summary(
    returns: np.ndarray,
    var_95: float,
    var_99: float,
    cvar_95: float,
    cvar_99: float,
    max_drawdown: np.ndarray,
    sharpe: np.ndarray
) -> pd.DataFrame:
    """
    Create summary metrics table.
    
    Parameters:
    -----------
    returns : np.ndarray
        Simulated returns
    var_95, var_99 : float
        VaR values
    cvar_95, cvar_99 : float
        CVaR values
    max_drawdown : np.ndarray
        Max drawdown distribution
    sharpe : np.ndarray
        Sharpe ratio distribution
        
    Returns:
    --------
    pd.DataFrame
        Summary metrics
    """
    cumulative = np.sum(returns, axis=1)
    
    metrics = {
        'Metric': [
            'Mean Return (%)',
            'Std Dev (%)',
            'Min Return (%)',
            'Max Return (%)',
            'Median Return (%)',
            'VaR 95% (%)',
            'VaR 99% (%)',
            'CVaR 95% (%)',
            'CVaR 99% (%)',
            'Max Drawdown (Mean) (%)',
            'Sharpe Ratio (Mean)',
            'Win Rate (%)'
        ],
        'Value': [
            f"{np.mean(cumulative) * 100:.2f}",
            f"{np.std(cumulative) * 100:.2f}",
            f"{np.min(cumulative) * 100:.2f}",
            f"{np.max(cumulative) * 100:.2f}",
            f"{np.median(cumulative) * 100:.2f}",
            f"{var_95 * 100:.2f}",
            f"{var_99 * 100:.2f}",
            f"{cvar_95 * 100:.2f}",
            f"{cvar_99 * 100:.2f}",
            f"{np.mean(max_drawdown) * 100:.2f}",
            f"{np.mean(sharpe):.3f}",
            f"{np.mean(cumulative > 0) * 100:.1f}"
        ]
    }
    
    return pd.DataFrame(metrics)


def create_drawdown_distribution(
    max_drawdown: np.ndarray,
    title: str = "Maximum Drawdown Distribution"
) -> go.Figure:
    """
    Create histogram of maximum drawdowns.
    
    Parameters:
    -----------
    max_drawdown : np.ndarray
        Maximum drawdown distribution
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    fig = go.Figure()
    
    fig.add_trace(go.Histogram(
        x=max_drawdown * 100,
        nbinsx=50,
        marker_color='rgba(255, 23, 68, 0.7)',
        name='Max Drawdown'
    ))
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Maximum Drawdown (%)',
        yaxis_title='Frequency',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        bargap=0.1
    )
    
    return fig


def create_sharpe_distribution(
    sharpe: np.ndarray,
    title: str = "Sharpe Ratio Distribution"
) -> go.Figure:
    """
    Create histogram of Sharpe ratios.
    
    Parameters:
    -----------
    sharpe : np.ndarray
        Sharpe ratio distribution
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    fig = go.Figure()
    
    fig.add_trace(go.Histogram(
        x=sharpe,
        nbinsx=50,
        marker_color='rgba(0, 200, 83, 0.7)',
        name='Sharpe Ratio'
    ))
    
    # Add mean line
    fig.add_vline(x=np.mean(sharpe), line_dash="dash", line_color="#00d2ff",
                  annotation_text=f"Mean: {np.mean(sharpe):.2f}")
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Sharpe Ratio',
        yaxis_title='Frequency',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        bargap=0.1
    )
    
    return fig


# Main function for dashboard integration
def run_portfolio_simulation(
    tickers: List[str],
    weights: Optional[List[float]] = None,
    n_simulations: int = 10000,
    time_horizon: int = 252,
    method: str = 'bootstrap',
    risk_free_rate: float = 0.0,
    seed: Optional[int] = None,
    price_data: Optional[Dict[str, pd.Series]] = None
) -> dict:
    """
    Run full Monte Carlo portfolio risk simulation.
    
    Parameters:
    -----------
    tickers : list
        List of ticker symbols
    weights : list, optional
        Portfolio weights (equal weight if None)
    n_simulations : int
        Number of simulation paths
    time_horizon : int
        Number of days to simulate
    method : str
        'bootstrap' or 'parametric'
    risk_free_rate : float
        Annual risk-free rate for Sharpe calculation
    seed : int, optional
        Random seed
    price_data : dict, optional
        Dictionary of price series {ticker: prices}
        
    Returns:
    --------
    dict
        Results containing returns, metrics, and figures
    """
    # Default equal weights
    if weights is None:
        weights = [1.0 / len(tickers)] * len(tickers)
    weights = np.array(weights)
    weights = weights / np.sum(weights)  # Normalize
    
    # Get returns from price data
    if price_data is None:
        raise ValueError("price_data must be provided")
    
    # Align data to common dates
    common_dates = None
    for ticker in tickers:
        if ticker in price_data:
            if common_dates is None:
                common_dates = price_data[ticker].index
            else:
                common_dates = common_dates.intersection(price_data[ticker].index)
    
    if common_dates is None:
        raise ValueError("No common dates found in price data")
    
    # Create returns matrix
    returns_list = []
    for ticker in tickers:
        if ticker in price_data:
            prices = price_data[ticker].loc[common_dates]
            ret = prices.pct_change().dropna().values
            returns_list.append(ret)
    
    if len(returns_list) == 0:
        raise ValueError("No valid price data found")
    
    # Pad to same length
    min_len = min(len(r) for r in returns_list)
    returns_matrix = np.array([r[:min_len] for r in returns_list])
    
    # Calculate portfolio returns
    portfolio_returns = (returns_matrix.T * weights).sum(axis=1).reshape(1, -1)
    
    # Run simulation
    simulated_returns = simulate_portfolio_returns(
        returns_matrix,
        n_simulations=n_simulations,
        time_horizon=time_horizon,
        method=method,
        seed=seed
    )
    
    # Compute portfolio returns from simulated returns
    # Reconstruct portfolio returns using weights
    # For simplicity, use weighted average of asset returns
    
    # Compute metrics
    var_cvar = compute_var_cvar(simulated_returns, [0.95, 0.99])
    max_dd = compute_max_drawdown(simulated_returns)
    sharpe = compute_sharpe_ratio(simulated_returns, risk_free_rate)
    
    # Cumulative returns for final distribution
    cumulative = np.sum(simulated_returns, axis=1)
    
    # Create figures
    dist_fig = create_return_distribution(cumulative, "Portfolio Return Distribution")
    dd_fig = create_drawdown_distribution(max_dd, "Max Drawdown Distribution")
    sharpe_fig = create_sharpe_distribution(sharpe, "Sharpe Ratio Distribution")
    
    # Summary metrics
    summary = create_metrics_summary(
        simulated_returns,
        var_cvar['VaR_95'],
        var_cvar['VaR_99'],
        var_cvar['CVaR_95'],
        var_cvar['CVaR_99'],
        max_dd,
        sharpe
    )
    
    return {
        'tickers': tickers,
        'weights': weights.tolist(),
        'n_simulations': n_simulations,
        'time_horizon': time_horizon,
        'method': method,
        'simulated_returns': simulated_returns,
        'var_95': var_cvar['VaR_95'],
        'var_99': var_cvar['VaR_99'],
        'cvar_95': var_cvar['CVaR_95'],
        'cvar_99': var_cvar['CVaR_99'],
        'max_drawdown': max_dd,
        'sharpe': sharpe,
        'cumulative_returns': cumulative,
        'distribution_chart': dist_fig,
        'drawdown_chart': dd_fig,
        'sharpe_chart': sharpe_fig,
        'summary': summary
    }


if __name__ == "__main__":
    rng = np.random.default_rng(42)

    n_days = 500
    tickers = ["SPY", "TLT", "GLD"]
    price_data = {}

    for ticker in tickers:
        returns = rng.normal(0.0005, 0.01, n_days)
        prices = 100 * np.cumprod(1 + returns)
        price_data[ticker] = pd.Series(prices)
    
    result = run_portfolio_simulation(
        tickers=tickers,
        weights=None,
        n_simulations=5000,
        time_horizon=252,
        method='parametric',
        risk_free_rate=0.02,
        seed=42,
        price_data=price_data
    )
    
    print(f"Simulations: {result['n_simulations']}")
    print(f"Time Horizon: {result['time_horizon']} days")
    print(f"\nRisk Metrics:")
    print(f"VaR 95%: {result['var_95']*100:.2f}%")
    print(f"VaR 99%: {result['var_99']*100:.2f}%")
    print(f"CVaR 95%: {result['cvar_95']*100:.2f}%")
    print(f"CVaR 99%: {result['cvar_99']*100:.2f}%")
    print(f"\nSummary:")
    print(result['summary'].to_string(index=False))
"""
Monte Carlo Price Path Simulation Module
Generate future price paths using Geometric Brownian Motion
"""

import logging
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from typing import Optional, Tuple

logger = logging.getLogger(__name__)


def simulate_gbm_paths(
    S0: float,
    mu: float,
    sigma: float,
    T: float,
    n_paths: int = 1000,
    n_steps: int = 252,
    dt: Optional[float] = None,
    seed: Optional[int] = None
) -> np.ndarray:
    """
    Simulate price paths using Geometric Brownian Motion.
    
    dS/S = μdt + σdW
    
    Parameters:
    -----------
    S0 : float
        Initial spot price
    mu : float
        Drift (annualized expected return)
    sigma : float
        Volatility (annualized standard deviation)
    T : float
        Time horizon in years
    n_paths : int
        Number of simulation paths
    n_steps : int
        Number of time steps per path
    dt : float, optional
        Time step size (computed from T/n_steps if None)
    seed : int, optional
        Random seed for reproducibility

    Returns:
    --------
    np.ndarray
        Shape (n_paths, n_steps+1) price paths, first column is S0
    """
    rng = np.random.default_rng(seed)

    if dt is None:
        dt = T / n_steps

    Z = rng.standard_normal((n_paths, n_steps))
    log_increments = (mu - 0.5 * sigma**2) * dt + sigma * np.sqrt(dt) * Z
    paths = np.empty((n_paths, n_steps + 1), dtype=float)
    paths[:, 0] = S0
    paths[:, 1:] = S0 * np.exp(np.cumsum(log_increments, axis=1))
    return paths


def simulate_jump_diffusion(
    S0: float,
    mu: float,
    sigma: float,
    lam: float,
    mu_j: float,
    sigma_j: float,
    T: float,
    n_paths: int = 1000,
    n_steps: int = 252,
    seed: Optional[int] = None
) -> np.ndarray:
    """
    Simulate price paths using Merton Jump-Diffusion model.
    
    dS/S = (μ - λ*κ)dt + σdW + (J - 1)dN
    
    Parameters:
    -----------
    S0 : float
        Initial spot price
    mu : float
        Drift (annualized expected return)
    sigma : float
        Diffusion volatility
    lam : float
        Jump intensity (expected jumps per year)
    mu_j : float
        Mean jump size (log-normal)
    sigma_j : float
        Jump size volatility
    T : float
        Time horizon in years
    n_paths : int
        Number of simulation paths
    n_steps : int
        Number of time steps per path
    seed : int, optional
        Random seed for reproducibility

    Returns:
    --------
    np.ndarray
        Shape (n_paths, n_steps+1) price paths
    """
    rng = np.random.default_rng(seed)

    dt = T / n_steps

    paths = np.zeros((n_paths, n_steps + 1))
    paths[:, 0] = S0

    for t in range(n_steps):
        Z = rng.standard_normal(n_paths)

        n_jumps = rng.poisson(lam * dt, n_paths)
        jump_sizes = rng.normal(mu_j, sigma_j, n_paths) * n_jumps

        paths[:, t + 1] = paths[:, t] * np.exp(
            (mu - 0.5 * sigma**2 - lam * (np.exp(mu_j + 0.5 * sigma_j**2) - 1)) * dt
            + sigma * np.sqrt(dt) * Z
            + jump_sizes
        )

    return paths


def compute_percentile_cones(
    paths: np.ndarray,
    percentiles: list = [5, 25, 50, 75, 95]
) -> dict:
    """
    Compute percentile cones from simulated paths.
    
    Parameters:
    -----------
    paths : np.ndarray
        Shape (n_paths, n_steps+1) price paths
    percentiles : list
        Percentiles to compute
        
    Returns:
    --------
    dict
        Dictionary with time indices and percentile values
    """
    result = {'time': np.arange(paths.shape[1])}
    for p in percentiles:
        result[f'p{p}'] = np.percentile(paths, p, axis=0)
    return result


def compute_path_statistics(
    paths: np.ndarray,
    time_points: Optional[list] = None
) -> pd.DataFrame:
    """
    Compute statistics at specified time points.
    
    Parameters:
    -----------
    paths : np.ndarray
        Shape (n_paths, n_steps+1) price paths
    time_points : list, optional
        List of time indices to compute statistics at
        
    Returns:
    --------
    pd.DataFrame
        Statistics table
    """
    if time_points is None:
        # Common time points: 21, 42, 63, 126, 252 days
        time_points = [21, 42, 63, 126, 252]
        time_points = [t for t in time_points if t < paths.shape[1]]
    
    stats = []
    for t in time_points:
        path_vals = paths[:, t]
        stats.append({
            'Day': t,
            'Mean': np.mean(path_vals),
            'Std': np.std(path_vals),
            'Min': np.min(path_vals),
            'Max': np.max(path_vals),
            'p5': np.percentile(path_vals, 5),
            'p25': np.percentile(path_vals, 25),
            'p50': np.percentile(path_vals, 50),
            'p75': np.percentile(path_vals, 75),
            'p95': np.percentile(path_vals, 95),
        })
    
    return pd.DataFrame(stats)


def compute_threshold_probability(
    paths: np.ndarray,
    threshold: float,
    direction: str = 'above'
) -> np.ndarray:
    """
    Compute probability of crossing threshold at each time step.
    
    Parameters:
    -----------
    paths : np.ndarray
        Shape (n_paths, n_steps+1) price paths
    threshold : float
        Threshold level
    direction : str
        'above' or 'below'
        
    Returns:
    --------
    np.ndarray
        Probability at each time step
    """
    if direction == 'above':
        return np.mean(paths >= threshold, axis=0)
    else:
        return np.mean(paths <= threshold, axis=0)


def create_fan_chart(
    cones: dict,
    title: str = "Price Path Simulation - Fan Chart",
    colors: dict = None
) -> go.Figure:
    """
    Create a fan chart visualization from percentile cones.
    
    Parameters:
    -----------
    cones : dict
        Dictionary with percentile data
    title : str
        Chart title
    colors : dict, optional
        Color mapping for percentiles
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    if colors is None:
        colors = {
            'p95': 'rgba(0, 200, 83, 0.3)',
            'p75': 'rgba(0, 210, 255, 0.3)',
            'p50': 'rgba(255, 159, 28, 0.5)',
            'p25': 'rgba(0, 210, 255, 0.3)',
            'p5': 'rgba(0, 200, 83, 0.3)',
        }
    
    fig = go.Figure()
    
    time = cones['time']
    
    # Add bands in reverse order for proper layering
    # 5th-95th percentile band
    fig.add_trace(go.Scatter(
        x=np.concatenate([time, time[::-1]]),
        y=np.concatenate([cones['p95'], cones['p5'][::-1]]),
        fill='toself',
        fillcolor=colors['p95'],
        line=dict(color='rgba(0,0,0,0)'),
        name='5th-95th Percentile',
        showlegend=False
    ))
    
    # 25th-75th percentile band
    fig.add_trace(go.Scatter(
        x=np.concatenate([time, time[::-1]]),
        y=np.concatenate([cones['p75'], cones['p25'][::-1]]),
        fill='toself',
        fillcolor=colors['p75'],
        line=dict(color='rgba(0,0,0,0)'),
        name='25th-75th Percentile',
        showlegend=False
    ))
    
    # Median line
    fig.add_trace(go.Scatter(
        x=time,
        y=cones['p50'],
        mode='lines',
        line=dict(color='#ff9f1c', width=3),
        name='Median (50th)'
    ))
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Days',
        yaxis_title='Price',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        hovermode='x unified',
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1)
    )
    
    return fig


def create_path_sample_chart(
    paths: np.ndarray,
    n_sample: int = 50,
    title: str = "Sample Price Paths"
) -> go.Figure:
    """
    Create a chart showing sample individual paths.
    
    Parameters:
    -----------
    paths : np.ndarray
        Shape (n_paths, n_steps+1) price paths
    n_sample : int
        Number of paths to display
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    n_sample = min(int(n_sample), 50, paths.shape[0])
    step_stride = max(1, paths.shape[1] // 300)
    idx_slice = np.arange(0, paths.shape[1], step_stride)
    if idx_slice[-1] != paths.shape[1] - 1:
        idx_slice = np.append(idx_slice, paths.shape[1] - 1)
    time = idx_slice

    fig = go.Figure()

    for i in range(n_sample):
        fig.add_trace(go.Scatter(
            x=time,
            y=paths[i, idx_slice],
            mode='lines',
            line=dict(color='rgba(0, 210, 255, 0.28)', width=1),
            showlegend=False
        ))

    # Add median line
    median_path = np.median(paths[:, idx_slice], axis=0)
    fig.add_trace(go.Scatter(
        x=time,
        y=median_path,
        mode='lines',
        line=dict(color='#ff9f1c', width=2.5),
        name='Median'
    ))
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Days',
        yaxis_title='Price',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        hovermode='x unified'
    )
    
    return fig


def compute_historical_params(
    prices: pd.Series,
    annualization: int = 252
) -> Tuple[float, float]:
    """
    Compute drift and volatility from historical price data.
    
    Parameters:
    -----------
    prices : pd.Series
        Historical price series
    annualization : int
        Days per year for annualization
        
    Returns:
    --------
    tuple
        (drift, volatility) - both annualized
    """
    returns = prices.pct_change().dropna()
    
    mu = returns.mean() * annualization
    sigma = returns.std() * np.sqrt(annualization)
    
    return mu, sigma


# Main function for dashboard integration
def run_simulation(
    ticker: str,
    S0: Optional[float] = None,
    mu: Optional[float] = None,
    sigma: Optional[float] = None,
    T: float = 1.0,
    n_paths: int = 1000,
    n_steps: int = 252,
    seed: Optional[int] = None,
    include_jumps: bool = False,
    lam: float = 1.0,
    mu_j: float = -0.1,
    sigma_j: float = 0.2
) -> dict:
    """
    Run full Monte Carlo price path simulation.
    
    Parameters:
    -----------
    ticker : str
        Ticker symbol (for reference)
    S0 : float, optional
        Initial price (if None, will need to be provided)
    mu : float, optional
        Annualized drift (if None, estimated from history)
    sigma : float, optional
        Annualized volatility (if None, estimated from history)
    T : float
        Time horizon in years
    n_paths : int
        Number of simulation paths
    n_steps : int
        Number of time steps per path
    seed : int, optional
        Random seed
    include_jumps : bool
        Whether to include jump component
    lam : float
        Jump intensity (if jumps enabled)
    mu_j : float
        Mean jump size (if jumps enabled)
    sigma_j : float
        Jump size std (if jumps enabled)
        
    Returns:
    --------
    dict
        Results containing paths, cones, stats, and figures
    """
    if S0 is None:
        raise ValueError("S0 (initial price) must be provided")
    
    # Use default parameters if not provided
    if mu is None:
        mu = 0.08  # 8% expected return
    if sigma is None:
        sigma = 0.20  # 20% volatility
    
    # Run simulation
    if include_jumps:
        paths = simulate_jump_diffusion(
            S0, mu, sigma, lam, mu_j, sigma_j, T, n_paths, n_steps, seed
        )
    else:
        paths = simulate_gbm_paths(
            S0, mu, sigma, T, n_paths, n_steps, dt=None, seed=seed
        )
    
    # Compute cones
    cones = compute_percentile_cones(paths)
    
    # Compute statistics
    stats = compute_path_statistics(paths)
    
    # Create figures
    fan_fig = create_fan_chart(cones, f"{ticker} - Price Path Fan Chart")
    sample_fig = create_path_sample_chart(paths, 50, f"{ticker} - Sample Paths")
    
    return {
        'ticker': ticker,
        'S0': S0,
        'mu': mu,
        'sigma': sigma,
        'T': T,
        'n_paths': n_paths,
        'paths': paths,
        'cones': cones,
        'stats': stats,
        'fan_chart': fan_fig,
        'sample_chart': sample_fig
    }


if __name__ == "__main__":
    # Test simulation
    result = run_simulation(
        ticker="TEST",
        S0=100.0,
        mu=0.08,
        sigma=0.20,
        T=1.0,
        n_paths=1000,
        seed=42
    )
    
    print(f"Simulated {result['n_paths']} paths")
    print(f"Initial price: {result['S0']}")
    print(f"Drift: {result['mu']}, Vol: {result['sigma']}")
    print("\nStatistics:")
    print(result['stats'].to_string())
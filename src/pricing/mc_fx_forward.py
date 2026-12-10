"""
Monte Carlo FX Forward Simulation Module
Simulate FX forward curve scenarios with carry analysis
"""

import logging
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from typing import Optional, Dict, List, Tuple

logger = logging.getLogger(__name__)


def simulate_fx_paths(
    spot: float,
    r_domestic: float,
    r_foreign: float,
    sigma: float,
    T: float,
    n_paths: int = 10000,
    n_steps: int = 252,
    seed: Optional[int] = None
) -> np.ndarray:
    """
    Simulate FX spot paths under risk-neutral measure.
    
    dS = (r_domestic - r_foreign) * S * dt + sigma * S * dW
    
    Parameters:
    -----------
    spot : float
        Current spot rate
    r_domestic : float
        Domestic risk-free rate (annualized)
    r_foreign : float
        Foreign risk-free rate (annualized)
    sigma : float
        FX volatility (annualized)
    T : float
        Time horizon (years)
    n_paths : int
        Number of simulation paths
    n_steps : int
        Number of time steps per path
    seed : int, optional
        Random seed
        
    Returns:
    --------
    np.ndarray
        Shape (n_paths, n_steps+1) spot paths
    """
    rng = np.random.default_rng(seed)

    dt = T / n_steps
    drift = (r_domestic - r_foreign) - 0.5 * sigma**2

    paths = np.zeros((n_paths, n_steps + 1))
    paths[:, 0] = spot

    Z = rng.standard_normal((n_paths, n_steps))

    for t in range(n_steps):
        paths[:, t + 1] = paths[:, t] * np.exp(
            drift * dt + sigma * np.sqrt(dt) * Z[:, t]
        )

    return paths


def compute_forward_points(
    spot: float,
    r_domestic: float,
    r_foreign: float,
    tenor_years: float
) -> float:
    """
    Compute forward points from interest rate differential.
    
    F = S * exp((r_dom - r_for) * T)
    Forward Points = (F - S) * 10000
    
    Parameters:
    -----------
    spot : float
        Current spot rate
    r_domestic : float
        Domestic rate (annualized)
    r_foreign : float
        Foreign rate (annualized)
    tenor_years : float
        Tenor in years
        
    Returns:
    --------
    float
        Forward points
    """
    forward = spot * np.exp((r_domestic - r_foreign) * tenor_years)
    points = (forward - spot) * 10000
    return points


def simulate_forward_curve(
    spot: float,
    r_domestic: float,
    r_foreign: float,
    sigma: float,
    tenors: List[float],
    n_paths: int = 1000,
    seed: Optional[int] = None
) -> Dict[str, np.ndarray]:
    """
    Simulate forward curve distribution for multiple tenors.
    
    Parameters:
    -----------
    spot : float
        Current spot rate
    r_domestic : float
        Domestic rate (annualized)
    r_foreign : float
        Foreign rate (annualized)
    sigma : float
        FX volatility
    tenors : list
        List of tenors in years
    n_paths : int
        Number of simulation paths
    seed : int, optional
        Random seed

    Returns:
    --------
    dict
        Dictionary with forward points arrays for each tenor
    """
    rng = np.random.default_rng(seed)

    results = {}

    for T in tenors:
        fwd = spot * np.exp((r_domestic - r_foreign) * T)

        log_fwd_mean = np.log(fwd) - 0.5 * sigma**2 * T
        log_fwd_std = sigma * np.sqrt(T)

        log_S_T = rng.normal(log_fwd_mean, log_fwd_std, n_paths)
        S_T = np.exp(log_S_T)
        
        # Forward points distribution at maturity.  Preserve the simulated
        # path vector so Plotly violin charts and carry probabilities receive
        # an array rather than a single NumPy scalar.
        forward_points = (S_T - spot) * 10000
        
        results[f'{T}Y'] = forward_points
    
    return results


def compute_carry_probability(
    forward_points: np.ndarray,
    current_points: float
) -> Dict[str, float]:
    """
    Compute probability of positive/negative carry.
    
    Parameters:
    -----------
    forward_points : np.ndarray
        Distribution of forward points
    current_points : float
        Current forward points
        
    Returns:
    --------
    dict
        Carry probabilities
    """
    pos_carry = np.mean(forward_points > current_points)
    neg_carry = 1 - pos_carry
    
    return {
        'positive_carry_prob': pos_carry,
        'negative_carry_prob': neg_carry,
        'mean_forward_points': np.mean(forward_points),
        'std_forward_points': np.std(forward_points),
        'percentile_5': np.percentile(forward_points, 5),
        'percentile_95': np.percentile(forward_points, 95)
    }


def compute_spot_scenarios(
    spot: float,
    r_domestic: float,
    r_foreign: float,
    sigma: float,
    tenor_years: float,
    n_paths: int = 10000,
    seed: Optional[int] = None
) -> Dict[str, float]:
    """
    Compute spot distribution at a specific tenor.
    
    Parameters:
    -----------
    spot : float
        Current spot
    r_domestic : float
        Domestic rate
    r_foreign : float
        Foreign rate
    sigma : float
        Volatility
    tenor_years : float
        Tenor in years
    n_paths : int
        Number of paths
    seed : int, optional
        Random seed

    Returns:
    --------
    dict
        Spot scenario statistics
    """
    rng = np.random.default_rng(seed)

    log_spot_mean = np.log(spot) + (r_domestic - r_foreign - 0.5 * sigma**2) * tenor_years
    log_spot_std = sigma * np.sqrt(tenor_years)

    log_S_T = rng.normal(log_spot_mean, log_spot_std, n_paths)
    S_T = np.exp(log_S_T)
    
    return {
        'mean': np.mean(S_T),
        'median': np.median(S_T),
        'std': np.std(S_T),
        'min': np.min(S_T),
        'max': np.max(S_T),
        'p5': np.percentile(S_T, 5),
        'p25': np.percentile(S_T, 25),
        'p75': np.percentile(S_T, 75),
        'p95': np.percentile(S_T, 95)
    }


def create_forward_distribution_chart(
    forward_data: Dict[str, np.ndarray],
    current_points: float,
    title: str = "Forward Points Distribution"
) -> go.Figure:
    """
    Create chart showing forward points distribution by tenor.
    
    Parameters:
    -----------
    forward_data : dict
        Dictionary of forward points arrays by tenor
    current_points : float
        Current forward points
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    fig = go.Figure()
    
    tenors = list(forward_data.keys())
    
    for i, tenor in enumerate(tenors):
        # Create violin plot for each tenor
        fig.add_trace(go.Violin(
            y=np.asarray(forward_data[tenor])[::max(1, len(forward_data[tenor]) // 1500)],
            name=tenor,
            box_visible=True,
            meanline_visible=True,
            fillcolor='rgba(0, 210, 255, 0.3)',
            line_color='#00d2ff'
        ))
    
    # Add current points line
    fig.add_hline(y=current_points, line_dash="dash", line_color="#ff9f1c",
                  annotation_text=f"Current: {current_points:.0f}")
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Tenor',
        yaxis_title='Forward Points',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        hovermode='y unified'
    )
    
    return fig


def create_carry_analysis_chart(
    forward_data: Dict[str, np.ndarray],
    current_points: Dict[str, float],
    title: str = "Carry Probability Analysis"
) -> go.Figure:
    """
    Create chart showing carry probability by tenor.
    
    Parameters:
    -----------
    forward_data : dict
        Dictionary of forward points arrays
    current_points : dict
        Current forward points by tenor
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    tenors = list(forward_data.keys())
    
    pos_probs = []
    neg_probs = []
    mean_fwd = []
    
    for tenor in tenors:
        carry = compute_carry_probability(forward_data[tenor], current_points.get(tenor, 0))
        pos_probs.append(carry['positive_carry_prob'] * 100)
        neg_probs.append(carry['negative_carry_prob'] * 100)
        mean_fwd.append(carry['mean_forward_points'])
    
    fig = go.Figure()
    
    # Stacked bar for probabilities
    fig.add_trace(go.Bar(
        x=tenors,
        y=pos_probs,
        name='Positive Carry %',
        marker_color='#00c853'
    ))
    
    fig.add_trace(go.Bar(
        x=tenors,
        y=neg_probs,
        name='Negative Carry %',
        marker_color='#ff1744'
    ))
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Tenor',
        yaxis_title='Probability (%)',
        barmode='stack',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1)
    )
    
    return fig


def create_spot_paths_chart(
    paths: np.ndarray,
    title: str = "FX Spot Path Simulation"
) -> go.Figure:
    """
    Create chart showing sample spot paths.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated spot paths
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    n_sample = min(50, paths.shape[0])
    time = np.linspace(0, 1, paths.shape[1])
    
    fig = go.Figure()
    
    for i in range(n_sample):
        fig.add_trace(go.Scatter(
            x=time,
            y=paths[i],
            mode='lines',
            line=dict(color='rgba(0, 210, 255, 0.2)', width=1),
            showlegend=False
        ))
    
    # Add median path
    median_path = np.median(paths, axis=0)
    fig.add_trace(go.Scatter(
        x=time,
        y=median_path,
        mode='lines',
        line=dict(color='#00c853', width=2),
        name='Median'
    ))
    
    # Add initial spot line
    fig.add_hline(y=paths[0, 0], line_dash="dash", line_color="#ff9f1c",
                  annotation_text=f"Spot: {paths[0, 0]:.4f}")
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Time (Years)',
        yaxis_title='Spot Rate',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        hovermode='x unified'
    )
    
    return fig


def create_vol_sensitivity_chart(
    spot: float,
    r_domestic: float,
    r_foreign: float,
    tenors: List[float],
    vol_range: List[float],
    n_paths: int = 1000,
    seed: Optional[int] = None
) -> go.Figure:
    """
    Create chart showing forward points sensitivity to volatility.
    
    Parameters:
    -----------
    spot : float
        Current spot
    r_domestic : float
        Domestic rate
    r_foreign : float
        Foreign rate
    tenors : list
        List of tenors
    vol_range : list
        Range of volatilities to test
    n_paths : int
        Number of paths per scenario
    seed : int, optional
        Random seed
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    fig = go.Figure()

    colors = ['#00d2ff', '#ff9f1c', '#00c853', '#7c4dff', '#ff1744']

    rng = np.random.default_rng(seed)
    for i, vol in enumerate(vol_range):
        mean_points = []

        for T in tenors:
            fwd = spot * np.exp((r_domestic - r_foreign) * T)
            log_fwd_mean = np.log(fwd) - 0.5 * vol**2 * T
            log_fwd_std = vol * np.sqrt(T)

            log_S_T = rng.normal(log_fwd_mean, log_fwd_std, n_paths)
            S_T = np.exp(log_S_T)
            points = S_T - spot

            mean_points.append(np.mean(points))

        fig.add_trace(go.Scatter(
            x=[str(t) for t in tenors],
            y=mean_points,
            mode='lines+markers',
            name=f'Vol: {vol*100:.0f}%',
            line=dict(color=colors[i % len(colors)], width=2)
        ))
    
    fig.update_layout(
        title="Forward Points vs Volatility",
        template='plotly_dark',
        xaxis_title='Tenor',
        yaxis_title='Mean Forward Points',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1)
    )
    
    return fig


# Main function for dashboard integration
def run_fx_forward_simulation(
    base_ccy: str,
    quote_ccy: str,
    spot: float,
    r_base: float,
    r_quote: float,
    sigma: float,
    tenors: Optional[List[str]] = None,
    n_paths: int = 10000,
    n_steps: int = 252,
    seed: Optional[int] = None
) -> dict:
    """
    Run full FX forward Monte Carlo simulation.
    
    Parameters:
    -----------
    base_ccy : str
        Base currency code (e.g., 'USD')
    quote_ccy : str
        Quote currency code (e.g., 'CNH')
    spot : float
        Current spot rate
    r_base : float
        Base currency rate (annualized)
    r_quote : float
        Quote currency rate (annualized)
    sigma : float
        FX volatility (annualized)
    tenors : list, optional
        List of tenors (default: ['1M', '3M', '6M', '1Y'])
    n_paths : int
        Number of simulation paths
    n_steps : int
        Number of time steps per path
    seed : int, optional
        Random seed
        
    Returns:
    --------
    dict
        Results containing forward distributions and figures
    """
    if tenors is None:
        tenors = ['1M', '3M', '6M', '9M', '1Y']
    
    # Convert tenor strings to years
    tenor_years = []
    tenor_labels = []
    for t in tenors:
        t_upper = t.upper()
        if 'M' in t_upper:
            years = int(t_upper.replace('M', '')) / 12
        elif 'Y' in t_upper:
            years = int(t_upper.replace('Y', ''))
        else:
            years = float(t)
        tenor_years.append(years)
        tenor_labels.append(t)
    
    # Calculate current forward points for each tenor
    current_points = {}
    for i, T in enumerate(tenor_years):
        fwd = spot * np.exp((r_base - r_quote) * T)
        points = (fwd - spot) * 10000
        current_points[tenor_labels[i]] = points
    
    # Simulate forward curve distribution
    forward_dist = simulate_forward_curve(
        spot=spot,
        r_domestic=r_base,
        r_foreign=r_quote,
        sigma=sigma,
        tenors=tenor_years,
        n_paths=n_paths,
        seed=seed
    )
    
    # Compute carry probabilities
    # ``simulate_forward_curve`` keys results by normalized year values
    # (for example ``0.0833Y``), while the UI preserves user-facing labels
    # such as ``1M``.  Pair by insertion order so month labels do not cause a
    # misleading KeyError in the dashboard callback.
    carry_probs = {}
    for tenor, forward_points in zip(tenor_labels, forward_dist.values()):
        carry_probs[tenor] = compute_carry_probability(
            forward_points,
            current_points[tenor]
        )
    
    # Create summary table
    summary_data = []
    for tenor in tenor_labels:
        cp = carry_probs[tenor]
        summary_data.append({
            'Tenor': tenor,
            'Current Points': f"{current_points[tenor]:.0f}",
            'Mean Fwd': f"{cp['mean_forward_points']:.0f}",
            'Std Dev': f"{cp['std_forward_points']:.0f}",
            '5th %ile': f"{cp['percentile_5']:.0f}",
            '95th %ile': f"{cp['percentile_95']:.0f}",
            '+Carry Prob': f"{cp['positive_carry_prob']*100:.1f}%"
        })
    
    summary_df = pd.DataFrame(summary_data)
    
    # Simulate spot paths for visualization
    # Use 1 year horizon for path chart
    paths = simulate_fx_paths(
        spot=spot,
        r_domestic=r_base,
        r_foreign=r_quote,
        sigma=sigma,
        T=1.0,
        n_paths=min(1000, n_paths),
        n_steps=n_steps,
        seed=seed
    )
    
    # Create figures
    fwd_dist_fig = create_forward_distribution_chart(
        forward_dist,
        sum(current_points.values()) / len(current_points),
        f"{base_ccy}/{quote_ccy} Forward Points Distribution"
    )
    
    carry_fig = create_carry_analysis_chart(
        forward_dist,
        current_points,
        "Carry Probability Analysis"
    )
    
    paths_fig = create_spot_paths_chart(
        paths,
        f"{base_ccy}/{quote_ccy} Spot Path Simulation"
    )
    
    vol_sens_fig = create_vol_sensitivity_chart(
        spot=spot,
        r_domestic=r_base,
        r_foreign=r_quote,
        tenors=tenor_years,
        vol_range=[sigma * 0.5, sigma, sigma * 1.5],
        n_paths=n_paths,
        seed=seed
    )
    
    return {
        'base_ccy': base_ccy,
        'quote_ccy': quote_ccy,
        'spot': spot,
        'r_base': r_base,
        'r_quote': r_quote,
        'sigma': sigma,
        'tenors': tenors,
        'n_paths': n_paths,
        'current_points': current_points,
        'forward_dist': forward_dist,
        'carry_probs': carry_probs,
        'summary': summary_df,
        'forward_dist_chart': fwd_dist_fig,
        'carry_chart': carry_fig,
        'paths_chart': paths_fig,
        'vol_sensitivity_chart': vol_sens_fig
    }


if __name__ == "__main__":
    # Test simulation
    result = run_fx_forward_simulation(
        base_ccy='USD',
        quote_ccy='CNH',
        spot=7.25,
        r_base=0.045,  # USD 4.5%
        r_quote=0.018,  # CNH 1.8%
        sigma=0.08,    # 8% vol
        tenors=['1M', '3M', '6M', '1Y'],
        n_paths=5000,
        seed=42
    )
    
    print(f"Pair: {result['base_ccy']}/{result['quote_ccy']}")
    print(f"Spot: {result['spot']}")
    print(f"Vol: {result['sigma']*100}%")
    print(f"\nCurrent Forward Points:")
    for k, v in result['current_points'].items():
        print(f"  {k}: {v:.0f}")
    print(f"\nSummary:")
    print(result['summary'].to_string(index=False))

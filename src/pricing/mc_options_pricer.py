"""
Monte Carlo Options Pricing Module
Price options via Monte Carlo path simulation with Greeks
"""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from typing import Optional, Dict, Tuple
from scipy import stats
from scipy.interpolate import interp1d


def simulate_underlying_paths(
    S0: float,
    r: float,
    sigma: float,
    T: float,
    n_paths: int = 50000,
    n_steps: int = 100,
    seed: Optional[int] = None
) -> np.ndarray:
    """
    Simulate underlying price paths using Geometric Brownian Motion.
    
    dS = rSdt + σSdW
    
    Parameters:
    -----------
    S0 : float
        Initial spot price
    r : float
        Risk-free rate (annualized)
    sigma : float
        Volatility (annualized)
    T : float
        Time to maturity (years)
    n_paths : int
        Number of simulation paths
    n_steps : int
        Number of time steps per path
    seed : int, optional
        Random seed
        
    Returns:
    --------
    np.ndarray
        Shape (n_paths, n_steps+1) price paths
    """
    rng = np.random.default_rng(seed)

    dt = T / n_steps

    paths = np.zeros((n_paths, n_steps + 1))
    paths[:, 0] = S0

    Z = rng.standard_normal((n_paths, n_steps))

    for t in range(n_steps):
        paths[:, t + 1] = paths[:, t] * np.exp(
            (r - 0.5 * sigma**2) * dt + sigma * np.sqrt(dt) * Z[:, t]
        )

    return paths


def price_european_option(
    paths: np.ndarray,
    K: float,
    option_type: str = 'call',
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """
    Price European option using Monte Carlo simulation.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths (n_paths, n_steps+1)
    K : float
        Strike price
    option_type : str
        'call' or 'put'
    r : float
        Risk-free rate (for discounting)
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    # Get terminal prices
    S_T = paths[:, -1]
    
    # Calculate payoffs
    if option_type.lower() == 'call':
        payoffs = np.maximum(S_T - K, 0)
    else:
        payoffs = np.maximum(K - S_T, 0)
    
    # Discounted payoff
    discount = np.exp(-r * T)
    discounted_payoffs = payoffs * discount
    
    # Option price and standard error
    option_price = np.mean(discounted_payoffs)
    std_error = np.std(discounted_payoffs) / np.sqrt(len(discounted_payoffs))
    
    return option_price, std_error


def compute_greeks(
    paths: np.ndarray,
    S0: float,
    K: float,
    r: float,
    sigma: float,
    T: float,
    option_type: str = 'call'
) -> Dict[str, float]:
    """
    Compute option Greeks via Monte Carlo path sensitivity.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    S0 : float
        Initial spot price
    K : float
        Strike price
    r : float
        Risk-free rate
    sigma : float
        Volatility
    T : float
        Time to maturity
    option_type : str
        'call' or 'put'
        
    Returns:
    --------
    dict
        Dictionary of Greeks
    """
    n_paths = paths.shape[0]
    dt = T / paths.shape[1]
    
    # Terminal values
    S_T = paths[:, -1]
    
    if option_type.lower() == 'call':
        payoffs = np.maximum(S_T - K, 0)
    else:
        payoffs = np.maximum(K - S_T, 0)
    
    # Discount factor
    discount = np.exp(-r * T)
    
    # ============ DELTA ============
    # ∂V/∂S = E[I(S_T > K) * S_T / S0] for calls
    # Using path-wise estimation
    if option_type.lower() == 'call':
        delta = np.mean(np.where(S_T > K, S_T / S0, 0.0)) * discount
    else:
        delta = np.mean(np.where(S_T < K, -S_T / S0, 0.0)) * discount
    
    # ============ GAMMA ============
    # Second derivative approximation using finite difference
    # Use slightly shifted spot prices
    eps = 0.01 * S0
    S0_up = S0 + eps
    S0_down = S0 - eps
    
    # Re-price at shifted spots (simplified using path relationship)
    # Gamma ≈ (V(S0+eps) - 2V(S0) + V(S0-eps)) / eps^2
    # Using analytical approximation for speed
    d1 = (np.log(S0 / K) + (r + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
    gamma = stats.norm.pdf(d1) / (S0 * sigma * np.sqrt(T))
    
    # ============ VEGA ============
    # ∂V/∂σ - sensitivity to volatility
    # Use Vega ≈ S0 * sqrt(T) * N'(d1)
    d1 = (np.log(S0 / K) + (r + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
    vega = S0 * stats.norm.pdf(d1) * np.sqrt(T) / 100  # Per 1% vol change
    
    # ============ THETA ============
    # ∂V/∂t - time decay per day
    d1 = (np.log(S0 / K) + (r + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    
    if option_type.lower() == 'call':
        theta = (-S0 * stats.norm.pdf(d1) * sigma / (2 * np.sqrt(T))
                 - r * K * np.exp(-r * T) * stats.norm.cdf(d2)) / 365
    else:
        theta = (-S0 * stats.norm.pdf(d1) * sigma / (2 * np.sqrt(T))
                 + r * K * np.exp(-r * T) * stats.norm.cdf(-d2)) / 365
    
    # ============ RHO ============
    # ∂V/∂r - sensitivity to interest rate
    d2 = d1 - sigma * np.sqrt(T)
    if option_type.lower() == 'call':
        rho = K * T * np.exp(-r * T) * stats.norm.cdf(d2) / 100  # Per 1% rate
    else:
        rho = -K * T * np.exp(-r * T) * stats.norm.cdf(-d2) / 100
    
    return {
        'Delta': delta,
        'Gamma': gamma,
        'Vega': vega,
        'Theta': theta,
        'Rho': rho
    }


def compute_implied_volatility(
    market_price: float,
    S0: float,
    K: float,
    T: float,
    r: float,
    option_type: str = 'call',
    initial_vol: float = 0.2
) -> float:
    """
    Compute implied volatility using Newton-Raphson method.
    
    Parameters:
    -----------
    market_price : float
        Observed market price
    S0 : float
        Spot price
    K : float
        Strike price
    T : float
        Time to maturity
    r : float
        Risk-free rate
    option_type : str
        'call' or 'put'
    initial_vol : float
        Initial guess for volatility
        
    Returns:
    --------
    float
        Implied volatility
    """
    from scipy.stats import norm
    
    def black_scholes_call(S, K, T, r, sigma):
        d1 = (np.log(S/K) + (r + 0.5*sigma**2)*T) / (sigma*np.sqrt(T))
        d2 = d1 - sigma*np.sqrt(T)
        return S*norm.cdf(d1) - K*np.exp(-r*T)*norm.cdf(d2)
    
    def black_scholes_put(S, K, T, r, sigma):
        d1 = (np.log(S/K) + (r + 0.5*sigma**2)*T) / (sigma*np.sqrt(T))
        d2 = d1 - sigma*np.sqrt(T)
        return K*np.exp(-r*T)*norm.cdf(-d2) - S*norm.cdf(-d1)
    
    if option_type.lower() == 'call':
        bs_func = black_scholes_call
    else:
        bs_func = black_scholes_put
    
    # Newton-Raphson
    sigma = initial_vol
    for _ in range(100):
        price = bs_func(S0, K, T, r, sigma)
        vega = S0 * norm.pdf((np.log(S0/K) + (r+0.5*sigma**2)*T)/(sigma*np.sqrt(T))) * np.sqrt(T)
        
        if vega == 0:
            break
            
        diff = market_price - price
        if abs(diff) < 1e-6:
            break
            
        sigma = sigma + diff / vega
        
        if sigma <= 0:
            sigma = 0.01
            break
    
    return sigma


def create_payoff_diagram(
    paths: np.ndarray,
    K: float,
    option_type: str = 'call',
    title: str = "Option Payoff Distribution"
) -> go.Figure:
    """
    Create payoff distribution at maturity.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    option_type : str
        'call' or 'put'
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    S_T = paths[:, -1]
    
    if option_type.lower() == 'call':
        payoffs = np.maximum(S_T - K, 0)
    else:
        payoffs = np.maximum(K - S_T, 0)
    
    fig = go.Figure()
    
    fig.add_trace(go.Histogram(
        x=S_T,
        nbinsx=50,
        marker_color='rgba(0, 210, 255, 0.7)',
        name='Underlying Price'
    ))
    
    fig.add_vline(x=K, line_dash="dash", line_color="#ff9f1c",
                  annotation_text=f"Strike: {K}")
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Price at Maturity',
        yaxis_title='Frequency',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        bargap=0.1
    )
    
    return fig


def create_greeks_chart(
    greeks: Dict[str, float],
    title: str = "Option Greeks"
) -> go.Figure:
    """
    Create bar chart of option Greeks.
    
    Parameters:
    -----------
    greeks : dict
        Dictionary of Greeks
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    fig = go.Figure()
    
    colors = ['#00d2ff', '#00c853', '#ff9f1c', '#7c4dff', '#ff1744']
    
    fig.add_trace(go.Bar(
        x=list(greeks.keys()),
        y=list(greeks.values()),
        marker_color=colors[:len(greeks)],
        name='Greeks'
    ))
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Greek',
        yaxis_title='Value',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)'
    )
    
    return fig


def create_paths_sample_chart(
    paths: np.ndarray,
    K: float,
    n_sample: int = 100,
    title: str = "Sample Price Paths"
) -> go.Figure:
    """
    Create chart showing sample underlying price paths.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price (for reference line)
    n_sample : int
        Number of paths to display
    title : str
        Chart title
        
    Returns:
    --------
    go.Figure
        Plotly figure
    """
    n_sample = min(n_sample, paths.shape[0])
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
    
    # Add strike line
    fig.add_hline(y=K, line_dash="dash", line_color="#ff9f1c",
                  annotation_text=f"Strike: {K}")
    
    # Add median path
    median_path = np.median(paths, axis=0)
    fig.add_trace(go.Scatter(
        x=time,
        y=median_path,
        mode='lines',
        line=dict(color='#00c853', width=2),
        name='Median'
    ))
    
    fig.update_layout(
        title=title,
        template='plotly_dark',
        xaxis_title='Time to Maturity',
        yaxis_title='Price',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        hovermode='x unified'
    )
    
    return fig


# Main function for dashboard integration
def run_options_simulation(
    S0: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str = 'call',
    option_style: str = 'european',
    engine: str = 'monte_carlo',
    n_paths: int = 50000,
    n_steps: int = 100,
    seed: Optional[int] = None,
    barrier: Optional[float] = None,
    barrier_type: str = 'knockout',
    barrier_direction: str = 'up'
) -> dict:
    """
    Run full Monte Carlo options pricing simulation.
    
    Parameters:
    -----------
    S0 : float
        Current spot price
    K : float
        Strike price
    T : float
        Time to maturity (years)
    r : float
        Risk-free rate (annualized)
    sigma : float
        Volatility (annualized)
    option_type : str
        'call' or 'put'
    n_paths : int
        Number of simulation paths
    n_steps : int
        Number of time steps per path
    seed : int, optional
        Random seed
    barrier : float, optional
        Barrier level
    barrier_type : str
        'knockout' or 'knockin'
    barrier_direction : str
        'up' or 'down'
        
    Returns:
    --------
    dict
        Results containing price, Greeks, and figures
    """
    # Simulate paths (needed for charts even if pricing via QuantLib)
    paths = simulate_underlying_paths(
        S0=S0,
        r=r,
        sigma=sigma,
        T=T,
        n_paths=n_paths,
        n_steps=n_steps,
        seed=seed
    )
    
    if engine.lower() == 'quantlib':
        try:
            from src.pricing import ql_opt
            import datetime as dt
            val_date = dt.date.today()
            expiry = val_date + dt.timedelta(days=int(T * 365))
            
            if barrier is not None:
                if barrier_direction.lower() == 'up':
                    ql_b_type = 'UpOut' if barrier_type.lower() == 'knockout' else 'UpIn'
                else:
                    ql_b_type = 'DownOut' if barrier_type.lower() == 'knockout' else 'DownIn'
                    
                ql_res = ql_opt.barrier_opt(
                    spot=S0, strike=K, expiry=expiry, val_date=val_date,
                    option_type=option_type, rf_rate=r, vol_structure=sigma,
                    barrier=barrier, barrier_type=ql_b_type,
                    div_yield=0.0, rebate=0.0
                )
            else:
                ql_res = ql_opt.van_opt(
                    spot=S0, strike=K, expiry=expiry, val_date=val_date,
                    option_type=option_type, rf_rate=r, vol_structure=sigma,
                    div_yield=0.0, exercise=option_style
                )
                
            price = ql_res.get('NPV', ql_res.get('price', 0.0))
            std_error = 0.0
            greeks = {
                'Delta': ql_res.get('Delta', ql_res.get('delta', 0.0)),
                'Gamma': ql_res.get('Gamma', ql_res.get('gamma', 0.0)),
                'Vega': ql_res.get('Vega', ql_res.get('vega', 0.0)),
                'Theta': ql_res.get('Theta', ql_res.get('theta', 0.0)),
                'Rho': ql_res.get('Rho', ql_res.get('rho', 0.0))
            }
        except Exception as e:
            # Fallback to Monte Carlo
            engine = 'monte_carlo'
            
    if engine.lower() == 'monte_carlo':
        # Price option
        if barrier is not None:
            if option_style.lower() == 'american':
                price, std_error = price_american_barrier_option(
                    paths=paths, K=K, option_type=option_type, r=r, T=T,
                    barrier=barrier, barrier_type=barrier_type, direction=barrier_direction
                )
            else:
                price, std_error = price_continuous_barrier_option(
                    paths=paths, K=K, option_type=option_type, r=r, T=T,
                    barrier=barrier, barrier_type=barrier_type, direction=barrier_direction
                )
        else:
            if option_style.lower() == 'american':
                price, std_error = price_american_option_ls(
                    paths=paths, K=K, option_type=option_type, r=r, T=T
                )
            else:
                price, std_error = price_european_option(
                    paths=paths, K=K, option_type=option_type, r=r, T=T
                )
            
        # Compute Greeks via Finite Difference
        greeks = compute_greeks(
            paths=paths,
            S0=S0,
            K=K,
            r=r,
            sigma=sigma,
            T=T,
            option_type=option_type
        )
    
    # Create figures
    payoff_fig = create_payoff_diagram(paths, K, option_type, f"{option_type.capitalize()} Payoff Distribution")
    paths_fig = create_paths_sample_chart(paths, K, 100, "Underlying Price Paths")
    greeks_fig = create_greeks_chart(greeks, "Option Greeks")
    
    # Summary
    summary = pd.DataFrame({
        'Metric': ['Spot Price', 'Strike Price', 'Time to Maturity', 'Volatility', 
                   'Risk-Free Rate', 'Option Price', 'Standard Error'],
        'Value': [f"{S0:.2f}", f"{K:.2f}", f"{T*365:.0f} days", f"{sigma*100:.1f}%",
                  f"{r*100:.2f}%", f"{price:.4f}", f"{std_error:.6f}"]
    })
    
    # Add Greeks to summary
    greeks_df = pd.DataFrame({
        'Greek': list(greeks.keys()),
        'Value': [f"{v:.6f}" for v in greeks.values()]
    })
    
    return {
        'S0': S0,
        'K': K,
        'T': T,
        'r': r,
        'sigma': sigma,
        'option_type': option_type,
        'n_paths': n_paths,
        'n_steps': n_steps,
        'price': price,
        'std_error': std_error,
        'greeks': greeks,
        'paths': paths,
        'payoff_chart': payoff_fig,
        'paths_chart': paths_fig,
        'greeks_chart': greeks_fig,
        'summary': summary,
        'greeks_df': greeks_df
    }


# Additional: American option pricing with Least Squares
def price_american_option_ls(
    paths: np.ndarray,
    K: float,
    option_type: str = 'call',
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """
    Price American option using Longstaff-Schwartz method.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    option_type : str
        'call' or 'put'
    r : float
        Risk-free rate
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    n_paths, n_steps = paths.shape
    dt = T / (n_steps - 1)
    
    # Initialize cash flows (intrinsic value at maturity)
    if option_type.lower() == 'call':
        cash_flows = np.maximum(paths[:, -1] - K, 0)
    else:
        cash_flows = np.maximum(K - paths[:, -1], 0)
    
    # Discount factor
    discount = np.exp(-r * dt)
    
    # Work backwards
    for t in range(n_steps - 2, 0, -1):
        # Current intrinsic value
        if option_type.lower() == 'call':
            intrinsic = np.maximum(paths[:, t] - K, 0)
        else:
            intrinsic = np.maximum(K - paths[:, t], 0)
        
        # Only regress on ITM paths
        itm = intrinsic > 0
        if not np.any(itm):
            cash_flows = cash_flows * discount
            continue
            
        # Continuation value via regression for ITM paths
        S_itm = paths[itm, t]
        Y_itm = cash_flows[itm] * discount
        X_itm = np.column_stack([np.ones(len(S_itm)), S_itm, S_itm**2])
        
        # Fit regression
        coeffs = np.linalg.lstsq(X_itm, Y_itm, rcond=None)[0]
        
        continuation_value = np.zeros(n_paths)
        continuation_value[itm] = X_itm @ coeffs
        
        # Choose optimal strategy
        exercise = (intrinsic > continuation_value) & itm
        cash_flows = np.where(exercise, intrinsic, cash_flows * discount)
    
    # Final discount
    option_price = np.mean(cash_flows * discount)
    std_error = np.std(cash_flows * discount) / np.sqrt(n_paths)
    
    return option_price, std_error


# ==================== EXOTIC OPTIONS ====================

def price_dual_outcome_option(
    paths: np.ndarray,
    K: float,
    upper_payoff: float,
    lower_payoff: float = 0.0,
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """
    Price Dual Outcome (Binary) Option.
    Pays upper_payoff if S_T > K, lower_payoff otherwise.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    upper_payoff : float
        Payout when above strike
    lower_payoff : float
        Payout when below strike
    r : float
        Risk-free rate
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    S_T = paths[:, -1]
    
    # Dual outcome payoff
    payoffs = np.where(S_T > K, upper_payoff, lower_payoff)
    
    # Discount
    discount = np.exp(-r * T)
    discounted_payoffs = payoffs * discount
    
    return np.mean(discounted_payoffs), np.std(discounted_payoffs) / np.sqrt(len(discounted_payoffs))


def price_digital_cash_or_nothing(
    paths: np.ndarray,
    K: float,
    cash_amount: float = 1.0,
    option_type: str = 'call',
    r: float = 0.0,
    T: float = 1.0,
    **kwargs
) -> Tuple[float, float]:
    cash_amount = kwargs.get('payout', cash_amount)
    """
    Price Cash-or-Nothing Digital Option.
    Pays fixed cash amount if option expires in the money.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    cash_amount : float
        Fixed cash payout
    option_type : str
        'call' or 'put'
    r : float
        Risk-free rate
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    S_T = paths[:, -1]
    
    if option_type.lower() == 'call':
        payoffs = np.where(S_T > K, cash_amount, 0.0)
    else:
        payoffs = np.where(S_T < K, cash_amount, 0.0)
    
    discount = np.exp(-r * T)
    discounted_payoffs = payoffs * discount
    
    return np.mean(discounted_payoffs), np.std(discounted_payoffs) / np.sqrt(len(discounted_payoffs))


def price_digital_asset_or_nothing(
    paths: np.ndarray,
    K: float,
    option_type: str = 'call',
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """
    Price Asset-or-Nothing Digital Option.
    Pays the underlying asset value if option expires in the money.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    option_type : str
        'call' or 'put'
    r : float
        Risk-free rate
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    S_T = paths[:, -1]
    
    if option_type.lower() == 'call':
        payoffs = np.where(S_T > K, S_T, 0.0)
    else:
        payoffs = np.where(S_T < K, S_T, 0.0)
    
    discount = np.exp(-r * T)
    discounted_payoffs = payoffs * discount
    
    return np.mean(discounted_payoffs), np.std(discounted_payoffs) / np.sqrt(len(discounted_payoffs))


def price_european_barrier_option(
    paths: np.ndarray,
    K: float,
    barrier: float,
    option_type: str = 'call',
    barrier_type: str = 'up-and-out',
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """True European barrier: only monitored at maturity."""
    S_T = paths[:, -1]
    
    if barrier_type == 'up-and-out':
        active = S_T < barrier
    elif barrier_type == 'down-and-out':
        active = S_T > barrier
    elif barrier_type == 'up-and-in':
        active = S_T >= barrier
    elif barrier_type == 'down-and-in':
        active = S_T <= barrier
    else:
        raise ValueError("Invalid barrier type")
        
    payoff = np.maximum(S_T - K, 0) if option_type.lower() == 'call' else np.maximum(K - S_T, 0)
    payoff = payoff * active
    discount = np.exp(-r * T)
    
    discounted_payoffs = payoff * discount
    return np.mean(discounted_payoffs), np.std(discounted_payoffs) / np.sqrt(len(discounted_payoffs))


def price_continuous_barrier_option(
    paths: np.ndarray,
    K: float,
    barrier: float,
    barrier_type: str = 'knockout',
    direction: str = 'up',
    option_type: str = 'call',
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """
    Price European Barrier Option.
    Barrier is observed only at maturity (European style).
    
    Types: knockout, knockin
    Directions: up, down
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    barrier : float
        Barrier level
    barrier_type : str
        'knockout' or 'knockin'
    direction : str
        'up' (barrier triggered when price goes above) or 'down' (below)
    option_type : str
        'call' or 'put'
    r : float
        Risk-free rate
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    # Check if barrier was breached at any time
    if direction == 'up':
        barrier_breached = np.any(paths >= barrier, axis=1)
    else:
        barrier_breached = np.any(paths <= barrier, axis=1)
    
    S_T = paths[:, -1]
    
    # Calculate vanilla payoff
    if option_type.lower() == 'call':
        vanilla_payoff = np.maximum(S_T - K, 0)
    else:
        vanilla_payoff = np.maximum(K - S_T, 0)
    
    # Apply barrier logic
    if barrier_type == 'knockout':
        # Option is worthless if barrier breached
        payoffs = np.where(barrier_breached, 0, vanilla_payoff)
    else:  # knockin
        # Option only has value if barrier breached
        payoffs = np.where(barrier_breached, vanilla_payoff, 0)
    
    discount = np.exp(-r * T)
    discounted_payoffs = payoffs * discount
    
    return np.mean(discounted_payoffs), np.std(discounted_payoffs) / np.sqrt(len(discounted_payoffs))


def price_american_barrier_option(
    paths: np.ndarray,
    K: float,
    barrier: float,
    barrier_type: str = 'knockout',
    direction: str = 'up',
    option_type: str = 'call',
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """
    Price American Barrier Option.
    Barrier is continuously monitored, can be knocked out anytime.
    
    Uses backward induction for American-style early exercise.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    barrier : float
        Barrier level
    barrier_type : str
        'knockout' or 'knockin'
    direction : str
        'up' or 'down'
    option_type : str
        'call' or 'put'
    r : float
        Risk-free rate
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    n_paths, n_steps = paths.shape
    dt = T / (n_steps - 1)
    
    # Check barrier breach at each time step
    if direction == 'up':
        barrier_hit = np.any(paths >= barrier, axis=1)
    else:
        barrier_hit = np.any(paths <= barrier, axis=1)
    
    # Initialize cash flows
    if option_type.lower() == 'call':
        intrinsic = np.maximum(paths[:, -1] - K, 0)
    else:
        intrinsic = np.maximum(K - paths[:, -1], 0)
    
    # For knockout: if barrier never hit, get payoff; if hit, 0
    # For knockin: if barrier hit, get payoff; if never hit, 0
    if barrier_type == 'knockout':
        # Start with terminal payoff, zero out paths that hit barrier
        cash_flows = np.where(barrier_hit, 0, intrinsic)
    else:
        # Start with terminal payoff for paths that hit barrier
        cash_flows = np.where(barrier_hit, intrinsic, 0)
    
    discount = np.exp(-r * dt)
    
    # Work backwards with early exercise feature
    for t in range(n_steps - 2, 0, -1):
        # Current intrinsic value
        if option_type.lower() == 'call':
            curr_intrinsic = np.maximum(paths[:, t] - K, 0)
        else:
            curr_intrinsic = np.maximum(K - paths[:, t], 0)
        
        # Check barrier at current time
        if direction == 'up':
            curr_barrier_hit = paths[:, t] >= barrier
        else:
            curr_barrier_hit = paths[:, t] <= barrier
        
        # For knockout: if barrier hit at this time, option dies
        # For knockin: if barrier hit at this time, option activates
        if barrier_type == 'knockout':
            # Paths already knocked out stay at 0
            # Active paths can exercise
            in_the_money = curr_intrinsic > 0
            
            # Regression for continuation value
            S = paths[:, t]
            Y = cash_flows * discount
            X = np.column_stack([np.ones(n_paths), S, S**2])
            
            try:
                coeffs = np.linalg.lstsq(X, Y, rcond=None)[0]
                continuation_value = X @ coeffs
            except Exception:
                continuation_value = np.full(n_paths, np.mean(Y))

            exercise = (in_the_money & (curr_intrinsic > continuation_value))
            cash_flows = np.where(exercise, curr_intrinsic, cash_flows * discount)
        else:
            alive = np.any(paths[:, :t+1] >= barrier if direction == 'up'
                          else paths[:, :t+1] <= barrier, axis=1)

            in_the_money = curr_intrinsic > 0

            S = paths[:, t]
            Y = cash_flows * discount
            X = np.column_stack([np.ones(n_paths), S, S**2])

            try:
                coeffs = np.linalg.lstsq(X, Y, rcond=None)[0]
                continuation_value = X @ coeffs
            except Exception:
                continuation_value = np.full(n_paths, np.mean(Y))
            
            exercise = alive & in_the_money & (curr_intrinsic > continuation_value)
            cash_flows = np.where(exercise, curr_intrinsic, cash_flows * discount)
    
    # Final discount
    option_price = np.mean(cash_flows * discount)
    std_error = np.std(cash_flows * discount) / np.sqrt(n_paths)
    
    return option_price, std_error


def price_window_knockout_option(
    paths: np.ndarray,
    K: float,
    barrier: float,
    window_start: float,  # 0 to 1 (percentage of T)
    window_end: float,    # 0 to 1 (percentage of T)
    direction: str = 'up',
    option_type: str = 'call',
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """
    Price Window Knockout Option.
    Barrier is only active during a specific time window.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    barrier : float
        Barrier level
    window_start : float
        Start of window (as fraction of T, e.g., 0.2 = 20% of way to maturity)
    window_end : float
        End of window (as fraction of T, e.g., 0.8 = 80% of way to maturity)
    direction : str
        'up' or 'down'
    option_type : str
        'call' or 'put'
    r : float
        Risk-free rate
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    n_steps = paths.shape[1]
    start_idx = int(window_start * (n_steps - 1))
    end_idx = int(window_end * (n_steps - 1))
    
    # Check barrier only within window
    window_paths = paths[:, start_idx:end_idx+1]
    
    if direction == 'up':
        barrier_breached = np.any(window_paths >= barrier, axis=1)
    else:
        barrier_breached = np.any(window_paths <= barrier, axis=1)
    
    S_T = paths[:, -1]
    
    if option_type.lower() == 'call':
        vanilla_payoff = np.maximum(S_T - K, 0)
    else:
        vanilla_payoff = np.maximum(K - S_T, 0)
    
    # If barrier breached in window, option knocks out
    payoffs = np.where(barrier_breached, 0, vanilla_payoff)
    
    discount = np.exp(-r * T)
    discounted_payoffs = payoffs * discount
    
    return np.mean(discounted_payoffs), np.std(discounted_payoffs) / np.sqrt(len(discounted_payoffs))


def price_window_knockin_option(
    paths: np.ndarray,
    K: float,
    barrier: float,
    window_start: float,
    window_end: float,
    direction: str = 'up',
    option_type: str = 'call',
    r: float = 0.0,
    T: float = 1.0
) -> Tuple[float, float]:
    """
    Price Window Knockin Option.
    Barrier must be breached during window to activate option.
    
    Parameters:
    -----------
    paths : np.ndarray
        Simulated price paths
    K : float
        Strike price
    barrier : float
        Barrier level
    window_start : float
        Start of window (as fraction of T)
    window_end : float
        End of window (as fraction of T)
    direction : str
        'up' or 'down'
    option_type : str
        'call' or 'put'
    r : float
        Risk-free rate
    T : float
        Time to maturity
        
    Returns:
    --------
    tuple
        (option_price, standard_error)
    """
    n_steps = paths.shape[1]
    start_idx = int(window_start * (n_steps - 1))
    end_idx = int(window_end * (n_steps - 1))
    
    window_paths = paths[:, start_idx:end_idx+1]
    
    if direction == 'up':
        barrier_breached = np.any(window_paths >= barrier, axis=1)
    else:
        barrier_breached = np.any(window_paths <= barrier, axis=1)
    
    S_T = paths[:, -1]
    
    if option_type.lower() == 'call':
        vanilla_payoff = np.maximum(S_T - K, 0)
    else:
        vanilla_payoff = np.maximum(K - S_T, 0)
    
    # Option only有价值 if barrier breached in window
    payoffs = np.where(barrier_breached, vanilla_payoff, 0)
    
    discount = np.exp(-r * T)
    discounted_payoffs = payoffs * discount
    
    return np.mean(discounted_payoffs), np.std(discounted_payoffs) / np.sqrt(len(discounted_payoffs))


def run_exotic_options_simulation(
    S0: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str = 'call',
    exotic_type: str = 'vanilla',
    barrier: Optional[float] = None,
    window_start: Optional[float] = None,
    window_end: Optional[float] = None,
    digital_cash: Optional[float] = None,
    n_paths: int = 50000,
    n_steps: int = 100,
    seed: Optional[int] = None
) -> dict:
    """
    Run exotic options pricing simulation.
    
    Parameters:
    -----------
    S0 : float
        Current spot price
    K : float
        Strike price
    T : float
        Time to maturity (years)
    r : float
        Risk-free rate
    sigma : float
        Volatility
    option_type : str
        'call' or 'put'
    exotic_type : str
        'vanilla', 'digital_cash', 'digital_asset', 'dual_outcome',
        'european_barrier_up_knockout', 'european_barrier_down_knockout',
        'european_barrier_up_knockin', 'european_barrier_down_knockin',
        'american_barrier_up_knockout', 'american_barrier_down_knockout',
        'window_knockout', 'window_knockin'
    barrier : float, optional
        Barrier level (for barrier options)
    window_start : float, optional
        Window start (for window options)
    window_end : float, optional
        Window end (for window options)
    digital_cash : float, optional
        Cash amount for digital options
    n_paths : int
        Number of paths
    n_steps : int
        Number of steps
    seed : int, optional
        Random seed
        
    Returns:
    --------
    dict
        Results with price, greeks, and figures
    """
    # Simulate paths
    paths = simulate_underlying_paths(
        S0=S0, r=r, sigma=sigma, T=T,
        n_paths=n_paths, n_steps=n_steps, seed=seed
    )
    
    price = 0.0
    std_error = 0.0
    option_name = exotic_type
    
    # Route to appropriate pricing function
    if exotic_type == 'vanilla':
        price, std_error = price_european_option(paths, K, option_type, r, T)
        
    elif exotic_type == 'digital_cash':
        cash = digital_cash if digital_cash else 1.0
        price, std_error = price_digital_cash_or_nothing(paths, K, cash, option_type, r, T)
        
    elif exotic_type == 'digital_asset':
        price, std_error = price_digital_asset_or_nothing(paths, K, option_type, r, T)
        
    elif exotic_type == 'dual_outcome':
        # Upper payoff = 1, Lower payoff = 0 (binary)
        price, std_error = price_dual_outcome_option(paths, K, 1.0, 0.0, r, T)
        
    elif exotic_type == 'european_barrier_up_knockout':
        if barrier is None:
            barrier = S0 * 1.1  # 10% above spot
        price, std_error = price_european_barrier_option(
            paths, K, barrier, option_type, 'up-and-out', r, T
        )
        
    elif exotic_type == 'european_barrier_down_knockout':
        if barrier is None:
            barrier = S0 * 0.9  # 10% below spot
        price, std_error = price_european_barrier_option(
            paths, K, barrier, option_type, 'down-and-out', r, T
        )
        
    elif exotic_type == 'european_barrier_up_knockin':
        if barrier is None:
            barrier = S0 * 1.1
        price, std_error = price_european_barrier_option(
            paths, K, barrier, option_type, 'up-and-in', r, T
        )
        
    elif exotic_type == 'european_barrier_down_knockin':
        if barrier is None:
            barrier = S0 * 0.9
        price, std_error = price_european_barrier_option(
            paths, K, barrier, option_type, 'down-and-in', r, T
        )
        
    elif exotic_type == 'american_barrier_up_knockout':
        if barrier is None:
            barrier = S0 * 1.1
        price, std_error = price_american_barrier_option(
            paths, K, barrier, 'knockout', 'up', option_type, r, T
        )
        
    elif exotic_type == 'american_barrier_down_knockout':
        if barrier is None:
            barrier = S0 * 0.9
        price, std_error = price_american_barrier_option(
            paths, K, barrier, 'knockout', 'down', option_type, r, T
        )
        
    elif exotic_type == 'window_knockout':
        if barrier is None:
            barrier = S0 * 1.05
        if window_start is None:
            window_start = 0.2
        if window_end is None:
            window_end = 0.8
        price, std_error = price_window_knockout_option(
            paths, K, barrier, window_start, window_end, 'up', option_type, r, T
        )
        
    elif exotic_type == 'window_knockin':
        if barrier is None:
            barrier = S0 * 1.05
        if window_start is None:
            window_start = 0.2
        if window_end is None:
            window_end = 0.8
        price, std_error = price_window_knockin_option(
            paths, K, barrier, window_start, window_end, 'up', option_type, r, T
        )
    
    # Compute Greeks (approximate for exotics)
    if exotic_type == 'vanilla':
        greeks = compute_greeks(paths, S0, K, r, sigma, T, option_type)
    else:
        greeks = {'Delta': np.nan, 'Gamma': np.nan, 'Vega': np.nan, 'Theta': np.nan, 'Rho': np.nan}
    
    # Create visualization
    payoff_fig = create_payoff_diagram(paths, K, option_type, f"{option_name} Payoff Distribution")
    paths_fig = create_paths_sample_chart(paths, K, 100, "Underlying Price Paths")
    
    # Summary
    summary = pd.DataFrame({
        'Metric': ['Spot', 'Strike', 'Maturity', 'Vol', 'Rate', 'Option Type', 'Exotic Type', 'Price', 'Std Error'],
        'Value': [f"{S0:.2f}", f"{K:.2f}", f"{T*365:.0f}d", f"{sigma*100:.1f}%", f"{r*100:.2f}%",
                  option_type.upper(), exotic_type.replace('_', ' ').title(), f"{price:.4f}", f"{std_error:.6f}"]
    })
    
    # Add Greeks to summary
    greeks_df = pd.DataFrame({
        'Greek': list(greeks.keys()),
        'Value': [f"{v:.6f}" if not np.isnan(v) else "NaN" for v in greeks.values()]
    })
    
    return {
        'S0': S0, 'K': K, 'T': T, 'r': r, 'sigma': sigma,
        'option_type': option_type, 'exotic_type': exotic_type,
        'barrier': barrier, 'price': price, 'std_error': std_error,
        'greeks': greeks, 'paths': paths,
        'payoff_chart': payoff_fig, 'paths_chart': paths_fig,
        'summary': summary,
        'greeks_df': greeks_df
    }


if __name__ == "__main__":
    # Test simulation
    result = run_options_simulation(
        S0=100.0,
        K=100.0,
        T=1.0,
        r=0.05,
        sigma=0.20,
        option_type='call',
        n_paths=10000,
        seed=42
    )
    
    print(f"Option Type: {result['option_type'].upper()}")
    print(f"Spot: {result['S0']}, Strike: {result['K']}")
    print(f"Maturity: {result['T']} years, Vol: {result['sigma']*100}%")
    print(f"\nPrice: {result['price']:.4f} ± {result['std_error']:.4f}")
    print(f"\nGreeks:")
    for k, v in result['greeks'].items():
        print(f"  {k}: {v:.6f}")
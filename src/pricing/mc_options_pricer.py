"""
Monte Carlo Options Pricing Module
Price options via Monte Carlo path simulation with Greeks
"""

import datetime as dt
import logging
import math
import time
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from typing import Any, Optional, Dict, Tuple
from scipy import stats
from scipy.interpolate import interp1d

from src.pricing.valuation_result import (
    ValuationResult,
    ValuationStatus,
    audit_valuation_result,
    compute_inputs_hash,
    make_error_result,
)

logger = logging.getLogger(__name__)


def simulate_underlying_paths(
    S0: float,
    r: float,
    sigma: float,
    T: float,
    n_paths: int = 50000,
    n_steps: int = 100,
    seed: Optional[int] = None,
    *,
    q: float = 0.0,
    antithetic: bool = False,
) -> np.ndarray:
    """Simulate GBM price paths under risk-neutral drift (r - q)."""
    rng = np.random.default_rng(seed)
    n_paths_i = int(n_paths)
    n_steps_i = max(int(n_steps), 1)
    dt_step = float(T) / n_steps_i
    if antithetic:
        half = (n_paths_i + 1) // 2
        z_half = rng.standard_normal((half, n_steps_i))
        z = np.concatenate([z_half, -z_half], axis=0)[:n_paths_i]
    else:
        z = rng.standard_normal((n_paths_i, n_steps_i))
    drift = (float(r) - float(q) - 0.5 * float(sigma) ** 2) * dt_step
    vol_step = float(sigma) * math.sqrt(max(dt_step, 0.0))
    paths = np.empty((n_paths_i, n_steps_i + 1), dtype=float)
    paths[:, 0] = float(S0)
    paths[:, 1:] = float(S0) * np.exp(np.cumsum(drift + vol_step * z, axis=1))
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


def _reconstruct_terminal_z(
    paths: np.ndarray, S0: float, r: float, q: float, sigma: float, T: float
) -> np.ndarray:
    """Recover standardized terminal Brownian shock Z_T from simulated paths."""
    vol_sqrt_t = max(float(sigma) * math.sqrt(max(float(T), 1e-12)), 1e-12)
    drift_t = (float(r) - float(q) - 0.5 * float(sigma) ** 2) * float(T)
    ratio = np.maximum(paths[:, -1], 1e-12) / max(float(S0), 1e-12)
    return (np.log(ratio) - drift_t) / vol_sqrt_t


def _mc_price_and_delta_from_z(
    S0: float,
    K: float,
    r: float,
    q: float,
    sigma: float,
    T: float,
    z_t: np.ndarray,
    is_call: bool,
) -> Tuple[float, float]:
    """Evaluate discounted European MC price and pathwise delta from terminal Z_T."""
    t_safe = max(float(T), 1e-12)
    s_t = float(S0) * np.exp(
        (float(r) - float(q) - 0.5 * float(sigma) ** 2) * t_safe
        + float(sigma) * math.sqrt(t_safe) * z_t
    )
    disc = math.exp(-float(r) * t_safe)
    if is_call:
        payoff = np.maximum(s_t - float(K), 0.0)
        pw_delta = np.where(s_t > float(K), s_t / float(S0), 0.0)
    else:
        payoff = np.maximum(float(K) - s_t, 0.0)
        pw_delta = np.where(s_t < float(K), -s_t / float(S0), 0.0)
    return float(np.mean(payoff) * disc), float(np.mean(pw_delta) * disc)


def compute_greeks(
    paths: np.ndarray,
    S0: float,
    K: float,
    r: float,
    sigma: float,
    T: float,
    option_type: str = "call",
    *,
    q: float = 0.0,
) -> Dict[str, float]:
    """Compute pathwise Delta/Gamma and CRN Vega/Theta/Rho honoring yield q."""
    _ = float(T) / max(paths.shape[1] - 1, 1)
    is_call = option_type.lower() == "call"
    z_t = _reconstruct_terminal_z(paths, S0, r, q, sigma, T)
    _, delta = _mc_price_and_delta_from_z(S0, K, r, q, sigma, T, z_t, is_call)
    h_s = max(0.01 * float(S0), 1e-4)
    s_up, s_dn = float(S0) + h_s, max(float(S0) - h_s, 1e-6)
    _, d_up = _mc_price_and_delta_from_z(s_up, K, r, q, sigma, T, z_t, is_call)
    _, d_dn = _mc_price_and_delta_from_z(s_dn, K, r, q, sigma, T, z_t, is_call)
    gamma = (d_up - d_dn) / (s_up - s_dn)

    h_v = max(min(0.005, 0.1 * float(sigma)), 1e-4)
    v_up, v_dn = float(sigma) + h_v, max(float(sigma) - h_v, 1e-4)
    p_vu, _ = _mc_price_and_delta_from_z(S0, K, r, q, v_up, T, z_t, is_call)
    p_vd, _ = _mc_price_and_delta_from_z(S0, K, r, q, v_dn, T, z_t, is_call)
    vega = (p_vu - p_vd) / (v_up - v_dn) / 100.0

    h_t = max(1e-4, min(1.0 / 365.0, 0.25 * float(T)))
    t_up, t_dn = float(T) + h_t, max(float(T) - h_t, 1e-6)
    p_tu, _ = _mc_price_and_delta_from_z(S0, K, r, q, sigma, t_up, z_t, is_call)
    p_td, _ = _mc_price_and_delta_from_z(S0, K, r, q, sigma, t_dn, z_t, is_call)
    theta = -((p_tu - p_td) / (t_up - t_dn)) / 365.0

    h_r = 0.0005
    p_ru, _ = _mc_price_and_delta_from_z(S0, K, r + h_r, q, sigma, T, z_t, is_call)
    p_rd, _ = _mc_price_and_delta_from_z(S0, K, r - h_r, q, sigma, T, z_t, is_call)
    rho = ((p_ru - p_rd) / (2.0 * h_r)) / 100.0
    return {"Delta": delta, "Gamma": gamma, "Vega": vega, "Theta": theta, "Rho": rho}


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


def _run_ql_option_quote(
    S0: float, K: float, T: float, r: float, q: float, sigma: float,
    option_type: str, option_style: str, barrier: Optional[float],
    barrier_type: str, barrier_direction: str, val_date: Optional[dt.date] = None,
) -> Optional[Tuple[float, float, Dict[str, float]]]:
    """Price vanilla or barrier option via QuantLib, returning (price, 0.0, greeks)."""
    from src.pricing.ql_opt import ql_opt

    if barrier is not None and option_style.lower() == "american":
        raise ValueError(
            "QuantLib analytic barrier engine supports European barriers only; "
            "use engine='monte_carlo' for American barrier options."
        )
    as_of = val_date or dt.date.today()
    expiry = as_of + dt.timedelta(days=max(int(round(float(T) * 365.0)), 1))
    if barrier is not None:
        is_up = barrier_direction.lower() == "up"
        is_ko = barrier_type.lower() == "knockout"
        ql_b = ("UpOut" if is_ko else "UpIn") if is_up else ("DownOut" if is_ko else "DownIn")
        ql_res = ql_opt.barrier_opt(
            spot=S0, strike=K, expiry=expiry, val_date=as_of,
            option_type=option_type, rf_rate=r, vol_structure=sigma,
            barrier=barrier, barrier_type=ql_b, div_yield=q, rebate=0.0,
        )
    else:
        ql_res = ql_opt.van_opt(
            spot=S0, strike=K, expiry=expiry, val_date=as_of,
            option_type=option_type, rf_rate=r, vol_structure=sigma,
            div_yield=q, exercise=option_style,
        )
    if not ql_res or ("NPV" not in ql_res and "price" not in ql_res):
        return None
    price = float(ql_res.get("NPV", ql_res.get("price", 0.0)))
    greeks = {
        "Delta": float(ql_res.get("Delta", ql_res.get("delta", 0.0))),
        "Gamma": float(ql_res.get("Gamma", ql_res.get("gamma", 0.0))),
        "Vega": float(ql_res.get("Vega", ql_res.get("vega", 0.0))),
        "Theta": float(ql_res.get("Theta", ql_res.get("theta", 0.0))),
        "Rho": float(ql_res.get("Rho", ql_res.get("rho", 0.0))),
    }
    return price, 0.0, greeks


def _eval_mc_quote_price(
    paths: np.ndarray,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str,
    is_am: bool,
    barrier: Optional[float],
    barrier_type: str,
    barrier_direction: str,
) -> Tuple[float, float]:
    """Dispatch single MC price/SE evaluation for vanilla, American, or barrier options."""
    if barrier is not None:
        if is_am:
            return price_american_barrier_option(
                paths, K, barrier, barrier_type=barrier_type,
                direction=barrier_direction, option_type=option_type, r=r, T=T,
            )
        return price_continuous_barrier_option(
            paths, K, barrier, barrier_type=barrier_type,
            direction=barrier_direction, option_type=option_type, r=r, T=T, sigma=sigma,
        )
    if is_am:
        return price_american_option_ls(paths, K, option_type=option_type, r=r, T=T)
    return price_european_option(paths, K, option_type=option_type, r=r, T=T)


def _reconstruct_path_z(
    paths: np.ndarray, S0: float, r: float, q: float, sigma: float, T: float
) -> np.ndarray:
    """Recover per-step standardized normal shocks Z from simulated GBM paths."""
    n_steps = max(paths.shape[1] - 1, 1)
    dt_step = float(T) / n_steps
    drift = (float(r) - float(q) - 0.5 * float(sigma) ** 2) * dt_step
    vol_step = max(float(sigma) * math.sqrt(max(dt_step, 1e-12)), 1e-12)
    d_log = np.diff(np.log(np.maximum(paths, 1e-12)), axis=1)
    return (d_log - drift) / vol_step


def _rebuild_paths_from_z(
    S0: float, r: float, q: float, sigma: float, T: float, z_steps: np.ndarray
) -> np.ndarray:
    """Reconstruct CRN GBM paths from existing step shocks Z under bumped parameters."""
    n_paths, n_steps = z_steps.shape
    dt_step = float(T) / max(n_steps, 1)
    drift = (float(r) - float(q) - 0.5 * float(sigma) ** 2) * dt_step
    vol_step = float(sigma) * math.sqrt(max(dt_step, 1e-12))
    out = np.empty((n_paths, n_steps + 1), dtype=float)
    out[:, 0] = float(S0)
    out[:, 1:] = float(S0) * np.exp(np.cumsum(drift + vol_step * z_steps, axis=1))
    return out


def _compute_exotic_mc_greeks(
    paths: np.ndarray, base_price: float, S0: float, K: float, T: float,
    r: float, q: float, sigma: float, option_type: str, is_am: bool,
    barrier: Optional[float], barrier_type: str, barrier_direction: str,
) -> Dict[str, float]:
    """Compute CRN bump-and-revalue Greeks through the active barrier/American evaluator."""
    def _reval(p_mat: np.ndarray, r_in: float, v_in: float, t_in: float) -> float:
        return float(_eval_mc_quote_price(
            p_mat, K, t_in, r_in, v_in, option_type, is_am, barrier, barrier_type, barrier_direction
        )[0])

    h_s = max(0.01 * float(S0), 1e-4)
    if barrier is not None and abs(float(barrier) - float(S0)) > 1e-4:
        h_s = max(min(h_s, 0.45 * abs(float(barrier) - float(S0))), 1e-5)
    s_up, s_dn = float(S0) + h_s, max(float(S0) - h_s, 1e-6)
    p_su, p_sd = _reval(paths * (s_up / float(S0)), r, sigma, T), _reval(paths * (s_dn / float(S0)), r, sigma, T)
    delta, gamma = (p_su - p_sd) / (s_up - s_dn), (p_su - 2.0 * float(base_price) + p_sd) / (h_s * h_s)

    z_steps = _reconstruct_path_z(paths, S0, r, q, sigma, T)
    h_v = max(min(0.005, 0.1 * float(sigma)), 1e-4)
    v_up, v_dn = float(sigma) + h_v, max(float(sigma) - h_v, 1e-4)
    p_vu = _reval(_rebuild_paths_from_z(S0, r, q, v_up, T, z_steps), r, v_up, T)
    p_vd = _reval(_rebuild_paths_from_z(S0, r, q, v_dn, T, z_steps), r, v_dn, T)
    vega = (p_vu - p_vd) / (v_up - v_dn) / 100.0

    h_t = max(1e-4, min(1.0 / 365.0, 0.25 * float(T)))
    t_up, t_dn = float(T) + h_t, max(float(T) - h_t, 1e-6)
    p_tu = _reval(_rebuild_paths_from_z(S0, r, q, sigma, t_up, z_steps), r, sigma, t_up)
    p_td = _reval(_rebuild_paths_from_z(S0, r, q, sigma, t_dn, z_steps), r, sigma, t_dn)
    theta = -((p_tu - p_td) / (t_up - t_dn)) / 365.0

    h_r = 0.0005
    p_ru = _reval(_rebuild_paths_from_z(S0, r + h_r, q, sigma, T, z_steps), r + h_r, sigma, T)
    p_rd = _reval(_rebuild_paths_from_z(S0, r - h_r, q, sigma, T, z_steps), r - h_r, sigma, T)
    return {"Delta": delta, "Gamma": gamma, "Vega": vega, "Theta": theta, "Rho": ((p_ru - p_rd) / (2.0 * h_r)) / 100.0}


def _run_mc_option_quote(
    paths: np.ndarray,
    S0: float,
    K: float,
    T: float,
    r: float,
    q: float,
    sigma: float,
    option_type: str,
    option_style: str,
    barrier: Optional[float],
    barrier_type: str,
    barrier_direction: str,
) -> Tuple[float, float, Dict[str, float]]:
    """Price vanilla/barrier option via Monte Carlo and compute exact-regime Greeks."""
    is_am = option_style.lower() == "american"
    price, se = _eval_mc_quote_price(
        paths, K, T, r, sigma, option_type, is_am, barrier, barrier_type, barrier_direction
    )
    if barrier is not None or is_am:
        greeks = _compute_exotic_mc_greeks(
            paths, price, S0, K, T, r, q, sigma, option_type, is_am,
            barrier, barrier_type, barrier_direction,
        )
    else:
        greeks = compute_greeks(paths, S0, K, r, sigma, T, option_type=option_type, q=q)
    return float(price), float(se), greeks


def _build_simulation_outputs(
    S0: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str,
    n_paths: int,
    n_steps: int,
    price: float,
    std_error: float,
    greeks: Dict[str, float],
    paths: np.ndarray,
) -> dict:
    """Assemble Plotly charts, summary tables, and payload dict for simulation UI."""
    payoff_fig = create_payoff_diagram(paths, K, option_type, f"{option_type.capitalize()} Payoff Distribution")
    paths_fig = create_paths_sample_chart(paths, K, 100, "Underlying Price Paths")
    greeks_fig = create_greeks_chart(greeks, "Option Greeks")
    summary = pd.DataFrame({
        "Metric": ["Spot Price", "Strike Price", "Time to Maturity", "Volatility",
                   "Risk-Free Rate", "Option Price", "Standard Error"],
        "Value": [f"{S0:.2f}", f"{K:.2f}", f"{T*365:.0f} days", f"{sigma*100:.1f}%",
                  f"{r*100:.2f}%", f"{price:.4f}", f"{std_error:.6f}"],
    })
    greeks_df = pd.DataFrame({"Greek": list(greeks.keys()), "Value": [f"{v:.6f}" for v in greeks.values()]})
    return {
        "S0": S0, "K": K, "T": T, "r": r, "sigma": sigma, "option_type": option_type,
        "n_paths": n_paths, "n_steps": n_steps, "price": price, "std_error": std_error,
        "greeks": greeks, "paths": paths, "payoff_chart": payoff_fig,
        "paths_chart": paths_fig, "greeks_chart": greeks_fig,
        "summary": summary, "greeks_df": greeks_df,
    }


def run_options_simulation(
    S0: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str = "call",
    option_style: str = "european",
    engine: str = "monte_carlo",
    n_paths: int = 50000,
    n_steps: int = 100,
    seed: Optional[int] = None,
    barrier: Optional[float] = None,
    barrier_type: str = "knockout",
    barrier_direction: str = "up",
    q: float = 0.0,
) -> dict:
    """Run full options pricing simulation via QuantLib or Monte Carlo."""
    paths = simulate_underlying_paths(
        S0=S0, r=r, sigma=sigma, T=T, n_paths=n_paths, n_steps=n_steps, seed=seed, q=q
    )
    quoted = None
    if engine.lower() == "quantlib":
        try:
            quoted = _run_ql_option_quote(
                S0, K, T, r, q, sigma, option_type, option_style,
                barrier, barrier_type, barrier_direction,
            )
        except Exception as exc:
            logger.warning("QuantLib option quote failed; falling back to Monte Carlo: %s", exc)
            quoted = None
    if quoted is None:
        quoted = _run_mc_option_quote(
            paths, S0, K, T, r, q, sigma, option_type, option_style,
            barrier, barrier_type, barrier_direction,
        )
    price, std_error, greeks = quoted
    return _build_simulation_outputs(
        S0, K, T, r, sigma, option_type, n_paths, n_steps, price, std_error, greeks, paths
    )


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


def _brownian_bridge_survival_probs(
    paths: np.ndarray, barrier: float, direction: str, sigma: float, dt: float
) -> np.ndarray:
    """Exact Brownian-bridge continuous survival probability per simulated path."""
    s_prev = paths[:, :-1]
    s_next = paths[:, 1:]
    if direction == "up":
        breached = (s_prev >= barrier) | (s_next >= barrier)
        a = np.log(np.maximum(barrier / np.maximum(s_prev, 1e-12), 1.0))
        b = np.log(np.maximum(barrier / np.maximum(s_next, 1e-12), 1.0))
    else:
        breached = (s_prev <= barrier) | (s_next <= barrier)
        a = np.log(np.maximum(np.maximum(s_prev, 1e-12) / barrier, 1.0))
        b = np.log(np.maximum(np.maximum(s_next, 1e-12) / barrier, 1.0))
    denom = max(float(sigma) * float(sigma) * float(dt), 1e-12)
    p_hit = np.exp(-2.0 * a * b / denom)
    step_surv = np.where(breached, 0.0, np.clip(1.0 - p_hit, 0.0, 1.0))
    return np.prod(step_surv, axis=1)


def _validate_barrier_params(barrier_type: str, direction: str) -> Tuple[str, str]:
    """Normalize and validate barrier_type and direction, raising ValueError on typos."""
    btype_l = str(barrier_type).lower()
    dir_l = str(direction).lower()
    if btype_l not in {"knockout", "knockin"}:
        raise ValueError(f"Unsupported barrier_type: {barrier_type!r}; expected 'knockout' or 'knockin'.")
    if dir_l not in {"up", "down"}:
        raise ValueError(f"Unsupported direction: {direction!r}; expected 'up' or 'down'.")
    return btype_l, dir_l


def price_continuous_barrier_option(
    paths: np.ndarray,
    K: float,
    barrier: float,
    barrier_type: str = "knockout",
    direction: str = "up",
    option_type: str = "call",
    r: float = 0.0,
    T: float = 1.0,
    *,
    sigma: Optional[float] = None,
    apply_continuity_correction: bool = True,
) -> Tuple[float, float]:
    """Price continuous barrier option with optional Brownian-bridge correction."""
    btype_l, dir_l = _validate_barrier_params(barrier_type, direction)
    s_t = paths[:, -1]
    vanilla = np.maximum(s_t - K, 0.0) if option_type.lower() == "call" else np.maximum(K - s_t, 0.0)
    use_bb = apply_continuity_correction and sigma is not None and float(sigma) > 0.0 and paths.shape[1] > 1
    if use_bb:
        dt_step = float(T) / max(paths.shape[1] - 1, 1)
        surv = _brownian_bridge_survival_probs(paths, barrier, dir_l, float(sigma), dt_step)
    else:
        breached = np.any(paths >= barrier, axis=1) if dir_l == "up" else np.any(paths <= barrier, axis=1)
        surv = (~breached).astype(float)
    weights = surv if btype_l == "knockout" else (1.0 - surv)
    discounted = vanilla * weights * float(np.exp(-r * T))
    return float(np.mean(discounted)), float(np.std(discounted) / np.sqrt(len(discounted)))


def _lsm_continuation_estimate(s_vals: np.ndarray, y_vals: np.ndarray, K: float) -> np.ndarray:
    """Fit quadratic Longstaff-Schwartz continuation strictly on active ITM paths."""
    if len(s_vals) < 4:
        return np.full_like(y_vals, float(np.mean(y_vals)) if len(y_vals) else 0.0)
    x = s_vals / max(float(K), 1e-12)
    design = np.column_stack([np.ones_like(x), x, x * x])
    coeffs, _, _, _ = np.linalg.lstsq(design, y_vals, rcond=None)
    return design @ coeffs


def price_american_barrier_option(
    paths: np.ndarray,
    K: float,
    barrier: float,
    barrier_type: str = "knockout",
    direction: str = "up",
    option_type: str = "call",
    r: float = 0.0,
    T: float = 1.0,
) -> Tuple[float, float]:
    """Price American barrier option via strictly causal forward breach + alive-ITM LSM."""
    btype_l, dir_l = _validate_barrier_params(barrier_type, direction)
    n_paths, n_cols = paths.shape
    dt_step = float(T) / max(n_cols - 1, 1)
    is_call = option_type.lower() == "call"
    step_hit = (paths >= barrier) if dir_l == "up" else (paths <= barrier)
    breached_by = np.maximum.accumulate(step_hit, axis=1)
    active_at = (~breached_by) if btype_l == "knockout" else breached_by

    intrinsic_t = np.maximum(paths[:, -1] - K, 0.0) if is_call else np.maximum(K - paths[:, -1], 0.0)
    cash_flows = np.where(active_at[:, -1], intrinsic_t, 0.0)
    discount = float(np.exp(-r * dt_step))

    for t in range(n_cols - 2, 0, -1):
        discounted_cf = cash_flows * discount
        if btype_l == "knockout":
            discounted_cf = np.where(active_at[:, t], discounted_cf, 0.0)
        curr_intr = np.maximum(paths[:, t] - K, 0.0) if is_call else np.maximum(K - paths[:, t], 0.0)
        reg_mask = active_at[:, t] & (curr_intr > 0.0)
        if np.any(reg_mask):
            cont_est = _lsm_continuation_estimate(paths[reg_mask, t], discounted_cf[reg_mask], K)
            ex_idx = np.flatnonzero(reg_mask)[curr_intr[reg_mask] > cont_est]
            discounted_cf[ex_idx] = curr_intr[ex_idx]
        cash_flows = discounted_cf

    if btype_l == "knockout":
        cash_flows = np.where(active_at[:, 0], cash_flows, 0.0)
    pv_paths = cash_flows * discount
    return float(np.mean(pv_paths)), float(np.std(pv_paths) / np.sqrt(n_paths))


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


_EU_BARRIER_DISPATCH = {
    "european_barrier_up_knockout": ("up-and-out", 1.1),
    "european_barrier_down_knockout": ("down-and-out", 0.9),
    "european_barrier_up_knockin": ("up-and-in", 1.1),
    "european_barrier_down_knockin": ("down-and-in", 0.9),
}
_AM_BARRIER_DISPATCH = {
    "american_barrier_up_knockout": ("knockout", "up", 1.1),
    "american_barrier_down_knockout": ("knockout", "down", 0.9),
}


def _price_exotic_mc(
    paths: np.ndarray,
    S0: float,
    K: float,
    T: float,
    r: float,
    option_type: str,
    exotic_type: str,
    barrier: Optional[float],
    window_start: Optional[float],
    window_end: Optional[float],
    digital_cash: Optional[float],
) -> Tuple[float, float, Optional[float]]:
    """Dispatch exotic MC pricer by exotic_type and return (price, std_error, barrier)."""
    if exotic_type == "vanilla":
        px, se = price_european_option(paths, K, option_type, r, T)
        return float(px), float(se), barrier
    if exotic_type == "digital_cash":
        px, se = price_digital_cash_or_nothing(paths, K, digital_cash or 1.0, option_type, r, T)
        return float(px), float(se), barrier
    if exotic_type == "digital_asset":
        px, se = price_digital_asset_or_nothing(paths, K, option_type, r, T)
        return float(px), float(se), barrier
    if exotic_type == "dual_outcome":
        px, se = price_dual_outcome_option(paths, K, 1.0, 0.0, r, T)
        return float(px), float(se), barrier
    if exotic_type in _EU_BARRIER_DISPATCH:
        b_label, mult = _EU_BARRIER_DISPATCH[exotic_type]
        eff_b = S0 * mult if barrier is None else barrier
        px, se = price_european_barrier_option(paths, K, eff_b, option_type, b_label, r, T)
        return float(px), float(se), eff_b
    if exotic_type in _AM_BARRIER_DISPATCH:
        b_type, b_dir, mult = _AM_BARRIER_DISPATCH[exotic_type]
        eff_b = S0 * mult if barrier is None else barrier
        px, se = price_american_barrier_option(paths, K, eff_b, b_type, b_dir, option_type, r, T)
        return float(px), float(se), eff_b
    if exotic_type in ("window_knockout", "window_knockin"):
        eff_b = S0 * 1.05 if barrier is None else barrier
        ws = 0.2 if window_start is None else window_start
        we = 0.8 if window_end is None else window_end
        fn = price_window_knockout_option if exotic_type == "window_knockout" else price_window_knockin_option
        px, se = fn(paths, K, eff_b, ws, we, "up", option_type, r, T)
        return float(px), float(se), eff_b
    return 0.0, 0.0, barrier


def _build_exotic_outputs(
    S0: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str,
    exotic_type: str,
    barrier: Optional[float],
    price: float,
    std_error: float,
    greeks: Dict[str, float],
    paths: np.ndarray,
) -> dict:
    """Assemble Plotly charts, summary tables, and payload dict for exotic UI."""
    payoff_fig = create_payoff_diagram(paths, K, option_type, f"{exotic_type} Payoff Distribution")
    paths_fig = create_paths_sample_chart(paths, K, 100, "Underlying Price Paths")
    summary = pd.DataFrame({
        "Metric": ["Spot", "Strike", "Maturity", "Vol", "Rate", "Option Type", "Exotic Type", "Price", "Std Error"],
        "Value": [f"{S0:.2f}", f"{K:.2f}", f"{T*365:.0f}d", f"{sigma*100:.1f}%", f"{r*100:.2f}%",
                  option_type.upper(), exotic_type.replace("_", " ").title(), f"{price:.4f}", f"{std_error:.6f}"],
    })
    greeks_df = pd.DataFrame({
        "Greek": list(greeks.keys()),
        "Value": [f"{v:.6f}" if not np.isnan(v) else "NaN" for v in greeks.values()],
    })
    return {
        "S0": S0, "K": K, "T": T, "r": r, "sigma": sigma,
        "option_type": option_type, "exotic_type": exotic_type,
        "barrier": barrier, "price": price, "std_error": std_error,
        "greeks": greeks, "paths": paths, "payoff_chart": payoff_fig,
        "paths_chart": paths_fig, "summary": summary, "greeks_df": greeks_df,
    }


def run_exotic_options_simulation(
    S0: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str = "call",
    exotic_type: str = "vanilla",
    barrier: Optional[float] = None,
    window_start: Optional[float] = None,
    window_end: Optional[float] = None,
    digital_cash: Optional[float] = None,
    n_paths: int = 50000,
    n_steps: int = 100,
    seed: Optional[int] = None,
    q: float = 0.0,
) -> dict:
    """Run exotic options pricing simulation honoring dividend/foreign yield q."""
    paths = simulate_underlying_paths(
        S0=S0, r=r, sigma=sigma, T=T, n_paths=n_paths, n_steps=n_steps, seed=seed, q=q
    )
    price, std_error, barrier = _price_exotic_mc(
        paths, S0, K, T, r, option_type, exotic_type, barrier, window_start, window_end, digital_cash
    )
    if exotic_type == "vanilla":
        greeks = compute_greeks(paths, S0, K, r, sigma, T, option_type, q=q)
    else:
        greeks = {"Delta": np.nan, "Gamma": np.nan, "Vega": np.nan, "Theta": np.nan, "Rho": np.nan}
    return _build_exotic_outputs(
        S0, K, T, r, sigma, option_type, exotic_type, barrier, price, std_error, greeks, paths
    )


def _validate_option_inputs(
    S0: float,
    K: float,
    T: float,
    r: float,
    q: float,
    sigma: float,
    option_type: str,
    engine: str,
    option_style: str,
    barrier: Optional[float],
    barrier_type: str,
    barrier_direction: str,
    n_paths: int = 20000,
    n_steps: int = 100,
) -> Optional[str]:
    """Validate inputs for price_option_result; return error string or None."""
    if not all(math.isfinite(float(x)) for x in (S0, K, T, r, q, sigma)):
        return "Non-finite numeric parameter in option valuation inputs."
    if S0 <= 0.0 or K <= 0.0 or T <= 0.0 or sigma <= 0.0:
        return f"S0, K, T, sigma must be strictly positive (got S0={S0}, K={K}, T={T}, sigma={sigma})."
    if option_type.lower() not in {"call", "put"}:
        return f"Unsupported option_type: {option_type!r}."
    if engine.lower() not in {"quantlib", "monte_carlo"}:
        return f"Unsupported engine: {engine!r}."
    if option_style.lower() not in {"european", "american"}:
        return f"Unsupported option_style: {option_style!r}."
    if engine.lower() == "monte_carlo" and (int(n_paths) < 1 or int(n_steps) < 1):
        return f"n_paths and n_steps must be >= 1 for Monte Carlo (got n_paths={n_paths}, n_steps={n_steps})."
    if engine.lower() == "quantlib" and option_style.lower() == "american" and barrier is not None:
        return (
            "QuantLib analytic barrier engine supports European barriers only; "
            "use engine='monte_carlo' for American barrier options."
        )
    if barrier is not None:
        if not math.isfinite(float(barrier)) or barrier <= 0.0:
            return f"Barrier must be finite and positive (got {barrier})."
        if barrier_type.lower() not in {"knockout", "knockin"}:
            return f"Unsupported barrier_type: {barrier_type!r}."
        if barrier_direction.lower() not in {"up", "down"}:
            return f"Unsupported barrier_direction: {barrier_direction!r}."
    return None


def _dispatch_option_quote(
    S0: float, K: float, T: float, r: float, q: float, sigma: float,
    option_type: str, engine: str, barrier: Optional[float],
    barrier_type: str, barrier_direction: str, option_style: str,
    n_paths: int, n_steps: int, seed: Optional[int], as_of: dt.date,
) -> Optional[Tuple[float, float, Dict[str, float]]]:
    """Dispatch QuantLib or Monte Carlo option pricing for price_option_result."""
    if engine.lower() == "quantlib":
        return _run_ql_option_quote(
            S0, K, T, r, q, sigma, option_type, option_style,
            barrier, barrier_type, barrier_direction, val_date=as_of,
        )
    paths = simulate_underlying_paths(
        S0, r, sigma, T, n_paths=n_paths, n_steps=n_steps, seed=seed, q=q, antithetic=True
    )
    return _run_mc_option_quote(
        paths, S0, K, T, r, q, sigma, option_type, option_style,
        barrier, barrier_type, barrier_direction,
    )


def _build_option_valuation_result(
    quoted: Optional[Tuple[float, float, Dict[str, float]]],
    err: Optional[str],
    model_name: str,
    currency: str,
    base_currency: str,
    fx_rate_to_base: Optional[float],
    as_of: dt.date,
    in_hash: str,
    t0: float,
    engine: str,
    option_style: str,
    option_type: str,
) -> ValuationResult[Dict[str, Any]]:
    """Package quoted price/greeks or error into a canonical ValuationResult."""
    elapsed = (time.perf_counter() - t0) * 1000.0
    if err is not None or quoted is None:
        msg = err if err is not None else "Option pricer returned an empty valuation."
        return make_error_result(
            msg, pricing_model=model_name, currency=currency, base_currency=base_currency,
            valuation_date=as_of, inputs_hash=in_hash, execution_time_ms=elapsed,
        )
    price, std_error, raw_greeks = quoted
    greeks = {k.lower(): float(v) for k, v in raw_greeks.items()}
    return audit_valuation_result(ValuationResult(
        status=ValuationStatus.OK,
        value={"price": float(price), "std_error": float(std_error), "greeks": greeks,
               "engine": engine.lower(), "option_style": option_style.lower(), "option_type": option_type.lower()},
        present_value=float(price), currency=currency, base_currency=base_currency,
        fx_rate_to_base=fx_rate_to_base, greeks=greeks, pricing_model=model_name,
        valuation_date=as_of, inputs_hash=in_hash, execution_time_ms=elapsed,
    ))


def price_option_result(
    S0: float, K: float, T: float, r: float, sigma: float, option_type: str = "call",
    *, q: float = 0.0, engine: str = "quantlib", barrier: Optional[float] = None,
    barrier_type: str = "knockout", barrier_direction: str = "up",
    option_style: str = "european", n_paths: int = 20000, n_steps: int = 100,
    seed: Optional[int] = None, currency: str = "USD", base_currency: str = "USD",
    fx_rate_to_base: Optional[float] = None, valuation_date: Optional[dt.date] = None,
) -> ValuationResult[Dict[str, Any]]:
    """Value a vanilla or barrier option and return a canonical ValuationResult."""
    t0 = time.perf_counter()
    as_of = valuation_date or dt.date.today()
    model_name = f"mc_options_pricer.{str(engine).lower()}"
    in_hash = compute_inputs_hash({
        "S0": S0, "K": K, "T": T, "r": r, "q": q, "sigma": sigma,
        "option_type": option_type, "engine": engine, "barrier": barrier,
        "barrier_type": barrier_type, "barrier_direction": barrier_direction,
        "option_style": option_style, "n_paths": n_paths, "n_steps": n_steps,
        "seed": seed, "currency": currency, "base_currency": base_currency,
        "fx_rate_to_base": fx_rate_to_base, "valuation_date": as_of,
    })
    try:
        err = _validate_option_inputs(
            S0, K, T, r, q, sigma, option_type, engine, option_style,
            barrier, barrier_type, barrier_direction, n_paths=n_paths, n_steps=n_steps,
        )
        quoted = None if err is not None else _dispatch_option_quote(
            S0, K, T, r, q, sigma, option_type, engine, barrier, barrier_type,
            barrier_direction, option_style, n_paths, n_steps, seed, as_of,
        )
    except Exception as exc:
        return make_error_result(
            str(exc), pricing_model=model_name, currency=currency, base_currency=base_currency,
            valuation_date=as_of, inputs_hash=in_hash, execution_time_ms=(time.perf_counter() - t0) * 1000.0,
        )
    return _build_option_valuation_result(
        quoted, err, model_name, currency, base_currency,
        fx_rate_to_base, as_of, in_hash, t0, engine, option_style, option_type,
    )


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
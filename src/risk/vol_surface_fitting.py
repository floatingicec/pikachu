import pandas as pd
import numpy as np
import plotly.graph_objects as go
from typing import Dict, Any, List
from scipy.optimize import minimize

def _sabr_implied_vol(f: float, k: float, t: float, alpha: float, beta: float, rho: float, nu: float) -> float:
    """Hagan's SABR approximation for implied volatility."""
    if t <= 0 or k <= 0 or f <= 0:
        return 0.0
    
    eps = 1e-07
    if abs(f - k) < eps:
        f_k = f
        log_f_k = 0.0
    else:
        f_k = (f * k)**0.5
        log_f_k = np.log(f / k)
        
    f_k_beta = f_k**(1 - beta)
    
    term1 = alpha / (f_k_beta * (1 + ((1 - beta)**2 / 24) * log_f_k**2 + ((1 - beta)**4 / 1920) * log_f_k**4))
    
    z = (nu / alpha) * f_k_beta * log_f_k
    
    if abs(z) < eps:
        x_z = 1.0
    else:
        x_z_inner = np.sqrt(1 - 2 * rho * z + z**2) + z - rho
        if x_z_inner <= 0:
            x_z_inner = eps
        x_z = np.log(x_z_inner / (1 - rho))
        
    if abs(z) < eps:
        term2 = 1.0
    else:
        term2 = z / x_z
        
    term3 = 1 + (((1 - beta)**2 / 24) * (alpha**2 / (f_k**(2 - 2 * beta))) + 
                 (rho * beta * nu * alpha) / (4 * f_k_beta) + 
                 ((2 - 3 * rho**2) / 24) * nu**2) * t
                 
    return term1 * term2 * term3


def fit_sabr(market_vols: pd.Series, strikes: pd.Series, forward: float, expiry: float) -> Dict[str, float]:
    """Live SABR calibration with robust warm start and fallback defaults."""
    if len(market_vols) == 0 or len(strikes) == 0:
        return {"alpha": 0.15, "beta": 0.5, "rho": -0.10, "nu": 0.40}
        
    def objective(params):
        alpha, rho, nu = params
        beta = 0.5
        error = 0
        for vol, k in zip(market_vols, strikes):
            try:
                fitted_vol = _sabr_implied_vol(forward, k, expiry, alpha, beta, rho, nu)
                error += (fitted_vol - vol)**2
            except:
                error += 1e6
        return error
        
    atm_vol = float(market_vols.iloc[len(market_vols)//2]) if len(market_vols) > 0 else 0.15
    alpha_guess = max(0.01, atm_vol * (max(forward, 0.01)**0.5))
    x0 = [alpha_guess, -0.1, 0.4]
    bounds = [(0.001, 5.0), (-0.99, 0.99), (0.001, 5.0)]
    
    try:
        res = minimize(objective, x0, bounds=bounds, method='L-BFGS-B', options={'maxiter': 100})
        if res.success and np.all(np.isfinite(res.x)):
            alpha, rho, nu = res.x
            return {"alpha": float(alpha), "beta": 0.5, "rho": float(rho), "nu": float(nu)}
    except Exception:
        pass
        
    return {"alpha": alpha_guess, "beta": 0.5, "rho": -0.10, "nu": 0.40}


def _svi_variance(k: float, a: float, b: float, rho: float, m: float, sigma: float) -> float:
    """Raw SVI variance formula."""
    return a + b * (rho * (k - m) + np.sqrt((k - m)**2 + sigma**2))

def fit_svi(market_vols: pd.Series, strikes: pd.Series, forward: float, expiry: float = 1.0) -> Dict[str, float]:
    """Live SVI parametrization with Gatheral (2004) no-arbitrage boundary conditions.

    Enforces:
      1. b >= 0 (convexity of total variance w(k), d2w/dk2 >= 0)
      2. |rho| < 1 (asymptotes have bounded slopes)
      3. sigma > 0
      4. a + b * sigma * sqrt(1 - rho^2) >= 0 (minimum total variance w(k) >= 0)
      5. 4 * b * sigma <= (1 + |rho|) (Gatheral no-butterfly condition)
    """
    default_params = {"a": 0.01, "b": 0.1, "rho": 0.0, "m": 0.0, "sigma": 0.1}
    if len(market_vols) == 0 or len(strikes) == 0:
        return default_params

    fwd = max(float(forward), 1e-4)
    t_exp = max(float(expiry), 1e-4)
    strikes_clean = pd.to_numeric(strikes, errors='coerce').fillna(fwd)
    vols_clean = pd.to_numeric(market_vols, errors='coerce').fillna(0.15)

    log_moneyness = np.log(np.maximum(strikes_clean, 1e-4) / fwd)
    market_var = np.maximum(vols_clean, 0.001)**2 * t_exp

    def objective(params):
        a, b, rho, m, sigma = params
        fitted_var = np.array([_svi_variance(k, a, b, rho, m, sigma) for k in log_moneyness])
        return float(np.sum((fitted_var - market_var)**2))

    # Constraints enforcing Gatheral (2004) no-arbitrage conditions:
    # 1. Non-negative minimum total variance: a + b * sigma * sqrt(1 - rho^2) >= 0
    # 2. Gatheral condition: (1 + |rho|) - 4 * b * sigma >= 0
    # 3. Wing slope bound: 2.0 - b * (1 + |rho|) >= 0
    constraints = [
        {'type': 'ineq', 'fun': lambda p: p[0] + p[1] * p[4] * np.sqrt(max(0.0, 1.0 - p[2]**2))},
        {'type': 'ineq', 'fun': lambda p: (1.0 + abs(p[2])) - 4.0 * p[1] * p[4]},
        {'type': 'ineq', 'fun': lambda p: 2.0 - p[1] * (1.0 + abs(p[2]))},
    ]

    atm_var = float(np.median(market_var)) if len(market_var) > 0 else 0.01
    x0 = [max(atm_var * 0.5, 0.001), 0.08, 0.0, 0.0, 0.1]
    bounds = [(-1.0, 2.0), (0.0, 2.0), (-0.99, 0.99), (-1.0, 1.0), (0.001, 1.0)]

    try:
        res = minimize(objective, x0, bounds=bounds, constraints=constraints, method='SLSQP', options={'maxiter': 200})
        if res.success and np.all(np.isfinite(res.x)):
            a, b, rho, m, sigma = res.x
            # Verify no-arbitrage bounds explicitly
            min_w = a + b * sigma * np.sqrt(max(0.0, 1.0 - rho**2))
            if min_w < 0:
                a = -b * sigma * np.sqrt(max(0.0, 1.0 - rho**2)) + 1e-6
            if 4.0 * b * sigma > (1.0 + abs(rho)):
                b = (1.0 + abs(rho)) / (4.0 * sigma) * 0.95
            return {"a": float(a), "b": float(max(b, 0.0)), "rho": float(np.clip(rho, -0.99, 0.99)), "m": float(m), "sigma": float(max(sigma, 0.001))}
    except Exception:
        pass

    return default_params


def interpolate_vol(model: Dict[str, float], strike: float, tenor: float, forward: float) -> float:
    """Live volatility interpolation based on fitted model."""
    if tenor <= 0 or strike <= 0 or forward <= 0:
        return 0.0
    if "alpha" in model:
        return _sabr_implied_vol(forward, strike, tenor, model["alpha"], model["beta"], model["rho"], model["nu"])
    elif "a" in model:
        k = np.log(strike / forward)
        var = _svi_variance(k, model["a"], model["b"], model["rho"], model["m"], model["sigma"])
        return np.sqrt(max(var, 0.0) / tenor) if tenor > 0 else 0.0
    else:
        raise ValueError("Unknown model parameters")


def compute_local_vol(sabr_params: Dict[str, float], spot: float, strikes: List[float], tenors: List[float], forwards: List[float]) -> pd.DataFrame:
    """Compute local volatility using Dupire's formula from fitted SABR via finite difference."""
    data = []
    eps_t = 1e-4
    eps_k = spot * 1e-4
    
    for i, t in enumerate(tenors):
        row = []
        f = forwards[i] if i < len(forwards) else spot
        for k in strikes:
            try:
                vol = _sabr_implied_vol(f, k, t, sabr_params["alpha"], sabr_params["beta"], sabr_params["rho"], sabr_params["nu"])
                vol_dt = (_sabr_implied_vol(f, k, t + eps_t, sabr_params["alpha"], sabr_params["beta"], sabr_params["rho"], sabr_params["nu"]) - vol) / eps_t
                
                vol_dk = (_sabr_implied_vol(f, k + eps_k, t, sabr_params["alpha"], sabr_params["beta"], sabr_params["rho"], sabr_params["nu"]) - 
                          _sabr_implied_vol(f, k - eps_k, t, sabr_params["alpha"], sabr_params["beta"], sabr_params["rho"], sabr_params["nu"])) / (2 * eps_k)
                          
                vol_dk2 = (_sabr_implied_vol(f, k + eps_k, t, sabr_params["alpha"], sabr_params["beta"], sabr_params["rho"], sabr_params["nu"]) - 
                           2 * vol + 
                           _sabr_implied_vol(f, k - eps_k, t, sabr_params["alpha"], sabr_params["beta"], sabr_params["rho"], sabr_params["nu"])) / (eps_k**2)
                           
                w = (vol**2) * t
                w_dt = vol**2 + 2 * vol * vol_dt * t
                w_dk = 2 * vol * vol_dk * t
                w_dk2 = 2 * (vol_dk**2 + vol * vol_dk2) * t
                
                d1 = (np.log(spot/k)) / (vol * np.sqrt(t)) + 0.5 * vol * np.sqrt(t) if vol > 0 else 0
                
                denominator = 1 - (k / vol) * w_dk * d1 + 0.25 * (-0.25 - 1 / w + d1**2) * w_dk**2 + 0.5 * w_dk2 * k**2
                
                if denominator <= 0 or w_dt <= 0:
                    local_vol = vol 
                else:
                    local_vol = np.sqrt(w_dt / denominator)
            except:
                local_vol = vol if 'vol' in locals() else 0.0
            row.append(local_vol)
        data.append(row)
    return pd.DataFrame(data, index=tenors, columns=strikes)


def render_fitted_vs_market(model: Dict[str, float], market_data: pd.DataFrame, forward: float, expiry: float) -> go.Figure:
    """Plot market quotes vs fitted curve using actual calibration data."""
    if 'strike' not in market_data.columns or 'volatility' not in market_data.columns:
        raise ValueError("market_data must contain 'strike' and 'volatility' columns")
        
    market_strikes = market_data['strike'].values
    market_vols = market_data['volatility'].values
    
    strikes = np.linspace(min(market_strikes) * 0.8, max(market_strikes) * 1.2, 100)
    
    fitted_vols = []
    for k in strikes:
        try:
            fitted_vols.append(interpolate_vol(model, k, expiry, forward))
        except:
            fitted_vols.append(None)
        
    model_name = "SABR" if "alpha" in model else "SVI"
    
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=market_strikes, y=market_vols, mode='markers', name='Market Quotes', marker=dict(size=8, color='red')))
    fig.add_trace(go.Scatter(x=strikes, y=fitted_vols, mode='lines', name=f'Fitted {model_name}', line=dict(color='blue')))
    fig.update_layout(title=f"Fitted {model_name} vs Market Volatility", xaxis_title="Strike", yaxis_title="Implied Volatility")
    return fig

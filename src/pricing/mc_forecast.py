from datetime import date, timedelta
import numpy as np
import pandas as pd
from typing import Dict, Tuple, Any, Optional
from scipy.stats import norm

from src.data import dao


def get_latest_market_params(
    ticker_or_engine: Any = "SPX Index",
    ticker: Optional[str] = None,
    *,
    data_access: Any = None,
) -> Dict[str, float]:
    """
    Fetch S0 (latest close price for ticker),
    implied volatility (from VIX Index),
    and risk-free rate (from USGG3YR Index) from daily_prices.
    """
    actual_ticker = ticker if ticker is not None else (ticker_or_engine if isinstance(ticker_or_engine, str) else "SPX Index")
    _dao = data_access or dao
    symbols = (actual_ticker, "VIX Index", "USGG3YR Index")
    frame = _dao.market.history(
        symbols=symbols,
        start=date.today() - timedelta(days=30),
        end=date.today(),
        fields=("close_price",),
    ).require_usable()
    
    if "trade_date" in frame.columns and "symbol" in frame.columns:
        latest = (
            frame.sort_values("trade_date")
            .groupby("symbol", as_index=False)
            .tail(1)
            .set_index("symbol")["close_price"]
            .astype(float)
        )
        s0_val = float(latest.loc[actual_ticker])
        vix_val = float(latest.loc["VIX Index"])
        rfr_val = float(latest.loc["USGG3YR Index"])
    else:
        s0_val = float(pd.to_numeric(frame[actual_ticker], errors="coerce").dropna().iloc[-1])
        vix_val = float(pd.to_numeric(frame["VIX Index"], errors="coerce").dropna().iloc[-1])
        rfr_val = float(pd.to_numeric(frame["USGG3YR Index"], errors="coerce").dropna().iloc[-1])
        
    return {
        "S0": s0_val,
        "implied_vol": vix_val / 100.0,
        "rfr": rfr_val / 100.0,
    }


def fetch_historical_returns(
    ticker_or_engine: Any = "SPX Index",
    ticker_or_lookback: Any = 1260,
    lookback_days: Optional[int] = None,
    *,
    data_access: Any = None,
) -> np.ndarray:
    """
    Fetch historical daily prices for ticker from daily_prices,
    calculate daily simple returns.
    """
    if isinstance(ticker_or_engine, str):
        actual_ticker = ticker_or_engine
        actual_lookback = ticker_or_lookback if isinstance(ticker_or_lookback, int) else (lookback_days or 1260)
    else:
        actual_ticker = ticker_or_lookback if isinstance(ticker_or_lookback, str) else "SPX Index"
        actual_lookback = lookback_days if lookback_days is not None else (ticker_or_lookback if isinstance(ticker_or_lookback, int) else 1260)
    _dao = data_access or dao
    df = _dao.market.history(
        symbols=(actual_ticker,),
        start=date.today() - timedelta(days=actual_lookback),
        end=date.today(),
        fields=("close_price",),
    ).require_usable()
    if len(df) < 5:
        raise ValueError(f"Insufficient historical returns for {actual_ticker!r}")
        
    if "trade_date" in df.columns and "close_price" in df.columns:
        df = df.sort_values("trade_date")
        df["close_price"] = df["close_price"].astype(float)
        df["returns"] = df["close_price"].pct_change()
        return df["returns"].dropna().values
    else:
        col = pd.to_numeric(df[actual_ticker], errors="coerce").dropna()
        if len(col) < 5:
            raise ValueError(f"Insufficient historical returns for {actual_ticker!r}")
        return col.pct_change().dropna().values

def run_gbm_simulation(S0: float, mu: float, sigma: float, T_days: float, n_paths: int = 10000, seed: int = 42) -> np.ndarray:
    """
    Simulates price paths under Geometric Brownian Motion and returns S_T prices.
    """
    rng = np.random.default_rng(seed)
    dt = T_days / 252.0
    Z = rng.normal(0, 1, n_paths)
    S_T = S0 * np.exp((mu - 0.5 * sigma**2) * dt + sigma * np.sqrt(dt) * Z)
    return S_T

def run_bootstrap_simulation(S0: float, returns: np.ndarray, T_days: float, n_paths: int = 10000, seed: int = 42) -> np.ndarray:
    """
    Simulates price paths using historical bootstrap and returns S_T prices.
    """
    if len(returns) == 0:
        raise ValueError("historical returns must not be empty")
        
    rng = np.random.default_rng(seed)
    # Draw T daily simple returns for each path
    sampled_returns = rng.choice(returns, size=(int(T_days), n_paths), replace=True)
    # Compound returns: S_T = S0 * prod(1 + r)
    S_T = S0 * np.prod(1 + sampled_returns, axis=0)
    return S_T

def calculate_gram_charlier_pdf(S0: float, r: float, sigma_implied: float, skewness: float, excess_kurtosis: float, T_days: float) -> Tuple[np.ndarray, np.ndarray]:
    """
    Analytically calculates the Option-Implied PDF using a Gram-Charlier expansion.
    Returns a tuple of (prices, densities).
    """
    dt = T_days / 252.0
    s_std = sigma_implied * np.sqrt(dt)
    mean_log_ret = (r - 0.5 * sigma_implied**2) * dt
    
    # We construct the grid of standardized log returns x from -4 to +4
    x_grid = np.linspace(-4.0, 4.0, 500)
    
    prices = S0 * np.exp(mean_log_ret + x_grid * s_std)
    
    # Hermite Polynomials
    # H3(x) = x^3 - 3x
    # H4(x) = x^4 - 6x^2 + 3
    H3 = x_grid**3 - 3 * x_grid
    H4 = x_grid**4 - 6 * x_grid**2 + 3
    
    # Gram-Charlier expansion of standard normal density
    phi = norm.pdf(x_grid)
    f_x = phi * (1.0 + (skewness / 6.0) * H3 + (excess_kurtosis / 24.0) * H4)
    
    # Ensure density is non-negative
    f_x = np.maximum(f_x, 0.0)
    
    # Convert density from x space to price space: p(S_T) = f_x * dx/dS_T
    # where dx/dS_T = 1 / (S_T * s_std)
    densities = f_x / (prices * s_std)
    
    # Normalize density so it integrates to 1 over the price grid
    dx = np.diff(prices)
    mid_densities = 0.5 * (densities[:-1] + densities[1:])
    area = np.sum(mid_densities * dx)
    if area > 0:
        densities /= area
        
    return prices, densities

def calculate_gbm_analytical_pdf(S0: float, mu: float, sigma: float, T_days: float, price_grid: np.ndarray) -> np.ndarray:
    """
    Analytically calculates the log-normal PDF for GBM.
    """
    dt = T_days / 252.0
    s_std = sigma * np.sqrt(dt)
    mean_log_ret = (mu - 0.5 * sigma**2) * dt
    
    densities = np.zeros_like(price_grid)
    valid = price_grid > 0
    densities[valid] = (1.0 / (price_grid[valid] * s_std * np.sqrt(2 * np.pi))) * \
                       np.exp(- (np.log(price_grid[valid] / S0) - mean_log_ret)**2 / (2 * s_std**2))
    return densities

def estimate_kde_pdf(samples: np.ndarray, price_grid: np.ndarray) -> np.ndarray:
    """
    Estimates the PDF of a sample distribution using Gaussian Kernel Density Estimation.
    """
    from scipy.stats import gaussian_kde
    max_samples = 10000
    if len(samples) > max_samples:
        fit_samples = np.random.choice(samples, size=max_samples, replace=False)
    else:
        fit_samples = samples
    kde = gaussian_kde(fit_samples)
    return kde(price_grid)

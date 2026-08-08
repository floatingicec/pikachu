import pytest
import numpy as np
from sqlalchemy import create_engine
from src.core.cfg_base import sql_string
from src.pricing.mc_forecast import (
    get_latest_market_params,
    fetch_historical_returns,
    run_gbm_simulation,
    run_bootstrap_simulation,
    calculate_gram_charlier_pdf
)

def test_mc_forecast_logic():
    engine = create_engine(f"{sql_string}pikachu_v2")
    
    # 1. Test get_latest_market_params
    params = get_latest_market_params(engine, "SPX Index")
    assert "S0" in params
    assert "implied_vol" in params
    assert "rfr" in params
    assert params["S0"] > 0
    assert params["implied_vol"] > 0
    
    # 2. Test fetch_historical_returns
    returns = fetch_historical_returns(engine, "SPX Index", 100)
    assert isinstance(returns, np.ndarray)
    
    # 3. Test run_gbm_simulation
    gbm_prices = run_gbm_simulation(S0=100.0, mu=0.08, sigma=0.15, T_days=30, n_paths=1000)
    assert len(gbm_prices) == 1000
    assert np.all(gbm_prices > 0)
    
    # 4. Test run_bootstrap_simulation
    boot_prices = run_bootstrap_simulation(S0=100.0, returns=returns, T_days=30, n_paths=1000)
    assert len(boot_prices) == 1000
    assert np.all(boot_prices > 0)
    
    # 5. Test calculate_gram_charlier_pdf
    prices, densities = calculate_gram_charlier_pdf(
        S0=100.0, r=0.04, sigma_implied=0.15, skewness=-1.5, excess_kurtosis=0.5, T_days=30
    )
    assert len(prices) == 500
    assert len(densities) == 500
    assert np.all(prices > 0)
    assert np.all(densities >= 0)

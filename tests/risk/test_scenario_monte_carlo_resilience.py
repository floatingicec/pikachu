import numpy as np
import pandas as pd
import pytest
import plotly.graph_objects as go
import dash_bootstrap_components as dbc
from dash import html

from src.risk.mc_portfolio_risk import (
    simulate_portfolio_returns,
    compute_var_cvar,
    run_portfolio_simulation,
)
from src.dash_app.tabs.scenario_tab import (
    run_scenario_optimizer,
    manage_scenarios,
    manage_trades,
)
from src.dash_app.tabs.monte_carlo_tab import (
    run_portfolio_risk,
)


def test_mc_simulation_handles_singular_or_non_psd_covariance():
    """
    Monte Carlo parametric simulation must handle singular or non-positive definite
    covariance matrices gracefully via nearest PSD projection or diagonal ridge regularization.
    """
    # Create collinear returns (rank 1 matrix with 3 assets) -> perfectly singular covariance
    rng = np.random.default_rng(42)
    base_ret = rng.normal(0.001, 0.02, 100)
    # Asset 0: base, Asset 1: 2*base, Asset 2: -1.5*base
    singular_returns = np.vstack([base_ret, 2.0 * base_ret, -1.5 * base_ret])
    
    # Parametric simulation with singular matrix
    sim_returns = simulate_portfolio_returns(
        singular_returns,
        n_simulations=500,
        time_horizon=21,
        method="parametric",
        seed=42,
    )
    
    assert sim_returns is not None
    assert sim_returns.shape == (500, 21)
    assert not np.isnan(sim_returns).any()
    assert not np.isinf(sim_returns).any()


def test_mc_compute_var_cvar_handles_nan_and_inf_guards():
    """
    VaR and CVaR calculations must guard against NaN/inf inputs and return clean finite numbers.
    """
    # Sample returns with NaN / inf
    dirty_returns = np.array([0.01, -0.05, np.nan, -0.02, np.inf, -0.10, -0.01])
    
    res = compute_var_cvar(dirty_returns, [0.95, 0.99])
    
    assert "VaR_95" in res
    assert "CVaR_95" in res
    assert np.isfinite(res["VaR_95"])
    assert np.isfinite(res["CVaR_95"])


def test_scenario_tab_optimizer_empty_portfolio_or_invalid_shocks():
    """
    Scenario tab optimizer callback must handle empty portfolio positions or
    invalid shock percentages without raising unhandled exceptions or returning empty layout strings.
    """
    # 1. Empty scenarios and trades
    out_empty = run_scenario_optimizer(1, [], [])
    assert len(out_empty) == 4
    # Metric output must be a valid component (dbc.Alert or html.Div), not an empty string
    assert out_empty[0] is not None
    assert isinstance(out_empty[0], (html.Div, dbc.Alert))

    # 2. Invalid shock inputs (NaN/inf strings or extreme values)
    scenarios_data = [{
        "name": "Extreme Shock",
        "probability": 1.0,
        "shocks": {"SPX": float("nan"), "US10Y_bps": float("inf"), "USD_CNH": -999999.0}
    }]
    trades_data = [{
        "name": "SPX Long",
        "instrument": "SPX",
        "asset_class": "equity",
        "direction": 1,
        "notional": 1000000.0,
        "sensitivity": 1.0
    }]

    metrics, table, fig_heat, fig_bar = run_scenario_optimizer(1, scenarios_data, trades_data)
    assert metrics is not None
    assert table is not None
    assert isinstance(fig_heat, go.Figure)
    assert isinstance(fig_bar, go.Figure)


def test_monte_carlo_tab_portfolio_risk_callback_guards():
    """
    Monte Carlo tab callbacks must catch numerical exceptions and return safe dbc.Alerts or valid charts.
    """
    # Tickers with empty or invalid input
    out = run_portfolio_risk(1, "", "parametric", 0.05, 1000, 252, 504)
    assert len(out) == 4
    # Must return an alert or container, not crash
    assert out[0] is not None
    assert isinstance(out[1], go.Figure)

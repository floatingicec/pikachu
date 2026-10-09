import pytest
from datetime import date, timedelta
import dash_bootstrap_components as dbc
from src.dash_app.tabs.quantlib_tab import run_options_pricer, solve_implied_vol, run_roll_monitor

def test_options_pricer_boundary_guards():
    # Negative spot
    res = run_options_pricer(1, spot=-100, strike=100, opt_type="call", exercise="european",
                             expiry=(date.today() + timedelta(days=30)).isoformat(),
                             vol=0.2, rf=0.05, div=0.0, vol_source="manual", surface_data=None)
    assert isinstance(res, dbc.Alert)
    assert "strictly positive" in res.children

    # Past expiry
    res = run_options_pricer(1, spot=100, strike=100, opt_type="call", exercise="european",
                             expiry=(date.today() - timedelta(days=1)).isoformat(),
                             vol=0.2, rf=0.05, div=0.0, vol_source="manual", surface_data=None)
    assert isinstance(res, dbc.Alert)
    assert "after valuation date" in res.children

def test_solve_implied_vol_boundary_guards():
    # Negative market price
    res = solve_implied_vol(1, market_price=-5.0, spot=100, strike=100,
                            expiry=(date.today() + timedelta(days=30)).isoformat(),
                            opt_type="call", rf=0.05)
    assert isinstance(res, dbc.Alert)
    assert "strictly positive" in res.children

def test_run_roll_monitor_graceful_fallback():
    # Missing / empty pair data
    res = run_roll_monitor(1, pair="INVALID_PAIR", target="3M", roll="1M", lookback=30)
    assert res is not None
    assert isinstance(res[0], (dbc.Alert, str))

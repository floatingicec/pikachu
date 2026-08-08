import pytest
import numpy as np
from src.pricing.mc_options_pricer import run_options_simulation

def test_run_options_simulation_routes_barrier_to_quantlib():
    res = run_options_simulation(
        S0=100.0,
        K=100.0,
        T=1.0,
        r=0.05,
        sigma=0.20,
        option_type='call',
        engine='quantlib',
        barrier=120.0,
        barrier_type='knockout',
        barrier_direction='up'
    )
    
    assert res['price'] > 0
    assert 'Delta' in res['greeks']

def test_run_options_simulation_routes_barrier_to_mc():
    res = run_options_simulation(
        S0=100.0,
        K=100.0,
        T=1.0,
        r=0.05,
        sigma=0.20,
        option_type='call',
        engine='monte_carlo',
        n_paths=1000,
        n_steps=50,
        seed=42,
        barrier=120.0,
        barrier_type='knockout',
        barrier_direction='up'
    )
    
    assert res['price'] > 0
    assert 'Delta' in res['greeks']

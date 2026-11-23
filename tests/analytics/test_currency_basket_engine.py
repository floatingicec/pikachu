import pytest
import pandas as pd
import numpy as np
from datetime import date, timedelta

from src.analytics.engines.currency_basket_engine import (
    CurrencyBasketEngine,
    BASKET_DEFINITIONS,
)


def test_custom_basket_weights_and_normalization():
    # Construct synthetic USD cross rates for testing
    dates = pd.date_range(end=date.today(), periods=30, freq='B')
    df_spots = pd.DataFrame(index=dates)
    # USD rates (USD per unit of CCY)
    df_spots['USD'] = 1.0
    df_spots['EUR'] = 1.08 + np.linspace(0, 0.02, 30)
    df_spots['JPY'] = 1.0 / (155.0 + np.linspace(0, -2, 30))
    df_spots['CNY'] = 1.0 / (7.25 + np.linspace(0, 0.05, 30))
    df_spots['SGD'] = 1.0 / (1.35 + np.linspace(0, 0.01, 30))
    df_spots['THB'] = 1.0 / (36.5 + np.linspace(0, -0.5, 30))
    df_spots['TWD'] = 1.0 / (32.4 + np.linspace(0, 0.2, 30))

    # Test custom components and weights
    custom_weights = {'EUR': 0.50, 'JPY': 0.30, 'USD': 0.20}
    base_date = str(dates[10].date())

    s = CurrencyBasketEngine.compute_basket_series(
        df_spots,
        basket_key='SGD',
        custom_weights=custom_weights,
        base_date=base_date,
    )

    assert not s.empty
    assert len(s) == 30
    # On the chosen base_date, the basket level must equal 100.0 exactly
    assert pytest.approx(s.loc[base_date], 1e-4) == 100.0


def test_independent_base_dates_for_each_basket():
    dates = pd.date_range(end=date.today(), periods=50, freq='B')
    df_spots = pd.DataFrame(index=dates)
    df_spots['USD'] = 1.0
    df_spots['EUR'] = 1.08
    df_spots['JPY'] = 1.0 / 155.0
    df_spots['CNY'] = 1.0 / 7.25
    df_spots['SGD'] = 1.0 / 1.35
    df_spots['THB'] = 1.0 / 36.5
    df_spots['TWD'] = 1.0 / 32.4

    date_cfets = str(dates[5].date())
    date_thb = str(dates[15].date())
    date_sgd = str(dates[25].date())
    date_twd = str(dates[35].date())

    s_cfets = CurrencyBasketEngine.compute_basket_series(df_spots, 'CFETS', base_date=date_cfets)
    s_thb = CurrencyBasketEngine.compute_basket_series(df_spots, 'THB', base_date=date_thb)
    s_sgd = CurrencyBasketEngine.compute_basket_series(df_spots, 'SGD', base_date=date_sgd)
    s_twd = CurrencyBasketEngine.compute_basket_series(df_spots, 'TWD', base_date=date_twd)

    assert pytest.approx(s_cfets.loc[date_cfets], 1e-4) == 100.0
    assert pytest.approx(s_thb.loc[date_thb], 1e-4) == 100.0
    assert pytest.approx(s_sgd.loc[date_sgd], 1e-4) == 100.0
    assert pytest.approx(s_twd.loc[date_twd], 1e-4) == 100.0


def test_custom_base_level_normalization():
    dates = pd.date_range(end=date.today(), periods=30, freq='B')
    df_spots = pd.DataFrame(index=dates)
    df_spots['USD'] = 1.0
    df_spots['EUR'] = 1.08 + np.linspace(0, 0.02, 30)
    df_spots['JPY'] = 1.0 / (155.0 + np.linspace(0, -2, 30))
    df_spots['CNY'] = 1.0 / (7.25 + np.linspace(0, 0.05, 30))

    base_date = str(dates[10].date())
    s_100 = CurrencyBasketEngine.compute_basket_series(
        df_spots,
        basket_key='CFETS',
        base_date=base_date,
        base_level=100.0
    )
    s_custom = CurrencyBasketEngine.compute_basket_series(
        df_spots,
        basket_key='CFETS',
        base_date=base_date,
        base_level=98.50
    )

    assert pytest.approx(s_100.loc[base_date], 1e-4) == 100.0
    assert pytest.approx(s_custom.loc[base_date], 1e-4) == 98.50
    # Proportional scaling invariant across all dates
    assert np.allclose(s_custom.values / s_100.values, 0.985, atol=1e-5)



def test_fetch_basket_forward_curve_with_dynamic_tenors():
    # Test that requesting a subset of tenors works properly
    selected_tenors = ('1M', '6M')
    curve_res = CurrencyBasketEngine.fetch_basket_forward_curve(
        'CFETS',
        tenors=selected_tenors,
    )
    if curve_res:  # If market data connection is live
        curve_items = curve_res.get('curve', [])
        found_tenors = [item['tenor'] for item in curve_items]
        for t in found_tenors:
            assert t in selected_tenors

def test_trade_idea_hedges_synthesize_cross_pairs():
    idea_thb = CurrencyBasketEngine.generate_forward_basket_trade_idea('THB', tenor='6M')
    if idea_thb:
        hedges = idea_thb.get('hedges', [])
        assert len(hedges) > 0
        for h in hedges:
            assert 'cross_pair' in h
            assert 'formula' in h
            assert 'USD/USD' not in h['outright_leg']
            if h['constituent'] == 'USD':
                assert h['cross_pair'] == 'THB/USD'
                assert 'USD/THB' in h['outright_leg'] or 'THB/USD' in h['outright_leg']
            elif h['constituent'] == 'SGD':
                assert h['cross_pair'] == 'THB/SGD'
                assert 'THBUSD * USDSGD' in h['formula']

def test_all_baskets_forward_curve_calculation():
    """Verify forward curve calculation for all benchmark baskets."""
    for b_key in ['CFETS', 'SGD', 'THB', 'TWD']:
        fwd_res = CurrencyBasketEngine.fetch_basket_forward_curve(b_key, tenors=('1M', '3M', '6M', '12M'))
        if fwd_res:
            assert fwd_res['basket'] == b_key
            assert fwd_res['spot_level'] == 100.0
            curve = fwd_res.get('curve', [])
            assert len(curve) > 0
            for pt in curve:
                assert 'tenor' in pt
                assert 'forward_level' in pt
                assert 'forward_points_pips' in pt
                assert 'implied_carry_pa' in pt
                # Forward points in pips must equal (forward_level - spot_level) * 100
                expected_pips = round((pt['forward_level'] - 100.0) * 100.0, 2)
                assert pytest.approx(pt['forward_points_pips'], 0.1) == expected_pips



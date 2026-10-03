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

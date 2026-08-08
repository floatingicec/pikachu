import pytest
import pandas as pd
import numpy as np
import datetime as dt
from src.data.fx_basket import FXBasket

def test_fx_basket_static_weights():
    basket = FXBasket("TestBasket", {"EUR": 0.5, "JPY": 0.5}, base_ccy="USD")
    assert not basket._is_dynamic
    assert basket.weights == {"EUR": 0.5, "JPY": 0.5}
    assert basket._currencies == ["EUR", "JPY"]

def test_fx_basket_dynamic_weights():
    dates = pd.date_range("2026-01-01", periods=3)
    weights_df = pd.DataFrame(
        {"EUR": [0.6, 0.5, 0.4], "JPY": [0.4, 0.5, 0.6]},
        index=dates
    )
    
    basket = FXBasket("TestDynamic", weights_df, base_ccy="USD")
    assert basket._is_dynamic
    assert basket._currencies == ["EUR", "JPY"]
    
    # Check that weights were assigned correctly
    pd.testing.assert_frame_equal(basket.weights, weights_df)
    

# tests/dashboard/test_rates_forward_rv_engine.py
import numpy as np
import pandas as pd
import pytest
from src.dashboard.engines.rates_forward_rv_engine import (
    compute_rates_forward_rv_matrix,
    RatesForwardRVResult,
)


def test_rates_forward_rv_engine_basic():
    currencies = ["USD", "EUR", "GBP", "AUD", "NZD", "SGD", "HKD", "KRW"]
    dates = pd.date_range("2023-01-01", periods=300, freq="B")
    
    # Generate mock swap rate curves per currency across tenors 1Y, 2Y, 3Y, 5Y, 10Y, 30Y
    history_dict = {}
    for c in currencies:
        base_rate = 3.0 + np.random.rand() * 2.0
        tenors_data = {}
        for t in ["1Y", "2Y", "3Y", "5Y", "10Y", "30Y"]:
            t_num = float(t.replace("Y", ""))
            slope = t_num * 0.05
            noise = np.cumsum(np.random.randn(300)) * 0.02
            tenors_data[t] = base_rate + slope + noise
        history_dict[c] = pd.DataFrame(tenors_data, index=dates)

    res = compute_rates_forward_rv_matrix(history_dict)

    assert isinstance(res, RatesForwardRVResult)
    assert not res.price_matrix.empty
    assert not res.net_change_matrix.empty
    assert not res.rankings_df.empty
    assert "USD" in res.price_matrix.index
    assert "1Y" in res.price_matrix.columns
    assert "1Y1Y" in res.price_matrix.columns
    assert "2Y1Y" in res.price_matrix.columns
    assert "3Y2Y" in res.price_matrix.columns
    assert "5Y5Y" in res.price_matrix.columns
    assert "1Y1Y-1Y" in res.price_matrix.columns
    assert "5Y-2Y" in res.price_matrix.columns


def test_rates_forward_rv_engine_empty():
    res = compute_rates_forward_rv_matrix({})
    assert res.price_matrix.empty
    assert res.rankings_df.empty

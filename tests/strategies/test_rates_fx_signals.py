import pytest
import pandas as pd
import datetime as dt
from unittest.mock import patch, MagicMock
from types import SimpleNamespace
from src.strategies.rates_fx_signals import RatesFXSignalModel


class _Result:
    def __init__(self, data):
        self._data = data
        self.data = data

    def require_usable(self):
        return self._data


def test_lru_cache_load_prices(monkeypatch):
    model = RatesFXSignalModel()
    model._load_prices.cache_clear()

    calls = []
    prices_df = pd.DataFrame({
        'trade_date': pd.to_datetime(['2026-07-15']),
        'symbol': ['MOCK_SYMBOL'],
        'close_price': [1.5]
    })

    fake_dao = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(prices_df)
        )
    )
    monkeypatch.setattr('src.data.dao', fake_dao)
    monkeypatch.setattr('src.data.unified_dao', fake_dao)

    res1 = model._load_prices("MOCK_SYMBOL")
    assert len(calls) == 1

    res2 = model._load_prices("MOCK_SYMBOL")
    assert len(calls) == 1  # Hit cache

    pd.testing.assert_series_equal(res1, res2)


def test_lru_cache_load_macro_score(monkeypatch):
    model = RatesFXSignalModel()
    model._load_macro_score.cache_clear()

    calls = []
    score_df = pd.DataFrame({'composite_score': [60.0]})

    fake_dao = SimpleNamespace(
        datasets=SimpleNamespace(
            load=lambda *args, **kwargs: calls.append(args) or _Result(score_df)
        )
    )
    monkeypatch.setattr('src.data.dao', fake_dao)
    monkeypatch.setattr('src.data.unified_dao', fake_dao)

    score1 = model._load_macro_score("US", "COMPOSITE_SCORE", dt.datetime(2026, 7, 15))
    assert len(calls) == 1

    score2 = model._load_macro_score("US", "COMPOSITE_SCORE", dt.datetime(2026, 7, 15))
    assert len(calls) == 1  # Hit cache

    assert score1 == score2 == 60.0

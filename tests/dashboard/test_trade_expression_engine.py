from datetime import datetime, timezone

import pandas as pd
import pytest

from src.dashboard.engines.trade_expression_engine import TradeExpressionEngine
from src.data.access import DataResult, DataStatus


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


class _Market:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def history(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


class _Datasets:
    def load(self, *args, **kwargs):
        raise AssertionError("non-FX expression must not request an FX-forward dataset")


class _DAO:
    def __init__(self, market_result):
        self.market = _Market(market_result)
        self.datasets = _Datasets()


def test_trade_expression_blocks_when_canonical_history_is_unavailable():
    engine = TradeExpressionEngine(
        data_access=_DAO(_result(None, DataStatus.UNAVAILABLE))
    )

    with pytest.raises(Exception, match="usable"):
        engine.evaluate_expressions("bullish", "SPX Index", 7000.0, 90)


def test_trade_expression_uses_dao_history_without_synthetic_fallback(monkeypatch):
    dates = pd.bdate_range("2026-05-01", periods=40)
    history = pd.DataFrame(
        {
            "trade_date": dates,
            "symbol": "SPX Index",
            "close_price": [6000 + index * 3 + (index % 3) for index in range(40)],
        }
    )
    fake_dao = _DAO(_result(history))

    from src.pricing.ql_opt import ql_opt

    monkeypatch.setattr(
        ql_opt,
        "van_opt",
        lambda **kwargs: {"price": 50.0, "delta": 0.5},
    )

    result = TradeExpressionEngine(data_access=fake_dao).evaluate_expressions(
        "bullish",
        "SPX Index",
        7000.0,
        90,
    )

    assert not result.empty
    assert result["Data Source"].eq("Unified DAO").all()
    assert "funding" in result["Data Warnings"].iloc[0].lower()
    assert fake_dao.market.calls[0]["symbols"] == ("SPX Index",)

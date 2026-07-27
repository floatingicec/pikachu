from __future__ import annotations

import inspect

import pandas as pd

from src.core import oms
from src.data.access.types import DataResult, DataStatus, DatasetPublishResult


def test_oms_has_no_engine_or_sql_client():
    source = inspect.getsource(oms)

    assert "get_pooled_engine" not in source
    assert "sqlalchemy" not in source


def test_trade_initiation_uses_latest_market_price_and_trading_namespace(monkeypatch):
    captured = {}

    class _Market:
        def history(self, **kwargs):
            assert kwargs["symbols"] == ("EURUSD Curncy",)
            return DataResult(
                data=pd.DataFrame(
                    [
                        {
                            "trade_date": "2026-07-27",
                            "symbol": "EURUSD Curncy",
                            "close_price": 1.17,
                        }
                    ]
                ),
                status=DataStatus.VALID,
            )

    class _Trading:
        def initiate_trade(self, request):
            captured["request"] = request
            return DatasetPublishResult(
                dataset_id="trading.active_trades",
                natural_key={
                    "trade_id": request.trade_id,
                    "signal_id": request.signal_id,
                },
                published_at=request.timestamp,
                records_updated=2,
            )

    class _DAO:
        market = _Market()
        trading = _Trading()

    monkeypatch.setattr(oms, "dao", _DAO(), raising=False)

    trade_id = oms.SQLOMS().initiate_trade("EURUSD", "LONG", 1.2, 0.8, -0.1)

    assert trade_id == captured["request"].trade_id
    assert captured["request"].entry_rate == 1.17

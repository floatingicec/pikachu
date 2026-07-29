from __future__ import annotations

import pandas as pd
import pytest
from datetime import datetime, timezone

from src.data.access.requests import PortfolioTradeRequest, TradeInitiationRequest
from src.data.access.trading import SQLTradingRepository, TradingService
from src.data.access.types import DataStatus, DataUnavailableError


class _TradingRepository:
    def __init__(
        self,
        *,
        signals: pd.DataFrame | None = None,
        positions: pd.DataFrame | None = None,
        error: Exception | None = None,
    ):
        self.signal_frame = signals
        self.position_frame = positions
        self.error = error
        self.strategy_ids: list[str | None] = []
        self.portfolio_ids: list[str] = []

    def signals(self, strategy_id: str | None = None) -> pd.DataFrame:
        self.strategy_ids.append(strategy_id)
        if self.error is not None:
            raise self.error
        assert self.signal_frame is not None
        return self.signal_frame

    def positions(self, portfolio_id: str) -> pd.DataFrame:
        self.portfolio_ids.append(portfolio_id)
        if self.error is not None:
            raise self.error
        assert self.position_frame is not None
        return self.position_frame


def test_trading_reads_are_routed_to_repository():
    signals = pd.DataFrame([{"strategy": "carry", "pair": "EURUSD"}])
    positions = pd.DataFrame([{"trade_id": 1, "pair": "EURUSD"}])
    repository = _TradingRepository(signals=signals, positions=positions)
    service = TradingService(repository)

    signal_result = service.signals("carry")
    position_result = service.positions("main")

    assert signal_result.require_usable().equals(signals)
    assert position_result.require_usable().equals(positions)
    assert repository.strategy_ids == ["carry"]
    assert repository.portfolio_ids == ["main"]


def test_trading_storage_failure_is_not_reported_as_empty_success():
    service = TradingService(_TradingRepository(error=RuntimeError("database offline")))

    result = service.positions()

    assert result.status is DataStatus.UNAVAILABLE
    assert result.warnings[0].severity == "critical"
    assert result.warnings[0].details["reason"] == "RuntimeError"
    with pytest.raises(DataUnavailableError):
        result.require_usable()


def test_trade_initiation_publishes_signal_and_trade_atomically():
    executions = []

    class _Result:
        rowcount = 1

    class _Connection:
        def execute(self, statement, params):
            executions.append((str(statement), params))
            return _Result()

    class _Transaction:
        def __enter__(self):
            return _Connection()

        def __exit__(self, exc_type, exc_value, traceback):
            return False

    class _Engine:
        def begin(self):
            return _Transaction()

    request = TradeInitiationRequest(
        trade_id="trade-1",
        signal_id="signal-1",
        timestamp=datetime(2026, 7, 28, tzinfo=timezone.utc),
        pair="EURUSD",
        direction="LONG",
        entry_rate=1.17,
        strategy="carry",
        confidence=60.0,
        rationale="validated signal",
    )

    result = SQLTradingRepository(_Engine()).initiate_trade(request)

    assert result.records_updated == 2
    assert len(executions) == 2
    assert "fx_signal_log" in executions[0][0]
    assert "fx_active_trades" in executions[1][0]
    assert executions[1][1]["entry_rate"] == 1.17


def test_portfolio_trade_updates_journal_and_position_atomically():
    executions = []

    class _Result:
        rowcount = 1

        def fetchone(self):
            return None

    class _Connection:
        def execute(self, statement, params):
            executions.append((str(statement), params))
            return _Result()

    class _Transaction:
        def __enter__(self):
            return _Connection()

        def __exit__(self, exc_type, exc_value, traceback):
            return False

    class _Engine:
        def begin(self):
            return _Transaction()

    request = PortfolioTradeRequest(
        portfolio_id=7,
        ticker="SPX Index",
        trade_type="BUY",
        quantity=10,
        price=6300.0,
        notes="PM approved",
    )

    result = SQLTradingRepository(_Engine()).record_portfolio_trade(request)

    assert result.records_updated == 2
    assert len(executions) == 3
    assert "portfolio_trades" in executions[0][0]
    assert "portfolio_positions" in executions[1][0]
    assert "portfolio_positions" in executions[2][0]

from __future__ import annotations

import pandas as pd
import pytest

from src.data.access.trading import TradingService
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

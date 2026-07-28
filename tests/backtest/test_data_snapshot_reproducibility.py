from datetime import date, datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from src.backtest.portfolio_backtester import PortfolioBacktester
from src.data.access.context import DataAccessContext, snapshot_context
from src.data.access.facade import DAOComponents, UnifiedDAO
from src.data.access.requests import HistoryRequest
from src.data.access.types import AccessPolicy, DataLineage, DataResult, DataStatus


class _Result:
    def __init__(self, data=None, snapshot_id=None, lineage=(), error=None):
        self._data = data
        self.snapshot_id = snapshot_id
        self.lineage = lineage
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data


def test_market_read_reuses_pinned_snapshot():
    calls = []
    frame_v1 = pd.DataFrame(
        {"USGG10YR Index": [4.1]},
        index=pd.to_datetime(["2026-07-28"]),
    )
    frame_v2 = pd.DataFrame(
        {"USGG10YR Index": [4.9]},
        index=pd.to_datetime(["2026-07-28"]),
    )

    def mock_history(req: HistoryRequest):
        calls.append(req)
        if req.snapshot_id == "snap_v1":
            return _Result(frame_v1, snapshot_id="snap_v1")
        if len(calls) == 1:
            return _Result(frame_v1, snapshot_id="snap_v1")
        return _Result(frame_v2, snapshot_id="snap_v2")

    dao = UnifiedDAO(factory=lambda: DAOComponents(query=SimpleNamespace(history=mock_history)))

    with dao.snapshot_context() as context:
        first = dao.market.history(
            symbols=("USGG10YR Index",),
            start=date(2026, 7, 28),
            end=date(2026, 7, 28),
            data_context=context,
        ).require_usable()
        snapshot_ids = dict(context.snapshot_ids)

    assert snapshot_ids == {"market.daily_prices": "snap_v1"}

    pinned = DataAccessContext.pinned(snapshot_ids)
    second = dao.market.history(
        symbols=("USGG10YR Index",),
        start=date(2026, 7, 28),
        end=date(2026, 7, 28),
        data_context=pinned,
    ).require_usable()

    pd.testing.assert_frame_equal(first, second)
    assert calls[1].snapshot_id == "snap_v1"


def test_backtest_records_snapshot_ids():
    frame = pd.DataFrame(
        {"USGG10YR Index": [4.2]},
        index=pd.to_datetime(["2026-07-28"]),
    )
    dao = UnifiedDAO(
        factory=lambda: DAOComponents(
            query=SimpleNamespace(history=lambda _req: _Result(frame, snapshot_id="snap_backtest_789"))
        )
    )

    context = DataAccessContext(policy=AccessPolicy.BACKTEST)
    backtester = PortfolioBacktester(
        date(2026, 7, 28),
        date(2026, 7, 28),
        data_access=dao,
        data_context=context,
    )
    backtester.add_trade("t1", "future", {"entry_date": date(2026, 7, 28), "spot_ticker": "USGG10YR Index", "rf_ticker": "USGG10YR Index", "fut_ticker": "USGG10YR Index", "notional": 1000, "entry_price": 100, "expiry": date(2026, 8, 28), "multiplier": 1, "position": "long"})

    backtester.run_backtest(data_context=context)
    assert backtester.data_snapshot_ids == {"market.daily_prices": "snap_backtest_789"}


def test_backtest_never_selects_version_available_after_cutoff():
    cutoff = datetime(2026, 7, 21, tzinfo=timezone.utc)
    lineage = (
        DataLineage(
            dataset_id="market.daily_prices",
            dataset_version="v1",
            contract_version=1,
            source="snapshot",
            available_at=datetime(2026, 7, 20, tzinfo=timezone.utc),
            raw_uri=None,
            content_hash="a" * 64,
        ),
    )
    res = _Result(
        pd.DataFrame({"USGG10YR Index": [4.0]}),
        snapshot_id="snap_cutoff",
        lineage=lineage,
    )

    dao = UnifiedDAO(factory=lambda: DAOComponents(query=SimpleNamespace(history=lambda _req: res)))

    context = DataAccessContext(policy=AccessPolicy.BACKTEST, knowledge_cutoff=cutoff)
    result = dao.market.history(
        symbols=("USGG10YR Index",),
        start=date(2026, 7, 20),
        end=date(2026, 7, 20),
        data_context=context,
    )
    assert all(line.available_at <= context.knowledge_cutoff for line in result.lineage)

# -*- coding: utf-8 -*-
from datetime import datetime, timezone
from types import SimpleNamespace
import pandas as pd
import pytest

from src.backtest.event_study_engine import EventStudyEngine
from src.data.access import DataResult, DataStatus


class _Result:
    def __init__(self, data, status=DataStatus.VALID):
        self._data = data
        self.status = status
        self.warnings = ()
        self.source = "test"
        self.retrieved_at = datetime.now(timezone.utc)

    def require_usable(self):
        if self.status is DataStatus.UNAVAILABLE or self._data is None:
            raise RuntimeError("Data access result is not usable")
        return self._data

    @property
    def data(self):
        return self._data


def _make_fake_dao(symbol, start_val=130.0, periods=150):
    dates = pd.bdate_range("2022-06-01", periods=periods)
    prices = pd.DataFrame(
        {
            symbol: [start_val + i * 0.1 for i in range(periods)],
        },
        index=dates,
    )
    return SimpleNamespace(
        reference=SimpleNamespace(resolve_canonical=lambda t: t),
        market=SimpleNamespace(
            history=lambda **kwargs: _Result(prices)
        ),
        datasets=SimpleNamespace(
            load=lambda *args, **kwargs: _Result(pd.DataFrame())
        ),
    )


def test_event_study_engine_invalid_pair():
    engine = EventStudyEngine()
    res = engine.run_event_study(
        asset_class="FX",
        ticker="INVALIDPAIR",
        trigger_dates=["2023-01-01"],
        direction="long",
        holding_months=3
    )
    assert res["success"] is False
    assert "not found" in res["msg"].lower() or "unavailable" in res["msg"].lower()


def test_event_study_engine_valid_fx_run():
    fake_dao = _make_fake_dao("USDJPY Curncy", start_val=131.0)
    engine = EventStudyEngine(data_access=fake_dao)
    res = engine.run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=["2022-06-15", "2022-09-21"],
        direction="long",
        holding_months=3,
        roll_time_cut="5pm_ny"
    )
    assert res["success"] is True
    assert "results_df" in res
    assert "summary" in res
    assert "avg_path" in res
    assert "drawdown_path" in res
    
    df = res["results_df"]
    assert not df.empty
    assert len(df) == 2
    assert "Total Return (bps)" in df.columns
    assert "P&L Path" in df.columns
    
    summary = res["summary"]
    assert "Sortino Ratio" in summary
    assert "Historical VaR (95%, bps)" in summary
    assert "CVaR (95%, bps)" in summary
    assert "Time Under Water (%)" in summary


def test_event_study_engine_valid_commodity_run():
    fake_dao = _make_fake_dao("GC1 Comdty", start_val=1800.0)
    engine = EventStudyEngine(data_access=fake_dao)
    res = engine.run_event_study(
        asset_class="Commodities",
        ticker="GOLD",
        trigger_dates=["2022-06-15", "2022-09-21"],
        direction="long",
        holding_months=3
    )
    assert res["success"] is True
    assert not res["results_df"].empty
    assert res["summary"]["Total Trades"] == 2

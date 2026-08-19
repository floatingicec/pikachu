from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from src.backtest.event_study_engine import EventStudyEngine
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
    def __init__(self, result):
        self.result = result
        self.calls = []

    def load(self, dataset_id, *, filters=None):
        self.calls.append((dataset_id, filters))
        return self.result


class _DAO:
    def __init__(self, market_result, dataset_result):
        self.market = _Market(market_result)
        self.datasets = _Datasets(dataset_result)


def test_event_study_uses_unified_dao_and_warns_when_carry_is_missing():
    dates = pd.bdate_range("2024-01-02", periods=45)
    prices = pd.DataFrame(
        {
            "trade_date": dates,
            "symbol": "JPY Curncy",
            "close_price": range(100, 145),
        }
    )
    fake_dao = _DAO(
        _result(prices),
        _result(None, DataStatus.UNAVAILABLE),
    )

    result = EventStudyEngine(data_access=fake_dao).run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=["2024-01-02"],
        holding_months=1,
    )

    assert result["success"] is True
    assert result["data_source"] == "unified_dao"
    assert "carry" in " ".join(result["warnings"]).lower()
    assert result["results_df"]["Roll Return (bps)"].eq(0).all()
    assert fake_dao.market.calls
    assert fake_dao.datasets.calls[0][0] == "analytics.fx_carry.history"


def test_event_study_blocks_when_market_history_is_unavailable():
    fake_dao = _DAO(
        _result(None, DataStatus.UNAVAILABLE),
        _result(None, DataStatus.UNAVAILABLE),
    )

    result = EventStudyEngine(data_access=fake_dao).run_event_study(
        asset_class="Equities",
        ticker="SPX",
        trigger_dates=["2024-01-02"],
        holding_months=1,
    )

    assert result["success"] is False
    assert "unified dao" in result["msg"].lower()


def test_explicit_canonical_roll_blocks_instead_of_becoming_zero():
    dates = pd.bdate_range("2024-01-02", periods=45)
    prices = pd.DataFrame({"USDJPY Curncy": 150.0}, index=dates)
    fake_dao = _DAO(_result(prices), _result(None, DataStatus.UNAVAILABLE))

    result = EventStudyEngine(data_access=fake_dao).run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=["2024-01-02"],
        holding_months=1,
        roll_mode="canonical_annualized_bps",
    )

    assert result["success"] is False
    assert "canonical roll data" in result["msg"].lower()


def test_manual_annualized_roll_uses_calendar_days_without_loading_dataset():
    dates = pd.bdate_range("2024-01-02", periods=45)
    prices = pd.DataFrame({"USDJPY Curncy": 150.0}, index=dates)
    fake_dao = _DAO(_result(prices), _result(None, DataStatus.UNAVAILABLE))

    result = EventStudyEngine(data_access=fake_dao).run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=["2024-01-02"],
        holding_months=1,
        roll_mode="manual_annualized_bps",
        roll_value_bps=365.0,
    )

    assert result["success"] is True
    assert result["roll_status"] == "COMPLETE"
    assert result["results_df"].iloc[0]["Roll Return (bps)"] == 30.0
    assert fake_dao.datasets.calls == []
    vector = result["pnl_vectors"][0]
    assert vector["pnl_unit"].eq("bps").all()
    assert vector["daily_total_pnl"].sum() == 30.0
    assert vector["daily_roll_pnl"].sum() == 30.0

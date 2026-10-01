from datetime import datetime, timezone

import pandas as pd
import pytest

from src.analytics.engines.relative_value_engine import RelativeValueEngine
from src.dash_app.tabs import cross_asset_tab
from src.data.access import DataResult, DataStatus


class _Market:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def history(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


class _DAO:
    def __init__(self, result):
        self.market = _Market(result)


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


def test_relative_value_history_comes_from_unified_dao():
    dates = pd.bdate_range("2026-05-01", periods=35)
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "symbol": symbol,
                    "close_price": range(start, start + 35),
                }
            )
            for symbol, start in (("SPX Index", 100), ("NDX Index", 200))
        ],
        ignore_index=True,
    )
    data_access = _DAO(_result(frame))
    engine = RelativeValueEngine(data_access=data_access)

    actual = engine._fetch_pair_data("SPX Index", "NDX Index", 100)

    assert actual.columns.tolist() == ["SPX Index", "NDX Index"]
    assert len(actual) == 35
    assert data_access.market.calls[0]["symbols"] == (
        "SPX Index",
        "NDX Index",
    )


def test_relative_value_history_rejects_unavailable_data():
    engine = RelativeValueEngine(
        data_access=_DAO(_result(None, DataStatus.UNAVAILABLE))
    )

    with pytest.raises(Exception, match="usable"):
        engine._fetch_pair_data("SPX Index", "NDX Index", 100)


def test_relative_value_history_accepts_canonical_wide_dao_data():
    dates = pd.bdate_range("2026-05-01", periods=35)
    wide = pd.DataFrame(
        {"SPX Index": range(100, 135), "NDX Index": range(200, 235)},
        index=dates,
    )
    engine = RelativeValueEngine(data_access=_DAO(_result(wide)))

    actual = engine._fetch_pair_data("SPX Index", "NDX Index", 100)

    assert actual.equals(wide)


def test_cross_asset_layout_has_reachable_function_tabs():
    page = cross_asset_tab.layout()
    tabs = page.children[2]

    assert tabs.active_tab == "cross-asset-risk-regime-tab"
    assert [tab.tab_id for tab in tabs.children] == [
        "cross-asset-risk-regime-tab",
        "cross-asset-relative-value-tab",
        "cross-asset-cip-basis-tab",
        "cross-asset-funding-stress-tab",
        "cross-asset-fx-marfa-tab",
        "cross-asset-bnp-signals-tab",
    ]

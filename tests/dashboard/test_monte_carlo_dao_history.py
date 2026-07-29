from datetime import datetime, timezone

import pandas as pd
import pytest

from src.dash_app.tabs import monte_carlo_tab
from src.data.access import DataResult, DataStatus


class _Market:
    def __init__(self, result):
        self.result = result

    def history(self, **kwargs):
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


def test_portfolio_monte_carlo_history_comes_from_unified_dao():
    dates = pd.bdate_range("2026-05-01", periods=35)
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "symbol": ticker,
                    "close_price": range(100, 135),
                }
            )
            for ticker in ("SPX Index", "XAU Curncy")
        ],
        ignore_index=True,
    )

    prices = monte_carlo_tab._load_portfolio_history(
        ["SPX Index", "XAU Curncy"],
        dates.min(),
        dates.max(),
        data_access=_DAO(_result(frame)),
    )

    assert prices.columns.tolist() == ["SPX Index", "XAU Curncy"]
    assert len(prices) == 35


def test_portfolio_monte_carlo_rejects_unavailable_history():
    with pytest.raises(Exception, match="usable"):
        monte_carlo_tab._load_portfolio_history(
            ["SPX Index"],
            pd.Timestamp("2026-05-01"),
            pd.Timestamp("2026-06-30"),
            data_access=_DAO(_result(None, DataStatus.UNAVAILABLE)),
        )


def test_monte_carlo_layout_has_an_explicit_active_tab():
    page = monte_carlo_tab.layout()
    tabs = page.children[1]

    assert tabs.active_tab == "mc-price-paths-tab"
    assert [tab.tab_id for tab in tabs.children] == [
        "mc-price-paths-tab",
        "mc-portfolio-risk-tab",
        "mc-options-pricer-tab",
        "mc-fx-forward-tab",
    ]

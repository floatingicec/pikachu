import inspect
from types import SimpleNamespace

import pandas as pd
import pytest

from src.backtest.portfolio_backtester import PortfolioBacktester
from src.data.access.types import AccessPolicy


class _Result:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data


def test_ticker_cache_loads_canonical_history_once():
    calls = []
    frame = pd.DataFrame(
        {"HDSW2 Curncy": [4.1, 4.2]},
        index=pd.to_datetime(["2026-07-27", "2026-07-28"]),
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(frame)
        )
    )
    backtester = PortfolioBacktester(
        pd.Timestamp("2026-07-27").date(),
        pd.Timestamp("2026-07-28").date(),
        data_access=fake,
    )

    assert backtester.get_historical_price(
        "HDSW2 Curncy",
        pd.Timestamp("2026-07-28").date(),
    ) == 4.2
    assert len(calls) == 1
    assert calls[0]["symbols"] == ("HDSW2 Curncy",)
    assert calls[0]["policy"] is AccessPolicy.ANALYSIS


def test_missing_structural_history_raises_instead_of_hkd_mock():
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **_kwargs: _Result(
                error=RuntimeError("curve unavailable")
            )
        )
    )
    backtester = PortfolioBacktester(
        pd.Timestamp("2026-07-27").date(),
        pd.Timestamp("2026-07-28").date(),
        data_access=fake,
    )

    with pytest.raises(RuntimeError, match="curve unavailable"):
        backtester.get_historical_price(
            "HDSW2 Curncy",
            pd.Timestamp("2026-07-28").date(),
        )


def test_portfolio_backtester_has_no_private_cache_or_synthetic_curve_path():
    from src.backtest import portfolio_backtester

    source = inspect.getsource(portfolio_backtester)
    assert "duckdb" not in source
    assert "_load_hkd_mock_data" not in source
    assert "hub.get" not in source
    assert "cache/tickers" not in source

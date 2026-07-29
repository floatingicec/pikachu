from types import SimpleNamespace

import pandas as pd
from dash import dcc, html

from src.dash_app.tabs import equity_tab
from src.data.access.types import AccessPolicy
from src.risk.regional_regime_detector import RegionalRegimeDetector


class _Result:
    def __init__(self, data):
        self._data = data

    def require_usable(self):
        return self._data


def _wide_history(symbols, periods=300):
    index = pd.date_range("2025-01-01", periods=periods, freq="D")
    return pd.DataFrame(
        {
            symbol: [
                100.0 + column * 10.0 + row * (1.0 + column / 100.0)
                for row in range(periods)
            ]
            for column, symbol in enumerate(symbols)
        },
        index=index,
    )


def test_equity_market_history_uses_analysis_policy_and_wide_contract():
    calls = []
    frame = _wide_history(("SPX Index",), periods=30)
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(frame)
        )
    )

    actual = equity_tab._market_history(
        ("SPX Index",),
        days=30,
        data_access=fake,
    )

    pd.testing.assert_frame_equal(actual, frame)
    assert calls[0]["policy"] is AccessPolicy.ANALYSIS


def test_equity_callbacks_consume_wide_dao_history(monkeypatch):
    def history(symbols, *, days, data_access=None):
        return _wide_history(tuple(symbols))

    monkeypatch.setattr(equity_tab, "_market_history", history)

    assert isinstance(equity_tab.compute_decomp(1), dcc.Graph)
    assert isinstance(equity_tab.compute_vol(1), dcc.Graph)
    assert isinstance(equity_tab.compute_em(1), html.Div)
    assert isinstance(
        equity_tab.generate_daily_stock_analysis(
            1,
            "SPX Index",
            "full",
        ),
        html.Div,
    )


def test_regional_regime_detector_consumes_wide_dao_history():
    symbols = ("SPX Index", "RTY Index")
    frame = _wide_history(symbols, periods=30)
    fake = SimpleNamespace(
        market=SimpleNamespace(history=lambda **_kwargs: _Result(frame))
    )

    actual = RegionalRegimeDetector(data_access=fake)._fetch_prices_from_db(
        list(symbols),
        lookback_days=30,
    )

    pd.testing.assert_frame_equal(actual, frame)


def test_equity_market_history_rejects_missing_requested_symbols():
    frame = _wide_history(("SPX Index",), periods=30)
    fake = SimpleNamespace(
        market=SimpleNamespace(history=lambda **_kwargs: _Result(frame))
    )

    try:
        equity_tab._market_history(
            ("SPX Index", "NDX Index"),
            days=30,
            data_access=fake,
        )
    except RuntimeError as exc:
        assert "NDX Index" in str(exc)
    else:
        raise AssertionError("Incomplete canonical equity history was accepted")

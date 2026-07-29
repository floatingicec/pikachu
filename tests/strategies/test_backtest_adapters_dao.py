import inspect
from types import SimpleNamespace

import pandas as pd
import pytest

from src.data.access.types import AccessPolicy
from src.strategies.backtest_adapters import (
    CrossFXVECMAdapter,
    GlobalRatesPCAAdapter,
    KRWFlowAdapter,
    VRPAdapter,
)


class _Result:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error

    def require_usable(self):
        if self._error is not None:
            raise self._error
        return self._data


def _base_prices():
    return pd.DataFrame(
        {"close_price": [100.0, 101.0, 102.0]},
        index=pd.to_datetime(["2026-07-24", "2026-07-27", "2026-07-28"]),
    )


def test_vrp_adapter_requires_canonical_vix_without_flat_fallback():
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **_kwargs: _Result(error=RuntimeError("VIX missing"))
        )
    )
    adapter = VRPAdapter({}, data_access=fake)

    with pytest.raises(RuntimeError, match="VIX missing"):
        adapter.generate_signals(_base_prices())


def test_rates_pca_requests_complete_curve_once():
    calls = []
    tickers = (
        "USGG2YR Index",
        "USGG10YR Index",
        "GTDEM2Y Govt",
        "GTDEM10Y Govt",
        "GTJPY2Y Govt",
        "GTJPY10Y Govt",
        "GTGBP2Y Govt",
        "GTGBP10Y Govt",
        "GTAUD2Y Govt",
        "GTAUD10Y Govt",
    )
    curve = pd.DataFrame(
        {ticker: [4.0, 4.1, 4.2] for ticker in tickers},
        index=_base_prices().index,
    )
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **kwargs: calls.append(kwargs) or _Result(curve)
        )
    )
    adapter = GlobalRatesPCAAdapter({}, data_access=fake)
    adapter.pca_model = SimpleNamespace(
        target_rates=list(tickers),
        generate_signal=lambda frame, **_kwargs: pd.DataFrame(
            {"target_position": [0, 1, 1]},
            index=frame.index,
        ),
    )

    adapter.generate_signals(_base_prices())

    assert len(calls) == 1
    assert calls[0]["symbols"] == tickers
    assert calls[0]["policy"] is AccessPolicy.BACKTEST


def test_krw_flow_adapter_does_not_replace_missing_flow_with_zero():
    fake = SimpleNamespace(
        market=SimpleNamespace(
            history=lambda **_kwargs: _Result(
                error=RuntimeError("Korean flow missing")
            )
        )
    )
    adapter = KRWFlowAdapter({}, data_access=fake)

    with pytest.raises(RuntimeError, match="Korean flow missing"):
        adapter.generate_signals(_base_prices())


def test_cross_fx_adapter_rejects_missing_second_leg():
    adapter = CrossFXVECMAdapter(
        {"symbol": "EURUSD", "leg2": "GBPUSD"},
    )

    with pytest.raises(RuntimeError, match="GBPUSD"):
        adapter.generate_signals(_base_prices())


def test_backtest_adapters_have_no_private_or_legacy_data_access():
    from src.strategies import backtest_adapters

    source = inspect.getsource(backtest_adapters)
    assert "data_loader" not in source
    assert "get_table_data" not in source
    assert ".fillna(15.0)" not in source
    assert "pd.Series(0, index=df.index)" not in source
    assert (
        "df_aligned[self.leg2_symbol] = df_aligned[self.leg1_symbol]"
        not in source
    )

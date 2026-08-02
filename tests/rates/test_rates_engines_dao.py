from datetime import datetime, timezone

import pandas as pd
import pytest

from src.data.access import DataResult, DataStatus
from src.pricing.inflation_engine import InflationEngine
from src.pricing.swap_pricer import SwapPricer
from src.risk.taylor_rule_engine import TaylorRuleEngine
from src.strategies.rate_decision import RateDecisionEngine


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

    def load(self, dataset_id, *, filters):
        self.calls.append((dataset_id, filters))
        return self.result


class _DAO:
    def __init__(self, market_result, dataset_result=None):
        self.market = _Market(market_result)
        self.datasets = _Datasets(dataset_result or market_result)


def _result(data, status=DataStatus.VALID):
    return DataResult(
        data=data,
        status=status,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )


def _history(symbols):
    return pd.DataFrame(
        {
            "trade_date": [pd.Timestamp("2026-07-27")] * len(symbols),
            "symbol": symbols,
            "close_price": [2.0 + index / 10 for index in range(len(symbols))],
        }
    )


def test_inflation_curve_uses_one_unified_market_request():
    probe = InflationEngine()
    symbols = tuple(
        probe.nominal_tickers.values()
    ) + tuple(probe.breakeven_tickers.values())
    access = _DAO(_result(_history(symbols)))
    engine = InflationEngine(data_access=access)

    actual = engine.generate_breakeven_curve()

    assert len(actual) == 7
    assert len(access.market.calls) == 1
    assert access.market.calls[0]["fields"] == ("close_price",)


def test_inflation_curve_accepts_wide_canonical_history():
    probe = InflationEngine()
    symbols = tuple(probe.nominal_tickers.values()) + tuple(probe.breakeven_tickers.values())
    frame = pd.DataFrame(
        {symbol: [2.0 + index / 10] for index, symbol in enumerate(symbols)},
        index=pd.DatetimeIndex(["2026-07-27"]),
    )
    engine = InflationEngine(data_access=_DAO(_result(frame)))

    actual = engine.generate_breakeven_curve()

    assert len(actual) == 7


def test_vanilla_swap_uses_canonical_par_rate():
    frame = _history(("USOSFR5 Curncy",))
    frame["close_price"] = 3.25
    access = _DAO(_result(frame))
    pricer = SwapPricer(data_access=access)

    actual = pricer.price_vanilla_swap(10_000_000, 0.03, 5, "USD")

    assert actual["par_rate"] == 0.0325
    assert access.market.calls[0]["symbols"] == ("USOSFR5 Curncy",)


def test_vanilla_swap_accepts_wide_canonical_par_rate_history():
    frame = pd.DataFrame(
        {"USOSFR5 Curncy": [3.25]},
        index=pd.DatetimeIndex(["2026-07-27"]),
    )
    pricer = SwapPricer(data_access=_DAO(_result(frame)))

    actual = pricer.price_vanilla_swap(10_000_000, 0.03, 5, "USD")

    assert actual["par_rate"] == 0.0325


def test_inflation_pricing_blocks_when_market_inputs_are_unavailable():
    unavailable = _result(None, DataStatus.UNAVAILABLE)
    engine = InflationEngine(data_access=_DAO(unavailable))

    with pytest.raises(RuntimeError, match="unavailable"):
        engine.price_zc_inflation_swap(1_000_000, 0.02, 5)


def test_rate_decision_uses_unified_market_history():
    symbols = tuple(f"FF{i} Comdty" for i in range(1, 13))
    access = _DAO(_result(_history(symbols)))
    engine = RateDecisionEngine(data_access=access)

    actual = engine.get_cme_fedwatch_probs()

    assert len(actual) == 12
    assert access.market.calls[0]["symbols"] == symbols


def test_taylor_rule_uses_governed_inputs_without_static_fallback():
    frame = pd.DataFrame(
        [
            {
                "country_code": "US",
                "report_date": "2026-07-27",
                "inflation": 2.7,
                "output_gap": -0.2,
                "policy_rate": 4.25,
                "source": "canonical",
            }
        ]
    )
    access = _DAO(_result(pd.DataFrame()), _result(frame))
    engine = TaylorRuleEngine(data_access=access)

    actual = engine.compute_taylor_rate("US")

    assert actual["inflation"] == 2.7
    assert actual["data_source"] == "canonical"
    assert access.datasets.calls == [
        ("macro.taylor.inputs.latest_all", {"region": None})
    ]


def test_taylor_rule_returns_no_analysis_when_inputs_are_unavailable():
    unavailable = _result(None, DataStatus.UNAVAILABLE)
    engine = TaylorRuleEngine(data_access=_DAO(unavailable, unavailable))

    assert engine.compute_all_countries().empty

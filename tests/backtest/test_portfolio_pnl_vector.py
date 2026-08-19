from __future__ import annotations

import datetime as dt

import pytest

from src.backtest.portfolio_backtester import PortfolioBacktester


class _DAO:
    pass


def _fx_trade(direction="long", roll_policy="hold_to_expiry"):
    return {
        "spot_ticker": "USDJPY Curncy",
        "p1m_ticker": "USDJPY1M Curncy",
        "p3m_ticker": "USDJPY3M Curncy",
        "entry_date": dt.date(2026, 1, 2),
        "expiry": dt.date(2026, 2, 2),
        "contract_rate": 150.0,
        "notional": 5_000_000.0,
        "direction": direction,
        "roll_policy": roll_policy,
        "roll_tenor_days": 30,
        "roll_cost_bps": 1.0,
        "funding_rate": 0.0,
    }


def test_fx_direction_changes_valuation_sign(monkeypatch):
    backtester = PortfolioBacktester(dt.date(2026, 1, 2), dt.date(2026, 1, 3), data_access=_DAO())
    prices = {
        "USDJPY Curncy": 151.0,
        "USDJPY1M Curncy": 0.0,
        "USDJPY3M Curncy": 0.0,
    }
    monkeypatch.setattr(backtester, "get_historical_price", lambda ticker, date_val: prices[ticker])

    long_value = backtester._value_fx(_fx_trade("long"), dt.date(2026, 1, 2))["npv"]
    short_value = backtester._value_fx(_fx_trade("short"), dt.date(2026, 1, 2))["npv"]

    assert short_value == pytest.approx(-long_value)


def test_constant_maturity_rolls_daily_and_exports_reconciled_vector(monkeypatch):
    start = dt.date(2026, 1, 2)
    end = dt.date(2026, 1, 5)
    backtester = PortfolioBacktester(start, end, data_access=_DAO())
    prices = {
        "USDJPY Curncy": 150.0,
        "USDJPY1M Curncy": 10.0,
        "USDJPY3M Curncy": 30.0,
    }
    monkeypatch.setattr(backtester, "get_historical_price", lambda ticker, date_val: prices[ticker])
    backtester.add_trade("USDJPY", "FX", _fx_trade(roll_policy="constant_maturity"))

    backtester.run_backtest()
    vector = backtester.get_pnl_vector(initial_capital=1_000_000.0)

    assert len(backtester.trades[0]["_roll_history"]) == 3
    assert vector["daily_roll_pnl"].iloc[:-1].lt(0.0).all()
    assert vector["daily_roll_pnl"].iloc[-1] == 0.0
    assert vector["data_status"].eq("NATIVE_UNCONVERTED").all()
    assert vector["native_currency"].eq("JPY").all()
    components = vector[
        [
            "daily_spot_pnl",
            "daily_carry_pnl",
            "daily_curve_pnl",
            "daily_roll_pnl",
            "daily_transaction_cost",
            "daily_fx_conversion_pnl",
            "daily_residual_pnl",
        ]
    ].sum(axis=1)
    assert components.tolist() == pytest.approx(vector["daily_total_pnl"].tolist())
    assert vector["cumulative_total_pnl"].iloc[-1] == pytest.approx(vector["daily_total_pnl"].sum())

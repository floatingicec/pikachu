"""Unit tests for FXOptionStraddleAdapter dynamic delta hedging and multi-leg blotter."""

import datetime as dt
import numpy as np
import pandas as pd
import pytest

from src.strategies.fx_option_straddle import FXOptionStraddleAdapter


def _make_dummy_price_df(n_bars: int = 50, s0: float = 1550.0):
    idx = pd.bdate_range("2026-07-01", periods=n_bars)
    np.random.seed(42)
    ret = np.random.normal(0, 0.003, n_bars)
    prices = s0 * np.exp(np.cumsum(ret))
    return pd.DataFrame({"close_price": prices}, index=idx)


def test_fx_option_straddle_generates_roll_and_position_ledgers():
    df = _make_dummy_price_df(45, s0=1550.0)
    params = {
        "tenor": "1M",
        "target_delta": 0.50,
        "hedge_freq": "daily_tokyo_fix",
        "roll_policy": "weekly_friday",
        "direction": "short",
        "hedge_lot_mode": "otc_exact",
        "initial_capital": 100000.0,
    }
    adapter = FXOptionStraddleAdapter(params)
    signals = adapter.generate_signals(df)

    assert not signals.empty
    assert "option_pnl" in signals.columns
    assert "hedge_pnl" in signals.columns

    # Check roll ledger
    assert hasattr(adapter, "roll_ledger")
    assert isinstance(adapter.roll_ledger, pd.DataFrame)
    assert not adapter.roll_ledger.empty
    assert "Roll #" in adapter.roll_ledger.columns
    assert "Call Strike" in adapter.roll_ledger.columns
    assert "Put Strike" in adapter.roll_ledger.columns
    assert "Option PnL ($)" in adapter.roll_ledger.columns
    assert "Hedge PnL ($)" in adapter.roll_ledger.columns
    assert "Net Cycle PnL ($)" in adapter.roll_ledger.columns
    assert len(adapter.roll_ledger) >= 5  # 45 business days has ~9 Friday rolls

    # Check daily position ledger
    assert hasattr(adapter, "daily_position_ledger")
    assert isinstance(adapter.daily_position_ledger, pd.DataFrame)
    assert len(adapter.daily_position_ledger) == len(df)
    assert "Option Delta" in adapter.daily_position_ledger.columns
    assert "Hedge Contracts" in adapter.daily_position_ledger.columns
    assert "Hedge Notional ($)" in adapter.daily_position_ledger.columns
    assert "Residual Delta" in adapter.daily_position_ledger.columns


def test_fx_option_straddle_futures_lot_sizing_vs_otc():
    df = _make_dummy_price_df(30, s0=1550.0)
    
    # OTC exact mode
    otc_adapter = FXOptionStraddleAdapter({
        "tenor": "1M",
        "target_delta": 0.50,
        "direction": "short",
        "hedge_lot_mode": "otc_exact",
        "initial_capital": 100000.0,
    })
    otc_adapter.generate_signals(df)
    otc_ledger = otc_adapter.daily_position_ledger
    # In OTC exact, residual delta is 0.0 (or negligible < 1e-6)
    assert (otc_ledger["Residual Delta"].abs() < 1e-4).all()

    # CME Standard $100k futures lot mode
    cme_adapter = FXOptionStraddleAdapter({
        "tenor": "1M",
        "target_delta": 0.50,
        "direction": "short",
        "hedge_lot_mode": "cme_std_100k",
        "initial_capital": 100000.0,
    })
    cme_adapter.generate_signals(df)
    cme_ledger = cme_adapter.daily_position_ledger
    # In CME mode, hedge contracts must be integers
    for contracts in cme_ledger["Hedge Contracts"]:
        assert float(contracts).is_integer()
    # Residual delta will deviate from zero due to contract indivisibility
    assert (cme_ledger["Residual Delta"].abs() > 0.0).any()

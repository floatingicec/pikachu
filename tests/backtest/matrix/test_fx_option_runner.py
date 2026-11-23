"""Tests for FX Option Runner (Fixed/Floating Strike, Delta-Hedged & DNT)."""

from __future__ import annotations

import ast
import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.backtest.matrix.types import FXPairDataset, MatrixConfig
from src.backtest.matrix.fx_option_runner import (
    run_fx_option_matrix,
    simulate_option_cohort,
)


def _make_pair_ds(spot_vals, vol_val=10.0, high_vals=None, low_vals=None):
    idx = pd.bdate_range("2025-01-02", periods=len(spot_vals))
    spot = pd.Series(spot_vals, index=idx, dtype=float)
    high = pd.Series(high_vals, index=idx, dtype=float) if high_vals is not None else spot * 1.002
    low = pd.Series(low_vals, index=idx, dtype=float) if low_vals is not None else spot * 0.998
    atm = pd.Series(vol_val, index=idx, dtype=float)
    rr = pd.Series(-0.5, index=idx, dtype=float)
    bf = pd.Series(0.3, index=idx, dtype=float)
    vols = {
        "1W": {"ATM": atm, "25R": rr, "25B": bf},
        "2W": {"ATM": atm, "25R": rr, "25B": bf},
        "1M": {"ATM": atm, "25R": rr, "25B": bf},
        "3M": {"ATM": atm, "25R": rr, "25B": bf},
    }
    return FXPairDataset(
        pair="EURUSD",
        spot=spot,
        high=high,
        low=low,
        carry_diff=pd.Series(0.0, index=idx, dtype=float),
        rd=pd.Series(0.03, index=idx, dtype=float),
        rf=pd.Series(0.03, index=idx, dtype=float),
        vols=vols,
        data_status="VALID",
        data_provenance="Full 3-Pt Smile",
    )


def test_fixed_strike_strangle_locks_strike_and_settles_exact_intrinsic():
    # Spot stays flat at 1.1000 for 25 days -> short 25D strangle expires worthless, keeps full premium - TC
    ds = _make_pair_ds([1.1000] * 25, vol_val=10.0)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1M"],
        strike_mode="fixed",
        moneyness_mode="delta",
        hedge_mode="unhedged",
        option_tc_vol_pts=0.0,
        include_dnt=False,
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    short_strangle = next(r for r in rows if r.strategy == "25D Strangle" and r.direction == "Short")
    ledger = details[short_strangle.row_id].trades_df
    assert len(ledger) == 1
    assert ledger["net_pnl"].iloc[0] > 0.0
    assert ledger["expiry_spot"].iloc[0] == 1.1000
    assert "P:" in ledger["locked_strikes"].iloc[0] and "C:" in ledger["locked_strikes"].iloc[0]


def test_floating_strike_rolls_and_collapses_when_roll_days_ge_horizon():
    # Spot trends steadily from 1.10 -> 1.16 over 25 days
    ds = _make_pair_ds(np.linspace(1.10, 1.16, 25), vol_val=10.0)
    cfg_float = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1M"],
        strike_mode="floating",
        floating_roll_days=5,
        hedge_mode="unhedged",
        option_tc_vol_pts=0.15,
        include_dnt=False,
    )
    rows_f, details_f = run_fx_option_matrix(ds, cfg_float)
    r_f = next(r for r in rows_f if r.strategy == "ATM Straddle" and r.direction == "Short")
    assert r_f.strike_mode == "Float-5D"
    assert len(details_f[r_f.row_id].trades_df) >= 4  # rolled every 5 days across 21d

    # Edge case: roll_days=21 on 1W (5d) horizon must collapse cleanly to Fixed
    cfg_collapse = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        strike_mode="floating",
        floating_roll_days=21,
        hedge_mode="unhedged",
        include_dnt=False,
    )
    rows_c, _ = run_fx_option_matrix(ds, cfg_collapse)
    r_c = next(r for r in rows_c if r.strategy == "ATM Straddle" and r.direction == "Short")
    assert r_c.strike_mode == "Fixed"


def test_daily_delta_hedged_short_straddle_profits_when_realized_vol_is_zero():
    ds = _make_pair_ds([1.1000] * 25, vol_val=12.0)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1M"],
        strike_mode="fixed",
        hedge_mode="delta_hedged",
        option_tc_vol_pts=0.0,
        spot_tc_bps=0.0,
        include_dnt=False,
    )
    rows, _ = run_fx_option_matrix(ds, cfg)
    r = next(
        r for r in rows
        if r.strategy == "ATM Straddle" and r.direction == "Short" and r.hedge_mode == "Delta-Hedged"
    )
    assert r.native_mean_trade_pnl > 0.0


def test_all_delta_structures_generated_long_and_short():
    ds = _make_pair_ds([1.1000] * 25, vol_val=10.0)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1M"],
        strike_mode="fixed",
        moneyness_mode="delta",
        hedge_mode="unhedged",
        include_dnt=False,
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    expected_strats = {
        "ATM Straddle", "25D Strangle", "10D Strangle", "35D Strangle", "15D Strangle",
        "25D Risk Reversal", "25D Butterfly", "50D/25D Call Spread", "50D/25D Put Spread",
        "ATM Call", "25D Call", "10D Call", "ATM Put", "25D Put", "10D Put",
    }
    actual_strats = {r.strategy for r in rows}
    assert expected_strats.issubset(actual_strats)
    for r in rows:
        assert r.direction in ("Long", "Short")
        assert r.native_unit == "% notional"
        assert r.row_id in details
        assert r.data_status == "VALID"


def test_fixed_pct_otm_structures_generated():
    ds = _make_pair_ds([1.1000] * 25, vol_val=10.0)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1M"],
        strike_mode="fixed",
        moneyness_mode="pct_otm",
        pct_otm_grid=(0.0, 0.01, 0.02),
        hedge_mode="unhedged",
        include_dnt=False,
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    actual_strats = {r.strategy for r in rows}
    assert "ATM Straddle" in actual_strats
    assert "±1.0% Strangle" in actual_strats
    assert "±2.0% Strangle" in actual_strats
    assert "±1.0% Risk Reversal" in actual_strats
    assert "+1.0% Call Spread" in actual_strats


def test_dnt_corridors_survival_and_knockout():
    # Spot moves up +1.2%, so ±1.0% corridor knocks out while ±2.5% corridor survives
    spots = [1.0000] * 5 + [1.0120] * 20
    highs = [s * 1.001 for s in spots]
    lows = [s * 0.999 for s in spots]
    ds = _make_pair_ds(spots, vol_val=8.0, high_vals=highs, low_vals=lows)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1M"],
        dnt_corridors=(0.01, 0.025),
        include_dnt=True,
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    dnt_10 = next(r for r in rows if r.strategy == "DNT ±1.0%" and r.direction == "Long")
    dnt_25 = next(r for r in rows if r.strategy == "DNT ±2.5%" and r.direction == "Long")
    assert dnt_10.native_unit == "% notional"
    assert dnt_25.native_unit == "% notional"
    # ±1.0% knocked out -> Long pays premium, gets 0 payoff -> net loss
    assert details[dnt_10.row_id].trades_df["net_pnl"].iloc[0] < 0.0
    # ±2.5% survived -> Long pays premium, gets 100 payoff -> net profit
    assert details[dnt_25.row_id].trades_df["net_pnl"].iloc[0] > 0.0


def test_hedge_mode_both_generates_unhedged_and_delta_hedged():
    ds = _make_pair_ds([1.1000] * 25, vol_val=10.0)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1M"],
        strike_mode="fixed",
        hedge_mode="both",
        include_dnt=False,
    )
    rows, _ = run_fx_option_matrix(ds, cfg)
    unhedged = [r for r in rows if r.hedge_mode == "Unhedged"]
    hedged = [r for r in rows if r.hedge_mode == "Delta-Hedged"]
    assert len(unhedged) > 0
    assert len(hedged) > 0
    assert len(unhedged) == len(hedged)


def test_fx_option_runner_handles_unavailable_and_missing_atm_vol():
    ds_invalid = FXPairDataset(
        pair="EURUSD",
        spot=pd.Series([1.10] * 25, index=pd.bdate_range("2025-01-02", periods=25)),
        vols={},
        data_status="UNAVAILABLE",
        data_provenance="DAO Unavailable",
    )
    cfg = MatrixConfig(windows=["1M"])
    rows, details = run_fx_option_matrix(ds_invalid, cfg)
    assert len(rows) > 0
    assert all(r.data_status == "UNAVAILABLE" for r in rows)
    assert all(r.row_id in details for r in rows)

    # Missing ATM vol in valid dataset
    ds_no_atm = _make_pair_ds([1.1000] * 25, vol_val=10.0)
    ds_no_atm.vols["1M"] = {}  # Empty vols for 1M
    rows_no_atm, _ = run_fx_option_matrix(ds_no_atm, cfg)
    assert all(r.data_status == "UNAVAILABLE" for r in rows_no_atm)


def test_fx_option_runner_signal_gating():
    ds = _make_pair_ds([1.1000] * 40, vol_val=10.0)
    cfg_sig = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        entry_mode="signal",
        signal_name="vrp",
        signal_threshold=100.0,  # Unreachable threshold -> 0 trades
        include_dnt=False,
    )
    rows, details = run_fx_option_matrix(ds, cfg_sig)
    for r in rows:
        assert r.n_trades == 0
        assert r.sharpe == 0.0


def test_fx_option_runner_overlapping_mode():
    ds = _make_pair_ds([1.1000] * 25, vol_val=10.0)
    cfg = MatrixConfig(
        start_date=ds.spot.index[0].date(),
        end_date=ds.spot.index[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        sampling_mode="overlapping",
        include_dnt=False,
    )
    rows, details = run_fx_option_matrix(ds, cfg)
    r = next(r for r in rows if r.strategy == "ATM Straddle" and r.direction == "Short")
    assert r.sampling_mode == "overlapping"
    assert len(details[r.row_id].trades_df) > 15


def test_all_functions_in_runner_under_50_lines():
    runner_path = Path("src/backtest/matrix/fx_option_runner.py")
    tree = ast.parse(runner_path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = node.end_lineno - node.lineno + 1
            assert length <= 50, f"Function {node.name} has {length} lines (> 50)"

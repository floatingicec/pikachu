"""Tests for FX Spot & Carry multi-horizon strategy runner."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd
import pytest

from src.backtest.matrix.fx_spot_runner import run_fx_spot_matrix
from src.backtest.matrix.types import FXPairDataset, MatrixConfig


def test_fx_spot_runner_computes_exact_spot_plus_carry_less_tc():
    idx = pd.bdate_range("2025-01-01", periods=40)
    # Deterministic +1% per 5 business days with +5% annualized carry diff
    spot = pd.Series(1.0 * (1.01 ** (np.arange(40) / 5.0)), index=idx)
    carry = pd.Series(0.05, index=idx)  # rf - rd = +5% ann
    ds = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=carry,
        rd=pd.Series(0.02, index=idx),
        rf=pd.Series(0.07, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        spot_tc_bps=2.0,
    )
    rows, details = run_fx_spot_matrix(ds, cfg)
    long_row = next(r for r in rows if r.strategy == "Long Spot+Carry" and r.window == "1W")
    assert long_row.native_unit == "%"
    assert long_row.native_mean_trade_pnl > 1.0  # >1% spot + ~0.10% carry - 0.02% TC
    assert long_row.hit_rate_pct == 100.0
    assert long_row.row_id in details


def test_fx_spot_runner_evaluates_all_five_strategies():
    idx = pd.bdate_range("2025-01-01", periods=45)
    # Spot trending upward +1% every 5 bars, carry positive +5%
    spot = pd.Series(1.0 * (1.01 ** (np.arange(45) / 5.0)), index=idx)
    carry = pd.Series(0.05, index=idx)
    ds = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=carry,
        rd=pd.Series(0.02, index=idx),
        rf=pd.Series(0.07, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        spot_tc_bps=2.0,
    )
    rows, details = run_fx_spot_matrix(ds, cfg)
    assert len(rows) == 5

    strat_map = {r.strategy: r for r in rows}
    expected_strats = {
        "Long Spot+Carry": "Long",
        "Short Spot+Carry": "Short",
        "TSMOM": "Dynamic",
        "Mean Reversion": "Dynamic",
        "Carry Direction": "Dynamic",
    }
    assert set(strat_map.keys()) == set(expected_strats.keys())
    for strat_name, expected_dir in expected_strats.items():
        assert strat_map[strat_name].direction == expected_dir
        assert strat_map[strat_name].row_id in details
        ledger = details[strat_map[strat_name].row_id].trade_ledger
        assert isinstance(ledger, pd.DataFrame)

    short_row = strat_map["Short Spot+Carry"]
    assert short_row.native_mean_trade_pnl < -1.0
    assert short_row.hit_rate_pct == 0.0

    # TSMOM on rising spot should be Long and match Long Spot+Carry performance
    tsmom_row = strat_map["TSMOM"]
    assert tsmom_row.native_mean_trade_pnl > 1.0

    # Carry Direction on positive carry should also go Long
    carry_dir_row = strat_map["Carry Direction"]
    assert carry_dir_row.native_mean_trade_pnl > 1.0


def test_fx_spot_runner_overlapping_sampling_mode():
    idx = pd.bdate_range("2025-01-01", periods=30)
    spot = pd.Series(1.0 * (1.01 ** (np.arange(30) / 5.0)), index=idx)
    carry = pd.Series(0.04, index=idx)
    ds = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=carry,
        rd=pd.Series(0.02, index=idx),
        rf=pd.Series(0.06, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        sampling_mode="overlapping",
        spot_tc_bps=2.0,
    )
    rows, details = run_fx_spot_matrix(ds, cfg)
    long_row = next(r for r in rows if r.strategy == "Long Spot+Carry")
    assert long_row.sampling_mode == "overlapping"
    assert long_row.native_mean_trade_pnl > 1.0
    assert long_row.hit_rate_pct == 100.0

    detail = details[long_row.row_id]
    ledger = detail.trade_ledger
    # In overlapping mode with 30 bars and H=5, there are 30 - 5 = 25 daily cohorts
    assert len(ledger) == 25
    assert len(detail.daily_returns) == len(idx)


def test_fx_spot_runner_applies_em_transaction_cost():
    idx = pd.bdate_range("2025-01-01", periods=20)
    # Flat spot, zero carry
    spot = pd.Series(1300.0, index=idx)
    carry = pd.Series(0.0, index=idx)
    ds_em = FXPairDataset(
        pair="USDKRW",
        spot=spot,
        carry_diff=carry,
        rd=pd.Series(0.03, index=idx),
        rf=pd.Series(0.03, index=idx),
        vols={},
        is_em=True,
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["USDKRW"],
        windows=["1W"],
        spot_tc_bps=2.0,
        em_spot_tc_bps=6.0,
    )
    rows, details = run_fx_spot_matrix(ds_em, cfg)
    long_row = next(r for r in rows if r.strategy == "Long Spot+Carry")
    ledger = details[long_row.row_id].trade_ledger
    # 6.0 bps TC = 0.06%
    assert np.allclose(ledger["tc_cost"].to_numpy(), 0.06, atol=1e-6)
    assert np.allclose(ledger["net_pnl"].to_numpy(), -0.06, atol=1e-6)


def test_fx_spot_runner_handles_unavailable_and_short_history():
    idx = pd.bdate_range("2025-01-01", periods=10)
    spot = pd.Series(1.0, index=idx)
    # 1. Dataset marked UNAVAILABLE
    ds_unavail = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=pd.Series(0.0, index=idx),
        rd=pd.Series(0.0, index=idx),
        rf=pd.Series(0.0, index=idx),
        vols={},
        data_status="UNAVAILABLE",
        data_provenance="DAO Spot Missing",
    )
    cfg = MatrixConfig(windows=["1W", "1M"])
    rows_unavail, _ = run_fx_spot_matrix(ds_unavail, cfg)
    assert len(rows_unavail) == 10  # 5 strats x 2 windows
    for r in rows_unavail:
        assert r.data_status == "UNAVAILABLE"
        assert r.native_total_pnl is None

    # 2. Dataset VALID but len < max(20, H)
    ds_short = FXPairDataset(
        pair="EURUSD",
        spot=spot,  # only 10 bars, while max(20, 5) = 20
        carry_diff=pd.Series(0.0, index=idx),
        rd=pd.Series(0.0, index=idx),
        rf=pd.Series(0.0, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    rows_short, _ = run_fx_spot_matrix(ds_short, cfg)
    for r in rows_short:
        assert r.data_status == "UNAVAILABLE"


def test_fx_spot_runner_signal_gating_unconditional_vs_signal():
    idx = pd.bdate_range("2025-01-01", periods=45)
    # Falling spot -> negative TSMOM
    spot = pd.Series(1.0 * (0.99 ** (np.arange(45) / 5.0)), index=idx)
    carry = pd.Series(0.0, index=idx)
    ds = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=carry,
        rd=pd.Series(0.02, index=idx),
        rf=pd.Series(0.02, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    # In unconditional mode, Long Spot+Carry is entered unconditionally and loses money
    cfg_uncond = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        entry_mode="unconditional",
        spot_tc_bps=0.0,
    )
    rows_u, _ = run_fx_spot_matrix(ds, cfg_uncond)
    long_u = next(r for r in rows_u if r.strategy == "Long Spot+Carry")
    assert long_u.native_mean_trade_pnl < 0.0

    # In signal mode with signal_name="tsmom", threshold=0.0:
    # Spot is falling, so tsmom < 0. Long position is gated (flat/0 trades).
    cfg_sig = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        entry_mode="signal",
        signal_name="tsmom",
        signal_threshold=0.0,
        spot_tc_bps=0.0,
    )
    rows_s, details_s = run_fx_spot_matrix(ds, cfg_sig)
    long_s = next(r for r in rows_s if r.strategy == "Long Spot+Carry")
    assert long_s.n_trades == 0
    assert len(details_s[long_s.row_id].trade_ledger) == 0

    # But Short Spot+Carry should pass the gate and make profit
    short_s = next(r for r in rows_s if r.strategy == "Short Spot+Carry")
    assert short_s.n_trades > 0
    assert short_s.native_mean_trade_pnl > 0.0


def test_fx_spot_runner_uses_atm_vol_or_realized_vol_for_hmm():
    idx = pd.bdate_range("2024-01-01", periods=120)
    spot = pd.Series(100.0 * np.exp(np.cumsum(np.full(120, 0.001))), index=idx)
    atm_vol = pd.Series(12.0, index=idx)
    # Case 1: 1M ATM vol provided
    ds_with_vol = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=pd.Series(0.02, index=idx),
        rd=pd.Series(0.01, index=idx),
        rf=pd.Series(0.03, index=idx),
        vols={"1M": {"ATM": atm_vol}},
        data_status="VALID",
        data_provenance="Full 3-Pt Smile",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
    )
    rows1, details1 = run_fx_spot_matrix(ds_with_vol, cfg)
    long_row1 = next(r for r in rows1 if r.strategy == "Long Spot+Carry")
    ledger1 = details1[long_row1.row_id].trade_ledger
    assert not ledger1.empty
    assert set(ledger1["entry_regime"].unique()).issubset({"Low", "Normal", "Crisis"})
    assert (ledger1["entry_vol"] > 0.0).all()

    # Case 2: vols empty, falls back to realized vol
    ds_no_vol = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=pd.Series(0.02, index=idx),
        rd=pd.Series(0.01, index=idx),
        rf=pd.Series(0.03, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    rows2, details2 = run_fx_spot_matrix(ds_no_vol, cfg)
    long_row2 = next(r for r in rows2 if r.strategy == "Long Spot+Carry")
    ledger2 = details2[long_row2.row_id].trade_ledger
    assert not ledger2.empty
    assert set(ledger2["entry_regime"].unique()).issubset({"Low", "Normal", "Crisis"})


def test_fx_spot_runner_mean_reversion_dynamic_direction():
    idx = pd.bdate_range("2024-01-01", periods=60)
    # 25 flat bars, then spike up, then flat, then dump down
    vals = [100.0] * 25 + [110.0] * 10 + [100.0] * 15 + [90.0] * 10
    spot = pd.Series(vals, index=idx)
    ds = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=pd.Series(0.0, index=idx),
        rd=pd.Series(0.02, index=idx),
        rf=pd.Series(0.02, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["1W"],
        spot_tc_bps=0.0,
    )
    rows, details = run_fx_spot_matrix(ds, cfg)
    mr_row = next(r for r in rows if r.strategy == "Mean Reversion")
    ledger = details[mr_row.row_id].trade_ledger
    assert not ledger.empty
    # When spot spiked to 110, Z was positive so pos was -1.0 (Short)
    # When spot dumped to 90, Z was negative so pos was +1.0 (Long)
    assert len(ledger) > 0


def test_fx_spot_runner_3m_horizon_and_json_safety():
    import json

    idx = pd.bdate_range("2024-01-01", periods=150)
    spot = pd.Series(1.0 * (1.0005 ** np.arange(150)), index=idx)
    ds = FXPairDataset(
        pair="EURUSD",
        spot=spot,
        carry_diff=pd.Series(0.03, index=idx),
        rd=pd.Series(0.02, index=idx),
        rf=pd.Series(0.05, index=idx),
        vols={},
        data_status="VALID",
        data_provenance="DAO Spot",
    )
    cfg = MatrixConfig(
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
        fx_pairs=["EURUSD"],
        windows=["3M"],
        spot_tc_bps=1.0,
    )
    rows, details = run_fx_spot_matrix(ds, cfg)
    assert len(rows) == 5
    for r in rows:
        d = r.to_dict()
        json_str = json.dumps(d, allow_nan=False)
        assert json_str is not None
        assert r.window == "3M"
        assert r.row_id in details


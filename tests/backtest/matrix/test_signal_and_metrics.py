"""Tests for zero-lookahead signals, causal HMM vol regimes, and unified metrics adapter."""

from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

from src.backtest.matrix.metrics_adapter import (
    build_strategy_window_row,
    slice_detail_by_regime,
)
from src.backtest.matrix.signal_regime import (
    compute_causal_hmm_regimes,
    compute_causal_signal,
)


def _sample_identity(**overrides: str) -> dict[str, str]:
    base = {
        "row_id": "test_1",
        "asset_class": "FX Spot",
        "instrument": "EURUSD",
        "strategy": "Long Spot+Carry",
        "direction": "Long",
        "moneyness": "Spot",
        "strike_mode": "N/A",
        "hedge_mode": "Unhedged",
        "window": "2W",
        "entry_mode": "unconditional",
        "sampling_mode": "non_overlapping",
    }
    base.update(overrides)
    return base


def test_causal_signal_and_hmm_have_zero_lookahead():
    idx = pd.bdate_range("2024-01-01", periods=140)
    rng = np.random.default_rng(7)
    spot = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0, 0.005, len(idx)))), index=idx)
    vol = pd.Series(8.0 + np.abs(rng.normal(0, 2.0, len(idx))), index=idx)

    sig_a = compute_causal_signal({"spot": spot, "iv": vol}, "vrp")
    reg_a = compute_causal_hmm_regimes(vol, min_history=60, refit_step=20)

    # Mutate future values after index 100
    spot_b, vol_b = spot.copy(), vol.copy()
    spot_b.iloc[101:] *= 2.5
    vol_b.iloc[101:] = 45.0
    sig_b = compute_causal_signal({"spot": spot_b, "iv": vol_b}, "vrp")
    reg_b = compute_causal_hmm_regimes(vol_b, min_history=60, refit_step=20)

    pd.testing.assert_series_equal(sig_a.iloc[:101], sig_b.iloc[:101])
    pd.testing.assert_series_equal(reg_a.iloc[:101], reg_b.iloc[:101])


def test_metrics_adapter_handles_zero_loss_and_single_trade_without_nan():
    idx = pd.bdate_range("2025-01-01", periods=10)
    daily = pd.Series([0.0] * 9 + [0.015], index=idx)
    trades = pd.DataFrame(
        [
            {
                "entry_date": idx[0],
                "expiry_date": idx[-1],
                "entry_spot": 1.1,
                "expiry_spot": 1.12,
                "locked_strikes": "ATM 1.10",
                "entry_vol": 0.08,
                "entry_regime": "Normal",
                "gross_pnl": 0.016,
                "carry_theta_pnl": 0.002,
                "hedge_pnl": 0.0,
                "tc_cost": 0.001,
                "net_pnl": 0.015,
            }
        ]
    )
    identity = _sample_identity()
    row, detail = build_strategy_window_row(
        identity, daily, trades, n_trials=20, native_unit="%", data_provenance="DAO Spot"
    )
    assert row.payoff_ratio is None
    assert row.sharpe == 0.0
    assert row.dsr == 0.0
    assert np.isfinite(row.sharpe) and np.isfinite(row.dsr) and np.isfinite(row.max_dd_pct)
    assert row.hit_rate_pct == 100.0
    assert len(detail.trade_ledger) == 1
    json.dumps(row.to_dict(), allow_nan=False)


def test_all_causal_signals_supported_and_zero_lookahead():
    idx = pd.bdate_range("2024-01-02", periods=90)
    rng = np.random.default_rng(42)
    base_map = {
        "spot": pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0005, 0.004, 90))), index=idx),
        "iv": pd.Series(10.0 + rng.normal(0, 1.0, 90), index=idx),
        "carry": pd.Series(0.02 + np.cumsum(rng.normal(0, 0.001, 90)), index=idx),
        "skew": pd.Series(-0.5 + rng.normal(0, 0.25, 90), index=idx),
        "fly": pd.Series(15.0 + rng.normal(0, 3.0, 90), index=idx),
    }
    mutated_map = {k: v.copy() for k, v in base_map.items()}
    for k in mutated_map:
        mutated_map[k].iloc[61:] = mutated_map[k].iloc[61:] * 5.0 + 50.0

    for name in ("tsmom", "mean_reversion", "vrp", "carry_z", "skew_z", "fly_z"):
        s_a = compute_causal_signal(base_map, name, window=20)
        s_b = compute_causal_signal(mutated_map, name, window=20)
        pd.testing.assert_series_equal(s_a.iloc[:61], s_b.iloc[:61])
        finite_part = s_a.dropna()
        assert len(finite_part) > 0
        assert np.isfinite(finite_part.to_numpy()).all()

    with pytest.raises(ValueError, match="Unsupported signal_name"):
        compute_causal_signal(base_map, "unknown_signal")


def test_causal_signal_economic_direction():
    idx = pd.bdate_range("2024-01-02", periods=30)
    rising = pd.Series(np.linspace(100.0, 120.0, 30), index=idx)
    tsmom = compute_causal_signal({"spot": rising}, "tsmom", window=10)
    assert tsmom.iloc[-1] > 0.0

    # Oversold dip below rolling mean should yield positive mean_reversion signal
    dip = pd.Series([100.0] * 25 + [100.0, 100.0, 100.0, 100.0, 92.0], index=idx)
    mr = compute_causal_signal({"spot": dip}, "mean_reversion", window=20)
    assert mr.iloc[-1] > 0.0

    # High IV over flat spot (RV ~ 0) yields positive VRP
    flat = pd.Series(100.0, index=idx)
    iv = pd.Series(12.0, index=idx)
    vrp = compute_causal_signal({"spot": flat, "iv": iv}, "vrp", window=10)
    assert vrp.iloc[-1] == pytest.approx(12.0, abs=1e-6)


def test_causal_hmm_regimes_warmup_classification_and_edge_cases():
    idx = pd.bdate_range("2023-01-02", periods=180)
    rng = np.random.default_rng(123)
    # 3 distinct regimes: Low (~5%), Normal (~12%), Crisis (~28%)
    raw = np.concatenate(
        [
            5.0 + rng.normal(0, 0.3, 30),
            12.0 + rng.normal(0, 0.4, 30),
            28.0 + rng.normal(0, 0.8, 30),
            5.0 + rng.normal(0, 0.3, 30),
            12.0 + rng.normal(0, 0.4, 30),
            28.0 + rng.normal(0, 0.8, 30),
        ]
    )
    vol = pd.Series(raw, index=idx)
    reg = compute_causal_hmm_regimes(vol, min_history=90, refit_step=15)

    # Warm-up prefix strictly "Normal"
    assert (reg.iloc[:90] == "Normal").all()
    assert set(reg.unique()).issubset({"Low", "Normal", "Crisis"})
    # Post-warmup blocks should distinguish Low and Crisis accurately
    assert (reg.iloc[95:120] == "Low").mean() >= 0.8
    assert (reg.iloc[155:180] == "Crisis").mean() >= 0.8

    # Prefix truncation must be bit-for-bit identical
    reg_prefix = compute_causal_hmm_regimes(vol.iloc[:130], min_history=90, refit_step=15)
    pd.testing.assert_series_equal(reg.iloc[:130], reg_prefix)

    # Degenerate inputs: empty, short, constant
    assert compute_causal_hmm_regimes(pd.Series(dtype=float)).empty
    short_reg = compute_causal_hmm_regimes(vol.iloc[:20], min_history=60)
    assert (short_reg == "Normal").all()
    const_reg = compute_causal_hmm_regimes(pd.Series(10.0, index=idx), min_history=60)
    assert (const_reg == "Normal").all()


def test_metrics_adapter_multi_trade_risk_normalization_and_dsr_scaling():
    idx = pd.bdate_range("2024-01-02", periods=100)
    rng = np.random.default_rng(99)
    # Positive drift native daily PnL in bps (e.g. rates butterfly)
    daily_bps = pd.Series(0.8 + rng.normal(0.0, 2.0, len(idx)), index=idx)
    trades = []
    for k in range(10):
        s_i = k * 10
        e_i = s_i + 9
        net = float(daily_bps.iloc[s_i : e_i + 1].sum())
        trades.append(
            {
                "entry_date": idx[s_i],
                "expiry_date": idx[e_i],
                "entry_spot": 4.2,
                "expiry_spot": 4.15,
                "locked_strikes": "2s5s10s",
                "entry_vol": 0.0,
                "entry_regime": ["Low", "Normal", "Crisis"][k % 3],
                "gross_pnl": net + 0.5,
                "carry_theta_pnl": 1.2,
                "hedge_pnl": 0.0,
                "tc_cost": 0.5,
                "net_pnl": net,
            }
        )
    trades_df = pd.DataFrame(trades)
    identity = _sample_identity(asset_class="Rates", instrument="USD_SOFR", strategy="2s5s10s Fly")

    row_1, detail = build_strategy_window_row(
        identity, daily_bps, trades_df, target_vol=0.10, n_trials=1, native_unit="bps", data_provenance="DAO USOSFR"
    )
    row_100, _ = build_strategy_window_row(
        identity, daily_bps, trades_df, target_vol=0.10, n_trials=100, native_unit="bps", data_provenance="DAO USOSFR"
    )

    assert row_1.native_unit == "bps"
    assert row_1.native_total_pnl == pytest.approx(float(daily_bps.sum()), rel=1e-9)
    assert row_1.native_mean_trade_pnl == pytest.approx(float(trades_df["net_pnl"].mean()), rel=1e-9)
    assert np.isfinite(row_1.ann_vol_pct) and row_1.ann_vol_pct > 0.0
    expected_sr = float(daily_bps.mean() / daily_bps.std(ddof=1) * math.sqrt(252.0))
    assert row_1.sharpe == pytest.approx(expected_sr, rel=1e-6)
    assert row_1.max_dd_pct <= 0.0
    assert row_1.dsr >= row_100.dsr
    assert set(detail.regime_stats.keys()) == {"Low", "Normal", "Crisis"}
    assert len(detail.dates) == len(idx)
    assert len(detail.native_equity) == len(idx)
    assert len(detail.vol_target_equity) == len(idx)
    assert len(detail.drawdown_pct) == len(idx)
    json.dumps(row_1.to_dict(), allow_nan=False)


def test_metrics_adapter_zero_vol_zero_trades_and_near_zero_pnl():
    idx = pd.bdate_range("2025-01-02", periods=20)
    zero_daily = pd.Series(0.0, index=idx)
    empty_trades = pd.DataFrame(
        columns=["entry_date", "expiry_date", "entry_regime", "carry_theta_pnl", "net_pnl"]
    )
    row, _ = build_strategy_window_row(
        _sample_identity(), zero_daily, empty_trades, n_trials=10, native_unit="% notional", data_provenance="DAO"
    )
    assert row.n_trades == 0
    assert row.sharpe == 0.0
    assert row.dsr == 0.0
    assert row.ann_vol_pct == 0.0
    assert row.carry_theta_share_pct == 0.0
    assert row.payoff_ratio is None
    json.dumps(row.to_dict(), allow_nan=False)

    # Two trades (<3) with offsetting PnL totaling ~0.0 -> sharpe=0, dsr=0, carry_theta_share=0
    two_trades = pd.DataFrame(
        [
            {"entry_date": idx[0], "expiry_date": idx[9], "entry_regime": "Low", "carry_theta_pnl": 0.005, "net_pnl": 0.01},
            {"entry_date": idx[10], "expiry_date": idx[19], "entry_regime": "Low", "carry_theta_pnl": 0.005, "net_pnl": -0.01},
        ]
    )
    offset_daily = pd.Series([0.0] * 9 + [0.01] + [0.0] * 9 + [-0.01], index=idx)
    row_two, _ = build_strategy_window_row(
        _sample_identity(), offset_daily, two_trades, n_trials=10, native_unit="%", data_provenance="DAO"
    )
    assert row_two.n_trades == 2
    assert row_two.sharpe == 0.0
    assert row_two.dsr == 0.0
    assert row_two.carry_theta_share_pct == 0.0
    assert row_two.payoff_ratio == pytest.approx(1.0, rel=1e-9)
    json.dumps(row_two.to_dict(), allow_nan=False)


def test_slice_detail_by_regime_partitions_and_handles_empty_regime():
    idx = pd.bdate_range("2025-01-02", periods=40)
    # 4 non-overlapping 10-day trades: 3 in Low (all wins), 1 in Normal (loss), 0 in Crisis
    daily = pd.Series(0.0, index=idx)
    trade_specs = [
        (0, 9, "Low", 0.020),
        (10, 19, "Low", 0.015),
        (20, 29, "Low", 0.010),
        (30, 39, "Normal", -0.008),
    ]
    rows_list = []
    for s_i, e_i, reg_name, pnl in trade_specs:
        daily.iloc[e_i] = pnl
        rows_list.append(
            {
                "entry_date": idx[s_i],
                "expiry_date": idx[e_i],
                "entry_regime": reg_name,
                "carry_theta_pnl": 0.002,
                "net_pnl": pnl,
            }
        )
    trades_df = pd.DataFrame(rows_list)
    row, detail = build_strategy_window_row(
        _sample_identity(), daily, trades_df, n_trials=5, native_unit="%", data_provenance="DAO Spot"
    )

    low_row = slice_detail_by_regime(detail, row, "Low")
    norm_row = slice_detail_by_regime(detail, row, "Normal")
    crisis_row = slice_detail_by_regime(detail, row, "Crisis")
    all_row = slice_detail_by_regime(detail, row, "All")

    assert low_row.n_trades == 3
    assert low_row.hit_rate_pct == 100.0
    assert low_row.payoff_ratio is None
    assert low_row.native_total_pnl == pytest.approx(0.045, rel=1e-9)
    assert np.isfinite(low_row.sharpe) and low_row.sharpe > 0.0

    assert norm_row.n_trades == 1
    assert norm_row.hit_rate_pct == 0.0
    assert norm_row.sharpe == 0.0
    assert norm_row.dsr == 0.0
    assert norm_row.native_total_pnl == pytest.approx(-0.008, rel=1e-9)

    assert crisis_row.n_trades == 0
    assert crisis_row.payoff_ratio is None
    assert crisis_row.sharpe == 0.0
    assert crisis_row.dsr == 0.0
    assert crisis_row.native_total_pnl == 0.0

    assert all_row.n_trades == row.n_trades
    assert all_row.native_total_pnl == pytest.approx(row.native_total_pnl, rel=1e-9)
    assert low_row.native_total_pnl + norm_row.native_total_pnl + crisis_row.native_total_pnl == pytest.approx(
        row.native_total_pnl, rel=1e-9
    )
    for sliced in (low_row, norm_row, crisis_row, all_row):
        json.dumps(sliced.to_dict(), allow_nan=False)


def test_metrics_adapter_five_wins_zero_losses_and_nan_inf_sanitization():
    idx = pd.bdate_range("2025-02-03", periods=25)
    daily = pd.Series([0.0] * 25, index=idx)
    win_pnls = [0.004, 0.008, 0.006, 0.010, 0.005]
    trades = []
    for k, pnl in enumerate(win_pnls):
        s_i, e_i = k * 5, k * 5 + 4
        daily.iloc[e_i] = pnl
        trades.append(
            {
                "entry_date": idx[s_i],
                "expiry_date": idx[e_i],
                "entry_regime": "Normal",
                "carry_theta_pnl": 0.001,
                "net_pnl": pnl,
            }
        )
    # Inject NaN and Inf into non-trade bars to confirm sanitization
    daily.iloc[1] = np.nan
    daily.iloc[2] = np.inf
    row, detail = build_strategy_window_row(
        _sample_identity(), daily, pd.DataFrame(trades), n_trials=5, native_unit="%", data_provenance="DAO"
    )
    assert row.n_trades == 5
    assert row.hit_rate_pct == 100.0
    assert row.payoff_ratio is None
    assert np.isfinite(row.sharpe) and row.sharpe > 0.0
    assert np.isfinite(row.dsr) and 0.0 <= row.dsr <= 1.0
    assert row.sortino == 0.0
    assert row.max_dd_pct == 0.0
    assert all(np.isfinite(detail.daily_returns))
    json.dumps(row.to_dict(), allow_nan=False)


def test_slice_detail_by_regime_fallback_without_precomputed_regime_stats():
    idx = pd.bdate_range("2025-03-03", periods=20)
    daily = pd.Series([0.0] * 9 + [0.02] + [0.0] * 9 + [-0.01], index=idx)
    trades = pd.DataFrame(
        [
            {"entry_date": idx[0], "expiry_date": idx[9], "entry_regime": "Low", "carry_theta_pnl": 0.003, "net_pnl": 0.02},
            {"entry_date": idx[10], "expiry_date": idx[19], "entry_regime": "Crisis", "carry_theta_pnl": 0.001, "net_pnl": -0.01},
        ]
    )
    row, detail = build_strategy_window_row(
        _sample_identity(), daily, trades, n_trials=1, native_unit="%", data_provenance="DAO"
    )
    precomputed = slice_detail_by_regime(detail, row, "Low")
    detail.regime_stats = {}
    recomputed = slice_detail_by_regime(detail, row, "Low")
    assert recomputed.n_trades == precomputed.n_trades == 1
    assert recomputed.native_total_pnl == pytest.approx(precomputed.native_total_pnl, rel=1e-9)
    assert recomputed.payoff_ratio is None
    assert recomputed.sharpe == 0.0 and recomputed.dsr == 0.0


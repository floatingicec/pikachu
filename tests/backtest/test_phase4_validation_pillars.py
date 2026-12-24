"""Unified Phase 2 (Step 3A) tests: Pillars 1, 3, 4, 5 (OOS Plateau), PromotionDecision & AST/zero-pickle."""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.backtest.data import BacktestData
from src.backtest.validation import (
    NAMED_CRISIS_WINDOWS,
    PromotionDecision,
    analyze_parameter_sensitivity,
    bootstrap_input_series_strategy,
    evaluate_strategy_promotion,
    run_cost_stress_from_pnl_vector,
    run_cost_stress_sweep,
    run_crisis_and_regime_stress,
    run_multiple_randomized_backtests,
)


def _make_multi_asset_bt_data(n: int = 320, start: str = "2020-01-02", seed: int = 101) -> BacktestData:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start, periods=n)
    t = np.arange(n)
    bt = BacktestData()
    for i, sym in enumerate(("EURUSD Curncy", "USDJPY Curncy", "GBPUSD Curncy")):
        px = 100.0 * np.exp(
            0.0004 * t + 0.08 * np.sin(2.0 * np.pi * t / (65.0 + 10.0 * i)) + np.cumsum(rng.normal(0.0, 0.005, size=n))
        )
        df = pd.DataFrame(
            {"open_price": px * 0.999, "high_price": px * 1.004, "low_price": px * 0.996, "close_price": px, "volume": 1e6},
            index=dates,
        )
        bt.load_from_dataframe(df, symbol=sym)
    return bt


def test_pillar1_pre_signal_input_block_bootstrap_determinism_and_provenance():
    bt = _make_multi_asset_bt_data(220, seed=11)
    r1 = bootstrap_input_series_strategy(
        bt, "sma_crossover", {"fast_period": 5, "slow_period": 20},
        method="stationary", n_bootstrap=20, block_size=10, symbol="EURUSD Curncy", seed=42,
    )
    r2 = bootstrap_input_series_strategy(
        bt, "sma_crossover", {"fast_period": 5, "slow_period": 20},
        method="stationary", n_bootstrap=20, block_size=10, symbol="EURUSD Curncy", seed=42,
    )
    assert r1["data_status"] == "VALID"
    assert r1["provenance"] == "RESAMPLED_CANONICAL_HISTORY"
    assert r1["sharpe"]["median"] == pytest.approx(r2["sharpe"]["median"])
    assert r1["sharpe"]["ci_low"] <= r1["sharpe"]["median"] <= r1["sharpe"]["ci_high"]

    short_bt = _make_multi_asset_bt_data(12)
    bad = bootstrap_input_series_strategy(
        short_bt, "sma_crossover", {"fast_period": 5, "slow_period": 10}, n_bootstrap=15, symbol="EURUSD Curncy",
    )
    assert bad["data_status"] == "UNAVAILABLE"


def test_pillar3_multiple_randomized_backtests_deterministic_and_chronological():
    bt = _make_multi_asset_bt_data(300, seed=22)
    r1 = run_multiple_randomized_backtests(
        bt, "sma_crossover", {"fast_period": 5, "slow_period": 20},
        n_draws=12, min_assets=1, min_window_days=100, max_window_days=160, seed=7,
    )
    r2 = run_multiple_randomized_backtests(
        bt, "sma_crossover", {"fast_period": 5, "slow_period": 20},
        n_draws=12, min_assets=1, min_window_days=100, max_window_days=160, seed=7,
    )
    assert r1["data_status"] == "VALID"
    assert r1["n_valid_draws"] == 12
    assert r1["sharpe"]["median"] == pytest.approx(r2["sharpe"]["median"])
    assert 0.0 <= r1["pct_positive_sharpe"] <= 1.0
    assert all(d["start_date"] < d["end_date"] for d in r1["draws"])


def test_pillar4_crisis_replay_hmm_regimes_and_cost_stress_sweep():
    dates = pd.bdate_range("2020-01-02", "2022-12-30")
    rng = np.random.default_rng(33)
    rets = pd.Series(rng.normal(0.0005, 0.008, size=len(dates)), index=dates)
    stress = run_crisis_and_regime_stress(rets)
    assert stress["data_status"] == "VALID"
    assert set(NAMED_CRISIS_WINDOWS.keys()).issubset(stress["crisis_windows"].keys())
    assert stress["crisis_windows"]["2020 COVID"]["data_status"] == "VALID"
    assert stress["crisis_windows"]["2022 Rate Shock"]["data_status"] == "VALID"
    assert stress["crisis_windows"]["2008 GFC"]["data_status"] == "UNAVAILABLE"
    assert set(stress["hmm_regimes"].keys()) == {"Low", "Normal", "Crisis"}

    bt = _make_multi_asset_bt_data(240, seed=44)
    cost = run_cost_stress_sweep(
        bt, "sma_crossover", {"fast_period": 5, "slow_period": 20},
        base_commission_rate=0.0002, base_slippage=0.00025,
        multipliers=(1.0, 2.0, 3.0, 5.0), symbol="EURUSD Curncy",
    )
    assert cost["data_status"] == "VALID"
    rows = {r["multiplier"]: r for r in cost["rows"]}
    assert set(rows.keys()) == {1.0, 2.0, 3.0, 5.0}
    assert rows[5.0]["total_return"] <= rows[1.0]["total_return"] + 1e-12
    assert isinstance(cost["survives_2x"], bool)

    rng_pv = np.random.default_rng(88)
    pv_gross = rng_pv.normal(120.0, 20.0, size=100)
    pv_gross = pv_gross - float(np.mean(pv_gross)) + 120.0  # exact mean 120.0 -> breakeven at 3.0x of -40.0
    pv = pd.DataFrame({
        "daily_spot_pnl": pv_gross,
        "daily_roll_pnl": np.zeros(100),
        "daily_transaction_cost": np.full(100, -40.0),
    })
    pv_cost = run_cost_stress_from_pnl_vector(pv, multipliers=(1.0, 2.0, 3.0, 5.0))
    assert pv_cost["data_status"] == "VALID"
    assert pv_cost["survives_2x"] is True
    assert pv_cost["breakeven_cost_multiplier"] == pytest.approx(3.0, abs=0.05)


def test_pillar5_oos_2d_plateau_and_unified_promotion_decision_gates():
    bt = _make_multi_asset_bt_data(260, seed=55)
    oos_sens = analyze_parameter_sensitivity(
        bt, "sma_crossover", base_params={"fast_period": 10, "slow_period": 25},
        param_x="fast_period", x_values=[5, 10, 15],
        param_y="slow_period", y_values=[20, 30, 40],
        symbol="EURUSD Curncy", oos_splits=3, purge_gap=5,
    )
    assert oos_sens["data_status"] == "VALID"
    assert oos_sens["evaluation_scope"] == "OOS"
    assert oos_sens["sharpe_matrix"].shape == (3, 3)

    approved = evaluate_strategy_promotion(
        data_status="VALID", grading=1, is_curve_proxy=False,
        n_obs=250, sharpe=1.4, dsr=0.97, pbo=0.12, plateau_score=0.75,
        bootstrap_p_value=0.01, randomized_wf_pct_positive=0.80, cost_stress_2x_sharpe=0.9,
    )
    assert isinstance(approved, PromotionDecision)
    assert approved.approved is True and approved.status == "APPROVED" and approved.failed_gates == []

    blocked_g2 = evaluate_strategy_promotion(
        data_status="DEGRADED", grading=2, is_curve_proxy=False,
        n_obs=250, sharpe=1.8, dsr=0.99, pbo=0.05, plateau_score=0.90,
        bootstrap_p_value=0.001, randomized_wf_pct_positive=0.95, cost_stress_2x_sharpe=1.2,
    )
    assert blocked_g2.approved is False
    assert "data_integrity" in blocked_g2.failed_gates

    blocked_proxy = evaluate_strategy_promotion(
        data_status="VALID", grading=1, is_curve_proxy=True,
        n_obs=250, sharpe=1.8, dsr=0.99,
    )
    assert blocked_proxy.approved is False
    assert "data_integrity" in blocked_proxy.failed_gates


def test_validation_pillars_ast_length_and_zero_pickle():
    src = Path("src/backtest/validation_pillars.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names]
            mod = getattr(node, "module", "") or ""
            assert "pickle" not in mod and "pickle" not in names
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            assert span <= 50, f"{node.name} has {span} lines (> 50)"

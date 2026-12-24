"""Unified Phase 2 (Step 3A) tests: Canonical HAC DM/CW/SPA/PBO, Kupiec/Christoffersen, NFP DM, Momentum alignment."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from src.backtest.nfp_validation_engine import compute_diebold_mariano
from src.backtest.strategy import MomentumStrategy
from src.backtest.validation import (
    VectorizedSweepEngine,
    christoffersen_independence_test,
    clark_west_test,
    cscv_loss_pbo,
    diebold_mariano_hac,
    hansen_spa_bootstrap,
    kupiec_pof_test,
    probability_of_backtest_overfitting,
)


def test_canonical_clark_west_spa_cscv_loss_and_coverage_tests():
    rng = np.random.default_rng(12)
    actual = rng.normal(0.0, 1.0, size=80)
    pred_bench = np.zeros(80)
    pred_nested = 0.45 * actual + rng.normal(0.0, 0.25, size=80)
    cw = clark_west_test(actual, pred_nested, pred_bench, horizon=1)
    assert cw["cw_stat"] > 2.0 and cw["p_value_one_sided"] < 0.05

    pred_weak = 0.05 * actual + rng.normal(0.0, 0.45, size=80)
    losses = np.column_stack([(actual - pred_nested) ** 2, (actual - pred_weak) ** 2])
    bench_loss = (actual - pred_bench) ** 2
    spa = hansen_spa_bootstrap(losses, bench_loss, n_bootstrap=200, seed=42)
    assert spa["p_value"] < 0.05 and spa["best_trial_idx"] == 0

    loss_pbo = cscv_loss_pbo(losses, n_subsamples=8)
    assert 0.0 <= loss_pbo["pbo"] <= 1.0
    assert loss_pbo["n_trials"] == 2

    # Coverage tests (Kupiec POF + Christoffersen independence): 1 = inside 95% band, 0 = exceedance
    hits_in_band = np.ones(200, dtype=int)
    hits_in_band[np.arange(10, 200, 20)] = 0  # exact 5% well-spaced exceedance rate
    pof = kupiec_pof_test(hits_in_band, nominal_coverage=0.95)
    ind = christoffersen_independence_test(hits_in_band, nominal_coverage=0.95)
    assert pof["p_value"] > 0.2
    assert ind["p_value_ind"] > 0.1
    assert ind["p_value_cc"] > 0.1


def test_nfp_compute_diebold_mariano_uses_bartlett_hac_and_hln():
    rng = np.random.default_rng(99)
    u = rng.normal(0.0, 1.0, size=60)
    e1 = np.convolve(u, [0.5, 0.3, 0.2], mode="same")
    e2 = e1 + 1.5
    dm_stat, p_val = compute_diebold_mariano(e1, e2, power=2, horizon=3)
    hac = diebold_mariano_hac(e1, e2, horizon=3, power=2, hln_adjust=True)
    assert dm_stat == pytest.approx(hac["dm_stat"], rel=1e-12)
    assert p_val == pytest.approx(hac["p_value_two_sided"], rel=1e-12)
    assert compute_diebold_mariano(e1, e1) == (0.0, 1.0)


def test_cscv_pbo_rejects_nan_trials_and_returns_unavailable_when_insufficient():
    rng = np.random.default_rng(44)
    clean_mat = rng.normal(0.0005, 0.01, size=(160, 4))
    clean_mat[:, 3] = np.nan
    res = probability_of_backtest_overfitting(clean_mat, n_subsamples=8)
    assert res["n_trials"] == 3
    assert any("dropped" in w.lower() or "non-finite" in w.lower() for w in res["warnings"])
    assert 0.0 <= res["pbo"] <= 1.0

    one_good = np.column_stack([rng.normal(0.0, 0.01, size=64), np.full(64, np.nan)])
    res_unavail = probability_of_backtest_overfitting(one_good, n_subsamples=8)
    assert res_unavail["gate_status"] == "UNAVAILABLE"
    assert res_unavail["n_trials"] == 1
    assert math.isnan(res_unavail["pbo"])


def test_momentum_strategy_matches_vectorized_sweep_pct_return_definition():
    dates = pd.bdate_range("2024-01-02", periods=60)
    prices = pd.Series(1.08 * np.exp(np.linspace(0.0, 0.12, 60)), index=dates)
    df = pd.DataFrame(
        {"close_price": prices, "open_price": prices, "high_price": prices, "low_price": prices, "volume": 1e6},
        index=dates,
    )
    strat = MomentumStrategy(parameters={"mom_period": 10, "threshold": 0.01})
    sigs = strat.generate_signals(df)
    pct_mom = prices.pct_change(10)
    assert (sigs.iloc[15:] == 1).all()
    assert (pct_mom.iloc[15:] > 0.01).all()

    sweep = VectorizedSweepEngine.sweep_momentum(prices, lookbacks=[10], thresholds=[0.01], cost_bps=0.0)
    assert float(sweep["summary_df"].iloc[0]["total_return"]) > 0.05

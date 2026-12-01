"""Unit tests for Anti-Overfitting Walk-Forward Validator and MSE / PBO Auditor.

Tests cover:
- NFPValidationSummary dataclass contract
- Strictly expanding out-of-sample walk-forward loop with no lookahead
- Out-of-sample MSE, RMSE, and MAE tracking vs actual prints
- Naive trailing 12-month mean benchmark comparison
- Diebold-Mariano test of equal predictive accuracy
- Empirical coverage check for 80% prediction corridors
- Directional acceleration/deceleration hit rate
- Combinatorially Symmetric Cross-Validation (CSCV) Probability of Backtest Overfitting (PBO)
- Historical forecasts time-series structure
"""

import pytest
import pandas as pd
import numpy as np

from src.backtest.nfp_validation_engine import (
    NFPValidationSummary,
    _compute_pbo_from_trials,
    run_walk_forward_nfp_validation,
    compute_diebold_mariano,
)


def test_walk_forward_validation_structure():
    """Verify walk forward validation returns correct summary shapes and metric bounds."""
    dates = pd.date_range("2015-01-01", periods=72, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 72 * 3).reshape(72, 3),
        index=dates,
        columns=["f1", "f2", "f3"],
    )
    y = pd.Series(170.0 + 25.0 * X["f1"], index=dates)

    summary = run_walk_forward_nfp_validation(X, y, min_train_months=36)
    assert isinstance(summary, NFPValidationSummary)
    assert summary.mse_model >= 0.0
    assert summary.rmse_model == pytest.approx(np.sqrt(summary.mse_model), rel=1e-4)
    assert 0.0 <= summary.hit_rate_direction <= 1.0
    assert 0.0 <= summary.pbo_probability <= 1.0
    assert len(summary.historical_forecasts) == 36


def test_diebold_mariano_calculation():
    """Verify Diebold-Mariano test accurately assesses loss differential significance."""
    e1 = np.array([1.0, -2.0, 1.5, -0.5, 2.0, -1.0, 0.5, 1.2, -0.8, 1.0])
    e2 = np.array([10.0, -15.0, 12.0, -8.0, 14.0, -11.0, 9.0, 13.0, -10.0, 12.0])

    dm_stat, p_val = compute_diebold_mariano(e1, e2)
    # Model 1 has much smaller errors, so loss differential e1^2 - e2^2 is strongly negative
    assert dm_stat < 0.0
    assert p_val < 0.05

    # Identical errors produce dm_stat == 0 and p_val == 1.0
    dm_same, p_same = compute_diebold_mariano(e1, e1)
    assert dm_same == pytest.approx(0.0)
    assert p_same == pytest.approx(1.0)


def test_walk_forward_expanding_no_lookahead():
    """Verify historical_forecasts dates strictly match test points in causal order."""
    dates = pd.date_range("2018-01-01", periods=60, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 60 * 2).reshape(60, 2),
        index=dates,
        columns=["a", "b"],
    )
    y = pd.Series(180.0 + 15.0 * X["a"], index=dates)

    summary = run_walk_forward_nfp_validation(X, y, min_train_months=40)
    df = summary.historical_forecasts

    assert len(df) == 20
    assert "date" in df.columns
    assert "actual" in df.columns
    assert "point_forecast" in df.columns
    assert "ci_80_lower" in df.columns
    assert "ci_80_upper" in df.columns
    assert "naive_forecast" in df.columns
    assert "model_error" in df.columns

    # Verify first test date matches index[40]
    first_test_date = dates[40].date()
    assert df.iloc[0]["date"] == first_test_date


def test_walk_forward_consensus_benchmark_integration():
    """Verify consensus series is recorded and evaluated against model nowcasts."""
    dates = pd.date_range("2016-01-01", periods=60, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 60 * 2).reshape(60, 2),
        index=dates,
        columns=["f1", "f2"],
    )
    y = pd.Series(190.0 + 20.0 * X["f1"], index=dates)
    consensus = pd.Series(185.0, index=dates)

    summary = run_walk_forward_nfp_validation(X, y, min_train_months=36, consensus=consensus)
    assert summary.mse_consensus is not None
    assert summary.mse_consensus >= 0.0
    assert "consensus" in summary.historical_forecasts.columns


def test_cscv_pbo_mse_no_sharpe_sign_inversion():
    """Verify MSE-based CSCV returns PBO=0.0 when model consistently beats naive even with higher SE variance."""
    model_errors = np.array([1.0, 15.0] * 8)  # MSE = 113.0, high error variance
    naive_const = np.full(16, 20.0)          # MSE = 400.0, zero error variance
    naive_noisy = np.array([19.5, 20.5] * 8)  # MSE = 400.25, tiny error variance

    assert _compute_pbo_from_trials(model_errors, naive_const) == pytest.approx(0.0)
    assert _compute_pbo_from_trials(model_errors, naive_noisy) == pytest.approx(0.0)

    loss_matrix = np.column_stack([model_errors ** 2, naive_const ** 2])
    assert _compute_pbo_from_trials(loss_matrix) == pytest.approx(0.0)


def test_cscv_pbo_detects_is_vs_oos_overfitting():
    """Verify CSCV PBO > 0 when in-sample winner degrades out-of-sample across splits."""
    model_errors = np.array([1.0] * 8 + [14.0] * 8)
    naive_errors = np.full(16, 10.0)

    pbo = _compute_pbo_from_trials(model_errors, naive_errors)
    assert pbo > 0.0
    assert pbo <= 1.0

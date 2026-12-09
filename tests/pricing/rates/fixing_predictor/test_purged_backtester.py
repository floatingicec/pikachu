"""
TDD tests for Leakage-Free Purged Walk-Forward & Disjoint k-Fold Backtest Engine.
"""

from __future__ import annotations

import datetime
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor import (
    BacktestConfig,
    BacktestSummaryMetrics,
    BenchmarkId,
    FixingBacktester,
)
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.features import build_pit_feature_matrix

EXPECTED_DETAIL_COLUMNS = {
    "fold",
    "actual_fixing",
    "prior_fixing",
    "predicted_fixing",
    "anchor_rate",
    "ml_residual",
    "b0_rw",
    "b1_policy",
    "b2_cip",
    "b3_ar1",
    "error_bps",
    "rw_error_bps",
    "abs_error_bps",
    "ci_80_lower",
    "ci_80_upper",
    "ci_90_lower",
    "ci_90_upper",
    "ci_99_lower",
    "ci_99_upper",
    "in_80_ci",
    "in_90_ci",
    "in_99_ci",
    "hit_direction",
    "signal_bps",
    "position",
    "gross_pnl_bps",
    "cost_paid_bps",
    "net_pnl_bps",
    "is_month_end",
    "is_quarter_end",
    "is_cb_decision_day",
}


@pytest.mark.parametrize("cv_mode", ["expanding", "rolling", "kfold"])
def test_backtester_supports_all_purged_cv_modes(cv_mode, rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=320, seed=14)
    cfg = BacktestConfig(
        cv_mode=cv_mode,
        n_splits=4,
        train_window=100,
        model_family="ridge_ecm",
        cost_bps=0.75,
    )
    summary, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)
    assert isinstance(summary, BacktestSummaryMetrics)
    assert summary.data_status == DataStatus.VALID
    assert summary.cv_mode == cv_mode
    assert summary.purge_gap == 2
    assert summary.net_pnl_bps <= summary.gross_pnl_bps + 1e-9
    assert summary.total_pnl_bps == pytest.approx(summary.net_pnl_bps)
    assert len(detail) > 100
    assert EXPECTED_DETAIL_COLUMNS.issubset(set(detail.columns))
    assert len(summary.fold_metrics) == 4
    assert (detail["ci_99_lower"] <= detail["ci_90_lower"] + 1e-12).all()
    assert (detail["ci_90_lower"] <= detail["ci_80_lower"] + 1e-12).all()
    assert (detail["ci_80_lower"] <= detail["ci_80_upper"] + 1e-12).all()
    assert (detail["ci_80_upper"] <= detail["ci_90_upper"] + 1e-12).all()
    assert (detail["ci_90_upper"] <= detail["ci_99_upper"] + 1e-12).all()


def test_hibor_1m_default_backtest_config_resolves_purge_gap_2(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=320, seed=22)
    cfg = BacktestConfig(n_splits=4, train_window=90, model_family="ridge_ecm")
    assert cfg.purge_gap is None
    summary, _ = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_1M, cfg)
    assert summary.purge_gap == 2


@pytest.mark.parametrize("cv_mode", ["expanding", "rolling"])
def test_hibor_1m_explicit_purge_gap_22_and_zero_future_leakage(cv_mode, rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=360, seed=21)
    cfg = BacktestConfig(
        cv_mode=cv_mode,
        n_splits=4,
        train_window=90,
        model_family="ridge_ecm",
        purge_gap=22,  # multi-step (term_horizon_days) evaluation; default 1d-ahead gap is 2
    )
    bt = FixingBacktester()
    s1, d1 = bt.run_backtest_on_frame(df, BenchmarkId.HIBOR_1M, cfg)
    assert s1.purge_gap == 22

    cutoff_date = d1[d1["fold"] == 4].index[0]
    df_pert = df.copy()
    df_pert.loc[cutoff_date:, "fixing"] += 4.5
    df_pert.loc[cutoff_date:, "policy_rate"] += 1.5
    _, d2 = bt.run_backtest_on_frame(df_pert, BenchmarkId.HIBOR_1M, cfg)
    early_mask = d1["fold"] < 4
    for col in ("predicted_fixing", "anchor_rate", "ml_residual", "b3_ar1", "ci_90_lower", "ci_90_upper"):
        np.testing.assert_allclose(
            d1.loc[early_mask, col].to_numpy(),
            d2.loc[early_mask, col].to_numpy(),
            rtol=0.0,
            atol=1e-12,
        )


def test_cost_netting_and_sharpe_ddof1_with_zero_guard(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=260, seed=5)
    cfg = BacktestConfig(
        cv_mode="expanding",
        n_splits=4,
        model_family="ridge_ecm",
        trade_threshold_bps=0.25,
        cost_bps=1.25,
    )
    summary, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)
    assert summary.n_trades > 0
    traded = detail["position"] != 0
    assert np.allclose(detail.loc[traded, "cost_paid_bps"], 1.25)
    assert np.allclose(detail.loc[~traded, "cost_paid_bps"], 0.0)
    assert np.allclose(
        detail["net_pnl_bps"],
        detail["gross_pnl_bps"] - detail["cost_paid_bps"],
    )
    expected_cost = summary.n_trades * 1.25
    assert summary.gross_pnl_bps - summary.net_pnl_bps == pytest.approx(expected_cost, abs=1e-9)
    assert summary.turnover_pct == pytest.approx(100.0 * summary.n_trades / summary.n_observations)

    net_arr = detail["net_pnl_bps"].to_numpy(dtype=float)
    expected_sharpe = (np.mean(net_arr) / np.std(net_arr, ddof=1)) * np.sqrt(252.0)
    assert summary.sharpe_ratio == pytest.approx(expected_sharpe, rel=1e-6)
    expected_skill = 1.0 - (summary.rmse_bps / summary.rmse_rw_bps)
    assert summary.rmse_skill_vs_rw == pytest.approx(expected_skill, rel=1e-6)

    # Zero-trade / zero-std guard must produce 0.0 Sharpe without warnings or NaN
    cfg_flat = cfg.model_copy(update={"trade_threshold_bps": 10_000.0})
    s_flat, d_flat = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg_flat)
    assert s_flat.n_trades == 0
    assert s_flat.turnover_pct == 0.0
    assert s_flat.gross_pnl_bps == 0.0
    assert s_flat.net_pnl_bps == 0.0
    assert s_flat.sharpe_ratio == 0.0
    assert (d_flat["position"] == 0).all()


def test_lgbm_quantile_cqr_integration_and_scoring(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.SORA_ON, n_days=240, seed=33)
    cfg = BacktestConfig(
        cv_mode="expanding",
        n_splits=3,
        model_family="lgbm_quantile",
        model_params={"n_estimators": 20, "max_depth": 2, "min_child_samples": 10},
        aci_gamma=0.03,
    )
    summary, detail = FixingBacktester().run_backtest_on_frame(df, BenchmarkId.SORA_ON, cfg)
    assert summary.data_status == DataStatus.VALID
    assert summary.pinball_90_bps > 0.0
    assert summary.winkler_90_bps > 0.0
    assert 0.0 <= summary.coverage_80_pct <= 100.0
    assert 0.0 <= summary.coverage_90_pct <= 100.0
    assert 0.0 <= summary.coverage_99_pct <= 100.0
    assert summary.coverage_80_pct <= summary.coverage_90_pct + 1e-9
    assert summary.coverage_90_pct <= summary.coverage_99_pct + 1e-9
    assert np.isfinite(detail[["ci_80_lower", "ci_90_upper", "ci_99_upper"]].to_numpy()).all()


def test_refit_every_bars_stepped_causal_mode_invariant_to_future(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=280, seed=19)
    cfg = BacktestConfig(
        cv_mode="expanding",
        n_splits=4,
        model_family="ridge_ecm",
        refit_every_bars=15,
    )
    bt = FixingBacktester()
    s1, d1 = bt.run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)
    assert s1.data_status == DataStatus.VALID
    assert len(d1) > 100

    cutoff_date = d1[d1["fold"] == 4].index[0]
    df_pert = df.copy()
    df_pert.loc[cutoff_date:, "fixing"] += 3.0
    _, d2 = bt.run_backtest_on_frame(df_pert, BenchmarkId.HIBOR_ON, cfg)
    early = d1["fold"] < 4
    np.testing.assert_allclose(
        d1.loc[early, "predicted_fixing"].to_numpy(),
        d2.loc[early, "predicted_fixing"].to_numpy(),
        rtol=0.0,
        atol=1e-12,
    )


def test_unavailable_when_history_too_short_or_dao_empty(tmp_path, rates_panel_factory):
    bt = FixingBacktester(dao=UnifiedFixingDAO(cache_dir=tmp_path))

    # Empty frame
    s_empty, d_empty = bt.run_backtest_on_frame(
        pd.DataFrame(), BenchmarkId.HIBOR_ON, BacktestConfig()
    )
    assert s_empty.data_status == DataStatus.UNAVAILABLE
    assert s_empty.n_observations == 0
    assert s_empty.net_pnl_bps == 0.0
    assert s_empty.sharpe_ratio == 0.0
    assert d_empty.empty

    # Too short for 22d HIBOR_1M purge with 5 splits
    short_df = rates_panel_factory(BenchmarkId.HIBOR_1M, n_days=40, seed=9)
    s_short, d_short = bt.run_backtest_on_frame(
        short_df, BenchmarkId.HIBOR_1M, BacktestConfig(n_splits=5, purge_gap=22)
    )
    assert s_short.data_status == DataStatus.UNAVAILABLE
    assert s_short.purge_gap == 22
    assert s_short.n_observations == 0
    assert d_short.empty

    # Empty DAO (never synthesizes mock data)
    with patch.object(bt.dao, "_read_canonical_sql", return_value=None):
        s_dao, d_dao = bt.run_backtest(
            BenchmarkId.THOR_ON,
            datetime.date(2025, 1, 1),
            datetime.date(2025, 6, 1),
        )
    assert s_dao.data_status == DataStatus.UNAVAILABLE
    assert s_dao.n_observations == 0
    assert d_dao.empty


def test_trade_benchmark_cip_implied_with_nan_fallback_and_trailing_nan_drop(rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=240, seed=42)
    # Inject NaNs into fwd_points on a slice so cip_implied_pit becomes NaN there
    df.iloc[150:170, df.columns.get_loc("fwd_points")] = np.nan
    # Append trailing live row with missing fixing (must be dropped cleanly after PIT build)
    extra_dt = df.index[-1] + pd.offsets.BDay(1)
    live_row = df.iloc[[-1]].copy()
    live_row.index = pd.DatetimeIndex([extra_dt], name="date")
    live_row["fixing"] = np.nan
    df_with_live = pd.concat([df, live_row])

    cfg = BacktestConfig(
        cv_mode="expanding",
        n_splits=4,
        model_family="ridge_ecm",
        trade_benchmark="cip_implied",
        trade_threshold_bps=0.0,
        cost_bps=0.5,
    )
    summary, detail = FixingBacktester().run_backtest_on_frame(
        df_with_live, BenchmarkId.HIBOR_ON, cfg
    )
    assert summary.data_status == DataStatus.VALID
    assert extra_dt not in detail.index
    assert np.isfinite(detail["signal_bps"]).all()
    assert np.isfinite(detail["gross_pnl_bps"]).all()

    X_pit, _, _ = build_pit_feature_matrix(df_with_live, BenchmarkId.HIBOR_ON)
    cip_oos = X_pit.loc[detail.index, "cip_implied_pit"].to_numpy(dtype=float)
    prior_oos = detail["prior_fixing"].to_numpy(dtype=float)
    ref = np.where(np.isfinite(cip_oos), cip_oos, prior_oos)
    expected_sig = (detail["predicted_fixing"].to_numpy() - ref) * 100.0
    np.testing.assert_allclose(detail["signal_bps"].to_numpy(), expected_sig, atol=1e-10)


@pytest.mark.parametrize("cv_mode", ["expanding", "kfold"])
def test_bar_prediction_and_intervals_never_leak_contemporaneous_target(cv_mode, rates_panel_factory):
    df = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=360, seed=55)
    cfg = BacktestConfig(cv_mode=cv_mode, n_splits=4, model_family="ridge_ecm")
    bt = FixingBacktester()
    _, d1 = bt.run_backtest_on_frame(df, BenchmarkId.HIBOR_ON, cfg)

    # Perturb actual fixing ONLY on the first bar of fold 2 (>60d before kfold post_train)
    probe_dt = d1[d1["fold"] == 2].index[0]
    df_pert = df.copy()
    df_pert.loc[probe_dt, "fixing"] += 2.5
    _, d2 = bt.run_backtest_on_frame(df_pert, BenchmarkId.HIBOR_ON, cfg)

    for col in ("predicted_fixing", "ci_80_lower", "ci_80_upper", "ci_90_lower", "ci_90_upper"):
        assert d1.loc[probe_dt, col] == pytest.approx(d2.loc[probe_dt, col], abs=1e-12)


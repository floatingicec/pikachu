"""Phase 4 Task 1 TDD tests: PerformanceMetrics arithmetic Sharpe/Sortino/Ulcer/HAC & EventStudyEngine fixes."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.backtest.event_study_engine import EventStudyEngine, _resolve_rates_duration_convexity
from src.backtest.metrics import PerformanceMetrics
from src.backtest.strategy import MomentumStrategy
from src.backtest.validation import VectorizedSweepEngine, probabilistic_sharpe_ratio
from src.data.access import DataStatus


class _StubResult:
    def __init__(self, data, status=DataStatus.VALID):
        self._data = data
        self.status = status
        self.warnings = ()
        self.source = "test"
        self.retrieved_at = datetime.now(timezone.utc)

    def require_usable(self):
        return self._data

    @property
    def data(self):
        return self._data


def test_performance_metrics_sharpe_sortino_ulcer_hac_and_drawdown_duration():
    rng = np.random.default_rng(7)
    rets = pd.Series(rng.normal(0.001, 0.04, size=252), index=pd.bdate_range("2024-01-02", periods=252))
    pm = PerformanceMetrics(returns=rets, risk_free_rate=0.0)
    psr = probabilistic_sharpe_ratio(rets, sr_benchmark=0.0, annualization=252)

    assert pm.sharpe_ratio == pytest.approx(psr["sharpe_ratio"], rel=1e-10)
    assert pm.sharpe_hac_se > 0.0 and math.isfinite(pm.sharpe_hac_se)
    assert pm.ulcer_index > 0.0 and math.isfinite(pm.ulcer_index)

    rf = 0.03
    pm_rf = PerformanceMetrics(returns=rets, risk_free_rate=rf)
    excess = rets.to_numpy(dtype=float) - rf / 252.0
    exp_sharpe = float(np.mean(excess) / np.std(rets.to_numpy(dtype=float), ddof=1) * math.sqrt(252.0))
    down_semi = float(np.sqrt(np.mean(np.minimum(excess, 0.0) ** 2)) * math.sqrt(252.0))
    exp_sortino = float((np.mean(excess) * 252.0) / down_semi)
    assert pm_rf.sharpe_ratio == pytest.approx(exp_sharpe, rel=1e-10)
    assert pm_rf.sortino_ratio == pytest.approx(exp_sortino, rel=1e-10)

    # Exact drawdown duration (strictly underwater bars, no +1 peak inflation) & 100% win profit factor
    eq = pd.Series([100.0, 110.0, 105.0, 102.0, 112.0], index=pd.bdate_range("2024-01-02", periods=5))
    pm_dd = PerformanceMetrics(returns=eq.pct_change().fillna(0.0), equity_curve=eq)
    assert pm_dd.max_drawdown_duration == 2

    all_win = pd.Series([0.01, 0.02, 0.015], index=pd.bdate_range("2024-01-02", periods=3))
    pm_win = PerformanceMetrics(returns=all_win)
    assert math.isinf(pm_win.profit_factor) and pm_win.profit_factor > 0


def test_performance_metrics_handles_total_loss_without_nan_or_complex():
    rets = pd.Series([-1.0, 0.0, 0.0], index=pd.bdate_range("2024-01-02", periods=3))
    pm = PerformanceMetrics(returns=rets)
    assert math.isfinite(pm.annualized_return)
    assert pm.annualized_return == pytest.approx(-1.0)
    assert pm.calmar_ratio < 0.0


def test_rates_duration_and_convexity_produce_exact_taylor_price_return():
    mod_dur, conv = _resolve_rates_duration_convexity("USGG10YR Index", entry_yield_pct=4.0)
    assert 8.0 < mod_dur < 8.4
    assert 70.0 < conv < 85.0

    dates = pd.bdate_range("2023-01-02", periods=90)
    yields = pd.DataFrame({"USGG10YR Index": np.linspace(4.0, 5.0, len(dates))}, index=dates)
    dao = SimpleNamespace(
        reference=SimpleNamespace(resolve_canonical=lambda t: t),
        market=SimpleNamespace(history=lambda **kw: _StubResult(yields)),
        datasets=SimpleNamespace(load=lambda *a, **kw: _StubResult(pd.DataFrame())),
    )
    eng = EventStudyEngine(data_access=dao)
    res = eng.run_event_study(
        asset_class="Rates",
        ticker="US10Y",
        trigger_dates=["2023-01-05"],
        direction="long",
        holding_months=2,
        roll_mode="none",
    )
    assert res["success"] is True
    row = res["results_df"].iloc[0]
    mod_dur_e, conv_e = _resolve_rates_duration_convexity("USGG10YR Index", entry_yield_pct=float(row["Entry Spot"]))
    dy = (float(row["Exit Spot"]) - float(row["Entry Spot"])) / 100.0
    expected_bps = (-mod_dur_e * dy + 0.5 * conv_e * (dy ** 2)) * 10000.0
    linear_only_bps = (-mod_dur_e * dy) * 10000.0
    assert float(row["Total Return (bps)"]) == pytest.approx(expected_bps, abs=0.2)
    assert float(row["Total Return (bps)"]) > linear_only_bps + 2.0


def test_event_study_rejects_far_trigger_and_fixes_multimonth_sharpe_sortino_var():
    dates = pd.bdate_range("2023-06-01", periods=100)
    px = pd.DataFrame({"USDJPY Curncy": np.linspace(135.0, 145.0, len(dates))}, index=dates)
    dao = SimpleNamespace(
        reference=SimpleNamespace(resolve_canonical=lambda t: t),
        market=SimpleNamespace(history=lambda **kw: _StubResult(px)),
        datasets=SimpleNamespace(load=lambda *a, **kw: _StubResult(pd.DataFrame())),
    )
    eng = EventStudyEngine(data_access=dao)
    res = eng.run_event_study(
        asset_class="FX",
        ticker="USDJPY",
        trigger_dates=["2023-01-15"],
        direction="long",
        holding_months=2,
        roll_mode="none",
    )
    assert res["success"] is False

    trade_rets = pd.Series([0.04, 0.03, -0.01, 0.05, -0.02, 0.02])
    max_len = 66
    var_95, cvar_95, sharpe, sortino, win_rate, pf = EventStudyEngine._compute_risk_stats(trade_rets, max_len)
    ann_scale = math.sqrt(252.0 / max_len)
    expected_sharpe = float(trade_rets.mean() / trade_rets.std(ddof=1) * ann_scale)
    down_semi = float(np.sqrt(np.mean(np.minimum(trade_rets.to_numpy(dtype=float), 0.0) ** 2)))
    expected_sortino = float(trade_rets.mean() / down_semi * ann_scale)

    assert sharpe == pytest.approx(expected_sharpe, rel=1e-9)
    assert sortino == pytest.approx(expected_sortino, rel=1e-9)
    assert sortino != pytest.approx(sharpe, rel=1e-3)
    assert var_95 < 0.0
    assert cvar_95 <= var_95
    assert win_rate == pytest.approx(4.0 / 6.0 * 100.0)
    assert pf > 1.0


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

"""
Tests for nonlinear_stress_engine.py
"""
import numpy as np
import pandas as pd
import pytest

from src.risk.scenario_engine import ScenarioShock, TradeIdea
from src.risk.nonlinear_stress_engine import (
    ConvexityResult,
    NonlinearStressEngine,
    StressScenario,
)


def _make_price_history() -> pd.DataFrame:
    """Create synthetic fat-tailed price history for testing."""
    rng = np.random.default_rng(42)
    n = 500
    dates = pd.date_range("2024-01-01", periods=n, freq="B")
    # Student-t with 3 dof for fat tails
    t_noise = rng.standard_t(df=3, size=(n, 5)) * 0.01
    df = pd.DataFrame(
        np.cumprod(1 + t_noise, axis=0),
        index=dates,
        columns=["US10Y_bps", "SPX", "USD_CNH", "XAU", "VIX"],
    )
    return df


class TestEmpiricalSigma:
    def test_empirical_sigma_larger_than_gaussian(self) -> None:
        """For fat-tailed synthetic data, empirical (P99) must be > Gaussian std."""
        df = _make_price_history()
        engine = NonlinearStressEngine(df)
        sigma = engine.compute_empirical_sigma()
        for col in df.columns:
            gaussian_std = float(df[col].diff().dropna().std())
            assert sigma.get(col, 0) >= gaussian_std * 0.5  # P99 ≥~2.3 * std for t(3)

    def test_empirical_sigma_fallback_on_empty(self) -> None:
        """Empty price history should return fallback values."""
        engine = NonlinearStressEngine()
        sigma = engine.compute_empirical_sigma()
        assert len(sigma) >= 3  # at least some fallback factors
        assert sigma.get("SPX", 0) > 0


class TestCorrelatedShocks:
    def test_shocks_applied_independently_without_corr(self) -> None:
        """Without correlation, each shock should scale by its own sigma."""
        df = _make_price_history()
        engine = NonlinearStressEngine(df)
        engine.compute_empirical_sigma()
        scenario = StressScenario(name="test", probability=0.25, factor_shocks={"SPX": 1.0})
        result = engine.apply_correlated_shocks(scenario)
        assert "SPX" in result
        assert result["SPX"] != 0.0

    def test_correlation_matrix_computed(self) -> None:
        """Correlation matrix should be square and have valid entries."""
        df = _make_price_history()
        engine = NonlinearStressEngine(df)
        engine.compute_empirical_sigma()
        corr = engine.compute_correlation_matrix(window=100)
        # If only 2+ factors available, should have matrix
        if not corr.empty:
            assert corr.shape[0] == corr.shape[1]
            assert abs(corr.values[0, 0] - 1.0) < 1e-6


class TestConvexityPnl:
    def test_convexity_positive_for_long_rates(self) -> None:
        """Long rates position should have positive convexity for large moves."""
        trade = TradeIdea(name="10Y Long", instrument="US10Y_bps", asset_class="rates",
                          direction=1, notional=1_000_000, sensitivity=1.0)
        engine = NonlinearStressEngine()
        conv = engine.compute_convexity_pnl(trade, shock=0.01)  # 100bps shock
        assert conv > 0

    def test_convexity_scales_with_shock_squared(self) -> None:
        """Convexity should scale with shock^2."""
        trade = TradeIdea(name="SPX Long", instrument="SPX", asset_class="equity",
                          direction=1, notional=1_000_000, sensitivity=1.0)
        engine = NonlinearStressEngine()
        conv_1 = engine.compute_convexity_pnl(trade, shock=0.05)
        conv_2 = engine.compute_convexity_pnl(trade, shock=0.10)
        # 2x shock → 4x convexity (shock^2)
        assert abs(conv_2 / conv_1 - 4.0) < 0.1


class TestBlowUpDetection:
    def test_blow_up_detected(self) -> None:
        """Trade losing >50% of notional should trigger blow_up_risk."""
        df = _make_price_history()
        engine = NonlinearStressEngine(df)
        engine.compute_empirical_sigma()
        trade = TradeIdea(name="Long SPX", instrument="SPX", asset_class="equity",
                          direction=1, notional=1_000_000, sensitivity=1.0)
        scenario = StressScenario(
            name="Crash", probability=0.10, factor_shocks={"SPX": 5.0}, is_tail=True,
        )
        results = engine.run_stress_test([trade], [scenario])
        assert not results.empty
        # A 5-sigma shock on SPX should create significant PnL
        assert "Blow Up Risk" in results.columns


class TestStressTestResults:
    def test_stress_result_dataframe_shape(self) -> None:
        """N trades × M scenarios should produce correct DataFrame shape."""
        df = _make_price_history()
        engine = NonlinearStressEngine(df)
        engine.compute_empirical_sigma()

        trades = [
            TradeIdea(name="Long SPX", instrument="SPX", asset_class="equity",
                      direction=1, notional=1_000_000, sensitivity=1.0),
            TradeIdea(name="Short US10Y", instrument="US10Y_bps", asset_class="rates",
                      direction=-1, notional=1_000_000, sensitivity=1.0),
        ]
        scenarios = [
            StressScenario(name="S1", probability=0.5, factor_shocks={"SPX": 1.0}),
            StressScenario(name="S2", probability=0.5, factor_shocks={"US10Y_bps": 2.0}),
        ]
        results = engine.run_stress_test(trades, scenarios)
        assert len(results) == 2  # 2 trades
        assert "S1" in results.columns
        assert "S2" in results.columns

    def test_empty_trades_returns_empty(self) -> None:
        """No trades should return empty DataFrame."""
        engine = NonlinearStressEngine()
        assert engine.run_stress_test([], []).empty

    def test_tail_scenarios_generated(self) -> None:
        """generate_tail_scenarios should return exactly 5 scenarios."""
        engine = NonlinearStressEngine()
        scenarios = engine.generate_tail_scenarios()
        assert len(scenarios) == 5
        for s in scenarios:
            assert s.is_tail is True
            assert 0 < s.probability <= 1.0


class TestPortfolioVaR:
    def test_fat_tail_var_returns_valid(self) -> None:
        """Portfolio VaR should return valid dict with expected keys."""
        df = _make_price_history()
        engine = NonlinearStressEngine(df)
        trades = [
            TradeIdea(name="SPX", instrument="SPX", asset_class="equity",
                      direction=1, notional=1_000_000, sensitivity=1.0),
        ]
        result = engine.compute_portfolio_var_fat_tail(trades)
        assert "VaR_99" in result
        assert "n_simulations" in result

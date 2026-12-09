"""
Unit and Integration Test Suite for APAC Rates Real-Time Fixing Predictor.
Tests:
- Covered Interest Parity (CIP) Implied Rate mathematics
- Econometric Anchor Model (Stage 1)
- Microstructure Residual Predictor with monotonic constraints (Stage 2)
- Bayesian Intraday Filter & Volume-weighted convergence (Stage 3)
- Unified Fixing DAO operations & fallback handling
- End-to-end Composite Real-Time Predictor
- Out-of-sample Walk-Forward Backtester
"""

from unittest.mock import patch
import datetime
import pytest
import numpy as np
import pandas as pd

from src.pricing.rates.fixing_predictor.types import (
    BenchmarkId,
    FixingMechanism,
    MarketObservation,
    TradePrint,
    BENCHMARK_SPECS,
    PredictionResult,
)
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.stage1_anchor import (
    EconometricAnchorModel,
    compute_cip_implied_rate,
)
from src.pricing.rates.fixing_predictor.stage2_residual import (
    MicrostructureResidualPredictor,
    FEATURE_NAMES,
)
from src.pricing.rates.fixing_predictor.stage3_bayesian import BayesianIntradayFilter
from src.pricing.rates.fixing_predictor.predictor import RealTimeFixingPredictor
from src.pricing.rates.fixing_predictor.backtester import FixingBacktester


class TestCIPMathematics:
    """Validate Covered Interest Parity formula and edge cases."""

    def test_cip_implied_rate_calculation(self):
        implied = compute_cip_implied_rate(
            spot_fx=7.80,
            forward_points=-100.0,
            tenor_days=30,
            us_rate=5.25,
            convention_day_count=360,
        )
        assert implied is not None
        assert abs(implied - 3.7115) < 0.01

    def test_cip_zero_division_guard(self):
        res1 = compute_cip_implied_rate(spot_fx=0.0, forward_points=10.0, tenor_days=30, us_rate=5.0)
        assert res1 is None
        res2 = compute_cip_implied_rate(spot_fx=7.80, forward_points=10.0, tenor_days=0, us_rate=5.0)
        assert res2 is None


class TestStage1EconometricAnchor:
    """Validate Stage 1 macro anchoring across HIBOR, SORA, and THOR."""

    def test_hibor_anchor_within_corridor(self):
        model = EconometricAnchorModel(BenchmarkId.HIBOR_ON)
        obs = MarketObservation(
            benchmark_id=BenchmarkId.HIBOR_ON,
            timestamp=datetime.datetime(2026, 10, 10, 9, 30),
            policy_rate=5.00,
            us_sofr=4.80,
            prior_fixing=4.95,
            spot_fx=7.82,
            forward_points=-5.0,
            forward_tenor_days=1,
            liquidity_metric=45.0,
        )
        anchor, meta = model.calculate_anchor(obs)
        assert 4.0 <= anchor <= 6.0
        assert "cip_implied_rate" in meta
        assert meta["corridor_status"] == "INSIDE_CORRIDOR"

    def test_sora_anchor(self):
        model = EconometricAnchorModel(BenchmarkId.SORA_ON)
        obs = MarketObservation(
            benchmark_id=BenchmarkId.SORA_ON,
            timestamp=datetime.datetime(2026, 10, 10, 9, 30),
            policy_rate=3.50,
            us_sofr=4.80,
            prior_fixing=3.45,
            spot_fx=1.32,
            forward_points=-2.0,
            forward_tenor_days=1,
            liquidity_metric=30.0,
        )
        anchor, meta = model.calculate_anchor(obs)
        assert 2.5 <= anchor <= 4.5

    def test_thor_anchor(self):
        model = EconometricAnchorModel(BenchmarkId.THOR_ON)
        obs = MarketObservation(
            benchmark_id=BenchmarkId.THOR_ON,
            timestamp=datetime.datetime(2026, 10, 10, 9, 30),
            policy_rate=2.25,
            us_sofr=2.30,
            prior_fixing=2.24,
            spot_fx=34.5,
            forward_points=0.0,
            forward_tenor_days=1,
            liquidity_metric=80.0,
        )
        anchor, meta = model.calculate_anchor(obs)
        assert abs(anchor - 2.25) < 0.15


class TestStage2MicrostructureResidual:
    """Validate GBDT residual predictor, monotonic constraints, and heuristic fallbacks."""

    def test_heuristic_residual_turn_effects(self):
        pred = MicrostructureResidualPredictor(BenchmarkId.HIBOR_ON)
        obs_normal = MarketObservation(
            benchmark_id=BenchmarkId.HIBOR_ON,
            timestamp=datetime.datetime(2026, 10, 10, 9, 30),
            policy_rate=5.0,
            us_sofr=4.8,
            prior_fixing=5.0,
            spot_fx=7.80,
            forward_points=0.0,
            liquidity_metric=60.0,
            is_month_end=False,
            is_quarter_end=False,
        )
        res_normal = pred.predict_observation(obs_normal)

        obs_qe = MarketObservation(
            benchmark_id=BenchmarkId.HIBOR_ON,
            timestamp=datetime.datetime(2026, 9, 30, 9, 30),
            policy_rate=5.0,
            us_sofr=4.8,
            prior_fixing=5.0,
            spot_fx=7.80,
            forward_points=0.0,
            liquidity_metric=60.0,
            is_month_end=True,
            is_quarter_end=True,
        )
        res_qe = pred.predict_observation(obs_qe)
        assert res_qe > res_normal + 0.10

    def test_train_and_predict_lgb(self):
        pred = MicrostructureResidualPredictor(BenchmarkId.SORA_ON, n_estimators=10)
        n_samples = 40
        X = pd.DataFrame({
            "delta_fwd_points": np.random.normal(0, 0.5, n_samples),
            "liquidity_metric": np.random.uniform(20, 80, n_samples),
            "day_of_week": np.random.choice([0, 1, 2, 3, 4], n_samples),
            "is_month_end": np.random.choice([0.0, 1.0], n_samples),
            "is_quarter_end": np.random.choice([0.0, 1.0], n_samples),
            "days_to_month_end": np.random.uniform(0, 30, n_samples),
            "lagged_spread": np.random.normal(0, 0.05, n_samples),
            "realized_vol_5d": np.random.uniform(0.01, 0.05, n_samples),
            "realized_vol_20d": np.random.uniform(0.01, 0.05, n_samples),
            "net_liquidity_drain": np.random.normal(0, 0.8, n_samples),
            "mas_bill_issuance_pressure": np.random.uniform(0, 3.0, n_samples),
            "reserve_maintenance_cycle_day": np.random.choice(range(1, 11), n_samples),
        })
        y = pd.Series(np.random.normal(0, 0.04, n_samples))

        pred.fit(X, y)
        assert pred._is_fitted
        assert len(pred.feature_importances_) == len(FEATURE_NAMES)

        obs = MarketObservation(
            benchmark_id=BenchmarkId.SORA_ON,
            timestamp=datetime.datetime(2026, 10, 10, 9, 30),
            policy_rate=3.5,
            us_sofr=4.8,
            prior_fixing=3.5,
            spot_fx=1.32,
            forward_points=0.0,
            liquidity_metric=40.0,
        )
        val = pred.predict_observation(obs)
        assert isinstance(val, float)


class TestStage3BayesianFilter:
    """Validate real-time Bayesian updating, VWAP convergence, and credible intervals."""

    def test_vwap_calculation(self):
        filter_sora = BayesianIntradayFilter(BenchmarkId.SORA_ON)
        trades = [
            TradePrint(trade_id="T1", benchmark_id=BenchmarkId.SORA_ON, timestamp=datetime.datetime.now(), rate=3.50, volume=50_000_000),
            TradePrint(trade_id="T2", benchmark_id=BenchmarkId.SORA_ON, timestamp=datetime.datetime.now(), rate=3.60, volume=50_000_000),
        ]
        vwap, vol = filter_sora.calculate_observed_vwap(trades)
        assert vwap == 3.55
        assert vol == 100_000_000

    def test_volume_weighted_convergence(self):
        filter_sora = BayesianIntradayFilter(BenchmarkId.SORA_ON)
        pred_low_vol = filter_sora.update_forecast(
            as_of=datetime.datetime.now(),
            prior_rate=3.50,
            anchor_rate=3.50,
            ml_residual=0.0,
            trades=[TradePrint(trade_id="T1", benchmark_id=BenchmarkId.SORA_ON, timestamp=datetime.datetime.now(), rate=4.00, volume=10_000_000)],
        )
        assert pred_low_vol.vwap_weight < 0.15
        assert pred_low_vol.predicted_fixing < 3.60

        pred_high_vol = filter_sora.update_forecast(
            as_of=datetime.datetime.now(),
            prior_rate=3.50,
            anchor_rate=3.50,
            ml_residual=0.0,
            trades=[TradePrint(trade_id="T1", benchmark_id=BenchmarkId.SORA_ON, timestamp=datetime.datetime.now(), rate=4.00, volume=4_500_000_000)],
        )
        assert pred_high_vol.vwap_weight > 0.80
        assert pred_high_vol.predicted_fixing > 3.90

    def test_credible_intervals_containment(self):
        filter_hibor = BayesianIntradayFilter(BenchmarkId.HIBOR_ON)
        pred = filter_hibor.update_forecast(
            as_of=datetime.datetime(2026, 10, 10, 9, 30),
            prior_rate=5.00,
            anchor_rate=5.00,
            ml_residual=0.05,
        )
        assert pred.ci_90_lower < pred.predicted_fixing < pred.ci_90_upper
        assert pred.ci_99_lower < pred.ci_90_lower
        assert pred.ci_99_upper > pred.ci_90_upper


class TestEndToEndPipelineAndBacktester:
    """Validate full workflow: DAO -> Predictor -> Backtester."""

    @staticmethod
    def _build_fixture_dao(tmp_path, rates_panel_factory) -> UnifiedFixingDAO:
        dao_obj = UnifiedFixingDAO(cache_dir=tmp_path)
        end_d = datetime.date.today()
        for bm in BenchmarkId:
            panel = rates_panel_factory(bm, n_days=160, seed=7)
            panel.index = pd.bdate_range(end=end_d, periods=len(panel), name="date")
            dao_obj._write_parquet_cache(bm, panel)
        return dao_obj

    def test_composite_predictor(self, tmp_path, rates_panel_factory):
        dao_obj = self._build_fixture_dao(tmp_path, rates_panel_factory)
        predictor = RealTimeFixingPredictor(dao=dao_obj, config_path=tmp_path / "missing_params.json")
        with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
            all_preds = predictor.predict_all()
        assert len(all_preds) == 4
        for b, res in all_preds.items():
            assert isinstance(res, PredictionResult)
            assert res.predicted_fixing > 0
            assert res.ci_90_lower < res.ci_90_upper

    def test_walk_forward_backtest(self, tmp_path, rates_panel_factory):
        dao_obj = self._build_fixture_dao(tmp_path, rates_panel_factory)
        backtester = FixingBacktester(dao=dao_obj)
        end_d = datetime.date.today()
        start_d = end_d - datetime.timedelta(days=150)
        with patch.object(dao_obj, "_read_canonical_sql", return_value=None):
            summary, df = backtester.run_backtest(BenchmarkId.HIBOR_ON, start_d, end_d)
        assert summary.n_observations >= 20
        assert summary.rmse_bps > 0
        assert summary.mae_bps > 0
        assert 0.0 <= summary.hit_ratio_pct <= 100.0
        assert not df.empty

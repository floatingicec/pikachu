"""
Composite Real-Time Fixing Predictor Engine.
Orchestrates:
- Stage 1: Macro & Policy Econometric Anchor
- Stage 2: Intraday Microstructure GBDT Residual Predictor
- Stage 3: Real-Time Bayesian Kalman / VWAP Filter
"""

from __future__ import annotations

import datetime
import logging
from typing import Dict, List, Optional, Tuple, Any
import pandas as pd
import numpy as np

from src.pricing.rates.fixing_predictor.types import (
    BenchmarkId,
    BenchmarkSpec,
    BENCHMARK_SPECS,
    MarketObservation,
    TradePrint,
    PredictionResult,
)
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.stage1_anchor import EconometricAnchorModel
from src.pricing.rates.fixing_predictor.stage2_residual import MicrostructureResidualPredictor
from src.pricing.rates.fixing_predictor.stage3_bayesian import BayesianIntradayFilter

logger = logging.getLogger(__name__)


class RealTimeFixingPredictor:
    """
    Production-grade intraday fixing forecast engine for APAC rates:
    HIBOR (ON, 1M), SORA (ON), and THOR (ON).
    """

    def __init__(self, dao: Optional[UnifiedFixingDAO] = None):
        self.dao = dao or UnifiedFixingDAO()
        self.anchors: Dict[BenchmarkId, EconometricAnchorModel] = {
            b: EconometricAnchorModel(b) for b in BenchmarkId
        }
        self.residuals: Dict[BenchmarkId, MicrostructureResidualPredictor] = {
            b: MicrostructureResidualPredictor(b) for b in BenchmarkId
        }
        self.bayesian_filters: Dict[BenchmarkId, BayesianIntradayFilter] = {
            b: BayesianIntradayFilter(b) for b in BenchmarkId
        }

    def train_models(
        self,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> Dict[BenchmarkId, Dict[str, float]]:
        """
        Train Stage 2 GBDT residual predictors on historical spreads.
        Returns feature importances for each benchmark.
        """
        importances: Dict[BenchmarkId, Dict[str, float]] = {}

        for b in BenchmarkId:
            df = self.dao.get_historical_fixings(b, start_date, end_date)
            if df.empty or len(df) < 30:
                logger.warning("Insufficient history to train %s, skipping.", b)
                continue

            # Calculate anchor across historical dataset
            anchor_vals = []
            prior_series = df["fixing"].shift(1).bfill()
            for (dt, row), prior_val in zip(df.iterrows(), prior_series):
                obs = MarketObservation(
                    benchmark_id=b,
                    timestamp=dt.to_pydatetime(),
                    policy_rate=row["policy_rate"],
                    us_sofr=row["us_sofr"],
                    prior_fixing=float(prior_val),  # Uncontaminated lag t-1
                    spot_fx=row["spot_fx"],
                    forward_points=row["fwd_points"],
                    forward_tenor_days=30 if b in (BenchmarkId.HIBOR_1M, BenchmarkId.SORA_ON) else 1,
                    liquidity_metric=row["liquidity_metric"],
                    net_liquidity_drain=float(row.get("net_liquidity_drain", 0.0)),
                    mas_bill_issuance_pressure=float(row.get("mas_bill_issuance_pressure", 0.0)),
                    reserve_maintenance_cycle_day=int(row.get("reserve_maintenance_cycle_day", 5)),
                )
                anc, _ = self.anchors[b].calculate_anchor(obs)
                anchor_vals.append(anc)

            # Target is the spread residual: actual fixing - macro anchor
            y = pd.Series(df["fixing"].values - np.array(anchor_vals), index=df.index)

            # Build feature matrix
            X = pd.DataFrame(index=df.index)
            X["delta_fwd_points"] = 0.0
            X["liquidity_metric"] = df["liquidity_metric"]
            X["day_of_week"] = df.index.dayofweek
            X["is_month_end"] = df["is_month_end"].astype(float)
            X["is_quarter_end"] = df["is_quarter_end"].astype(float)
            X["days_to_month_end"] = 30 - df.index.day
            X["lagged_spread"] = df["spread"]
            X["realized_vol_5d"] = df["spread"].rolling(5, min_periods=1).std().fillna(0.05)
            X["realized_vol_20d"] = df["spread"].rolling(20, min_periods=1).std().fillna(0.05)
            X["net_liquidity_drain"] = df["net_liquidity_drain"] if "net_liquidity_drain" in df.columns else 0.0
            X["mas_bill_issuance_pressure"] = df["mas_bill_issuance_pressure"] if "mas_bill_issuance_pressure" in df.columns else 0.0
            X["reserve_maintenance_cycle_day"] = df["reserve_maintenance_cycle_day"] if "reserve_maintenance_cycle_day" in df.columns else 5.0

            # Train Stage 2 LightGBM model
            self.residuals[b].fit(X, y)
            importances[b] = self.residuals[b].feature_importances_
            logger.info("Successfully trained GBDT residual model for %s", b.value)

        return importances

    def predict(
        self,
        benchmark_id: BenchmarkId,
        as_of: datetime.datetime,
        observation: Optional[MarketObservation] = None,
        trades: Optional[List[TradePrint]] = None,
    ) -> PredictionResult:
        """
        Generate real-time fixing prediction for a single benchmark.
        """
        obs = observation or self.dao.get_market_observation(benchmark_id, as_of)
        
        # 1. Stage 1: Macro Econometric Anchor
        anchor_rate, anchor_meta = self.anchors[benchmark_id].calculate_anchor(obs)

        # 2. Stage 2: Microstructure GBDT Residual
        ml_residual = self.residuals[benchmark_id].predict_observation(obs)

        # 3. Stage 3: Real-Time Bayesian Kalman / VWAP Filter
        if trades is None:
            trades = self.dao.get_intraday_trades(
                benchmark_id=benchmark_id,
                trade_date=as_of.date(),
                up_to_time=as_of.time(),
            )

        result = self.bayesian_filters[benchmark_id].update_forecast(
            as_of=as_of,
            prior_rate=obs.prior_fixing,
            anchor_rate=anchor_rate,
            ml_residual=ml_residual,
            trades=trades,
        )
        
        # Enrich metadata
        result.microstructure_notes.update(anchor_meta)
        return result

    def predict_all(
        self,
        as_of: Optional[datetime.datetime] = None,
    ) -> Dict[BenchmarkId, PredictionResult]:
        """Generate forecasts for all APAC benchmarks simultaneously."""
        now = as_of or datetime.datetime.now()
        results = {}
        for b in BenchmarkId:
            results[b] = self.predict(b, now)
        return results

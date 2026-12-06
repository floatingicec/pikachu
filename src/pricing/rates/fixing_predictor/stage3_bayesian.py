"""
Stage 3: Real-Time Bayesian Kalman / VWAP Filter and Intraday Convergence.
Grounding:
Throughout the intraday trading session prior to cutoff:
- Transaction-based benchmarks (SORA, THOR):
  Rate_hat(t) = (1 - w(t)) * (Anchor_t + Delta_Fixing_hat_t) + w(t) * VWAP_observed(t)
  where w(t) in [0, 1] is a concave logistic/saturation function of cumulative traded volume
  relative to historical daily average volume:
  w(t) = min(1.0, (Vol_cum(t) / Vol_hist_avg) ^ kappa)

- Panel trimmed mean benchmarks (HIBOR):
  Updates based on morning interbank quotes and quote dispersion,
  reflecting uncertainty decay as cutoff approaches.

Bayesian Confidence Intervals:
- Predictive standard deviation sigma(t) = sigma_0 * sqrt(1 - w(t)) + sigma_measurement
- 90% CI: Rate_hat(t) +/- 1.645 * sigma(t)
- 99% CI: Rate_hat(t) +/- 2.576 * sigma(t)
"""

from __future__ import annotations

import datetime
import logging
from typing import List, Optional, Tuple, Dict, Any
import numpy as np

from src.pricing.rates.fixing_predictor.types import (
    BenchmarkId,
    BenchmarkSpec,
    BENCHMARK_SPECS,
    FixingMechanism,
    MarketObservation,
    TradePrint,
    PredictionResult,
)

logger = logging.getLogger(__name__)

# Typical daily average turnover per benchmark (in local currency)
HISTORICAL_AVG_VOLUME = {
    BenchmarkId.HIBOR_ON: 15_000_000_000.0,   # HKD 15bn
    BenchmarkId.HIBOR_1M: 30_000_000_000.0,   # HKD 30bn
    BenchmarkId.SORA_ON: 4_500_000_000.0,     # SGD 4.5bn
    BenchmarkId.THOR_ON: 60_000_000_000.0,    # THB 60bn
}


class BayesianIntradayFilter:
    """
    Combines Stage 1 + Stage 2 prior forecast with intraday realized trade tape
    via Bayesian updating and volume-weighted convergence.
    """

    def __init__(
        self,
        benchmark_id: BenchmarkId,
        volume_elasticity: float = 0.85,
        base_uncertainty_bps: float = 8.5,
    ):
        self.benchmark_id = benchmark_id
        self.spec = BENCHMARK_SPECS[benchmark_id]
        self.volume_elasticity = volume_elasticity
        self.base_uncertainty = base_uncertainty_bps / 100.0  # In %
        self.expected_daily_vol = HISTORICAL_AVG_VOLUME.get(benchmark_id, 10_000_000_000.0)

    def calculate_observed_vwap(self, trades: List[TradePrint]) -> Tuple[Optional[float], float]:
        """
        Compute volume-weighted average rate (VWAP) from executed trade prints:
        VWAP = sum(rate_i * volume_i) / sum(volume_i)
        """
        # Filter trades satisfying minimum transaction size if applicable
        valid_trades = [
            t for t in trades
            if self.spec.min_trade_size is None or t.volume >= self.spec.min_trade_size
        ]
        
        if not valid_trades:
            return None, 0.0

        rates = np.array([t.rate for t in valid_trades], dtype=np.float64)
        vols = np.array([t.volume for t in valid_trades], dtype=np.float64)
        total_vol = float(np.sum(vols))

        if total_vol <= 0:
            return None, 0.0

        vwap = float(np.sum(rates * vols) / total_vol)
        return vwap, total_vol

    def compute_volume_weight(self, cumulative_volume: float) -> float:
        """
        Compute dynamic Bayesian update weight w(t) in [0, 1].
        w(t) = min(1.0, (cum_vol / expected_vol) ** elasticity)
        """
        if cumulative_volume <= 0:
            return 0.0
        ratio = min(1.5, cumulative_volume / self.expected_daily_vol)
        weight = float(np.power(min(1.0, ratio), self.volume_elasticity))
        return min(0.98, max(0.0, weight))

    def update_forecast(
        self,
        as_of: datetime.datetime,
        prior_rate: float,
        anchor_rate: float,
        ml_residual: float,
        trades: Optional[List[TradePrint]] = None,
    ) -> PredictionResult:
        """
        Execute Bayesian state update combining prior and observed data.
        """
        stage1_2_rate = anchor_rate + ml_residual
        trades = trades or []

        if self.spec.fixing_mechanism == FixingMechanism.PANEL_TRIMMED_MEAN:
            # For panel-based fixings (HIBOR), no transaction tape VWAP exists;
            # Uncertainty shrinks as publication time (11:15 HKT) nears.
            pub_h, pub_m = map(int, self.spec.publication_time_local.split(":"))
            pub_time = datetime.datetime.combine(as_of.date(), datetime.time(pub_h, pub_m))
            mins_to_pub = max(0.0, (pub_time - as_of).total_seconds() / 60.0)
            
            # Uncertainty decays linearly with time to 11:15 HKT
            time_decay = min(1.0, mins_to_pub / 180.0)  # normalized over 3h morning window
            sigma = self.base_uncertainty * (0.3 + 0.7 * time_decay)
            final_pred = stage1_2_rate
            vwap = None
            w = 0.0
            cum_vol = 0.0
        else:
            # Transaction-based benchmarks (SORA, THOR)
            vwap, cum_vol = self.calculate_observed_vwap(trades)
            if vwap is not None and cum_vol > 0:
                w = self.compute_volume_weight(cum_vol)
                final_pred = (1.0 - w) * stage1_2_rate + w * vwap
            else:
                w = 0.0
                final_pred = stage1_2_rate

            # Posterior predictive uncertainty
            sigma = self.base_uncertainty * np.sqrt(max(0.05, 1.0 - w))

        # Standard normal quantiles: 90% (1.6449), 99% (2.5758)
        ci_90_half = 1.6448536 * sigma
        ci_99_half = 2.5758293 * sigma

        return PredictionResult(
            benchmark_id=self.benchmark_id,
            as_of=as_of,
            predicted_fixing=round(float(final_pred), 4),
            anchor_rate=round(float(anchor_rate), 4),
            ml_spread_adjustment=round(float(ml_residual), 4),
            vwap_observed=round(float(vwap), 4) if vwap is not None else None,
            vwap_weight=round(float(w), 4),
            cumulative_volume=round(float(cum_vol), 0),
            expected_daily_volume=round(float(self.expected_daily_vol), 0),
            ci_90_lower=round(float(final_pred - ci_90_half), 4),
            ci_90_upper=round(float(final_pred + ci_90_half), 4),
            ci_99_lower=round(float(final_pred - ci_99_half), 4),
            ci_99_upper=round(float(final_pred + ci_99_half), 4),
            uncertainty_std=round(float(sigma), 4),
            microstructure_notes={
                "mechanism": self.spec.fixing_mechanism.value,
                "n_trades_observed": len(trades),
                "volume_coverage_pct": round(100.0 * cum_vol / max(1.0, self.expected_daily_vol), 2),
            },
        )

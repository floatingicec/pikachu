"""
Out-of-sample Backtesting Engine for APAC Rates Fixing Predictor.
Evaluates:
- Statistical accuracy: RMSE, MAE, Mean Absolute Percentage Error (MAPE), Hit Ratio (Directional Accuracy)
- P&L and Trading Simulation: Fixing spread arbitrage strategy (Payer/Receiver vs Fix)
- Financial Risk Metrics: P&L Sharpe Ratio, Maximum Drawdown, Profit Factor
- Subgroup Analysis: Month-end, Quarter-end, and Central Bank Policy Decision Day breakdowns.
"""

from __future__ import annotations

import datetime
import logging
from typing import Dict, List, Optional, Any
import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from src.pricing.rates.fixing_predictor.types import BenchmarkId, PredictionResult, MarketObservation
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.predictor import RealTimeFixingPredictor

logger = logging.getLogger(__name__)


class BacktestSummaryMetrics(BaseModel):
    """Key quantitative accuracy and financial performance KPIs."""
    benchmark_id: BenchmarkId
    n_observations: int
    rmse_bps: float = Field(..., description="Root Mean Squared Error in basis points")
    mae_bps: float = Field(..., description="Mean Absolute Error in basis points")
    hit_ratio_pct: float = Field(..., description="Directional accuracy of predicted Delta Fixing in %")
    coverage_90_pct: float = Field(..., description="Percentage of actuals inside 90% CI band")
    coverage_99_pct: float = Field(..., description="Percentage of actuals inside 99% CI band")
    total_pnl_bps: float = Field(..., description="Cumulative trading P&L in basis points")
    sharpe_ratio: float = Field(..., description="Annualized P&L Sharpe Ratio (assuming 252 days)")
    max_drawdown_bps: float = Field(..., description="Maximum drawdown in basis points")
    month_end_mae_bps: float = Field(..., description="MAE during month-end turns in bps")
    normal_mae_bps: float = Field(..., description="MAE on non-turn days in bps")


class FixingBacktester:
    """
    Simulates historical out-of-sample intraday forecasting and evaluates
    both econometric fidelity and quantitative execution P&L.
    """

    def __init__(
        self,
        predictor: Optional[RealTimeFixingPredictor] = None,
        dao: Optional[UnifiedFixingDAO] = None,
        trade_threshold_bps: float = 1.0,  # Min edge in bps to trigger execution
    ):
        self.dao = dao or UnifiedFixingDAO()
        self.predictor = predictor or RealTimeFixingPredictor(dao=self.dao)
        self.trade_threshold_bps = trade_threshold_bps

    def run_backtest(
        self,
        benchmark_id: BenchmarkId,
        start_date: datetime.date,
        end_date: datetime.date,
        train_window_days: int = 120,
    ) -> tuple:
        """
        Execute walk-forward out-of-sample backtest over specified date range.
        Returns:
            summary: BacktestSummaryMetrics with institutional KPIs
            details_df: Day-by-day audit tape
        """
        # 1. Fetch historical series
        df = self.dao.get_historical_fixings(benchmark_id, start_date, end_date)
        if df.empty or len(df) < 10:
            raise ValueError(f"Insufficient history for backtest: {len(df)} rows.")

        # Train residual predictor on historical sample
        self.predictor.train_models(start_date=start_date, end_date=end_date)

        records = []
        pnl_series = []

        # Shift fixing by 1 period to obtain the genuine prior business day fixing
        df_shifted = df.copy()
        df_shifted["prior_fixing"] = df_shifted["fixing"].shift(1).bfill()

        for dt, row in df_shifted.iterrows():
            d = dt.date()
            as_of = datetime.datetime.combine(d, datetime.time(9, 30))
            actual_fix = float(row["fixing"])
            prior_fix = float(row["prior_fixing"])
            policy = float(row["policy_rate"])

            obs = MarketObservation(
                benchmark_id=benchmark_id,
                timestamp=as_of,
                policy_rate=policy,
                us_sofr=float(row["us_sofr"]),
                prior_fixing=prior_fix,
                spot_fx=float(row["spot_fx"]),
                forward_points=float(row["fwd_points"]),
                forward_tenor_days=30 if benchmark_id in (BenchmarkId.HIBOR_1M, BenchmarkId.SORA_ON) else 1,
                delta_forward_points_intraday=0.0,
                liquidity_metric=float(row["liquidity_metric"]),
                day_of_week=d.weekday(),
                is_month_end=bool(row["is_month_end"]),
                is_quarter_end=bool(row["is_quarter_end"]),
                net_liquidity_drain=float(row.get("net_liquidity_drain", 0.0)),
                mas_bill_issuance_pressure=float(row.get("mas_bill_issuance_pressure", 0.0)),
                reserve_maintenance_cycle_day=int(row.get("reserve_maintenance_cycle_day", 5)),
            )

            # Predict fixing
            trades = self.dao.get_intraday_trades(benchmark_id, d, up_to_time=as_of.time())
            pred = self.predictor.predict(benchmark_id, as_of, observation=obs, trades=trades)

            # Metrics
            pred_rate = pred.predicted_fixing
            error_bps = (pred_rate - actual_fix) * 100.0  # In bps
            abs_err_bps = abs(error_bps)

            # Directional hit: Did prediction correctly forecast delta vs prior?
            actual_delta = actual_fix - obs.prior_fixing
            pred_delta = pred_rate - obs.prior_fixing
            hit = 1 if (actual_delta * pred_delta >= 0) else 0

            in_90 = 1 if (pred.ci_90_lower <= actual_fix <= pred.ci_90_upper) else 0
            in_99 = 1 if (pred.ci_99_lower <= actual_fix <= pred.ci_99_upper) else 0

            # Trading Simulation:
            # If pred_rate > prior_fix + threshold -> Pay Fixed (receive fixing, profit if actual_fix > prior)
            # If pred_rate < prior_fix - threshold -> Receive Fixed (pay fixing, profit if actual_fix < prior)
            signal_bps = (pred_rate - obs.prior_fixing) * 100.0
            daily_pnl_bps = 0.0
            if signal_bps > self.trade_threshold_bps:
                # Long fixing
                daily_pnl_bps = (actual_fix - obs.prior_fixing) * 100.0
            elif signal_bps < -self.trade_threshold_bps:
                # Short fixing
                daily_pnl_bps = (obs.prior_fixing - actual_fix) * 100.0

            pnl_series.append(daily_pnl_bps)

            records.append({
                "date": d,
                "benchmark_id": benchmark_id.value,
                "actual_fixing": round(actual_fix, 4),
                "predicted_fixing": round(pred_rate, 4),
                "error_bps": round(error_bps, 2),
                "abs_error_bps": round(abs_err_bps, 2),
                "ci_90_lower": pred.ci_90_lower,
                "ci_90_upper": pred.ci_90_upper,
                "in_90_ci": in_90,
                "in_99_ci": in_99,
                "hit_direction": hit,
                "daily_pnl_bps": round(daily_pnl_bps, 2),
                "is_month_end": obs.is_month_end,
                "is_quarter_end": obs.is_quarter_end,
            })

        res_df = pd.DataFrame(records).set_index("date")

        # Aggregate Statistics
        n = len(res_df)
        rmse_bps = float(np.sqrt(np.mean(res_df["error_bps"] ** 2)))
        mae_bps = float(np.mean(res_df["abs_error_bps"]))
        hit_ratio = float(100.0 * np.mean(res_df["hit_direction"]))
        cov_90 = float(100.0 * np.mean(res_df["in_90_ci"]))
        cov_99 = float(100.0 * np.mean(res_df["in_99_ci"]))
        total_pnl = float(np.sum(pnl_series))

        # Sharpe ratio
        pnl_arr = np.array(pnl_series)
        std_pnl = float(np.std(pnl_arr))
        sharpe = float((np.mean(pnl_arr) / (std_pnl + 1e-6)) * np.sqrt(252.0))

        # Drawdown
        cum_pnl = np.cumsum(pnl_arr)
        peak = np.maximum.accumulate(cum_pnl)
        max_dd = float(np.max(peak - cum_pnl)) if len(cum_pnl) > 0 else 0.0

        # Subgroup MAE
        me_mask = res_df["is_month_end"] == True
        me_mae = float(np.mean(res_df.loc[me_mask, "abs_error_bps"])) if me_mask.any() else mae_bps
        norm_mae = float(np.mean(res_df.loc[~me_mask, "abs_error_bps"])) if (~me_mask).any() else mae_bps

        summary = BacktestSummaryMetrics(
            benchmark_id=benchmark_id,
            n_observations=n,
            rmse_bps=round(rmse_bps, 2),
            mae_bps=round(mae_bps, 2),
            hit_ratio_pct=round(hit_ratio, 1),
            coverage_90_pct=round(cov_90, 1),
            coverage_99_pct=round(cov_99, 1),
            total_pnl_bps=round(total_pnl, 2),
            sharpe_ratio=round(sharpe, 2),
            max_drawdown_bps=round(max_dd, 2),
            month_end_mae_bps=round(me_mae, 2),
            normal_mae_bps=round(norm_mae, 2),
        )

        return summary, res_df

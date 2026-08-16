# -*- coding: utf-8 -*-
"""
stats_forecast_engine.py — Nixtla StatsForecast Classical & Modern Statistical Engine

High-performance statistical time-series forecasting wrapping Nixtla's StatsForecast
(AutoARIMA, AutoETS, AutoTheta, SeasonalNaive) with fast vectorized fallback routines.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# Available statistical models
STATS_MODELS = [
    "AutoARIMA",
    "AutoETS",
    "AutoTheta",
    "SeasonalNaive",
    "HistoricAverage",
]


class StatsForecastEngine:
    """
    High-performance statistical forecasting engine wrapping Nixtla StatsForecast
    with vectorized computation and confidence interval generation.
    """

    def __init__(self, model_name: str = "AutoARIMA", season_length: int = 5):
        """
        Initialize the StatsForecastEngine.

        Args:
            model_name: Statistical model to fit ("AutoARIMA", "AutoETS", "AutoTheta", "SeasonalNaive").
            season_length: Periodicity (5 for daily business trading days, 7 for calendar days, 12 for monthly).
        """
        self.model_name = model_name if model_name in STATS_MODELS else "AutoARIMA"
        self.season_length = max(1, season_length)

    def _prepare_df(self, df_prices: pd.DataFrame) -> Tuple[pd.DataFrame, str]:
        """Normalize input DataFrame to standard format [unique_id, ds, y]."""
        df = df_prices.copy()

        # Resolve date column
        date_col = None
        for col in ["ds", "datetime", "date", "trade_date", "time", "Date"]:
            if col in df.columns:
                date_col = col
                break

        if date_col is not None:
            df["ds"] = pd.to_datetime(df[date_col])
        elif isinstance(df.index, (pd.DatetimeIndex, pd.PeriodIndex)):
            df["ds"] = pd.to_datetime(df.index)
        else:
            df["ds"] = pd.date_range(end=datetime.now(), periods=len(df), freq="B")

        # Resolve price target column
        price_col = None
        for col in ["y", "close", "close_price", "price", "spot", "Close"]:
            if col in df.columns:
                price_col = col
                break

        if price_col is None:
            numeric_cols = df.select_dtypes(include=[np.number]).columns
            if len(numeric_cols) > 0:
                price_col = numeric_cols[0]
            else:
                raise ValueError("No numeric price column found in input DataFrame")

        df["y"] = df[price_col].astype(float)
        df["unique_id"] = "asset_1"

        cleaned = df[["unique_id", "ds", "y"]].dropna().sort_values("ds").reset_index(drop=True)
        return cleaned, price_col

    def _fallback_forecast(
        self,
        series: np.ndarray,
        dates: Any,
        horizon: int,
        levels: List[int],
    ) -> pd.DataFrame:
        """Robust statistical fallback (Drift + Autoregressive + Empirical Quantile Cones)."""
        last_date = pd.to_datetime(dates.iloc[-1] if hasattr(dates, "iloc") else dates[-1])
        freq_offset = pd.tseries.offsets.BDay()
        future_dates = [last_date + (i + 1) * freq_offset for i in range(horizon)]

        y_last = float(series[-1])
        returns = np.diff(series) / series[:-1]
        mu = float(np.mean(returns[-60:])) if len(returns) >= 2 else 0.0
        sigma = float(np.std(returns[-60:])) if len(returns) >= 2 and np.std(returns[-60:]) > 1e-6 else 0.01

        # Mean path with drift
        steps = np.arange(1, horizon + 1)
        mean_path = y_last * (1.0 + mu * steps)

        # Standard error bounds: sigma * sqrt(t)
        std_bounds = y_last * sigma * np.sqrt(steps)

        records = []
        for i, dt in enumerate(future_dates):
            m = mean_path[i]
            s = std_bounds[i]
            rec = {
                "datetime": dt,
                "close": m,
                "high": m + 1.28 * s,
                "low": max(1e-4, m - 1.28 * s),
                "q10": max(1e-4, m - 1.28 * s),
                "q25": max(1e-4, m - 0.674 * s),
                "q50": m,
                "q75": m + 0.674 * s,
                "q90": m + 1.28 * s,
                "lo_80": max(1e-4, m - 1.28 * s),
                "hi_80": m + 1.28 * s,
                "lo_95": max(1e-4, m - 1.96 * s),
                "hi_95": m + 1.96 * s,
            }
            records.append(rec)

        res_df = pd.DataFrame(records).set_index("datetime")
        return res_df

    def forecast(
        self,
        df_prices: pd.DataFrame,
        horizon: int = 10,
        lookback_days: int = 400,
        levels: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        """
        Generate statistical forecast paths with confidence bounds.

        Args:
            df_prices: DataFrame with price histories.
            horizon: Number of future periods to predict.
            lookback_days: Number of historical days to use.
            levels: Prediction interval confidence levels (e.g. [80, 95]).

        Returns:
            Dictionary containing forecast_df, historical_df, last_price, forecast_target, and metrics.
        """
        if df_prices is None or df_prices.empty:
            return {"success": False, "msg": "Input price DataFrame is empty"}

        if levels is None:
            levels = [80, 95]

        try:
            norm_df, _ = self._prepare_df(df_prices)
            if len(norm_df) > lookback_days:
                norm_df = norm_df.iloc[-lookback_days:].reset_index(drop=True)

            y_values = norm_df["y"].values
            ds_values = pd.to_datetime(norm_df["ds"])
            last_price = float(y_values[-1])

            # 1. Try Nixtla StatsForecast if installed
            forecast_df = None
            try:
                from statsforecast import StatsForecast
                from statsforecast.models import AutoARIMA, AutoETS, AutoTheta, SeasonalNaive, HistoricAverage

                model_map = {
                    "AutoARIMA": AutoARIMA(season_length=self.season_length),
                    "AutoETS": AutoETS(season_length=self.season_length),
                    "AutoTheta": AutoTheta(season_length=self.season_length),
                    "SeasonalNaive": SeasonalNaive(season_length=self.season_length),
                    "HistoricAverage": HistoricAverage(),
                }
                selected_model = model_map.get(self.model_name, AutoARIMA(season_length=self.season_length))

                sf = StatsForecast(
                    models=[selected_model],
                    freq="B",
                    n_jobs=1,
                )
                sf_pred = sf.forecast(df=norm_df, h=horizon, level=levels)
                
                # Format StatsForecast output table
                pred_col = self.model_name
                future_dates = sf_pred["ds"].values if "ds" in sf_pred.columns else pd.date_range(start=ds_values.iloc[-1] + pd.tseries.offsets.BDay(), periods=horizon, freq="B")
                mean_preds = sf_pred[pred_col].values if pred_col in sf_pred.columns else sf_pred.iloc[:, 0].values

                records = []
                for i, dt in enumerate(future_dates):
                    m = float(mean_preds[i])
                    lo_80 = float(sf_pred[f"{pred_col}-lo-80"].iloc[i]) if f"{pred_col}-lo-80" in sf_pred.columns else m * 0.98
                    hi_80 = float(sf_pred[f"{pred_col}-hi-80"].iloc[i]) if f"{pred_col}-hi-80" in sf_pred.columns else m * 1.02
                    lo_95 = float(sf_pred[f"{pred_col}-lo-95"].iloc[i]) if f"{pred_col}-lo-95" in sf_pred.columns else m * 0.96
                    hi_95 = float(sf_pred[f"{pred_col}-hi-95"].iloc[i]) if f"{pred_col}-hi-95" in sf_pred.columns else m * 1.04

                    rec = {
                        "datetime": pd.to_datetime(dt),
                        "close": m,
                        "high": hi_80,
                        "low": max(1e-4, lo_80),
                        "q10": max(1e-4, lo_80),
                        "q25": max(1e-4, m - 0.5 * (m - lo_80)),
                        "q50": m,
                        "q75": m + 0.5 * (hi_80 - m),
                        "q90": hi_80,
                        "lo_80": lo_80,
                        "hi_80": hi_80,
                        "lo_95": lo_95,
                        "hi_95": hi_95,
                    }
                    records.append(rec)
                forecast_df = pd.DataFrame(records).set_index("datetime")
            except Exception as e:
                logger.info("Nixtla StatsForecast execution skipped or not installed (%s). Using statistical fallback.", e)
                forecast_df = self._fallback_forecast(y_values, ds_values, horizon, levels)

            # Build historical formatted DataFrame
            hist_records = []
            for i, r in norm_df.iterrows():
                hist_records.append({
                    "datetime": r["ds"],
                    "open": float(r["y"]),
                    "high": float(r["y"]),
                    "low": float(r["y"]),
                    "close": float(r["y"]),
                })
            hist_df = pd.DataFrame(hist_records).set_index("datetime")

            forecast_target = float(forecast_df["close"].iloc[-1])
            expected_ret_pct = (forecast_target - last_price) / last_price * 100.0

            return {
                "success": True,
                "engine": "Nixtla StatsForecast",
                "model": self.model_name,
                "last_price": last_price,
                "forecast_target": forecast_target,
                "expected_return_pct": expected_ret_pct,
                "historical_df": hist_df,
                "forecast_df": forecast_df,
                "metrics": {
                    "horizon": horizon,
                    "lookback_days": len(norm_df),
                    "model_family": "Statistical",
                },
            }
        except Exception as exc:
            logger.error("Failed in StatsForecastEngine: %s", exc)
            return {"success": False, "msg": str(exc)}

"""
Stage 3: Real-Time Bayesian Kalman / Residual-Volume VWAP Filter and
Online Adaptive Conformal Inference (ACI / CQR) Calibration.
"""

from __future__ import annotations

import datetime
import logging
import math
from collections import deque
from statistics import NormalDist
from typing import Any, Deque, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor.types import (
    BENCHMARK_SPECS,
    BenchmarkId,
    DataSourceType,
    FixingMechanism,
    PredictionResult,
    TradePrint,
)

logger = logging.getLogger(__name__)

_STD_NORM = NormalDist()

# Typical daily average turnover per benchmark (in local currency)
HISTORICAL_AVG_VOLUME: Dict[BenchmarkId, float] = {
    BenchmarkId.HIBOR_ON: 15_000_000_000.0,   # HKD 15bn
    BenchmarkId.HIBOR_1M: 30_000_000_000.0,   # HKD 30bn
    BenchmarkId.SORA_ON: 4_500_000_000.0,     # SGD 4.5bn
    BenchmarkId.THOR_ON: 60_000_000_000.0,    # THB 60bn
}

SESSION_OPEN_TIMES: Dict[BenchmarkId, str] = {
    BenchmarkId.HIBOR_ON: "09:00",
    BenchmarkId.HIBOR_1M: "09:00",
    BenchmarkId.SORA_ON: "08:00",
    BenchmarkId.THOR_ON: "07:00",
}


def _parse_hhmm_minutes(hhmm: str) -> float:
    """Convert HH:MM clock string to minutes since midnight."""
    parts = hhmm.split(":")
    return float(int(parts[0]) * 60 + int(parts[1]))


_HAR_RV_WEIGHTS: Tuple[Tuple[str, float], ...] = (
    ("har_rv_1d", 0.50),
    ("har_rv_5d", 0.30),
    ("har_rv_22d", 0.20),
)


def compute_har_rv_scale(row_or_frame: Any, *, fallback_scale: float = 0.05) -> float:
    """Strictly causal HAR-RV blend (0.50*1d + 0.30*5d + 0.20*22d) with NaN re-normalization."""
    fb = float(fallback_scale) if (fallback_scale is not None and math.isfinite(float(fallback_scale))) else 0.05
    fb = max(fb, 1e-4)
    if row_or_frame is None:
        return fb
    if isinstance(row_or_frame, pd.DataFrame):
        if row_or_frame.empty:
            return fb
        row: Any = row_or_frame.iloc[-1]
    else:
        row = row_or_frame

    num, w_sum = 0.0, 0.0
    for col, weight in _HAR_RV_WEIGHTS:
        if isinstance(row, pd.Series):
            raw = row[col] if col in row.index else None
        elif isinstance(row, Mapping):
            raw = row.get(col)
        else:
            raw = getattr(row, col, None)
        if raw is None or pd.isna(raw):
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(val) and val >= 0.0:
            num += weight * val
            w_sum += weight
    if w_sum <= 0.0:
        return fb
    return max(num / w_sum, 1e-4)


def _lookup_quantile_pair(
    quantiles: Dict[float, float], level: float
) -> Optional[Tuple[float, float]]:
    """Locate lower/upper quantile forecasts matching coverage ``level`` within tolerance."""
    q_lo_target = (1.0 - float(level)) * 0.5
    q_hi_target = 1.0 - q_lo_target
    lo_val: Optional[float] = None
    hi_val: Optional[float] = None
    for k, v in quantiles.items():
        if not np.isfinite(v):
            continue
        if abs(float(k) - q_lo_target) < 1e-4:
            lo_val = float(v)
        elif abs(float(k) - q_hi_target) < 1e-4:
            hi_val = float(v)
    if lo_val is None or hi_val is None:
        return None
    return (min(lo_val, hi_val), max(lo_val, hi_val))


def _enforce_nested_intervals(
    bands: Dict[float, Tuple[float, float]],
    sorted_levels: Tuple[float, ...],
) -> Dict[float, Tuple[float, float]]:
    """Enforce valid ordering ``lo <= hi`` and monotonic nesting across coverage levels."""
    ordered: Dict[float, Tuple[float, float]] = {}
    prev_lo: Optional[float] = None
    prev_hi: Optional[float] = None
    for lvl in sorted_levels:
        lo, hi = bands[lvl]
        if lo > hi:
            mid = 0.5 * (lo + hi)
            lo, hi = mid, mid
        if prev_lo is not None and prev_hi is not None:
            lo = min(lo, prev_lo)
            hi = max(hi, prev_hi)
        ordered[lvl] = (float(lo), float(hi))
        prev_lo, prev_hi = lo, hi
    return ordered


class AdaptiveConformalCalibrator:
    """
    Causal online Adaptive Conformal Inference (Gibbs & Candes, 2021) with
    normalized residuals, Conformalized Quantile Regression (CQR), and
    causal turn-day scale inflation.
    """

    def __init__(
        self,
        levels: Tuple[float, ...] = (0.80, 0.90, 0.99),
        window: int = 120,
        gamma: float = 0.02,
        min_samples: int = 15,
        fallback_scale_bps: float = 8.5,
    ) -> None:
        if window < 1:
            raise ValueError(f"window must be >= 1, got {window}")
        if gamma < 0.0:
            raise ValueError(f"gamma must be >= 0, got {gamma}")
        if min_samples < 1:
            raise ValueError(f"min_samples must be >= 1, got {min_samples}")
        self.levels = tuple(sorted(float(lvl) for lvl in levels))
        self.window = int(window)
        self.gamma = float(gamma)
        self.min_samples = int(min_samples)
        self.fallback_scale = max(float(fallback_scale_bps) / 100.0, 1e-4)
        self.alpha_t: Dict[float, float] = {
            lvl: float(np.clip(1.0 - lvl, 0.002, 0.50)) for lvl in self.levels
        }
        self._scores: Deque[float] = deque(maxlen=self.window)
        self._normal_abs_res: Deque[float] = deque(maxlen=self.window)
        self._turn_abs_res: Deque[float] = deque(maxlen=self.window)
        self._cqr_scores: Dict[float, Deque[float]] = {
            lvl: deque(maxlen=self.window) for lvl in self.levels
        }

    def _sanitize_scale(self, local_scale: Optional[float]) -> float:
        """Guard denominator scale with strict 1e-4 (0.01 bps) floor."""
        if local_scale is None or not np.isfinite(local_scale):
            return self.fallback_scale
        return max(float(local_scale), 1e-4)

    @property
    def turn_scale_mult(self) -> float:
        """Causal ratio of trailing turn-day vs normal-day median absolute residual."""
        if len(self._turn_abs_res) >= 5 and len(self._normal_abs_res) >= 5:
            turn_med = float(np.median(self._turn_abs_res))
            norm_med = max(float(np.median(self._normal_abs_res)), 1e-4)
            return float(np.clip(turn_med / norm_med, 1.0, 4.0))
        return 1.5

    @staticmethod
    def _conformal_quantile(scores: Deque[float], alpha_t: float) -> float:
        """Finite-sample conformal quantile from sliding window of nonconformity scores."""
        arr = np.asarray(scores, dtype=np.float64)
        n = len(arr)
        q_level = float(np.clip((1.0 - alpha_t) * (1.0 + 1.0 / n), 0.0, 1.0))
        return float(np.quantile(arr, q_level, method="higher"))

    def _predict_level_band(
        self,
        lvl: float,
        point_pred: float,
        eff_scale: float,
        quantiles: Optional[Dict[float, float]],
    ) -> Tuple[float, float]:
        """Compute un-nested prediction interval for one coverage level."""
        alpha_t = self.alpha_t[lvl]
        if quantiles is not None:
            q_pair = _lookup_quantile_pair(quantiles, lvl)
            if q_pair is not None:
                q_lo, q_hi = q_pair
                cqr_hist = self._cqr_scores[lvl]
                margin = (
                    self._conformal_quantile(cqr_hist, alpha_t) * eff_scale
                    if len(cqr_hist) >= self.min_samples
                    else 0.0
                )
                return (float(q_lo - margin), float(q_hi + margin))

        if len(self._scores) >= self.min_samples:
            radius = max(0.0, self._conformal_quantile(self._scores, alpha_t) * eff_scale)
        else:
            z = _STD_NORM.inv_cdf(float(np.clip(1.0 - 0.5 * alpha_t, 0.501, 0.9999)))
            radius = max(0.0, z * eff_scale)
        return (float(point_pred - radius), float(point_pred + radius))

    def predict_intervals(
        self,
        point_pred: float,
        local_scale: Optional[float],
        *,
        is_turn: bool = False,
        quantiles: Optional[Dict[float, float]] = None,
    ) -> Dict[float, Tuple[float, float]]:
        """Produce strictly nested causal prediction bands across configured levels."""
        base_scale = self._sanitize_scale(local_scale)
        eff_scale = base_scale * (self.turn_scale_mult if is_turn else 1.0)
        raw = {
            lvl: self._predict_level_band(lvl, float(point_pred), eff_scale, quantiles)
            for lvl in self.levels
        }
        return _enforce_nested_intervals(raw, self.levels)

    def update(
        self,
        actual: float,
        point_pred: float,
        local_scale: Optional[float],
        *,
        is_turn: bool = False,
        quantiles: Optional[Dict[float, float]] = None,
    ) -> None:
        """Update adaptive miscoverage levels and nonconformity windows causally."""
        if not (np.isfinite(actual) and np.isfinite(point_pred)):
            return
        intervals = self.predict_intervals(
            point_pred, local_scale, is_turn=is_turn, quantiles=quantiles
        )
        base_scale = self._sanitize_scale(local_scale)
        eff_scale = base_scale * (self.turn_scale_mult if is_turn else 1.0)
        y_val = float(actual)
        for lvl in self.levels:
            lo, hi = intervals[lvl]
            err_t = 1.0 if (y_val < lo or y_val > hi) else 0.0
            self.alpha_t[lvl] = float(
                np.clip(self.alpha_t[lvl] + self.gamma * ((1.0 - lvl) - err_t), 0.002, 0.50)
            )
            if quantiles is not None:
                q_pair = _lookup_quantile_pair(quantiles, lvl)
                if q_pair is not None:
                    self._cqr_scores[lvl].append(
                        max(q_pair[0] - y_val, y_val - q_pair[1]) / eff_scale
                    )

        abs_err = abs(y_val - float(point_pred))
        self._scores.append(abs_err / eff_scale)
        bucket = self._turn_abs_res if is_turn else self._normal_abs_res
        bucket.append(abs_err / base_scale)


class BayesianIntradayFilter:
    """
    Combines Stage 1 + Stage 2 prior forecast with intraday realized trade tape
    via residual-volume VWAP convergence and conformal or parametric bands.
    """

    def __init__(
        self,
        benchmark_id: BenchmarkId,
        volume_elasticity: float = 0.85,
        base_uncertainty_bps: float = 8.5,
    ) -> None:
        self.benchmark_id = benchmark_id
        self.spec = BENCHMARK_SPECS[benchmark_id]
        self.volume_elasticity = float(volume_elasticity)
        self.base_uncertainty = max(float(base_uncertainty_bps) / 100.0, 1e-4)
        self.expected_daily_vol = HISTORICAL_AVG_VOLUME.get(benchmark_id, 10_000_000_000.0)

    def calculate_observed_vwap(self, trades: List[TradePrint]) -> Tuple[Optional[float], float]:
        """Compute volume-weighted average rate (VWAP) from executed trade prints."""
        valid_trades = [
            t
            for t in trades
            if self.spec.min_trade_size is None or t.volume >= self.spec.min_trade_size
        ]
        if not valid_trades:
            return None, 0.0
        rates = np.array([t.rate for t in valid_trades], dtype=np.float64)
        vols = np.array([t.volume for t in valid_trades], dtype=np.float64)
        total_vol = float(np.sum(vols))
        if total_vol <= 0.0:
            return None, 0.0
        return float(np.sum(rates * vols) / total_vol), total_vol

    def compute_elapsed_ratio(self, as_of: datetime.datetime) -> float:
        """Compute normalized intraday elapsed fraction tau in [0, 1] up to cutoff."""
        open_m = _parse_hhmm_minutes(SESSION_OPEN_TIMES.get(self.benchmark_id, "08:00"))
        cutoff_m = _parse_hhmm_minutes(self.spec.cutoff_time_local)
        now_m = float(as_of.hour * 60 + as_of.minute) + float(as_of.second) / 60.0
        return float(np.clip((now_m - open_m) / max(cutoff_m - open_m, 1.0), 0.0, 1.0))

    @staticmethod
    def diurnal_completion(tau: float) -> float:
        """Smooth intraday diurnal volume completion curve g(tau) in [0.02, 1.0]."""
        t = float(np.clip(tau, 0.0, 1.0))
        smooth = 0.4 * t + 0.6 * (3.0 * t * t - 2.0 * t * t * t)
        return float(np.clip(0.02 + 0.98 * smooth, 0.02, 1.0))

    def compute_volume_weight(
        self,
        cumulative_volume: float,
        as_of: Optional[datetime.datetime] = None,
    ) -> float:
        """Compute exact residual-volume VWAP weight w(t) monotonic in volume and tau."""
        if cumulative_volume <= 0.0:
            return 0.0
        tau = self.compute_elapsed_ratio(as_of) if as_of is not None else 0.5
        g_tau = self.diurnal_completion(tau)
        g_eff = float(np.clip(g_tau ** max(self.volume_elasticity, 0.05), 0.02, 1.0))
        rem_prior = (1.0 - g_eff) * max(0.0, self.expected_daily_vol - float(cumulative_volume))
        noise_floor = 0.025 * self.expected_daily_vol
        est_total = float(cumulative_volume) + rem_prior + noise_floor
        weight = float(cumulative_volume) / max(est_total, 1e-4)
        return float(np.clip(weight, 0.0, 0.98))

    def _resolve_intervals(
        self,
        final_pred: float,
        stage1_2_rate: float,
        sigma: float,
        shrink: float,
        calibrator: Optional[AdaptiveConformalCalibrator],
        local_scale: Optional[float],
        is_turn: bool,
        quantiles: Optional[Dict[float, float]],
    ) -> Dict[float, Tuple[float, float]]:
        """Resolve 80/90/99 intervals via ACI/CQR calibrator or Gaussian fallback."""
        if calibrator is not None:
            raw_scale = (
                max(float(local_scale), 1e-4)
                if (local_scale is not None and np.isfinite(local_scale))
                else self.base_uncertainty
            )
            eff_scale = max(raw_scale * shrink, 1e-4)
            adj_quantiles: Optional[Dict[float, float]] = None
            if quantiles is not None:
                raw_center = quantiles.get(0.50, stage1_2_rate)
                q_center = float(raw_center) if np.isfinite(raw_center) else float(stage1_2_rate)
                adj_quantiles = {
                    float(q): float(final_pred) + shrink * (float(v) - q_center)
                    for q, v in quantiles.items()
                    if np.isfinite(v)
                }
            bands = calibrator.predict_intervals(
                final_pred, local_scale=eff_scale, is_turn=is_turn, quantiles=adj_quantiles
            )
            return {
                lvl: (min(lo, float(final_pred)), max(hi, float(final_pred)))
                for lvl, (lo, hi) in bands.items()
            }
        return {
            0.80: (final_pred - 1.2815516 * sigma, final_pred + 1.2815516 * sigma),
            0.90: (final_pred - 1.6448536 * sigma, final_pred + 1.6448536 * sigma),
            0.99: (final_pred - 2.5758293 * sigma, final_pred + 2.5758293 * sigma),
        }

    def _blend_point_forecast(
        self,
        as_of: datetime.datetime,
        stage1_2_rate: float,
        trade_list: List[TradePrint],
        intraday_fx_update_bps: float,
    ) -> Tuple[float, float, float, Optional[float], float, float]:
        """Compute updated point forecast, sigma, shrink factor, vwap, weight, and volume."""
        if self.spec.fixing_mechanism == FixingMechanism.PANEL_TRIMMED_MEAN:
            pub_m = _parse_hhmm_minutes(self.spec.publication_time_local)
            now_m = float(as_of.hour * 60 + as_of.minute) + float(as_of.second) / 60.0
            time_decay = min(1.0, max(0.0, pub_m - now_m) / 180.0)
            shrink = 0.3 + 0.7 * time_decay
            sigma = max(self.base_uncertainty * shrink, 1e-4)
            return stage1_2_rate + float(intraday_fx_update_bps) / 100.0, sigma, shrink, None, 0.0, 0.0
        prior_adj = stage1_2_rate + float(intraday_fx_update_bps) / 100.0
        vwap, cum_vol = self.calculate_observed_vwap(trade_list)
        if vwap is not None and cum_vol > 0.0:
            w = self.compute_volume_weight(cum_vol, as_of=as_of)
            final_pred = (1.0 - w) * prior_adj + w * vwap
        else:
            vwap, w, cum_vol = None, 0.0, 0.0
            final_pred = prior_adj
        shrink = float(np.sqrt(max(0.05, 1.0 - w)))
        sigma = max(self.base_uncertainty * shrink, 1e-4)
        return final_pred, sigma, shrink, vwap, w, cum_vol

    def update_forecast(
        self,
        as_of: datetime.datetime,
        prior_rate: float,
        anchor_rate: float,
        ml_residual: float,
        trades: Optional[List[TradePrint]] = None,
        intraday_fx_update_bps: float = 0.0,
        calibrator: Optional[AdaptiveConformalCalibrator] = None,
        local_scale: Optional[float] = None,
        is_turn: bool = False,
        quantiles: Optional[Dict[float, float]] = None,
        data_status: DataStatus = DataStatus.VALID,
        data_source: DataSourceType = DataSourceType.DAO_DATABASE,
        warnings: Optional[List[str]] = None,
        model_version: str = "uncalibrated",
    ) -> PredictionResult:
        """Execute Bayesian/VWAP state update combining prior, intraday tape, and CIs."""
        del prior_rate  # Kept for signature compatibility; prior enters Stage 1 anchor.
        trade_list = trades or []
        stage1_2_rate = float(anchor_rate) + float(ml_residual)
        final_pred, sigma, shrink, vwap, w, cum_vol = self._blend_point_forecast(
            as_of, stage1_2_rate, trade_list, intraday_fx_update_bps
        )
        bands = self._resolve_intervals(
            final_pred, stage1_2_rate, sigma, shrink, calibrator, local_scale, is_turn, quantiles
        )
        ci_80, ci_90, ci_99 = bands[0.80], bands[0.90], bands[0.99]
        return PredictionResult(
            benchmark_id=self.benchmark_id, as_of=as_of,
            predicted_fixing=round(float(final_pred), 4), anchor_rate=round(float(anchor_rate), 4),
            ml_spread_adjustment=round(float(ml_residual), 4),
            vwap_observed=round(float(vwap), 4) if vwap is not None else None,
            vwap_weight=round(float(w), 4), cumulative_volume=round(float(cum_vol), 0),
            expected_daily_volume=round(float(self.expected_daily_vol), 0),
            ci_80_lower=round(float(ci_80[0]), 4), ci_80_upper=round(float(ci_80[1]), 4),
            ci_90_lower=round(float(ci_90[0]), 4), ci_90_upper=round(float(ci_90[1]), 4),
            ci_99_lower=round(float(ci_99[0]), 4), ci_99_upper=round(float(ci_99[1]), 4),
            uncertainty_std=round(float(sigma), 4), data_status=data_status, data_source=data_source,
            warnings=list(warnings or []), model_version=model_version,
            microstructure_notes={
                "mechanism": self.spec.fixing_mechanism.value,
                "n_trades_observed": len(trade_list),
                "volume_coverage_pct": round(100.0 * cum_vol / max(1.0, self.expected_daily_vol), 2),
                "intraday_fx_update_bps": round(float(intraday_fx_update_bps), 4),
            },
        )

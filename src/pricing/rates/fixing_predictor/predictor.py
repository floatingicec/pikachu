"""
Composite Real-Time Fixing Predictor Engine.
Orchestrates:
- Stage 1: Macro & Policy Econometric Anchor
- Stage 2: Intraday Microstructure Multi-Family Residual Predictor
- Stage 3: Real-Time Bayesian Residual-Volume VWAP Filter & ACI Calibration
"""

from __future__ import annotations

import datetime
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.core.config import PROJECT_ROOT
from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.features import build_pit_feature_matrix
from src.pricing.rates.fixing_predictor.stage1_anchor import EconometricAnchorModel
from src.pricing.rates.fixing_predictor.stage2_residual import (
    MicrostructureResidualPredictor,
    _obs_to_feature_dict,
)
from src.pricing.rates.fixing_predictor.stage3_bayesian import (
    AdaptiveConformalCalibrator,
    BayesianIntradayFilter,
)
from src.pricing.rates.fixing_predictor.types import (
    BenchmarkId,
    DataSourceType,
    MarketObservation,
    PredictionResult,
    TradePrint,
)

logger = logging.getLogger(__name__)

DEFAULT_PARAMS_PATH: Path = PROJECT_ROOT / "config" / "fixing_predictor_params.json"


def load_calibrated_config(path: Optional[Path] = None) -> Dict[str, Any]:
    """Load promoted JSON configuration cleanly; returns ``{}`` when absent."""
    target = Path(path) if path is not None else DEFAULT_PARAMS_PATH
    if not target.exists():
        return {}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except Exception as exc:
        logger.warning("Failed reading calibrated config %s: %s", target, exc)
        return {}


def _extract_benchmark_entry(
    cfg: Dict[str, Any], benchmark_id: BenchmarkId
) -> Optional[Dict[str, Any]]:
    """Extract promoted benchmark config dict, returning None if absent or rejected."""
    if not cfg:
        return None
    benchmarks_map = cfg.get("benchmarks", cfg)
    entry = benchmarks_map.get(benchmark_id.value) if isinstance(benchmarks_map, dict) else None
    if not isinstance(entry, dict) or entry.get("promoted") is False:
        return None
    return entry


class RealTimeFixingPredictor:
    """
    Production-grade intraday fixing forecast engine for APAC rates:
    HIBOR (ON, 1M), SORA (ON), and THOR (ON).
    """

    def __init__(
        self,
        dao: Optional[UnifiedFixingDAO] = None,
        config_path: Optional[Path] = None,
    ) -> None:
        self.dao = dao or UnifiedFixingDAO()
        self.calibrated_config: Dict[str, Any] = load_calibrated_config(config_path)
        self.anchors: Dict[BenchmarkId, EconometricAnchorModel] = {}
        self.residuals: Dict[BenchmarkId, MicrostructureResidualPredictor] = {}
        self.bayesian_filters: Dict[BenchmarkId, BayesianIntradayFilter] = {}
        self.calibrators: Dict[BenchmarkId, AdaptiveConformalCalibrator] = {}
        self.model_versions: Dict[BenchmarkId, str] = {}
        for b in BenchmarkId:
            self._init_benchmark_components(b)

    def _init_benchmark_components(self, b: BenchmarkId) -> None:
        """Initialize Stage 1-3 components and ACI calibrator for one benchmark."""
        entry = _extract_benchmark_entry(self.calibrated_config, b)
        params = entry.get("config", entry) if entry is not None else {}
        if not isinstance(params, dict):
            params = {}
        anchor_mode = str(params.get("anchor_mode", "fixed_prior"))
        anchor_hl = float(params.get("anchor_halflife", 120.0))
        anchor_alpha = float(params.get("anchor_alpha", 10.0))
        model_family = str(params.get("model_family", "lgbm_monotonic"))
        model_params = params.get("model_params", {})
        if not isinstance(model_params, dict):
            model_params = {}
        vol_el = float(params.get("volume_elasticity", 0.85))
        base_unc_bps = float(params.get("base_uncertainty_bps", 8.5))
        aci_win = int(params.get("aci_window", 120))
        aci_gamma = float(params.get("aci_gamma", 0.02))

        self.anchors[b] = EconometricAnchorModel(
            b, mode=anchor_mode, halflife_days=anchor_hl, ridge_alpha=anchor_alpha
        )
        self.residuals[b] = MicrostructureResidualPredictor(
            b, model_family=model_family, **model_params
        )
        self.bayesian_filters[b] = BayesianIntradayFilter(
            b, volume_elasticity=vol_el, base_uncertainty_bps=base_unc_bps
        )
        self.calibrators[b] = AdaptiveConformalCalibrator(
            window=aci_win, gamma=aci_gamma, fallback_scale_bps=base_unc_bps
        )
        schema_ver = str(self.calibrated_config.get("schema_version", "calibrated"))
        self.model_versions[b] = (
            str(entry.get("model_version", schema_ver)) if entry is not None else "uncalibrated"
        )

    def _seed_calibrator(self, b: BenchmarkId, X: pd.DataFrame, y: pd.Series) -> None:
        """Seed ACI calibrator strictly causally using trailing walk-forward OOS residuals."""
        prev = self.calibrators[b]
        self.calibrators[b] = AdaptiveConformalCalibrator(
            levels=prev.levels,
            window=prev.window,
            gamma=prev.gamma,
            min_samples=prev.min_samples,
            fallback_scale_bps=prev.fallback_scale * 100.0,
        )
        if len(X) < 45:
            return
        split = max(30, len(X) - 60)
        anc_tmp = EconometricAnchorModel(
            b,
            mode=self.anchors[b].mode,
            halflife_days=self.anchors[b].halflife_days,
            ridge_alpha=self.anchors[b].ridge_alpha,
        )
        res_tmp = self.residuals[b]._spawn_child(self.residuals[b].model_family)
        anc_tmp.fit(X.iloc[:split], y.iloc[:split])
        anc_tr = anc_tmp.predict_batch(X.iloc[:split])
        res_tr = pd.Series(y.iloc[:split].to_numpy(dtype=np.float64) - anc_tr, index=X.iloc[:split].index)
        res_tmp.fit(X.iloc[:split], res_tr)

        X_tail, y_tail = X.iloc[split:], y.iloc[split:].to_numpy(dtype=np.float64)
        anc_oos = anc_tmp.predict_batch(X_tail)
        oos_preds = anc_oos + res_tmp.predict_batch(X_tail)
        q_oos = (
            res_tmp.predict_quantiles(X_tail)
            if res_tmp.model_family == "lgbm_quantile"
            else None
        )
        default_scale = self.bayesian_filters[b].base_uncertainty
        for i in range(len(X_tail)):
            row = X_tail.iloc[i]
            is_turn = bool(row.get("is_month_end_bday", 0.0) > 0.5 or row.get("is_quarter_end_bday", 0.0) > 0.5)
            rv = float(row.get("realized_vol_20d", np.nan))
            scale = max(rv, 1e-4) if (np.isfinite(rv) and rv > 0.0) else default_scale
            q_row = {q: float(anc_oos[i] + arr[i]) for q, arr in q_oos.items()} if q_oos else None
            self.calibrators[b].update(
                actual=float(y_tail[i]),
                point_pred=float(oos_preds[i]),
                local_scale=scale,
                is_turn=is_turn,
                quantiles=q_row,
            )

    def train_models(
        self,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> Dict[BenchmarkId, Dict[str, float]]:
        """Train Stage 1-2 PIT models and seed causal ACI calibrators per benchmark."""
        importances: Dict[BenchmarkId, Dict[str, float]] = {}
        for b in BenchmarkId:
            res = self.dao.load_historical_panel(
                b, start_date, end_date, policy=AccessPolicy.ANALYSIS
            )
            if res.status == DataStatus.UNAVAILABLE or res.data is None or len(res.data) < 30:
                logger.warning("Insufficient history to train %s, skipping.", b.value)
                continue
            X, y, _ = build_pit_feature_matrix(res.data, b)
            if len(X) < 30:
                logger.warning("Insufficient PIT rows (%d) to train %s, skipping.", len(X), b.value)
                continue
            self._seed_calibrator(b, X, y)
            self.anchors[b].fit(X, y)
            anchor_preds = self.anchors[b].predict_batch(X)
            resid_target = pd.Series(
                y.to_numpy(dtype=np.float64) - anchor_preds, index=X.index, dtype=float
            )
            self.residuals[b].fit(X, resid_target)
            importances[b] = self.residuals[b].feature_importances_
            logger.info("Successfully trained PIT Stage 1-2 models for %s", b.value)
        return importances

    def _unavailable_result(
        self, benchmark_id: BenchmarkId, as_of: datetime.datetime
    ) -> PredictionResult:
        """Build explicit zero-filled UNAVAILABLE PredictionResult when market data is missing."""
        msg = f"Market observation unavailable for {benchmark_id.value} as of {as_of.isoformat()}."
        return PredictionResult(
            benchmark_id=benchmark_id,
            as_of=as_of,
            predicted_fixing=0.0,
            anchor_rate=0.0,
            ml_spread_adjustment=0.0,
            vwap_observed=None,
            vwap_weight=0.0,
            cumulative_volume=0.0,
            expected_daily_volume=round(float(self.bayesian_filters[benchmark_id].expected_daily_vol), 0),
            ci_80_lower=0.0,
            ci_80_upper=0.0,
            ci_90_lower=0.0,
            ci_90_upper=0.0,
            ci_99_lower=0.0,
            ci_99_upper=0.0,
            uncertainty_std=0.0,
            data_status=DataStatus.UNAVAILABLE,
            data_source=DataSourceType.DAO_DATABASE,
            warnings=[msg],
            model_version=self.model_versions[benchmark_id],
            microstructure_notes={"status": DataStatus.UNAVAILABLE.value},
        )

    def _compute_stage1_stage2(
        self, benchmark_id: BenchmarkId, obs: MarketObservation
    ) -> Tuple[float, Dict[str, Any], float, Optional[Dict[float, float]]]:
        """Evaluate Stage 1 anchor, Stage 2 residual, and optional quantile predictions."""
        anchor_rate, anchor_meta = self.anchors[benchmark_id].calculate_anchor(obs)
        obs_df = pd.DataFrame([_obs_to_feature_dict(obs)])
        if self.anchors[benchmark_id].mode != "fixed_prior" and self.anchors[benchmark_id]._is_fitted:
            anchor_rate = float(self.anchors[benchmark_id].predict_batch(obs_df)[0])
        res_model = self.residuals[benchmark_id]
        ml_residual = res_model.predict_observation(obs)
        quantiles: Optional[Dict[float, float]] = None
        if res_model._is_fitted and res_model.model_family == "lgbm_quantile":
            q_preds = res_model.predict_quantiles(obs_df)
            quantiles = {q: float(anchor_rate + arr[0]) for q, arr in q_preds.items()}
        return float(anchor_rate), anchor_meta, float(ml_residual), quantiles

    def predict(
        self,
        benchmark_id: BenchmarkId,
        as_of: datetime.datetime,
        observation: Optional[MarketObservation] = None,
        trades: Optional[List[TradePrint]] = None,
        intraday_fx_update_bps: float = 0.0,
    ) -> PredictionResult:
        """Generate real-time fixing prediction for a single benchmark."""
        obs = observation if observation is not None else self.dao.get_market_observation(benchmark_id, as_of)
        if obs is None:
            return self._unavailable_result(benchmark_id, as_of)

        anchor_rate, anchor_meta, ml_residual, quantiles = self._compute_stage1_stage2(benchmark_id, obs)
        trade_list = (
            trades
            if trades is not None
            else self.dao.get_intraday_trades(
                benchmark_id=benchmark_id,
                trade_date=as_of.date(),
                up_to_time=as_of.time(),
            )
        )
        rv20 = float(obs.realized_vol_20d)
        local_scale = (
            max(rv20, 1e-4)
            if (np.isfinite(rv20) and rv20 > 0.0)
            else self.bayesian_filters[benchmark_id].base_uncertainty
        )
        result = self.bayesian_filters[benchmark_id].update_forecast(
            as_of=as_of,
            prior_rate=obs.prior_fixing,
            anchor_rate=anchor_rate,
            ml_residual=ml_residual,
            trades=trade_list,
            intraday_fx_update_bps=intraday_fx_update_bps,
            calibrator=self.calibrators[benchmark_id],
            local_scale=local_scale,
            is_turn=bool(obs.is_month_end or obs.is_quarter_end),
            quantiles=quantiles,
            data_status=DataStatus.VALID,
            data_source=DataSourceType.DAO_DATABASE,
            warnings=[],
            model_version=self.model_versions[benchmark_id],
        )
        result.microstructure_notes.update(anchor_meta)
        return result

    def predict_all(
        self,
        as_of: Optional[datetime.datetime] = None,
    ) -> Dict[BenchmarkId, PredictionResult]:
        """Generate forecasts for all APAC benchmarks simultaneously."""
        now = as_of or datetime.datetime.now()
        return {b: self.predict(b, now) for b in BenchmarkId}

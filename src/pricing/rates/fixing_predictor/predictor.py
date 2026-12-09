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
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from src.core.config import PROJECT_ROOT
from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.rates.fixing_predictor.dao import (
    _UNPATCHED_GET_MARKET_OBS,
    UnifiedFixingDAO,
)
from src.pricing.rates.fixing_predictor.features import build_pit_feature_matrix
from src.pricing.rates.fixing_predictor.intraday import fetch_live_intraday_delta
from src.pricing.rates.fixing_predictor.stage1_anchor import EconometricAnchorModel
from src.pricing.rates.fixing_predictor.stage2_residual import (
    MicrostructureResidualPredictor,
    _obs_to_feature_dict,
)
from src.pricing.rates.fixing_predictor.stage3_bayesian import (
    AdaptiveConformalCalibrator,
    BayesianIntradayFilter,
    compute_har_rv_scale,
)
from src.pricing.rates.fixing_predictor.types import (
    BenchmarkId,
    DataSourceType,
    IntradayUpdateResult,
    MarketObservation,
    PredictionResult,
    TradePrint,
)

logger = logging.getLogger(__name__)

DEFAULT_PARAMS_PATH: Path = PROJECT_ROOT / "config" / "fixing_predictor_params.json"
_UNFITTED_WARNING = "Model unfitted; using calibrated heuristic prior"


def _map_data_source(raw_source: Any) -> DataSourceType:
    """Map DataResult.source string cleanly into DataSourceType enum."""
    if isinstance(raw_source, DataSourceType):
        return raw_source
    if raw_source:
        try:
            return DataSourceType(str(raw_source))
        except ValueError:
            pass
    return DataSourceType.DAO_DATABASE


def _is_get_obs_overridden(dao: Any) -> bool:
    """Detect subclass override or monkeypatch on ``dao.get_market_observation``."""
    if getattr(dao, "__dict__", {}).get("get_market_observation") is not None:
        return True
    return getattr(type(dao), "get_market_observation", None) is not _UNPATCHED_GET_MARKET_OBS


def _safe_row_opt_float(row: Any, col: str) -> Optional[float]:
    """Return finite float from PIT Series or Mapping ``col``, or None if absent/non-finite."""
    if isinstance(row, pd.Series):
        if col not in row.index:
            return None
        val = row[col]
    elif isinstance(row, Mapping):
        if col not in row:
            return None
        val = row[col]
    else:
        return None
    if val is None or pd.isna(val):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _safe_row_float(row: Any, col: str, default: float) -> float:
    """Return finite float from PIT Series or Mapping ``col``, falling back to ``default``."""
    val = _safe_row_opt_float(row, col)
    return default if val is None else val


def _prepare_masked_pit_frame(
    panel: pd.DataFrame, target_ts: pd.Timestamp
) -> Tuple[pd.DataFrame, int]:
    """Normalize panel up to ``target_ts``, mask target fixing to NaN, and count prior fixings."""
    out = panel.copy()
    idx = pd.to_datetime(out.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    out.index = idx.normalize()
    out.index.name = panel.index.name or "date"
    out = out.sort_index()
    out = out.loc[~out.index.duplicated(keep="last")]
    out = out.loc[out.index <= target_ts]
    if "fixing" not in out.columns:
        return out, 0
    hist_fix = pd.to_numeric(out.loc[out.index < target_ts, "fixing"], errors="coerce")
    n_hist_finite = int(np.isfinite(hist_fix.to_numpy(dtype=np.float64)).sum())
    if target_ts not in out.index:
        out = out.reindex(out.index.append(pd.DatetimeIndex([target_ts]))).sort_index()
    out.loc[target_ts, "fixing"] = np.nan
    return out, n_hist_finite


def _obs_from_pit_row(
    benchmark_id: BenchmarkId, as_of: datetime.datetime, row: pd.Series
) -> MarketObservation:
    """Construct MarketObservation from a PIT row for unfitted heuristic fallback."""
    prior_fix = float(row["prior_fixing"])
    default_tenor = 30 if benchmark_id == BenchmarkId.HIBOR_1M else 1
    return MarketObservation(
        benchmark_id=benchmark_id,
        timestamp=as_of,
        policy_rate=_safe_row_float(row, "policy_rate_pit", prior_fix),
        us_sofr=_safe_row_float(row, "us_sofr_pit", prior_fix),
        prior_fixing=prior_fix,
        spot_fx=_safe_row_float(row, "spot_fx_pit", 0.0),
        forward_points=_safe_row_float(row, "fwd_points_pit", 0.0),
        forward_tenor_days=default_tenor,
        delta_forward_points_intraday=_safe_row_float(row, "delta_fwd_points", 0.0),
        liquidity_metric=_safe_row_float(row, "liquidity_metric_pit", 0.0),
        day_of_week=as_of.date().weekday(),
        is_month_end=bool(_safe_row_float(row, "is_month_end_bday", 0.0) > 0.5),
        is_quarter_end=bool(_safe_row_float(row, "is_quarter_end_bday", 0.0) > 0.5),
        days_to_month_end=int(round(_safe_row_float(row, "bdays_to_month_end", 0.0))),
        realized_vol_5d=_safe_row_float(row, "realized_vol_5d", 0.05),
        realized_vol_20d=_safe_row_float(row, "realized_vol_20d", 0.05),
        net_liquidity_drain=_safe_row_float(row, "net_liquidity_drain_pit", 0.0),
        mas_bill_issuance_pressure=_safe_row_float(row, "mas_bill_issuance_pressure_pit", 0.0),
        reserve_maintenance_cycle_day=int(round(_safe_row_float(row, "reserve_maintenance_cycle_day", 5.0))),
    )


def _anchor_meta_from_pit_row(
    anchor: EconometricAnchorModel, row: pd.Series, anchor_rate: float
) -> Dict[str, Any]:
    """Build Stage 1 attribution metadata dictionary directly from a PIT row."""
    c = anchor._coefficients
    prior_fix = float(row["prior_fixing"])
    pol = _safe_row_float(row, "policy_rate_pit", prior_fix)
    sofr = _safe_row_float(row, "us_sofr_pit", prior_fix)
    cip = _safe_row_float(row, "cip_implied_pit", sofr)
    spot = _safe_row_opt_float(row, "spot_fx_pit")
    corridor = "INSIDE_CORRIDOR"
    if anchor.benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
        if spot is None:
            corridor = "UNKNOWN"
        elif spot <= 7.7505:
            corridor = "STRONG_SIDE_CU_PRESSURE"
        elif spot >= 7.8495:
            corridor = "WEAK_SIDE_CU_PRESSURE"
    return {
        "cip_implied_rate": round(cip, 4),
        "policy_contribution": round(c["alpha_policy"] * pol, 4),
        "sofr_contribution": round(c["beta_sofr"] * sofr, 4),
        "prior_contribution": round(c["gamma_prior"] * prior_fix, 4),
        "cip_contribution": round(c["delta_cip"] * cip, 4),
        "raw_anchor": round(float(anchor_rate), 4),
        "corridor_status": corridor,
        "prior_fixing": prior_fix,
    }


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
        lead_lag_screen: bool = False,
    ) -> None:
        self.dao = dao or UnifiedFixingDAO()
        self.lead_lag_screen = bool(lead_lag_screen)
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
        raw_mp = params.get("model_params", {})
        model_params = dict(raw_mp) if isinstance(raw_mp, dict) else {}
        model_params.setdefault("lead_lag_screen", bool(params.get("lead_lag_screen", self.lead_lag_screen)))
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
        res_tmp.lead_lag_screen = self.residuals[b].lead_lag_screen
        res_tmp.lead_lag_fdr_alpha = self.residuals[b].lead_lag_fdr_alpha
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
        for i in range(len(X_tail)):
            row = X_tail.iloc[i]
            is_turn = bool(row.get("is_month_end_bday", 0.0) > 0.5 or row.get("is_quarter_end_bday", 0.0) > 0.5)
            scale = self._resolve_local_scale(b, row)
            q_row = {q: float(anc_oos[i] + arr[i]) for q, arr in q_oos.items()} if q_oos else None
            self.calibrators[b].update(
                actual=float(y_tail[i]),
                point_pred=float(oos_preds[i]),
                local_scale=scale,
                is_turn=is_turn,
                quantiles=q_row,
            )

    def _fit_benchmark_on_pit(self, b: BenchmarkId, X: pd.DataFrame, y: pd.Series) -> None:
        """Seed causal ACI calibrator and fit Stage 1-2 models strictly on finite PIT rows."""
        mask = y.notna() & np.isfinite(y.to_numpy(dtype=np.float64))
        X_f, y_f = X.loc[mask], y.loc[mask]
        self._seed_calibrator(b, X_f, y_f)
        self.anchors[b].fit(X_f, y_f)
        anchor_preds = self.anchors[b].predict_batch(X_f)
        resid_target = pd.Series(
            y_f.to_numpy(dtype=np.float64) - anchor_preds, index=X_f.index, dtype=float
        )
        self.residuals[b].fit(X_f, resid_target)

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
            finite_n = int((y.notna() & np.isfinite(y.to_numpy(dtype=np.float64))).sum())
            if finite_n < 30:
                logger.warning("Insufficient PIT rows (%d) to train %s, skipping.", finite_n, b.value)
                continue
            self._fit_benchmark_on_pit(b, X, y)
            importances[b] = self.residuals[b].feature_importances_
            logger.info("Successfully trained PIT Stage 1-2 models for %s", b.value)
        return importances

    def _resolve_version_and_warnings(
        self, benchmark_id: BenchmarkId, base_warnings: List[str]
    ) -> Tuple[str, List[str]]:
        """Return honest model_version and warnings (never mask unfitted heuristic as promoted)."""
        warns = list(base_warnings)
        base_ver = self.model_versions[benchmark_id]
        if self.residuals[benchmark_id]._is_fitted:
            return base_ver, warns
        tag = f"{base_ver}-unfitted-heuristic" if (base_ver and base_ver != "uncalibrated") else "unfitted-heuristic"
        warns.append(_UNFITTED_WARNING)
        return tag, warns

    def _unavailable_result(
        self,
        benchmark_id: BenchmarkId,
        as_of: datetime.datetime,
        *,
        data_source: DataSourceType = DataSourceType.DAO_DATABASE,
        warnings: Optional[List[str]] = None,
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
            data_source=data_source,
            warnings=list(warnings) if warnings else [msg],
            model_version=self.model_versions[benchmark_id],
            microstructure_notes={"status": DataStatus.UNAVAILABLE.value},
        )

    def _compute_stage1_stage2(
        self, benchmark_id: BenchmarkId, obs: MarketObservation
    ) -> Tuple[float, Dict[str, Any], float, Optional[Dict[float, float]]]:
        """Evaluate Stage 1 anchor, Stage 2 residual, and optional quantiles from an observation."""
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
        anchor_meta["prior_fixing"] = float(obs.prior_fixing)
        return float(anchor_rate), anchor_meta, float(ml_residual), quantiles

    def _compute_stage1_stage2_pit(
        self, benchmark_id: BenchmarkId, as_of: datetime.datetime, x_row: pd.DataFrame
    ) -> Tuple[float, Dict[str, Any], float, Optional[Dict[float, float]]]:
        """Evaluate Stage 1-2 directly on the exact PIT feature row (zero skew)."""
        anchor = self.anchors[benchmark_id]
        res_model = self.residuals[benchmark_id]
        anchor_rate = float(anchor.predict_batch(x_row)[0])
        row = x_row.iloc[0]
        anchor_meta = _anchor_meta_from_pit_row(anchor, row, anchor_rate)
        quantiles: Optional[Dict[float, float]] = None
        if res_model._is_fitted:
            ml_residual = float(res_model.predict_batch(x_row)[0])
            if res_model.model_family == "lgbm_quantile":
                q_preds = res_model.predict_quantiles(x_row)
                quantiles = {q: float(anchor_rate + arr[0]) for q, arr in q_preds.items()}
        else:
            ml_residual = float(res_model._heuristic_residual(_obs_from_pit_row(benchmark_id, as_of, row)))
        return anchor_rate, anchor_meta, ml_residual, quantiles

    def _resolve_local_scale(self, benchmark_id: BenchmarkId, row: pd.Series) -> float:
        """Resolve strictly positive causal HAR-RV (with RV fallback) scale from a PIT row."""
        fallback = self.bayesian_filters[benchmark_id].base_uncertainty
        for col in ("realized_vol_20d", "realized_vol_5d"):
            val = _safe_row_opt_float(row, col)
            if val is not None and val > 0.0:
                fallback = max(val, 1e-4)
                break
        return compute_har_rv_scale(row, fallback_scale=fallback)

    def _resolve_intraday_live(
        self,
        benchmark_id: BenchmarkId,
        as_of: datetime.datetime,
        prior_row: Dict[str, Any],
        include_intraday_live: bool,
    ) -> Optional[IntradayUpdateResult]:
        """Optionally fetch live Bloomberg CIP/OIS delta using Stage 1 sensitivities."""
        if not include_intraday_live:
            return None
        sensitivities = self.anchors[benchmark_id].get_live_sensitivities()
        return fetch_live_intraday_delta(
            benchmark_id, prior_row=prior_row, sensitivities=sensitivities, as_of=as_of
        )

    @staticmethod
    def _build_v2_notes(
        feature_map: Any, live_res: Optional[IntradayUpdateResult]
    ) -> Dict[str, Any]:
        """Build intraday pass-through and forward 30-day calendar window notes."""
        return {
            "intraday_live": bool(live_res.intraday_live) if live_res is not None else False,
            "intraday_source": live_res.source if live_res is not None else "OFFLINE",
            "intraday_applied_bps": round(float(live_res.applied_update_bps), 4) if live_res is not None else 0.0,
            "intraday_cip_delta_bps": round(float(live_res.cip_delta_bps), 4) if live_res is not None else 0.0,
            "intraday_ois_delta_bps": round(float(live_res.ois_delta_bps), 4) if live_res is not None else 0.0,
            "intraday_was_capped": bool(live_res.was_capped) if live_res is not None else False,
            "fwd30_turn_count": round(_safe_row_float(feature_map, "fwd30_turn_count", 0.0), 4),
            "fwd30_turn_prior_bps_sum": round(_safe_row_float(feature_map, "fwd30_turn_prior_bps_sum", 0.0), 4),
            "fwd30_turn_roll_delta_bps": round(_safe_row_float(feature_map, "fwd30_turn_roll_delta_bps", 0.0), 4),
            "fwd30_fomc_count": round(_safe_row_float(feature_map, "fwd30_fomc_count", 0.0), 4),
        }

    def _predict_from_observation(
        self,
        benchmark_id: BenchmarkId,
        as_of: datetime.datetime,
        obs: MarketObservation,
        trades: Optional[List[TradePrint]],
        intraday_fx_update_bps: float,
        *,
        include_intraday_live: bool = False,
    ) -> PredictionResult:
        """Backward-compatible prediction path for caller-supplied MarketObservation."""
        anchor_rate, anchor_meta, ml_residual, quantiles = self._compute_stage1_stage2(benchmark_id, obs)
        obs_feats = _obs_to_feature_dict(obs)
        live_res = self._resolve_intraday_live(benchmark_id, as_of, obs_feats, include_intraday_live)
        eff_bps = float(intraday_fx_update_bps) + (live_res.applied_update_bps if (live_res and live_res.intraday_live) else 0.0)
        trade_list = (
            trades
            if trades is not None
            else self.dao.get_intraday_trades(benchmark_id=benchmark_id, trade_date=as_of.date(), up_to_time=as_of.time())
        )
        rv20 = float(obs.realized_vol_20d)
        local_scale = (
            max(rv20, 1e-4) if (np.isfinite(rv20) and rv20 > 0.0) else self.bayesian_filters[benchmark_id].base_uncertainty
        )
        model_ver, warns = self._resolve_version_and_warnings(benchmark_id, [])
        result = self.bayesian_filters[benchmark_id].update_forecast(
            as_of=as_of, prior_rate=obs.prior_fixing, anchor_rate=anchor_rate, ml_residual=ml_residual,
            trades=trade_list, intraday_fx_update_bps=eff_bps,
            calibrator=self.calibrators[benchmark_id], local_scale=local_scale,
            is_turn=bool(obs.is_month_end or obs.is_quarter_end), quantiles=quantiles,
            data_status=DataStatus.VALID, data_source=DataSourceType.DAO_DATABASE,
            warnings=warns, model_version=model_ver,
        )
        result.microstructure_notes.update(anchor_meta)
        result.microstructure_notes.update(self._build_v2_notes(obs_feats, live_res))
        return result

    @staticmethod
    def _build_prior_row_for_live(
        row: pd.Series, panel_for_pit: pd.DataFrame, target_ts: pd.Timestamp
    ) -> Dict[str, Any]:
        """Build strictly lagged prior_row dict augmented with lagged OIS pillars if present."""
        prior_dict = row.to_dict()
        hist = panel_for_pit.loc[panel_for_pit.index < target_ts]
        if not hist.empty:
            for src_col, dst_col in (("ois_1m", "ois_1m_pit"), ("ois_1w", "ois_1w_pit")):
                if src_col in hist.columns:
                    ser = pd.to_numeric(hist[src_col], errors="coerce").dropna()
                    ser = ser[np.isfinite(ser.to_numpy(dtype=np.float64))]
                    if not ser.empty:
                        prior_dict[dst_col] = float(ser.iloc[-1])
        return prior_dict

    def _predict_from_panel(
        self,
        benchmark_id: BenchmarkId,
        as_of: datetime.datetime,
        trades: Optional[List[TradePrint]],
        intraday_fx_update_bps: float,
        *,
        auto_fit: bool,
        include_intraday_live: bool = False,
    ) -> PredictionResult:
        """Load historical panel, build exact PIT row, optionally auto-fit, and predict."""
        start_d = as_of.date() - datetime.timedelta(days=540 if auto_fit else 150)
        res = self.dao.load_historical_panel(benchmark_id, start_d, as_of.date(), policy=AccessPolicy.ANALYSIS)
        source, res_warns = _map_data_source(res.source), [w.message for w in res.warnings]
        if res.status == DataStatus.UNAVAILABLE or res.data is None or res.data.empty:
            return self._unavailable_result(benchmark_id, as_of, data_source=source, warnings=res_warns)
        target_ts = pd.Timestamp(as_of.date())
        panel_for_pit, n_hist_finite = _prepare_masked_pit_frame(res.data, target_ts)
        if n_hist_finite < 1:
            return self._unavailable_result(benchmark_id, as_of, data_source=source, warnings=res_warns)
        X_pit, y_pit, prior_pit = build_pit_feature_matrix(panel_for_pit, benchmark_id)
        if target_ts not in X_pit.index:
            return self._unavailable_result(benchmark_id, as_of, data_source=source, warnings=res_warns)
        if auto_fit and (not self.residuals[benchmark_id]._is_fitted) and n_hist_finite >= 40:
            hist_mask = (X_pit.index < target_ts) & y_pit.notna() & np.isfinite(y_pit.to_numpy(dtype=np.float64))
            if int(hist_mask.sum()) >= 30:
                self._fit_benchmark_on_pit(benchmark_id, X_pit.loc[hist_mask], y_pit.loc[hist_mask])
        x_row, prior_fix = X_pit.loc[[target_ts]], float(prior_pit.loc[target_ts])
        row = x_row.iloc[0]
        anchor_rate, anchor_meta, ml_residual, quantiles = self._compute_stage1_stage2_pit(benchmark_id, as_of, x_row)
        prior_live = self._build_prior_row_for_live(row, panel_for_pit, target_ts)
        live_res = self._resolve_intraday_live(benchmark_id, as_of, prior_live, include_intraday_live)
        eff_bps = float(intraday_fx_update_bps) + (live_res.applied_update_bps if (live_res and live_res.intraday_live) else 0.0)
        trade_list = (
            trades if trades is not None
            else self.dao.get_intraday_trades(benchmark_id=benchmark_id, trade_date=as_of.date(), up_to_time=as_of.time())
        )
        is_turn = bool(_safe_row_float(row, "is_month_end_bday", 0.0) > 0.5 or _safe_row_float(row, "is_quarter_end_bday", 0.0) > 0.5)
        model_ver, warns = self._resolve_version_and_warnings(benchmark_id, res_warns)
        result = self.bayesian_filters[benchmark_id].update_forecast(
            as_of=as_of, prior_rate=prior_fix, anchor_rate=anchor_rate, ml_residual=ml_residual,
            trades=trade_list, intraday_fx_update_bps=eff_bps,
            calibrator=self.calibrators[benchmark_id], local_scale=self._resolve_local_scale(benchmark_id, row),
            is_turn=is_turn, quantiles=quantiles,
            data_status=res.status, data_source=source, warnings=warns, model_version=model_ver,
        )
        result.microstructure_notes.update(anchor_meta)
        result.microstructure_notes.update(self._build_v2_notes(row, live_res))
        return result

    def predict(
        self,
        benchmark_id: BenchmarkId,
        as_of: datetime.datetime,
        observation: Optional[MarketObservation] = None,
        trades: Optional[List[TradePrint]] = None,
        intraday_fx_update_bps: float = 0.0,
        *,
        auto_fit: bool = False,
        include_intraday_live: bool = False,
    ) -> PredictionResult:
        """Generate real-time fixing prediction for a single benchmark."""
        if observation is not None:
            return self._predict_from_observation(
                benchmark_id, as_of, observation, trades, intraday_fx_update_bps,
                include_intraday_live=include_intraday_live,
            )
        if _is_get_obs_overridden(self.dao):
            obs = self.dao.get_market_observation(benchmark_id, as_of)
            if obs is None:
                return self._unavailable_result(benchmark_id, as_of)
            return self._predict_from_observation(
                benchmark_id, as_of, obs, trades, intraday_fx_update_bps,
                include_intraday_live=include_intraday_live,
            )
        return self._predict_from_panel(
            benchmark_id, as_of, trades, intraday_fx_update_bps,
            auto_fit=auto_fit, include_intraday_live=include_intraday_live,
        )

    def predict_all(
        self,
        as_of: Optional[datetime.datetime] = None,
        *,
        include_intraday_live: bool = False,
    ) -> Dict[BenchmarkId, PredictionResult]:
        """Generate forecasts for all APAC benchmarks simultaneously."""
        now = as_of or datetime.datetime.now()
        return {b: self.predict(b, now, include_intraday_live=include_intraday_live) for b in BenchmarkId}

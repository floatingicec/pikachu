"""
TDD tests for Stage 3 Residual-Volume VWAP Convergence, Adaptive Conformal Inference (ACI/CQR),
HIBOR intraday FX update, PIT RealTimeFixingPredictor training, JSON config loading, and
UNAVAILABLE governance contracts.
"""

from __future__ import annotations

import datetime
import json
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor import (
    AdaptiveConformalCalibrator,
    BayesianIntradayFilter,
    BenchmarkId,
    DataSourceType,
    PredictionResult,
    RealTimeFixingPredictor,
)
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.predictor import load_calibrated_config
from src.pricing.rates.fixing_predictor.types import MarketObservation, TradePrint


def test_aci_achieves_calibrated_coverage_on_heavy_tailed_residuals():
    rng = np.random.default_rng(42)
    shocks = rng.standard_t(df=3, size=350) * 0.03
    shocks[::21] += 0.14  # month-end upside jumps
    cal = AdaptiveConformalCalibrator(levels=(0.80, 0.90, 0.99), window=90, gamma=0.03)
    hits_90 = []
    for t, eps in enumerate(shocks):
        is_turn = (t % 21 == 0)
        bands = cal.predict_intervals(3.50, local_scale=0.03, is_turn=is_turn)
        if t >= 60:
            lo, hi = bands[0.90]
            hits_90.append(1.0 if lo <= 3.50 + eps <= hi else 0.0)
            assert bands[0.99][0] <= bands[0.90][0] <= bands[0.80][0]
            assert bands[0.80][1] <= bands[0.90][1] <= bands[0.99][1]
        cal.update(actual=3.50 + eps, point_pred=3.50, local_scale=0.03, is_turn=is_turn)
    cov = float(np.mean(hits_90))
    assert 0.84 <= cov <= 0.96, f"Expected ~0.90 coverage, got {cov:.3f}"


def test_aci_turn_scale_mult_warmup_inflation_and_clamping():
    cal = AdaptiveConformalCalibrator(levels=(0.80, 0.90, 0.99), window=120, gamma=0.02)
    assert cal.turn_scale_mult == pytest.approx(1.5)

    # Feed normal days with ~0.01 error and 4 turn days with ~0.06 error (still < 5 turn obs)
    for i in range(20):
        cal.update(actual=3.01, point_pred=3.00, local_scale=0.02, is_turn=False)
    for i in range(4):
        cal.update(actual=3.06, point_pred=3.00, local_scale=0.02, is_turn=True)
    assert cal.turn_scale_mult == pytest.approx(1.5)

    # 5th turn observation activates causal MAD ratio -> clipped in [1.0, 4.0]
    cal.update(actual=3.06, point_pred=3.00, local_scale=0.02, is_turn=True)
    assert cal.turn_scale_mult > 2.0
    assert 1.0 <= cal.turn_scale_mult <= 4.0

    # Extreme turn shock is clamped at 4.0
    for _ in range(10):
        cal.update(actual=3.50, point_pred=3.00, local_scale=0.02, is_turn=True)
    assert cal.turn_scale_mult == pytest.approx(4.0)

    # Zero / tiny scale denominator is guarded at 1e-4 without NaN/Inf
    bands = cal.predict_intervals(3.00, local_scale=0.0, is_turn=True)
    for lvl in (0.80, 0.90, 0.99):
        assert np.all(np.isfinite(bands[lvl]))
        assert bands[lvl][0] < bands[lvl][1]


def test_cqr_quantile_intervals_and_strict_nesting():
    rng = np.random.default_rng(123)
    cal = AdaptiveConformalCalibrator(
        levels=(0.80, 0.90, 0.99), window=100, gamma=0.03, min_samples=15
    )
    hits_90 = []
    for t in range(180):
        # Asymmetric positively skewed residual distribution
        eps = float(rng.exponential(scale=0.025) - 0.015)
        y = 3.20 + eps
        q_dict = {
            0.05: 3.20 - 0.012,
            0.10: 3.20 - 0.008,
            0.50: 3.20 + 0.004,
            0.90: 3.20 + 0.035,
            0.95: 3.20 + 0.055,
        }
        bands = cal.predict_intervals(3.20, local_scale=0.025, is_turn=False, quantiles=q_dict)
        assert bands[0.99][0] <= bands[0.90][0] <= bands[0.80][0]
        assert bands[0.80][1] <= bands[0.90][1] <= bands[0.99][1]
        if t >= 30:
            hits_90.append(1.0 if bands[0.90][0] <= y <= bands[0.90][1] else 0.0)
        cal.update(actual=y, point_pred=3.20, local_scale=0.025, is_turn=False, quantiles=q_dict)
    cov_90 = float(np.mean(hits_90))
    assert 0.82 <= cov_90 <= 0.98, f"Expected calibrated CQR coverage, got {cov_90:.3f}"


def test_residual_volume_vwap_monotonicity_and_empty_tape():
    sora_filter = BayesianIntradayFilter(BenchmarkId.SORA_ON)
    thor_filter = BayesianIntradayFilter(BenchmarkId.THOR_ON)

    # Empty tape -> vwap_observed=None, vwap_weight=0.0, cumulative_volume=0.0
    empty_res = sora_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 14, 0),
        prior_rate=3.40,
        anchor_rate=3.42,
        ml_residual=0.03,
        trades=[],
    )
    assert empty_res.vwap_observed is None
    assert empty_res.vwap_weight == 0.0
    assert empty_res.cumulative_volume == 0.0
    assert empty_res.ci_80_lower is not None and empty_res.ci_80_upper is not None
    assert empty_res.ci_99_lower <= empty_res.ci_90_lower <= empty_res.ci_80_lower
    assert empty_res.ci_80_upper <= empty_res.ci_90_upper <= empty_res.ci_99_upper

    # Monotonicity across elapsed intraday time (SORA 08:00 -> 18:15) for fixed partial volume
    partial_trades = [
        TradePrint(
            trade_id="T1",
            benchmark_id=BenchmarkId.SORA_ON,
            timestamp=datetime.datetime(2026, 10, 15, 8, 30),
            rate=3.60,
            volume=1_500_000_000.0,
        )
    ]
    early = sora_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 9, 0),
        prior_rate=3.40,
        anchor_rate=3.40,
        ml_residual=0.0,
        trades=partial_trades,
    )
    midday = sora_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 13, 0),
        prior_rate=3.40,
        anchor_rate=3.40,
        ml_residual=0.0,
        trades=partial_trades,
    )
    late = sora_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 18, 0),
        prior_rate=3.40,
        anchor_rate=3.40,
        ml_residual=0.0,
        trades=partial_trades,
    )
    assert 0.0 < early.vwap_weight < midday.vwap_weight < late.vwap_weight <= 0.98

    # THOR (07:00 -> 15:30) monotonicity in volume and time
    thor_small = thor_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 15, 0),
        prior_rate=2.25,
        anchor_rate=2.25,
        ml_residual=0.0,
        trades=[
            TradePrint(
                trade_id="TH1",
                benchmark_id=BenchmarkId.THOR_ON,
                timestamp=datetime.datetime(2026, 10, 15, 10, 0),
                rate=2.40,
                volume=1_000_000_000.0,
            )
        ],
    )
    thor_large = thor_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 15, 0),
        prior_rate=2.25,
        anchor_rate=2.25,
        ml_residual=0.0,
        trades=[
            TradePrint(
                trade_id="TH2",
                benchmark_id=BenchmarkId.THOR_ON,
                timestamp=datetime.datetime(2026, 10, 15, 10, 0),
                rate=2.40,
                volume=30_000_000_000.0,
            )
        ],
    )
    assert thor_small.vwap_weight < thor_large.vwap_weight

    # Boundary hours (03:25 AM pre-open and 18:10 SGT near close): 10M < 0.15 and 4.5B > 0.80
    for hour, minute in ((3, 25), (18, 10)):
        ts = datetime.datetime(2026, 10, 15, hour, minute)
        low_res = sora_filter.update_forecast(
            as_of=ts,
            prior_rate=3.50,
            anchor_rate=3.50,
            ml_residual=0.0,
            trades=[TradePrint(trade_id="L", benchmark_id=BenchmarkId.SORA_ON, timestamp=ts, rate=4.0, volume=10_000_000.0)],
        )
        high_res = sora_filter.update_forecast(
            as_of=ts,
            prior_rate=3.50,
            anchor_rate=3.50,
            ml_residual=0.0,
            trades=[TradePrint(trade_id="H", benchmark_id=BenchmarkId.SORA_ON, timestamp=ts, rate=4.0, volume=4_500_000_000.0)],
        )
        assert low_res.vwap_weight < 0.15
        assert high_res.vwap_weight > 0.80


def test_hibor_intraday_fx_update_bps_without_fake_tape():
    hibor_filter = BayesianIntradayFilter(BenchmarkId.HIBOR_ON)
    base_res = hibor_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 10, 15),
        prior_rate=4.50,
        anchor_rate=4.50,
        ml_residual=0.02,
        intraday_fx_update_bps=0.0,
    )
    fx_res = hibor_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 10, 15),
        prior_rate=4.50,
        anchor_rate=4.50,
        ml_residual=0.02,
        intraday_fx_update_bps=6.0,
    )
    assert fx_res.vwap_observed is None
    assert fx_res.vwap_weight == 0.0
    assert fx_res.cumulative_volume == 0.0
    assert fx_res.predicted_fixing == pytest.approx(base_res.predicted_fixing + 0.06, abs=1e-4)


def test_predictor_returns_unavailable_when_dao_observation_is_none(tmp_path):
    dao = UnifiedFixingDAO(cache_dir=tmp_path)
    predictor = RealTimeFixingPredictor(dao=dao, config_path=tmp_path / "missing_params.json")
    as_of = datetime.datetime(2026, 10, 15, 10, 0)
    with patch.object(dao, "_read_canonical_sql", return_value=None), patch.object(
        dao, "get_market_observation", return_value=None
    ):
        res = predictor.predict(BenchmarkId.HIBOR_ON, as_of)

    assert isinstance(res, PredictionResult)
    assert res.data_status == DataStatus.UNAVAILABLE
    assert res.predicted_fixing == 0.0
    assert res.anchor_rate == 0.0
    assert res.ml_spread_adjustment == 0.0
    assert res.ci_80_lower == 0.0 and res.ci_80_upper == 0.0
    assert res.ci_90_lower == 0.0 and res.ci_90_upper == 0.0
    assert res.ci_99_lower == 0.0 and res.ci_99_upper == 0.0
    assert res.uncertainty_std == 0.0
    assert len(res.warnings) >= 1


def test_predictor_train_models_uses_pit_features_and_seeds_calibrator(tmp_path, rates_panel_factory):
    dao = UnifiedFixingDAO(cache_dir=tmp_path)
    end_d = datetime.date(2026, 10, 15)
    for bm in BenchmarkId:
        panel = rates_panel_factory(bm, n_days=120, seed=19)
        panel.index = pd.bdate_range(end=end_d, periods=len(panel), name="date")
        dao._write_parquet_cache(bm, panel)

    predictor = RealTimeFixingPredictor(dao=dao, config_path=tmp_path / "missing_params.json")
    start_d = end_d - datetime.timedelta(days=200)
    with patch.object(dao, "_read_canonical_sql", return_value=None):
        imps = predictor.train_models(start_d, end_d)

    assert set(imps.keys()) == set(BenchmarkId)
    for bm in BenchmarkId:
        assert predictor.residuals[bm]._is_fitted
        assert "delta_fwd_points" in predictor.residuals[bm].active_features_
        assert len(predictor.calibrators[bm]._scores) >= 15

    # Verify predict emits ci_80 bounds and valid governance fields
    with patch.object(dao, "_read_canonical_sql", return_value=None):
        pred = predictor.predict(BenchmarkId.SORA_ON, datetime.datetime(2026, 10, 15, 14, 0))
    assert pred.data_status == DataStatus.VALID
    assert pred.ci_80_lower is not None and pred.ci_80_upper is not None
    assert pred.ci_99_lower <= pred.ci_90_lower <= pred.ci_80_lower <= pred.ci_80_upper <= pred.ci_90_upper <= pred.ci_99_upper

    # Repeated train_models() calls must reset calibrator cleanly (idempotent)
    score_len_1 = len(predictor.calibrators[BenchmarkId.SORA_ON]._scores)
    with patch.object(dao, "_read_canonical_sql", return_value=None):
        predictor.train_models(start_d, end_d)
    assert len(predictor.calibrators[BenchmarkId.SORA_ON]._scores) == score_len_1


def test_cqr_quantiles_recenter_and_shrink_with_vwap_and_fx_update():
    cal = AdaptiveConformalCalibrator(levels=(0.80, 0.90, 0.99), window=100, gamma=0.02, min_samples=15)
    for i in range(25):
        q_seed = {0.05: 3.35, 0.10: 3.37, 0.50: 3.42, 0.90: 3.47, 0.95: 3.50}
        cal.update(actual=3.42 + (0.02 if i % 2 == 0 else -0.02), point_pred=3.42, local_scale=0.03, quantiles=q_seed)

    q_live = {0.05: 3.35, 0.10: 3.37, 0.50: 3.42, 0.90: 3.47, 0.95: 3.50}
    ts = datetime.datetime(2026, 10, 15, 16, 0)

    # SORA: strong VWAP shift (+48 bps above prior) with increasing volume narrows CIs while bracketing final_pred
    sora_filter = BayesianIntradayFilter(BenchmarkId.SORA_ON)
    low_vol_res = sora_filter.update_forecast(
        as_of=ts, prior_rate=3.42, anchor_rate=3.40, ml_residual=0.02,
        trades=[TradePrint(trade_id="V1", benchmark_id=BenchmarkId.SORA_ON, timestamp=ts, rate=3.90, volume=500_000_000.0)],
        calibrator=cal, local_scale=0.03, quantiles=q_live,
    )
    high_vol_res = sora_filter.update_forecast(
        as_of=ts, prior_rate=3.42, anchor_rate=3.40, ml_residual=0.02,
        trades=[TradePrint(trade_id="V2", benchmark_id=BenchmarkId.SORA_ON, timestamp=ts, rate=3.90, volume=4_000_000_000.0)],
        calibrator=cal, local_scale=0.03, quantiles=q_live,
    )
    for res in (low_vol_res, high_vol_res):
        assert res.ci_99_lower <= res.ci_90_lower <= res.ci_80_lower <= res.predicted_fixing
        assert res.predicted_fixing <= res.ci_80_upper <= res.ci_90_upper <= res.ci_99_upper
    assert high_vol_res.vwap_weight > low_vol_res.vwap_weight
    assert (high_vol_res.ci_90_upper - high_vol_res.ci_90_lower) < (low_vol_res.ci_90_upper - low_vol_res.ci_90_lower)
    assert (high_vol_res.ci_80_upper - high_vol_res.ci_80_lower) < (low_vol_res.ci_80_upper - low_vol_res.ci_80_lower)

    # HIBOR: intraday FX update (+35 bps) shifts and brackets predicted_fixing cleanly
    hibor_filter = BayesianIntradayFilter(BenchmarkId.HIBOR_ON)
    hibor_res = hibor_filter.update_forecast(
        as_of=datetime.datetime(2026, 10, 15, 10, 45),
        prior_rate=3.42, anchor_rate=3.40, ml_residual=0.02,
        intraday_fx_update_bps=35.0,
        calibrator=cal, local_scale=0.03, quantiles=q_live,
    )
    assert hibor_res.predicted_fixing == pytest.approx(3.77, abs=1e-4)
    assert hibor_res.ci_99_lower <= hibor_res.ci_90_lower <= hibor_res.ci_80_lower <= hibor_res.predicted_fixing
    assert hibor_res.predicted_fixing <= hibor_res.ci_80_upper <= hibor_res.ci_90_upper <= hibor_res.ci_99_upper


def test_load_calibrated_config_json_and_missing_noop(tmp_path):
    missing_path = tmp_path / "does_not_exist.json"
    assert load_calibrated_config(missing_path) == {}

    cfg_path = tmp_path / "fixing_predictor_params.json"
    payload = {
        "schema_version": "1.0",
        "benchmarks": {
            "HIBOR_ON": {
                "promoted": True,
                "model_version": "opt-2026-12-07",
                "config": {
                    "anchor_mode": "ewls_ecm",
                    "anchor_halflife": 90.0,
                    "anchor_alpha": 15.0,
                    "model_family": "ridge_ecm",
                    "model_params": {"alpha": 2.5},
                    "volume_elasticity": 0.75,
                    "base_uncertainty_bps": 6.5,
                    "aci_window": 90,
                    "aci_gamma": 0.03,
                },
            },
            "SORA_ON": {
                "promoted": False,
                "model_version": "rejected-candidate",
                "config": {
                    "anchor_mode": "rls_tvp",
                    "model_family": "huber",
                },
            },
        },
    }
    cfg_path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = load_calibrated_config(cfg_path)
    assert loaded["schema_version"] == "1.0"

    dao = UnifiedFixingDAO(cache_dir=tmp_path)
    predictor = RealTimeFixingPredictor(dao=dao, config_path=cfg_path)
    assert predictor.anchors[BenchmarkId.HIBOR_ON].mode == "ewls_ecm"
    assert predictor.anchors[BenchmarkId.HIBOR_ON].halflife_days == pytest.approx(90.0)
    assert predictor.residuals[BenchmarkId.HIBOR_ON].model_family == "ridge_ecm"
    assert predictor.calibrators[BenchmarkId.HIBOR_ON].gamma == pytest.approx(0.03)
    assert predictor.calibrators[BenchmarkId.HIBOR_ON].window == 90
    assert predictor.model_versions[BenchmarkId.HIBOR_ON] == "opt-2026-12-07"

    # Unpromoted SORA_ON entry must NOT override safe defaults
    assert predictor.anchors[BenchmarkId.SORA_ON].mode == "fixed_prior"
    assert predictor.model_versions[BenchmarkId.SORA_ON] == "uncalibrated"


def test_predictor_pit_row_autofit_degraded_propagation_and_unfitted_label(tmp_path, rates_panel_factory):
    from src.data.access.types import DataResult, DataWarning
    from src.pricing.rates.fixing_predictor.features import PIT_FEATURE_COLUMNS, build_pit_feature_matrix

    cfg_path = tmp_path / "params.json"
    cfg_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "benchmarks": {
                    "HIBOR_ON": {
                        "promoted": True,
                        "model_version": "v1-deadbee",
                        "config": {
                            "anchor_mode": "ewls_ecm",
                            "anchor_halflife": 90.0,
                            "anchor_alpha": 10.0,
                            "model_family": "ridge_ecm",
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    end_d = datetime.date(2026, 10, 15)
    panel = rates_panel_factory(BenchmarkId.HIBOR_ON, n_days=120, seed=31)
    panel.index = pd.bdate_range(end=end_d, periods=len(panel), name="date")
    panel["fwd_points"] = np.nan
    warn = DataWarning(code="PARTIAL_FEATURES", message="Missing columns: fwd_points", severity="warning")
    deg_res = DataResult(data=panel, status=DataStatus.DEGRADED, source="PARQUET_CACHE", warnings=(warn,))

    dao = UnifiedFixingDAO(cache_dir=tmp_path)
    as_of = datetime.datetime(2026, 10, 15, 10, 0)

    # Unfitted auto_fit=False: propagates DEGRADED + source + warnings + honest heuristic tag
    pred_unfit = RealTimeFixingPredictor(dao=dao, config_path=cfg_path)
    with patch.object(dao, "load_historical_panel", return_value=deg_res):
        r_unfit = pred_unfit.predict(BenchmarkId.HIBOR_ON, as_of, auto_fit=False)
    assert r_unfit.data_status == DataStatus.DEGRADED
    assert r_unfit.data_source == DataSourceType.PARQUET_CACHE
    assert r_unfit.model_version == "v1-deadbee-unfitted-heuristic"
    assert "Missing columns: fwd_points" in r_unfit.warnings
    assert "Model unfitted; using calibrated heuristic prior" in r_unfit.warnings
    assert r_unfit.microstructure_notes["prior_fixing"] == pytest.approx(float(panel["fixing"].iloc[-2]))

    # Fitted auto_fit=True: uses exact PIT row, masks same-day fixing, restores promoted version
    shocked = panel.copy()
    shocked.iloc[-1, shocked.columns.get_loc("fixing")] += 25.0
    deg_shock = DataResult(data=shocked, status=DataStatus.DEGRADED, source="PARQUET_CACHE", warnings=(warn,))

    pred_fit = RealTimeFixingPredictor(dao=dao, config_path=cfg_path)
    with patch.object(dao, "load_historical_panel", return_value=deg_res):
        r_fit = pred_fit.predict(BenchmarkId.HIBOR_ON, as_of, auto_fit=True)
    pred_shock = RealTimeFixingPredictor(dao=dao, config_path=cfg_path)
    with patch.object(dao, "load_historical_panel", return_value=deg_shock):
        r_shock = pred_shock.predict(BenchmarkId.HIBOR_ON, as_of, auto_fit=True)

    assert pred_fit.residuals[BenchmarkId.HIBOR_ON]._is_fitted
    assert r_fit.data_status == DataStatus.DEGRADED
    assert r_fit.model_version == "v1-deadbee"
    assert "Missing columns: fwd_points" in r_fit.warnings
    assert "Model unfitted; using calibrated heuristic prior" not in r_fit.warnings
    assert r_fit.predicted_fixing == pytest.approx(r_shock.predicted_fixing, abs=1e-12)

    masked = panel.copy()
    masked.loc[pd.Timestamp(end_d), "fixing"] = np.nan
    X_pit, _, _ = build_pit_feature_matrix(masked, BenchmarkId.HIBOR_ON)
    assert list(X_pit.columns) == PIT_FEATURE_COLUMNS
    x_row = X_pit.loc[[pd.Timestamp(end_d)]]
    exp_anc = float(pred_fit.anchors[BenchmarkId.HIBOR_ON].predict_batch(x_row)[0])
    exp_res = float(pred_fit.residuals[BenchmarkId.HIBOR_ON].predict_batch(x_row)[0])
    assert r_fit.anchor_rate == pytest.approx(exp_anc, abs=1e-4)
    assert r_fit.ml_spread_adjustment == pytest.approx(exp_res, abs=1e-4)

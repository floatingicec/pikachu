"""Unit tests for Dual-Track NFP Nowcasting Engines (Bottom-Up Sectoral + Top-Down Ensemble).

Tests cover:
- NFPPredictionOutput dataclass contract
- ElasticNet regularized linear bridge and prediction interval calibration
- Bottom-up 3-sector decomposition (Goods, Services, Government) reconciliation
- Dynamic Factor Model (DFM) regression and projected feature attributions
- Ensemble model blending top-down and bottom-up sectoral forecasts
- Conformal prediction intervals, defensive guards on empty/NaN residuals
- Direct ingestion of NFPParsedFeatures container
- News revisions timeline (Claims -> ISM -> ADP -> NFP)
- Sell-side consensus inverse-variance blending (both unblended spread and active blending)
"""

import pytest
import pandas as pd
import numpy as np
from datetime import date

from src.analytics.engines.nfp_predictor_engine import (
    NFPPredictionOutput,
    NFPPredictorModel,
)
from src.analytics.engines.nfp_feature_engine import NFPParsedFeatures


def test_elasticnet_nfp_prediction_bounds():
    """Verify ElasticNet model prediction bounds and feature attribution."""
    dates = pd.date_range("2015-01-01", periods=60, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 60 * 4).reshape(60, 4),
        index=dates,
        columns=["f1", "f2", "f3", "f4"],
    )
    y = pd.Series(180.0 + 30.0 * X["f1"] - 20.0 * X["f2"], index=dates)

    model = NFPPredictorModel(model_type="elastic_net")
    model.fit(X.iloc[:48], y.iloc[:48])
    pred = model.predict(X.iloc[48:49])

    assert isinstance(pred, NFPPredictionOutput)
    assert isinstance(pred.point_forecast, float)
    assert pred.ci_80_lower < pred.point_forecast < pred.ci_80_upper
    assert "f1" in pred.feature_attributions
    assert pred.target_date == X.index[48].date()


def test_sectoral_bottom_up_reconciliation():
    """Verify bottom-up sectoral forecasts reconcile with aggregate forecast."""
    dates = pd.date_range("2018-01-01", periods=48, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 48 * 3).reshape(48, 3),
        index=dates,
        columns=["claims", "adp", "ism"],
    )
    y_goods = pd.Series(30.0 + 10.0 * X["ism"], index=dates)
    y_srv = pd.Series(140.0 + 20.0 * X["adp"] - 15.0 * X["claims"], index=dates)
    y_gov = pd.Series(20.0 + 2.0 * X["adp"], index=dates)
    y_tot = y_goods + y_srv + y_gov

    sector_targets = {
        "goods": y_goods,
        "services": y_srv,
        "gov": y_gov,
    }

    model = NFPPredictorModel(model_type="sectoral_bottom_up")
    model.fit(X.iloc[:40], y_tot.iloc[:40], sector_targets=sector_targets)
    pred = model.predict(X.iloc[40:41])

    assert isinstance(pred, NFPPredictionOutput)
    assert pred.point_forecast == pytest.approx(
        pred.forecast_goods + pred.forecast_services + pred.forecast_gov, abs=1e-4
    )


def test_conformal_interval_calibration():
    """Verify calibrate_intervals produces calibrated confidence bounds."""
    model = NFPPredictorModel()
    residuals = np.array([-30.0, -20.0, -10.0, 0.0, 10.0, 20.0, 30.0])
    lower_delta, upper_delta = model.calibrate_intervals(residuals, confidence=0.80)

    assert lower_delta < 0.0
    assert upper_delta > 0.0
    assert lower_delta < upper_delta

    # Test zero variance residuals guard
    zero_res = np.zeros(10)
    l_zero, u_zero = model.calibrate_intervals(zero_res, confidence=0.80)
    assert l_zero < u_zero  # Uses defensive standard error floor


def test_calibrate_intervals_empty_and_nan():
    """Verify calibrate_intervals handles empty arrays and NaN without returning NaN."""
    model = NFPPredictorModel()
    l_empty, u_empty = model.calibrate_intervals(np.array([]))
    assert not np.isnan(l_empty)
    assert not np.isnan(u_empty)
    assert l_empty < u_empty

    l_nan, u_nan = model.calibrate_intervals(np.array([np.nan, np.nan]))
    assert not np.isnan(l_nan)
    assert not np.isnan(u_nan)
    assert l_nan < u_nan


def test_dfm_factor_model_prediction():
    """Verify Dynamic Factor Model (DFM) fits PCA factors and projects feature attributions."""
    dates = pd.date_range("2016-01-01", periods=48, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 48 * 4).reshape(48, 4),
        index=dates,
        columns=["f1", "f2", "f3", "f4"],
    )
    y = pd.Series(170.0 + 20.0 * X["f1"] + 15.0 * X["f3"], index=dates)

    model = NFPPredictorModel(model_type="dfm", n_factors=2)
    model.fit(X.iloc[:36], y.iloc[:36])
    pred = model.predict(X.iloc[36:37])

    assert isinstance(pred, NFPPredictionOutput)
    assert pred.model_type == "dfm"
    # Feature attributions must be projected back from factor space to all 4 feature columns
    assert len(pred.feature_attributions) == 4
    assert "f1" in pred.feature_attributions
    assert "f3" in pred.feature_attributions


def test_ensemble_model_prediction():
    """Verify ensemble model averages top-down and bottom-up predictions."""
    dates = pd.date_range("2017-01-01", periods=48, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 48 * 3).reshape(48, 3),
        index=dates,
        columns=["c1", "c2", "c3"],
    )
    y_g = pd.Series(30.0 + 5.0 * X["c1"], index=dates)
    y_s = pd.Series(140.0 + 10.0 * X["c2"], index=dates)
    y_gov = pd.Series(20.0, index=dates)
    y_tot = y_g + y_s + y_gov

    model = NFPPredictorModel(model_type="ensemble")
    model.fit(
        X.iloc[:36],
        y_tot.iloc[:36],
        sector_targets={"goods": y_g.iloc[:36], "services": y_s.iloc[:36], "gov": y_gov.iloc[:36]},
    )
    pred = model.predict(X.iloc[36:37])

    assert isinstance(pred, NFPPredictionOutput)
    assert pred.model_type == "ensemble"
    assert pred.ci_80_lower < pred.point_forecast < pred.ci_80_upper


def test_nfp_parsed_features_direct_fit():
    """Verify fit() directly consumes NFPParsedFeatures container."""
    dates = pd.date_range("2018-01-01", periods=36, freq="MS")
    features_df = pd.DataFrame(
        np.linspace(-1.0, 1.0, 36 * 3).reshape(36, 3),
        index=dates,
        columns=["feat_a", "feat_b", "feat_c"],
    )
    y_tot = pd.Series(185.0 + 10.0 * features_df["feat_a"], index=dates)
    y_g = pd.Series(30.0 + 2.0 * features_df["feat_a"], index=dates)
    y_s = pd.Series(135.0 + 7.0 * features_df["feat_b"], index=dates)
    y_gov = pd.Series(20.0 + 1.0 * features_df["feat_c"], index=dates)

    parsed = NFPParsedFeatures(
        feature_matrix=features_df,
        target_total=y_tot,
        target_goods=y_g,
        target_services=y_s,
        target_gov=y_gov,
        feature_names=["feat_a", "feat_b", "feat_c"],
    )

    model = NFPPredictorModel(model_type="ensemble")
    model.fit(parsed)
    pred = model.predict(features_df.iloc[30:31])

    assert isinstance(pred, NFPPredictionOutput)
    assert pred.point_forecast > 150.0


def test_predict_empty_dataframe_guard():
    """Verify predict returns safe defaults when passed empty DataFrame."""
    model = NFPPredictorModel()
    pred = model.predict(pd.DataFrame())

    assert isinstance(pred, NFPPredictionOutput)
    assert pred.point_forecast == 0.0


def test_news_revisions_timeline():
    """Verify news timeline tracks sequential forecast revisions as indicators arrive."""
    dates = pd.date_range("2020-01-01", periods=36, freq="MS")
    X = pd.DataFrame(
        np.linspace(-1.0, 1.0, 36 * 3).reshape(36, 3),
        index=dates,
        columns=["claims_ref_week", "ism_mfg_emp", "adp_change"],
    )
    y = pd.Series(180.0 + 25.0 * X["adp_change"] - 20.0 * X["claims_ref_week"], index=dates)

    model = NFPPredictorModel(model_type="elastic_net")
    model.fit(X.iloc[:30], y.iloc[:30])

    incoming_events = [
        {"indicator": "claims_ref_week", "value": 0.5, "date": date(2022, 11, 19)},
        {"indicator": "ism_mfg_emp", "value": -0.2, "date": date(2022, 12, 1)},
        {"indicator": "adp_change", "value": 0.8, "date": date(2022, 12, 2)},
    ]
    timeline = model.compute_news_timeline(incoming_events)

    assert len(timeline) == 3
    assert timeline[0]["indicator"] == "claims_ref_week"
    assert "nowcast" in timeline[0]
    assert "revision_delta" in timeline[0]
    # Final step should reflect the ADP impact
    assert timeline[2]["nowcast"] != timeline[0]["nowcast"]


def test_consensus_inverse_variance_blending():
    """Verify consensus inverse-variance blending adjusts forecast and computes whisper delta."""
    dates = pd.date_range("2020-01-01", periods=36, freq="MS")
    X = pd.DataFrame(
        np.linspace(-0.5, 0.5, 36 * 2).reshape(36, 2),
        index=dates,
        columns=["f1", "f2"],
    )
    y = pd.Series(200.0 + 20.0 * X["f1"], index=dates)

    model = NFPPredictorModel(model_type="elastic_net")
    model.fit(X.iloc[:30], y.iloc[:30])

    # Unblended mode (records whisper delta without modifying point forecast)
    pred_unblended = model.predict(
        X.iloc[30:31],
        consensus_median=180.0,
        consensus_std=15.0,
        blend_consensus=False,
    )
    assert pred_unblended.consensus_median == 180.0
    assert pred_unblended.whisper_delta is not None
    assert pred_unblended.whisper_delta == pytest.approx(pred_unblended.point_forecast - 180.0, abs=1e-3)

    # Active blended mode (inverse-variance weighting pulls point forecast towards consensus)
    pred_blended = model.predict(
        X.iloc[30:31],
        consensus_median=180.0,
        consensus_std=15.0,
        blend_consensus=True,
    )
    # Blended point forecast must lie strictly between model forecast and consensus median
    assert 180.0 < pred_blended.point_forecast < pred_unblended.point_forecast
    # Blended standard error must be smaller than individual model standard error
    assert pred_blended.standard_error < model.standard_error_
